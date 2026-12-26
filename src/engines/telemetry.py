# -*- coding: utf-8 -*-
"""Zero-PII production drift telemetry. Records rates, never span text."""

from __future__ import annotations

from collections import Counter


LOW_CONFIDENCE = 0.75


def drift_snapshot(text: str, spans, rejected: list[dict] | tuple = ()) -> dict:
    """Summarize one detection without storing source text or entity surfaces."""
    chars = max(1, len(text or ""))
    categories = Counter(getattr(span, "category", "") or "UNKNOWN" for span in spans)
    low = sum(1 for span in spans if float(getattr(span, "confidence", 1.0) or 0.0) < LOW_CONFIDENCE)
    review = sum(1 for span in spans if getattr(span, "needs_review", False))
    gates = Counter(str(item.get("gate") or "unknown") for item in rejected)
    total_spans = len(spans)
    return {
        "chars": len(text or ""),
        "redaction_density_per_1k": round(1000.0 * total_spans / chars, 4),
        "entity_type_ratios": {
            key: round(value / total_spans, 4) for key, value in sorted(categories.items())
        } if total_spans else {},
        "guardrail_trigger_rate": round(len(rejected) / max(1, total_spans + len(rejected)), 4),
        "guardrail_gates": dict(gates),
        "low_confidence_spans": low,
        "needs_review_spans": review,
    }


def mark_uncertain_spans(spans):
    """Flag borderline spans for review. Does not change offsets or text."""
    marked = []
    for span in spans:
        uncertain = float(getattr(span, "confidence", 1.0) or 0.0) < LOW_CONFIDENCE
        if uncertain and not getattr(span, "needs_review", False):
            span = type(span)(
                text=span.text,
                start=span.start,
                end=span.end,
                category=span.category,
                provenance=span.provenance,
                confidence=span.confidence,
                alias_group=span.alias_group,
                canonical=span.canonical,
                needs_review=True,
            )
        marked.append(span)
    return marked
