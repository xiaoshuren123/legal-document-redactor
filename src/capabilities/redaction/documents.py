"""Stateless, authenticated document review. No filesystem or workspace handles."""

from __future__ import annotations

import base64
from hashlib import sha256
import re
from time import perf_counter

from fastapi.responses import JSONResponse

from ...engines.detect import detect_entities
from ...engines.reviewed_documents import DocumentError, export_document, read_document
from ...platform.runtime import get_runtime
from ...platform.spec import HttpRoute

_MAX_FILE = 12 * 1024 * 1024
_MAX_BASE64 = 4 * ((_MAX_FILE + 2) // 3)
_MAX_REQUEST = _MAX_BASE64 + 1024 * 1024  # JSON envelope and up to 2,000 reviewed ranges
_MAX_SPANS = 2000
_SLOT = "ner:legal-zh-en"
_INPUT = {"format", "engine", "data_base64"}


class _Rejected(Exception):
    """Only fixed, service-defined error codes cross the HTTP boundary."""

    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code


def _decode(payload: dict, export: bool) -> bytes:
    keys = _INPUT | {"sha256", "redactions"} if export else _INPUT
    if (payload.keys() != keys or payload["format"] not in ("docx", "pdf")
            or payload["engine"] != "non_llm"):
        raise _Rejected(400, "invalid_document_request")
    encoded = payload["data_base64"]
    if not isinstance(encoded, str) or not encoded:
        raise _Rejected(400, "invalid_document_data")
    if len(encoded) > _MAX_BASE64:
        raise _Rejected(413, "document_too_large")
    try:
        data = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise _Rejected(400, "invalid_document_data") from None
    if len(data) > _MAX_FILE:
        raise _Rejected(413, "document_too_large")
    return data


def _detect(blocks: list[dict]) -> list[dict]:
    models = get_runtime().models
    spans = []
    with models.acquire(_SLOT):
        recognizer = models.request_slot(_SLOT, owner="redaction")
        if recognizer is None:
            raise _Rejected(503, "detector_unavailable")
        for block in blocks:
            text = block["text"]
            if not text.strip():
                continue
            report = detect_entities(text, engine="non_llm", recognizer=recognizer, require_models=True)
            if report.engine != "non_llm" or report.raw_llm_mentions != 0 or report.model_name:
                raise _Rejected(503, "invalid_detection")
            previous = 0
            for hit in sorted(report.spans, key=lambda item: item.start):
                if (not previous <= hit.start < hit.end <= len(text)
                        or text[hit.start:hit.end] != hit.text
                        or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", hit.category)
                        or any(tag not in ("ner", "rule", "repeat") for tag in hit.provenance)):
                    raise _Rejected(503, "invalid_detection")
                if len(spans) >= _MAX_SPANS:
                    raise _Rejected(422, "too_many_spans")
                spans.append({"id": f"s{len(spans)}", "block_id": block["id"],
                              "start": hit.start, "end": hit.end, "category": hit.category})
                previous = hit.end
    return spans


def _process(payload: dict, export: bool) -> tuple[dict, int]:
    data = _decode(payload, export)
    digest = sha256(data).hexdigest()
    fmt = payload["format"]
    if export:
        if payload["sha256"] != digest:
            raise _Rejected(422, "document_mismatch")
        # The format layer validates shape, block membership, bounds and overlap
        # against the exact same text it will modify. Do not parse a second copy.
        ranges = payload["redactions"]
        output = export_document(data, fmt, ranges)
        return {"engine": "non_llm", "format": fmt, "applied_count": len(ranges),
                "data_base64": base64.b64encode(output).decode("ascii")}, len(ranges)
    blocks = read_document(data, fmt)
    try:
        spans = _detect(blocks)
    except _Rejected:
        raise
    except Exception:
        raise _Rejected(503, "detector_unavailable") from None
    return {"format": fmt, "engine": "non_llm", "sha256": digest,
            "blocks": blocks, "spans": spans}, len(spans)


def _handle(*, principal, payload, query, export: bool) -> JSONResponse:
    if principal is None:
        return JSONResponse({"detail": "authentication_required"}, status_code=401)
    started = perf_counter()
    count = 0
    try:
        if query:
            raise _Rejected(400, "invalid_document_request")
        content, count = _process(payload, export)
        response = JSONResponse(content, headers={"Cache-Control": "no-store"})
    except _Rejected as exc:
        response = JSONResponse({"detail": exc.code}, status_code=exc.status)
    except DocumentError as exc:
        code = "invalid_redactions" if exc.args == ("invalid_mask",) else "unsupported_or_invalid_document"
        response = JSONResponse({"detail": code}, status_code=422)
    except Exception:
        response = JSONResponse({"detail": "document_processing_failed"}, status_code=500)
    try:
        get_runtime().audit.emit(
            "document_export" if export else "document_analyze", user_id=principal.user_id,
            capability="redaction", engine="non_llm", entity_count=count,
            latency_ms=round((perf_counter() - started) * 1000, 3),
            status="ok" if response.status_code == 200 else "error",
        )
    except Exception:
        return JSONResponse({"detail": "audit_unavailable"}, status_code=503)
    return response


def _analyze(**kwargs):
    return _handle(export=False, **kwargs)


def _export(**kwargs):
    return _handle(export=True, **kwargs)


DOCUMENT_ROUTES = (
    HttpRoute("POST", "/v1/redaction/documents/analyze", _analyze, max_json_bytes=_MAX_REQUEST),
    HttpRoute("POST", "/v1/redaction/documents/export", _export, max_json_bytes=_MAX_REQUEST),
)
