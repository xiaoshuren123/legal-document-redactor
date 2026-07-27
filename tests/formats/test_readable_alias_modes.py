# -*- coding: utf-8 -*-

import pytest

from src.review import (
    DocumentBlock,
    EntityGroup,
    EntityOccurrence,
    OccurrenceStatus,
    ReplacementMode,
    SourceLocation,
    apply_location_replacements,
    restore_best_effort_replacements,
    restore_location_replacements,
)


def _confirmed_person(text: str = "联系人：赵小芳"):
    block = DocumentBlock("txt-body", "txt", "txt/body", text)
    start = text.index("赵小芳")
    occurrence = EntityOccurrence(
        id="person-1",
        text="赵小芳",
        category="PERSON",
        location=SourceLocation("txt", "txt-body", "txt/body", start, start + 3),
        status=OccurrenceStatus.CONFIRMED,
    )
    return block, occurrence


def test_marker_alias_is_written_as_readable_name_plus_stable_marker_and_strictly_restored():
    block, occurrence = _confirmed_person()
    group = EntityGroup(
        id="group-1",
        category="PERSON",
        display_alias="张三",
        internal_token="[[LDMP_PERSON_A1B2C3D4]]",
        occurrence_ids=(occurrence.id,),
        replacement_mode=ReplacementMode.MARKED_ALIAS,
        marker="P01",
    )

    replacement = apply_location_replacements((block,), (occurrence,), (group,))

    assert replacement.blocks[0].text == "联系人：张三〔P01〕"
    assert replacement.mapping.schema_version == 3
    assert restore_location_replacements(replacement.blocks, replacement.mapping) == (block,)


def test_natural_alias_is_readable_and_restore_is_explicitly_best_effort():
    block, occurrence = _confirmed_person()
    group = EntityGroup(
        id="group-1",
        category="PERSON",
        display_alias="张三",
        internal_token="[[LDMP_PERSON_A1B2C3D4]]",
        occurrence_ids=(occurrence.id,),
        replacement_mode=ReplacementMode.NATURAL_ALIAS,
    )
    replacement = apply_location_replacements((block,), (occurrence,), (group,))

    assert replacement.blocks[0].text == "联系人：张三"
    restored = restore_best_effort_replacements(replacement.blocks, replacement.mapping)
    assert restored.blocks == (block,)
    assert restored.has_risk is True
    assert restored.diagnostics[0].expected_count == 1
    assert restored.diagnostics[0].actual_count == 1


def test_marker_ids_must_be_unique_across_distinct_entities():
    text = "联系人：赵小芳；经办人：钱小强"
    block = DocumentBlock("txt-body", "txt", "txt/body", text)
    occurrences = []
    groups = []
    for index, (name, alias) in enumerate((("赵小芳", "张三"), ("钱小强", "李四")), 1):
        start = text.index(name)
        occurrence = EntityOccurrence(
            id=f"person-{index}",
            text=name,
            category="PERSON",
            location=SourceLocation("txt", "txt-body", "txt/body", start, start + 3),
            status=OccurrenceStatus.CONFIRMED,
        )
        occurrences.append(occurrence)
        groups.append(EntityGroup(
            id=f"group-{index}",
            category="PERSON",
            display_alias=alias,
            internal_token=f"[[LDMP_PERSON_A1B2C3D{index}]]",
            occurrence_ids=(occurrence.id,),
            replacement_mode=ReplacementMode.MARKED_ALIAS,
            marker="P01",
        ))

    with pytest.raises(ValueError, match="标识.*重复"):
        apply_location_replacements((block,), occurrences, groups)


def test_complete_marker_can_move_to_another_block_and_still_restore_strictly():
    source, occurrence = _confirmed_person("赵小芳")
    second = DocumentBlock("txt-note", "txt", "txt/note", "备注：")
    group = EntityGroup(
        id="group-1",
        category="PERSON",
        display_alias="张三",
        internal_token="[[LDMP_PERSON_A1B2C3D4]]",
        occurrence_ids=(occurrence.id,),
        replacement_mode=ReplacementMode.MARKED_ALIAS,
        marker="P01",
    )
    replacement = apply_location_replacements(
        (source, second), (occurrence,), (group,)
    )
    moved = (
        DocumentBlock("txt-body", "txt", "txt/body", ""),
        DocumentBlock("txt-note", "txt", "txt/note", "备注：张三〔P01〕"),
    )

    restored = restore_location_replacements(moved, replacement.mapping)

    assert restored[0].text == ""
    assert restored[1].text == "备注：赵小芳"
