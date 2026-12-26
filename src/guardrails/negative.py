# -*- coding: utf-8 -*-
"""H3 negative-control filter: statutes, roles, courts, and legal boilerplate."""

from __future__ import annotations

import re

EN_PUBLIC_OR_ROLE = frozenset({
    "the court", "court", "the government", "government", "the commission", "commission",
    "the convention", "convention", "fundamental freedoms", "the applicant", "the applicants",
    "applicant", "applicants", "first applicant", "second applicant", "the first applicant",
    "the second applicant", "he", "she", "him", "her", "his", "hers", "they", "them",
    "lawyer", "lawyers", "judge", "judges", "president", "chamber", "parties", "party",
    "public prosecutor", "prosecutor", "the bank", "bank",
    "court of cassation", "state security court", "european court of human rights",
    "european commission of human rights",
})

ROLE_WORDS = frozenset({
    "原告", "被告", "上诉人", "被上诉人", "申请人", "被申请人", "第三人", "证人",
    "法定代表人", "委托代理人", "诉讼代理人", "联系人", "经办人", "负责人",
    "甲方", "乙方", "丙方", "丁方", "债权人", "债务人", "保证人", "担保人",
    "出借人", "借款人", "出租人", "承租人", "许可人", "被许可人", "受让人",
    "转让人", "买方", "卖方", "披露方", "接收方",
    "Plaintiff", "Defendant", "Appellant", "Appellee", "Petitioner", "Respondent",
    "Claimant", "Witness", "Counsel", "Attorney", "Buyer", "Seller", "Licensor",
    "Licensee", "Guarantor", "Guarantee", "Party A", "Party B", "Disclosing Party",
    "Receiving Party", "Assignor", "Assignee", "Landlord", "Tenant",
})

BOILERPLATE = frozenset({
    "违约金", "不可抗力", "保密信息", "生效日期", "管辖法律", "适用法律",
    "争议解决", "知识产权", "商业秘密", "Force Majeure", "Confidential Information",
    "Effective Date", "Governing Law", "Applicable Law", "Intellectual Property",
    "Trade Secret", "Whereas", "Now Therefore", "hereinafter", "including without limitation",
})

STATUTE_PATTERNS = (
    re.compile(r"《[^》]{1,40}》"),
    re.compile(r"\bSection\s+\d+[A-Za-z0-9().\-]*", re.IGNORECASE),
    re.compile(r"\b(?:GDPR|CCPA|HIPAA|SOX|FCPA|EAR|ITAR)\b"),
    re.compile(r"\b(?:Article|Art\.)\s+\d+[A-Za-z0-9().\-]*", re.IGNORECASE),
    re.compile(r"第[一二三四五六七八九十百千0-9]+条"),
)

COURT_OR_REGULATOR = re.compile(
    r"(?:"
    r"[\u4e00-\u9fff]{2,20}(?:人民法院|仲裁委员会|知识产权局|市场监督管理局|证监会|银保监会)"
    r"|最高人民法院|最高人民检察院"
    r"|[\u4e00-\u9fff]{2,20}人民检察院"
    r"|United States District Court(?: for the [A-Za-z .]+)?"
    r"|SOUTHERN DISTRICT OF NEW YORK"
    r"|State of New York"
    r"|Supreme Court of the United States"
    r"|Securities and Exchange Commission"
    r"|U\.S\. Securities and Exchange Commission"
    r")",
    re.IGNORECASE,
)

_LEADING_PARTICLES = ("在", "于", "至", "到", "向", "对", "与", "和", "及", "由", "从")
_TRAILING_PUNCT = " \t\"'“”‘’（）()。,，;；:：.、"


def is_protected_span(text: str, *, allow_public_override: bool = False) -> bool:
    """Return True when a span must not be redacted unless the user overrides."""
    value = (text or "").strip()
    if not value:
        return True
    if value in ROLE_WORDS or value in BOILERPLATE:
        return True
    if value.casefold() in EN_PUBLIC_OR_ROLE:
        return True
    if re.fullmatch(r"(?:the\s+)?(?:republic|kingdom|state)\s+of\s+[A-Za-z .]+", value, re.IGNORECASE):
        return True
    if re.search(r"\b(?:Court|Commission|Government|Directorate|Ministry)\b", value) and not re.search(
        r"\b(?:Prison|Bank Ltd|Ltd|Limited|Inc)\b", value
    ):
        return True
    if any(pattern.fullmatch(value) for pattern in STATUTE_PATTERNS):
        return True
    if not allow_public_override and COURT_OR_REGULATOR.fullmatch(value):
        return True
    if value in {"人民法", "法院", "法庭"}:
        return True
    if "Section 10(b)" in value or value.startswith("New York"):
        return True
    if value.lower() in {item.lower() for item in BOILERPLATE}:
        return True
    return False


def normalize_span_boundaries(source: str, start: int, end: int) -> tuple[int, int, str] | None:
    """Strip trailing punctuation and leading locative particles such as 在北京."""
    if start < 0 or end > len(source) or start >= end:
        return None
    while start < end and source[start] in _TRAILING_PUNCT:
        start += 1
    while end > start and source[end - 1] in _TRAILING_PUNCT:
        end -= 1
    value = source[start:end]
    for label in ("住址", "住所", "地址", "户籍地"):
        if value.startswith(label) and len(value) > len(label) + 3:
            start += len(label)
            value = source[start:end]
            break
    for particle in _LEADING_PARTICLES:
        if value.startswith(particle) and len(value) > len(particle) + 1:
            remainder = value[len(particle):]
            if remainder[0] >= "\u4e00" or remainder[0].isupper():
                start += len(particle)
                value = source[start:end]
                break
    value = source[start:end].strip()
    if not value:
        return None
    # Recompute exact offsets after strip.
    inner = source.find(value, start)
    if inner < 0 or inner >= end:
        return None
    return inner, inner + len(value), value
