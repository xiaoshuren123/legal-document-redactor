# -*- coding: utf-8 -*-
"""Versioned ZH synthetic corpus with complete party gold and cluster ids.

Writes eval_suite/datasets/zh_synth_v2/{dev,blind_test}. Does not overwrite v1.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .build_zh_corpus import COMPANIES, COURTS, PEOPLE, STATUTES, _id_card

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "datasets" / "zh_synth_v2"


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
        start = index + len(surface)
    return found


def _drop_contained(entities: list[dict]) -> list[dict]:
    kept = []
    for item in entities:
        contained = False
        for other in entities:
            if other is item:
                continue
            if other["start"] <= item["start"] and item["end"] <= other["end"] and (other["end"] - other["start"]) > (item["end"] - item["start"]):
                contained = True
                break
        if not contained:
            kept.append(item)
    return kept


def build_doc(index: int) -> dict:
    company, alias, acronym = COMPANIES[index % len(COMPANIES)]
    other, other_alias, other_acronym = COMPANIES[(index + 1) % len(COMPANIES)]
    person = PEOPLE[index % len(PEOPLE)]
    person2 = PEOPLE[(index + 3) % len(PEOPLE)]
    guarantor = PEOPLE[(index + 5) % len(PEOPLE)]
    court = COURTS[index % len(COURTS)]
    statute = STATUTES[index % len(STATUTES)]
    phone = f"138{index:08d}"[:11]
    email = f"party{index}@examplecorp.test"
    case_no = f"（2026）京01民终{1000 + index}号"
    contract_no = f"HT-2026-{index:04d}"
    address = f"北京市海淀区中关村南大街{10 + index}号院{index % 9 + 1}号楼"
    kind = ["买卖合同", "租赁合同", "借款合同", "劳动合同", "保密协议", "股权转让协议", "民事判决书"][index % 7]
    bilingual = index % 5 == 0
    ocr = index % 7 == 0
    text = (
        f"{court}\n{kind}\n"
        f"原告/甲方：{company}（以下简称“{alias}”，英文缩写 {acronym}）\n"
        f"法定代表人：{person}\n"
        f"住所：{address}\n"
        f"被告/乙方：{other}（以下简称“{other_alias}”，英文缩写 {other_acronym}）\n"
        f"法定代表人：{person2}\n"
        f"保证人：{guarantor}\n"
        f"案号：{case_no}\n"
        f"合同编号：{contract_no}\n"
        f"联系电话：{phone}  邮箱：{email}\n"
        f"身份证号：{_id_card(index)}\n"
        f"根据{statute}第五百零九条，当事人应当遵循诚信原则。\n"
        f"签字：{person}\n"
        f"| 姓名 | {person2} |\n"
    )
    if bilingual:
        text += (
            f"Party A: {acronym} Holdings Ltd. (\"{acronym}\")\n"
            "Governing Law: State of New York. Section 10(b) is cited only as a statute.\n"
        )
    surface_phone = phone
    if ocr:
        text = text.replace("合同编号", "合 同 编 号").replace(phone, " ".join(phone))
        surface_phone = " ".join(phone)
    parties = [
        (company, "COMPANY", "party_a"),
        (alias, "COMPANY", "party_a"),
        (acronym, "COMPANY", "party_a"),
        (other, "COMPANY", "party_b"),
        (other_alias, "COMPANY", "party_b"),
        (other_acronym, "COMPANY", "party_b"),
        (person, "PERSON", "person_a"),
        (person2, "PERSON", "person_b"),
        (guarantor, "PERSON", "guarantor"),
        (address, "ADDRESS", "address_a"),
        (case_no, "CASE_NO", "case_no"),
        (contract_no, "CONTRACT_NO", "contract_no"),
        (email, "EMAIL", "email"),
        (_id_card(index), "ID_CARD", "id_card"),
        (surface_phone, "PHONE", "phone"),
    ]
    if bilingual:
        parties.append((f"{acronym} Holdings Ltd", "COMPANY", "party_a"))
    entities = []
    for surface, category, cluster_id in parties:
        entities.extend(_mentions(text, surface, category, cluster_id))
    entities = _drop_contained(entities)
    split = "dev" if index < 40 else "blind_test"
    return {
        "id": f"zhv2_{index:03d}",
        "split": split,
        "language": "bilingual" if bilingual else "zh",
        "doc_type": kind,
        "ocr_noise": ocr,
        "negative_protected": [statute, court, "原告", "被告", "法定代表人", "Governing Law", "Section 10(b)", "Party A"],
        "text": text,
        "entities": entities,
        "corpus": "zh_synth_v2",
    }


def build(total: int = 108) -> dict:
    docs = [build_doc(index) for index in range(total)]
    for split in ("dev", "blind_test"):
        folder = DATA / split
        folder.mkdir(parents=True, exist_ok=True)
        subset = [doc for doc in docs if doc["split"] == split]
        (folder / "gold.json").write_text(json.dumps(subset, ensure_ascii=False, indent=2), encoding="utf-8")
        for doc in subset:
            (folder / f"{doc['id']}.txt").write_text(doc["text"], encoding="utf-8")
    manifest = {
        "corpus": "zh_synth_v2",
        "total": total,
        "dev": sum(1 for doc in docs if doc["split"] == "dev"),
        "blind_test": sum(1 for doc in docs if doc["split"] == "blind_test"),
        "sha256": hashlib.sha256(json.dumps([doc["id"] for doc in docs]).encode()).hexdigest(),
        "gold_policy": "Every party mention is annotated, including aliases, acronyms, guarantors, and bilingual Holdings forms.",
        "v1_preserved": "eval_suite/datasets/dev and eval_suite/datasets/blind_test",
    }
    (DATA / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    print(json.dumps(build(), indent=2))
