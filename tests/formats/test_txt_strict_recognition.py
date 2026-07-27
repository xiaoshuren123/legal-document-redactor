# -*- coding: utf-8 -*-
"""TXT 严格单一语言识别到 ReviewSession 的公开接缝。"""

import pytest

from src.entity import RecognizedEntity
from src.strict_recognition import (
    RecognitionBlockedError,
    build_txt_review_session,
    export_strict_reviewed_txt,
    recognize_text_strict,
)
from src.review import EntityGroup, ReplacementMode, ReviewAction
from src.txt_workflow import ResidualRiskError
from src.txt_workflow import export_reviewed_txt


def test_auto_chinese_txt_uses_only_the_resolved_chinese_language(tmp_path):
    text = (
        "运维费用：自2026年6月1日起算，至2027年5月31日，连续12个月运维期间中，"
        "乙方按照每月2,250元的标准向甲方收取运维服务费用，具体涵盖国内外动态代理"
        "IP（地址）费用、日常常规运维人工费用及项目所涉渠道。"
        "功能测试及报告：针对甲方项目是否实现约定的项目目的、系统功能要求及系统是否"
        "正常顺畅运行等问题，乙方应在完成开发工作后进行测试，并向甲方提供运维报告。"
        "双方还应按照主协议约定完成验收、交付、缺陷修复、运行监测、故障响应、资料归档"
        "以及后续服务，全部业务约定和操作说明均以中文为主要语言。\n"
        "This appendix note contains enough Latin letters to activate the old candidate."
    )
    source = tmp_path / "chinese-with-abbreviations.txt"
    source.write_text(text, encoding="utf-8")
    checked = []
    calls = []

    result = build_txt_review_session(
        source,
        model_healthcheck=lambda languages: checked.append(tuple(languages)),
        ner_provider=lambda _text, language: calls.append(language) or [],
    )

    assert result.languages == ("zh",)
    assert checked == [("zh",)]
    assert calls == []


def test_strict_text_entry_rejects_multiple_languages():
    with pytest.raises(ValueError, match="只能使用一种文档语言"):
        recognize_text_strict(
            "联系人：测试甲。Representative: John Example.",
            ("zh", "en"),
            model_healthcheck=lambda _languages: None,
            ner_provider=lambda _text, _language: [],
        )


def test_mixed_txt_auto_resolves_one_language_and_runs_only_that_model(tmp_path):
    text = (
        "联系人：测试甲；John Example；"
        "契約当事者：東京サンプル株式会社は本契約に同意する；"
        "계약당사자：김테스트는본계약에동의한다；"
        "qa@example.test"
    )
    source = tmp_path / "mixed.txt"
    source.write_text(text, encoding="utf-8")
    calls = []
    checked = []

    def healthcheck(languages):
        checked.append(tuple(languages))

    def provider(provider_text, language):
        calls.append(language)
        values = {
            "en": ("John Example", "PERSON"),
            "ja": ("東京サンプル株式会社", "COMPANY"),
            "ko": ("김테스트", "PERSON"),
        }
        if language not in values:
            return []
        value, category = values[language]
        start = provider_text.index(value)
        return [RecognizedEntity(value, start, start + len(value), category)]

    result = build_txt_review_session(
        source,
        model_healthcheck=healthcheck,
        ner_provider=provider,
    )

    assert result.languages == ("ja",)
    assert checked == [("ja",)]
    assert calls == ["ja"]
    assert ("東京サンプル株式会社", "COMPANY") in {
        (item.text, item.category) for item in result.session.occurrences
    }


def test_model_failure_blocks_without_exposing_source_text(tmp_path):
    source = tmp_path / "blocked.txt"
    source.write_text("联系人：测试甲", encoding="utf-8")

    def failed_healthcheck(languages):
        raise RuntimeError("model load failed")

    with pytest.raises(RecognitionBlockedError) as exc_info:
        build_txt_review_session(source, model_healthcheck=failed_healthcheck)

    assert str(exc_info.value) == "本地识别模型不可用，已阻断处理。"
    assert "测试甲" not in str(exc_info.value)


