# -*- coding: utf-8 -*-
"""Practical redaction presets for common legal sharing scenarios."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RedactionPreset:
    id: str
    label: str
    description: str
    replacement_mode: str
    include_dates: bool
    include_money: bool
    irreversible: bool
    auto_confirm_rules: bool
    categories: tuple[str, ...] | None = None


PRESETS = {
    "ai_review_aggressive": RedactionPreset(
        id="ai_review_aggressive",
        label="AI 审阅强化假名化",
        description="面向大模型审阅：主体、联系方式、证件、账号、金额与日期全部假名化，保留条款结构。",
        replacement_mode="marked_alias",
        include_dates=True,
        include_money=True,
        irreversible=False,
        auto_confirm_rules=False,
    ),
    "court_sharing": RedactionPreset(
        id="court_sharing",
        label="法院 / 外部共享",
        description="对外提交：脱敏身份与联系信息，公开机构名称可保留，金额默认保留。",
        replacement_mode="natural_alias",
        include_dates=False,
        include_money=False,
        irreversible=False,
        auto_confirm_rules=False,
        categories=(
            "PERSON", "COMPANY", "ADDRESS", "PHONE", "TEL", "EMAIL",
            "ID_CARD", "BANK_CARD", "USCC", "BANK_NAME", "ZIP_CODE",
        ),
    ),
    "irreversible_masking": RedactionPreset(
        id="irreversible_masking",
        label="不可逆遮盖",
        description="物理遮盖或固定掩码，不生成可还原假名；适用于不可恢复的对外披露。",
        replacement_mode="legacy_token",
        include_dates=True,
        include_money=True,
        irreversible=True,
        auto_confirm_rules=False,
    ),
}


def get_preset(preset_id: str) -> RedactionPreset:
    try:
        return PRESETS[preset_id]
    except KeyError as exc:
        raise ValueError(f"未知预设：{preset_id}") from exc
