"""In-memory, irreversible export for reviewed text DOCX and digital PDF.

Offsets are Unicode code points in one returned block. Never search the whole
file for a reviewed string: another occurrence may have been explicitly kept.
"""
from __future__ import annotations

from collections import defaultdict
from io import BytesIO
import re
from threading import Lock
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile
import zlib

from lxml import etree as xml

from ..handlers.docx_blocks import apply_run_level_replacements

_MAX_BYTES = 12 * 1024 * 1024
_PDF_LOCK = Lock()  # MuPDF must not be called concurrently in this service.


class DocumentError(ValueError):
    """Safe for the caller to classify. Never include parser text or document values."""


def _require(ok, code="unsupported_document"):
    if not ok:
        raise DocumentError(code)


class _Blocks:
    def __init__(self):
        self.items = []
        self.length = 0

    def add(self, key, label, text):
        self.length += len(text)
        _require(len(text) <= 32_000 and self.length <= 120_000 and len(self.items) < 2_000,
                 "document_limit")
        self.items.append({"id": key, "label": label, "text": text})

    def selections(self, masks):
        _require(self.items, "no_reviewable_text")
        texts = {item["id"]: item["text"] for item in self.items}
        edits = defaultdict(list)
        for mask in masks:
            _require(type(mask) is dict and mask.keys() == {"block_id", "start", "end"}, "invalid_mask")
            key, start, end = mask["block_id"], mask["start"], mask["end"]
            _require(type(key) is str and key in texts and type(start) is type(end) is int
                     and 0 <= start < end <= len(texts[key]), "invalid_mask")
            edits[key].append((start, end))
        for key, spans in edits.items():
            spans.sort()
            previous = 0
            for start, end in spans:
                _require(previous <= start and texts[key][start:end].strip(), "invalid_mask")
                previous = end
        return edits


def read_document(data: bytes, format: str) -> list[dict]:
    """Return reviewable paragraphs (DOCX) or pages (PDF), in document order."""
    return _process(data, format, None)


def export_document(data: bytes, format: str, masks: list[dict]) -> bytes:
    """Apply only validated block_id/start/end masks and discard non-content data."""
    _require(type(masks) is list and len(masks) <= 2_000, "invalid_mask")
    result = _process(data, format, masks)
    _require(0 < len(result) <= _MAX_BYTES, "document_limit")
    return result


def _process(data, format, masks):
    _require(type(data) is bytes and 0 < len(data) <= _MAX_BYTES, "document_limit")
    try:
        if format == "docx" and data.startswith(b"PK\x03\x04"):
            return _docx(data, masks)
        if format == "pdf" and data.startswith(b"%PDF-"):
            with _PDF_LOCK:
                return _pdf(data, masks)
        raise DocumentError("unsupported_document")
    except DocumentError:
        raise
    except Exception:
        raise DocumentError("invalid_document") from None


# Rebuild a small OPC package. Never copy the input ZIP, relationship graph,
# comment parts, thumbnails, metadata, custom XML or external link targets.
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
_WORD = "application/vnd.openxmlformats-officedocument.wordprocessingml."
_DROP = {
    "commentRangeStart", "commentRangeEnd", "commentReference", "annotationRef",
    "bookmarkStart", "bookmarkEnd", "proofErr", "tblCaption", "tblDescription", "rsid",
}
_DENY = {
    "ins", "del", "delText", "moveFrom", "moveTo", "moveFromRangeStart", "moveToRangeStart",
    "vanish", "webHidden", "specVanish", "txbxContent", "sdt", "altChunk", "object",
    "pict", "drawing", "dataBinding", "customXml", "fldData", "delInstrText", "sym",
}
_PAGE = re.compile(r"\s*(PAGE|NUMPAGES|SECTIONPAGES)\s*(?:\\\*\s*(?:MERGEFORMAT|Arabic|Roman)\s*)*", re.I)


def _xml(archive, name):
    parser = xml.XMLParser(no_network=True, load_dtd=False, resolve_entities=False,
                           remove_comments=True, remove_pis=True)
    node = xml.fromstring(archive.read(name), parser=parser)
    _require(not node.getroottree().docinfo.doctype)
    return node


