# -*- coding: utf-8 -*-
"""TXT 生产化核心链路的公开文件接口测试。"""

import pytest
from types import SimpleNamespace

from src.review import (
    EntityGroup,
    EntityOccurrence,
    ReviewAction,
    ReviewSession,
    ReplacementMode,
    SourceLocation,
    locate_exact,
)
from src.txt_workflow import (
    ResidualRiskError,
    TxtWorkflowStatus,
    export_reviewed_txt,
    load_txt_document,
    restore_reviewed_txt,
)


def confirmed_single_item_session(source_path):
    document = load_txt_document(source_path)
    block = document.block
    item = EntityOccurrence(
        id="person",
        text="测试甲",
        category="PERSON",
        location=SourceLocation("txt", block.id, block.path, 4, 7),
    )
    session = ReviewSession([block], [item])
    session.decide(ReviewAction.CONFIRM, ["person"])
    group = EntityGroup(
        "group-person",
        "PERSON",
        "当事人A",
        "[[LDMP_PERSON_1234ABCD]]",
        ("person",),
    )
    return session, [group]


def test_reviewed_txt_exports_v2_mapping_and_restores_exactly(tmp_path):
    original = (
        "公司A为普通原文。样例机构与样例机构签约；"
        "담당자：김하늘；Project Alpha 被保留。\n"
        "東京法務株式会社参与。"
    )
    source_path = tmp_path / "模拟合同.txt"
    output_path = tmp_path / "模拟合同_脱敏.txt"
    mapping_path = tmp_path / "独立保管.ldmp"
    restored_path = tmp_path / "模拟合同_还原.txt"
    source_path.write_text(original, encoding="utf-8-sig")

    document = load_txt_document(source_path)
    block = document.block
    person_start = original.index("김하늘")
    project_start = original.index("Alpha")
    person = EntityOccurrence(
        id="person-ko",
        text="김하늘",
        category="PERSON",
        location=SourceLocation(
            "txt", block.id, block.path, person_start, person_start + 3
        ),
        sources=("ner:ko",),
        languages=("ko",),
    )
    project = EntityOccurrence(
        id="project-en",
        text="Alpha",
        category="PROJECT",
        location=SourceLocation(
            "txt", block.id, block.path, project_start, project_start + 5
        ),
        sources=("lexicon",),
        languages=("en",),
    )
    session = ReviewSession([block], [person, project])
    session.decide(ReviewAction.CONFIRM, ["person-ko"])
    session.decide(ReviewAction.REJECT, ["project-en"])
    organization_matches = locate_exact([block], "样例机构")
    session.add_manual(
        category="ORGANIZATION",
        locations=[organization_matches[1]],
        occurrence_ids=["organization-second"],
    )
    groups = [
        EntityGroup(
            "group-person",
            "PERSON",
            "当事人A",
            "[[LDMP_PERSON_1111AAAA]]",
            ("person-ko",),
        ),
        EntityGroup(
            "group-organization",
            "ORGANIZATION",
            "机构A",
            "[[LDMP_ORGANIZATION_2222BBBB]]",
            ("organization-second",),
        ),
    ]

    result = export_reviewed_txt(
        source_path=source_path,
        output_path=output_path,
        mapping_path=mapping_path,
        session=session,
        groups=groups,
        password="Correct-Horse-2026!",
    )

    assert result.status is TxtWorkflowStatus.SAFE_TO_UPLOAD
    assert result.token_count == 2
    assert output_path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert output_path.read_text(encoding="utf-8-sig") == (
        "公司A为普通原文。样例机构与[[LDMP_ORGANIZATION_2222BBBB]]签约；"
        "담당자：[[LDMP_PERSON_1111AAAA]]；Project Alpha 被保留。\n"
        "東京法務株式会社参与。"
    )
    assert mapping_path.read_bytes()[:5] == b"LDMP\x02"
    assert "김하늘".encode("utf-8") not in mapping_path.read_bytes()

    restore_reviewed_txt(
        masked_path=output_path,
        mapping_path=mapping_path,
        output_path=restored_path,
        password="Correct-Horse-2026!",
    )

    assert restored_path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert restored_path.read_text(encoding="utf-8-sig") == original


