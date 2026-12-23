# -*- coding: utf-8 -*-
"""DOCX comments, hyperlinks, and metadata helpers for Track B."""

from __future__ import annotations

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import xml.etree.ElementTree as ET

from .review import DocumentBlock

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
_DC_NS = "http://purl.org/dc/elements/1.1/"


def load_comment_blocks(path: str | Path) -> tuple[DocumentBlock, ...]:
    blocks = []
    with ZipFile(path) as package:
        if "word/comments.xml" not in package.namelist():
            return ()
        root = ET.fromstring(package.read("word/comments.xml"))
        for index, comment in enumerate(root.iter(f"{{{_W_NS}}}comment")):
            text = "".join(node.text or "" for node in comment.iter(f"{{{_W_NS}}}t"))
            if text.strip():
                blocks.append(
                    DocumentBlock(
                        id=f"docx-comment-{index}",
                        format="docx",
                        path="docx/comment",
                        text=text,
                    )
                )
    return tuple(blocks)


def apply_comment_replacements(path: str | Path, replacements: dict[str, list[tuple[int, int, str]]]) -> None:
    comment_edits = {
        block_id: edits
        for block_id, edits in replacements.items()
        if block_id.startswith("docx-comment-")
    }
    if not comment_edits:
        return
    source = Path(path)
    temp = source.with_name(source.name + ".comments.tmp")
    with ZipFile(source, "r") as package, ZipFile(temp, "w", ZIP_DEFLATED) as target:
        for info in package.infolist():
            data = package.read(info.filename)
            if info.filename == "word/comments.xml":
                root = ET.fromstring(data)
                comments = list(root.iter(f"{{{_W_NS}}}comment"))
                for index, comment in enumerate(comments):
                    edits = comment_edits.get(f"docx-comment-{index}", ())
                    if not edits:
                        continue
                    nodes = list(comment.iter(f"{{{_W_NS}}}t"))
                    text = "".join(node.text or "" for node in nodes)
                    for start, end, replacement in sorted(edits, key=lambda item: item[0], reverse=True):
                        text = text[:start] + replacement + text[end:]
                    if nodes:
                        nodes[0].text = text
                        for node in nodes[1:]:
                            node.text = ""
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            target.writestr(info, data)
    temp.replace(source)


def scrub_docx_metadata(path: str | Path) -> None:
    source = Path(path)
    temp = source.with_name(source.name + ".meta.tmp")
    sensitive_core = {
        f"{{{_DC_NS}}}creator",
        f"{{{_CP_NS}}}lastModifiedBy",
        f"{{{_DC_NS}}}title",
        f"{{{_DC_NS}}}subject",
        f"{{{_CP_NS}}}keywords",
    }
    with ZipFile(source, "r") as package, ZipFile(temp, "w", ZIP_DEFLATED) as target:
        for info in package.infolist():
            data = package.read(info.filename)
            if info.filename == "docProps/core.xml":
                root = ET.fromstring(data)
                for child in list(root):
                    if child.tag in sensitive_core and child.text:
                        child.text = ""
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            target.writestr(info, data)
    temp.replace(source)
