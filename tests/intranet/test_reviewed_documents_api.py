"""Synthetic reviews via the authenticated platform, without model downloads."""

import base64
from hashlib import sha256
from io import BytesIO
import json
import os

from docx import Document
from fastapi.testclient import TestClient
import pytest

from src.capabilities.redaction import documents
from src.engines.types import DetectedSpan, DetectionReport
from src.platform.gateway import create_app
from src.platform.registry import reset_registry
from src.platform.runtime import get_runtime, reset_runtime


_ANALYZE = "/v1/redaction/documents/analyze"
_EXPORT = "/v1/redaction/documents/export"
_REVERSIBLE = "/v1/redaction/documents/reversible"
_RESTORE = "/v1/redaction/documents/restore"
_TOKEN = "doc-test-service-token"
_AUTH = {"Authorization": "Bearer " + _TOKEN}
_SECRET = "PrivateFixture"
_TEXT = "📝 " + _SECRET + " signs"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LEGAL_PLATFORM_DATA", str(tmp_path))
    monkeypatch.setenv("LEGAL_PLATFORM_TOKENS", f"redactor_svc:{_TOKEN}")
    reset_runtime()
    reset_registry()
    with TestClient(create_app()) as client:
        yield client
    reset_runtime()
    reset_registry()


@pytest.fixture
def request_body():
    document = Document()
    document.add_paragraph(_TEXT)
    document.add_paragraph(_TEXT)
    output = BytesIO()
    document.save(output)
    return {"engine": "non_llm", "format": "docx",
            "data_base64": base64.b64encode(output.getvalue()).decode("ascii")}


def _export_request(body, ranges):
    digest = sha256(base64.b64decode(body["data_base64"])).hexdigest()
    return {**body, "sha256": digest, "redactions": ranges}


def _span():
    return DetectedSpan(_SECRET, 2, 2 + len(_SECRET), "PERSON", ("ner",))


def test_review_uses_one_shared_slot_and_only_applies_selected_occurrence(
        client, request_body, monkeypatch, tmp_path, caplog, capsys):
    runtime = get_runtime()
    handle = object()
    loads, calls = [], []

    def load():
        loads.append(1)
        return handle, "test-ner"

    def detect(text, *, engine, recognizer, require_models):
        calls.append((text, engine, recognizer, require_models))
        return DetectionReport(engine, (_span(),))

    monkeypatch.setattr(runtime.models, "_load_ner", load)
    monkeypatch.setattr(documents, "detect_entities", detect)
    response = client.post(_ANALYZE, json=request_body, headers=_AUTH)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    result = response.json()
    assert set(result) == {"format", "engine", "sha256", "blocks", "spans"}
    assert result["engine"] == "non_llm" and result["format"] == "docx"
    assert result["sha256"] == _export_request(request_body, [])["sha256"]
    assert len(result["blocks"]) == len(result["spans"]) == 2
    for i, (block, span) in enumerate(zip(result["blocks"], result["spans"])):
        assert set(block) == {"id", "label", "text"}
        assert block["text"] == _TEXT and block["label"]
        assert span == {"id": f"s{i}", "block_id": block["id"],
                        "start": 2, "end": 2 + len(_SECRET), "category": "PERSON"}
    mask = {key: result["spans"][1][key] for key in ("block_id", "start", "end")}
    response = client.post(_EXPORT, json=_export_request(request_body, [mask]), headers=_AUTH)
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    result = response.json()
    assert set(result) == {"format", "engine", "data_base64", "applied_count"}
    assert (result["format"], result["engine"], result["applied_count"]) == ("docx", "non_llm", 1)
    doc = Document(BytesIO(base64.b64decode(result["data_base64"])))
    assert [p.text for p in doc.paragraphs] == [_TEXT, _TEXT.replace(_SECRET, "█" * len(_SECRET))]
    assert loads == [1] and calls == [(_TEXT, "non_llm", handle, True)] * 2
    assert [m["slot_id"] for m in runtime.models.snapshot()["loaded"]] == ["ner:legal-zh-en"]
    records = runtime.audit.query(user_id="redactor_svc", capability="redaction")
    assert [(r["event"], r["entity_count"]) for r in records] == [
        ("document_export", 1), ("document_analyze", 2),
    ]
    assert all(r["engine_mode"] == "non_llm" and r["status"] == "ok" for r in records)
    assert not list(tmp_path.rglob("*.docx"))
    stdout, stderr = capsys.readouterr()
    for marker in (_SECRET, _TOKEN, "data_base64", "redactions", "PERSON", mask["block_id"]):
        assert marker not in caplog.text + stdout + stderr + json.dumps(records)
        for path in (runtime.audit.db_path, runtime.audit.jsonl_path):
            assert marker.encode() not in path.read_bytes()


