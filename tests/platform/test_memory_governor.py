# -*- coding: utf-8 -*-

import time

from src.platform.memory.governor import MemoryGovernor, load_memory_profile
from src.platform.memory.probe import MemorySnapshot, _parse_meminfo, read_memory_snapshot


def _snap(available=8.0, pressure="normal") -> MemorySnapshot:
    return MemorySnapshot(16.0, available, 16.0 - available, pressure, "test")


def test_linux_meminfo_parser_reads_available():
    text = "MemTotal:       16384000 kB\nMemAvailable:    8192000 kB\nMemFree: 1000 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n"
    parsed = _parse_meminfo(text)
    assert parsed["MemTotal"] > 15
    assert parsed["MemAvailable"] > 7


def test_probe_returns_positive_totals():
    snap = read_memory_snapshot()
    assert snap.total_gb > 0
    assert snap.available_gb >= 0
    assert snap.source


def test_governor_admits_when_reservation_fits_and_rejects_when_full():
    profile = load_memory_profile("ci-linux")
    governor = MemoryGovernor.from_profile(profile, probe=lambda: _snap())
    first = governor.try_admit("job-a", "asr")
    assert first.admitted
    # Fill the ceiling with synthetic job reservations.
    governor._job_reservations["hold"] = governor.admit_ceiling_gb
    denied = governor.try_admit("job-b", "redaction")
    assert denied.admitted is False
    assert denied.reason == "reservation_exceeds_budget"
    assert governor.admission_rejections >= 1
    governor.release("job-a")


def test_governor_evicts_idle_ondemand_before_refusing():
    profile = load_memory_profile("ci-linux")
    governor = MemoryGovernor.from_profile(profile, probe=lambda: _snap())
    governor.models["asr:default"].loaded = True
    governor.models["asr:default"].refcount = 0
    governor.models["asr:default"].last_used_at = time.time() - 10
    governor.models["asr:default"].idle_ttl_s = 1
    # Force reserved over the ceiling so eviction is required.
    governor.admit_ceiling_gb = governor.reserved_gb() + 0.01
    decision = governor.try_admit("job-c", "echo")
    assert "asr:default" in decision.evicted or governor.models["asr:default"].loaded is False
    if decision.admitted:
        governor.release("job-c")


def test_critical_system_pressure_keeps_job_unadmitted():
    profile = load_memory_profile("ci-linux")
    governor = MemoryGovernor.from_profile(profile, probe=lambda: _snap(available=0.2, pressure="critical"))
    decision = governor.try_admit("job-d", "echo")
    assert decision.admitted is False
    assert decision.reason == "system_pressure_critical"


def test_dual_profiles_encode_mac_capacity_math():
    q8 = load_memory_profile("dual-q8")
    bf16 = load_memory_profile("dual-bf16")
    assert q8["weights_gb"] == 22.2
    assert bf16["weights_gb"] == 43.2
    assert q8["all_capability_peak_gb"] == 71.5
    assert bf16["all_capability_peak_gb"] == 92.5
    assert q8["gpu_wired_limit_gb"] == 96
    assert q8["admit_ceiling_gb"] < q8["gpu_wired_limit_gb"]
