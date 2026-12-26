# -*- coding: utf-8 -*-
"""Sliding-window chunking with overlap for long legal paragraphs.

Transformer NER models have a hard context window.  Legal contracts often
contain 800–2000 character recitals; naive truncation silently drops the
tail.  This module splits text into overlapping windows and maps local
spans back to document offsets.
"""

from __future__ import annotations

from dataclasses import dataclass


DEFAULT_WINDOW = 420
DEFAULT_OVERLAP = 80


@dataclass(frozen=True)
class TextWindow:
    start: int
    end: int
    text: str


def iter_windows(
    text: str,
    *,
    window_size: int = DEFAULT_WINDOW,
    overlap: int = DEFAULT_OVERLAP,
) -> tuple[TextWindow, ...]:
    """Yield overlapping windows covering ``text`` without dropping the tail."""
    if window_size <= 0:
        raise ValueError("window_size 必须为正整数。")
    if overlap < 0 or overlap >= window_size:
        raise ValueError("overlap 必须满足 0 <= overlap < window_size。")
    if not text:
        return ()
    if len(text) <= window_size:
        return (TextWindow(0, len(text), text),)

    windows: list[TextWindow] = []
    start = 0
    step = window_size - overlap
    length = len(text)
    while start < length:
        end = min(length, start + window_size)
        # Prefer breaking on punctuation / whitespace near the right edge so
        # entities are less likely to be split, while still covering the tail.
        if end < length:
            cut = _prefer_break(text, start, end)
            if cut - start >= window_size // 2:
                end = cut
        windows.append(TextWindow(start, end, text[start:end]))
        if end >= length:
            break
        start = max(start + 1, end - overlap)
        if start >= length:
            break
        # Guarantee forward progress even if a break collapsed the window.
        if windows and start <= windows[-1].start:
            start = windows[-1].start + step
    # Deduplicate identical windows that can appear at the tail.
    unique: list[TextWindow] = []
    seen: set[tuple[int, int]] = set()
    for window in windows:
        key = (window.start, window.end)
        if key in seen:
            continue
        seen.add(key)
        unique.append(window)
    if unique[-1].end < length:
        unique.append(TextWindow(max(0, length - window_size), length, text[-window_size:]))
    return tuple(unique)


def _prefer_break(text: str, start: int, end: int) -> int:
    search_from = max(start + 1, end - 48)
    for index in range(end, search_from, -1):
        char = text[index - 1]
        if char in "。！？；;\n.!?,，、 ":
            return index
    return end


def map_span(window: TextWindow, local_start: int, local_end: int) -> tuple[int, int]:
    """Map a window-local span back to the original document offsets."""
    if local_start < 0 or local_end > len(window.text) or local_end <= local_start:
        raise ValueError("窗口内实体区间无效。")
    return window.start + local_start, window.start + local_end
