# -*- coding: utf-8 -*-

from src.engines.detect import detect_entities
from src.guardrails.negative import is_protected_span
from eval_suite.metrics import match_spans
from eval_suite.run_public_benchmark import _expand_gold_occurrences
from eval_suite.zh_gold import corrected_zh_gold


SAMPLE = (
    "北京市第一中级人民法院\n"
    "买卖合同\n"
    "原告/甲方：北京星河科技有限公司（以下简称“星河科技”，英文缩写 XH）\n"
    "法定代表人：张明远\n"
    "被告/乙方：上海澄湾数据服务有限公司（以下简称“澄湾数据”）\n"
    "保证人：周敏\n"
    "根据《中华人民共和国民法典》第五百零九条，当事人应当遵循诚信原则。\n"
    "Party A: XH Holdings Ltd. (\"XH\")\n"
)


def test_public_court_statute_and_roles_are_not_masked():
    report = detect_entities(SAMPLE, engine="non_llm", require_models=True)
    texts = {span.text for span in report.spans}
    assert "北京市第一中级人民法院" not in texts
    assert "《中华人民共和国民法典》" not in texts
    assert "原告" not in texts
    assert "被告" not in texts
    assert is_protected_span("法定代表人")


def test_party_aliases_guarantor_and_acronym_stay_masked():
    report = detect_entities(SAMPLE, engine="non_llm", require_models=True)
    texts = {span.text for span in report.spans}
    assert "澄湾数据" in texts
    assert "周敏" in texts
    assert "XH" in texts
    assert "星河科技" in texts


def test_corrected_zh_scorer_credits_document_defined_parties():
    locked_gold = [
        {"text": "北京星河科技有限公司", "category": "COMPANY"},
        {"text": "星河科技", "category": "COMPANY"},
        {"text": "上海澄湾数据服务有限公司", "category": "COMPANY"},
        {"text": "张明远", "category": "PERSON"},
    ]
    report = detect_entities(SAMPLE, engine="non_llm", require_models=True)
    predicted = [span.to_dict() for span in report.spans]
    old = match_spans(predicted, _expand_gold_occurrences(SAMPLE, locked_gold))
    corrected_gold = corrected_zh_gold(SAMPLE, locked_gold)
    new = match_spans(predicted, _expand_gold_occurrences(SAMPLE, corrected_gold))
    assert old["precision"] < 1.0
    assert new["recall"] == 1.0
    assert new["precision"] > old["precision"]
    credited = {item["text"] for item in corrected_gold}
    assert {"澄湾数据", "周敏", "XH", "XH Holdings Ltd"} <= credited
