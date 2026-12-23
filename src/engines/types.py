# -*- coding: utf-8 -*-
"""Shared detection types for the pluggable redaction engines."""

from __future__ import annotations

from dataclasses import dataclass, field


ENGINE_IDS = ("non_llm", "local_llm", "hybrid")


@dataclass(frozen=True)
class DetectedSpan:
    text: str
    start: int
    end: int
    category: str
    provenance: tuple[str, ...]
    confidence: float = 1.0
    alias_group: str | None = None
    canonical: str | None = None
    needs_review: bool = False

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "start": self.start,
            "end": self.end,
            "category": self.category,
            "provenance": list(self.provenance),
            "confidence": self.confidence,
            "alias_group": self.alias_group,
            "canonical": self.canonical,
            "needs_review": self.needs_review,
        }


@dataclass
class DetectionReport:
    engine: str
    spans: tuple[DetectedSpan, ...]
    languages: tuple[str, ...] = ()
    latency_s: float = 0.0
    rejected_hallucinations: tuple[dict, ...] = ()
    raw_llm_mentions: int = 0
    model_name: str | None = None
    extras: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "engine": self.engine,
            "spans": [item.to_dict() for item in self.spans],
            "languages": list(self.languages),
            "latency_s": self.latency_s,
            "rejected_hallucinations": list(self.rejected_hallucinations),
            "raw_llm_mentions": self.raw_llm_mentions,
            "model_name": self.model_name,
            "entity_count": len(self.spans),
        }
