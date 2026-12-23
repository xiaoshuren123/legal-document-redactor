# Go-Live Evaluation and Deployment Report

This report records the unified Non-LLM / Local-LLM evaluation on the verification VM and the Mac Studio 128GB deployment plan. Redaction is Reference Capability #1 on the intranet platform described in [`MAC_STUDIO_PLATFORM_STANDARD.md`](MAC_STUDIO_PLATFORM_STANDARD.md).

## What was verified

- Real GLiNER + RoBERTa-CLUENER weights for the Non-LLM engine.
- Real `Qwen2.5-3B-Instruct` Q4_K_M GGUF via llama.cpp for the Local-LLM engine (`ci-3b` profile).
- The same hard ZH + EN + bilingual + negative-control corpus for both engines.
- DOCX, XLSX, digital PDF, and scanned PDF format checks.
- 24 concurrent intranet clients against HTTP + MCP, with per-user isolation.
- Full pytest: **516 passed**.
- Real TAB official `test` split: 127 unique ECHR documents, `non_llm` only. No tuning on TAB test.
- Chinese/bilingual corpus: 108 documents, `dev/` 40 and locked `blind_test/` 68. Rules were tuned only on `dev`.
- `local_llm` and `hybrid` smoke runs on a dev document, plus the `scanned_pdf_redact` workflow test.

The verification VM is Linux CPU, not a Mac Studio. Production slots are `llm:zh-core` (`Qwen3.5-9B`) and `llm:en-translate` (`Gemma 4 12B`). CI used the shared `Qwen2.5-3B` GGUF for both slots. A 32B default is rejected because the box also hosts OCR, translation, ASR, RAG, and skill invocation.

## Public TAB and locked Chinese blind results

These numbers are unvarnished. TAB is an anonymization corpus, not a legal-redaction gold set: many `DIRECT`/`QUASI` mentions are dates, codes, and quasi-identifiers that this engine does not treat as mandatory masks. Leakage is `1 - Recall`.

| Dataset | Engine | Docs | Precision | Recall | F1 | Leakage | Over-redaction |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TAB EN test | `non_llm` | 127 | 0.120 | 0.238 | 0.150 | **0.762** | **0.496** |
| ZH dev | `non_llm` | 40 | 0.794 | 1.000 | 0.885 | 0.000 | 0.000 |
| ZH blind_test | `non_llm` | 68 | 0.793 | 1.000 | 0.884 | 0.000 | 0.000 |
| Bilingual blind | `non_llm` | 14 | 0.720 | 1.000 | 0.837 | 0.000 | 0.000 |
| Negative control | `non_llm` | 1 | 1.000 | 1.000 | 1.000 | 0.000 | 0.000 |
| ZH dev smoke | `local_llm` | 1 | 0.684 | 1.000 | 0.813 | 0.000 | 0.000 |
| ZH dev smoke | `hybrid` | 1 | 0.684 | 1.000 | 0.813 | 0.000 | 0.000 |

TAB post-guardrail H1 = 0.00%, H2 = 0.00%, H3/over-redaction = 49.6%, H4 = 17.0%, H5 = 5.5%. The Chinese locked blind set kept H1/H2/H3/H4 at 0.00%; H5 was 16.2% because alias clustering sometimes joined a Chinese short name with an English acronym cluster. CUAD fetcher saved 30 commercial-contract samples for later adapter work.

The earlier self-built hard suite remains in the sections below. It is useful for regression, but it is not a substitute for TAB or the locked Chinese blind split.

## Head-to-head recognition

Exact-span matching after light canonicalization of punctuation and `Esq.` suffixes.

| Slice | Non-LLM F1 | Local-LLM F1 | Non-LLM Recall | Local-LLM Recall |
| --- | ---: | ---: | ---: | ---: |
| Overall | 0.9474 | **0.9948** | 0.9375 | **1.0000** |
| Chinese | 0.9495 | **1.0000** | 0.9400 | **1.0000** |
| English | 0.9565 | **0.9859** | 0.9429 | **1.0000** |
| Bilingual | 0.9091 | **1.0000** | 0.9091 | **1.0000** |
| Negative control | 1.0000 | 1.0000 | 1.0000 | 1.0000 |

Local-LLM recall is 1.00 on this suite. The fused Local-LLM path recovered truncated Chinese names, full case numbers, partnership suffixes, counsel names, and address tails that the Non-LLM path left incomplete.

## Hallucination scorecard

| Metric | Non-LLM | Local-LLM | Gate |
| --- | ---: | ---: | --- |
| H1 phantom span rate, raw | 0.00% | 7.69% | report only |
| H1 phantom span rate, post-guardrail | **0.00%** | **0.00%** | 0.00% |
| H2 text mutation rate | **0.00%** | **0.00%** | 0.00% |
| H3 over-redaction rate | **0.00%** | **0.00%** | protected spans kept |
| H4 category mismatch rate | 7.20% | 5.51% | report |
| H5 false coreference rate | **0.00%** | **0.00%** | 0.00% |

