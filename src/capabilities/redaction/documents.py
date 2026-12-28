"""Stateless, authenticated document review. No filesystem or workspace handles."""

from __future__ import annotations

import base64
from contextlib import ExitStack
from hashlib import sha256
import re
from time import perf_counter

from fastapi.responses import JSONResponse

from ...engines.detect import detect_entities
from ...engines.reviewed_documents import DocumentError, export_document, read_document
from ...engines.reversible_documents import MAX_MAPPING, export_reversible, restore_document
from ...platform.runtime import get_runtime
from ...platform.spec import HttpRoute
from .review_llm import ReviewLLM

_MAX_FILE = 12 * 1024 * 1024
_MAX_BASE64 = 4 * ((_MAX_FILE + 2) // 3)
_MAX_REQUEST = _MAX_BASE64 + 1024 * 1024  # JSON envelope and up to 2,000 reviewed ranges
_MAX_RESTORE = _MAX_REQUEST + 4 * ((MAX_MAPPING + 2) // 3)
_MAX_SPANS = 2000
_SLOT = "ner:legal-zh-en"
_INPUT = {"format", "engine", "data_base64"}


class _Rejected(Exception):
    """Only fixed, service-defined error codes cross the HTTP boundary."""

    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code


def _decode(encoded, limit=_MAX_FILE) -> bytes:
    if not isinstance(encoded, str) or not encoded:
        raise _Rejected(400, "invalid_document_data")
    if len(encoded) > 4 * ((limit + 2) // 3):
        raise _Rejected(413, "document_too_large")
    try:
        data = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise _Rejected(400, "invalid_document_data") from None
    if len(data) > limit:
        raise _Rejected(413, "document_too_large")
    return data


def _detect(blocks: list[dict], engine: str, llm: ReviewLLM | None) -> list[dict]:
    models = get_runtime().models
    spans = []
    allowed = {"rule", "repeat"}
    options = {}
    with ExitStack() as slots:
        if llm is not None:
            slots.enter_context(models.acquire(llm.slot))
            options["adapter"] = llm
            allowed.update(("local_llm", "llm:zh-core", "llm:en-translate"))
        if engine != "local_llm":
            slots.enter_context(models.acquire(_SLOT))
            options["recognizer"] = models.request_slot(_SLOT, owner="redaction")
            if options["recognizer"] is None:
                raise _Rejected(503, "detector_unavailable")
            allowed.add("ner")
        if engine == "hybrid":
            allowed.add("disagreement")
        for block in blocks:
            text = block["text"]
            if not text.strip():
                continue
            report = detect_entities(text, engine=engine, require_models=True, **options)
            if (report.engine != engine
                    or (llm is None and (report.raw_llm_mentions != 0 or report.model_name))
                    or (llm is not None and report.model_name != llm.name)):
                raise _Rejected(503, "invalid_detection")
            previous = 0
            for hit in sorted(report.spans, key=lambda item: item.start):
                if (not previous <= hit.start < hit.end <= len(text)
                        or text[hit.start:hit.end] != hit.text
                        or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", hit.category)
                        or any(tag not in allowed for tag in hit.provenance)):
                    raise _Rejected(503, "invalid_detection")
                if len(spans) >= _MAX_SPANS:
                    raise _Rejected(422, "too_many_spans")
                spans.append({"id": f"s{len(spans)}", "block_id": block["id"],
                              "start": hit.start, "end": hit.end, "category": hit.category})
                previous = hit.end
    return spans


def _process(payload: dict, operation: str) -> tuple[dict, int]:
    keys = _INPUT
    engine = payload.get("engine")
    llm = None
    if operation == "analyze" and engine in ("local_llm", "hybrid"):
        keys = _INPUT | {"language"}
        try:
            llm = ReviewLLM(payload.get("language"))
        except ValueError:
            raise _Rejected(400, "invalid_document_request") from None
    elif engine != "non_llm":
        raise _Rejected(400, "invalid_document_request")
    if operation in ("export", "reversible"):
        keys = _INPUT | {"sha256", "redactions"}
    elif operation == "restore":
        keys = _INPUT | {"mapping_base64"}
    if payload.keys() != keys or payload["format"] not in ("docx", "pdf"):
        raise _Rejected(400, "invalid_document_request")
    data = _decode(payload["data_base64"])
    fmt = payload["format"]
    if operation == "restore":
        output, count = restore_document(data, fmt, _decode(payload["mapping_base64"], MAX_MAPPING))
        return {"engine": "non_llm", "format": fmt, "applied_count": count,
                "data_base64": base64.b64encode(output).decode("ascii")}, count

    digest = sha256(data).hexdigest()
    if operation in ("export", "reversible"):
        if payload["sha256"] != digest:
            raise _Rejected(422, "document_mismatch")
        # The format layer validates all offsets against the original.
        ranges = payload["redactions"]
        extra = {}
        if operation == "reversible":
            output, mapping = export_reversible(data, fmt, ranges)
            extra["mapping_base64"] = base64.b64encode(mapping).decode("ascii")
        else:
            output = export_document(data, fmt, ranges)
        return {"engine": "non_llm", "format": fmt, "applied_count": len(ranges),
                "data_base64": base64.b64encode(output).decode("ascii"), **extra}, len(ranges)
    blocks = read_document(data, fmt)
    try:
        spans = _detect(blocks, engine, llm)
    except _Rejected:
        raise
    except Exception:
        raise _Rejected(503, "detector_unavailable") from None
    return {"format": fmt, "engine": engine, "sha256": digest,
            "blocks": blocks, "spans": spans}, len(spans)


def _handle(*, principal, payload, query, operation: str) -> JSONResponse:
    if principal is None:
        return JSONResponse({"detail": "authentication_required"}, status_code=401)
    started = perf_counter()
    count = 0
    try:
        if query:
            raise _Rejected(400, "invalid_document_request")
        content, count = _process(payload, operation)
        response = JSONResponse(content, headers={"Cache-Control": "no-store"})
    except _Rejected as exc:
        response = JSONResponse({"detail": exc.code}, status_code=exc.status)
    except DocumentError as exc:
        code = "invalid_redactions" if exc.args == ("invalid_mask",) else "unsupported_or_invalid_document"
        response = JSONResponse({"detail": code}, status_code=422)
    except Exception:
        response = JSONResponse({"detail": "document_processing_failed"}, status_code=500)
    engine = "non_llm"
    if operation == "analyze" and payload.get("engine") in ("local_llm", "hybrid"):
        engine = payload["engine"]
    try:
        get_runtime().audit.emit(
            f"document_{operation}", user_id=principal.user_id,
            capability="redaction", engine=engine, entity_count=count,
            latency_ms=round((perf_counter() - started) * 1000, 3),
            status="ok" if response.status_code == 200 else "error",
        )
    except Exception:
        return JSONResponse({"detail": "audit_unavailable"}, status_code=503)
    return response


def _analyze(**kwargs):
    return _handle(operation="analyze", **kwargs)


def _export(**kwargs):
    return _handle(operation="export", **kwargs)


def _reversible(**kwargs):
    return _handle(operation="reversible", **kwargs)


def _restore(**kwargs):
    return _handle(operation="restore", **kwargs)


DOCUMENT_ROUTES = (
    HttpRoute("POST", "/v1/redaction/documents/analyze", _analyze, max_json_bytes=_MAX_REQUEST),
    HttpRoute("POST", "/v1/redaction/documents/export", _export, max_json_bytes=_MAX_REQUEST),
    HttpRoute("POST", "/v1/redaction/documents/reversible", _reversible, max_json_bytes=_MAX_REQUEST),
    HttpRoute("POST", "/v1/redaction/documents/restore", _restore, max_json_bytes=_MAX_RESTORE),
)
