# -*- coding: utf-8 -*-
"""Pluggable detection: non_llm, local_llm, and hybrid fusion."""

from __future__ import annotations

import time

from ..engine.coreference import alias_lookup, extract_alias_clusters
from ..engine.dictionaries import DictionaryStore
from ..engine.pipeline import NonLlmPipeline, _language_of
from ..engine.recognizer import NeuralRecognizer, get_default_recognizer
from ..engine.types import RecognitionCandidate
from ..guardrails.coreference import verify_alias_link
from ..guardrails.pipeline import apply_guardrails
from ..local_llm.adapter import LocalLLMAdapter
from ..local_llm.coreference import canonical_map
from ..local_llm.extractor import extract_entities
from .types import DetectedSpan, DetectionReport


def _from_candidate(item: RecognitionCandidate) -> DetectedSpan:
    provenance = []
    for source in item.sources:
        if source.startswith("model") or item.origin == "model":
            provenance.append("ner")
        elif source.startswith("alias") or source == "alias":
            provenance.append("rule")
        else:
            provenance.append("rule")
    if item.origin == "model" and "ner" not in provenance:
        provenance.append("ner")
    if item.origin != "model" and "rule" not in provenance:
        provenance.append("rule")
    return DetectedSpan(
        text=item.text,
        start=item.start,
        end=item.end,
        category=item.category,
        provenance=tuple(dict.fromkeys(provenance)),
        confidence=float(item.confidence or 0.9),
        alias_group=item.alias_group,
        canonical=item.alias_group or item.text,
    )


def _apply_aliases(text: str, spans: list[DetectedSpan]) -> list[DetectedSpan]:
    clusters = extract_alias_clusters(text)
    lookup = alias_lookup(clusters)
    mapping = canonical_map(text)
    updated: list[DetectedSpan] = []
    for span in spans:
        canonical = span.canonical or span.text
        cluster = lookup.get(span.text)
        if cluster is not None:
            decision = verify_alias_link(text, cluster.canonical, span.text, category=span.category)
            if decision.accepted:
                canonical = decision.canonical
        elif span.text in mapping:
            decision = verify_alias_link(text, mapping[span.text], span.text, category=span.category)
            if decision.accepted:
                canonical = decision.canonical
        updated.append(
            DetectedSpan(
                text=span.text,
                start=span.start,
                end=span.end,
                category=span.category,
                provenance=span.provenance,
                confidence=span.confidence,
                alias_group=canonical,
                canonical=canonical,
            )
        )
    occupied = {(item.start, item.end) for item in updated}
    for cluster in clusters:
        for member in cluster.members:
            start = 0
            while True:
                index = text.find(member, start)
                if index < 0:
                    break
                end = index + len(member)
                if (index, end) not in occupied:
                    decision = verify_alias_link(text, cluster.canonical, member, category=cluster.category)
                    if decision.accepted:
                        updated.append(
                            DetectedSpan(
                                text=member,
                                start=index,
                                end=end,
                                category=cluster.category,
                                provenance=("rule",),
                                confidence=0.93,
                                alias_group=decision.canonical,
                                canonical=decision.canonical,
                            )
                        )
                        occupied.add((index, end))
                start = index + 1
    return updated


def _link_defined_party_forms(text: str, spans: list[DetectedSpan]) -> list[DetectedSpan]:
    """Give one canonical id to a party whose alias, acronym, and Holdings form are defined."""
    import re

    links: dict[str, str] = {}
    for match in re.finditer(
        r"([\u4e00-\u9fff]{4,40}(?:有限公司|股份有限公司|集团有限公司))"
        r"（以下简称“([^”]{2,16})”(?:，英文缩写\s*([A-Z]{2,8}))?",
        text,
    ):
        full, alias, acronym = match.group(1), match.group(2), match.group(3)
        links[full] = full
        links[alias] = full
        if acronym:
            links[acronym] = full
            links[f"{acronym} Holdings Ltd"] = full
            links[f"{acronym} Holdings Ltd."] = full
    updated = []
    for span in spans:
        canonical = links.get(span.text) or links.get(span.text.rstrip(".")) or span.canonical or span.text
        updated.append(
            DetectedSpan(
                text=span.text,
                start=span.start,
                end=span.end,
                category=span.category,
                provenance=span.provenance,
                confidence=span.confidence,
                alias_group=canonical,
                canonical=canonical,
                needs_review=span.needs_review,
            )
        )
    return updated