def _page_fields(root):
    # Replace both encodings of page counters by a fresh computed field. Drop
    # the cached result and any stale field properties, keeping the counter even
    # when the adjacent text in the same run is selected for masking.
    for field in root.iter(_W + "fldSimple"):
        instruction = field.get(_W + "instr", "")
        _require(_PAGE.fullmatch(instruction))
        field.clear()
        field.set(_W + "instr", instruction)
    for paragraph in root.iter(_W + "p"):
        if paragraph.find(".//" + _W + "fldChar") is None:
            continue
        field = None
        for run in list(paragraph):
            if run.tag != _W + "r":
                _require(field is None)
                continue
            for node in list(run):
                if node.tag == _W + "fldChar":
                    code = node.get(_W + "fldCharType")
                    if code == "begin":
                        _require(field is None)
                        field = xml.Element(_W + "fldSimple")
                        run.addnext(field)
                        instruction = ""
                    elif code == "end":
                        _require(field is not None and _PAGE.fullmatch(instruction))
                        field.set(_W + "instr", instruction)
                        field = None
                    else:
                        _require(code == "separate" and field is not None)
                elif node.tag == _W + "instrText":
                    _require(field is not None)
                    instruction += node.text or ""
                elif field is None or node.tag == _W + "rPr":
                    continue
                run.remove(node)
        _require(field is None)
    _require(root.find(".//" + _W + "instrText") is None and root.find(".//" + _W + "fldChar") is None)


def _sanitize_word(root):
    """Keep ordinary formatting and page counters, refuse ambiguous hidden stories."""
    # Drop destinations but keep link text as normal, editable runs.
    xml.strip_tags(root, _W + "hyperlink")
    xml.strip_elements(root, *(_W + name for name in _DROP))
    _page_fields(root)
    for node in root.iter():
        _require(node.tag.startswith(_W))
        tag = node.tag[len(_W):]
        _require(tag not in _DENY and not tag.endswith("Change"))
        _require(not (node.tail or "").strip())
        if tag == "t":
            _require(node.getparent().tag == _W + "r" and node.getparent().getparent().tag == _W + "p")
        else:
            _require(not (node.text or "").strip())
        for attr in list(node.attrib):
            if attr.startswith(_W):
                if attr[len(_W):].startswith(("rsid", "author", "date")):
                    del node.attrib[attr]
            elif attr not in ("{" + _R + "}id", "{http://www.w3.org/XML/1998/namespace}space"):
                del node.attrib[attr]
    xml.cleanup_namespaces(root)


def _word_package(data):
    from docx.oxml import parse_xml

    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        names = {item.filename for item in entries}
        _require(len(names) == len(entries) <= 256 and sum(i.file_size for i in entries) <= (32 << 20),
                 "document_limit")
        for entry in entries:
            _require(not entry.flag_bits & 1 and entry.compress_type in (ZIP_STORED, ZIP_DEFLATED))
            _require(entry.file_size <= min(8 << 20, 250 * max(1, entry.compress_size)), "document_limit")
            _require(not entry.filename.startswith(("word/media/", "word/embeddings/", "word/vbaProject")))
        types = _xml(archive, "[Content_Types].xml")
        _require(any(t.get("PartName") == "/word/document.xml" and
                     t.get("ContentType") == _WORD + "document.main+xml" for t in types))
        main = _xml(archive, "word/document.xml")
        _require(main.tag == _W + "document" and main.find(_W + "body") is not None)
        ids = {ref.get("{" + _R + "}id") for tag in ("headerReference", "footerReference")
               for ref in main.iter(_W + tag)}
        parts = {"document.xml": ("document.main", main)}
        rels = xml.Element("Relationships", nsmap={None: _REL})
        for rel in _xml(archive, "word/_rels/document.xml.rels"):
            rid, kind = rel.get("Id"), rel.get("Type", "").removeprefix(_R + "/")
            if kind in ("header", "footer"):
                if rid not in ids:
                    continue
                ids.remove(rid)
            elif kind not in ("styles", "numbering", "footnotes", "endnotes", "settings"):
                continue
            name = rel.get("Target", "").removeprefix("/word/")
            _require(re.fullmatch(kind + r"\d*\.xml", name) and re.fullmatch(r"rId\d+", rid)
                     and name not in parts and rel.get("TargetMode", "Internal") == "Internal")
            root = _xml(archive, "word/" + name)
            _require(root.tag == _W + {"header": "hdr", "footer": "ftr"}.get(kind, kind))
            if kind == "settings":
                even = root.find(_W + "evenAndOddHeaders")
                root = xml.Element(_W + "settings")
                if even is not None:
                    xml.SubElement(root, _W + "evenAndOddHeaders")
            parts[name] = (kind, root)
            xml.SubElement(rels, "Relationship", Id=rid, Type=_R + "/" + kind, Target=name)
        _require(not ids)
        for name, (kind, root) in parts.items():
            _sanitize_word(root)
            if kind in ("settings", "styles", "numbering"):
                _require(root.find(".//" + _W + "t") is None)
            else:
                parts[name] = (kind, parse_xml(xml.tostring(root)))
        return parts, rels


