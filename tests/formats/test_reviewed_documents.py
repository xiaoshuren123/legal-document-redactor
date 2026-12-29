"""Synthetic round trips, reviewed occurrences and rejection boundaries."""
from io import BytesIO
import json
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.shared import Pt
import pymupdf as fitz
import pytest

from src.engines import reviewed_documents as documents
from src.engines.reviewed_documents import DocumentError, export_document, read_document
from src.engines.reversible_documents import export_reversible, restore_document


def _word(doc):
    stream = BytesIO()
    doc.save(stream)
    return stream.getvalue()


def _paragraphs(*texts):
    doc = Document()
    for text in texts:
        doc.add_paragraph(text)
    return _word(doc)


def _mask(block, needle, last=False):
    index = block["text"].rindex if last else block["text"].index
    start = index(needle)
    return {"block_id": block["id"], "start": start, "end": start + len(needle)}


def test_docx_runs_table_header_footer_and_manual_repeated_selection():
    doc = Document()
    p = doc.add_paragraph(style="Heading 2")
    p.add_run("张三保留，遮盖")
    first = p.add_run("张")
    first.bold = True
    first.font.size = Pt(16)
    p.add_run("三，其他").italic = True
    table = doc.add_table(1, 2, style="Table Grid")
    table.cell(0, 0).text = "合同编号"
    table.cell(0, 1).text = "A-113"
    table.cell(0, 1).add_table(1, 1).cell(0, 0).text = "nested"
    section = doc.sections[0]
    section.header.paragraphs[0].text = "Header phone"
    section.footer.paragraphs[0].text = "Footer secret"
    counter = OxmlElement("w:fldSimple")
    counter.set(qn("w:instr"), " PAGE ")
    counter.append(parse_xml(b'<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                             b'<w:t>1</w:t></w:r>'))
    section.footer.paragraphs[0]._p.append(counter)
    source = _word(doc)
    blocks = read_document(source, "docx")
    assert len(blocks) == len({b["id"] for b in blocks}) == 6
    assert all(set(b) == {"id", "label", "text"} for b in blocks)
    assert blocks[0]["text"] == "张三保留，遮盖张三，其他"
    masks = [_mask(blocks[0], "张三", last=True)]
    for needle in ("A-113", "phone", "secret", "nested"):
        masks.append(_mask(next(b for b in blocks if needle in b["text"]), needle))
    result = export_document(source, "docx", masks)
    exported = Document(BytesIO(result))
    p = exported.paragraphs[0]
    assert p.style.name == "Heading 2"
    assert p.text == "张三保留，遮盖██，其他"
    assert p.runs[1].bold and p.runs[1].font.size == Pt(16)
    assert p.runs[2].italic and p.runs[2].text == "，其他"
    assert exported.tables[0].style.name == "Table Grid"
    assert exported.tables[0].cell(0, 0).text == "合同编号"
    assert exported.tables[0].cell(0, 1).text.startswith("█████")
    assert exported.tables[0].cell(0, 1).tables[0].cell(0, 0).text == "██████"
    assert exported.sections[0].header.paragraphs[0].text == "Header █████"
    assert exported.sections[0].footer.paragraphs[0].text == "Footer ██████"
    assert b'PAGE' in ZipFile(BytesIO(result)).read("word/footer1.xml")
    assert [b["id"] for b in read_document(result, "docx")] == [b["id"] for b in blocks]


def test_docx_keep_all_still_discards_metadata_comments_links_and_cached_data():
    doc = Document()
    p = doc.add_paragraph()
    run = p.add_run("正文")
    doc.core_properties.author = "MetaCanary"
    doc.core_properties.comments = "MetaCanary"
    doc.add_comment(run, text="MetaCanary", author="MetaCanary")
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), p.part.relate_to("https://example.invalid/MetaCanary", RT.HYPERLINK, is_external=True))
    link.append(p.add_run("链接")._r)
    p._p.append(link)
    source = BytesIO(_word(doc))
    with ZipFile(source, "a") as package:
        package.writestr("customXml/unused.xml", "MetaCanary")
        package.comment = b"MetaCanary"
    data = source.getvalue()
    blocks = read_document(data, "docx")
    assert [b["text"] for b in blocks] == ["正文链接"]
    output = export_document(data, "docx", [])
    with ZipFile(BytesIO(output)) as package:
        assert not package.comment
        assert all(not name.startswith(("docProps/", "customXml/", "word/comments")) for name in package.namelist())
        assert all(b"MetaCanary" not in package.read(name) for name in package.namelist())
    assert read_document(output, "docx") == blocks


