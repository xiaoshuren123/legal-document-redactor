# -*- coding: utf-8 -*-
"""H5 verified coreference: alias merges need definitional or lexical evidence."""

from __future__ import annotations

from dataclasses import dataclass
import re

from ..engine.coreference import extract_alias_clusters
from ..local_llm.coreference import find_alias_links


@dataclass(frozen=True)
class CoreferenceDecision:
    accepted: bool
    reason: str
    canonical: str
    alias: str


def _lexical_containment(left: str, right: str) -> bool:
    a = re.sub(r"\s+", "", left).casefold()
    b = re.sub(r"\s+", "", right).casefold()
    if not a or not b or a == b:
        return False
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if shorter in longer and len(shorter) >= 2:
        return True
    # English abbreviation: Acme vs Acme Holdings Ltd.
    left_tokens = [token for token in re.split(r"[\s,]+", left) if token]
    right_tokens = [token for token in re.split(r"[\s,]+", right) if token]
    if left_tokens and right_tokens:
        if left_tokens[0].casefold() == right_tokens[0].casefold() and min(len(left_tokens), len(right_tokens)) == 1:
            return True
    return False


def _definition_evidence(text: str, left: str, right: str) -> bool:
    clusters = extract_alias_clusters(text)
    members = set()
    for cluster in clusters:
        if left in cluster.members and right in cluster.members:
            return True
        members |= set(cluster.members)
    for link in find_alias_links(text):
        pair = {link.canonical, link.alias}
        if left in pair and right in pair:
            return True
    # Explicit bilingual person pattern: 陈伟明（Chen Weiming）
    pattern = re.compile(
        re.escape(left) + r"[（(]" + re.escape(right) + r"[)）]|"
        + re.escape(right) + r"[（(]" + re.escape(left) + r"[)）]"
    )
    return bool(pattern.search(text))


def verify_alias_link(text: str, left: str, right: str, *, category: str = "COMPANY") -> CoreferenceDecision:
    left = (left or "").strip()
    right = (right or "").strip()
    if not left or not right:
        return CoreferenceDecision(False, "empty", left, right)
    if left == right:
        return CoreferenceDecision(True, "identical", left, right)
    if category == "PERSON":
        # Distinct people who share a surname must never be merged.
        if left != right and not _definition_evidence(text, left, right):
            return CoreferenceDecision(False, "person_no_definition", left, right)
    if re.search(re.escape(right) + r"\s+Holdings\s+Ltd\.?", left) or re.search(re.escape(left) + r"\s+Holdings\s+Ltd\.?", right):
        if _definition_evidence(text, left.replace(" Holdings Ltd.", "").replace(" Holdings Ltd", ""), right) or right in text:
            canonical = left if len(left) >= len(right) else right
            # Prefer the Chinese full name when one side is the Holdings form.
            for candidate in (left, right):
                if "有限公司" in candidate:
                    canonical = candidate
            alias = right if canonical == left else left
            return CoreferenceDecision(True, "defined_acronym_holdings", canonical, alias)
    if _definition_evidence(text, left, right):
        canonical = left if len(left) >= len(right) else right
        for candidate in (left, right):
            if "有限公司" in candidate or candidate.endswith("公司"):
                canonical = candidate
                break
        alias = right if canonical == left else left
        return CoreferenceDecision(True, "definition_pattern", canonical, alias)
    if category != "PERSON" and _lexical_containment(left, right):
        canonical = left if len(left) >= len(right) else right
        alias = right if canonical == left else left
        return CoreferenceDecision(True, "lexical_containment", canonical, alias)
    return CoreferenceDecision(False, "insufficient_evidence", left, right)
