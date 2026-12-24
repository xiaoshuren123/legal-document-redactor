# -*- coding: utf-8 -*-
"""Minimal Prometheus text exposition for queue, admission, and model residency."""

from __future__ import annotations

from threading import Lock


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = Lock()
        self._counters: dict[str, float] = {}
        self._gauges: dict[str, float] = {}

    def inc(self, name: str, value: float = 1.0) -> None:
        with self._lock:
            self._counters[name] = self._counters.get(name, 0.0) + value

    def set_gauge(self, name: str, value: float) -> None:
        with self._lock:
            self._gauges[name] = float(value)

    def observe_wait(self, seconds: float) -> None:
        self.inc("platform_queue_wait_seconds_sum", seconds)
        self.inc("platform_queue_wait_seconds_count", 1.0)
        self.set_gauge("platform_queue_wait_seconds_last", seconds)

    def render(self, extra_gauges: dict[str, float] | None = None) -> str:
        lines = [
            "# HELP platform_queue_depth Jobs by status.",
            "# TYPE platform_queue_depth gauge",
            "# HELP platform_queue_wait_seconds Time spent queued before start.",
            "# TYPE platform_queue_wait_seconds summary",
            "# HELP platform_admission_rejections_total Jobs refused admission and kept queued.",
            "# TYPE platform_admission_rejections_total counter",
            "# HELP platform_memory_reserved_gb Whole-machine reserved memory.",
            "# TYPE platform_memory_reserved_gb gauge",
            "# HELP platform_model_load_total On-demand or resident model loads.",
            "# TYPE platform_model_load_total counter",
            "# HELP platform_model_unload_total Model unloads after idle TTL or LRU eviction.",
            "# TYPE platform_model_unload_total counter",
        ]
        with self._lock:
            gauges = dict(self._gauges)
            counters = dict(self._counters)
        if extra_gauges:
            gauges.update(extra_gauges)
        for name, value in sorted(gauges.items()):
            metric = name.split("{", 1)[0]
            lines.append(f"{metric} {value}" if "{" not in name else f"{name} {value}")
        for name, value in sorted(counters.items()):
            lines.append(f"{name} {value}")
        return "\n".join(lines) + "\n"


METRICS = MetricsRegistry()
