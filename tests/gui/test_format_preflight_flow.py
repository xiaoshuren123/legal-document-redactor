# -*- coding: utf-8 -*-
"""GUI在识别前展示格式预检结果。"""

import os
from zipfile import ZIP_DEFLATED, ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from docx import Document
from PySide6.QtWidgets import QApplication, QMessageBox

from src.gui import DesensitizeWindow, RestoreWindow


class _SyntheticWordBoundary:
    def convert_to_docx(self, source, destination):
        converted = Document()
        converted.add_paragraph("转换后的普通公开文本")
        converted.save(destination)


def test_gui_reports_blocked_docx_items_before_starting_recognition(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    source = tmp_path / "blocked.docx"
    document = Document()
    document.add_paragraph("合同正文")
    document.save(source)
    with ZipFile(source, "a", ZIP_DEFLATED) as package:
        package.writestr(
            "word/comments.xml",
            '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>',
        )

    messages = []
    monkeypatch.setattr(
        QMessageBox,
        "critical",
        lambda _parent, title, message: messages.append((title, message)),
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_args, **_kwargs: QMessageBox.Yes
    )
    window = DesensitizeWindow()

    window.load_file(str(source))
    if getattr(window, "worker", None) is not None:
        window.worker.wait(15000)
    app.processEvents()

    assert messages == []
    assert window.file_path == str(source)
    window.close()


def test_gui_confirms_doc_conversion_before_recognizing_prepared_docx(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    source = tmp_path / "legacy.doc"
    source.write_bytes(b"synthetic legacy doc")
    monkeypatch.setattr("src.format_preflight._running_word_processes", lambda: ())
    prompts = []
    critical_messages = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda _parent, title, message, *_args, **_kwargs: (
            prompts.append((title, message)) or QMessageBox.Yes
        ),
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        QMessageBox,
        "critical",
        lambda _parent, title, message: critical_messages.append((title, message)),
    )
    window = DesensitizeWindow(document_converter=_SyntheticWordBoundary())

    window.load_file(str(source))
    assert critical_messages == []
    window.worker.wait()
    app.processEvents()

    assert prompts == [
        (
            "格式预检提示",
            "• DOC旧格式将由本地Word转换为DOCX；最终输出为DOCX。\n\n是否确认已了解并继续？",
        ),
    ]
    assert window.input_file_path == str(source)
    assert window.file_path.endswith(".prepared.docx")
    assert window.output_extension == ".docx"
    assert "legacy.doc → DOCX" in window.file_label.text()


def test_restore_gui_rejects_format_without_strict_roundtrip(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    source = tmp_path / "masked.pdf"
    source.write_bytes(b"%PDF-1.4 synthetic")
    messages = []
    monkeypatch.setattr(
        QMessageBox,
        "critical",
        lambda _parent, title, message: messages.append((title, message)),
    )
    window = RestoreWindow()

    window.load_masked_file(str(source))
    app.processEvents()

    assert messages == [
        ("无法严格还原", "PDF 不属于本期严格还原格式；仅支持 TXT、DOCX、XLSX。"),
    ]
    assert window.src_path == ""
