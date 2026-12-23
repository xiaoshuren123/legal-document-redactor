# -*- coding: utf-8 -*-
"""
DOCX 位置化读写（保留排版）

让 docx 能像 txt 一样产出 DocumentBlock，并能按 SourceLocation
在 run 级别做替换，保留原始排版（字体、加粗、表格结构等）。

核心思路：
  1. 读取时：遍历所有段落（正文+表格单元格），每段一个 DocumentBlock，
     同时建立 block_id -> paragraph 对象的索引。
  2. 替换时：按 location 的 [start, end) 定位到 run 级别，
     合并跨 run 的目标文本、替换、保留首个 run 的样式。
  3. 写入时：克隆原 docx（保留全部排版）→ 按 location 替换 → 保存。

这个模块不依赖 review.py 的 ReviewSession，只产出 DocumentBlock
和执行 run 级替换。上层 workflow 负责编排。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence
from zipfile import ZIP_DEFLATED, ZipFile
import os
import xml.etree.ElementTree as ET

from docx import Document
from docx.document import Document as DocxDocumentType
from docx.text.paragraph import Paragraph

from ..review import DocumentBlock, SourceLocation


_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_XML_NS = "http://www.w3.org/XML/1998/namespace"
_NOTE_PARTS = (("footnotes", "word/footnotes.xml"), ("endnotes", "word/endnotes.xml"))


def _note_paragraphs(path: str):
    """读取脚注/尾注OOXML段落，返回稳定索引、文本和XML节点。"""
    with ZipFile(path) as package:
        names = set(package.namelist())
        for kind, part_name in _NOTE_PARTS:
            if part_name not in names:
                continue
            root = ET.fromstring(package.read(part_name))
            for index, paragraph in enumerate(root.iter(f"{{{_W_NS}}}p")):
                text = "".join(node.text or "" for node in paragraph.iter(f"{{{_W_NS}}}t"))
                if text.strip():
                    yield kind, part_name, index, text, paragraph, root


@dataclass
class _ParagraphRef:
    """block_id 到 paragraph 对象的引用索引。"""
    block_id: str
    paragraph: Paragraph


def _iter_default_header_footer_paragraphs(doc: DocxDocumentType):
    """遍历各section实际引用的默认页眉页脚，并按OOXML part去重。"""
    seen_parts = set()
    for section in doc.sections:
        for kind, container in (("header", section.header), ("footer", section.footer)):
            part_name = str(container.part.partname).lstrip("/").replace("/", "-")
            if part_name in seen_parts:
                continue
            seen_parts.add(part_name)
            for p_idx, paragraph in enumerate(container.paragraphs):
                if paragraph.text.strip():
                    block_id = f"docx-{part_name}-p{p_idx}"
                    yield block_id, f"docx/{kind}", paragraph


def load_docx_blocks(path: str) -> tuple[DocumentBlock, ...]:
    """读取 docx，返回 DocumentBlock 列表（每个非空段落一个 block）。

    返回的 blocks 顺序：先正文段落，再表格内段落。
    每个 block 的 text = 该段落所有 run.text 的拼接。

    注意：这里不返回 paragraph 对象引用（DocumentBlock 是 frozen dataclass，
    只存 text）。paragraph 对象的索引在 _build_paragraph_index 里单独建立。
    """
    doc = Document(path)
    blocks = []

    # 正文段落
    for i, p in enumerate(doc.paragraphs):
        if not p.text.strip():
            continue
        blocks.append(DocumentBlock(
            id=f"docx-body-{i}",
            format="docx",
            path="docx/body",
            text=p.text,
        ))

    # 表格单元格内段落
    for t_idx, table in enumerate(doc.tables):
        for r_idx, row in enumerate(table.rows):
            for c_idx, cell in enumerate(row.cells):
                for p_idx, p in enumerate(cell.paragraphs):
                    if not p.text.strip():
                        continue
                    blocks.append(DocumentBlock(
                        id=f"docx-tbl-{t_idx}-{r_idx}-{c_idx}-{p_idx}",
                        format="docx",
                        path=f"docx/table-{t_idx}/cell-{c_idx}",
                        text=p.text,
                    ))

    # 默认页眉、页脚（跨section共享part时只读取一次）
    for block_id, block_path, paragraph in _iter_default_header_footer_paragraphs(doc):
        blocks.append(DocumentBlock(
            id=block_id,
            format="docx",
            path=block_path,
            text=paragraph.text,
        ))

    # 脚注、尾注（python-docx未提供公开API，直接读取其OOXML文本段落）
    for kind, _part_name, index, text, _paragraph, _root in _note_paragraphs(path):
        blocks.append(DocumentBlock(
            id=f"docx-{kind}-p{index}",
            format="docx",
            path=f"docx/{kind}",
            text=text,
        ))

    for block_id, text in _comment_paragraphs(path):
        blocks.append(DocumentBlock(
            id=block_id,
            format="docx",
            path="docx/comments",
            text=text,
        ))

    for block_id, text in _hyperlink_targets(path):
        blocks.append(DocumentBlock(
            id=block_id,
            format="docx",
            path="docx/hyperlinks",
            text=text,
        ))

    return tuple(blocks)


def _comment_paragraphs(path: str):
    """读取批注正文；损坏或空批注部件直接跳过，避免阻断整份文档。"""
    try:
        with ZipFile(path) as package:
            if "word/comments.xml" not in package.namelist():
                return
            root = ET.fromstring(package.read("word/comments.xml"))
    except Exception:
        return
    for index, paragraph in enumerate(root.iter(f"{{{_W_NS}}}p")):
        text = "".join(node.text or "" for node in paragraph.iter(f"{{{_W_NS}}}t"))
        if text.strip():
            yield f"docx-comments-p{index}", text


def _hyperlink_targets(path: str):
    """把外部超链接 Target 暴露为可复核文本，避免 URL 漏脱敏。"""
    rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    try:
        with ZipFile(path) as package:
            rels_name = "word/_rels/document.xml.rels"
            if rels_name not in package.namelist():
                return
            root = ET.fromstring(package.read(rels_name))
    except Exception:
        return
    index = 0
    for rel in root:
        target = rel.attrib.get("Target", "")
        mode = rel.attrib.get("TargetMode", "")
        rel_type = rel.attrib.get("Type", "")
        if mode == "External" and target and "hyperlink" in rel_type:
            yield f"docx-hyperlink-{index}", target
            index += 1


def _build_paragraph_index(doc: DocxDocumentType) -> dict[str, _ParagraphRef]:
    """建立 block_id -> paragraph 对象的索引。

    与 load_docx_blocks 使用相同的遍历顺序和命名规则，保证 id 一致。
    """
    index = {}

    for i, p in enumerate(doc.paragraphs):
        if not p.text.strip():
            continue
        index[f"docx-body-{i}"] = _ParagraphRef(f"docx-body-{i}", p)

    for t_idx, table in enumerate(doc.tables):
        for r_idx, row in enumerate(table.rows):
            for c_idx, cell in enumerate(row.cells):
                for p_idx, p in enumerate(cell.paragraphs):
                    if not p.text.strip():
                        continue
                    index[f"docx-tbl-{t_idx}-{r_idx}-{c_idx}-{p_idx}"] = _ParagraphRef(
                        f"docx-tbl-{t_idx}-{r_idx}-{c_idx}-{p_idx}", p
                    )

    for block_id, _path, paragraph in _iter_default_header_footer_paragraphs(doc):
        index[block_id] = _ParagraphRef(block_id, paragraph)

    return index


def apply_run_level_replacements(
    paragraph: Paragraph,
    edits: Sequence[tuple[int, int, str]],
) -> None:
    """在同一段落的 run 级别执行替换，保留样式。

    参数：
        paragraph  目标段落
        edits      [(start, end, replacement), ...] 按 start 排序、不重叠

    核心算法：
      1. 遍历 runs，建立 (run_index, local_start, local_end) 的字符映射
      2. 对每个 edit，找到涉及的 run 序列
      3. 从后往前替换（避免位置偏移）
      4. 跨 run 的目标：合并到首个 run，清空后续 run 的文本

    样式保留原理：python-docx 的 run 样式附着在 run 对象上，
    修改 run.text 不会改变其 rPr（run properties）。所以：
      - 目标在单个 run 内：直接改 text，样式自动保留
      - 目标跨多个 run：把替换词写入首个 run（保留其样式），
        清空后续被覆盖的 run 文本（它们的样式随 run 消失，
        但视觉上这些文本本来就要被替换掉，所以可接受）
    """
    if not edits:
        return

    runs = paragraph.runs
    if not runs:
        return

    # 建立 run 边界索引：run_index -> (global_start, global_end)
    run_bounds = []
    offset = 0
    for r in runs:
        rlen = len(r.text)
        run_bounds.append((offset, offset + rlen))
        offset += rlen

    # 从后往前处理（避免位置偏移）
    for start, end, replacement in reversed(edits):
        # 找到涉及的 run 范围
        first_run_idx = None
        last_run_idx = None
        for ri, (rs, re_) in enumerate(run_bounds):
            if rs <= start < re_:
                first_run_idx = ri
            if rs < end <= re_:
                last_run_idx = ri
                break

        if first_run_idx is None or last_run_idx is None:
            continue  # 边界异常，跳过（不崩溃）

        if first_run_idx == last_run_idx:
            # 目标在单个 run 内：直接替换
            rs, re_ = run_bounds[first_run_idx]
            local_start = start - rs
            local_end = end - rs
            r = runs[first_run_idx]
            r.text = r.text[:local_start] + replacement + r.text[local_end:]
        else:
            # 目标跨多个 run
            # 首 run：保留 [0, local_start) + replacement
            rs, _ = run_bounds[first_run_idx]
            local_start = start - rs
            first_run = runs[first_run_idx]
            first_run.text = first_run.text[:local_start] + replacement

            # 中间和末尾 run：清空被覆盖的文本
            for ri in range(first_run_idx + 1, last_run_idx + 1):
                _, re_ = run_bounds[ri]
                local_end = end - run_bounds[ri][0]
                if local_end < 0:
                    local_end = 0
                r = runs[ri]
                if ri == last_run_idx:
                    # 末尾 run：保留 [local_end, ...)
                    r.text = r.text[local_end:]
                else:
                    # 中间 run：全清空
                    r.text = ""

            # 更新 run_bounds（后续 edit 从后往前，通常不影响前面的）
            # 重新计算被修改 run 的边界
            new_offset = run_bounds[first_run_idx][0]
            for ri in range(first_run_idx, len(runs)):
                rlen = len(runs[ri].text)
                run_bounds[ri] = (new_offset, new_offset + rlen)
                new_offset += rlen


def write_docx_with_replacements(
    source_path: str,
    output_path: str,
    replacements: dict[str, list[tuple[int, int, str]]],
) -> None:
    """克隆原 docx 并按 location 执行保留排版的替换。

    参数：
        source_path    原始 docx 路径
        output_path    输出 docx 路径
        replacements   {block_id: [(start, end, replacement), ...]}

    流程：
      1. 打开原 docx（克隆全部排版）
      2. 建立 block_id -> paragraph 索引
      3. 对每个 block_id，取出对应的 edits，按 start 排序
      4. 调 apply_run_level_replacements 做 run 级替换
      5. 保存到 output_path
    """
    doc = Document(source_path)
    index = _build_paragraph_index(doc)

    for block_id, edits in replacements.items():
        ref = index.get(block_id)
        if ref is None:
            continue
        # 按 start 排序，确保 apply_run_level_replacements 的前置条件
        sorted_edits = sorted(edits, key=lambda e: e[0])
        apply_run_level_replacements(ref.paragraph, sorted_edits)

    doc.save(output_path)
    _write_note_replacements(output_path, replacements)
    _write_comment_replacements(output_path, replacements)
    _write_hyperlink_replacements(output_path, replacements)
    scrub_docx_metadata(output_path)


def _apply_xml_text_replacements(paragraph, edits):
    """在脚注/尾注段落的w:t节点上执行位置化替换。"""
    text_nodes = list(paragraph.iter(f"{{{_W_NS}}}t"))
    bounds = []
    offset = 0
    for node in text_nodes:
        value = node.text or ""
        bounds.append((offset, offset + len(value)))
        offset += len(value)

    for start, end, replacement in reversed(sorted(edits, key=lambda item: item[0])):
        first = last = None
        for index, (node_start, node_end) in enumerate(bounds):
            if node_start <= start < node_end:
                first = index
            if node_start < end <= node_end:
                last = index
                break
        if first is None or last is None:
            raise ValueError("DOCX脚注或尾注替换边界无效。")
        first_text = text_nodes[first].text or ""
        prefix = first_text[:start - bounds[first][0]]
        last_text = text_nodes[last].text or ""
        suffix = last_text[end - bounds[last][0]:]
        text_nodes[first].text = prefix + replacement + suffix
        if text_nodes[first].text[:1].isspace() or text_nodes[first].text[-1:].isspace():
            text_nodes[first].set(f"{{{_XML_NS}}}space", "preserve")
        for index in range(first + 1, last + 1):
            text_nodes[index].text = ""


def _write_note_replacements(output_path: str, replacements):
    """重写输出DOCX中的脚注/尾注XML，保留包内其他部件。"""
    note_edits = {
        block_id: edits
        for block_id, edits in replacements.items()
        if block_id.startswith("docx-footnotes-") or block_id.startswith("docx-endnotes-")
    }
    if not note_edits:
        return

    output = Path(output_path)
    temp = output.with_name(output.name + ".notes.tmp")
    with ZipFile(output, "r") as source, ZipFile(temp, "w", ZIP_DEFLATED) as target:
        for info in source.infolist():
            data = source.read(info.filename)
            matching_kind = next((kind for kind, part in _NOTE_PARTS if part == info.filename), None)
            if matching_kind:
                root = ET.fromstring(data)
                paragraphs = list(root.iter(f"{{{_W_NS}}}p"))
                for index, paragraph in enumerate(paragraphs):
                    edits = note_edits.get(f"docx-{matching_kind}-p{index}", ())
                    if edits:
                        _apply_xml_text_replacements(paragraph, edits)
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            target.writestr(info, data)
    os.replace(temp, output)


def _write_comment_replacements(output_path: str, replacements):
    comment_edits = {
        block_id: edits
        for block_id, edits in replacements.items()
        if block_id.startswith("docx-comments-")
    }
    if not comment_edits:
        return
    output = Path(output_path)
    temp = output.with_name(output.name + ".comments.tmp")
    with ZipFile(output, "r") as source, ZipFile(temp, "w", ZIP_DEFLATED) as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename == "word/comments.xml":
                root = ET.fromstring(data)
                paragraphs = list(root.iter(f"{{{_W_NS}}}p"))
                for index, paragraph in enumerate(paragraphs):
                    edits = comment_edits.get(f"docx-comments-p{index}", ())
                    if edits:
                        _apply_xml_text_replacements(paragraph, edits)
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            target.writestr(info, data)
    os.replace(temp, output)


def _write_hyperlink_replacements(output_path: str, replacements):
    link_edits = {
        block_id: edits
        for block_id, edits in replacements.items()
        if block_id.startswith("docx-hyperlink-")
    }
    if not link_edits:
        return
    rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    output = Path(output_path)
    temp = output.with_name(output.name + ".links.tmp")
    with ZipFile(output, "r") as source, ZipFile(temp, "w", ZIP_DEFLATED) as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename == "word/_rels/document.xml.rels":
                root = ET.fromstring(data)
                index = 0
                for rel in root:
                    rel_type = rel.attrib.get("Type", "")
                    mode = rel.attrib.get("TargetMode", "")
                    if mode == "External" and "hyperlink" in rel_type:
                        edits = link_edits.get(f"docx-hyperlink-{index}", ())
                        target_value = rel.attrib.get("Target", "")
                        for start, end, replacement in sorted(edits, key=lambda item: item[0], reverse=True):
                            target_value = target_value[:start] + replacement + target_value[end:]
                        rel.set("Target", target_value)
                        index += 1
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            target.writestr(info, data)
    os.replace(temp, output)


def scrub_docx_metadata(path: str) -> None:
    """清除作者、公司、最后修改者等文档属性，避免元数据泄漏。"""
    core_name = "docProps/core.xml"
    app_name = "docProps/app.xml"
    output = Path(path)
    if not output.is_file():
        return
    temp = output.with_name(output.name + ".meta.tmp")
    ns_core = {
        "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
        "dc": "http://purl.org/dc/elements/1.1/",
        "dcterms": "http://purl.org/dc/terms/",
    }
    with ZipFile(output, "r") as source, ZipFile(temp, "w", ZIP_DEFLATED) as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename == core_name:
                root = ET.fromstring(data)
                for tag in (
                    f"{{{ns_core['dc']}}}creator",
                    f"{{{ns_core['cp']}}}lastModifiedBy",
                    f"{{{ns_core['dc']}}}title",
                    f"{{{ns_core['dc']}}}subject",
                    f"{{{ns_core['cp']}}}keywords",
                ):
                    node = root.find(tag)
                    if node is not None:
                        node.text = ""
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            elif info.filename == app_name:
                root = ET.fromstring(data)
                for child in list(root):
                    if child.tag.endswith("Company") or child.tag.endswith("Manager"):
                        child.text = ""
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            target.writestr(info, data)
    os.replace(temp, output)