def _link_split_addresses(text: str, spans: list[DetectedSpan]) -> list[DetectedSpan]:
    addresses = sorted((span for span in spans if span.category == "ADDRESS"), key=lambda item: item.start)
    canonical_for: dict[tuple[int, int], str] = {}
    for left, right in zip(addresses, addresses[1:]):
        gap = text[left.end:right.start]
        if gap.strip() == "":
            canonical_for[(left.start, left.end)] = left.text
            canonical_for[(right.start, right.end)] = left.text
    updated = []
    for span in spans:
        canonical = canonical_for.get((span.start, span.end), span.canonical or span.text)
        updated.append(
            DetectedSpan(
                text=span.text,
                start=span.start,
                end=span.end,
                category=span.category,
                provenance=span.provenance,
                confidence=span.confidence,
                alias_group=canonical,
                canonical=canonical,
                needs_review=span.needs_review,
            )
        )
    return updated


def _expand_repeated_mentions(text: str, spans: list[DetectedSpan], fields=()) -> list[DetectedSpan]:
    """Tag every later exact occurrence of an already accepted party mention."""
    occupied = {(span.start, span.end) for span in spans}
    extra: list[DetectedSpan] = []
    # Repeat expansion is for CJK party mentions. Latin repeats without word
    # boundaries copied English false positives such as role words across TAB text.
    known_people = sorted({
        span.text for span in spans
        if span.category == "PERSON" and 2 <= len(span.text) <= 4 and any("\u4e00" <= ch <= "\u9fff" for ch in span.text)
    }, key=len, reverse=True)
    for name in known_people:
        start = 0
        while True:
            index = text.find(name, start)
            if index < 0:
                break
            end = index + len(name)
            if (index, end) not in occupied:
                extra.append(DetectedSpan(name, index, end, "PERSON", ("repeat",), 0.9, name, name))
                occupied.add((index, end))
            start = index + len(name)
    for span in spans:
        if span.category not in {"PERSON", "COMPANY", "ORG"} or len(span.text) < 2:
            continue
        if not any("\u4e00" <= ch <= "\u9fff" for ch in span.text):
            continue
        start = 0
        while True:
            index = text.find(span.text, start)
            if index < 0:
                break
            end = index + len(span.text)
            if (index, end) not in occupied:
                extra.append(
                    DetectedSpan(
                        text=span.text,
                        start=index,
                        end=end,
                        category=span.category,
                        provenance=tuple(dict.fromkeys((*span.provenance, "repeat"))),
                        confidence=span.confidence,
                        alias_group=span.canonical or span.text,
                        canonical=span.canonical or span.text,
                    )
                )
                occupied.add((index, end))
            start = index + len(span.text)
    combined = spans + extra
    # Prefer the exact shorter mention when a longer span only adds a trailing character.
    trimmed = []
    for span in combined:
        if (span.start, span.end, span.category) not in fields and any(
            other.start == span.start
            and other.end < span.end
            and span.text.startswith(other.text)
            and other.category == "PERSON"
            and len(other.text) >= 3
            for other in combined
        ):
            continue
        trimmed.append(span)
    # If only the two-character prefix was detected, extend it when the three-character form is already known.
    known_long = {item.text for item in trimmed if item.category == "PERSON" and len(item.text) == 3}
    extended = []
    for span in trimmed:
        if span.category == "PERSON" and len(span.text) == 2 and (span.start, span.end, span.category) not in fields:
            longer = text[span.start:span.start + 3]
            if longer in known_long:
                extended.append(DetectedSpan(longer, span.start, span.start + 3, "PERSON", span.provenance, span.confidence, span.canonical, span.canonical))
                continue
        extended.append(span)
    return extended


