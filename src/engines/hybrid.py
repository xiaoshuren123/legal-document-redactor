# -*- coding: utf-8 -*-
"""Hybrid fusion: Non-LLM pass, language-routed LLM recall, H4 lock, review flags."""

from __future__ import annotations

from .types import DetectedSpan
from ..guardrails.validators import FORMAT_CATEGORIES, infer_format_category

_LOCKED = FORMAT_CATEGORIES | {"MONEY", "DATE"}
_SEMANTIC = {"PERSON", "COMPANY", "ORG", "ADDRESS"}


def lock_format_categories(spans: list[DetectedSpan]) -> list[DetectedSpan]:
    locked: list[DetectedSpan] = []
    for span in spans:
        inferred = infer_format_category(span.text)
        category = inferred or span.category
        locked.append(
            DetectedSpan(
                text=span.text,
                start=span.start,
                end=span.end,
                category=category,
                provenance=span.provenance,
                confidence=span.confidence,
                alias_group=span.alias_group,
                canonical=span.canonical,
                needs_review=span.needs_review,
            )
        )
    return locked


def _contained(inner: DetectedSpan, outer: DetectedSpan) -> bool:
    return outer.start <= inner.start and inner.end <= outer.end and (inner.start, inner.end) != (outer.start, outer.end)


def cross_validate(non_llm: list[DetectedSpan], llm: list[DetectedSpan]) -> list[DetectedSpan]:
    """Agreeing semantic spans pass; disagreements are kept but flagged needs_review."""
    merged: dict[tuple[int, int], DetectedSpan] = {}
    for span in non_llm:
        merged[(span.start, span.end)] = span
    for span in llm:
        # A wider LLM quote must not swallow a tighter Non-LLM span.
        if any(_contained(item, span) for item in non_llm):
            continue
        key = (span.start, span.end)
        current = merged.get(key)
        if current is None:
            # LLM-only semantic span: keep, but require review unless format-locked.
            needs = span.category in _SEMANTIC
            merged[key] = DetectedSpan(
                text=span.text,
                start=span.start,
                end=span.end,
                category=span.category,
                provenance=span.provenance,
                confidence=span.confidence,
                alias_group=span.alias_group,
                canonical=span.canonical,
                needs_review=needs,
            )
            continue
        if current.category == span.category or current.category in _LOCKED:
            merged[key] = DetectedSpan(
                text=current.text,
                start=current.start,
                end=current.end,
                category=current.category if current.category in _LOCKED else current.category,
                provenance=tuple(dict.fromkeys((*current.provenance, *span.provenance))),
                confidence=max(current.confidence, span.confidence),
                alias_group=current.alias_group or span.alias_group,
                canonical=current.canonical or span.canonical,
                needs_review=False,
            )
        else:
            merged[key] = DetectedSpan(
                text=current.text,
                start=current.start,
                end=current.end,
                category=current.category,
                provenance=tuple(dict.fromkeys((*current.provenance, *span.provenance, "disagreement"))),
                confidence=min(current.confidence, span.confidence),
                alias_group=current.alias_group or span.alias_group,
                canonical=current.canonical or span.canonical,
                needs_review=True,
            )
    return sorted(merged.values(), key=lambda item: (item.start, item.end))
