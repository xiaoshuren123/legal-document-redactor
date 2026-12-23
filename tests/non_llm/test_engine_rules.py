# -*- coding: utf-8 -*-

from src.engine.chunking import iter_windows
from src.engine.coreference import extract_alias_clusters
from src.engine.dictionaries import DictionaryStore
from src.engine.english_rules import recognize_english_fields
from src.engine.english_triggers import ENGLISH_ROLE_TRIGGERS, recognize_english_triggers
from src.engine.pipeline import recognize_text
from src.engine.recognizer import StubRecognizer
from src.engine.types import RecognitionCandidate
from src.recognizers import _ROLE_TITLES


def test_sliding_windows_cover_the_tail_of_long_paragraphs():
    text = "甲" * 900 + "原告张明远"
    windows = iter_windows(text, window_size=420, overlap=80)
    assert windows[0].start == 0
    assert windows[-1].end == len(text)
    covered = [False] * len(text)
    for window in windows:
        for index in range(window.start, window.end):
            covered[index] = True
    assert all(covered)


def test_chinese_legal_role_triggers_remain_at_least_87():
    assert len(_ROLE_TITLES) >= 87


def test_english_legal_role_triggers_cover_core_court_and_contract_roles():
    for role in ("Plaintiff", "Defendant", "Licensor", "Licensee", "Guarantor", "Counsel", "Witness"):
        assert role in ENGLISH_ROLE_TRIGGERS
    text = "Plaintiff: John Smith\nDefendant: Acme Holdings Ltd.\nGuarantor: Jane Roe"
    hits = {(item.category, item.text) for item in recognize_english_triggers(text)}
    assert ("PERSON", "John Smith") in hits
    assert ("COMPANY", "Acme Holdings Ltd.") in hits
    assert ("PERSON", "Jane Roe") in hits


def test_english_checksum_rules_detect_ssn_ein_and_case_numbers():
    text = "SSN 123-45-6789 EIN 12-3456789 Case No.: 1:26-cv-00123"
    hits = {(item.category, item.text) for item in recognize_english_fields(text)}
    assert ("ID_CARD", "123-45-6789") in hits
    assert ("USCC", "12-3456789") in hits
    assert any(category == "CONTRACT_NO" for category, _ in hits)


def test_alias_coreference_links_chinese_and_english_abbreviations():
    zh = extract_alias_clusters("北京星河科技有限公司（以下简称‘星河科技’）签署本合同。")
    assert any("星河科技" in cluster.members and "北京星河科技有限公司" in cluster.members for cluster in zh)
    en = extract_alias_clusters('Acme Holdings Ltd. ("Acme") shall indemnify the Licensee.')
    assert any("Acme" in cluster.members for cluster in en)


def test_pipeline_distinguishes_rule_and_model_hits_and_honors_whitelist():
    stub = StubRecognizer(
        (
            RecognitionCandidate("Jane Roe", 0, 8, "PERSON", "model", ("model:stub",), 0.99),
        )
    )
    store = DictionaryStore()
    store.add_whitelist(["公开法院"])
    store.add_blacklist(["内部代号X"], "CUSTOM")
    text = "Plaintiff Jane Roe 公开法院 内部代号X 邮箱 jane.roe@example.com"
    hits = recognize_text(text, recognizer=stub, dictionaries=store, require_model=True)
    origins = {item.origin for item in hits}
    assert "rule" in origins
    assert "model" in origins or any(item.text == "Jane Roe" for item in hits)
    assert all(item.text != "公开法院" for item in hits)
    assert any(item.text == "内部代号X" for item in hits)
    assert any(item.category == "EMAIL" for item in hits)
