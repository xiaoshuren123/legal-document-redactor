# -*- coding: utf-8 -*-
"""Durable SQLite job queue with restart recovery and memory admission control."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
import uuid
from typing import Any, Callable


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


class DurableJobQueue:
    def __init__(
        self,
        db_path: str | Path,
        *,
        max_workers: int = 8,
        max_queue: int = 96,
        memory_ceiling_gb: float | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.max_workers = max_workers
        self.max_queue = max_queue
        self.memory_ceiling_gb = memory_ceiling_gb or float(os.environ.get("LEGAL_PLATFORM_MEMORY_CEILING_GB", "12"))
        self._lock = threading.Lock()
        self._handlers: dict[str, Callable[[dict], Any]] = {}
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="platform-job")
        self._init_db()
        self.recover()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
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

    def register_handler(self, capability_id: str, handler: Callable[[dict], Any]) -> None:
        self._handlers[capability_id] = handler

    def recover(self) -> int:
        with self._connect() as conn:
            rows = conn.execute("SELECT job_id FROM jobs WHERE status = 'running'").fetchall()
            conn.execute("UPDATE jobs SET status = 'queued' WHERE status = 'running'")
        for row in rows:
            self._schedule(row["job_id"])
        return len(rows)

    def _rss_gb(self) -> float:
        try:
            import resource

            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)
        except Exception:
            return 0.0

    def _admit(self) -> bool:
        if self._rss_gb() > self.memory_ceiling_gb:
            return False
        with self._connect() as conn:
            running = conn.execute("SELECT COUNT(*) AS n FROM jobs WHERE status = 'running'").fetchone()["n"]
        return running < self.max_workers

    def stats(self) -> dict:
        with self._connect() as conn:
            counts = {
                status: conn.execute("SELECT COUNT(*) AS n FROM jobs WHERE status = ?", (status,)).fetchone()["n"]
                for status in ("queued", "running", "completed", "failed", "canceled")
            }
        return {
            **counts,
            "done": counts["completed"],
            "error": counts["failed"],
            "max_workers": self.max_workers,
            "max_queue": self.max_queue,
            "memory_ceiling_gb": self.memory_ceiling_gb,
            "rss_gb": round(self._rss_gb(), 3),
        }

    def submit(self, user_id: str, capability_id: str, fn: Callable[[], Any] | None = None, payload: dict | None = None) -> JobRecord:
        with self._lock:
            with self._connect() as conn:
                queued = conn.execute(
                    "SELECT COUNT(*) AS n FROM jobs WHERE status IN ('queued', 'running')"
                ).fetchone()["n"]
                if queued >= self.max_queue:
                    raise RuntimeError("job queue is full")
                job_id = uuid.uuid4().hex
                now = time.time()
                conn.execute(
                    "INSERT INTO jobs(job_id, user_id, capability_id, status, created_at, payload) VALUES (?, ?, ?, 'queued', ?, ?)",
                    (job_id, user_id, capability_id, now, json.dumps(payload or {}, ensure_ascii=False)),
                )
        if fn is not None:
            self._handlers[f"inline:{job_id}"] = lambda _payload, _fn=fn: _fn()
            capability_id = f"inline:{job_id}"
            with self._connect() as conn:
                conn.execute("UPDATE jobs SET capability_id = ? WHERE job_id = ?", (capability_id, job_id))
        self._schedule(job_id)
        return self.get(job_id, user_id)

    def _schedule(self, job_id: str) -> None:
        self._executor.submit(self._run, job_id)

    def _run(self, job_id: str) -> None:
        if not self._admit():
            time.sleep(0.05)
            with self._connect() as conn:
                status = conn.execute("SELECT status FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if status and status["status"] == "queued":
                self._schedule(job_id)
            return
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None or row["status"] in {"canceled", "completed", "failed"}:
                return
            conn.execute("UPDATE jobs SET status = 'running' WHERE job_id = ?", (job_id,))
        handler = self._handlers.get(row["capability_id"])
        try:
            if handler is None:
                raise RuntimeError(f"no handler for {row['capability_id']}")
            result = handler(json.loads(row["payload"] or "{}"))
            with self._connect() as conn:
                current = conn.execute("SELECT status FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
                if current and current["status"] == "canceled":
                    return
                conn.execute(
                    "UPDATE jobs SET status = 'completed', result = ?, finished_at = ? WHERE job_id = ?",
                    (json.dumps(result, ensure_ascii=False, default=str), time.time(), job_id),
                )
        except Exception as exc:  # noqa: BLE001
            with self._connect() as conn:
                conn.execute(
                    "UPDATE jobs SET status = 'failed', error = ?, finished_at = ? WHERE job_id = ?",
                    (type(exc).__name__, time.time(), job_id),
                )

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
        # Compatibility with earlier in-memory statuses.
        if status == "completed":
            compat = "done"
        elif status == "failed":
            compat = "error"
        else:
            compat = status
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
        )

    def cancel(self, job_id: str, user_id: str) -> JobRecord:
        job = self.get(job_id, user_id)
        if job.status in {"done", "error", "canceled"}:
            return job
        with self._connect() as conn:
            conn.execute("UPDATE jobs SET status = 'canceled', finished_at = ? WHERE job_id = ?", (time.time(), job_id))
        return self.get(job_id, user_id)

    def wait(self, job_id: str, user_id: str, timeout: float = 120.0) -> JobRecord:
        deadline = time.time() + timeout
        while time.time() < deadline:
            job = self.get(job_id, user_id)
            if job.status in {"done", "error", "canceled"}:
                return job
            time.sleep(0.02)
        raise TimeoutError(job_id)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)


# Backward-compatible name used by earlier platform code.
JobQueue = DurableJobQueue
