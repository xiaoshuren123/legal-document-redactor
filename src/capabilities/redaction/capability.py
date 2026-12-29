# -*- coding: utf-8 -*-
"""Redaction capability registered through the shared platform contract."""

from __future__ import annotations

from pathlib import Path

from fastapi.responses import JSONResponse

from ...engines.detect import detect_entities
from ...engines.redact import redact_file, redact_text, restore_file, restore_text
from .documents import DOCUMENT_ROUTES
from ...platform.runtime import get_runtime
from ...platform.spec import (
    BaseCapability,
    CapabilitySpec,
    CliCommand,
    EvalGateResult,
    HttpRoute,
    McpToolSpec,
    ModelProfile,
)


def _user_id(principal, payload: dict | None = None) -> str:
    if principal is not None:
        return principal.user_id
    if payload and payload.get("_principal") is not None:
        return payload["_principal"].user_id
    return "local"


def _workspace(principal, workspace_id: str | None):
    runtime = get_runtime()
    user_id = _user_id(principal)
    workspace = workspace_id or "default"
    return runtime, user_id, workspace, runtime.isolation.workspace_root(user_id, workspace)


def tool_detect_entities(
    text: str,
    engine: str = "hybrid",
    preset: str | None = None,
    whitelist: list[str] | None = None,
    blacklist: list[str] | None = None,
    workspace_id: str = "default",
    _principal=None,
    **_kwargs,
) -> dict:
    runtime = get_runtime()
    user_id = _user_id(_principal)
    runtime.isolation.workspace_root(user_id, workspace_id)
    require_models = True
    resolved = engine if engine in {"non_llm", "local_llm", "hybrid"} else "hybrid"
    with runtime.models.acquire("ner:legal-zh-en"):
        runtime.models.request_slot("ner:legal-zh-en", owner="redaction")
        if resolved in {"local_llm", "hybrid"}:
            with runtime.models.acquire("llm:instruct-shared"):
                runtime.models.request_slot("llm:instruct-shared", owner="redaction")
                report = detect_entities(
                    text,
                    engine=resolved,
                    preset_id=preset,
                    whitelist=whitelist,
                    blacklist=blacklist,
                    require_models=require_models,
                )
        else:
            report = detect_entities(
                text,
                engine=resolved,
                preset_id=preset,
                whitelist=whitelist,
                blacklist=blacklist,
                require_models=require_models,
            )
    runtime.audit.emit(
        "detect_entities",
        user_id=user_id,
        workspace_id=workspace_id,
        capability="redaction",
        engine=engine,
        entity_count=len(report.spans),
        rejected=len(report.rejected_hallucinations),
    )
    return report.to_dict()


def tool_redact_text(
    text: str,
    engine: str = "hybrid",
    preset: str | None = None,
    whitelist: list[str] | None = None,
    blacklist: list[str] | None = None,
    workspace_id: str = "default",
    password: str | None = None,
    _principal=None,
    **_kwargs,
) -> dict:
    runtime = get_runtime()
    user_id = _user_id(_principal)
    runtime.isolation.workspace_root(user_id, workspace_id)
    result = redact_text(
        text,
        engine=engine,
        password=password,
        preset_id=preset,
        whitelist=whitelist,
        blacklist=blacklist,
        require_models=True,
    )
    runtime.audit.emit(
        "redact_text",
        user_id=user_id,
        workspace_id=workspace_id,
        capability="redaction",
        engine=engine,
        entity_count=len(result.report.spans),
        mutation_ok=result.mutation_ok,
    )
    return {
        "redacted_text": result.redacted_text,
        "mapping": result.mapping,
        "mutation_ok": result.mutation_ok,
        "entity_count": len(result.report.spans),
        "engine": engine,
    }