def test_strict_export_rescans_and_blocks_new_residual_candidate(tmp_path):
    source = tmp_path / "residual.txt"
    output = tmp_path / "residual-masked.txt"
    mapping = tmp_path / "residual.ldmp"
    # 本用例显式选择英文，以验证同一英文模型完成初次识别和导出复扫。
    text = "联系人：测试甲 Contact：John；隐藏项：泄漏值 residual value here"
    source.write_text(text, encoding="utf-8")

    def healthcheck(languages):
        return None

    def provider(text, language):
        if "[[LDMP_" not in text:
            return []
        residual = "residual value"
        start = text.index(residual)
        return [
            RecognizedEntity(residual, start, start + len(residual), "CUSTOM")
        ]

    review = build_txt_review_session(
        source,
        selected_languages=("en",),
        model_healthcheck=healthcheck,
        ner_provider=provider,
    )
    person = next(item for item in review.session.occurrences if item.text == "测试甲")
    review.session.decide(ReviewAction.CONFIRM, [person.id])
    group = EntityGroup(
        "person-group",
        "PERSON",
        "当事人A",
        "[[LDMP_PERSON_1234ABCD]]",
        (person.id,),
    )

    with pytest.raises(ResidualRiskError, match="残留复扫发现未复核候选") as exc_info:
        export_strict_reviewed_txt(
            review,
            source_path=source,
            output_path=output,
            mapping_path=mapping,
            groups=[group],
            password="Correct-Horse-2026!",
            model_healthcheck=healthcheck,
            ner_provider=provider,
        )

    assert tuple(item.text for item in exc_info.value.residuals) == ("residual value",)
    assert not output.exists()
    assert not mapping.exists()


def test_strict_export_succeeds_when_rescan_has_no_unreviewed_candidate(tmp_path):
    source = tmp_path / "clean.txt"
    output = tmp_path / "clean-masked.txt"
    mapping = tmp_path / "clean.ldmp"
    source.write_text("联系人：测试甲", encoding="utf-8")

    review = build_txt_review_session(
        source,
        model_healthcheck=lambda languages: None,
        ner_provider=lambda text, language: [],
    )
    person = next(item for item in review.session.occurrences if item.text == "测试甲")
    review.session.decide(ReviewAction.CONFIRM, [person.id])
    group = EntityGroup(
        "person-group",
        "PERSON",
        "当事人A",
        "[[LDMP_PERSON_1234ABCD]]",
        (person.id,),
    )

    result = export_strict_reviewed_txt(
        review,
        source_path=source,
        output_path=output,
        mapping_path=mapping,
        groups=[group],
        password="Correct-Horse-2026!",
        model_healthcheck=lambda languages: None,
        ner_provider=lambda text, language: [],
    )

    assert result.output_path == output
    assert output.exists()
    assert mapping.exists()


def test_strict_export_ignores_chinese_only_false_positive_from_english_ner(tmp_path):
    """英文模型在替换后漂移时，不得用纯中文标题阻断导出。"""
    source = tmp_path / "cross-script-false-positive.txt"
    output = tmp_path / "cross-script-false-positive-masked.txt"
    mapping = tmp_path / "cross-script-false-positive.ldmp"
    heading = "费用与支付"
    text = (
        "联系人：测试甲\n\n"
        "第四章 费用与支付\n\n"
        "This bilingual agreement contains sufficient English letters "
        "for local entity recognition."
    )
    source.write_text(text, encoding="utf-8")

    def provider(provider_text, language):
        assert language == "en"
        if "〔P01〕" in provider_text:
            start = provider_text.index(heading)
            return [RecognizedEntity(heading, start, start + len(heading), "PERSON")]
        false_address = "第四章"
        start = provider_text.index(false_address)
        return [
            RecognizedEntity(
                false_address,
                start,
                start + len(false_address),
                "ADDRESS",
            )
        ]

    review = build_txt_review_session(
        source,
        model_healthcheck=lambda languages: None,
        ner_provider=provider,
    )
    person = next(item for item in review.session.occurrences if item.text == "测试甲")
    review.session.decide(ReviewAction.CONFIRM, [person.id])
    rejected = [item.id for item in review.session.occurrences if item.id != person.id]
    if rejected:
        review.session.decide(ReviewAction.REJECT, rejected)
    group = EntityGroup(
        "person-group",
        "PERSON",
        "张三",
        "[[LDMP_PERSON_1234ABCD]]",
        (person.id,),
        ReplacementMode.MARKED_ALIAS,
        "P01",
    )

    result = export_strict_reviewed_txt(
        review,
        source_path=source,
        output_path=output,
        mapping_path=mapping,
        groups=[group],
        password="1",
        model_healthcheck=lambda languages: None,
        ner_provider=provider,
    )

    assert result.output_path == output
    assert heading in output.read_text(encoding="utf-8")
    assert mapping.exists()


