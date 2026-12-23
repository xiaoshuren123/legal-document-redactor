# -*- coding: utf-8 -*-
"""Chinese RoBERTa-CLUENER token-classification backbone (CPU, no LLM)."""

from __future__ import annotations

from pathlib import Path

from .chunking import iter_windows, map_span
from .recognizer import DEFAULT_CACHE, _accept_span
from .types import RecognitionCandidate


CLUENER_MODEL_ID = "uer/roberta-base-finetuned-cluener2020-chinese"
_LABEL_MAP = {
    "name": "PERSON",
    "company": "COMPANY",
    "organization": "ORG",
    "government": "ORG",
    "address": "ADDRESS",
    "scene": "ADDRESS",
}


class CluenerRecognizer:
    def __init__(self, model_id: str = CLUENER_MODEL_ID, cache_dir: Path | None = None) -> None:
        self.model_id = model_id
        self.cache_dir = Path(cache_dir or DEFAULT_CACHE)
        self._pipeline = None
        self.runtime = "unloaded"

    def healthcheck(self) -> None:
        self._ensure()

    def _ensure(self):
        if self._pipeline is not None:
            return self._pipeline
        from ..compat import apply_torch_jit_shim

        apply_torch_jit_shim()
        from transformers import pipeline

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._pipeline = pipeline(
            "token-classification",
            model=self.model_id,
            tokenizer=self.model_id,
            aggregation_strategy="simple",
            device=-1,
            model_kwargs={"cache_dir": str(self.cache_dir)},
        )
        self.runtime = "pytorch-cpu"
        return self._pipeline

    def recognize(self, text: str, language: str | None = None) -> list[RecognitionCandidate]:
        if not text or not text.strip():
            return []
        if not any("\u4e00" <= ch <= "\u9fff" for ch in text):
            return []
        nlp = self._ensure()
        hits: list[RecognitionCandidate] = []
        seen: set[tuple[int, int, str]] = set()
        for window in iter_windows(text, window_size=400, overlap=80):
            for item in nlp(window.text):
                raw = str(item.get("entity_group") or item.get("entity") or "")
                label = raw.lower().replace("b-", "").replace("i-", "").replace("s-", "").replace("e-", "")
                category = _LABEL_MAP.get(label)
                if category is None:
                    continue
                local_start = int(item["start"])
                local_end = int(item["end"])
                if local_end <= local_start:
                    continue
                start, end = map_span(window, local_start, local_end)
                value = text[start:end]
                if not _accept_span(value, category):
                    continue
                key = (start, end, category)
                if key in seen:
                    continue
                seen.add(key)
                hits.append(
                    RecognitionCandidate(
                        text=value,
                        start=start,
                        end=end,
                        category=category,
                        origin="model",
                        sources=(f"model:cluener:{self.runtime}",),
                        confidence=float(item.get("score") or 0.0),
                        language=language or "zh",
                    )
                )
        return hits


class EnsembleRecognizer:
    """Run GLiNER plus Chinese CLUENER and concatenate candidates."""

    def __init__(self, primary, secondary=None) -> None:
        self.primary = primary
        self.secondary = secondary
        self.runtime = "ensemble"
        self.model_id = getattr(primary, "model_id", "ensemble")

    def healthcheck(self) -> None:
        self.primary.healthcheck()
        if self.secondary is not None:
            self.secondary.healthcheck()

    def recognize(self, text: str, language: str | None = None) -> list[RecognitionCandidate]:
        hits = list(self.primary.recognize(text, language))
        if self.secondary is not None:
            hits.extend(self.secondary.recognize(text, language))
        return hits