def test_export_empty_review_needs_no_model_or_server_session(client, request_body):
    result = client.post(_EXPORT, json=_export_request(request_body, []), headers=_AUTH).json()
    assert result["applied_count"] == 0
    assert Document(BytesIO(base64.b64decode(result["data_base64"]))).paragraphs[0].text == _TEXT
    assert not get_runtime().models.snapshot()["loaded"]


@pytest.mark.parametrize("route", [_ANALYZE, _EXPORT, _REVERSIBLE, _RESTORE])
def test_auth_and_body_limits_before_decoding(route, client):
    size = str((documents._MAX_RESTORE if route == _RESTORE else documents._MAX_REQUEST) + 1)
    assert client.post(route, content=_SECRET, headers={"Content-Length": size}).status_code == 401
    req = {"Content-Type": "application/json", **_AUTH}
    assert client.post(route, content=_SECRET, headers=req).status_code == 400
    assert client.post(route, content=_SECRET, headers=_AUTH).status_code == 415
    assert client.post(route, json={}, headers={**_AUTH, "Content-Length": size}).status_code == 413
    # Streaming HTTP clients can omit Content-Length.
    assert client.post(route, content=iter([b"a" * int(size)]), headers=req).status_code == 413
    assert not get_runtime().models.snapshot()["loaded"]


@pytest.mark.skipif(
    os.environ.get("HF_HUB_OFFLINE") != "1" or not os.environ.get("LEGAL_REDACTOR_NER_MODEL"),
    reason="requires the offline NER cache and GLiNER snapshot",
)
def test_offline_pdf_detection_and_review_with_real_ner(client):
    import pymupdf

    email = "syntheticcanary@example.invalid"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((60, 80), f"Email: {email}")
        body = {"format": "pdf", "engine": "non_llm",
                "data_base64": base64.b64encode(pdf.tobytes()).decode("ascii")}
    result = client.post(_ANALYZE, json=body, headers=_AUTH)
    assert result.status_code == 200
    review = result.json()
    block, = review["blocks"]
    start = block["text"].index(email)
    mask = {"block_id": block["id"], "start": start, "end": start + len(email)}
    assert any(mask.items() <= span.items() for span in review["spans"])
    assert [m["slot_id"] for m in get_runtime().models.snapshot()["loaded"]] == ["ner:legal-zh-en"]
    response = client.post(_EXPORT, json={**body, "redactions": [mask], "sha256": review["sha256"]},
                           headers=_AUTH)
    assert response.status_code == 200
    with pymupdf.open(stream=base64.b64decode(response.json()["data_base64"]), filetype="pdf") as clean:
        text = clean[0].get_text()
        assert "Email:" in text and email not in text
    output = client.post(_REVERSIBLE, headers=_AUTH,
                         json={**body, "redactions": [mask], "sha256": review["sha256"]})
    assert output.status_code == 200
    recovered = client.post(_RESTORE, headers=_AUTH,
                            json={k: v for k, v in output.json().items() if k != "applied_count"})
    assert recovered.status_code == 200
    assert recovered.json() == {**body, "applied_count": 1}
    assert email not in get_runtime().audit.jsonl_path.read_text()


@pytest.mark.parametrize(("override", "status"), [
    ({"engine": "hybrid"}, 400), ({"mode": "local_llm"}, 400), ({"user_id": _SECRET}, 400),
    ({"format": "doc"}, 400), ({"data_base64": "!"}, 400),
    ({"data_base64": base64.b64encode(_SECRET.encode()).decode()}, 422),
])
def test_fixed_error_and_no_implicit_mode_or_identity(client, request_body, override, status):
    response = client.post(_ANALYZE, json={**request_body, **override}, headers=_AUTH)
    assert response.status_code == status and _SECRET not in response.text
    assert _SECRET not in get_runtime().audit.jsonl_path.read_text()
    assert not get_runtime().models.snapshot()["loaded"]


