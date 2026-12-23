# -*- coding: utf-8 -*-
"""English legal-role triggers that locate a person or organization value."""

from __future__ import annotations

import re

from ..entity import RecognizedEntity

EN_ROLE_TRIGGERS = (
    "Plaintiff", "Defendant", "Appellant", "Appellee", "Petitioner", "Respondent",
    "Claimant", "Cross-Claimant", "Cross-Defendant", "Third-Party Plaintiff",
    "Third-Party Defendant", "Judgment Creditor", "Judgment Debtor",
    "Debtor", "Creditor", "Guarantor", "Surety", "Mortgagor", "Mortgagee",
    "Pledgor", "Pledgee", "Assignor", "Assignee", "Licensor", "Licensee",
    "Buyer", "Seller", "Purchaser", "Vendor", "Supplier", "Customer",
    "Employer", "Employee", "Contractor", "Subcontractor", "Principal", "Agent",
    "Landlord", "Tenant", "Lessor", "Lessee", "Borrower", "Lender",
    "Insured", "Insurer", "Beneficiary", "Policyholder",
    "Witness", "Expert Witness", "Counsel", "Attorney", "Solicitor", "Barrister",
    "Authorized Representative", "Legal Representative", "Signatory",
    "Contact Person", "Notice Party", "Registered Agent",
    "Executor", "Administrator", "Trustee", "Settlor", "Beneficiary",
    "Petitioner", "Applicant", "Respondent", "Intervenor",
    "Debtor in Possession", "Receiver", "Liquidator",
    "Shareholder", "Director", "Officer", "Partner", "Managing Partner",
    "Disclosing Party", "Receiving Party", "Disclosing Party",
    "Client", "Counterparty", "Opposing Party",
)

_ROLE_ALT = "|".join(re.escape(role) for role in sorted(set(EN_ROLE_TRIGGERS), key=len, reverse=True))
_PERSON_VALUE = r"[A-Z][A-Za-z'’\-]+(?:\s+(?:[A-Z]\.|[A-Z][A-Za-z'’\-]+)){0,4}"
_ORG_VALUE = r"[A-Z][A-Za-z0-9&.,'’\- ]{1,80}?(?:Inc\.?|LLC|L\.L\.C\.|Ltd\.?|Limited|Corp\.?|Corporation|LLP|PLC|GmbH|Co\.,?\s*Ltd\.?)"
_LINE = re.compile(
    rf"(?:^|[\n;])\s*(?:{_ROLE_ALT})\s*[:：]\s*(?P<value>[^\n;]+)",
    re.IGNORECASE | re.MULTILINE,
)
_INLINE_PERSON = re.compile(
    rf"\b(?:{_ROLE_ALT})\s+(?P<value>{_PERSON_VALUE})"
)
_INLINE_ORG = re.compile(
    rf"\b(?:{_ROLE_ALT})\s+(?P<value>{_ORG_VALUE})"
)


def _clean(value: str) -> str:
    return value.strip().rstrip(".,;:)")


def recognize_english_roles(text: str) -> list[RecognizedEntity]:
    entities: list[RecognizedEntity] = []
    seen: set[tuple[int, int]] = set()

    def _push(value: str, start: int, category: str):
        value = _clean(value)
        if not value:
            return
        end = start + len(value)
        if (start, end) in seen:
            return
        seen.add((start, end))
        entities.append(RecognizedEntity(text=value, start=start, end=end, category=category))

    for match in _LINE.finditer(text):
        raw = match.group("value")
        value = _clean(raw)
        start = match.start("value") + (len(raw) - len(raw.lstrip()))
        if re.search(r"(?:Inc\.?|LLC|Ltd\.?|Limited|Corp\.?|Corporation|LLP|GmbH)\b", value):
            _push(value, start, "COMPANY")
        elif re.fullmatch(_PERSON_VALUE, value):
            _push(value, start, "PERSON")
        elif 8 <= len(value) <= 160 and re.search(r"\d", value) and re.search(r"[A-Za-z]", value):
            _push(value, start, "ADDRESS")

    for match in _INLINE_ORG.finditer(text):
        _push(match.group("value"), match.start("value"), "COMPANY")
    for match in _INLINE_PERSON.finditer(text):
        value = match.group("value")
        if value.lower() in {role.lower() for role in EN_ROLE_TRIGGERS}:
            continue
        _push(value, match.start("value"), "PERSON")
    return entities
