# Security Policy

## Supported versions

The project is currently in an early pre-release stage. Security fixes are provided only for the latest published version.

## Reporting a vulnerability

Please do not disclose a suspected vulnerability in a public Issue, Discussion, or pull request.

Use GitHub's private vulnerability reporting for this repository:

<https://github.com/xiaoshuren123/legal-document-redactor/security/advisories/new>

Include:

- the affected version or commit;
- the relevant file format and operating system;
- reproduction steps or a minimal synthetic document;
- the expected and actual behavior;
- the potential impact;
- whether the issue may expose original text, passwords, or mapping data.

Do not submit real legal documents, personal information, credentials, or unencrypted mapping files.

The maintainer will acknowledge a valid report when reasonably practicable, investigate it, and coordinate disclosure after a fix is available. No fixed response or remediation deadline is guaranteed.

## Security model

- Document processing is designed to run locally.
- Mapping files are encrypted using the `cryptography` package with password-derived keys.
- Detection is probabilistic and rule-based; it cannot guarantee that all sensitive information is found.
- A successful export is not evidence that a document satisfies any legal definition of anonymization.
- Users remain responsible for human review, access control, secure transfer, retention, and deletion.
