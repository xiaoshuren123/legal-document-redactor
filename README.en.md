<div align="center">

# Legal Document Redactor

**Local-first, review-driven, reversible redaction tool for legal documents**

Detect sensitive information on your own machine, review every decision in context,<br>
and export a controlled redacted copy before sharing documents with an LLM or an external party.

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D4?logo=windows)
![Privacy](https://img.shields.io/badge/Privacy-Local%20%26%20Offline-2ea44f)
![Tests](https://img.shields.io/badge/Tests-471%20passed-brightgreen)

[简体中文](README.md) · [Why this project](#why-this-project) · [Quick start](#quick-start) · [Synthetic dataset](#synthetic-dataset) · [Report an issue](https://github.com/xiaoshuren123/legal-document-redactor/issues)

</div>

![Review interface showing color-coded sensitive entities in a synthetic legal document](docs/assets/review-interface.png)

> All names, addresses, identifiers, account numbers, and document contents shown above are synthetic test data. The desktop UI is currently Chinese; recognition supports Chinese, English, Japanese, and Korean.

## Why this project

Redacting a legal document is not just a matter of replacing names and phone numbers. Contracts contain party identifiers, bank details, addresses, transaction values, intellectual-property references, and repeated mentions whose consistency matters.

Legal Document Redactor treats redaction as a **reviewable, fail-closed, reversible workflow**, not as a one-click black box:

```mermaid
flowchart LR
    A["Choose a local file"] --> B["Format preflight"]
    B --> C["Rules + NER detection"]
    C --> D["Human review and correction"]
    D --> E["Consistent aliases"]
    E --> F["Residual scan and safety gates"]
    F --> G["Redacted document"]
    F --> H["Encrypted mapping"]
    G --> I["LLM or external collaborator"]
    H --> J["Strict / best-effort restoration"]
```

## What makes it different

| Real-world risk | Project response |
| --- | --- |
| The original document should not leave the device | Detection, review, encryption, redaction, and restoration run locally |
| Automated detection has false positives and false negatives | Every candidate requires a human decision; users can add, reject, reclassify, or resize a span |
| The same party appears many times | Occurrences are grouped and receive one consistent, editable alias |
| Naive replacement can damage document structure | Location-based edits plus DOCX/XLSX read-back and structural checks |
| Sensitive data can remain after the first pass | A residual scan runs before export and sends new findings back to review |
| Real values may need to be restored later | A password-protected, versioned mapping is generated with the redacted file |
| An LLM can delete, duplicate, or mutate placeholders | Marked aliases validate marker count, location, and ownership before strict restoration |
| Legal documents contain specialist identifiers and role-specific context | 21 output categories, 87 Chinese legal-role triggers, and language-specific rules for Chinese, English, Japanese, and Korean |

## Highlights

### Local-first processing

- No online document-processing API is used at runtime.
- Passwords are not stored.
- Mapping keys are derived with PBKDF2-HMAC-SHA256 and a per-file random salt.
- The application and language models require an online installation; document processing itself is designed to work offline.

### Human-in-the-loop review

The color-coded review interface lets a user:

- confirm or reject individual findings;
- select missed text and add a new mark;
- change a category or resize a span;
- enable or exclude an entire category;
- search every occurrence of a name, number, or project code;
- undo and redo review actions;
- create a session-specific custom category.

### 21 legal-document entity categories

| Domain | Built-in categories |
| --- | --- |
| Parties and contact details | Person, company, organization, address, mobile phone, telephone, email, postal code |
| Identity and account data | National ID, unified social credit code, bank account, bank name |
| Document and transaction data | Contract number, monetary amount |
| IP identifiers | Patent number, trademark number, software copyright |
| IP titles | Patent, trademark, software copyright, and work-copyright names |

### 87 legal-role triggers are separate from the 21 output categories

The 21 categories describe the **sensitive value emitted by the recognizer**. Terms such as creditor, debtor, claimant, defendant, or judgment debtor are **legal-role triggers** that help locate a person or company; the role label itself is usually not personal data that should be replaced.

Examples:

| Source text | Recognition result |
| --- | --- |
| `债权人：张三` (Creditor: Zhang San) | `张三` → Person |
| `债务人：李四` (Debtor: Li Si) | `李四` → Person |
| `债权人：北京星河科技有限公司` | Company name |
| `被执行人：赵六` (Judgment debtor: Zhao Liu) | `赵六` → Person |

The Chinese rule set currently includes 87 role triggers spanning contracts, litigation, enforcement, secured transactions, insurance, insolvency, licensing, partnerships, procurement, and supply relationships.

### Two readable replacement modes

- **Marked alias** — emits a unique value such as `Alice〔P01〕`; intended for strict validation and restoration after downstream processing.
- **Natural alias** — prioritizes readability; restoration is best-effort and must be reviewed manually.

Every occurrence of the same entity receives the same alias, while different entities cannot share one alias.

![Alias mode and replacement settings](docs/assets/alias-settings.png)

### Document-aware workflows

- **DOCX** — body text, tables, headers, footers, footnotes, and endnotes with structure-preserving edits.
- **XLSX** — text cells and comments, followed by workbook-structure and formula-fingerprint checks.
- **TXT** — encoding and BOM preservation with strict round-trip validation.
- **DOC / text-based PDF** — converted locally to DOCX before review.

### Fail-closed export

Export is blocked unless the workflow can verify:

1. every candidate has an explicit review decision;
2. locations, entity groups, and aliases are consistent;
3. the residual scan has no unresolved findings;
4. the encrypted mapping passes an immediate decrypt round trip;
5. the written document can be read back with its expected structure;
6. an in-memory restoration returns the original content;
7. source, output, and mapping paths cannot overwrite one another.

## Supported formats

| Format | Current capability | Important limitation |
| --- | --- | --- |
| TXT | Strict redaction and restoration | Encoding and BOM validation |
| DOCX | Structure-preserving strict workflow | Complex fields and embedded objects still require manual checks |
| XLSX | Workbook-preserving strict workflow | Detects formulas, comments, and selected high-risk structures |
| DOC | Local conversion to DOCX | Requires Windows and Microsoft Word |
| Text-based PDF | Text extraction to DOCX | Layout may be rearranged |
| Scanned PDF | Not supported | OCR is not bundled |
| PPTX | No strict workflow yet | Do not bypass the format preflight |

The current release processes one file at a time. Automated recognition does not replace legal, privacy, or compliance review.

## Quick start

### Windows preview

Windows 10/11 x64 users can download `v0.1.0-preview.1` from [Releases](https://github.com/xiaoshuren123/legal-document-redactor/releases).

> [!IMPORTANT]
> The Windows executable is not signed with a publicly trusted code-signing certificate, so Windows may display an “Unknown publisher” or Microsoft Defender SmartScreen warning. This means Windows cannot establish the publisher identity through a digital certificate; it does not by itself mean that malware was detected. Conversely, the absence of a warning is not a security guarantee. Download only from this repository's Releases page and compare the SHA-256 with the value published there.

Verify the download in PowerShell:

```powershell
Get-FileHash `
  .\legal-document-redactor-v0.1.0-preview.1-windows-x64.zip `
  -Algorithm SHA256
```

> `v0.1.0-preview.1` is an unsigned pre-release. Its ZIP is byte-for-byte identical to the privately reviewed build and was not repackaged for publication or signing. The binary is not a reproducible build from the current tag; a stable release is planned to be rebuilt from a fixed Git tag with a new hash.

### Run from source

Python 3.13 is recommended:

```powershell
git clone https://github.com/xiaoshuren123/legal-document-redactor.git
cd legal-document-redactor

py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Install the four spaCy models:

```powershell
python -m spacy download en_core_web_sm
python -m spacy download zh_core_web_sm
python -m spacy download ja_core_news_sm
python -m spacy download ko_core_news_sm
```

Start the desktop application:

```powershell
python run_gui.py
```

## Synthetic dataset

After installation, use the public [`datasets/synthetic-v1/`](datasets/synthetic-v1/) collection to try the full workflow without preparing a real contract or case file.

- `documents/` contains eight downloadable UTF-8 TXT files covering Chinese contracts and litigation documents, multilingual text, Korean text, edge cases, and negative samples.
- `annotations/ground_truth.jsonl` contains 19 partial character-level annotations for representative entities and false-positive boundaries.
- `annotation.schema.json` defines each annotation record.
- `manifest.json` records file size, line count, and SHA-256.
- [`DATA_CARD.md`](datasets/synthetic-v1/DATA_CARD.md) documents provenance, release-time sanitization, intended uses, and limitations.

Pick any file from [`documents/`](datasets/synthetic-v1/documents/) and open it in the application. External email domains were replaced with reserved domains, and the collection contains no intentionally gathered customer documents or real case materials.

Version 1 is a **downloadable synthetic TXT collection**, not a complete accuracy benchmark. Its annotations cover only selected examples, and public samples can be used during development. Any future performance claim must therefore use a separate, unpublished evaluation set that was not used to tune the implementation.

## Security boundaries

> [!IMPORTANT]
> Automated detection can miss sensitive information or flag benign text. Human review is mandatory before relying on or sharing an output.

- Keep the encrypted mapping and its password separate.
- Lost passwords cannot be recovered.
- Anyone with both the mapping and password may recover the original values.
- Natural aliases support only best-effort restoration; use marked aliases when strict restoration is required.
- Do not disclose a vulnerability in a public issue. Follow [SECURITY.md](SECURITY.md).

## Tests and validation

```powershell
pip install -r requirements-dev.txt
python -m pytest
```

The public suite currently contains 471 passing source-level tests. It covers more than entity detection:

| Test layer | Main location | Focus |
| --- | --- | --- |
| Recognition and legal rules | [`tests/legal_rules/`](tests/legal_rules/), [`tests/test_recognizers_ip.py`](tests/test_recognizers_ip.py) | Multilingual rules, legal-role context, boundaries, and false positives |
| File workflows | [`tests/formats/`](tests/formats/) | TXT, DOCX, and XLSX masking, restoration, preflight, read-back, and structure checks |
| Security boundaries | [`tests/security/`](tests/security/) | Encrypted mappings, wrong passwords, tamper detection, and offline boundaries |
| Human review and GUI | [`tests/gui/`](tests/gui/), [`tests/regression/test_review_location_slice.py`](tests/regression/test_review_location_slice.py) | Candidate decisions, manual additions, boundary edits, location-based replacement, and GUI flows |
| Regression and generalization | [`tests/regression/`](tests/regression/), [`tests/holdout/`](tests/holdout/) | Fixed defects, similar expressions, negative samples, and resistance to hard-coded examples |

These tests act as both regression protection and executable behavior documentation. `471 passed` means that the current code passed the declared scenarios; it is not a claim of production precision, recall, or zero missed entities.

### How tests and the dataset differ

| Location | Primary audience | Form | Purpose |
| --- | --- | --- | --- |
| [`tests/`](tests/) | Developers and contributors | pytest code, embedded synthetic cases, and temporary documents generated at runtime | Detect behavioral regressions after code changes |
| [`datasets/synthetic-v1/`](datasets/synthetic-v1/) | Users, researchers, and contributors | Downloadable TXT documents, partial JSONL annotations, a schema, and a data card | Manual trials, issue reproduction, and public collaboration |
| Independent evaluation set | Maintainers | Unpublished, development-independent safety cases | Detect overfitting and support future performance reporting |

The public dataset excludes pytest artifacts, mappings, internal Office/PDF fixtures, and historical business data. Because `tests/holdout/` is visible to everyone, it is a public generalization and regression check rather than a confidential blind evaluation.

## Roadmap

- [ ] Publish a reproducible Windows build from a fixed Git tag
- [ ] Add GitHub Actions and a dynamic test badge
- [ ] Improve the English, Japanese, and Korean UI experience
- [ ] Add jurisdiction-specific legal rules and evaluation sets
- [x] Publish a v1 TXT synthetic collection with a schema, manifest, and data card
- [ ] Add DOCX, XLSX, and PDF synthetic samples and establish an independent evaluation set
- [ ] Add batch processing and richer audit records
- [ ] Evaluate OCR only with explicit security boundaries

## Contributing

If the project is useful to you:

- Star the repository so other privacy-conscious legal teams can find it.
- Share the hardest field type in your legal workflow.
- Open a minimal reproducible issue using synthetic data.
- Contribute language rules, documentation, tests, or a focused pull request.

Read [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) before contributing.

## Third-party software

The project builds on Microsoft Presidio, spaCy, PySide6, python-docx, openpyxl, cryptography, and other open-source components. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for dependency and license information.

## License

Copyright 2026 xiaoshuren123

Licensed under the [Apache License 2.0](LICENSE).
