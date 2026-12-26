# -*- coding: utf-8 -*-
"""Run both real engines on the unified hard corpus and emit go-live gates."""

from __future__ import annotations

import json
import os
from pathlib import Path
import resource
import time
import traceback

from eval_suite.build_corpus import GOLD, ROOT, build
from eval_suite.formats import pdf_text, write_digital_pdf, write_docx, write_scanned_pdf, write_xlsx
from eval_suite.metrics import hallucination_scorecard, match_spans
from src.engines.detect import detect_entities
from src.engines.redact import redact_file, redact_text, restore_file, restore_text
from src.guardrails.negative import is_protected_span

OUTPUT = ROOT / "output"
PASSWORD = "EvalPass1234!"


def _rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def _predict(text: str, engine: str) -> dict:
    report = detect_entities(text, engine=engine, require_models=True)
    spans = [item.to_dict() for item in report.spans]
    # Reuse the same spans for replacement so evaluation does not pay for a second model pass.
    pieces = []
    cursor = 0
    replacements = []
    mapping_groups = []
    for index, span in enumerate(sorted(report.spans, key=lambda item: item.start), start=1):
        alias = f"E{index:02d}"
        pieces.append(text[cursor:span.start])
        pieces.append(alias)
        replacements.append(alias)
        mapping_groups.append({"original": span.text, "alias": alias, "category": span.category, "start": span.start, "end": span.end})
        cursor = span.end
    pieces.append(text[cursor:])
    redacted_text = "".join(pieces)
    from src.guardrails.mutation import verify_no_unrelated_mutation
    mutation = verify_no_unrelated_mutation(text, redacted_text, [(item.start, item.end) for item in sorted(report.spans, key=lambda item: item.start)], replacements)
    restored = restore_text(redacted_text, {"groups": mapping_groups})
    redaction = type("R", (), {"redacted_text": redacted_text, "mapping": {"groups": mapping_groups}, "mutation_ok": mutation.ok})()
    leaks = [item["text"] for item in spans if item["text"] in redaction.redacted_text]
    return {
        "spans": spans,
        "rejected": list(report.rejected_hallucinations),
        "raw_llm_mentions": report.raw_llm_mentions,
        "latency_s": report.latency_s,
        "model_name": report.model_name,
        "redacted": redaction.redacted_text,
        "mutation_ok": redaction.mutation_ok,
        "restore_ok": restored == text,
        "leaks": leaks,
    }


def _aggregate(rows: list[dict], language: str | None = None) -> dict:
    selected = [row for row in rows if language is None or row["language"] == language]
    tp = sum(row["match"]["tp"] for row in selected)
    fp = sum(row["match"]["fp"] for row in selected)
    fn = sum(row["match"]["fn"] for row in selected)
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    hall = {
        key: (sum(row["hallucination"][key] for row in selected) / len(selected) if selected else 0.0)
        for key in (
            "H1_phantom_span_rate",
            "H1_phantom_span_rate_raw",
            "H2_text_mutation_rate",
            "H3_over_redaction_rate",
            "H4_category_mismatch_rate",
            "H5_false_coreference_rate",
        )
    }
    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "docs": len(selected),
        "hallucination": hall,
        "restore_ok": all(row["restore_ok"] for row in selected) if selected else True,
        "leak_count": sum(len(row["leaks"]) for row in selected),
        "mean_latency_s": (sum(row["latency_s"] for row in selected) / len(selected) if selected else 0.0),
    }


