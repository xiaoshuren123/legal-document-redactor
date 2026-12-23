# -*- coding: utf-8 -*-
"""多格式识别前预检的公开行为。"""

from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document
from docx.oxml import OxmlElement
from fpdf import FPDF
from openpyxl import Workbook
import pytest

import src.format_preflight as format_preflight
from src.format_preflight import preflight_document
from src.format_preparation import DocumentPreparationBlockedError, prepare_document


class _SyntheticWordBoundary:
    """测试用Office系统边界；只生成可重新打开的已知DOCX。"""

    def convert_to_docx(self, source, destination):
        converted = Document()
        converted.add_paragraph("转换后的合成DOCX正文")
        converted.save(destination)


def test_txt_preflight_keeps_existing_strict_workflow_available(tmp_path):
    source = tmp_path / "contract.txt"
    source.write_text("法定代表人：张明远", encoding="utf-8")

    report = preflight_document(source)

    assert report.can_continue is True
    assert report.prepared_format == ".txt"
    assert report.automatic_items == ("UTF-8或UTF-8 BOM纯文本",)
    assert report.review_items == ()
    assert report.blocked_items == ()


def test_docx_comments_are_reported_as_blocking_before_recognition(tmp_path):
    source = tmp_path / "with-comments.docx"
    document = Document()
    document.add_paragraph("合同正文")
    document.save(source)

    with ZipFile(source, "a", ZIP_DEFLATED) as package:
        package.writestr(
            "word/comments.xml",
            '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            '<w:comment w:id="0" w:author="测试">含敏感批注</w:comment>'
            "</w:comments>",
        )

    report = preflight_document(source)

    assert report.can_continue is False
    assert report.blocked_items == ("检测到Word批注，当前无法自动处理。",)


def test_docx_images_are_reported_for_manual_review_without_claiming_ocr(tmp_path):
    source = tmp_path / "with-image.docx"
    document = Document()
    document.add_paragraph("含图片的合同正文")
    document.save(source)

    with ZipFile(source, "a", ZIP_DEFLATED) as package:
        package.writestr("word/media/image1.png", b"synthetic-image-placeholder")

    report = preflight_document(source)

    assert report.can_continue is True
    assert report.review_items == (
        "检测到1个图片对象；工具不执行OCR，请人工确认图片不含敏感信息。",
    )


def test_docx_tracked_changes_are_blocked_before_recognition(tmp_path):
    source = tmp_path / "with-revision.docx"
    document = Document()
    paragraph = document.add_paragraph()
    run = paragraph.add_run("修订中的敏感文字")
    insertion = OxmlElement("w:ins")
    paragraph._p.remove(run._r)
    insertion.append(run._r)
    paragraph._p.append(insertion)
    document.save(source)

    report = preflight_document(source)

    assert report.can_continue is False
    assert report.blocked_items == ("检测到Word修订内容，当前无法自动处理。",)


def test_docx_preflight_lists_all_unsupported_text_carriers(tmp_path):
    source = tmp_path / "unsupported-carriers.docx"
    document = Document()
    document.add_paragraph("合同正文")
    document.save(source)

    with ZipFile(source, "a", ZIP_DEFLATED) as package:
        package.writestr(
            "word/textbox.xml",
            '<w:txbxContent xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>',
        )
        package.writestr("word/footnotes.xml", "<footnotes/>")
        package.writestr("word/endnotes.xml", "<endnotes/>")
        package.writestr("word/embeddings/object1.bin", b"synthetic-object")

    report = preflight_document(source)

    assert report.can_continue is False
    assert report.blocked_items == (
        "检测到Word文本框，当前无法自动处理。",
        "检测到Word嵌入对象，当前无法自动处理。",
    )
    assert report.automatic_items == (
        "正文、表格、默认页眉页脚、脚注和尾注中的文本",
    )


def test_doc_input_is_prepared_as_docx_with_an_explicit_format_notice(tmp_path):
    source = tmp_path / "legacy-contract.doc"
    source.write_bytes(b"synthetic legacy doc boundary input")

    result = prepare_document(
        source,
        tmp_path / "prepared",
        converter=_SyntheticWordBoundary(),
    )

    assert result.source_format == ".doc"
    assert result.prepared_format == ".docx"
    assert result.prepared_path.suffix == ".docx"
    assert result.notices == (
        "DOC旧格式已在本地转换为DOCX；脱敏结果和还原结果均输出为DOCX。",
    )
    assert Document(result.prepared_path).paragraphs[0].text == "转换后的合成DOCX正文"


def test_doc_preflight_announces_local_word_conversion_and_docx_output(tmp_path, monkeypatch):
    source = tmp_path / "legacy-input.doc"
    source.write_bytes(b"synthetic legacy doc")
    monkeypatch.setattr(format_preflight, "_word_com_available", lambda: True)
    monkeypatch.setattr(format_preflight, "_running_word_processes", lambda: ())

    report = preflight_document(source)

    assert report.can_continue is True
    assert report.prepared_format == ".docx"
    assert report.review_items == (
        "DOC旧格式将由本地Word转换为DOCX；最终输出为DOCX。",
    )


