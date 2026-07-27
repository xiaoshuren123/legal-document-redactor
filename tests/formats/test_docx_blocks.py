# -*- coding: utf-8 -*-
"""
docx_blocks.py 测试

验证：
  1. load_docx_blocks 产生正确的 DocumentBlock（含表格）
  2. write_docx_with_replacements 保留排版
  3. 单 run 替换、跨 run 替换都正确
  4. 多替换点不互相干扰
  5. 表格内替换正常
"""

import sys
import os
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest
from docx import Document
from docx.shared import Pt

from src.handlers.docx_blocks import (
    load_docx_blocks,
    write_docx_with_replacements,
    apply_run_level_replacements,
)
from src.review import DocumentBlock, SourceLocation


def _add_footnote_part(path, text="联 系 人：张三"):
    content_types_ns = "http://schemas.openxmlformats.org/package/2006/content-types"
    rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    temp = str(path) + ".tmp"
    with ZipFile(path, "r") as source, ZipFile(temp, "w", ZIP_DEFLATED) as target:
        for info in source.infolist():
            data = source.read(info.filename)
            if info.filename == "[Content_Types].xml":
                root = ET.fromstring(data)
                ET.SubElement(root, f"{{{content_types_ns}}}Override", {
                    "PartName": "/word/footnotes.xml",
                    "ContentType": "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml",
                })
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            elif info.filename == "word/_rels/document.xml.rels":
                root = ET.fromstring(data)
                ET.SubElement(root, f"{{{rel_ns}}}Relationship", {
                    "Id": "rIdFootnotesTest",
                    "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes",
                    "Target": "footnotes.xml",
                })
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            target.writestr(info, data)
        target.writestr(
            "word/footnotes.xml",
            (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f'<w:footnote w:id="1"><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:footnote>'
                '</w:footnotes>'
            ).encode("utf-8"),
        )
    os.replace(temp, path)


def _make_test_docx(path: str):
    """生成带样式的测试 docx：加粗人名、表格含金额。"""
    doc = Document()

    # 段落1：带加粗人名（多 run）
    p1 = doc.add_paragraph()
    p1.add_run("甲方：")  # 普通
    r_bold = p1.add_run("张明远")  # 加粗
    r_bold.bold = True
    p1.add_run("，身份证：")  # 普通

    # 段落2：公司名在单个 run
    p2 = doc.add_paragraph()
    p2.add_run("乙方：北京星河科技股份有限公司")

    # 段落3：空段落（应被跳过）
    doc.add_paragraph("")

    # 表格：含金额
    table = doc.add_table(rows=2, cols=2)
    table.rows[0].cells[0].text = "项目"
    table.rows[0].cells[1].text = "金额"
    table.rows[1].cells[0].text = "首付款"
    table.rows[1].cells[1].text = "人民币500万元"

    doc.save(path)


@pytest.fixture
def test_docx(tmp_path):
    """生成测试 docx 到临时目录"""
    path = str(tmp_path / "test.docx")
    _make_test_docx(path)
    return path


class TestLoadDocxBlocks:
    """测试 load_docx_blocks"""

    def test_load_produces_blocks(self, test_docx):
        """读取应产生非空 DocumentBlock 列表"""
        blocks = load_docx_blocks(test_docx)
        assert len(blocks) > 0
        for b in blocks:
            assert isinstance(b, DocumentBlock)
            assert b.format == "docx"
            assert b.text.strip()  # 不应有空 block

    def test_skips_empty_paragraphs(self, test_docx):
        """空段落不应产生 block"""
        blocks = load_docx_blocks(test_docx)
        for b in blocks:
            assert b.text.strip()

    def test_body_blocks_come_first(self, test_docx):
        """正文段落应在表格之前"""
        blocks = load_docx_blocks(test_docx)
        body_indices = [i for i, b in enumerate(blocks) if b.path == "docx/body"]
        tbl_indices = [i for i, b in enumerate(blocks) if "table" in b.path]
        if body_indices and tbl_indices:
            assert max(body_indices) < min(tbl_indices)

    def test_table_blocks_present(self, test_docx):
        """表格内容应被读取"""
        blocks = load_docx_blocks(test_docx)
        table_texts = [b.text for b in blocks if "table" in b.path]
        assert any("500万元" in t for t in table_texts)

    def test_multirun_text_concatenated(self, test_docx):
        """多 run 段落的文本应正确拼接"""
        blocks = load_docx_blocks(test_docx)
        body_texts = [b.text for b in blocks if b.path == "docx/body"]
        assert any("张明远" in t for t in body_texts)
        assert any("甲方：" in t for t in body_texts)


