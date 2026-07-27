# -*- coding: utf-8 -*-
"""单一有效语言的法律文书识别编排。"""

from __future__ import annotations

import re

from .policy import apply_foreign_policy, FOREIGN_MASK_CATEGORIES


SUPPORTED_LANGUAGES = frozenset({"zh", "en", "ja", "ko"})
FOREIGN_LANGUAGES = frozenset({"en", "ja", "ko"})

_HAN = re.compile(r"[\u4e00-\u9fff]")
_LATIN = re.compile(r"[A-Za-z]")
_KANA = re.compile(r"[\u3040-\u30ff]")
_HANGUL = re.compile(r"[\uac00-\ud7af]")
_GENERATED_MARKER_FRAGMENT = re.compile(r"〔[A-Z]\d{2,}〕?")
_EN_NER_MAX_MARKED_PERSON_CHARS = 80


class AmbiguousLanguageError(ValueError):
    """自动检测无法为整份文档选择唯一主要语言。"""


def _is_balanced(left: int, right: int) -> bool:
    total = left + right
    # 一个邮箱、公司缩写或拉丁产品名不构成混合文档；只有两侧都有
    # 足够正文字符且占比均显著时，才要求用户手动选择。
    return bool(
        total
        and left >= 40
        and right >= 40
        and left / total >= 0.30
        and right / total >= 0.30
    )


def resolve_effective_language(text: str, selected_language: str = "auto") -> str:
    """把手选/自动模式解析为整份文档唯一有效语言。"""
    if selected_language != "auto":
        if selected_language not in SUPPORTED_LANGUAGES:
            raise ValueError(f"不支持的语言代码：{selected_language}")
        return selected_language

    han = len(_HAN.findall(text))
    latin = len(_LATIN.findall(text))
    kana = len(_KANA.findall(text))
    hangul = len(_HANGUL.findall(text))
    # 与现有严格识别阈值保持一致：零散外文字符不得改变整份中文文档政策。
    kana = kana if kana >= 5 else 0
    hangul = hangul if hangul >= 5 else 0

    if kana and hangul and _is_balanced(kana, hangul):
        raise AmbiguousLanguageError("自动检测到日文和韩文混合内容，请手动选择主要语言。")
    if kana:
        if latin and _is_balanced(han + kana, latin):
            raise AmbiguousLanguageError("自动检测到日文和英文混合内容，请手动选择主要语言。")
        return "ja"
    if hangul:
        if latin and _is_balanced(han + hangul, latin):
            raise AmbiguousLanguageError("自动检测到韩文和英文混合内容，请手动选择主要语言。")
        return "ko"
    if han:
        if latin and _is_balanced(han, latin):
            raise AmbiguousLanguageError("自动检测到中文和英文混合内容，请手动选择主要语言。")
        return "zh"
    if latin:
        return "en"
    return "zh"


def _filter_ner_entities(entities, language: str):
    kept = []
    for entity in entities:
        if language != "en":
            kept.append(entity)
            continue
        has_marker = bool(_GENERATED_MARKER_FRAGMENT.search(entity.text))
        candidate = _GENERATED_MARKER_FRAGMENT.sub("", entity.text)
        if not _LATIN.search(candidate):
            continue
        if (
            entity.category.upper() == "PERSON"
            and has_marker
            and len(candidate) > _EN_NER_MAX_MARKED_PERSON_CHARS
        ):
            continue
        kept.append(entity)
    return tuple(kept)


def _overlaps_any(entity, precise_entities) -> bool:
    return any(
        entity.start < precise.end and precise.start < entity.end
        for precise in precise_entities
    )


def collect_tagged_entities(
    text: str,
    effective_language: str,
    *,
    ner_languages=None,
    rule_provider=None,
    ner_provider=None,
    legal_provider=None,
):
    """返回统一来源标签的实体，供首次识别和导出复扫共同使用。"""
    if effective_language not in SUPPORTED_LANGUAGES:
        raise ValueError(f"不支持的语言代码：{effective_language}")

    if rule_provider is None:
        from ..recognizers import recognize as rule_provider
    if ner_provider is None:
        from ..presidio_engine import recognize as ner_provider
    if legal_provider is None:
        from .rules import recognize_legal_entities as legal_provider

    if effective_language == "zh":
        legacy = tuple(rule_provider(text))
        legal = ()
    else:
        legacy = apply_foreign_policy(
            rule_provider(text, enabled_categories=set(FOREIGN_MASK_CATEGORIES)),
            effective_language,
            text,
        )
        legal = apply_foreign_policy(
            legal_provider(text, effective_language), effective_language, text
        )
        legacy = tuple(
            entity for entity in legacy
            if not _overlaps_any(entity, legal)
        )

    # ``ner_languages`` 仅为兼容旧调用签名保留。识别策略以整份文档的
    # effective_language 为唯一依据，任何额外候选语言都不得参与模型扫描。
    requested_ner_languages = (effective_language,)
    from ..recognizers import ENABLE_ZH_NER
    tagged_ner = []
    for language in requested_ner_languages:
        if language == "zh" and not ENABLE_ZH_NER:
            continue
        recognized = _filter_ner_entities(ner_provider(text, language), language)
        if legal:
            recognized = tuple(
                entity for entity in recognized
                if not _overlaps_any(entity, legal)
            )
        if language in FOREIGN_LANGUAGES:
            recognized = apply_foreign_policy(recognized, language, text)
        tagged_ner.extend((entity, f"ner:{language}") for entity in recognized)

    return tuple(
        [(entity, "rule:legacy") for entity in legacy]
        + [(entity, f"rule:{effective_language}-legal") for entity in legal]
        + tagged_ner
    )


def recognize_effective_text(
    text: str,
    effective_language: str,
    *,
    ner_languages=None,
    model_healthcheck=None,
    rule_provider=None,
    ner_provider=None,
    legal_provider=None,
):
    """使用唯一有效语言运行与GUI首次识别相同的组合管线。"""
    if model_healthcheck is None:
        from ..presidio_engine import ensure_languages_available as model_healthcheck
    # 与 collect_tagged_entities 保持同一单语言契约；初次识别和复扫的
    # 健康检查也只加载已冻结的文档语言。
    requested_ner_languages = (effective_language,)
    health_languages = requested_ner_languages
    model_healthcheck(health_languages)
    tagged = collect_tagged_entities(
        text,
        effective_language,
        ner_languages=requested_ner_languages,
        rule_provider=rule_provider,
        ner_provider=ner_provider,
        legal_provider=legal_provider,
    )
    from ..recognizers import _dedup_and_sort
    return tuple(_dedup_and_sort([entity for entity, _source in tagged]))


__all__ = [
    "AmbiguousLanguageError",
    "collect_tagged_entities",
    "recognize_effective_text",
    "resolve_effective_language",
]
