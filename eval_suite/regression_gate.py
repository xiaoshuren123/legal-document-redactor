# -*- coding: utf-8 -*-
"""Cross-domain regression gate. Thresholds are Round 4/5 floors with a small tolerance."""

from __future__ import annotations

import json
from pathlib import Path

from src.engines.detect import detect_entities

from .fetch_tab import load_unique_docs
from .metrics import match_overlap, match_spans

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"

# Floors are intentionally below the Round 4 TAB numbers by a small tolerance,
# and require ZH recall to stay at the locked zero-leakage bar where it already held.
GATES = {
    "tab_overlap_recall_min": 0.768,
    "tab_over_redaction_max": 0.420,
    "zh_synth_v2_recall_min": 0.999,
    "bilingual_recall_min": 0.999,
    "negative_max_spans": 0,
}


def _avg(rows, key):
    return sum(row[key] for row in rows) / len(rows) if rows else 0.0


def _score_zh(docs, overlap=False):
    rows = []
    for doc in docs:
        report = detect_entities(doc["text"], engine="non_llm", require_models=True)
        predicted = [span.to_dict() for span in report.spans]
        matched = match_overlap(predicted, doc["entities"]) if overlap else match_spans(predicted, doc["entities"])
        rows.append({"precision": matched["precision"], "recall": matched["recall"]})
    return {"precision": _avg(rows, "precision"), "recall": _avg(rows, "recall"), "documents": len(rows)}


def run(*, tab_limit: int | None = None) -> dict:
    tab_docs = load_unique_docs("dev", limit=tab_limit)
    tab = _score_zh(tab_docs, overlap=True)
    synth = json.loads((ROOT / "datasets" / "zh_synth_v2" / "dev" / "gold.json").read_text(encoding="utf-8"))
    zh = _score_zh(synth[:8])
    bilingual_docs = [doc for doc in synth if doc.get("language") == "bilingual"][:4]
    bilingual = _score_zh(bilingual_docs)
    negative = "根据《中华人民共和国民法典》第五百零九条，北京市第一中级人民法院认为原告与被告应当遵循诚信原则。"
    negative_spans = len(detect_entities(negative, engine="non_llm", require_models=True).spans)
    failures = []
    if tab["recall"] < GATES["tab_overlap_recall_min"]:
        failures.append(f"TAB validation overlap recall {tab['recall']:.3f} < {GATES['tab_overlap_recall_min']}")
    if (1 - tab["precision"]) > GATES["tab_over_redaction_max"]:
        failures.append(f"TAB validation over-redaction {1 - tab['precision']:.3f} > {GATES['tab_over_redaction_max']}")
    if zh["recall"] < GATES["zh_synth_v2_recall_min"]:
        failures.append(f"ZH synth recall {zh['recall']:.3f}")
    if bilingual["recall"] < GATES["bilingual_recall_min"]:
        failures.append(f"bilingual recall {bilingual['recall']:.3f}")
    if negative_spans > GATES["negative_max_spans"]:
        failures.append(f"negative control spans {negative_spans}")
    result = {
        "ok": not failures,
        "failures": failures,
        "tab_validation": tab,
        "zh_synth_v2_dev_sample": zh,
        "bilingual_dev_sample": bilingual,
        "negative_spans": negative_spans,
        "gates": GATES,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "regression_gate.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    payload = run(tab_limit=8)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(0 if payload["ok"] else 1)
