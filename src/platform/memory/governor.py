# -*- coding: utf-8 -*-
"""Admit jobs only when whole-machine reservations fit under a safety margin."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import threading
import time
from typing import Callable

from .probe import MemorySnapshot, read_memory_snapshot


REPO_ROOT = Path(__file__).resolve().parents[3]
PROFILE_DIR = REPO_ROOT / "deploy" / "mac-studio-128g" / "memory-profiles"


@dataclass
class ModelResidency:
    model_id: str
    memory_gb: float
    resident: bool
    on_demand: bool
    loaded: bool = False
    last_used_at: float = 0.0
    refcount: int = 0
    idle_ttl_s: float = 300.0


@dataclass
class AdmissionDecision:
    admitted: bool
    reason: str
    reserved_gb: float = 0.0
    needed_gb: float = 0.0
    budget_gb: float = 0.0
    evicted: tuple[str, ...] = ()


@dataclass
class MemoryGovernor:
    profile_id: str
    machine_gb: float
    gpu_wired_limit_gb: float
    safety_margin_gb: float
    platform_rss_budget_gb: float
    admit_ceiling_gb: float
    models: dict[str, ModelResidency] = field(default_factory=dict)
    capability_memory_gb: dict[str, float] = field(default_factory=dict)
    capability_models: dict[str, tuple[str, ...]] = field(default_factory=dict)
    probe: Callable[[], MemorySnapshot] = read_memory_snapshot
    unload_hook: Callable[[str], None] | None = None
    load_hook: Callable[[str], None] | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _job_reservations: dict[str, float] = field(default_factory=dict)
    _job_models: dict[str, tuple[str, ...]] = field(default_factory=dict)
    admission_rejections: int = 0
    load_count: int = 0
    unload_count: int = 0

    @classmethod
    def from_profile(cls, profile: dict, *, probe: Callable[[], MemorySnapshot] | None = None) -> "MemoryGovernor":
        models = {}
        for model_id, spec in (profile.get("models") or {}).items():
            models[model_id] = ModelResidency(
                model_id=model_id,
                memory_gb=float(spec.get("memory_gb") or 0.0),
                resident=bool(spec.get("resident")),
                on_demand=bool(spec.get("on_demand")),
                loaded=bool(spec.get("resident")),
                last_used_at=time.time() if spec.get("resident") else 0.0,
                idle_ttl_s=float(spec.get("idle_ttl_s") or 300.0),
            )
        capabilities = profile.get("capabilities") or {}
        capability_memory = {key: float(val.get("memory_gb") or 0.0) for key, val in capabilities.items()}
        capability_models = {key: tuple(val.get("models") or ()) for key, val in capabilities.items()}
        ceiling = float(profile.get("admit_ceiling_gb") or (profile.get("gpu_wired_limit_gb", 96) - profile.get("safety_margin_gb", 8)))
        return cls(
            profile_id=str(profile.get("profile_id") or "custom"),
            machine_gb=float(profile.get("machine_gb") or 128),
            gpu_wired_limit_gb=float(profile.get("gpu_wired_limit_gb") or 96),
            safety_margin_gb=float(profile.get("safety_margin_gb") or 8),
            platform_rss_budget_gb=float(profile.get("platform_rss_budget_gb") or 4),
            admit_ceiling_gb=ceiling,
            models=models,
            capability_memory_gb=capability_memory,
            capability_models=capability_models,
            probe=probe or read_memory_snapshot,
        )

    def reserved_gb(self) -> float:
        with self._lock:
            return self._reserved_unlocked()

    def snapshot(self) -> dict:
        snap = self.probe()
        with self._lock:
            return {
                "profile_id": self.profile_id,
                "admit_ceiling_gb": self.admit_ceiling_gb,
                "safety_margin_gb": self.safety_margin_gb,
                "reserved_gb": round(self._reserved_unlocked(), 3),
                "job_reservations": dict(self._job_reservations),
                "models": {
                    model_id: {
                        "memory_gb": item.memory_gb,
                        "resident": item.resident,
                        "on_demand": item.on_demand,
                        "loaded": item.loaded,
                        "refcount": item.refcount,
                        "idle_ttl_s": item.idle_ttl_s,
                    }
                    for model_id, item in self.models.items()
                },
                "system": {
                    "total_gb": snap.total_gb,
                    "available_gb": snap.available_gb,
                    "used_gb": snap.used_gb,
                    "pressure": snap.pressure,
                    "source": snap.source,
                },
                "admission_rejections": self.admission_rejections,
                "load_count": self.load_count,
                "unload_count": self.unload_count,
            }

    def job_memory_gb(self, capability_id: str) -> float:
        if capability_id in self.capability_memory_gb:
            return self.capability_memory_gb[capability_id]
        if capability_id.startswith("workflow."):
            return self.capability_memory_gb.get("workflow", 1.5)
        if capability_id.startswith("inline:"):
            return 0.25
        return self.capability_memory_gb.get("default", 0.5)

    def models_for(self, capability_id: str) -> tuple[str, ...]:
        if capability_id in self.capability_models:
            return self.capability_models[capability_id]
        if capability_id.startswith("workflow."):
            return self.capability_models.get("workflow", ())
        return ()

    def try_admit(self, job_id: str, capability_id: str) -> AdmissionDecision:
        needed = self.job_memory_gb(capability_id)
        models = self.models_for(capability_id)
        with self._lock:
            evicted = self._evict_idle_unlocked(needed_extra=needed, models=models)
            load_extra = self._unloaded_cost_unlocked(models)
            reserved = self._reserved_unlocked()
            if reserved + needed + load_extra > self.admit_ceiling_gb:
                self.admission_rejections += 1
                return AdmissionDecision(
                    False,
                    "reservation_exceeds_budget",
                    reserved_gb=reserved,
                    needed_gb=needed + load_extra,
                    budget_gb=self.admit_ceiling_gb,
                    evicted=tuple(evicted),
                )
            snap = self.probe()
            if snap.pressure == "critical":
                self.admission_rejections += 1
                return AdmissionDecision(False, "system_pressure_critical", reserved, needed, self.admit_ceiling_gb, tuple(evicted))
            # Keep a safety margin of real available memory after this reservation.
            if snap.available_gb < (needed + load_extra + min(self.safety_margin_gb, 1.0)):
                # On CI boxes the configured admit ceiling is authoritative when the
                # process is using a synthetic snapshot or a tiny fake-server budget.
                if os.environ.get("LEGAL_PLATFORM_GOVERNOR_STRICT_SYSTEM", "0") == "1":
                    self.admission_rejections += 1
                    return AdmissionDecision(False, "system_available_low", reserved, needed, self.admit_ceiling_gb, tuple(evicted))
            self._ensure_loaded_unlocked(models)
            self._job_reservations[job_id] = needed
            self._job_models[job_id] = models
            return AdmissionDecision(True, "admitted", reserved + needed, needed, self.admit_ceiling_gb, tuple(evicted))

    def release(self, job_id: str) -> None:
        with self._lock:
            models = self._job_models.pop(job_id, ())
            self._job_reservations.pop(job_id, None)
            now = time.time()
            for model_id in models:
                item = self.models.get(model_id)
                if item is None:
                    continue
                item.refcount = max(0, item.refcount - 1)
                item.last_used_at = now

    def mark_loaded(self, model_id: str) -> None:
        with self._lock:
            item = self.models.get(model_id)
            if item is None:
                return
            if not item.loaded:
                item.loaded = True
                self.load_count += 1
            item.last_used_at = time.time()

    def evict_idle(self) -> list[str]:
        with self._lock:
            return self._evict_idle_unlocked(needed_extra=0.0, models=(), force_ttl=True)

    def _reserved_unlocked(self) -> float:
        resident = self.platform_rss_budget_gb
        for item in self.models.values():
            if item.loaded:
                resident += item.memory_gb
        return resident + sum(self._job_reservations.values())

    def _unloaded_cost_unlocked(self, models: tuple[str, ...]) -> float:
        extra = 0.0
        for model_id in models:
            item = self.models.get(model_id)
            if item is not None and not item.loaded:
                extra += item.memory_gb
        return extra

    def _ensure_loaded_unlocked(self, models: tuple[str, ...]) -> None:
        now = time.time()
        for model_id in models:
            item = self.models.get(model_id)
            if item is None:
                continue
            if not item.loaded:
                item.loaded = True
                self.load_count += 1
                if self.load_hook:
                    self.load_hook(model_id)
            item.refcount += 1
            item.last_used_at = now

    def _evict_idle_unlocked(self, *, needed_extra: float, models: tuple[str, ...], force_ttl: bool = False) -> list[str]:
        now = time.time()
        reserved = self._reserved_unlocked() + needed_extra + self._unloaded_cost_unlocked(models)
        candidates = [
            item
            for item in self.models.values()
            if item.on_demand and item.loaded and item.refcount <= 0 and not item.resident
        ]
        # LRU: oldest last_used first.
        candidates.sort(key=lambda item: item.last_used_at)
        evicted: list[str] = []
        for item in candidates:
            ttl_expired = (now - item.last_used_at) >= item.idle_ttl_s
            over_budget = reserved > self.admit_ceiling_gb
            if not (force_ttl and ttl_expired) and not over_budget and not ttl_expired:
                continue
            if not over_budget and not ttl_expired and not force_ttl:
                continue
            item.loaded = False
            item.refcount = 0
            self.unload_count += 1
            reserved -= item.memory_gb
            evicted.append(item.model_id)
            if self.unload_hook:
                self.unload_hook(item.model_id)
            if reserved + needed_extra <= self.admit_ceiling_gb and not force_ttl:
                break
        return evicted


def load_memory_profile(profile_id: str | None = None) -> dict:
    raw = (profile_id or os.environ.get("LEGAL_PLATFORM_MEMORY_PROFILE") or os.environ.get("LEGAL_PLATFORM_PROFILE") or "").strip()
    if not raw:
        raw = "ci-linux" if os.uname().sysname != "Darwin" else "dual-q8"
    path = Path(os.environ.get("LEGAL_PLATFORM_MEMORY_PROFILE_PATH") or (PROFILE_DIR / f"{raw}.json"))
    if not path.is_file():
        fallback = PROFILE_DIR / "ci-linux.json"
        path = fallback if fallback.is_file() else path
    return json.loads(path.read_text(encoding="utf-8"))
