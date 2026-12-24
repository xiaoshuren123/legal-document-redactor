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
    for name, description in (
        ("jobs.submit", "Submit a durable background job."),
        ("jobs.status", "Get durable job status."),
        ("jobs.result", "Get durable job result."),
        ("jobs.cancel", "Cancel a durable job."),
    ):
        tools.append({"name": name, "description": description, "inputSchema": {"type": "object"}})
    for workflow in get_runtime().workflows.list_workflows():
        tools.append({
            "name": f"workflow.{workflow['name']}",
            "description": workflow.get("description") or workflow["name"],
            "inputSchema": {"type": "object"},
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
    if name == "jobs.submit":
        user_id = getattr(principal, "user_id", None) or arguments.get("user_id") or "user01"
        capability_id = arguments.get("capability_id") or "workflow.scanned_pdf_redact"
        payload = arguments.get("payload") or arguments

        def _handler(job_payload: dict):
            if str(capability_id).startswith("workflow."):
                from .workflow.envelope import DocumentEnvelope

                workflow_name = str(capability_id).split(".", 1)[1]
                envelope = DocumentEnvelope.from_dict(job_payload.get("envelope") or job_payload)
                return runtime.workflows.run(workflow_name, envelope, job_payload).to_dict()
            raise RuntimeError(f"unsupported job capability: {capability_id}")

        runtime.queue.register_handler(capability_id, _handler)
        try:
            job = runtime.queue.submit(
                user_id,
                capability_id,
                payload=payload,
                priority=arguments.get("priority") or "interactive",
                model=arguments.get("model"),
            )
        except Exception as exc:
            if hasattr(exc, "as_dict"):
                return exc.as_dict()
            raise
        runtime.audit.emit(
            "mcp_job_submit",
            user_id=user_id,
            job_id=job.job_id,
            capability_or_workflow=capability_id,
            status=job.status,
        )
        return {
            "job_id": job.job_id,
            "status": job.status,
            "position": job.position,
            "eta_seconds": job.eta_seconds,
            "message": job.message or (f"queued, position {job.position}" if job.status == "queued" else job.status),
        }
    if name in {"jobs.status", "jobs.result"}:
        user_id = getattr(principal, "user_id", None) or arguments.get("user_id") or "user01"
        job = runtime.queue.get(arguments["job_id"], user_id)
        return {
            "job_id": job.job_id,
            "status": job.status,
            "result": job.result,
            "error": job.error,
            "position": job.position,
            "eta_seconds": job.eta_seconds,
            "message": job.message,
            "priority": job.priority,
        }
    if name == "jobs.cancel":
        user_id = getattr(principal, "user_id", None) or arguments.get("user_id") or "user01"
        job = runtime.queue.cancel(arguments["job_id"], user_id)
        runtime.audit.emit("mcp_job_cancel", user_id=user_id, job_id=job.job_id, status=job.status)
        return {"job_id": job.job_id, "status": job.status, "message": job.message}
    if name.startswith("workflow."):
        from .workflow.envelope import DocumentEnvelope

        workflow_name = name.split(".", 1)[1]
        envelope = DocumentEnvelope.from_dict(arguments.get("envelope") or arguments)
        return runtime.workflows.run(workflow_name, envelope, arguments).to_dict()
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
