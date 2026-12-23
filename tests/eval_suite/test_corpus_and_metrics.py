# -*- coding: utf-8 -*-

from eval_suite.build_corpus import DOCUMENTS, build
from eval_suite.metrics import hallucination_scorecard, match_spans


def test_hard_corpus_contains_zh_en_bilingual_negative_and_long_recital():
    gold = build()
    ids = {item["id"] for item in gold["documents"]}
    assert {"zh_ma_contract", "en_nda", "bilingual_jv", "negative_boilerplate", "zh_long_recital"} <= ids
    long_doc = next(item for item in gold["documents"] if item["id"] == "zh_long_recital")
    assert long_doc["char_count"] > 3000
    assert any(item["language"] == "negative" for item in gold["documents"])
    assert DOCUMENTS["same_surname_people"][2]


def test_metrics_and_hallucination_scorecard_zero_on_perfect_prediction():
    gold = [{"text": "张明", "category": "PERSON"}]
    predicted = [{"text": "张明", "category": "PERSON", "canonical": "张明"}]
    matched = match_spans(predicted, gold)
    assert matched["f1"] == 1.0
    hall = hallucination_scorecard("法定代表人：张明", predicted, gold, mutation_ok=True)
    assert hall["H1_phantom_span_rate"] == 0.0
    assert hall["H2_text_mutation_rate"] == 0.0
    assert hall["H5_false_coreference_rate"] == 0.0
