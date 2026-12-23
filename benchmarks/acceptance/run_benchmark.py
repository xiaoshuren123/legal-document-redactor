# -*- coding: utf-8 -*-
"""Run the Track B acceptance benchmark with a real local LLM."""

from __future__ import annotations

import json
import os
import resource
import time
from collections import defaultdict
from pathlib import Path

from src.local_llm.adapter import get_default_adapter, resolve_gguf_path
from src.pipeline import detect_document, export_detected, restore_any
from src.presets import get_preset
from src.workspace import Workspace, process_workspace

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "documents"
GOLD = ROOT / "gold" / "gold.json"
OUT = ROOT / "results"
PASSWORD = "BenchmarkPass1234!"


def _norm(value: str) -> str:
    return "".join(value.split())


def _match(gold_value: str, predicted: set[str]) -> bool:
    target = _norm(gold_value)
    for item in predicted:
        candidate = _norm(item)
        if target == candidate or target in candidate or candidate in target:
            return True
    return False


def _prf(tp: int, fp: int, fn: int) -> dict:
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "tp": tp,
        "fp": fp,
        "fn": fn,
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    gold = json.loads(GOLD.read_text(encoding="utf-8"))
    adapter = get_default_adapter()
    preset = get_preset("ai_review")
    peak_rss = 0
    per_file = []
    totals = {"tp": 0, "fp": 0, "fn": 0}
    by_lang = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    by_cat = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    residual_fail = 0
    restore_fail = 0
    format_fail = 0

    for record in gold:
        path = DOCS / record["file"]
        started = time.perf_counter()
        detection = detect_document(path, use_llm=True, adapter=adapter, preset=preset)
        predicted_values = {item.text for item in detection.session.occurrences}
        gold_entities = record["entities"]
        gold_values = {value for _category, value in gold_entities}
        tp = sum(1 for _category, value in gold_entities if _match(value, predicted_values))
        fn = len(gold_entities) - tp
        # Count predicted values that do not match any gold value as FP, ignoring very short noise.
        fp = 0
        for value in predicted_values:
            if len(value) < 2:
                continue
            if not any(_match(gold_value, {value}) for gold_value in gold_values):
                fp += 1
        latency = time.perf_counter() - started
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        peak_rss = max(peak_rss, rss)

        output = OUT / f"{path.stem}.redacted{path.suffix}"
        mapping = OUT / f"{path.stem}.mapping.enc"
        restored = OUT / f"{path.stem}.restored{path.suffix if path.suffix != '.pdf' else '.txt'}"
        for item in (output, mapping, restored):
            if item.exists():
                item.unlink()
        export_error = None
        residual = []
        restore_ok = False
        try:
            exported = export_detected(
                detection,
                output_path=output,
                mapping_path=mapping,
                password=PASSWORD,
                preset=preset,
            )
            residual = exported["residual"]
            restore_any(
                masked_path=output,
                mapping_path=mapping,
                output_path=restored,
                password=PASSWORD,
            )
            restore_ok = restored.exists()
            if path.suffix == ".txt":
                restore_ok = path.read_text(encoding="utf-8") == restored.read_text(encoding="utf-8")
        except Exception as exc:
            export_error = str(exc)
            format_fail += 1
        if residual:
            residual_fail += 1
        if not restore_ok:
            restore_fail += 1

        lang = record.get("language") or "zh"
        if lang not in {"zh", "en"}:
            lang = "zh" if "zh" in path.name or "bilingual" in path.name else "en"
        if "bilingual" in path.name:
            lang = "bilingual"
        for bucket in (totals, by_lang[lang]):
            bucket["tp"] += tp
            bucket["fp"] += fp
            bucket["fn"] += fn
        for category, value in gold_entities:
            if _match(value, predicted_values):
                by_cat[category]["tp"] += 1
            else:
                by_cat[category]["fn"] += 1

        per_file.append({
            "file": record["file"],
            "latency_s": round(latency, 3),
            "predicted": sorted(predicted_values),
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "residual": residual,
            "restore_ok": restore_ok,
            "export_error": export_error,
            "model": detection.llm_model,
        })
        print(f"{record['file']}: P/R pending tp={tp} fn={fn} fp={fp} latency={latency:.1f}s residual={residual} restore={restore_ok} err={export_error}")

    # Alias consistency across two files sharing 北京星河科技有限公司
    workspace = Workspace(root=OUT / "workspace", password=PASSWORD, preset_name="ai_review")
    shared_sources = [DOCS / "zh_contract.txt", DOCS / "zh_pleading.txt"]
    alias_ok = False
    try:
        ws_result = process_workspace(workspace, shared_sources, use_llm=True, adapter=adapter)
        alias = None
        for key, value in ws_result["aliases"].items():
            if "北京星河科技有限公司" in key:
                alias = value
                break
        redacted_a = (OUT / "workspace" / "redacted" / "zh_contract.txt").read_text(encoding="utf-8")
        redacted_b = (OUT / "workspace" / "redacted" / "zh_pleading.txt").read_text(encoding="utf-8")
        alias_ok = bool(alias and alias in redacted_a and alias in redacted_b and "北京星河科技有限公司" not in redacted_a and "北京星河科技有限公司" not in redacted_b)
    except Exception as exc:
        ws_result = {"error": str(exc)}

    report = {
        "model": adapter.info.model,
        "backend": adapter.info.backend,
        "gguf": str(resolve_gguf_path()),
        "overall": _prf(**totals),
        "by_language": {key: _prf(**value) for key, value in by_lang.items()},
        "by_category": {key: _prf(**value) for key, value in by_cat.items()},
        "residual_files_failed": residual_fail,
        "restore_files_failed": restore_fail,
        "format_files_failed": format_fail,
        "alias_consistency": alias_ok,
        "peak_rss_kb": peak_rss,
        "files": per_file,
        "workspace": ws_result if isinstance(ws_result, dict) else {},
    }
    (OUT / "metrics.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("overall", "by_language", "residual_files_failed", "restore_files_failed", "alias_consistency", "peak_rss_kb")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
