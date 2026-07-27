# -*- coding: utf-8 -*-
"""修复完成后的独立确认集；本文件不参与规则调整。"""

import pytest

from src.recognizers import recognize


def _spans(text: str, category: str):
    return [
        (entity.category, entity.text, entity.start, entity.end)
        for entity in recognize(text, {category})
    ]


@pytest.mark.parametrize(
    "role,name,field_label,separator",
    [
        ("负责人", "王五", "护照号", ""),
        ("委托代理人", "陈思远", "联系传真", ""),
        ("签署人", "司马相如", "公民身份号码", ""),
        ("联系人", "李雷", "邮政编码", "\t"),
        ("经办人", "孙丽华", "传真号码", ""),
    ],
)
def test_person_boundaries_generalize_to_new_role_name_field_combinations(
    role, name, field_label, separator
):
    text = f"{role}：{name}{separator}{field_label}：测试值"
    start = text.index(name)

    assert _spans(text, "PERSON") == [
        ("PERSON", name, start, start + len(name)),
    ]


@pytest.mark.parametrize(
    "value",
    [
        "依据登记机关资料",
        "双方另行书面通知",
        "有待后续核实",
        "西南区域",
        "境外约定范围",
        "参见登记资料",
    ],
)
def test_new_non_specific_address_phrasings_are_rejected(value):
    text = f"注册地址：{value}。"

    assert _spans(text, "ADDRESS") == []


@pytest.mark.parametrize(
    "value",
    [
        "依据登记机关资料为广东省深圳市南山区科技园路8号",
        "西南区域四川省成都市高新区天府大道1号",
        "境外约定范围日本国東京都千代田区大手町1-1-1",
        "参见登记资料所载浙江省杭州市西湖区文三路398号",
        "待双方确认后迁至北京市朝阳区建国路88号",
    ],
)
def test_new_similar_phrasings_with_concrete_addresses_remain_sensitive(value):
    text = f"注册地址：{value}。"
    start = text.index(value)

    assert _spans(text, "ADDRESS") == [
        ("ADDRESS", value, start, start + len(value)),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "归档序号：210101202403156718（仅作普通数字展示）",
        "测试值：210101202403156718（不是身份证号码）",
    ],
)
def test_new_explicit_ordinary_number_phrasings_do_not_fall_through_categories(text):
    assert _spans(text, "ID_CARD") == []
    assert _spans(text, "USCC") == []
    assert _spans(text, "BANK_CARD") == []


@pytest.mark.parametrize(
    "label,category",
    [
        ("公民身份号码", "ID_CARD"),
        ("统一社会信用代码", "USCC"),
        ("银行账户", "BANK_CARD"),
    ],
)
def test_new_strong_labels_preserve_number_recognition(label, category):
    value = "210101202403156718"
    text = f"{label}：{value}（普通数字字样仅为备注）"
    start = text.index(value)

    assert _spans(text, category) == [
        (category, value, start, start + len(value)),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "办公地址：尚在搬迁中。",
        "送达地址：参见本合同附表。",
        "人民路为当地通用道路名称。",
    ],
)
def test_new_status_reference_and_explanatory_address_phrasings_are_rejected(text):
    assert _spans(text, "ADDRESS") == []


@pytest.mark.parametrize(
    "value",
    [
        "尚在搬迁中的上海市浦东新区世纪大道100号",
        "参见本合同附表所载广东省深圳市南山区科技路9号",
        "江苏省南京市鼓楼区人民路16号",
    ],
)
def test_new_concrete_addresses_near_rejected_phrasings_remain_sensitive(value):
    text = f"办公地址：{value}。"
    start = text.index(value)

    assert _spans(text, "ADDRESS") == [
        ("ADDRESS", value, start, start + len(value)),
    ]


@pytest.mark.parametrize(
    "label,separator,value",
    [
        ("邮政编码", "：", "200233"),
        ("邮编", "为", "518000"),
        ("邮政编码", " ", "100081"),
    ],
)
def test_postcode_recognition_generalizes_to_new_labeled_forms(
    label, separator, value
):
    text = f"{label}{separator}{value}"
    start = text.index(value)

    assert _spans(text, "ZIP_CODE") == [
        ("ZIP_CODE", value, start, start + len(value)),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "案件编号100080",
        "第100080号文件",
        "邮编1000807",
    ],
)
def test_unlabeled_or_overlong_six_digit_values_are_not_postcodes(text):
    assert _spans(text, "ZIP_CODE") == []
