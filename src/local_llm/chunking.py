# -*- coding: utf-8 -*-
"""Overlap chunking that preserves original character offsets."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TextChunk:
    index: int
    start: int
    end: int
    text: str


def chunk_text(text: str, *, size: int = 900, overlap: int = 180) -> tuple[TextChunk, ...]:
    if size <= 0:
        raise ValueError("chunk size must be positive")
    if overlap < 0 or overlap >= size:
        raise ValueError("overlap must be in [0, size)")
    if not text:
        return ()
    chunks: list[TextChunk] = []
    start = 0
    index = 0
    length = len(text)
    while start < length:
        end = min(length, start + size)
        if end < length:
            window = text[start:end]
            split_at = max(window.rfind("\n"), window.rfind("。"), window.rfind(". "))
            if split_at >= size // 3:
                end = start + split_at + 1
        chunks.append(TextChunk(index=index, start=start, end=end, text=text[start:end]))
        if end >= length:
            break
        start = max(0, end - overlap)
        index += 1
        if chunks and start <= chunks[-1].start:
            start = chunks[-1].end
    return tuple(chunks)
