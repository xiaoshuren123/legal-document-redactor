# -*- coding: utf-8 -*-
"""Shared candidate types for the non-LLM recognition engine."""

from __future__ import annotations

from dataclasses import dataclass, field


RULE_SOURCES = frozenset({"rule", "checksum", "trigger", "dictionary", "alias"})
MODEL_SOURCES = frozenset({"model", "ner"})


@dataclass(frozen=True)
class RecognitionCandidate:
    """One sensitive span with provenance.

    ``origin`` is ``rule`` or ``model`` so the review workbench can
    distinguish deterministic hits from neural NER hits.
    """

    text: str
    start: int
    end: int
    category: str
    origin: str
    sources: tuple[str, ...] = ()
    confidence: float | None = None
    alias_group: str | None = None
    language: str | None = None

    def __post_init__(self) -> None:
        if not self.text or self.start < 0 or self.end <= self.start:
            raise ValueError("RecognitionCandidate 区间无效。")
        if self.origin not in {"rule", "model", "manual", "dictionary"}:
            raise ValueError(f"未知 origin：{self.origin}")

    @property
    def span(self) -> tuple[int, int]:
        return self.start, self.end


@dataclass
class AliasCluster:
    """Party alias / abbreviation coreference group."""

    canonical: str
    category: str
    members: set[str] = field(default_factory=set)

    def add(self, value: str) -> None:
        cleaned = value.strip()
        if cleaned:
            self.members.add(cleaned)
