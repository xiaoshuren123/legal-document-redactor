# -*- coding: utf-8 -*-
"""Read system memory pressure on macOS and Linux without third-party agents."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import sys


@dataclass(frozen=True)
class MemorySnapshot:
    total_gb: float
    available_gb: float
    used_gb: float
    pressure: str
    source: str
    swap_used_gb: float = 0.0

    @property
    def used_ratio(self) -> float:
        if self.total_gb <= 0:
            return 0.0
        return max(0.0, min(1.0, self.used_gb / self.total_gb))


def read_memory_snapshot() -> MemorySnapshot:
    override = os.environ.get("LEGAL_PLATFORM_MEMORY_SNAPSHOT")
    if override:
        return _from_override(override)
    if sys.platform == "darwin":
        return _read_macos()
    return _read_linux()


def _from_override(raw: str) -> MemorySnapshot:
    # Format: total_gb,available_gb,pressure
    parts = [item.strip() for item in raw.split(",")]
    total = float(parts[0])
    available = float(parts[1]) if len(parts) > 1 else total
    pressure = parts[2] if len(parts) > 2 else "normal"
    used = max(0.0, total - available)
    return MemorySnapshot(total, available, used, pressure, "override")


def _read_linux() -> MemorySnapshot:
    info = _parse_meminfo(Path("/proc/meminfo").read_text(encoding="utf-8"))
    total = info.get("MemTotal", 0.0)
    available = info.get("MemAvailable", info.get("MemFree", 0.0))
    swap_total = info.get("SwapTotal", 0.0)
    swap_free = info.get("SwapFree", 0.0)
    used = max(0.0, total - available)
    pressure = "normal"
    if total > 0 and available / total < 0.08:
        pressure = "critical"
    elif total > 0 and available / total < 0.15:
        pressure = "warn"
    return MemorySnapshot(
        total_gb=round(total, 3),
        available_gb=round(available, 3),
        used_gb=round(used, 3),
        pressure=pressure,
        source="linux:/proc/meminfo",
        swap_used_gb=round(max(0.0, swap_total - swap_free), 3),
    )


def _parse_meminfo(text: str) -> dict[str, float]:
    values: dict[str, float] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        match = re.search(r"([0-9.]+)", rest)
        if not match:
            continue
        kb = float(match.group(1))
        values[key] = kb / (1024 * 1024)
    return values


def _read_macos() -> MemorySnapshot:
    total = _macos_total_gb()
    page_size, pages = _macos_vm_stat()
    free_pages = pages.get("Pages free", 0) + pages.get("Pages speculative", 0)
    available = (free_pages * page_size) / (1024 ** 3)
    # Prefer memory_pressure when present; it already accounts for compressor/wired.
    pressure, pressure_available = _macos_memory_pressure()
    if pressure_available is not None:
        available = pressure_available
    used = max(0.0, total - available)
    return MemorySnapshot(
        total_gb=round(total, 3),
        available_gb=round(available, 3),
        used_gb=round(used, 3),
        pressure=pressure,
        source="macos:vm_stat+memory_pressure+sysctl",
    )


def _macos_total_gb() -> float:
    try:
        raw = subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True, timeout=2)
        return int(raw.strip()) / (1024 ** 3)
    except Exception:
        return 128.0


def _macos_vm_stat() -> tuple[int, dict[str, int]]:
    page_size = 16384
    pages: dict[str, int] = {}
    try:
        raw = subprocess.check_output(["vm_stat"], text=True, timeout=2)
    except Exception:
        return page_size, pages
    match = re.search(r"page size of (\d+) bytes", raw)
    if match:
        page_size = int(match.group(1))
    for line in raw.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        digits = re.search(r"(\d+)", rest.replace(".", ""))
        if digits:
            pages[key.strip()] = int(digits.group(1))
    return page_size, pages


def _macos_memory_pressure() -> tuple[str, float | None]:
    try:
        raw = subprocess.check_output(["memory_pressure"], text=True, timeout=2)
    except Exception:
        return "unknown", None
    pressure = "normal"
    lowered = raw.lower()
    if "critical" in lowered:
        pressure = "critical"
    elif "warn" in lowered:
        pressure = "warn"
    match = re.search(r"System-wide memory free percentage:\s*(\d+)%", raw)
    available = None
    if match:
        total = _macos_total_gb()
        available = total * (int(match.group(1)) / 100.0)
    return pressure, available