def test_txt_marker_alias_exports_v3_and_restores_strictly(tmp_path):
    source_path = tmp_path / "source.txt"
    masked_path = tmp_path / "masked.txt"
    mapping_path = tmp_path / "mapping.enc"
    restored_path = tmp_path / "restored.txt"
    source_path.write_text("联系人：测试甲", encoding="utf-8")
    session, _ = confirmed_single_item_session(source_path)
    group = EntityGroup(
        "group-person",
        "PERSON",
        "张三",
        "[[LDMP_PERSON_1234ABCD]]",
        ("person",),
        replacement_mode=ReplacementMode.MARKED_ALIAS,
        marker="P01",
    )

    export_reviewed_txt(
        source_path=source_path,
        output_path=masked_path,
        mapping_path=mapping_path,
        session=session,
        groups=[group],
        password="1",
    )
    result = restore_reviewed_txt(
        masked_path=masked_path,
        mapping_path=mapping_path,
        output_path=restored_path,
        password="1",
    )

    assert masked_path.read_text(encoding="utf-8") == "联系人：张三〔P01〕"
    assert mapping_path.read_bytes().startswith(b"LDMP\x03")
    assert result.status is TxtWorkflowStatus.RESTORED_VERIFIED
    assert restored_path.read_text(encoding="utf-8") == "联系人：测试甲"


def test_txt_natural_alias_restores_with_explicit_risk_status(tmp_path):
    source_path = tmp_path / "source.txt"
    masked_path = tmp_path / "masked.txt"
    mapping_path = tmp_path / "mapping.enc"
    restored_path = tmp_path / "restored.txt"
    source_path.write_text("联系人：测试甲", encoding="utf-8")
    session, _ = confirmed_single_item_session(source_path)
    group = EntityGroup(
        "group-person",
        "PERSON",
        "张三",
        "[[LDMP_PERSON_1234ABCD]]",
        ("person",),
        replacement_mode=ReplacementMode.NATURAL_ALIAS,
    )

    export_reviewed_txt(
        source_path=source_path,
        output_path=masked_path,
        mapping_path=mapping_path,
        session=session,
        groups=[group],
        password="1",
    )
    result = restore_reviewed_txt(
        masked_path=masked_path,
        mapping_path=mapping_path,
        output_path=restored_path,
        password="1",
    )

    assert masked_path.read_text(encoding="utf-8") == "联系人：张三"
    assert result.status is TxtWorkflowStatus.RESTORED_WITH_RISK
    assert result.diagnostics[0].actual_count == 1
    assert restored_path.read_text(encoding="utf-8") == "联系人：测试甲"


def test_natural_alias_source_gate_reconciles_generated_context_hits(tmp_path):
    source_path = tmp_path / "source.txt"
    source_path.write_text("联系人：测试甲，附注", encoding="utf-8")
    session, _ = confirmed_single_item_session(source_path)
    group = EntityGroup(
        "group-person", "PERSON", "张三", "[[LDMP_PERSON_1234ABCD]]",
        ("person",), replacement_mode=ReplacementMode.NATURAL_ALIAS,
    )
    contained_output = tmp_path / "contained.txt"
    contained_mapping = tmp_path / "contained.enc"

    def contained_scanner(text):
        if "测试甲" in text:
            return (
                SimpleNamespace(
                    start=4, end=7, category="PERSON", text="测试甲"
                ),
            )
        return (
            SimpleNamespace(start=4, end=6, category="PERSON", text="张三"),
        )

    export_reviewed_txt(
        source_path=source_path,
        output_path=contained_output,
        mapping_path=contained_mapping,
        session=session,
        groups=[group],
        password="1",
        residual_scanner=contained_scanner,
    )
    assert contained_output.exists()

    def overlap_scanner(text):
        if "测试甲" in text:
            return (
                SimpleNamespace(
                    start=4, end=7, category="PERSON", text="测试甲"
                ),
            )
        return (
            SimpleNamespace(
                start=4, end=8, category="PERSON", text="张三，附"
            ),
        )

    overlap_output = tmp_path / "overlap.txt"
    export_reviewed_txt(
        source_path=source_path,
        output_path=overlap_output,
        mapping_path=tmp_path / "overlap.enc",
        session=session,
        groups=[group],
        password="1",
        residual_scanner=overlap_scanner,
    )
    assert overlap_output.exists()


