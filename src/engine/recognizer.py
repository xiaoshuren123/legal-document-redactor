# -*- coding: utf-8 -*-
"""Pluggable CPU neural NER backbone (GLiNER / ONNX, no LLM).

The production default is a multilingual GLiNER span model running locally
on CPU, optionally through ONNX Runtime.  Tests may inject a stub
recognizer; production paths fail closed when the model cannot be loaded.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Protocol

from .chunking import iter_windows, map_span
from .types import RecognitionCandidate


DEFAULT_MODEL_ID = os.environ.get(
    "LEGAL_REDACTOR_NER_MODEL",
    "urchade/gliner_multi-v2.1",
)
DEFAULT_CACHE = Path(
    os.environ.get(
        "LEGAL_REDACTOR_MODEL_DIR",
        str(Path.home() / ".cache" / "legal-document-redactor" / "models"),
    )
)

GLINER_LABELS = (
    "person",
    "organization",
    "company",
    "location",
    "address",
    "人名",
    "公司",
    "机构",
    "地址",
    "地点",
)

_LABEL_TO_CATEGORY = {
    "person": "PERSON",
    "人名": "PERSON",
    "per": "PERSON",
    "organization": "COMPANY",
    "org": "COMPANY",
    "company": "COMPANY",
    "公司": "COMPANY",
    "机构": "ORG",
    "location": "ADDRESS",
    "address": "ADDRESS",
    "地址": "ADDRESS",
    "地点": "ADDRESS",
    "gpe": "ADDRESS",
    "loc": "ADDRESS",
}

_PLACEHOLDERS = {
    "甲方", "乙方", "丙方", "丁方", "原告", "被告", "本院", "本公司",
    "Plaintiff", "Defendant", "Party A", "Party B", "the Company",
}


class NeuralRecognizer(Protocol):
    def healthcheck(self) -> None: ...

    def recognize(self, text: str, language: str | None = None) -> list[RecognitionCandidate]: ...


@dataclass
class StubRecognizer:
    """Deterministic stand-in used only when a test injects it."""

    entities: tuple[RecognitionCandidate, ...] = ()

    def healthcheck(self) -> None:
        return None

    def recognize(self, text: str, language: str | None = None) -> list[RecognitionCandidate]:
        hits = []
        for item in self.entities:
            start = text.find(item.text)
            if start >= 0:
                hits.append(
                    RecognitionCandidate(
                        text=item.text,
                        start=start,
                        end=start + len(item.text),
                        category=item.category,
                        origin="model",
                        sources=("model:stub",),
                        confidence=item.confidence or 0.99,
                        language=language,
                    )
                )
        return hits


class GlinerRecognizer:
    """Local multilingual GLiNER backbone with sliding-window inference."""

    def __init__(
        self,
        model_id: str = DEFAULT_MODEL_ID,
        *,
        cache_dir: Path | None = None,
        threshold: float = 0.42,
        window_size: int = 420,
        overlap: int = 80,
        prefer_onnx: bool = True,
    ) -> None:
        self.model_id = model_id
        self.cache_dir = Path(cache_dir or DEFAULT_CACHE)
        self.threshold = threshold
        self.window_size = window_size
        self.overlap = overlap
        self.prefer_onnx = prefer_onnx
        self._model = None
        self.runtime = "unloaded"

    def healthcheck(self) -> None:
        self._ensure_model()

    def _ensure_model(self):
        if self._model is not None:
            return self._model
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        try:
            from ..compat import apply_torch_jit_shim

            apply_torch_jit_shim()
            from gliner import GLiNER
        except ImportError as exc:
            raise RuntimeError("未安装 GLiNER，无法加载本地神经网络 NER。") from exc

        load_kwargs = {
            "cache_dir": str(self.cache_dir),
        }
        model = None
        onnx_error = None
        if self.prefer_onnx:
            try:
                model = GLiNER.from_pretrained(
                    self.model_id,
                    load_onnx_model=True,
                    load_tokenizer=True,
                    **load_kwargs,
                )
                self.runtime = "onnx"
            except Exception as exc:  # noqa: BLE001  ONNX 导出/权重缺失时回退 PyTorch CPU
                onnx_error = exc
                model = None
        if model is None:
            try:
                model = GLiNER.from_pretrained(self.model_id, **load_kwargs)
                self.runtime = "pytorch-cpu"
            except Exception as exc:
                detail = f" ONNX 失败：{onnx_error}" if onnx_error else ""
                raise RuntimeError(
                    f"本地 NER 模型加载失败：{self.model_id}.{detail}"
                ) from exc
        try:
            model = model.to("cpu")
        except Exception:
            pass
        self._model = model
        return model

    def recognize(self, text: str, language: str | None = None) -> list[RecognitionCandidate]:
        if not text or not text.strip():
            return []
        model = self._ensure_model()
        hits: list[RecognitionCandidate] = []
        seen: set[tuple[int, int, str]] = set()
        for window in iter_windows(
            text, window_size=self.window_size, overlap=self.overlap
        ):
            predictions = model.predict_entities(
                window.text,
                list(GLINER_LABELS),
                threshold=self.threshold,
                flat_ner=True,
            )
            for item in predictions:
                label = str(item.get("label", "")).strip().lower()
                category = _LABEL_TO_CATEGORY.get(label)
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
                score = item.get("score")
                hits.append(
                    RecognitionCandidate(
                        text=value,
                        start=start,
                        end=end,
                        category=category,
                        origin="model",
                        sources=(f"model:gliner:{self.runtime}",),
                        confidence=float(score) if score is not None else None,
                        language=language,
                    )
                )
        return hits


def _accept_span(value: str, category: str) -> bool:
    cleaned = value.strip()
    if len(cleaned) < 2:
        return False
    if cleaned in _PLACEHOLDERS:
        return False
    if category == "PERSON" and len(cleaned) > 40:
        return False
    if category in {"COMPANY", "ORG"} and len(cleaned) > 80:
        return False
    if category == "ADDRESS" and len(cleaned) < 3:
        return False
    # Drop spans that are only punctuation or digits.
    if not any(ch.isalnum() or "\u4e00" <= ch <= "\u9fff" for ch in cleaned):
        return False
    return True


_DEFAULT = None


def get_default_recognizer():
    global _DEFAULT
    if _DEFAULT is None:
        from .chinese_ner import CluenerRecognizer, EnsembleRecognizer

        _DEFAULT = EnsembleRecognizer(GlinerRecognizer(), CluenerRecognizer())
    return _DEFAULT


def reset_default_recognizer() -> None:
    global _DEFAULT
    _DEFAULT = None