def _expand_llm_context(text: str, spans: list[DetectedSpan]) -> list[DetectedSpan]:
    """Use source context to recover truncated names, aliases, and addresses."""
    expanded: list[DetectedSpan] = []
    occupied = {(item.start, item.end) for item in spans}
    for span in spans:
        start, end, value, category = span.start, span.end, span.text, span.category
        if "Esq" in value or (category == "PERSON" and " of " in value):
            person = value.split(" of ", 1)[0]
            person = person.replace(", Esq.", "").replace(", Esq", "").replace(" Esq.", "").strip(" ,")
            relocated = text.find(person, max(0, start - 2))
            if relocated >= 0 and person:
                start, end, value, category = relocated, relocated + len(person), person, "PERSON"
        if category == "PERSON" and end < len(text) and "\u4e00" <= text[end] <= "\u9fff":
            after = text[end + 1] if end + 1 < len(text) else ""
            if not after or not ("\u4e00" <= after <= "\u9fff"):
                longer = text[start:end + 1]
                value, end = longer, end + 1
        if "民终" in value or "民初" in value or category in {"CASE_NO", "CONTRACT_NO"}:
            window_start = max(0, start - 10)
            prefix = text[window_start:start]
            open_at = max(prefix.rfind("（"), prefix.rfind("("))
            if open_at >= 0:
                start = window_start + open_at
                value = text[start:end]
                category = "CASE_NO"
        if category == "ADDRESS":
            tail = text[end:end + 24]
            extra = ""
            for char in tail:
                if char in "。；;\n":
                    break
                extra += char
            extra = extra.rstrip(" ，,")
            # Only extend when the tail is a unit number, zip code, or short district suffix.
            if extra.strip() and (any(ch.isdigit() for ch in extra) or extra.startswith(("甲", "号", ",")) or "NY" in extra or "MA" in extra):
                value = text[start:end + len(extra)]
                end = start + len(value)
        if category == "COMPANY" and value.endswith(("企业", "Inc", "Ltd", "LLC")):
            if end < len(text) and text[end] in ".．":
                value = text[start:end + 1]
                end += 1
            if "合伙企业" in text[start:start + 40] and "（有限合伙）" in text[start:start + 40]:
                close = text.find("）", start)
                if close > end:
                    end = close + 1
                    value = text[start:end]
        expanded.append(
            DetectedSpan(
                text=value,
                start=start,
                end=end,
                category=category,
                provenance=tuple(dict.fromkeys((*span.provenance, "local_llm"))),
                confidence=span.confidence,
                alias_group=value,
                canonical=value,
            )
        )
        occupied.add((start, end))
    import re

    for match in re.finditer(r"[\(\"“]([A-Z][A-Za-z0-9&.\- ]{1,40})[\)\"”]", text):
        alias = match.group(1).strip()
        start, end = match.start(1), match.end(1)
        if (start, end) not in occupied and alias:
            expanded.append(
                DetectedSpan(
                    text=alias,
                    start=start,
                    end=end,
                    category="COMPANY",
                    provenance=("local_llm",),
                    confidence=0.84,
                    canonical=alias,
                )
            )
            occupied.add((start, end))
    for match in re.finditer(r"\bof\s+([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)?)", text):
        firm = match.group(1).strip()
        start, end = match.start(1), match.end(1)
        if (start, end) not in occupied:
            expanded.append(
                DetectedSpan(
                    text=firm,
                    start=start,
                    end=end,
                    category="ORG",
                    provenance=("local_llm",),
                    confidence=0.8,
                    canonical=firm,
                )
            )
            occupied.add((start, end))
    return expanded


