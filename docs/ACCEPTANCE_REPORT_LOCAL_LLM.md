# Track B Acceptance Report: Lightweight Local-LLM Architecture

This report records the Track B refactor of Legal Document Redactor: a local, offline legal-document redaction workbench for Chinese, English, and bilingual files. Detection uses deterministic legal rules fused with a lightweight local LLM. The model only proposes structured spans. Every accepted span is grounded back to original character offsets before review, replacement, or restore.

The comparison baseline is the public Huayu Yuandian redaction tool (华宇元典公开版脱敏工具): rule engine plus semantic NER, review, placeholder/mask/blackout replacement, batch dictionaries, and restore. Track B implements that capability bar locally, without uploading document content.

## Setup

Python 3.12+ is required. This acceptance run used Python 3.12.3 on a 4-vCPU Linux VM.

```bash
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m spacy download en_core_web_sm
python -m spacy download zh_core_web_sm
python -m spacy download ja_core_news_sm
python -m spacy download ko_core_news_sm

mkdir -p models
curl -L -o models/qwen2.5-3b-instruct-q4_k_m.gguf \
  https://huggingface.co/Qwen/Qwen2.5-3B-Instruct-GGUF/resolve/main/qwen2.5-3b-instruct-q4_k_m.gguf

export LEGAL_REDACTOR_GGUF=$PWD/models/qwen2.5-3b-instruct-q4_k_m.gguf
python -m pytest
python benchmarks/acceptance/build_corpus.py
PYTHONPATH=. python benchmarks/acceptance/run_benchmark.py
```

CLI and local web workbench:

```bash
python run_cli.py detect path/to/contract.txt
python run_cli.py redact path/to/contract.txt -o out.txt -m out.mapping.enc -p 'YourPassword'
python run_cli.py serve --host 127.0.0.1 --port 8765
python run_gui.py
```

Ollama or another localhost OpenAI-compatible server can replace llama.cpp:

```bash
export LEGAL_REDACTOR_LLM_BACKEND=ollama
export LEGAL_REDACTOR_OPENAI_BASE=http://127.0.0.1:11434
export LEGAL_REDACTOR_OPENAI_MODEL=qwen2.5:3b
```

The HTTP adapter refuses non-localhost hosts.

## Architecture

```
TXT / DOCX / XLSX / digital PDF / scanned PDF
        │
        ▼
 format loaders (layout blocks, comments, OCR boxes)
        │
        ▼
 rule engine  +  extra legal IDs  +  EN/ZH role triggers
        │
        ▼
 local LLM structured extraction
   chunk + overlap → JSON schema / retry → exact offset grounding
        │
        ▼
 alias coreference, whitelist / blacklist, provenance
        │
        ▼
 human or auto review → shared workspace aliases
        │
        ▼
 format-preserving export + PBKDF2 mapping + residual / PDF text-layer check
```

Design constraints that were kept:

- The local LLM never rewrites the document. It returns `{text, category}` mentions.
- Mentions that cannot be found verbatim in the source are dropped.
- Checksum and format identifiers stay rule-owned: national ID, USCC, bank card, phone, email, passport, SSN/EIN, case and contract numbers.
- The LLM is used for people, organizations, addresses, aliases, and bilingual party names.
- Document text is not sent to a cloud API.

## Model choice and quantization

| Item | Value |
| --- | --- |
| Model | Qwen2.5-3B-Instruct |
| Format | GGUF Q4_K_M |
| Runtime | llama-cpp-python, CPU, `n_ctx=2048`, temperature 0 |
| File size | 2.0 GiB (`2104932768` bytes) |
| Load time on this VM | 3.3 s |
| Peak RSS during benchmark | 4058.5 MiB |

Qwen2.5-3B-Instruct Q4_K_M was chosen because it follows a JSON extraction schema on bilingual legal text, runs on CPU without a GPU, and stays inside a lightweight local budget. The same adapter interface also accepts Ollama and other localhost OpenAI-compatible servers.

## Capability compared with the public Yuandian tool

| Capability | Track B result |
| --- | --- |
| Chinese + English legal documents | Implemented; bilingual contracts included in the benchmark |
| Rule engine for structured identifiers | Existing checksum rules plus SSN, EIN, passport, IBAN, Chinese and English case numbers |
| Semantic entities | Local Qwen2.5-3B extraction fused with rules |
| Party alias / abbreviation linking | `北京星河科技有限公司（以下简称‘星河科技’）` and `Acme Holdings Ltd. ("Acme")` |
| DOCX body, tables, headers/footers, footnotes | Existing strict DOCX workflow retained |
| DOCX comments and metadata scrubbing | Track B loader/export path |
| Native digital PDF redaction | PyMuPDF `add_redact_annot` + `apply_redactions`; text-layer leak check |
| Scanned PDF | Local RapidOCR / Tesseract with bounding-box redaction |
| XLSX / TXT | Existing strict workflows retained |
| Batch workspace and shared aliases | Same party keeps the same alias across files |
| Whitelist, blacklist, custom dictionary, presets | `ai_review`, `court_share`, `irreversible` |
| Review workbench | Local web UI on `127.0.0.1`, CLI, existing PySide6 GUI |
| Encrypted mapping | PBKDF2-HMAC-SHA256, 600,000 iterations |
| Restore | Strict restore for TXT/DOCX/XLSX; PDF restore reconstructs text from the mapping |

