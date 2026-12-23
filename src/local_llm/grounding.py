# -*- coding: utf-8 -*-
"""Deterministic offset grounding of extracted strings back to source text."""

from __future__ import annotations

from ..entity import RecognizedEntity
from .categories import ROLE_WORDS


def _all_spans(text: str, value: str) -> list[tuple[int, int]]:
    if not value:
        return []
    spans = []
    cursor = 0
    while True:
        index = text.find(value, cursor)
        if index < 0:
            break
        spans.append((index, index + len(value)))
        cursor = index + max(1, len(value))
    return spans


def ground_mentions(
    source: str,
    mentions: list[dict[str, str]],
    *,
    chunk_start: int = 0,
) -> list[RecognizedEntity]:
    """Map extracted strings onto exact source offsets. Ungrounded text is dropped."""
    grounded: list[RecognizedEntity] = []
    occupied: list[tuple[int, int]] = []
    for mention in mentions:
        value = mention["text"]
        category = mention["category"]
        if value in ROLE_WORDS:
            continue
        if len(value) < 2 and category not in {"PERSON"}:
            continue
        local_spans = _all_spans(source, value)
        if not local_spans and value.strip() != value:
            local_spans = _all_spans(source, value.strip())
            value = value.strip()
        for start, end in local_spans:
            abs_start = chunk_start + start
            abs_end = chunk_start + end
            if any(abs_start < other_end and abs_end > other_start for other_start, other_end in occupied):
                continue
            grounded.append(
                RecognizedEntity(
                    text=source[start:end],
                    start=abs_start,
                    end=abs_end,
                    category=category,
                )
            )
            occupied.append((abs_start, abs_end))
            break
    return grounded


def verify_offsets(full_text: str, entities: list[RecognizedEntity]) -> list[RecognizedEntity]:
    verified = []
    for entity in entities:
        if entity.start < 0 or entity.end > len(full_text) or entity.start >= entity.end:
            continue
        if full_text[entity.start:entity.end] != entity.text:
            relocated = full_text.find(entity.text)
            if relocated < 0:
                continue
            entity = RecognizedEntity(
                text=entity.text,
                start=relocated,
                end=relocated + len(entity.text),
                category=entity.category,
            )
        verified.append(entity)
    return verified
