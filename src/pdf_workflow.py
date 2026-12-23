# -*- coding: utf-8 -*-
"""Native PDF load, physical redaction, OCR fallback, residual check, and restore."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path

from .review import DocumentBlock, EntityGroup, ReviewSession, apply_location_replacements


@dataclass(frozen=True)
class PdfDocument:
    blocks: tuple[DocumentBlock, ...]
    sha256: str
    scanned: bool
    ocr_boxes: tuple = ()


def _page_text(page) -> str:
    return page.get_text("text") or ""


def is_scanned_pdf(path: str | Path) -> bool:
    import pymupdf

    document = pymupdf.open(path)
    try:
        total = 0
        for page in document:
            total += len(_page_text(page).strip())
            if total >= 10:
                return False
        return True
    finally:
        document.close()


def load_pdf_document(path: str | Path) -> PdfDocument:
    import pymupdf

    file_path = Path(path)
    data = file_path.read_bytes()
    scanned = is_scanned_pdf(file_path)
    blocks: list[DocumentBlock] = []
    ocr_boxes = ()
    if scanned:
        from .ocr_engine import ocr_pdf

        boxes, text = ocr_pdf(file_path)
        ocr_boxes = tuple(boxes)
        blocks.append(DocumentBlock(id="pdf-ocr-body", format="pdf", path="pdf/ocr", text=text))
    else:
        document = pymupdf.open(file_path)
        try:
            for index, page in enumerate(document):
                text = _page_text(page)
                if not text.strip():
                    continue
                blocks.append(
                    DocumentBlock(
                        id=f"pdf-page-{index}",
                        format="pdf",
                        path=f"pdf/page-{index}",
                        text=text,
                    )
                )
        finally:
            document.close()
    if not blocks:
        raise ValueError("PDF 没有可提取文本，且 OCR 未识别到内容。")
    return PdfDocument(
        blocks=tuple(blocks),
        sha256=hashlib.sha256(data).hexdigest(),
        scanned=scanned,
        ocr_boxes=ocr_boxes,
    )


def extract_pdf_text(path: str | Path) -> str:
    document = load_pdf_document(path)
    return "\n".join(block.text for block in document.blocks)


def _redact_digital(source: Path, output: Path, replacements: list[tuple[str, str]], *, blackout: bool) -> None:
    import pymupdf

    document = pymupdf.open(source)
    try:
        for page in document:
            for original, alias in replacements:
                if not original:
                    continue
                rects = page.search_for(original)
                for rect in rects:
                    if blackout:
                        page.add_redact_annot(rect, fill=(0, 0, 0))
                    else:
                        page.add_redact_annot(rect, text=alias, fill=(1, 1, 1), fontsize=8)
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE)
        document.save(output, garbage=4, deflate=True, clean=True)
    finally:
        document.close()


def _redact_scanned(source: Path, output: Path, originals: list[str], ocr_boxes) -> None:
    import pymupdf

    document = pymupdf.open(source)
    try:
        for page_index, page in enumerate(document):
            for box in ocr_boxes:
                if box.page != page_index:
                    continue
                if any(original and original in box.text for original in originals):
                    rect = pymupdf.Rect(box.x0, box.y0, box.x1, box.y1)
                    page.add_redact_annot(rect, fill=(0, 0, 0))
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS)
        document.save(output, garbage=4, deflate=True, clean=True)
    finally:
        document.close()


def export_reviewed_pdf(
    *,
    source_path: str | Path,
    output_path: str | Path,
    session: ReviewSession,
    groups: list[EntityGroup] | tuple[EntityGroup, ...],
    blackout: bool = False,
) -> Path:
    source = Path(source_path)
    output = Path(output_path)
    document = load_pdf_document(source)
    if session.blocks != document.blocks:
        raise ValueError("源文件已变化，或 ReviewSession 不属于该 PDF。")
    replacement = apply_location_replacements(session.blocks, session.occurrences, groups)
    pairs = []
    originals = []
    for group in replacement.mapping.groups:
        for original in group.original_values:
            pairs.append((original, group.emitted_text))
            originals.append(original)
    # Longest first so shorter aliases do not steal matches.
    pairs.sort(key=lambda item: len(item[0]), reverse=True)
    if document.scanned:
        _redact_scanned(source, output, originals, document.ocr_boxes)
    else:
        _redact_digital(source, output, pairs, blackout=blackout)
    leaked = pdf_text_leaks(output, originals)
    if leaked:
        raise ValueError("PDF 文本层仍可提取到已确认敏感原文：" + "、".join(leaked[:8]))
    return output


def pdf_text_leaks(path: str | Path, originals: list[str] | tuple[str, ...]) -> list[str]:
    import pymupdf

    document = pymupdf.open(path)
    try:
        text = "\n".join(_page_text(page) for page in document)
    finally:
        document.close()
    leaked = []
    for value in originals:
        if value and value in text:
            leaked.append(value)
    return leaked


def restore_pdf_text(masked_path: str | Path, mapping) -> str:
    text = extract_pdf_text(masked_path)
    # Longer aliases first.
    groups = sorted(mapping.groups, key=lambda group: len(group.emitted_text), reverse=True)
    for group in groups:
        original = group.original_values[0] if group.original_values else ""
        if original:
            text = text.replace(group.emitted_text, original)
    return text
