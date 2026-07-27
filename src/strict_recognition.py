# -*- coding: utf-8 -*-
"""严格单一语言识别与 TXT ReviewSession 适配。

整份文档先冻结一种有效语言；规则、NER、首次识别和导出复扫均沿用该
语言。中文 NER 是否启用仍由 recognizers.ENABLE_ZH_NER 控制。
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Callable, Iterable

from .entity import RecognizedEntity
from .legal_language_rules import recognize_effective_text, resolve_effective_language
from .recognizers import ENABLE_ZH_NER, _dedup_and_sort, recognize as recognize_rules
from .review import (
    EntityOccurrence,
    ReviewSession,
    SourceLocation,
    expand_recognized_values_to_exact_occurrences,
)
from .txt_workflow import (
    TxtDocument,
    export_reviewed_txt,
    load_txt_document,
)


LANGUAGE_ORDER = ("zh", "en", "ja", "ko")

# 语言检测阈值。合同文本里零散的 "USD"/"Email"/单个假名不应触发
# 对应语言的整卷 NER 扫描；真正的双语合同该类字符成百上千。
_EN_MIN_LETTERS = 40        # 拉丁字母总数下限……
_EN_MIN_RATIO = 0.05        # ……或占比下限（须同时满足下面的最低字母数）
_EN_RATIO_MIN_LETTERS = 10  # 比例路径的最低字母数，防止短文本里的 "USD" 触发
_JA_MIN_KANA = 5            # 假名字符数下限
_KO_MIN_HANGUL = 5          # 谚文字符数下限

_HAN = re.compile(r"[\u4e00-\u9fff]")
_LATIN = re.compile(r"[A-Za-z]")
_KANA = re.compile(r"[\u3040-\u30ff]")
_HANGUL = re.compile(r"[\uac00-\ud7af]")
_GENERATED_MARKER_FRAGMENT = re.compile(r"〔[A-Z]\d{2,}〕?")
_EN_NER_MAX_MARKED_PERSON_CHARS = 80


class RecognitionBlockedError(RuntimeError):
    """本地模型健康检查或识别失败，且不得继续导出。"""


@dataclass(frozen=True)
class StrictTxtReviewResult:
    document: TxtDocument
    session: ReviewSession
    languages: tuple[str, ...]


def detect_candidate_languages(text: str) -> tuple[str, ...]:
    """按字符脚本返回诊断候选（兼容旧调用，不参与生产识别编排）。

    v3：阈值化。en 要求拉丁字母达到绝对数量或占比下限，
    ja/ko 要求对应脚本字符达到数量下限，避免零散外文词
    触发整个外语 NER 通道。
    """
    found: set[str] = set()
    if _HAN.search(text):
        found.add("zh")

    latin_count = len(_LATIN.findall(text))
    if latin_count:
        non_space = sum(1 for ch in text if not ch.isspace())
        if latin_count >= _EN_MIN_LETTERS or (
            latin_count >= _EN_RATIO_MIN_LETTERS
            and non_space
            and latin_count / non_space >= _EN_MIN_RATIO
        ):
            found.add("en")

    if len(_KANA.findall(text)) >= _JA_MIN_KANA:
        found.add("ja")
    if len(_HANGUL.findall(text)) >= _KO_MIN_HANGUL:
        found.add("ko")

    if not found:
        found.add("zh")
    return tuple(language for language in LANGUAGE_ORDER if language in found)


def _ner_languages(languages: Iterable[str]) -> tuple[str, ...]:
    """判断已冻结的单一语言是否需要运行 NER。

    zh 默认被排除（recognizers.ENABLE_ZH_NER 控制）：中文由规则引擎
    负责，zh_core_web_sm 在合同文体上系统性产出掐头/碎片化 span。
    en/ja/ko 照常参与并保持 fail-closed。
    """
    return tuple(
        language for language in languages
        if language != "zh" or ENABLE_ZH_NER
    )


def _require_single_language(languages: Iterable[str]) -> tuple[str, ...]:
    """校验严格入口只能绑定一种文档语言。"""
    language_tuple = tuple(dict.fromkeys(languages))
    unsupported = set(language_tuple) - set(LANGUAGE_ORDER)
    if unsupported:
        raise ValueError(f"不支持的语言代码：{sorted(unsupported)[0]}")
    if len(language_tuple) != 1:
        raise ValueError("严格识别只能使用一种文档语言。")
    return language_tuple


def filter_ner_entities_by_language(
    entities: Iterable[RecognizedEntity], language: str
) -> tuple[RecognizedEntity, ...]:
    """丢弃模型跨文字体系产生的实体，避免复扫级联误报。

    English NER 会扫描整份中英混合合同；spaCy/Presidio 偶尔会把纯中文
    章节标题判成 PERSON、ADDRESS 等实体。替换内容改变上下文后，同一标题
    还可能只在导出复扫时出现，形成用户无法预先复核的阻断。

    英文模型的有效实体在移除系统生成的 ``〔P01〕`` 类标识后，仍须包含
    拉丁字母。对于含系统标识且超过 80 字符的 PERSON，人名不可能达到
    合同段落长度，可判定为模型被标识与 ``RMB`` 等缩写诱发的异常跨段结果。
    不含系统标识的实体不设长度硬阈值，从而保留 ``John王``、
    ``A智能法律服务平台`` 以及其他真实混合文字实体。纯中文实体继续由
    中文规则引擎负责。日文、韩文模型暂不套用该限制，因为日文人名可能
    完全由汉字构成。
    """
    if language != "en":
        return tuple(entities)

    kept = []
    for item in entities:
        has_generated_marker = bool(_GENERATED_MARKER_FRAGMENT.search(item.text))
        candidate = _GENERATED_MARKER_FRAGMENT.sub("", item.text)
        if not _LATIN.search(candidate):
            continue
        if (
            item.category.upper() == "PERSON"
            and has_generated_marker
            and len(candidate) > _EN_NER_MAX_MARKED_PERSON_CHARS
        ):
            continue
        kept.append(item)
    return tuple(kept)


def build_txt_review_session(
    path,
    *,
    selected_languages: Iterable[str] | None = None,
    model_healthcheck: Callable[[Iterable[str]], None] | None = None,
    ner_provider: Callable[[str, str], list[RecognizedEntity]] | None = None,
) -> StrictTxtReviewResult:
    """严格识别 TXT，并把结果转换成带精确 SourceLocation 的待复核项。"""
    document = load_txt_document(path)
    text = document.block.text
    if selected_languages is None:
        languages = (resolve_effective_language(text, "auto"),)
    else:
        languages = _require_single_language(selected_languages)

    ner_langs = _ner_languages(languages)

    if model_healthcheck is None or ner_provider is None:
        from . import presidio_engine

        if model_healthcheck is None:
            model_healthcheck = presidio_engine.ensure_languages_available
        if ner_provider is None:
            ner_provider = presidio_engine.recognize

    try:
        # 即使 zh NER 默认关闭（产出掐头/碎片），spaCy/presidio
        # 依赖本身仍必须在位——这是项目"模型不可用即阻断、不静默降级"
        # 的 fail-closed 红线。若只检查 ner_langs，纯中文文档在依赖缺失
        # 时会静默走规则引擎，破坏安全语义。
        model_healthcheck(languages)
        rule_entities = recognize_rules(text)
        tagged: list[tuple[RecognizedEntity, str]] = [
            (item, "rule:legacy") for item in rule_entities
        ]
        for language in ner_langs:
            tagged.extend(
                (item, f"ner:{language}")
                for item in filter_ner_entities_by_language(
                    ner_provider(text, language), language
                )
            )
    except Exception as exc:
        raise RecognitionBlockedError("本地识别模型不可用，已阻断处理。") from exc

    combined = _dedup_and_sort([item for item, _ in tagged])
    provenance: dict[tuple[str, int, int, str], set[str]] = {}
    for item, source in tagged:
        key = (item.text, item.start, item.end, item.category)
        provenance.setdefault(key, set()).add(source)

    occurrences = []
    for index, item in enumerate(combined, 1):
        key = (item.text, item.start, item.end, item.category)
        sources = tuple(sorted(provenance.get(key, {"strict:combined"})))
        item_languages = tuple(
            language
            for language in LANGUAGE_ORDER
            if f"ner:{language}" in sources
        )
        occurrences.append(
            EntityOccurrence(
                id=f"auto-{index:04d}",
                text=item.text,
                category=item.category,
                location=SourceLocation(
                    format="txt",
                    block_id=document.block.id,
                    path=document.block.path,
                    start=item.start,
                    end=item.end,
                ),
                sources=sources,
                languages=item_languages,
                origin="ner" if item_languages else "rule",
            )
        )
    occurrences = list(
        expand_recognized_values_to_exact_occurrences([document.block], occurrences)
    )
    return StrictTxtReviewResult(
        document=document,
        session=ReviewSession([document.block], occurrences),
        languages=languages,
    )


def recognize_text_strict(
    text: str,
    languages: Iterable[str],
    *,
    model_healthcheck: Callable[[Iterable[str]], None] | None = None,
    ner_provider: Callable[[str, str], list[RecognizedEntity]] | None = None,
) -> tuple[RecognizedEntity, ...]:
    """使用唯一指定语言运行严格识别，任何异常均阻断。"""
    language_tuple = _require_single_language(languages)
    ner_langs = _ner_languages(language_tuple)
    if model_healthcheck is None or ner_provider is None:
        from . import presidio_engine

        if model_healthcheck is None:
            model_healthcheck = presidio_engine.ensure_languages_available
        if ner_provider is None:
            ner_provider = presidio_engine.recognize
    try:
        # 对唯一文档语言执行健康检查，守护 fail-closed 红线。
        model_healthcheck(language_tuple)
        entities = list(recognize_rules(text))
        for language in ner_langs:
            entities.extend(
                filter_ner_entities_by_language(ner_provider(text, language), language)
            )
        return tuple(_dedup_and_sort(entities))
    except Exception as exc:
        raise RecognitionBlockedError("本地识别模型不可用，已阻断处理。") from exc


def recognize_effective_text_strict(
    text: str,
    effective_language: str,
    *,
    ner_languages: Iterable[str] | None = None,
    model_healthcheck: Callable[[Iterable[str]], None] | None = None,
    rule_provider=None,
    ner_provider: Callable[[str, str], list[RecognizedEntity]] | None = None,
    legal_provider=None,
) -> tuple[RecognizedEntity, ...]:
    """生产GUI使用的单一有效语言识别与复扫入口。"""
    try:
        return recognize_effective_text(
            text,
            effective_language,
            ner_languages=ner_languages,
            model_healthcheck=model_healthcheck,
            rule_provider=rule_provider,
            ner_provider=ner_provider,
            legal_provider=legal_provider,
        )
    except Exception as exc:
        raise RecognitionBlockedError("本地识别模型不可用，已阻断处理。") from exc


def export_strict_reviewed_txt(
    review: StrictTxtReviewResult,
    *,
    source_path,
    output_path,
    mapping_path,
    groups,
    password: str,
    model_healthcheck: Callable[[Iterable[str]], None] | None = None,
    ner_provider: Callable[[str, str], list[RecognizedEntity]] | None = None,
):
    """导出严格识别会话，并在写盘前用同一语言集合复扫。"""
    return export_reviewed_txt(
        source_path=source_path,
        output_path=output_path,
        mapping_path=mapping_path,
        session=review.session,
        groups=groups,
        password=password,
        residual_scanner=lambda text: recognize_text_strict(
            text,
            review.languages,
            model_healthcheck=model_healthcheck,
            ner_provider=ner_provider,
        ),
    )


__all__ = [
    "RecognitionBlockedError",
    "StrictTxtReviewResult",
    "build_txt_review_session",
    "detect_candidate_languages",
    "export_strict_reviewed_txt",
    "filter_ner_entities_by_language",
    "recognize_effective_text_strict",
    "recognize_text_strict",
]
