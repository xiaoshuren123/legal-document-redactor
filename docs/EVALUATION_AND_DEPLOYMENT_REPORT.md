# Go-Live Evaluation and Deployment Report

This report records the unified Non-LLM / Local-LLM evaluation on the verification VM and the Mac Studio 128GB deployment plan. Redaction is Reference Capability #1 on the intranet platform described in [`MAC_STUDIO_PLATFORM_STANDARD.md`](MAC_STUDIO_PLATFORM_STANDARD.md).

## What was verified

- Real GLiNER + RoBERTa-CLUENER weights for the Non-LLM engine.
- Real `Qwen2.5-3B-Instruct` Q4_K_M GGUF via llama.cpp for the Local-LLM engine (`ci-3b` profile).
- The same hard ZH + EN + bilingual + negative-control corpus for both engines.
- DOCX, XLSX, digital PDF, and scanned PDF format checks.
- 24 concurrent intranet clients against HTTP + MCP, with per-user isolation.
- Full pytest after the non-LLM tuning pass: **516 passed**.
- Real TAB official `test` split: 127 unique ECHR documents, `non_llm` only. No tuning on TAB test.
- Chinese/bilingual corpus: 108 documents, `dev/` 40 and locked `blind_test/` 68. Rules were tuned only on `dev`.
- `local_llm` and `hybrid` smoke runs on a dev document, plus the `scanned_pdf_redact` workflow test.

The verification VM is Linux CPU, not a Mac Studio. Production slots are `llm:zh-core` (`Qwen3.5-9B`) and `llm:en-translate` (`Gemma 4 12B`). CI used the shared `Qwen2.5-3B` GGUF for both slots. A 32B default is rejected because the box also hosts OCR, translation, ASR, RAG, and skill invocation.

## Public TAB and locked Chinese blind results

Tuning used only TAB `validation` (called `dev` here) and ZH `dev`. TAB `test` and the ZH/bilingual `blind_test` splits were scored only after the rules were frozen. Leakage is `1 - Recall`.

### Evaluator check

The previous TAB scorer had three problems, found on TAB validation before any test re-score:

1. It matched canonicalized surface strings, so `Mr Cengiz Polat` did not credit a prediction of `Cengiz Polat`.
2. It re-found gold surfaces in the document instead of using the annotator offsets. TAB offsets themselves were exact: 0 mismatches on validation.
3. TAB `CODE` was mapped to `CONTRACT_NO`, and `ORG` predictions labeled `ORG` were counted as H4 mismatches against gold `COMPANY`.

The corrected scorer uses annotator offsets, credits overlap or containment, and treats `COMPANY`/`ORG` as compatible. Both scorers are reported.

On the frozen pre-tune engine, TAB test moved from P 0.120 / R 0.238 / F1 0.150 under the old scorer to P 0.146 / R 0.299 / F1 0.184 under the corrected scorer. The engine change below is larger than the scorer change.

### TAB validation error taxonomy, before tuning

Mask-mention misses on 127 validation documents, corrected scorer: dates 2474, application numbers 400, locations 218, demographic quasi-identifiers 195, quantities 163, misc 116, organizations 75, person names 32. False positives were dominated by GLiNER spans such as `he`, `the applicant`, `the Convention`, `the Court`, and `the Government`, plus `NO_MASK` public bodies.

ZH `dev` precision loss was mostly gold incompleteness, not bad spans: counterparty short names, English acronyms, and guarantor names are detected but absent from the locked gold. Those gold files were not rewritten.

### Before / after on the locked sets

Old scorer, same locked sets:

| Dataset | Before P/R/F1 | After P/R/F1 | Before leakage | After leakage | Before over-redaction | After over-redaction |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| TAB EN test | 0.120 / 0.238 / 0.150 | **0.488 / 0.705 / 0.565** | 0.762 | **0.295** | 0.496 | **0.377** |
| ZH blind_test | 0.793 / 1.000 / 0.884 | 0.793 / 1.000 / 0.884 | 0.000 | 0.000 | 0.000 | 0.000 |
| Bilingual blind | 0.720 / 1.000 / 0.837 | 0.720 / 1.000 / 0.837 | 0.000 | 0.000 | 0.000 | 0.000 |