def test_only_export_explicit_and_valid_review(client, request_body):
    request = _export_request(request_body, [])
    valid = {"block_id": "docx-document-p0", "start": 1, "end": 3}
    for body in (request_body, {**request, "sha256": "0" * 64},
                 {**request, "redactions": [valid, valid]}):
        assert client.post(_EXPORT, json=body, headers=_AUTH).status_code in (400, 422)
    for bad in ({"start": True}, {"start": -1}, {"end": 1}, {"end": len(_TEXT) + 1},
                {"replacement": _SECRET}, {"block_id": _SECRET}):
        response = client.post(_EXPORT, json={**request, "redactions": [{**valid, **bad}]}, headers=_AUTH)
        assert response.status_code == 422 and _SECRET not in response.text
    assert _SECRET not in get_runtime().audit.jsonl_path.read_text()


def test_backend_failure_never_falls_back_or_discloses_text(client, request_body, monkeypatch, caplog):
    def fail():
        raise RuntimeError(_SECRET)

    runtime = get_runtime()
    monkeypatch.setattr(runtime.models, "_load_ner", fail)
    response = client.post(_ANALYZE, json=request_body, headers=_AUTH)
    assert response.status_code == 503 and response.json() == {"detail": "detector_unavailable"}
    assert _SECRET not in runtime.audit.jsonl_path.read_text() + caplog.text
    assert runtime.audit.query()[0]["status"] == "error"


@pytest.mark.parametrize("report", [
    DetectionReport("local_llm", ()), DetectionReport("non_llm", (), raw_llm_mentions=1),
    DetectionReport("non_llm", (DetectedSpan(_SECRET, 0, 1, "PERSON", ("rule",)),)),
    DetectionReport("non_llm", (DetectedSpan(_SECRET, 2, 2 + len(_SECRET), "PERSON", ("local_llm",)),)),
])
def test_reject_untrustworthy_detection(client, request_body, monkeypatch, report):
    monkeypatch.setattr(get_runtime().models, "_load_ner", lambda: (object(), "test-ner"))
    monkeypatch.setattr(documents, "detect_entities", lambda *a, **kw: report)
    response = client.post(_ANALYZE, json=request_body, headers=_AUTH)
    assert response.status_code == 503 and response.json() == {"detail": "invalid_detection"}


