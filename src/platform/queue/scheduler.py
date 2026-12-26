# -*- coding: utf-8 -*-
"""Priority classes plus per-user round-robin fair scheduling."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass


PRIORITY_RANK = {"interactive": 0, "batch": 1}


@dataclass
class SchedulableJob:
    job_id: str
    user_id: str
    capability_id: str
    priority: str
    created_at: float
    attempts: int = 0


class FairScheduler:
    """Interactive jobs run before batch; within a class, users rotate."""

    def __init__(self, *, per_user_concurrency: int = 2, batch_aging_s: float = 30.0) -> None:
        self.per_user_concurrency = per_user_concurrency
        self.batch_aging_s = batch_aging_s
        self._interactive_rr: deque[str] = deque()
        self._batch_rr: deque[str] = deque()
        self._queues: dict[str, dict[str, deque[SchedulableJob]]] = {
            "interactive": defaultdict(deque),
            "batch": defaultdict(deque),
        }

    def enqueue(self, job: SchedulableJob) -> None:
        priority = job.priority if job.priority in PRIORITY_RANK else "interactive"
        bucket = self._queues[priority]
        bucket[job.user_id].append(job)
        ring = self._interactive_rr if priority == "interactive" else self._batch_rr
        if job.user_id not in ring:
            ring.append(job.user_id)

    def remove(self, job_id: str) -> None:
        for priority, bucket in self._queues.items():
            for user_id, jobs in list(bucket.items()):
                kept = deque(item for item in jobs if item.job_id != job_id)
                if kept:
                    bucket[user_id] = kept
                else:
                    bucket.pop(user_id, None)
                    ring = self._interactive_rr if priority == "interactive" else self._batch_rr
                    try:
                        ring.remove(user_id)
                    except ValueError:
                        pass

    def pick(self, running_by_user: dict[str, int], *, now: float) -> SchedulableJob | None:
        aged_batch = self._pick_from("batch", running_by_user, now=now, aged_only=True)
        if aged_batch is not None:
            return aged_batch
        interactive = self._pick_from("interactive", running_by_user, now=now, aged_only=False)
        if interactive is not None:
            return interactive
        return self._pick_from("batch", running_by_user, now=now, aged_only=False)

    def queued_jobs(self) -> list[SchedulableJob]:
        items: list[SchedulableJob] = []
        for bucket in self._queues.values():
            for jobs in bucket.values():
                items.extend(jobs)
        items.sort(key=lambda item: (PRIORITY_RANK.get(item.priority, 9), item.created_at, item.job_id))
        return items

    def position(self, job_id: str) -> int | None:
        for index, job in enumerate(self.queued_jobs(), start=1):
            if job.job_id == job_id:
                return index
        return None

    def _pick_from(
        self,
        priority: str,
        running_by_user: dict[str, int],
        *,
        now: float,
        aged_only: bool,
    ) -> SchedulableJob | None:
        ring = self._interactive_rr if priority == "interactive" else self._batch_rr
        bucket = self._queues[priority]
        if not ring:
            return None
        for _ in range(len(ring)):
            user_id = ring[0]
            ring.rotate(-1)
            if running_by_user.get(user_id, 0) >= self.per_user_concurrency:
                continue
            jobs = bucket.get(user_id)
            if not jobs:
                continue
            if aged_only and (now - jobs[0].created_at) < self.batch_aging_s:
                continue
            job = jobs.popleft()
            if not jobs:
                bucket.pop(user_id, None)
                try:
                    ring.remove(user_id)
                except ValueError:
                    pass
            return job
        return None
