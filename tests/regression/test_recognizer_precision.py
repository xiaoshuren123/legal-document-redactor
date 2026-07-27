# -*- coding: utf-8 -*-
"""规则识别器公开入口的精确边界与窄范围误报回归。"""

import pytest

from src.recognizers import recognize


def _recognized_spans(text: str, category: str):
    return [
        (entity.category, entity.text, entity.start, entity.end)
        for entity in recognize(text, {category})
    ]


def test_person_stops_before_adjacent_id_card_label():
    text = "法定代表人：张三丰身份证号：110101199003156718"
    name = "张三丰"
    start = text.index(name)

    assert _recognized_spans(text, "PERSON") == [
        ("PERSON", name, start, start + len(name)),
    ]


@pytest.mark.parametrize("next_field", ["联系电话", "邮箱", "银行账号"])
def test_person_stops_before_other_adjacent_field_labels(next_field):
    text = f"联系人：赵小芳{next_field}：测试值"
    name = "赵小芳"
    start = text.index(name)

    assert _recognized_spans(text, "PERSON") == [
        ("PERSON", name, start, start + len(name)),
    ]


@pytest.mark.parametrize(
    "label,address",
    [
        ("注册地址", "北京市海淀区中关村大街27号"),
        ("送达地址", "江苏省南京市鼓楼区中山北路281号虹桥中心12楼"),
    ],
)
def test_specific_addresses_remain_recognized_with_exact_boundaries(label, address):
    text = f"{label}：{address}。"
    start = text.index(address)

    assert _recognized_spans(text, "ADDRESS") == [
        ("ADDRESS", address, start, start + len(address)),
    ]


def test_address_and_adjacent_postcode_are_separate_exact_entities():
    text = "通讯地址：北京市海淀区中关村大街27号星河科技大厦A座18层，邮编100080"
    address = "北京市海淀区中关村大街27号星河科技大厦A座18层"
    postcode = "100080"

    assert [
        (entity.category, entity.text, entity.start, entity.end)
        for entity in recognize(text, {"ADDRESS", "ZIP_CODE"})
    ] == [
        ("ADDRESS", address, text.index(address), text.index(address) + len(address)),
        (
            "ZIP_CODE",
            postcode,
            text.index(postcode),
            text.index(postcode) + len(postcode),
        ),
    ]


def test_business_registration_placeholder_is_not_an_address():
    text = "注册地址：根据工商登记信息。"

    assert _recognized_spans(text, "ADDRESS") == []


def test_written_notice_placeholder_is_not_an_address():
    text = "送达地址：以书面通知为准。"

    assert _recognized_spans(text, "ADDRESS") == []


def test_country_level_scope_is_not_a_specific_address():
    text = "地址：中国境内。"

    assert _recognized_spans(text, "ADDRESS") == []
