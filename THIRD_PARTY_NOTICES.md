# Third-Party Notices

Legal Document Redactor is licensed under Apache-2.0. Its dependencies remain subject to their own licenses.

The table below records the direct dependencies and the versions installed in the maintainer's release-audit environment. The ranges in `requirements.txt` may resolve to different versions, so every binary release must regenerate and verify a complete dependency inventory.

| Dependency | Audited version | License metadata |
| --- | ---: | --- |
| PySide6 | 6.11.1 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only |
| python-docx | 1.2.0 | MIT |
| openpyxl | 3.1.5 | MIT |
| python-pptx | 1.0.2 | MIT |
| pdfplumber | 0.11.10 | MIT |
| fpdf2 | 2.8.7 | LGPL-3.0-only |
| pywin32 | 311 | Python Software Foundation License |
| psutil | 7.0.0 | BSD-3-Clause |
| jieba | 0.42.1 | MIT |
| spaCy | 3.8.13 | MIT |
| presidio-analyzer | 2.2.363 | MIT |
| presidio-anonymizer | 2.2.363 | MIT |
| cryptography | 46.0.7 | Apache-2.0 OR BSD-3-Clause |
| pytest | 8.4.1 | MIT |

The spaCy language models downloaded during installation are separate distributions and must also be reviewed for the exact versions included in a binary release.

This notice is informational and does not replace the license files, copyright notices, or source-offer obligations required by any dependency.
