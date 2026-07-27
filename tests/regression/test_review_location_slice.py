# -*- coding: utf-8 -*-
"""Milestone 1 最小垂直切片的公开行为回归测试。"""

from dataclasses import replace

import pytest

from src.entity import RecognizedEntity
from src.review import (
    DocumentBlock,
    EntityGroup,
    EntityOccurrence,
    OccurrenceStatus,
    ReviewAction,
    ReviewSession,
    SourceLocation,
    apply_location_replacements,
    generate_internal_token,
    locate_exact,
    restore_location_replacements,
)


def location(block: DocumentBlock, value: str, occurrence: int = 0) -> SourceLocation:
    start = -1
    cursor = 0
    for _ in range(occurrence + 1):
        start = block.text.index(value, cursor)
        cursor = start + len(value)
    return SourceLocation(
        format=block.format,
        block_id=block.id,
        path=block.path,
        start=start,
        end=start + len(value),
    )


def occurrence(
    occurrence_id: str,
    block: DocumentBlock,
    value: str,
    *,
    category: str = "ORGANIZATION",
    index: int = 0,
) -> EntityOccurrence:
    return EntityOccurrence(
        id=occurrence_id,
        text=value,
        category=category,
        location=location(block, value, index),
        sources=("rule:TEST",),
        languages=("zh",),
    )


def test_source_location_uses_exact_unicode_offsets_and_rejects_invalid_ranges():
    block = DocumentBlock(
        id="b1",
        format="txt",
        path="txt/body",
        text="甲方 Alpha：東京法務株式会社；담당자 김하늘",
    )

    ja = location(block, "東京法務株式会社")
    ko = location(block, "김하늘")

    assert block.slice(ja) == "東京法務株式会社"
    assert block.slice(ko) == "김하늘"
    with pytest.raises(ValueError, match="位置区间"):
        SourceLocation("txt", "b1", "txt/body", 9, 3)
    with pytest.raises(ValueError, match="不属于"):
        block.slice(replace(ja, block_id="other"))


def test_review_records_confirm_reject_and_selected_manual_occurrences_only():
    block = DocumentBlock(
        id="b1",
        format="txt",
        path="txt/body",
        text="星河公司、星河公司与星河公司签署协议。联系人：김하늘。",
    )
    auto_company = occurrence("auto-company", block, "星河公司")
    auto_person = occurrence(
        "auto-person", block, "김하늘", category="PERSON"
    )
    session = ReviewSession([block], [auto_company, auto_person])

    confirm = session.decide(ReviewAction.CONFIRM, ["auto-company"])
    reject = session.decide(ReviewAction.REJECT, ["auto-person"])
    matches = locate_exact([block], "星河公司")
    manual = session.add_manual(
        category="ORGANIZATION",
        locations=[matches[1], matches[2]],
        occurrence_ids=["manual-2", "manual-3"],
    )

    assert confirm.action is ReviewAction.CONFIRM
    assert reject.action is ReviewAction.REJECT
    assert session.get("auto-company").status is OccurrenceStatus.CONFIRMED
    assert session.get("auto-person").status is OccurrenceStatus.REJECTED
    assert [(item.id, item.text, item.origin, item.location.start) for item in manual] == [
        ("manual-2", "星河公司", "manual", matches[1].start),
        ("manual-3", "星河公司", "manual", matches[2].start),
    ]
    assert all(item.status is OccurrenceStatus.CONFIRMED for item in manual)
    assert session.decisions[-1].action is ReviewAction.ADD_MANUAL


