# -*- coding: utf-8 -*-
"""识别器泛化能力的 development 回归。"""

import pytest

from src.recognizers import recognize


def _spans(text: str, category: str):
    return [
        (entity.category, entity.text, entity.start, entity.end)
        for entity in recognize(text, {category})
    ]


def test_person_boundary_generalizes_to_adjacent_passport_label():
    text = "法定代表人：张明远护照号码：E12345678"
    name = "张明远"
    start = text.index(name)

    assert _spans(text, "PERSON") == [
        ("PERSON", name, start, start + len(name)),
    ]


def test_person_boundary_generalizes_to_short_passport_label():
    text = "法定代表人：李四光护照号：E12345678"
    name = "李四光"
    start = text.index(name)

    assert _spans(text, "PERSON") == [
        ("PERSON", name, start, start + len(name)),
    ]


def test_person_boundary_generalizes_to_adjacent_fax_label():
    text = "联系人：赵小芳传真号码：010-87654321"
    name = "赵小芳"
    start = text.index(name)

    assert _spans(text, "PERSON") == [
        ("PERSON", name, start, start + len(name)),
    ]


def test_person_boundary_generalizes_to_contact_fax_label():
    text = "联系人：赵小芳联系传真：010-87654321"
    name = "赵小芳"
    start = text.index(name)

    assert _spans(text, "PERSON") == [
        ("PERSON", name, start, start + len(name)),
    ]


@pytest.mark.parametrize("name", ["张三", "欧阳娜娜"])
def test_adjacent_field_boundary_preserves_two_and_four_character_names(name):
    text = f"法定代表人：{name}护照号码：E12345678"
    start = text.index(name)

    assert _spans(text, "PERSON") == [
        ("PERSON", name, start, start + len(name)),
    ]


def test_registration_wording_with_concrete_street_address_remains_sensitive():
    address = "根据工商登记信息为北京市朝阳区建国路88号"
    text = f"注册地址：{address}。"
    start = text.index(address)

    assert _spans(text, "ADDRESS") == [
        ("ADDRESS", address, start, start + len(address)),
    ]


def test_registration_record_reference_without_location_is_not_an_address():
    text = "注册地址：依据登记资料记载。"

    assert _spans(text, "ADDRESS") == []


def test_registration_authority_reference_without_location_is_not_an_address():
    text = "注册地址：以登记机关最终记载为准。"

    assert _spans(text, "ADDRESS") == []


def test_pending_confirmation_without_location_is_not_an_address():
    text = "注册地址：待双方确认。"

    assert _spans(text, "ADDRESS") == []


def test_designated_domestic_place_without_location_is_not_an_address():
    text = "注册地址：境内指定地点。"

    assert _spans(text, "ADDRESS") == []


def test_business_license_reference_without_location_is_not_an_address():
    text = "注册地址：参见营业执照登记事项。"

    assert _spans(text, "ADDRESS") == []


def test_future_written_agreement_without_location_is_not_an_address():
    text = "送达地址：双方另行书面约定。"

    assert _spans(text, "ADDRESS") == []


def test_broad_region_without_location_is_not_a_specific_address():
    text = "地址：华北区域。"

    assert _spans(text, "ADDRESS") == []


def test_id_shaped_ordinary_number_is_suppressed_unless_an_id_label_is_present():
    value = "210101202403156718"
    ordinary_text = f"样本编号：{value}（合法格式，但在此作为普通数字测试）"
    assert _spans(ordinary_text, "ID_CARD") == []
    assert _spans(ordinary_text, "USCC") == []
    assert _spans(ordinary_text, "BANK_CARD") == []

    labeled_text = f"身份证号：{value}（普通数字测试备注）"
    start = labeled_text.index(value)
    assert _spans(labeled_text, "ID_CARD") == [
        ("ID_CARD", value, start, start + len(value)),
    ]

    bank_labeled_text = f"银行账号：{value}（普通数字测试备注）"
    bank_start = bank_labeled_text.index(value)
    assert _spans(bank_labeled_text, "BANK_CARD") == [
        ("BANK_CARD", value, bank_start, bank_start + len(value)),
    ]


def test_address_status_and_attachment_references_need_a_concrete_location():
    assert _spans("经营地址：正在变更中。", "ADDRESS") == []
    assert _spans("联系地址：详见附件。", "ADDRESS") == []

    concrete_values = [
        "正在变更中的北京市朝阳区建国路88号",
        "详见附件所载北京市海淀区中关村大街27号",
    ]
    for value in concrete_values:
        text = f"经营地址：{value}。"
        start = text.index(value)
        assert _spans(text, "ADDRESS") == [
            ("ADDRESS", value, start, start + len(value)),
        ]


def test_explanatory_road_name_sentence_is_not_a_structured_address():
    explanatory = "中山路是很多城市的常见路名"
    assert _spans(explanatory, "ADDRESS") == []

    concrete = "北京市海淀区中山路88号"
    assert _spans(concrete, "ADDRESS") == [
        ("ADDRESS", concrete, 0, len(concrete)),
    ]
