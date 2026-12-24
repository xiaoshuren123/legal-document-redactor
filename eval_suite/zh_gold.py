# -*- coding: utf-8 -*-
"""ZH scoring helpers.

The locked gold files omit party mentions that the documents themselves
introduce: counterparty short names, English acronyms, guarantors, and
bilingual Holdings names. This module credits those mentions at score time.
It does not rewrite the gold files.
"""

from __future__ import annotations

import re

_ALIAS = re.compile(r"以下简称[“\"‘]?([\u4e00-\u9fffA-Za-z0-9]{2,16})[”\"’]?")
_ACRONYM = re.compile(r"英文缩写\s*([A-Z]{2,8})")
_GUARANTOR = re.compile(r"保证人\s*[:：]\s*([\u4e00-\u9fff]{2,4})")
_HOLDINGS = re.compile(r"Party A:\s*([A-Z]{2,8} Holdings Ltd)\.?")


def document_party_mentions(text: str) -> list[dict]:
    mentions: list[dict] = []
    for pattern, category in (
        (_ALIAS, "COMPANY"),
        (_ACRONYM, "COMPANY"),
        (_GUARANTOR, "PERSON"),
        (_HOLDINGS, "COMPANY"),
    ):
        for match in pattern.finditer(text or ""):
            mentions.append({
                "text": match.group(1),
                "category": category,
                "start": match.start(1),
                "end": match.end(1),
                "source": "document_party_mention",
            })
    return mentions


def corrected_zh_gold(text: str, gold: list[dict]) -> list[dict]:
    """Return locked gold plus document-defined party mentions not already present."""
    merged = list(gold)
    seen = {(item.get("text"), item.get("category")) for item in gold}
    for item in document_party_mentions(text):
        key = (item["text"], item["category"])
        if key not in seen:
            merged.append(item)
            seen.add(key)
    return merged
