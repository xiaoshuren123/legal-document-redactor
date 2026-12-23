# -*- coding: utf-8 -*-
"""Party alias and abbreviation coreference for bilingual legal documents."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..entity import RecognizedEntity

_ZH_ALIAS = re.compile(
    r"(?P<full>[\u4e00-\u9fffA-Za-z0-9（）()]{2,40}?(?:有限公司|股份有限公司|有限责任公司|集团|事务所|研究院|中心|厂|店))"
    r"[（(]\s*(?:以下简称|下称|简称)\s*[‘'\"“]?(?P<alias>[\u4e00-\u9fffA-Za-z0-9]{1,20})[’'\"”]?\s*[）)]"
)
_ZH_ALIAS_REV = re.compile(
    r"(?P<alias>[\u4e00-\u9fffA-Za-z0-9]{1,20})"
    r"[（(]\s*(?:全称|即)\s*[‘'\"“]?(?P<full>[^’'\"”）)]{2,40})[’'\"”]?\s*[）)]"
)
_EN_ALIAS = re.compile(
    r"(?P<full>[A-Z][A-Za-z0-9&.,'’\- ]{2,80}?(?:Inc\.?|LLC|L\.L\.C\.|Ltd\.?|Limited|Corp\.?|Corporation|LLP|PLC|GmbH))"
    r"\s*[\(（]\s*(?:hereinafter(?:\s+referred\s+to\s+as)?|hereafter|“|\"|'|‘)?"
    r"\s*[\"'“‘]?(?P<alias>[A-Z][A-Za-z0-9&.\- ]{1,40})[\"'”’]?\s*[\)）]",
    re.IGNORECASE,
)
_EN_QUOTED = re.compile(
    r"(?P<full>[A-Z][A-Za-z0-9&.,'’\- ]{2,80}?(?:Inc\.?|LLC|Ltd\.?|Limited|Corp\.?|Corporation))"
    r"\s*\(\s*['\"“‘](?P<alias>[^'\"”’]{1,40})['\"”’]\s*\)"
)


@dataclass(frozen=True)
class AliasLink:
    canonical: str
    alias: str
    category: str
    start: int
    end: int


def find_alias_links(text: str) -> tuple[AliasLink, ...]:
    links: list[AliasLink] = []
    for pattern, category in (
        (_ZH_ALIAS, "COMPANY"),
        (_ZH_ALIAS_REV, "COMPANY"),
        (_EN_ALIAS, "COMPANY"),
        (_EN_QUOTED, "COMPANY"),
    ):
        for match in pattern.finditer(text):
            full = match.group("full").strip()
            alias = match.group("alias").strip()
            if not full or not alias or full == alias:
                continue
            links.append(
                AliasLink(
                    canonical=full,
                    alias=alias,
                    category=category,
                    start=match.start("alias"),
                    end=match.end("alias"),
                )
            )
    # Person bilingual: 陈伟明（Chen Weiming）
    for match in re.finditer(
        r"(?P<zh>[\u4e00-\u9fff]{2,4})[（(](?P<en>[A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){0,3})[）)]",
        text,
    ):
        links.append(
            AliasLink(
                canonical=match.group("zh"),
                alias=match.group("en"),
                category="PERSON",
                start=match.start("en"),
                end=match.end("en"),
            )
        )
    return tuple(links)


def expand_alias_entities(text: str, entities: list[RecognizedEntity]) -> list[RecognizedEntity]:
    """Ensure aliases discovered by legal patterns are present as grounded spans."""
    existing = {(item.start, item.end, item.text) for item in entities}
    extra = list(entities)
    for link in find_alias_links(text):
        key = (link.start, link.end, link.alias)
        if key not in existing and text[link.start:link.end] == link.alias:
            extra.append(
                RecognizedEntity(
                    text=link.alias,
                    start=link.start,
                    end=link.end,
                    category=link.category,
                )
            )
            existing.add(key)
        # Also ground the canonical full name if present.
        cursor = 0
        while True:
            index = text.find(link.canonical, cursor)
            if index < 0:
                break
            key_full = (index, index + len(link.canonical), link.canonical)
            if key_full not in existing:
                extra.append(
                    RecognizedEntity(
                        text=link.canonical,
                        start=index,
                        end=index + len(link.canonical),
                        category=link.category,
                    )
                )
                existing.add(key_full)
            cursor = index + len(link.canonical)
    return extra


def canonical_map(text: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for link in find_alias_links(text):
        mapping[link.alias] = link.canonical
        mapping[link.canonical] = link.canonical
    return mapping
