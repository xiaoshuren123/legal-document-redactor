# -*- coding: utf-8 -*-
"""Fuse deterministic legal rules with local-LLM structured extraction."""

from __future__ import annotations

from dataclasses import dataclass

from .dictionaries import DictionarySet, apply_dictionaries
from .entity import RecognizedEntity
from .legal_language_rules.rules import recognize_legal_entities
from .local_llm.coreference import expand_alias_entities
from .local_llm.en_roles import recognize_english_roles
from .local_llm.extra_rules import recognize_extra_identifiers
from .local_llm.extractor import ExtractionResult, extract_entities
from .recognizers import _dedup_and_sort, recognize as recognize_zh_rules


_FORMAT_CATEGORIES = {
    "ID_CARD", "PHONE", "TEL", "BANK_CARD", "USCC", "EMAIL",
    "CONTRACT_NO", "CASE_NO", "PASSPORT", "PATENT", "TRADEMARK",
    "SOFTWARE_COPYRIGHT", "ZIP_CODE",
}


@dataclass(frozen=True)
class HybridHit:
    entity: RecognizedEntity
    provenance: tuple[str, ...]


@dataclass
class HybridResult:
    hits: tuple[HybridHit, ...]
    llm: ExtractionResult | None
    languages: tuple[str, ...]


def _detect_languages(text: str) -> tuple[str, ...]:
    has_zh = any("\u4e00" <= ch <= "\u9fff" for ch in text)
    has_en = any("A" <= ch <= "Z" or "a" <= ch <= "z" for ch in text)
    langs = []
    if has_zh:
        langs.append("zh")
    if has_en:
        langs.append("en")
    return tuple(langs or ("zh",))


def _overlaps(a: RecognizedEntity, b: RecognizedEntity) -> bool:
    return a.start < b.end and b.start < a.end


def fuse_entities(
    text: str,
    *,
    use_llm: bool = True,
    adapter=None,
    dictionaries: DictionarySet | None = None,
    include_dates: bool = False,
    include_money: bool = True,
) -> HybridResult:
    tagged: list[tuple[RecognizedEntity, str]] = []
    languages = _detect_languages(text)

    for entity in recognize_zh_rules(text):
        tagged.append((entity, "rule:zh"))
    if "en" in languages:
        for entity in recognize_legal_entities(text, "en"):
            tagged.append((entity, "rule:en-legal"))
        for entity in recognize_english_roles(text):
            tagged.append((entity, "rule:en-role"))
    for entity in recognize_extra_identifiers(text, include_dates=include_dates):
        tagged.append((entity, "rule:extra-id"))

    llm_result = None
    if use_llm:
        llm_result = extract_entities(text, adapter=adapter)
        rule_entities = [item for item, _ in tagged]
        for entity in llm_result.entities:
            # Keep checksum/format rule hits; let the LLM add semantic entities.
            if entity.category in _FORMAT_CATEGORIES and any(
                _overlaps(entity, rule) and rule.category == entity.category
                for rule in rule_entities
            ):
                continue
            tagged.append((entity, "local-llm"))

    entities = [item for item, _ in tagged]
    entities = expand_alias_entities(text, entities)
    for entity in entities:
        if not any(entity is original or (entity.start == original.start and entity.end == original.end and entity.text == original.text) for original, _ in tagged):
            tagged.append((entity, "rule:alias"))

    if not include_money:
        tagged = [(entity, source) for entity, source in tagged if entity.category != "MONEY"]
    if not include_dates:
        tagged = [(entity, source) for entity, source in tagged if entity.category != "DATE"]

    public_bodies = {
        "UNITED STATES DISTRICT COURT",
        "最高人民法院",
        "北京市第一中级人民法院",
    }
    cleaned = []
    for entity, source in tagged:
        value = entity.text.strip()
        if entity.category in {"COMPANY", "ORG"}:
            for sep in ("（以下简称", "(以下简称", '("', "('", "（\"", "（'"):
                if sep in value:
                    value = value.split(sep, 1)[0].rstrip(" （(\"'“‘")
                    break
        if value in public_bodies or entity.text in public_bodies:
            continue
        if value != entity.text:
            start = text.find(value, max(0, entity.start - 2))
            if start < 0:
                continue
            entity = RecognizedEntity(text=value, start=start, end=start + len(value), category=entity.category)
        cleaned.append((entity, source))
    tagged = cleaned

    dictionaries = dictionaries or DictionarySet()
    filtered = apply_dictionaries(text, [item for item, _ in tagged], dictionaries)
    provenance: dict[tuple[int, int, str, str], set[str]] = {}
    for entity, source in tagged:
        provenance.setdefault((entity.start, entity.end, entity.text, entity.category), set()).add(source)
    for entity in filtered:
        provenance.setdefault((entity.start, entity.end, entity.text, entity.category), set()).add(
            "dictionary" if entity.category == "CUSTOM" or entity.text in dictionaries.blacklist or entity.text in dictionaries.custom else "fused"
        )

    deduped = _dedup_and_sort(filtered)
    hits = []
    for entity in deduped:
        sources = tuple(sorted(provenance.get((entity.start, entity.end, entity.text, entity.category), {"fused"})))
        hits.append(HybridHit(entity=entity, provenance=sources))
    return HybridResult(hits=tuple(hits), llm=llm_result, languages=languages)


def recognize_hybrid(text: str, **kwargs) -> tuple[RecognizedEntity, ...]:
    return tuple(hit.entity for hit in fuse_entities(text, **kwargs).hits)
