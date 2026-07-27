# -*- coding: utf-8 -*-

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook

from src.review import DocumentBlock, ReviewSession
from src.workflow_registry import export_reviewed, load_document, restore_reviewed


@pytest.mark.parametrize("extension", [".doc", ".pptx", ".pdf"])
def test_unapproved_format_is_blocked_before_any_output_is_created(tmp_path, extension):
    source = tmp_path / f"source{extension}"
    output = tmp_path / f"masked{extension}"
    mapping = tmp_path / "masked.映射表.enc"
    block = DocumentBlock(
        id="document-body",
        format=extension.lstrip("."),
        path="document/body",
        text="无敏感内容",
    )
    session = ReviewSession([block])

    with pytest.raises(ValueError, match="尚未通过生产安全验收"):
        export_reviewed(
            source_path=str(source),
            output_path=str(output),
            mapping_path=str(mapping),
            session=session,
            groups=(),
            password="StrongPass1234!",
        )

    assert not output.exists()
    assert not mapping.exists()


def test_registry_routes_preflight_clean_docx_to_strict_export(tmp_path):
    source = tmp_path / "source.docx"
    document = Document()
    document.add_paragraph("普通公开文本")
    document.save(source)
    loaded = load_document(str(source))
    session = ReviewSession(loaded.blocks)
    session.confirm_no_candidates()

    output = tmp_path / "masked.docx"
    mapping = tmp_path / "masked.mapping.enc"
    result = export_reviewed(
        source_path=str(source),
        output_path=str(output),
        mapping_path=str(mapping),
        session=session,
        groups=(),
        password="StrongPass1234!",
    )

    assert result.output_path == output
    assert output.exists()
    assert mapping.exists()


def test_registry_routes_preflight_clean_xlsx_to_strict_export(tmp_path):
    source = tmp_path / "source.xlsx"
    workbook = Workbook()
    workbook.active["A1"] = "普通公开文本"
    workbook.save(source)
    loaded = load_document(str(source))
    session = ReviewSession(loaded.blocks)
    session.confirm_no_candidates()

    output = tmp_path / "masked.xlsx"
    mapping = tmp_path / "masked-xlsx.mapping.enc"
    result = export_reviewed(
        source_path=str(source),
        output_path=str(output),
        mapping_path=str(mapping),
        session=session,
        groups=(),
        password="StrongPass1234!",
    )

    assert result.output_path == output
    assert output.exists()
    assert mapping.exists()

    restored = tmp_path / "restored.xlsx"
    restore_reviewed(
        masked_path=str(output),
        mapping_path=str(mapping),
        output_path=str(restored),
        password="StrongPass1234!",
    )
    restored_book = load_workbook(restored, data_only=False)
    assert restored_book.active["A1"].value == "普通公开文本"
    restored_book.close()


@pytest.mark.parametrize("extension", [".doc", ".pdf", ".pptx"])
def test_restore_registry_rejects_formats_without_strict_roundtrip(tmp_path, extension):
    masked = tmp_path / f"masked{extension}"
    mapping = tmp_path / "masked.mapping.enc"
    output = tmp_path / f"restored{extension}"

    with pytest.raises(ValueError, match="严格还原"):
        restore_reviewed(
            masked_path=str(masked),
            mapping_path=str(mapping),
            output_path=str(output),
            password="StrongPass1234!",
        )

    assert not output.exists()