def _save_word(parts, rels):
    package = xml.Element("Relationships", nsmap={None: _REL})
    xml.SubElement(package, "Relationship", Id="rId1", Type=_R + "/officeDocument", Target="word/document.xml")
    types = xml.Element("Types", nsmap={None: _CT})
    xml.SubElement(types, "Default", Extension="rels", ContentType="application/vnd.openxmlformats-package.relationships+xml")
    files = {"_rels/.rels": package, "word/_rels/document.xml.rels": rels, "[Content_Types].xml": types}
    for name, (kind, root) in parts.items():
        xml.SubElement(types, "Override", PartName="/word/" + name, ContentType=_WORD + kind + "+xml")
        files["word/" + name] = root
    target = BytesIO()
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for name, root in files.items():
            archive.writestr(name, xml.tostring(root, encoding="UTF-8", xml_declaration=True))
    return target.getvalue()


def _word_blocks(data):
    from docx.text.paragraph import Paragraph

    parts, rels = _word_package(data)
    blocks, paragraphs = _Blocks(), {}
    labels = {"document.main": "正文", "header": "页眉", "footer": "页脚", "footnotes": "脚注", "endnotes": "尾注"}
    for name, (kind, root) in parts.items():
        if kind not in labels:
            continue
        for index, element in enumerate(root.iter(_W + "p")):
            paragraph = Paragraph(element, None)
            text = paragraph.text
            _require(len(text) <= 32_000, "document_limit")
            if not text.strip():
                continue
            key = f"docx-{name[:-4]}-p{index}"
            title = labels[kind] + ("表格" if element.getparent().tag == _W + "tc" else "")
            blocks.add(key, f"{title} · 第 {index + 1} 段", text)
            paragraphs[key] = paragraph
    return parts, rels, blocks, paragraphs


def _docx(data, masks):
    parts, rels, blocks, paragraphs = _word_blocks(data)
    edits = blocks.selections(masks or [])
    if masks is None:
        return blocks.items
    for key, spans in edits.items():
        paragraph = paragraphs[key]
        expected = list(paragraph.text)
        replacements = []
        for start, end in spans:
            mask = "█" * (end - start)
            expected[start:end] = mask
            replacements.append((start, end, mask))
        apply_run_level_replacements(paragraph, replacements)
        _require(paragraph.text == "".join(expected), "redaction_verification_failed")
    return _save_word(parts, rels)


def _check_pdf(document):
    _require(document.is_pdf and not document.needs_pass and document.xref_get_key(-1, "Encrypt")[0] == "null")
    _require(0 < len(document) <= 300 and document.xref_length() <= 20_000, "document_limit")
    _require(not document.get_ocgs())
    # Bound decompression before asking MuPDF to interpret page streams and fonts.
    budget = 48 << 20
    for ref in range(1, document.xref_length()):
        if not document.xref_is_stream(ref):
            continue
        raw = document.xref_stream_raw(ref)
        _, codec = document.xref_get_key(ref, "Filter")
        if codec in ("/FlateDecode", "[/FlateDecode]"):
            decoder = zlib.decompressobj()
            budget -= len(decoder.decompress(raw, min(12 << 20, budget) + 1))
            _require(decoder.eof, "document_limit")
        else:
            _require(codec == "null")
            budget -= len(raw)
        _require(budget >= 0, "document_limit")


