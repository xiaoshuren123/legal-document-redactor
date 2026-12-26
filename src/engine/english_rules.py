# -*- coding: utf-8 -*-
"""Deterministic English / bilingual legal field recognizers."""

from __future__ import annotations

import re

from ..entity import RecognizedEntity
from .checksums import luhn_ok, valid_ein, valid_ssn


_SSN = re.compile(r"(?<!\d)(\d{3}-\d{2}-\d{4}|\d{9})(?!\d)")
_EIN = re.compile(r"(?<!\d)(\d{2}-\d{7})(?!\d)")
_US_PHONE = re.compile(
    r"(?<!\d)(\+?1[\s.\-]?)?(?:\(?\d{3}\)?[\s.\-]?)\d{3}[\s.\-]?\d{4}(?!\d)"
)
_PASSPORT = re.compile(
    r"(?:Passport(?:\s+(?:No\.?|Number))?|护照号(?:码)?)\s*[:：#]?\s*"
    r"([A-Z]{1,2}\d{6,9}|\d{9})",
    re.IGNORECASE,
)
_CASE_NO = re.compile(
    r"(?:Case(?:\s+No\.?|\s+Number)|Docket(?:\s+No\.?|\s+Number)|"
    r"案号|案件编号)\s*[:：#]?\s*"
    r"([A-Za-z0-9][A-Za-z0-9:\-_/‐‑–]{3,40})",
    re.IGNORECASE,
)
_DATE = re.compile(
    r"(?<!\d)("
    r"\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?"
    r"|(?:January|February|March|April|May|June|July|August|September|"
    r"October|November|December)\s+\d{1,2},?\s+\d{4}"
    r"|\d{1,2}\s+(?:January|February|March|April|May|June|July|August|"
    r"September|October|November|December)\s+\d{4}"
    r")(?!\d)",
    re.IGNORECASE,
)
_AMOUNT = re.compile(
    r"(?<![A-Za-z0-9])("
    r"(?:USD|US\$|\$|EUR|€|GBP|£|RMB|CNY|¥)\s?\d{1,3}(?:,\d{3})*(?:\.\d{2})?"
    r"|\d{1,3}(?:,\d{3})+(?:\.\d{2})?\s?(?:USD|dollars|美元)"
    r")",
    re.IGNORECASE,
)
_IBAN = re.compile(r"\b([A-Z]{2}\d{2}[A-Z0-9]{11,30})\b")
_SWIFT = re.compile(r"\b([A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b")


def _add(entities, text, match, category, group=0):
    start, end = match.start(group), match.end(group)
    value = text[start:end]
    if value.strip():
        entities.append(RecognizedEntity(value, start, end, category))


def recognize_english_fields(text: str, *, include_dates: bool = False) -> list[RecognizedEntity]:
    """Return checksum / pattern hits that the Chinese rule engine misses."""
    entities: list[RecognizedEntity] = []
    if not text:
        return entities

    for match in _SSN.finditer(text):
        value = match.group(1)
        if valid_ssn(value) or "-" in value:
            _add(entities, text, match, "ID_CARD", 1)

    for match in _EIN.finditer(text):
        if valid_ein(match.group(1)):
            _add(entities, text, match, "USCC", 1)

    for match in _US_PHONE.finditer(text):
        value = match.group(0)
        digits = re.sub(r"\D", "", value)
        if 10 <= len(digits) <= 11:
            entities.append(RecognizedEntity(value, match.start(), match.end(), "PHONE"))

    for match in _PASSPORT.finditer(text):
        _add(entities, text, match, "ID_CARD", 1)

    for match in _CASE_NO.finditer(text):
        _add(entities, text, match, "CONTRACT_NO", 1)

    for match in _AMOUNT.finditer(text):
        _add(entities, text, match, "MONEY", 1)

    for match in _IBAN.finditer(text):
        value = match.group(1)
        if 15 <= len(value) <= 34:
            _add(entities, text, match, "BANK_CARD", 1)

    if include_dates:
        for match in _DATE.finditer(text):
            _add(entities, text, match, "DATE", 1)

    # SWIFT codes only when a nearby label exists, to avoid English words.
    for match in _SWIFT.finditer(text):
        prefix = text[max(0, match.start() - 16) : match.start()]
        if re.search(r"SWIFT|BIC", prefix, re.IGNORECASE):
            _add(entities, text, match, "BANK_NAME", 1)

    # Extra Luhn-validated cards that used spaces.
    for match in re.finditer(r"(?<!\d)(\d(?:[ \-]?\d){12,18})(?!\d)", text):
        value = match.group(1)
        if luhn_ok(value):
            entities.append(
                RecognizedEntity(value, match.start(1), match.end(1), "BANK_CARD")
            )

    return entities