def tool_restore_text(redacted_text: str, mapping: dict, password: str | None = None, workspace_id: str = "default", _principal=None, **_kwargs) -> dict:
    runtime = get_runtime()
    user_id = _user_id(_principal)
    runtime.isolation.workspace_root(user_id, workspace_id)
    try:
        restored = restore_text(redacted_text, mapping, password=password)
    except ValueError:
        runtime.audit.emit("restore_text", user_id=user_id, capability="redaction",
                           status="error", error_code="invalid_text_recovery")
        raise ValueError("invalid_text_recovery") from None
    runtime.audit.emit("restore_text", user_id=user_id, capability="redaction")
    return {"restored_text": restored}


def tool_redact_file(
    source_path: str,
    engine: str = "hybrid",
    workspace_id: str = "default",
    password: str = "change-me",
    preset: str | None = None,
    _principal=None,
    **_kwargs,
) -> dict:
    runtime, user_id, workspace, root = _workspace(_principal, workspace_id)
    source = Path(source_path)
    runtime.isolation.assert_owner(user_id, source if source.is_absolute() else root / "inbox" / source.name)
    output = root / "redacted" / source.name
    mapping = root / "mappings" / f"{source.name}.mapping.enc"
    result = redact_file(source, output, mapping, password, engine=engine, preset_id=preset, require_models=True)
    runtime.audit.emit(
        "redact_file",
        user_id=user_id,
        workspace_id=workspace,
        capability="redaction",
        engine=engine,
        entity_count=result["candidates"],
    )
    return result


def tool_restore_file(
    masked_path: str,
    mapping_path: str,
    password: str,
    workspace_id: str = "default",
    _principal=None,
    **_kwargs,
) -> dict:
    runtime, user_id, workspace, root = _workspace(_principal, workspace_id)
    output = root / "tmp" / Path(masked_path).name
    restore_file(masked_path, mapping_path, str(output), password)
    runtime.audit.emit("restore_file", user_id=user_id, workspace_id=workspace, capability="redaction")
    return {"output": str(output)}


def tool_manage_workspace(
    action: str = "status",
    workspace_id: str = "default",
    files: list[str] | None = None,
    password: str = "change-me",
    engine: str = "hybrid",
    _principal=None,
    **_kwargs,
) -> dict:
    runtime, user_id, workspace, root = _workspace(_principal, workspace_id)
    if action == "status":
        return {
            "workspace_id": workspace,
            "user_id": user_id,
            "inbox": sorted(path.name for path in (root / "inbox").glob("*")),
            "redacted": sorted(path.name for path in (root / "redacted").glob("*")),
        }
    if action == "redact_batch":
        outputs = []
        aliases = {}
        for item in files or []:
            source = Path(item)
            result = redact_file(
                source,
                root / "redacted" / source.name,
                root / "mappings" / f"{source.name}.mapping.enc",
                password,
                engine=engine,
                require_models=True,
            )
            outputs.append(result)
        runtime.audit.emit(
            "manage_workspace",
            user_id=user_id,
            workspace_id=workspace,
            capability="redaction",
            action=action,
            file_count=len(outputs),
        )
        return {"files": outputs, "alias_count": len(aliases)}
    raise ValueError(f"unknown workspace action: {action}")


def _http_detect(*, principal, payload, query):
    return tool_detect_entities(_principal=principal, **payload)


def _http_redact_text(*, principal, payload, query):
    return tool_redact_text(_principal=principal, **payload)


def _http_restore_text(*, principal, payload, query):
    try:
        result = tool_restore_text(_principal=principal, **payload)
        return JSONResponse(result, headers={"Cache-Control": "no-store"})
    except (TypeError, ValueError):
        return JSONResponse({"detail": "invalid_text_recovery"}, status_code=422,
                            headers={"Cache-Control": "no-store"})


def _http_workspace(*, principal, payload, query):
    return tool_manage_workspace(_principal=principal, **payload)


