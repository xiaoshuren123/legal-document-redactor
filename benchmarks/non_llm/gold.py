# -*- coding: utf-8 -*-
"""Synthetic ZH/EN/bilingual gold documents for the non-LLM acceptance benchmark."""

from __future__ import annotations

GOLD_DOCUMENTS = [
    {
        "id": "zh-contract",
        "language": "zh",
        "genre": "contract",
        "text": (
            "技术服务合同\n"
            "甲方：北京星河科技有限公司（以下简称‘星河科技’）\n"
            "法定代表人：张明远\n"
            "住所：北京市海淀区中关村大街1号\n"
            "统一社会信用代码：91110108MA01B2C3X6\n"
            "乙方：上海云栖数据科技有限公司\n"
            "法定代表人：李慧敏\n"
            "联系电话：13800138000\n"
            "电子邮箱：lihuimin@example.com\n"
            "合同编号：XH-2026-001\n"
            "合同金额：人民币500万元\n"
            "星河科技应于2026年3月1日支付首付款。\n"
        ),
        "entities": [
            ("COMPANY", "北京星河科技有限公司"),
            ("COMPANY", "星河科技"),
            ("PERSON", "张明远"),
            ("ADDRESS", "北京市海淀区中关村大街1号"),
            ("COMPANY", "上海云栖数据科技有限公司"),
            ("PERSON", "李慧敏"),
            ("PHONE", "13800138000"),
            ("EMAIL", "lihuimin@example.com"),
            ("CONTRACT_NO", "XH-2026-001"),
            ("MONEY", "500万元"),
            ("USCC", "91110108MA01B2C3X6"),
        ],
    },
    {
        "id": "zh-pleading",
        "language": "zh",
        "genre": "pleading",
        "text": (
            "民事起诉状\n"
            "原告：赵小芳，身份证号：110101199003078515\n"
            "被告：广州信达资产管理有限责任公司\n"
            "法定代表人：王建国\n"
            "诉讼请求：判令被告返还借款人民币120万元。\n"
            "证人：陈可欣\n"
        ),
        "entities": [
            ("PERSON", "赵小芳"),
            ("ID_CARD", "110101199003078515"),
            ("COMPANY", "广州信达资产管理有限责任公司"),
            ("PERSON", "王建国"),
            ("MONEY", "120万元"),
            ("PERSON", "陈可欣"),
        ],
    },
    {
        "id": "zh-judgment",
        "language": "zh",
        "genre": "judgment",
        "text": (
            "北京市海淀区人民法院民事判决书\n"
            "原告北京星河科技有限公司与被告李慧敏合同纠纷一案。\n"
            "委托诉讼代理人：周宁\n"
            "本院查明：被告住址为上海市徐汇区桂平路391号。\n"
        ),
        "entities": [
            ("COMPANY", "北京星河科技有限公司"),
            ("PERSON", "李慧敏"),
            ("PERSON", "周宁"),
            ("ADDRESS", "上海市徐汇区桂平路391号"),
        ],
    },
    {
        "id": "en-nda",
        "language": "en",
        "genre": "nda",
        "text": (
            "Mutual Non-Disclosure Agreement\n"
            "Disclosing Party: Acme Holdings Ltd. (\"Acme\")\n"
            "Receiving Party: Northwind Traders LLC\n"
            "Authorized Signatory: John Smith\n"
            "Notice Address: 350 Fifth Avenue, New York\n"
            "Email: john.smith@example.com\n"
            "Telephone: +1 212 555 0199\n"
            "SSN: 123-45-6789\n"
            "Acme and Northwind Traders LLC agree to protect Confidential Information.\n"
        ),
        "entities": [
            ("COMPANY", "Acme Holdings Ltd."),
            ("COMPANY", "Acme"),
            ("COMPANY", "Northwind Traders LLC"),
            ("PERSON", "John Smith"),
            ("EMAIL", "john.smith@example.com"),
            ("ID_CARD", "123-45-6789"),
            ("PHONE", "+1 212 555 0199"),
            ("ADDRESS", "350 Fifth Avenue, New York"),
        ],
    },
    {
        "id": "en-pleading",
        "language": "en",
        "genre": "pleading",
        "text": (
            "IN THE UNITED STATES DISTRICT COURT\n"
            "Plaintiff: Jane Roe\n"
            "Defendant: Globex Corporation\n"
            "Counsel: Robert Lang\n"
            "Witness: Mary Major\n"
            "Case No.: 1:26-cv-00421\n"
            "Plaintiff Jane Roe resides at 18 King Street, Boston.\n"
        ),
        "entities": [
            ("PERSON", "Jane Roe"),
            ("COMPANY", "Globex Corporation"),
            ("PERSON", "Robert Lang"),
            ("PERSON", "Mary Major"),
            ("CONTRACT_NO", "1:26-cv-00421"),
            ("ADDRESS", "18 King Street, Boston"),
        ],
    },
    {
        "id": "bilingual-agreement",
        "language": "zh-en",
        "genre": "bilingual",
        "text": (
            "Licensor / 许可人：北京星河科技有限公司\n"
            "Licensee / 被许可人：Acme Holdings Ltd.\n"
            "Signatory / 签署人：张明远 / Zhang Mingyuan\n"
            "Contact Email: zhang.mingyuan@example.com\n"
            "Guarantor / 保证人：李慧敏\n"
        ),
        "entities": [
            ("COMPANY", "北京星河科技有限公司"),
            ("COMPANY", "Acme Holdings Ltd."),
            ("PERSON", "张明远"),
            ("PERSON", "Zhang Mingyuan"),
            ("EMAIL", "zhang.mingyuan@example.com"),
            ("PERSON", "李慧敏"),
        ],
    },
]