def test_doc_preflight_blocks_when_word_is_already_running(tmp_path, monkeypatch):
    source = tmp_path / "legacy-input.doc"
    source.write_bytes(b"synthetic legacy doc")
    monkeypatch.setattr(format_preflight, "_word_com_available", lambda: True)
    monkeypatch.setattr(format_preflight, "_running_word_processes", lambda: (1234,))

    report = preflight_document(source)

    assert report.can_continue is False
    assert report.blocked_items == (
        "检测到Microsoft Word正在运行或存在残留进程；请先保存并关闭Word，必要时重启电脑后再转换DOC。",
    )


def test_pdf_preflight_allows_digital_text_but_blocks_scanned_pages(tmp_path):
    digital = tmp_path / "digital.pdf"
    digital_pdf = FPDF()
    digital_pdf.add_page()
    digital_pdf.set_font("Helvetica", size=12)
    digital_pdf.cell(0, 10, "Digital contract text for preflight")
    digital_pdf.output(digital)

    scanned = tmp_path / "scanned.pdf"
    scanned_pdf = FPDF()
    scanned_pdf.add_page()
    scanned_pdf.output(scanned)

    digital_report = preflight_document(digital)
    scanned_report = preflight_document(scanned)

    assert digital_report.can_continue is True
    assert digital_report.prepared_format == ".docx"
    assert digital_report.review_items == (
        "数字PDF将从现有文本层生成DOCX；版式可能重排，最终输出为DOCX。",
    )
    assert scanned_report.can_continue is False
    assert scanned_report.blocked_items == (
        "检测到扫描PDF或无可用文本层；当前不提供OCR，已阻断处理。",
    )


def test_only_digital_pdf_is_prepared_as_docx(tmp_path):
    digital = tmp_path / "digital-input.pdf"
    digital_pdf = FPDF()
    digital_pdf.add_page()
    digital_pdf.set_font("Helvetica", size=12)
    digital_pdf.cell(0, 10, "Digital contract prepared through Word")
    digital_pdf.output(digital)

    result = prepare_document(
        digital,
        tmp_path / "prepared-digital",
        converter=_SyntheticWordBoundary(),
    )

    assert result.prepared_format == ".docx"
    assert result.notices == (
        "数字PDF已在本地转换为DOCX；版式可能重排，脱敏结果和还原结果均输出为DOCX。",
    )

    scanned = tmp_path / "scanned-input.pdf"
    scanned_pdf = FPDF()
    scanned_pdf.add_page()
    scanned_pdf.output(scanned)

    with pytest.raises(DocumentPreparationBlockedError, match="不提供OCR"):
        prepare_document(
            scanned,
            tmp_path / "prepared-scanned",
            converter=_SyntheticWordBoundary(),
        )


def test_standard_xlsx_preflight_reports_text_cells_and_preserved_formulas(tmp_path):
    source = tmp_path / "standard.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet["A1"] = "法定代表人：张明远"
    sheet["B1"] = 100
    sheet["B2"] = 200
    sheet["B3"] = "=SUM(B1:B2)"
    workbook.save(source)

    report = preflight_document(source)

    assert report.can_continue is True
    assert report.prepared_format == ".xlsx"
    assert report.automatic_items == (
        "所有可见、隐藏和veryHidden工作表中的文本单元格与普通批注",
    )
    assert report.review_items == (
        "检测到1个公式；公式保持不变，工具不自动改写公式。",
    )


def test_xlsx_preflight_lists_unsupported_content_before_recognition(tmp_path):
    source = tmp_path / "unsupported.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet["A1"] = '=CONCAT("法定代表人：张明远", B1)'
    sheet.oddHeader.center.text = "客户名称：北京星河科技股份有限公司"
    workbook.save(source)

    with ZipFile(source, "a", ZIP_DEFLATED) as package:
        package.writestr("xl/drawings/drawing1.xml", "<drawing/>")
        package.writestr("xl/externalLinks/externalLink1.xml", "<externalLink/>")
        package.writestr("xl/embeddings/object1.bin", b"synthetic-object")

    report = preflight_document(source)

    assert report.can_continue is False
    assert report.blocked_items == (
        "检测到公式中的文本常量，当前无法在不改变公式语义的前提下自动处理。",
        "检测到XLSX页眉或页脚文本，当前无法自动处理。",
        "检测到XLSX drawing对象，当前无法保证保存后完整保留。",
        "检测到XLSX外部链接，当前无法自动处理。",
        "检测到XLSX嵌入对象，当前无法自动处理。",
    )
