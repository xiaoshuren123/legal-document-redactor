# -*- coding: utf-8 -*-
"""H3/H4 format validators and category consistency checks."""

from __future__ import annotations

import re

from ..engine.checksums import luhn_ok, valid_chinese_id_card, valid_ein, valid_ssn, valid_uscc

FORMAT_CATEGORIES = frozenset({
    "ID_CARD", "USCC", "BANK_CARD", "PHONE", "TEL", "EMAIL",
    "CONTRACT_NO", "CASE_NO", "PASSPORT", "ZIP_CODE", "PATENT",
    "TRADEMARK", "SOFTWARE_COPYRIGHT",
})

_EMAIL = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_CN_PHONE = re.compile(r"^1[3-9]\d{9}$")
_US_PHONE = re.compile(r"^\+?1?[\s.\-]?\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}$")
_PASSPORT = re.compile(r"^[A-Z]{1,2}\d{6,9}$|^\d{9}$|^[EGDSP]\d{8}$")
_IBAN = re.compile(r"^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$")
_ZIP = re.compile(r"^\d{5,6}(?:-\d{4})?$")


def validate_format_identifier(category: str, value: str) -> bool:
    compact = re.sub(r"\s", "", value or "")
    if category == "ID_CARD":
        return valid_chinese_id_card(compact) or valid_ssn(value) or bool(re.fullmatch(r"\d{3}-\d{2}-\d{4}", value))
    if category == "USCC":
        return valid_uscc(compact) or valid_ein(value)
    if category == "BANK_CARD":
        return luhn_ok(value) or bool(_IBAN.fullmatch(compact.upper())) or (compact.isdigit() and 8 <= len(compact) <= 32)
    if category == "PHONE":
        digits = re.sub(r"\D", "", value)
        return bool(_CN_PHONE.fullmatch(digits) or _US_PHONE.fullmatch(value) or 10 <= len(digits) <= 13)
    if category == "TEL":
        digits = re.sub(r"\D", "", value)
        return 7 <= len(digits) <= 13
    if category == "EMAIL":
        return bool(_EMAIL.fullmatch(value.strip()))
    if category == "PASSPORT":
        return bool(_PASSPORT.fullmatch(compact.upper()))
    if category == "ZIP_CODE":
        return bool(_ZIP.fullmatch(compact))
    if category in {"CONTRACT_NO", "CASE_NO", "PATENT", "TRADEMARK", "SOFTWARE_COPYRIGHT"}:
        return len(compact) >= 4
    return True


def infer_format_category(value: str) -> str | None:
    compact = re.sub(r"\s", "", value or "")
    if valid_chinese_id_card(compact) or re.fullmatch(r"\d{3}-\d{2}-\d{4}", value or ""):
        return "ID_CARD"
    if valid_uscc(compact) or valid_ein(value or ""):
        return "USCC"
    if _EMAIL.fullmatch((value or "").strip()):
        return "EMAIL"
    digits = re.sub(r"\D", "", value or "")
    if _CN_PHONE.fullmatch(digits):
        return "PHONE"
    if luhn_ok(value or ""):
        return "BANK_CARD"
    if _IBAN.fullmatch(compact.upper()):
        return "BANK_CARD"
    return None


def category_consistent(category: str, value: str) -> bool:
    inferred = infer_format_category(value)
    if inferred and category in FORMAT_CATEGORIES and category != inferred:
        # SSN/EIN/passport share ID_CARD/USCC/PASSPORT buckets in this project.
        if {category, inferred} <= {"ID_CARD", "PASSPORT", "USCC"}:
            return True
        return False
    if category in FORMAT_CATEGORIES and not validate_format_identifier(category, value):
        # Allow labeled identifiers that failed a strict checksum only when the
        # category is not checksum-owned.
        if category in {"ID_CARD", "USCC", "EMAIL"}:
            return False
    if category == "PERSON" and len(value) > 40:
        return False
    if category in {"COMPANY", "ORG"} and len(value) > 80:
        return False
    return True
