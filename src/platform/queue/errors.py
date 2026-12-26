# -*- coding: utf-8 -*-
"""Queue backpressure and quota errors. Callers never see a silent drop."""

from __future__ import annotations


class QueueFullError(RuntimeError):
    def __init__(self, *, depth: int, max_queue: int, user_id: str | None = None) -> None:
        self.depth = depth
        self.max_queue = max_queue
        self.user_id = user_id
        super().__init__(f"job queue is full ({depth}/{max_queue})")

    def as_dict(self) -> dict:
        return {
            "status": "rejected",
            "queued": False,
            "reason": "queue_full",
            "queue_depth": self.depth,
            "max_queue": self.max_queue,
            "message": f"queued 0, queue full at {self.depth}/{self.max_queue}; retry later",
        }


class UserQuotaError(RuntimeError):
    def __init__(self, *, user_id: str, queued: int, quota: int) -> None:
        self.user_id = user_id
        self.queued = queued
        self.quota = quota
        super().__init__(f"per-user queue quota exceeded ({queued}/{quota})")

    def as_dict(self) -> dict:
        return {
            "status": "rejected",
            "queued": False,
            "reason": "user_quota",
            "user_id": self.user_id,
            "user_queued": self.queued,
            "user_quota": self.quota,
            "message": f"queued 0, user quota full at {self.queued}/{self.quota}",
        }


class SlotBusyError(RuntimeError):
    """Raised when a model slot cannot be acquired immediately."""