@pytest.mark.parametrize("tag", ["ins", "del", "vanish", "webHidden", "sdt", "drawing", "txbxContent", "instrText"])
def test_docx_rejects_unreviewable_changes_objects_and_hidden_text(tag):
    doc = Document()
    run = doc.add_paragraph("visible").add_run("hidden")
    element = OxmlElement(f"w:{tag}")
    if tag == "instrText":
        element.text = " INCLUDETEXT Canary "
    run._r.append(element)
    with pytest.raises(DocumentError, match="unsupported_document"):
        read_document(_word(doc), "docx")


def test_docx_rejects_archive_bombs_and_dtd_before_parsing():
    stream = BytesIO(_paragraphs("hello"))
    with ZipFile(stream, "a", compression=ZIP_DEFLATED) as archive:
        archive.writestr("tiny.zip", b"a" * 500_000)
    with pytest.raises(DocumentError, match="document_limit"):
        read_document(stream.getvalue(), "docx")
    target = BytesIO()
    with ZipFile(BytesIO(_paragraphs("body"))) as source, ZipFile(target, "w") as dest:
        for name in source.namelist():
            data = source.read(name)
            if name == "word/document.xml":
                data = b'<!DOCTYPE xml [<!ENTITY xx "Canary">]>' + data.split(b"?>", 1)[1]
            dest.writestr(name, data)
    with pytest.raises(DocumentError, match="unsupported_document"):
        read_document(target.getvalue(), "docx")


@pytest.mark.parametrize("texts", [
    ["X" * 32_001], ["X" * 31_000] * 4, ["line"] * 2_001,
])
def test_docx_text_and_block_limits(texts):
    with pytest.raises(DocumentError, match="document_limit"):
        read_document(_paragraphs(*texts), "docx")


def test_malformed_inputs_and_ambiguous_masks_fail_without_exposing_source(capsys):
    for data, fmt in [(b"Canary", "txt"), (b"PK\x03\x04Canary", "docx"), (b"%PDF-Canary", "pdf"),
                      (b"%PDF-" + b"z" * (12 << 20), "pdf"), (_paragraphs("Canary"), "pdf")]:
        with pytest.raises(DocumentError) as error:
            read_document(data, fmt)
        assert "Canary" not in str(error.value)
    data = _paragraphs("A Canary")
    block, = read_document(data, "docx")
    valid = _mask(block, "Canary")
    for invalid in (None, [valid] * 2_001, [valid, valid], [{**valid, "block_id": "unknown"}],
                    [{**valid, "start": True}], [{**valid, "end": 90}], [{**valid, "start": -1}],
                    [{**valid, "extra": "Canary"}], [_mask(block, " ")]):
        with pytest.raises(DocumentError, match="^invalid_mask$"):
            export_document(data, "docx", invalid)
    capture = capsys.readouterr()
    assert "Canary" not in capture.out + capture.err


def _pdf():
    with fitz.open() as doc:
        page = doc.new_page(width=400, height=320)
        page.insert_text((30, 40), "keep repeat | mask repeat")
        page.insert_text((30, 70), "CanaryValue")
        page.draw_rect(fitz.Rect(16, 48, 260, 80))
        page.add_text_annot((260, 180), "MetaCanary")
        page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(10, 20, 50, 40),
                          "uri": "https://example.invalid/MetaCanary"})
        page = doc.new_page(width=420, height=900)
        page.insert_text((30, 40), "姓名王晓，保留王晓", fontname="china-s")
        page.set_rotation(90)
        doc.set_metadata({"title": "MetaCanary"})
        doc.set_xml_metadata("<test>MetaCanary</test>")
        doc.set_toc([[1, "MetaCanary", 1]])
        doc.embfile_add("MetaCanary", b"MetaCanary")
        return doc.tobytes(deflate=True)


