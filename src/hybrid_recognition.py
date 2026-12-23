# -*- coding: utf-8 -*-
"""Compatibility facade for Track B hybrid fusion tests."""

from __future__ import annotations

from dataclasses import dataclass

from .dictionaries import DictionarySet
from .engines.detect import detect_entities
from .entity import RecognizedEntity
from .local_llm.adapter import LocalLLMAdapter
from .local_llm.extractor import ExtractionResult, extract_entities


@dataclass(frozen=True)
class HybridHit:
    entity: RecognizedEntity
    provenance: tuple[str, ...]


@dataclass
class HybridResult:
    hits: tuple[HybridHit, ...]
    llm: ExtractionResult | None
    languages: tuple[str, ...]


def fuse_entities(
    text: str,
    *,
    use_llm: bool = True,
    adapter: LocalLLMAdapter | None = None,
    dictionaries: DictionarySet | None = None,
    include_dates: bool = False,
    include_money: bool = True,
) -> HybridResult:
    store = dictionaries.to_store() if dictionaries else None
    engine = "local_llm" if use_llm else "non_llm"
    report = detect_entities(
        text,
        engine=engine,
        adapter=adapter,
        dictionaries=store,
        require_models=False if adapter is not None or not use_llm else True,
    )
    hits = []
    for span in report.spans:
        provenance = tuple(
            "local-llm" if item == "local_llm" else ("rule:zh" if item == "rule" else item)
            for item in span.provenance
        )
        hits.append(
            HybridHit(
                entity=RecognizedEntity(span.text, span.start, span.end, span.category),
                provenance=provenance,
            )
        )
    llm = None
    if use_llm and adapter is not None:
        llm = extract_entities(text, adapter=adapter)
    languages = report.languages
    return HybridResult(hits=tuple(hits), llm=llm, languages=languages)
