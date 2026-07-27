# -*- coding: utf-8 -*-
"""语言检测公开接口的轻量 pytest 回归。"""

import pytest

from src.presidio_engine import detect_language


@pytest.mark.parametrize(
    "text,expected",
    [
        ("中文句子应检测为中文", "zh"),
        ("English text should be detected as English", "en"),
        ("日本語の文章として検出される", "ja"),
        ("한국어 문장으로 감지됩니다", "ko"),
    ],
)
def test_detect_language(text, expected):
    assert detect_language(text) == expected
