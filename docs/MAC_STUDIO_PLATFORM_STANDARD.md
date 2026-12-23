# Mac Studio Intranet AI Platform Standard

This Mac Studio (Apple Silicon, 128GB unified memory) is the legal department's **extensible intranet AI capability platform** for 20–30 colleagues. Redaction is **Reference Capability #1**. Future capabilities — contract review, litigation tools, patent tools, translation, ASR, RAG, skill/agent invocation — must plug into the same core instead of reinventing auth, isolation, model loading, queues, audit, MCP, or go-live gates.

## 1. Topology

- One Mac Studio on the company intranet hosts the shared gateway on port `8765`.
- Colleagues use a thin CLI or MCP from their own laptops. Heavy models stay on the Mac Studio.
- No document text leaves the intranet. The local LLM adapter binds to `127.0.0.1` only.
- Default production LLM profile is **8B**, with an optional **14B** accuracy profile. **32B is not a default** on this co-hosted box.

## 2. Platform core vs capability plugins

### Shared platform core (`src/platform/`)

| Component | Responsibility |
| --- | --- |
| Capability registry & plugin contract | `BaseCapability` / `CapabilitySpec` declare metadata, MCP tools, HTTP routes, CLI commands, model slots, and eval-gate hooks. Registration auto-wires the gateway, MCP server, and CLI. |
| Auth, isolation, encrypted storage | Per-user bearer tokens. Workspaces live under `users/{user_id}/workspaces/{workspace_id}/`. Cross-user path access is denied. |
| Shared model runtime router | Logical slots, one loaded copy of each weight set, concurrency semaphores. |
| Job queue & audit | Bounded workers for 20–30 colleagues. Audit records contain user, time, capability, engine, and counts — never raw PII. |
| Evaluation harness | Every capability returns PASS/FAIL gates plus a JSON report before go-live. |

### Capability plugin contract

A capability implements `BaseCapability`:

- `spec()` → `CapabilitySpec` with `capability_id`, `version`, MCP tools, HTTP routes, CLI commands, and `ModelProfile` slot ids.
- `startup(runtime)` / `shutdown()` for optional warm-up.
- `eval_gates(context)` → `EvalGateResult` with `PASS` or `FAIL`.

Capabilities request models only through logical slots:

- `llm:instruct-shared`
- `ner:legal-zh-en`
- `ocr:default`
- `asr:default`
- `rag:embedding`
- `rag:reranker`
- `rag:vectordb`

### Naming and versioning

- Capability ids are lowercase kebab or single tokens: `redaction`, `example_echo`, `translation`.
- Versions are semver strings on `CapabilitySpec.version`.
- MCP tool names are stable verbs: `detect_entities`, `redact_text`. Do not prefix tools with the capability id unless two capabilities would otherwise collide.
- HTTP routes live under `/v1/{capability}/...`.

## 3. Registering a second capability in under 50 lines

`src/capabilities/example_echo/capability.py` is the skeleton. The glue is:

```python
class ExampleEchoCapability(BaseCapability):
    def spec(self) -> CapabilitySpec:
        return CapabilitySpec(
            capability_id="example_echo",
            version="0.1.0",
            title="Example Echo",
            description="Skeleton capability showing registry glue only.",
            mcp_tools=(McpToolSpec("echo_ping", "Ping", {"type": "object"}, echo_ping),),
            http_routes=(HttpRoute("POST", "/v1/example/echo", echo_http),),
            cli_commands=(CliCommand("echo", "Example capability ping", echo_ping),),
        )
```

`tests/platform/test_multi_capability_registration.py` asserts that both `redaction` and `example_echo` appear on the shared gateway and MCP `tools/list`.

## 4. Model selection and 128GB capacity budget

The box co-hosts redaction, OCR, translation, ASR, RAG, and skill invocation. The shared instruct model is therefore right-sized.

| Profile | Models | Role |
| --- | --- | --- |
| `balanced-8b` | Qwen3-8B / Qwen2.5-7B-Instruct Q4_K_M or Q5_K_M | **Default production.** Fastest throughput for 20–30 users. ~6–8 GB weights plus KV cache. |
| `high-accuracy-14b` | Qwen3-14B / Qwen2.5-14B-Instruct Q4_K_M | Higher bilingual legal precision. ~9–10 GB weights plus KV cache. Still leaves headroom. |
| `ci-3b` | Qwen2.5-3B-Instruct Q4_K_M | Linux CPU verification VMs only. |

