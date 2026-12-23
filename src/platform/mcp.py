# -*- coding: utf-8 -*-
"""Standards-oriented MCP server: stdio plus Streamable HTTP / SSE."""

from __future__ import annotations

import json
import sys
from typing import Any

from .registry import get_registry
from .runtime import get_runtime

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "legal-intranet-platform", "version": "1.0.0"}


def _tools_payload() -> list[dict]:
    tools = []
    for tool in get_registry().mcp_tools():
        tools.append({
            "name": tool.name,
            "description": tool.description,
            "inputSchema": tool.input_schema,
        })
    tools.append({
        "name": "health_and_metrics",
        "description": "Platform health: capabilities, loaded models, queue depth, concurrency.",
        "inputSchema": {"type": "object", "properties": {}},
    })
    return tools


def _call_tool(name: str, arguments: dict, principal=None) -> Any:
    runtime = get_runtime()
    if name == "health_and_metrics":
        return {
            "capabilities": [spec.capability_id for spec in get_registry().specs()],
            "models": runtime.models.snapshot(),
            "queue": runtime.queue.stats(),
        }
    for tool in get_registry().mcp_tools():
        if tool.name == name:
            payload = dict(arguments or {})
            if principal is not None:
                payload["_principal"] = principal
            return tool.handler(**payload)
    raise KeyError(f"unknown tool: {name}")


def handle_rpc(message: dict, principal=None) -> dict | None:
    method = message.get("method")
    msg_id = message.get("id")
    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": _tools_payload()}}
    if method == "tools/call":
        params = message.get("params") or {}
        try:
            result = _call_tool(params.get("name"), params.get("arguments") or {}, principal=principal)
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                    "structuredContent": result if isinstance(result, dict) else {"value": result},
                    "isError": False,
                },
            }
        except Exception as exc:  # noqa: BLE001
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": {
                    "content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}],
                    "isError": True,
                },
            }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"method not found: {method}"},
    }


def serve_stdio() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        message = json.loads(line)
        response = handle_rpc(message)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()