def test_natural_alias_export_reconciles_synthetic_cross_span_entities(tmp_path):
    source_text = "Amount: SECRET_A; Copyright: SECRET_B; Contact: SECRET_C."
    source_path = tmp_path / "source.txt"
    source_path.write_text(source_text, encoding="utf-8")
    block = load_txt_document(source_path).block

    specs = (
        ("amount", "SECRET_A", "MONEY", "Amount001", "M01"),
        (
            "copyright",
            "SECRET_B",
            "SOFTWARE_COPYRIGHT_NAME",
            "Copyright001",
            "S01",
        ),
        ("person", "SECRET_C", "PERSON", "Alice", "P01"),
    )
    occurrences = []
    groups = []
    for occurrence_id, original, category, alias, marker in specs:
        start = source_text.index(original)
        occurrences.append(
            EntityOccurrence(
                occurrence_id,
                original,
                category,
                SourceLocation(
                    "txt", block.id, block.path, start, start + len(original)
                ),
            )
        )
        groups.append(
            EntityGroup(
                f"group-{occurrence_id}",
                category,
                alias,
                f"[[LDMP_{category}_1234{len(groups):04d}]]",
                (occurrence_id,),
                ReplacementMode.NATURAL_ALIAS,
            )
        )

    session = ReviewSession([block], occurrences)
    session.decide(ReviewAction.CONFIRM, [item.id for item in occurrences])

    def scanner(text):
        if "SECRET_A" in text:
            return tuple(
                SimpleNamespace(
                    start=text.index(original),
                    end=text.index(original) + len(original),
                    category=category,
                    text=original,
                )
                for _, original, category, _, _ in specs
            )
        first = "Amount: Amount001; Copyright: Copyright001"
        second = "Copyright001; Contact: Alice"
        return (
            SimpleNamespace(
                start=text.index(first),
                end=text.index(first) + len(first),
                category="COMPANY",
                text=first,
            ),
            SimpleNamespace(
                start=text.index(second),
                end=text.index(second) + len(second),
                category="SOFTWARE_COPYRIGHT_NAME",
                text=second,
            ),
        )

    result = export_reviewed_txt(
        source_path=source_path,
        output_path=tmp_path / "masked.txt",
        mapping_path=tmp_path / "masked.ldmp",
        session=session,
        groups=groups,
        password="1",
        residual_scanner=scanner,
    )

    assert result.status is TxtWorkflowStatus.SAFE_TO_UPLOAD


def test_natural_alias_source_gate_blocks_unreviewed_source_hit(tmp_path):
    source_text = "Contact: SECRET_A; Leak: SECRET_B"
    source_path = tmp_path / "source.txt"
    source_path.write_text(source_text, encoding="utf-8")
    block = load_txt_document(source_path).block
    start = source_text.index("SECRET_A")
    occurrence = EntityOccurrence(
        "person",
        "SECRET_A",
        "PERSON",
        SourceLocation("txt", block.id, block.path, start, start + 8),
    )
    session = ReviewSession([block], [occurrence])
    session.decide(ReviewAction.CONFIRM, [occurrence.id])
    group = EntityGroup(
        "group-person",
        "PERSON",
        "Alice",
        "[[LDMP_PERSON_1234ABCD]]",
        (occurrence.id,),
        ReplacementMode.NATURAL_ALIAS,
    )

    def scanner(text):
        if "SECRET_A" not in text:
            return ()
        return tuple(
            SimpleNamespace(
                start=text.index(value),
                end=text.index(value) + len(value),
                category="PERSON",
                text=value,
            )
            for value in ("SECRET_A", "SECRET_B")
        )

    with pytest.raises(ResidualRiskError) as exc_info:
        export_reviewed_txt(
            source_path=source_path,
            output_path=tmp_path / "masked.txt",
            mapping_path=tmp_path / "masked.ldmp",
            session=session,
            groups=[group],
            password="1",
            residual_scanner=scanner,
        )

    assert [item.text for item in exc_info.value.residuals] == ["SECRET_B"]


