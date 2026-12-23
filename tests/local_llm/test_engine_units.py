# -*- coding: utf-8 -*-
"""Unit tests for Track B structured extraction helpers. No real model required."""

from src.local_llm.adapter import HttpChatModel, LocalLLMAdapter, ScriptedModel, AdapterInfo
from src.local_llm.chunking import chunk_text
from src.local_llm.coreference import canonical_map, find_alias_links
from src.local_llm.en_roles import EN_ROLE_TRIGGERS, recognize_english_roles
from src.local_llm.extra_rules import recognize_extra_identifiers
from src.local_llm.extractor import extract_entities
from src.local_llm.grounding import ground_mentions, verify_offsets
from src.local_llm.schema import SchemaError, parse_entities
from src.hybrid_recognition import fuse_entities
from src.dictionaries import DictionarySet
import pytest


def test_chunk_text_preserves_offsets_and_overlap():
    text = "甲方：" + ("北京星河科技有限公司。" * 80)
    chunks = chunk_text(text, size=120, overlap=20)
    assert chunks
    rebuilt = []
    for chunk in chunks:
        assert text[chunk.start:chunk.end] == chunk.text
        rebuilt.append(chunk.text)
    assert chunks[0].start == 0
    assert chunks[-1].end == len(text)
    if len(chunks) > 1:
        assert chunks[1].start < chunks[0].end


def test_schema_parses_fenced_json_and_aliases():
    raw = """```json
    {"entities":[{"text":"张三","category":"人名"},{"text":"Acme Ltd.","type":"COMPANY"}]}
    ```"""
    parsed = parse_entities(raw)
    assert {item["text"] for item in parsed} == {"张三", "Acme Ltd."}
    assert {item["category"] for item in parsed} == {"PERSON", "COMPANY"}


def test_schema_rejects_non_json():
    with pytest.raises(SchemaError):
        parse_entities("the defendant is Zhang San")


def test_grounding_drops_hallucinated_spans():
    source = "法定代表人：张明远"
    grounded = ground_mentions(
        source,
        [{"text": "张明远", "category": "PERSON"}, {"text": "李四", "category": "PERSON"}],
    )
    assert [item.text for item in grounded] == ["张明远"]
    verified = verify_offsets(source, grounded)
    assert source[verified[0].start:verified[0].end] == "张明远"


def test_extractor_retries_invalid_json_then_grounds():
    model = ScriptedModel([
        "not json",
        '{"entities":[{"text":"上海浩远科技集团股份有限公司","category":"COMPANY"}]}',
    ])
    adapter = LocalLLMAdapter(model, AdapterInfo("scripted", model.name))
    result = extract_entities("甲方：上海浩远科技集团股份有限公司", adapter=adapter, chunk_size=200, overlap=20)
    assert result.retries >= 1
    assert result.entities[0].text == "上海浩远科技集团股份有限公司"
    assert result.entities[0].start >= 0


def test_alias_coreference_zh_and_en():
    text = "北京星河科技有限公司（以下简称‘星河科技’）与 Acme Holdings Ltd. (\"Acme\") 签约。"
    links = find_alias_links(text)
    aliases = {link.alias for link in links}
    assert "星河科技" in aliases
    assert "Acme" in aliases
    mapping = canonical_map(text)
    assert mapping["星河科技"] == "北京星河科技有限公司"


def test_english_role_triggers_cover_court_and_contract_roles():
    assert len(set(EN_ROLE_TRIGGERS)) >= 40
    text = "Plaintiff: Alice Chen\nDefendant: Northwind Traders LLC\nBuyer: Contoso Limited"
    hits = recognize_english_roles(text)
    values = {item.text for item in hits}
    assert "Alice Chen" in values
    assert "Northwind Traders LLC" in values
    assert "Contoso Limited" in values


def test_extra_rules_find_ssn_passport_and_chinese_case_number():
    text = "SSN 123-45-6789; Passport No. E12345678; 案号（2024）京01民终123号"
    hits = recognize_extra_identifiers(text)
    cats = {(item.category, item.text) for item in hits}
    assert ("ID_CARD", "123-45-6789") in cats
    assert ("PASSPORT", "E12345678") in cats
    assert any(item.category == "CASE_NO" and "民终123号" in item.text for item in hits)


def test_http_adapter_rejects_non_localhost():
    with pytest.raises(ValueError, match="127.0.0.1"):
        HttpChatModel("https://api.openai.com", "gpt-4")


def test_hybrid_fusion_keeps_rule_ids_and_llm_names():
    text = "法定代表人：张明远，身份证号：110101198506153214。北京星河科技有限公司（以下简称‘星河科技’）。"
    model = ScriptedModel(default='{"entities":[{"text":"张明远","category":"PERSON"},{"text":"星河科技","category":"COMPANY"}]}')
    adapter = LocalLLMAdapter(model, AdapterInfo("scripted", model.name))
    result = fuse_entities(text, use_llm=True, adapter=adapter)
    values = {hit.entity.text for hit in result.hits}
    assert "110101198506153214" in values
    assert "张明远" in values
    assert "星河科技" in values
    provenances = {source for hit in result.hits for source in hit.provenance}
    assert any(item.startswith("rule:") for item in provenances)
    assert "local-llm" in provenances


def test_whitelist_and_blacklist():
    text = "公开法院：北京市第一中级人民法院。内部代号：夜莺计划。"
    dictionaries = DictionarySet(whitelist={"北京市第一中级人民法院"}, blacklist={"夜莺计划"})
    result = fuse_entities(text, use_llm=False, dictionaries=dictionaries)
    values = {hit.entity.text for hit in result.hits}
    assert "北京市第一中级人民法院" not in values
    assert "夜莺计划" in values
