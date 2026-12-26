# -*- coding: utf-8 -*-
"""Gold helpers for the hard legal evaluation corpus."""

from __future__ import annotations


def entity(text: str, category: str, source: str) -> dict:
    start = source.find(text)
    if start < 0:
        raise ValueError(f"gold span not found: {text!r}")
    return {"text": text, "category": category, "start": start, "end": start + len(text)}


def entities(source: str, pairs: list[tuple[str, str]]) -> list[dict]:
    found = []
    occupied: list[tuple[int, int]] = []
    for text, category in pairs:
        cursor = 0
        hit = None
        while True:
            start = source.find(text, cursor)
            if start < 0:
                break
            end = start + len(text)
            if not any(start < right and end > left for left, right in occupied):
                hit = {"text": text, "category": category, "start": start, "end": end}
                occupied.append((start, end))
                break
            cursor = start + 1
        if hit is None:
            raise ValueError(f"gold span not found: {text!r}")
        found.append(hit)
    return found
