# -*- coding: utf-8 -*-
"""TXT 的复核后安全导出与严格还原工作流。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
import hashlib
import os
from pathlib import Path
import tempfile
import re
from typing import Callable, Iterable
from collections import Counter

from .crypto import decrypt_mapping_any, encrypt_mapping_current
from .review import (
    DocumentBlock,
    EntityGroup,
    EntityOccurrence,
    OccurrenceStatus,
    ReviewSession,
    ReplacementMode,
    SourceLocation,
    apply_location_replacements,
    restore_best_effort_replacements,
    restore_location_replacements,
)


class TxtWorkflowStatus(str, Enum):
    SAFE_TO_UPLOAD = "safe_to_upload"
    RESTORED_VERIFIED = "restored_verified"
    RESTORED_WITH_RISK = "restored_with_risk"


class ResidualRiskError(ValueError):
    """脱敏后复扫仍出现未被驳回决定覆盖的候选。"""

    def __init__(self, residuals: Iterable[object]):
        super().__init__("残留复扫发现未复核候选，已阻断导出。")
        self.residuals = tuple(residuals)


@dataclass(frozen=True)
class TxtDocument:
    block: DocumentBlock
    has_bom: bool
    sha256: str


@dataclass(frozen=True)
class TxtExportResult:
    status: TxtWorkflowStatus
    output_path: Path
    mapping_path: Path
    token_count: int


@dataclass(frozen=True)
class TxtRestoreResult:
    status: TxtWorkflowStatus
    output_path: Path
    diagnostics: tuple = ()


def load_txt_document(path: str | os.PathLike[str]) -> TxtDocument:
    """读取 UTF-8/UTF-8 BOM TXT，并建立唯一正文 block。"""
    file_path = Path(path)
    data = file_path.read_bytes()
    has_bom = data.startswith(b"\xef\xbb\xbf")
    try:
        text = data.decode("utf-8-sig" if has_bom else "utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("TXT 不是有效的 UTF-8 或 UTF-8 BOM 编码。") from exc
    return TxtDocument(
        block=DocumentBlock(
            id="txt-body",
            format="txt",
            path="txt/body",
            text=text,
        ),
        has_bom=has_bom,
        sha256=hashlib.sha256(data).hexdigest(),
    )


def export_reviewed_txt(
    *,
    source_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    mapping_path: str | os.PathLike[str],
    session: ReviewSession,
    groups: Iterable[EntityGroup],
    password: str,
    residual_scanner: Callable[[str], Iterable[object]] | None = None,
    allow_alias_originals: bool = False,
) -> TxtExportResult:
    """将已完成复核的 TXT 导出为脱敏文本和版本化加密映射。"""
    source = Path(source_path)
    output = Path(output_path)
    mapping_file = Path(mapping_path)
    if source.suffix.lower() != ".txt" or output.suffix.lower() != ".txt":
        raise ValueError("TXT 输出路径必须使用 .txt，且与输入格式一致。")
    _validate_distinct_paths(source, output, mapping_file)
    _require_absent(output, mapping_file)
    source_document = load_txt_document(source)
    if session.blocks != (source_document.block,):
        raise ValueError("源文件已变化，或 ReviewSession 不属于该 TXT。")

    group_tuple = tuple(groups)
    _validate_review_complete(session, group_tuple, allow_alias_originals=allow_alias_originals)
    source_provenance_verified = _verify_natural_alias_source_scan(
        session, group_tuple, residual_scanner
    )
    replacement = apply_location_replacements(
        session.blocks,
        session.occurrences,
        group_tuple,
    )
    restored, _ = _restore_blocks(replacement.blocks, replacement.mapping)
    if restored != session.blocks:
        raise ValueError("位置替换的内存往返校验失败。")
    if residual_scanner is not None:
        generated_spans = _generated_spans(
            replacement.mapping, replacement.blocks[0].id
        )
        residuals = _exclude_generated_token_hits(
            replacement.blocks[0].text,
            _scan_residuals(
                replacement.blocks[0].text,
                residual_scanner,
                generated_spans,
            ),
            generated_spans,
            source_provenance_verified=source_provenance_verified,
        )
        _validate_residual_scan(session, residuals)

    document_meta = {
        "name": source.name,
        "format": "txt",
        "block_id": source_document.block.id,
        "path": source_document.block.path,
        "encoding": "utf-8",
        "bom": source_document.has_bom,
        "source_sha256": source_document.sha256,
    }
    encrypted_mapping = encrypt_mapping_current(
        replacement.mapping,
        document=document_meta,
        password=password,
    )
    round_trip_mapping = decrypt_mapping_any(encrypted_mapping, password)
    if round_trip_mapping.mapping != replacement.mapping:
        raise ValueError("映射加密往返校验失败。")

    output_temp = _write_temp_bytes(
        output,
        _encode_txt(replacement.blocks[0].text, source_document.has_bom),
    )
    mapping_temp = _write_temp_bytes(mapping_file, encrypted_mapping)
    committed: list[Path] = []
    try:
        verified_output = load_txt_document(output_temp)
        if (
            verified_output.block.text != replacement.blocks[0].text
            or verified_output.has_bom != source_document.has_bom
        ):
            raise ValueError("TXT 输出重读验证失败。")
        restore_check, _ = _restore_blocks(
            (replace(verified_output.block, id="txt-body", path="txt/body"),),
            round_trip_mapping.mapping,
        )
        if restore_check != session.blocks:
            raise ValueError("TXT 输出严格还原验证失败。")

        os.rename(mapping_temp, mapping_file)
        committed.append(mapping_file)
        os.rename(output_temp, output)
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

    return TxtExportResult(
        status=TxtWorkflowStatus.SAFE_TO_UPLOAD,
        output_path=output,
        mapping_path=mapping_file,
        token_count=sum(len(group.occurrences) for group in replacement.mapping.groups),
    )


def restore_reviewed_txt(
    *,
    masked_path: str | os.PathLike[str],
    mapping_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    password: str,
) -> TxtRestoreResult:
    """按映射模式严格或尽力还原 TXT；验证完成前不提交输出。"""
    masked = Path(masked_path)
    mapping_file = Path(mapping_path)
    output = Path(output_path)
    _validate_distinct_paths(masked, mapping_file, output)
    _require_absent(output)

    envelope = decrypt_mapping_any(mapping_file.read_bytes(), password)
    document = envelope.document
    if document.get("format") != "txt":
        raise ValueError("映射表不属于 TXT 文档。")
    masked_document = load_txt_document(masked)
    block = replace(
        masked_document.block,
        id=document.get("block_id", "txt-body"),
        path=document.get("path", "txt/body"),
    )
    restored_blocks, diagnostics = _restore_blocks((block,), envelope.mapping)
    has_bom = bool(document.get("bom", False))
    output_temp = _write_temp_bytes(
        output,
        _encode_txt(restored_blocks[0].text, has_bom),
    )
    try:
        verified = load_txt_document(output_temp)
        if verified.block.text != restored_blocks[0].text or verified.has_bom != has_bom:
            raise ValueError("TXT 还原输出重读验证失败。")
        os.rename(output_temp, output)
    finally:
        output_temp.unlink(missing_ok=True)
    mode = _mapping_mode(envelope.mapping)
    status = (
        TxtWorkflowStatus.RESTORED_WITH_RISK
        if mode is ReplacementMode.NATURAL_ALIAS
        else TxtWorkflowStatus.RESTORED_VERIFIED
    )
    return TxtRestoreResult(status, output, diagnostics)


def _validate_review_complete(
    session: ReviewSession,
    groups: tuple[EntityGroup, ...],
    *,
    allow_alias_originals: bool = False,
) -> None:
    unresolved = [
        item.id
        for item in session.occurrences
        if item.status in (OccurrenceStatus.PENDING, OccurrenceStatus.CONFLICT)
    ]
    if unresolved:
        raise ValueError(f"复核尚未完成：{unresolved[0]}")
    confirmed = {
        item.id
        for item in session.occurrences
        if item.status is OccurrenceStatus.CONFIRMED
    }
    grouped = [occurrence_id for group in groups for occurrence_id in group.occurrence_ids]
    if len(grouped) != len(set(grouped)):
        raise ValueError("同一 occurrence 被分配到多个 EntityGroup。")
    if confirmed != set(grouped):
        raise ValueError("confirmed occurrence 与 EntityGroup 分配不一致。")
    occurrence_by_id = {item.id: item for item in session.occurrences}
    for group in groups:
        originals = {
            occurrence_by_id[occurrence_id].text
            for occurrence_id in group.occurrence_ids
        }
        if len(originals) > 1 and not allow_alias_originals:
            raise ValueError("TXT 严格还原暂不允许同一 Token 绑定不同原文。")


def _validate_residual_scan(session: ReviewSession, residuals: tuple[object, ...]) -> None:
    rejected = Counter(
        (item.category, item.text)
        for item in session.occurrences
        if item.status is OccurrenceStatus.REJECTED
    )
    found = Counter(
        (getattr(item, "category", ""), getattr(item, "text", ""))
        for item in residuals
    )
    unexpected = found - rejected
    if unexpected:
        unresolved = []
        remaining = unexpected.copy()
        for item in residuals:
            key = (getattr(item, "category", ""), getattr(item, "text", ""))
            if remaining[key] > 0:
                unresolved.append(item)
                remaining[key] -= 1
        raise ResidualRiskError(unresolved)


def _verify_natural_alias_source_scan(
    session: ReviewSession,
    groups: tuple[EntityGroup, ...],
    residual_scanner: Callable[[str], Iterable[object]] | None,
) -> bool:
    """自然假名导出前，用同一识别器确认原文扫描结果均已完成复核。"""
    if residual_scanner is None or not any(
        ReplacementMode(group.replacement_mode) is ReplacementMode.NATURAL_ALIAS
        for group in groups
    ):
        return False

    # 位置是复核决定的稳定身份；用户可能已人工改过类别，不能要求类别仍与
    # 模型本次输出一致，否则合法的人工纠正会被反复退回复核。
    reviewed_spans = {
        (item.location.block_id, item.location.start, item.location.end)
        for item in session.occurrences
    }
    unexpected = []
    for block in session.blocks:
        for item in tuple(residual_scanner(block.text)):
            start = getattr(item, "start", None)
            end = getattr(item, "end", None)
            item_text = getattr(item, "text", "")
            valid_span = (
                isinstance(start, int)
                and isinstance(end, int)
                and 0 <= start < end <= len(block.text)
                and block.text[start:end] == item_text
            )
            if not valid_span:
                unexpected.append(item)
            elif (block.id, start, end) not in reviewed_spans:
                unexpected.append(
                    EntityOccurrence(
                        id=f"source-residual-{block.id}-{start}-{end}",
                        text=item_text,
                        category=getattr(item, "category", "UNKNOWN"),
                        location=SourceLocation(
                            block.format, block.id, block.path, start, end
                        ),
                        sources=("source_rescan",),
                        origin="rule",
                    )
                )
    if unexpected:
        raise ResidualRiskError(unexpected)
    return True


_INTERNAL_TOKEN = re.compile(r"\[\[LDMP_[A-Z0-9_]+\]\]")


def _exclude_generated_token_hits(
    text: str,
    residuals: tuple[object, ...],
    generated_spans: tuple[tuple[int, int], ...] = (),
    *,
    source_provenance_verified: bool = False,
) -> tuple[object, ...]:
    """排除已证明由系统生成文本触发的输出复扫假命中。

    未验证原文来源时，只排除完全位于生成区间内的命中。自然假名模式
    已确认原文扫描结果全部经过复核后，可排除与生成区间相交的新组合；
    完全不接触生成区间的输出命中仍继续阻断。
    """
    token_spans = tuple((m.start(), m.end()) for m in _INTERNAL_TOKEN.finditer(text))
    protected_spans = (*token_spans, *generated_spans)
    kept = []
    for item in residuals:
        start = getattr(item, "start", None)
        end = getattr(item, "end", None)
        if isinstance(start, int) and isinstance(end, int):
            overlaps = tuple(
                (token_start, token_end)
                for token_start, token_end in protected_spans
                if start < token_end and end > token_start
            )
            fully_generated = any(
                start >= token_start and end <= token_end
                for token_start, token_end in overlaps
            )
            if fully_generated:
                continue
            if overlaps and source_provenance_verified:
                continue
        kept.append(item)
    return tuple(kept)


def _scan_residuals(text, residual_scanner, generated_spans=()):
    """统一复扫入口；始终扫描实际脱敏输出。"""
    return tuple(residual_scanner(text))


def _mapping_mode(mapping) -> ReplacementMode:
    modes = {ReplacementMode(group.replacement_mode) for group in mapping.groups}
    if not modes:
        return ReplacementMode.LEGACY_TOKEN
    if len(modes) != 1:
        raise ValueError("同一映射表不能混用不同还原模式。")
    return next(iter(modes))


def _restore_blocks(blocks, mapping):
    mode = _mapping_mode(mapping)
    if mode is ReplacementMode.NATURAL_ALIAS:
        result = restore_best_effort_replacements(blocks, mapping)
        return result.blocks, result.diagnostics
    return restore_location_replacements(blocks, mapping), ()


def _generated_spans(mapping, block_id: str) -> tuple[tuple[int, int], ...]:
    return tuple(
        (item.output_start, item.output_end)
        for group in mapping.groups
        for item in group.occurrences
        if item.block_id == block_id
        and item.output_start is not None
        and item.output_end is not None
    )


def _validate_distinct_paths(*paths: Path) -> None:
    resolved = [path.resolve() for path in paths]
    if len(resolved) != len(set(resolved)):
        raise ValueError("源文件、输出文件和映射文件路径必须互不相同。")
    for path in paths:
        if not path.parent.exists():
            raise ValueError(f"目标目录不存在：{path.parent}")


def _require_absent(*paths: Path) -> None:
    for path in paths:
        if path.exists():
            raise FileExistsError(f"目标文件已存在，拒绝覆盖：{path.name}")


def _encode_txt(text: str, has_bom: bool) -> bytes:
    return text.encode("utf-8-sig" if has_bom else "utf-8")


def _write_temp_bytes(target: Path, data: bytes) -> Path:
    handle = tempfile.NamedTemporaryFile(
        mode="wb",
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=target.parent,
        delete=False,
    )
    temp_path = Path(handle.name)
    try:
        with handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    return temp_path


__all__ = [
    "TxtDocument",
    "TxtExportResult",
    "TxtRestoreResult",
    "TxtWorkflowStatus",
    "ResidualRiskError",
    "export_reviewed_txt",
    "load_txt_document",
    "restore_reviewed_txt",
]
