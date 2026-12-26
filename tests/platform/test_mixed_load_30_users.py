# -*- coding: utf-8 -*-

from collections import defaultdict
import json
import statistics
import time
from urllib import request

from src.platform.memory.governor import MemoryGovernor, load_memory_profile
from src.platform.memory.probe import MemorySnapshot
from src.platform.queue.store import DurableJobQueue
from tests.platform.fake_model_server import FakeModelServer


CAPS = ("redaction", "translation", "asr")


def test_thirty_user_mixed_load_drops_nothing_and_stays_in_budget(tmp_path):
    servers = {
        "zh": FakeModelServer(memory_mb=24, latency_s=0.03).start(),
        "en": FakeModelServer(memory_mb=24, latency_s=0.03).start(),
        "asr": FakeModelServer(memory_mb=16, latency_s=0.04).start(),
    }
    profile = load_memory_profile("ci-linux")
    profile["admit_ceiling_gb"] = 1.15
    governor = MemoryGovernor.from_profile(
        profile,
        probe=lambda: MemorySnapshot(16, 10, 6, "normal", "test"),
    )
    peak = {"reserved": 0.0}

    def _call(port: int) -> dict:
        req = request.Request(f"http://127.0.0.1:{port}/infer", data=b"{}", method="POST")
        with request.urlopen(req, timeout=5) as response:
            return json.loads(response.read().decode("utf-8"))

    def _handler(capability_id: str):
        def run(payload):
            peak["reserved"] = max(peak["reserved"], governor.reserved_gb())
            if capability_id in {"redaction", "skill", "rag"}:
                _call(servers["zh"].port)
            elif capability_id == "translation":
                _call(servers["en"].port)
            elif capability_id == "asr":
                _call(servers["asr"].port)
            else:
                time.sleep(0.02)
            peak["reserved"] = max(peak["reserved"], governor.reserved_gb())
            return {"capability": capability_id, "user": payload.get("user")}

        return run

    queue = DurableJobQueue(
        tmp_path / "jobs.sqlite",
        max_workers=6,
        max_queue=240,
        governor=governor,
        per_user_concurrency=2,
        per_user_quota=16,
    )
    for capability_id in CAPS:
        queue.register_handler(capability_id, _handler(capability_id))

    jobs = []
    submitted = 0
    queue.start()
    queue.hold_dispatch()
    started = time.time()
    for index in range(1, 31):
        user = f"counsel{index:02d}"
        for offset, capability_id in enumerate(CAPS):
            priority = "interactive" if offset == 0 else "batch"
            job = queue.submit(user, capability_id, payload={"user": user}, priority=priority)
            jobs.append((user, job.job_id, capability_id))
            submitted += 1
    queue.release_dispatch()

    latencies: dict[str, list[float]] = defaultdict(list)
    finished = 0
    dropped = 0
    for user, job_id, _capability in jobs:
        try:
            done = queue.wait(job_id, user, timeout=30)
        except TimeoutError:
            dropped += 1
            continue
        if done.status != "done":
            dropped += 1
            continue
        finished += 1
        latencies[user].append((done.finished_at or time.time()) - done.created_at)
        peak["reserved"] = max(peak["reserved"], governor.reserved_gb())

    elapsed = time.time() - started
    queue.shutdown(drain=True)
    for server in servers.values():
        server.stop()

    per_user_mean = [statistics.mean(values) for values in latencies.values() if values]
    fairness_ratio = (max(per_user_mean) / min(per_user_mean)) if per_user_mean and min(per_user_mean) > 0 else 999
    jain = 0.0
    if per_user_mean:
        jain = (sum(per_user_mean) ** 2) / (len(per_user_mean) * sum(value ** 2 for value in per_user_mean))
    report = {
        "users": 30,
        "submitted": submitted,
        "finished": finished,
        "dropped": dropped,
        "elapsed_s": round(elapsed, 3),
        "peak_reserved_gb": round(peak["reserved"], 3),
        "admit_ceiling_gb": governor.admit_ceiling_gb,
        "fairness_ratio_max_over_min": round(fairness_ratio, 3),
        "jain_index": round(jain, 3),
        "per_user_mean_latency_s": round(statistics.mean(per_user_mean), 3) if per_user_mean else None,
        "admission_rejections": governor.admission_rejections,
        "zh_calls": servers["zh"].calls,
        "en_calls": servers["en"].calls,
        "asr_calls": servers["asr"].calls,
    }
    report_path = tmp_path / "load_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    assert submitted == 90
    assert dropped == 0
    assert finished == 90
    assert peak["reserved"] <= governor.admit_ceiling_gb + 1e-6
    assert fairness_ratio < 4.0
    assert jain >= 0.85
    assert len(latencies) == 30
