# -*- coding: utf-8 -*-

from src.legal_language_rules.rules import recognize_legal_entities


def _pairs(text):
    return {(entity.category, entity.text) for entity in recognize_legal_entities(text, "en")}


def test_english_legal_information_fields_are_recognized_as_complete_values():
    text = """Authorized Representative: John A. Smith
Company: Acme Legal Services LLC
Registered Address: 1200 Market Street, Wilmington, Delaware 19801
Passport No.: X12345678
Bank Name: First National Bank
Account No.: 001234567890
SWIFT: BOFAUS3N
Mobile: +1 (202) 555-0187
Telephone: +1 212 555 0199
Contract No.: NDA-2026-01
"""

    assert _pairs(text) == {
        ("PERSON", "John A. Smith"),
        ("COMPANY", "Acme Legal Services LLC"),
        ("ADDRESS", "1200 Market Street, Wilmington, Delaware 19801"),
        ("ID_CARD", "X12345678"),
        ("BANK_NAME", "First National Bank"),
        ("BANK_CARD", "001234567890"),
        ("BANK_CARD", "BOFAUS3N"),
        ("PHONE", "+1 (202) 555-0187"),
        ("TEL", "+1 212 555 0199"),
        ("CONTRACT_NO", "NDA-2026-01"),
    }


def test_english_rules_leave_amounts_public_registration_and_ip_information_visible():
    text = """Amount: USD 50,000
Company Number: 12345678
EIN: 12-3456789
Patent No.: US1234567
Patent Name: Secure Data Processing Method
Trademark No.: 998877
"""

    assert _pairs(text) == set()


def test_english_rules_support_semicolon_separated_party_fields_on_one_line():
    text = "Buyer: Acme Corporation; Seller: Beta Industries Ltd."
    assert _pairs(text) == {
        ("COMPANY", "Acme Corporation"),
        ("COMPANY", "Beta Industries Ltd."),
    }
