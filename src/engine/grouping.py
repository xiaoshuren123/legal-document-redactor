# -*- coding: utf-8 -*-
"""Build consistent EntityGroup aliases for review export."""

from __future__ import annotations

from collections import defaultdict

from ..review import (
    EntityGroup,
    OccurrenceStatus,
    ReplacementMode,
    ReviewSession,
    generate_internal_token,
)


_CATEGORY_PREFIX = {
    "PERSON": "当事人",
    "COMPANY": "公司",
    "ORG": "机构",
    "ADDRESS": "地址",
    "PHONE": "手机",
    "TEL": "电话",
    "EMAIL": "邮箱",
    "ID_CARD": "证件",
    "BANK_CARD": "账号",
    "USCC": "信用代码",
    "BANK_NAME": "银行",
    "CONTRACT_NO": "编号",
    "MONEY": "金额",
    "DATE": "日期",
    "ZIP_CODE": "邮编",
}


def build_groups(
    session: ReviewSession,
    *,
    replacement_mode: ReplacementMode = ReplacementMode.MARKED_ALIAS,
    shared_aliases: dict[tuple[str, str], str] | None = None,
    irreversible: bool = False,
) -> tuple[EntityGroup, ...]:
    """Group confirmed occurrences so the same party keeps one alias."""
    confirmed = [
        item for item in session.occurrences
        if item.status is OccurrenceStatus.CONFIRMED
    ]
    buckets: dict[tuple[str, str], list] = defaultdict(list)
    order: list[tuple[str, str]] = []
    for item in confirmed:
        key_text = item.text
        key = (item.category, key_text)
        if key not in buckets:
            order.append(key)
        buckets[key].append(item)

    source_text = "\n".join(block.text for block in session.blocks)
    used_tokens: set[str] = set()
    used_aliases: set[str] = set()
    groups: list[EntityGroup] = []
    counters: dict[str, int] = defaultdict(int)
    shared_aliases = shared_aliases if shared_aliases is not None else {}

    for index, key in enumerate(order):
        category, key_text = key
        items = buckets[key]
        originals = {item.text for item in items}
        # Review restore currently requires one original per group.  When an
        # alias cluster contains several surface forms, emit one group per
        # surface form but reuse the same display alias stem.
        by_original: dict[str, list] = defaultdict(list)
        original_order: list[str] = []
        for item in items:
            if item.text not in by_original:
                original_order.append(item.text)
            by_original[item.text].append(item)

        alias_key = (category, key_text)
        if alias_key in shared_aliases:
            base_alias = shared_aliases[alias_key]
        else:
            counters[category] += 1
            prefix = _CATEGORY_PREFIX.get(category, category)
            base_alias = f"{prefix}{counters[category]:02d}"
            shared_aliases[alias_key] = base_alias

        for original in original_order:
            occs = by_original[original]
            token = generate_internal_token(category, source_text, used_tokens)
            used_tokens.add(token)
            alias = base_alias if len(original_order) == 1 else f"{base_alias}-{original[:1] or 'X'}"
            suffix = 2
            candidate_alias = alias
            while candidate_alias in used_aliases or candidate_alias == original:
                candidate_alias = f"{alias}{suffix}"
                suffix += 1
            used_aliases.add(candidate_alias)
            marker = ""
            mode = replacement_mode
            if irreversible:
                mode = ReplacementMode.NATURAL_ALIAS
                candidate_alias = "█" * max(2, min(len(original), 8))
                while candidate_alias in used_aliases or candidate_alias == original:
                    candidate_alias += "█"
                used_aliases.add(candidate_alias)
            elif mode is ReplacementMode.MARKED_ALIAS:
                marker_prefix = (category[:1] or "X").upper()
                marker = f"{marker_prefix}{index + 1:02d}{len(groups) + 1:02d}"
            groups.append(
                EntityGroup(
                    id=f"group-{len(groups):04d}",
                    category=category,
                    display_alias=candidate_alias if mode is not ReplacementMode.LEGACY_TOKEN else token,
                    internal_token=token,
                    occurrence_ids=tuple(item.id for item in occs),
                    replacement_mode=mode,
                    marker=marker if mode is ReplacementMode.MARKED_ALIAS else "",
                )
            )
        _ = originals
    return tuple(groups)
