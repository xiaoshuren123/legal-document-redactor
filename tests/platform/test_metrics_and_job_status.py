# -*- coding: utf-8 -*-

from fastapi.testclient import TestClient

from src.platform.gateway import create_app
from src.platform.mcp import handle_rpc
from src.platform.registry import reset_registry
from src.platform.runtime import reset_runtime


def setup_function():
    reset_registry()
    reset_runtime()


def test_metrics_endpoint_exposes_queue_and_memory():
    client = TestClient(create_app())
    response = client.get("/metrics")
    assert response.status_code == 200
    body = response.text
    assert "platform_queue_depth" in body
    assert "platform_memory_reserved_gb" in body
    assert "platform_admission_rejections_total" in body


def test_job_submit_returns_queued_position_or_running():
    client = TestClient(create_app())
    headers = {"Authorization": "Bearer dev-token-01"}
    submitted = client.post(
        "/v1/jobs",
        headers=headers,
        json={"capability_id": "workflow.en_contract_safe_translate", "payload": {"envelope": {"source_uri": "", "metadata": {"text": "hello"}}}},
    )
    assert submitted.status_code == 200
    payload = submitted.json()
    assert payload["status"] in {"queued", "running", "done"}
    if payload["status"] == "queued":
        assert payload["position"] >= 1
        assert "queued, position" in (payload.get("message") or "")
    status = client.get(f"/v1/jobs/{payload['job_id']}", headers=headers)
    assert status.status_code == 200
    mcp = handle_rpc(
        {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "jobs.status", "arguments": {"job_id": payload["job_id"]}}},
        principal=type("P", (), {"user_id": "counsel01"})(),
    )
    assert mcp["result"]["isError"] is False
