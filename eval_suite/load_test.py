# -*- coding: utf-8 -*-
"""20–30 concurrent intranet clients: isolation, MCP, and HTTP safety."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import time

import httpx

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"


def _client_job(base: str, index: int) -> dict:
    token = f"dev-token-{index:02d}"
    headers = {"Authorization": f"Bearer {token}"}
    workspace = f"case{index:02d}"
    marker = f"USERMARK{index:02d}SECRET"
    text = f"法定代表人：测试员{index:02d}\n内部标记：{marker}\n邮箱：user{index:02d}@example.com"
    started = time.perf_counter()
    with httpx.Client(timeout=60.0) as client:
        health = client.get(base + "/health")
        health.raise_for_status()
        detect = client.post(
            base + "/v1/redaction/detect",
            headers=headers,
            json={"text": text, "engine": "non_llm", "workspace_id": workspace},
        )
        detect.raise_for_status()
        mcp = client.post(
            base + "/mcp",
            headers=headers,
            json={"jsonrpc": "2.0", "id": index, "method": "tools/list"},
        )
        mcp.raise_for_status()
        other = client.post(
            base + "/v1/redaction/workspace",
            headers=headers,
            json={"action": "status", "workspace_id": workspace},
        )
        other.raise_for_status()
        foreign = client.post(
            base + "/v1/redaction/workspace",
            headers={"Authorization": "Bearer dev-token-01" if index != 1 else "Bearer dev-token-02"},
            json={"action": "status", "workspace_id": workspace},
        )
        # Foreign user may open the same workspace_id under THEIR tree; they must not see this user's files.
        foreign_body = foreign.json() if foreign.status_code == 200 else {}
    latency = time.perf_counter() - started
    leaked = marker in json.dumps(foreign_body, ensure_ascii=False)
    tools = [item["name"] for item in mcp.json().get("result", {}).get("tools", [])]
    return {
        "index": index,
        "latency_s": latency,
        "tools": tools,
        "leaked": leaked,
        "workspace": other.json(),
    }


def run(base: str = "http://127.0.0.1:8765", clients: int = 24) -> dict:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    results = []
    errors = []
    with ThreadPoolExecutor(max_workers=clients) as pool:
        futures = [pool.submit(_client_job, base, index) for index in range(1, clients + 1)]
        for future in as_completed(futures):
            try:
                results.append(future.result())
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{type(exc).__name__}: {exc}")
    payload = {
        "clients": clients,
        "ok": len(results),
        "errors": len(errors),
        "error_samples": errors[:8],
        "isolation_ok": all(not item["leaked"] for item in results) and len(results) == clients,
        "no_cross_user_leak": all(not item["leaked"] for item in results),
        "mean_latency_s": (sum(item["latency_s"] for item in results) / len(results) if results else None),
        "max_latency_s": (max(item["latency_s"] for item in results) if results else None),
        "elapsed_s": time.perf_counter() - started,
        "required_tools_present": all(
            {"detect_entities", "redact_text", "restore_text", "manage_workspace", "health_and_metrics"} <= set(item["tools"])
            for item in results
        ) if results else False,
    }
    (OUTPUT / "load_test.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
