# -*- coding: utf-8 -*-
"""Build zh_real_v2 with disjoint sources, disjoint entity pools, and harder phenomena.

Does not read or rewrite zh_real_v1.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "datasets" / "zh_real_v2"
FACTS = ROOT / "datasets" / "external" / "cail" / "facts_v2.json"

DEV_PEOPLE = ["文明", "方向", "黎明", "高山", "江河", "春风", "秋实", "金石"]
BLIND_PEOPLE = ["安然", "白云", "长空", "冬梅", "方正", "光明", "海燕", "劲松"]
DEV_ORGS = [
    ("北京华清智联科技有限公司", "华清智联", "北京华清智联科技有限公司上海分公司", "HQ"),
    ("广州南岭建设集团有限公司", "南岭建设", "广州南岭建设集团有限公司深圳分公司", "NL"),
]
BLIND_ORGS = [
    ("成都锦城生物医药有限公司", "锦城医药", "成都锦城生物医药有限公司重庆分公司", "JC"),
    ("武汉东湖光电股份有限公司", "东湖光电", "武汉东湖光电股份有限公司襄阳分公司", "DH"),
]
COURTS = ["江苏省南京市中级人民法院", "浙江省杭州市西湖区人民法院"]
OFFICIALS = ["审判长", "书记员", "人民陪审员"]


def _id_card(seed: int, region: str) -> str:
    body = f"{region}1986{seed % 12 + 1:02d}{(seed % 27) + 1:02d}{seed % 1000:03d}"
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
        found.append({"text": surface, "start": index, "end": index + len(surface), "category": category, "cluster_id": cluster_id})
        start = index + len(surface)
    return found


def _load_facts() -> list[dict]:
    if FACTS.is_file():
        return json.loads(FACTS.read_text(encoding="utf-8"))
    from datasets import load_dataset

    rows = []
    dataset = load_dataset("china-ai-law-challenge/cail2018", split="first_stage_train", streaming=True)
    for row in dataset:
        fact = (row.get("fact") or "").strip()
        if len(fact) < 120:
            continue
        rows.append({"fact": fact[:2400], "source_split": "first_stage_train"})
        if len(rows) >= 90:
            break
    FACTS.parent.mkdir(parents=True, exist_ok=True)
    FACTS.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows


def build_doc(facts: list[str], index: int, split: str) -> dict:
    people = DEV_PEOPLE if split == "dev" else BLIND_PEOPLE
    orgs = DEV_ORGS if split == "dev" else BLIND_ORGS
    person = people[index % len(people)]
    other = people[(index + 3) % len(people)]
    lawyer = people[(index + 5) % len(people)]
    company, alias, nested, acronym = orgs[index % len(orgs)]
    court = COURTS[0] if split == "dev" else COURTS[1]
    region = "320102" if split == "dev" else "510104"
    ident = _id_card(index + (0 if split == "dev" else 400), region)
    phone_raw = f"139{index + (100 if split == 'dev' else 700):08d}"[:11]
    phone = f"{phone_raw[:3]}-{phone_raw[3:7]}-{phone_raw[7:]}" if index % 2 == 0 else " ".join(phone_raw)
    bank_raw = f"622848{index + (20 if split == 'dev' else 80):010d}"[:16]
    bank = " ".join(bank_raw[i:i + 4] for i in range(0, 16, 4))
    case_base = 3000 if split == "dev" else 8000
    case_no = f"(2025)苏01民终{case_base + index}号" if index % 2 == 0 else f"〔2025〕浙0106民初{case_base + 1000 + index}号"
    body = "\n".join(facts)
    for token in sorted(set(re.findall(r"[\u4e00-\u9fff]某某|[\u4e00-\u9fff]某", body)), key=len, reverse=True):
        body = body.replace(token, person if hash(token) % 2 == 0 else other)
    city = "南京市鼓楼区" if split == "dev" else "成都市武侯区"
    street = f"中山北路{20 + index}号" if split == "dev" else f"人民南路{30 + index}号"
    text = (
        f"{court}\n民事判决书\n案号：{case_no}\n"
        f"原告：{company}（以下简称“{alias}”）\n"
        f"下属机构：{nested}\n"
        f"委托诉讼代理人：{lawyer}\n"
        f"被告：{person}\n"
        f"第三人：{other}\n"
        f"住址：{city}\n{street}\n"
        f"联系电话：{phone}\n"
        f"身份证号：{ident[:6]} {ident[6:14]} {ident[14:]}\n"
        f"银行账号：{bank}\n"
        f"{OFFICIALS[index % len(OFFICIALS)]}：依法履职，不是当事人。\n"
        f"依照《中华人民共和国民法典》第五百零九条。\n"
        f"事实：{body}\n"
    )
    surfaces = [
        (company, "COMPANY", "org"),
        (alias, "COMPANY", "org"),
        (nested, "COMPANY", "org_nested"),
        (person, "PERSON", "defendant"),
        (other, "PERSON", "third"),
        (lawyer, "PERSON", "lawyer"),
        (city, "ADDRESS", "address"),
        (street, "ADDRESS", "address"),
        (case_no, "CASE_NO", "case"),
        (phone, "PHONE", "phone"),
        (f"{ident[:6]} {ident[6:14]} {ident[14:]}", "ID_CARD", "id"),
        (bank, "BANK_CARD", "bank"),
    ]
    entities = []
    for surface, category, cluster in surfaces:
        entities.extend(_mentions(text, surface, category, cluster))
    kept = []
    for item in entities:
        if any(
            other_item["start"] <= item["start"] and item["end"] <= other_item["end"]
            and (other_item["end"] - other_item["start"]) > (item["end"] - item["start"])
            for other_item in entities
        ):
            continue
        kept.append(item)
    return {
        "id": f"realv2_{split}_{index:03d}",
        "split": split,
        "source_id": f"cail-first-stage-{split}-{index}",
        "text": text,
        "entities": kept,
        "negative_protected": [court, "《中华人民共和国民法典》", *OFFICIALS],
        "corpus": "zh_real_v2",
    }


def build(per_split: int = 40) -> dict:
    facts = _load_facts()
    docs = []
    for split, offset in (("dev", 0), ("blind_test", per_split)):
        for index in range(per_split):
            chunk = [facts[(offset + index) % len(facts)]["fact"], facts[(offset + index + 7) % len(facts)]["fact"]]
            docs.append(build_doc(chunk, index, split))
    for split in ("dev", "blind_test"):
        folder = DATA / split
        folder.mkdir(parents=True, exist_ok=True)
        subset = [doc for doc in docs if doc["split"] == split]
        (folder / "gold.json").write_text(json.dumps(subset, ensure_ascii=False, indent=2), encoding="utf-8")
        for doc in subset:
            (folder / f"{doc['id']}.txt").write_text(doc["text"], encoding="utf-8")
    manifest = {
        "corpus": "zh_real_v2",
        "dev": per_split,
        "blind_test": per_split,
        "source": "china-ai-law-challenge/cail2018 first_stage_train",
        "disjoint_from": "zh_real_v1 uses exercise_contest_train/test",
        "sha256": hashlib.sha256(json.dumps([doc["id"] for doc in docs]).encode()).hexdigest(),
    }
    (DATA / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    print(json.dumps(build(), ensure_ascii=False, indent=2))
