# -*- coding: utf-8 -*-
"""XLSX文本单元格的复核后安全导出与严格还原。"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import os
from pathlib import Path
from typing import Callable, Iterable

from openpyxl import load_workbook

from .crypto import decrypt_mapping_any, encrypt_mapping_current
from .format_preflight import preflight_document
from .review import (
    DocumentBlock,
    EntityGroup,
    ReviewSession,
    ReplacementMode,
    apply_location_replacements,
    restore_location_replacements,
)
from .txt_workflow import (
    _exclude_generated_token_hits,
    _generated_spans,
    _mapping_mode,
    _restore_blocks,
    _scan_residuals,
    _verify_natural_alias_source_scan,
    _validate_review_complete,
    _validate_residual_scan,
)


class XlsxWorkflowStatus(str, Enum):
    SAFE_TO_UPLOAD = "safe_to_upload"
    RESTORED_VERIFIED = "restored_verified"
    RESTORED_WITH_RISK = "restored_with_risk"


@dataclass(frozen=True)
class XlsxDocument:
    blocks: tuple[DocumentBlock, ...]
    sha256: str
    structure_fingerprint: tuple
    formula_fingerprint: tuple


@dataclass(frozen=True)
class XlsxExportResult:
    status: XlsxWorkflowStatus
    output_path: Path
    mapping_path: Path
    token_count: int


@dataclass(frozen=True)
class XlsxRestoreResult:
    status: XlsxWorkflowStatus
    output_path: Path
    diagnostics: tuple = ()


def load_xlsx_document(path: str | os.PathLike[str]) -> XlsxDocument:
    """读取全部sheet的文本单元格，公式保留在结构指纹中但不作为可替换block。"""
    file_path = Path(path)
    workbook = load_workbook(file_path, data_only=False, read_only=False, keep_links=True)
    blocks = []
    structure = []
    formulas = []
    try:
        for sheet_index, sheet in enumerate(workbook.worksheets):
            structure.append((
                sheet.title,
                sheet.sheet_state,
                sheet.max_row,
                sheet.max_column,
                tuple(str(item) for item in sheet.merged_cells.ranges),
            ))
            for row in sheet.iter_rows():
                for cell in row:
                    if cell.data_type == "f":
                        formulas.append((sheet_index, cell.coordinate, str(cell.value)))
                        continue
                    if isinstance(cell.value, str) and cell.value:
                        blocks.append(DocumentBlock(
                            id=f"xlsx-sheet-{sheet_index}-cell-{cell.coordinate}",
                            format="xlsx",
                            path=f"xlsx/sheet-{sheet_index}/cell-{cell.coordinate}",
                            text=cell.value,
                        ))
                    if cell.comment is not None and cell.comment.text:
                        blocks.append(DocumentBlock(
                            id=f"xlsx-sheet-{sheet_index}-comment-{cell.coordinate}",
                            format="xlsx",
                            path=f"xlsx/sheet-{sheet_index}/comment-{cell.coordinate}",
                            text=cell.comment.text,
                        ))
    finally:
        workbook.close()
    return XlsxDocument(
        blocks=tuple(blocks),
        sha256=hashlib.sha256(file_path.read_bytes()).hexdigest(),
        structure_fingerprint=tuple(structure),
        formula_fingerprint=tuple(formulas),
    )


def _write_xlsx_blocks(
    base_path: Path,
    output_path: Path,
    blocks: tuple[DocumentBlock, ...],
) -> None:
    workbook = load_workbook(base_path, data_only=False, read_only=False, keep_links=True)
    try:
        for block in blocks:
            if "-comment-" in block.id:
                prefix, coordinate = block.id.rsplit("-comment-", 1)
                sheet_index = int(prefix.removeprefix("xlsx-sheet-"))
                comment = workbook.worksheets[sheet_index][coordinate].comment
                if comment is None:
                    raise ValueError("XLSX批注在写入前消失，已阻断。")
                comment.text = block.text
            else:
                prefix, coordinate = block.id.rsplit("-cell-", 1)
                sheet_index = int(prefix.removeprefix("xlsx-sheet-"))
                workbook.worksheets[sheet_index][coordinate].value = block.text
        workbook.save(output_path)
    finally:
        workbook.close()


def _validate_paths(source: Path, output: Path, mapping: Path) -> None:
    if source.suffix.lower() != ".xlsx" or output.suffix.lower() != ".xlsx":
        raise ValueError("XLSX输出路径必须使用.xlsx，且与输入格式一致。")
    if len({source.resolve(), output.resolve(), mapping.resolve()}) != 3:
        raise ValueError("源文件、输出文件和映射表路径不能相同。")
    if output.exists() or mapping.exists():
        raise ValueError("输出文件或映射表已存在，拒绝覆盖。")


def export_reviewed_xlsx(
    *,
    source_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    mapping_path: str | os.PathLike[str],
    session: ReviewSession,
    groups: Iterable[EntityGroup],
    password: str,
    residual_scanner: Callable[[str], Iterable[object]] | None = None,
    allow_alias_originals: bool = False,
) -> XlsxExportResult:
    source = Path(source_path)
    output = Path(output_path)
    mapping_file = Path(mapping_path)
    _validate_paths(source, output, mapping_file)

    preflight = preflight_document(source)
    if not preflight.can_continue:
        raise ValueError("；".join(preflight.blocked_items))
    source_document = load_xlsx_document(source)
    if session.blocks != source_document.blocks:
        raise ValueError("源文件已变化，或ReviewSession不属于该XLSX。")

    group_tuple = tuple(groups)
    _validate_review_complete(session, group_tuple, allow_alias_originals=allow_alias_originals)
    source_provenance_verified = _verify_natural_alias_source_scan(
        session, group_tuple, residual_scanner
    )
    replacement = apply_location_replacements(
        session.blocks, session.occurrences, group_tuple
    )
    restored, _ = _restore_blocks(replacement.blocks, replacement.mapping)
    if restored != session.blocks:
        raise ValueError("XLSX位置替换的内存往返校验失败。")
    if residual_scanner is not None:
        for block in replacement.blocks:
            generated_spans = _generated_spans(replacement.mapping, block.id)
            _validate_residual_scan(
                session,
                _exclude_generated_token_hits(
                    block.text,
                    _scan_residuals(block.text, residual_scanner, generated_spans),
                    generated_spans,
                    source_provenance_verified=source_provenance_verified,
                ),
            )

    document_meta = {
        "name": source.name,
        "format": "xlsx",
        "source_sha256": source_document.sha256,
    }
    encrypted_mapping = encrypt_mapping_current(
        replacement.mapping, document=document_meta, password=password
    )
    round_trip_mapping = decrypt_mapping_any(encrypted_mapping, password)
    if round_trip_mapping.mapping != replacement.mapping:
        raise ValueError("XLSX映射加密往返校验失败。")

    output_temp = output.with_name(f".{output.stem}.tmp.xlsx")
    mapping_temp = mapping_file.with_name(f".{mapping_file.name}.tmp")
    committed = []
    try:
        _write_xlsx_blocks(source, output_temp, replacement.blocks)
        mapping_temp.write_bytes(encrypted_mapping)
        verified = load_xlsx_document(output_temp)
        if verified.blocks != replacement.blocks:
            raise ValueError("XLSX输出重读验证失败：文本不一致。")
        if (
            verified.structure_fingerprint != source_document.structure_fingerprint
            or verified.formula_fingerprint != source_document.formula_fingerprint
        ):
            raise ValueError("XLSX输出结构或公式发生变化。")

        os.replace(mapping_temp, mapping_file)
        committed.append(mapping_file)
        os.replace(output_temp, output)
        committed.append(output)
    except Exception:
        for item in committed:
            try:
                item.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    finally:
        output_temp.unlink(missing_ok=True)
        mapping_temp.unlink(missing_ok=True)

    return XlsxExportResult(
        status=XlsxWorkflowStatus.SAFE_TO_UPLOAD,
        output_path=output,
        mapping_path=mapping_file,
        token_count=sum(len(group.occurrences) for group in replacement.mapping.groups),
    )


def restore_reviewed_xlsx(
    *,
    masked_path: str | os.PathLike[str],
    mapping_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    password: str,
) -> XlsxRestoreResult:
    masked = Path(masked_path)
    mapping_file = Path(mapping_path)
    output = Path(output_path)
    if masked.suffix.lower() != ".xlsx" or output.suffix.lower() != ".xlsx":
        raise ValueError("XLSX还原输入输出必须使用.xlsx。")
    if len({masked.resolve(), mapping_file.resolve(), output.resolve()}) != 3:
        raise ValueError("脱敏件、映射表和还原输出路径不能相同。")
    if output.exists():
        raise ValueError("还原输出文件已存在，拒绝覆盖。")

    envelope = decrypt_mapping_any(mapping_file.read_bytes(), password)
    if envelope.document.get("format") != "xlsx":
        raise ValueError("映射表不属于XLSX文件。")
    masked_document = load_xlsx_document(masked)
    restored_blocks, diagnostics = _restore_blocks(
        masked_document.blocks, envelope.mapping
    )

    output_temp = output.with_name(f".{output.stem}.tmp.xlsx")
    try:
        _write_xlsx_blocks(masked, output_temp, restored_blocks)
        verified = load_xlsx_document(output_temp)
        if verified.blocks != restored_blocks:
            raise ValueError("XLSX还原输出重读验证失败。")
        os.replace(output_temp, output)
    finally:
        output_temp.unlink(missing_ok=True)

    return XlsxRestoreResult(
        status=(
            XlsxWorkflowStatus.RESTORED_WITH_RISK
            if _mapping_mode(envelope.mapping) is ReplacementMode.NATURAL_ALIAS
            else XlsxWorkflowStatus.RESTORED_VERIFIED
        ),
        output_path=output,
        diagnostics=diagnostics,
    )


__all__ = [
    "XlsxDocument",
    "XlsxExportResult",
    "XlsxRestoreResult",
    "XlsxWorkflowStatus",
    "export_reviewed_xlsx",
    "load_xlsx_document",
    "restore_reviewed_xlsx",
]
