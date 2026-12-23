# -*- coding: utf-8 -*-
"""
多语种识别引擎（基于 Microsoft Presidio）

职责：
  用 Presidio + spaCy 多语种模型，识别英文/日语/韩语/中文的人名、
  公司名、地名等非结构化实体。与现有的规则引擎（recognizers.py）
  结果合并，互补覆盖：

    Presidio NER  -> 人名、公司名、地名（非结构化实体）
    规则引擎     -> 身份证、银行账号、信用代码等格式化字段

  两者结果合并去重后，交给 GUI 的人工确认环节。

语言支持：en / zh / ja / ko
首次加载需初始化四个 spaCy 模型，耗时约 3-5 秒。
"""

import re
import warnings
warnings.filterwarnings("ignore")

from .compat import apply_torch_jit_shim
from .entity import RecognizedEntity

apply_torch_jit_shim()

# Presidio 实体类型 -> 本工具 category 的映射
# 只保留与法律文书相关的实体类型
_PRESIDIO_TYPE_MAP = {
    "PERSON": "PERSON",
    "PER": "PERSON",
    "ORGANIZATION": "COMPANY",
    "ORG": "COMPANY",
    "LOCATION": "ADDRESS",
    "LOC": "ADDRESS",
    "GPE": "ADDRESS",  # 地缘政治实体（国家/城市）
    "EMAIL_ADDRESS": "EMAIL",
    "PHONE_NUMBER": "PHONE",
    "URL": "EMAIL",  # URL 归类到联系方式（少出现）
    "IBAN_CODE": "BANK_CARD",
    "CREDIT_CARD": "BANK_CARD",
    "IP_ADDRESS": "EMAIL",
    "DATE_TIME": None,  # 日期不脱敏（合同里大量签署日期、生效日期等，误伤严重）
    "NRP": None,  # 种族/宗教，法律文书少出现，忽略
    # 以下 US_* 识别器在合同场景误伤率极高（把邮编、专利号、任意数字
    # 误判为美国社保号/驾照号），在法律文书脱敏中禁用。
    # 身份证号由规则引擎的 _ID_CARD 正则精确识别（18位含生日校验）。
    "US_SSN": None,
    "US_DRIVER_LICENSE": None,
    "US_PASSPORT": None,
    "MEDICAL_LICENSE": None,
    "CRYPTO": None,
}


_EMAIL_VALUE = re.compile(
    r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"
)


def _normalize_entity_span(
    text: str,
    start: int,
    end: int,
    category: str,
    language: str,
) -> tuple[int, int]:
    """将模型的宽松边界收缩或补齐到可精确替换的源码区间。"""
    entity_text = text[start:end]

    if category == "COMPANY":
        trimmed = entity_text.rstrip("（(")
        end -= len(entity_text) - len(trimmed)
    elif category == "EMAIL":
        match = _EMAIL_VALUE.search(entity_text)
        if match:
            start, end = start + match.start(), start + match.end()
    elif language == "ja" and category == "PERSON":
        while end < len(text) and end - start < 4 and "\u4e00" <= text[end] <= "\u9fff":
            end += 1

    return start, end


# 四语种模型配置
_LANG_CONFIG = {
    "nlp_engine_name": "spacy",
    "models": [
        {"lang_code": "en", "model_name": "en_core_web_sm"},
        {"lang_code": "zh", "model_name": "zh_core_web_sm"},
        {"lang_code": "ja", "model_name": "ja_core_news_sm"},
        {"lang_code": "ko", "model_name": "ko_core_news_sm"},
    ],
}


# Presidio 中文 NER 常见误伤片段（被误判为人名/公司名的占位词）
# 这些是合同里的结构性表述，不是真实人名
_PLACEHOLDER_PATTERNS = [
    "甲方", "乙方", "丙方", "丁方",  # 合同方
    "本人", "我方", "他方", "对方", "双方", "各方", "一方",
    "买方", "卖方", "出租方", "承租方", "发包方", "承包方",
    "原方", "被方", "本方",
]


def _is_placeholder(text: str) -> bool:
    """检测是否是合同占位词（被 Presidio 误判为人名的）"""
    # 完全匹配
    if text in _PLACEHOLDER_PATTERNS:
        return True
    # 以占位词开头且总长 <= 4（如"甲方乙""乙方经"）
    for p in _PLACEHOLDER_PATTERNS:
        if text.startswith(p) and len(text) <= 4:
            return True
    return False


# 全局单例（避免重复加载模型）
_analyzer = None


