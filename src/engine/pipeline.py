# -*- coding: utf-8 -*-
"""Fused non-LLM recognition pipeline for Chinese and English legal text."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable

from ..entity import RecognizedEntity
from ..legal_language_rules.en import recognize as recognize_en_legal
from ..recognizers import _dedup_and_sort, recognize as recognize_zh_rules
from ..review import (
    DocumentBlock,
    EntityOccurrence,
    ReviewSession,
    SourceLocation,
    expand_recognized_values_to_exact_occurrences,
)
from .coreference import alias_lookup, extract_alias_clusters
from .dictionaries import DictionaryStore
from .english_rules import recognize_english_fields
from .english_triggers import recognize_english_triggers
from .legal_fields import add_fields, sharing_fields
from .fusion import drop_whitelisted, merge_candidates
from .presets import RedactionPreset, get_preset
from .recognizer import NeuralRecognizer, get_default_recognizer
from .types import RecognitionCandidate


def _from_rule(entity: RecognizedEntity, source: str, language: str | None) -> RecognitionCandidate:
    return RecognitionCandidate(
        text=entity.text,
        start=entity.start,
        end=entity.end,
        category=entity.category,
        origin="rule" if source != "dictionary" else "dictionary",
        sources=(source,),
        confidence=1.0 if source.startswith("checksum") or source.startswith("rule") else 0.95,
        language=language,
    )


def _language_of(text: str) -> str:
    han = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    latin = sum(1 for ch in text if ("A" <= ch <= "Z") or ("a" <= ch <= "z"))
    if han and latin and han >= 40 and latin >= 40:
        return "zh-en"
    if han >= latin:
        return "zh"
    if latin:
        return "en"
    return "zh"


class NonLlmPipeline:
    def __init__(
        self,
        recognizer: NeuralRecognizer | None = None,
        dictionaries: DictionaryStore | None = None,
        *,
        require_model: bool = True,
        preset: RedactionPreset | None = None,
    ) -> None:
        self.recognizer = recognizer
        self.dictionaries = dictionaries or DictionaryStore()
        self.require_model = require_model
        self.preset = preset

    def healthcheck(self) -> None:
        recognizer = self._recognizer()
        if recognizer is not None:
            recognizer.healthcheck()
        elif self.require_model:
            raise RuntimeError("本地神经网络 NER 不可用，已阻断处理。")

    def _recognizer(self) -> NeuralRecognizer | None:
        if self.recognizer is not None:
            return self.recognizer
        if not self.require_model:
            return None
        return get_default_recognizer()

    def recognize(
        self,
        text: str,
        *,
        language: str | None = None,
        preset_id: str | None = None,
    ) -> tuple[RecognitionCandidate, ...]:
        if not text:
            return ()
        preset = get_preset(preset_id) if preset_id else self.preset
        language = language or _language_of(text)
        tagged: list[RecognitionCandidate] = []

        for entity in recognize_zh_rules(text):
            tagged.append(_from_rule(entity, "rule:zh-legacy", language))
        for match in re.finditer(
            r"(?:住址|住所|地址|户籍地)(?:为|是|[:：])\s*([\u4e00-\u9fff0-9\-号室楼层]{6,40})",
            text,
        ):
            tagged.append(
                RecognitionCandidate(
                    text=match.group(1),
                    start=match.start(1),
                    end=match.end(1),
                    category="ADDRESS",
                    origin="rule",
                    sources=("rule:address-label",),
                    confidence=0.96,
                    language=language,
                )
            )
        english_dates = bool(preset and preset.include_dates) or language == "en"
        for entity in recognize_english_fields(text, include_dates=english_dates):
            tagged.append(_from_rule(entity, "rule:en-checksum", language))
        if language == "en":
            from .english_tab_rules import recognize_english_identifiers

            for entity in recognize_english_identifiers(text, include_dates=True):
                tagged.append(_from_rule(entity, "rule:en-legal-id", language))
        for entity in recognize_en_legal(text):
            tagged.append(_from_rule(entity, "rule:en-legal", language))
        for entity in recognize_english_triggers(text):
            tagged.append(_from_rule(entity, "rule:en-trigger", language))
        from ..local_llm.extra_rules import recognize_extra_identifiers
        from .harden import expand_person_and_case_spans, recognize_hardened_fields

        for entity in recognize_extra_identifiers(text):
            tagged.append(_from_rule(entity, "rule:extra-id", language))
        for entity in recognize_hardened_fields(
            text, include_dates=bool(preset and preset.include_dates)
        ):
            tagged.append(_from_rule(entity, "rule:harden", language))
        for entity in self.dictionaries.recognize(text):
            tagged.append(_from_rule(entity, "dictionary", language))

        recognizer = self._recognizer()
        if recognizer is not None:
            recognizer.healthcheck()
            for candidate in recognizer.recognize(text, language):
                tagged.append(candidate)
        elif self.require_model:
            raise RuntimeError("本地神经网络 NER 不可用，已阻断处理。")

        tagged = [_clean_candidate(text, item) for item in tagged]
        tagged = [item for item in tagged if item is not None]
        expanded_rules = expand_person_and_case_spans(
            text,
            [RecognizedEntity(item.text, item.start, item.end, item.category) for item in tagged],
        )
        rebuilt: list[RecognitionCandidate] = []
        for original, fixed in zip(tagged, expanded_rules):
            if fixed.text != original.text or fixed.start != original.start or fixed.end != original.end or fixed.category != original.category:
                rebuilt.append(
                    RecognitionCandidate(
                        text=fixed.text,
                        start=fixed.start,
                        end=fixed.end,
                        category=fixed.category,
                        origin=original.origin,
                        sources=original.sources,
                        confidence=original.confidence,
                        alias_group=original.alias_group,
                        language=original.language,
                    )
                )
            else:
                rebuilt.append(original)
        tagged = rebuilt
        add_fields(text, language, tagged)
        if language in {"en", "zh-en"}:
            from .english_tab_rules import expand_english_person_mentions

            expanded_people = expand_english_person_mentions(
                text,
                [RecognizedEntity(item.text, item.start, item.end, item.category) for item in tagged],
            )
            known = {(item.start, item.end, item.category) for item in tagged}
            for item in expanded_people:
                if (item.start, item.end, item.category) not in known:
                    tagged.append(_from_rule(item, "rule:en-person-coref", language))

        clusters = extract_alias_clusters(text)
        lookup = alias_lookup(clusters)
        expanded: list[RecognitionCandidate] = []
        for candidate in tagged:
            cluster = lookup.get(candidate.text)
            if cluster is not None:
                candidate = RecognitionCandidate(
                    text=candidate.text,
                    start=candidate.start,
                    end=candidate.end,
                    category=candidate.category or cluster.category,
                    origin=candidate.origin,
                    sources=tuple(dict.fromkeys((*candidate.sources, "alias"))),
                    confidence=candidate.confidence,
                    alias_group=cluster.canonical,
                    language=candidate.language,
                )
            expanded.append(candidate)

        # Propagate aliases: if the canonical name was found, also tag later
        # exact occurrences of the short alias even when rules missed them.
        occupied = {(item.start, item.end) for item in expanded}
        for cluster in clusters:
            for member in cluster.members:
                start = 0
                while True:
                    index = text.find(member, start)
                    if index < 0:
                        break
                    end = index + len(member)
                    if (index, end) not in occupied and not any(
                        index < item.end and end > item.start for item in expanded
                    ):
                        expanded.append(
                            RecognitionCandidate(
                                text=member,
                                start=index,
                                end=end,
                                category=cluster.category,
                                origin="rule",
                                sources=("alias",),
                                confidence=0.93,
                                alias_group=cluster.canonical,
                                language=language,
                            )
                        )
                        occupied.add((index, end))
                    start = index + 1

        merged = merge_candidates(expanded)
        merged = _merge_adjacent_addresses(text, merged)
        merged = drop_whitelisted(merged, self.dictionaries.whitelist)
        if preset and preset.categories is not None:
            allowed = set(preset.categories)
            merged = tuple(item for item in merged if item.category in allowed)
        if preset and preset.id == "court_sharing":
            merged = sharing_fields(text, merged)
        if preset and not preset.include_money:
            merged = tuple(item for item in merged if item.category != "MONEY")
        return merged


_LEADING_JUNK = ("与", "和", "及", "同", "对", "向")
_ROLE_WORDS = (
    "原告", "被告", "Plaintiff", "Defendant", "Licensor", "Licensee",
)


def _clean_candidate(text: str, candidate: RecognitionCandidate) -> RecognitionCandidate | None:
    start, end = candidate.start, candidate.end
    value = text[start:end]
    if candidate.category == "PHONE" and re.fullmatch(r"\(\d{3}\)[ .-]?\d{3}[ .-]?\d{4}", value):
        return candidate
    while value and value[0] in " \t\"'“”‘’（(":
        start += 1
        value = text[start:end]
    while value and value[-1] in " \t\"'“”‘’）)。,，;；:：.":
        end -= 1
        value = text[start:end]
    if candidate.category in {"COMPANY", "ORG", "PERSON"}:
        for junk in _LEADING_JUNK:
            if value.startswith(junk) and len(value) > len(junk) + 1:
                start += len(junk)
                value = text[start:end]
        for role in _ROLE_WORDS:
            prefix = role + " "
            if value.startswith(prefix):
                start += len(prefix)
                value = text[start:end]
            elif value.startswith(role) and candidate.category == "COMPANY":
                start += len(role)
                value = text[start:end]
    value = value.strip()
    if not value or end <= start:
        return None
    if candidate.origin == "model" and candidate.confidence is not None and candidate.confidence < 0.45:
        return None
    if candidate.category == "PERSON" and len(value) > 24:
        return None
    if re.search(r"(人民法院|法院|法庭)$", value):
        return None
    for label in ("被告住址为", "原告住址为", "住址为", "住所为", "地址为"):
        if value.startswith(label) and len(value) > len(label) + 3:
            start += len(label)
            value = text[start:end]
    if value != candidate.text or start != candidate.start or end != candidate.end:
        return RecognitionCandidate(
            text=text[start:end],
            start=start,
            end=end,
            category=candidate.category,
            origin=candidate.origin,
            sources=candidate.sources,
            confidence=candidate.confidence,
            alias_group=candidate.alias_group,
            language=candidate.language,
        )
    return candidate


def _merge_adjacent_addresses(
    text: str, candidates: tuple[RecognitionCandidate, ...]
) -> tuple[RecognitionCandidate, ...]:
    if not candidates:
        return candidates
    merged: list[RecognitionCandidate] = []
    for item in candidates:
        if (
            merged
            and item.category == "ADDRESS"
            and merged[-1].category == "ADDRESS"
            and 0 <= item.start - merged[-1].end <= 2
            and text[merged[-1].end : item.start] in {"", ",", ", ", "，"}
        ):
            prev = merged[-1]
            merged[-1] = RecognitionCandidate(
                text=text[prev.start : item.end],
                start=prev.start,
                end=item.end,
                category="ADDRESS",
                origin=prev.origin if prev.origin == item.origin else "rule",
                sources=tuple(dict.fromkeys((*prev.sources, *item.sources))),
                confidence=min(
                    prev.confidence or 1.0,
                    item.confidence or 1.0,
                ),
                alias_group=prev.alias_group or item.alias_group,
                language=prev.language or item.language,
            )
            continue
        merged.append(item)
    return tuple(merged)


def recognize_text(
    text: str,
    *,
    language: str | None = None,
    recognizer: NeuralRecognizer | None = None,
    dictionaries: DictionaryStore | None = None,
    require_model: bool = True,
    preset_id: str | None = None,
) -> tuple[RecognitionCandidate, ...]:
    pipeline = NonLlmPipeline(
        recognizer=recognizer,
        dictionaries=dictionaries,
        require_model=require_model,
    )
    return pipeline.recognize(text, language=language, preset_id=preset_id)


def candidates_to_entities(
    candidates: Iterable[RecognitionCandidate],
) -> tuple[RecognizedEntity, ...]:
    entities = [
        RecognizedEntity(item.text, item.start, item.end, item.category)
        for item in candidates
    ]
    return tuple(_dedup_and_sort(entities))


@dataclass(frozen=True)
class PipelineReviewResult:
    blocks: tuple[DocumentBlock, ...]
    session: ReviewSession
    candidates: tuple[RecognitionCandidate, ...]
    language: str


def build_review_session(
    blocks: Iterable[DocumentBlock],
    *,
    recognizer: NeuralRecognizer | None = None,
    dictionaries: DictionaryStore | None = None,
    require_model: bool = True,
    preset_id: str | None = None,
    language: str | None = None,
) -> PipelineReviewResult:
    block_tuple = tuple(blocks)
    pipeline = NonLlmPipeline(
        recognizer=recognizer,
        dictionaries=dictionaries,
        require_model=require_model,
    )
    joined = "\n".join(block.text for block in block_tuple)
    language = language or _language_of(joined)
    occurrences: list[EntityOccurrence] = []
    all_candidates: list[RecognitionCandidate] = []
    counter = 0
    for block in block_tuple:
        candidates = pipeline.recognize(
            block.text, language=language, preset_id=preset_id
        )
        all_candidates.extend(candidates)
        for candidate in candidates:
            counter += 1
            origin = "ner" if candidate.origin == "model" else "rule"
            occurrences.append(
                EntityOccurrence(
                    id=f"nl-{counter:05d}",
                    text=candidate.text,
                    category=candidate.category,
                    location=SourceLocation(
                        format=block.format,
                        block_id=block.id,
                        path=block.path,
                        start=candidate.start,
                        end=candidate.end,
                    ),
                    sources=candidate.sources,
                    languages=(language,),
                    confidence=candidate.confidence,
                    origin=origin,
                    group_id=candidate.alias_group,
                )
            )
    expanded = expand_recognized_values_to_exact_occurrences(block_tuple, occurrences)
    session = ReviewSession(block_tuple, expanded)
    return PipelineReviewResult(
        blocks=block_tuple,
        session=session,
        candidates=tuple(all_candidates),
        language=language,
    )