class RedactionCapability(BaseCapability):
    def spec(self) -> CapabilitySpec:
        detect_schema = {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "engine": {"type": "string", "enum": ["non_llm", "local_llm", "hybrid"]},
                "preset": {"type": "string"},
                "whitelist": {"type": "array", "items": {"type": "string"}},
                "blacklist": {"type": "array", "items": {"type": "string"}},
                "workspace_id": {"type": "string"},
            },
            "required": ["text"],
        }
        return CapabilitySpec(
            capability_id="redaction",
            version="1.0.0",
            title="Legal Document Redaction",
            description="Reference capability #1: ZH/EN legal redaction with zero-hallucination local LLM.",
            model_profiles=(
                ModelProfile("ner:legal-zh-en", "onnx/pytorch", "Shared GLiNER + CLUENER slot", 4.0),
                ModelProfile("llm:zh-core", "llama.cpp/ollama/mlx", "Chinese redaction slot: Qwen3.5-9B", 12.0),
                ModelProfile("llm:en-translate", "llama.cpp/ollama/mlx", "English redaction/translation slot: Gemma 4 12B", 14.0),
                ModelProfile("llm:instruct-shared", "llama.cpp/ollama/mlx", "Compatibility alias for llm:zh-core", 12.0),
                ModelProfile("ocr:default", "rapidocr-onnx", "Shared OCR slot", 2.0),
            ),
            mcp_tools=(
                McpToolSpec("detect_entities", "Detect sensitive entities with provenance.", detect_schema, tool_detect_entities),
                McpToolSpec("redact_text", "Redact inline text.", detect_schema, tool_redact_text),
                McpToolSpec(
                    "redact_file",
                    "Redact a workspace file.",
                    {"type": "object", "properties": {"source_path": {"type": "string"}, "engine": {"type": "string"}, "workspace_id": {"type": "string"}, "password": {"type": "string"}}, "required": ["source_path"]},
                    tool_redact_file,
                ),
                McpToolSpec(
                    "restore_text",
                    "Restore redacted text from a mapping.",
                    {"type": "object", "properties": {"redacted_text": {"type": "string"}, "mapping": {"type": "object"}, "password": {"type": "string"}}, "required": ["redacted_text", "mapping"]},
                    tool_restore_text,
                ),
                McpToolSpec(
                    "restore_file",
                    "Restore a redacted file.",
                    {"type": "object", "properties": {"masked_path": {"type": "string"}, "mapping_path": {"type": "string"}, "password": {"type": "string"}}, "required": ["masked_path", "mapping_path", "password"]},
                    tool_restore_file,
                ),
                McpToolSpec(
                    "manage_workspace",
                    "Manage a per-user case workspace.",
                    {"type": "object", "properties": {"action": {"type": "string"}, "workspace_id": {"type": "string"}, "files": {"type": "array"}, "password": {"type": "string"}, "engine": {"type": "string"}}},
                    tool_manage_workspace,
                ),
            ),
            http_routes=(
                HttpRoute("POST", "/v1/redaction/detect", _http_detect),
                HttpRoute("POST", "/v1/redaction/redact_text", _http_redact_text),
                HttpRoute("POST", "/v1/redaction/restore_text", _http_restore_text),
                HttpRoute("POST", "/v1/redaction/workspace", _http_workspace),
                *DOCUMENT_ROUTES,
            ),
            cli_commands=(
                CliCommand("detect", "Detect entities", tool_detect_entities),
                CliCommand("redact-text", "Redact text", tool_redact_text),
            ),
            tags=("reference", "redaction", "zh", "en"),
        )

    def eval_gates(self, context: dict | None = None) -> EvalGateResult:
        context = context or {}
        gates = context.get("gates") or {}
        failed = [name for name, item in gates.items() if not item.get("pass", False)]
        return EvalGateResult(
            capability_id="redaction",
            verdict="FAIL" if failed else "PASS",
            gates=gates,
            metrics=context.get("metrics") or {},
            notes=tuple(failed) if failed else ("all declared redaction gates passed",),
        )
