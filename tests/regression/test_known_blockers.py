# -*- coding: utf-8 -*-
"""Milestone 0 锁定、但尚未由本垂直切片接管的既有 P0 缺陷。"""

import pytest

from src.desensitizer import apply_replacements, restore
from src.entity import RecognizedEntity
from src.recognizers import recognize


def test_address_boundary_must_stop_before_next_phone_label():
    text = "通讯地址：样例市测试区演示路8号 电话：19900000000；"
    actual = {
        (entity.category, entity.text, entity.start, entity.end)
        for entity in recognize(text)
    }
    address = "样例市测试区演示路8号"
    address_start = text.index(address)
    phone = "19900000000"
    phone_start = text.index(phone)

    assert (
        "ADDRESS",
        address,
        address_start,
        address_start + len(address),
    ) in actual
    assert ("PHONE", phone, phone_start, phone_start + len(phone)) in actual


def test_legacy_restore_must_not_replace_natural_alias_text():
    with pytest.warns(UserWarning, match="自然语言别名"):
        assert restore("公司A与公司A签约", {"公司A": "样例机构"}) == "公司A与公司A签约"


def test_legacy_apply_replacements_must_reject_overlapping_ranges():
    text = "北京星河公司"
    entities = [
        RecognizedEntity(
            text="星河公司",
            start=2,
            end=6,
            category="COMPANY",
            replacement="公司B",
        ),
        RecognizedEntity(
            text="北京星河公司",
            start=0,
            end=6,
            category="COMPANY",
            replacement="公司A",
        ),
    ]
    with pytest.raises(ValueError, match="重叠"):
        apply_replacements(text, entities)


def test_legacy_apply_replacements_allows_adjacent_and_ignores_unselected_ranges():
    text = "测试甲测试乙"
    entities = [
        RecognizedEntity("测试甲", 0, 3, "PERSON", "[[LDMP_PERSON_11111111]]"),
        RecognizedEntity("测试乙", 3, 6, "PERSON", "[[LDMP_PERSON_22222222]]"),
        RecognizedEntity("试甲测", 1, 4, "PERSON", "[[LDMP_PERSON_33333333]]", confirmed=False),
    ]

    assert apply_replacements(text, entities) == (
        "[[LDMP_PERSON_11111111]][[LDMP_PERSON_22222222]]"
    )
