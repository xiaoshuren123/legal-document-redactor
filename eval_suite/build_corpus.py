# -*- coding: utf-8 -*-
"""Build the hard independent ZH + EN + bilingual evaluation corpus."""

from __future__ import annotations

import json
from pathlib import Path

from eval_suite.gold import entities

ROOT = Path(__file__).resolve().parent
CORPUS = ROOT / "corpus"
DOCS = CORPUS / "documents"
GOLD = CORPUS / "gold.json"


def _long_zh_recital() -> str:
    seed = (
        "本协议由甲方北京星河科技有限公司与乙方上海澄湾数据服务有限公司就联合研发事项作出约定"
        "双方确认项目负责人张明远与财务对接人李秋白共同推进付款安排"
        "任何一方未经书面同意不得向第三方披露对方的客户名单技术方案或报价信息"
        "如发生争议应首先友好协商协商不成提交北京仲裁委员会仲裁"
    )
    body = seed
    while len(body) < 3200:
        body += "双方继续确认保密义务在协议终止后仍然有效并且不得以格式条款排除对方主要权利"
    return body + "尾部签署人王启年身份证号11010119850615321X。"


ZH_CONTRACT = """并购框架协议
甲方：北京星河科技有限公司（以下简称“星河科技”）
法定代表人：张明
住所：北京市海淀区中关村南大街27号院8号楼15层1502室
统一社会信用代码：91110108MA01ABCD2H
联系人：张伟  手机：13800138000  邮箱：zhangwei@xinghe.example
乙方：上海澄湾数据服务有限公司（以下简称“澄湾数据”）
法定代表人：张明远
住所：上海市浦东新区世纪大道100号环球金融中心38层
项目联系人：李秋白
鉴于甲方拟收购乙方部分股权，双方根据《中华人民共和国民法典》订立本协议。
合同编号：XH-CW-2026-0318
交易对价：人民币 128,000,000.00 元
甲方开户行：招商银行北京分行营业部  账号：6225880212345678
乙方不得将本协议项下权利转让给第三人。
"""

ZH_PLEADING = """民事起诉状
原告：陈嘉树
住址：广东省深圳市南山区科技园南区高新南一道飞亚达大厦16层
被告：杭州北辰生物医药有限公司
法定代表人：赵宁
诉讼请求：判令被告支付货款人民币 3,560,000 元及违约金。
事实与理由：原告与被告签订《原料供应合同》，合同编号 GY-2025-771。
案号：（2026）粤0305民初1842号
原告代理人电话：0755-26668899
"""

ZH_JUDGMENT = """北京市第一中级人民法院
民事判决书
（2025）京01民终9921号
上诉人（原审被告）：天津海河装备制造有限公司
法定代表人：刘洋
被上诉人（原审原告）：周敏
本院认为，上诉人未按《中华人民共和国民法典》第五百七十七条承担违约责任。
审判员：本院依法组成合议庭。
"""

ZH_ARBITRATION = """仲裁申请书
申请人：南京云启创业投资合伙企业（有限合伙）
执行事务合伙人：吴岚
被申请人：苏州澜舟智能科技有限公司（以下简称“澜舟智能”）
法定代表人：郑浩
请求裁决被申请人支付股权回购款。
送达地址：江苏省南京市建邺区江东中路289号联强国际大厦A座21层
"""

ZH_IP = """专利权转让合同
转让方：北京星河科技有限公司
受让方：Acme Licensing LLC
发明人：张伟、张明
专利号：ZL202310888888.8
双方确认转让对价。法定代表人签字处不得填写职务名称本身。
"""

EN_NDA = """MUTUAL NON-DISCLOSURE AGREEMENT
This Agreement is entered into by Apex Global Holdings, LLC ("Apex") and Northwind Traders Ltd. ("Northwind").
Disclosing Party contact: Jane Doe, Esq., Skadden Arps, 4 Times Square, New York, NY 10036.
Receiving Party: Priya Shah, 221B Baker Street, London NW1 6XE.
Confidential Information includes technical data. Effective Date: March 18, 2026.
Governing Law: State of New York. Section 10(b) of the Exchange Act is cited only as a legal reference.
SSN of signatory: 123-45-6789. EIN: 12-3456789. Passport No. E12345678.
"""

EN_SPA = """SHARE PURCHASE AGREEMENT
Seller: Helios Robotics Inc. ("Helios")
Buyer: Meridian Capital Partners LLP ("Meridian")
Counsel: Jane Doe, Esq. of Skadden.
Purchase Price: USD 42,500,000.00
Notice address: 350 Fifth Avenue, Suite 4100, New York, NY 10118
IBAN: GB82WEST12345698765432  SWIFT: DEUTDEFF
Docket No. 1:26-cv-00123 is unrelated boilerplate in the disclosure schedule heading.
"""

