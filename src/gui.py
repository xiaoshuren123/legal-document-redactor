# -*- coding: utf-8 -*-
"""
脱敏工具 - 图形界面（PySide6）

严格安全层接入版。所有脱敏 / 还原操作都走 workflow_registry 的统一入口：
  load_document     加载文件，得到带 DocumentBlock 的结构
  export_reviewed   按人工复核结果生成脱敏件 + 版本化加密映射表
  restore_reviewed  用映射表 + 密码严格还原

识别走严格管线（规则 + Presidio NER），任何识别失败都阻断处理，
不再静默降级，也不再使用 str.replace 自写循环。

四步流程（对应项目红线"脱敏环节必须由人审查完成"）：
  ① 选择文件    拖入或浏览 docx/txt
  ② 自动识别    工具扫描敏感信息（纯本地）
  ③ 人工确认    高亮展示识别结果，可勾选/取消/编辑展示别名【红线在此】
  ④ 输出结果    生成可读假名脱敏版 + 加密映射表（原子写盘）
"""

import os
import sys
import time
import tempfile
from pathlib import Path

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QFileDialog, QTextEdit, QTableWidget,
    QTableWidgetItem, QCheckBox, QHeaderView, QMessageBox, QLineEdit,
    QDialog, QDialogButtonBox, QGroupBox, QSplitter, QTabWidget,
    QPlainTextEdit, QComboBox, QListWidget, QListWidgetItem, QMenu,
    QToolButton, QGridLayout, QFrame, QInputDialog
)
from PySide6.QtCore import Qt, QThread, Signal, QPoint
from PySide6.QtGui import QFont, QColor, QTextCharFormat, QTextCursor, QAction

from .workflow_registry import (
    load_document, export_reviewed, restore_reviewed, is_strict_format,
)
from .format_preflight import preflight_document
from .format_preparation import prepare_document
from .review import (
    ReviewSession, ReviewAction, EntityOccurrence, EntityGroup,
    SourceLocation, DocumentBlock, generate_internal_token,
    OccurrenceStatus, ManualOccurrence, ReplacementMode,
    expand_recognized_values_to_exact_occurrences,
)
from .strict_recognition import RecognitionBlockedError, recognize_effective_text_strict
from .legal_language_rules import (
    AmbiguousLanguageError,
    collect_tagged_entities,
    resolve_effective_language,
)
from .alias_profiles import get_alias_profile
from .recognizers import recognize as recognize_rules, _dedup_and_sort
from . import presidio_engine
from .txt_workflow import ResidualRiskError, TxtWorkflowStatus
from .entity import label_of, color_of, CATEGORY_META, register_category
from .handlers.dispatcher import (
    read_any, write_any, check_pdf_scanned,
    supported_read_exts, supported_write_exts,
)


# ============================================================
# 辅助：从 load_document 的返回值统一取 blocks
# ============================================================

def _doc_to_blocks(doc):
    """load_document 对 txt 返回 TxtDocument（.block），其余返回 .blocks。"""
    if hasattr(doc, "blocks"):
        return tuple(doc.blocks)
    if hasattr(doc, "block"):
        return (doc.block,)
    raise ValueError("无法从文档对象获取 blocks。")


def _format_residual_details(items):
    """生成仅在本地对话框展示的复扫明细，不写入日志或磁盘。"""
    lines = []
    for index, item in enumerate(items, 1):
        location = getattr(item, "location", None)
        path = getattr(location, "path", "脱敏输出")
        start = getattr(location, "start", getattr(item, "start", "?"))
        end = getattr(location, "end", getattr(item, "end", "?"))
        category = getattr(item, "category", "UNKNOWN")
        value = getattr(item, "text", "")
        lines.append(
            f"{index}. [{category}] {value!r}\n"
            f"   位置：{path}，字符 {start}-{end}"
        )
    return "\n".join(lines) or "没有可定位的复扫明细。"


def _alias_mode_description(mode):
    if ReplacementMode(mode) is ReplacementMode.NATURAL_ALIAS:
        return (
            "适合场景：优先用于大模型分析、总结、审查，并可接受还原后人工复核。\n"
            "优点：输出自然，假名可直接编辑，大模型更容易理解和改写。\n"
            "缺点：还原依赖假名匹配，可能误还原或漏还原，结果必须人工复核。"
        )
    return (
        "适合场景：大模型处理后仍需准确恢复真实信息。\n"
        "优点：输出如“张三〔P01〕”，通过唯一标识校验并严格还原。\n"
        "缺点：文本带编号；大模型必须原样保留完整标识，缺失、修改或复制会阻断还原。"
    )


def _actual_alias_output(mode, info):
    if ReplacementMode(mode) is ReplacementMode.NATURAL_ALIAS:
        return info.get("alias", "")
    return f"{info.get('alias', '')}〔{info.get('marker', '')}〕"


def _validate_alias_settings(token_map, blocks, mode):
    aliases = []
    source_text = "\n".join(block.text for block in blocks)
    mode = ReplacementMode(mode)
    for (category, original), info in token_map.items():
        alias = info.get("alias", "")
        if not alias.strip():
            return f"[{label_of(category)}] {original} 的替换假名不能为空。"
        if alias != alias.strip():
            return f"替换假名“{alias}”首尾不能包含空格。"
        if any(ord(char) < 32 for char in alias):
            return f"替换假名“{alias}”不能包含控制字符或换行。"
        if "〔" in alias or "〕" in alias:
            return f"替换假名“{alias}”不能包含系统保留标识括号。"
        if alias == original:
            return f"替换假名“{alias}”不能与真实原文相同。"
        if alias in aliases:
            return f"不同主体不能使用相同替换假名“{alias}”。"
        if mode is ReplacementMode.NATURAL_ALIAS and alias in source_text:
            return f"自然假名“{alias}”已存在于原文，可能误还原，请更换。"
        aliases.append(alias)
    return ""


# ============================================================
# 密码对话框（本地使用，仅要求非空）
# ============================================================

class PasswordDialog(QDialog):
    """输入一次本地映射表密码。"""

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)

        hint = QLabel(
            "请为加密映射表设置密码（用于日后还原）。\n"
            "⚠ 此密码无法找回，请妥善保管。密码仅要求非空。"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #555; font-size: 12px;")
        layout.addWidget(hint)

        self.pwd1 = QLineEdit()
        self.pwd1.setEchoMode(QLineEdit.Password)
        self.pwd1.setPlaceholderText("输入密码")
        layout.addWidget(QLabel("密码："))
        layout.addWidget(self.pwd1)

        self.msg = QLabel("")
        self.msg.setStyleSheet("color: #C62828; font-size: 12px;")
        self.msg.setWordWrap(True)
        layout.addWidget(self.msg)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel
        )
        buttons.button(QDialogButtonBox.Ok).setText("确定")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_accept(self):
        p1 = self.pwd1.text()
        if not p1:
            self.msg.setText("请输入密码。")
            return
        self.accept()

    def password(self) -> str:
        return self.pwd1.text()


