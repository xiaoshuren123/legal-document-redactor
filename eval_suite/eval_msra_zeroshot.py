# -*- coding: utf-8 -*-
"""Zero-shot MSRA NER check. Not used for tuning.

License notes:
- Hugging Face levow/msra_ner lists license unknown.
- Tianchi redistribution of the same MSRA bakeoff data states CC BY 4.0.
- Original SIGHAN 2006 release terms are not restated on the download page.
This evaluator uses the public GitHub mirror only as an out-of-distribution probe.
"""

from __future__ import annotations

import json
from pathlib import Path

from src.engines.detect import detect_entities

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "datasets" / "external" / "msra" / "testright1.txt"


def _sentences(limit: int) -> list[dict]:
    docs = []
    for line in SOURCE.read_text(encoding="utf-8", errors="replace").splitlines():
        tokens = []
        tags = []
        for piece in line.split():
            if "/" not in piece:
                continue
            word, tag = piece.rsplit("/", 1)
            tokens.append(word)
            tags.append(tag)
        text = "".join(tokens)
        entities = []
        cursor = 0
        start = None
        label = None
        for word, tag in zip(tokens, tags):
            kind = tag.split("-")[-1] if tag != "o" else None
            if tag.startswith("n") and tag != "o":
                # MSRA tags: nr person, ns location, nt organization.
                mapped = {"nr": "PERSON", "ns": "ADDRESS", "nt": "COMPANY"}.get(tag)
                if mapped:
                    entities.append({"text": word, "start": cursor, "end": cursor + len(word), "category": mapped})
            cursor += len(word)
        if text:
            docs.append({"text": text, "entities": entities})
        if len(docs) >= limit:
            break
    return docs


def run(limit: int = 40) -> dict:
    docs = _sentences(limit)
    hits = 0
    gold_n = 0
    pred_n = 0
    for doc in docs:
        report = detect_entities(doc["text"], engine="non_llm", require_models=True)
        predicted = {(span.start, span.end) for span in report.spans}
        pred_n += len(report.spans)
        for item in doc["entities"]:
            gold_n += 1
            if any(start <= item["start"] and item["end"] <= end or item["start"] <= start and end <= item["end"] for start, end in predicted):
                hits += 1
    return {
        "dataset": "MSRA NER test",
        "license_notes": [
            "HF levow/msra_ner license unknown",
            "Tianchi redistribution states CC BY 4.0",
            "SIGHAN 2006 original terms not clearly restated",
        ],
        "documents": len(docs),
        "gold_mentions": gold_n,
        "predicted_spans": pred_n,
        "overlap_recall": hits / gold_n if gold_n else 0.0,
        "tuned": False,
    }


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
