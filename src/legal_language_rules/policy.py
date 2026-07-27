# -*- coding: utf-8 -*-
"""英、日、韩法律文书脱敏的固定字段政策。"""

import re

FOREIGN_MASK_CATEGORIES = frozenset({
    "PERSON",
    "COMPANY",
    "ORG",
    "ADDRESS",
    "ID_CARD",
    "BANK_CARD",
    "PHONE",
    "TEL",
    "EMAIL",
    "BANK_NAME",
    "CONTRACT_NO",
    "ZIP_CODE",
})

# 第一版明确保留：金额、知识产权名称与编号、公开企业登记信息。
FOREIGN_PRESERVE_CATEGORIES = frozenset({
    "MONEY",
    "USCC",
    "PATENT",
    "TRADEMARK",
    "SOFTWARE_COPYRIGHT",
    "PATENT_NAME",
    "TRADEMARK_NAME",
    "SOFTWARE_COPYRIGHT_NAME",
    "WORK_COPYRIGHT_NAME",
})


_PUBLIC_INSTITUTION = {
    "en": re.compile(
        r"\b(?:Court|Tribunal|Arbitration|Ministry|Government|Regulator)\b",
        re.IGNORECASE,
    ),
    "ja": re.compile(r"(?:裁判所|仲裁機関|仲裁協会|仲裁センター|省|庁|委員会|市役所)"),
    "ko": re.compile(r"(?:법원|중재원|중재기관|위원회|정부|규제기관)"),
}

_PRESERVED_FIELD_LABEL = {
    "en": re.compile(
        r"(?:Amount|Price|Contract Value|Company Number|Registration No\.?|"
        r"EIN|Tax ID|Patent No\.?|Patent Name|Trademark No\.?|Trademark Name|"
        r"Copyright Registration|Software Name)\s*[:：]",
        re.IGNORECASE,
    ),
    "ja": re.compile(
        r"(?:契約金額|金額|価格|法人番号|登録番号|税務番号|特許番号|"
        r"特許名称|商標番号|商標名称|著作権登録番号|ソフトウェア名称)\s*[:：]"
    ),
    "ko": re.compile(
        r"(?:계약금액|금액|가격|사업자등록번호|법인등록번호|세무번호|"
        r"특허번호|특허명|상표번호|상표명|저작권등록번호|소프트웨어명)\s*[:：]"
    ),
}


def apply_foreign_policy(entities, language: str | None = None, text: str = ""):
    """只保留英、日、韩第一版允许脱敏的类别。"""
    public_pattern = _PUBLIC_INSTITUTION.get(language)
    preserved_label = _PRESERVED_FIELD_LABEL.get(language)
    kept = []
    for entity in entities:
        if entity.category not in FOREIGN_MASK_CATEGORIES:
            continue
        if (
            public_pattern is not None
            and entity.category in {"COMPANY", "ORG"}
            and public_pattern.search(entity.text)
        ):
            continue
        if preserved_label is not None and text:
            line_start = text.rfind("\n", 0, entity.start) + 1
            prefix = text[line_start:entity.start]
            matches = tuple(preserved_label.finditer(prefix))
            last_colon = max(prefix.rfind(":"), prefix.rfind("："))
            if matches and matches[-1].end() - 1 == last_colon:
                continue
        kept.append(entity)
    return tuple(kept)
