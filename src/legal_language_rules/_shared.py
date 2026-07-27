# -*- coding: utf-8 -*-
"""语言规则共用的精确字段边界工具。"""

from __future__ import annotations

import re

from ..entity import RecognizedEntity


def labeled_line_pattern(labels) -> re.Pattern:
    label_expr = "|".join(
        re.escape(label) for label in sorted(labels, key=len, reverse=True)
    )
    return re.compile(
        rf"(?:^|[；;])\s*(?:{label_expr})\s*[:：]\s*"
        rf"(?P<value>[^\r\n；;]+?)\s*(?=[；;]|$)",
        re.MULTILINE | re.IGNORECASE,
    )


def labeled_entities(text, pattern, category, validator=lambda _value: True):
    entities = []
    for match in pattern.finditer(text):
        raw = match.group("value")
        value = raw.strip().rstrip("，,。;").rstrip()
        if not value or not validator(value):
            continue
        leading = len(raw) - len(raw.lstrip())
        start = match.start("value") + leading
        entities.append(RecognizedEntity(
            text=value,
            start=start,
            end=start + len(value),
            category=category,
        ))
    return entities


def digit_count(value: str) -> int:
    return sum(char.isdigit() for char in value)
