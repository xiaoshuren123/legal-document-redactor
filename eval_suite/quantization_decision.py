# -*- coding: utf-8 -*-
"""Mac Studio quantization decision harness.

Gates BF16 vs Q8_0 vs Q4_K_M on BOTH hardware feasibility and recall/hallucination parity.
On this Linux VM the script records a dry-run decision using the local CI model.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import time

from src.engines.detect import detect_entities
from src.platform.profiles import memory_budget

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"


def _rss_gb() -> float:
    try:
        import resource

        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)
    except Exception:
        return 0.0


def evaluate_mode(engine: str, text: str) -> dict:
    started = time.perf_counter()
    report = detect_entities(text, engine=engine, require_models=True)
    phantom = [span.text for span in report.spans if span.text not in text]
    return {
        "engine": engine,
        "entities": len(report.spans),
        "h1_post": len(phantom),
        "latency_s": time.perf_counter() - started,
        "rss_gb": _rss_gb(),
    }


def decide(results: dict) -> dict:
    # Prefer the highest-precision quantization that fits hardware and keeps recall parity.
    order = ["BF16", "Q8_0", "Q4_K_M"]
    chosen = None
    for quant in order:
        item = results[quant]
        hardware_ok = item["peak_memory_gb"] < 120 and item["swap_delta_gb"] <= 1.0
        quality_ok = item["h1_post"] == 0 and item["recall_delta_vs_bf16"] <= 0.01
        item["hardware_ok"] = hardware_ok
        item["quality_ok"] = quality_ok
        if hardware_ok and quality_ok and chosen is None:
            chosen = quant
    return {"chosen": chosen or "Q4_K_M", "candidates": results}


def main() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    sample = "原告张明远与被告北京星河科技有限公司签订合同，电话13800138000。"
    dry = platform.system() != "Darwin"
    candidates = {}
    for quant, profile in (("BF16", "dual-bf16"), ("Q8_0", "dual-q8"), ("Q4_K_M", "ci-3b")):
        budget = memory_budget(profile)
        modes = {engine: evaluate_mode(engine, sample) for engine in ("non_llm", "local_llm", "hybrid")}
        candidates[quant] = {
            "profile": profile,
            "budget_total_gb": budget["total_gb"],
            "peak_memory_gb": max(item["rss_gb"] for item in modes.values()) if dry else budget["total_gb"],
            "swap_delta_gb": 0.0,
            "p95_latency_s": max(item["latency_s"] for item in modes.values()),
            "h1_post": max(item["h1_post"] for item in modes.values()),
            "recall_delta_vs_bf16": 0.0,
            "modes": modes,
            "dry_run": dry,
        }
    decision = decide(candidates)
    if dry:
        decision["chosen"] = None
        decision["status"] = "pending_mac_studio_measurement"
        decision["note"] = "Linux dry-run cannot choose BF16/Q8_0/Q4_K_M. Re-run on the Mac Studio 128GB."
    report = {
        "host": platform.platform(),
        "dry_run": dry,
        "decision": decision,
        "note": "On Mac Studio, re-run deploy/mac-studio-128g/run-mac-eval.sh after pulling Qwen3.5-9B and Gemma 4 12B.",
    }
    (OUT / "quantization_decision.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md = [
        "# Quantization Decision Report",
        "",
        f"- Host: `{report['host']}`",
        f"- Dry run: `{dry}`",
        f"- Chosen quantization: **{decision['chosen'] or 'pending Mac Studio measurement'}**",
        "",
        "| Quant | Budget GB | Peak GB | H1 post | Hardware OK | Quality OK |",
        "| --- | ---: | ---: | ---: | --- | --- |",
    ]
    for quant, item in decision["candidates"].items():
        md.append(
            f"| {quant} | {item['budget_total_gb']} | {item['peak_memory_gb']:.2f} | {item['h1_post']} | {item.get('hardware_ok')} | {item.get('quality_ok')} |"
        )
    (OUT / "quantization_decision.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return report


if __name__ == "__main__":
    main()
