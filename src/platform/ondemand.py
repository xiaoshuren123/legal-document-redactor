# -*- coding: utf-8 -*-
"""On-demand model load/unload with idle TTL. llama-swap is used when configured."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
import threading
import time
from typing import Callable
from urllib import error, request


@dataclass
class OnDemandModelManager:
    idle_ttl_s: float = 300.0
    llama_swap_url: str | None = None
    loader: Callable[[str], None] | None = None
    unloader: Callable[[str], None] | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _loaded: dict[str, float] = field(default_factory=dict)
    load_count: int = 0
    unload_count: int = 0

    def __post_init__(self) -> None:
        if self.llama_swap_url is None:
            self.llama_swap_url = os.environ.get("LEGAL_PLATFORM_LLAMA_SWAP_URL") or None

    def ensure_loaded(self, model_id: str) -> None:
        with self._lock:
            if model_id in self._loaded:
                self._loaded[model_id] = time.time()
                return
        self._load(model_id)
        with self._lock:
            self._loaded[model_id] = time.time()
            self.load_count += 1

    def unload(self, model_id: str) -> None:
        with self._lock:
            if model_id not in self._loaded:
                return
            self._loaded.pop(model_id, None)
        self._unload(model_id)
        with self._lock:
            self.unload_count += 1

    def evict_idle(self, now: float | None = None) -> list[str]:
        now = time.time() if now is None else now
        stale: list[str] = []
        with self._lock:
            for model_id, last in list(self._loaded.items()):
                if now - last >= self.idle_ttl_s:
                    stale.append(model_id)
        for model_id in stale:
            self.unload(model_id)
        return stale

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "loaded": sorted(self._loaded),
                "idle_ttl_s": self.idle_ttl_s,
                "load_count": self.load_count,
                "unload_count": self.unload_count,
                "llama_swap_url": self.llama_swap_url,
            }

    def _load(self, model_id: str) -> None:
        if self.loader:
            self.loader(model_id)
            return
        if self.llama_swap_url:
            self._swap_request("POST", f"/upstream/{model_id}")

    def _unload(self, model_id: str) -> None:
        if self.unloader:
            self.unloader(model_id)
            return
        if self.llama_swap_url:
            try:
                self._swap_request("POST", f"/unload/{model_id}")
            except Exception:
                return

    def _swap_request(self, method: str, path: str) -> None:
        url = self.llama_swap_url.rstrip("/") + path
        req = request.Request(url, method=method, data=b"{}", headers={"Content-Type": "application/json"})
        try:
            with request.urlopen(req, timeout=30) as response:
                response.read()
        except error.URLError as exc:
            raise RuntimeError(f"llama-swap request failed: {exc}") from exc
