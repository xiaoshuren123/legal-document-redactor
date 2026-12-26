# -*- coding: utf-8 -*-
"""Split hygiene and blind-set lockfile verification."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "datasets"
LOCK = DATA / "blind_lock.json"

BLIND_SETS = {
    "zh_synth_v2": DATA / "zh_synth_v2" / "blind_test",
    "zh_real_v1": DATA / "zh_real_v1" / "blind_test",
    "zh_real_v2": DATA / "zh_real_v2" / "blind_test",
    "tab_test": DATA / "external" / "tab" / "test.json",
}

PAIRS = {
    "zh_synth_v2": (DATA / "zh_synth_v2" / "dev" / "gold.json", DATA / "zh_synth_v2" / "blind_test" / "gold.json"),
    "zh_real_v1": (DATA / "zh_real_v1" / "dev" / "gold.json", DATA / "zh_real_v1" / "blind_test" / "gold.json"),
    "zh_real_v2": (DATA / "zh_real_v2" / "dev" / "gold.json", DATA / "zh_real_v2" / "blind_test" / "gold.json"),
}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def _hash_tree(path: Path) -> str:
    if path.is_file():
        return _sha256_file(path)
    digest = hashlib.sha256()
    for file in sorted(path.rglob("*")):
        if file.is_file():
            digest.update(file.relative_to(path).as_posix().encode())
            digest.update(_sha256_file(file).encode())
    return digest.hexdigest()


def write_lockfile() -> dict:
    payload = {name: _hash_tree(path) for name, path in BLIND_SETS.items() if path.exists()}
    LOCK.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return payload


def verify_lockfile() -> dict:
    if not LOCK.is_file():
        raise FileNotFoundError(f"missing lockfile: {LOCK}")
    expected = json.loads(LOCK.read_text(encoding="utf-8"))
    actual = {name: _hash_tree(path) for name, path in BLIND_SETS.items() if path.exists()}
    mismatches = {name: {"expected": expected.get(name), "actual": actual.get(name)} for name in expected if expected.get(name) != actual.get(name)}
    missing = [name for name in expected if name not in actual]
    return {"ok": not mismatches and not missing, "mismatches": mismatches, "missing": missing, "locked": sorted(expected)}


def _surfaces(docs: list[dict]) -> set[str]:
    values = set()
    for doc in docs:
        for item in doc.get("entities") or []:
            text = (item.get("text") or "").strip()
            if text:
                values.add(text)
    return values


def _doc_keys(docs: list[dict]) -> set[str]:
    keys = set()
    for doc in docs:
        source = doc.get("source_id") or doc.get("id") or ""
        keys.add(hashlib.sha256((doc.get("text") or "").encode()).hexdigest())
        if source:
            keys.add(str(source))
    return keys


def check_pair(dev_path: Path, blind_path: Path) -> dict:
    dev = json.loads(dev_path.read_text(encoding="utf-8"))
    blind = json.loads(blind_path.read_text(encoding="utf-8"))
    doc_overlap = _doc_keys(dev) & _doc_keys(blind)
    entity_overlap = _surfaces(dev) & _surfaces(blind)
    return {
        "dev_docs": len(dev),
        "blind_docs": len(blind),
        "doc_overlap": len(doc_overlap),
        "entity_overlap": len(entity_overlap),
        "entity_overlap_examples": sorted(entity_overlap)[:12],
        "ok": not doc_overlap and not entity_overlap,
    }


def run() -> dict:
    pairs = {}
    for name, (dev, blind) in PAIRS.items():
        if dev.is_file() and blind.is_file():
            pairs[name] = check_pair(dev, blind)
    lock = verify_lockfile() if LOCK.is_file() else {"ok": False, "missing": ["lockfile"]}
    return {"pairs": pairs, "lock": lock}


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
