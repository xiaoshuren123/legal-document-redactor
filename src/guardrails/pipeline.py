# -*- coding: utf-8 -*-
"""Apply H1–H5 guardrails to candidate spans from any engine."""

from __future__ import annotations

from dataclasses import dataclass, field
import re

from .coreference import verify_alias_link
from .grounding import expand_verbatim_occurrences, ground_quote
from .negative import is_protected_span, normalize_span_boundaries
from .validators import FORMAT_CATEGORIES, category_consistent, infer_format_category, validate_format_identifier


@dataclass
class GuardrailReport:
    accepted: tuple
    rejected: tuple[dict, ...] = field(default_factory=tuple)
    h1_raw_rejects: int = 0
    h1_post_rejects: int = 0
    h3_drops: int = 0
    h4_drops: int = 0
    h5_drops: int = 0


def apply_guardrails(
    source: str,
    spans: list | tuple,
    *,
    alias_proposals: list[tuple[str, str, str]] | None = None,
    allow_public_override: bool = False,
    require_verbatim: bool = True,
    fields: set[tuple[int, int, str]] | None = None,
) -> GuardrailReport:
    from ..engines.types import DetectedSpan

    accepted: list[DetectedSpan] = []
    rejected: list[dict] = []
    h1 = h3 = h4 = h5 = 0
    fields = fields or set()
    occupied: list[tuple[int, int]] = []

    # Prefer tighter rule/NER spans so a wider LLM quote cannot occupy the range first.
    case_spans = [
        item for item in spans
        if getattr(item, "category", "") == "CASE_NO"
    ]
    spans = [
        item for item in spans
        if not (
            getattr(item, "category", "") == "DATE"
            and any(case.start <= item.start and item.end <= case.end for case in case_spans)
        )
    ]
    spans = sorted(
        spans,
        key=lambda item: (
            0 if (item.start, item.end, item.category) in fields else 1,
            0 if any(tag in getattr(item, "provenance", ()) for tag in ("rule", "ner", "repeat")) else 1,
            0 if getattr(item, "category", "") == "PERSON" and not str(getattr(item, "text", "")).isascii() else 1,
            (item.end - item.start) if getattr(item, "category", "") == "PERSON" and not str(getattr(item, "text", "")).isascii() else -(item.end - item.start),
            item.start,
        ),
    )

    for span in spans:
        grounded = ground_quote(source, span.text, chunk_start=0, chunk_end=len(source))
        start, end, text = span.start, span.end, span.text
        if require_verbatim:
            if source[span.start:span.end] != span.text:
                if not grounded.accepted or grounded.start is None or grounded.end is None:
                    rejected.append({"text": span.text, "reason": "H1_not_verbatim", "gate": "H1"})
                    h1 += 1
                    continue
                start, end, text = grounded.start, grounded.end, grounded.quote
            elif span.text not in source:
                rejected.append({"text": span.text, "reason": "H1_not_verbatim", "gate": "H1"})
                h1 += 1
                continue

        field = (start, end, span.category) in fields
        # Opening area-code parentheses and legal abbreviation dots are
        # intrinsic to these recognized values, not surrounding punctuation.
        if field or ((span.category == "PHONE" and re.fullmatch(r"\(\d{3}\)[ .-]?\d{3}[ .-]?\d{4}", text))
                or (span.category == "COMPANY" and re.search(r"\b(?:Ltd|Corp|Inc|L\.L\.C|S\.A|L\.P)\.$", text))):
            normalized = (start, end, text)
        else:
            normalized = normalize_span_boundaries(source, start, end)
        if normalized is None:
            rejected.append({"text": span.text, "reason": "empty_after_normalize", "gate": "H3"})
            h3 += 1
            continue
        start, end, text = normalized
        category = span.category

        # Drop NER fragments that start inside an ASCII word, such as "y A" in "Party A".
        if start > 0 and text[:1].isascii() and source[start - 1].isascii() and source[start - 1].isalpha() and text[:1].isalpha():
            rejected.append({"text": text, "reason": "H3_mid_word_fragment", "gate": "H3"})
            h3 += 1
            continue

        # Court can be the street type in a numbered postal address. The
        # exception requires a matched street, not just a model classification.
        street = (field and category == "ADDRESS" and re.search(r"(?:^|, )\d", text)
                  and re.search(r"\bCourt(?:,|$)", text))
        if not street and is_protected_span(text, allow_public_override=allow_public_override):
            rejected.append({"text": text, "reason": "H3_protected", "gate": "H3"})
            h3 += 1
            continue
        if len(text) < 2:
            rejected.append({"text": text, "reason": "too_short", "gate": "H3"})
            h3 += 1
            continue
        if not field and category == "PERSON" and len(text) == 3 and not text.isascii():
            if source.count(text[:2]) > source.count(text):
                end = start + 2
                text = text[:2]
            elif source.count(text[1:]) > source.count(text):
                start = start + 1
                text = text[1:]
        if not field and category == "PERSON" and len(text) in {3, 4} and not text.isascii() and source.count(text) == 1:
            for width in (3, 2):
                if len(text) > width and source.count(text[:width]) >= 2:
                    end = start + width
                    text = text[:width]
                    break
        if category == "PERSON" and len(text) > 4 and re.search(r"[\u4e00-\u9fff]", text):
            rejected.append({"text": text, "reason": "H3_person_too_long", "gate": "H3"})
            h3 += 1
            continue
        if category != "ADDRESS" and (
            len(text) > (120 if field and category == "COMPANY" else 40)
            or any(mark in text for mark in "。；;\n《》")
            or ("，" in text and len(text) > 12)
            or text.startswith(("本院", "审判员", "根据"))
        ):
            rejected.append({"text": text, "reason": "H3_sentence_span", "gate": "H3"})
            h3 += 1
            continue
        if (
            category == "ADDRESS"
            and not any(ch.isdigit() for ch in text)
            and len(text) <= 16
            and any("\u4e00" <= ch <= "\u9fff" for ch in text)
            and not re.search(r"[市区县路街号巷]", text)
        ):
            rejected.append({"text": text, "reason": "H3_incomplete_address", "gate": "H3"})
            h3 += 1
            continue
        if text in {"有限合伙", "有限公司", "机关", "ng"} or text.startswith("State of "):
            rejected.append({"text": text, "reason": "H3_protected", "gate": "H3"})
            h3 += 1
            continue
        # Only the bounded postal rule can attach a comma-delimited postcode.
        if len(text) > 8 and (
            any(token in text for token in ("被害人", "被告人", "原告", "被告", "等人"))
            or ("，" in text and not (field and category == "ADDRESS"))
        ):
            rejected.append({"text": text, "reason": "H3_sentence_span", "gate": "H3"})
            h3 += 1
            continue
        if text in {"公诉机关", "公安机关"} or "人民法院" in text or "人民检察院" in text or "《" in text or "认为原告" in text or "认为被告" in text:
            rejected.append({"text": text, "reason": "H3_protected", "gate": "H3"})
            h3 += 1
            continue
        if any(text in court and text != court for court in re.findall(r"[\u4e00-\u9fff]{4,30}人民法院", source)):
            rejected.append({"text": text, "reason": "H3_protected", "gate": "H3"})
            h3 += 1
            continue

        inferred = infer_format_category(text)
        if inferred:
            category = inferred
        rule_owned = "rule" in span.provenance
        if category in FORMAT_CATEGORIES and not validate_format_identifier(category, text):
            # LLM/NER may not invent or keep invalid checksum IDs. Rule hits stay,
            # because a mistyped national ID is still sensitive source text.
            if inferred is None and not rule_owned:
                rejected.append({"text": text, "reason": "H3_invalid_format", "gate": "H3"})
                h3 += 1
                continue
        if not rule_owned and not category_consistent(category, text):
            rejected.append({"text": text, "reason": "H4_category_mismatch", "gate": "H4"})
            h4 += 1
            continue

        alias_group = span.alias_group
        canonical = span.canonical
        if alias_group and alias_group != text:
            decision = verify_alias_link(source, alias_group, text, category=category)
            if not decision.accepted:
                rejected.append({"text": text, "reason": "H5_false_coreference", "gate": "H5"})
                h5 += 1
                alias_group = text
                canonical = text
            else:
                canonical = decision.canonical
                alias_group = decision.canonical

        if any(start < other_end and end > other_start for other_start, other_end in occupied):
            continue

        accepted.append(
            DetectedSpan(
                text=text,
                start=start,
                end=end,
                category=category,
                provenance=span.provenance,
                confidence=span.confidence,
                alias_group=alias_group,
                canonical=canonical or text,
                needs_review=bool(getattr(span, "needs_review", False)),
            )
        )
        occupied.append((start, end))

        # Expand remaining exact occurrences of the same grounded value.
        if grounded.reason == "multi_verbatim" or len(expand_verbatim_occurrences(source, text)) > 1:
            for extra_start, extra_end in expand_verbatim_occurrences(source, text):
                if any(extra_start < other_end and extra_end > other_start for other_start, other_end in occupied):
                    continue
                # Repeats may not claim an occurrence inside a longer
                # independent field (e.g. a surname inside a company).
                if any(extra_start < b and a < extra_end for a, b, _ in fields):
                    continue
                accepted.append(
                    DetectedSpan(
                        text=text,
                        start=extra_start,
                        end=extra_end,
                        category=category,
                        provenance=span.provenance,
                        confidence=span.confidence,
                        alias_group=alias_group,
                        canonical=canonical or text,
                    )
                )
                occupied.append((extra_start, extra_end))

    if alias_proposals:
        for left, right, category in alias_proposals:
            decision = verify_alias_link(source, left, right, category=category)
            if not decision.accepted:
                rejected.append({"text": f"{left}|{right}", "reason": "H5_false_coreference", "gate": "H5"})
                h5 += 1

    accepted.sort(key=lambda item: (item.start, item.end, item.category))
    return GuardrailReport(
        accepted=tuple(accepted),
        rejected=tuple(rejected),
        h1_post_rejects=h1,
        h3_drops=h3,
        h4_drops=h4,
        h5_drops=h5,
    )