def test_position_replacement_changes_only_confirmed_occurrences_not_same_value_or_alias():
    block = DocumentBlock(
        id="b1",
        format="txt",
        path="txt/body",
        text="公司A与星河公司签约；星河公司另行担保；公司A保留。",
    )
    first = occurrence("company-1", block, "星河公司", index=0)
    second = occurrence("company-2", block, "星河公司", index=1)
    session = ReviewSession([block], [first, second])
    session.decide(ReviewAction.CONFIRM, ["company-1"])
    session.decide(ReviewAction.REJECT, ["company-2"])
    token = "[[LDMP_ORGANIZATION_1A2B3C4D]]"
    group = EntityGroup(
        id="g1",
        category="ORGANIZATION",
        display_alias="机构A",
        internal_token=token,
        occurrence_ids=("company-1",),
    )

    result = apply_location_replacements(session.blocks, session.occurrences, [group])

    assert result.blocks[0].text == (
        "公司A与[[LDMP_ORGANIZATION_1A2B3C4D]]签约；"
        "星河公司另行担保；公司A保留。"
    )
    assert result.blocks[0].text.count(token) == 1
    assert result.blocks[0].text.count("公司A") == 2
    assert result.blocks[0].text.count("星河公司") == 1
    assert restore_location_replacements(result.blocks, result.mapping) == (block,)


def test_internal_tokens_are_unique_and_never_reuse_natural_source_text(monkeypatch):
    generated = iter(["aaaaaaaa", "bbbbbbbb", "cccccccc"])
    monkeypatch.setattr("src.review.secrets.token_hex", lambda _: next(generated))
    source = "原文已自然包含 [[LDMP_PERSON_AAAAAAAA]]，不得复用。"
    used: set[str] = set()

    first = generate_internal_token("PERSON", source, used)
    used.add(first)
    second = generate_internal_token("PERSON", source, used)

    assert first == "[[LDMP_PERSON_BBBBBBBB]]"
    assert second == "[[LDMP_PERSON_CCCCCCCC]]"
    assert first != second


def test_multilingual_round_trip_is_exact_and_strict_restore_rejects_unknown_or_broken_tokens():
    block1 = DocumentBlock(
        id="p1",
        format="txt",
        path="txt/p1",
        text="甲方 Alpha Legal 与 東京法務株式会社签约。",
    )
    block2 = DocumentBlock(
        id="p2",
        format="txt",
        path="txt/p2",
        text="담당자 김하늘；邮箱 qa@example.test。",
    )
    occurrences = [
        occurrence("en-org", block1, "Alpha Legal"),
        occurrence("ja-org", block1, "東京法務株式会社"),
        occurrence("ko-person", block2, "김하늘", category="PERSON"),
        occurrence("email", block2, "qa@example.test", category="CONTACT"),
    ]
    session = ReviewSession([block1, block2], occurrences)
    session.decide(ReviewAction.CONFIRM, [item.id for item in occurrences])
    groups = [
        EntityGroup("g1", "ORGANIZATION", "机构A", "[[LDMP_ORGANIZATION_11111111]]", ("en-org",)),
        EntityGroup("g2", "ORGANIZATION", "机构B", "[[LDMP_ORGANIZATION_22222222]]", ("ja-org",)),
        EntityGroup("g3", "PERSON", "当事人A", "[[LDMP_PERSON_33333333]]", ("ko-person",)),
        EntityGroup("g4", "CONTACT", "联系方式A", "[[LDMP_CONTACT_44444444]]", ("email",)),
    ]

    masked = apply_location_replacements(session.blocks, session.occurrences, groups)
    restored = restore_location_replacements(masked.blocks, masked.mapping)

    assert restored == (block1, block2)

    unknown = replace(
        masked.blocks[0],
        text=masked.blocks[0].text + " [[LDMP_PERSON_DEADBEEF]]",
    )
    with pytest.raises(ValueError, match="未知 Token"):
        restore_location_replacements((unknown, masked.blocks[1]), masked.mapping)

    broken = replace(
        masked.blocks[0],
        text=masked.blocks[0].text.replace(
            "[[LDMP_ORGANIZATION_11111111]]",
            "[[LDMP_ORGANIZATION_1111111]]",
        ),
    )
    with pytest.raises(ValueError, match="残缺或被修改"):
        restore_location_replacements((broken, masked.blocks[1]), masked.mapping)