def test_fail_closed_when_audit_unavailable(client, request_body, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError(_SECRET)

    monkeypatch.setattr(get_runtime().audit, "emit", fail)
    response = client.post(_EXPORT, json=_export_request(request_body, []), headers=_AUTH)
    assert response.status_code == 503 and response.json() == {"detail": "audit_unavailable"}


def test_reversible_word_http_audit_and_failures(client, request_body, caplog, capsys, tmp_path):
    hit = _span()
    masks = [{"block_id": f"docx-document-p{i}", "start": hit.start, "end": hit.end} for i in (0, 1)]
    request = _export_request(request_body, masks)
    export = client.post(_REVERSIBLE, headers=_AUTH, json=request)
    assert export.status_code == 200 and export.headers["cache-control"] == "no-store"
    view = export.json()
    assert view.pop("applied_count") == 2 and set(view) == set(request_body) | {"mapping_base64"}
    doc = Document(BytesIO(base64.b64decode(view["data_base64"])))
    assert all("〔R" in p.text and _SECRET not in p.text for p in doc.paragraphs)
    restore = client.post(_RESTORE, headers=_AUTH, json=view)
    assert restore.status_code == 200 and restore.headers["cache-control"] == "no-store"
    result = restore.json()
    assert result["applied_count"] == 2 and "mapping_base64" not in result
    doc = Document(BytesIO(base64.b64decode(result["data_base64"])))
    assert [p.text for p in doc.paragraphs] == [_TEXT, _TEXT]
    for path, body, code in (
        (_REVERSIBLE, {**request, "sha256": "0" * 64}, 422),
        (_REVERSIBLE, {**request, "redactions": []}, 422),
        (_RESTORE, {**view, "mapping_base64": "!!"}, 400),
        (_RESTORE, {**view, "mapping_base64": request["data_base64"]}, 422),
        (_RESTORE, {**view, "password": _SECRET}, 400),
        (_RESTORE, {**view, "engine": "hybrid"}, 400),
    ):
        failure = client.post(path, json=body, headers=_AUTH)
        assert failure.status_code == code and set(failure.json()) == {"detail"}
        assert _SECRET not in failure.text
    runtime = get_runtime()
    assert not runtime.models.snapshot()["loaded"]
    records = runtime.audit.query(user_id="redactor_svc", capability="redaction")
    assert [(r["event"], r["entity_count"]) for r in records if r["status"] == "ok"] == [
        ("document_restore", 2), ("document_reversible", 2)]
    assert len([r for r in records if r["status"] == "error"]) == 6
    stdout, stderr = capsys.readouterr()
    for marker in (_SECRET, _TOKEN, "mapping_base64", view["mapping_base64"], "data_base64", masks[0]["block_id"]):
        assert marker not in caplog.text + stdout + stderr + json.dumps(records)
        for path in (runtime.audit.db_path, runtime.audit.jsonl_path):
            assert marker.encode() not in path.read_bytes()
    assert not list(tmp_path.rglob("*.docx"))


def test_recovery_audit_failure_withholds_material_and_restored_data(client, request_body, monkeypatch):
    request = _export_request(request_body, [{"block_id": "docx-document-p0", "start": 2, "end": 5}])
    valid = client.post(_REVERSIBLE, json=request, headers=_AUTH).json()
    valid.pop("applied_count")

    def fail(*args, **kwargs):
        raise OSError(_SECRET)

    monkeypatch.setattr(get_runtime().audit, "emit", fail)
    for path, payload in ((_REVERSIBLE, request), (_RESTORE, valid)):
        response = client.post(path, json=payload, headers=_AUTH)
        assert response.status_code == 503 and response.json() == {"detail": "audit_unavailable"}


@pytest.fixture
def resident(monkeypatch):
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread

    class Completion(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.calls.append((self.path, payload))
            result = self.server.answer
            self.send_response(self.server.code)
            if self.server.code == 307:
                self.send_header("Location", self.server.url + "/not-allowed")
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(result).encode())

    with HTTPServer(("127.0.0.1", 0), Completion) as server:
        server.url = f"http://127.0.0.1:{server.server_port}"
        server.calls = []
        server.code = 200
        server.answer = {
            "model": "review-fixture",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {
                "role": "assistant",
                "content": json.dumps({"entities": [{"quote": _SECRET, "category": "PERSON"}]}),
            }}],
        }
        for lang in ("ZH", "EN"):
            monkeypatch.delenv("LEGAL_REVIEW_LLM_" + lang + "_URL", raising=False)
            monkeypatch.delenv("LEGAL_REVIEW_LLM_" + lang + "_MODEL", raising=False)
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
        monkeypatch.setenv("NO_PROXY", "")
        worker = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.parametrize(("engine", "language"), [("local_llm", "en"), ("hybrid", "zh")])
def test_resident_llm_review_reversible_round_trip(client, request_body, monkeypatch, resident, engine, language):
    class NER:
        def healthcheck(self):
            pass

        def recognize(self, text, lang):
            return []

    models = get_runtime().models
    monkeypatch.setattr(models, "_load_ner", lambda: (NER(), "synthetic"))
    prefix = f"LEGAL_REVIEW_LLM_{language.upper()}"
    monkeypatch.setenv(prefix + "_URL", resident.url)
    monkeypatch.setenv(prefix + "_MODEL", resident.answer["model"])
    request = {**request_body, "engine": engine, "language": language}
    response = client.post(_ANALYZE, headers=_AUTH, json=request)
    assert response.status_code == 200
    detection = response.json()
    assert detection["engine"] == engine
    assert len(detection["spans"]) == 2
    assert [item["slot_id"] for item in models.snapshot()["loaded"]] == (
        ["ner:legal-zh-en"] if engine == "hybrid" else [])
    assert len(resident.calls) == 2
    for path, payload in resident.calls:
        assert path == "/v1/chat/completions" and payload["model"] == resident.answer["model"]
        assert payload["response_format"]["type"] == "json_schema"
        assert _SECRET in payload["messages"][1]["content"]
    masks = [{k: s[k] for k in ("block_id", "start", "end")} for s in detection["spans"]]
    assert all(_TEXT[s["start"]:s["end"]] == _SECRET for s in masks)
    monkeypatch.delenv(prefix + "_URL")
    output = client.post(_REVERSIBLE, headers=_AUTH, json=_export_request(request_body, masks)).json()
    assert output.pop("applied_count") == 2
    recovered = client.post(_RESTORE, headers=_AUTH, json=output).json()
    assert all(p.text == _TEXT for p in Document(BytesIO(base64.b64decode(recovered["data_base64"]))).paragraphs)
    assert len(resident.calls) == 2
    runtime = get_runtime()
    assert runtime.audit.query()[-1]["engine_mode"] == engine
    for marker in (_SECRET, resident.url, resident.answer["model"], output["mapping_base64"]):
        assert marker not in runtime.audit.jsonl_path.read_text()
        assert marker.encode() not in runtime.audit.db_path.read_bytes()