def test_pdf_erases_selected_glyphs_underlying_streams_and_metadata_preserving_geometry():
    data = _pdf()
    blocks = read_document(data, "pdf")
    assert [b["text"] for b in blocks] == ["keep repeat | mask repeat\nCanaryValue", "姓名王晓，保留王晓"]
    output = export_document(data, "pdf", [
        _mask(blocks[1], "王晓"), _mask(blocks[0], "CanaryValue"), _mask(blocks[0], "repeat", last=True),
    ])
    with fitz.open(stream=data) as source, fitz.open(stream=output) as doc:
        assert [p.rect for p in doc] == [p.rect for p in source]
        assert doc[1].rotation == 90
        assert doc[0].search_for("repeat") == source[0].search_for("repeat")[:1]
        assert doc[1].search_for("王晓") == source[1].search_for("王晓")[1:]
        assert not doc[0].search_for("CanaryValue")
        assert "CanaryValue" not in doc[0].get_text()
        assert any(d["rect"] == fitz.Rect(16, 48, 260, 80) for d in doc[0].get_drawings())
        assert doc[0].get_pixmap().pixel(41, 66) == (0, 0, 0)
        assert not doc.get_toc() and not doc.get_xml_metadata() and not doc.embfile_count()
        assert not doc[0].get_links() and not list(doc[0].annots())
        for ref in range(1, doc.xref_length()):
            stream = doc.xref_stream(ref) or b""
            raw = doc.xref_object(ref).encode() + stream
            for marker in (b"CanaryValue", b"MetaCanary"):
                assert marker not in raw and marker.hex().encode() not in raw.lower()


def test_pdf_empty_masks_keeps_visible_text_and_discards_annotations():
    data = _pdf()
    output = export_document(data, "pdf", [])
    assert read_document(data, "pdf") == read_document(output, "pdf")
    with fitz.open(stream=output) as doc:
        assert not doc[0].get_links() and not list(doc[0].annots()) and not doc.embfile_count()


@pytest.mark.parametrize("problem", ["blank", "mixed", "image", "hidden", "password", "owner_only", "bomb"])
def test_pdf_rejects_unreviewable_pages_and_unsafe_streams(problem):
    with fitz.open() as doc:
        page = doc.new_page()
        if problem != "blank":
            page.insert_text((20, 40), "visible")
        if problem == "mixed":
            doc.new_page()
        if problem == "image":
            pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 40), False)
            pix.clear_with(80)
            page.insert_image(fitz.Rect(50, 50, 90, 90), pixmap=pix)
        if problem == "hidden":
            page.insert_text((20, 70), "invisible", render_mode=3)
        if problem == "bomb":
            doc.update_stream(page.get_contents()[0], b" " * (13 << 20), compress=True)
        if problem in ("password", "owner_only"):
            source = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner",
                                 user_pw="user" if problem == "password" else "")
        else:
            source = doc.tobytes()
    with pytest.raises(DocumentError):
        read_document(source, "pdf")


def test_pdf_fails_closed_when_removal_is_incomplete(monkeypatch):
    data = _pdf()
    block = read_document(data, "pdf")[0]
    monkeypatch.setattr(documents, "_erase", lambda *args: None)
    with pytest.raises(DocumentError, match="redaction_verification_failed"):
        export_document(data, "pdf", [_mask(block, "repeat", last=True)])


def test_docx_complex_page_counter_survives_adjacent_mask_without_cached_text():
    doc = Document()
    doc.add_paragraph("body")
    header = doc.sections[0].header.paragraphs[0]
    run = header.add_run("Private header ")
    for kind in ("begin", "instruction", "separate", "cache", "end"):
        if kind == "instruction":
            node = OxmlElement("w:instrText")
            node.text = r" PAGE \* MERGEFORMAT "
        elif kind == "cache":
            node = OxmlElement("w:t")
            node.text = "StaleCanary"
        else:
            node = OxmlElement("w:fldChar")
            node.set(qn("w:fldCharType"), kind)
        run._r.append(node)
        run = header.add_run()
    source = _word(doc)
    block = read_document(source, "docx")[1]
    assert block["text"] == "Private header "
    output = export_document(source, "docx", [_mask(block, "Private")])
    with ZipFile(BytesIO(output)) as package:
        header = package.read("word/header1.xml")
        assert b"PAGE" in header and b"StaleCanary" not in header and b"Private" not in header


