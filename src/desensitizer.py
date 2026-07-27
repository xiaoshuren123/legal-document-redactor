# -*- coding: utf-8 -*-
"""
脱敏工具 - 脱敏引擎（遗留模块）

.. deprecated::
    本模块是早期的脱敏实现，已被 ``src/review.py``（位置化复核领域层）+
    ``src/crypto.py`` v2 加密 + ``src/workflow_registry.py`` 严格工作流
    全面取代。**生产脱敏链路（GUI、严格工作流）不再使用本模块的任何函数。**

    本模块保留仅因为以下两个测试文件锚定了它的 legacy 行为，作为回归基线：
      - ``tests/test_pipeline.py``            （管线回归）
      - ``tests/regression/test_known_blockers.py`` （已知 blocker 回归）

    新代码不应调用这里的 ``assign_replacements`` / ``apply_replacements`` /
    ``restore``。调用时会触发 :class:`DeprecationWarning`。
    生产链路请改用 ``src/review.ReviewSession`` + 位置化替换 API。

原职责说明（仅作历史参考）：
  1. 接收识别到的实体列表（已经过人工确认/编辑）。
  2. 为"同一原文"分配统一的替换词，保证全文一致。
     例如全文出现 5 次"张三"，全部替换为"当事人A"。
  3. 在原文上执行替换，生成脱敏后文本。
  4. 生成 映射表 {替换词: 原文}，交给 crypto 模块加密。

替换词命名规则（直观、可读，方便律师和 LLM 理解上下文）：
  人名     -> 当事人A / 当事人B / ...
  公司名   -> 公司A / 公司B / ...
  金额     -> 金额1 / 金额2 / ...
  身份证号 -> 证件号A / 证件号B / ...
  手机号   -> 电话A / 电话B / ...
  其它     -> 类别名 + 序号

命名前缀表，律师看到脱敏文本时能一眼分辨这是什么类型的敏感信息。
"""

import re
import warnings

from .entity import RecognizedEntity, label_of
from .review import generate_internal_token


# 遗留模块统一告警文案（三个公开函数共用）
_LEGACY_WARN_MSG = (
    "src.desensitizer 是遗留模块，生产链路已改用 review.ReviewSession + "
    "workflow_registry 严格工作流；本函数仅供回归测试锚定 legacy 行为。"
)


def _warn_deprecated():
    """发出一次性 DeprecationWarning（用 stacklevel 定位到调用方）。"""
    warnings.warn(_LEGACY_WARN_MSG, DeprecationWarning, stacklevel=3)


# 类别 -> 替换词前缀
_REPLACEMENT_PREFIX = {
    "PERSON":    "当事人",
    "COMPANY":   "公司",
    "ORG":       "机构",
    "ADDRESS":   "地址",
    "MONEY":     "金额",
    "ID_CARD":   "证件号",
    "PHONE":     "电话",
    "TEL":       "固话",
    "BANK_CARD": "账号",
    "BANK_NAME": "开户行",
    "CONTRACT_NO": "合同编号",
    "USCC":      "信用代码",
    "EMAIL":     "邮箱",
    "ZIP_CODE":  "邮编",
}


_INTERNAL_TOKEN_PATTERN = re.compile(r"\[\[LDMP_[A-Z0-9_]+_[A-F0-9]{8,}\]\]")


def _ordinal(n: int) -> str:
    """序号转大写字母/数字：0->A, 1->B, ..., 25->Z, 26->1, 27->2"""
    if n < 26:
        return chr(ord("A") + n)
    return str(n - 25)


def assign_replacements(entities, session=None):
    """为实体列表分配统一的内部 Token（原地修改 entity.replacement）。

    相同原文 + 相同类别 -> 同一个 Token。
    返回映射表 dict: {internal_token: original_text}

    参数:
        session  可选。传入一个 dict {"assigned": {}, "counters": {}}
                 可跨多次调用保持"相同原文 -> 相同替换词"的统一。
                 不传则每次调用独立（适合单段文本）。
    """
    _warn_deprecated()
    # 按类别分组，每类内按"首次出现"去重，分配序号
    # key: (category, original_text) -> replacement
    if session is None:
        session = {"assigned": {}, "counters": {}}
    assigned = session["assigned"]
    counters = session["counters"]
    mapping = {}
    source_text = "\n".join(e.text for e in entities)
    used_tokens = set(assigned.values())

    for e in entities:
        if not e.confirmed:
            continue

        key = (e.category, e.text)
        if key in assigned:
            e.replacement = assigned[key]
            continue

        idx = counters.get(e.category, 0)
        replacement = generate_internal_token(e.category, source_text, used_tokens)
        counters[e.category] = idx + 1
        used_tokens.add(replacement)

        assigned[key] = replacement
        e.replacement = replacement
        mapping[replacement] = e.text

    return mapping


def apply_replacements(text: str, entities):
    """在 text 上按 entities 的位置执行替换，返回脱敏后文本。

    注意：entities 必须按 start 排序，且区间不重叠（由识别器保证）。
    未确认（confirmed=False）的实体不替换（保留原文）。
    """
    _warn_deprecated()
    if not entities:
        return text

    # 只处理已确认且有替换词的
    to_apply = [e for e in entities if e.confirmed and e.replacement]
    if not to_apply:
        return text

    to_apply.sort(key=lambda e: e.start)

    result = []
    last_end = 0
    for e in to_apply:
        if e.start < last_end:
            raise ValueError(f"替换区间重叠：{e.start}-{e.end}")
        result.append(text[last_end:e.start])
        result.append(e.replacement)
        last_end = e.end
    result.append(text[last_end:])
    return "".join(result)


def restore(text: str, mapping: dict) -> str:
    """还原脱敏文本：只把映射表里的完整 InternalToken 替换回原文。

    普通自然语言映射键不会参与替换，避免污染原文自然出现的可读别名。
    """
    _warn_deprecated()
    if not mapping:
        return text

    if any(_INTERNAL_TOKEN_PATTERN.fullmatch(key) is None for key in mapping):
        warnings.warn(
            "检测到旧版自然语言别名映射；为避免污染原文，已跳过这些映射项。",
            UserWarning,
            stacklevel=2,
        )
    items = [
        (token, original)
        for token, original in mapping.items()
        if _INTERNAL_TOKEN_PATTERN.fullmatch(token)
    ]
    result = text
    for replacement, original in items:
        result = result.replace(replacement, original)
    return result
