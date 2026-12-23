# -*- coding: utf-8 -*-
"""Privacy-safe structured audit logging. Raw PII is never written."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"\b1[3-9]\d{9}\b")
_ID = re.compile(r"\b\d{17}[\dXx]\b")
_LONG_TOKEN = re.compile(r"[A-Za-z0-9_\-]{24,}")


def scrub_value(value):
    if isinstance(value, dict):
        return {key: scrub_value(item) for key, item in value.items() if key not in {"text", "quote", "source_text", "redacted_text", "password", "token", "mapping"}}
    if isinstance(value, (list, tuple)):
        return [scrub_value(item) for item in value]
    if isinstance(value, str):
        cleaned = _EMAIL.sub("[redacted-email]", value)
        cleaned = _PHONE.sub("[redacted-phone]", cleaned)
        cleaned = _ID.sub("[redacted-id]", cleaned)
        cleaned = _LONG_TOKEN.sub("[redacted-token]", cleaned)
        return cleaned
    return value


class AuditLogger:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def emit(self, event: str, **fields) -> dict:
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "event": event,
            **scrub_value(fields),
        }
        line = json.dumps(record, ensure_ascii=False)
        if _EMAIL.search(line) or _PHONE.search(line) or _ID.search(line):
            raise RuntimeError("audit logger refused a record that still contained PII")
        with self._lock:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        return record