def test_pdf_embedded_cjk_font_and_compressed_objects_keep_unselected_duplicate():
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_font(fontname="Embedded", fontbuffer=fitz.Font(fontname="cjk").buffer)
        page.insert_text((30, 40), "合同王明远，核对人王明远。", fontname="Embedded")
        data = doc.tobytes(deflate=True, use_objstms=1)
    block, = read_document(data, "pdf")
    assert block["text"] == "合同王明远，核对人王明远。"
    output = export_document(data, "pdf", [_mask(block, "王明远")])
    with fitz.open(stream=data) as source, fitz.open(stream=output) as result:
        assert result[0].search_for("王明远") == source[0].search_for("王明远")[1:]


def test_reversible_word_preserves_mixed_runs_and_edited_surroundings():
    doc = Document()
    p = doc.add_paragraph()
    p.add_run("📝 甲方：张").bold = True
    p.add_run("三，张三签名。").italic = True
    doc.add_table(1, 1).cell(0, 0).text = "Plan 470"
    doc.sections[0].header.paragraphs[0].text = "HeaderCanary"
    doc.core_properties.author = "MetaCanary"
    source = _word(doc)
    blocks = read_document(source, "docx")
    masks = [_mask(blocks[0], "张三"), _mask(blocks[0], "张三", last=True),
             _mask(blocks[1], "470"), _mask(blocks[2], "HeaderCanary")]
    masked, mapping = export_reversible(source, "docx", masks[::-1])
    assert b"MetaCanary" not in mapping and "甲方".encode() not in mapping
    masked_text = [b["text"] for b in read_document(masked, "docx")]
    assert all("〔R" in text for text in masked_text)
    assert all(word not in "".join(masked_text) for word in ["张三", "HeaderCanary"])
    assert masked_text[1].startswith("Plan ")
    restored, count = restore_document(masked, "docx", mapping)
    assert count == 4 and read_document(restored, "docx") == blocks
    p = Document(BytesIO(restored)).paragraphs[0]
    assert p.runs[0].bold and p.runs[0].text == "📝 甲方：张"
    assert p.runs[1].italic and p.runs[1].text == "三，张三签名。"
    edited = Document(BytesIO(masked))
    edited.paragraphs[0].text = masked_text[0].replace("甲方", "受让人") + " 待核。"
    # A role relabel is ambiguous, even with the original marker order.
    with pytest.raises(DocumentError, match="invalid_recovery"):
        restore_document(_word(edited), "docx", mapping)
    edited.paragraphs[0].text = "已核对 " + masked_text[0] + " 待核。"
    restored, count = restore_document(_word(edited), "docx", mapping)
    assert count == 4
    assert read_document(restored, "docx")[0]["text"] == "已核对 📝 甲方：张三，张三签名。 待核。"


def test_reversible_word_rejects_wrong_key_and_marker_ambiguities():
    source = _paragraphs("ALPHA and BETA", "unchanged")
    block = read_document(source, "docx")[0]
    masks = [_mask(block, "ALPHA"), _mask(block, "BETA")]
    masked, mapping = export_reversible(source, "docx", masks)
    _, other = export_reversible(source, "docx", masks)
    with pytest.raises(DocumentError):
        restore_document(masked, "docx", other)
    first, second = read_document(masked, "docx")[0]["text"].split(" and ")
    assert first != second
    for text, extra in [
        (" and " + second, ""),  # missing
        (" and " + first + second, ""),  # moved within the original paragraph
        (second + " and " + first, ""),  # swapped
        (first + " and " + second, second),  # duplicated
        (first + " and ", second),  # moved across paragraphs
        (first + " and " + second[:-1], ""),  # truncated
        (first + " and " + second + "〔Runknown〕", ""),  # foreign
    ]:
        with pytest.raises(DocumentError):
            restore_document(_paragraphs(text, "unchanged" + extra), "docx", mapping)
    for bad in ([], [masks[0]] * 2, [dict(masks[0], start=True)]):
        with pytest.raises(DocumentError):
            export_reversible(source, "docx", bad)
    for broken in (b"", b"{}", mapping[:-1], b"!" * ((13 << 20) + 1)):
        with pytest.raises(DocumentError):
            restore_document(masked, "docx", broken)
    with pytest.raises(DocumentError):
        export_reversible(masked, "docx", masks)


