# -*- coding: utf-8 -*-
"""Frozen Round 6 locked scoring. Do not tune after reading these results."""

from __future__ import annotations

import json
from pathlib import Path

from .check_split_hygiene import run as hygiene
from .eval_msra_zeroshot import run as msra
from .invariance_test import run as invariance
from .run_round5_benchmark import _score
from .fetch_tab import load_unique_docs

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"


def main() -> dict:
    results = {
        "zh_synth_v2_blind": _score(json.loads((ROOT / "datasets/zh_synth_v2/blind_test/gold.json").read_text(encoding="utf-8"))),
        "zh_real_v1_blind": _score(json.loads((ROOT / "datasets/zh_real_v1/blind_test/gold.json").read_text(encoding="utf-8"))),
        "zh_real_v2_blind": _score(json.loads((ROOT / "datasets/zh_real_v2/blind_test/gold.json").read_text(encoding="utf-8"))),
        "bilingual_v1_blind": _score([
            doc for doc in json.loads((ROOT / "datasets/blind_test/gold.json").read_text(encoding="utf-8"))
            if doc.get("language") == "bilingual"
        ]),
        "tab_test": _score(load_unique_docs("test"), tab=True),
        "msra_zeroshot": msra(40),
        "invariance_non_llm": invariance(4, "non_llm"),
        "hygiene": hygiene(),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "round6_benchmark.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: ({kk: vv for kk, vv in v.items() if kk != "rows"} if isinstance(v, dict) else v) for k, v in results.items()}, ensure_ascii=False, indent=2))
    return results


if __name__ == "__main__":
    main()
