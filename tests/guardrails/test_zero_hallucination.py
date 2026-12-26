# -*- coding: utf-8 -*-

from src.engines.redact import redact_text, restore_text
from src.guardrails.coreference import verify_alias_link
from src.guardrails.grounding import ground_quote
from src.guardrails.mutation import verify_no_unrelated_mutation
from src.guardrails.negative import is_protected_span, normalize_span_boundaries
from src.guardrails.pipeline import apply_guardrails
from src.engines.types import DetectedSpan
from src.local_llm.adapter import AdapterInfo, LocalLLMAdapter, ScriptedModel
from src.local_llm.extractor import extract_entities
from src.local_llm.schema import SchemaError, parse_entities
import pytest


def test_h1_drops_invented_quotes():
    source = "法定代表人：张明"
    result = ground_quote(source, "李四")
    assert result.accepted is False
    model = ScriptedModel(default='{"entities":[{"quote":"李四","category":"PERSON"},{"quote":"张明","category":"PERSON"}]}')
    adapter = LocalLLMAdapter(model, AdapterInfo("scripted", model.name))
    extracted = extract_entities(source, adapter=adapter, chunk_size=200, overlap=20)
    assert [item.text for item in extracted.entities] == ["张明"]
    assert extracted.rejected_hallucinations


def test_h1_uses_context_when_quote_repeats():
    source = "甲方联系人张伟。乙方联系人张伟。"
    result = ground_quote(source, "张伟", context_left="乙方联系人", context_right="。")
    assert result.accepted
    assert source[result.start:result.end] == "张伟"
    assert result.start == source.rfind("张伟")


def test_schema_rejects_free_form_rewrite():
    with pytest.raises(SchemaError):
        parse_entities('{"redacted_text":"当事人1签署了合同"}')


def test_h2_detects_unrelated_mutation():
    source = "甲方北京星河科技有限公司签署"
    redacted = "甲方公司1〔C01〕签署"
    ok = verify_no_unrelated_mutation(source, redacted, [(2, 12)], ["公司1〔C01〕"])
    assert ok.ok
    bad = verify_no_unrelated_mutation(source, "甲方公司1〔C01〕签订", [(2, 12)], ["公司1〔C01〕"])
    assert not bad.ok


def test_h3_protects_statutes_roles_and_boilerplate():
    assert is_protected_span("《民法典》")
    assert is_protected_span("法定代表人")
    assert is_protected_span("Plaintiff")
    assert is_protected_span("Force Majeure")
    assert is_protected_span("Confidential Information")
    source = "在北京市海淀区办公"
    start = source.find("在北京市")
    normalized = normalize_span_boundaries(source, start, start + len("在北京市"))
    assert normalized[2] == "北京市"


def test_h5_does_not_merge_distinct_people():
    text = "证人：张伟。证人：张明。"
    decision = verify_alias_link(text, "张伟", "张明", category="PERSON")
    assert decision.accepted is False
    linked = verify_alias_link(
        "北京星河科技有限公司（以下简称“星河科技”）",
        "北京星河科技有限公司",
        "星河科技",
        category="COMPANY",
    )
    assert linked.accepted


def test_guardrail_pipeline_and_text_restore_roundtrip():
    text = "法定代表人：张明远。根据《中华人民共和国民法典》处理。邮箱 zhang@example.com。"
    spans = [
        DetectedSpan("张明远", text.find("张明远"), text.find("张明远") + 3, "PERSON", ("rule",)),
        DetectedSpan("《中华人民共和国民法典》", text.find("《"), text.find("》") + 1, "COMPANY", ("local_llm",)),
        DetectedSpan("zhang@example.com", text.find("zhang@example.com"), text.find("zhang@example.com") + len("zhang@example.com"), "EMAIL", ("rule",)),
        DetectedSpan("不存在的人名", 0, 2, "PERSON", ("local_llm",)),
    ]
    report = apply_guardrails(text, spans)
    values = {item.text for item in report.accepted}
    assert "张明远" in values
    assert "zhang@example.com" in values
    assert "《中华人民共和国民法典》" not in values
    result = redact_text(text, engine="non_llm", require_models=False)
    assert result.mutation_ok
    restored = restore_text(result.redacted_text, result.mapping)
    assert restored == text
    assert "张明远" not in result.redacted_text
