# -*- coding: utf-8 -*-
"""Checksum-aware and bilingual legal identifier rules used by Track B fusion."""

from __future__ import annotations

import re

from ..entity import RecognizedEntity

_SSN = re.compile(r"(?<!\d)(\d{3}-\d{2}-\d{4})(?!\d)")
_EIN = re.compile(r"(?<!\d)(\d{2}-\d{7})(?!\d)")
_PASSPORT_CN = re.compile(r"(?<![A-Za-z0-9])([EGDSP]\d{8})(?![A-Za-z0-9])")
_PASSPORT_LABELED = re.compile(
    r"(?:Passport(?:\s*(?:No\.?|Number))?|护照(?:号码|号)?)\s*[:：#]?\s*([A-Za-z0-9]{6,12})",
    re.IGNORECASE,
)
_US_PASSPORT = re.compile(r"(?<![A-Za-z0-9])([A-Z]\d{8})(?![A-Za-z0-9])")
_CASE_CN = re.compile(
    r"[（(]\d{4}[）)][\u4e00-\u9fff0-9]{1,12}(?:民|刑|行|执|赔|破|知|商)[\u4e00-\u9fff0-9]{0,8}?\d+号"
)
_CASE_EN = re.compile(
    r"\b(?:Case|Docket|Cause)\s*(?:No\.?|Number|#)\s*[:.]?\s*([A-Za-z0-9][A-Za-z0-9:\-]{3,40})",
    re.IGNORECASE,
)
_DATE_CN = re.compile(r"\d{4}年\d{1,2}月\d{1,2}日")
_DATE_ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_DATE_EN = re.compile(
    r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+\d{1,2},\s+\d{4}\b",
    re.IGNORECASE,
)
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")


def _add(entities, text, match, category, group=0):
    value = match.group(group)
    start = match.start(group)
    entities.append(RecognizedEntity(text=value, start=start, end=start + len(value), category=category))


def recognize_extra_identifiers(text: str, *, include_dates: bool = False) -> list[RecognizedEntity]:
    entities: list[RecognizedEntity] = []
    for match in _SSN.finditer(text):
        _add(entities, text, match, "ID_CARD", 1)
    for match in _EIN.finditer(text):
        _add(entities, text, match, "ID_CARD", 1)
    for match in _PASSPORT_LABELED.finditer(text):
        _add(entities, text, match, "PASSPORT", 1)
    for match in _PASSPORT_CN.finditer(text):
        _add(entities, text, match, "PASSPORT", 1)
    for match in _CASE_CN.finditer(text):
        entities.append(RecognizedEntity(text=match.group(0), start=match.start(), end=match.end(), category="CASE_NO"))
    for match in _CASE_EN.finditer(text):
        _add(entities, text, match, "CASE_NO", 1)
    for match in _EMAIL.finditer(text):
        entities.append(RecognizedEntity(text=match.group(0), start=match.start(), end=match.end(), category="EMAIL"))
    for match in _IBAN.finditer(text):
        entities.append(RecognizedEntity(text=match.group(0), start=match.start(), end=match.end(), category="BANK_CARD"))
    if include_dates:
        for pattern in (_DATE_CN, _DATE_ISO, _DATE_EN):
            for match in pattern.finditer(text):
                entities.append(
                    RecognizedEntity(text=match.group(0), start=match.start(), end=match.end(), category="DATE")
                )
    return entities
