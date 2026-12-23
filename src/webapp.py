# -*- coding: utf-8 -*-
"""Local review workbench bound to 127.0.0.1."""

from __future__ import annotations

from pathlib import Path
import tempfile
import uuid

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .dictionaries import DictionarySet
from .pipeline import (
    build_groups,
    confirm_all,
    detect_document,
    export_detected,
    restore_any,
)
from .presets import get_preset
from .review import OccurrenceStatus, ReviewAction, SourceLocation

APP = FastAPI(title="Legal Document Redactor — Local LLM Workbench")
_SESSIONS: dict[str, dict] = {}
_STATIC = Path(__file__).resolve().parent / "web"


@APP.get("/", response_class=HTMLResponse)
def index():
    return (_STATIC / "index.html").read_text(encoding="utf-8")


@APP.post("/api/detect")
async def api_detect(
    file: UploadFile = File(...),
    preset: str = Form("ai_review"),
    use_llm: str = Form("true"),
):
    suffix = Path(file.filename or "upload.txt").suffix.lower() or ".txt"
    tmp = Path(tempfile.mkdtemp(prefix="ldr-")) / f"source{suffix}"
    tmp.write_bytes(await file.read())
    detection = detect_document(
        tmp,
        use_llm=use_llm.lower() != "false",
        dictionaries=DictionarySet(),
        preset=get_preset(preset),
    )
    session_id = uuid.uuid4().hex
    _SESSIONS[session_id] = {
        "detection": detection,
        "source": tmp,
        "preset": preset,
    }
    original = "\n\n".join(block.text for block in detection.document.blocks)
    return {
        "session_id": session_id,
        "filename": file.filename,
        "original": original,
        "model": detection.llm_model,
        "languages": detection.languages,
        "entities": [
            {
                "id": item.id,
                "text": item.text,
                "category": item.category,
                "status": item.status.value,
                "origin": item.origin,
                "sources": list(item.sources),
                "block": item.location.block_id,
                "start": item.location.start,
                "end": item.location.end,
            }
            for item in detection.session.occurrences
        ],
    }


def _session(session_id: str) -> dict:
    if session_id not in _SESSIONS:
        raise HTTPException(404, "session not found")
    return _SESSIONS[session_id]


@APP.post("/api/decide")
def api_decide(payload: dict):
    state = _session(payload["session_id"])
    action = ReviewAction.CONFIRM if payload.get("action") == "confirm" else ReviewAction.REJECT
    state["detection"].session.decide(action, payload["ids"])
    return {"ok": True}


@APP.post("/api/boundary")
def api_boundary(payload: dict):
    state = _session(payload["session_id"])
    session = state["detection"].session
    current = session.get(payload["id"])
    location = SourceLocation(
        current.location.format,
        current.location.block_id,
        current.location.path,
        int(payload["start"]),
        int(payload["end"]),
    )
    session.adjust_boundary(payload["id"], location)
    return {"ok": True, "text": session.get(payload["id"]).text}


@APP.post("/api/add")
def api_add(payload: dict):
    state = _session(payload["session_id"])
    session = state["detection"].session
    block_id = payload["block"]
    block = next(item for item in session.blocks if item.id == block_id)
    location = SourceLocation(block.format, block.id, block.path, int(payload["start"]), int(payload["end"]))
    session.add_manual(category=payload.get("category") or "PERSON", locations=[location])
    return {"ok": True}


@APP.post("/api/export")
def api_export(payload: dict):
    state = _session(payload["session_id"])
    detection = state["detection"]
    pending = [item.id for item in detection.session.occurrences if item.status is OccurrenceStatus.PENDING]
    if pending:
        raise HTTPException(400, "仍有未复核候选")
    preset = get_preset(payload.get("preset") or state["preset"])
    out_dir = Path(tempfile.mkdtemp(prefix="ldr-out-"))
    output = out_dir / f"redacted{state['source'].suffix}"
    mapping = out_dir / "mapping.enc"
    result = export_detected(
        detection,
        output_path=output,
        mapping_path=mapping,
        password=payload["password"],
        preset=preset,
        auto_confirm=False,
    )
    preview = ""
    if output.suffix == ".txt":
        preview = output.read_text(encoding="utf-8-sig")
    elif output.suffix == ".pdf":
        from .pdf_workflow import extract_pdf_text
        preview = extract_pdf_text(output)
    else:
        preview = "\n".join(block.text for block in detection.session.blocks)
        # Best-effort preview from confirmed replacements.
        groups = build_groups(
            detection.session,
            mode=preset.replacement_mode,
            source_text=preview,
        )
        for group in groups:
            for oid in group.occurrence_ids:
                item = detection.session.get(oid)
                preview = preview.replace(item.text, group.emitted_text)
    state["export"] = {"output": output, "mapping": mapping}
    return {"preview": preview, "residual": result["residual"], "download": str(output)}


@APP.post("/api/restore")
async def api_restore(
    masked: UploadFile = File(...),
    mapping: UploadFile = File(...),
    password: str = Form(...),
):
    tmp = Path(tempfile.mkdtemp(prefix="ldr-restore-"))
    masked_path = tmp / (masked.filename or "masked.txt")
    mapping_path = tmp / "mapping.enc"
    output_path = tmp / f"restored{masked_path.suffix if masked_path.suffix != '.pdf' else '.txt'}"
    masked_path.write_bytes(await masked.read())
    mapping_path.write_bytes(await mapping.read())
    restore_any(
        masked_path=masked_path,
        mapping_path=mapping_path,
        output_path=output_path,
        password=password,
    )
    text = output_path.read_text(encoding="utf-8", errors="ignore") if output_path.suffix in {".txt", ".pdf"} else ""
    return JSONResponse({"restored": str(output_path), "preview": text[:4000]})


def serve(host: str = "127.0.0.1", port: int = 8765) -> None:
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError("审阅工作台只允许绑定 127.0.0.1 / localhost。")
    import uvicorn

    uvicorn.run(APP, host=host, port=port, log_level="info")


if _STATIC.exists():
    APP.mount("/static", StaticFiles(directory=_STATIC), name="static")
