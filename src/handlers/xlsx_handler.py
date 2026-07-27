# -*- coding: utf-8 -*-
"""
Excel (.xlsx) 文件处理器

读取：遍历所有 sheet 的所有单元格，拼接成纯文本。
      每个 sheet 用标题分隔，每行用制表符分隔单元格。
写入：把纯文本写入单 sheet 的 xlsx，每行一个单元格。

注意：Excel 多用于结构化数据（如当事人信息表、证据清单），
脱敏时按单元格内容独立识别替换。
"""

from openpyxl import Workbook, load_workbook


def read_text(path: str) -> str:
    """读取 xlsx 全部文本内容"""
    wb = load_workbook(path, read_only=True, data_only=True)
    lines = []

    for ws in wb.worksheets:
        lines.append(f"=== {ws.title} ===")
        for row in ws.iter_rows(values_only=True):
            # 过滤空行，拼接非空单元格
            cells = [str(c) for c in row if c is not None and str(c).strip()]
            if cells:
                lines.append("\t".join(cells))

    wb.close()
    return "\n".join(lines)


def write_text(text: str, path: str):
    """把纯文本写入 xlsx（每行一个单元格，单 sheet）"""
    wb = Workbook()
    ws = wb.active
    ws.title = "还原内容"

    for i, line in enumerate(text.split("\n"), 1):
        ws.cell(row=i, column=1, value=line)

    wb.save(path)