def test_overlapping_confirmed_occurrences_fail_closed():
    block = DocumentBlock("b1", "txt", "txt/body", "北京星河公司")
    whole = EntityOccurrence(
        "whole",
        "北京星河公司",
        "ORGANIZATION",
        SourceLocation("txt", "b1", "txt/body", 0, 6),
    )
    inner = EntityOccurrence(
        "inner",
        "星河公司",
        "ORGANIZATION",
        SourceLocation("txt", "b1", "txt/body", 2, 6),
    )
    session = ReviewSession([block], [whole, inner])
    session.decide(ReviewAction.CONFIRM, ["whole", "inner"])
    groups = [
        EntityGroup("g1", "ORGANIZATION", "机构A", "[[LDMP_ORGANIZATION_AAAAAAAA]]", ("whole",)),
        EntityGroup("g2", "ORGANIZATION", "机构B", "[[LDMP_ORGANIZATION_BBBBBBBB]]", ("inner",)),
    ]

    with pytest.raises(ValueError, match="重叠"):
        apply_location_replacements(session.blocks, session.occurrences, groups)


def test_duplicate_group_tokens_fail_closed():
    block = DocumentBlock("b1", "txt", "txt/body", "样例甲与样例乙")
    left = occurrence("left", block, "样例甲", category="PERSON")
    right = occurrence("right", block, "样例乙", category="PERSON")
    session = ReviewSession([block], [left, right])
    session.decide(ReviewAction.CONFIRM, ["left", "right"])
    duplicate = "[[LDMP_PERSON_ABCD1234]]"
    groups = [
        EntityGroup("g1", "PERSON", "当事人A", duplicate, ("left",)),
        EntityGroup("g2", "PERSON", "当事人B", duplicate, ("right",)),
    ]

    with pytest.raises(ValueError, match="重复 Token"):
        apply_location_replacements(session.blocks, session.occurrences, groups)


def test_failed_batch_review_or_manual_addition_leaves_session_unchanged():
    block = DocumentBlock("b1", "txt", "txt/body", "样例甲与样例乙")
    left = occurrence("left", block, "样例甲", category="PERSON")
    session = ReviewSession([block], [left])

    with pytest.raises(ValueError, match="不存在 occurrence"):
        session.decide(ReviewAction.CONFIRM, ["left", "missing"])
    assert session.get("left").status is OccurrenceStatus.PENDING
    assert session.decisions == ()

    invalid = replace(location(block, "样例乙"), block_id="missing-block")
    with pytest.raises(ValueError, match="未知 block"):
        session.add_manual(
            category="PERSON",
            locations=[location(block, "样例乙"), invalid],
            occurrence_ids=["manual-valid", "manual-invalid"],
        )
    assert tuple(item.id for item in session.occurrences) == ("left",)
    assert session.decisions == ()


def test_review_session_is_complete_only_after_every_candidate_has_a_final_decision():
    block = DocumentBlock("body", "txt", "txt/body", "张明远")
    candidate = EntityOccurrence(
        id="person",
        text="张明远",
        category="PERSON",
        location=SourceLocation("txt", "body", "txt/body", 0, 3),
    )
    session = ReviewSession([block], [candidate])

    assert session.is_review_complete is False

    session.decide(ReviewAction.CONFIRM, ["person"])

    assert session.is_review_complete is True


def test_review_decision_can_be_undone_and_redone():
    block = DocumentBlock("body", "txt", "txt/body", "张明远")
    candidate = EntityOccurrence(
        id="person",
        text="张明远",
        category="PERSON",
        location=SourceLocation("txt", "body", "txt/body", 0, 3),
    )
    session = ReviewSession([block], [candidate])

    session.decide(ReviewAction.CONFIRM, ["person"])
    session.undo()
    assert session.get("person").status is OccurrenceStatus.PENDING

    session.redo()
    assert session.get("person").status is OccurrenceStatus.CONFIRMED


def test_manual_addition_can_be_undone_and_redone():
    block = DocumentBlock("body", "txt", "txt/body", "秘密项目")
    session = ReviewSession([block])
    location = SourceLocation("txt", "body", "txt/body", 0, 4)

    session.add_manual(
        category="CUSTOM_CONFIDENTIAL",
        locations=[location],
        occurrence_ids=["manual-project"],
    )
    session.undo()
    assert session.occurrences == ()

    session.redo()
    assert session.get("manual-project").text == "秘密项目"


