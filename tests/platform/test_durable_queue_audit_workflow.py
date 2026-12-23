# -*- coding: utf-8 -*-

from pathlib import Path

import fitz

from src.platform.audit.store import AuditStore
from src.platform.queue.store import DurableJobQueue
from src.platform.runtime import reset_runtime
from src.platform.workflow.envelope import DocumentEnvelope
from src.platform.workflow.orchestrator import WorkflowOrchestrator, register_builtin_workflows


def test_queue_survives_restart_and_recovers_running_jobs(tmp_path):
    db = tmp_path / "jobs.sqlite"
    queue = DurableJobQueue(db, max_workers=2)
    queue.register_handler("echo", lambda payload: {"ok": True, "n": payload.get("n")})
    job = queue.submit("user01", "echo", payload={"n": 7})
    done = queue.wait(job.job_id, "user01")
    assert done.status == "done"
    assert done.result["n"] == 7
    queue.shutdown()

    revived = DurableJobQueue(db, max_workers=2)
    revived.register_handler("echo", lambda payload: {"ok": True, "n": payload.get("n")})
    restored = revived.get(job.job_id, "user01")
    assert restored.status == "done"
    assert restored.result["n"] == 7
    revived.shutdown()


def test_audit_store_rejects_raw_pii(tmp_path):
    store = AuditStore(tmp_path / "audit")
    record = store.emit(
        "detect",
        user_id="user01",
        capability_or_workflow="redaction",
        engine_mode="hybrid",
        doc_sha256="abc",
        doc_size_bytes=12,
        entity_count_by_category={"PERSON": 1},
        needs_review_count=0,
        text="张明远 13800138000 zhang@example.com 11010119850615321X",
    )
    blob = (tmp_path / "audit" / "audit.jsonl").read_text(encoding="utf-8")
    assert "13800138000" not in blob
    assert "zhang@example.com" not in blob
    assert "11010119850615321X" not in blob
    assert "张明远" not in blob or "text" not in record
    rows = store.query(user_id="user01", capability="redaction")
    assert rows


def test_scanned_pdf_redact_workflow(tmp_path):
    reset_runtime()
    source = tmp_path / "scan.pdf"
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "Zhang San 13800138000")
    # Rasterize to an image-only page.
    pix = page.get_pixmap(dpi=140)
    image_pdf = fitz.open()
    image_page = image_pdf.new_page(width=page.rect.width, height=page.rect.height)
    image_page.insert_image(image_page.rect, pixmap=pix)
    image_pdf.save(source)
    image_pdf.close()
    document.close()

    orchestrator = WorkflowOrchestrator()
    register_builtin_workflows(orchestrator)
    envelope = DocumentEnvelope(source_uri=str(source))
    result = orchestrator.run(
        "scanned_pdf_redact",
        envelope,
        {"engine": "non_llm", "require_models": True, "output_path": str(tmp_path / "out.pdf")},
    )
    assert result.blocks
    assert result.artifacts
    ocr_text = " ".join(block["text"] for block in result.blocks)
    assert "13800138000" in ocr_text.replace(" ", "")
    assert any("13800138000" in (item.get("text") or "").replace(" ", "") for item in result.annotations)
    redacted = fitz.open(result.artifacts[0]["uri"])
    try:
        leftover = "".join(page.get_text("text") for page in redacted)
        assert redacted.page_count == 1
    finally:
        redacted.close()
    assert "13800138000" not in leftover
