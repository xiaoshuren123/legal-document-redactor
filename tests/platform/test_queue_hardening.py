# -*- coding: utf-8 -*-

import sqlite3
import time

from src.platform.audit.store import AuditStore
from src.platform.memory.governor import MemoryGovernor, load_memory_profile
from src.platform.memory.probe import MemorySnapshot
from src.platform.queue.errors import QueueFullError, UserQuotaError
from src.platform.queue.scheduler import FairScheduler, SchedulableJob
from src.platform.queue.store import DurableJobQueue


def _governor(ceiling=8.0) -> MemoryGovernor:
    profile = load_memory_profile("ci-linux")
    profile["admit_ceiling_gb"] = ceiling
    return MemoryGovernor.from_profile(
        profile,
        probe=lambda: MemorySnapshot(16, 8, 8, "normal", "test"),
    )


def test_recovery_waits_until_handlers_are_registered(tmp_path):
    db = tmp_path / "jobs.sqlite"
    conn = sqlite3.connect(db)
    conn.execute(
        """
        CREATE TABLE jobs (
            job_id TEXT PRIMARY KEY, user_id TEXT, capability_id TEXT, status TEXT,
            created_at REAL, finished_at REAL, error TEXT, payload TEXT, result TEXT
        )
        """
    )
    conn.execute(
        "INSERT INTO jobs(job_id, user_id, capability_id, status, created_at, payload) VALUES ('abc', 'user01', 'echo', 'running', ?, '{}')",
        (time.time(),),
    )
    conn.commit()
    conn.close()

    queue = DurableJobQueue(db, max_workers=1)
    with sqlite3.connect(db) as check:
        status = check.execute("SELECT status FROM jobs WHERE job_id = 'abc'").fetchone()[0]
    assert status == "running"
    queue.register_handler("echo", lambda payload: {"ok": True})
    queue.start()
    deadline = time.time() + 5
    restored = None
    while time.time() < deadline:
        restored = queue.get("abc", "user01")
        if restored.status == "done":
            break
        time.sleep(0.05)
    queue.shutdown()
    assert restored is not None
    assert restored.status == "done"
    assert restored.result["ok"] is True


def test_waiting_jobs_do_not_busy_loop(tmp_path):
    governor = _governor(ceiling=0.94)
    queue = DurableJobQueue(tmp_path / "jobs.sqlite", max_workers=1, governor=governor, dispatch_backoff_s=0.2)
    started = time.time()

    def _hold(_payload):
        time.sleep(0.8)
        return {"ok": True}

    queue.register_handler("asr", _hold)
    first = queue.submit("user01", "asr", payload={})
    second = queue.submit("user02", "asr", payload={})
    time.sleep(0.7)
    wakeups = queue.dispatch_wakeups
    queue.wait(first.job_id, "user01", timeout=5)
    queue.wait(second.job_id, "user02", timeout=5)
    elapsed = time.time() - started
    queue.shutdown()
    # A 50 ms busy loop would wake dozens of times per second. Backoff stays well below that.
    assert wakeups < max(20, elapsed * 12)


def test_priority_and_round_robin_fairness():
    scheduler = FairScheduler(per_user_concurrency=1)
    now = time.time()
    scheduler.enqueue(SchedulableJob("b1", "userA", "echo", "batch", now))
    scheduler.enqueue(SchedulableJob("i1", "userB", "echo", "interactive", now))
    scheduler.enqueue(SchedulableJob("i2", "userC", "echo", "interactive", now))
    first = scheduler.pick({}, now=now)
    second = scheduler.pick({}, now=now)
    third = scheduler.pick({}, now=now)
    assert first.priority == "interactive"
    assert second.priority == "interactive"
    assert {first.user_id, second.user_id} == {"userB", "userC"}
    assert third.job_id == "b1"


def test_per_user_quota_and_queue_full_are_explicit(tmp_path):
    queue = DurableJobQueue(tmp_path / "jobs.sqlite", max_workers=1, max_queue=2, per_user_quota=1)
    queue.register_handler("echo", lambda payload: time.sleep(0.4) or {"ok": True})
    queue.submit("user01", "echo", payload={})
    try:
        queue.submit("user01", "echo", payload={})
        raised = None
    except UserQuotaError as exc:
        raised = exc
    assert raised is not None
    assert raised.as_dict()["reason"] == "user_quota"
    queue.submit("user02", "echo", payload={})
    try:
        queue.submit("user03", "echo", payload={})
        full = None
    except QueueFullError as exc:
        full = exc
    queue.shutdown()
    assert full is not None
    assert "queue" in full.as_dict()["message"]


def test_lease_expiry_requeues_then_completes(tmp_path):
    db = tmp_path / "jobs.sqlite"
    queue = DurableJobQueue(db, max_workers=1, lease_seconds=0.4, max_attempts=3)
    queue.register_handler("echo", lambda payload: {"ok": True})
    queue.start()
    job = queue.submit("user01", "echo", payload={})
    queue.wait(job.job_id, "user01", timeout=5)
    # Simulate a crashed worker: a running row whose lease already expired.
    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            UPDATE jobs
            SET status = 'running', result = NULL, finished_at = NULL,
                lease_token = 'stale', lease_expires_at = ?, attempts = 1
            WHERE job_id = ?
            """,
            (time.time() - 1, job.job_id),
        )
    expired = queue.reap_expired_leases()
    done = queue.wait(job.job_id, "user01", timeout=5)
    queue.shutdown()
    assert expired == 1
    assert done.status == "done"
    assert done.result["ok"] is True


def test_cancel_and_audit_have_no_document_content(tmp_path):
    audit = AuditStore(tmp_path / "audit")
    queue = DurableJobQueue(tmp_path / "jobs.sqlite", max_workers=1, audit=audit)
    queue.register_handler("echo", lambda payload: time.sleep(1.0) or {"secret": payload.get("text")})
    job = queue.submit("counsel01", "echo", payload={"text": "张三 13800138000"}, model="fake")
    canceled = queue.cancel(job.job_id, "counsel01")
    queue.shutdown()
    blob = (tmp_path / "audit" / "audit.jsonl").read_text(encoding="utf-8")
    assert canceled.status == "canceled"
    assert "13800138000" not in blob
    assert "张三" not in blob
    assert "counsel01" in blob
    assert "job_submit" in blob
    assert "job_cancel" in blob


def test_retry_then_dead_letter(tmp_path):
    queue = DurableJobQueue(tmp_path / "jobs.sqlite", max_workers=1, max_attempts=2)

    def _boom(_payload):
        raise RuntimeError("boom")

    queue.register_handler("echo", _boom)
    job = queue.submit("user01", "echo", payload={})
    done = queue.wait(job.job_id, "user01", timeout=5)
    queue.shutdown()
    assert done.status == "error"
    assert done.attempts >= 2


def test_queued_status_exposes_position(tmp_path):
    governor = _governor(ceiling=0.94)
    queue = DurableJobQueue(tmp_path / "jobs.sqlite", max_workers=1, governor=governor)
    queue.register_handler("asr", lambda payload: time.sleep(0.5) or {"ok": True})
    first = queue.submit("user01", "asr", payload={})
    second = queue.submit("user02", "asr", payload={})
    status = queue.get(second.job_id, "user02")
    queue.wait(first.job_id, "user01", timeout=5)
    queue.wait(second.job_id, "user02", timeout=5)
    queue.shutdown()
    if status.status == "queued":
        assert status.position is not None
        assert status.message.startswith("queued, position")
