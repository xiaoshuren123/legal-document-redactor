# -*- coding: utf-8 -*-
"""Build a real-structure Chinese legal corpus from CAIL facts plus synthetic PII.

Source: china-ai-law-challenge/cail2018. The Hugging Face card lists the license
as unknown; the upstream thunlp/CAIL repository is MIT. Facts are already
partially anonymized. This builder backfills synthetic identifiers and writes
gold from that backfill. Dev and blind use different official CAIL splits.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "datasets" / "zh_real_v1"
FACTS = ROOT / "datasets" / "external" / "cail" / "facts.json"

PEOPLE = ["张明远", "李秋白", "王启年", "赵宁", "陈嘉树", "周敏", "刘洋", "吴岚", "郑浩", "孙倩", "高峰", "白雪"]
COMPANIES = [
    ("北京星河科技有限公司", "星河科技", "XH"),
    ("上海澄湾数据服务有限公司", "澄湾数据", "CW"),
    ("杭州北辰生物医药有限公司", "北辰医药", "BC"),
    ("深圳前海云启投资有限公司", "云启投资", "YQ"),
]
COURTS = ["北京市第一中级人民法院", "上海市浦东新区人民法院", "四川省成都市中级人民法院"]
LAWYERS = ["何静", "丁一", "沈括"]


def _id_card(seed: int) -> str:
    body = f"1101011988{seed % 12 + 1:02d}{(seed % 27) + 1:02d}{seed % 1000:03d}"
    weights = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    check = "10X98765432"
    total = sum(int(body[i]) * weights[i] for i in range(17))
    return body + check[total % 11]


def _mentions(text: str, surface: str, category: str, cluster_id: str) -> list[dict]:
    found = []
    start = 0
    while surface:
        index = text.find(surface, start)
        if index < 0:
            break
        found.append({
            "text": surface,
            "start": index,
            "end": index + len(surface),
            "category": category,
            "cluster_id": cluster_id,
        })
        start = index + max(1, len(surface))
    return found


def _replace_anonymized(fact: str, mapping: dict[str, str]) -> str:
    # Replace longer anonymized tokens first.
    for source, target in sorted(mapping.items(), key=lambda item: -len(item[0])):
        fact = fact.replace(source, target)
    return fact


def build_doc(fact: str, index: int, split: str, seed: int) -> dict:
    rng = random.Random(seed + index)
    person = PEOPLE[index % len(PEOPLE)]
    victim = PEOPLE[(index + 3) % len(PEOPLE)]
    lawyer = LAWYERS[index % len(LAWYERS)]
    guarantor = PEOPLE[(index + 5) % len(PEOPLE)]
    company, alias, acronym = COMPANIES[index % len(COMPANIES)]
    court = COURTS[index % len(COURTS)]
    phone = f"137{index:08d}"[:11]
    email = f"real{index}@examplecorp.test"
    case_no = f"（2024）川01民初{2000 + index}号"
    bank = f"622202{index:010d}"[:16]
    address_a = "成都市武侯区"
    address_b = f"人民南路{10 + index}号"
    # Backfill common CAIL anonymization marks with synthetic parties.
    mapping = {}
    for token in sorted(set(re.findall(r"[\u4e00-\u9fff]某某|[\u4e00-\u9fff]某[\u4e00-\u9fff0-9]?", fact)), key=len, reverse=True):
        mapping[token] = person if len(mapping) % 2 == 0 else victim
    body = _replace_anonymized(fact, mapping)
    if person not in body:
        body = f"被告人{person}，" + body
    bilingual = index % 4 == 0
    ocr = index % 6 == 0
    text = (
        f"{court}\n民事判决书\n案号：{case_no}\n"
        f"原告：{company}（以下简称“{alias}”，英文缩写 {acronym}）\n"
        f"委托诉讼代理人：{lawyer}\n"
        f"被告：{person}\n"
        f"被害人/相对方：{victim}\n"
        f"保证人：{guarantor}\n"
        f"住址：{address_a}\n{address_b}\n"
        f"联系电话：{phone}\n邮箱：{email}\n"
        f"身份证号：{_id_card(index)}\n银行账号：{bank}\n"
        f"| 姓名 | {person} | 电话 | {phone} |\n"
        f"审判员：本法条适用说明，审判员并非当事人。\n"
        f"事实：{body}\n"
        f"本院认为，依照《中华人民共和国民法典》相关规定，判决如下。\n"
    )
    if bilingual:
        text += f"English party: {acronym} Holdings Ltd. (\"{acronym}\")\n"
    surface_phone = phone
    if ocr:
        text = text.replace(phone, " ".join(phone))
        surface_phone = " ".join(phone)
    parties = [
        (company, "COMPANY", "party_a"),
        (alias, "COMPANY", "party_a"),
        (acronym, "COMPANY", "party_a"),
        (person, "PERSON", "defendant"),
        (victim, "PERSON", "counterparty"),
        (lawyer, "PERSON", "lawyer"),
        (guarantor, "PERSON", "guarantor"),
        (address_a, "ADDRESS", "address"),
        (address_b, "ADDRESS", "address"),
        (case_no, "CASE_NO", "case_no"),
        (email, "EMAIL", "email"),
        (_id_card(index), "ID_CARD", "id_card"),
        (bank, "BANK_CARD", "bank"),
        (surface_phone, "PHONE", "phone"),
    ]
    if bilingual:
        parties.append((f"{acronym} Holdings Ltd", "COMPANY", "party_a"))
    entities = []
    for surface, category, cluster_id in parties:
        entities.extend(_mentions(text, surface, category, cluster_id))
    kept = []
    for item in entities:
        if any(
            other["start"] <= item["start"]
            and item["end"] <= other["end"]
            and (other["end"] - other["start"]) > (item["end"] - item["start"])
            for other in entities
        ):
            continue
        kept.append(item)
    entities = kept
    return {
        "id": f"real_{split}_{index:03d}",
        "split": split,
        "language": "bilingual" if bilingual else "zh",
        "source": "china-ai-law-challenge/cail2018",
        "negative_protected": [court, "《中华人民共和国民法典》", "审判员", "公诉机关", "本院"],
        "text": text,
        "entities": entities,
        "corpus": "zh_real_v1",
        "seed": seed,
    }


def _load_facts() -> list[dict]:
    if FACTS.is_file():
        return json.loads(FACTS.read_text(encoding="utf-8"))
    from datasets import load_dataset

    rows = []
    for split, bucket, limit in (
        ("exercise_contest_train", "dev_pool", 120),
        ("exercise_contest_test", "blind_pool", 120),
    ):
        dataset = load_dataset("china-ai-law-challenge/cail2018", split=split, streaming=True)
        taken = 0
        for row in dataset:
            fact = (row.get("fact") or "").strip()
            if len(fact) < 80:
                continue
            rows.append({"bucket": bucket, "source_split": split, "fact": fact[:1800]})
            taken += 1
            if taken >= limit:
                break
    FACTS.parent.mkdir(parents=True, exist_ok=True)
    FACTS.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows


def build(per_split: int = 80) -> dict:
    facts = _load_facts()
    dev_facts = [row for row in facts if row["bucket"] == "dev_pool"][:per_split]
    blind_facts = [row for row in facts if row["bucket"] == "blind_pool"][:per_split]
    docs = [build_doc(row["fact"], index, "dev", 11) for index, row in enumerate(dev_facts)]
    docs += [build_doc(row["fact"], index, "blind_test", 97) for index, row in enumerate(blind_facts)]
    for split in ("dev", "blind_test"):
        folder = DATA / split
        folder.mkdir(parents=True, exist_ok=True)
        subset = [doc for doc in docs if doc["split"] == split]
        (folder / "gold.json").write_text(json.dumps(subset, ensure_ascii=False, indent=2), encoding="utf-8")
        for doc in subset:
            (folder / f"{doc['id']}.txt").write_text(doc["text"], encoding="utf-8")
    # Spot-check sample for human review. This is not a substitute for team verification.
    rng = random.Random(20261224)
    sample = rng.sample(docs, k=min(12, len(docs)))
    audit = []
    for doc in sample:
        audit.append({
            "id": doc["id"],
            "split": doc["split"],
            "entities": doc["entities"][:8],
            "negative_protected": doc["negative_protected"],
        })
    (DATA / "audit_sample.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest = {
        "corpus": "zh_real_v1",
        "total": len(docs),
        "dev": len(dev_facts),
        "blind_test": len(blind_facts),
        "source": "china-ai-law-challenge/cail2018",
        "source_splits": {"dev": "exercise_contest_train", "blind_test": "exercise_contest_test"},
        "license_notes": [
            "Hugging Face card china-ai-law-challenge/cail2018 lists license unknown.",
            "Upstream https://github.com/thunlp/CAIL is MIT, copyright 2018 THUNLP.",
            "qundao/data-zh-legal-judgements is CC-BY-SA-4.0 but gated; it was not downloaded.",
        ],
        "human_review": "audit_sample.json is a machine-selected spot check. User-team verification is still required.",
        "sha256": hashlib.sha256(json.dumps([doc["id"] for doc in docs]).encode()).hexdigest(),
    }
    (DATA / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    print(json.dumps(build(), ensure_ascii=False, indent=2))
