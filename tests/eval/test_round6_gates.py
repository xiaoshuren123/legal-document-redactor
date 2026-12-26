# -*- coding: utf-8 -*-

import json
from pathlib import Path

from eval_suite.check_split_hygiene import check_pair, verify_lockfile
from eval_suite.invariance_test import entity_swap, perturb
from src.cli import detect_entities as cli_detect
from src.engines.detect import detect_entities
from src.engines.telemetry import drift_snapshot


ROOT = Path(__file__).resolve().parents[2]


def test_eval_and_cli_share_detect_entities():
    assert cli_detect is detect_entities


def test_drift_snapshot_contains_no_span_text():
    text = "被告张三，电话13800138000。"
    report = detect_entities(text, engine="non_llm", require_models=False)
    snap = drift_snapshot(text, report.spans, report.rejected_hallucinations)
    blob = json.dumps(snap, ensure_ascii=False)
    assert "张三" not in blob
    assert "13800138000" not in blob
    assert "redaction_density_per_1k" in snap
    assert report.extras.get("drift")


def test_zh_real_v2_split_hygiene_and_lockfile():
    result = check_pair(
        ROOT / "eval_suite/datasets/zh_real_v2/dev/gold.json",
        ROOT / "eval_suite/datasets/zh_real_v2/blind_test/gold.json",
    )
    assert result["doc_overlap"] == 0
    assert result["entity_overlap"] == 0
    lock = verify_lockfile()
    assert lock["ok"], lock


def test_entity_swap_uses_unseen_names():
    doc = {
        "text": "被告张明远与北京星河科技有限公司签约。",
        "entities": [
            {"text": "张明远", "category": "PERSON"},
            {"text": "北京星河科技有限公司", "category": "COMPANY"},
        ],
    }
    swapped = entity_swap(doc)
    assert "张明远" not in swapped["text"]
    assert "北京星河科技有限公司" not in swapped["text"]
    noisy = perturb("住址：南京市鼓楼区\n中山北路20号\n人民法院")
    assert "中山\n北路" in noisy
    assert "人 民 法 院" in noisy
