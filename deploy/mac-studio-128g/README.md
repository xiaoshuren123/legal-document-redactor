# Mac Studio 128GB operations

This directory supervises one Mac Studio (Apple Silicon, 128 GB unified memory) for 20–30 intranet colleagues. Redaction, OCR, translation, ASR, knowledge-base calls, and skill calls share the same auth, audit, registry, workflow, and durable queue from the platform core. Do not add Celery, Ray, Temporal, LiteLLM, or New API.

## Capacity math

Apple Silicon defaults the GPU wired limit to about **96 GB** of the 128 GB machine. The governor admits work only under `admit_ceiling_gb` (88 GB), which leaves a safety margin below that wired limit.

| Profile | Resident weights | All-capability peak | Admit ceiling | Notes |
| --- | ---: | ---: | ---: | --- |
| `dual-q8` (default) | 22.2 GB Q8_0 | ~71.5 GB | 88 GB | Fits with on-demand ASR/OCR/RAG loaded. |
| `dual-bf16` | 43.2 GB BF16 | ~92.5 GB | 88 GB | Peak exceeds the ceiling. Idle on-demand models must unload before ASR/OCR-heavy/RAG jobs start. Use only after Mac eval. |

Line items used by the governor live in `memory-profiles/dual-q8.json` and `memory-profiles/dual-bf16.json`:

- platform RSS budget
- resident `llm:zh-core` (Qwen3.5-9B) and `llm:en-translate` (Gemma 4 12B)
- resident NER and vector store
- on-demand OCR, ASR, RAG embedding/reranker with idle TTL
- per-job KV / working-set reservation by capability

Linux CI uses `memory-profiles/ci-linux.json` with a tiny ceiling so fake servers can prove admission without exhausting the verification VM.

## Processes (launchd)

| Label | Role | Bind |
| --- | --- | --- |
| `com.legal.llama-zh-core` | Resident Qwen3.5-9B `llama-server`, continuous batching, JSON schema decoding, `/metrics` | `127.0.0.1:8081` |
| `com.legal.llama-en-translate` | Resident Gemma 4 12B `llama-server` | `127.0.0.1:8082` |
| `com.legal.llama-swap` | On-demand ASR / OCR-heavy / RAG with TTL | `127.0.0.1:8080` |
| `com.legal.platform` | Gateway, queue, governor, MCP | `0.0.0.0:8765` |
| `com.legal.prometheus` | Scrape platform + llama-server metrics | `127.0.0.1:9090` |
| `com.legal.grafana` | Dashboard from `grafana-dashboard.json` | `127.0.0.1:3000` |

Every plist sets `KeepAlive`, `ThrottleInterval`, and log paths under `/var/log/legal-platform/`.

```bash
sudo ./deploy/mac-studio-128g/install.sh
sudo ./deploy/mac-studio-128g/uninstall.sh
```

Install copies the repo to `/opt/legal-platform`. Replace development bearer tokens before colleagues connect.

## Queue behaviour

- Jobs persist in SQLite. Restart recovery runs **after** handlers are registered and requeues `running` / leased jobs idempotently.
- Workers hold a lease and heartbeat. Expired leases requeue until `max_attempts`, then move to `dead_letter`.
- Admission looks at whole-machine reservations (resident servers + platform + in-flight jobs), not just the gateway process RSS. If the reservation does not fit, the job stays `queued`.
- Waiting jobs block on a condition with backoff. They do not spin on a 50 ms re-enqueue loop.
- Interactive work is scheduled before batch work, with per-user round-robin, per-user concurrency, and per-user queue quotas.
- A busy model slot requeues the job. Clients see `queued`, `position`, `ETA`, `running`, `done`, or `failed` from CLI and MCP.
- A full queue returns HTTP 429 with an explicit body. Jobs are never dropped silently.
- SIGTERM / process shutdown drains in-flight work, then writes remaining `running` jobs back to `queued`.

Client status:

```bash
python -m src.cli --server http://<mac-studio-ip>:8765 --token "$LEGAL_TOKEN" jobs status "$JOB_ID"
```

MCP tools: `jobs.submit`, `jobs.status`, `jobs.result`, `jobs.cancel`.

## Adding a capability without reinventing the wheel

Register a `BaseCapability` and declare the scheduling contract on `CapabilitySpec`:

```python
CapabilitySpec(
    capability_id="translation",
    version="0.1.0",
    title="Safe translation",
    description="EN↔ZH translation on llm:en-translate.",
    memory_budget_gb=1.5,
    concurrency=2,
    priority="interactive",  # or "batch"
    model_slots=("llm:en-translate",),
    audit_fields=("user_id", "capability_id", "status", "latency_ms", "model"),
    mcp_tools=(...),
    http_routes=(...),
)
```

Then add the same capability id to the active memory profile JSON (`memory_gb`, `models`, `concurrency`, `priority`). The registry wires HTTP/MCP/CLI. The queue enforces memory, fairness, retries, and audit. Handlers must not write document text into audit records.

Required audit events for queued work: `job_submit`, `job_start`, `job_finish`, `job_fail`, `job_cancel`. Fields: user id, capability, duration, model, status. No document content.

## What still needs the real Mac

- Wired-limit and jetsam behaviour under BF16 peak.
- Metal `llama-server` continuous batching throughput for 20–30 clients.
- `memory_pressure` / `vm_stat` calibration against the 88 GB admit ceiling.
- launchd restart throttling after a real model crash.
- Grafana on the Mac after Prometheus has scraped live `/metrics`.
