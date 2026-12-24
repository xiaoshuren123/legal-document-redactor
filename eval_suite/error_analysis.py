# -*- coding: utf-8 -*-
"""Error taxonomy on tuning splits only: TAB validation/train and ZH dev.

Never reads TAB test or ZH blind_test.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path
import re

from src.engines.detect import detect_entities

from .fetch_tab import load_unique_docs
from .metrics import _canon, match_overlap, match_spans
from .run_public_benchmark import _expand_gold_occurrences

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"

_DATE = re.compile(
    r"\b(?:\d{1,2}\s+)?(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+\d{2,4}\b"
    r"|\b\d{4}\b",
    re.IGNORECASE,
)
_AGE = re.compile(r"\b\d{1,3}\s*(?:years?\s*old|year-old)\b", re.IGNORECASE)
_APPNO = re.compile(r"\b\d{2,5}/\d{2}\b")
_MONEY = re.compile(r"(?:USD|EUR|GBP|TRL|\$|€|£)\s?\d|\d[\d,]*(?:\.\d+)?\s*(?:liras|dollars|euros)", re.IGNORECASE)


def _overlap(a: dict, b: dict) -> bool:
    return a["start"] < b["end"] and b["start"] < a["end"]


def classify_tab_fn(item: dict) -> str:
    kind = item.get("entity_type") or ""
    text = item.get("text") or ""
    if kind == "DATETIME" or _DATE.search(text):
        return "dates"
    if kind == "CODE" or _APPNO.search(text):
        return "case_or_application_numbers"
    if kind == "QUANTITY" or _MONEY.search(text) or _AGE.search(text):
        if _AGE.search(text) or "year" in text.lower():
            return "ages_or_durations"
        return "quantities_or_money"
    if kind == "DEM":
        return "demographic_quasi_identifiers"
    if kind == "LOC":
        return "locations"
    if kind == "ORG":
        return "organizations"
    if kind == "PERSON":
        if text.lower().startswith(("mr ", "mrs ", "ms ", "miss ")):
            return "person_with_title"
        if " " not in text.strip():
            return "surname_or_single_token_person"
        return "person_names"
    if kind == "MISC":
        return "misc_quasi_identifiers"
    return "other"


def classify_tab_fp(pred: dict, no_mask: list[dict]) -> str:
    text = pred.get("text") or ""
    for item in no_mask:
        if _canon(item["text"]) == _canon(text) or (
            "start" in pred and _overlap(pred, item)
        ):
            kind = item.get("entity_type") or "NO_MASK"
            if kind == "ORG":
                return "no_mask_org_or_public_body"
            if kind == "LOC":
                return "no_mask_location"
            if kind == "PERSON":
                return "no_mask_person_or_role"
            if kind == "DEM":
                return "no_mask_demographic"
            return "no_mask_other"
    if pred.get("category") in {"DATE", "MONEY"}:
        return "date_or_money_not_in_mask_gold"
    if pred.get("category") in {"COMPANY", "ORG"}:
        return "org_false_positive"
    if pred.get("category") == "PERSON":
        return "person_false_positive"
    if pred.get("category") == "ADDRESS":
        return "location_false_positive"
    return "other_false_positive"


def analyze_tab(docs: list[dict]) -> dict:
    old_rows = []
    new_rows = []
    fn_tax = Counter()
    fp_tax = Counter()
    fn_examples = defaultdict(list)
    fp_examples = defaultdict(list)
    for index, doc in enumerate(docs, start=1):
        report = detect_entities(doc["text"], engine="non_llm", require_models=True)
        predicted = [span.to_dict() for span in report.spans]
        # Old evaluator path used by the previous report.
        old_gold = _expand_gold_occurrences(doc["text"], doc.get("entities") or [])
        old = match_spans(predicted, old_gold)
        # Corrected: annotated offsets, no text re-expansion, overlap credit.
        gold = list(doc.get("entities") or [])
        new = match_overlap(predicted, gold)
        old_rows.append(old)
        new_rows.append(new)
        for item in new["unmatched_gold"]:
            label = classify_tab_fn(item)
            fn_tax[label] += 1
            if len(fn_examples[label]) < 8:
                fn_examples[label].append(item["text"])
        for item in new["false_positives"]:
            label = classify_tab_fp(item, doc.get("no_mask") or [])
            fp_tax[label] += 1
            if len(fp_examples[label]) < 8:
                fp_examples[label].append(item.get("text"))
        if index == 1 or index % 20 == 0 or index == len(docs):
            print(f"[tab-dev] {index}/{len(docs)} oldR={old['recall']:.3f} newR={new['recall']:.3f}", flush=True)

    def avg(rows, key):
        return sum(row[key] for row in rows) / len(rows) if rows else 0.0

    return {
        "documents": len(docs),
        "old_text_match": {
            "precision": avg(old_rows, "precision"),
            "recall": avg(old_rows, "recall"),
            "f1": avg(old_rows, "f1"),
            "leakage_rate": 1.0 - avg(old_rows, "recall"),
        },
        "corrected_overlap": {
            "precision": avg(new_rows, "precision"),
            "recall": avg(new_rows, "recall"),
            "f1": avg(new_rows, "f1"),
            "leakage_rate": 1.0 - avg(new_rows, "recall"),
        },
        "fn_taxonomy": dict(fn_tax.most_common()),
        "fp_taxonomy": dict(fp_tax.most_common()),
        "fn_examples": dict(fn_examples),
        "fp_examples": dict(fp_examples),
    }


def analyze_zh_dev() -> dict:
    docs = json.loads((ROOT / "datasets" / "dev" / "gold.json").read_text(encoding="utf-8"))
    fp_cat = Counter()
    fp_text = Counter()
    fn_cat = Counter()
    recalls = []
    precisions = []
    for doc in docs:
        report = detect_entities(doc["text"], engine="non_llm", require_models=True)
        predicted = [span.to_dict() for span in report.spans]
        gold = _expand_gold_occurrences(doc["text"], doc["entities"])
        matched = match_spans(predicted, gold)
        recalls.append(matched["recall"])
        precisions.append(matched["precision"])
        for item in matched["false_positives"]:
            fp_cat[item.get("category") or "UNK"] += 1
            fp_text[item.get("text") or ""] += 1
        for item in matched["unmatched_gold"]:
            fn_cat[item.get("category") or "UNK"] += 1
    return {
        "documents": len(docs),
        "precision": sum(precisions) / len(precisions),
        "recall": sum(recalls) / len(recalls),
        "fp_by_category": dict(fp_cat.most_common()),
        "fp_top_texts": fp_text.most_common(20),
        "fn_by_category": dict(fn_cat),
    }


def main() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    tab_dev = load_unique_docs("dev")
    result = {
        "tab_dev": analyze_tab(tab_dev),
        "zh_dev": analyze_zh_dev(),
        "tuning_policy": "TAB validation + ZH dev only. TAB test and ZH blind_test were not read.",
    }
    (OUT / "error_analysis_dev.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "tab_dev_old": result["tab_dev"]["old_text_match"],
        "tab_dev_corrected": result["tab_dev"]["corrected_overlap"],
        "fn": result["tab_dev"]["fn_taxonomy"],
        "fp": result["tab_dev"]["fp_taxonomy"],
        "zh_dev": {k: result["zh_dev"][k] for k in ("precision", "recall", "fp_by_category", "fn_by_category")},
        "zh_fp_texts": result["zh_dev"]["fp_top_texts"][:12],
    }, ensure_ascii=False, indent=2))
    return result


if __name__ == "__main__":
    main()
