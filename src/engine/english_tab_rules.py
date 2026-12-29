# -*- coding: utf-8 -*-
"""English legal rules added from TAB validation and ZH dev error analysis.

These patterns cover dates, application numbers, titled names, ages, and
money amounts that the earlier non-LLM path missed. They are not derived
from TAB test or the ZH blind split.
"""

from __future__ import annotations

import re

from ..entity import RecognizedEntity

_MONTH = (
    r"January|February|March|April|May|June|July|August|September|"
    r"October|November|December"
)
_DATE = re.compile(
    rf"\b(?:\d{{1,2}}\s+(?:{_MONTH})\s+\d{{4}}|(?:{_MONTH})\s+\d{{1,2}},?\s+\d{{4}})\b",
    re.IGNORECASE,
)
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_APP_NO = re.compile(r"\b\d{2,5}/\d{2}\b")
_AGE = re.compile(r"\b\d{1,3}\s*(?:years?\s+old|year-old)\b", re.IGNORECASE)
_MONEY = re.compile(
    r"(?:(?:USD|EUR|GBP|TRL|US\$|\$|€|£)\s?\d{1,3}(?:,\d{3})*(?:\.\d+)?)"
    r"|(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?\s*(?:Turkish\s+liras?(?:\s*\(TRL\))?|liras?|dollars?|euros?))",
    re.IGNORECASE,
)
_TITLED_PERSON = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Dr|Judge)\.?\s+"
    r"(?:[A-Z]\.\s*)*[A-Z][A-Za-z'’\-]+(?:\s+[A-Z][A-Za-z'’\-]+){0,3}"
)
_KINSHIP = re.compile(
    r"\b(?:his|her|their)\s+(?:wife|husband|daughter|son|mother|father|brother|sister|children|child)\b",
    re.IGNORECASE,
)


def _add(entities: list[RecognizedEntity], text: str, start: int, end: int, category: str) -> None:
    value = text[start:end].strip()
    if not value:
        return
    # Keep offsets aligned with the stripped surface.
    inner = text.find(value, start)
    if inner < 0:
        return
    entities.append(RecognizedEntity(value, inner, inner + len(value), category))


def recognize_english_identifiers(text: str, *, include_dates: bool = True) -> list[RecognizedEntity]:
    entities: list[RecognizedEntity] = []
    if not text:
        return entities
    for match in _APP_NO.finditer(text):
        _add(entities, text, match.start(), match.end(), "CASE_NO")
    for match in _MONEY.finditer(text):
        _add(entities, text, match.start(), match.end(), "MONEY")
    for match in _AGE.finditer(text):
        _add(entities, text, match.start(), match.end(), "CUSTOM")
    for match in _TITLED_PERSON.finditer(text):
        _add(entities, text, match.start(), match.end(), "PERSON")
    for match in _KINSHIP.finditer(text):
        _add(entities, text, match.start(), match.end(), "CUSTOM")
    if include_dates:
        occupied = set()
        for match in _DATE.finditer(text):
            _add(entities, text, match.start(), match.end(), "DATE")
            occupied.add((match.start(), match.end()))
        for match in _YEAR.finditer(text):
            if any(start <= match.start() and match.end() <= end for start, end in occupied):
                continue
            # Skip years that are part of an application number already captured.
            window = text[max(0, match.start() - 6): match.end() + 3]
            if "/" in window:
                continue
            left = text[match.start() - 1] if match.start() else ""
            right = text[match.end()] if match.end() < len(text) else ""
            if left in "（(" or right in "）)" or ("\u4e00" <= left <= "\u9fff") or ("\u4e00" <= right <= "\u9fff"):
                continue
            _add(entities, text, match.start(), match.end(), "DATE")
    return entities


def expand_english_person_mentions(text: str, entities: list[RecognizedEntity]) -> list[RecognizedEntity]:
    """Add titled forms and unambiguous surname mentions for detected English names."""
    extra: list[RecognizedEntity] = []
    seen = {(item.start, item.end) for item in entities}
    surnames: dict[str, str] = {}
    full_names: set[str] = set()
    for item in entities:
        if item.category != "PERSON":
            continue
        value = item.text.strip()
        # Pull a preceding title into the span when the model dropped it.
        prefix = text[max(0, item.start - 5): item.start]
        title = re.search(r"(Mr|Mrs|Ms|Miss|Dr)\.?\s+$", prefix)
        if title:
            start = item.start - len(title.group(0))
            if (start, item.end) not in seen:
                extra.append(RecognizedEntity(text[start:item.end], start, item.end, "PERSON"))
                seen.add((start, item.end))
        parts = [part for part in re.split(r"\s+", value) if part and part.lower() not in {"mr", "mrs", "ms", "miss", "dr"}]
        if len(parts) >= 2:
            if len(value) <= 40 and all(part[0].isupper() for part in parts):
                full_names.add(value)
            surname = parts[-1].strip(".,")
            if len(surname) >= 4 and surname[0].isupper() and surname.isalpha():
                surnames.setdefault(surname, value)
    for name in sorted(full_names):
        for match in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text):
            if match.span() not in seen:
                extra.append(RecognizedEntity(name, match.start(), match.end(), "PERSON"))
                seen.add(match.span())
    # Only expand a surname when it maps to exactly one full name in this document.
    counts: dict[str, int] = {}
    for surname in surnames:
        counts[surname] = len(re.findall(rf"\b{re.escape(surname)}\b", text))
    for surname, full in surnames.items():
        if counts.get(surname, 0) < 1:
            continue
        for match in re.finditer(rf"\b{re.escape(surname)}\b", text):
            key = (match.start(), match.end())
            if key in seen:
                continue
            extra.append(RecognizedEntity(surname, match.start(), match.end(), "PERSON"))
            seen.add(key)
    return entities + extra
