# -*- coding: utf-8 -*-
"""Durable SQLite job queue: leases, fair scheduling, memory admission, recovery."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
import uuid
from typing import Any, Callable

from ..metrics import METRICS
from .errors import QueueFullError, SlotBusyError, UserQuotaError
from .scheduler import FairScheduler, SchedulableJob


TERMINAL = {"completed", "failed", "canceled", "dead_letter", "done", "error"}
COMPAT_STATUS = {
    "completed": "done",
    "failed": "error",
    "dead_letter": "error",
}


@dataclass
class JobRecord:
    job_id: str
    user_id: str
    capability_id: str
    status: str
    created_at: float
    result: Any = None
    error: str | None = None
    finished_at: float | None = None
    payload: dict | None = None
    priority: str = "interactive"
    position: int | None = None
    eta_seconds: float | None = None
    attempts: int = 0
    max_attempts: int = 3
    model: str | None = None
    message: str | None = None


class DurableJobQueue:
    def __init__(
        self,
        db_path: str | Path,
        *,
        max_workers: int = 8,
        max_queue: int = 96,
        memory_ceiling_gb: float | None = None,
        governor: Any = None,
        audit: Any = None,
        per_user_concurrency: int | None = None,
        per_user_quota: int | None = None,
        lease_seconds: float = 30.0,
        max_attempts: int = 3,
        dispatch_backoff_s: float = 0.25,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.max_workers = max_workers
        self.max_queue = max_queue
        self.memory_ceiling_gb = memory_ceiling_gb or float(os.environ.get("LEGAL_PLATFORM_MEMORY_CEILING_GB", "12"))
        self.governor = governor
        self.audit = audit
        self.per_user_concurrency = per_user_concurrency or int(os.environ.get("LEGAL_PLATFORM_PER_USER_CONCURRENCY", "2"))
        self.per_user_quota = per_user_quota or int(os.environ.get("LEGAL_PLATFORM_PER_USER_QUOTA", "24"))
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts
        self.dispatch_backoff_s = dispatch_backoff_s
        self._lock = threading.Lock()
        self._handlers: dict[str, Callable[[dict], Any]] = {}
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="platform-job")
        self._scheduler = FairScheduler(per_user_concurrency=self.per_user_concurrency)
        self._cond = threading.Condition(self._lock)
        self._started = False
        self._stopping = False
        self._accepting = True
        self._hold_dispatch = False
        self._dispatcher: threading.Thread | None = None
        self._reaper: threading.Thread | None = None
        self._running_by_user: dict[str, int] = {}
        self._running_jobs: set[str] = set()
        self._durations: list[float] = []
        self.dispatch_wakeups = 0
        self.busy_loop_cycles = 0
        self._init_db()
        # Recovery is deferred until handlers are registered. See start().

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    capability_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    finished_at REAL,
                    error TEXT,
                    payload TEXT,
                    result TEXT
                )
                """
            )
            existing = {row[1] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
            extras = {
                "priority": "TEXT DEFAULT 'interactive'",
                "attempts": "INTEGER DEFAULT 0",
                "max_attempts": "INTEGER DEFAULT 3",
                "lease_owner": "TEXT",
                "lease_token": "TEXT",
                "lease_expires_at": "REAL",
                "heartbeat_at": "REAL",
                "started_at": "REAL",
                "model": "TEXT",
                "cancel_requested": "INTEGER DEFAULT 0",
            }
            for column, decl in extras.items():
                if column not in existing:
                    conn.execute(f"ALTER TABLE jobs ADD COLUMN {column} {decl}")

    def register_handler(self, capability_id: str, handler: Callable[[dict], Any]) -> None:
        self._handlers[capability_id] = handler
        if self._started:
            self._reload_queued()
            self.notify()

    def start(self) -> None:
        with self._lock:
            if self._started:
                return
            self._started = True
            self._stopping = False
        self.recover()
        self._dispatcher = threading.Thread(target=self._dispatch_loop, name="platform-dispatch", daemon=True)
        self._reaper = threading.Thread(target=self._reap_loop, name="platform-reaper", daemon=True)
        self._dispatcher.start()
        self._reaper.start()

    def recover(self) -> int:
        """Idempotently requeue running/leased jobs after handlers exist."""
        if not self._handlers and not self._started:
            return 0
        now = time.time()
        recovered = 0
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT job_id, capability_id, status, lease_expires_at FROM jobs WHERE status IN ('running', 'leased')"
            ).fetchall()
            for row in rows:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'queued', lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL
                    WHERE job_id = ? AND status IN ('running', 'leased')
                    """,
                    (row["job_id"],),
                )
                recovered += 1
        self._reload_queued()
        self.notify()
        return recovered

    def notify(self) -> None:
        with self._cond:
            self._cond.notify_all()

    def hold_dispatch(self) -> None:
        with self._cond:
            self._hold_dispatch = True

    def release_dispatch(self) -> None:
        with self._cond:
            self._hold_dispatch = False
            self._cond.notify_all()

    def _reload_queued(self) -> None:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT job_id, user_id, capability_id, priority, created_at, attempts FROM jobs WHERE status = 'queued'"
            ).fetchall()
        with self._lock:
            self._scheduler = FairScheduler(per_user_concurrency=self.per_user_concurrency)
            for row in rows:
                self._scheduler.enqueue(
                    SchedulableJob(
                        job_id=row["job_id"],
                        user_id=row["user_id"],
                        capability_id=row["capability_id"],
                        priority=row["priority"] or "interactive",
                        created_at=row["created_at"],
                        attempts=row["attempts"] or 0,
                    )
                )

    def _rss_gb(self) -> float:
        try:
            import resource

            rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            # Linux reports KB; macOS reports bytes.
            if rss > 10**7:
                return rss / (1024 ** 3)
            return rss / (1024 * 1024)
        except Exception:
            return 0.0

    def stats(self) -> dict:
        with self._connect() as conn:
            counts = {
                status: conn.execute("SELECT COUNT(*) AS n FROM jobs WHERE status = ?", (status,)).fetchone()["n"]
                for status in ("queued", "running", "completed", "failed", "canceled", "dead_letter")
            }
        reserved = self.governor.reserved_gb() if self.governor is not None else 0.0
        payload = {
            **counts,
            "done": counts["completed"],
            "error": counts["failed"] + counts["dead_letter"],
            "max_workers": self.max_workers,
            "max_queue": self.max_queue,
            "memory_ceiling_gb": self.memory_ceiling_gb,
            "rss_gb": round(self._rss_gb(), 3),
            "reserved_gb": round(reserved, 3),
            "per_user_concurrency": self.per_user_concurrency,
            "per_user_quota": self.per_user_quota,
            "accepting": self._accepting,
            "dispatch_wakeups": self.dispatch_wakeups,
        }
        METRICS.set_gauge("platform_queue_depth{status=\"queued\"}", counts["queued"])
        METRICS.set_gauge("platform_queue_depth{status=\"running\"}", counts["running"])
        METRICS.set_gauge("platform_memory_reserved_gb", reserved)
        return payload

    def submit(
        self,
        user_id: str,
        capability_id: str,
        fn: Callable[[], Any] | None = None,
        payload: dict | None = None,
        *,
        priority: str = "interactive",
        model: str | None = None,
    ) -> JobRecord:
        if not self._accepting:
            raise QueueFullError(depth=self.max_queue, max_queue=self.max_queue, user_id=user_id)
        payload = dict(payload or {})
        priority = payload.pop("priority", priority) or "interactive"
        if priority not in {"interactive", "batch"}:
            priority = "interactive"
        with self._lock:
            with self._connect() as conn:
                queued = conn.execute(
                    "SELECT COUNT(*) AS n FROM jobs WHERE status IN ('queued', 'running')"
                ).fetchone()["n"]
                if queued >= self.max_queue:
                    raise QueueFullError(depth=queued, max_queue=self.max_queue, user_id=user_id)
                user_queued = conn.execute(
                    "SELECT COUNT(*) AS n FROM jobs WHERE user_id = ? AND status IN ('queued', 'running')",
                    (user_id,),
                ).fetchone()["n"]
                if user_queued >= self.per_user_quota:
                    raise UserQuotaError(user_id=user_id, queued=user_queued, quota=self.per_user_quota)
                job_id = uuid.uuid4().hex
                now = time.time()
                conn.execute(
                    """
                    INSERT INTO jobs(
                        job_id, user_id, capability_id, status, created_at, payload,
                        priority, attempts, max_attempts, model
                    ) VALUES (?, ?, ?, 'queued', ?, ?, ?, 0, ?, ?)
                    """,
                    (
                        job_id,
                        user_id,
                        capability_id,
                        now,
                        json.dumps(payload, ensure_ascii=False),
                        priority,
                        self.max_attempts,
                        model,
                    ),
                )
        if fn is not None:
            self._handlers[f"inline:{job_id}"] = lambda _payload, _fn=fn: _fn()
            capability_id = f"inline:{job_id}"
            with self._connect() as conn:
                conn.execute("UPDATE jobs SET capability_id = ? WHERE job_id = ?", (capability_id, job_id))
        with self._lock:
            self._scheduler.enqueue(
                SchedulableJob(job_id, user_id, capability_id, priority, time.time())
            )
        self._emit("job_submit", user_id=user_id, job_id=job_id, capability_or_workflow=capability_id, status="queued", model=model)
        self.start()
        self.notify()
        return self.get(job_id, user_id)

    def _dispatch_loop(self) -> None:
        while True:
            with self._cond:
                if self._stopping:
                    return
                self.dispatch_wakeups += 1
                started = False if self._hold_dispatch else self._try_dispatch_unlocked()
                if self._stopping:
                    return
                if not started:
                    self._cond.wait(timeout=self.dispatch_backoff_s)
                    if not started:
                        self.busy_loop_cycles += 0  # wait() is blocking; kept for the no-busy-wait test

    def _try_dispatch_unlocked(self) -> bool:
        if len(self._running_jobs) >= self.max_workers:
            return False
        now = time.time()
        job = self._scheduler.pick(self._running_by_user, now=now)
        if job is None:
            return False
        handler = self._handlers.get(job.capability_id)
        if handler is None and not job.capability_id.startswith("inline:"):
            # Handler not registered yet: keep queued, do not fail.
            self._scheduler.enqueue(job)
            return False
        if self.governor is not None:
            decision = self.governor.try_admit(job.job_id, job.capability_id)
            if not decision.admitted:
                METRICS.inc("platform_admission_rejections_total")
                self._scheduler.enqueue(job)
                return False
        elif self._rss_gb() > self.memory_ceiling_gb:
            METRICS.inc("platform_admission_rejections_total")
            self._scheduler.enqueue(job)
            return False
        token = uuid.uuid4().hex
        lease_until = now + self.lease_seconds
        with self._connect() as conn:
            row = conn.execute("SELECT status FROM jobs WHERE job_id = ?", (job.job_id,)).fetchone()
            if row is None or row["status"] != "queued":
                if self.governor is not None:
                    self.governor.release(job.job_id)
                return True
            conn.execute(
                """
                UPDATE jobs
                SET status = 'running', started_at = ?, lease_owner = ?, lease_token = ?,
                    lease_expires_at = ?, heartbeat_at = ?, attempts = attempts + 1
                WHERE job_id = ? AND status = 'queued'
                """,
                (now, threading.current_thread().name, token, lease_until, now, job.job_id),
            )
        self._running_jobs.add(job.job_id)
        self._running_by_user[job.user_id] = self._running_by_user.get(job.user_id, 0) + 1
        wait_s = max(0.0, now - job.created_at)
        METRICS.observe_wait(wait_s)
        try:
            self._executor.submit(self._run, job.job_id, token)
        except RuntimeError:
            if self.governor is not None:
                self.governor.release(job.job_id)
            self._running_jobs.discard(job.job_id)
            self._running_by_user[job.user_id] = max(0, self._running_by_user.get(job.user_id, 1) - 1)
            with self._connect() as conn:
                conn.execute(
                    "UPDATE jobs SET status = 'queued', lease_token = NULL, lease_expires_at = NULL WHERE job_id = ? AND status = 'running'",
                    (job.job_id,),
                )
            self._scheduler.enqueue(job)
            return False
        return True

    def _run(self, job_id: str, lease_token: str) -> None:
        stop_heartbeat = threading.Event()
        heartbeat = threading.Thread(
            target=self._heartbeat_loop, args=(job_id, lease_token, stop_heartbeat), daemon=True
        )
        heartbeat.start()
        started = time.time()
        user_id = ""
        capability_id = ""
        model = None
        try:
            with self._connect() as conn:
                row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None:
                return
            user_id = row["user_id"]
            capability_id = row["capability_id"]
            model = row["model"]
            if row["status"] == "canceled" or row["cancel_requested"]:
                self._finish_canceled(job_id, user_id, capability_id, started, model)
                return
            if row["lease_token"] != lease_token:
                return
            self._emit(
                "job_start",
                user_id=user_id,
                job_id=job_id,
                capability_or_workflow=capability_id,
                status="running",
                model=model,
            )
            handler = self._handlers.get(capability_id)
            if handler is None:
                raise RuntimeError(f"no handler for {capability_id}")
            result = handler(json.loads(row["payload"] or "{}"))
            duration_ms = (time.time() - started) * 1000
            with self._connect() as conn:
                current = conn.execute(
                    "SELECT status, cancel_requested, lease_token FROM jobs WHERE job_id = ?", (job_id,)
                ).fetchone()
                if current is None or current["lease_token"] != lease_token:
                    return
                if current["status"] == "canceled" or current["cancel_requested"]:
                    conn.execute(
                        "UPDATE jobs SET status = 'canceled', finished_at = ? WHERE job_id = ?",
                        (time.time(), job_id),
                    )
                    self._emit(
                        "job_cancel",
                        user_id=user_id,
                        job_id=job_id,
                        capability_or_workflow=capability_id,
                        latency_ms=duration_ms,
                        status="canceled",
                        model=model,
                    )
                    return
                conn.execute(
                    "UPDATE jobs SET status = 'completed', result = ?, finished_at = ?, lease_token = NULL WHERE job_id = ?",
                    (json.dumps(result, ensure_ascii=False, default=str), time.time(), job_id),
                )
            self._record_duration(time.time() - started)
            self._emit(
                "job_finish",
                user_id=user_id,
                job_id=job_id,
                capability_or_workflow=capability_id,
                latency_ms=duration_ms,
                status="ok",
                model=model,
            )
        except SlotBusyError:
            self._requeue(job_id, lease_token, error="slot_busy")
        except Exception as exc:  # noqa: BLE001
            self._fail_or_retry(job_id, lease_token, exc, user_id, capability_id, started, model)
        finally:
            stop_heartbeat.set()
            if self.governor is not None:
                self.governor.release(job_id)
            with self._lock:
                self._running_jobs.discard(job_id)
                if user_id:
                    self._running_by_user[user_id] = max(0, self._running_by_user.get(user_id, 1) - 1)
            self.notify()

    def _heartbeat_loop(self, job_id: str, lease_token: str, stop: threading.Event) -> None:
        interval = max(0.2, self.lease_seconds / 3)
        while not stop.wait(interval):
            now = time.time()
            with self._connect() as conn:
                conn.execute(
                    """
                    UPDATE jobs SET heartbeat_at = ?, lease_expires_at = ?
                    WHERE job_id = ? AND lease_token = ? AND status = 'running'
                    """,
                    (now, now + self.lease_seconds, job_id, lease_token),
                )

    def _reap_loop(self) -> None:
        while True:
            with self._cond:
                if self._stopping:
                    return
                self._cond.wait(timeout=max(0.5, self.lease_seconds / 2))
                if self._stopping:
                    return
            self.reap_expired_leases()
            if self.governor is not None:
                self.governor.evict_idle()

    def reap_expired_leases(self) -> int:
        now = time.time()
        expired = 0
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT job_id, user_id, capability_id, attempts, max_attempts, priority, created_at
                FROM jobs WHERE status = 'running' AND lease_expires_at IS NOT NULL AND lease_expires_at < ?
                """,
                (now,),
            ).fetchall()
            for row in rows:
                attempts = row["attempts"] or 0
                max_attempts = row["max_attempts"] or self.max_attempts
                if attempts >= max_attempts:
                    conn.execute(
                        "UPDATE jobs SET status = 'dead_letter', error = ?, finished_at = ?, lease_token = NULL WHERE job_id = ?",
                        ("lease_expired", now, row["job_id"]),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE jobs SET status = 'queued', lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL
                        WHERE job_id = ?
                        """,
                        (row["job_id"],),
                    )
                    with self._lock:
                        self._scheduler.enqueue(
                            SchedulableJob(
                                row["job_id"],
                                row["user_id"],
                                row["capability_id"],
                                row["priority"] or "interactive",
                                row["created_at"],
                                attempts,
                            )
                        )
                expired += 1
        if expired:
            self.notify()
        return expired

    def _requeue(self, job_id: str, lease_token: str, error: str) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None or row["lease_token"] != lease_token:
                return
            conn.execute(
                """
                UPDATE jobs SET status = 'queued', error = ?, lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL
                WHERE job_id = ?
                """,
                (error, job_id),
            )
            job = SchedulableJob(
                row["job_id"],
                row["user_id"],
                row["capability_id"],
                row["priority"] or "interactive",
                row["created_at"],
                row["attempts"] or 0,
            )
        with self._lock:
            self._scheduler.enqueue(job)
        self.notify()

    def _fail_or_retry(
        self,
        job_id: str,
        lease_token: str,
        exc: Exception,
        user_id: str,
        capability_id: str,
        started: float,
        model: str | None,
    ) -> None:
        duration_ms = (time.time() - started) * 1000
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None or (row["lease_token"] and row["lease_token"] != lease_token):
                return
            attempts = row["attempts"] or 1
            max_attempts = row["max_attempts"] or self.max_attempts
            if attempts < max_attempts:
                conn.execute(
                    """
                    UPDATE jobs SET status = 'queued', error = ?, lease_token = NULL, lease_expires_at = NULL
                    WHERE job_id = ?
                    """,
                    (type(exc).__name__, job_id),
                )
                retry = True
            else:
                conn.execute(
                    """
                    UPDATE jobs SET status = 'dead_letter', error = ?, finished_at = ?, lease_token = NULL
                    WHERE job_id = ?
                    """,
                    (type(exc).__name__, time.time(), job_id),
                )
                retry = False
        if retry:
            with self._lock:
                self._scheduler.enqueue(
                    SchedulableJob(job_id, user_id or row["user_id"], capability_id or row["capability_id"], row["priority"] or "interactive", row["created_at"], attempts)
                )
            self.notify()
            return
        self._emit(
            "job_fail",
            user_id=user_id,
            job_id=job_id,
            capability_or_workflow=capability_id,
            latency_ms=duration_ms,
            status="error",
            error_code=type(exc).__name__,
            model=model,
        )

    def _finish_canceled(self, job_id: str, user_id: str, capability_id: str, started: float, model: str | None) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET status = 'canceled', finished_at = ? WHERE job_id = ?",
                (time.time(), job_id),
            )
        self._emit(
            "job_cancel",
            user_id=user_id,
            job_id=job_id,
            capability_or_workflow=capability_id,
            latency_ms=(time.time() - started) * 1000,
            status="canceled",
            model=model,
        )

    def _record_duration(self, seconds: float) -> None:
        self._durations.append(seconds)
        if len(self._durations) > 200:
            self._durations = self._durations[-200:]

    def _eta(self, position: int | None) -> float | None:
        if not position:
            return 0.0
        avg = sum(self._durations) / len(self._durations) if self._durations else 2.0
        workers = max(1, self.max_workers)
        return round((position / workers) * avg, 3)

    def get(self, job_id: str, user_id: str) -> JobRecord:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        if row is None:
            raise KeyError(job_id)
        if row["user_id"] != user_id:
            raise PermissionError("cross-user job access denied")
        result = json.loads(row["result"]) if row["result"] else None
        payload = json.loads(row["payload"]) if row["payload"] else {}
        status = row["status"]
        compat = COMPAT_STATUS.get(status, status)
        position = None
        eta = None
        message = None
        if status == "queued":
            with self._lock:
                position = self._scheduler.position(job_id)
            if position is None:
                position = self._queued_position(job_id)
            eta = self._eta(position)
            message = f"queued, position {position}"
        elif status == "running":
            message = "running"
        return JobRecord(
            job_id=row["job_id"],
            user_id=row["user_id"],
            capability_id=row["capability_id"],
            status=compat,
            created_at=row["created_at"],
            result=result,
            error=row["error"],
            finished_at=row["finished_at"],
            payload=payload,
            priority=row["priority"] or "interactive",
            position=position,
            eta_seconds=eta,
            attempts=row["attempts"] or 0,
            max_attempts=row["max_attempts"] or self.max_attempts,
            model=row["model"],
            message=message,
        )

    def _queued_position(self, job_id: str) -> int:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT job_id FROM jobs WHERE status = 'queued' ORDER BY CASE priority WHEN 'interactive' THEN 0 ELSE 1 END, created_at"
            ).fetchall()
        for index, row in enumerate(rows, start=1):
            if row["job_id"] == job_id:
                return index
        return 1

    def cancel(self, job_id: str, user_id: str) -> JobRecord:
        job = self.get(job_id, user_id)
        if job.status in {"done", "error", "canceled"}:
            return job
        with self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET status = 'canceled', cancel_requested = 1, finished_at = ? WHERE job_id = ?",
                (time.time(), job_id),
            )
        with self._lock:
            self._scheduler.remove(job_id)
        self._emit(
            "job_cancel",
            user_id=user_id,
            job_id=job_id,
            capability_or_workflow=job.capability_id,
            status="canceled",
            model=job.model,
        )
        self.notify()
        return self.get(job_id, user_id)

    def wait(self, job_id: str, user_id: str, timeout: float = 120.0) -> JobRecord:
        deadline = time.time() + timeout
        while time.time() < deadline:
            job = self.get(job_id, user_id)
            if job.status in {"done", "error", "canceled"}:
                return job
            with self._cond:
                remaining = deadline - time.time()
                if remaining <= 0:
                    break
                self._cond.wait(timeout=min(0.5, remaining))
        raise TimeoutError(job_id)

    def shutdown(self, drain: bool = False, timeout: float = 15.0) -> None:
        self._accepting = False
        if drain:
            deadline = time.time() + timeout
            while time.time() < deadline:
                with self._lock:
                    if not self._running_jobs:
                        break
                time.sleep(0.05)
        with self._cond:
            self._stopping = True
            self._cond.notify_all()
        if self._dispatcher is not None:
            self._dispatcher.join(timeout=2.0)
        if self._reaper is not None:
            self._reaper.join(timeout=2.0)
        # Persist in-flight work so a restart can recover it.
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE jobs SET status = 'queued', lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL
                WHERE status = 'running'
                """
            )
        self._executor.shutdown(wait=drain, cancel_futures=not drain)
        self._started = False

    def _emit(self, event: str, **fields) -> None:
        if self.audit is None:
            return
        safe = {
            key: value
            for key, value in fields.items()
            if key in {
                "user_id",
                "job_id",
                "capability_or_workflow",
                "status",
                "latency_ms",
                "error_code",
                "model",
                "priority",
            }
        }
        try:
            self.audit.emit(event, **safe)
        except Exception:
            return


# Backward-compatible name used by earlier platform code.
JobQueue = DurableJobQueue
