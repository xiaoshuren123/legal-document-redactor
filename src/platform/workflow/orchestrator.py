# -*- coding: utf-8 -*-
"""Declarative cross-capability workflow runner. Plugins never import each other."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from .envelope import DocumentEnvelope

StepHandler = Callable[[DocumentEnvelope, dict], DocumentEnvelope]


class WorkflowOrchestrator:
    def __init__(self) -> None:
        self._steps: dict[str, StepHandler] = {}
        self._workflows: dict[str, dict] = {}

    def register_step(self, name: str, handler: StepHandler) -> None:
        self._steps[name] = handler

    def register_workflow(self, name: str, steps: list[str], *, description: str = "") -> None:
        self._workflows[name] = {"name": name, "steps": list(steps), "description": description}

    def list_workflows(self) -> list[dict]:
        return list(self._workflows.values())

    def run(self, name: str, envelope: DocumentEnvelope, params: dict | None = None) -> DocumentEnvelope:
        spec = self._workflows[name]
        current = envelope
        for step in spec["steps"]:
            handler = self._steps[step]
            current = handler(current, params or {})
            current.provenance.append({"step": step, "workflow": name})
        return current


def register_builtin_workflows(orchestrator: WorkflowOrchestrator) -> None:
    orchestrator.register_step("ocr.extract_with_bbox", _ocr_extract)
    orchestrator.register_step("redaction.detect", _redact_detect)
    orchestrator.register_step("redaction.apply_bbox_mask", _redact_bbox)
    orchestrator.register_step("redaction.mask", _redact_mask)
    orchestrator.register_step("translation.en_to_zh", _translate_stub)
    orchestrator.register_step("redaction.restore", _restore_stub)
    orchestrator.register_workflow(
        "scanned_pdf_redact",
        ["ocr.extract_with_bbox", "redaction.detect", "redaction.apply_bbox_mask"],
        description="OCR a scanned PDF, detect entities, and apply pixel masks.",
    )
    orchestrator.register_workflow(
        "en_contract_safe_translate",
        ["redaction.detect", "redaction.mask", "translation.en_to_zh", "redaction.restore"],
        description="Mask English contract identifiers, translate, then restore.",
    )


def _ocr_extract(envelope: DocumentEnvelope, params: dict) -> DocumentEnvelope:
    import fitz

    from ...ocr_engine import ocr_image_bytes

    path = Path(envelope.source_uri)
    document = fitz.open(path)
    blocks = []
    try:
        for page_index, page in enumerate(document):
            pix = page.get_pixmap(dpi=160)
            for box in ocr_image_bytes(pix.tobytes("png")):
                blocks.append({
                    "page": page_index,
                    "bbox": [box.x0, box.y0, box.x1, box.y1],
                    "text": box.text,
                    "confidence": box.confidence,
                })
    finally:
        document.close()
    envelope.blocks = blocks
    envelope.metadata["ocr_text"] = "\n".join(item["text"] for item in blocks)
    return envelope


def _redact_detect(envelope: DocumentEnvelope, params: dict) -> DocumentEnvelope:
    from ...engines.detect import detect_entities

    text = envelope.metadata.get("ocr_text") or envelope.metadata.get("text") or ""
    report = detect_entities(text, engine=params.get("engine", "non_llm"), require_models=params.get("require_models", True))
    envelope.annotations = [
        {
            "start": span.start,
            "end": span.end,
            "category": span.category,
            "canonical_id": span.canonical or span.text,
            "needs_review": span.needs_review,
            "text": span.text,
        }
        for span in report.spans
    ]
    envelope.metadata["entity_count"] = len(report.spans)
    envelope.metadata["needs_review_count"] = sum(1 for span in report.spans if span.needs_review)
    return envelope


def _redact_bbox(envelope: DocumentEnvelope, params: dict) -> DocumentEnvelope:
    import fitz

    source = Path(envelope.source_uri)
    output = Path(params.get("output_path") or source.with_suffix(".redacted.pdf"))
    document = fitz.open(source)
    try:
        needles = [item.get("text") or "" for item in envelope.annotations]
        for page in document:
            for block in envelope.blocks:
                if any(needle and needle in (block.get("text") or "") for needle in needles):
                    rect = fitz.Rect(*block["bbox"])
                    page.add_redact_annot(rect, fill=(0, 0, 0))
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
        document.save(output)
    finally:
        document.close()
    envelope.artifacts.append({"kind": "redacted_pdf", "uri": str(output)})
    return envelope


def _redact_mask(envelope: DocumentEnvelope, params: dict) -> DocumentEnvelope:
    from ...engines.redact import redact_text

    text = envelope.metadata.get("text") or ""
    result = redact_text(text, engine=params.get("engine", "non_llm"), require_models=params.get("require_models", False))
    envelope.metadata["masked_text"] = result.redacted_text
    envelope.metadata["mapping"] = result.mapping
    return envelope


def _translate_stub(envelope: DocumentEnvelope, params: dict) -> DocumentEnvelope:
    masked = envelope.metadata.get("masked_text") or ""
    envelope.metadata["translated_text"] = masked
    envelope.metadata["translation_note"] = "placeholder until translation capability is registered"
    return envelope


def _restore_stub(envelope: DocumentEnvelope, params: dict) -> DocumentEnvelope:
    from ...engines.redact import restore_text

    translated = envelope.metadata.get("translated_text") or ""
    mapping = envelope.metadata.get("mapping") or {}
    envelope.metadata["restored_text"] = restore_text(translated, mapping)
    return envelope