class AliasSettingsDialog(QDialog):
    """宽屏二级页面：集中选择脱敏模式并编辑全部主体假名。"""

    def __init__(
        self,
        *,
        entities,
        session,
        token_map,
        replacement_mode,
        blocks,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle("设置脱敏方式与替换假名")
        self.setMinimumSize(1000, 650)
        self.resize(1120, 720)
        self._entities = tuple(entities)
        self._session = session
        self._blocks = tuple(blocks)
        self._token_map = {key: dict(value) for key, value in token_map.items()}
        self._build_ui(ReplacementMode(replacement_mode))
        self._refresh_table()

    @property
    def replacement_mode(self):
        return ReplacementMode(self.mode_combo.currentData())

    @property
    def token_map(self):
        return {key: dict(value) for key, value in self._token_map.items()}

    def _build_ui(self, replacement_mode):
        layout = QVBoxLayout(self)
        title = QLabel("脱敏方式与替换假名")
        title.setStyleSheet("font-size: 18px; font-weight: bold; color: #1565C0;")
        layout.addWidget(title)

        intro = QLabel(
            "先选择使用场景，再按主体检查或编辑假名。保存后才会应用到脱敏文件；取消不会修改原设置。"
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color: #555;")
        layout.addWidget(intro)

        mode_box = QGroupBox("一、选择脱敏方式")
        mode_layout = QVBoxLayout(mode_box)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem(
            "标识假名模式（适合需准确还原）",
            ReplacementMode.MARKED_ALIAS.value,
        )
        self.mode_combo.addItem(
            "自然假名模式（适合大模型阅读优先，可接受还原误差）",
            ReplacementMode.NATURAL_ALIAS.value,
        )
        mode_index = self.mode_combo.findData(replacement_mode.value)
        self.mode_combo.setCurrentIndex(max(0, mode_index))
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        mode_layout.addWidget(self.mode_combo)
        self.mode_description = QLabel()
        self.mode_description.setWordWrap(True)
        self.mode_description.setStyleSheet(
            "background: #F5F8FC; border: 1px solid #D7E3F1; "
            "padding: 10px; color: #37474F;"
        )
        mode_layout.addWidget(self.mode_description)
        layout.addWidget(mode_box)

        table_box = QGroupBox("二、检查并编辑替换假名")
        table_layout = QVBoxLayout(table_box)
        tools = QHBoxLayout()
        self.entity_count_label = QLabel()
        self.entity_count_label.setStyleSheet("font-weight: bold;")
        tools.addWidget(self.entity_count_label)
        tools.addStretch()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索类别、原文或假名")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.setMinimumWidth(280)
        self.search_input.textChanged.connect(self._filter_rows)
        tools.addWidget(self.search_input)
        table_layout.addLayout(tools)

        self.alias_table = QTableWidget(0, 5)
        self.alias_table.setHorizontalHeaderLabels(
            ["类别 / 状态", "原文内容", "出现次数", "替换假名（可编辑）", "实际输出（只读）"]
        )
        self.alias_table.setAlternatingRowColors(True)
        self.alias_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.alias_table.verticalHeader().setDefaultSectionSize(34)
        header = self.alias_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        header.setSectionResizeMode(4, QHeaderView.Stretch)
        self.alias_table.itemChanged.connect(self._on_alias_item_changed)
        table_layout.addWidget(self.alias_table, 1)

        hint = QLabel(
            "同一主体的全部出现位置会同步使用该假名；编号由系统管理，不可编辑。"
        )
        hint.setStyleSheet("color: #777;")
        table_layout.addWidget(hint)
        layout.addWidget(table_box, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.save_button = buttons.button(QDialogButtonBox.Save)
        self.save_button.setText("保存设置")
        self.save_button.setStyleSheet(
            "QPushButton { background-color: #1565C0; color: white; "
            "font-size: 13px; padding: 7px 22px; font-weight: bold; }"
        )
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._on_mode_changed()

    def _grouped_entities(self):
        grouped = {}
        order = []
        for entity in self._entities:
            key = (entity.category, entity.text)
            if key not in grouped:
                grouped[key] = []
                order.append(key)
            grouped[key].append(entity)
        return grouped, order

    def _refresh_table(self):
        grouped, order = self._grouped_entities()
        self.entity_count_label.setText(
            f"共 {len(order)} 个主体，{sum(len(items) for items in grouped.values())} 处命中"
        )
        self.alias_table.blockSignals(True)
        self.alias_table.setRowCount(0)
        for row, key in enumerate(order):
            category, text = key
            occurrences = grouped[key]
            info = self._token_map.get(
                key, {"token": "", "alias": "", "marker": ""}
            )
            pending = any(
                self._session.get(item.id).status is OccurrenceStatus.PENDING
                for item in occurrences
            )
            values = (
                f"{'待确认' if pending else '已确认'} · {label_of(category)}",
                text,
                str(len(occurrences)),
                info.get("alias", ""),
                _actual_alias_output(self.replacement_mode, info),
            )
            self.alias_table.insertRow(row)
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.UserRole, key)
                if column != 3:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                if column == 0:
                    item.setForeground(QColor(color_of(category)))
                self.alias_table.setItem(row, column, item)
        self.alias_table.blockSignals(False)
        self._filter_rows(self.search_input.text())

    def _on_mode_changed(self, *_args):
        self.mode_description.setText(_alias_mode_description(self.replacement_mode))
        if not hasattr(self, "alias_table"):
            return
        self.alias_table.blockSignals(True)
        for row in range(self.alias_table.rowCount()):
            key_item = self.alias_table.item(row, 3)
            if key_item is None:
                continue
            info = self._token_map.get(tuple(key_item.data(Qt.UserRole)), {})
            self.alias_table.item(row, 4).setText(
                _actual_alias_output(self.replacement_mode, info)
            )
        self.alias_table.blockSignals(False)

    def _on_alias_item_changed(self, item):
        if item.column() != 3:
            return
        key = item.data(Qt.UserRole)
        if not key or tuple(key) not in self._token_map:
            return
        self._token_map[tuple(key)]["alias"] = item.text()
        output_item = self.alias_table.item(item.row(), 4)
        self.alias_table.blockSignals(True)
        output_item.setText(
            _actual_alias_output(self.replacement_mode, self._token_map[tuple(key)])
        )
        self.alias_table.blockSignals(False)

    def _filter_rows(self, query):
        query = query.strip().lower()
        for row in range(self.alias_table.rowCount()):
            haystack = " ".join(
                self.alias_table.item(row, column).text()
                for column in (0, 1, 3, 4)
            ).lower()
            self.alias_table.setRowHidden(row, bool(query and query not in haystack))

    def _on_accept(self):
        _, active_keys = self._grouped_entities()
        active_map = {
            key: value for key, value in self._token_map.items() if key in active_keys
        }
        error = _validate_alias_settings(
            active_map, self._blocks, self.replacement_mode
        )
        if error:
            QMessageBox.warning(self, "替换假名无效", error)
            return
        self.accept()


# ============================================================
# 识别线程
# ============================================================

class RecognizeWorker(QThread):
    """后台严格识别线程。

    接收 (blocks, language, file_path)，对每个 block 跑规则 + Presidio NER，
    合并后构建 ReviewSession。

    - 成功：finished_signal 发射 (session, occurrence_list)
    - 失败：error_signal 发射错误消息（不静默降级）
    """
    finished_signal = Signal(object, list)
    error_signal = Signal(str)

    def __init__(self, blocks, language="auto", file_path=""):
        super().__init__()
        self.blocks = tuple(blocks)
        self.language = language  # "auto" / "zh" / "en" / "ja" / "ko"
        self.file_path = file_path
        self.effective_language = None
        self.ner_languages = ()

    def run(self):
        try:
            # 整份文档只冻结一个有效语言；避免首次按block识别、导出按全文
            # 复扫产生语言漂移，也避免在一份文件内叠加多个法律规则包。
            full_text = "\n".join(block.text for block in self.blocks)
            try:
                self.effective_language = resolve_effective_language(
                    full_text, self.language
                )
            except AmbiguousLanguageError as exc:
                raise RecognitionBlockedError(str(exc)) from exc
            # 规则与 NER 必须使用同一个已冻结的文档语言。禁止根据整卷中
            # 零散外文内容追加其他模型，否则英文模型会把含 IP/UI 的中文
            # 长段当作单个 PERSON token。
            self.ner_languages = (self.effective_language,)

            # 健康检查 + 模型预加载（失败即阻断，不降级）
            try:
                presidio_engine.ensure_languages_available(
                    tuple(dict.fromkeys(
                        (self.effective_language,) + self.ner_languages
                    ))
                )
            except Exception as exc:
                raise RecognitionBlockedError(
                    "本地识别模型不可用，已阻断处理。"
                ) from exc

            occurrences = []
            counter = 0
            provenance_id = 0

            for blk in self.blocks:
                if not blk.text:
                    continue
                try:
                    tagged = list(collect_tagged_entities(
                        blk.text,
                        self.effective_language,
                        ner_languages=self.ner_languages,
                        rule_provider=recognize_rules,
                        ner_provider=presidio_engine.recognize,
                    ))
                except Exception as exc:
                    raise RecognitionBlockedError(
                        "本地识别模型不可用，已阻断处理。"
                    ) from exc

                combined = _dedup_and_sort([e for e, _ in tagged])
                if not combined:
                    continue

                # 溯源表
                provenance = {}
                for e, src in tagged:
                    key = (e.text, e.start, e.end, e.category)
                    provenance.setdefault(key, set()).add(src)

                for ent in combined:
                    counter += 1
                    key = (ent.text, ent.start, ent.end, ent.category)
                    sources = tuple(sorted(provenance.get(key, {"rule"})))
                    ner_langs = tuple(
                        s[4:] for s in sources if s.startswith("ner:")
                    )
                    origin = "ner" if ner_langs else "rule"
                    provenance_id += 1
                    occurrences.append(
                        EntityOccurrence(
                            id=f"auto-{provenance_id:04d}-{counter:04d}",
                            text=ent.text,
                            category=ent.category,
                            location=SourceLocation(
                                format=blk.format,
                                block_id=blk.id,
                                path=blk.path,
                                start=ent.start,
                                end=ent.end,
                            ),
                            sources=sources,
                            languages=ner_langs,
                            origin=origin,
                        )
                    )

            occurrences = list(
                expand_recognized_values_to_exact_occurrences(self.blocks, occurrences)
            )
            session = ReviewSession(self.blocks, occurrences)
            self.finished_signal.emit(session, list(session.occurrences))
        except RecognitionBlockedError as exc:
            self.error_signal.emit(str(exc))
        except Exception as exc:
            self.error_signal.emit(f"识别过程发生错误：{exc}")


# ============================================================
# 脱敏面板
# ============================================================

class DesensitizeWindow(QWidget):
    """脱敏面板（作为主窗口标签页使用）。

    交互模式：原文驱动（Word 批注式）。
      - 左侧原文区：直接在原文上用背景色标注敏感信息，鼠标悬停显示类别。
        律师可选中原文一段文字 → 右键 → 选类别 → 新增标记；
        右键已有色块 → 取消标记 / 改类别；拖选调整范围。
      - 右侧只读列表：概览所有标记项，跟随原文变化同步更新，不可操作。
    数据来源：self.entities（EntityOccurrence 列表，按绝对起始位置排序），
    所有脱敏/导出操作都从 self.entities 读取。
    """

    def __init__(self, document_converter=None):
        super().__init__()
        self.document_converter = document_converter
        self.input_file_path = ""
        self.file_path = ""
        self.output_extension = ".txt"
        self._file_display_name = ""     # 当前文件的显示名（含"→ DOCX"转换提示），识别完成时恢复用
        self._prepared_temp_dir = None
        self.document = None           # load_document 的返回值
        self.blocks = ()               # tuple[DocumentBlock]
        self.session = None            # ReviewSession
        self.occurrence_list = []      # EntityOccurrence 列表（与 session.occurrences 同序，自动识别结果）
        # 原文驱动模式的数据源：当前所有标记项（EntityOccurrence 列表，按绝对起始位置排序）
        self.entities = []
        # 显示文本里每个 block 的绝对起始偏移（用于高亮与位置换算）
        self._block_abs_offset = {}    # block_id -> abs_start
        self._block_abs_end = {}       # block_id -> abs_end（含换行）
        self._blocks_by_id = {}        # block_id -> DocumentBlock
        self._full_text = ""           # 拼接后的全文（与 text_view 显示一致）
        # (category, text) -> internal_token + display_alias 缓存，脱敏时使用
        self._token_map = {}           # key -> {"token": str, "alias": str, "marker": str}
        self._replacement_mode = ReplacementMode.MARKED_ALIAS
        self._effective_language = None  # 本次识别冻结的整份文档唯一语言
        self._ner_languages = ()        # 冻结为与文档有效语言一致的单语言元组
        self._manual_seq = 0           # 人工标记 id 计数
        self._saved_selection = None   # 右键按下时保存的选区（防清除）

        # --- 类别级开关（会话内临时状态，不持久化） ---
        # 全量已识别实体（含 REJECTED），用于灰显渲染与类别开关统计；不随单条驳回而缩减
        self._all_entities = []
        # 当前启用的类别集合；每次打开新文件默认全选
        self._enabled_categories = set()
        # category -> QCheckBox 控件映射
        self._category_checkboxes = {}
        # 用户显式单条取消的 occ id（实现"单条取消优先"，避免被类别开关批量 CONFIRM 恢复）
        self._singly_rejected_ids = set()
        # 类别筛选区折叠状态（会话内，默认展开）
        self._filter_collapsed = False

        self._build_ui()
        self._refresh_overview()
        self.setAcceptDrops(True)  # 启用文件拖拽

    def _build_ui(self):
        layout = QVBoxLayout(self)

        # --- 顶部：标题 + 说明 ---
        title = QLabel("法律文书脱敏工具  ·  本地运行 · 全程离线")
        title.setStyleSheet("font-size: 18px; font-weight: bold; color: #1565C0;")
        layout.addWidget(title)

        hint = QLabel(
            "流程：① 选择文件 → ② 自动识别 → ③ 在原文上确认（选中文字右键标记 / 右键色块改类别或取消）→ ④ 生成脱敏件 + 加密映射表\n"
            "脱敏版与加密映射表分开保管，上传前仍须由律师最终确认\n"
            "支持TXT、DOCX、DOC、XLSX和数字PDF；DOC与数字PDF会先转换为DOCX，扫描PDF和PPTX暂不支持"
        )
        hint.setStyleSheet("color: #555; font-size: 12px;")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        # --- 文件选择区 ---
        file_box = QGroupBox("第一步：选择文件（可拖拽文件到此，或点浏览）")
        file_layout = QHBoxLayout(file_box)
        self.file_label = QLabel("未选择文件  ·  支持TXT / DOCX / DOC / XLSX / 数字PDF")
        self.file_label.setStyleSheet("color: #888;")
        btn_browse = QPushButton("浏览…")
        btn_browse.clicked.connect(self._on_browse)
        file_layout.addWidget(self.file_label, 1)
        file_layout.addWidget(btn_browse)
        layout.addWidget(file_box)

        # --- 语言选择区 ---
        lang_box = QHBoxLayout()
        lang_box.addWidget(QLabel("识别语言："))
        self.lang_combo = QComboBox()
        self.lang_combo.addItems(["自动检测", "中文 (zh)", "英文 (en)", "日语 (ja)", "韩语 (ko)"])
        self.lang_combo.setStyleSheet("padding: 2px;")
        lang_box.addWidget(self.lang_combo)
        lang_box.addStretch()
        lang_hint = QLabel("首次识别多语种会加载模型，约3-5秒；识别失败将阻断处理")
        lang_hint.setStyleSheet("color: #999; font-size: 11px;")
        lang_box.addWidget(lang_hint)
        layout.addLayout(lang_box)

        # --- 主体：原文标注区 + 只读概览列表（左右分栏）---
        splitter = QSplitter(Qt.Horizontal)

        # 左：原文标注区（可直接操作：选中右键标记）
        left_box = QGroupBox(
            "第二步 / 第三步：原文标注区（选中文字 → 右键 → 选类别；右键色块可改类别/取消）"
        )
        left_layout = QVBoxLayout(left_box)
        self.text_view = QTextEdit()
        self.text_view.setReadOnly(True)  # 只读但仍允许鼠标选中
        self.text_view.setFont(QFont("Microsoft YaHei", 10))
        # 自定义右键菜单
        self.text_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.text_view.customContextMenuRequested.connect(self._on_context_menu)
        # 安装事件过滤器：鼠标悬停色块时显示类别 tooltip
        self.text_view.viewport().installEventFilter(self)
        search_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("全文精确搜索")
        self.search_input.returnPressed.connect(self._find_next)
        search_row.addWidget(self.search_input, 1)
        btn_find = QPushButton("查找下一处")
        btn_find.clicked.connect(self._find_next)
        search_row.addWidget(btn_find)
        left_layout.addLayout(search_row)
        left_layout.addWidget(self.text_view)

        review_actions = QGroupBox("标注操作（先点击标记或框选文字）")
        review_actions_layout = QVBoxLayout(review_actions)
        category_row = QHBoxLayout()
        self.review_selection_label = QLabel("当前：未选择文字或标记")
        category_row.addWidget(self.review_selection_label, 1)
        category_row.addWidget(QLabel("类别："))
        self.review_category_combo = QComboBox()
        for cat in CATEGORY_META:
            self.review_category_combo.addItem(label_of(cat), cat)
            index = self.review_category_combo.count() - 1
            self.review_category_combo.setItemData(
                index, QColor(color_of(cat)), Qt.ForegroundRole
            )
        self.review_category_combo.setMinimumContentsLength(10)
        self.review_category_combo.currentIndexChanged.connect(
            self._update_review_action_state
        )
        category_row.addWidget(self.review_category_combo)
        # 自定义类别入口（人工标注用，不持久化）：弹输入框新建类别名，
        # 会话内有效，关程序即消失。详见 _create_custom_category。
        self.btn_new_category = QPushButton("➕ 新建类别")
        self.btn_new_category.clicked.connect(self._on_new_category)
        category_row.addWidget(self.btn_new_category)
        self.btn_add_selection = QPushButton("新增标记")
        self.btn_add_selection.setEnabled(False)
        self.btn_add_selection.clicked.connect(self.add_mark_from_selection)
        category_row.addWidget(self.btn_add_selection)
        review_actions_layout.addLayout(category_row)

        existing_row = QHBoxLayout()
        self.btn_confirm_selection = QPushButton("确认标记")
        self.btn_confirm_selection.clicked.connect(self.confirm_current_mark)
        self.btn_change_selection = QPushButton("改为所选类别")
        self.btn_change_selection.clicked.connect(self.change_current_mark_category)
        self.btn_adjust_selection = QPushButton("调整到选区")
        self.btn_adjust_selection.clicked.connect(
            self.adjust_current_mark_to_selection
        )
        self.btn_remove_selection = QPushButton("取消标记")
        self.btn_remove_selection.clicked.connect(self.remove_current_mark)
        for button in (
            self.btn_confirm_selection,
            self.btn_change_selection,
            self.btn_adjust_selection,
            self.btn_remove_selection,
        ):
            button.setEnabled(False)
            existing_row.addWidget(button)
        existing_row.addStretch()
        review_actions_layout.addLayout(existing_row)
        left_layout.addWidget(review_actions)
        self.text_view.selectionChanged.connect(self._on_review_cursor_changed)
        self.text_view.cursorPositionChanged.connect(self._on_review_cursor_changed)

        op_hint = QLabel(
            "操作：点击已有色块或框选文字后，直接使用上方按钮；"
            "右键菜单保留为快捷方式。鼠标悬停色块可看类别。"
        )
        op_hint.setStyleSheet("color: #999; font-size: 11px;")
        op_hint.setWordWrap(True)
        left_layout.addWidget(op_hint)
        splitter.addWidget(left_box)

        # 右：只读概览列表（跟随原文变化同步更新，不可操作）
        right_box = QGroupBox("类别筛选与脱敏设置")
        right_layout = QVBoxLayout(right_box)

        settings_box = QGroupBox("第四步：脱敏方式与替换假名")
        settings_layout = QVBoxLayout(settings_box)
        self.alias_settings_summary = QLabel()
        self.alias_settings_summary.setWordWrap(True)
        self.alias_settings_summary.setStyleSheet(
            "background: #F5F8FC; border: 1px solid #D7E3F1; "
            "padding: 8px; color: #37474F;"
        )
        settings_layout.addWidget(self.alias_settings_summary)
        self.btn_alias_settings = QPushButton("设置脱敏方式与替换假名…")
        self.btn_alias_settings.setStyleSheet(
            "QPushButton { background-color: #E3F2FD; color: #0D47A1; "
            "font-size: 13px; padding: 8px 14px; font-weight: bold; "
            "border: 1px solid #90CAF9; }"
            "QPushButton:hover { background-color: #BBDEFB; }"
        )
        self.btn_alias_settings.clicked.connect(self._open_alias_settings)
        self.btn_alias_settings.setEnabled(False)
        settings_layout.addWidget(self.btn_alias_settings)
        right_layout.addWidget(settings_box)

        # --- 类别筛选折叠区：识别完成后显示本次命中的各类别（带数量），取消勾选=整类不脱敏 ---
        self.filter_toggle_btn = QToolButton()
        self.filter_toggle_btn.setText("▼")
        self.filter_toggle_btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.filter_toggle_btn.setStyleSheet("QToolButton { border: none; font-weight: bold; }")
        self.filter_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.filter_toggle_btn.clicked.connect(self._toggle_filter_collapse)
        filter_title = QLabel("类别筛选（取消勾选=整类不脱敏，原文中变灰保留可见）")
        filter_title.setStyleSheet("font-weight: bold; color: #1565C0;")
        filter_header_row = QHBoxLayout()
        filter_header_row.setSpacing(6)
        filter_header_row.addWidget(self.filter_toggle_btn)
        filter_header_row.addWidget(filter_title)
        filter_header_row.addStretch()
        right_layout.addLayout(filter_header_row)

        self.filter_content = QWidget()
        self._filter_grid = QGridLayout(self.filter_content)
        self._filter_grid.setContentsMargins(4, 2, 4, 2)
        self._filter_grid.setHorizontalSpacing(8)
        self._filter_grid.setVerticalSpacing(2)
        right_layout.addWidget(self.filter_content)

        filter_hint = QLabel(
            "勾选=该类别参与脱敏；取消=该类别整批不脱敏（仍可单条微调：在原文右键单条取消）。"
        )
        filter_hint.setStyleSheet("color: #999; font-size: 11px;")
        filter_hint.setWordWrap(True)
        right_layout.addWidget(filter_hint)

        # 确认按钮区
        btn_layout = QHBoxLayout()
        self.btn_export = QPushButton("📤 导出表格")
        self.btn_export.setStyleSheet(
            "QPushButton { font-size: 12px; padding: 8px 16px; }"
        )
        self.btn_export.setEnabled(False)
        self.btn_export.setVisible(False)
        self.btn_export.clicked.connect(self._on_export_table)
        btn_layout.addWidget(self.btn_export)
        self.btn_undo = QPushButton("↶ 撤销")
        self.btn_undo.setEnabled(False)
        self.btn_undo.clicked.connect(self._on_undo)
        btn_layout.addWidget(self.btn_undo)
        self.btn_redo = QPushButton("↷ 重做")
        self.btn_redo.setEnabled(False)
        self.btn_redo.clicked.connect(self._on_redo)
        btn_layout.addWidget(self.btn_redo)
        self.btn_confirm_empty = QPushButton("确认已检查零候选")
        self.btn_confirm_empty.setVisible(False)
        self.btn_confirm_empty.clicked.connect(self._on_confirm_empty)
        btn_layout.addWidget(self.btn_confirm_empty)
        btn_layout.addStretch()
        self.btn_desensitize = QPushButton("🔒 我已确认，开始脱敏")
        self.btn_desensitize.setStyleSheet(
            "QPushButton { background-color: #1565C0; color: white; "
            "font-size: 14px; padding: 8px 24px; font-weight: bold; }"
            "QPushButton:hover { background-color: #0D47A1; }"
        )
        self.btn_desensitize.setEnabled(False)
        self.btn_desensitize.clicked.connect(self._on_desensitize)
        btn_layout.addWidget(self.btn_desensitize)
        right_layout.addLayout(btn_layout)

        splitter.addWidget(right_box)
        splitter.setSizes([700, 400])
        layout.addWidget(splitter, 1)

        legend_hint = QLabel(
            "颜色仅用于快速定位；准确类别以上方类别下拉框、标记文字和悬停提示为准。"
        )
        legend_hint.setStyleSheet("color: #777; font-size: 11px;")
        legend_hint.setWordWrap(True)
        layout.addWidget(legend_hint)

    # --- 第①步：选择文件 ---
    def _on_browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择法律文书",
            "",
            "支持的文件 (*.txt *.docx *.doc *.xlsx *.pdf);;Word (*.docx *.doc);;Excel (*.xlsx);;数字PDF (*.pdf);;文本 (*.txt)",
        )
        if path:
            self.load_file(path)

    def load_file(self, path: str):
        """加载文件并触发识别（_on_browse 和拖拽共用）。"""
        preflight = preflight_document(path)
        if not preflight.can_continue:
            QMessageBox.critical(
                self,
                "存在无法自动处理的内容",
                "\n".join(f"• {item}" for item in preflight.blocked_items),
            )
            return
        if preflight.review_items:
            answer = QMessageBox.question(
                self,
                "格式预检提示",
                "\n".join(f"• {item}" for item in preflight.review_items)
                + "\n\n是否确认已了解并继续？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return

        prepared_path = path
        if Path(path).suffix.lower() in {".doc", ".pdf"}:
            if self._prepared_temp_dir is not None:
                self._prepared_temp_dir.cleanup()
            self._prepared_temp_dir = tempfile.TemporaryDirectory(
                prefix=".ldmp-prepared-",
                dir=str(Path(path).resolve().parent),
            )
            try:
                prepared = prepare_document(
                    path,
                    self._prepared_temp_dir.name,
                    converter=self.document_converter,
                )
                prepared_path = str(prepared.prepared_path)
                converted_preflight = preflight_document(prepared_path)
                if not converted_preflight.can_continue:
                    QMessageBox.critical(
                        self,
                        "转换后的DOCX仍有无法自动处理内容",
                        "\n".join(f"• {item}" for item in converted_preflight.blocked_items),
                    )
                    self._prepared_temp_dir.cleanup()
                    self._prepared_temp_dir = None
                    return
            except Exception as ex:
                self._prepared_temp_dir.cleanup()
                self._prepared_temp_dir = None
                QMessageBox.critical(self, "格式转换失败", str(ex))
                return

        self.input_file_path = path
        self.file_path = prepared_path
        self.output_extension = Path(prepared_path).suffix.lower()
        if prepared_path != path:
            self._file_display_name = f"{os.path.basename(path)} → DOCX"
        else:
            self._file_display_name = os.path.basename(path)
        # 先显示"识别中"，识别完成（_on_recognized/_on_recognize_error）再恢复正常文件名。
        # 首次识别会加载 spaCy 模型（约 3-5 秒），这期间必须有视觉反馈，否则用户会以为卡住。
        self.file_label.setText(f"{self._file_display_name}  ·  ⏳ 识别中…")
        self.file_label.setStyleSheet("color: #FB8C00; font-weight: bold;")

        # 用严格层加载文档（自动按格式路由）
        try:
            self.document = load_document(prepared_path)
            self.blocks = _doc_to_blocks(self.document)
        except ValueError as ex:
            QMessageBox.critical(self, "加载失败", str(ex))
            return
        except Exception as ex:
            QMessageBox.critical(self, "加载失败", f"无法读取文件：\n{ex}")
            return

        if not self.blocks or not any(blk.text.strip() for blk in self.blocks):
            QMessageBox.warning(self, "文件为空", "文件内容为空，请检查。")
            return

        # 展示原文（多 block 用换行拼接）+ 记录绝对偏移
        self._render_text(self.blocks)

        # 重置原文驱动状态
        self.entities = []
        self._token_map = {}
        self._effective_language = None
        self._ner_languages = ()
        self._manual_seq = 0
        self._refresh_overview()

        # 后台严格识别
        self.btn_desensitize.setEnabled(False)
        self.btn_export.setEnabled(False)
        self._recognize_async()

    def _render_text(self, blocks):
        """把多 block 文本拼接到 text_view，并记录每个 block 的绝对偏移。"""
        parts = []
        self._block_abs_offset = {}
        self._block_abs_end = {}
        self._blocks_by_id = {}
        cursor = 0
        for blk in blocks:
            self._block_abs_offset[blk.id] = cursor
            self._blocks_by_id[blk.id] = blk
            parts.append(blk.text)
            cursor += len(blk.text) + 1  # +1 给换行
            self._block_abs_end[blk.id] = cursor  # 含换行后的绝对结束
            parts.append("\n")
        if parts and parts[-1] == "\n":
            parts.pop()
        self._full_text = "".join(parts)
        self.text_view.setPlainText(self._full_text)

    def _find_next(self):
        value = self.search_input.text()
        if not value:
            return
        if self.text_view.find(value):
            return
        cursor = self.text_view.textCursor()
        cursor.setPosition(0)
        self.text_view.setTextCursor(cursor)
        if not self.text_view.find(value):
            QMessageBox.information(self, "未找到", f"全文未找到：{value}")

    # --- 拖拽支持 ---
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if not urls:
            return
        path = urls[0].toLocalFile()
        if not path:
            return
        if Path(path).suffix.lower() not in {".txt", ".docx", ".doc", ".xlsx", ".pdf"}:
            QMessageBox.warning(self, "不支持的文件",
                                "当前支持：.txt / .docx / .doc / .xlsx / 数字.pdf")
            return
        self.load_file(path)

    # --- 第②步：自动识别 ---
    def _recognize_async(self):
        lang_map = {0: "auto", 1: "zh", 2: "en", 3: "ja", 4: "ko"}
        language = lang_map.get(self.lang_combo.currentIndex(), "auto")
        self.worker = RecognizeWorker(self.blocks, language, self.file_path)
        self.worker.finished_signal.connect(self._on_recognized)
        self.worker.error_signal.connect(self._on_recognize_error)
        self.worker.start()

    def _restore_file_label(self):
        """识别结束后恢复顶部文件名为正常显示（去掉"识别中…"提示）。"""
        self.file_label.setText(self._file_display_name)
        self.file_label.setStyleSheet("color: #1565C0; font-weight: bold;")

    def _on_recognize_error(self, message):
        self._restore_file_label()
        QMessageBox.critical(
            self, "识别引擎不可用",
            f"识别引擎不可用，已阻断处理。\n\n{message}\n\n"
            "请检查本地模型（spaCy 多语种模型）是否已正确安装。"
        )

    def _on_recognized(self, session, occurrences):
        """识别完成，载入 entities 并高亮原文。"""
        self._restore_file_label()
        self.session = session
        self.occurrence_list = list(occurrences)
        self.entities = list(occurrences)
        self._effective_language = self.worker.effective_language
        self._ner_languages = self.worker.ner_languages

        # 类别级开关：全量快照（含后续被驳回的项，用于灰显与统计）+ 默认全选 + 重置单条取消标记
        self._all_entities = list(occurrences)
        self._enabled_categories = {e.category for e in occurrences}
        self._singly_rejected_ids = set()
        self._render_category_filter()

        # v6：识别完成后，把启用类别（默认全选）的候选批量 CONFIRM，
        # 让"开始脱敏"按钮立即可点（你确认的交互：识别后默认全部 CONFIRMED）。
        # 用户通过类别开关取消整类、单条取消、原文右键调整来排除不想脱敏的项。
        # 这是"人工审查"的体现——用户看到了识别结果并主动决定保留/排除，
        # 而不是被迫逐条点"确认"。
        pending_ids = [
            e.id for e in occurrences
            if e.category in self._enabled_categories
            and self.session.get(e.id).status is OccurrenceStatus.PENDING
        ]
        if pending_ids:
            self.session.decide(ReviewAction.CONFIRM, pending_ids)

        # 预分配 Token + 别名缓存（按 (category, text) 分组，与脱敏导出一致）
        self._rebuild_token_map()

        # 高亮 + 概览
        self._render_highlights()

        if not occurrences:
            QMessageBox.information(
                self, "未识别到敏感信息",
                "未在文件中识别到敏感信息。\n"
                "你可以在原文上手动选中文字 → 右键 → 选类别 来补标。\n"
                "（可能文件本身不含敏感内容，或需人工检查）"
            )

        self._enable_action_buttons()

    def _rebuild_token_map(self):
        """补齐稳定 Token、可编辑假名和只读编号；重建时保留用户编辑。"""
        source_text = "\n".join(blk.text for blk in self.blocks)
        previous = self._token_map
        used_tokens = {item["token"] for item in previous.values() if item.get("token")}
        used_aliases = set()
        used_markers = {item.get("marker", "") for item in previous.values()}
        rebuilt = {}
        alias_counter = {}
        # 保持稳定顺序：按 category 再 text
        keys = []
        seen = set()
        for ent in self.entities:
            k = (ent.category, ent.text)
            if k not in seen:
                seen.add(k)
                keys.append(k)
        for index, (category, text) in enumerate(keys, 1):
            existing = previous.get((category, text))
            if existing:
                rebuilt[(category, text)] = dict(existing)
                used_aliases.add(existing.get("alias", ""))
                continue
            token = generate_internal_token(category, source_text, used_tokens)
            used_tokens.add(token)
            alias_counter[category] = alias_counter.get(category, 0) + 1
            alias = self._default_alias(
                category, alias_counter[category], source_text, used_aliases
            )
            used_aliases.add(alias)
            marker_number = index
            marker = f"P{marker_number:02d}"
            while marker in used_markers:
                marker_number += 1
                marker = f"P{marker_number:02d}"
            used_markers.add(marker)
            rebuilt[(category, text)] = {
                "token": token,
                "alias": alias,
                "marker": marker,
            }
        previous.update(rebuilt)
        self._token_map = previous

    def _default_alias(self, category, sequence, source_text, used_aliases):
        profile = get_alias_profile(self._effective_language)
        if profile is not None:
            if category == "PERSON":
                for candidate in profile.PERSON_ALIASES:
                    if candidate not in source_text and candidate not in used_aliases:
                        return candidate
            prefix = profile.PREFIXES.get(category, label_of(category))
            suffix = sequence
            while True:
                candidate = f"{prefix}{suffix:03d}"
                if candidate not in source_text and candidate not in used_aliases:
                    return candidate
                suffix += 1
        if category == "PERSON":
            candidates = (
                "张三", "李四", "王五", "赵六", "孙七", "周八",
                "吴九", "郑十", "陈一", "刘二", "杨明", "黄华",
            )
            for candidate in candidates:
                if candidate not in source_text and candidate not in used_aliases:
                    return candidate
            suffix = sequence
            while True:
                candidate = f"张某{suffix}"
                if candidate not in source_text and candidate not in used_aliases:
                    return candidate
                suffix += 1
        base = f"{label_of(category)}{sequence:03d}"
        suffix = sequence
        while base in source_text or base in used_aliases:
            suffix += 1
            base = f"{label_of(category)}{suffix:03d}"
        return base

    # ============================================================
    # 位置换算工具：绝对偏移 ↔ (block_id, block 内 start/end)
    # ============================================================

    def _abs_to_location(self, abs_start, abs_end):
        """把 text_view 内的绝对选区换算成 (block_id, rel_start, rel_end)。

        选区必须完整落在单个 block 内（不可跨 block，因为换行分隔符不属于任何 block）。
        返回 None 表示跨 block 或越界，调用方应提示冲突。
        """
        if abs_start < 0 or abs_end <= abs_start:
            return None
        # 找到包含 abs_start 的 block
        target_blk = None
        for blk_id, off in self._block_abs_offset.items():
            end_with_nl = self._block_abs_end[blk_id] - 1  # 不含换行符
            if off <= abs_start < end_with_nl:
                target_blk = blk_id
                break
        if target_blk is None:
            return None
        blk = self._blocks_by_id[target_blk]
        off = self._block_abs_offset[target_blk]
        rel_start = abs_start - off
        rel_end = abs_end - off
        # 校验选区不跨 block、不越界
        if rel_end > len(blk.text):
            return None
        if abs_end > self._block_abs_end[target_blk] - 1:
            # 选区跨入了换行符或下一个 block
            return None
        return (target_blk, rel_start, rel_end)

    def _entity_abs_range(self, ent):
        """EntityOccurrence -> (abs_start, abs_end)，None 表示位置失效。"""
        off = self._block_abs_offset.get(ent.location.block_id)
        if off is None:
            return None
        return (off + ent.location.start, off + ent.location.end)

    def _find_entity_at(self, abs_pos):
        """返回包含 abs_pos 的第一条 entity（按绝对位置），没有则 None。"""
        for ent in self.entities:
            rng = self._entity_abs_range(ent)
            if rng and rng[0] <= abs_pos < rng[1]:
                return ent
        return None

    def _find_entities_in_range(self, abs_start, abs_end):
        """返回与 [abs_start, abs_end) 有重叠的全部 entity。"""
        hits = []
        for ent in self.entities:
            rng = self._entity_abs_range(ent)
            if rng is None:
                continue
            if not (rng[1] <= abs_start or rng[0] >= abs_end):
                hits.append(ent)
        return hits

    def _update_review_action_state(self):
        """根据原文当前选区更新可见操作栏。"""
        cursor = self.text_view.textCursor()
        has_selection = cursor.hasSelection()
        hits = []
        if self.session is not None:
            if has_selection:
                hits = self._find_entities_in_range(
                    cursor.selectionStart(), cursor.selectionEnd()
                )
            else:
                ent = self._find_entity_at(cursor.position())
                if ent is not None:
                    hits = [ent]

        can_add = self.session is not None and has_selection and not hits
        self.btn_add_selection.setEnabled(can_add)
        current = hits[0] if len(hits) == 1 else None
        can_confirm = False
        if current is not None:
            # 自动识别后当前产品会默认确认候选，但工具栏的“确认标记”仍应
            # 可见可用，让用户得到明确反馈；重复确认是幂等的人机操作。
            can_confirm = (
                self.session.get(current.id).status is not OccurrenceStatus.REJECTED
            )
        self.btn_confirm_selection.setEnabled(can_confirm)
        self.btn_change_selection.setEnabled(
            current is not None
            and self.review_category_combo.currentData() != current.category
        )
        self.btn_adjust_selection.setEnabled(current is not None and has_selection)
        self.btn_remove_selection.setEnabled(current is not None)
        if can_add:
            selected = cursor.selectedText().replace("\u2029", "\n")
            self.review_selection_label.setText(f"当前选区：{selected[:24]}")
        elif len(hits) == 1:
            ent = hits[0]
            self.review_selection_label.setText(
                f"当前标记：[{label_of(ent.category)}] {ent.text[:24]}"
            )
        elif len(hits) > 1:
            self.review_selection_label.setText(
                f"当前选区跨越 {len(hits)} 条标记，请缩小选区"
            )
        else:
            self.review_selection_label.setText("当前：未选择文字或标记")

    def _on_review_cursor_changed(self):
        """点击标记时同步其真实类别，再更新操作可用性。"""
        ent = self._current_action_entity() if self.session is not None else None
        if ent is not None:
            index = self.review_category_combo.findData(ent.category)
            if index >= 0 and index != self.review_category_combo.currentIndex():
                self.review_category_combo.blockSignals(True)
                self.review_category_combo.setCurrentIndex(index)
                self.review_category_combo.blockSignals(False)
        self._update_review_action_state()

    def _current_action_entity(self):
        """返回操作栏当前唯一指向的标记；没有或跨多条时返回 None。"""
        cursor = self.text_view.textCursor()
        if cursor.hasSelection():
            hits = self._find_entities_in_range(
                cursor.selectionStart(), cursor.selectionEnd()
            )
            return hits[0] if len(hits) == 1 else None
        return self._find_entity_at(cursor.position())

    def add_mark_from_selection(self):
        """用操作栏所选类别标记原文当前选区。"""
        cursor = self.text_view.textCursor()
        if not cursor.hasSelection():
            QMessageBox.warning(self, "无法标记", "请先在原文中框选文字。")
            return
        category = self.review_category_combo.currentData()
        self._add_entity(category, cursor.selectionStart(), cursor.selectionEnd())
        self._saved_selection = None
        self._update_review_action_state()

    def confirm_current_mark(self):
        """确认操作栏当前指向的自动候选。"""
        ent = self._current_action_entity()
        if ent is None:
            QMessageBox.warning(self, "无法确认", "请先点击一条已有标记。")
            return
        self._confirm_entity(ent)
        self._saved_selection = None
        self._update_review_action_state()

    def adjust_current_mark_to_selection(self):
        """把操作栏当前唯一标记调整到当前框选范围。"""
        ent = self._current_action_entity()
        if ent is None:
            QMessageBox.warning(
                self, "无法调整", "选区必须只关联一条已有标记。"
            )
            return
        self.adjust_mark_to_selection(ent.id)
        self._update_review_action_state()

    def change_current_mark_category(self):
        """把操作栏当前唯一标记改为下拉框所选类别。"""
        ent = self._current_action_entity()
        if ent is None:
            QMessageBox.warning(self, "无法改类别", "请先点击一条已有标记。")
            return
        self._change_category(ent, self.review_category_combo.currentData())
        self._saved_selection = None
        self._update_review_action_state()

    def remove_current_mark(self):
        """取消操作栏当前唯一标记，并保留驳回审计状态。"""
        ent = self._current_action_entity()
        if ent is None:
            QMessageBox.warning(self, "无法取消", "请先点击一条已有标记。")
            return
        self._remove_entity(ent)
        self._saved_selection = None
        self._update_review_action_state()

    # ============================================================
    # 右键菜单（原文驱动交互的核心）
    # ============================================================

    def _on_context_menu(self, pos: QPoint):
        """根据是否有选区 / 是否落在色块上，弹出不同右键菜单。"""
        if self.session is None or not self._full_text:
            return
        # 关键修复：优先使用 eventFilter 保存的选区
        # （右键点击会清除选区，必须提前保存）
        if self._saved_selection is not None:
            sel_start, sel_end = self._saved_selection
            has_selection = True
        else:
            cursor = self.text_view.textCursor()
            has_selection = cursor.hasSelection()
            sel_start = cursor.selectionStart()
            sel_end = cursor.selectionEnd()
        # 修正选区方向（selectionStart 始终是较小值）
        if sel_start > sel_end:
            sel_start, sel_end = sel_end, sel_start
        # 检查右键点击位置是否落在保存的选区内——如果是，保持选区
        click_cursor = self.text_view.cursorForPosition(pos)
        click_pos = click_cursor.position()
        if has_selection and not (sel_start <= click_pos <= sel_end):
            # 右键点在选区外了，清除保存的选区
            self._saved_selection = None
            has_selection = False

        menu = QMenu(self)

        if has_selection:
            overlaps = self._find_entities_in_range(sel_start, sel_end)
            if len(overlaps) == 0:
                # 纯净选区：可新增标记
                self._populate_mark_menu(menu, sel_start, sel_end)
            elif len(overlaps) == 1:
                ent = overlaps[0]
                rng = self._entity_abs_range(ent)
                # 选区完全包含在单条标记内 → 调整范围
                if rng and sel_start >= rng[0] and sel_end <= rng[1]:
                    self._populate_adjust_menu(menu, ent, sel_start, sel_end)
                else:
                    # 选区与单条标记部分重叠 → 提示先取消原标记
                    act = menu.addAction(
                        f"选区与已有「{label_of(ent.category)}」标记部分重叠，请先取消该标记再标记"
                    )
                    act.setEnabled(False)
            else:
                # 跨多条标记
                act = menu.addAction(
                    f"选区跨越 {len(overlaps)} 条标记，请先逐条取消冲突的标记"
                )
                act.setEnabled(False)
        else:
            # 无选区：看点击位置是否落在色块上
            ent = self._find_entity_at(click_pos)
            if ent is not None:
                self._populate_entity_menu(menu, ent)
            else:
                # 无选区也无色块：给个提示
                act = menu.addAction("选中一段文字后再右键标记")
                act.setEnabled(False)

        if not menu.actions():
            return
        menu.exec(self.text_view.viewport().mapToGlobal(pos))

    def _populate_mark_menu(self, menu: QMenu, sel_start, sel_end):
        """选区为纯净文本时：列出全部类别供「标记为…」。"""
        # 先做一次位置换算校验，跨 block 直接禁用并提示
        loc = self._abs_to_location(sel_start, sel_end)
        header_text = self._full_text[sel_start:sel_end]
        if loc is None:
            act = menu.addAction("选区跨越了文档块边界，无法标记（请在单段内选择）")
            act.setEnabled(False)
            return
        header = menu.addAction(f"标记「{header_text[:12]}{'…' if len(header_text) > 12 else ''}」为：")
        header.setEnabled(False)
        menu.addSeparator()
        for cat in CATEGORY_META:
            label = label_of(cat)
            act = menu.addAction(f"{label}")
            act.triggered.connect(lambda _checked=False, c=cat: self._add_entity(c, sel_start, sel_end))
        menu.addSeparator()
        act_new = menu.addAction("➕ 新建自定义类别…")
        act_new.triggered.connect(
            lambda _checked=False, ss=sel_start, se=sel_end: self._on_new_category_and_mark(ss, se)
        )

    def _populate_adjust_menu(self, menu: QMenu, ent, sel_start, sel_end):
        """选区完全落在单条标记内：「调整此标记范围」。"""
        header = menu.addAction(f"调整「{label_of(ent.category)}」标记范围为当前选区")
        act = menu.addAction("调整此标记范围")
        act.triggered.connect(
            lambda _checked=False, occurrence_id=ent.id,
            selection=(sel_start, sel_end):
            self.adjust_mark_to_selection(occurrence_id, selection)
        )
        menu.addSeparator()
        # 也允许取消
        act_del = menu.addAction("取消此标记")
        act_del.triggered.connect(lambda _checked=False: self._remove_entity(ent))

    def _populate_entity_menu(self, menu: QMenu, ent):
        """无选区且点中色块：取消标记 / 改为其他类别。"""
        header = menu.addAction(f"当前：{label_of(ent.category)} 「{ent.text}」")
        header.setEnabled(False)
        menu.addSeparator()
        current = self.session.get(ent.id)
        if current.status is OccurrenceStatus.PENDING:
            act_confirm = menu.addAction("确认脱敏")
            act_confirm.triggered.connect(
                lambda _checked=False: self._confirm_entity(ent)
            )
            menu.addSeparator()
        act_del = menu.addAction("取消此标记")
        act_del.triggered.connect(lambda _checked=False: self._remove_entity(ent))
        menu.addSeparator()
        change_menu = menu.addMenu("改为…")
        for cat in CATEGORY_META:
            if cat == ent.category:
                continue
            label = label_of(cat)
            act = change_menu.addAction(f"{label}")
            act.triggered.connect(lambda _checked=False, c=cat: self._change_category(ent, c))
        change_menu.addSeparator()
        act_new = change_menu.addAction("➕ 新建自定义类别…")
        act_new.triggered.connect(
            lambda _checked=False, e=ent: self._on_new_category_and_change(e)
        )

    # ============================================================
    # entity 增删改（同步写回 ReviewSession，保证脱敏链路一致）
    # ============================================================

    def _confirm_entity(self, ent):
        """确认一条自动候选，并同步界面中的不可变 occurrence 快照。"""
        try:
            self.session.decide(ReviewAction.CONFIRM, (ent.id,))
        except ValueError as ex:
            QMessageBox.warning(self, "确认失败", str(ex))
            return
        updated = self.session.get(ent.id)
        self.entities = [updated if item.id == ent.id else item for item in self.entities]
        self._render_highlights()
        self._enable_action_buttons()

    def _add_entity(self, category, abs_start, abs_end):
        """新增一条人工标记。位置换算到 SourceLocation 后通过 session.add_manual 入库。"""
        loc = self._abs_to_location(abs_start, abs_end)
        if loc is None:
            QMessageBox.warning(self, "无法标记", "选区跨越文档块边界或越界，无法标记。")
            return
        block_id, rel_start, rel_end = loc
        blk = self._blocks_by_id[block_id]
        text = blk.text[rel_start:rel_end]
        if not text.strip():
            QMessageBox.warning(self, "空白选区", "选中的是空白文本，无法标记。")
            return
        # 与已有标记重叠则拒绝（保持区间互斥）
        for ent in self.entities:
            rng = self._entity_abs_range(ent)
            if rng and not (rng[1] <= abs_start or rng[0] >= abs_end):
                QMessageBox.warning(
                    self, "位置冲突",
                    f"选区与已有「{label_of(ent.category)}」标记重叠，请先取消该标记。"
                )
                return
        location = SourceLocation(
            format=blk.format, block_id=blk.id, path=blk.path,
            start=rel_start, end=rel_end,
        )
        self._manual_seq += 1
        occ_id = f"manual-{self._manual_seq:04d}"
        try:
            created = self.session.add_manual(
                category=category, locations=(location,), occurrence_ids=(occ_id,)
            )
        except ValueError as ex:
            QMessageBox.warning(self, "标记失败", str(ex))
            return
        ent = created[0]
        self.entities.append(ent)
        # 人工补标也要纳入全量快照与启用集合（人工补标的类别应出现在筛选区且默认启用）。
        self._all_entities.append(ent)
        self._enabled_categories.add(category)
        self._render_category_filter()
        self._rebuild_token_map()
        self._render_highlights()
        self._enable_action_buttons()

    def _remove_entity(self, ent):
        """取消一条标记：从 self.entities 移除，并把 session 里该 occ 翻成 REJECTED。"""
        if ent in self.entities:
            self.entities.remove(ent)
        # 记录为"用户显式单条取消"，类别开关重新勾选时不会批量恢复它（实现"单条取消优先"）。
        self._singly_rejected_ids.add(ent.id)
        try:
            self.session.decide(ReviewAction.REJECT, (ent.id,))
        except ValueError:
            pass
        self._rebuild_token_map()
        self._render_highlights()
        self._enable_action_buttons()

    def _change_category(self, ent, new_category):
        """把一条标记改为新类别，作为一次可撤销的人工决定。"""
        try:
            self.session.change_category(ent.id, new_category)
        except ValueError as ex:
            QMessageBox.warning(self, "改类别失败", str(ex))
            return
        # 改类别后 occurrence 的 category 已变，全量快照必须从 session 重建，
        # 否则灰显与类别筛选仍按旧类别归类。
        self._all_entities = list(self.session.occurrences)
        self._sync_entities_from_session()

    def adjust_mark_to_selection(
        self,
        occurrence_id: str,
        selection: tuple[int, int] | None = None,
    ):
        """把指定标记调整为原文框中的当前选区。"""
        cursor = self.text_view.textCursor()
        if selection is not None:
            abs_start, abs_end = selection
        elif cursor.hasSelection():
            abs_start, abs_end = cursor.selectionStart(), cursor.selectionEnd()
        else:
            QMessageBox.warning(self, "无法调整", "请先在原文中重新框选标记范围。")
            return
        try:
            ent = self.session.get(occurrence_id)
        except ValueError:
            QMessageBox.warning(self, "无法调整", "该标记已不存在，请重新选择。")
            return
        self._adjust_entity(ent, abs_start, abs_end)
        self._saved_selection = None

    def _adjust_entity(self, ent, abs_start, abs_end):
        """把一条标记的范围调整为当前选区（同类别同文本快照必须一致）。"""
        loc = self._abs_to_location(abs_start, abs_end)
        if loc is None:
            QMessageBox.warning(self, "无法调整", "选区跨越文档块边界或越界，无法调整。")
            return
        block_id, rel_start, rel_end = loc
        blk = self._blocks_by_id[block_id]
        new_text = blk.text[rel_start:rel_end]
        if not new_text.strip():
            QMessageBox.warning(self, "空白选区", "选中的是空白文本，无法调整。")
            return
        location = SourceLocation(
            format=blk.format, block_id=blk.id, path=blk.path,
            start=rel_start, end=rel_end,
        )
        try:
            self.session.adjust_boundary(ent.id, location)
        except ValueError as ex:
            QMessageBox.warning(self, "调整范围失败", str(ex))
            return
        self._sync_entities_from_session()

    def _sync_entities_from_session(self):
        self.entities = [
            item
            for item in self.session.occurrences
            if item.status is not OccurrenceStatus.REJECTED
        ]
        self._rebuild_token_map()
        self._render_highlights()
        self._render_category_filter()
        self._enable_action_buttons()

    def _on_undo(self):
        try:
            self.session.undo()
        except ValueError:
            return
        # 撤销会改 session 真值，本地 _enabled_categories 不能信任，必须反推后再刷新 UI。
        self._recompute_enabled_categories_from_session()
        self._sync_entities_from_session()

    def _on_redo(self):
        try:
            self.session.redo()
        except ValueError:
            return
        self._recompute_enabled_categories_from_session()
        self._sync_entities_from_session()

    def _on_confirm_empty(self):
        try:
            self.session.confirm_no_candidates()
        except ValueError as ex:
            QMessageBox.warning(self, "无法确认", str(ex))
            return
        self._enable_action_buttons()
        QMessageBox.information(
            self,
            "检查已记录",
            "已记录零候选人工检查。当前没有脱敏项，因此不会生成脱敏文件；"
            "仍可通过全文搜索和原文框选补录。",
        )

    def _enable_action_buttons(self):
        can_export = bool(self.entities) and self.session.is_review_complete
        self.btn_desensitize.setEnabled(can_export)
        self.btn_alias_settings.setEnabled(bool(self.entities))
        self.btn_export.setEnabled(False)
        self.btn_undo.setEnabled(self.session.can_undo)
        self.btn_redo.setEnabled(self.session.can_redo)
        is_empty = not self.session.occurrences
        self.btn_confirm_empty.setVisible(is_empty)
        self.btn_confirm_empty.setEnabled(is_empty and not self.session.is_review_complete)

    # ============================================================
    # 类别级开关：折叠/重建/双向绑定
    # ============================================================

    def _toggle_filter_collapse(self):
        """切换类别筛选区折叠/展开状态（会话内，不持久化）。"""
        self._filter_collapsed = not self._filter_collapsed
        self.filter_content.setVisible(not self._filter_collapsed)
        self.filter_toggle_btn.setText("▶" if self._filter_collapsed else "▼")

    def _render_category_filter(self):
        """根据 self._all_entities 重建类别筛选区的勾选框。

        只渲染本次实际出现的类别（避免显示一堆 0 数量类别）。重建期间用
        blockSignals 包裹，避免 setChecked 触发 _on_category_toggle 形成递归。
        """
        # 清空旧控件
        for cb in self._category_checkboxes.values():
            cb.deleteLater()
        self._category_checkboxes = {}
        # 清空 grid 旧内容（逐个 widget 移除）
        while self._filter_grid.count():
            item = self._filter_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if not self._all_entities:
            return

        # 按 CATEGORY_META 顺序统计本次出现的类别数量
        counts = {}
        for ent in self._all_entities:
            counts[ent.category] = counts.get(ent.category, 0) + 1
        ordered = [cat for cat in CATEGORY_META if cat in counts]

        for row, cat in enumerate(ordered):
            n = counts[cat]
            cnt_str = f"  ({n})" if n > 1 else ""
            cb = QCheckBox(f"{label_of(cat)}{cnt_str}")
            cb.setChecked(cat in self._enabled_categories)
            # 色块：用只读 QFrame 染色，便于快速定位类别
            swatch = QFrame()
            swatch.setFixedSize(12, 12)
            swatch.setStyleSheet(
                f"background-color: {color_of(cat)}; border: 1px solid #ccc;"
            )
            # stateChanged 传 int（0=unchecked, 2=checked）；用 bool(state) 稳健转换为勾选状态。
            # lambda 用默认参数捕获 cat，避免闭包晚绑定问题。
            cb.stateChanged.connect(
                lambda state, c=cat: self._on_category_toggle(c, bool(state))
            )
            self._category_checkboxes[cat] = cb
            self._filter_grid.addWidget(cb, row, 0)
            self._filter_grid.addWidget(swatch, row, 1)
            self._filter_grid.setColumnStretch(0, 1)

    def _on_category_toggle(self, category, checked):
        """类别勾选框状态变化：与 session 批量 REJECT/CONFIRM 双向绑定。

        - 取消勾选 → 该类别全部非 REJECTED occurrence 批量 REJECT（一次撤销可还原）。
        - 勾选 → 该类别被批量驳回过的 occurrence 批量 CONFIRM，但排除用户显式单条取消的。
        """
        if self.session is None:
            return
        all_ids = [e.id for e in self._all_entities if e.category == category]
        try:
            if checked:
                reactivable = [
                    eid for eid in all_ids
                    if self.session.get(eid).status is OccurrenceStatus.REJECTED
                    and eid not in self._singly_rejected_ids
                ]
                if reactivable:
                    self.session.decide(ReviewAction.CONFIRM, reactivable)
                self._enabled_categories.add(category)
            else:
                to_reject = [
                    eid for eid in all_ids
                    if self.session.get(eid).status is not OccurrenceStatus.REJECTED
                ]
                if to_reject:
                    self.session.decide(ReviewAction.REJECT, to_reject)
                self._enabled_categories.discard(category)
        except ValueError as ex:
            QMessageBox.warning(self, "类别切换失败", str(ex))
            # 出错时把勾选框状态回滚到 session 真值，避免 UI 与数据不一致
            self._recompute_enabled_categories_from_session()
            self._refresh_checkbox_states()
            return
        self._sync_entities_from_session()

    def _recompute_enabled_categories_from_session(self):
        """从 session 真值反推启用类别集合。

        用于撤销/重做后：本地 self._enabled_categories 不能信任，必须以 session
        实际状态为准重算。启用类别 = 至少有一个非 REJECTED occurrence 的类别。
        """
        if not self._all_entities or self.session is None:
            self._enabled_categories = set()
            return
        self._enabled_categories = {
            e.category for e in self._all_entities
            if self.session.get(e.id).status is not OccurrenceStatus.REJECTED
        }

    def _refresh_checkbox_states(self):
        """仅刷新勾选框的 checked 状态（不重建控件），用于避免重入的同步场景。"""
        for cat, cb in self._category_checkboxes.items():
            cb.blockSignals(True)
            cb.setChecked(cat in self._enabled_categories)
            cb.blockSignals(False)

    # ============================================================
    # 自定义类别（人工标注用，不持久化）
    # ============================================================

    def _on_new_category(self):
        """操作栏"➕ 新建类别"按钮：弹对话框创建自定义类别（不立即标记）。"""
        self._create_custom_category()

    def _on_new_category_and_mark(self, sel_start, sel_end):
        """右键"标记为…"菜单底部入口：新建类别后立即用该类别标记当前选区。"""
        key = self._create_custom_category()
        if key is not None:
            self._add_entity(key, sel_start, sel_end)

    def _on_new_category_and_change(self, ent):
        """右键"改为…"菜单底部入口：新建类别后立即把当前标记改为该类别。"""
        key = self._create_custom_category()
        if key is not None:
            self._change_category(ent, key)

    def _create_custom_category(self):
        """弹出输入对话框创建自定义类别，返回新 key 或 None（取消/重名/空）。

        设计要点：
          - 不持久化：每次启动 GUI 只有内置类别，用户会话内新建的类别关程序即消失。
          - 英文 key + 中文 label：绕过 review.generate_internal_token 对纯中文
            类别名的 ValueError（中文会被正则替换为空）。GUI 显示用 label_of，
            内部存储与 Token 生成用英文 key。
          - 颜色从 _CUSTOM_PALETTE 循环分配，避免全部退化成灰色。
        """
        label, ok = QInputDialog.getText(
            self, "新建敏感类别",
            "请输入类别名（仅作人工标注用，机器不会自动识别此类内容）：\n"
            "（不持久化：关程序即消失，主要服务于本次会话的标注和导出）",
        )
        if not ok:
            return None
        label = label.strip()
        if not label:
            return None
        # 防重名（按 label 比较，避免律师建两个同名类别）
        existing_labels = {meta["label"] for meta in CATEGORY_META.values()}
        if label in existing_labels:
            QMessageBox.warning(self, "类别已存在", f"类别「{label}」已存在，请换个名字。")
            return None
        # 英文 key：CUSTOM_<时间戳>，保证唯一且能通过 generate_internal_token
        key = f"CUSTOM_{int(time.time() * 1000)}"
        register_category(key, label)
        self._refresh_category_controls()
        QMessageBox.information(
            self, "类别已创建",
            f"已创建自定义类别「{label}」。\n现在可以在原文框选文字后用它标记。",
        )
        return key

    def _refresh_category_controls(self):
        """新建类别后刷新所有依赖 CATEGORY_META 的控件。

        重填类别下拉框（保留当前选择）；筛选区在下次 _render_category_filter
        时自动跟随（它是数据驱动的，遍历 CATEGORY_META）。
        必须用 blockSignals 包裹重填，否则触发 currentIndexChanged 重入。
        """
        current = self.review_category_combo.currentData()
        self.review_category_combo.blockSignals(True)
        self.review_category_combo.clear()
        for cat in CATEGORY_META:
            self.review_category_combo.addItem(label_of(cat), cat)
            idx = self.review_category_combo.count() - 1
            self.review_category_combo.setItemData(
                idx, QColor(color_of(cat)), Qt.ForegroundRole
            )
        if current:
            i = self.review_category_combo.findData(current)
            if i >= 0:
                self.review_category_combo.setCurrentIndex(i)
        self.review_category_combo.blockSignals(False)

    # ============================================================
    # 渲染：高亮原文 + 同步右侧只读概览列表
    # ============================================================

    def _render_highlights(self):
        """每次 entities 变化后重新渲染高亮 + 概览列表。

        保持原文文本不变（不加字），用背景色标注，类别通过 tooltip 显示。
        """
        # 保存滚动位置与光标位置，渲染后恢复
        scrollbar = self.text_view.verticalScrollBar()
        scroll_pos = scrollbar.value()
        cursor_pos = self.text_view.textCursor().position()

        # 重设原文并清空旧格式。先把全文显式恢复为默认字符格式，避免
        # QTextEdit 在当前选区带有背景色时把该格式继承到整篇新文本。
        self.text_view.setPlainText(self._full_text)
        reset_cursor = QTextCursor(self.text_view.document())
        reset_cursor.select(QTextCursor.Document)
        reset_cursor.setCharFormat(QTextCharFormat())

        # 按绝对起始位置逆序设置高亮（从后往前，避免位置扰动）
        ents_with_abs = []
        for ent in self.entities:
            rng = self._entity_abs_range(ent)
            if rng is None:
                continue
            ents_with_abs.append((rng[0], rng[1], ent))
        ents_with_abs.sort(key=lambda t: t[0], reverse=True)

        for abs_start, abs_end, ent in ents_with_abs:
            if abs_end > len(self._full_text):
                continue
            cur = self.text_view.textCursor()
            cur.setPosition(abs_start)
            cur.setPosition(abs_end, cur.MoveMode.KeepAnchor)
            fmt = QTextCharFormat()
            fmt.setBackground(QColor(color_of(ent.category)))
            fmt.setForeground(QColor("white"))
            fmt.setFontWeight(QFont.Bold)
            cur.setCharFormat(fmt)

        # 灰显被排除的实体（被整类取消勾选、或单条取消的 occ）：浅灰底 + 灰字 + 删除线，
        # 保留可见性，让用户清楚"这些被排除了"而非"从未识别"。
        # _all_entities 是全量快照（含 REJECTED）；self.entities 只含非 REJECTED 项。
        if self._all_entities:
            enabled_ids = {e.id for e in self.entities}
            disabled_with_abs = []
            for ent in self._all_entities:
                if ent.id in enabled_ids:
                    continue
                rng = self._entity_abs_range(ent)
                if rng is None or rng[1] > len(self._full_text):
                    continue
                disabled_with_abs.append((rng[0], rng[1], ent))
            # 同样从后往前上色，避免位置扰动
            disabled_with_abs.sort(key=lambda t: t[0], reverse=True)
            for abs_start, abs_end, ent in disabled_with_abs:
                cur = self.text_view.textCursor()
                cur.setPosition(abs_start)
                cur.setPosition(abs_end, cur.MoveMode.KeepAnchor)
                fmt = QTextCharFormat()
                fmt.setBackground(QColor("#E0E0E0"))
                fmt.setForeground(QColor("#9E9E9E"))
                fmt.setFontStrikeOut(True)
                cur.setCharFormat(fmt)

        # 为每个高亮区间设置 tooltip：QTextEdit 的 tooltip 是全局的，
        # 这里通过 viewport 的 eventFilter（在 _build_ui 里已安装）动态计算悬停位置对应的类别。
        # 恢复滚动与光标
        scrollbar.setValue(scroll_pos)
        cur = self.text_view.textCursor()
        cur.setPosition(min(cursor_pos, len(self._full_text)))
        self.text_view.setTextCursor(cur)

        # 同步右侧概览列表
        self._refresh_overview()

    def _refresh_overview(self):
        """主页面仅显示摘要；完整模式与假名表在二级页面中维护。"""
        keys = {(entity.category, entity.text) for entity in self.entities}
        mode_name = (
            "自然假名模式（尽力还原）"
            if self._current_replacement_mode() is ReplacementMode.NATURAL_ALIAS
            else "标识假名模式（严格还原）"
        )
        self.alias_settings_summary.setText(
            f"当前：{mode_name}\n"
            f"待检查主体：{len(keys)} 个；点击下方按钮进入大窗口编辑。"
        )
        self.btn_alias_settings.setText(
            f"设置脱敏方式与替换假名（{len(keys)} 个主体）…"
        )

    def _current_replacement_mode(self):
        return ReplacementMode(self._replacement_mode)

    def _actual_replacement(self, info):
        return _actual_alias_output(self._current_replacement_mode(), info)

    def _open_alias_settings(self):
        if not self.entities:
            QMessageBox.information(self, "暂无主体", "请先识别或人工标记需要脱敏的内容。")
            return
        dialog = AliasSettingsDialog(
            entities=self.entities,
            session=self.session,
            token_map=self._token_map,
            replacement_mode=self._current_replacement_mode(),
            blocks=self.blocks,
            parent=self,
        )
        if dialog.exec() != QDialog.Accepted:
            return
        self._replacement_mode = dialog.replacement_mode
        self._token_map = dialog.token_map
        self._refresh_overview()

    # ============================================================
    # 悬停 tooltip：鼠标在色块上显示类别名（满足"带文字标签"需求）
    # ============================================================

    def eventFilter(self, obj, event):
        """拦截 text_view.viewport 事件：右键按下时保存选区 + 悬停 tooltip。"""
        from PySide6.QtCore import QEvent
        # 关键修复：右键按下时，选区还没被清除，立即保存
        # 这样 _on_context_menu 能拿到正确的选区
        if obj is self.text_view.viewport() and event.type() == QEvent.MouseButtonPress:
            if event.button() == Qt.RightButton:
                cursor = self.text_view.textCursor()
                if cursor.hasSelection():
                    self._saved_selection = (cursor.selectionStart(), cursor.selectionEnd())
                else:
                    self._saved_selection = None
        if obj is self.text_view.viewport() and event.type() == QEvent.ToolTip:
            pos = event.pos()
            cursor = self.text_view.cursorForPosition(pos)
            pos_abs = cursor.position()
            ent = self._find_entity_at(pos_abs)
            if ent is not None:
                rng = self._entity_abs_range(ent)
                tip = f"[{label_of(ent.category)}] {ent.text}"
                if rng:
                    tip += f"\n位置：{rng[0]}-{rng[1]}"
                self.text_view.setToolTip(tip)
            else:
                self.text_view.setToolTip("")
        return super().eventFilter(obj, event)

    # ============================================================
    # 导出识别结果表格（从 self.entities 读取）
    # ============================================================

    def _on_export_table(self):
        """导出识别结果表格为 CSV 或 Excel。"""
        if not self.entities:
            QMessageBox.information(self, "无数据", "暂无标记项可导出。")
            return

        # 聚合 (category, text) -> count + token + alias
        groups = {}
        order = []
        for ent in self.entities:
            key = (ent.category, ent.text)
            if key not in groups:
                groups[key] = {"count": 0, "occ_ids": []}
                order.append(key)
            groups[key]["count"] += 1
            groups[key]["occ_ids"].append(ent.id)

        rows_data = []
        for category, text in order:
            info = groups[(category, text)]
            token_info = self._token_map.get((category, text), {"token": "", "alias": ""})
            source_tag = self._source_tag_for(info["occ_ids"])
            rows_data.append([
                "是",  # 原文驱动模式下所有 entity 默认都要脱敏
                label_of(category), text,
                token_info["token"], token_info["alias"],
                source_tag, str(info["count"]),
            ])

        headers = ["脱敏？", "类别", "原文内容", "替换Token", "展示别名", "来源", "出现次数"]

        path, _ = QFileDialog.getSaveFileName(
            self, "导出识别结果表格",
            "识别结果表格.xlsx",
            "Excel 文件 (*.xlsx);;CSV 文件 (*.csv)"
        )
        if not path:
            return

        try:
            if path.lower().endswith(".csv"):
                import csv
                with open(path, "w", newline="", encoding="utf-8-sig") as f:
                    writer = csv.writer(f)
                    writer.writerow(headers)
                    writer.writerows(rows_data)
            else:
                from openpyxl import Workbook
                wb = Workbook()
                ws = wb.active
                ws.title = "识别结果"
                ws.append(headers)
                for row in rows_data:
                    ws.append(row)
                for col in range(1, len(headers) + 1):
                    ws.column_dimensions[chr(64 + col)].width = 20
                wb.save(path)

            QMessageBox.information(self, "导出成功",
                                    f"已导出到：\n{path}")
        except Exception as ex:
            QMessageBox.critical(self, "导出失败", f"导出失败：\n{ex}")

    def _source_tag_for(self, occ_ids):
        """根据该组 occurrence 的 sources 标注来源（rule / ner / manual / 混合）。"""
        has_rule = False
        has_ner = False
        has_manual = False
        for occ_id in occ_ids:
            try:
                occ = self.session.get(occ_id)
            except ValueError:
                continue
            if occ.origin == "manual" or any(s == "manual" for s in occ.sources):
                has_manual = True
            if occ.origin == "ner" or any(s.startswith("ner:") for s in occ.sources):
                has_ner = True
            if any(s == "rule" or s.startswith("rule") for s in occ.sources):
                has_rule = True
        tags = []
        if has_rule:
            tags.append("rule")
        if has_ner:
            tags.append("ner")
        if has_manual:
            tags.append("manual")
        return "+".join(tags) if tags else "rule"

    # ============================================================
    # 第③→④步：确认后脱敏（从 self.entities 读取）
    # ============================================================

    def _on_desensitize(self):
        """收集 self.entities 的复核决策，构建 EntityGroup，调用严格导出。"""
        if self.session is None:
            QMessageBox.warning(self, "未识别", "请先选择文件并完成识别。")
            return
        if not self.entities:
            QMessageBox.warning(
                self, "未选择",
                "当前没有可脱敏的内容。\n"
                "若你已取消勾选全部类别，请至少勾选一个类别；"
                "或在原文上手动选中文字 → 右键 → 选类别 来补标。"
            )
            return

        if not self.session.is_review_complete:
            QMessageBox.warning(self, "复核尚未完成", "请先确认或驳回全部待处理候选。")
            return

        alias_error = self._validate_alias_configuration()
        if alias_error:
            QMessageBox.warning(self, "替换假名无效", alias_error)
            return

        # 1. 构建 EntityGroup（按 (category, text) 分组，每组 = 全部同值 occurrence）
        groups = []
        seen_keys = []
        grouped = {}
        for ent in self.entities:
            key = (ent.category, ent.text)
            if key not in grouped:
                grouped[key] = []
                seen_keys.append(key)
            grouped[key].append(ent.id)

        for idx, key in enumerate(seen_keys):
            category, text = key
            occ_ids = grouped[key]
            token_info = self._token_map.get(
                key, {"token": "", "alias": "", "marker": ""}
            )
            alias = token_info["alias"] or token_info["token"]
            replacement_mode = self._current_replacement_mode()
            groups.append(EntityGroup(
                id=f"group-{idx:04d}",
                category=category,
                display_alias=alias,
                internal_token=token_info["token"],
                occurrence_ids=tuple(occ_ids),
                replacement_mode=replacement_mode,
                marker=(
                    token_info.get("marker", "")
                    if replacement_mode is ReplacementMode.MARKED_ALIAS
                    else ""
                ),
            ))

        # 3. 设置本地映射表密码（仅要求非空）
        dlg = PasswordDialog("设置映射表密码", self)
        if dlg.exec() != QDialog.Accepted:
            return
        password = dlg.password()
        if not password:
            return

        # 4. 选保存位置（DOC/PDF已准备为DOCX，XLSX保持XLSX）
        input_path = self.input_file_path or self.file_path
        base_name = os.path.splitext(os.path.basename(input_path))[0]
        default_name = base_name + "_脱敏版" + self.output_extension
        default_path = os.path.join(os.path.dirname(input_path) or ".", default_name)
        output_filters = {
            ".txt": "文本文件 (*.txt)",
            ".docx": "Word文档 (*.docx)",
            ".xlsx": "Excel工作簿 (*.xlsx)",
        }
        output_label = {
            ".txt": "TXT",
            ".docx": "DOCX",
            ".xlsx": "XLSX",
        }.get(self.output_extension, self.output_extension.upper())
        out_path, _ = QFileDialog.getSaveFileName(
            self, f"保存{output_label}脱敏版（拒绝覆盖已存在文件）",
            default_path, output_filters.get(self.output_extension, "所有文件 (*)")
        )
        if not out_path:
            return

        # 映射表路径：与脱敏件同目录同名，扩展名 .映射表.enc
        map_path = os.path.splitext(out_path)[0] + ".映射表.enc"

        # 5. 严格工作流要求目标文件不存在 —— 若存在，提示并征得同意后删除
        if not self._ensure_target_absent(out_path, map_path):
            return

        # 6. 调用严格导出
        try:
            result = export_reviewed(
                source_path=self.file_path,
                output_path=out_path,
                mapping_path=map_path,
                session=self.session,
                groups=groups,
                password=password,
                residual_scanner=self._make_residual_scanner(),
            )
        except ResidualRiskError as ex:
            added = self.session.merge_residual_matches(ex.residuals)
            if added:
                # 复扫并入的新 occurrence 可能是新类别，必须重建全量快照；
                # 新类别默认启用（保持"识别后默认全选"的直觉）。
                self._all_entities = list(self.session.occurrences)
                for e in self.session.occurrences:
                    self._enabled_categories.add(e.category)
                self._sync_entities_from_session()
            message_box = QMessageBox(self)
            message_box.setIcon(QMessageBox.Critical)
            message_box.setWindowTitle("导出被阻断")
            if added:
                summary = (
                    f"复扫发现 {len(ex.residuals)} 个输出命中，并新增 "
                    f"{len(added)} 个可定位源位置到复核列表，请处理后重试。"
                )
            else:
                summary = (
                    f"复扫发现 {len(ex.residuals)} 个输出命中，但无法可靠映射回"
                    "原文复核列表；为避免漏脱敏，导出仍被阻断。"
                )
            message_box.setText(
                "导出被阻断：复扫发现未复核的敏感信息残留。\n\n"
                + summary
            )
            message_box.setInformativeText(
                "点击“显示详细信息”可查看具体命中；明细仅在本机显示，不写入日志。"
            )
            message_box.setDetailedText(_format_residual_details(ex.residuals))
            message_box.exec()
            return
        except RecognitionBlockedError as ex:
            QMessageBox.critical(
                self, "识别引擎不可用",
                f"识别引擎不可用，已阻断处理。\n\n{ex}"
            )
            return
        except ValueError as ex:
            QMessageBox.critical(self, "脱敏失败", str(ex))
            return
        except FileExistsError as ex:
            QMessageBox.critical(
                self, "文件已存在",
                f"目标文件已存在，已拒绝覆盖：\n{ex}\n\n请更换文件名后重试。"
            )
            return
        except Exception as ex:
            QMessageBox.critical(self, "脱敏失败", f"脱敏过程发生错误：\n{ex}")
            return

        token_count = getattr(result, "token_count", len(groups))
        status_value = getattr(result.status, "value", str(result.status))
        if status_value not in {"safe_to_upload", "docx_verified"}:
            QMessageBox.critical(self, "安全门禁未通过", "输出未达到可上传状态。")
            return
        mode = self._current_replacement_mode()
        mode_summary = (
            "自然假名脱敏件和加密映射表已生成。后续可尽力还原，但不保证完全准确，必须人工复核。"
            if mode is ReplacementMode.NATURAL_ALIAS
            else "标识假名脱敏件和加密映射表已生成。请确保大模型原样保留完整的“假名〔编号〕”。"
        )
        QMessageBox.information(
            self, f"{output_label}格式门禁通过",
            f"✅ {mode_summary}\n\n"
            f"① 脱敏版：{os.path.basename(out_path)}\n"
            f"   → 状态：{status_value.upper()}（仍须律师作最终上传判断）\n\n"
            f"② 加密映射表：{os.path.basename(map_path)}\n"
            f"   → 这就是你的「密钥」，请妥善保管！\n"
            f"   → AI 处理完后，切到「还原」标签页，\n"
            f"     选映射表 + 输入密码，即可还原真名\n\n"
            f"⚠ 密码无法找回，务必牢记！\n\n"
            f"共写入 {token_count} 处替换内容。"
        )

    def _make_residual_scanner(self):
        """冻结首次识别语言，禁止导出时因下拉框变化而改用另一语言。"""
        if self._effective_language not in {"zh", "en", "ja", "ko"}:
            raise RecognitionBlockedError("识别语言尚未冻结，请重新识别文件。")
        effective_language = self._effective_language
        return lambda text: recognize_effective_text_strict(
            text, effective_language, ner_languages=(effective_language,)
        )

    def _validate_alias_configuration(self):
        active_keys = {(item.category, item.text) for item in self.entities}
        active_map = {
            key: value for key, value in self._token_map.items() if key in active_keys
        }
        return _validate_alias_settings(
            active_map, self.blocks, self._current_replacement_mode()
        )

    def _ensure_target_absent(self, out_path, map_path) -> bool:
        """严格工作流拒绝覆盖既有文件，避免失败时造成用户数据损失。"""
        existing = [p for p in (out_path, map_path) if os.path.exists(p)]
        if not existing:
            return True
        names = "\n".join(os.path.basename(p) for p in existing)
        QMessageBox.warning(
            self,
            "文件已存在",
            f"以下文件已存在，已拒绝覆盖：\n\n{names}\n\n请更换文件名后重试。",
        )
        return False


# ============================================================
# 还原面板
# ============================================================

class RestoreWindow(QWidget):
    """还原面板：根据加密映射自动选择严格或尽力还原。"""

    def __init__(self):
        super().__init__()
        self.src_path = ""
        self.map_path = ""
        self._last_output_path = ""
        self._original_ext = ".txt"
        self._build_ui()
        self.setAcceptDrops(True)

    def _build_ui(self):
        layout = QVBoxLayout(self)

        title = QLabel("还原脱敏文本")
        title.setStyleSheet("font-size: 16px; font-weight: bold; color: #1565C0;")
        layout.addWidget(title)

        self.restore_hint = QLabel(
            "选择（或拖拽）脱敏件 + 加密映射表 + 密码；系统会根据映射表自动采用“尽力还原”或“严格还原”。\n"
            "自然假名只能尽力匹配，结果必须人工复核；标识假名会校验完整标识，缺失、修改或复制将阻断。\n"
            "本期支持 TXT / DOCX / XLSX。"
        )
        self.restore_hint.setStyleSheet("color: #555; font-size: 12px;")
        self.restore_hint.setWordWrap(True)
        layout.addWidget(self.restore_hint)

        # 选择待还原文件
        src_box = QHBoxLayout()
        src_box.addWidget(QLabel("脱敏件："))
        self.src_label = QLabel("未选择")
        self.src_label.setStyleSheet("color: #888;")
        btn_src = QPushButton("浏览…")
        btn_src.clicked.connect(self._on_browse_src)
        src_box.addWidget(self.src_label, 1)
        src_box.addWidget(btn_src)
        layout.addLayout(src_box)

        # 选择映射表
        map_box = QHBoxLayout()
        map_box.addWidget(QLabel("映射表文件："))
        self.map_label = QLabel("未选择")
        self.map_label.setStyleSheet("color: #888;")
        btn_map = QPushButton("浏览…")
        btn_map.clicked.connect(self._on_browse_map)
        map_box.addWidget(self.map_label, 1)
        map_box.addWidget(btn_map)
        layout.addLayout(map_box)

        # 密码
        pwd_box = QHBoxLayout()
        pwd_box.addWidget(QLabel("密码："))
        self.pwd_input = QLineEdit()
        self.pwd_input.setEchoMode(QLineEdit.Password)
        pwd_box.addWidget(self.pwd_input)
        layout.addLayout(pwd_box)

        # 脱敏文本输入
        layout.addWidget(QLabel("脱敏文本预览（选文件后自动填入，仅供参考）："))
        self.input_text = QPlainTextEdit()
        self.input_text.setFont(QFont("Microsoft YaHei", 10))
        self.input_text.setReadOnly(True)
        layout.addWidget(self.input_text, 1)

        # 按钮
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        btn_restore = QPushButton("🔓 还原并保存")
        btn_restore.setStyleSheet(
            "QPushButton { background-color: #2E7D32; color: white; "
            "font-size: 14px; padding: 8px 24px; font-weight: bold; }"
        )
        btn_restore.clicked.connect(self._on_restore)
        btn_layout.addWidget(btn_restore)
        layout.addLayout(btn_layout)

        # 结果
        result_header = QHBoxLayout()
        result_header.addWidget(QLabel("还原结果："))
        result_header.addStretch()
        self.btn_save = QPushButton("💾 另存为…")
        self.btn_save.setStyleSheet("font-size: 12px; padding: 4px 12px;")
        self.btn_save.setEnabled(False)
        self.btn_save.clicked.connect(self._on_save_result)
        result_header.addWidget(self.btn_save)
        layout.addLayout(result_header)

        self.output_text = QPlainTextEdit()
        self.output_text.setFont(QFont("Microsoft YaHei", 10))
        self.output_text.setReadOnly(True)
        layout.addWidget(self.output_text, 1)

    def _on_browse_src(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "选择脱敏件",
            "",
            "严格还原文件 (*.txt *.docx *.xlsx);;文本 (*.txt);;Word (*.docx);;Excel (*.xlsx)",
        )
        if path:
            self.load_masked_file(path)

    def load_masked_file(self, path: str):
        """加载脱敏件内容到预览框。"""
        ext = os.path.splitext(path)[1].lower()
        if ext not in (".txt", ".docx", ".xlsx"):
            QMessageBox.critical(
                self,
                "无法严格还原",
                f"{ext.lstrip('.').upper() or '无扩展名'} 不属于本期严格还原格式；仅支持 TXT、DOCX、XLSX。",
            )
            return
        self.src_path = path
        self.src_label.setText(os.path.basename(path))
        self.src_label.setStyleSheet("color: #1565C0;")
        self._original_ext = ext
        try:
            self.input_text.setPlainText(read_any(path))
        except ValueError as ex:
            QMessageBox.critical(self, "不支持的格式", str(ex))
        except Exception as ex:
            QMessageBox.critical(self, "读取失败", f"无法读取文件：\n{ex}")

    def _on_browse_map(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择映射表", "", "映射表 (*.enc);;所有文件 (*)"
        )
        if path:
            self.map_path = path
            self.map_label.setText(os.path.basename(path))
            self.map_label.setStyleSheet("color: #1565C0;")

    def _on_restore(self):
        if not self.src_path:
            QMessageBox.warning(self, "未选择", "请先选择脱敏件文件。")
            return
        if not self.map_path:
            QMessageBox.warning(self, "未选择", "请先选择映射表文件。")
            return
        password = self.pwd_input.text()
        if not password:
            QMessageBox.warning(self, "无密码", "请输入映射表密码。")
            return

        # 选保存位置
        base_name = os.path.splitext(os.path.basename(self.src_path))[0]
        default_name = base_name + "_还原版" + self._original_ext
        default_path = os.path.join(
            os.path.dirname(self.src_path) or ".", default_name
        )
        out_path, _ = QFileDialog.getSaveFileName(
            self, "保存还原结果（拒绝覆盖已存在文件，将先确认）",
            default_path, supported_write_exts()
        )
        if not out_path:
            return

        # 严格还原要求输出文件不存在
        if not self._ensure_target_absent(out_path):
            return

        try:
            result = restore_reviewed(
                masked_path=self.src_path,
                mapping_path=self.map_path,
                output_path=out_path,
                password=password,
            )
        except ValueError as ex:
            QMessageBox.critical(self, "还原失败", str(ex))
            return
        except FileExistsError as ex:
            QMessageBox.critical(
                self, "文件已存在",
                f"目标文件已存在，已拒绝覆盖：\n{ex}\n\n请更换文件名后重试。"
            )
            return
        except Exception as ex:
            QMessageBox.critical(self, "还原失败", f"还原过程发生错误：\n{ex}")
            return

        # 还原后读取输出文件展示
        self._last_output_path = getattr(result, "output_path", out_path)
        try:
            restored_text = read_any(str(self._last_output_path))
            self.output_text.setPlainText(restored_text)
        except Exception as ex:
            self.output_text.setPlainText(
                f"（还原成功，但读取展示失败：{ex}）\n输出文件：{self._last_output_path}"
            )

        self.btn_save.setEnabled(True)
        status_value = getattr(result.status, "value", str(result.status))
        if status_value == "restored_with_risk":
            diagnostics = getattr(result, "diagnostics", ())
            differences = sum(
                1
                for item in diagnostics
                if getattr(item, "expected_count", 0) != getattr(item, "actual_count", 0)
            )
            QMessageBox.warning(
                self,
                "尽力还原完成（必须人工复核）",
                f"已生成尽力还原结果：{os.path.basename(str(self._last_output_path))}\n\n"
                "纯假名不携带唯一身份标识，可能存在误还原或漏还原，请逐项人工复核。\n"
                f"发现 {differences} 个主体的假名数量与导出时不一致。",
            )
        else:
            QMessageBox.information(
                self,
                "严格还原成功",
                f"✅ 严格还原校验通过。\n\n输出文件：{os.path.basename(str(self._last_output_path))}\n\n"
                "完整标识的数量和位置归属均通过校验。",
            )

    def _ensure_target_absent(self, out_path) -> bool:
        if not os.path.exists(out_path):
            return True
        reply = QMessageBox.question(
            self, "覆盖确认",
            f"文件已存在，还原流程不允许追加写入，需要先删除：\n\n"
            f"{os.path.basename(out_path)}\n\n是否删除并继续？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return False
        try:
            os.remove(out_path)
        except OSError as ex:
            QMessageBox.critical(self, "删除失败", f"无法删除：\n{ex}")
            return False
        return True

    def _on_save_result(self):
        """把还原结果另存为其他格式（二次保存）。"""
        text = self.output_text.toPlainText()
        if not text.strip():
            return
        default_name = "还原结果" + self._original_ext
        path, _ = QFileDialog.getSaveFileName(
            self, "另存还原结果（可选择格式）", default_name,
            supported_write_exts()
        )
        if not path:
            return
        try:
            write_any(text, path)
            QMessageBox.information(self, "保存成功", f"已保存到：\n{path}")
        except Exception as ex:
            QMessageBox.critical(self, "保存失败", f"保存失败：\n{ex}")

    # --- 拖拽支持（待还原文件 / 映射表）---
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if not urls:
            return
        path = urls[0].toLocalFile()
        if not path:
            return
        if path.lower().endswith(".enc"):
            self.map_path = path
            self.map_label.setText(os.path.basename(path))
            self.map_label.setStyleSheet("color: #1565C0;")
        elif path.lower().endswith((".docx", ".xlsx", ".txt")):
            self.load_masked_file(path)
        else:
            QMessageBox.warning(
                self, "不支持的文件",
                "支持拖入：脱敏件（.txt/.docx/.xlsx）或映射表（.enc）"
            )


# ============================================================
# 主窗口
# ============================================================

class MainWindow(QMainWindow):
    """主入口：标签页切换"脱敏"和"还原"。"""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("法律文书脱敏工具")
        self.resize(1200, 800)

        tabs = QTabWidget()
        tabs.addTab(DesensitizeWindow(), "脱敏")
        tabs.addTab(RestoreWindow(), "还原")
        self.setCentralWidget(tabs)


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    font = QFont("Microsoft YaHei", 10)
    app.setFont(font)

    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
