# -*- coding: utf-8 -*-

from PySide6.QtWidgets import QApplication

from src.gui import DesensitizeWindow, RecognizeWorker
from src.review import DocumentBlock


def test_auto_language_is_resolved_once_for_all_document_blocks(monkeypatch):
    app = QApplication.instance() or QApplication([])
    blocks = [
        DocumentBlock(
            id="p1",
            format="txt",
            path="txt/body",
            text="本契約は当事者間で締結されるものとします。",
        ),
        DocumentBlock(
            id="p2",
            format="txt",
            path="txt/body",
            text="代表取締役：田中太郎",
        ),
    ]
    monkeypatch.setattr(
        "src.gui.presidio_engine.ensure_languages_available", lambda _languages: None
    )
    monkeypatch.setattr("src.gui.presidio_engine.recognize", lambda _text, _lang: [])

    results = []
    errors = []
    worker = RecognizeWorker(blocks, "auto", "japanese.txt")
    worker.finished_signal.connect(
        lambda session, occurrences: results.append((session, occurrences))
    )
    worker.error_signal.connect(errors.append)
    worker.run()
    app.processEvents()

    assert errors == []
    assert worker.effective_language == "ja"
    assert {(item.category, item.text) for item in results[0][1]} >= {
        ("PERSON", "田中太郎")
    }


def test_auto_chinese_document_never_runs_english_ner_on_ip_ui_paragraphs(
    monkeypatch,
):
    app = QApplication.instance() or QApplication([])
    paragraphs = (
        "运维费用：自2026年6月1日起算，至2027年5月31日，连续12个月运维期间中，"
        "乙方按照每月2,250元的标准向甲方收取运维服务费用：具体涵盖国内外动态代理"
        "IP（地址）费用750元、日常常规运维人工费用500元及项目所涉渠道",
        "功能测试及报告：针对甲方项目是否实现本附件第1.2条约定的项目目的、系统功能"
        "要求及系统是否正常顺畅运行无轻微故障，UI设计及功能对应产出一致等问题，乙方"
        "应在完成相应开发工作后进行测试，以保证新增功能上线正常运行，并且还应按照主"
        "协议要求向甲方提供运维报告",
    )
    # 整份文档达到旧英文候选阈值，但中文仍为唯一主要语言。
    english_note = "This appendix contains enough Latin letters to activate the old English candidate."
    blocks = [
        DocumentBlock(id=f"p{index}", format="txt", path="txt/body", text=text)
        for index, text in enumerate((*paragraphs, english_note), 1)
    ]
    checked = []
    ner_calls = []

    monkeypatch.setattr(
        "src.gui.presidio_engine.ensure_languages_available",
        lambda languages: checked.append(tuple(languages)),
    )

    def fake_ner(text, language):
        ner_calls.append(language)
        if language == "en" and text in paragraphs:
            from src.entity import RecognizedEntity

            return [RecognizedEntity(text, 0, len(text), "PERSON")]
        return []

    monkeypatch.setattr("src.gui.presidio_engine.recognize", fake_ner)
    results = []
    worker = RecognizeWorker(blocks, "auto", "chinese.txt")
    worker.finished_signal.connect(
        lambda session, occurrences: results.append((session, occurrences))
    )
    worker.run()
    app.processEvents()

    assert worker.effective_language == "zh"
    assert worker.ner_languages == ("zh",)
    assert checked == [("zh",)]
    assert ner_calls == []
    assert not {
        item.text for item in results[0][1] if item.category == "PERSON"
    }.intersection(paragraphs)


def test_foreign_gui_policy_keeps_amount_and_public_registration_visible(monkeypatch):
    app = QApplication.instance() or QApplication([])
    text = (
        "Contract No.: NDA-2026-01\n"
        "Amount: USD 50,000\n"
        "Patent No.: US1234567\n"
        "Company Number: 12345678"
    )
    block = DocumentBlock(id="body", format="txt", path="txt/body", text=text)
    monkeypatch.setattr(
        "src.gui.presidio_engine.ensure_languages_available", lambda _languages: None
    )
    monkeypatch.setattr("src.gui.presidio_engine.recognize", lambda _text, _lang: [])
    results = []
    worker = RecognizeWorker([block], "en", "english.txt")
    worker.finished_signal.connect(
        lambda session, occurrences: results.append((session, occurrences))
    )
    worker.run()
    app.processEvents()

    pairs = {(item.category, item.text) for item in results[0][1]}
    assert ("CONTRACT_NO", "NDA-2026-01") in pairs
    assert not {"MONEY", "PATENT", "USCC"} & {category for category, _ in pairs}


def test_residual_scanner_uses_frozen_language_even_if_combo_changes(monkeypatch):
    app = QApplication.instance() or QApplication([])
    calls = []
    monkeypatch.setattr(
        "src.gui.recognize_effective_text_strict",
        lambda text, language, **kwargs: calls.append(
            (text, language, tuple(kwargs["ner_languages"]))
        ) or (),
    )
    window = DesensitizeWindow()
    try:
        window._effective_language = "ja"
        window._ner_languages = ("zh", "ja")  # 模拟旧会话残留的多语言状态
        window.lang_combo.setCurrentIndex(2)  # 识别后改成英文，不得影响复扫
        scanner = window._make_residual_scanner()
        scanner("出力テキスト")
        assert calls == [("出力テキスト", "ja", ("ja",))]
    finally:
        window.close()
        app.processEvents()


def test_default_aliases_follow_the_frozen_document_language():
    app = QApplication.instance() or QApplication([])
    window = DesensitizeWindow()
    try:
        expected = {
            "en": ("Alex Brown", "Company001"),
            "ja": ("山田太郎", "会社001"),
            "ko": ("김민준", "회사001"),
        }
        for language, (person_alias, company_alias) in expected.items():
            window._effective_language = language
            assert window._default_alias("PERSON", 1, "", set()) == person_alias
            assert window._default_alias("COMPANY", 1, "", set()) == company_alias

        window._effective_language = "zh"
        assert window._default_alias("PERSON", 1, "", set()) == "张三"
    finally:
        window.close()
        app.processEvents()
