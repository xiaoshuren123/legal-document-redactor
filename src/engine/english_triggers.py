# -*- coding: utf-8 -*-
"""English legal role triggers that locate the following party name."""

from __future__ import annotations

import re

from ..entity import RecognizedEntity


ENGLISH_ROLE_TRIGGERS = (
    "Plaintiff",
    "Defendant",
    "Petitioner",
    "Respondent",
    "Appellant",
    "Appellee",
    "Claimant",
    "Applicant",
    "Licensor",
    "Licensee",
    "Assignor",
    "Assignee",
    "Guarantor",
    "Guarantee",
    "Surety",
    "Signatory",
    "Authorized Signatory",
    "Authorized Representative",
    "Counsel",
    "Attorney",
    "Witness",
    "Notary",
    "Buyer",
    "Seller",
    "Landlord",
    "Tenant",
    "Lessor",
    "Lessee",
    "Lender",
    "Borrower",
    "Employer",
    "Employee",
    "Contractor",
    "Subcontractor",
    "Supplier",
    "Customer",
    "Vendor",
    "Purchaser",
    "Disclosing Party",
    "Receiving Party",
    "Discloser",
    "Recipient",
    "Provider",
    "Client",
    "Principal",
    "Agent",
    "Trustee",
    "Beneficiary",
    "Executor",
    "Administrator",
    "Shareholder",
    "Director",
    "Officer",
    "Partner",
    "Member",
    "Manager",
    "Representative",
    "Contact Person",
    "Attention",
    "Attn",
)

_ROLE_ALT = "|".join(
    sorted((re.escape(item) for item in ENGLISH_ROLE_TRIGGERS), key=len, reverse=True)
)
_PERSON_VALUE = r"[A-Z][A-Za-z'’.\-]+(?:[ \t]+(?:[A-Z]\.|[A-Z][A-Za-z'’.\-]+)){0,4}"
_ORG_VALUE = (
    r"[A-Z][A-Za-z0-9&.,'’\-]+(?:[ \t]+[A-Z][A-Za-z0-9&.,'’\-]+){0,8}"
    r"(?:[ \t]+(?:Inc\.?|LLC|L\.L\.C\.|Ltd\.?|Limited|Corp\.?|Corporation|LLP|PLC|GmbH|Pte\.?[ \t]+Ltd\.?))?"
)

_ROLE_LINE = re.compile(
    rf"(?P<role>{_ROLE_ALT})\s*[:：]\s*(?P<value>{_ORG_VALUE}|{_PERSON_VALUE})",
    re.IGNORECASE,
)
_ROLE_INLINE = re.compile(
    rf"\b(?P<role>{_ROLE_ALT})\s+(?P<value>{_PERSON_VALUE})\b"
)
_ORG_SUFFIX = re.compile(
    r"(?:Inc\.?|Incorporated|Corp\.?|Corporation|LLC|L\.L\.C\.|LLP|"
    r"Ltd\.?|Limited|PLC|Pte\.?\s+Ltd\.?|GmbH|Company|Co\.)$",
    re.IGNORECASE,
)
_PUBLIC = re.compile(
    r"\b(?:Court|Tribunal|Commission|Ministry|Department|Authority|Government)\b",
    re.IGNORECASE,
)
_STOP_VALUES = {
    "the", "this", "that", "party", "parties", "agreement", "contract",
    "company", "corporation", "plaintiff", "defendant",
}


def _category_for(value: str) -> str:
    if _ORG_SUFFIX.search(value) or (" " in value and value[:1].isupper() and any(
        token[:1].isupper() for token in value.split()[1:]
    ) and not re.fullmatch(_PERSON_VALUE, value)):
        if _PUBLIC.search(value):
            return "ORG"
        return "COMPANY"
    if _ORG_SUFFIX.search(value):
        return "COMPANY"
    return "PERSON" if re.fullmatch(_PERSON_VALUE, value) else "COMPANY"


def recognize_english_triggers(text: str) -> list[RecognizedEntity]:
    entities: list[RecognizedEntity] = []
    if not text:
        return entities
    seen: set[tuple[int, int]] = set()
    for pattern in (_ROLE_LINE, _ROLE_INLINE):
        for match in pattern.finditer(text):
            value = match.group("value").strip(" ,;")
            if not value or value.lower() in _STOP_VALUES:
                continue
            start = match.start("value")
            end = start + len(value)
            if (start, end) in seen:
                continue
            seen.add((start, end))
            category = "COMPANY" if _ORG_SUFFIX.search(value) else _category_for(value)
            if category == "COMPANY" and _PUBLIC.search(value):
                category = "ORG"
            entities.append(RecognizedEntity(text[start:end], start, end, category))
    return entities
