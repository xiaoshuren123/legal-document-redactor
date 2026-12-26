# -*- coding: utf-8 -*-
"""Non-LLM hardening rules for legal contracts, judgments, tables, and OCR noise.

These rules are general legal-document patterns. They are tuned only against the
dev split of the Chinese benchmark, never against blind_test or TAB test.
"""

from __future__ import annotations

import re

from ..entity import RecognizedEntity

_NESTED_ORG = re.compile(
    r"([\u4e00-\u9fff]{2,20}(?:有限公司|股份有限公司|集团有限公司|有限责任公司)"
    r"[\u4e00-\u9fff]{0,12}(?:分公司|支公司|分行|支行|营业部|代表处))"
)
_SIGNATURE = re.compile(
    r"(?:签字|签名|签署人|授权代表|法定代表人|委托代理人|Witness|Signed by|Signature)"
    r"\s*[:：]\s*([\u4e00-\u9fff]{2,4}|[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})"
)
_TABLE_FIELD = re.compile(
    r"(?:姓名|名称|当事人|Party|Name)\s*[|｜\t:：]\s*"
    r"([\u4e00-\u9fff]{2,4}|[A-Z][A-Za-z0-9&.,'’\- ]{2,60})"
)
_ACRONYM_DEF = re.compile(
    r"(?P<full>[A-Z][A-Za-z0-9&.,'’\- ]{2,70}?(?:Inc\.?|LLC|Ltd\.?|Limited|Corp\.?|Corporation|Company))"
    r"\s*[\(（]\s*(?:hereinafter(?:\s+referred\s+to\s+as)?\s*)?[\"'“]?(?P<alias>[A-Z]{2,8})[\"'”]?\s*[\)）]"
)
_ZH_ACRONYM = re.compile(
    r"(?P<full>[\u4e00-\u9fff]{4,30}(?:有限公司|股份有限公司))"
    r"[（(]\s*(?:以下简称|简称)\s*[\"'“]?(?P<alias>[A-Z]{2,8}|[\u4e00-\u9fff]{2,8})[\"'”]?\s*[)）]"
)
_CASE_FULL = re.compile(
    r"[（(〔]\d{4}[）)〕][\u4e00-\u9fff0-9]{1,16}(?:民|刑|行|执|赔|破|知)[\u4e00-\u9fff0-9]{0,8}\d+号"
)
_LABELED_PARTY = re.compile(
    r"(?:原告|被告|第三人|申请执行人|被执行人|委托诉讼代理人|委托代理人)\s*[:：]\s*"
    r"([\u4e00-\u9fff]{2,4})(?![\u4e00-\u9fff])"
)
_OCR_ID = re.compile(r"(?<!\d)(\d{6}\s*\d{4}\s*\d{2}\s*\d{2}\s*\d{3}[\dXx])(?!\d)")
_OCR_PHONE = re.compile(r"(?<!\d)(1[3-9]\d[\s\-]?\d{4}[\s\-]?\d{4})(?!\d)")
_OCR_PHONE_SPACED = re.compile(r"(?<!\d)(1(?:\s+\d){10})(?!\d)")
_CONTRACT_HT = re.compile(r"\bHT-\d{4}-\d{4}\b")
_OCR_CONTRACT_LABEL = re.compile(r"合\s*同\s*编\s*号\s*[:：]\s*(HT-\d{4}-\d{4})")
_AMOUNT = re.compile(
    r"(?:人民币|RMB|CNY|USD|US\$|\$)\s*\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?\s*(?:元|万元|美元)?"
    r"|\d{1,3}(?:,\d{3})+(?:\.\d{2})?\s*元"
)
_DATE = re.compile(
    r"\d{4}年\d{1,2}月\d{1,2}日|\d{4}-\d{2}-\d{2}|"
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+\d{1,2},\s+\d{4}",
    re.IGNORECASE,
)
_STREET_NO = re.compile(r"[\u4e00-\u9fff]{1,12}路\d+号")
_GUARANTOR = re.compile(
    r"(?:保证人|担保人|Guarantor)\s*[:：]\s*"
    r"([\u4e00-\u9fff]{2,4}|[\u4e00-\u9fff]{4,30}(?:有限公司|股份有限公司)|[A-Z][A-Za-z0-9&.,'’\- ]{2,50})"
)


def _add(entities: list[RecognizedEntity], text: str, start: int, end: int, category: str) -> None:
    value = text[start:end]
    if value.strip():
        entities.append(RecognizedEntity(value, start, end, category))


