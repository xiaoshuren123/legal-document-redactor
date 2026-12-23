# Track A Acceptance Report: Non-LLM Legal Document Redaction

This report records the production-grade **Non-LLM** architecture implemented on this branch and the end-to-end measurements collected on the verification VM.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt
python -m spacy download en_core_web_sm
python -m spacy download zh_core_web_sm
python -m spacy download ja_core_news_sm
python -m spacy download ko_core_news_sm
python -m src.cli download-model
python -m pytest
PYTHONPATH=. python benchmarks/non_llm/run_benchmark.py
python run_web.py          # http://127.0.0.1:8765
python run_cli.py --help
python run_gui.py          # existing PySide6 desktop UI
```

The neural stack downloads open weights on first use:

- `urchade/gliner_multi-v2.1` — multilingual GLiNER span NER, CPU
- `uer/roberta-base-finetuned-cluener2020-chinese` — Chinese RoBERTa-CLUENER
- RapidOCR ONNX models for scanned PDFs

No document text is sent to an external API. Mapping tables remain PBKDF2-HMAC-SHA256 / Fernet encrypted.

## Architecture

Track A keeps the existing review-and-restore safety gates and adds a dedicated non-LLM engine:

1. **Pluggable recognizer interface** (`src/engine/recognizer.py`, `src/engine/chinese_ner.py`)
2. **Deterministic legal rules** for Chinese checksum fields plus English SSN/EIN/passport/phone/case numbers
3. **87+ Chinese role triggers** and English roles such as Plaintiff, Defendant, Licensor, Licensee, Guarantor, Counsel, Witness
4. **Sliding-window chunking with overlap** so long recitals are not truncated
5. **Alias / abbreviation coreference** for `以下简称` and `("Acme")` patterns
6. **Provenance** on every candidate: `rule` vs `model`
7. **Native PDF redaction** with PyMuPDF `add_redact_annot` + `apply_redactions`, plus RapidOCR pixel boxes for scanned pages
8. **DOCX comments, hyperlinks, headers/footers, footnotes, metadata scrubbing**
9. **Case workspace** with a shared alias dictionary and encrypted sidecar
10. **Whitelist / blacklist / custom dictionaries and presets**
11. **Local web workbench + CLI**, with the existing PySide6 GUI retained

## Verification

| Gate | Result |
| --- | --- |
| Full pytest suite | **480 passed** |
| Real open-weights NER loaded on CPU | Yes, GLiNER + CLUENER ensemble |
| Confirmed-entity residual leakage | **0%** |
| PDF text-layer leakage check | **0 residual failures** |
| Strict restore on TXT/DOCX/XLSX/digital PDF | **100%** on the acceptance set |
| Local web workbench | Recognize / export / restore exercised in browser and API |

## Benchmark

Command: `PYTHONPATH=. python benchmarks/non_llm/run_benchmark.py`

Gold set: 6 synthetic documents covering Chinese contract, pleading, judgment, English NDA, English pleading, and a bilingual agreement. Each document was also materialised as TXT, DOCX, XLSX, digital PDF, and scanned PDF.

### Recognition (span text match)

| Slice | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| Overall | 0.9762 | 1.0000 | 0.9880 |
| Chinese | 0.9545 | 1.0000 | 0.9767 |
| English | 1.0000 | 1.0000 | 1.0000 |
| Bilingual | 1.0000 | 1.0000 | 1.0000 |

### Per category

| Category | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| PERSON | 1.0000 | 1.0000 | 1.0000 |
| COMPANY | 0.8182 | 0.8182 | 0.8182 |
| ADDRESS | 0.8000 | 1.0000 | 0.8889 |
| PHONE | 1.0000 | 1.0000 | 1.0000 |
| EMAIL | 1.0000 | 1.0000 | 1.0000 |
| ID_CARD | 1.0000 | 1.0000 | 1.0000 |
| USCC | 1.0000 | 1.0000 | 1.0000 |
| CONTRACT_NO | 1.0000 | 1.0000 | 1.0000 |
| MONEY | 1.0000 | 1.0000 | 1.0000 |

COMPANY category F1 is lower than span-text F1 because some gold company strings were recovered under a neighbouring category or alias surface form; span recall on the gold texts is 100%.

### Runtime and safety

| Metric | Value |
| --- | --- |
| Mean recognition latency / document | 0.375 s |
| P95 recognition latency | 0.173 s |
| Peak RSS | 3451.5 MB |
| Alias conflicts across shared dictionary | 1 |
| Residual leakage on confirmed entities | 0 |
| Format / restore failures | 0 |

The first document is slower because the ensemble loads both neural models. Peak RSS includes PyTorch CPU weights for GLiNER and CLUENER.

## Known boundaries

- Automatic recognition remains a candidate generator. Production export still requires review decisions.
- Scanned PDF restore is not a strict text-layer round trip; pixel redaction is irreversible.
- Digital PDF alias insertion can disturb nearby glyphs when replacement strings are longer than the original span. Leakage checks still passed, and confirmed originals were recovered.
- DOC conversion on Linux uses LibreOffice when Microsoft Word is unavailable.
- The legacy GUI recognition path still uses the previous Presidio/spaCy pipeline so existing desktop tests remain valid. The CLI, web workbench, workspace, and acceptance benchmark use the new non-LLM engine.
- Japanese and Korean remain on the legacy rule/Presidio path; this track targets Chinese and English legal documents.
- Models are downloaded from Hugging Face on first run and then used offline.

## How to reproduce the numbers

```bash
PYTHONPATH=. python benchmarks/non_llm/run_benchmark.py
# writes benchmarks/non_llm/output/benchmark_results.json
```
