# -*- coding: utf-8 -*-

from fastapi.testclient import TestClient

from src.platform.gateway import create_app
from src.platform.mcp import handle_rpc
from src.platform.profiles import memory_budget
from src.platform.registry import get_registry, reset_registry
from src.platform.runtime import reset_runtime


def setup_function():
    reset_registry()
    reset_runtime()


def test_registry_exposes_redaction_and_example_capability():
    specs = {item.capability_id: item for item in get_registry().specs()}
    assert "redaction" in specs
    assert "example_echo" in specs
    tool_names = {tool.name for tool in get_registry().mcp_tools()}
    assert "detect_entities" in tool_names
    assert "echo_ping" in tool_names
    slot_ids = {profile.profile_id for profile in specs["redaction"].model_profiles}
    assert "llm:instruct-shared" in slot_ids
    assert "ner:legal-zh-en" in slot_ids


def test_mcp_and_gateway_list_both_capabilities():
    listed = handle_rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = {item["name"] for item in listed["result"]["tools"]}
    assert {"detect_entities", "redact_text", "restore_text", "manage_workspace", "health_and_metrics", "echo_ping"} <= names

    client = TestClient(create_app())
    health = client.get("/health")
    assert health.status_code == 200
    assert set(health.json()["capabilities"]) >= {"redaction", "example_echo"}
    denied = client.get("/v1/capabilities")
    assert denied.status_code == 401
    allowed = client.get("/v1/capabilities", headers={"Authorization": "Bearer dev-token-01"})
    assert allowed.status_code == 200
    ids = {item["id"] for item in allowed.json()}
    assert ids >= {"redaction", "example_echo"}
    echo = client.post(
        "/v1/example/echo",
        headers={"Authorization": "Bearer dev-token-02"},
        json={"message": "hello"},
    )
    assert echo.status_code == 200
    assert echo.json()["user"] == "counsel02"


def test_memory_budget_stays_inside_mac_studio_envelope():
    balanced = memory_budget("balanced-8b")
    accurate = memory_budget("high-accuracy-14b")
    assert balanced["total_gb"] <= 75
    assert accurate["total_gb"] <= 75
    assert balanced["total_gb"] >= 65
    assert accurate["below_machine"]
    assert "32B" in balanced["disallowed_default"]
