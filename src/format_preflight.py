# -*- coding: utf-8 -*-
"""文件进入识别前的格式能力预检。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile


@dataclass(frozen=True)
class PreflightReport:
    source_path: Path
    source_format: str
    prepared_format: str
    automatic_items: tuple[str, ...] = ()
    review_items: tuple[str, ...] = ()
    blocked_items: tuple[str, ...] = ()

    @property
    def can_continue(self) -> bool:
        return not self.blocked_items


def _word_com_available() -> bool:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Word.Application\CLSID"):
            return True
    except (ImportError, OSError):
        return False


def _libreoffice_available() -> bool:
    from shutil import which

    return bool(which("soffice") or which("libreoffice"))


def _doc_converter_available() -> bool:
    return _word_com_available() or _libreoffice_available()


def _running_word_processes() -> tuple[int, ...]:
    """返回当前WINWORD进程；DOC转换不得与现有Word实例并行。"""
    try:
        import psutil
    except ImportError:
        return ()
    process_ids = []
    for process in psutil.process_iter(("pid", "name")):
        try:
            if (process.info["name"] or "").lower() == "winword.exe":
                process_ids.append(process.info["pid"])
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            continue
    return tuple(sorted(process_ids))


def preflight_document(path: str | Path) -> PreflightReport:
    """返回文件中可自动处理、需注意和必须阻断的项目。"""
    source = Path(path)
    if not source.is_file():
        return PreflightReport(
            source_path=source,
            source_format=source.suffix.lower(),
            prepared_format=source.suffix.lower(),
            blocked_items=("文件不存在或不是普通文件。",),
        )

    suffix = source.suffix.lower()
    if suffix == ".txt":
        return PreflightReport(
            source_path=source,
            source_format=suffix,
            prepared_format=suffix,
            automatic_items=("UTF-8或UTF-8 BOM纯文本",),
        )
    if suffix == ".doc":
        if not _doc_converter_available():
            return PreflightReport(
                source_path=source,
                source_format=suffix,
                prepared_format=".docx",
                blocked_items=("本机未检测到Microsoft Word，无法将DOC转换为DOCX。",),
            )
        if _running_word_processes():
            return PreflightReport(
                source_path=source,
                source_format=suffix,
                prepared_format=".docx",
                blocked_items=(
                    "检测到Microsoft Word正在运行或存在残留进程；请先保存并关闭Word，必要时重启电脑后再转换DOC。",
                ),
            )
        return PreflightReport(
            source_path=source,
            source_format=suffix,
            prepared_format=".docx",
            automatic_items=("通过本机Microsoft Word离线转换",),
            review_items=("DOC旧格式将由本地Word转换为DOCX；最终输出为DOCX。",),
        )
    if suffix == ".pdf":
        from .handlers.pdf_handler import is_scanned

        if is_scanned(str(source)):
            from .ocr_engine import ocr_available

            if not ocr_available():
                return PreflightReport(
                    source_path=source,
                    source_format=suffix,
                    prepared_format=".pdf",
                    blocked_items=(
                        "检测到扫描PDF或无可用文本层；本机OCR组件不可用，已阻断处理。",
                    ),
                )
            return PreflightReport(
                source_path=source,
                source_format=suffix,
                prepared_format=".pdf",
                automatic_items=("扫描PDF将通过本地OCR提取文本并按像素框脱敏",),
                review_items=("扫描件OCR可能存在漏字，导出前须人工复核识别框。",),
            )
        return PreflightReport(
            source_path=source,
            source_format=suffix,
            prepared_format=".pdf",
            automatic_items=("可提取的数字PDF文本层",),
            review_items=(
                "数字PDF将直接在文本层执行物理脱敏并保留版式；也可选择转换为DOCX。",
            ),
        )
    if suffix == ".xlsx":
        from openpyxl import load_workbook

        try:
            with ZipFile(source) as package:
                package_names = set(package.namelist())
            workbook = load_workbook(source, data_only=False, read_only=False, keep_links=True)
            formulas = [
                str(cell.value)
                for sheet in workbook.worksheets
                for row in sheet.iter_rows()
                for cell in row
                if cell.data_type == "f"
            ]
            formula_count = len(formulas)
            formula_has_text_literal = any(re.search(r'"[^"\r\n]+"', value) for value in formulas)
            header_footer_has_text = any(
                getattr(part, position).text
                for sheet in workbook.worksheets
                for part in (
                    sheet.oddHeader, sheet.oddFooter,
                    sheet.evenHeader, sheet.evenFooter,
                    sheet.firstHeader, sheet.firstFooter,
                )
                for position in ("left", "center", "right")
            )
            workbook.close()
        except Exception as exc:
            return PreflightReport(
                source_path=source,
                source_format=suffix,
                prepared_format=suffix,
                blocked_items=(f"XLSX无法安全打开：{exc}",),
            )
        review = ()
        if formula_count:
            review = (
                f"检测到{formula_count}个公式；公式保持不变，工具不自动改写公式。",
            )
        blocked = []
        if formula_has_text_literal:
            blocked.append("检测到公式中的文本常量，当前无法在不改变公式语义的前提下自动处理。")
        if header_footer_has_text:
            blocked.append("检测到XLSX页眉或页脚文本，当前无法自动处理。")
        if any(
            name.startswith("xl/drawings/")
            and not Path(name).name.lower().startswith("commentsdrawing")
            for name in package_names
        ):
            blocked.append("检测到XLSX drawing对象，当前无法保证保存后完整保留。")
        if any(name.startswith("xl/externalLinks/") for name in package_names):
            blocked.append("检测到XLSX外部链接，当前无法自动处理。")
        if any(name.startswith("xl/embeddings/") for name in package_names):
            blocked.append("检测到XLSX嵌入对象，当前无法自动处理。")
        return PreflightReport(
            source_path=source,
            source_format=suffix,
            prepared_format=suffix,
            automatic_items=(
                "所有可见、隐藏和veryHidden工作表中的文本单元格与普通批注",
            ),
            review_items=review,
            blocked_items=tuple(blocked),
        )
    if suffix != ".docx":
        return PreflightReport(
            source_path=source,
            source_format=suffix,
            prepared_format=suffix,
            blocked_items=(f"{suffix or '未知格式'}尚未实现格式预检。",),
        )

    try:
        with ZipFile(source) as package:
            names = set(package.namelist())
            word_xml = b"\n".join(
                package.read(name)
                for name in names
                if name.startswith("word/") and name.endswith(".xml")
            )
    except BadZipFile:
        return PreflightReport(
            source_path=source,
            source_format=suffix,
            prepared_format=suffix,
            blocked_items=("DOCX文件损坏或不是有效的Office文档。",),
        )

    blocked = []
    if re.search(br"<w:(?:ins|del|moveFrom|moveTo)(?:\s|>)", word_xml):
        blocked.append("检测到Word修订内容，当前无法自动处理。")
    if re.search(br"<w:txbxContent(?:\s|>)", word_xml):
        blocked.append("检测到Word文本框，当前无法自动处理。")
    if any(name.startswith("word/embeddings/") for name in names):
        blocked.append("检测到Word嵌入对象，当前无法自动处理。")
    image_count = sum(name.startswith("word/media/") for name in names)
    review = ()
    if image_count:
        review = (
            f"检测到{image_count}个图片对象；工具不执行OCR，请人工确认图片不含敏感信息。",
        )

    return PreflightReport(
        source_path=source,
        source_format=suffix,
        prepared_format=suffix,
        automatic_items=("正文、表格、默认页眉页脚、脚注、尾注、批注和外部超链接中的文本",),
        review_items=review,
        blocked_items=tuple(blocked),
    )


__all__ = ["PreflightReport", "preflight_document"]
