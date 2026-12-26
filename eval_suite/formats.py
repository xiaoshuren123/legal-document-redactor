# -*- coding: utf-8 -*-
"""Materialise multi-format fixtures and verify leakage / restore."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from openpyxl import Workbook
import pymupdf


def write_docx(path: Path, text: str) -> None:
    document = Document()
    document.add_paragraph(text)
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "字段"
    table.cell(0, 1).text = text.splitlines()[0] if text.splitlines() else text[:40]
    section = document.sections[0]
    section.header.paragraphs[0].text = "内部流转稿"
    document.save(path)


def write_xlsx(path: Path, text: str) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "案件"
    for index, line in enumerate(text.splitlines() or [text], start=1):
        sheet.cell(index, 1, line)
    workbook.save(path)


def write_digital_pdf(path: Path, text: str) -> None:
    document = pymupdf.open()
    page = document.new_page()
    fontfile = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    try:
        page.insert_font(fontname="noto", fontfile=fontfile)
        fontname = "noto"
    except Exception:
        fontname = "helv"
    y = 72
    for line in text.splitlines() or [text]:
        page.insert_text((72, y), line[:90], fontsize=11, fontname=fontname)
        y += 16
        if y > 760:
            page = document.new_page()
            if fontname == "noto":
                page.insert_font(fontname="noto", fontfile=fontfile)
            y = 72
    document.save(path)
    document.close()


def write_scanned_pdf(path: Path, text: str) -> None:
    digital = path.with_suffix(".digital.pdf")
    write_digital_pdf(digital, text)
    source = pymupdf.open(digital)
    page = source[0]
    pix = page.get_pixmap(dpi=120)
    scanned = pymupdf.open()
    image_page = scanned.new_page(width=page.rect.width, height=page.rect.height)
    image_page.insert_image(image_page.rect, pixmap=pix)
    scanned.save(path)
    scanned.close()
    source.close()
    digital.unlink(missing_ok=True)


def pdf_text(path: Path) -> str:
    document = pymupdf.open(path)
    text = "\n".join(page.get_text() for page in document)
    document.close()
    return text