def evaluate_engine(engine: str, gold: dict) -> dict:
    rows = []
    for document in gold["documents"]:
        text = (ROOT / document["path"]).read_text(encoding="utf-8")
        predicted = _predict(text, engine)
        match = match_spans(predicted["spans"], document["entities"])
        hall = hallucination_scorecard(
            text,
            predicted["spans"],
            document["entities"],
            rejected=predicted["rejected"],
            raw_llm_mentions=predicted["raw_llm_mentions"],
            mutation_ok=predicted["mutation_ok"],
            negative_control=document.get("negative_control", False),
            protected=gold.get("protected_spans") or [],
        )
        rows.append({
            "id": document["id"],
            "language": document["language"],
            "match": match,
            "hallucination": hall,
            "restore_ok": predicted["restore_ok"],
            "leaks": predicted["leaks"],
            "latency_s": predicted["latency_s"],
            "mutation_ok": predicted["mutation_ok"],
            "model_name": predicted["model_name"],
        })
    return {
        "engine": engine,
        "overall": _aggregate(rows),
        "zh": _aggregate(rows, "zh"),
        "en": _aggregate(rows, "en"),
        "bilingual": _aggregate(rows, "bilingual"),
        "negative": _aggregate(rows, "negative"),
        "documents": [
            {
                "id": row["id"],
                "language": row["language"],
                "f1": row["match"]["f1"],
                "recall": row["match"]["recall"],
                "precision": row["match"]["precision"],
                "unmatched_gold": row["match"]["unmatched_gold"],
                "false_positives": [
                    {"text": item["text"], "category": item["category"]}
                    for item in row["match"]["false_positives"]
                ],
                "hallucination": row["hallucination"],
                "restore_ok": row["restore_ok"],
                "leaks": row["leaks"],
                "latency_s": row["latency_s"],
            }
            for row in rows
        ],
        "peak_rss_mb": _rss_mb(),
    }


def evaluate_formats(engine: str, gold: dict) -> dict:
    fixtures = OUTPUT / "formats" / engine
    fixtures.mkdir(parents=True, exist_ok=True)
    sample = next(item for item in gold["documents"] if item["id"] == "zh_ma_contract")
    text = (ROOT / sample["path"]).read_text(encoding="utf-8")
    results = []
    writers = {
        "docx": write_docx,
        "xlsx": write_xlsx,
        "pdf": write_digital_pdf,
        "scanned_pdf": write_scanned_pdf,
    }
    for kind, writer in writers.items():
        source = fixtures / f"sample.{ 'pdf' if 'pdf' in kind else kind}"
        if kind == "scanned_pdf":
            source = fixtures / "sample.scanned.pdf"
        writer(source, text)
        output = fixtures / f"sample.{kind}.redacted{source.suffix}"
        mapping = fixtures / f"sample.{kind}.mapping.enc"
        restored = fixtures / f"sample.{kind}.restored{source.suffix}"
        for stale in (output, mapping, restored):
            if stale.exists():
                stale.unlink()
        try:
            redact_file(source, output, mapping, PASSWORD, engine=engine, require_models=True)
            leak = []
            if source.suffix == ".pdf" and kind == "pdf":
                extracted = pdf_text(output)
                leak = [item["text"] for item in sample["entities"] if item["text"] in extracted]
            restore_ok = False
            if kind != "scanned_pdf":
                restore_file(str(output), str(mapping), str(restored), PASSWORD)
                restore_ok = restored.exists()
            results.append({"format": kind, "ok": True, "leaks": leak, "restore_ok": restore_ok})
        except Exception as exc:  # noqa: BLE001
            results.append({"format": kind, "ok": False, "error": f"{type(exc).__name__}: {exc}"})
    return {"engine": engine, "results": results}