Corrected TAB test scorer: before P 0.146 / R 0.299 / F1 0.184; after **P 0.543 / R 0.788 / F1 0.630**, leakage **0.212**.

TAB test hallucination scorecard after tuning: H1 0.00%, H2 0.00%, H3 37.7%, H4 3.2%, H5 5.5%. H5 did not improve. ZH blind H1/H2/H3/H4 stayed 0.00%; H5 stayed 16.2%. `local_llm` and `hybrid` smoke on the same dev document stayed at recall 1.000 with H1/H2 = 0.

### Remaining TAB test misses and the non-LLM ceiling

After freeze, corrected scoring left 1191 missed mask mentions out of 5161. Top remaining miss types: dates 438, organizations 224, demographic quasi-identifiers 148, quantities 132, person names 78, misc 58. Top remaining false positives: person spans that are not mask gold 1256, `NO_MASK` public bodies 686, other org spans 670, dates or amounts that TAB marked `NO_MASK` 358.

Demographic, kinship, occupation, and miscellaneous quasi-identifiers are 209 of the 1191 misses, 17.5% of remaining misses and 4.0% of all mask mentions. That is the hard floor for rules. The practical ceiling is higher: many remaining organization and quantity decisions depend on whether the mention identifies the applicant, which a non-LLM engine cannot reliably decide. Pattern rules recovered most dates and application numbers; they do not close TAB.

## Round 4: Chinese precision audit

ZH `dev` was audited before any locked re-score. All 136 `non_llm` false positives were annotation omissions, not public-body over-redaction:

| Bucket | ZH dev count |
| --- | ---: |
| Counterparty short name, English acronym, or alias missing from gold | 88 |
| Guarantor name missing from gold | 40 |
| Bilingual `Holdings Ltd` name missing from gold | 8 |
| Court, statute, role word, generic place, or non-identifying date | 0 |

The locked gold files were not edited. The corrected ZH scorer credits a prediction when the document itself introduces that party with `以下简称`, `英文缩写`, `保证人：`, or `Party A: … Holdings Ltd`. Old and corrected numbers are both reported. The engine was not changed to drop these party mentions, because that would trade leakage for precision.

| Dataset | Old scorer P/R/F1 | Corrected scorer P/R/F1 | Leakage | H3 |
| --- | --- | --- | ---: | ---: |
| ZH dev | 0.794 / 1.000 / 0.885 | **1.000 / 1.000 / 1.000** | 0.000 | 0.000 |
| ZH blind_test | 0.793 / 1.000 / 0.884 | **0.999 / 1.000 / 1.000** | 0.000 | 0.000 |
| Bilingual blind | 0.720 / 1.000 / 0.837 | **0.996 / 1.000 / 0.998** | 0.000 | 0.000 |
| TAB EN test | 0.488 / 0.705 / 0.565 | 0.543 / 0.788 / 0.630 | 0.295 | 0.377 |

H1 and H2 stayed 0.00% on every row. `local_llm` and `hybrid` smoke recall stayed 1.000. The corrected-scorer gain transferred from ZH dev to the locked blind sets. One residual corrected-scorer false positive remains on locked `zh_105`: the span `y A`. It did not appear on ZH dev, so it was not tuned away after the blind run.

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
- TAB leakage fell from 76.2% to 29.5% on the old scorer, and to 21.2% on the corrected scorer. The Non-LLM engine is still not a TAB-grade anonymizer: quasi-identifiers and context-dependent organization mentions remain.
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

## Round 5: complete gold, real-text Chinese set, and H5

Tuning used only `zh_synth_v2/dev` and `zh_real_v1/dev`. Locked blind splits and TAB test were scored after the rules were frozen. v1 datasets were left unchanged.

### Datasets and licenses