def _page_text(page, fitz):
    # No page.search_for, Unicode folding or whitespace normalization: every
    # visible code point retains its original unrotated glyph bounding box.
    flags = fitz.TEXTFLAGS_RAWDICT & ~(fitz.TEXT_PRESERVE_IMAGES | fitz.TEXT_CID_FOR_UNKNOWN_UNICODE)
    chars, boxes = [], []
    bounds = page.rect * page.derotation_matrix
    text_page = page.get_textpage(flags=flags, clip=fitz.INFINITE_RECT())
    # Check the cheaper plain text first, before materializing per-glyph dicts.
    _require(len(text_page.extractText()) <= 32_001, "document_limit")
    for block in text_page.extractRAWDICT()["blocks"]:
        for line in block.get("lines", ()):
            _require(line["dir"] == (1, 0) and line["wmode"] == 0)
            if chars:
                chars.append("\n")
                boxes.append(None)
            for span in line["spans"]:
                _require(span.get("alpha", 255) > 0 and span.get("char_flags", 16) & 24)
                for glyph in span["chars"]:
                    char = glyph["c"]
                    rect = fitz.Rect(glyph["bbox"])
                    _require(len(char) == 1 and char != "\ufffd" and (char.isspace() or rect.intersects(bounds)))
                    chars.append(char)
                    boxes.append(rect)
                    _require(len(chars) <= 32_000, "document_limit")
    return "".join(chars), boxes


def _erase(page, boxes, spans, fitz):
    # Redact one line segment at a time. Inset the removal rectangle to avoid
    # touching adjacent glyphs or rows in tightly set tables.
    for start, end in spans:
        rect = fitz.Rect()
        for box in [*boxes[start:end], None]:
            if box is not None:
                rect |= box
            elif not rect.is_empty:
                x, y = min(.25, rect.width / 4), rect.height / 6
                page.add_redact_annot(rect + (x, y, -x, -y), fill=(0, 0, 0), cross_out=False)
                rect = fitz.Rect()
    _require(page.apply_redactions(images=0, graphics=0), "redaction_verification_failed")


def _visible(text, boxes, spans=()):
    skipped = {i for start, end in spans for i in range(start, end)}
    return [(char, box.x0, box.y0) for i, (char, box) in enumerate(zip(text, boxes))
            if not char.isspace() and i not in skipped]


def _digital_pdf(data, masks, fitz):
    blocks, geometry = _Blocks(), []
    with fitz.open(stream=data, filetype="pdf") as source:
        _check_pdf(source)
        for page in source:
            # A scan with a text overlay, reusable form or hidden alternate text
            # cannot safely be handled by a text-only position mask.
            _require(not page.get_images() and not page.get_xobjects() and not page.get_image_info())
            _require(not re.search(rb"/(?:ActualText|Alt|OC)\b", page.read_contents()))
            text, boxes = _page_text(page, fitz)
            _require(text.strip(), "no_reviewable_text")
            blocks.add(f"pdf-page-{page.number}", f"PDF · 第 {page.number + 1} 页", text)
            geometry.append(boxes)
        edits = blocks.selections(masks or [])
        if masks is None:
            return blocks.items
        with fitz.open() as clean:
            # Rebuild from pages only, never preserve attachments, signatures,
            # interactive objects, page annotations, outlines or incremental history.
            clean.insert_pdf(source, links=False, annots=False, widgets=False)
            for page, block, boxes in zip(clean, blocks.items, geometry):
                if spans := edits.get(block["id"]):
                    _erase(page, boxes, spans, fitz)
            clean.scrub(redactions=False)
            output = clean.tobytes(garbage=4, deflate=True, clean=True)
        # Verify the entire remaining text layer and positions after a full
        # rewrite. Check repeated occurrences independently, including kept ones.
        with fitz.open(stream=output, filetype="pdf") as verified:
            _require(len(verified) == len(source), "redaction_verification_failed")
            for page, block, boxes in zip(verified, blocks.items, geometry):
                expected = _visible(block["text"], boxes, edits.get(block["id"], ()))
                actual = _visible(*_page_text(page, fitz))
                _require(page.rect == source[page.number].rect and len(expected) == len(actual)
                         and all(a == b and abs(x - u) < .5 and abs(y - v) < .5
                                 for (a, x, y), (b, u, v) in zip(expected, actual)),
                         "redaction_verification_failed")
        return output


def _pdf(data, masks):
    import pymupdf as fitz

    # Native diagnostics can contain file fragments. Keep them out of gateway logs.
    errors = fitz.TOOLS.mupdf_display_errors()
    warnings = fitz.TOOLS.mupdf_display_warnings()
    try:
        fitz.TOOLS.mupdf_display_errors(False)
        fitz.TOOLS.mupdf_display_warnings(False)
        return _digital_pdf(data, masks, fitz)
    finally:
        fitz.TOOLS.reset_mupdf_warnings()
        fitz.TOOLS.mupdf_display_errors(errors)
        fitz.TOOLS.mupdf_display_warnings(warnings)
