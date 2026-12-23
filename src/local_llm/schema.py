# -*- coding: utf-8 -*-
"""Structured JSON schema enforcement for local-LLM extraction."""

from __future__ import annotations

import json
import re
from typing import Any

from .categories import normalize_category

_JSON_OBJECT = re.compile(r"\{.*\}", re.DOTALL)
_JSON_ARRAY = re.compile(r"\[.*\]", re.DOTALL)


class SchemaError(ValueError):
    """Model output could not be parsed into the extraction schema."""


def extract_json_payload(raw: str) -> Any:
    text = (raw or "").strip()
    if not text:
        raise SchemaError("empty model output")
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text, flags=re.IGNORECASE).strip()
        text = re.sub(r"```$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    for pattern in (_JSON_OBJECT, _JSON_ARRAY):
        match = pattern.search(text)
        if not match:
            continue
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            continue
    raise SchemaError("model output is not valid JSON")


def parse_entities(raw: str) -> list[dict[str, str]]:
    payload = extract_json_payload(raw)
    if isinstance(payload, dict):
        items = payload.get("entities", payload.get("items", payload.get("spans")))
        if items is None and "text" in payload:
            items = [payload]
    elif isinstance(payload, list):
        items = payload
    else:
        raise SchemaError("JSON root must be an object or array")
    if not isinstance(items, list):
        raise SchemaError("entities must be a list")

    parsed: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or item.get("span") or item.get("value") or "").strip()
        category = normalize_category(str(item.get("category") or item.get("type") or item.get("label") or ""))
        if not text or not category:
            continue
        parsed.append({"text": text, "category": category})
    return parsed