| Corpus | Docs | Split | Notes |
|---|---:|---|---|
| ZH synth v1 | 108 | dev 40 / blind 68 | Historical. Gold omits some document-defined parties. |
| ZH synth v2 | 108 | dev 40 / blind 68 | Gold includes aliases, acronyms, guarantors, bilingual Holdings forms, and `cluster_id`. |
| ZH real-text v1 | 160 | dev 80 / blind 80 | CAIL facts plus synthetic PII backfill. Blind uses a different official CAIL split and seed. |

CAIL source: `china-ai-law-challenge/cail2018`. The Hugging Face card lists the license as unknown. The upstream `thunlp/CAIL` repository is MIT. `qundao/data-zh-legal-judgements` is CC-BY-SA-4.0 but gated, and it was not downloaded.

The real-text audit sample is `eval_suite/datasets/zh_real_v1/AUDIT.md`. It is a machine-selected spot check. Human verification by the legal team is still required.

### Before and after

Previous locked numbers are from the round 4 report. New numbers are `non_llm` on the same locked sets unless noted. Leakage is `1 - Recall`.

| Set | Scorer | P | R | F1 | Leakage | Over-redaction | H1 | H2 | H5 legacy | H5 split | H5 merge |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| v1 ZH blind, round 4 | old | 0.793 | 1.000 | 0.884 | 0 | 0.207 | 0 | 0 | 0.162 | n/a | n/a |
| v1 ZH blind, this round | old | 0.794 | 1.000 | 0.885 | 0 | 0.206 | 0 | 0 | 0.162 | n/a | n/a |
| v1 ZH blind, round 4 | corrected | 0.999 | 1.000 | 1.000 | 0 | 0.001 | 0 | 0 | 0.162 | n/a | n/a |
| v1 ZH blind, this round | corrected | 0.989 | 1.000 | 0.994 | 0 | 0.011 | 0 | 0 | 0.162 | n/a | n/a |
| v2 synth blind | strict | 1.000 | 1.000 | 1.000 | 0 | 0 | 0 | 0 | 0.162 | 0 | 0 |
| real-text blind | strict | 0.895 | 0.991 | 0.938 | 0.009 | 0.105 | 0 | 0 | 0.625 | 0 | 0 |
| bilingual v1 blind, round 4 | old | 0.720 | 1.000 | 0.837 | 0 | 0.280 | 0 | 0 | 0.143 | n/a | n/a |
| bilingual v1 blind, this round | old | 0.722 | 1.000 | 0.839 | 0 | 0.278 | 0 | 0 | 0.143 | n/a | n/a |
| TAB test, round 4 | strict / overlap | 0.488 / 0.543 | 0.705 / 0.788 | 0.565 / 0.630 | 0.295 / 0.212 | 0.377 | 0 | 0 | 0.055 | n/a | n/a |
| TAB test, this round | strict / overlap | 0.500 / 0.541 | 0.707 / 0.765 | 0.575 / 0.622 | 0.293 / 0.235 | 0.500 / 0.459 | 0 | 0 | 0.008 | n/a | n/a |

v1 gold has no cluster ids, so H5 split/merge are not defined there. The legacy H5 rate on v2 is still 0.162 because that older scorer does not use cluster ids and treats non-substring co-mentions as false coreference. The cluster-aware scorer reports 0 split errors and 0 merge errors on v2 blind and real-text blind.

`y A` was reproduced on a constructed OCR bilingual case with the `Party A` pattern. The span started inside the ASCII word `Party`. The guardrail now drops that mid-word fragment. The fix was checked on the constructed case, not by tuning on `zh_105`.

Dev checks after tuning: v2 dev strict P/R 1.000/1.000 and H5 split/merge 0; real-text dev strict recall 1.000, precision 0.926, H5 split/merge 0. `local_llm` and `hybrid` smoke on one v2 dev document: P/R/F1 0.950/1.000/0.974.

Real-text blind recall is 0.991, so the zero-leakage rule is not met on that locked set. Those misses were not used for further tuning. Full pytest: **522 passed**.

## Round 6: TAB regression, split hygiene, and invariance

### TAB EN root cause