def test_category_change_is_one_undoable_review_action():
    block = DocumentBlock("body", "txt", "txt/body", "华星公司")
    candidate = EntityOccurrence(
        id="candidate",
        text="华星公司",
        category="ADDRESS",
        location=SourceLocation("txt", "body", "txt/body", 0, 4),
    )
    session = ReviewSession([block], [candidate])

    session.change_category("candidate", "COMPANY")
    assert session.get("candidate").category == "COMPANY"
    assert session.get("candidate").status is OccurrenceStatus.CONFIRMED

    session.undo()
    assert session.get("candidate").category == "ADDRESS"
    assert session.get("candidate").status is OccurrenceStatus.PENDING

    session.redo()
    assert session.get("candidate").category == "COMPANY"


def test_boundary_adjustment_is_one_undoable_review_action():
    block = DocumentBlock("body", "txt", "txt/body", "张三丰身份证号")
    candidate = EntityOccurrence(
        id="candidate",
        text="张三丰身",
        category="PERSON",
        location=SourceLocation("txt", "body", "txt/body", 0, 4),
    )
    session = ReviewSession([block], [candidate])
    corrected = SourceLocation("txt", "body", "txt/body", 0, 3)

    session.adjust_boundary("candidate", corrected)
    assert session.get("candidate").text == "张三丰"
    assert session.get("candidate").location == corrected
    assert session.get("candidate").status is OccurrenceStatus.CONFIRMED

    session.undo()
    assert session.get("candidate").text == "张三丰身"

    session.redo()
    assert session.get("candidate").text == "张三丰"


def test_zero_candidate_session_requires_explicit_human_completion():
    block = DocumentBlock("body", "txt", "txt/body", "普通公开文本")
    session = ReviewSession([block])

    assert session.is_review_complete is False

    session.confirm_no_candidates()

    assert session.is_review_complete is True


def test_rescan_adds_only_new_candidates_as_pending():
    text = "联系人张明远，电话13800138000"
    block = DocumentBlock("body", "txt", "txt/body", text)
    person = EntityOccurrence(
        id="person",
        text="张明远",
        category="PERSON",
        location=SourceLocation("txt", "body", "txt/body", 3, 6),
        status=OccurrenceStatus.CONFIRMED,
    )
    phone = EntityOccurrence(
        id="rescan-phone",
        text="13800138000",
        category="PHONE",
        location=SourceLocation("txt", "body", "txt/body", 9, 20),
        status=OccurrenceStatus.CONFIRMED,
    )
    session = ReviewSession([block], [person])

    added = session.merge_rescan_candidates([person, phone])

    assert tuple(item.id for item in added) == ("rescan-phone",)
    assert session.get("rescan-phone").status is OccurrenceStatus.PENDING
    assert session.is_review_complete is False


def test_rescan_preserves_overlapping_candidates_as_conflict():
    block = DocumentBlock("body", "txt", "txt/body", "华星公司")
    company = EntityOccurrence(
        id="company",
        text="华星公司",
        category="COMPANY",
        location=SourceLocation("txt", "body", "txt/body", 0, 4),
        status=OccurrenceStatus.CONFIRMED,
    )
    address = EntityOccurrence(
        id="address",
        text="华星公司",
        category="ADDRESS",
        location=SourceLocation("txt", "body", "txt/body", 0, 4),
    )
    session = ReviewSession([block], [company])

    session.merge_rescan_candidates([address])

    assert session.get("company").status is OccurrenceStatus.CONFLICT
    assert session.get("address").status is OccurrenceStatus.CONFLICT


def test_residual_text_is_mapped_back_to_exact_source_locations():
    block = DocumentBlock("body", "txt", "txt/body", "公开段；泄漏值；再次泄漏值")
    session = ReviewSession([block])
    residual = RecognizedEntity("泄漏值", 0, 3, "CUSTOM")

    added = session.merge_residual_matches([residual])

    assert tuple(item.location.start for item in added) == (4, 10)
    assert all(item.status is OccurrenceStatus.PENDING for item in added)
