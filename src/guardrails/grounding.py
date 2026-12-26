# -*- coding: utf-8 -*-
"""H1 exact-substring and context grounding. Invented quotes are hard-dropped."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GroundingResult:
    accepted: bool
    start: int | None
    end: int | None
    quote: str
    reason: str
    occurrences: int = 0


def _all_spans(text: str, value: str) -> list[tuple[int, int]]:
    if not value:
        return []
    spans: list[tuple[int, int]] = []
    cursor = 0
    while True:
        index = text.find(value, cursor)
        if index < 0:
            break
        spans.append((index, index + len(value)))
        cursor = index + max(1, len(value))
    return spans


def ground_quote(
    source: str,
    quote: str,
    *,
    context_left: str = "",
    context_right: str = "",
    chunk_start: int = 0,
    chunk_end: int | None = None,
) -> GroundingResult:
    """Accept a quote only when it occurs verbatim in the source chunk.

    When the quote appears more than once, surrounding context must uniquely
    identify the occurrence. Ungrounded or ambiguous quotes are rejected.
    """
    haystack_end = len(source) if chunk_end is None else chunk_end
    haystack = source[chunk_start:haystack_end]
    value = quote or ""
    if not value:
        return GroundingResult(False, None, None, value, "empty_quote")
    spans = _all_spans(haystack, value)
    if not spans and value.strip() != value:
        value = value.strip()
        spans = _all_spans(haystack, value)
    if not spans:
        return GroundingResult(False, None, None, quote, "not_verbatim", 0)

    if len(spans) == 1 and not context_left and not context_right:
        start, end = spans[0]
        return GroundingResult(True, chunk_start + start, chunk_start + end, value, "unique", 1)

    matched: list[tuple[int, int]] = []
    for start, end in spans:
        left_ok = True
        right_ok = True
        if context_left:
            left_ok = haystack[max(0, start - len(context_left)):start].endswith(context_left) or (
                context_left in haystack[max(0, start - max(24, len(context_left) + 8)):start]
            )
        if context_right:
            right_ok = haystack[end:end + len(context_right)].startswith(context_right) or (
                context_right in haystack[end:end + max(24, len(context_right) + 8)]
            )
        if left_ok and right_ok:
            matched.append((start, end))

    if len(matched) == 1:
        start, end = matched[0]
        return GroundingResult(True, chunk_start + start, chunk_start + end, value, "context", len(spans))
    if len(spans) == 1:
        start, end = spans[0]
        return GroundingResult(True, chunk_start + start, chunk_start + end, value, "unique_fallback", 1)
    if not context_left and not context_right:
        # Multiple identical surface forms: keep every exact occurrence rather
        # than inventing a location. Callers expand all verbatim hits.
        start, end = spans[0]
        return GroundingResult(True, chunk_start + start, chunk_start + end, value, "multi_verbatim", len(spans))
    return GroundingResult(False, None, None, quote, "ambiguous_context", len(spans))


def expand_verbatim_occurrences(source: str, quote: str) -> tuple[tuple[int, int], ...]:
    spans = []
    for start, end in _all_spans(source, quote):
        # Do not treat a shorter CJK name as an occurrence inside a longer name.
        if end < len(source) and "\u4e00" <= quote[-1] <= "\u9fff" and "\u4e00" <= source[end] <= "\u9fff":
            continue
        if start > 0 and "\u4e00" <= quote[0] <= "\u9fff" and "\u4e00" <= source[start - 1] <= "\u9fff":
            continue
        spans.append((start, end))
    return tuple(spans)
