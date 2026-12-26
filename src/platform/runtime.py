# -*- coding: utf-8 -*-
"""Process-wide platform runtime shared by HTTP, MCP, and CLI."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path

from .audit import AuditLogger
from .auth import TokenStore, default_dev_store
from .isolation import WorkspaceIsolation
from .memory.governor import MemoryGovernor, load_memory_profile
from .models import ModelRuntimeRouter
from .ondemand import OnDemandModelManager
from .queue import JobQueue
from .storage import EncryptedWorkspaceStorage
from .workflow import WorkflowOrchestrator, register_builtin_workflows
from .workflow.envelope import DocumentEnvelope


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
    governor: MemoryGovernor
    ondemand: OnDemandModelManager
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
        max_queue = int(os.environ.get("LEGAL_PLATFORM_MAX_QUEUE", "240"))
        orchestrator = WorkflowOrchestrator()
        register_builtin_workflows(orchestrator)
        audit = AuditLogger(root / "audit" / "audit.jsonl")
        memory_profile = load_memory_profile()
        governor = MemoryGovernor.from_profile(memory_profile)
        ondemand = OnDemandModelManager(
            idle_ttl_s=float(os.environ.get("LEGAL_PLATFORM_ONDEMAND_TTL_S", "180")),
        )
        governor.load_hook = ondemand.ensure_loaded
        governor.unload_hook = ondemand.unload
        queue = JobQueue(
            root / "queue" / "jobs.sqlite",
            max_workers=workers,
            max_queue=max_queue,
            governor=governor,
            audit=audit,
        )

        def _workflow_handler(job_payload: dict):
            capability_id = str(job_payload.get("_capability_id") or "")
            name = capability_id.split(".", 1)[1] if capability_id.startswith("workflow.") else job_payload.get("workflow")
            envelope = DocumentEnvelope.from_dict(job_payload.get("envelope") or job_payload)
            return orchestrator.run(name, envelope, job_payload).to_dict()

        # Register handlers BEFORE recovery so in-flight jobs are never failed for a missing handler.
        queue.register_handler("workflow.scanned_pdf_redact", lambda payload: _workflow_handler({**payload, "_capability_id": "workflow.scanned_pdf_redact"}))
        queue.register_handler("workflow.en_contract_safe_translate", lambda payload: _workflow_handler({**payload, "_capability_id": "workflow.en_contract_safe_translate"}))
        queue.start()
        return cls(
            data_root=root,
            auth=default_dev_store(),
            isolation=isolation,
            storage=EncryptedWorkspaceStorage(isolation),
            models=ModelRuntimeRouter(ner_slots=ner_slots, llm_slots=llm_slots),
            queue=queue,
            audit=audit,
            workflows=orchestrator,
            governor=governor,
            ondemand=ondemand,
            extras={"profile": profile.profile_id, "memory_profile": memory_profile.get("profile_id")},
        )

    def shutdown(self, drain: bool = True) -> None:
        self.queue.shutdown(drain=drain)


_RUNTIME: PlatformRuntime | None = None


def get_runtime() -> PlatformRuntime:
    global _RUNTIME
    if _RUNTIME is None:
        _RUNTIME = PlatformRuntime.create()
    return _RUNTIME


def reset_runtime() -> None:
    global _RUNTIME
    if _RUNTIME is not None:
        _RUNTIME.shutdown(drain=False)
    _RUNTIME = None
