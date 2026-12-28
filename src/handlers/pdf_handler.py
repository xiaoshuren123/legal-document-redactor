# -*- coding: utf-8 -*-
"""
PDF 文件处理器

读取：用 pdfplumber 提取数字版 PDF 的文本（含表格）。
生成：用 fpdf2 生成 PDF，注册 Windows 自带中文字体（微软雅黑）。

扫描件处理：
  扫描件 PDF（图片型）没有文本层，pdfplumber 提取出来是空的。
  提供 is_scanned() 检测，GUI 据此提示用户。

中文字体方案：
  Windows 自带 C:\\Windows\\Fonts\\msyh.ttc（微软雅黑），
  fpdf2 用 add_font 注册后即可渲染中文，无需额外下载。
"""

import os
from contextlib import ExitStack

import pdfplumber

# Windows 自带中文字体路径
# 优先用 .ttf（.ttc 在 fpdf2 下子集化有问题，会导致文本层丢失）
_CN_FONT_CANDIDATES = [
    "C:/Windows/Fonts/simhei.ttf",    # 黑体（ttf，最稳定）
    "C:/Windows/Fonts/simkai.ttf",    # 楷体
    "C:/Windows/Fonts/Deng.ttf",      # 等线
    "C:/Windows/Fonts/simsun.ttc",    # 宋体（ttc，备用）
    "C:/Windows/Fonts/msyh.ttc",      # 微软雅黑（ttc，备用）
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
]


def _find_cn_font() -> str:
    """找到第一个可用的中文字体路径"""
    for p in _CN_FONT_CANDIDATES:
        if os.path.exists(p):
            return p
    return ""


def _pages_with_text(path, pages, stack):
    """Some embedded CJK subsets have text that pdfminer cannot decode."""
    native = None
    for index, page in enumerate(pages):
        text = page.extract_text() or ""
        if not text.strip():
            if native is None:
                import pymupdf
                native = stack.enter_context(pymupdf.open(path))
            text = native[index].get_text()
        yield page, text


def read_text(path: str) -> str:
    """读取数字版 PDF 的全部文本（含表格）"""
    lines = []
    with pdfplumber.open(path) as pdf, ExitStack() as stack:
        for i, (page, text) in enumerate(_pages_with_text(path, pdf.pages, stack), 1):
            lines.append(f"=== 第 {i} 页 ===")

            # 先提取普通文本
            if text:
                lines.append(text)

            # 再提取表格
            tables = page.extract_tables()
            for j, table in enumerate(tables, 1):
                lines.append(f"--- 表格 {j} ---")
                for row in table:
                    cells = [str(c) for c in row if c]
                    if cells:
                        lines.append("\t".join(cells))

    return "\n".join(lines)


def is_scanned(path: str) -> bool:
    """检测 PDF 是否为扫描件（图片型，无可提取文本）。

    判断标准：页数 > 0，但所有页面提取到的文本都不足 10 个字符。
    """
    try:
        with pdfplumber.open(path) as pdf, ExitStack() as stack:
            if len(pdf.pages) == 0:
                return False  # 空文件不算扫描件
            total_chars = 0
            for _, text in _pages_with_text(path, pdf.pages[:3], stack):
                total_chars += len(text.strip())
            return total_chars < 10
    except Exception:
        return False


def write_text(text: str, path: str):
    """把纯文本写入 PDF（注册中文字体后渲染）"""
    from fpdf import FPDF

    font_path = _find_cn_font()

    pdf = FPDF()
    pdf.add_page()

    if font_path:
        # 注册中文字体（用 cell 逐行写入，文本层最完整）
        pdf.add_font("CNFont", "", font_path)
        pdf.set_font("CNFont", size=11)
    else:
        # 回退：无中文字体时用默认（中文会变方块，但至少不崩溃）
        pdf.set_font("Helvetica", size=11)

    # 按行写入，cell 方式对中文文本层最友好
    line_height = 7
    for line in text.split("\n"):
        # 检查是否需要分页
        if pdf.get_y() + line_height > pdf.h - pdf.b_margin:
            pdf.add_page()
        try:
            pdf.cell(0, line_height, line, new_x="LMARGIN", new_y="NEXT")
        except Exception:
            # 遇到特殊字符跳过，不中断
            pdf.ln(line_height)

    pdf.output(path)