def test_english_ner_cannot_turn_chinese_contract_headings_into_people():
    headings = (
        "费用与支付",
        "违约责任",
        "争议解决",
        "保密义务",
        "知识产权",
        "合同期限",
        "通知与送达",
        "适用法律",
        "签署与生效",
    )
    english_name = "John Example"
    text = (
        "\n".join(headings)
        + "\n联 系 人：赵小芳\n"
        + "English representative John Example confirms this bilingual agreement."
    )

    def provider(provider_text, language):
        assert language == "en"
        entities = []
        for heading in headings:
            start = provider_text.index(heading)
            entities.append(
                RecognizedEntity(heading, start, start + len(heading), "PERSON")
            )
        start = provider_text.index(english_name)
        entities.append(
            RecognizedEntity(
                english_name,
                start,
                start + len(english_name),
                "PERSON",
            )
        )
        return entities

    result = recognize_text_strict(
        text,
        ("en",),
        model_healthcheck=lambda languages: None,
        ner_provider=provider,
    )
    people = {item.text for item in result if item.category == "PERSON"}

    assert "赵小芳" in people
    assert english_name in people
    assert people.isdisjoint(headings)


def test_english_ner_keeps_mixed_script_entity_with_latin_identity():
    person = "John王"
    text = f"Representative: {person} confirms this bilingual agreement."

    def provider(provider_text, language):
        assert language == "en"
        start = provider_text.index(person)
        return [
            RecognizedEntity(person, start, start + len(person), "PERSON")
        ]

    result = recognize_text_strict(
        text,
        ("en",),
        model_healthcheck=lambda languages: None,
        ner_provider=provider,
    )

    assert ("PERSON", person) in {
        (item.category, item.text) for item in result
    }


def test_english_ner_keeps_short_mixed_entity_with_one_latin_letter():
    company = "A智能法律服务平台"

    result = recognize_text_strict(
        company,
        ("en",),
        model_healthcheck=lambda languages: None,
        ner_provider=lambda text, language: [
            RecognizedEntity(company, 0, len(company), "ORGANIZATION")
        ],
    )

    assert ("ORGANIZATION", company) in {
        (item.category, item.text) for item in result
    }


def test_english_ner_rejects_composite_whose_only_latin_is_generated_marker():
    text = "负责人（签字）：李四〔P13〕"
    false_positive = "负责人（签字）：李四〔P13"

    def provider(provider_text, language):
        assert language == "en"
        return [
            RecognizedEntity(
                false_positive,
                0,
                len(false_positive),
                "PERSON",
            )
        ]

    result = recognize_text_strict(
        text,
        ("en",),
        model_healthcheck=lambda languages: None,
        ner_provider=provider,
    )

    assert ("PERSON", false_positive) not in {
        (item.category, item.text) for item in result
    }


def test_english_ner_rejects_cjk_paragraph_with_incidental_rmb():
    false_positive = (
        "本合同由甲方、乙方共同签订，双方应遵循诚实信用原则，"
        "合同金额为壹佰万元〔M01〕，双方按照约定全面履行付款、交付、"
        "验收及保密义务。任何一方违反约定，"
        "均应承担继续履行、采取补救措施或者赔偿损失等责任；"
        "本条所涉结算金额均以人民币计价（RMB）"
    )
    assert len(false_positive) > 80

    def provider(provider_text, language):
        assert language == "en"
        assert provider_text == false_positive
        return [
            RecognizedEntity(
                false_positive,
                0,
                len(false_positive),
                "PERSON",
            )
        ]

    result = recognize_text_strict(
        false_positive,
        ("en",),
        model_healthcheck=lambda languages: None,
        ner_provider=provider,
    )

    assert ("PERSON", false_positive) not in {
        (item.category, item.text) for item in result
    }


def test_strict_export_ignores_scanner_hit_inside_generated_token(tmp_path):
    source = tmp_path / "token-hit.txt"
    output = tmp_path / "token-hit-masked.txt"
    mapping = tmp_path / "token-hit.ldmp"
    source.write_text("联系人：测试甲", encoding="utf-8")
    review = build_txt_review_session(
        source,
        model_healthcheck=lambda languages: None,
        ner_provider=lambda text, language: [],
    )
    person = next(item for item in review.session.occurrences if item.text == "测试甲")
    review.session.decide(ReviewAction.CONFIRM, [person.id])
    token = "[[LDMP_PERSON_1234ABCD]]"
    group = EntityGroup("g1", "PERSON", "当事人A", token, (person.id,))

    def scanner(text):
        start = text.index("PERSON_1234ABCD")
        return [RecognizedEntity("PERSON_1234ABCD", start, start + 15, "CONTRACT_NO")]

    result = export_reviewed_txt(
        source_path=source,
        output_path=output,
        mapping_path=mapping,
        session=review.session,
        groups=[group],
        password="1",
        residual_scanner=scanner,
    )
    assert result.output_path == output
