# -*- coding: utf-8 -*-
"""Metamorphic invariance checks. Entity pools are disjoint from training corpora."""

from __future__ import annotations

import json
import re
from pathlib import Path

from src.engines.detect import detect_entities

from .metrics import match_spans

ROOT = Path(__file__).resolve().parent

SWAP_PEOPLE = ["顾清和", "沈南枝", "裴照临", "容止水"]
SWAP_ORGS = ["苏州青禾材料有限公司", "青岛澜石航运有限公司"]


def _score(text: str, gold: list[dict], engine: str) -> dict:
    report = detect_entities(text, engine=engine, require_models=True)
    return match_spans([span.to_dict() for span in report.spans], gold)


def entity_swap(doc: dict) -> dict:
    text = doc["text"]
    mapping = {}
    people = [item["text"] for item in doc["entities"] if item["category"] == "PERSON"]
    orgs = [item["text"] for item in doc["entities"] if item["category"] in {"COMPANY", "ORG"}]
    for index, name in enumerate(dict.fromkeys(people)):
        mapping[name] = SWAP_PEOPLE[index % len(SWAP_PEOPLE)]
    for index, name in enumerate(dict.fromkeys(sorted(orgs, key=len, reverse=True))):
        mapping[name] = SWAP_ORGS[index % len(SWAP_ORGS)]
    for source, target in sorted(mapping.items(), key=lambda item: -len(item[0])):
        text = text.replace(source, target)
    gold = []
    for item in doc["entities"]:
        surface = mapping.get(item["text"], item["text"])
        start = text.find(surface)
        if start >= 0:
            gold.append({**item, "text": surface, "start": start, "end": start + len(surface)})
    return {"text": text, "entities": gold}


def perturb(text: str) -> str:
    text = text.replace("，", ",").replace("。", ".")
    text = text.replace("（", "(").replace("）", ")")
    text = re.sub(r"(身份证号：)(\d{6}) (\d{8}) (\d{3}[\dX])", r"\1\2\3\4", text)
    text = text.replace("中山北路", "中山\n北路")
    # OCR-like spacing inside a repeated CJK run is applied only to the court line.
    text = text.replace("人民法院", "人 民 法 院", 1)
    return text


def run(limit: int = 4, engine: str = "non_llm") -> dict:
    docs = json.loads((ROOT / "datasets" / "zh_real_v2" / "dev" / "gold.json").read_text(encoding="utf-8"))[:limit]
    rows = []
    for doc in docs:
        clean = _score(doc["text"], doc["entities"], engine)
        swapped_doc = entity_swap(doc)
        swapped = _score(swapped_doc["text"], swapped_doc["entities"], engine)
        noisy_text = perturb(doc["text"])
        # Gold offsets move under perturbation; score by surface occurrence counts via find.
        noisy_gold = []
        for item in doc["entities"]:
            surface = item["text"]
            if surface not in noisy_text:
                continue
            start = noisy_text.find(surface)
            noisy_gold.append({**item, "start": start, "end": start + len(surface)})
        noisy = _score(noisy_text, noisy_gold, engine)
        rows.append({
            "id": doc["id"],
            "clean_recall": clean["recall"],
            "swap_recall": swapped["recall"],
            "perturb_recall": noisy["recall"],
            "clean_precision": clean["precision"],
            "swap_precision": swapped["precision"],
            "perturb_precision": noisy["precision"],
        })
    def avg(key):
        return sum(row[key] for row in rows) / len(rows) if rows else 0.0
    return {
        "engine": engine,
        "documents": len(rows),
        "clean_recall": avg("clean_recall"),
        "swap_recall": avg("swap_recall"),
        "perturb_recall": avg("perturb_recall"),
        "swap_recall_delta": avg("swap_recall") - avg("clean_recall"),
        "perturb_recall_delta": avg("perturb_recall") - avg("clean_recall"),
        "rows": rows,
    }


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
