# -*- coding: utf-8 -*-
"""Build the ZH/EN/bilingual legal acceptance corpus."""

from __future__ import annotations

import json
from pathlib import Path

from docx import Document
from openpyxl import Workbook
import pymupdf
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "documents"
GOLD = ROOT / "gold"


ZH_CONTRACT = """软件许可合同
合同编号：HT-2024-BJ-0091
甲方：北京星河科技有限公司（以下简称‘星河科技’）
法定代表人：张明远
身份证号：110101198506153214
注册地址：北京市海淀区中关村大街27号
联系电话：13800138000
电子邮箱：mingyuan.zhang@example.com
乙方：上海云栖数据科技有限公司
法定代表人：李慧敏
统一社会信用代码：91310000MA1K3XQ12X
银行账号：6222020200112345678
合同金额：人民币500万元
"""

EN_NDA = """MUTUAL NON-DISCLOSURE AGREEMENT
Agreement No.: NDA-2024-US-4418
Disclosing Party: Acme Holdings Ltd. ("Acme")
Receiving Party: Northwind Traders LLC
Authorized Representative: Alice Chen
Email: alice.chen@example.com
Phone: +1 212 555 0199
SSN: 123-45-6789
Passport No.: E12345678
Notice Address: 350 Fifth Avenue, New York, NY 10118
"""

ZH_PLEADING = """民事起诉状
案号：（2024）京01民终123号
原告：王建国
身份证号：110101198506153214
被告：北京星河科技有限公司
诉讼代理人：赵小芳
联系电话：13900139000
住址：北京市朝阳区建国路88号
"""

EN_JUDGMENT = """UNITED STATES DISTRICT COURT
Case No.: 1:24-cv-01882
Plaintiff: Alice Chen
Defendant: Acme Holdings Ltd.
Counsel: Jordan Hale
Email: jordan.hale@example.com
The Court orders Acme Holdings Ltd. to pay USD 250,000.
"""

BILINGUAL = """合资合同 / Joint Venture Agreement
合同编号/Contract No.: JV-2024-SH-INTL-0892
甲方名称（中文）：上海浩远科技集团股份有限公司
Party Name (English): Pacific Horizon Holdings Corporation
法定代表人：陈伟明（Chen Weiming）
身份证号：310115198203156718
Passport No./护照号码：E12345678
Phone/手机号：13817654321
Email/邮箱：weiming.chen@example.com
Registered Address/注册地址：上海市浦东新区世纪大道1088号
"""

GOLD_MAP = {
    "zh_contract.txt": [
        ["CONTRACT_NO", "HT-2024-BJ-0091"],
        ["COMPANY", "北京星河科技有限公司"],
        ["COMPANY", "星河科技"],
        ["PERSON", "张明远"],
        ["ID_CARD", "110101198506153214"],
        ["PHONE", "13800138000"],
        ["EMAIL", "mingyuan.zhang@example.com"],
        ["COMPANY", "上海云栖数据科技有限公司"],
        ["PERSON", "李慧敏"],
        ["BANK_CARD", "6222020200112345678"],
        ["USCC", "91310000MA1K3XQ12X"],
        ["ADDRESS", "北京市海淀区中关村大街27号"],
        ["MONEY", "人民币500万元"],
    ],
    "en_nda.txt": [
        ["CONTRACT_NO", "NDA-2024-US-4418"],
        ["COMPANY", "Acme Holdings Ltd."],
        ["COMPANY", "Acme"],
        ["COMPANY", "Northwind Traders LLC"],
        ["PERSON", "Alice Chen"],
        ["EMAIL", "alice.chen@example.com"],
        ["ID_CARD", "123-45-6789"],
        ["PASSPORT", "E12345678"],
        ["PHONE", "+1 212 555 0199"],
        ["ADDRESS", "350 Fifth Avenue, New York, NY 10118"],
    ],
    "zh_pleading.txt": [
        ["CASE_NO", "（2024）京01民终123号"],
        ["PERSON", "王建国"],
        ["ID_CARD", "110101198506153214"],
        ["COMPANY", "北京星河科技有限公司"],
        ["PERSON", "赵小芳"],
        ["PHONE", "13900139000"],
        ["ADDRESS", "北京市朝阳区建国路88号"],
    ],
    "en_judgment.txt": [
        ["CASE_NO", "1:24-cv-01882"],
        ["PERSON", "Alice Chen"],
        ["COMPANY", "Acme Holdings Ltd."],
        ["PERSON", "Jordan Hale"],
        ["EMAIL", "jordan.hale@example.com"],
        ["MONEY", "USD 250,000"],
    ],
    "bilingual.txt": [
        ["CONTRACT_NO", "JV-2024-SH-INTL-0892"],
        ["COMPANY", "上海浩远科技集团股份有限公司"],
        ["COMPANY", "Pacific Horizon Holdings Corporation"],
        ["PERSON", "陈伟明"],
        ["ID_CARD", "310115198203156718"],
        ["PASSPORT", "E12345678"],
        ["PHONE", "13817654321"],
        ["EMAIL", "weiming.chen@example.com"],
        ["PERSON", "Chen Weiming"],
        ["ADDRESS", "上海市浦东新区世纪大道1088号"],
    ],
}


