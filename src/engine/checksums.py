# -*- coding: utf-8 -*-
"""Checksum validators for identity and account numbers."""

from __future__ import annotations

import re


_ID_WEIGHTS = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
_ID_CHECK = "10X98765432"
_USCC_CHARS = "0123456789ABCDEFGHJKLMNPQRTUWXY"
_USCC_WEIGHTS = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)


def digits_only(value: str) -> str:
    return re.sub(r"\D", "", value)


def valid_chinese_id_card(value: str) -> bool:
    compact = re.sub(r"\s", "", value).upper()
    if not re.fullmatch(r"\d{17}[\dX]", compact):
        return False
    total = sum(int(compact[i]) * _ID_WEIGHTS[i] for i in range(17))
    return _ID_CHECK[total % 11] == compact[-1]


def valid_uscc(value: str) -> bool:
    compact = value.strip().upper()
    if len(compact) != 18 or any(ch not in _USCC_CHARS for ch in compact):
        return False
    total = 0
    for index, char in enumerate(compact[:17]):
        total += _USCC_CHARS.index(char) * _USCC_WEIGHTS[index]
    check = 31 - (total % 31)
    if check == 31:
        check = 0
    return _USCC_CHARS[check] == compact[-1]


def luhn_ok(value: str) -> bool:
    digits = digits_only(value)
    if not (13 <= len(digits) <= 19):
        return False
    total = 0
    reverse = digits[::-1]
    for index, char in enumerate(reverse):
        number = int(char)
        if index % 2 == 1:
            number *= 2
            if number > 9:
                number -= 9
        total += number
    return total % 10 == 0


def valid_ssn(value: str) -> bool:
    compact = digits_only(value)
    if len(compact) != 9:
        return False
    area, group, serial = compact[:3], compact[3:5], compact[5:]
    if area in {"000", "666"} or area.startswith("9"):
        return False
    if group == "00" or serial == "0000":
        return False
    return True


def valid_ein(value: str) -> bool:
    compact = digits_only(value)
    if len(compact) != 9:
        return False
    prefix = int(compact[:2])
    # IRS campus prefixes; 00 is never issued.
    return prefix != 0
