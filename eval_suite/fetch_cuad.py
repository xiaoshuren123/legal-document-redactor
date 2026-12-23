# -*- coding: utf-8 -*-
"""Optional CUAD commercial-contract sample fetcher."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "datasets" / "external" / "cuad"


def fetch(limit: int = 30) -> list[dict]:
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / "sample.json"
    if target.is_file():
        return json.loads(target.read_text(encoding="utf-8"))
    try:
        from datasets import load_dataset

        dataset = load_dataset("theatticusproject/cuad", split="train")
    except Exception as exc:  # noqa: BLE001
        manifest = {"available": False, "error": f"{type(exc).__name__}: {exc}"}
        (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return []
    rows = []
    for index, item in enumerate(dataset):
        if index >= limit:
            break
        rows.append({
            "id": item.get("id") or f"cuad-{index}",
            "title": item.get("title"),
            "text": (item.get("context") or "")[:4000],
        })
    target.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    (OUT / "manifest.json").write_text(
        json.dumps({"available": True, "dataset": "theatticusproject/cuad", "split": "train", "sample": len(rows)}, indent=2),
        encoding="utf-8",
    )
    return rows


if __name__ == "__main__":
    rows = fetch()
    print(f"CUAD sample docs: {len(rows)}")