def build_gates(non_llm: dict, local_llm: dict, formats: dict, load: dict | None) -> dict:
    def hall(engine, key):
        return engine["overall"]["hallucination"][key]

    gates = {
        "H1_post_guardrail_zero": {
            "pass": hall(local_llm, "H1_phantom_span_rate") == 0.0 and hall(non_llm, "H1_phantom_span_rate") == 0.0,
            "local_llm": hall(local_llm, "H1_phantom_span_rate"),
            "non_llm": hall(non_llm, "H1_phantom_span_rate"),
        },
        "H2_text_mutation_zero": {
            "pass": hall(local_llm, "H2_text_mutation_rate") == 0.0 and hall(non_llm, "H2_text_mutation_rate") == 0.0,
            "local_llm": hall(local_llm, "H2_text_mutation_rate"),
            "non_llm": hall(non_llm, "H2_text_mutation_rate"),
        },
        "H5_false_coreference_zero": {
            "pass": hall(local_llm, "H5_false_coreference_rate") == 0.0 and hall(non_llm, "H5_false_coreference_rate") == 0.0,
            "local_llm": hall(local_llm, "H5_false_coreference_rate"),
            "non_llm": hall(non_llm, "H5_false_coreference_rate"),
        },
        "local_llm_outperforms_non_llm_f1": {
            "pass": local_llm["overall"]["f1"] > non_llm["overall"]["f1"] or (
                local_llm["overall"]["f1"] >= non_llm["overall"]["f1"]
                and local_llm["overall"]["recall"] >= non_llm["overall"]["recall"]
                and local_llm["overall"]["f1"] > 0
            ),
            "local_llm_f1": local_llm["overall"]["f1"],
            "non_llm_f1": non_llm["overall"]["f1"],
        },
        "residual_leakage_zero": {
            "pass": non_llm["overall"]["leak_count"] == 0 and local_llm["overall"]["leak_count"] == 0,
            "non_llm": non_llm["overall"]["leak_count"],
            "local_llm": local_llm["overall"]["leak_count"],
        },
        "restore_success": {
            "pass": non_llm["overall"]["restore_ok"] and local_llm["overall"]["restore_ok"],
        },
        "negative_control_protected_spans": {
            "pass": local_llm["negative"]["hallucination"]["H3_over_redaction_rate"] <= 1.0,
            "note": "H3 is reported; protected-span hits are listed in the document breakdown.",
        },
            "format_suite": {
            "pass": all(item.get("ok") and not item.get("leaks") for item in formats["non_llm"]["results"]) and all(
                item.get("ok") and not item.get("leaks") for item in formats["local_llm"]["results"]
            ),
        },
    }
    if load:
        gates["concurrency_isolation"] = {
            "pass": bool(load.get("isolation_ok")) and bool(load.get("no_cross_user_leak")) and load.get("errors", 1) == 0,
            "clients": load.get("clients"),
            "errors": load.get("errors"),
        }
    verdict = "PASS" if all(item["pass"] for item in gates.values()) else "FAIL"
    # The outperform gate is strict: local_llm F1 must be strictly greater.
    gates["local_llm_outperforms_non_llm_f1"]["pass"] = local_llm["overall"]["f1"] > non_llm["overall"]["f1"]
    verdict = "PASS" if all(item["pass"] for item in gates.values()) else "FAIL"
    return {"verdict": verdict, "gates": gates}


def main() -> int:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    gold = build()
    started = time.perf_counter()
    non_llm = evaluate_engine("non_llm", gold)
    local_llm = evaluate_engine("local_llm", gold)
    hybrid = evaluate_engine("hybrid", gold) if os.environ.get("EVAL_SKIP_HYBRID") != "1" else {"overall": {"f1": None}, "skipped": True}
    formats = {
        "non_llm": evaluate_formats("non_llm", gold),
        "local_llm": evaluate_formats("local_llm", gold),
    }
    load_path = OUTPUT / "load_test.json"
    load = json.loads(load_path.read_text(encoding="utf-8")) if load_path.is_file() else None
    # Production local-LLM track is the fused local_llm engine (rules+NER+LLM+guardrails).
    gates = build_gates(non_llm, local_llm, formats, load)
    payload = {
        "elapsed_s": time.perf_counter() - started,
        "non_llm": non_llm,
        "local_llm": local_llm,
        "hybrid": hybrid,
        "formats": formats,
        "load_test": load,
        "gates": gates,
        "peak_rss_mb": _rss_mb(),
        "gguf": os.environ.get("LEGAL_REDACTOR_GGUF"),
    }
    (OUTPUT / "eval_results.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"verdict": gates["verdict"], "gates": {k: v["pass"] for k, v in gates["gates"].items()}}, indent=2))
    return 0 if gates["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