def test_natural_alias_output_hit_outside_generated_span_still_blocks(tmp_path):
    source_text = "Contact: SECRET_A; Note: ordinary"
    source_path = tmp_path / "source.txt"
    source_path.write_text(source_text, encoding="utf-8")
    block = load_txt_document(source_path).block
    start = source_text.index("SECRET_A")
    occurrence = EntityOccurrence(
        "person",
        "SECRET_A",
        "PERSON",
        SourceLocation("txt", block.id, block.path, start, start + 8),
    )
    session = ReviewSession([block], [occurrence])
    session.decide(ReviewAction.CONFIRM, [occurrence.id])
    group = EntityGroup(
        "group-person",
        "PERSON",
        "Alice",
        "[[LDMP_PERSON_1234ABCD]]",
        (occurrence.id,),
        ReplacementMode.NATURAL_ALIAS,
    )

    def scanner(text):
        value = "SECRET_A" if "SECRET_A" in text else "ordinary"
        start = text.index(value)
        return (
            SimpleNamespace(
                start=start,
                end=start + len(value),
                category="PERSON",
                text=value,
            ),
        )

    with pytest.raises(ResidualRiskError) as exc_info:
        export_reviewed_txt(
            source_path=source_path,
            output_path=tmp_path / "masked.txt",
            mapping_path=tmp_path / "masked.ldmp",
            session=session,
            groups=[group],
            password="1",
            residual_scanner=scanner,
        )

    assert [item.text for item in exc_info.value.residuals] == ["ordinary"]


def test_residual_scan_still_blocks_real_value_outside_generated_alias(tmp_path):
    source_path = tmp_path / "source.txt"
    source_path.write_text("联系人：测试甲；未复核：泄漏乙", encoding="utf-8")
    session, _ = confirmed_single_item_session(source_path)
    group = EntityGroup(
        "group-person",
        "PERSON",
        "张三",
        "[[LDMP_PERSON_1234ABCD]]",
        ("person",),
        replacement_mode=ReplacementMode.MARKED_ALIAS,
        marker="P01",
    )

    def scanner(text):
        value = "泄漏乙"
        start = text.index(value)
        return (
            SimpleNamespace(
                start=start,
                end=start + len(value),
                category="PERSON",
                text=value,
            ),
        )

    with pytest.raises(ResidualRiskError) as exc_info:
        export_reviewed_txt(
            source_path=source_path,
            output_path=tmp_path / "masked.txt",
            mapping_path=tmp_path / "masked.ldmp",
            session=session,
            groups=[group],
            password="1",
            residual_scanner=scanner,
        )

    assert len(exc_info.value.residuals) == 1
    assert "泄漏乙" in exc_info.value.residuals[0].text


def test_residual_crossing_two_generated_aliases_is_not_silently_ignored(tmp_path):
    source_path = tmp_path / "source.txt"
    source_text = "甲：测试甲；未复核：泄漏乙；乙：测试乙"
    source_path.write_text(source_text, encoding="utf-8")
    block = load_txt_document(source_path).block
    occurrences = []
    for occurrence_id, value in (("left", "测试甲"), ("right", "测试乙")):
        start = source_text.index(value)
        occurrences.append(
            EntityOccurrence(
                occurrence_id,
                value,
                "PERSON",
                SourceLocation(
                    "txt", block.id, block.path, start, start + len(value)
                ),
            )
        )
    session = ReviewSession([block], occurrences)
    session.decide(ReviewAction.CONFIRM, ["left", "right"])
    groups = [
        EntityGroup(
            "left-group",
            "PERSON",
            "张三",
            "[[LDMP_PERSON_1111AAAA]]",
            ("left",),
            ReplacementMode.MARKED_ALIAS,
            "P01",
        ),
        EntityGroup(
            "right-group",
            "PERSON",
            "李四",
            "[[LDMP_PERSON_2222BBBB]]",
            ("right",),
            ReplacementMode.MARKED_ALIAS,
            "P02",
        ),
    ]

    def scanner(text):
        if "P01" in text:
            return (
                SimpleNamespace(
                    start=0,
                    end=len(text),
                    category="PERSON",
                    text=text,
                ),
            )
        value = "泄漏乙"
        start = text.index(value)
        return (
            SimpleNamespace(
                start=start,
                end=start + len(value),
                category="PERSON",
                text=value,
            ),
        )

    with pytest.raises(ResidualRiskError) as exc_info:
        export_reviewed_txt(
            source_path=source_path,
            output_path=tmp_path / "masked.txt",
            mapping_path=tmp_path / "masked.ldmp",
            session=session,
            groups=groups,
            password="1",
            residual_scanner=scanner,
        )

    assert len(exc_info.value.residuals) == 1
    assert "泄漏乙" in exc_info.value.residuals[0].text