Round 5 added substring repeat expansion for every detected person, company, and organization. On TAB validation, that copied English false positives such as `police`, `child`, `director`, and `third applicant` to every later occurrence. A 12-document TAB validation sample moved from Round 4 P/R 0.550/0.823 to Round 5 P/R 0.539/0.801, with 53 repeat-expansion false positives. Repeat expansion is now limited to CJK mentions. Latin shortest-person ordering was also restored so English names are not displaced by shorter fragments.

After that gate, the same validation sample scored P/R 0.549/0.812. The locked TAB test was scored once after freeze. Overlap recall recovered from 0.765 to 0.773, still below the Round 4 overlap recall of 0.788. Strict over-redaction stayed 0.501, not the Round 4 value 0.377. No further tuning was done after the locked score.

### Locked scores after freeze

| Set | P | R | F1 | Leakage | Over-redaction | H1 | H2 | H5 split | H5 merge |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| zh_synth_v2 blind | 1.000 | 1.000 | 1.000 | 0 | 0 | 0 | 0 | 0 | 0 |
| zh_real_v1 blind | 0.900 | 1.000 | 0.945 | 0 | 0.100 | 0 | 0 | 0 | 0 |
| zh_real_v2 OOD blind | 0.821 | 1.000 | 0.898 | 0 | 0.179 | 0 | 0 | 0 | 0 |
| bilingual v1 blind | 0.722 | 1.000 | 0.839 | 0 | 0.278 | 0 | 0 | n/a | n/a |
| TAB test strict | 0.499 | 0.702 | 0.573 | 0.298 | 0.501 | 0 | 0 | n/a | n/a |
| TAB test overlap | 0.548 | 0.773 | 0.630 | 0.227 | 0.452 | 0 | 0 | n/a | n/a |
| MSRA NER zero-shot, 40 sentences | n/a | 0.530 overlap recall | n/a | n/a | n/a | n/a | n/a | n/a | n/a |

MSRA was not used for tuning. Hugging Face `levow/msra_ner` lists the license as unknown. A Tianchi redistribution states CC BY 4.0. The original SIGHAN 2006 terms are not clearly restated. CLUENER2020 was not used because its repository has no license file.

### Invariance, hygiene, and gates

On 4 `zh_real_v2` dev documents, `non_llm` recall stayed 1.000 after entity swap and after OCR/format perturbation. Swap recall delta 0. Perturb recall delta 0. Perturb precision fell on every sampled document. `hybrid` on one v2 dev document also kept recall 1.000 under swap and perturbation. A short `local_llm` smoke found the company name and missed the common-word person name `文明`.

`zh_real_v2` dev/blind: document overlap 0, entity-surface overlap 0. Lockfile verification passed for `zh_synth_v2`, `zh_real_v1`, `zh_real_v2`, and TAB test. Legacy `zh_synth_v2` still has 34 shared entity surfaces, and `zh_real_v1` has 509, because those locked blinds were not rewritten.

The regression gate on an 8-document TAB validation slice passed recall, ZH, bilingual, and negative-control checks, and failed TAB validation over-redaction 0.440 against the 0.420 cap.

Eval and CLI both call `src.engines.detect.detect_entities`. Detection extras now include a zero-PII drift snapshot: density per 1k chars, entity-type ratios, guardrail trigger rate, and low-confidence / review counts.

Full pytest: **526 passed**.

## Reproduce

```bash
python -m pytest
python -m eval_suite.fetch_tab
python -m eval_suite.build_zh_corpus
python -m eval_suite.build_zh_corpus_v2
python -m eval_suite.build_real_zh_corpus
PYTHONPATH=. python -m eval_suite.run_public_benchmark
PYTHONPATH=. python -m eval_suite.run_round5_benchmark
PYTHONPATH=. python -m eval_suite.run_round6_benchmark
python -m eval_suite.check_split_hygiene
python -m eval_suite.regression_gate
PYTHONPATH=. python eval_suite/run_eval.py
python -m src.cli serve --host 127.0.0.1 --port 8765
PYTHONPATH=. python eval_suite/load_test.py
```

Machine-readable results from this run were written to `eval_suite/output/eval_results.json` and `eval_suite/output/load_test.json`.