Launch files: `deploy/mac-studio-128g/`.

### Unified memory budget (steady-state + peak)

| Line item | GB |
| --- | ---: |
| macOS overhead | 8.0 |
| Shared 8B LLM weights + KV | 14.5 |
| Shared 14B LLM weights + KV (accuracy profile) | 19.5 |
| Non-LLM NER (`ner:legal-zh-en`) | 4.0 |
| OCR (`ocr:default`) | 2.0 |
| ASR (`asr:default`) | 4.0 |
| RAG embedding | 2.5 |
| RAG reranker | 2.5 |
| RAG vector store | 6.0 |
| API / MCP workers | 4.0 |
| Concurrency KV-cache headroom | 8.0 |
| Future skills reserve | 10.0 |
| **Total, balanced-8b** | **66.0** |
| **Total, high-accuracy-14b** | **71.0** |

Both production totals sit inside the **65–75 GB** envelope and well below 128 GB. A 32B Q4 model (~20 GB weights plus a much larger KV cache under concurrency) would push the co-hosted peak through that envelope and is rejected as a default.

### Model-sharing rules

1. Load each weight set once through `ModelRuntimeRouter.request_slot`.
2. Translation, RAG generation, skill invocation, and redaction reuse `llm:instruct-shared`.
3. Do not start a second Ollama/llama.cpp/MLX copy for a new capability.
4. OCR and ASR have their own slots; they never load the instruct LLM.
5. RAG embedding and reranker are separate slots from the generative LLM.
6. Concurrency is governed by slot semaphores, not by unbounded threads.

## 5. Security and zero-PII logging

- Authenticate every HTTP and MCP call except `/health`.
- Isolate files and mappings by user and workspace.
- Encrypt mapping tables and workspace sidecars. Passwords are never written to disk.
- Audit logs record counts and identifiers only. The logger scrubs emails, phones, national IDs, and long tokens, and refuses a record that still matches those patterns.
- MCP and HTTP responses may return document text to the authenticated owner. Logs must not.

## 6. Mandatory evaluation and zero-hallucination gates

Every capability must pass the shared harness before go-live. Redaction additionally requires:

| Gate | Threshold |
| --- | --- |
| `H1_phantom_span_rate` after guardrails | 0.00% |
| `H2_text_mutation_rate` | 0.00% |
| `H5_false_coreference_rate` | 0.00% |
| Local-LLM / fused engine F1 | strictly higher than the non-LLM engine on the same ZH+EN+bilingual suite |
| Residual leakage of confirmed entities | 0 |
| Restore | 100% on reversible formats |
| 20–30 concurrent clients | no cross-user leakage, no queue deadlock |

Local-LLM architectural rules:

1. The model never rewrites document text. It only emits structured mentions.
2. Every quote must match the source verbatim (H1). Invented quotes are hard-dropped.
3. Characters outside confirmed spans stay identical (H2).
4. Checksum/format validators own structured identifiers. Statutes, role labels, courts, and boilerplate stay protected (H3/H4).
5. Alias merges need a definition pattern or strong lexical containment (H5).

## 7. Anti-patterns / mistakes to avoid

- Do not let a capability load its own copy of the 8B/14B LLM.
- Do not default the co-hosted Mac Studio to a 32B model.
- Do not log raw document text, names, accounts, or mapping contents.
- Do not share one workspace directory across users.
- Do not let an LLM emit redacted prose; replace by character offsets only.
- Do not accept an LLM quote that is not a verbatim source span.
- Do not merge `张伟` and `张明`, or two companies, without definitional evidence.
- Do not skip the shared eval harness because a unit test passed.
- Do not bind the model server to a public interface.
- Do not put colleague laptops in the inference path.

## 8. Colleague access

See `deploy/mac-studio-128g/mcp-clients.md`. Gateway: `http://<mac-studio-ip>:8765`. CLI:

```bash
python -m src.cli --server http://<mac-studio-ip>:8765 --token "$LEGAL_TOKEN" detect ./contract.txt --engine hybrid
```
