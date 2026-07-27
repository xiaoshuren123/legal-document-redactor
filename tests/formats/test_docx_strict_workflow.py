# -*- coding: utf-8 -*-
"""
docx_workflow.py 严格往返测试

验证：脱敏 → 还原后，文本与原文完全一致，且 docx 排版保留。
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import pytest
from dataclasses import replace
from docx import Document

from src.docx_workflow import (
    DocxWorkflowStatus,
    load_docx_document,
    export_reviewed_docx,
    restore_reviewed_docx,
)
from src.review import (
    ReviewSession,
    ReplacementMode,
    ReviewAction,
    EntityGroup,
    EntityOccurrence,
    SourceLocation,
    generate_internal_token,
)
from src.recognizers import recognize


def _make_contract_docx(path: str):
    """生成带排版的测试合同 docx。"""
    doc = Document()
    # 带加粗人名（用角色词触发人名识别）
    p1 = doc.add_paragraph()
    p1.add_run("法定代表人：")
    r = p1.add_run("张明远")  # 加粗
    r.bold = True
    p1.add_run("，身份证：110101199001011234")

    p2 = doc.add_paragraph()
    p2.add_run("乙方：北京星河科技股份有限公司")

    # 表格
    table = doc.add_table(rows=2, cols=2)
    table.rows[0].cells[0].text = "项目"
    table.rows[0].cells[1].text = "金额"
    table.rows[1].cells[0].text = "首付款"
    table.rows[1].cells[1].text = "500万元"

    doc.save(path)


def _build_session_from_docx(path: str, password_dummy="Test1234!StrongPass"):
    """加载 docx + 识别 + 构建 ReviewSession（全部 CONFIRM）。"""
    doc_data = load_docx_document(path)
    blocks = doc_data.blocks

    # 对每个 block 识别
    all_occurrences = []
    used_tokens: set[str] = set()
    groups = []
    # 按 (category, text) 分组
    group_map: dict[tuple[str, str], dict] = {}

    occ_counter = 0
    for blk in blocks:
        entities = recognize(blk.text)
        for e in entities:
            loc = SourceLocation(
                format="docx",
                block_id=blk.id,
                path=blk.path,
                start=e.start,
                end=e.end,
            )
            occ_id = f"auto-{occ_counter:04d}"
            occ_counter += 1
            occ = EntityOccurrence(
                id=occ_id,
                text=e.text,
                category=e.category,
                location=loc,
                origin="rule",
            )
            all_occurrences.append(occ)

            key = (e.category, e.text)
            if key not in group_map:
                token = generate_internal_token(e.category, blk.text, used_tokens)
                used_tokens.add(token)
                gid = f"grp-{len(groups):04d}"
                group_map[key] = {"group_id": gid, "token": token, "occ_ids": [], "category": e.category}
                groups.append(group_map[key])
            group_map[key]["occ_ids"].append(occ_id)

    session = ReviewSession(blocks=blocks, occurrences=all_occurrences)
    # 全部 CONFIRM
    all_ids = [o.id for o in all_occurrences]
    if all_ids:
        session.decide(ReviewAction.CONFIRM, all_ids)

    # 构建 EntityGroup
    entity_groups = []
    for g in groups:
        entity_groups.append(EntityGroup(
            id=g["group_id"],
            category=g["category"],
            display_alias=g["token"],
            internal_token=g["token"],
            occurrence_ids=tuple(g["occ_ids"]),
        ))

    return session, entity_groups, blocks


class TestDocxStrictRoundTrip:
    """docx 严格往返：脱敏 → 还原 == 原文"""

    def test_roundtrip_text_and_style(self, tmp_path):
        """完整往返：脱敏后还原，文本一致且排版保留"""
        src = str(tmp_path / "contract.docx")
        _make_contract_docx(src)

        session, groups, original_blocks = _build_session_from_docx(src)

        output = str(tmp_path / "contract_masked.docx")
        mapping = str(tmp_path / "contract.mapping.enc")
        password = "Test1234!StrongPass"

        # 导出（脱敏）
        result = export_reviewed_docx(
            source_path=src,
            output_path=output,
            mapping_path=mapping,
            session=session,
            groups=groups,
            password=password,
        )
        assert os.path.exists(output)
        assert os.path.exists(mapping)
        assert result.token_count > 0

        # 验证脱敏后不含原文敏感信息
        masked_doc = Document(output)
        masked_text = "\n".join(p.text for p in masked_doc.paragraphs)
        for table in masked_doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    masked_text += "\n" + cell.text
        assert "张明远" not in masked_text
        assert "北京星河科技" not in masked_text
        assert "[[LDMP_" in masked_text

        # 还原
        restored_path = str(tmp_path / "contract_restored.docx")
        restore_result = restore_reviewed_docx(
            masked_path=output,
            mapping_path=mapping,
            output_path=restored_path,
            password=password,
        )
        assert os.path.exists(restored_path)

        # 验证还原后文本与原文一致
        restored_doc = Document(restored_path)
        restored_text = "\n".join(p.text for p in restored_doc.paragraphs)
        for table in restored_doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    restored_text += "\n" + cell.text

        original_doc = Document(src)
        original_text = "\n".join(p.text for p in original_doc.paragraphs)
        for table in original_doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    original_text += "\n" + cell.text

        assert "张明远" in restored_text
        assert "北京星河科技" in restored_text
        assert restored_text == original_text

    def test_marker_alias_roundtrip_uses_readable_v3_text(self, tmp_path):
        src = str(tmp_path / "contract.docx")
        _make_contract_docx(src)
        session, groups, original_blocks = _build_session_from_docx(src)
        readable_groups = [
            replace(
                group,
                display_alias=f"假名{index}",
                replacement_mode=ReplacementMode.MARKED_ALIAS,
                marker=f"P{index:02d}",
            )
            for index, group in enumerate(groups, 1)
        ]
        masked = str(tmp_path / "masked.docx")
        mapping = str(tmp_path / "mapping.enc")
        restored = str(tmp_path / "restored.docx")

        export_reviewed_docx(
            source_path=src,
            output_path=masked,
            mapping_path=mapping,
            session=session,
            groups=readable_groups,
            password="1",
        )
        restore_reviewed_docx(
            masked_path=masked,
            mapping_path=mapping,
            output_path=restored,
            password="1",
        )

        assert "假名1〔P01〕" in "\n".join(
            block.text for block in load_docx_document(masked).blocks
        )
        assert load_docx_document(restored).blocks == original_blocks

    def test_natural_aliases_with_shared_prefix_restore_without_overlapping_edits(self, tmp_path):
        src = str(tmp_path / "natural.docx")
        document = Document()
        document.add_paragraph("甲方：赵小芳；乙方：钱小强")
        document.save(src)
        loaded = load_docx_document(src)
        block = next(item for item in loaded.blocks if "赵小芳" in item.text)
        occurrences = []
        groups = []
        for index, (name, alias) in enumerate((("赵小芳", "地址1"), ("钱小强", "地址10")), 1):
            start = block.text.index(name)
            occurrence = EntityOccurrence(
                id=f"person-{index}",
                text=name,
                category="PERSON",
                location=SourceLocation(
                    "docx", block.id, block.path, start, start + len(name)
                ),
            )
            occurrences.append(occurrence)
            groups.append(EntityGroup(
                id=f"group-{index}",
                category="PERSON",
                display_alias=alias,
                internal_token=f"[[LDMP_PERSON_A1B2C3D{index}]]",
                occurrence_ids=(occurrence.id,),
                replacement_mode=ReplacementMode.NATURAL_ALIAS,
            ))
        session = ReviewSession(loaded.blocks, occurrences)
        session.decide(ReviewAction.CONFIRM, [item.id for item in occurrences])
        masked = str(tmp_path / "natural-masked.docx")
        mapping = str(tmp_path / "natural.enc")
        restored = str(tmp_path / "natural-restored.docx")

        export_reviewed_docx(
            source_path=src,
            output_path=masked,
            mapping_path=mapping,
            session=session,
            groups=groups,
            password="1",
        )
        result = restore_reviewed_docx(
            masked_path=masked,
            mapping_path=mapping,
            output_path=restored,
            password="1",
        )

        assert result.status is DocxWorkflowStatus.RESTORED_WITH_RISK
        assert load_docx_document(restored).blocks == loaded.blocks

    def test_export_rejects_incomplete_review(self, tmp_path):
        """未完成复核应被拒绝"""
        src = str(tmp_path / "contract.docx")
        _make_contract_docx(src)

        doc_data = load_docx_document(src)
        # 识别但不做任何 decide（留 PENDING）
        from src.recognizers import recognize
        occurrences = []
        for blk in doc_data.blocks:
            for e in recognize(blk.text):
                occurrences.append(EntityOccurrence(
                    id=f"auto-{len(occurrences):04d}",
                    text=e.text,
                    category=e.category,
                    location=SourceLocation("docx", blk.id, blk.path, e.start, e.end),
                ))
        session = ReviewSession(blocks=doc_data.blocks, occurrences=occurrences)

        with pytest.raises(Exception):
            export_reviewed_docx(
                source_path=src,
                output_path=str(tmp_path / "out.docx"),
                mapping_path=str(tmp_path / "out.enc"),
                session=session,
                groups=[],
                password="Test1234!StrongPass",
            )

    def test_export_preserves_bold_style(self, tmp_path):
        """脱敏后加粗样式应保留在 token 上"""
        src = str(tmp_path / "bold.docx")
        _make_contract_docx(src)

        session, groups, _ = _build_session_from_docx(src)
        output = str(tmp_path / "bold_masked.docx")
        mapping = str(tmp_path / "bold.enc")

        export_reviewed_docx(
            source_path=src,
            output_path=output,
            mapping_path=mapping,
            session=session,
            groups=groups,
            password="Test1234!StrongPass",
        )

        masked_doc = Document(output)
        # 找含 token 的段落，验证 token 所在 run 是加粗的
        bold_token_found = False
        for p in masked_doc.paragraphs:
            for r in p.runs:
                if "[[LDMP_" in r.text and r.bold:
                    bold_token_found = True
                    break
        assert bold_token_found, "加粗人名替换后，token 未保留加粗样式"

    def test_wrong_password_rejected(self, tmp_path):
        """错误密码应被拒绝"""
        src = str(tmp_path / "contract.docx")
        _make_contract_docx(src)
        session, groups, _ = _build_session_from_docx(src)
        output = str(tmp_path / "out.docx")
        mapping = str(tmp_path / "out.enc")

        export_reviewed_docx(
            source_path=src, output_path=output, mapping_path=mapping,
            session=session, groups=groups, password="Test1234!StrongPass",
        )

        with pytest.raises(Exception):
            restore_reviewed_docx(
                masked_path=output, mapping_path=mapping,
                output_path=str(tmp_path / "restored.docx"),
                password="WrongPassword999!",
            )

    def test_header_and_footer_are_masked_and_strictly_restored(self, tmp_path):
        """页眉页脚与正文一样进入公开DOCX工作流，不得成为漏检通道。"""
        src = str(tmp_path / "header-footer.docx")
        doc = Document()
        doc.add_paragraph("合同正文（纯合成测试）")
        section = doc.sections[0]
        section.header.paragraphs[0].text = "法定代表人：张明远"
        section.footer.paragraphs[0].text = "联系电话：13800138000"
        doc.save(src)

        session, groups, original_blocks = _build_session_from_docx(src)
        assert any(block.path == "docx/header" for block in original_blocks)
        assert any(block.path == "docx/footer" for block in original_blocks)

        output = str(tmp_path / "header-footer-masked.docx")
        mapping = str(tmp_path / "header-footer.mapping.enc")
        export_reviewed_docx(
            source_path=src,
            output_path=output,
            mapping_path=mapping,
            session=session,
            groups=groups,
            password="Test1234!StrongPass",
        )

        masked = Document(output)
        assert "张明远" not in masked.sections[0].header.paragraphs[0].text
        assert "13800138000" not in masked.sections[0].footer.paragraphs[0].text
        assert "[[LDMP_" in masked.sections[0].header.paragraphs[0].text
        assert "[[LDMP_" in masked.sections[0].footer.paragraphs[0].text

        restored_path = str(tmp_path / "header-footer-restored.docx")
        restore_reviewed_docx(
            masked_path=output,
            mapping_path=mapping,
            output_path=restored_path,
            password="Test1234!StrongPass",
        )
        restored = Document(restored_path)
        assert restored.sections[0].header.paragraphs[0].text == "法定代表人：张明远"
        assert restored.sections[0].footer.paragraphs[0].text == "联系电话：13800138000"
