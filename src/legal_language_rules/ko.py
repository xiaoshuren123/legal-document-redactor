# -*- coding: utf-8 -*-
"""韩文法律文书高精度字段规则。"""

from datetime import date
import re

from ._shared import digit_count, labeled_entities, labeled_line_pattern


_PERSON = labeled_line_pattern({
    "성명", "이름", "담당자", "연락 담당자", "대표자", "대표이사",
    "대리인", "변호사", "서명자",
})
_COMPANY = labeled_line_pattern({
    "갑", "을", "당사자", "매도인", "매수인", "위탁자", "수탁자",
    "공급자", "고객", "회사명", "법인명", "사업자명",
})
_ADDRESS = labeled_line_pattern({
    "주소", "소재지", "본점 소재지", "등록 주소", "통지 주소", "송달 장소",
    "거주지",
})
_RRN = labeled_line_pattern({"주민등록번호", "외국인등록번호"})
_PASSPORT = labeled_line_pattern({"여권번호", "운전면허번호"})
_BANK_NAME = labeled_line_pattern({
    "은행명", "금융기관명", "거래은행", "입금은행", "지점명",
})
_ACCOUNT = labeled_line_pattern({
    "계좌번호", "은행 계좌", "입금 계좌", "은행코드", "지점 코드", "SWIFT", "BIC",
})
_MOBILE = labeled_line_pattern({"휴대전화", "휴대폰", "휴대폰번호"})
_TELEPHONE = labeled_line_pattern({"전화번호", "연락처", "TEL", "FAX"})
_CONTRACT = labeled_line_pattern({"계약번호", "계약서 번호", "문서번호", "관리번호"})

_NAME_VALUE = re.compile(r"[\uac00-\ud7af]{2,5}$")
_NAME_PLACEHOLDERS = {"미정", "없음", "불명", "동일", "대표이사", "담당자"}
_COMPANY_FORM = re.compile(
    r"^(?:(?:주식회사|유한회사|유한책임회사|합자회사|합명회사|사단법인|"
    r"재단법인)\s*.{2,}|.{2,}\s*(?:주식회사|유한회사|유한책임회사|합자회사|"
    r"합명회사|사단법인|재단법인))$"
)
_PUBLIC_INSTITUTION = re.compile(r"(?:법원|정부|위원회|지방자치단체|중재원)$")
_ADDRESS_EVIDENCE = re.compile(
    r"(?:특별시|광역시|특별자치시|특별자치도|도|시|군|구|로|길|동|번지)"
)
_BANK_WORD = re.compile(r"(?:은행|저축은행|신용협동조합|새마을금고|지점)$")
_CONTRACT_VALUE = re.compile(r"(?=.*[A-Za-z])[A-Za-z0-9][A-Za-z0-9_\-/]{2,39}$")


def _valid_rrn(value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    if len(digits) != 13 or digits[6] not in "12345678":
        return False
    century = 1900 if digits[6] in "1256" else 2000
    try:
        date(century + int(digits[:2]), int(digits[2:4]), int(digits[4:6]))
    except ValueError:
        return False
    weights = (2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5)
    expected = (11 - sum(int(digit) * weight for digit, weight in zip(digits[:12], weights)) % 11) % 10
    return int(digits[-1]) == expected


def _valid_phone(value: str) -> bool:
    return bool(re.fullmatch(r"0\d{1,2}-?\d{3,4}-?\d{4}", value)) and 9 <= digit_count(value) <= 11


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
    entities += labeled_entities(text, _RRN, "ID_CARD", _valid_rrn)
    entities += labeled_entities(
        text, _PASSPORT, "ID_CARD", lambda v: bool(re.fullmatch(r"[A-Z][0-9]{8}", v))
    )
    entities += labeled_entities(text, _BANK_NAME, "BANK_NAME", lambda v: bool(_BANK_WORD.search(v)))
    entities += labeled_entities(
        text,
        _ACCOUNT,
        "BANK_CARD",
        lambda v: bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 \-]{5,33}", v)),
    )
    entities += labeled_entities(text, _MOBILE, "PHONE", _valid_phone)
    entities += labeled_entities(text, _TELEPHONE, "TEL", _valid_phone)
    entities += labeled_entities(text, _CONTRACT, "CONTRACT_NO", lambda v: bool(_CONTRACT_VALUE.fullmatch(v)))
    return tuple(entities)
