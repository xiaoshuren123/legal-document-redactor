# -*- coding: utf-8 -*-
"""Native PDF redaction: digital text-layer removal and scanned OCR masks."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import os
from pathlib import Path
import unicodedata
from typing import Callable, Iterable

from .crypto import decrypt_mapping_any, encrypt_mapping_current
from .ocr_engine import ocr_available, ocr_image_bytes
from .review import (
    DocumentBlock,
    EntityGroup,
    MappingData,
    MappingGroup,
    MappingOccurrence,
    ReplacementMode,
    ReviewSession,
    apply_location_replacements,
)
from .txt_workflow import (
    _exclude_generated_token_hits,
    _generated_spans,
    _mapping_mode,
    _restore_blocks,
    _scan_residuals,
    _validate_review_complete,
    _validate_residual_scan,
    _verify_natural_alias_source_scan,
)


class PdfWorkflowStatus(str, Enum):
    PDF_VERIFIED = "pdf_verified"
    RESTORED_VERIFIED = "restored_verified"
    RESTORED_WITH_RISK = "restored_with_risk"


@dataclass(frozen=True)
class PdfDocument:
    blocks: tuple[DocumentBlock, ...]
    sha256: str
    scanned: bool
    page_count: int


@dataclass(frozen=True)
class PdfExportResult:
    status: PdfWorkflowStatus
    output_path: Path
    mapping_path: Path
    token_count: int


@dataclass(frozen=True)
class PdfRestoreResult:
    status: PdfWorkflowStatus
    output_path: Path
    diagnostics: tuple = ()


def _open_pdf(path: str | Path):
    import fitz

    return fitz.open(path)


def is_scanned_pdf(path: str | Path) -> bool:
    document = _open_pdf(path)
    try:
        if document.page_count == 0:
            return False
        chars = 0
        for index, page in enumerate(document):
            if index >= 3:
                break
            chars += len((page.get_text("text") or "").strip())
        return chars < 10
    finally:
        document.close()


def load_pdf_document(path: str | os.PathLike[str]) -> PdfDocument:
    file_path = Path(path)
    data = file_path.read_bytes()
    document = _open_pdf(file_path)
    blocks: list[DocumentBlock] = []
    scanned = True
    try:
        for page_index, page in enumerate(document):
            text = _normalize_pdf_text(page.get_text("text") or "")
            if text.strip():
                scanned = False
                blocks.append(
                    DocumentBlock(
                        id=f"pdf-page-{page_index}",
                        format="pdf",
                        path=f"pdf/page-{page_index}",
                        text=text,
                    )
                )
            elif ocr_available():
                pix = page.get_pixmap(dpi=180)
                ocr_boxes = ocr_image_bytes(pix.tobytes("png"))
                ocr_text = "\n".join(box.text for box in ocr_boxes)
                if ocr_text.strip():
                    blocks.append(
                        DocumentBlock(
                            id=f"pdf-page-{page_index}-ocr",
                            format="pdf",
                            path=f"pdf/page-{page_index}/ocr",
                            text=ocr_text,
                        )
                    )
        if not blocks:
            raise ValueError("PDF 不包含可识别文本，且 OCR 未提取到内容。")
        return PdfDocument(
            blocks=tuple(blocks),
            sha256=hashlib.sha256(data).hexdigest(),
            scanned=scanned,
            page_count=document.page_count,
        )
    finally:
        document.close()


def _normalize_pdf_text(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text)
    return (
        folded.replace("\u2010", "-")
        .replace("\u2011", "-")
        .replace("\u2012", "-")
        .replace("\u2013", "-")
        .replace("\u2014", "-")
        .replace("\u2212", "-")
    )


def _search_rects(page, needle: str):
    if not needle:
        return []
    rects = list(page.search_for(needle) or [])
    if rects:
        return rects
    compact = needle.replace("\n", "")
    if compact != needle:
        rects = list(page.search_for(compact) or [])
        if rects:
            return rects
    for variant in _dash_variants(needle):
        rects = list(page.search_for(variant) or [])
        if rects:
            return rects
    return _search_rects_nfkc(page, needle)


def _dash_variants(needle: str) -> tuple[str, ...]:
    if "-" not in needle and "‐" not in needle:
        return ()
    variants = []
    for dash in ("‐", "‑", "–", "—", "−"):
        variants.append(needle.replace("-", dash))
    variants.append(needle.replace("‐", "-").replace("‑", "-").replace("–", "-"))
    return tuple(dict.fromkeys(variants))


def _search_rects_nfkc(page, needle: str):
    """Locate spans after NFKC folding so compatibility ideographs still redact."""
    import fitz

    target = unicodedata.normalize("NFKC", needle)
    if not target:
        return []
    found = []
    raw = page.get_text("rawdict")
    for block in raw.get("blocks", []):
        for line in block.get("lines", []):
            chars = []
            for span in line.get("spans", []):
                for char in span.get("chars", []):
                    chars.append(char)
            if not chars:
                continue
            raw_text = "".join(char.get("c", "") for char in chars)
            norm = unicodedata.normalize("NFKC", raw_text)
            # Map normalized index back to raw char index approximately 1:1 after NFKC.
            if len(norm) != len(chars):
                if target in norm:
                    found.append(fitz.Rect(line["bbox"]))
                continue
            start = 0
            while True:
                index = norm.find(target, start)
                if index < 0:
                    break
                first = chars[index]["bbox"]
                last = chars[index + len(target) - 1]["bbox"]
                found.append(fitz.Rect(first[0], first[1], last[2], last[3]))
                start = index + len(target)
    return found


def _cjk_fontfile() -> str:
    candidates = (
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
    )
    for path in candidates:
        if os.path.exists(path):
            return path
    return ""


def _apply_digital_redactions(source: Path, output: Path, replacements: list[tuple[str, str]], *, irreversible: bool) -> None:
    import fitz

    document = fitz.open(source)
    fontfile = _cjk_fontfile()
    try:
        for page in document:
            overlays: list[tuple] = []
            occupied: list = []
            for original, replacement in replacements:
                for rect in _search_rects(page, original):
                    occupied.append(rect)
                    page.add_redact_annot(rect, fill=(0, 0, 0) if irreversible else (1, 1, 1))
                    if not irreversible:
                        overlays.append((fitz.Rect(rect), replacement))
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
            if overlays:
                fontname = "china-s"
                if fontfile:
                    try:
                        page.insert_font(fontname="ldmpfont", fontfile=fontfile)
                        fontname = "ldmpfont"
                    except Exception:
                        fontname = "china-s"
                for rect, replacement in overlays:
                    fontsize = max(8, min(12, rect.height * 0.8))
                    page.insert_text(
                        (rect.x0, rect.y1 - 1),
                        replacement,
                        fontsize=fontsize,
                        fontname=fontname,
                        color=(0, 0, 0),
                    )
        document.save(output, garbage=4, deflate=True, clean=True)
    finally:
        document.close()


def _apply_ocr_redactions(source: Path, output: Path, originals: list[str]) -> None:
    import fitz

    document = fitz.open(source)
    try:
        for page in document:
            pix = page.get_pixmap(dpi=180)
            boxes = ocr_image_bytes(pix.tobytes("png"))
            scale_x = page.rect.width / pix.width
            scale_y = page.rect.height / pix.height
            for box in boxes:
                if any(original and original in box.text for original in originals):
                    rect = fitz.Rect(
                        box.x0 * scale_x,
                        box.y0 * scale_y,
                        box.x1 * scale_x,
                        box.y1 * scale_y,
                    )
                    page.add_redact_annot(rect, fill=(0, 0, 0))
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
        document.save(output, garbage=4, deflate=True, clean=True)
    finally:
        document.close()


def extract_pdf_text(path: str | Path) -> str:
    document = _open_pdf(path)
    try:
        return "\n".join(
            _normalize_pdf_text(page.get_text("text") or "") for page in document
        )
    finally:
        document.close()


def verify_no_text_leak(path: str | Path, originals: Iterable[str]) -> tuple[str, ...]:
    text = extract_pdf_text(path)
    leaked = tuple(value for value in originals if value and value in text)
    return leaked


def export_reviewed_pdf(
    *,
    source_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    mapping_path: str | os.PathLike[str],
    session: ReviewSession,
    groups: Iterable[EntityGroup],
    password: str,
    residual_scanner: Callable[[str], Iterable[object]] | None = None,
    irreversible: bool = False,
) -> PdfExportResult:
    source = Path(source_path)
    output = Path(output_path)
    mapping_file = Path(mapping_path)
    if source == output or source == mapping_file or output == mapping_file:
        raise ValueError("源文件、输出文件、映射表路径不能相同。")
    if output.exists() or mapping_file.exists():
        raise ValueError("输出文件或映射表已存在，拒绝覆盖。")

    source_document = load_pdf_document(source)
    if session.blocks != source_document.blocks:
        raise ValueError("源文件已变化，或 ReviewSession 不属于该 PDF。")

    group_tuple = tuple(groups)
    _validate_review_complete(session, group_tuple)
    source_provenance_verified = _verify_natural_alias_source_scan(
        session, group_tuple, residual_scanner
    )
    replacement = apply_location_replacements(
        session.blocks, session.occurrences, group_tuple
    )
    restored, _ = _restore_blocks(replacement.blocks, replacement.mapping)
    if restored != session.blocks:
        raise ValueError("位置替换的内存往返校验失败。")

    if residual_scanner is not None:
        for block in replacement.blocks:
            generated_spans = _generated_spans(replacement.mapping, block.id)
            residuals = _exclude_generated_token_hits(
                block.text,
                _scan_residuals(block.text, residual_scanner, generated_spans),
                generated_spans,
                source_provenance_verified=source_provenance_verified,
            )
            _validate_residual_scan(session, residuals)

    document_meta = {
        "name": source.name,
        "format": "pdf",
        "source_sha256": source_document.sha256,
        "scanned": source_document.scanned,
        "irreversible": irreversible,
    }
    encrypted = encrypt_mapping_current(
        replacement.mapping, document=document_meta, password=password
    )
    if decrypt_mapping_any(encrypted, password).mapping != replacement.mapping:
        raise ValueError("映射加密往返校验失败。")

    pairs: list[tuple[str, str]] = []
    originals: list[str] = []
    for group in replacement.mapping.groups:
        emitted = "████" if irreversible else group.emitted_text
        for occurrence in group.occurrences:
            pairs.append((occurrence.original, emitted))
            originals.append(occurrence.original)
    # Longest first so shorter aliases do not eat longer names.
    pairs.sort(key=lambda item: len(item[0]), reverse=True)

    output_temp = output.with_suffix(".tmp.pdf")
    mapping_temp = mapping_file.with_suffix(mapping_file.suffix + ".tmp")
    committed: list[Path] = []
    try:
        if source_document.scanned:
            _apply_ocr_redactions(source, output_temp, originals)
        else:
            _apply_digital_redactions(
                source, output_temp, pairs, irreversible=irreversible
            )
        leaked = verify_no_text_leak(output_temp, originals)
        if leaked and not source_document.scanned:
            raise ValueError(f"PDF 文本层仍残留敏感原文：{leaked[0]}")
        mapping_temp.write_bytes(encrypted)
        os.replace(mapping_temp, mapping_file)
        committed.append(mapping_file)
        os.replace(output_temp, output)
        committed.append(output)
    except Exception:
        for item in committed:
            item.unlink(missing_ok=True)
        raise
    finally:
        output_temp.unlink(missing_ok=True)
        mapping_temp.unlink(missing_ok=True)

    return PdfExportResult(
        status=PdfWorkflowStatus.PDF_VERIFIED,
        output_path=output,
        mapping_path=mapping_file,
        token_count=sum(len(group.occurrences) for group in replacement.mapping.groups),
    )


def restore_reviewed_pdf(
    *,
    masked_path: str | os.PathLike[str],
    mapping_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    password: str,
) -> PdfRestoreResult:
    masked = Path(masked_path)
    mapping_file = Path(mapping_path)
    output = Path(output_path)
    if output.exists():
        raise ValueError("还原输出已存在，拒绝覆盖。")
    envelope = decrypt_mapping_any(mapping_file.read_bytes(), password)
    if envelope.document.get("format") != "pdf":
        raise ValueError("映射表不属于 PDF 文档。")
    if envelope.document.get("irreversible") or envelope.document.get("scanned"):
        raise ValueError("不可逆或扫描件 PDF 无法严格还原文本层。")

    pairs = []
    for group in envelope.mapping.groups:
        emitted = group.emitted_text
        originals = group.original_values
        if len(originals) != 1:
            raise ValueError("PDF 严格还原要求同一假名只绑定一个原文。")
        pairs.append((emitted, originals[0]))
    pairs.sort(key=lambda item: len(item[0]), reverse=True)
    _apply_digital_redactions(masked, output, pairs, irreversible=False)
    restored_text = extract_pdf_text(output).replace("\n", "").replace(" ", "")
    missing = [
        original
        for _alias, original in pairs
        if original.replace(" ", "") not in restored_text
    ]
    if missing:
        output.unlink(missing_ok=True)
        raise ValueError(f"PDF 还原后缺少原文：{missing[0]}")
    mode = _mapping_mode(envelope.mapping)
    status = (
        PdfWorkflowStatus.RESTORED_WITH_RISK
        if mode is ReplacementMode.NATURAL_ALIAS
        else PdfWorkflowStatus.RESTORED_VERIFIED
    )
    return PdfRestoreResult(status, output, ())