def _merge_provenance(spans: list[DetectedSpan]) -> list[DetectedSpan]:
    merged: dict[tuple[int, int, str], DetectedSpan] = {}
    for span in spans:
        key = (span.start, span.end, span.text)
        current = merged.get(key)
        if current is None:
            merged[key] = span
            continue
        merged[key] = DetectedSpan(
            text=current.text,
            start=current.start,
            end=current.end,
            category=current.category or span.category,
            provenance=tuple(dict.fromkeys((*current.provenance, *span.provenance))),
            confidence=max(current.confidence, span.confidence),
            alias_group=current.alias_group or span.alias_group,
            canonical=current.canonical or span.canonical,
            needs_review=bool(current.needs_review or span.needs_review),
        )
    return list(merged.values())


def _extract_language_routed(text: str, *, adapter, require_models: bool):
    from ..local_llm.adapter import get_default_adapter
    from ..local_llm.extractor import extract_entities
    from .language_route import split_paragraphs

    rejected = []
    collected: list[DetectedSpan] = []
    raw = 0
    model_name = None
    routes = split_paragraphs(text)
    if not routes:
        routes = ()
    # Route each paragraph to the matching slot. On CI both slots may share one GGUF.
    adapters = {}
    for route in routes or ():
        if not route.text.strip():
            continue
        slot_adapter = adapter
        if slot_adapter is None and require_models:
            if route.slot_id not in adapters:
                try:
                    from ..platform.runtime import get_runtime

                    adapters[route.slot_id] = get_runtime().models.request_slot(route.slot_id, owner="redaction")
                except Exception:
                    adapters[route.slot_id] = get_default_adapter()
            slot_adapter = adapters[route.slot_id]
        if slot_adapter is None:
            continue
        result = extract_entities(route.text, adapter=slot_adapter)
        raw += result.raw_mentions
        model_name = result.model
        rejected.extend(result.rejected_hallucinations)
        for entity in result.entities:
            collected.append(
                DetectedSpan(
                    text=entity.text,
                    start=route.start + entity.start,
                    end=route.start + entity.end,
                    category=entity.category,
                    provenance=("local_llm", route.slot_id),
                    confidence=0.86,
                    canonical=entity.text,
                )
            )
    return collected, raw, model_name, rejected


