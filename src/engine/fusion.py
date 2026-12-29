# -*- coding: utf-8 -*-
"""Deterministic span merging and conflict resolution."""

from __future__ import annotations

from .types import RecognitionCandidate


# Higher number wins when spans overlap.
_PRIORITY = {
    "ID_CARD": 100,
    "USCC": 99,
    "BANK_CARD": 98,
    "PHONE": 90,
    "TEL": 89,
    "EMAIL": 88,
    "CONTRACT_NO": 80,
    "PATENT": 79,
    "TRADEMARK": 78,
    "SOFTWARE_COPYRIGHT": 77,
    "ZIP_CODE": 70,
    "BANK_NAME": 60,
    "ADDRESS": 55,
    "COMPANY": 50,
    "ORG": 49,
    "PERSON": 40,
    "MONEY": 30,
    "DATE": 20,
    "PATENT_NAME": 18,
    "TRADEMARK_NAME": 17,
    "SOFTWARE_COPYRIGHT_NAME": 16,
    "WORK_COPYRIGHT_NAME": 15,
}


def _priority(candidate: RecognitionCandidate) -> int:
    # Complete labelled fields outrank fragments, but never outrank phone,
    # email, identity or payment identifiers.
    if "rule:legal-field" in candidate.sources:
        return {"ADDRESS": 87, "COMPANY": 86, "PERSON": 85}[candidate.category]
    base = _PRIORITY.get(candidate.category, 10)
    if candidate.origin == "rule":
        base += 3
    if candidate.origin == "dictionary":
        base += 5
    return base


def merge_candidates(
    candidates: list[RecognitionCandidate],
) -> tuple[RecognitionCandidate, ...]:
    """Keep a non-overlapping set, preferring checksum/rule hits and longer spans."""
    if not candidates:
        return ()
    ordered = sorted(
        candidates,
        key=lambda item: (
            item.start,
            -_priority(item),
            -(item.end - item.start),
            item.category,
        ),
    )
    kept: list[RecognitionCandidate] = []
    for item in ordered:
        conflict_index = None
        for index, current in enumerate(kept):
            if item.start < current.end and current.start < item.end:
                conflict_index = index
                break
        if conflict_index is None:
            kept.append(item)
            continue
        current = kept[conflict_index]
        challenger_wins = (
            _priority(item) > _priority(current)
            or (
                _priority(item) == _priority(current)
                and (item.end - item.start) > (current.end - current.start)
            )
        )
        if challenger_wins:
            kept[conflict_index] = item
    kept.sort(key=lambda item: (item.start, item.end, item.category))
    return tuple(kept)


def drop_whitelisted(
    candidates: tuple[RecognitionCandidate, ...] | list[RecognitionCandidate],
    whitelist: set[str],
) -> tuple[RecognitionCandidate, ...]:
    if not whitelist:
        return tuple(candidates)
    lowered = {item.casefold() for item in whitelist}
    return tuple(
        item for item in candidates
        if item.text not in whitelist and item.text.casefold() not in lowered
    )
