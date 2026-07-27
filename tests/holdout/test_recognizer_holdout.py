# -*- coding: utf-8 -*-
"""识别器防过拟合留出集；预期不得按实现输出改写。"""

import pytest

from src.recognizers import recognize


def _spans(text: str, category: str):
    return [
        (entity.category, entity.text, entity.start, entity.end)
        for entity in recognize(text, {category})
    ]


@pytest.mark.parametrize("name", ["张三", "李四光", "欧阳娜娜"])
@pytest.mark.parametrize(
    "field_label",
    ["护照号", "联系传真", "纳税人识别号", "电子邮箱", "送达地址"],
)
@pytest.mark.parametrize("separator", ["", " ", "\t"])
def test_person_span_is_invariant_across_names_fields_and_spacing(
    name, field_label, separator
):
    text = f"法定代表人：{name}{separator}{field_label}：测试值"
    start = text.index(name)

    assert _spans(text, "PERSON") == [
        ("PERSON", name, start, start + len(name)),
    ]


@pytest.mark.parametrize(
    "value",
    [
        "以登记机关最终记载为准",
        "另行书面告知",
        "待双方确认",
        "境内指定地点",
        "参见营业执照登记事项",
    ],
)
def test_address_references_without_concrete_location_are_not_sensitive(value):
    text = f"注册地址：{value}。"

    assert _spans(text, "ADDRESS") == []


@pytest.mark.parametrize(
    "value",
    [
        "根据登记资料记载北京市朝阳区建国路88号",
        "中国境内上海市浦东新区世纪大道100号",
        "华东地区上海市徐汇区桂平路391号",
        "双方另行书面约定北京市海淀区中关村大街27号",
    ],
)
def test_similar_wording_with_concrete_location_remains_sensitive(value):
    text = f"注册地址：{value}。"
    start = text.index(value)

    assert _spans(text, "ADDRESS") == [
        ("ADDRESS", value, start, start + len(value)),
    ]
