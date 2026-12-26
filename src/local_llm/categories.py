# -*- coding: utf-8 -*-
"""Categories accepted from the local LLM and extra legal-id rules."""

ALLOWED_CATEGORIES = frozenset({
    "PERSON",
    "COMPANY",
    "ORG",
    "ADDRESS",
    "MONEY",
    "ID_CARD",
    "BANK_CARD",
    "PHONE",
    "TEL",
    "BANK_NAME",
    "USCC",
    "CONTRACT_NO",
    "EMAIL",
    "ZIP_CODE",
    "PATENT",
    "TRADEMARK",
    "SOFTWARE_COPYRIGHT",
    "PATENT_NAME",
    "TRADEMARK_NAME",
    "SOFTWARE_COPYRIGHT_NAME",
    "WORK_COPYRIGHT_NAME",
    "DATE",
    "CASE_NO",
    "PASSPORT",
})

CATEGORY_ALIASES = {
    "PER": "PERSON",
    "NAME": "PERSON",
    "人名": "PERSON",
    "姓名": "PERSON",
    "ORG_NAME": "COMPANY",
    "ORGANIZATION": "COMPANY",
    "COMPANY_NAME": "COMPANY",
    "公司": "COMPANY",
    "公司名": "COMPANY",
    "单位": "COMPANY",
    "GPE": "ADDRESS",
    "LOC": "ADDRESS",
    "LOCATION": "ADDRESS",
    "地址": "ADDRESS",
    "身份证": "ID_CARD",
    "身份证号": "ID_CARD",
    "SSN": "ID_CARD",
    "EIN": "ID_CARD",
    "NATIONAL_ID": "ID_CARD",
    "PASSPORT_NO": "PASSPORT",
    "护照": "PASSPORT",
    "护照号": "PASSPORT",
    "PHONE_NUMBER": "PHONE",
    "MOBILE": "PHONE",
    "手机号": "PHONE",
    "EMAIL_ADDRESS": "EMAIL",
    "邮箱": "EMAIL",
    "BANK_ACCOUNT": "BANK_CARD",
    "ACCOUNT": "BANK_CARD",
    "账号": "BANK_CARD",
    "CREDIT_CODE": "USCC",
    "统一社会信用代码": "USCC",
    "CONTRACT": "CONTRACT_NO",
    "合同编号": "CONTRACT_NO",
    "CASE": "CASE_NO",
    "DOCKET": "CASE_NO",
    "案号": "CASE_NO",
    "金额": "MONEY",
    "DATE_TIME": "DATE",
    "日期": "DATE",
}

ROLE_WORDS = frozenset({
    "原告", "被告", "上诉人", "被上诉人", "申请人", "被申请人",
    "第三人", "证人", "法定代表人", "委托代理人", "联系人",
    "甲方", "乙方", "丙方", "丁方", "债权人", "债务人",
    "Plaintiff", "Defendant", "Appellant", "Appellee", "Petitioner",
    "Respondent", "Claimant", "Witness", "Counsel", "Attorney",
    "Buyer", "Seller", "Licensor", "Licensee", "Party A", "Party B",
})


def normalize_category(raw: str) -> str | None:
    if not raw:
        return None
    key = str(raw).strip()
    upper = key.upper().replace(" ", "_").replace("-", "_")
    if upper in ALLOWED_CATEGORIES:
        return upper
    if key in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[key]
    if upper in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[upper]
    return None