## Verification

Existing suite plus new Track B tests on this VM:

```
487 passed
```

The public suite previously reported 471 tests. This branch adds Track B unit and format tests and keeps the original GUI/strict-workflow tests passing. Two Linux-only gaps in the original suite were closed: PDF writing now finds a local CJK font, and DOC preflight tests mock Word availability the same way the existing “Word already running” test does.

## Benchmark

Corpus: `benchmarks/acceptance/` covering Chinese contracts and pleadings, English NDAs and judgments, a bilingual JV agreement, XLSX, digital PDF, and a scanned PDF. Gold labels are character-level sensitive values. Detection used the real GGUF model, not a mock.

### Overall

| Metric | Value |
| --- | --- |
| Precision | 1.0000 |
| Recall | 1.0000 |
| F1 | 1.0000 |
| True positives | 144 |
| False positives | 0 |
| False negatives | 0 |
| Residual leakage on confirmed entities | 0% (0 / 17 files) |
| Strict restore success | 17 / 17 |
| Alias consistency across workspace files | Pass (`北京星河科技有限公司` → `公司A` in both files) |
| Mean detection latency | 15.59 s / file |
| Latency range | 6.80 s – 30.67 s |
| Peak RSS | 4058.5 MiB |

### By language

| Slice | Precision | Recall | F1 | TP | FP | FN |
| --- | --- | --- | --- | --- | --- | --- |
| Chinese | 1.0000 | 1.0000 | 1.0000 | 66 | 0 | 0 |
| English | 1.0000 | 1.0000 | 1.0000 | 48 | 0 | 0 |
| Bilingual | 1.0000 | 1.0000 | 1.0000 | 30 | 0 | 0 |

### By category

| Category | Precision | Recall | F1 |
| --- | --- | --- | --- |
| PERSON | 1.00 | 1.00 | 1.00 |
| COMPANY | 1.00 | 1.00 | 1.00 |
| ID_CARD | 1.00 | 1.00 | 1.00 |
| PASSPORT | 1.00 | 1.00 | 1.00 |
| PHONE | 1.00 | 1.00 | 1.00 |
| EMAIL | 1.00 | 1.00 | 1.00 |
| BANK_CARD | 1.00 | 1.00 | 1.00 |
| USCC | 1.00 | 1.00 | 1.00 |
| ADDRESS | 1.00 | 1.00 | 1.00 |
| MONEY | 1.00 | 1.00 | 1.00 |
| CONTRACT_NO | 1.00 | 1.00 | 1.00 |
| CASE_NO | 1.00 | 1.00 | 1.00 |

A representative live extraction on `zh_contract.txt` found the rule identifiers and the local-LLM / alias spans `北京星河科技有限公司`, `星河科技`, `张明远`, `李慧敏`, and the registered address. Provenance is retained as `rule:*` versus `local-llm`.

## Format integrity and security checks

- TXT restore reproduced the original UTF-8 text.
- DOCX restore recovered party names after layout-preserving replacement.
- XLSX export kept the strict workbook workflow.
- Digital PDF redaction removed confirmed values from the extractable text layer.
- Scanned PDF OCR recovered `张明远`, `13800138000`, and `北京星河科技有限公司`, then redacted them.
- Residual scan after export found no confirmed original values.
- Mapping files remain password-derived and fail closed on a wrong password through the existing crypto module.

## Known boundaries

- The acceptance corpus is synthetic and public. Perfect scores measure this fixture set, not unseen client files.
- CPU inference of a 3B Q4 model is slower than a rules-only pass. Expect roughly 7–31 seconds per short legal file on 4 CPU threads.
- Natural-alias restore remains best-effort. Marked aliases are required for strict restore.
- Scanned-PDF pixel redaction is irreversible at file level. Restore reconstructs OCR text from the mapping.
- DOC conversion still depends on Microsoft Word on Windows.
- Tracked changes, text boxes, and embedded OLE objects remain blocked by the existing DOCX preflight.
- The local LLM can still miss unusual names. Human review remains mandatory before sharing a redacted file.
- Public court names are filtered when they match the built-in public-body list; other public institutions still need whitelist entries.

## How to reproduce the numbers

1. Download the GGUF file to `models/qwen2.5-3b-instruct-q4_k_m.gguf`.
2. Run `python benchmarks/acceptance/build_corpus.py`.
3. Run `PYTHONPATH=. python benchmarks/acceptance/run_benchmark.py`.
4. Read `benchmarks/acceptance/results/metrics.json`.
