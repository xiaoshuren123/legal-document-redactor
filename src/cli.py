# -*- coding: utf-8 -*-
"""Thin CLI for local engines or the intranet Mac Studio gateway."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import httpx

from .engines.detect import detect_entities
from .engines.redact import redact_file, redact_text, restore_file, restore_text
from .platform.mcp import serve_stdio
from .platform.registry import get_registry


def _print(payload) -> None:
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


def _remote(args, path: str, payload: dict):
    headers = {"Authorization": f"Bearer {args.token}"} if args.token else {}
    response = httpx.post(args.server.rstrip("/") + path, json=payload, headers=headers, timeout=180.0)
    response.raise_for_status()
    return response.json()


def cmd_detect(args: argparse.Namespace) -> int:
    text = Path(args.input).read_text(encoding="utf-8") if Path(args.input).exists() else args.input
    if args.server:
        _print(_remote(args, "/v1/redaction/detect", {
            "text": text,
            "engine": args.engine,
            "workspace_id": args.workspace_id,
            "preset": args.preset,
        }))
        return 0
    report = detect_entities(text, engine=args.engine, preset_id=args.preset, require_models=not args.rules_only)
    _print(report.to_dict())
    return 0


def cmd_redact(args: argparse.Namespace) -> int:
    source = Path(args.input)
    if args.server:
        text = source.read_text(encoding="utf-8")
        payload = _remote(args, "/v1/redaction/redact_text", {
            "text": text,
            "engine": args.engine,
            "workspace_id": args.workspace_id,
            "password": args.password,
        })
        Path(args.output).write_text(payload["redacted_text"], encoding="utf-8")
        Path(args.mapping).write_text(json.dumps(payload["mapping"], ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {args.output}")
        return 0
    if source.suffix.lower() == ".txt" or not source.exists():
        text = source.read_text(encoding="utf-8") if source.exists() else args.input
        result = redact_text(text, engine=args.engine, require_models=not args.rules_only)
        Path(args.output).write_text(result.redacted_text, encoding="utf-8")
        Path(args.mapping).write_text(json.dumps(result.mapping, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"wrote {args.output}")
        return 0
    result = redact_file(source, args.output, args.mapping, args.password, engine=args.engine, require_models=not args.rules_only)
    _print(result)
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    mapping_path = Path(args.mapping)
    if mapping_path.suffix == ".json" or mapping_path.read_bytes()[:1] == b"{":
        mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
        restored = restore_text(Path(args.input).read_text(encoding="utf-8"), mapping, password=args.password)
        Path(args.output).write_text(restored, encoding="utf-8")
        print(f"restored {args.output}")
        return 0
    restore_file(args.input, args.mapping, args.output, args.password)
    print(f"restored {args.output}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from .platform.gateway import serve

    serve(host=args.host, port=args.port)
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    if args.transport == "stdio":
        serve_stdio()
        return 0
    from .platform.gateway import serve

    serve(host=args.host, port=args.port)
    return 0


def cmd_capabilities(args: argparse.Namespace) -> int:
    _print([
        {"id": spec.capability_id, "version": spec.version, "title": spec.title, "tools": [tool.name for tool in spec.mcp_tools]}
        for spec in get_registry().specs()
    ])
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="redactor-cli", description="Legal intranet platform CLI")
    parser.add_argument("--server", help="Intranet gateway, e.g. http://mac-studio.local:8765")
    parser.add_argument("--token", default="dev-token-01")
    parser.add_argument("--workspace-id", default="default")
    sub = parser.add_subparsers(dest="command", required=True)

    detect = sub.add_parser("detect")
    detect.add_argument("input")
    detect.add_argument("--engine", default="hybrid", choices=["non_llm", "local_llm", "hybrid"])
    detect.add_argument("--preset")
    detect.add_argument("--rules-only", action="store_true")
    detect.set_defaults(func=cmd_detect)

    redact = sub.add_parser("redact")
    redact.add_argument("input")
    redact.add_argument("--output", required=True)
    redact.add_argument("--mapping", required=True)
    redact.add_argument("--password", required=True)
    redact.add_argument("--engine", default="hybrid", choices=["non_llm", "local_llm", "hybrid"])
    redact.add_argument("--rules-only", action="store_true")
    redact.set_defaults(func=cmd_redact)

    restore = sub.add_parser("restore")
    restore.add_argument("input")
    restore.add_argument("--mapping", required=True)
    restore.add_argument("--output", required=True)
    restore.add_argument("--password", required=True)
    restore.set_defaults(func=cmd_restore)

    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--port", type=int, default=8765)
    serve.set_defaults(func=cmd_serve)

    mcp = sub.add_parser("mcp")
    mcp.add_argument("--transport", default="stdio", choices=["stdio", "http"])
    mcp.add_argument("--host", default="0.0.0.0")
    mcp.add_argument("--port", type=int, default=8765)
    mcp.set_defaults(func=cmd_mcp)

    caps = sub.add_parser("capabilities")
    caps.set_defaults(func=cmd_capabilities)

    jobs = sub.add_parser("jobs")
    jobs.add_argument("action", choices=["status", "cancel", "submit"])
    jobs.add_argument("job_id", nargs="?")
    jobs.add_argument("--capability", default="workflow.scanned_pdf_redact")
    jobs.add_argument("--priority", default="interactive", choices=["interactive", "batch"])
    jobs.set_defaults(func=cmd_jobs)

    audit = sub.add_parser("audit")
    audit.add_argument("--user-id")
    audit.add_argument("--capability")
    audit.add_argument("--limit", type=int, default=50)
    audit.set_defaults(func=cmd_audit)

    workflow = sub.add_parser("workflow")
    workflow.add_argument("name")
    workflow.add_argument("--source", required=True)
    workflow.add_argument("--engine", default="non_llm")
    workflow.set_defaults(func=cmd_workflow)
    return parser


def _job_view(job) -> dict:
    return {
        "job_id": job.job_id,
        "status": job.status,
        "position": job.position,
        "eta_seconds": job.eta_seconds,
        "message": job.message,
        "priority": job.priority,
        "result": job.result,
        "error": job.error,
    }


def cmd_jobs(args: argparse.Namespace) -> int:
    from .platform.runtime import get_runtime

    if args.server:
        headers_path = {
            "status": f"/v1/jobs/{args.job_id}",
            "cancel": f"/v1/jobs/{args.job_id}/cancel",
            "submit": "/v1/jobs",
        }[args.action]
        if args.action == "status":
            response = httpx.get(
                args.server.rstrip("/") + headers_path,
                headers={"Authorization": f"Bearer {args.token}"} if args.token else {},
                timeout=30.0,
            )
            response.raise_for_status()
            _print(response.json())
            return 0
        payload = {"capability_id": args.capability, "priority": args.priority, "payload": {}}
        _print(_remote(args, headers_path, payload if args.action == "submit" else {}))
        return 0

    runtime = get_runtime()
    if args.action == "submit":
        job = runtime.queue.submit("user01", args.capability, payload={}, priority=args.priority)
    elif args.action == "cancel":
        job = runtime.queue.cancel(args.job_id, "user01")
    else:
        job = runtime.queue.get(args.job_id, "user01")
    _print(_job_view(job))
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    from .platform.runtime import get_runtime

    _print(get_runtime().audit.query(user_id=args.user_id, capability=args.capability, limit=args.limit))
    return 0


def cmd_workflow(args: argparse.Namespace) -> int:
    from .platform.runtime import get_runtime
    from .platform.workflow.envelope import DocumentEnvelope

    envelope = DocumentEnvelope(source_uri=args.source, metadata={"text": Path(args.source).read_text(encoding="utf-8") if Path(args.source).suffix == ".txt" else ""})
    result = get_runtime().workflows.run(args.name, envelope, {"engine": args.engine, "require_models": True})
    _print(result.to_dict())
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