def test_reversible_pdf_recovers_exact_original_only():
    source = _pdf()
    block = read_document(source, "pdf")[0]
    masks = [_mask(block, "repeat", last=True)]
    masked, mapping = export_reversible(source, "pdf", masks)
    assert masked != source
    assert restore_document(masked, "pdf", mapping) == (source, 1)
    for data, key in ((masked + b" ", mapping), (masked, mapping[:-1]), (source, mapping)):
        with pytest.raises(DocumentError):
            restore_document(data, "pdf", key)
    with pytest.raises(DocumentError):
        export_reversible(source, "pdf", [])


@pytest.mark.parametrize("engine", ["non_llm", "local_llm", "hybrid"])
def test_reviewed_recovery_is_independent_of_detector(engine):
    from src.engines.detect import detect_entities

    class LocalAnswer:
        name = "fixture"

        def complete(self, *args, **kwargs):
            return '{"entities":[{"quote":"Arden Moon","category":"PERSON"}]}'

    source = _paragraphs("Arden Moon signed. Email: example@example.invalid")
    block, = read_document(source, "docx")
    report = detect_entities(block["text"], engine=engine, adapter=LocalAnswer(), require_models=False)
    assert any(span.category == "EMAIL" for span in report.spans)
    if engine != "non_llm":
        assert any("local_llm" in s.provenance and s.text == "Arden Moon" for s in report.spans)
    masks = [{"block_id": block["id"], "start": s.start, "end": s.end} for s in report.spans]
    masked, mapping = export_reversible(source, "docx", masks)
    restored, count = restore_document(masked, "docx", mapping)
    assert count == len(masks)
    assert read_document(restored, "docx") == [block]


def test_recovery_anchors_prevent_rebinding_even_with_same_marker_order():
    source = _paragraphs("Buyer: ALPHA / Seller: BETA")
    block, = read_document(source, "docx")
    masked, mapping = export_reversible(source, "docx", [_mask(block, k) for k in ("ALPHA", "BETA")])
    assert b"Buyer" not in mapping and b"Seller" not in mapping
    text = read_document(masked, "docx")[0]["text"]
    first, second = text.removeprefix("Buyer: ").split(" / Seller: ")
    for edited in (
        f"New agent: {first} / Buyer:  / Seller: {second}",
        f"Agent: {first} / Seller: {second}",
        f"Buyer: Agent {first} / Seller: {second}",
        f"Buyer:  / Agent: {first} / Seller: {second}",
        f"Buyer: {first} / Guarantor: {second}",
        f"Buyer: {first} / Seller:  / Agent: {second}",
    ):
        with pytest.raises(DocumentError, match="invalid_recovery"):
            restore_document(_paragraphs(edited), "docx", mapping)
    for edit in ("Revised buyer: ", "Buyer: Reviewed. "):
        restored, _ = restore_document(_paragraphs(text.replace("Buyer: ", edit)), "docx", mapping)
        assert read_document(restored, "docx")[0]["text"] == edit + "ALPHA / Seller: BETA"


def test_legacy_key_requires_unchanged_marked_paragraph_but_allows_other_edits():
    source = _paragraphs("Buyer: ALPHA", "Note")
    block = read_document(source, "docx")[0]
    masked, mapping = export_reversible(source, "docx", [_mask(block, "ALPHA")])
    legacy = json.loads(mapping)
    del legacy["groups"][block["id"]]["anchors"]
    with pytest.raises(DocumentError):
        restore_document(masked, "docx", json.dumps(legacy).encode())
    legacy["schema"] = "docx-1"
    key = json.dumps(legacy).encode()
    text = read_document(masked, "docx")[0]["text"]
    output, _ = restore_document(_paragraphs(text, "Note updated"), "docx", key)
    assert [b["text"] for b in read_document(output, "docx")] == ["Buyer: ALPHA", "Note updated"]
    with pytest.raises(DocumentError, match="invalid_recovery"):
        restore_document(_paragraphs(text.replace("Buyer", "Agent"), "Note"), "docx", key)
