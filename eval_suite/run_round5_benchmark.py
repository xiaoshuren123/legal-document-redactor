# -*- coding: utf-8 -*-
"""Round 5 locked scoring. Tune only on v2 dev and real-text dev; this script only reports."""

from __future__ import annotations

import json
from pathlib import Path
import time

from src.engines.detect import detect_entities
from src.guardrails.mutation import verify_no_unrelated_mutation

from .fetch_tab import load_unique_docs
from .metrics import coreference_score, hallucination_scorecard, match_overlap, match_spans
from .run_public_benchmark import _apply_spans, _expand_gold_occurrences
from .zh_gold import corrected_zh_gold

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"


def _score(docs: list[dict], *, corrected: bool = False, tab: bool = False) -> dict:
    rows = []
    started = time.perf_counter()
    for doc in docs:
        report = detect_entities(doc["text"], engine="non_llm", require_models=True)
        predicted = [span.to_dict() for span in report.spans]
        gold = list(doc.get("entities") or [])
        if tab:
            matched = match_spans(predicted, gold)
            overlap = match_overlap(predicted, gold)
        else:
            gold = _expand_gold_occurrences(doc["text"], gold)
            if corrected:
                gold = corrected_zh_gold(doc["text"], gold)
            matched = match_spans(predicted, gold)
            overlap = matched
        ordered = sorted(report.spans, key=lambda span: span.start)
        replacements = ["█" * max(1, span.end - span.start) for span in ordered]
        redacted = _apply_spans(doc["text"], report.spans)
        mutation = verify_no_unrelated_mutation(
            doc["text"],
            redacted,
            [(span.start, span.end) for span in ordered],
            replacements,
        )
        mutation_ok = mutation.ok
        card = hallucination_scorecard(
            doc["text"],
            predicted,
            gold,
            rejected=list(report.rejected_hallucinations),
            mutation_ok=mutation_ok,
            protected=doc.get("negative_protected") or [],
        )
        coref = coreference_score(predicted, gold)
        rows.append({"matched": matched, "overlap": overlap, "card": card, "coref": coref})
    def avg(key, getter):
        return sum(getter(row) for row in rows) / len(rows) if rows else 0.0
    return {
        "documents": len(rows),
        "precision": avg("p", lambda row: row["matched"]["precision"]),
        "recall": avg("r", lambda row: row["matched"]["recall"]),
        "f1": avg("f", lambda row: row["matched"]["f1"]),
        "leakage_rate": 1 - avg("r", lambda row: row["matched"]["recall"]),
        "over_redaction_rate": 1 - avg("p", lambda row: row["matched"]["precision"]),
        "corrected_precision": avg("p", lambda row: row["overlap"]["precision"]),
        "corrected_recall": avg("r", lambda row: row["overlap"]["recall"]),
        "corrected_f1": avg("f", lambda row: row["overlap"]["f1"]),
        "H1": avg("h1", lambda row: row["card"]["H1_phantom_span_rate"]),
        "H2": avg("h2", lambda row: row["card"]["H2_text_mutation_rate"]),
        "H3": avg("h3", lambda row: row["card"]["H3_over_redaction_rate"]),
        "H4": avg("h4", lambda row: row["card"]["H4_category_mismatch_rate"]),
        "H5_legacy": avg("h5", lambda row: row["card"]["H5_false_coreference_rate"]),
        "H5_split_errors": sum(row["coref"]["H5_split_errors"] for row in rows),
        "H5_merge_errors": sum(row["coref"]["H5_merge_errors"] for row in rows),
        "H5_split_rate": avg("s", lambda row: row["coref"]["H5_split_rate"]),
        "H5_merge_rate": avg("m", lambda row: row["coref"]["H5_merge_rate"]),
        "elapsed_s": time.perf_counter() - started,
    }


def main() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    v1_blind = json.loads((ROOT / "datasets" / "blind_test" / "gold.json").read_text(encoding="utf-8"))
    v2_blind = json.loads((ROOT / "datasets" / "zh_synth_v2" / "blind_test" / "gold.json").read_text(encoding="utf-8"))
    real_blind = json.loads((ROOT / "datasets" / "zh_real_v1" / "blind_test" / "gold.json").read_text(encoding="utf-8"))
    bilingual = [doc for doc in v1_blind if doc.get("language") == "bilingual"]
    tab = load_unique_docs("test")
    results = {
        "v1_blind_old_scorer": _score(v1_blind),
        "v1_blind_corrected_scorer": _score(v1_blind, corrected=True),
        "v2_synth_blind_strict": _score(v2_blind),
        "real_text_blind_strict": _score(real_blind),
        "bilingual_blind_old_scorer": _score(bilingual),
        "tab_test": _score(tab, tab=True),
    }
    smoke_doc = json.loads((ROOT / "datasets" / "zh_synth_v2" / "dev" / "gold.json").read_text(encoding="utf-8"))[0]
    for engine in ("local_llm", "hybrid"):
        report = detect_entities(smoke_doc["text"], engine=engine, require_models=True)
        predicted = [span.to_dict() for span in report.spans]
        gold = _expand_gold_occurrences(smoke_doc["text"], smoke_doc["entities"])
        matched = match_spans(predicted, gold)
        results[f"v2_dev_{engine}_smoke"] = {
            "precision": matched["precision"],
            "recall": matched["recall"],
            "f1": matched["f1"],
            "spans": len(predicted),
        }
    (OUT / "round5_benchmark.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return results


if __name__ == "__main__":
    main()
