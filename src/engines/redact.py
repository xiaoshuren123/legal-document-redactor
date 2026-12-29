# -*- coding: utf-8 -*-
"""Deterministic offset replacement, restore, and H2 mutation checks."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import json
import re

from ..crypto import decrypt_mapping_any, encrypt_mapping_current
from ..guardrails.mutation import verify_no_unrelated_mutation
from ..review import (
    EntityGroup,
    MappingData,
    MappingGroup,
    MappingOccurrence,
    OccurrenceStatus,
    ReplacementMode,
    ReviewAction,
    ReviewSession,
    SourceLocation,
    EntityOccurrence,
    DocumentBlock,
    generate_internal_token,
)
from ..workflow_registry import _doc_blocks, export_reviewed, load_document, restore_reviewed
from .detect import detect_entities
from .types import DetectedSpan, DetectionReport


_PREFIX = {
    "PERSON": "当事人",
    "COMPANY": "公司",
    "ORG": "机构",
    "ADDRESS": "地址",
    "PHONE": "电话",
    "EMAIL": "邮箱",
    "ID_CARD": "证件",
    "BANK_CARD": "账号",
    "USCC": "信用代码",
    "CONTRACT_NO": "编号",
    "CASE_NO": "案号",
    "MONEY": "金额",
}


@dataclass
class RedactionResult:
    source_text: str
    redacted_text: str
    mapping: dict
    report: DetectionReport
    mutation_ok: bool
    replacements: tuple[str, ...]


# Keep aliases deterministic across detect/redact calls, even when the input
# quotes an earlier export. The ordinal belongs to an exact surface form:
# two spellings with the same canonical entity need distinct reverse values.
_ALIAS = re.compile(r"(?:" + "|".join((*_PREFIX.values(), "实体")) + r")[0-9]+〔[A-Z][0-9]+〕")


def _alias_for(
    span: DetectedSpan, counters: dict[str, int], assigned: dict[tuple[str, str], str], reserved: set[str],
) -> str:
    key = (span.category, span.text)
    if key not in assigned:
        while True:
            index = counters.get(span.category, 0) + 1
            counters[span.category] = index
            alias = f"{_PREFIX.get(span.category, '实体')}{index}〔{span.category[:1]}{index:02d}〕"
            if alias not in reserved:
                break
        assigned[key] = alias
        reserved.add(alias)
    return assigned[key]


def redact_text(
    text: str,
    *,
    engine: str = "hybrid",
    password: str | None = None,
    **detect_kwargs,
) -> RedactionResult:
    report = detect_entities(text, engine=engine, **detect_kwargs)
    counters: dict[str, int] = {}
    assigned: dict[tuple[str, str], str] = {}
    reserved = set(_ALIAS.findall(text))
    replacements: list[str] = []
    spans = sorted(report.spans, key=lambda item: item.start)
    pieces: list[str] = []
    cursor = 0
    mapping_groups = []
    for span in spans:
        alias = _alias_for(span, counters, assigned, reserved)
        pieces.append(text[cursor:span.start])
        pieces.append(alias)
        replacements.append(alias)
        mapping_groups.append({
            "original": span.text,
            "alias": alias,
            "category": span.category,
            "start": span.start,
            "end": span.end,
            "canonical": span.canonical,
        })
        cursor = span.end
    pieces.append(text[cursor:])
    redacted = "".join(pieces)
    mutation = verify_no_unrelated_mutation(
        text,
        redacted,
        [(item.start, item.end) for item in spans],
        replacements,
    )
    mapping = {
        "schema": "text-mapping-v1",
        "engine": engine,
        "groups": mapping_groups,
    }
    if password:
        mapping["encrypted"] = True
    return RedactionResult(
        source_text=text,
        redacted_text=redacted,
        mapping=mapping,
        report=report,
        mutation_ok=mutation.ok,
        replacements=tuple(replacements),
    )


def restore_text(redacted: str, mapping: dict, password: str | None = None) -> str:
    """Restore the ordered occurrences in one pass, never rescan an inserted value."""
    if (not isinstance(redacted, str) or not isinstance(mapping, dict)
            or mapping.get("schema", "text-mapping-v1") != "text-mapping-v1"
            or not isinstance(mapping.get("groups"), list)):
        raise ValueError("invalid_text_recovery")

    by_alias = {}
    expected = []
    for item in mapping["groups"]:
        if not isinstance(item, dict):
            raise ValueError("invalid_text_recovery")
        alias, original = item.get("alias"), item.get("original")
        if (not isinstance(alias, str) or not alias or not isinstance(original, str) or not original
                or by_alias.setdefault(alias, original) != original):
            raise ValueError("invalid_text_recovery")
        expected.append(alias)
    if not expected:
        return redacted

    # Older schema-less callers may use their own literal aliases.
    pattern = _ALIAS
    if not all(_ALIAS.fullmatch(alias) for alias in by_alias):
        if ("schema" in mapping or len(by_alias) > 2000 or max(map(len, by_alias)) > 96
                or sum(map(len, expected)) > len(redacted)):
            raise ValueError("invalid_text_recovery")
        pattern = re.compile("|".join(map(re.escape, sorted(by_alias, key=len, reverse=True))))

    cursor = seen = 0
    parts = []
    for match in pattern.finditer(redacted):
        alias = match.group()
        if alias not in by_alias:
            continue  # A reserved literal in the source must survive unchanged.
        if seen >= len(expected) or expected[seen] != alias:
            raise ValueError("invalid_text_recovery")
        parts.extend((redacted[cursor:match.start()], by_alias[alias]))
        cursor = match.end()
        seen += 1
    if seen != len(expected):
        raise ValueError("invalid_text_recovery")
    parts.append(redacted[cursor:])
    return "".join(parts)


def detect_file(path: str | Path, **kwargs) -> DetectionReport:
    document = load_document(str(path))
    blocks = _doc_blocks(document)
    joined = "\n".join(block.text for block in blocks)
    return detect_entities(joined, **kwargs)


def redact_file(
    source_path: str | Path,
    output_path: str | Path,
    mapping_path: str | Path,
    password: str,
    *,
    engine: str = "hybrid",
    **detect_kwargs,
) -> dict:
    source = Path(source_path)
    document = load_document(str(source))
    blocks = _doc_blocks(document)
    occurrences: list[EntityOccurrence] = []
    counter = 0
    reports = []
    for block in blocks:
        report = detect_entities(block.text, engine=engine, **detect_kwargs)
        reports.append(report)
        for span in report.spans:
            counter += 1
            origin = "ner" if "ner" in span.provenance else ("local-llm" if "local_llm" in span.provenance else "rule")
            occurrences.append(
                EntityOccurrence(
                    id=f"u-{counter:05d}",
                    text=span.text,
                    category=span.category,
                    location=SourceLocation(
                        format=block.format,
                        block_id=block.id,
                        path=block.path,
                        start=span.start,
                        end=span.end,
                    ),
                    sources=span.provenance,
                    languages=report.languages,
                    confidence=span.confidence,
                    origin=origin if origin != "local-llm" else "model",
                    group_id=span.canonical,
                )
            )
    session = ReviewSession(tuple(blocks), tuple(occurrences))
    pending = [item.id for item in session.occurrences if item.status is OccurrenceStatus.PENDING]
    if pending:
        session.decide(ReviewAction.CONFIRM, pending)
    elif not session.occurrences:
        session.confirm_no_candidates()

    from ..engine.grouping import build_groups

    groups = build_groups(session, replacement_mode=ReplacementMode.MARKED_ALIAS)
    export_reviewed(
        source_path=str(source),
        output_path=str(output_path),
        mapping_path=str(mapping_path),
        session=session,
        groups=groups,
        password=password,
    )
    return {
        "output": str(output_path),
        "mapping": str(mapping_path),
        "candidates": len(session.occurrences),
        "engine": engine,
        "rejected_hallucinations": sum(len(item.rejected_hallucinations) for item in reports),
    }


def restore_file(masked_path: str, mapping_path: str, output_path: str, password: str) -> None:
    restore_reviewed(
        masked_path=masked_path,
        mapping_path=mapping_path,
        output_path=output_path,
        password=password,
    )
