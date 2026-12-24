# -*- coding: utf-8 -*-
"""Party alias and abbreviation coreference for Chinese and English contracts."""

from __future__ import annotations

import re

from .types import AliasCluster


_ZH_ALIAS = re.compile(
    r"(?P<full>[\u4e00-\u9fffA-Za-z0-9（）()]{4,40})"
    r"[（(]\s*(?:以下简?称|下称|简称)\s*[‘'\"“]?"
    r"(?P<alias>[\u4e00-\u9fffA-Za-z0-9]{2,20})"
    r"[’'\"”]?"
    r"(?:[，,]\s*(?:英文缩写|缩写)\s*(?P<acronym>[A-Z]{2,8}))?"
    r"\s*[)）]"
)
_EN_ALIAS = re.compile(
    r"(?P<full>[A-Z][A-Za-z0-9&.,'’\- ]{2,60}?)"
    r"\s*[\(（]\s*(?:hereinafter(?:\s+referred\s+to\s+as)?|hereafter|short(?:ly)?(?:\s+as)?|"
    r"the)?\s*[‘'\"“](?P<alias>[A-Za-z0-9][A-Za-z0-9 .&\-]{1,40})[’'\"”]\s*[\)）]",
    re.IGNORECASE,
)
_EN_QUOTED = re.compile(
    r"(?P<full>[A-Z][A-Za-z0-9&.'’\-]+(?:\s+[A-Z][A-Za-z0-9&.'’\-]+){0,6}"
    r"(?:\s+(?:Inc\.?|LLC|Ltd\.?|Limited|Corp\.?|Corporation))?)"
    r"\s*\(\s*[‘'\"“](?P<alias>[^’'\"”]{2,40})[’'\"”]\s*\)"
)
_ROLE_PREFIX = re.compile(
    r"^(?:Plaintiff|Defendant|Petitioner|Respondent|Licensor|Licensee|"
    r"Guarantor|Buyer|Seller|and|or)\s+",
    re.IGNORECASE,
)


def extract_alias_clusters(text: str) -> tuple[AliasCluster, ...]:
    clusters: list[AliasCluster] = []
    if not text:
        return ()

    def _add(full: str, alias: str, category: str) -> None:
        full = full.strip(" ,;:：")
        alias = alias.strip(" ,;:：")
        if not full or not alias or full == alias:
            return
        for cluster in clusters:
            if full in cluster.members or alias in cluster.members:
                cluster.add(full)
                cluster.add(alias)
                if len(full) > len(cluster.canonical):
                    cluster.canonical = full
                return
        cluster = AliasCluster(canonical=full, category=category)
        cluster.add(full)
        cluster.add(alias)
        clusters.append(cluster)

    for match in _ZH_ALIAS.finditer(text):
        full = match.group("full")
        category = "COMPANY" if re.search(r"(公司|集团|银行|事务所|中心|厂)$", full) else "PERSON"
        if re.search(r"(公司|集团|银行|事务所)", full):
            category = "COMPANY"
        _add(full, match.group("alias"), category)
        if match.groupdict().get("acronym"):
            acronym = match.group("acronym")
            _add(full, acronym, category)
            _add(full, f"{acronym} Holdings Ltd", category)
            _add(full, f"{acronym} Holdings Ltd.", category)

    for pattern in (_EN_ALIAS, _EN_QUOTED):
        for match in pattern.finditer(text):
            full = _ROLE_PREFIX.sub("", match.group("full").strip())
            alias = match.group("alias").strip()
            category = "COMPANY" if re.search(
                r"(Inc|LLC|Ltd|Limited|Corp|Corporation|Company|LLP)\.?$",
                full,
                re.IGNORECASE,
            ) else "PERSON"
            if " " in full and full.split()[-1][:1].isupper() and category != "COMPANY":
                if any(token.lower() in {"holdings", "partners", "group"} for token in full.split()):
                    category = "COMPANY"
            _add(full, alias, category)

    return tuple(clusters)


def alias_lookup(clusters: tuple[AliasCluster, ...]) -> dict[str, AliasCluster]:
    mapping: dict[str, AliasCluster] = {}
    for cluster in clusters:
        for member in cluster.members:
            mapping[member] = cluster
    return mapping
