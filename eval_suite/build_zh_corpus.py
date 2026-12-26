# -*- coding: utf-8 -*-
"""Build a 100+ document Chinese/bilingual legal corpus with locked dev/blind_test splits."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "datasets"

COMPANIES = [
    ("北京星河科技有限公司", "星河科技", "XH"),
    ("上海澄湾数据服务有限公司", "澄湾数据", "CW"),
    ("杭州北辰生物医药有限公司", "北辰医药", "BC"),
    ("深圳前海云启投资有限公司", "云启投资", "YQ"),
    ("南京澜舟智能科技有限公司", "澜舟智能", "LZ"),
    ("成都锦江建设集团有限公司", "锦江建设", "JJ"),
]
PEOPLE = ["张明远", "李秋白", "王启年", "赵宁", "陈嘉树", "周敏", "刘洋", "吴岚", "郑浩", "孙倩"]
COURTS = ["北京市第一中级人民法院", "上海市浦东新区人民法院", "广东省深圳市南山区人民法院"]
STATUTES = ["《中华人民共和国民法典》", "《中华人民共和国公司法》", "《中华人民共和国劳动合同法》"]


def _id_card(seed: int) -> str:
    body = f"1101011985{seed % 12 + 1:02d}{(seed % 27) + 1:02d}{seed % 1000:03d}"
    weights = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    check = "10X98765432"
    total = sum(int(body[i]) * weights[i] for i in range(17))
    return body + check[total % 11]


def _doc(index: int) -> dict:
    company, alias, acronym = COMPANIES[index % len(COMPANIES)]
    other, other_alias, other_acronym = COMPANIES[(index + 1) % len(COMPANIES)]
    person = PEOPLE[index % len(PEOPLE)]
    person2 = PEOPLE[(index + 3) % len(PEOPLE)]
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
        f"{court}\n"
        f"{kind}\n"
        f"原告/甲方：{company}（以下简称“{alias}”，英文缩写 {acronym}）\n"
        f"法定代表人：{person}\n"
        f"住所：{address}\n"
        f"被告/乙方：{other}（以下简称“{other_alias}”）\n"
        f"法定代表人：{person2}\n"
        f"保证人：{PEOPLE[(index + 5) % len(PEOPLE)]}\n"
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
            f"Governing Law: State of New York. Section 10(b) is cited only as a statute.\n"
        )
    if ocr:
        text = text.replace("合同编号", "合 同 编 号").replace(phone, " ".join(phone))
    gold = [
        {"text": company, "category": "COMPANY"},
        {"text": alias, "category": "COMPANY"},
        {"text": other, "category": "COMPANY"},
        {"text": person, "category": "PERSON"},
        {"text": person2, "category": "PERSON"},
        {"text": address, "category": "ADDRESS"},
        {"text": case_no, "category": "CASE_NO"},
        {"text": contract_no, "category": "CONTRACT_NO"},
        {"text": email, "category": "EMAIL"},
        {"text": _id_card(index), "category": "ID_CARD"},
    ]
    # Phone may be OCR-spaced; gold keeps the surface form present in the document.
    surface_phone = " ".join(phone) if ocr else phone
    if surface_phone in text:
        gold.append({"text": surface_phone, "category": "PHONE"})
    entities = []
    for item in gold:
        start = text.find(item["text"])
        if start >= 0:
            entities.append({**item, "start": start, "end": start + len(item["text"])})
    split = "dev" if index < 40 else "blind_test"
    return {
        "id": f"zh_{index:03d}",
        "split": split,
        "language": "bilingual" if bilingual else "zh",
        "doc_type": kind,
        "ocr_noise": ocr,
        "negative_protected": [statute, court, "原告", "被告", "法定代表人", "Governing Law", "Section 10(b)"],
        "text": text,
        "entities": entities,
    }


def build(total: int = 108) -> dict:
    docs = [_doc(index) for index in range(total)]
    for split in ("dev", "blind_test"):
        folder = DATA / split
        folder.mkdir(parents=True, exist_ok=True)
        subset = [doc for doc in docs if doc["split"] == split]
        (folder / "gold.json").write_text(json.dumps(subset, ensure_ascii=False, indent=2), encoding="utf-8")
        for doc in subset:
            (folder / f"{doc['id']}.txt").write_text(doc["text"], encoding="utf-8")
    manifest = {
        "total": total,
        "dev": sum(1 for doc in docs if doc["split"] == "dev"),
        "blind_test": sum(1 for doc in docs if doc["split"] == "blind_test"),
        "sha256": hashlib.sha256(json.dumps([doc["id"] for doc in docs]).encode()).hexdigest(),
        "tuning_policy": "Tune only on dev. Never inspect blind_test errors while changing rules.",
    }
    (DATA / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    print(json.dumps(build(), indent=2))
