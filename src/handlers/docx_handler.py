# -*- coding: utf-8 -*-
"""
Word (.docx) 文件处理器

读取：拼接所有段落 + 表格单元格文本，返回纯文本用于识别。
写入：把还原后的纯文本写入新 docx，每行一个段落。

格式保留说明：
  读取阶段提取纯文本用于识别。脱敏后的文本写入时，
  MVP 阶段采用"纯文本写新 docx"策略（丢失原排版）。
  原始排版的脱敏另存留到后续阶段——因为用户确认后的
  替换映射和自动识别结果可能不一致，要精确回写原 docx
  并保留每个 run 的样式，复杂度很高，后续再迭代。
"""

from docx import Document


def read_text(path: str) -> str:
    """读取 docx 全部纯文本（正文 + 表格单元格）"""
    doc = Document(path)
    lines = []

    for p in doc.paragraphs:
        if p.text.strip():
            lines.append(p.text)

    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    if p.text.strip():
                        lines.append(p.text)

    return "\n".join(lines)


def write_text(text: str, path: str):
    """把纯文本写入新 docx（每个换行一个段落）"""
    doc = Document()
    for line in text.split("\n"):
        if line.strip():
            doc.add_paragraph(line)
        else:
            doc.add_paragraph("")
    doc.save(path)