def _get_analyzer():
    """懒加载 Presidio AnalyzerEngine（首次调用时初始化，约3-5秒）"""
    global _analyzer
    if _analyzer is not None:
        return _analyzer

    # 显式 import 四个 spaCy 模型，触发 entry point 注册。
    # 这一步对 PyInstaller 打包至关重要——打包后静态分析抓不到
    # 动态注册的 factory，显式 import 可避免 E893 错误
    # （参考 GitHub issue: explosion/spaCy#13605）
    _import_spacy_models()

    from presidio_analyzer import AnalyzerEngine
    from presidio_analyzer.nlp_engine import NlpEngineProvider

    provider = NlpEngineProvider(nlp_configuration=_LANG_CONFIG)
    nlp_engine = provider.create_engine()
    _analyzer = AnalyzerEngine(
        nlp_engine=nlp_engine,
        supported_languages=["en", "zh", "ja", "ko"],
    )
    return _analyzer


def _import_spacy_models():
    """显式 import 四个 spaCy 模型包，触发 factory 注册。

    打包后（PyInstaller frozen 环境）spaCy 的 entry point 动态注册
    会失效，导致加载模型时报 E893 错误。显式 import 可强制触发注册。

    开发环境（非打包）多这一步也无害，import 已装好的包很快。
    """
    imports = [
        ("en_core_web_sm", "en_core_web_sm"),
        ("zh_core_web_sm", "zh_core_web_sm"),
        ("ja_core_news_sm", "ja_core_news_sm"),
        ("ko_core_news_sm", "ko_core_news_sm"),
    ]
    import importlib
    for module_name, _ in imports:
        try:
            importlib.import_module(module_name)
        except ImportError:
            pass  # 模型未安装时静默跳过（降级为纯规则引擎）


def is_available() -> bool:
    """检查 Presidio 是否可用（依赖已安装）"""
    try:
        import presidio_analyzer  # noqa
        import spacy  # noqa
        return True
    except ImportError:
        return False


def ensure_languages_available(languages) -> None:
    """实际初始化本地模型；缺失或加载失败时向调用方抛出异常。"""
    requested = tuple(languages)
    unsupported = set(requested) - {"zh", "en", "ja", "ko"}
    if unsupported:
        raise ValueError(f"不支持的语言代码：{sorted(unsupported)[0]}")
    if not is_available():
        raise RuntimeError("Presidio 或 spaCy 未安装。")
    _get_analyzer()


def detect_language(text: str) -> str:
    """简单语种检测：根据字符范围判断主要语言。

    返回 'zh' / 'ja' / 'ko' / 'en'。
    用于"自动检测"模式，免去用户手动选语言。
    """
    # 统计各语种字符数
    cjk = 0  # 中日韩通用 CJK
    korean = 0  # 韩文音节（独立范围）
    hiragana = 0  # 平假名（日语特有）
    katakana = 0  # 片假名（日语特有）
    latin = 0

    for ch in text:
        code = ord(ch)
        if 0xAC00 <= code <= 0xD7AF:  # 韩文音节
            korean += 1
        elif 0x3040 <= code <= 0x309F:  # 平假名
            hiragana += 1
        elif 0x30A0 <= code <= 0x30FF:  # 片假名
            katakana += 1
        elif 0x4E00 <= code <= 0x9FFF:  # CJK 统一表意
            cjk += 1
        elif (0x41 <= code <= 0x5A) or (0x61 <= code <= 0x7A):  # 拉丁字母
            latin += 1

    # 判断优先级：韩文音节 > 日文假名 > CJK汉字 > 拉丁
    if korean > 0 and korean >= hiragana + katakana:
        return "ko"
    if hiragana + katakana > 0:
        return "ja"
    if cjk > 0:
        return "zh"
    if latin > 0:
        return "en"
    return "zh"  # 默认中文


def recognize(text: str, language: str = "auto"):
    """用 Presidio 识别文本中的敏感信息。

    参数:
        text      原文
        language  语言代码：'en'/'zh'/'ja'/'ko'，或 'auto' 自动检测

    返回:
        RecognizedEntity 列表（已转换为本工具格式）
    """
    if not text:
        return []

    if language == "auto":
        language = detect_language(text)

    analyzer = _get_analyzer()
    results = analyzer.analyze(text=text, language=language)

    entities = []
    for r in results:
        category = _PRESIDIO_TYPE_MAP.get(r.entity_type)
        if category is None:
            continue  # 不关心的类型
        start, end = _normalize_entity_span(
            text, r.start, r.end, category, language
        )
        entity_text = text[start:end]
        if not entity_text.strip():
            continue
        # 过滤太短的实体（1个字的通常不靠谱，除非是格式化字段）
        if len(entity_text) < 2 and category in ("PERSON", "COMPANY", "ADDRESS"):
            continue
        # 过滤误伤：Presidio 中文 NER 常把合同占位词误判为人名/公司
        if category == "PERSON" and _is_placeholder(entity_text):
            continue
        entities.append(RecognizedEntity(
            text=entity_text,
            start=start,
            end=end,
            category=category,
        ))

    return entities
