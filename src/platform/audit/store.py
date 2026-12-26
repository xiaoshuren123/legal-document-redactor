# -*- coding: utf-8 -*-
"""Structured zero-PII audit store backed by SQLite and JSONL."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import threading

_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"\b1[3-9]\d{9}\b")
_ID = re.compile(r"\b\d{17}[\dXx]\b")
_LONG_TOKEN = re.compile(r"[A-Za-z0-9_\-]{24,}")
_BLOCKED_KEYS = {
    "text", "quote", "source_text", "redacted_text", "password", "token", "mapping",
    "content", "raw", "document_text",
}
_IDENTIFIER_KEYS = {
    "user_id", "job_id", "request_id", "doc_sha256", "capability", "capability_or_workflow",
    "capability_id", "model", "status", "error_code", "event", "engine", "engine_mode",
    "workspace_id", "priority", "doc_type",
}


def scrub_value(value, *, key: str | None = None):
    if isinstance(value, dict):
        return {item_key: scrub_value(item, key=item_key) for item_key, item in value.items() if item_key not in _BLOCKED_KEYS}
    if isinstance(value, (list, tuple)):
        return [scrub_value(item, key=key) for item in value]
    if isinstance(value, float):
        return round(value, 3)
    if isinstance(value, str):
        cleaned = _EMAIL.sub("[redacted-email]", value)
        cleaned = _PHONE.sub("[redacted-phone]", cleaned)
        cleaned = _ID.sub("[redacted-id]", cleaned)
        if key not in _IDENTIFIER_KEYS:
            cleaned = _LONG_TOKEN.sub("[redacted-token]", cleaned)
        return cleaned
    return value


class AuditStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.jsonl_path = self.root / "audit.jsonl"
        self.db_path = self.root / "audit.sqlite"
        self._lock = threading.Lock()
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT,
                    request_id TEXT,
                    job_id TEXT,
                    user_id TEXT,
                    capability_or_workflow TEXT,
                    engine_mode TEXT,
                    doc_type TEXT,
                    doc_sha256 TEXT,
                    doc_size_bytes INTEGER,
                    entity_count_by_category TEXT,
                    needs_review_count INTEGER,
                    latency_ms REAL,
                    status TEXT,
                    error_code TEXT,
                    event TEXT,
                    extra TEXT
                )
                """
            )

    def emit(self, event: str, **fields) -> dict:
        cleaned = scrub_value(fields)
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "ts": datetime.now(timezone.utc).isoformat(),
            "event": event,
            "request_id": cleaned.get("request_id"),
            "job_id": cleaned.get("job_id"),
            "user_id": cleaned.get("user_id"),
            "capability_or_workflow": cleaned.get("capability_or_workflow") or cleaned.get("capability"),
            "engine_mode": cleaned.get("engine_mode") or cleaned.get("engine"),
            "doc_type": cleaned.get("doc_type"),
            "doc_sha256": cleaned.get("doc_sha256"),
            "doc_size_bytes": cleaned.get("doc_size_bytes"),
            "entity_count_by_category": cleaned.get("entity_count_by_category") or {},
            "needs_review_count": cleaned.get("needs_review_count") or 0,
            "latency_ms": None if cleaned.get("latency_ms") is None else round(float(cleaned.get("latency_ms")), 3),
            "status": cleaned.get("status") or "ok",
            "error_code": cleaned.get("error_code"),
            **cleaned,
        }
        line = json.dumps(record, ensure_ascii=False)
        if _EMAIL.search(line) or _PHONE.search(line) or _ID.search(line):
            raise RuntimeError("audit logger refused a record that still contained PII")
        with self._lock:
            with self.jsonl_path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    """
                    INSERT INTO audit_logs(
                        timestamp, request_id, job_id, user_id, capability_or_workflow, engine_mode,
                        doc_type, doc_sha256, doc_size_bytes, entity_count_by_category, needs_review_count,
                        latency_ms, status, error_code, event, extra
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record["timestamp"],
                        record.get("request_id"),
                        record.get("job_id"),
                        record.get("user_id"),
                        record.get("capability_or_workflow"),
                        record.get("engine_mode"),
                        record.get("doc_type"),
                        record.get("doc_sha256"),
                        record.get("doc_size_bytes"),
                        json.dumps(record.get("entity_count_by_category") or {}, ensure_ascii=False),
                        int(record.get("needs_review_count") or 0),
                        record.get("latency_ms"),
                        record.get("status"),
                        record.get("error_code"),
                        event,
                        line,
                    ),
                )
        return record

    def query(self, *, user_id: str | None = None, capability: str | None = None, since: str | None = None, limit: int = 100) -> list[dict]:
        sql = "SELECT extra FROM audit_logs WHERE 1=1"
        args: list = []
        if user_id:
            sql += " AND user_id = ?"
            args.append(user_id)
        if capability:
            sql += " AND capability_or_workflow = ?"
            args.append(capability)
        if since:
            sql += " AND timestamp >= ?"
            args.append(since)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(sql, args).fetchall()
        return [json.loads(row[0]) for row in rows]


class AuditLogger(AuditStore):
    """Compatibility wrapper: earlier code passed a JSONL file path."""

    def __init__(self, path: str | Path) -> None:
        target = Path(path)
        root = target.parent if target.suffix else target
        super().__init__(root)
        self.path = self.jsonl_path
