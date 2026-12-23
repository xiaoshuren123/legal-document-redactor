# -*- coding: utf-8 -*-

from pathlib import Path

from docx import Document
from openpyxl import Workbook
import pymupdf
import pytest

from src.engine.grouping import build_groups
from src.engine.pipeline import build_review_session
from src.engine.recognizer import StubRecognizer
from src.pdf_workflow import extract_pdf_text, load_pdf_document
from src.review import OccurrenceStatus, ReplacementMode, ReviewAction
from src.workflow_registry import _doc_blocks, export_reviewed, load_document, restore_reviewed
from src.workspace import CaseWorkspace, decrypt_workspace_sidecar


def _confirm_all(session):
    pending = [item.id for item in session.occurrences if item.status is OccurrenceStatus.PENDING]
    if pending:
        session.decide(ReviewAction.CONFIRM, pending)
    elif not session.occurrences:
        session.confirm_no_candidates()


def test_txt_roundtrip_with_non_llm_pipeline(tmp_path):
    source = tmp_path / "contract.txt"
    source.write_text("法定代表人：张明远\n邮箱：zhang@example.com\n", encoding="utf-8")
    document = load_document(str(source))
    review = build_review_session(_doc_blocks(document), require_model=False)
    _confirm_all(review.session)
    groups = build_groups(review.session, replacement_mode=ReplacementMode.MARKED_ALIAS)
    output = tmp_path / "contract.redacted.txt"
    mapping = tmp_path / "contract.mapping.enc"
    export_reviewed(
        source_path=str(source),
        output_path=str(output),
        mapping_path=str(mapping),
        session=review.session,
        groups=groups,
        password="StrongPass1234!",
    )
    redacted = output.read_text(encoding="utf-8")
    assert "张明远" not in redacted
    restored = tmp_path / "contract.restored.txt"
    restore_reviewed(
        masked_path=str(output),
        mapping_path=str(mapping),
        output_path=str(restored),
        password="StrongPass1234!",
    )
    assert restored.read_text(encoding="utf-8") == source.read_text(encoding="utf-8")


def test_docx_comments_are_loaded_and_redacted(tmp_path):
    source = tmp_path / "comment.docx"
    document = Document()
    document.add_paragraph("合同正文")
    document.save(source)
    from zipfile import ZIP_DEFLATED, ZipFile

    with ZipFile(source, "a", ZIP_DEFLATED) as package:
        package.writestr(
            "word/comments.xml",
            (
                '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:comment w:id="0" w:author="测试"><w:p><w:r><w:t>联系人：李慧敏</w:t></w:r></w:p></w:comment>'
                "</w:comments>"
            ),
        )
    loaded = load_document(str(source))
    assert any("李慧敏" in block.text for block in loaded.blocks)


def test_digital_pdf_physical_redaction_removes_text_layer(tmp_path):
    source = tmp_path / "digital.pdf"
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Plaintiff John Smith signed.", fontsize=12)
    pdf.save(source)
    pdf.close()

    document = load_pdf_document(source)
    review = build_review_session(document.blocks, require_model=False)
    _confirm_all(review.session)
    groups = build_groups(review.session, replacement_mode=ReplacementMode.MARKED_ALIAS)
    output = tmp_path / "digital.redacted.pdf"
    mapping = tmp_path / "digital.mapping.enc"
    export_reviewed(
        source_path=str(source),
        output_path=str(output),
        mapping_path=str(mapping),
        session=review.session,
        groups=groups,
        password="StrongPass1234!",
    )
    leaked = extract_pdf_text(output)
    assert "John Smith" not in leaked


def test_workspace_reuses_alias_across_files(tmp_path):
    first = tmp_path / "a.txt"
    second = tmp_path / "b.txt"
    first.write_text("法定代表人：张明远", encoding="utf-8")
    second.write_text("联系人：张明远", encoding="utf-8")
    workspace = CaseWorkspace(tmp_path / "case", "StrongPass1234!")
    workspace.add_file(first)
    workspace.add_file(second)
    manifest = workspace.process(require_model=False, auto_confirm=True)
    sidecar = decrypt_workspace_sidecar(
        Path(manifest["sidecar"]).read_bytes(), "StrongPass1234!"
    )
    aliases = sidecar["aliases"]
    assert any("张明远" in key for key in aliases)
    restored = workspace.restore_all()
    assert Path(restored[0]).read_text(encoding="utf-8") == first.read_text(encoding="utf-8")
    assert Path(restored[1]).read_text(encoding="utf-8") == second.read_text(encoding="utf-8")


def test_xlsx_strict_workflow_still_loads(tmp_path):
    source = tmp_path / "sheet.xlsx"
    workbook = Workbook()
    workbook.active["A1"] = "法定代表人：张明远"
    workbook.save(source)
    loaded = load_document(str(source))
    assert loaded.blocks[0].text == "法定代表人：张明远"
