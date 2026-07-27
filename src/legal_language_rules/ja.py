# -*- coding: utf-8 -*-
"""日文法律文书高精度字段规则。"""

import re

from ._shared import digit_count, labeled_entities, labeled_line_pattern


_PERSON = labeled_line_pattern({
    "氏名", "姓名", "担当者", "連絡担当者", "代表者", "代表取締役",
    "代理人", "弁護士", "署名者",
})
_COMPANY = labeled_line_pattern({
    "甲", "乙", "当事者", "委託者", "受託者", "売主", "買主", "貸主",
    "借主", "会社名", "法人名", "事業者名",
})
_ADDRESS = labeled_line_pattern({
    "住所", "所在地", "本店所在地", "登記上の所在地", "通知先住所",
    "送達場所", "居所",
})
_MY_NUMBER = labeled_line_pattern({"マイナンバー", "個人番号"})
_PASSPORT = labeled_line_pattern({"旅券番号", "パスポート番号"})
_RESIDENCE_CARD = labeled_line_pattern({"在留カード番号", "運転免許証番号"})
_BANK_NAME = labeled_line_pattern({
    "金融機関名", "銀行名", "取引銀行", "振込先銀行", "支店名",
})
_ACCOUNT = labeled_line_pattern({
    "口座番号", "銀行口座", "預金口座", "銀行コード", "支店コード",
    "SWIFT", "BIC",
})
_MOBILE = labeled_line_pattern({"携帯電話", "携帯番号"})
_TELEPHONE = labeled_line_pattern({"電話番号", "TEL", "FAX", "連絡先"})
_CONTRACT = labeled_line_pattern({
    "契約番号", "契約書番号", "契約No.", "文書番号", "管理番号",
})

_NAME_VALUE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff々〆ヶ・\s]{2,20}$")
_NAME_PLACEHOLDERS = {"未定", "不明", "なし", "同上", "代表取締役", "担当者"}
_COMPANY_FORM = re.compile(
    r"^(?:(?:株式会社|合同会社|有限会社|一般社団法人|一般財団法人|医療法人|"
    r"学校法人|社会福祉法人|特定非営利活動法人).{2,}|.{2,}(?:株式会社|"
    r"合同会社|有限会社|一般社団法人|一般財団法人|医療法人|学校法人|"
    r"社会福祉法人|特定非営利活動法人))$"
)
_PUBLIC_INSTITUTION = re.compile(r"(?:裁判所|省|庁|市役所|委員会|仲裁機関)$")
_ADDRESS_EVIDENCE = re.compile(
    r"(?:都|道|府|県|市|区|町|村|丁目|番地?|号|大字|字)"
)
_BANK_WORD = re.compile(r"(?:銀行|信用金庫|信用組合|農業協同組合|支店)$")
_CONTRACT_VALUE = re.compile(r"(?=.*[A-Za-z])[A-Za-z0-9][A-Za-z0-9_\-/]{2,39}$")


def _valid_my_number(value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    if len(digits) != 12:
        return False
    total = 0
    for position, digit in enumerate(reversed(digits[:11]), 1):
        weight = position + 1 if position <= 6 else position - 5
        total += int(digit) * weight
    remainder = total % 11
    expected = 0 if remainder <= 1 else 11 - remainder
    return int(digits[-1]) == expected


def _valid_phone(value: str) -> bool:
    return bool(re.fullmatch(r"0\d{1,4}-?\d{1,4}-?\d{3,4}", value)) and 9 <= digit_count(value) <= 11


def recognize(text: str):
    entities = []
    entities += labeled_entities(
        text,
        _PERSON,
        "PERSON",
        lambda v: v not in _NAME_PLACEHOLDERS and bool(_NAME_VALUE.fullmatch(v)),
    )
    entities += labeled_entities(
        text,
        _COMPANY,
        "COMPANY",
        lambda v: bool(_COMPANY_FORM.fullmatch(v)) and not _PUBLIC_INSTITUTION.search(v),
    )
    entities += labeled_entities(
        text,
        _ADDRESS,
        "ADDRESS",
        lambda v: 4 <= len(v) <= 160 and bool(_ADDRESS_EVIDENCE.search(v)),
    )
    entities += labeled_entities(text, _MY_NUMBER, "ID_CARD", _valid_my_number)
    entities += labeled_entities(
        text, _PASSPORT, "ID_CARD", lambda v: bool(re.fullmatch(r"[A-Z]{2}\d{7}", v))
    )
    entities += labeled_entities(
        text,
        _RESIDENCE_CARD,
        "ID_CARD",
        lambda v: bool(re.fullmatch(r"[A-Za-z0-9\-]{6,16}", v)),
    )
    entities += labeled_entities(text, _BANK_NAME, "BANK_NAME", lambda v: bool(_BANK_WORD.search(v)))
    entities += labeled_entities(
        text,
        _ACCOUNT,
        "BANK_CARD",
        lambda v: bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 \-]{4,33}", v)),
    )
    entities += labeled_entities(text, _MOBILE, "PHONE", _valid_phone)
    entities += labeled_entities(text, _TELEPHONE, "TEL", _valid_phone)
    entities += labeled_entities(text, _CONTRACT, "CONTRACT_NO", lambda v: bool(_CONTRACT_VALUE.fullmatch(v)))
    return tuple(entities)
