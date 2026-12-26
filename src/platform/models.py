# -*- coding: utf-8 -*-
"""Shared local model runtime router with logical slots and concurrency semaphores.

Capabilities must request logical slots such as ``llm:instruct-shared`` or
``ner:legal-zh-en``. They must not load private copies of the same weights.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import os
import threading
from typing import Any, Iterator

from .profiles import LOGICAL_SLOTS, active_profile, memory_budget


SLOT_KIND = {
    "llm:zh-core": "llm",
    "llm:en-translate": "llm",
    "llm:instruct-shared": "llm",
    "ner:legal-zh-en": "ner",
    "ocr:default": "ocr",
    "asr:default": "asr",
    "rag:embedding": "rag",
    "rag:reranker": "rag",
    "rag:vectordb": "rag",
}


@dataclass
class LoadedModel:
    slot_id: str
    backend: str
    handle: Any
    refcount: int = 0
    owners: set[str] = field(default_factory=set)


@dataclass
class ModelRuntimeRouter:
    """Load each weight set once and share it across capabilities."""

    ner_slots: int = 2
    llm_slots: int = 1
    ocr_slots: int = 1
    asr_slots: int = 1
    rag_slots: int = 2
    _models: dict[str, LoadedModel] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _load_locks: dict[str, threading.Lock] = field(default_factory=dict)
    _semaphores: dict[str, threading.Semaphore] = field(init=False)

    def __post_init__(self) -> None:
        profile = active_profile()
        if self.llm_slots == 1 and profile.llm_concurrency > 1 and os.uname().sysname == "Darwin":
            self.llm_slots = profile.llm_concurrency
        self._semaphores = {
            "llm": threading.Semaphore(self.llm_slots),
            "ner": threading.Semaphore(self.ner_slots),
            "ocr": threading.Semaphore(self.ocr_slots),
            "asr": threading.Semaphore(self.asr_slots),
            "rag": threading.Semaphore(self.rag_slots),
        }

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "profile": active_profile().profile_id,
                "logical_slots": list(LOGICAL_SLOTS),
                "loaded": [
                    {
                        "slot_id": item.slot_id,
                        "backend": item.backend,
                        "refcount": item.refcount,
                        "owners": sorted(item.owners),
                    }
                    for item in self._models.values()
                ],
                "concurrency": {
                    "ner": self.ner_slots,
                    "llm": self.llm_slots,
                    "ocr": self.ocr_slots,
                    "asr": self.asr_slots,
                    "rag": self.rag_slots,
                },
                "memory_budget": memory_budget(),
            }

    def request_slot(self, slot_id: str, *, owner: str = "unknown"):
        if slot_id not in SLOT_KIND:
            raise KeyError(f"unknown logical model slot: {slot_id}")
        loaders = {
            "llm:zh-core": lambda: self._load_llm_slot("zh"),
            "llm:en-translate": lambda: self._load_llm_slot("en"),
            "llm:instruct-shared": lambda: self._load_llm_slot("zh"),
            "ner:legal-zh-en": self._load_ner,
            "ocr:default": self._load_ocr,
            "asr:default": self._load_placeholder,
            "rag:embedding": self._load_placeholder,
            "rag:reranker": self._load_placeholder,
            "rag:vectordb": self._load_placeholder,
        }
        return self._get_or_load(slot_id, owner, loaders[slot_id])

    def get_ner(self):
        return self.request_slot("ner:legal-zh-en", owner="redaction")

    def get_llm(self, language: str = "zh"):
        slot = "llm:en-translate" if language == "en" else "llm:zh-core"
        return self.request_slot(slot, owner="redaction")

    def _load_llm_slot(self, language: str):
        from ..local_llm.adapter import build_adapter_for_slot

        handle = build_adapter_for_slot(language)
        return handle, handle.info.backend

    def get_ocr(self):
        return self.request_slot("ocr:default", owner="redaction")

    def _load_ner(self):
        from ..engine.recognizer import get_default_recognizer

        handle = get_default_recognizer()
        handle.healthcheck()
        return handle, getattr(handle, "runtime", "onnx/pytorch")

    def _load_llm(self):
        from ..local_llm.adapter import get_default_adapter

        handle = get_default_adapter()
        return handle, handle.info.backend

    def _load_ocr(self):
        from ..ocr_engine import _rapidocr

        return _rapidocr(), "rapidocr-onnx"

    def _load_placeholder(self):
        # Future capabilities attach real loaders; the slot is reserved so they
        # cannot accidentally start a second LLM copy.
        return {"reserved": True}, "reserved"

    def _get_or_load(self, slot_id: str, owner: str, loader):
        with self._lock:
            existing = self._models.get(slot_id)
            if existing is not None:
                existing.refcount += 1
                existing.owners.add(owner)
                return existing.handle
            load_lock = self._load_locks.setdefault(slot_id, threading.Lock())
        with load_lock:
            with self._lock:
                existing = self._models.get(slot_id)
                if existing is not None:
                    existing.refcount += 1
                    existing.owners.add(owner)
                    return existing.handle
            handle, backend = loader()
            with self._lock:
                self._models[slot_id] = LoadedModel(slot_id, backend, handle, refcount=1, owners={owner})
                return handle

    @contextmanager
    def acquire(self, slot_or_kind: str) -> Iterator[None]:
        kind = SLOT_KIND.get(slot_or_kind, slot_or_kind)
        semaphore = self._semaphores[kind]
        acquired = semaphore.acquire(timeout=120)
        if not acquired:
            raise TimeoutError(f"{slot_or_kind} runtime slot timeout")
        try:
            yield
        finally:
            semaphore.release()
