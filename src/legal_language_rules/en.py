# -*- coding: utf-8 -*-
"""英文法律文书高精度字段规则。"""

import re

from ._shared import digit_count, labeled_entities, labeled_line_pattern


_PERSON = labeled_line_pattern({
    "Name", "Full Name", "Contact Person", "Attention", "Attn.",
    "Authorized Representative", "Authorized Signatory", "Representative",
    "Director", "Officer", "Counsel", "Attorney", "Witness",
})
_PERSON_VALUE = re.compile(
    r"[A-Z][A-Za-z'’\-]+(?:\s+(?:[A-Z]\.|[A-Z][A-Za-z'’\-]+)){1,4}$"
)

_COMPANY = labeled_line_pattern({
    "Company", "Party", "Buyer", "Seller", "Licensor", "Licensee",
    "Assignor", "Assignee", "Supplier", "Customer", "Employer",
    "Contractor", "Entity", "Organization",
})
_COMPANY_SUFFIX = re.compile(
    r"(?:Inc\.?|Incorporated|Corp\.?|Corporation|LLC|L\.L\.C\.|LLP|"
    r"Ltd\.?|Limited|PLC|Pte\.?\s+Ltd\.?|GmbH)$",
    re.IGNORECASE,
)

_ADDRESS = labeled_line_pattern({
    "Registered Address", "Principal Place of Business", "Business Address",
    "Notice Address", "Address for Service", "Mailing Address", "Residence",
})
_ID_CARD = labeled_line_pattern({
    "Passport No.", "Passport Number", "Social Security No.", "SSN",
    "National ID", "Identity Document No.", "Driver's License No.",
})
_BANK_NAME = labeled_line_pattern({
    "Bank", "Bank Name", "Account With Bank", "Depository Bank", "Branch",
})
_ACCOUNT = labeled_line_pattern({
    "Account No.", "Account Number", "Bank Account", "IBAN", "Routing No.",
    "ABA Routing No.",
})
_SWIFT = labeled_line_pattern({"SWIFT", "BIC"})
_MOBILE = labeled_line_pattern({"Mobile", "Cell", "Mobile Number", "Cell Number"})
_TELEPHONE = labeled_line_pattern({
    "Telephone", "Phone", "Tel.", "Contact Number", "Fax",
})
_CONTRACT = labeled_line_pattern({
    "Agreement No.", "Contract No.", "Reference No.", "Document No.",
    "Purchase Agreement No.",
})

_PUBLIC_INSTITUTION = re.compile(
    r"\b(?:Court|Tribunal|Commission|Ministry|Department|Authority|Government)\b",
    re.IGNORECASE,
)
_BANK_WORD = re.compile(r"\b(?:Bank|Credit Union|Trust|Savings)\b", re.IGNORECASE)
_SWIFT_VALUE = re.compile(r"[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?$")
_CONTRACT_VALUE = re.compile(r"(?=.*[A-Za-z])[A-Za-z0-9][A-Za-z0-9_\-/]{2,39}$")


def _valid_phone(value: str) -> bool:
    return bool(re.fullmatch(r"\+?[0-9() .\-]{7,24}", value)) and 7 <= digit_count(value) <= 15


def recognize(text: str):
    entities = []
    entities += labeled_entities(text, _PERSON, "PERSON", lambda v: bool(_PERSON_VALUE.fullmatch(v)))
    entities += labeled_entities(
        text,
        _COMPANY,
        "COMPANY",
        lambda v: bool(_COMPANY_SUFFIX.search(v)) and not _PUBLIC_INSTITUTION.search(v),
    )
    entities += labeled_entities(
        text, _ADDRESS, "ADDRESS", lambda v: 8 <= len(v) <= 160
    )
    entities += labeled_entities(
        text,
        _ID_CARD,
        "ID_CARD",
        lambda v: bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\-]{4,19}", v)),
    )
    entities += labeled_entities(text, _BANK_NAME, "BANK_NAME", lambda v: bool(_BANK_WORD.search(v)))
    entities += labeled_entities(
        text,
        _ACCOUNT,
        "BANK_CARD",
        lambda v: bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 \-]{5,33}", v)),
    )
    entities += labeled_entities(text, _SWIFT, "BANK_CARD", lambda v: bool(_SWIFT_VALUE.fullmatch(v)))
    entities += labeled_entities(text, _MOBILE, "PHONE", _valid_phone)
    entities += labeled_entities(text, _TELEPHONE, "TEL", _valid_phone)
    entities += labeled_entities(text, _CONTRACT, "CONTRACT_NO", lambda v: bool(_CONTRACT_VALUE.fullmatch(v)))
    return tuple(entities)
