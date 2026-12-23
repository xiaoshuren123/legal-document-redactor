# -*- coding: utf-8 -*-
"""Practical redaction presets for Track B."""

from __future__ import annotations

from dataclasses import dataclass

from .review import ReplacementMode


@dataclass(frozen=True)
class RedactionPreset:
    name: str
    description: str
    replacement_mode: ReplacementMode
    include_dates: bool
    include_money: bool
    auto_confirm: bool
    mask_style: str  # alias | asterisk | blackout
    irreversible: bool


PRESETS = {
    "ai_review": RedactionPreset(
        name="ai_review",
        description="Aggressive pseudonymization for downstream AI review; marked aliases support strict restore.",
        replacement_mode=ReplacementMode.MARKED_ALIAS,
        include_dates=False,
        include_money=True,
        auto_confirm=False,
        mask_style="alias",
        irreversible=False,
    ),
    "court_share": RedactionPreset(
        name="court_share",
        description="External or court sharing with readable natural aliases.",
        replacement_mode=ReplacementMode.NATURAL_ALIAS,
        include_dates=False,
        include_money=True,
        auto_confirm=False,
        mask_style="alias",
        irreversible=False,
    ),
    "irreversible": RedactionPreset(
        name="irreversible",
        description="Irreversible masking for public release; restore is not supported.",
        replacement_mode=ReplacementMode.NATURAL_ALIAS,
        include_dates=True,
        include_money=True,
        auto_confirm=False,
        mask_style="blackout",
        irreversible=True,
    ),
}


def get_preset(name: str) -> RedactionPreset:
    try:
        return PRESETS[name]
    except KeyError as exc:
        raise ValueError(f"未知预设：{name}。可选：{', '.join(PRESETS)}") from exc
