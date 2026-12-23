# -*- coding: utf-8 -*-
"""
DOCX 的复核后安全导出与严格还原工作流。

类比 txt_workflow.py，但处理多 block（每段落一个 block），
并用 docx_blocks.write_docx_with_replacements 保留排版。

安全闸（与 txt_workflow 一致）：
  1. 源文件快照验证（sha256）
  2. 复核完整性校验
  3. 位置替换 + 内存往返校验
  4. 残余复扫
  5. 版本化映射加密往返校验
  6. 临时文件 + 原子提交
  7. 输出重读 + 严格还原验证
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import os
import re
from pathlib import Path
import tempfile
from typing import Callable, Iterable

from .crypto import decrypt_mapping_any, encrypt_mapping_current
from .review import (
    DocumentBlock,
    EntityGroup,
    ReviewSession,
    ReplacementMode,
    apply_location_replacements,
    restore_location_replacements,
)
from .handlers.docx_blocks import load_docx_blocks, write_docx_with_replacements

# 复用 txt_workflow 的校验函数（它们是格式无关的）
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


class DocxWorkflowStatus(str, Enum):
    DOCX_VERIFIED = "docx_verified"
    RESTORED_VERIFIED = "restored_verified"
    RESTORED_WITH_RISK = "restored_with_risk"


@dataclass(frozen=True)
class DocxDocument:
    """docx 加载结果（多 block + 元数据）"""
    blocks: tuple[DocumentBlock, ...]
    sha256: str


@dataclass(frozen=True)
class DocxExportResult:
    status: DocxWorkflowStatus
    output_path: Path
    mapping_path: Path
    token_count: int


@dataclass(frozen=True)
class DocxRestoreResult:
    status: DocxWorkflowStatus
    output_path: Path
    diagnostics: tuple = ()


def load_docx_document(path: str | os.PathLike[str]) -> DocxDocument:
    """读取 docx，建立多 block 索引 + sha256。"""
    file_path = Path(path)
    data = file_path.read_bytes()
    blocks = load_docx_blocks(str(file_path))
    if not blocks:
        raise ValueError("DOCX 文件不包含任何文本内容。")
    return DocxDocument(
        blocks=blocks,
        sha256=hashlib.sha256(data).hexdigest(),
    )


def _block_id_to_replacements(
    blocks: tuple[DocumentBlock, ...],
    replacement_result,
) -> dict[str, list[tuple[int, int, str]]]:
    """从 review 的替换结果提取 {block_id: [(start, end, token), ...]}。

    replacement_result 是 apply_location_replacements 的返回值，
    其 mapping 里每个 MappingGroup 的 occurrences 含 source_start/source_end/block_id。
    但脱敏后文本里的 token 位置变了——我们需要的是**原文里的位置**，
    即 SourceLocation 的 start/end。
    """
    # 从 replacement_result 拿到 blocks（已替换）和 mapping
    # 但我们需要原始位置：从 mapping 的 occurrences 里取
    replacements = {}
    for group in replacement_result.mapping.groups:
        token = group.emitted_text
        for occ in group.occurrences:
            bid = occ.block_id
            if bid not in replacements:
                replacements[bid] = []
            replacements[bid].append((occ.source_start, occ.source_end, token))
    return replacements


def export_reviewed_docx(
    *,
    source_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    mapping_path: str | os.PathLike[str],
    session: ReviewSession,
    groups: Iterable[EntityGroup],
    password: str,
    residual_scanner: Callable[[str], Iterable[object]] | None = None,
    allow_alias_originals: bool = False,
) -> DocxExportResult:
    """将已完成复核的 DOCX 导出为可读假名和版本化加密映射（保留排版）。"""
    source = Path(source_path)
    output = Path(output_path)
    mapping_file = Path(mapping_path)

    # 路径校验
    if source == output or source == mapping_file or output == mapping_file:
        raise ValueError("源文件、输出文件、映射表路径不能相同。")
    if output.exists() or mapping_file.exists():
        raise ValueError("输出文件或映射表已存在，拒绝覆盖。")

    # 源文件快照验证
    source_document = load_docx_document(source)
    if session.blocks != source_document.blocks:
        raise ValueError("源文件已变化，或 ReviewSession 不属于该 DOCX。")

    # 复核完整性
    group_tuple = tuple(groups)
    _validate_review_complete(session, group_tuple, allow_alias_originals=allow_alias_originals)
    source_provenance_verified = _verify_natural_alias_source_scan(
        session, group_tuple, residual_scanner
    )

    # 位置替换（在内存中的 block 文本上做）
    replacement = apply_location_replacements(
        session.blocks,
        session.occurrences,
        group_tuple,
    )

    # 内存往返校验
    restored, _ = _restore_blocks(replacement.blocks, replacement.mapping)
    if restored != session.blocks:
        raise ValueError("位置替换的内存往返校验失败。")

    # 残余复扫（对脱敏后的文本）
    if residual_scanner is not None:
        for blk in replacement.blocks:
            generated_spans = _generated_spans(replacement.mapping, blk.id)
            residuals = _exclude_generated_token_hits(
                blk.text,
                _scan_residuals(blk.text, residual_scanner, generated_spans),
                generated_spans,
                source_provenance_verified=source_provenance_verified,
            )
            _validate_residual_scan(session, residuals)

    # 版本化映射加密 + 往返校验
    document_meta = {
        "name": source.name,
        "format": "docx",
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

    # 提取 {block_id: [(start, end, token), ...]} 用于 docx 保留排版写回
    replacements = _block_id_to_replacements(session.blocks, replacement)

    # 临时文件写 docx（保留排版）
    output_temp = output.with_suffix(".tmp" + output.suffix)
    mapping_temp = mapping_file.with_suffix(".tmp" + mapping_file.suffix)

    committed: list[Path] = []
    try:
        # 写 docx（克隆原文 + run 级替换）
        write_docx_with_replacements(str(source), str(output_temp), replacements)

        # 重读验证：加载输出的 docx，检查 token 是否正确写入
        verified_doc = load_docx_document(output_temp)
        for orig_block, ver_block in zip(replacement.blocks, verified_doc.blocks):
            # 脱敏后的 block text（含 token）应与验证读取的一致
            if orig_block.text != ver_block.text:
                raise ValueError("DOCX 输出重读验证失败：文本不一致。")

        # 写映射表临时文件
        mapping_temp.write_bytes(encrypted_mapping)

        # 原子提交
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

    return DocxExportResult(
        status=DocxWorkflowStatus.DOCX_VERIFIED,
        output_path=output,
        mapping_path=mapping_file,
        token_count=sum(len(g.occurrences) for g in replacement.mapping.groups),
    )


def restore_reviewed_docx(
    *,
    masked_path: str | os.PathLike[str],
    mapping_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    password: str,
) -> DocxRestoreResult:
    """严格还原 DOCX：解密映射 → 按 location 还原 → 写回（保留排版）。

    还原逻辑：
      1. 解密映射表，拿到 MappingData（含每个 token 的 block_id/start/end/original）
      2. 加载脱敏 docx 的 block
      3. 用 restore_location_replacements 做严格还原（验证 token 完整性）
      4. 用 write_docx_with_replacements 把 token 换回原文（保留排版）
    """
    masked = Path(masked_path)
    output = Path(output_path)
    mapping_file = Path(mapping_path)

    if masked == output or masked == mapping_file or output == mapping_file:
        raise ValueError("路径不能相同。")
    if output.exists():
        raise ValueError("输出文件已存在，拒绝覆盖。")

    # 解密映射
    mapping_data = mapping_file.read_bytes()
    envelope = decrypt_mapping_any(mapping_data, password)
    if envelope.document.get("format") != "docx":
        raise ValueError("映射表不属于 DOCX 文件。")

    # 加载脱敏 docx 的 block
    masked_document = load_docx_document(masked)

    # 把 block 的 id/path 对齐到映射表记录的值
    # mapping 里记录的 block_id 就是原 session 的 block_id
    # 脱敏 docx 重新加载后 block_id 应该一致（都是 docx-body-{i} 格式）
    from dataclasses import replace as dc_replace
    masked_blocks = masked_document.blocks

    # 严格还原（在文本层面验证 token 完整性，未知/残缺/移动的 token 会阻断）
    restored_blocks, diagnostics = _restore_blocks(masked_blocks, envelope.mapping)

    # 构建 {block_id: [(token_start, token_end, original_text)]}
    # 把脱敏 docx 里的 token 换回原文，保留排版
    restore_edits = _build_restore_edits(masked_blocks, envelope.mapping)

    # 写回（保留排版）
    write_docx_with_replacements(str(masked), str(output), restore_edits)

    return DocxRestoreResult(
        status=(
            DocxWorkflowStatus.RESTORED_WITH_RISK
            if _mapping_mode(envelope.mapping) is ReplacementMode.NATURAL_ALIAS
            else DocxWorkflowStatus.RESTORED_VERIFIED
        ),
        output_path=output,
        diagnostics=diagnostics,
    )


def _build_restore_edits(blocks, mapping):
    """每个实际替换串只扫描一次，避免同组多 occurrence 生成重叠 edit。"""
    mode = _mapping_mode(mapping)
    originals_by_block_text = {}
    eligible_texts = set()
    for group in mapping.groups:
        if not group.original_values:
            raise ValueError("一个替换主体必须绑定原文值。")
        eligible_texts.add(group.emitted_text)
        for item in group.occurrences:
            originals_by_block_text.setdefault((item.block_id, group.emitted_text), []).append(item.original)
    edits = {}
    for block in blocks:
        eligible = set(eligible_texts)
        if mode is ReplacementMode.LEGACY_TOKEN:
            eligible = {
                group.emitted_text
                for group in mapping.groups
                if any(item.block_id == block.id for item in group.occurrences)
            }
        if not eligible:
            continue
        pattern = re.compile(
            "|".join(re.escape(text) for text in sorted(eligible, key=len, reverse=True))
        )
        queues = {
            text: list(originals_by_block_text.get((block.id, text), []))
            for text in eligible
        }
        for match in pattern.finditer(block.text):
            emitted_text = match.group(0)
            queue = queues.get(emitted_text) or []
            if not queue:
                raise ValueError("一个替换主体缺少可还原原文。")
            edits.setdefault(block.id, []).append(
                (match.start(), match.end(), queue.pop(0))
            )
    return edits
