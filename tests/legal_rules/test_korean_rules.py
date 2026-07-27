# -*- coding: utf-8 -*-

from src.legal_language_rules.rules import recognize_legal_entities


def _pairs(text):
    return {(entity.category, entity.text) for entity in recognize_legal_entities(text, "ko")}


def test_korean_legal_information_fields_are_recognized_as_complete_values():
    text = """대표이사：김민수
회사명：한빛기술 주식회사
소재지：서울특별시 강남구 테헤란로 123
주민등록번호：900101-1234568
여권번호：M12345678
은행명：한빛은행
계좌번호：123-456-789012
휴대전화：010-1234-5678
전화번호：02-1234-5678
계약번호：NDA-2026-01
"""

    assert _pairs(text) == {
        ("PERSON", "김민수"),
        ("COMPANY", "한빛기술 주식회사"),
        ("ADDRESS", "서울특별시 강남구 테헤란로 123"),
        ("ID_CARD", "900101-1234568"),
        ("ID_CARD", "M12345678"),
        ("BANK_NAME", "한빛은행"),
        ("BANK_CARD", "123-456-789012"),
        ("PHONE", "010-1234-5678"),
        ("TEL", "02-1234-5678"),
        ("CONTRACT_NO", "NDA-2026-01"),
    }


def test_korean_rules_leave_money_public_registration_and_ip_information_visible():
    text = """계약금액：금 50,000,000원
사업자등록번호：123-45-67890
법인등록번호：110111-1234567
특허번호：10-1234567
특허명：안전한 데이터 처리 방법
"""

    assert _pairs(text) == set()


def test_korean_company_form_can_precede_the_distinctive_name():
    assert _pairs("회사명：주식회사 한빛기술") == {
        ("COMPANY", "주식회사 한빛기술")
    }
