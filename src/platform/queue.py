# -*- coding: utf-8 -*-
"""Bounded async job queue for 20–30 concurrent intranet colleagues."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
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


@dataclass
class JobQueue:
    max_workers: int = 8
    max_queue: int = 64
    _executor: ThreadPoolExecutor = field(init=False)
    _jobs: dict[str, JobRecord] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _inflight: int = 0

    def __post_init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=self.max_workers, thread_name_prefix="platform-job")

    def stats(self) -> dict:
        with self._lock:
            queued = sum(1 for job in self._jobs.values() if job.status == "queued")
            running = sum(1 for job in self._jobs.values() if job.status == "running")
            done = sum(1 for job in self._jobs.values() if job.status in {"done", "error"})
            return {
                "queued": queued,
                "running": running,
                "done": done,
                "inflight": self._inflight,
                "max_workers": self.max_workers,
                "max_queue": self.max_queue,
            }

    def submit(self, user_id: str, capability_id: str, fn: Callable[[], Any]) -> JobRecord:
        with self._lock:
            if self._inflight >= self.max_queue:
                raise RuntimeError("job queue is full")
            job = JobRecord(
                job_id=uuid.uuid4().hex,
                user_id=user_id,
                capability_id=capability_id,
                status="queued",
                created_at=time.time(),
            )
            self._jobs[job.job_id] = job
            self._inflight += 1

        def _run() -> None:
            with self._lock:
                job.status = "running"
            try:
                result = fn()
                with self._lock:
                    job.result = result
                    job.status = "done"
                    job.finished_at = time.time()
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    job.error = type(exc).__name__
                    job.status = "error"
                    job.finished_at = time.time()
            finally:
                with self._lock:
                    self._inflight = max(0, self._inflight - 1)

        self._executor.submit(_run)
        return job

    def get(self, job_id: str, user_id: str) -> JobRecord:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            if job.user_id != user_id:
                raise PermissionError("cross-user job access denied")
            return job

    def wait(self, job_id: str, user_id: str, timeout: float = 120.0) -> JobRecord:
        deadline = time.time() + timeout
        while time.time() < deadline:
            job = self.get(job_id, user_id)
            if job.status in {"done", "error"}:
                return job
            time.sleep(0.02)
        raise TimeoutError(job_id)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
