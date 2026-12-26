# -*- coding: utf-8 -*-
"""Unified format round-trip tests using the pluggable engines."""

from src.engines.redact import redact_file, restore_file
from src.workflow_registry import load_document


PASSWORD = "StrongPass1234!"


def test_txt_roundtrip_non_llm_rules(tmp_path):
    source = tmp_path / "contract.txt"
    source.write_text("法定代表人：张明远\n手机号：13800138000\n", encoding="utf-8")
    output = tmp_path / "contract.redacted.txt"
    mapping = tmp_path / "contract.mapping.enc"
    redact_file(source, output, mapping, PASSWORD, engine="non_llm", require_models=False)
    redacted = output.read_text(encoding="utf-8")
    assert "张明远" not in redacted
    restored = tmp_path / "contract.restored.txt"
    restore_file(str(output), str(mapping), str(restored), PASSWORD)
    assert "张明远" in restored.read_text(encoding="utf-8")
    assert load_document(str(source)).block.text.startswith("法定代表人")
