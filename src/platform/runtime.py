# -*- coding: utf-8 -*-
"""Process-wide platform runtime shared by HTTP, MCP, and CLI."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path

from .audit import AuditLogger
from .auth import TokenStore, default_dev_store
from .isolation import WorkspaceIsolation
from .models import ModelRuntimeRouter
from .queue import JobQueue
from .storage import EncryptedWorkspaceStorage
from .workflow import WorkflowOrchestrator, register_builtin_workflows


@dataclass
class PlatformRuntime:
    data_root: Path
    auth: TokenStore
    isolation: WorkspaceIsolation
    storage: EncryptedWorkspaceStorage
    models: ModelRuntimeRouter
    queue: JobQueue
    audit: AuditLogger
    workflows: WorkflowOrchestrator
    extras: dict = field(default_factory=dict)

    @classmethod
    def create(cls, data_root: str | Path | None = None) -> "PlatformRuntime":
        root = Path(data_root or os.environ.get("LEGAL_PLATFORM_DATA", "var/platform"))
        isolation = WorkspaceIsolation(root)
        from .profiles import active_profile

        profile = active_profile()
        llm_slots = int(os.environ.get("LEGAL_PLATFORM_LLM_SLOTS", str(profile.llm_concurrency if profile.profile_id != "ci-3b" else 1)))
        ner_slots = int(os.environ.get("LEGAL_PLATFORM_NER_SLOTS", "2"))
        workers = int(os.environ.get("LEGAL_PLATFORM_WORKERS", "8"))
        orchestrator = WorkflowOrchestrator()
        register_builtin_workflows(orchestrator)
        queue = JobQueue(root / "queue" / "jobs.sqlite", max_workers=workers, max_queue=96)
        return cls(
            data_root=root,
            auth=default_dev_store(),
            isolation=isolation,
            storage=EncryptedWorkspaceStorage(isolation),
            models=ModelRuntimeRouter(ner_slots=ner_slots, llm_slots=llm_slots),
            queue=queue,
            audit=AuditLogger(root / "audit" / "audit.jsonl"),
            workflows=orchestrator,
            extras={"profile": profile.profile_id},
        )


_RUNTIME: PlatformRuntime | None = None


def get_runtime() -> PlatformRuntime:
    global _RUNTIME
    if _RUNTIME is None:
        _RUNTIME = PlatformRuntime.create()
    return _RUNTIME


def reset_runtime() -> None:
    global _RUNTIME
    if _RUNTIME is not None:
        _RUNTIME.queue.shutdown()
    _RUNTIME = None