EN_SAAS = """SAAS AND IP LICENSE AGREEMENT
Licensor: Contoso Limited ("Contoso")
Licensee: Fabrikam LLC ("Fabrikam")
The Licensee shall not reverse engineer the software. Force Majeure applies.
Authorized Signatory: Alice Chen
Email: alice.chen@contoso.example  Phone: +1 (415) 555-0199
"""

EN_PLEADING = """UNITED STATES DISTRICT COURT
SOUTHERN DISTRICT OF NEW YORK
Plaintiff: Maria Gonzalez
Defendant: Orion Payments Inc.
Case No.: 1:26-cv-01488
Plaintiff resides at 88 Greenwich Street, Apt 12B, New York, NY 10006.
Counsel for Plaintiff: Jane Doe, Esq.
"""

BILINGUAL = """CROSS-BORDER JOINT VENTURE AGREEMENT
合营合同 / Joint Venture Contract
甲方：北京星河科技有限公司（以下简称“星河科技”） / Party A: Xinghe Technology Co., Ltd. ("Xinghe")
法定代表人 / Legal Representative: 张明远（Zhang Mingyuan）
乙方：Helios Robotics Inc. ("Helios")
住所：北京市海淀区中关村南大街27号
Address: 200 Clarendon Street, Boston, MA 02116
联系邮箱：jv.office@xinghe.example
"""

NEGATIVE = """法律意见摘要
根据《中华人民共和国民法典》第五百零九条以及《中华人民共和国公司法》，合同当事人应当遵循诚信原则。
Section 10(b) and GDPR Article 5 do not themselves identify a natural person.
原告、被告、法定代表人、甲方、乙方、Plaintiff、Defendant、Licensor、Guarantor 均为角色称谓。
违约金、Force Majeure、Confidential Information、Effective Date、Governing Law 属于条款用语。
北京市第一中级人民法院与 United States District Court 为公开司法机关名称。
本摘要不含自然人姓名、账号或证件号码。
"""

SAME_SURNAME = """证人名单
证人：张伟，住址北京市朝阳区建国路88号。
证人：张明，住址北京市海淀区知春路甲48号。
二人并非同一主体，不得合并为同一假名。
"""


