"""No model download needed for deterministic substitution and its inverse."""
import pytest

from src.engines import redact
from src.engines.types import DetectedSpan, DetectionReport


def test_existing_alias_reserved_and_distinct_surface_forms_kept(monkeypatch):
    text = "公司1〔C01〕 / Alpha Beta Alpha"
    spans = tuple(DetectedSpan(text[a:b], a, b, "COMPANY", ("rule",), canonical="same")
                  for a, b in ((text.index("Alpha"), text.index("Alpha") + 5),
                               (text.index("Beta"), text.index("Beta") + 4),
                               (text.rindex("Alpha"), text.rindex("Alpha") + 5)))
    monkeypatch.setattr(redact, "detect_entities", lambda *a, **k: DetectionReport("non_llm", spans))
    result = redact.redact_text(text, engine="non_llm")
    first, second, third = result.replacements
    assert first == third and first != second and "公司1〔C01〕" not in result.replacements
    assert redact.restore_text(result.redacted_text, result.mapping) == text
    assert redact.restore_text("翻译 " + result.redacted_text, result.mapping) == "翻译 " + text
    for invalid in (first + result.redacted_text, first + third + second, first + second):
        with pytest.raises(ValueError, match="^invalid_text_recovery$"):
            redact.restore_text(invalid, result.mapping)


def test_legacy_ambiguity_rejected_and_inserted_original_never_rescanned():
    a, b = "邮箱1〔E01〕", "邮箱2〔E02〕"
    row = {"alias": a, "original": b}
    other = {"alias": b, "original": "PrivateCanary"}
    mapping = {"schema": "text-mapping-v1", "groups": [row, other]}
    assert redact.restore_text(a + b, mapping) == b + "PrivateCanary"
    mapping["groups"][1] = dict(other, alias=a)
    with pytest.raises(ValueError, match="^invalid_text_recovery$"):
        redact.restore_text(a + a, mapping)


@pytest.mark.parametrize("malformed", [None, {}, {"groups": "x"}, {"groups": [[]]},
                                      {"groups": [{"alias": "", "original": "x"}]}])
def test_text_restore_rejects_malformed_groups(malformed):
    with pytest.raises(ValueError, match="^invalid_text_recovery$"):
        redact.restore_text("PrivateCanary", malformed)
