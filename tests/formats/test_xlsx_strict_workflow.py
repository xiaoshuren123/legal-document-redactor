# -*- coding: utf-8 -*-
"""XLSX结构化脱敏与严格还原的公开工作流。"""

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from dataclasses import replace

from src.recognizers import recognize
from src.review import (
    EntityGroup,
    EntityOccurrence,
    ReviewAction,
    ReviewSession,
    ReplacementMode,
    SourceLocation,
    generate_internal_token,
)
from src.xlsx_workflow import (
    XlsxWorkflowStatus,
    export_reviewed_xlsx,
    load_xlsx_document,
    restore_reviewed_xlsx,
)


def _reviewed_session(path):
    document = load_xlsx_document(path)
    occurrences = []
    groups = []
    grouped = {}
    used_tokens = set()

    for block in document.blocks:
        for entity in recognize(block.text):
            occurrence_id = f"auto-{len(occurrences):04d}"
            occurrence = EntityOccurrence(
                id=occurrence_id,
                text=entity.text,
                category=entity.category,
                location=SourceLocation(
                    "xlsx", block.id, block.path, entity.start, entity.end
                ),
                origin="rule",
            )
            occurrences.append(occurrence)
            key = (entity.category, entity.text)
            if key not in grouped:
                token = generate_internal_token(entity.category, block.text, used_tokens)
                used_tokens.add(token)
                grouped[key] = {
                    "id": f"grp-{len(grouped):04d}",
                    "category": entity.category,
                    "token": token,
                    "occurrence_ids": [],
                }
            grouped[key]["occurrence_ids"].append(occurrence_id)

    session = ReviewSession(blocks=document.blocks, occurrences=occurrences)
    session.decide(ReviewAction.CONFIRM, [item.id for item in occurrences])
    for item in grouped.values():
        groups.append(EntityGroup(
            id=item["id"],
            category=item["category"],
            display_alias=item["token"],
            internal_token=item["token"],
            occurrence_ids=tuple(item["occurrence_ids"]),
        ))
    return session, groups


def test_xlsx_visible_and_hidden_cells_roundtrip_without_changing_formulas(tmp_path):
    source = tmp_path / "contract.xlsx"
    workbook = Workbook()
    visible = workbook.active
    visible.title = "合同信息"
    visible["A1"] = "法定代表人：张明远"
    visible["B1"] = 100
    visible["B2"] = 200
    visible["B3"] = "=SUM(B1:B2)"
    hidden = workbook.create_sheet("隐藏联系信息")
    hidden.sheet_state = "hidden"
    hidden["A1"] = "联系电话：13800138000"
    workbook.save(source)

    session, groups = _reviewed_session(source)
    output = tmp_path / "contract-masked.xlsx"
    mapping = tmp_path / "contract.mapping.enc"
    result = export_reviewed_xlsx(
        source_path=source,
        output_path=output,
        mapping_path=mapping,
        session=session,
        groups=groups,
        password="Test1234!StrongPass",
    )

    assert result.status is XlsxWorkflowStatus.SAFE_TO_UPLOAD
    masked = load_workbook(output, data_only=False)
    assert "张明远" not in masked["合同信息"]["A1"].value
    assert "13800138000" not in masked["隐藏联系信息"]["A1"].value
    assert masked["合同信息"]["B3"].value == "=SUM(B1:B2)"
    assert masked["隐藏联系信息"].sheet_state == "hidden"
    masked.close()

    restored_path = tmp_path / "contract-restored.xlsx"
    restore_reviewed_xlsx(
        masked_path=output,
        mapping_path=mapping,
        output_path=restored_path,
        password="Test1234!StrongPass",
    )
    restored = load_workbook(restored_path, data_only=False)
    assert restored["合同信息"]["A1"].value == "法定代表人：张明远"
    assert restored["隐藏联系信息"]["A1"].value == "联系电话：13800138000"
    assert restored["合同信息"]["B3"].value == "=SUM(B1:B2)"
    restored.close()


def test_xlsx_marker_alias_roundtrip_uses_readable_v3_text(tmp_path):
    source = tmp_path / "source.xlsx"
    workbook = Workbook()
    workbook.active["A1"] = "法定代表人：张明远"
    workbook.save(source)
    session, groups = _reviewed_session(source)
    readable_groups = [
        replace(
            group,
            display_alias=f"假名{index}",
            replacement_mode=ReplacementMode.MARKED_ALIAS,
            marker=f"P{index:02d}",
        )
        for index, group in enumerate(groups, 1)
    ]
    masked = tmp_path / "masked.xlsx"
    mapping = tmp_path / "mapping.enc"
    restored = tmp_path / "restored.xlsx"

    export_reviewed_xlsx(
        source_path=source,
        output_path=masked,
        mapping_path=mapping,
        session=session,
        groups=readable_groups,
        password="1",
    )
    restore_reviewed_xlsx(
        masked_path=masked,
        mapping_path=mapping,
        output_path=restored,
        password="1",
    )

    assert "假名1〔P01〕" in load_workbook(masked).active["A1"].value
    assert load_workbook(restored).active["A1"].value == "法定代表人：张明远"


def test_xlsx_natural_alias_roundtrip_is_marked_as_risky(tmp_path):
    source = tmp_path / "natural.xlsx"
    workbook = Workbook()
    workbook.active["A1"] = "法定代表人：张明远"
    workbook.save(source)
    session, groups = _reviewed_session(source)
    natural_groups = [
        replace(
            group,
            display_alias=f"张三{index}",
            replacement_mode=ReplacementMode.NATURAL_ALIAS,
        )
        for index, group in enumerate(groups, 1)
    ]
    masked = tmp_path / "natural-masked.xlsx"
    mapping = tmp_path / "natural.enc"
    restored = tmp_path / "natural-restored.xlsx"

    export_reviewed_xlsx(
        source_path=source,
        output_path=masked,
        mapping_path=mapping,
        session=session,
        groups=natural_groups,
        password="1",
    )
    result = restore_reviewed_xlsx(
        masked_path=masked,
        mapping_path=mapping,
        output_path=restored,
        password="1",
    )

    assert result.status is XlsxWorkflowStatus.RESTORED_WITH_RISK
    assert load_workbook(restored).active["A1"].value == "法定代表人：张明远"


def test_xlsx_cell_comments_are_masked_and_restored(tmp_path):
    source = tmp_path / "comments.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet["A1"] = "合同备注"
    sheet["A1"].comment = Comment("联系人：张明远", "合成作者")
    workbook.save(source)

    session, groups = _reviewed_session(source)
    assert any(block.path.endswith("/comment-A1") for block in session.blocks)

    output = tmp_path / "comments-masked.xlsx"
    mapping = tmp_path / "comments.mapping.enc"
    export_reviewed_xlsx(
        source_path=source,
        output_path=output,
        mapping_path=mapping,
        session=session,
        groups=groups,
        password="Test1234!StrongPass",
    )
    masked = load_workbook(output, data_only=False)
    assert "张明远" not in masked.active["A1"].comment.text
    assert "[[LDMP_" in masked.active["A1"].comment.text
    assert masked.active["A1"].comment.author == "合成作者"
    masked.close()

    restored_path = tmp_path / "comments-restored.xlsx"
    restore_reviewed_xlsx(
        masked_path=output,
        mapping_path=mapping,
        output_path=restored_path,
        password="Test1234!StrongPass",
    )
    restored = load_workbook(restored_path, data_only=False)
    assert restored.active["A1"].comment.text == "联系人：张明远"
    assert restored.active["A1"].comment.author == "合成作者"
    restored.close()
