# -*- coding: utf-8 -*-
"""中英日韩样本的 pytest 精确回归基线。"""

import pytest

from src.presidio_engine import detect_language
from src.recognizers import recognize_multi
from tests.samples_multilang import (
    COMPLEX_SAMPLES,
    DETECT_SAMPLES,
    NEGATIVE_SAMPLES,
    SIMPLE_SAMPLES,
    STANDARD_SAMPLES,
)


POSITIVE_SAMPLES = SIMPLE_SAMPLES + STANDARD_SAMPLES + COMPLEX_SAMPLES


def _first_exact_span(text: str, value: str) -> tuple[int, int]:
    start = text.find(value)
    assert start >= 0, f"测试期望值不在样本文本中：{value!r}"
    return start, start + len(value)


@pytest.mark.parametrize(
    "sample_id,language,text,expected,_",
    POSITIVE_SAMPLES,
    ids=[sample[0] for sample in POSITIVE_SAMPLES],
)
def test_positive_samples_have_exact_entity_and_source_span(
    sample_id, language, text, expected, _
):
    actual = {
        (entity.category, entity.text, entity.start, entity.end)
        for entity in recognize_multi(text, language)
    }

    for category, expected_text in expected:
        start, end = _first_exact_span(text, expected_text)
        assert (category, expected_text, start, end) in actual, (
            f"{sample_id} 缺少精确实体："
            f"{(category, expected_text, start, end)!r}；实际为 {sorted(actual)!r}"
        )


@pytest.mark.parametrize(
    "sample_id,language,text,_,should_not_find",
    NEGATIVE_SAMPLES,
    ids=[sample[0] for sample in NEGATIVE_SAMPLES],
)
def test_negative_samples_do_not_capture_forbidden_text(
    sample_id, language, text, _, should_not_find
):
    entities = recognize_multi(text, language)
    false_positives = [
        (entity.category, entity.text, entity.start, entity.end)
        for entity in entities
        for forbidden in should_not_find
        if forbidden in entity.text
    ]
    assert not false_positives, f"{sample_id} 发生误识别：{false_positives!r}"


@pytest.mark.parametrize("text,expected_language", DETECT_SAMPLES)
def test_language_detection_is_exact(text, expected_language):
    assert detect_language(text) == expected_language
