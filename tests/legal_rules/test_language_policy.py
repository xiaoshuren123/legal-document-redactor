# -*- coding: utf-8 -*-

import pytest

from src.entity import RecognizedEntity
from src.legal_language_rules import (
    AmbiguousLanguageError,
    collect_tagged_entities,
    resolve_effective_language,
)
from src.recognizers import recognize as recognize_rules


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("本合同由双方于今日签署。", "zh"),
        ("This agreement is made between the Buyer and the Seller.", "en"),
        ("本契約は当事者間で締結されるものとします。", "ja"),
        ("본 계약은 당사자 사이에 체결됩니다.", "ko"),
    ],
)
def test_auto_language_selects_one_document_language(text, expected):
    assert resolve_effective_language(text, "auto") == expected


def test_manual_language_selection_takes_priority():
    assert resolve_effective_language("This is English text.", "ja") == "ja"


def test_auto_language_rejects_balanced_chinese_english_document():
    text = (
        "本合同约定双方的权利义务及争议解决方式。" * 24
        + " This agreement defines the rights and obligations of both parties. " * 8
    )
    with pytest.raises(AmbiguousLanguageError):
        resolve_effective_language(text, "auto")


def test_auto_japanese_is_not_confused_by_one_email_address():
    text = "本契約は当事者間で締結されます。メール：tanaka@tokyo-tech.co.jp"
    assert resolve_effective_language(text, "auto") == "ja"


@pytest.mark.parametrize("fragment", ["の", "가나다라"])
def test_auto_chinese_ignores_fewer_than_five_incidental_foreign_characters(fragment):
    text = "本合同约定双方权利义务和争议解决方式。" * 10 + fragment
    assert resolve_effective_language(text, "auto") == "zh"


def test_foreign_policy_excludes_money_and_public_registration_categories():
    text = "Contract No.: NDA-2026-01; Amount: USD 50,000; Patent No.: US1234567"
    legacy = [
        RecognizedEntity("NDA-2026-01", 14, 25, "CONTRACT_NO"),
        RecognizedEntity("50,000", 39, 45, "MONEY"),
        RecognizedEntity("US1234567", 58, 67, "PATENT"),
    ]

    def legacy_provider(provider_text, enabled_categories=None):
        assert provider_text == text
        return legacy

    tagged = collect_tagged_entities(
        text,
        "en",
        rule_provider=legacy_provider,
        ner_provider=lambda _text, _language: [],
        legal_provider=lambda _text, _language: [],
    )

    assert {(entity.category, entity.text) for entity, _source in tagged} == {
        ("CONTRACT_NO", "NDA-2026-01")
    }


def test_chinese_path_calls_legacy_rules_without_foreign_category_filter():
    calls = []
    expected = RecognizedEntity("500万元", 5, 10, "MONEY")

    def legacy_provider(*args, **kwargs):
        calls.append((args, kwargs))
        return [expected]

    tagged = collect_tagged_entities(
        "合同金额为500万元。",
        "zh",
        rule_provider=legacy_provider,
        ner_provider=lambda _text, _language: [],
        legal_provider=lambda _text, _language: pytest.fail("中文不得调用外语规则"),
    )

    assert calls == [(('合同金额为500万元。',), {})]
    assert tagged == ((expected, "rule:legacy"),)


@pytest.mark.parametrize(
    ("language", "name"),
    [
        ("en", "United States District Court"),
        ("ja", "東京地方裁判所"),
        ("ko", "대한상사중재원"),
    ],
)
def test_public_legal_institutions_are_not_masked_as_foreign_companies(language, name):
    tagged = collect_tagged_entities(
        name,
        language,
        rule_provider=lambda _text, enabled_categories=None: [],
        ner_provider=lambda _text, _language: [
            RecognizedEntity(name, 0, len(name), "COMPANY")
        ],
        legal_provider=lambda _text, _language: [],
    )

    assert tagged == ()


@pytest.mark.parametrize(
    ("language", "text"),
    [
        ("en", "Amount: USD 1234567890123456"),
        ("en", "Section 1 - Amount: USD 1234567890123456"),
        ("en", "Clause 2 Company Number: 1234567890123456"),
        ("ja", "法人番号：1234567890123456"),
        ("ko", "사업자등록번호：1234567890123456"),
    ],
)
def test_preserved_labeled_numbers_cannot_fall_back_to_bank_account(language, text):
    tagged = collect_tagged_entities(
        text,
        language,
        rule_provider=recognize_rules,
        ner_provider=lambda _text, _language: [],
        legal_provider=lambda _text, _language: [],
    )

    assert tagged == ()
