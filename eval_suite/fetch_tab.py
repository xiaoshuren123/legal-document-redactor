# -*- coding: utf-8 -*-
"""Reproducible TAB test-split fetcher and gold adapter."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "datasets" / "external" / "tab"
MANIFEST = OUT / "manifest.json"

TAB_TO_CATEGORY = {
    "PERSON": "PERSON",
    "ORG": "COMPANY",
    "LOC": "ADDRESS",
    "CODE": "CASE_NO",
    "DATETIME": "DATE",
    "QUANTITY": "MONEY",
    "DEM": "CUSTOM",
    "MISC": "CUSTOM",
}


def fetch(split: str = "test") -> Path:
    OUT.mkdir(parents=True, exist_ok=True)
    hf_split = "validation" if split == "dev" else split
    target = OUT / f"{split}.json"
    if target.is_file() and target.stat().st_size > 1000:
        return target
    from datasets import load_dataset

    dataset = load_dataset("ildpil/text-anonymization-benchmark", split=hf_split)
    rows = [dict(item) for item in dataset]
    target.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return target


def load_unique_docs(split: str = "test", limit: int | None = None) -> list[dict]:
    path = fetch(split)
    rows = json.loads(path.read_text(encoding="utf-8"))
    unique: dict[str, dict] = {}
    for row in rows:
        unique.setdefault(row["doc_id"], row)
    docs = list(unique.values())
    if limit is not None:
        docs = docs[:limit]
    adapted = []
    for row in docs:
        entities = []
        no_mask = []
        for mention in row.get("entity_mentions") or []:
            item = {
                "text": mention.get("span_text") or row["text"][mention["start_offset"]:mention["end_offset"]],
                "start": mention["start_offset"],
                "end": mention["end_offset"],
                "category": TAB_TO_CATEGORY.get(mention.get("entity_type"), "CUSTOM"),
                "entity_id": mention.get("entity_id"),
                "identifier_type": mention.get("identifier_type"),
                "entity_type": mention.get("entity_type"),
            }
            if mention.get("identifier_type") == "NO_MASK":
                no_mask.append(item)
            else:
                entities.append(item)
        adapted.append({
            "id": row["doc_id"],
            "text": row["text"],
            "entities": entities,
            "no_mask": no_mask,
            "language": "en",
            "source": "TAB",
        })
    MANIFEST.write_text(
        json.dumps(
            {
                "dataset": "ildpil/text-anonymization-benchmark",
                "split": split,
                "unique_docs": len(adapted),
                "license": "MIT",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return adapted


if __name__ == "__main__":
    docs = load_unique_docs("test")
    print(f"TAB unique test docs: {len(docs)}")