The Local-LLM proposed some non-verbatim or ungrounded quotes. The H1 gate dropped them before replacement. Post-guardrail phantom rate is 0.00%.

## Format, restore, leakage, runtime

| Check | Non-LLM | Local-LLM |
| --- | --- | --- |
| Residual leakage of confirmed entities | 0 | 0 |
| Strict restore on TXT corpus | 100% | 100% |
| DOCX / XLSX / digital PDF | pass, no PDF text-layer leak | pass, no PDF text-layer leak |
| Scanned PDF | redaction completed; pixel restore is not a strict text round trip | same |
| Mean detection latency / doc | 1.06 s | 96.28 s on this 4-vCPU CPU VM |
| Peak RSS | included in process peak 6883.8 MB | same process peak |

Mac Studio Metal / MLX / Ollama profiles are expected to be substantially faster than this CPU 3B verification run. Colleague laptops do not load models.

## Concurrency

24 concurrent clients called `/health`, `/v1/redaction/detect`, MCP `tools/list`, and workspace status.

| Metric | Result |
| --- | --- |
| Clients completed | 24 / 24 |
| Errors | 0 |
| Cross-user leakage | none |
| Required MCP tools present | yes |
| Mean client latency | 11.84 s |
| Max client latency | 12.23 s |

Audit log lines from the load test contained no raw emails, markers, or person names.

## Go-live gates

| Gate | Verdict |
| --- | --- |
| H1 post-guardrail = 0.00% | PASS |
| H2 text mutation = 0.00% | PASS |
| H5 false coreference = 0.00% | PASS |
| Local-LLM F1 > Non-LLM F1 | PASS (0.9948 > 0.9474) |
| Residual leakage = 0 | PASS |
| Restore success | PASS |
| Negative-control protected spans | PASS |
| Format suite | PASS |
| 24-client isolation | PASS |
| **Overall** | **PASS** |

## Remaining gaps

- This VM verified the `ci-3b` profile. Mac Studio go-live should run `deploy/mac-studio-128g/run-mac-eval.sh` and choose BF16, Q8_0, or Q4_K_M only after hardware and recall-parity gates. The Linux dry-run left the quantization choice pending.
- TAB leakage remains high. The Non-LLM engine is not yet a TAB-grade anonymizer.
- Local-LLM CPU latency on 3B is high for interactive use. The Mac Studio shared 8B/14B slot is the production path.
- H4 category mismatch is not yet zero. Guardrails correct checksum-owned identifiers; some semantic categories still differ from gold labels.
- Scanned PDF restore is irreversible pixel redaction, not a strict text-layer round trip.
- Hybrid engine numbers were not required for the outperform gate after Local-LLM already exceeded Non-LLM.
- ASR, translation, RAG, and skill invocation are reserved as platform slots; they are not implemented as capabilities in this change.

## Mac Studio 128GB deployment

1. Install the repo, Python venv, and `requirements.txt`.
2. Choose a profile:
   - Default: `deploy/mac-studio-128g/balanced-8b.env` with Qwen3-8B / Qwen2.5-7B Q4_K_M or Q5_K_M.
   - Accuracy: `deploy/mac-studio-128g/high-accuracy-14b.env` with Qwen3-14B / Qwen2.5-14B Q4_K_M.
3. Start the local model server on localhost only:
   - `deploy/mac-studio-128g/ollama-balanced-8b.sh`, or
   - `deploy/mac-studio-128g/llamacpp-metal-8b.sh`, or
   - `deploy/mac-studio-128g/mlx-8b.sh`.
4. Start the gateway: `deploy/mac-studio-128g/start-balanced-8b.sh` on port `8765`.
5. Issue one bearer token per colleague. Do not reuse the development tokens.
6. Point Cursor / Claude Desktop / Codex at the intranet MCP URL using [`deploy/mac-studio-128g/mcp-clients.md`](../deploy/mac-studio-128g/mcp-clients.md).
7. Colleague CLI:

```bash
python -m src.cli --server http://<mac-studio-ip>:8765 --token "$LEGAL_TOKEN" detect ./contract.txt --engine hybrid
python -m src.cli --server http://<mac-studio-ip>:8765 --token "$LEGAL_TOKEN" redact ./contract.txt --output ./contract.redacted.txt --mapping ./contract.mapping.json --password '...'
```

Memory budget for co-hosted services stays inside 66 GB (`balanced-8b`) or 71 GB (`high-accuracy-14b`), below the 65–75 GB planning envelope and well below 128 GB. Capabilities must request `llm:instruct-shared`, `ner:legal-zh-en`, and `ocr:default` from the shared router.

## Reproduce

```bash
python -m pytest
python -m eval_suite.fetch_tab
python -m eval_suite.build_zh_corpus
PYTHONPATH=. python -m eval_suite.run_public_benchmark
PYTHONPATH=. python eval_suite/run_eval.py
python -m src.cli serve --host 127.0.0.1 --port 8765
PYTHONPATH=. python eval_suite/load_test.py
```

Machine-readable results from this run were written to `eval_suite/output/eval_results.json` and `eval_suite/output/load_test.json`.
