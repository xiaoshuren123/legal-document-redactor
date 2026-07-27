# -*- coding: utf-8 -*-

import pytest

from src.entity import RecognizedEntity
from src.legal_language_rules import recognize_effective_text


def test_effective_recognition_uses_one_foreign_engine_and_applies_one_policy():
    text = "Contract No.: NDA-2026-01\nAmount: USD 50,000"
    calls = []

    def healthcheck(languages):
        calls.append(("health", tuple(languages)))

    def legacy(provider_text, enabled_categories=None):
        calls.append(("legacy", provider_text, frozenset(enabled_categories)))
        return [RecognizedEntity("50,000", text.index("50,000"), len(text), "MONEY")]

    def ner(provider_text, language):
        calls.append(("ner", language))
        return []

    def legal(provider_text, language):
        calls.append(("legal", language))
        value = "NDA-2026-01"
        start = provider_text.index(value)
        return [RecognizedEntity(value, start, start + len(value), "CONTRACT_NO")]

    result = recognize_effective_text(
        text,
        "en",
        model_healthcheck=healthcheck,
        rule_provider=legacy,
        ner_provider=ner,
        legal_provider=legal,
    )

    assert [(entity.category, entity.text) for entity in result] == [
        ("CONTRACT_NO", "NDA-2026-01")
    ]
    assert ("health", ("en",)) in calls
    assert ("ner", "en") in calls
    assert ("legal", "en") in calls


def test_effective_chinese_recognition_preserves_legacy_call_shape_and_result():
    calls = []
    expected = RecognizedEntity("500万元", 5, 10, "MONEY")

    def legacy(*args, **kwargs):
        calls.append((args, kwargs))
        return [expected]

    result = recognize_effective_text(
        "合同金额为500万元。",
        "zh",
        model_healthcheck=lambda languages: calls.append(("health", tuple(languages))),
        rule_provider=legacy,
        ner_provider=lambda *_args: (_ for _ in ()).throw(AssertionError("中文NER默认关闭")),
        legal_provider=lambda *_args: (_ for _ in ()).throw(AssertionError("中文不得调用外语规则")),
    )

    assert result == (expected,)
    assert (("合同金额为500万元。",), {}) in calls
    assert ("health", ("zh",)) in calls


def test_english_engine_cannot_return_chinese_only_contract_heading():
    heading = "费用与支付"
    result = recognize_effective_text(
        heading,
        "en",
        model_healthcheck=lambda _languages: None,
        rule_provider=lambda _text, enabled_categories=None: [],
        ner_provider=lambda _text, _language: [
            RecognizedEntity(heading, 0, len(heading), "PERSON")
        ],
        legal_provider=lambda _text, _language: [],
    )

    assert result == ()


def test_effective_language_ignores_cross_language_ner_candidates():
    text = "联系人：测试甲。English representative John Example confirms."
    calls = []

    def ner(provider_text, language):
        calls.append(language)
        value = "John Example"
        start = provider_text.index(value)
        return [RecognizedEntity(value, start, start + len(value), "PERSON")]

    result = recognize_effective_text(
        text,
        "zh",
        ner_languages=("zh", "en"),
        model_healthcheck=lambda _languages: None,
        rule_provider=lambda _text: [],
        ner_provider=ner,
        legal_provider=lambda *_args: [],
    )

    assert calls == []
    assert result == ()


@pytest.mark.parametrize(
    ("effective_language", "extra_language"),
    (("en", "ja"), ("ja", "ko"), ("ko", "en")),
)
def test_foreign_document_runs_only_its_effective_language_model(
    effective_language, extra_language
):
    checked = []
    calls = []

    recognize_effective_text(
        "document body",
        effective_language,
        ner_languages=(effective_language, extra_language),
        model_healthcheck=lambda languages: checked.append(tuple(languages)),
        rule_provider=lambda _text, enabled_categories=None: [],
        ner_provider=lambda _text, language: calls.append(language) or [],
        legal_provider=lambda _text, _language: [],
    )

    assert checked == [(effective_language,)]
    assert calls == [effective_language]


def test_precise_legal_field_wins_over_overlapping_cross_line_ner_span():
    text = "Authorized Representative: John Smith\nCompany: Acme Corporation"
    person_start = text.index("John Smith")
    legal_person = RecognizedEntity(
        "John Smith", person_start, person_start + len("John Smith"), "PERSON"
    )
    dirty_text = "John Smith\nCompany"
    dirty_ner = RecognizedEntity(
        dirty_text, person_start, person_start + len(dirty_text), "COMPANY"
    )

    result = recognize_effective_text(
        text,
        "en",
        model_healthcheck=lambda _languages: None,
        rule_provider=lambda _text, enabled_categories=None: [],
        ner_provider=lambda _text, _language: [dirty_ner],
        legal_provider=lambda _text, _language: [legal_person],
    )

    assert result == (legal_person,)


def test_precise_legal_field_wins_over_cross_line_legacy_company_match():
    text = "Authorized Representative: John Smith\nCompany: Acme Corporation"
    person_start = text.index("John Smith")
    legal_person = RecognizedEntity(
        "John Smith", person_start, person_start + len("John Smith"), "PERSON"
    )
    dirty_text = "John Smith\nCompany"
    dirty_legacy = RecognizedEntity(
        dirty_text, person_start, person_start + len(dirty_text), "COMPANY"
    )

    result = recognize_effective_text(
        text,
        "en",
        model_healthcheck=lambda _languages: None,
        rule_provider=lambda _text, enabled_categories=None: [dirty_legacy],
        ner_provider=lambda _text, _language: [],
        legal_provider=lambda _text, _language: [legal_person],
    )

    assert result == (legal_person,)
