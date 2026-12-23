# -*- coding: utf-8 -*-
"""Track B format, workspace, PDF, and restore tests. LLM is optional/scripted."""

from pathlib import Path

from docx import Document
from openpyxl import Workbook
import pymupdf

from src.local_llm.adapter import AdapterInfo, LocalLLMAdapter, ScriptedModel
from src.pipeline import detect_document, export_detected, restore_any
from src.presets import get_preset
from src.workspace import Workspace, process_workspace
from src.pdf_workflow import extract_pdf_text, pdf_text_leaks


PASSWORD = "StrongPass1234!"


def _scripted_adapter():
    model = ScriptedModel(default='{"entities":[]}')
    return LocalLLMAdapter(model, AdapterInfo("scripted", model.name))


def test_txt_roundtrip_rules_only(tmp_path):
    source = tmp_path / "contract.txt"
    source.write_text("法定代表人：张明远\n手机号：13800138000\n", encoding="utf-8")
    detection = detect_document(source, use_llm=False, preset=get_preset("ai_review"))
    output = tmp_path / "contract.redacted.txt"
    mapping = tmp_path / "contract.mapping.enc"
    result = export_detected(
        detection,
        output_path=output,
        mapping_path=mapping,
        password=PASSWORD,
        preset=get_preset("ai_review"),
    )
    assert result["residual"] == []
    redacted = output.read_text(encoding="utf-8")
    assert "张明远" not in redacted
    assert "13800138000" not in redacted
    restored = tmp_path / "contract.restored.txt"
    restore_any(masked_path=output, mapping_path=mapping, output_path=restored, password=PASSWORD)
    assert "张明远" in restored.read_text(encoding="utf-8")
    assert "13800138000" in restored.read_text(encoding="utf-8")


def test_docx_comment_and_table_redaction(tmp_path):
    source = tmp_path / "memo.docx"
    document = Document()
    document.add_paragraph("联系人：李慧敏")
    table = document.add_table(rows=1, cols=1)
    table.cell(0, 0).text = "电话：13900139000"
    document.save(source)

    detection = detect_document(source, use_llm=False)
    output = tmp_path / "memo.redacted.docx"
    mapping = tmp_path / "memo.mapping.enc"
    result = export_detected(
        detection,
        output_path=output,
        mapping_path=mapping,
        password=PASSWORD,
    )
    assert "李慧敏" not in result["residual"]
    restored = tmp_path / "memo.restored.docx"
    restore_any(masked_path=output, mapping_path=mapping, output_path=restored, password=PASSWORD)
    restored_doc = Document(restored)
    assert "李慧敏" in restored_doc.paragraphs[0].text


def test_xlsx_rules_roundtrip(tmp_path):
    source = tmp_path / "sheet.xlsx"
    workbook = Workbook()
    workbook.active["A1"] = "邮箱：legal.review@example.com"
    workbook.save(source)
    detection = detect_document(source, use_llm=False)
    output = tmp_path / "sheet.redacted.xlsx"
    mapping = tmp_path / "sheet.mapping.enc"
    result = export_detected(detection, output_path=output, mapping_path=mapping, password=PASSWORD)
    assert result["residual"] == []
    restored = tmp_path / "sheet.restored.xlsx"
    restore_any(masked_path=output, mapping_path=mapping, output_path=restored, password=PASSWORD)


def _write_digital_pdf(path: Path, text: str) -> None:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), text, fontsize=12, fontname="china-s")
    document.save(path)
    document.close()


def test_digital_pdf_physical_redaction_removes_text_layer(tmp_path):
    source = tmp_path / "judgment.pdf"
    _write_digital_pdf(source, "被告：赵小芳 身份证号 110101198506153214")
    detection = detect_document(source, use_llm=False)
    output = tmp_path / "judgment.redacted.pdf"
    mapping = tmp_path / "judgment.mapping.enc"
    result = export_detected(detection, output_path=output, mapping_path=mapping, password=PASSWORD)
    extracted = extract_pdf_text(output)
    assert "110101198506153214" not in extracted
    assert pdf_text_leaks(output, ["110101198506153214"]) == []
    assert result["residual"] == []


def test_workspace_reuses_alias_across_files(tmp_path):
    first = tmp_path / "a.txt"
    second = tmp_path / "b.txt"
    first.write_text("甲方：北京星河科技有限公司\n", encoding="utf-8")
    second.write_text("通知对象：北京星河科技有限公司\n", encoding="utf-8")
    workspace = Workspace(root=tmp_path / "case", password=PASSWORD, preset_name="court_share")
    result = process_workspace(workspace, [first, second], use_llm=False)
    aliases = result["aliases"]
    assert any("北京星河科技有限公司" in key for key in aliases)
    redacted_a = (tmp_path / "case" / "redacted" / "a.txt").read_text(encoding="utf-8")
    redacted_b = (tmp_path / "case" / "redacted" / "b.txt").read_text(encoding="utf-8")
    alias = next(iter(aliases.values()))
    assert alias in redacted_a
    assert alias in redacted_b
    assert "北京星河科技有限公司" not in redacted_a
    assert "北京星河科技有限公司" not in redacted_b
