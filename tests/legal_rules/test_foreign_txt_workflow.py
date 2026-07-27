# -*- coding: utf-8 -*-

import pytest

from src.review import (
    EntityGroup,
    EntityOccurrence,
    ReplacementMode,
    ReviewAction,
    ReviewSession,
    SourceLocation,
)
from src.strict_recognition import recognize_effective_text_strict
from src.txt_workflow import TxtWorkflowStatus, export_reviewed_txt, load_txt_document


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        (ReplacementMode.NATURAL_ALIAS, "Authorized Representative: Alex Brown"),
        (ReplacementMode.MARKED_ALIAS, "Authorized Representative: Alex Brown〔P01〕"),
    ],
)
def test_foreign_alias_export_uses_same_rules_without_false_residual_block(
    tmp_path, mode, expected
):
    source_text = "Authorized Representative: John Smith"
    source_path = tmp_path / "english.txt"
    output_path = tmp_path / "english-masked.txt"
    mapping_path = tmp_path / "english-masked.映射表.enc"
    source_path.write_text(source_text, encoding="utf-8")
    block = load_txt_document(source_path).block
    start = source_text.index("John Smith")
    occurrence = EntityOccurrence(
        id="person-en",
        text="John Smith",
        category="PERSON",
        location=SourceLocation(
            "txt", block.id, block.path, start, start + len("John Smith")
        ),
        sources=("rule:en-legal",),
        languages=("en",),
    )
    session = ReviewSession([block], [occurrence])
    session.decide(ReviewAction.CONFIRM, [occurrence.id])
    group = EntityGroup(
        "group-person",
        "PERSON",
        "Alex Brown",
        "[[LDMP_PERSON_1234ABCD]]",
        (occurrence.id,),
        replacement_mode=mode,
        marker="P01" if mode is ReplacementMode.MARKED_ALIAS else "",
    )

    scanner = lambda text: recognize_effective_text_strict(
        text,
        "en",
        model_healthcheck=lambda _languages: None,
        ner_provider=lambda _text, _language: [],
    )
    result = export_reviewed_txt(
        source_path=source_path,
        output_path=output_path,
        mapping_path=mapping_path,
        session=session,
        groups=[group],
        password="1",
        residual_scanner=scanner,
    )

    assert result.status is TxtWorkflowStatus.SAFE_TO_UPLOAD
    assert output_path.read_text(encoding="utf-8-sig") == expected
