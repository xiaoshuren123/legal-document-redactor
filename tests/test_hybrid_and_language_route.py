# -*- coding: utf-8 -*-

from src.engines.hybrid import cross_validate, lock_format_categories
from src.engines.language_route import split_paragraphs
from src.engines.types import DetectedSpan
from src.platform.models import ModelRuntimeRouter


def test_language_route_sends_chinese_and_english_to_different_slots():
    routes = split_paragraphs("原告张明远起诉。\nThe Buyer shall pay the Seller.")
    assert routes[0].slot_id == "llm:zh-core"
    assert routes[1].slot_id == "llm:en-translate"


def test_hybrid_flags_semantic_disagreement_and_locks_format_category():
    non_llm = [
        DetectedSpan("张明远", 0, 3, "PERSON", ("ner",), 0.9),
        DetectedSpan("13800138000", 4, 15, "CUSTOM", ("rule",), 0.9),
    ]
    llm = [
        DetectedSpan("张明远", 0, 3, "COMPANY", ("local_llm",), 0.8),
    ]
    locked = lock_format_categories(non_llm)
    assert locked[1].category == "PHONE"
    fused = cross_validate(locked, llm)
    person = next(item for item in fused if item.text == "张明远")
    assert person.needs_review is True


def test_dual_slots_are_registered():
    snapshot = ModelRuntimeRouter().snapshot()
    assert "llm:zh-core" in snapshot["logical_slots"]
    assert "llm:en-translate" in snapshot["logical_slots"]
