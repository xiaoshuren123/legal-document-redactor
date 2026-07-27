# -*- coding: utf-8 -*-
"""
脱敏工具 - 文件格式处理器包

每个 handler 提供统一接口：
  read_text(path) -> str       读取文件全部纯文本
  write_text(text, path)       把纯文本写入文件（用于还原）

格式调度由 dispatcher.py 负责：根据文件扩展名选择对应 handler。
"""

from .txt_handler import read_text as read_txt, write_text as write_txt
from .docx_handler import read_text as read_docx, write_text as write_docx
from .xlsx_handler import read_text as read_xlsx, write_text as write_xlsx
from .pptx_handler import read_text as read_pptx, write_text as write_pptx
from .pdf_handler import read_text as read_pdf, write_text as write_pdf, is_scanned

__all__ = [
    "read_txt", "write_txt",
    "read_docx", "write_docx",
    "read_xlsx", "write_xlsx",
    "read_pptx", "write_pptx",
    "read_pdf", "write_pdf", "is_scanned",
]
