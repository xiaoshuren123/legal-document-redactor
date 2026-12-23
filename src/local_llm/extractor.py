# -*- coding: utf-8 -*-
"""Chunked structured extraction with schema retry and offset grounding."""

from __future__ import annotations

from dataclasses import dataclass, field
import time

from ..entity import RecognizedEntity
from .adapter import LocalLLMAdapter, get_default_adapter
from .chunking import chunk_text
from .grounding import ground_mentions, verify_offsets
from .schema import SchemaError, parse_entities

SYSTEM_PROMPT = """You are a legal-document sensitive-entity extractor.
Return ONLY JSON of the form {"entities":[{"text":"...","category":"..."}]}.
Copy each text span EXACTLY from the source. Do not rewrite, translate, or invent values.
Categories: PERSON, COMPANY, ORG, ADDRESS, MONEY, ID_CARD, BANK_CARD, PHONE, TEL, BANK_NAME, USCC, CONTRACT_NO, EMAIL, ZIP_CODE, PATENT, TRADEMARK, SOFTWARE_COPYRIGHT, PATENT_NAME, TRADEMARK_NAME, DATE, CASE_NO, PASSPORT.
Extract parties, people, companies, addresses, identifiers, accounts, emails, phones, amounts, case/contract numbers, and aliases.
Do not extract role titles themselves (原告, Defendant, 甲方) unless they are part of a proper name.
If a party is introduced as 北京星河科技有限公司（以下简称"星河科技"）, extract both the full name and the alias as COMPANY.
"""


@dataclass
class ExtractionResult:
    entities: tuple[RecognizedEntity, ...]
    chunks: int
    retries: int
    latency_s: float
    model: str
    raw_failures: tuple[str, ...] = field(default_factory=tuple)


def _prompt_for_chunk(chunk_text_value: str) -> str:
    return (
        "Extract sensitive legal entities from the following source text.\n"
        "Return JSON only.\n\n"
        f"SOURCE:\n{chunk_text_value}"
    )


def extract_entities(
    text: str,
    *,
    adapter: LocalLLMAdapter | None = None,
    chunk_size: int = 900,
    overlap: int = 180,
    retries: int = 2,
) -> ExtractionResult:
    if not text.strip():
        return ExtractionResult((), 0, 0, 0.0, adapter.name if adapter else "none")
    model = adapter or get_default_adapter()
    started = time.perf_counter()
    collected: list[RecognizedEntity] = []
    retry_count = 0
    failures: list[str] = []
    chunks = chunk_text(text, size=chunk_size, overlap=overlap)
    for chunk in chunks:
        parsed = None
        last_error = ""
        for attempt in range(retries + 1):
            raw = model.complete(SYSTEM_PROMPT, _prompt_for_chunk(chunk.text), max_tokens=512)
            try:
                parsed = parse_entities(raw)
                break
            except SchemaError as exc:
                last_error = f"{exc}: {raw[:180]}"
                retry_count += 1
        if parsed is None:
            failures.append(last_error)
            continue
        collected.extend(ground_mentions(chunk.text, parsed, chunk_start=chunk.start))
    verified = verify_offsets(text, collected)
    # Dedup exact spans.
    unique: dict[tuple[int, int, str, str], RecognizedEntity] = {}
    for entity in verified:
        unique[(entity.start, entity.end, entity.category, entity.text)] = entity
    ordered = tuple(sorted(unique.values(), key=lambda item: (item.start, item.end, item.category)))
    return ExtractionResult(
        entities=ordered,
        chunks=len(chunks),
        retries=retry_count,
        latency_s=time.perf_counter() - started,
        model=model.name,
        raw_failures=tuple(failures),
    )
