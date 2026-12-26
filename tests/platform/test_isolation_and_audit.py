# -*- coding: utf-8 -*-

from pathlib import Path

import pytest

from src.platform.audit import AuditLogger
from src.platform.auth import default_dev_store
from src.platform.isolation import IsolationError, WorkspaceIsolation
from src.platform.models import ModelRuntimeRouter


def test_workspace_isolation_blocks_cross_user_paths(tmp_path):
    isolation = WorkspaceIsolation(tmp_path)
    alice = isolation.workspace_root("counsel01", "caseA")
    bob = isolation.workspace_root("counsel02", "caseA")
    secret = alice / "inbox" / "note.txt"
    secret.write_text("alice-only", encoding="utf-8")
    isolation.assert_owner("counsel01", secret)
    with pytest.raises(IsolationError):
        isolation.assert_owner("counsel02", secret)
    assert alice != bob


def test_audit_logger_strips_pii(tmp_path):
    logger = AuditLogger(tmp_path / "audit.jsonl")
    record = logger.emit(
        "detect_entities",
        user_id="counsel01",
        entity_count=3,
        note="contact zhangwei@xinghe.example or 13800138000",
        text="should-not-be-logged",
    )
    dumped = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert "zhangwei@xinghe.example" not in dumped
    assert "13800138000" not in dumped
    assert "should-not-be-logged" not in dumped
    assert record["entity_count"] == 3


def test_token_store_maps_colleague_tokens():
    store = default_dev_store()
    principal = store.authenticate("dev-token-07")
    assert principal.user_id == "counsel07"


def test_router_reuses_logical_slots():
    router = ModelRuntimeRouter()
    first = router.request_slot("rag:embedding", owner="rag")
    second = router.request_slot("rag:embedding", owner="skill")
    assert first is second
    snapshot = router.snapshot()
    loaded = {item["slot_id"]: item for item in snapshot["loaded"]}
    assert loaded["rag:embedding"]["refcount"] == 2
    assert set(loaded["rag:embedding"]["owners"]) == {"rag", "skill"}
    assert "llm:instruct-shared" in snapshot["logical_slots"]
