# -*- coding: utf-8 -*-
"""DOC与数字PDF进入结构化脱敏前的本地DOCX准备。"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Protocol

from .format_preflight import preflight_document


class DocumentPreparationBlockedError(ValueError):
    """输入格式预检不允许进入转换。"""


class DocxConverter(Protocol):
    """Microsoft Word等外部转换系统的边界。"""

    def convert_to_docx(self, source: Path, destination: Path) -> None: ...


class WordComDocxConverter:
    """在独立Python动态COM子进程中使用本机Word转换DOC。"""

    _SCRIPT = r'''
import gc
import os
import threading
import time

import psutil
import pythoncom
import win32com.client.dynamic


def word_pids():
    result = set()
    for process in psutil.process_iter(("pid", "name")):
        try:
            if (process.info["name"] or "").lower() == "winword.exe":
                result.add(process.info["pid"])
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            continue
    return result


def terminate_word(pid):
    try:
        process = psutil.Process(pid)
        process.kill()
        process.wait(timeout=5)
    except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.TimeoutExpired):
        pass


def wait_for_word_exit(pid):
    try:
        process = psutil.Process(pid)
        process.wait(timeout=5)
    except psutil.TimeoutExpired:
        terminate_word(pid)
    except (psutil.AccessDenied, psutil.NoSuchProcess):
        pass


source = os.environ["LDMP_WORD_SOURCE"]
destination = os.environ["LDMP_WORD_DESTINATION"]
before = word_pids()
word_pid = None
word = document = documents = None
watchdog_stop = threading.Event()
pythoncom.CoInitialize()
try:
    raw = pythoncom.CoCreateInstance(
        "Word.Application",
        None,
        pythoncom.CLSCTX_LOCAL_SERVER,
        pythoncom.IID_IDispatch,
    )
    for _ in range(20):
        created = word_pids() - before
        if created:
            break
        time.sleep(0.1)
    if len(created) != 1:
        raise RuntimeError("无法唯一定位本次启动的WINWORD进程，已阻断转换。")
    word_pid = created.pop()

    def watchdog():
        if not watchdog_stop.wait(35) and word_pid:
            terminate_word(word_pid)

    threading.Thread(target=watchdog, daemon=True).start()
    word = win32com.client.dynamic.Dispatch(raw)
    documents = word.Documents
    document = documents.Open(source, False, True, False)
    document.SaveAs2(destination, 16)
finally:
    if document is not None:
        try:
            document.Close(False)
        except Exception:
            pass
    if word is not None:
        try:
            word.Quit()
        except Exception:
            pass
    document = documents = word = None
    gc.collect()
    pythoncom.CoUninitialize()
    watchdog_stop.set()
    if word_pid:
        wait_for_word_exit(word_pid)
'''

    def convert_to_docx(self, source: Path, destination: Path) -> None:
        environment = os.environ.copy()
        environment["LDMP_WORD_SOURCE"] = str(source.resolve())
        environment["LDMP_WORD_DESTINATION"] = str(destination.resolve())
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        command = [sys.executable, "-X", "utf8", "-c", self._SCRIPT]
        transient_markers = (
            "远程过程调用失败",
            "RPC server",
            "-2147023170",
            "0x800706BE",
        )
        last_detail = "未知错误"
        for attempt in range(2):
            try:
                completed = subprocess.run(
                    command,
                    env=environment,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=45,
                    creationflags=creation_flags,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                last_detail = "Word转换DOC超时"
                if attempt == 0:
                    continue
                raise ValueError(f"{last_detail}，已阻断处理。")
            if completed.returncode == 0:
                return
            last_detail = (completed.stderr or completed.stdout or "未知错误").strip()
            if attempt == 0 and any(marker in last_detail for marker in transient_markers):
                time.sleep(1)
                continue
            break
        raise ValueError(f"Word转换DOC失败：{last_detail}")


class LibreOfficeDocxConverter:
    """Linux/macOS 上用本机 LibreOffice 把 DOC 转为 DOCX。"""

    def convert_to_docx(self, source: Path, destination: Path) -> None:
        import shutil
        import subprocess
        import tempfile

        binary = shutil.which("soffice") or shutil.which("libreoffice")
        if not binary:
            raise DocumentPreparationBlockedError("本机未检测到 LibreOffice，无法转换 DOC。")
        with tempfile.TemporaryDirectory(prefix="ldmp-lo-") as tmp:
            completed = subprocess.run(
                [
                    binary,
                    "--headless",
                    "--norestore",
                    "--convert-to",
                    "docx",
                    "--outdir",
                    tmp,
                    str(source),
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=60,
            )
            produced = Path(tmp) / f"{source.stem}.docx"
            if completed.returncode != 0 or not produced.is_file():
                detail = (completed.stderr or completed.stdout or "未知错误").strip()
                raise ValueError(f"LibreOffice转换DOC失败：{detail}")
            destination.write_bytes(produced.read_bytes())


class PdfTextDocxConverter:
    """把数字PDF的可提取文本按页生成DOCX；不执行OCR。"""

    def convert_to_docx(self, source: Path, destination: Path) -> None:
        import pdfplumber
        from docx import Document

        document = Document()
        extracted_any = False
        with pdfplumber.open(source) as pdf:
            for page_index, page in enumerate(pdf.pages):
                text = page.extract_text(layout=True) or ""
                if text.strip():
                    extracted_any = True
                    for line in text.splitlines():
                        document.add_paragraph(line.rstrip())
                if page_index < len(pdf.pages) - 1:
                    document.add_page_break()
        if not extracted_any:
            raise DocumentPreparationBlockedError(
                "检测到扫描PDF或无可用文本层；请改用原生PDF/OCR工作流，不要转换为DOCX。"
            )
        document.save(destination)


@dataclass(frozen=True)
class PreparedDocument:
    source_path: Path
    prepared_path: Path
    source_format: str
    prepared_format: str
    notices: tuple[str, ...]


def prepare_document(
    path: str | Path,
    output_dir: str | Path,
    *,
    converter: DocxConverter | None = None,
) -> PreparedDocument:
    """把需要转换的输入准备成后续工作流可加载的DOCX。"""
    source = Path(path)
    if not source.is_file():
        raise ValueError("待准备文件不存在或不是普通文件。")
    suffix = source.suffix.lower()
    if suffix not in {".doc", ".pdf"}:
        raise ValueError(f"{suffix or '未知格式'}尚未实现文档准备。")
    if suffix == ".pdf":
        preflight = preflight_document(source)
        if not preflight.can_continue:
            raise DocumentPreparationBlockedError("；".join(preflight.blocked_items))
        from .handlers.pdf_handler import is_scanned

        if is_scanned(str(source)):
            raise DocumentPreparationBlockedError(
                "检测到扫描PDF或无可用文本层；请改用原生PDF/OCR工作流，不要转换为DOCX。"
            )

    target_dir = Path(output_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    destination = target_dir / f"{source.stem}.prepared.docx"
    if destination.exists():
        raise ValueError("准备后的DOCX已存在，拒绝覆盖。")

    selected_converter = converter
    if selected_converter is None:
        if suffix == ".doc":
            selected_converter = (
                WordComDocxConverter()
                if sys.platform == "win32"
                else LibreOfficeDocxConverter()
            )
        else:
            selected_converter = PdfTextDocxConverter()
    selected_converter.convert_to_docx(source, destination)
    if not destination.is_file() or destination.suffix.lower() != ".docx":
        raise ValueError("DOC转换失败，未生成有效DOCX输出。")

    notice = (
        "DOC旧格式已在本地转换为DOCX；脱敏结果和还原结果均输出为DOCX。"
        if suffix == ".doc"
        else "数字PDF已在本地转换为DOCX；版式可能重排，脱敏结果和还原结果均输出为DOCX。"
    )
    return PreparedDocument(
        source_path=source,
        prepared_path=destination,
        source_format=suffix,
        prepared_format=".docx",
        notices=(notice,),
    )


__all__ = [
    "DocxConverter",
    "DocumentPreparationBlockedError",
    "LibreOfficeDocxConverter",
    "PdfTextDocxConverter",
    "PreparedDocument",
    "WordComDocxConverter",
    "prepare_document",
]
