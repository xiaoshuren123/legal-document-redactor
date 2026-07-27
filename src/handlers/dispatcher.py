# -*- coding: utf-8 -*-
"""
文件格式调度器

根据文件扩展名，把读写请求路由到对应 handler。
GUI 只需要调用 read_any / write_any，不用关心具体格式。
"""

import os

from . import (
    read_txt, write_txt,
    read_docx, write_docx,
    read_xlsx, write_xlsx,
    read_pptx, write_pptx,
    read_pdf, write_pdf,
)
from .pdf_handler import is_scanned


# 扩展名 -> 读取函数
_READERS = {
    ".txt": read_txt,
    ".docx": read_docx,
    ".xlsx": read_xlsx,
    ".pptx": read_pptx,
    ".pdf": read_pdf,
}

# 扩展名 -> 写入函数
_WRITERS = {
    ".txt": write_txt,
    ".docx": write_docx,
    ".xlsx": write_xlsx,
    ".pptx": write_pptx,
    ".pdf": write_pdf,
}


def read_any(path: str) -> str:
    """根据扩展名读取文件，返回纯文本。

    异常：
        ValueError  不支持的格式
    """
    ext = os.path.splitext(path)[1].lower()
    reader = _READERS.get(ext)
    if reader is None:
        raise ValueError(
            f"不支持的文件格式：{ext}。"
            f"支持：{', '.join(_READERS.keys())}"
        )
    return reader(path)


def write_any(text: str, path: str):
    """根据扩展名写入文件。

    异常：
        ValueError  不支持的格式
    """
    ext = os.path.splitext(path)[1].lower()
    writer = _WRITERS.get(ext)
    if writer is None:
        raise ValueError(
            f"不支持的输出格式：{ext}。"
            f"支持：{', '.join(_WRITERS.keys())}"
        )
    writer(text, path)


def supported_read_exts() -> str:
    """返回支持的读取格式过滤器（用于 QFileDialog）"""
    return "支持的文件 (*.docx *.xlsx *.pptx *.pdf *.txt);;Word (*.docx);;Excel (*.xlsx);;PowerPoint (*.pptx);;PDF (*.pdf);;文本 (*.txt);;所有文件 (*)"


def supported_write_exts() -> str:
    """返回支持的写入格式过滤器（用于 QFileDialog）"""
    return "Word 文档 (*.docx);;Excel (*.xlsx);;PowerPoint (*.pptx);;PDF (*.pdf);;文本 (*.txt)"


def check_pdf_scanned(path: str) -> bool:
    """如果是 PDF，检测是否扫描件。非 PDF 返回 False。"""
    if not path.lower().endswith(".pdf"):
        return False
    return is_scanned(path)