class TestWriteWithReplacements:
    """测试 write_docx_with_replacements"""

    def test_single_run_replacement(self, test_docx, tmp_path):
        """单 run 替换：公司名在单个 run 内"""
        blocks = load_docx_blocks(test_docx)
        # 找到含"北京星河科技"的 block
        target_block = None
        for b in blocks:
            if "北京星河科技" in b.text:
                target_block = b
                break
        assert target_block is not None

        start = target_block.text.index("北京星河科技")
        end = start + len("北京星河科技")

        out = str(tmp_path / "out.docx")
        write_docx_with_replacements(test_docx, out, {
            target_block.id: [(start, end, "[[LDMP_COMPANY_1A2B3C4D]]")]
        })

        # 验证输出
        out_doc = Document(out)
        all_text = "\n".join(p.text for p in out_doc.paragraphs)
        assert "[[LDMP_COMPANY_1A2B3C4D]]" in all_text
        assert "北京星河科技" not in all_text

    def test_multirun_replacement_preserves_style(self, test_docx, tmp_path):
        """跨 run 替换：加粗人名应保留加粗样式"""
        blocks = load_docx_blocks(test_docx)
        target_block = None
        for b in blocks:
            if "张明远" in b.text:
                target_block = b
                break
        assert target_block is not None

        start = target_block.text.index("张明远")
        end = start + len("张明远")

        out = str(tmp_path / "out_style.docx")
        write_docx_with_replacements(test_docx, out, {
            target_block.id: [(start, end, "[[LDMP_PERSON_A1B2C3D4]]")]
        })

        out_doc = Document(out)
        # 找到含 token 的段落，检查其 runs 是否有加粗
        token_found = False
        bold_preserved = False
        for p in out_doc.paragraphs:
            if "[[LDMP_PERSON_A1B2C3D4]]" in p.text:
                token_found = True
                for r in p.runs:
                    if "[[LDMP_PERSON_A1B2C3D4]]" in r.text and r.bold:
                        bold_preserved = True
                        break
                break
        assert token_found, "替换词未写入输出"
        assert bold_preserved, "加粗样式未保留"

    def test_table_cell_replacement(self, test_docx, tmp_path):
        """表格内替换"""
        blocks = load_docx_blocks(test_docx)
        target_block = None
        for b in blocks:
            if "500万元" in b.text:
                target_block = b
                break
        assert target_block is not None

        start = target_block.text.index("500万元")
        end = start + len("500万元")

        out = str(tmp_path / "out_table.docx")
        write_docx_with_replacements(test_docx, out, {
            target_block.id: [(start, end, "[[LDMP_MONEY_E5F6A7B8]]")]
        })

        out_doc = Document(out)
        for table in out_doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    if "[[LDMP_MONEY_E5F6A7B8]]" in cell.text:
                        return  # 成功
        pytest.fail("表格内替换失败")

    def test_multiple_replacements_same_block(self, test_docx, tmp_path):
        """同一段落多个替换点不互相干扰"""
        # 重新生成一个含多个敏感信息的 docx
        path = str(tmp_path / "multi.docx")
        doc = Document()
        doc.add_paragraph("张三和李四是同事，张三负责签约")
        doc.save(path)

        blocks = load_docx_blocks(path)
        block = blocks[0]  # 只有一个非空段落
        text = block.text

        # 找"张三"和"李四"的位置（token 用纯 ASCII，模拟真实 InternalToken）
        token_map = {"张三": "[[LDMP_PERSON_A1B2C3D4]]", "李四": "[[LDMP_PERSON_E5F6A7B8]]"}
        edits = []
        for name in ["张三", "李四"]:
            idx = 0
            while True:
                pos = text.find(name, idx)
                if pos == -1:
                    break
                edits.append((pos, pos + len(name), token_map[name]))
                idx = pos + len(name)

        out = str(tmp_path / "out_multi.docx")
        write_docx_with_replacements(path, out, {block.id: edits})

        out_doc = Document(out)
        result_text = out_doc.paragraphs[0].text
        # 验证原文被替换（token 是 ASCII，不含中文）
        assert "张三" not in result_text
        assert "李四" not in result_text
        # "张三"出现2次（token A 用了2次），"李四"1次（token B 用了1次）
        assert result_text.count("[[LDMP_PERSON_A1B2C3D4]]") == 2
        assert result_text.count("[[LDMP_PERSON_E5F6A7B8]]") == 1


class TestApplyRunLevel:
    """直接测试 apply_run_level_replacements"""

    def test_empty_edits_noop(self):
        """空 edits 不应改变段落"""
        doc = Document()
        p = doc.add_paragraph("测试文本")
        original = p.text
        apply_run_level_replacements(p, [])
        assert p.text == original

    def test_no_runs_noop(self):
        """没有 runs 的段落不应崩溃"""
        doc = Document()
        p = doc.add_paragraph()
        apply_run_level_replacements(p, [(0, 2, "X")])
        # 不崩溃即可


def test_footnote_text_is_loaded_replaced_and_reloaded(tmp_path):
    source = tmp_path / "footnote.docx"
    output = tmp_path / "footnote-masked.docx"
    Document().save(source)
    _add_footnote_part(source)

    block = next(item for item in load_docx_blocks(str(source)) if item.path == "docx/footnotes")
    start = block.text.index("张三")
    write_docx_with_replacements(
        str(source),
        str(output),
        {block.id: [(start, start + 2, "[[LDMP_PERSON_F00DBABE]]")]},
    )

    reloaded = next(item for item in load_docx_blocks(str(output)) if item.path == "docx/footnotes")
    assert reloaded.text == "联 系 人：[[LDMP_PERSON_F00DBABE]]"
