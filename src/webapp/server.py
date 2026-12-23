# -*- coding: utf-8 -*-
"""Local-only Flask review workbench bound to 127.0.0.1 by default."""

from __future__ import annotations

from pathlib import Path
import tempfile
import uuid

from flask import Flask, jsonify, request, send_from_directory

from ..engine.dictionaries import DictionaryStore
from ..engine.grouping import build_groups
from ..engine.pipeline import build_review_session
from ..engine.presets import PRESETS
from ..review import OccurrenceStatus, ReplacementMode, ReviewAction
from ..workflow_registry import _doc_blocks, export_reviewed, load_document, restore_reviewed


STATIC_DIR = Path(__file__).resolve().parent / "static"
SESSIONS: dict[str, dict] = {}


def create_app() -> Flask:
    app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="/static")

    @app.get("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html")

    @app.get("/api/presets")
    def presets():
        return jsonify(
            [
                {
                    "id": item.id,
                    "label": item.label,
                    "description": item.description,
                }
                for item in PRESETS.values()
            ]
        )

    @app.post("/api/recognize")
    def recognize():
        uploaded = request.files.get("file")
        if uploaded is None or not uploaded.filename:
            return jsonify({"error": "请上传文件"}), 400
        preset_id = request.form.get("preset") or None
        workdir = Path(tempfile.mkdtemp(prefix="ldmp-web-"))
        source = workdir / Path(uploaded.filename).name
        uploaded.save(source)
        document = load_document(str(source))
        review = build_review_session(
            _doc_blocks(document),
            dictionaries=DictionaryStore(),
            require_model=True,
            preset_id=preset_id,
        )
        session_id = uuid.uuid4().hex
        SESSIONS[session_id] = {
            "source": source,
            "document": document,
            "review": review,
            "workdir": workdir,
        }
        original = "\n\n".join(block.text for block in _doc_blocks(document))
        return jsonify(
            {
                "session_id": session_id,
                "language": review.language,
                "original": original,
                "entities": [_serialize_occurrence(item) for item in review.session.occurrences],
            }
        )

    @app.post("/api/decide")
    def decide():
        payload = request.get_json(force=True)
        session = _session(payload.get("session_id"))
        action = ReviewAction(payload["action"])
        session["review"].session.decide(action, payload["occurrence_ids"])
        return jsonify({"ok": True, "complete": session["review"].session.is_review_complete})

    @app.post("/api/export")
    def export():
        payload = request.get_json(force=True)
        bundle = _session(payload.get("session_id"))
        review_session = bundle["review"].session
        pending = [
            item.id
            for item in review_session.occurrences
            if item.status is OccurrenceStatus.PENDING
        ]
        if pending:
            return jsonify({"error": "仍有未复核候选", "pending": pending}), 400
        if not review_session.occurrences:
            review_session.confirm_no_candidates()
        groups = build_groups(
            review_session,
            replacement_mode=ReplacementMode(payload.get("mode", "marked_alias")),
            irreversible=bool(payload.get("irreversible")),
        )
        source: Path = bundle["source"]
        stamp = uuid.uuid4().hex[:8]
        output = bundle["workdir"] / f"{source.stem}_redacted_{stamp}{source.suffix}"
        mapping = bundle["workdir"] / f"{source.stem}_{stamp}.mapping.enc"
        export_reviewed(
            source_path=str(source),
            output_path=str(output),
            mapping_path=str(mapping),
            session=review_session,
            groups=groups,
            password=payload["password"],
        )
        redacted_doc = load_document(str(output))
        preview = "\n\n".join(block.text for block in _doc_blocks(redacted_doc))
        bundle["output"] = output
        bundle["mapping"] = mapping
        return jsonify({"preview": preview, "output": str(output), "mapping": str(mapping)})

    @app.post("/api/restore")
    def restore():
        payload = request.get_json(force=True)
        bundle = _session(payload.get("session_id"))
        source: Path = bundle["source"]
        restored = bundle["workdir"] / f"{source.stem}_restored_{uuid.uuid4().hex[:8]}{source.suffix}"
        restore_reviewed(
            masked_path=str(bundle["output"]),
            mapping_path=str(bundle["mapping"]),
            output_path=str(restored),
            password=payload["password"],
        )
        document = load_document(str(restored))
        preview = "\n\n".join(block.text for block in _doc_blocks(document))
        return jsonify({"preview": preview, "output": str(restored)})

    return app


def _session(session_id: str | None) -> dict:
    if not session_id or session_id not in SESSIONS:
        raise KeyError("会话不存在或已过期")
    return SESSIONS[session_id]


def _serialize_occurrence(item) -> dict:
    return {
        "id": item.id,
        "text": item.text,
        "category": item.category,
        "origin": item.origin,
        "sources": list(item.sources),
        "confidence": item.confidence,
        "status": item.status.value,
        "block_id": item.location.block_id,
        "start": item.location.start,
        "end": item.location.end,
        "group_id": item.group_id,
    }


def serve(host: str = "127.0.0.1", port: int = 8765) -> None:
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError("工作台只允许绑定本机回环地址。")
    app = create_app()
    app.run(host=host, port=port, debug=False, use_reloader=False)
