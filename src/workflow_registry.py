# -*- coding: utf-8 -*-
"""
格式感知的工作流统一入口。

GUI 只需要调用这里的函数，不用关心文件是 txt 还是 docx。
根据扩展名自动路由到对应 workflow。

当前严格工作流支持 .txt、标准 .docx 和标准 .xlsx。
.doc 与数字 .pdf 必须先经格式预检并转换为 .docx；.pptx、扫描PDF和
未通过预检的复杂Office文件不得从统一入口生成输出。
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Callable, Iterable

from .handlers.dispatcher import read_any
from .review import (
    DocumentBlock,
    EntityGroup,
    ReviewSession,
)
from .format_preflight import preflight_document
from .txt_workflow import _validate_review_complete, _validate_residual_scan


def is_strict_format(path: str) -> bool:
    """是否支持严格工作流（保留排版的位置化读写）。"""
    ext = os.path.splitext(path)[1].lower()
    return ext in (".txt", ".docx", ".xlsx", ".pdf")


def load_document(path: str):
    """加载文件，返回带 DocumentBlock 的统一结构。

    返回的对象有 .blocks 属性（tuple[DocumentBlock, ...]）。
    .txt -> TxtDocument（单 block）
    .docx -> DocxDocument（多 block）
    .pdf -> PdfDocument（按页 / OCR block）
    其他 -> GenericDocument（单 block 平文本）
    """
    ext = os.path.splitext(path)[1].lower()

    if ext == ".txt":
        from .txt_workflow import load_txt_document
        return load_txt_document(path)
    elif ext == ".docx":
        from .docx_workflow import load_docx_document
        return load_docx_document(path)
    elif ext == ".xlsx":
        from .xlsx_workflow import load_xlsx_document
        return load_xlsx_document(path)
    elif ext == ".pdf":
        from .pdf_workflow import load_pdf_document
        return load_pdf_document(path)
    else:
        # 降级：单 block 平文本
        text = read_any(path)
        data = Path(path).read_bytes()
        return _GenericDocument(
            blocks=(DocumentBlock(id="generic-body", format=ext.lstrip("."), path=f"{ext}/body", text=text),),
            sha256=hashlib.sha256(data).hexdigest(),
        )


def _doc_blocks(doc) -> tuple[DocumentBlock, ...]:
    """从 load_document 的返回值取 blocks（兼容 txt/docx/generic）。"""
    if hasattr(doc, "blocks"):
        return doc.blocks
    if hasattr(doc, "block"):
        return (doc.block,)
    raise ValueError("无法从文档对象获取 blocks。")


def export_reviewed(
    *,
    source_path: str,
    output_path: str,
    mapping_path: str,
    session: ReviewSession,
    groups: Iterable[EntityGroup],
    password: str,
    residual_scanner: Callable[[str], Iterable[object]] | None = None,
):
    """导出脱敏件 + 加密映射表；按严格格式工作流路由。"""
    ext = os.path.splitext(source_path)[1].lower()

    if ext == ".docx":
        preflight = preflight_document(source_path)
        if not preflight.can_continue:
            raise ValueError("；".join(preflight.blocked_items))
        from .docx_workflow import export_reviewed_docx
        return export_reviewed_docx(
            source_path=source_path,
            output_path=output_path,
            mapping_path=mapping_path,
            session=session,
            groups=groups,
            password=password,
            residual_scanner=residual_scanner,
        )
    if ext == ".xlsx":
        from .xlsx_workflow import export_reviewed_xlsx
        return export_reviewed_xlsx(
            source_path=source_path,
            output_path=output_path,
            mapping_path=mapping_path,
            session=session,
            groups=groups,
            password=password,
            residual_scanner=residual_scanner,
        )
    if ext == ".pdf":
        from .pdf_workflow import export_reviewed_pdf
        return export_reviewed_pdf(
            source_path=source_path,
            output_path=output_path,
            mapping_path=mapping_path,
            session=session,
            groups=groups,
            password=password,
            residual_scanner=residual_scanner,
        )
    if ext != ".txt":
        raise ValueError(
            f"{ext or '未知格式'} 尚未通过生产安全验收，已阻断脱敏导出。"
        )

    from .txt_workflow import export_reviewed_txt
    return export_reviewed_txt(
        source_path=source_path,
        output_path=output_path,
        mapping_path=mapping_path,
        session=session,
        groups=groups,
        password=password,
        residual_scanner=residual_scanner,
    )


def restore_reviewed(
    *,
    masked_path: str,
    mapping_path: str,
    output_path: str,
    password: str,
):
    """严格还原。按格式自动路由。"""
    ext = os.path.splitext(masked_path)[1].lower()

    if ext == ".txt":
        from .txt_workflow import restore_reviewed_txt
        return restore_reviewed_txt(
            masked_path=masked_path,
            mapping_path=mapping_path,
            output_path=output_path,
            password=password,
        )
    elif ext == ".docx":
        from .docx_workflow import restore_reviewed_docx
        return restore_reviewed_docx(
            masked_path=masked_path,
            mapping_path=mapping_path,
            output_path=output_path,
            password=password,
        )
    elif ext == ".xlsx":
        from .xlsx_workflow import restore_reviewed_xlsx
        return restore_reviewed_xlsx(
            masked_path=masked_path,
            mapping_path=mapping_path,
            output_path=output_path,
            password=password,
        )
    elif ext == ".pdf":
        from .pdf_workflow import restore_reviewed_pdf
        return restore_reviewed_pdf(
            masked_path=masked_path,
            mapping_path=mapping_path,
            output_path=output_path,
            password=password,
        )
    raise ValueError(
        f"{ext or '无扩展名'} 尚未通过严格还原验收；本期仅支持 TXT、DOCX、XLSX、PDF。"
    )


# ============================================================
# 降级格式的通用处理（不保留排版，但有严格脱敏和还原）
# ============================================================

class _GenericDocument:
    """降级格式的文档包装（单 block 平文本）。"""
    def __init__(self, blocks, sha256):
        self.blocks = blocks
        self.sha256 = sha256


# 注：历史上的 _export_generic / _restore_generic 及其 _GenericExportResult /
# _GenericRestoreResult 已移除——export_reviewed / restore_reviewed 对非
# txt/docx/xlsx 格式直接 raise（见上方第 115-118、166-168 行），永远到不了
# generic 分支。如未来要恢复降级路径，可从 git 历史中取回。

