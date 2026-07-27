# -*- coding: utf-8 -*-
"""新核心切片在律师运行路径中不得尝试联网。"""

import socket

from src.review import (
    DocumentBlock,
    EntityGroup,
    EntityOccurrence,
    ReviewAction,
    ReviewSession,
    SourceLocation,
    apply_location_replacements,
    restore_location_replacements,
)
from src.txt_workflow import export_reviewed_txt, load_txt_document


def test_review_replace_restore_slice_makes_no_network_connection(monkeypatch):
    def reject_network(*args, **kwargs):
        raise AssertionError("律师运行路径发生了网络连接尝试")

    monkeypatch.setattr(socket.socket, "connect", reject_network)
    block = DocumentBlock("b1", "txt", "txt/body", "联系人：测试甲")
    item = EntityOccurrence(
        "o1",
        "测试甲",
        "PERSON",
        SourceLocation("txt", "b1", "txt/body", 4, 7),
    )
    session = ReviewSession([block], [item])
    session.decide(ReviewAction.CONFIRM, ["o1"])
    group = EntityGroup(
        "g1",
        "PERSON",
        "当事人A",
        "[[LDMP_PERSON_1234ABCD]]",
        ("o1",),
    )

    masked = apply_location_replacements(session.blocks, session.occurrences, [group])

    assert restore_location_replacements(masked.blocks, masked.mapping) == (block,)


def test_txt_export_v2_mapping_makes_no_network_connection(monkeypatch, tmp_path):
    def reject_network(*args, **kwargs):
        raise AssertionError("律师运行路径发生了网络连接尝试")

    monkeypatch.setattr(socket.socket, "connect", reject_network)
    source = tmp_path / "offline.txt"
    output = tmp_path / "offline-masked.txt"
    mapping = tmp_path / "offline.ldmp"
    source.write_text("联系人：测试甲", encoding="utf-8")
    block = load_txt_document(source).block
    item = EntityOccurrence(
        "o1",
        "测试甲",
        "PERSON",
        SourceLocation("txt", block.id, block.path, 4, 7),
    )
    session = ReviewSession([block], [item])
    session.decide(ReviewAction.CONFIRM, ["o1"])
    group = EntityGroup(
        "g1",
        "PERSON",
        "当事人A",
        "[[LDMP_PERSON_1234ABCD]]",
        ("o1",),
    )

    result = export_reviewed_txt(
        source_path=source,
        output_path=output,
        mapping_path=mapping,
        session=session,
        groups=[group],
        password="Correct-Horse-2026!",
    )

    assert result.output_path == output
