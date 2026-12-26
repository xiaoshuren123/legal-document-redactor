# -*- coding: utf-8 -*-

from eval_suite.build_zh_corpus_v2 import build_doc
from eval_suite.metrics import coreference_score
from src.engines.detect import detect_entities


def test_v2_gold_includes_alias_acronym_guarantor_and_cluster_ids():
    doc = build_doc(0)
    texts = {item["text"] for item in doc["entities"]}
    assert "星河科技" in texts
    assert "XH" in texts
    assert "澄湾数据" in texts
    assert "CW" in texts
    assert any(item["cluster_id"] == "guarantor" for item in doc["entities"])
    assert any(item["text"] == "XH Holdings Ltd" and item["cluster_id"] == "party_a" for item in doc["entities"])
    # Repeated person mentions are all annotated.
    assert sum(1 for item in doc["entities"] if item["text"] == "张明远") >= 2


def test_mid_word_party_fragment_is_rejected():
    text = (
        "原告/甲方：深圳前海云启投资有限公司（以下简称“云启投资”，英文缩写 YQ）\n"
        "合同编号：HT-2026-0105\n"
        "联系电话：1 3 8 0 0 0 0 0 1 0 5\n"
        "Party A: YQ Holdings Ltd. (\"YQ\")\n"
    )
    report = detect_entities(text, engine="non_llm", require_models=True)
    assert all(span.text != "y A" for span in report.spans)
    assert any(span.text == "YQ" for span in report.spans)


def test_defined_party_forms_share_one_canonical():
    doc = build_doc(0)
    report = detect_entities(doc["text"], engine="non_llm", require_models=True)
    predicted = [span.to_dict() for span in report.spans]
    score = coreference_score(predicted, doc["entities"])
    party_forms = [span for span in report.spans if span.text in {"北京星河科技有限公司", "星河科技", "XH", "XH Holdings Ltd"}]
    assert party_forms
    assert len({span.canonical for span in party_forms}) == 1
    assert score["H5_merge_errors"] == 0