def test_llm_requires_opt_in_and_rejects_untrusted_routes(client, request_body, monkeypatch, resident):
    request = {**request_body, "engine": "local_llm", "language": "en"}
    assert client.post(_ANALYZE, json=request, headers=_AUTH).status_code == 400
    monkeypatch.setenv("LEGAL_REVIEW_LLM_EN_MODEL", "review-fixture")
    for url in ("http://example.invalid:8000", "http://127.0.0.1:8080@localhost:8080",
                resident.url + "/anything", resident.url + "?token=x", "http://127.0.0.1:65536"):
        monkeypatch.setenv("LEGAL_REVIEW_LLM_EN_URL", url)
        assert client.post(_ANALYZE, json=request, headers=_AUTH).status_code == 400
    monkeypatch.setenv("LEGAL_REVIEW_LLM_EN_URL", resident.url)
    for language in ("zh", "auto", None):
        assert client.post(_ANALYZE, json={**request, "language": language}, headers=_AUTH).status_code == 400
    for path in (_REVERSIBLE, _EXPORT, _RESTORE):
        assert client.post(path, json=request, headers=_AUTH).status_code == 400
    assert resident.calls == []


def test_llm_rejects_redirects_wrong_model_truncation_and_invalid_entities(
        client, request_body, monkeypatch, resident, caplog):
    monkeypatch.setenv("LEGAL_REVIEW_LLM_EN_MODEL", "review-fixture")
    monkeypatch.setenv("LEGAL_REVIEW_LLM_EN_URL", resident.url)
    request = {**request_body, "engine": "local_llm", "language": "en"}
    valid = resident.answer
    first = valid["choices"][0]
    for reply in (
        {**valid, "model": "another-model"},
        {"choices": valid["choices"]},
        {**valid, "choices": [{**first, "finish_reason": "length"}]},
        {**valid, "choices": []},
        *({**valid, "choices": [{**first, "message": {"role": "assistant", "content": bad}}]}
          for bad in ("", '{"entities":[', '{"entities":[{}]}', '{"entities":[],"entities":[]}',
                      '{"entities":[],"output_text":"rewritten"}')),
        None,
    ):
        resident.answer = reply
        resident.code = 200 if reply else 307
        response = client.post(_ANALYZE, json=request, headers=_AUTH)
        assert response.status_code == 503 and response.json() == {"detail": "detector_unavailable"}
    assert len(resident.calls) == 10
    assert all(r["engine_mode"] == "local_llm" and r["status"] == "error"
               for r in get_runtime().audit.query())
    assert _SECRET not in caplog.text + get_runtime().audit.jsonl_path.read_text()


def test_ambiguous_text_recovery_refused_without_logging_values(client, caplog, capsys):
    alias = "邮箱1〔E01〕"
    body = {"redacted_text": alias + alias, "mapping": {"schema": "text-mapping-v1",
            "groups": [{"alias": alias, "original": _SECRET}]}}
    response = client.post("/v1/redaction/restore_text", headers=_AUTH, json=body)
    assert response.status_code == 422 and response.json() == {"detail": "invalid_text_recovery"}
    assert response.headers["cache-control"] == "no-store"
    audit = get_runtime().audit
    row, = audit.query(user_id="redactor_svc", capability="redaction")
    assert row["status"] == "error" and row["event"] == "restore_text"
    response = client.post("/v1/redaction/restore_text", headers=_AUTH,
                           json={**body, "redacted_text": alias})
    assert response.status_code == 200 and response.json() == {"restored_text": _SECRET}
    assert response.headers["cache-control"] == "no-store"
    stdout, stderr = capsys.readouterr()
    for value in (_TOKEN, _SECRET, alias):
        assert value not in caplog.text + stdout + stderr
        for path in (audit.db_path, audit.jsonl_path):
            assert value.encode() not in path.read_bytes()