def test_legacy_token_composite_does_not_hide_real_residual(tmp_path):
    source_path = tmp_path / "source.txt"
    source_path.write_text("联系人：测试甲；未复核：泄漏乙", encoding="utf-8")
    session, groups = confirmed_single_item_session(source_path)

    def scanner(text):
        return (
            SimpleNamespace(
                start=0,
                end=len(text),
                category="PERSON",
                text=text,
            ),
        )

    with pytest.raises(ResidualRiskError) as exc_info:
        export_reviewed_txt(
            source_path=source_path,
            output_path=tmp_path / "masked.txt",
            mapping_path=tmp_path / "masked.ldmp",
            session=session,
            groups=groups,
            password="1",
            residual_scanner=scanner,
        )

    assert len(exc_info.value.residuals) == 1
    assert "[[LDMP_PERSON_1234ABCD]]" in exc_info.value.residuals[0].text
    assert "泄漏乙" in exc_info.value.residuals[0].text


def test_export_refuses_to_overwrite_existing_output_or_mapping(tmp_path):
    source_path = tmp_path / "source.txt"
    output_path = tmp_path / "existing-output.txt"
    mapping_path = tmp_path / "existing-mapping.ldmp"
    source_path.write_text("联系人：测试甲", encoding="utf-8")
    output_path.write_bytes(b"keep-output")
    mapping_path.write_bytes(b"keep-mapping")
    session, groups = confirmed_single_item_session(source_path)

    with pytest.raises(FileExistsError, match="已存在"):
        export_reviewed_txt(
            source_path=source_path,
            output_path=output_path,
            mapping_path=mapping_path,
            session=session,
            groups=groups,
            password="Correct-Horse-2026!",
        )

    assert output_path.read_bytes() == b"keep-output"
    assert mapping_path.read_bytes() == b"keep-mapping"


def test_txt_export_rejects_a_different_output_format(tmp_path):
    source_path = tmp_path / "source.txt"
    output_path = tmp_path / "masked.docx"
    mapping_path = tmp_path / "masked.enc"
    source_path.write_text("联系人：测试甲", encoding="utf-8")
    session, groups = confirmed_single_item_session(source_path)

    with pytest.raises(ValueError, match="TXT 输出路径必须使用 .txt"):
        export_reviewed_txt(
            source_path=source_path,
            output_path=output_path,
            mapping_path=mapping_path,
            session=session,
            groups=groups,
            password="Correct-Horse-2026!",
        )

    assert not output_path.exists()
    assert not mapping_path.exists()