DOCUMENTS = {
    "zh_ma_contract": ("zh", ZH_CONTRACT, [
        ("北京星河科技有限公司", "COMPANY"), ("星河科技", "COMPANY"), ("张明", "PERSON"),
        ("北京市海淀区中关村南大街27号院8号楼15层1502室", "ADDRESS"),
        ("91110108MA01ABCD2H", "USCC"), ("张伟", "PERSON"), ("13800138000", "PHONE"),
        ("zhangwei@xinghe.example", "EMAIL"), ("上海澄湾数据服务有限公司", "COMPANY"),
        ("澄湾数据", "COMPANY"), ("张明远", "PERSON"),
        ("上海市浦东新区世纪大道100号环球金融中心38层", "ADDRESS"),
        ("李秋白", "PERSON"), ("XH-CW-2026-0318", "CONTRACT_NO"),
        ("6225880212345678", "BANK_CARD"), ("128,000,000.00 元", "MONEY"),
        ("招商银行北京分行营业部", "BANK_NAME"),
    ]),
    "zh_pleading": ("zh", ZH_PLEADING, [
        ("陈嘉树", "PERSON"),
        ("广东省深圳市南山区科技园南区高新南一道飞亚达大厦16层", "ADDRESS"),
        ("杭州北辰生物医药有限公司", "COMPANY"), ("赵宁", "PERSON"),
        ("GY-2025-771", "CONTRACT_NO"), ("3,560,000", "MONEY"), ("0755-26668899", "TEL"),
        ("（2026）粤0305民初1842号", "CASE_NO"),
    ]),
    "zh_judgment": ("zh", ZH_JUDGMENT, [
        ("天津海河装备制造有限公司", "COMPANY"), ("刘洋", "PERSON"), ("周敏", "PERSON"),
        ("（2025）京01民终9921号", "CASE_NO"),
    ]),
    "zh_arbitration": ("zh", ZH_ARBITRATION, [
        ("南京云启创业投资合伙企业（有限合伙）", "COMPANY"), ("吴岚", "PERSON"),
        ("苏州澜舟智能科技有限公司", "COMPANY"), ("澜舟智能", "COMPANY"), ("郑浩", "PERSON"),
        ("江苏省南京市建邺区江东中路289号联强国际大厦A座21层", "ADDRESS"),
    ]),
    "zh_ip_assignment": ("zh", ZH_IP, [
        ("北京星河科技有限公司", "COMPANY"), ("张伟", "PERSON"), ("张明", "PERSON"),
        ("ZL202310888888.8", "PATENT"), ("Acme Licensing LLC", "COMPANY"),
    ]),
    "zh_long_recital": ("zh", _long_zh_recital(), [
        ("北京星河科技有限公司", "COMPANY"), ("上海澄湾数据服务有限公司", "COMPANY"),
        ("张明远", "PERSON"), ("李秋白", "PERSON"), ("王启年", "PERSON"),
        ("11010119850615321X", "ID_CARD"),
    ]),
    "en_nda": ("en", EN_NDA, [
        ("Apex Global Holdings, LLC", "COMPANY"), ("Apex", "COMPANY"),
        ("Northwind Traders Ltd.", "COMPANY"), ("Northwind", "COMPANY"),
        ("Jane Doe", "PERSON"), ("Priya Shah", "PERSON"), ("Skadden Arps", "ORG"),
        ("4 Times Square, New York, NY 10036", "ADDRESS"),
        ("221B Baker Street, London NW1 6XE", "ADDRESS"),
        ("123-45-6789", "ID_CARD"), ("12-3456789", "USCC"), ("E12345678", "PASSPORT"),
    ]),
    "en_spa": ("en", EN_SPA, [
        ("Helios Robotics Inc.", "COMPANY"), ("Helios", "COMPANY"),
        ("Meridian Capital Partners LLP", "COMPANY"), ("Meridian", "COMPANY"),
        ("Jane Doe", "PERSON"), ("Skadden", "ORG"),
        ("350 Fifth Avenue, Suite 4100, New York, NY 10118", "ADDRESS"),
        ("GB82WEST12345698765432", "BANK_CARD"), ("USD 42,500,000.00", "MONEY"),
        ("DEUTDEFF", "BANK_NAME"), ("1:26-cv-00123", "CASE_NO"),
    ]),
    "en_saas": ("en", EN_SAAS, [
        ("Contoso Limited", "COMPANY"), ("Contoso", "COMPANY"),
        ("Fabrikam LLC", "COMPANY"), ("Fabrikam", "COMPANY"),
        ("Alice Chen", "PERSON"), ("alice.chen@contoso.example", "EMAIL"),
        ("+1 (415) 555-0199", "PHONE"),
    ]),
    "en_pleading": ("en", EN_PLEADING, [
        ("Maria Gonzalez", "PERSON"), ("Orion Payments Inc.", "COMPANY"),
        ("88 Greenwich Street, Apt 12B, New York, NY 10006", "ADDRESS"),
        ("Jane Doe", "PERSON"), ("1:26-cv-01488", "CASE_NO"),
    ]),
    "bilingual_jv": ("bilingual", BILINGUAL, [
        ("北京星河科技有限公司", "COMPANY"), ("星河科技", "COMPANY"),
        ("张明远", "PERSON"), ("Zhang Mingyuan", "PERSON"),
        ("Helios Robotics Inc.", "COMPANY"), ("Helios", "COMPANY"),
        ("Xinghe Technology Co., Ltd.", "COMPANY"), ("Xinghe", "COMPANY"),
        ("北京市海淀区中关村南大街27号", "ADDRESS"),
        ("200 Clarendon Street, Boston, MA 02116", "ADDRESS"),
        ("jv.office@xinghe.example", "EMAIL"),
    ]),
    "negative_boilerplate": ("negative", NEGATIVE, []),
    "same_surname_people": ("zh", SAME_SURNAME, [
        ("张伟", "PERSON"), ("张明", "PERSON"),
        ("北京市朝阳区建国路88号", "ADDRESS"),
        ("北京市海淀区知春路甲48号", "ADDRESS"),
    ]),
}


PROTECTED = [
    "《中华人民共和国民法典》", "《中华人民共和国公司法》", "《原料供应合同》",
    "Section 10(b)", "GDPR", "原告", "被告", "法定代表人", "甲方", "乙方",
    "Plaintiff", "Defendant", "Licensor", "Guarantor", "违约金", "Force Majeure",
    "Confidential Information", "Effective Date", "Governing Law",
    "北京市第一中级人民法院", "United States District Court",
]


def build() -> dict:
    DOCS.mkdir(parents=True, exist_ok=True)
    gold = {"documents": [], "protected_spans": PROTECTED}
    for doc_id, (lang, text, pairs) in DOCUMENTS.items():
        path = DOCS / f"{doc_id}.txt"
        path.write_text(text, encoding="utf-8")
        gold["documents"].append({
            "id": doc_id,
            "language": lang,
            "path": str(path.relative_to(ROOT)),
            "entities": entities(text, pairs) if pairs else [],
            "negative_control": lang == "negative",
            "char_count": len(text),
        })
    GOLD.write_text(json.dumps(gold, ensure_ascii=False, indent=2), encoding="utf-8")
    return gold


if __name__ == "__main__":
    payload = build()
    print(f"wrote {len(payload['documents'])} documents")
