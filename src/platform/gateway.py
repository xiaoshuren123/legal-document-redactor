# -*- coding: utf-8 -*-
"""Shared FastAPI gateway: auth, capability routes, MCP HTTP/SSE, health."""

from __future__ import annotations

import json
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse

from .auth import AuthError
from .mcp import handle_rpc
from .registry import get_registry
from .runtime import get_runtime


def _principal_from_header(authorization: str | None):
    runtime = get_runtime()
    token = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
    try:
        return runtime.auth.authenticate(token)
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


async def _bounded_json(request: Request, limit: int) -> dict:
    """Read authenticated input without multipart spooling or unbounded buffering."""
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "expected_json")
    try:
        if int(request.headers.get("content-length", "0")) > limit:
            raise HTTPException(413, "request_too_large")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > limit:
                raise HTTPException(413, "request_too_large")
            body.extend(chunk)
        payload = json.loads(body.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError
        return payload
    except (ValueError, RecursionError):
        raise HTTPException(400, "invalid_json") from None


def create_app() -> FastAPI:
    app = FastAPI(title="Legal Intranet AI Platform", version="1.0.0")
    registry = get_registry()
    runtime = get_runtime()
    for capability in registry.all():
        capability.startup(runtime)

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "capabilities": [spec.capability_id for spec in registry.specs()],
            "models": runtime.models.snapshot(),
            "queue": runtime.queue.stats(),
        }

    @app.get("/v1/capabilities")
    def capabilities(authorization: str | None = Header(default=None)):
        _principal_from_header(authorization)
        return [
            {
                "id": spec.capability_id,
                "version": spec.version,
                "title": spec.title,
                "tools": [tool.name for tool in spec.mcp_tools],
            }
            for spec in registry.specs()
        ]

    @app.post("/mcp")
    async def mcp_http(request: Request, authorization: str | None = Header(default=None)):
        principal = _principal_from_header(authorization)
        message = await request.json()
        response = handle_rpc(message, principal=principal)
        if response is None:
            return JSONResponse({"ok": True})
        return JSONResponse(response)

    @app.get("/sse")
    async def mcp_sse(authorization: str | None = Header(default=None)):
        _principal_from_header(authorization)

        async def events():
            endpoint = json.dumps({"uri": "/mcp"})
            yield f"event: endpoint\ndata: {endpoint}\n\n"

        return StreamingResponse(events(), media_type="text/event-stream")

    @app.post("/v1/jobs")
    async def submit_job(request: Request, authorization: str | None = Header(default=None)):
        principal = _principal_from_header(authorization)
        body = await request.json()
        capability_id = body.get("capability_id") or "redaction"
        payload = body.get("payload") or {}

        def _handler(job_payload: dict):
            if capability_id.startswith("workflow."):
                from .workflow.envelope import DocumentEnvelope

                name = capability_id.split(".", 1)[1]
                envelope = DocumentEnvelope.from_dict(job_payload.get("envelope") or job_payload)
                return runtime.workflows.run(name, envelope, job_payload).to_dict()
            raise RuntimeError(f"unsupported job capability: {capability_id}")

        runtime.queue.register_handler(capability_id, _handler)
        job = runtime.queue.submit(principal.user_id, capability_id, payload=payload)
        runtime.audit.emit(
            "job_submit",
            user_id=principal.user_id,
            job_id=job.job_id,
            capability_or_workflow=capability_id,
            status=job.status,
        )
        return {"job_id": job.job_id, "status": job.status}

    @app.get("/v1/jobs/{job_id}")
    def job_status(job_id: str, authorization: str | None = Header(default=None)):
        principal = _principal_from_header(authorization)
        try:
            job = runtime.queue.get(job_id, principal.user_id)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="job not found") from exc
        payload: dict[str, Any] = {
            "job_id": job.job_id,
            "status": job.status,
            "capability_id": job.capability_id,
        }
        if job.status == "done":
            payload["result"] = job.result
        if job.status == "error":
            payload["error"] = job.error
        return payload

    @app.post("/v1/jobs/{job_id}/cancel")
    def cancel_job(job_id: str, authorization: str | None = Header(default=None)):
        principal = _principal_from_header(authorization)
        try:
            job = runtime.queue.cancel(job_id, principal.user_id)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="job not found") from exc
        return {"job_id": job.job_id, "status": job.status}

    @app.get("/v1/audit/logs")
    def audit_logs(
        authorization: str | None = Header(default=None),
        user_id: str | None = None,
        capability: str | None = None,
        since: str | None = None,
        limit: int = 100,
    ):
        _principal_from_header(authorization)
        return runtime.audit.query(user_id=user_id, capability=capability, since=since, limit=limit)

    for route in registry.http_routes():
        def _make_endpoint(bound_route):
            async def endpoint(request: Request, authorization: str | None = Header(default=None)):
                principal = None
                if bound_route.auth_required:
                    principal = _principal_from_header(authorization)
                if bound_route.max_json_bytes is not None:
                    body = await _bounded_json(request, bound_route.max_json_bytes)
                    return await run_in_threadpool(
                        bound_route.handler, principal=principal, payload=body, query=dict(request.query_params),
                    )
                body = {}
                if request.method in {"POST", "PUT", "PATCH"}:
                    try:
                        body = await request.json()
                    except Exception:
                        body = {}
                result = bound_route.handler(principal=principal, payload=body, query=dict(request.query_params))
                return result
            return endpoint

        app.add_api_route(route.path, _make_endpoint(route), methods=[route.method.upper()])

    return app


def serve(host: str = "0.0.0.0", port: int = 8765) -> None:
    import uvicorn

    uvicorn.run(create_app(), host=host, port=port, log_level="info")
