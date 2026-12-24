# -*- coding: utf-8 -*-
"""Honest public + blind benchmark runner. Never tunes on TAB test or ZH blind_test."""

from __future__ import annotations

import json
from pathlib import Path
import time

from src.engines.detect import detect_entities
from src.guardrails.mutation import verify_no_unrelated_mutation

from .build_zh_corpus import build as build_zh
from .fetch_cuad import fetch as fetch_cuad
from .fetch_tab import load_unique_docs
from .metrics import hallucination_scorecard, match_overlap, match_spans

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"


def _apply_spans(text: str, spans) -> str:
    pieces = []
    cursor = 0
    for span in sorted(spans, key=lambda item: item.start):
        pieces.append(text[cursor:span.start])
        pieces.append("█" * max(1, span.end - span.start))
        cursor = span.end
    pieces.append(text[cursor:])
    return "".join(pieces)


def _expand_gold_occurrences(text: str, gold: list[dict]) -> list[dict]:
    expanded = []
    seen = set()
    longer = sorted({item["text"] for item in gold}, key=len, reverse=True)
    for item in gold:
        needle = item["text"]
        start = 0
        found = False
        while needle:
            index = text.find(needle, start)
            if index < 0:
                break
            end = index + len(needle)
            contained = False
            for other in longer:
                if other == needle or needle not in other:
                    continue
                other_at = text.find(other)
                while other_at >= 0:
                    if other_at <= index and end <= other_at + len(other):
                        contained = True
                        break
                    other_at = text.find(other, other_at + 1)
                if contained:
                    break
            key = (index, end, needle)
            if not contained and key not in seen:
                expanded.append({**item, "start": index, "end": end})
                seen.add(key)
            found = True
            start = index + 1
        if not found:
            expanded.append(item)
    return expanded


def _score_docs(docs: list[dict], engine: str, *, require_models: bool) -> dict:
    rows = []
    started = time.perf_counter()
    for index, doc in enumerate(docs, start=1):
        report = detect_entities(doc["text"], engine=engine, require_models=require_models)
        predicted = [span.to_dict() for span in report.spans]
        if doc.get("source") == "TAB":
            # TAB gold already has annotator offsets. Do not re-find surfaces.
            gold = list(doc.get("entities") or [])
            matched = match_spans(predicted, gold)
            corrected = match_overlap(predicted, gold)
        else:
            gold = _expand_gold_occurrences(doc["text"], doc.get("entities") or [])
            matched = match_spans(predicted, gold)
            if doc.get("language") in {"zh", "bilingual"} or str(doc.get("id", "")).startswith("zh_"):
                from .zh_gold import corrected_zh_gold

                corrected_gold = _expand_gold_occurrences(
                    doc["text"], corrected_zh_gold(doc["text"], doc.get("entities") or [])
                )
                corrected = match_spans(predicted, corrected_gold)
            else:
                corrected = matched
        ordered = sorted(report.spans, key=lambda item: item.start)
        replacements = ["█" * max(1, span.end - span.start) for span in ordered]
        redacted = _apply_spans(doc["text"], ordered)
        mutation = verify_no_unrelated_mutation(
            doc["text"],
            redacted,
            [(span.start, span.end) for span in ordered],
            replacements,
        )
        mutation_ok = mutation.ok
        if index == 1 or index % 10 == 0 or index == len(docs):
            print(f"[{engine}] {index}/{len(docs)} {doc['id']} recall={matched['recall']:.3f}", flush=True)
        protected = list(doc.get("negative_protected") or [])
        for item in doc.get("no_mask") or []:
            protected.append(item["text"])
        card = hallucination_scorecard(
            doc["text"],
            predicted,
            gold,
            rejected=list(report.rejected_hallucinations),
            raw_llm_mentions=report.raw_llm_mentions,
            mutation_ok=mutation_ok,
            protected=protected,
        )
        over = [item for item in predicted if item["text"] in protected]
        rows.append({
            "id": doc["id"],
            "precision": matched["precision"],
            "recall": matched["recall"],
            "f1": matched["f1"],
            "leakage_rate": 1.0 - matched["recall"],
            "over_redaction_rate": (len(over) / len(protected)) if protected else 0.0,
            "category_mismatch": matched["category_mismatch"],
            "corrected_precision": corrected["precision"],
            "corrected_recall": corrected["recall"],
            "corrected_f1": corrected["f1"],
            "scorecard": card,
            "needs_review": sum(1 for span in report.spans if span.needs_review),
            "latency_s": report.latency_s,
        })
    def avg(key: str) -> float:
        return sum(row[key] for row in rows) / len(rows) if rows else 0.0

    def avg_card(key: str) -> float:
        return sum(row["scorecard"].get(key, 0.0) for row in rows) / len(rows) if rows else 0.0

    return {
        "engine": engine,
        "documents": len(rows),
        "precision": avg("precision"),
        "recall": avg("recall"),
        "f1": avg("f1"),
        "corrected_precision": avg("corrected_precision"),
        "corrected_recall": avg("corrected_recall"),
        "corrected_f1": avg("corrected_f1"),
        "corrected_leakage_rate": 1.0 - avg("corrected_recall"),
        "leakage_rate": avg("leakage_rate"),
        "over_redaction_rate": avg("over_redaction_rate"),
        "category_mismatch": sum(row["category_mismatch"] for row in rows),
        "H1_raw": avg_card("H1_raw") if rows and "H1_raw" in rows[0]["scorecard"] else avg_card("H1_phantom_span_rate"),
        "H1_post": avg_card("H1_phantom_span_rate"),
        "H2": avg_card("H2_text_mutation_rate"),
        "H3": avg_card("H3_over_redaction_rate"),
        "H4": avg_card("H4_category_mismatch_rate"),
        "H5": avg_card("H5_false_coreference_rate"),
        "elapsed_s": time.perf_counter() - started,
        "rows": rows,
    }