def _write_pdf(path: Path, text: str) -> None:
    document = pymupdf.open()
    page = document.new_page()
    y = 72
    for line in text.splitlines():
        page.insert_text((72, y), line, fontsize=11, fontname="china-s")
        y += 16
    document.save(path)
    document.close()


def _write_scanned_pdf(path: Path, text: str) -> None:
    image = Image.new("RGB", (1240, 1754), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", 28)
    except OSError:
        font = ImageFont.load_default()
    y = 60
    for line in text.splitlines():
        draw.text((60, y), line, fill="black", font=font)
        y += 40
    png = path.with_suffix(".png")
    image.save(png)
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.insert_image(page.rect, filename=str(png))
    document.save(path)
    document.close()
    png.unlink(missing_ok=True)


def main() -> None:
    DOCS.mkdir(parents=True, exist_ok=True)
    GOLD.mkdir(parents=True, exist_ok=True)
    texts = {
        "zh_contract.txt": ZH_CONTRACT,
        "en_nda.txt": EN_NDA,
        "zh_pleading.txt": ZH_PLEADING,
        "en_judgment.txt": EN_JUDGMENT,
        "bilingual.txt": BILINGUAL,
    }
    gold_records = []
    for name, text in texts.items():
        (DOCS / name).write_text(text, encoding="utf-8")
        gold_records.append({"file": name, "language": name.split("_")[0], "entities": GOLD_MAP[name]})

        docx_name = name.replace(".txt", ".docx")
        document = Document()
        for line in text.splitlines():
            document.add_paragraph(line)
        document.save(DOCS / docx_name)
        gold_records.append({"file": docx_name, "language": name.split("_")[0], "entities": GOLD_MAP[name]})

        pdf_name = name.replace(".txt", ".pdf")
        _write_pdf(DOCS / pdf_name, text)
        gold_records.append({"file": pdf_name, "language": name.split("_")[0], "entities": GOLD_MAP[name]})

    workbook = Workbook()
    sheet = workbook.active
    sheet["A1"] = "当事人"
    sheet["B1"] = "张明远"
    sheet["A2"] = "手机号"
    sheet["B2"] = "13800138000"
    sheet["A3"] = "公司"
    sheet["B3"] = "北京星河科技有限公司"
    workbook.save(DOCS / "zh_table.xlsx")
    gold_records.append({
        "file": "zh_table.xlsx",
        "language": "zh",
        "entities": [["PERSON", "张明远"], ["PHONE", "13800138000"], ["COMPANY", "北京星河科技有限公司"]],
    })

    _write_scanned_pdf(DOCS / "zh_scanned.pdf", "法定代表人：张明远\n手机号：13800138000\n公司：北京星河科技有限公司")
    gold_records.append({
        "file": "zh_scanned.pdf",
        "language": "zh",
        "entities": [["PERSON", "张明远"], ["PHONE", "13800138000"], ["COMPANY", "北京星河科技有限公司"]],
        "scanned": True,
    })

    (GOLD / "gold.json").write_text(json.dumps(gold_records, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {len(gold_records)} gold records")


if __name__ == "__main__":
    main()
