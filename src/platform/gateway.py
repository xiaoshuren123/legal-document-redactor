# -*- coding: utf-8 -*-
"""Shared FastAPI gateway: auth, capability routes, MCP HTTP/SSE, health."""

from __future__ import annotations

from contextlib import asynccontextmanager
import json
import time
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse

from .auth import AuthError
from .mcp import handle_rpc
from .metrics import METRICS
from .queue.errors import QueueFullError, UserQuotaError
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


def _job_payload(job) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "job_id": job.job_id,
        "status": job.status,
        "capability_id": job.capability_id,
        "priority": job.priority,
        "position": job.position,
        "eta_seconds": job.eta_seconds,
        "attempts": job.attempts,
        "message": job.message,
        "model": job.model,
    }
    if job.status == "queued":
        payload["message"] = job.message or f"queued, position {job.position}"
    if job.status == "done":
        payload["result"] = job.result
    if job.status == "error":
        payload["error"] = job.error
    return payload


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        runtime = get_runtime()
        runtime.queue.start()
        yield
        runtime.shutdown(drain=True)

    app = FastAPI(title="Legal Intranet AI Platform", version="1.0.0", lifespan=lifespan)
    registry = get_registry()
    runtime = get_runtime()
    for capability in registry.all():
        capability.startup(runtime)
        spec = capability.spec()
        runtime.governor.capability_memory_gb.setdefault(spec.capability_id, spec.memory_budget_gb)
        if spec.model_slots:
            runtime.governor.capability_models.setdefault(spec.capability_id, spec.model_slots)

    @app.middleware("http")
    async def audit_and_metrics(request: Request, call_next):
        started = time.time()
        response = await call_next(request)
        path = request.url.path
        if path not in {"/health", "/metrics"}:
            user_id = None
            authorization = request.headers.get("authorization")
            if authorization and authorization.lower().startswith("bearer "):
                try:
                    user_id = runtime.auth.authenticate(authorization.split(" ", 1)[1].strip()).user_id
                except Exception:
                    user_id = None
            runtime.audit.emit(
                "http_call",
                user_id=user_id,
                capability_or_workflow=path,
                latency_ms=(time.time() - started) * 1000,
                status=str(response.status_code),
            )
        return response

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "capabilities": [spec.capability_id for spec in registry.specs()],
            "models": runtime.models.snapshot(),
            "queue": runtime.queue.stats(),
            "memory": runtime.governor.snapshot(),
        }

    @app.get("/metrics")
    def metrics():
        stats = runtime.queue.stats()
        memory = runtime.governor.snapshot()
        extra = {
            "platform_queue_depth{status=\"queued\"}": stats["queued"],
            "platform_queue_depth{status=\"running\"}": stats["running"],
            "platform_memory_reserved_gb": memory["reserved_gb"],
            "platform_memory_available_gb": memory["system"]["available_gb"],
            "platform_model_loaded": sum(1 for item in memory["models"].values() if item["loaded"]),
        }
        METRICS.set_gauge("platform_model_load_total", memory["load_count"])
        body = METRICS.render(extra)
        body += f"platform_model_load_total {memory['load_count']}\n"
        body += f"platform_model_unload_total {memory['unload_count']}\n"
        body += f"platform_admission_rejections_total {memory['admission_rejections']}\n"
        return PlainTextResponse(body, media_type="text/plain; version=0.0.4")

    @app.get("/v1/capabilities")
    def capabilities(authorization: str | None = Header(default=None)):
        _principal_from_header(authorization)
        return [
            {
                "id": spec.capability_id,
                "version": spec.version,
                "title": spec.title,
                "tools": [tool.name for tool in spec.mcp_tools],
                "memory_budget_gb": spec.memory_budget_gb,
                "concurrency": spec.concurrency,
                "priority": spec.priority,
            }
            for spec in registry.specs()
        ]

    @app.post("/mcp")
    async def mcp_http(request: Request, authorization: str | None = Header(default=None)):
        principal = _principal_from_header(authorization)
        message = await request.json()
        started = time.time()
        response = handle_rpc(message, principal=principal)
        runtime.audit.emit(
            "mcp_call",
            user_id=principal.user_id,
            capability_or_workflow=(message.get("params") or {}).get("name") or message.get("method"),
            latency_ms=(time.time() - started) * 1000,
            status="ok" if response and "error" not in response else "error",
        )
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
        priority = body.get("priority") or payload.get("priority") or "interactive"

        def _handler(job_payload: dict):
            if capability_id.startswith("workflow."):
                from .workflow.envelope import DocumentEnvelope

                name = capability_id.split(".", 1)[1]
                envelope = DocumentEnvelope.from_dict(job_payload.get("envelope") or job_payload)
                return runtime.workflows.run(name, envelope, job_payload).to_dict()
            handler = runtime.queue._handlers.get(capability_id)
            if handler is not None:
                return handler(job_payload)
            raise RuntimeError(f"unsupported job capability: {capability_id}")

        runtime.queue.register_handler(capability_id, _handler)
        try:
            job = runtime.queue.submit(
                principal.user_id,
                capability_id,
                payload=payload,
                priority=priority,
                model=body.get("model"),
            )
        except (QueueFullError, UserQuotaError) as exc:
            METRICS.inc("platform_admission_rejections_total")
            return JSONResponse(exc.as_dict(), status_code=429)
        return _job_payload(job)

    @app.get("/v1/jobs/{job_id}")
    def job_status(job_id: str, authorization: str | None = Header(default=None)):
        principal = _principal_from_header(authorization)
        try:
            job = runtime.queue.get(job_id, principal.user_id)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="job not found") from exc
        return _job_payload(job)

    @app.post("/v1/jobs/{job_id}/cancel")
    def cancel_job(job_id: str, authorization: str | None = Header(default=None)):
        principal = _principal_from_header(authorization)
        try:
            job = runtime.queue.cancel(job_id, principal.user_id)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="job not found") from exc
        return _job_payload(job)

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
                body = {}
                if request.method in {"POST", "PUT", "PATCH"}:
                    try:
                        body = await request.json()
                    except Exception:
                        body = {}
                started = time.time()
                result = bound_route.handler(principal=principal, payload=body, query=dict(request.query_params))
                runtime.audit.emit(
                    "capability_call",
                    user_id=getattr(principal, "user_id", None),
                    capability_or_workflow=bound_route.path,
                    latency_ms=(time.time() - started) * 1000,
                    status="ok",
                )
                return result
            return endpoint

        app.add_api_route(route.path, _make_endpoint(route), methods=[route.method.upper()])

    return app


def serve(host: str = "0.0.0.0", port: int = 8765) -> None:
    import uvicorn

    uvicorn.run(create_app(), host=host, port=port, log_level="info")
