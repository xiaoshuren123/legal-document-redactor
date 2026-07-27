# -*- coding: utf-8 -*-

from src.legal_language_rules.rules import recognize_legal_entities


def _pairs(text):
    return {(entity.category, entity.text) for entity in recognize_legal_entities(text, "ja")}


def test_japanese_legal_information_fields_are_recognized_as_complete_values():
    text = """代表取締役：田中太郎
会社名：東京未来技術株式会社
所在地：東京都千代田区大手町1-1-1
マイナンバー：123456789018
旅券番号：TK1234567
銀行名：みらい銀行
口座番号：1234567
携帯電話：090-1234-5678
電話番号：03-1234-5678
契約番号：NDA-2026-01
"""

    assert _pairs(text) == {
        ("PERSON", "田中太郎"),
        ("COMPANY", "東京未来技術株式会社"),
        ("ADDRESS", "東京都千代田区大手町1-1-1"),
        ("ID_CARD", "123456789018"),
        ("ID_CARD", "TK1234567"),
        ("BANK_NAME", "みらい銀行"),
        ("BANK_CARD", "1234567"),
        ("PHONE", "090-1234-5678"),
        ("TEL", "03-1234-5678"),
        ("CONTRACT_NO", "NDA-2026-01"),
    }


def test_japanese_rules_leave_money_public_registration_and_ip_information_visible():
    text = """本契約金額：1億5000万円
法人番号：1234567890123
特許番号：特許第1234567号
特許名称：安全なデータ処理方法
商標番号：第998877号
"""

    assert _pairs(text) == set()


def test_japanese_company_form_can_precede_the_distinctive_name():
    assert _pairs("会社名：株式会社東京未来技術") == {
        ("COMPANY", "株式会社東京未来技術")
    }
