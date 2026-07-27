# -*- coding: utf-8 -*-

from PySide6.QtWidgets import QApplication, QTableWidget
from PySide6.QtCore import QTimer

from src.gui import AliasSettingsDialog, DesensitizeWindow, RestoreWindow
from src.review import (
    DocumentBlock,
    EntityOccurrence,
    OccurrenceStatus,
    ReplacementMode,
    ReviewSession,
    SourceLocation,
)


def test_alias_mode_selector_explains_scenario_advantages_and_disadvantages():
    app = QApplication.instance() or QApplication([])
    dialog = AliasSettingsDialog(
        entities=(),
        session=None,
        token_map={},
        replacement_mode=ReplacementMode.MARKED_ALIAS,
        blocks=(),
    )
    try:
        assert dialog.mode_combo.currentData() == ReplacementMode.MARKED_ALIAS.value
        assert "标识假名模式（适合需准确还原）" in dialog.mode_combo.itemText(0)
        assert "自然假名模式（适合大模型阅读优先，可接受还原误差）" in dialog.mode_combo.itemText(1)
        description = dialog.mode_description.text()
        assert "适合场景" in description
        assert "优点" in description
        assert "缺点" in description
    finally:
        dialog.close()


def test_alias_settings_use_a_large_secondary_dialog_instead_of_the_narrow_sidebar():
    app = QApplication.instance() or QApplication([])
    block = DocumentBlock("txt-body", "txt", "txt/body", "联系人：赵小芳")
    occurrence = EntityOccurrence(
        "person-1",
        "赵小芳",
        "PERSON",
        SourceLocation("txt", "txt-body", "txt/body", 4, 7),
        status=OccurrenceStatus.CONFIRMED,
    )
    window = DesensitizeWindow()
    try:
        window.blocks = (block,)
        window.entities = [occurrence]
        window.session = ReviewSession((block,), (occurrence,))
        window._rebuild_token_map()
        window._refresh_overview()

        assert window.btn_alias_settings.text().startswith("设置脱敏方式与替换假名")
        assert "标识假名模式" in window.alias_settings_summary.text()
        assert window.findChildren(QTableWidget) == []

        dialog = AliasSettingsDialog(
            entities=window.entities,
            session=window.session,
            token_map=window._token_map,
            replacement_mode=ReplacementMode.MARKED_ALIAS,
            blocks=window.blocks,
            parent=window,
        )
        try:
            assert dialog.minimumWidth() >= 900
            assert dialog.minimumHeight() >= 600
            assert dialog.alias_table.rowCount() == 1
            assert dialog.alias_table.item(0, 3).text() == "张三"
            assert dialog.alias_table.item(0, 4).text() == "张三〔P01〕"
        finally:
            dialog.close()
    finally:
        window.close()


def test_secondary_dialog_cancel_discards_changes_and_save_applies_them():
    app = QApplication.instance() or QApplication([])
    block = DocumentBlock("txt-body", "txt", "txt/body", "联系人：赵小芳")
    occurrence = EntityOccurrence(
        "person-1",
        "赵小芳",
        "PERSON",
        SourceLocation("txt", "txt-body", "txt/body", 4, 7),
        status=OccurrenceStatus.CONFIRMED,
    )
    window = DesensitizeWindow()
    try:
        window.blocks = (block,)
        window.entities = [occurrence]
        window.session = ReviewSession((block,), (occurrence,))
        window._rebuild_token_map()
        window._refresh_overview()

        def cancel_edit():
            dialog = QApplication.activeModalWidget()
            dialog.alias_table.item(0, 3).setText("李四")
            dialog.mode_combo.setCurrentIndex(1)
            dialog.reject()

        QTimer.singleShot(0, cancel_edit)
        window._open_alias_settings()

        assert window._token_map[("PERSON", "赵小芳")]["alias"] == "张三"
        assert window._current_replacement_mode() is ReplacementMode.MARKED_ALIAS
        assert window._token_map[("PERSON", "赵小芳")]["marker"] == "P01"

        def save_edit():
            dialog = QApplication.activeModalWidget()
            dialog.alias_table.item(0, 3).setText("李四")
            dialog.mode_combo.setCurrentIndex(1)
            dialog.save_button.click()

        QTimer.singleShot(0, save_edit)
        window._open_alias_settings()

        assert window._token_map[("PERSON", "赵小芳")]["alias"] == "李四"
        assert window._current_replacement_mode() is ReplacementMode.NATURAL_ALIAS
        assert window._token_map[("PERSON", "赵小芳")]["marker"] == "P01"
        assert "自然假名模式" in window.alias_settings_summary.text()

        window.entities = []
        window._rebuild_token_map()
        window.entities = [occurrence]
        window._rebuild_token_map()
        window._refresh_overview()

        assert window._token_map[("PERSON", "赵小芳")]["alias"] == "李四"
        assert window._token_map[("PERSON", "赵小芳")]["marker"] == "P01"
    finally:
        window.close()


def test_restore_panel_auto_detects_mode_and_does_not_offer_fake_paste_input():
    app = QApplication.instance() or QApplication([])
    window = RestoreWindow()
    try:
        assert "自动采用“尽力还原”或“严格还原”" in window.restore_hint.text()
        assert window.input_text.isReadOnly()
        assert "粘贴" not in window.src_label.text()
    finally:
        window.close()