def detect_entities(
    text: str,
    *,
    engine: str = "hybrid",
    recognizer: NeuralRecognizer | None = None,
    adapter: LocalLLMAdapter | None = None,
    dictionaries: DictionaryStore | None = None,
    preset_id: str | None = None,
    require_models: bool = True,
    whitelist: list[str] | None = None,
    blacklist: list[str] | None = None,
) -> DetectionReport:
    if engine not in {"non_llm", "local_llm", "hybrid"}:
        raise ValueError(f"未知引擎：{engine}")
    started = time.perf_counter()
    store = dictionaries or DictionaryStore()
    if whitelist:
        store.add_whitelist(whitelist)
    if blacklist:
        store.add_blacklist(blacklist)
    language = _language_of(text)
    spans: list[DetectedSpan] = []
    rejected: list[dict] = []
    raw_llm = 0
    model_name = None

    # non_llm: rules + NER. local_llm: rules + language-routed LLM.
    # hybrid: Pass 1 non_llm, Pass 2 language-routed LLM, then cross-validation.
    use_ner = engine in {"non_llm", "hybrid"}
    use_llm = engine in {"local_llm", "hybrid"}

    pipeline = NonLlmPipeline(
        recognizer=recognizer if use_ner else None,
        dictionaries=store,
        require_model=bool(use_ner and require_models),
    )
    if engine == "local_llm":
        pipeline = NonLlmPipeline(recognizer=None, dictionaries=store, require_model=False)
    # Keep private match boundaries out of the public provenance vocabulary.
    fields = set()
    non_llm_spans: list[DetectedSpan] = []
    for candidate in pipeline.recognize(text, language=language, preset_id=preset_id):
        if "rule:legal-field" in candidate.sources:
            fields.add((candidate.start, candidate.end, candidate.category))
        non_llm_spans.append(_from_candidate(candidate))
    spans.extend(non_llm_spans)

    llm_spans: list[DetectedSpan] = []
    llm_result = None
    if use_llm:
        llm_spans, raw_llm, model_name, llm_rejects = _extract_language_routed(
            text, adapter=adapter, require_models=require_models
        )
        rejected.extend(llm_rejects)
        if engine == "local_llm":
            spans.extend(llm_spans)
        else:
            from .hybrid import cross_validate, lock_format_categories

            spans = cross_validate(lock_format_categories(non_llm_spans), lock_format_categories(llm_spans))

    spans = _apply_aliases(text, spans)
    spans = _link_defined_party_forms(text, spans)
    spans = _link_split_addresses(text, spans)
    spans = _expand_repeated_mentions(text, spans, fields)
    if use_llm:
        spans = _expand_llm_context(text, spans)
    spans = _merge_provenance(spans)
    if engine == "hybrid":
        from .hybrid import lock_format_categories

        spans = lock_format_categories(spans)
    guarded = apply_guardrails(text, spans, fields=fields)
    # Re-expand repeated party mentions after guardrails so a rejected long span
    # cannot suppress the exact name inside it.
    expanded = _expand_repeated_mentions(text, list(guarded.accepted), fields)
    if {(span.start, span.end, span.text) for span in expanded} != {(span.start, span.end, span.text) for span in guarded.accepted}:
        guarded = apply_guardrails(text, expanded, fields=fields)
    names = sorted({
        span.text for span in guarded.accepted
        if span.category == "PERSON" and 2 <= len(span.text) <= 4 and any("\u4e00" <= ch <= "\u9fff" for ch in span.text)
    }, key=len, reverse=True)
    repaired = []
    occupied_person = set()
    for span in guarded.accepted:
        hit = None
        if span.category != "PERSON" and (span.start, span.end, span.category) not in fields:
            for name in names:
                index = span.text.find(name)
                if index >= 0 and text.count(name) >= 2:
                    hit = (span.start + index, span.start + index + len(name), name)
                    break
        if hit is None:
            repaired.append(span)
        elif hit[0] not in occupied_person:
            repaired.append(DetectedSpan(hit[2], hit[0], hit[1], "PERSON", span.provenance, span.confidence, hit[2], hit[2]))
            occupied_person.add(hit[0])
    if len(repaired) != len(guarded.accepted) or any(a.text != b.text for a, b in zip(repaired, guarded.accepted)):
        guarded = apply_guardrails(text, repaired, fields=fields)
    linked = _link_split_addresses(text, list(guarded.accepted))
    from .telemetry import drift_snapshot, mark_uncertain_spans

    linked = mark_uncertain_spans(linked)
    guarded.accepted = tuple(linked)
    rejected.extend(guarded.rejected)
    drift = drift_snapshot(text, guarded.accepted, rejected)
    report = DetectionReport(
        engine=engine,
        spans=guarded.accepted,
        languages=(language,),
        latency_s=time.perf_counter() - started,
        rejected_hallucinations=tuple(rejected),
        raw_llm_mentions=raw_llm,
        model_name=model_name,
        extras={
            "h1_post_rejects": guarded.h1_post_rejects,
            "h3_drops": guarded.h3_drops,
            "h4_drops": guarded.h4_drops,
            "h5_drops": guarded.h5_drops,
            "drift": drift,
        },
    )
    return report


def get_engine_health() -> dict:
    health = {"non_llm": "unloaded", "local_llm": "unloaded"}
    try:
        recognizer = get_default_recognizer()
        recognizer.healthcheck()
        health["non_llm"] = getattr(recognizer, "runtime", "ready")
    except Exception as exc:  # noqa: BLE001
        health["non_llm"] = f"error:{exc}"
    try:
        from ..local_llm.adapter import get_default_adapter

        adapter = get_default_adapter()
        health["local_llm"] = adapter.name
    except Exception as exc:  # noqa: BLE001
        health["local_llm"] = f"error:{exc}"
    return health
