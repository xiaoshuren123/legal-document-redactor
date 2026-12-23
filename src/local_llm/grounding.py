# -*- coding: utf-8 -*-
"""H1 deterministic offset grounding of extracted strings back to source text."""

from __future__ import annotations

from ..entity import RecognizedEntity
from ..guardrails.grounding import expand_verbatim_occurrences, ground_quote
from .categories import ROLE_WORDS


def ground_mentions(
    source: str,
    mentions: list[dict[str, str]],
    *,
    chunk_start: int = 0,
    rejected: list[dict] | None = None,
) -> list[RecognizedEntity]:
    """Map extracted strings onto exact source offsets. Ungrounded text is dropped."""
    grounded: list[RecognizedEntity] = []
    occupied: list[tuple[int, int]] = []
    sink = rejected if rejected is not None else []
    for mention in mentions:
        value = mention.get("quote") or mention.get("text") or ""
        category = mention["category"]
        if value in ROLE_WORDS:
            sink.append({"quote": value, "reason": "role_word", "gate": "H3"})
            continue
        if len(value) < 2 and category not in {"PERSON"}:
            sink.append({"quote": value, "reason": "too_short", "gate": "H1"})
            continue
        result = ground_quote(
            source,
            value,
            context_left=mention.get("context_left") or "",
            context_right=mention.get("context_right") or "",
        )
        if not result.accepted or result.start is None or result.end is None:
            sink.append({
                "quote": value,
                "reason": result.reason,
                "gate": "H1",
                "category": category,
            })
            continue
        occurrences = [(result.start, result.end)]
        if result.reason == "multi_verbatim":
            occurrences = list(expand_verbatim_occurrences(source, result.quote))
        for start, end in occurrences:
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