def recognize_hardened_fields(text: str, *, include_dates: bool = True) -> list[RecognizedEntity]:
    entities: list[RecognizedEntity] = []
    if not text:
        return entities
    for match in _NESTED_ORG.finditer(text):
        _add(entities, text, match.start(1), match.end(1), "COMPANY")
    for match in _SIGNATURE.finditer(text):
        value = match.group(1)
        category = "COMPANY" if re.search(r"(公司|Inc|Ltd|LLC)", value) else "PERSON"
        _add(entities, text, match.start(1), match.end(1), category)
    for match in _TABLE_FIELD.finditer(text):
        value = match.group(1).strip()
        category = "COMPANY" if re.search(r"(公司|Inc|Ltd|LLC|Limited)", value) else "PERSON"
        start = match.start(1)
        _add(entities, text, start, start + len(value), category)
    for pattern in (_ACRONYM_DEF, _ZH_ACRONYM):
        for match in pattern.finditer(text):
            _add(entities, text, match.start("full"), match.end("full"), "COMPANY")
            _add(entities, text, match.start("alias"), match.end("alias"), "COMPANY")
    for match in _CASE_FULL.finditer(text):
        _add(entities, text, match.start(), match.end(), "CASE_NO")
    for match in _LABELED_PARTY.finditer(text):
        _add(entities, text, match.start(1), match.end(1), "PERSON")
    for match in _OCR_ID.finditer(text):
        _add(entities, text, match.start(1), match.end(1), "ID_CARD")
    for match in _OCR_PHONE.finditer(text):
        _add(entities, text, match.start(1), match.end(1), "PHONE")
    for match in _OCR_PHONE_SPACED.finditer(text):
        _add(entities, text, match.start(1), match.end(1), "PHONE")
    for match in _CONTRACT_HT.finditer(text):
        _add(entities, text, match.start(), match.end(), "CONTRACT_NO")
    for match in _OCR_CONTRACT_LABEL.finditer(text):
        _add(entities, text, match.start(1), match.end(1), "CONTRACT_NO")
    for match in _AMOUNT.finditer(text):
        _add(entities, text, match.start(), match.end(), "MONEY")
    if include_dates:
        for match in _DATE.finditer(text):
            _add(entities, text, match.start(), match.end(), "DATE")
    for match in _STREET_NO.finditer(text):
        _add(entities, text, match.start(), match.end(), "ADDRESS")
    for match in _GUARANTOR.finditer(text):
        value = match.group(1)
        category = "COMPANY" if re.search(r"(公司|Inc|Ltd|LLC)", value) else "PERSON"
        _add(entities, text, match.start(1), match.end(1), category)
    return entities


def expand_person_and_case_spans(text: str, entities: list[RecognizedEntity]) -> list[RecognizedEntity]:
    """Recover truncated Chinese names and case numbers using local source context."""
    expanded: list[RecognizedEntity] = []
    for entity in entities:
        start, end, category = entity.start, entity.end, entity.category
        value = text[start:end]
        if category == "PERSON" and end < len(text) and "\u4e00" <= value[-1:] <= "\u9fff":
            nxt = text[end]
            after = text[end + 1] if end + 1 < len(text) else ""
            if "\u4e00" <= nxt <= "\u9fff" and (not after or not ("\u4e00" <= after <= "\u9fff")):
                end += 1
                value = text[start:end]
        if ("民终" in value or "民初" in value) and start > 0:
            window = text[max(0, start - 10):start]
            open_at = max(window.rfind("（"), window.rfind("("), window.rfind("〔"))
            if open_at >= 0:
                start = max(0, start - 10) + open_at
                value = text[start:end]
                category = "CASE_NO"
        if category == "ADDRESS":
            tail = text[end:end + 20]
            extra = ""
            for char in tail:
                if char in "。；;\n":
                    break
                extra += char
            extra = extra.rstrip(" ，,")
            if extra and (any(ch.isdigit() for ch in extra) or extra.startswith("甲")):
                end = end + len(extra)
                value = text[start:end]
        if category == "COMPANY" and "合伙企业" in text[start:start + 36] and "（有限合伙）" in text[start:start + 40]:
            close = text.find("）", start)
            if close >= end:
                end = close + 1
                value = text[start:end]
        expanded.append(RecognizedEntity(value, start, end, category))
    return expanded