def main() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    # Do not regenerate locked blind files. Build only when the split is missing.
    if not (ROOT / "datasets" / "blind_test" / "gold.json").is_file():
        build_zh()
    tab_docs = load_unique_docs("test")
    zh_dev = json.loads((ROOT / "datasets" / "dev" / "gold.json").read_text(encoding="utf-8"))
    zh_blind = json.loads((ROOT / "datasets" / "blind_test" / "gold.json").read_text(encoding="utf-8"))
    bilingual = [doc for doc in zh_blind if doc.get("language") == "bilingual"]
    negative = [{
        "id": "neg_statute",
        "text": "根据《中华人民共和国民法典》第五百零九条，北京市第一中级人民法院认为原告与被告应当遵循诚信原则。",
        "entities": [],
        "negative_protected": ["《中华人民共和国民法典》", "北京市第一中级人民法院", "原告", "被告"],
    }]
    cuad = fetch_cuad()

    results = {
        "tab_en_non_llm": _score_docs(tab_docs, "non_llm", require_models=True),
        "zh_dev_non_llm": _score_docs(zh_dev, "non_llm", require_models=True),
        "zh_blind_non_llm": _score_docs(zh_blind, "non_llm", require_models=True),
        "bilingual_blind_non_llm": _score_docs(bilingual, "non_llm", require_models=True) if bilingual else {},
        "cuad_sample_count": len(cuad),
    }
    # Smoke the LLM paths on a short subset so every code path is proven.
    smoke = zh_dev[:1]
    results["zh_dev_local_llm_smoke"] = _score_docs(smoke, "local_llm", require_models=True)
    results["zh_dev_hybrid_smoke"] = _score_docs(smoke, "hybrid", require_models=True)
    results["negative_non_llm"] = _score_docs(negative, "non_llm", require_models=True)

    summary = {
        key: ({k: v for k, v in value.items() if k != "rows"} if isinstance(value, dict) else value)
        for key, value in results.items()
    }
    (OUT / "public_blind_benchmark.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


if __name__ == "__main__":
    main()