def test_txt_slice_rejects_one_token_bound_to_different_original_values(tmp_path):
    source_path = tmp_path / "aliases.txt"
    output_path = tmp_path / "aliases-masked.txt"
    mapping_path = tmp_path / "aliases.ldmp"
    source_path.write_text("测试甲 / Test A", encoding="utf-8")
    block = load_txt_document(source_path).block
    left = EntityOccurrence(
        "left",
        "测试甲",
        "PERSON",
        SourceLocation("txt", block.id, block.path, 0, 3),
    )
    right = EntityOccurrence(
        "right",
        "Test A",
        "PERSON",
        SourceLocation("txt", block.id, block.path, 6, 12),
    )
    session = ReviewSession([block], [left, right])
    session.decide(ReviewAction.CONFIRM, ["left", "right"])
    group = EntityGroup(
        "same-person",
        "PERSON",
        "当事人A",
        "[[LDMP_PERSON_ABCD1234]]",
        ("left", "right"),
    )

    with pytest.raises(ValueError, match="不同原文"):
        export_reviewed_txt(
            source_path=source_path,
            output_path=output_path,
            mapping_path=mapping_path,
            session=session,
            groups=[group],
            password="Correct-Horse-2026!",
        )

    assert not output_path.exists()
    assert not mapping_path.exists()


def test_export_with_pending_review_creates_no_artifacts(tmp_path):
    source_path = tmp_path / "pending.txt"
    output_path = tmp_path / "pending-masked.txt"
    mapping_path = tmp_path / "pending.ldmp"
    source_path.write_text("联系人：测试甲", encoding="utf-8")
    block = load_txt_document(source_path).block
    pending = EntityOccurrence(
        "pending-person",
        "测试甲",
        "PERSON",
        SourceLocation("txt", block.id, block.path, 4, 7),
    )
    session = ReviewSession([block], [pending])
    group = EntityGroup(
        "group-person",
        "PERSON",
        "当事人A",
        "[[LDMP_PERSON_1234ABCD]]",
        ("pending-person",),
    )

    with pytest.raises(ValueError, match="复核尚未完成"):
        export_reviewed_txt(
            source_path=source_path,
            output_path=output_path,
            mapping_path=mapping_path,
            session=session,
            groups=[group],
            password="Correct-Horse-2026!",
        )

    assert not output_path.exists()
    assert not mapping_path.exists()


def test_source_change_after_review_creates_no_artifacts(tmp_path):
    source_path = tmp_path / "changed.txt"
    output_path = tmp_path / "changed-masked.txt"
    mapping_path = tmp_path / "changed.ldmp"
    source_path.write_text("联系人：测试甲", encoding="utf-8")
    session, groups = confirmed_single_item_session(source_path)
    source_path.write_text("联系人：测试乙", encoding="utf-8")

    with pytest.raises(ValueError, match="源文件已变化"):
        export_reviewed_txt(
            source_path=source_path,
            output_path=output_path,
            mapping_path=mapping_path,
            session=session,
            groups=groups,
            password="Correct-Horse-2026!",
        )

    assert not output_path.exists()
    assert not mapping_path.exists()


def test_restore_rejects_wrong_password_or_modified_token_without_output(tmp_path):
    source_path = tmp_path / "restore-source.txt"
    masked_path = tmp_path / "restore-masked.txt"
    mapping_path = tmp_path / "restore.ldmp"
    source_path.write_text("联系人：测试甲", encoding="utf-8")
    session, groups = confirmed_single_item_session(source_path)
    export_reviewed_txt(
        source_path=source_path,
        output_path=masked_path,
        mapping_path=mapping_path,
        session=session,
        groups=groups,
        password="Correct-Horse-2026!",
    )

    wrong_password_output = tmp_path / "wrong-password.txt"
    with pytest.raises(ValueError, match="密码错误，或文件已被篡改"):
        restore_reviewed_txt(
            masked_path=masked_path,
            mapping_path=mapping_path,
            output_path=wrong_password_output,
            password="Wrong-Password-2026!",
        )
    assert not wrong_password_output.exists()

    masked_path.write_text(
        masked_path.read_text(encoding="utf-8").replace(
            "[[LDMP_PERSON_1234ABCD]]",
            "[[LDMP_PERSON_1234ABC]]",
        ),
        encoding="utf-8",
    )
    modified_token_output = tmp_path / "modified-token.txt"
    with pytest.raises(ValueError, match="残缺或被修改"):
        restore_reviewed_txt(
            masked_path=masked_path,
            mapping_path=mapping_path,
            output_path=modified_token_output,
            password="Correct-Horse-2026!",
        )
    assert not modified_token_output.exists()
