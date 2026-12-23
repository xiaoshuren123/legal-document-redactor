# -*- coding: utf-8 -*-
"""Paragraph-level language routing for dual LLM slots."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ParagraphRoute:
    start: int
    end: int
    text: str
    language: str
    slot_id: str


def paragraph_language(text: str) -> str:
    han = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    latin = sum(1 for ch in text if ("A" <= ch <= "Z") or ("a" <= ch <= "z"))
    if han and latin and han >= 12 and latin >= 12:
        return "bilingual"
    if han >= latin:
        return "zh"
    if latin:
        return "en"
    return "zh"


def slot_for_language(language: str) -> str:
    if language == "en":
        return "llm:en-translate"
    return "llm:zh-core"


def split_paragraphs(text: str) -> tuple[ParagraphRoute, ...]:
    if not text:
        return ()
    routes: list[ParagraphRoute] = []
    cursor = 0
    parts = text.split("\n")
    for index, part in enumerate(parts):
        start = cursor
        end = cursor + len(part)
        language = paragraph_language(part)
        # Bilingual paragraphs are split further by script runs when possible.
        if language == "bilingual" and " / " in part:
            left, right = part.split(" / ", 1)
            mid = start + len(left)
            routes.append(ParagraphRoute(start, mid, left, paragraph_language(left), slot_for_language(paragraph_language(left))))
            routes.append(ParagraphRoute(mid + 3, end, right, paragraph_language(right), slot_for_language(paragraph_language(right))))
        else:
            routes.append(ParagraphRoute(start, end, part, language if language != "bilingual" else "zh", slot_for_language("zh" if language != "en" else "en")))
        cursor = end + (1 if index < len(parts) - 1 else 0)
    return tuple(routes)
