# -*- coding: utf-8 -*-
"""Unified pluggable engines: non_llm, local_llm, hybrid."""

from .detect import detect_entities, get_engine_health
from .redact import detect_file, redact_file, redact_text, restore_file, restore_text
from .types import ENGINE_IDS, DetectedSpan, DetectionReport

__all__ = [
    "ENGINE_IDS",
    "DetectedSpan",
    "DetectionReport",
    "detect_entities",
    "detect_file",
    "get_engine_health",
    "redact_file",
    "redact_text",
    "restore_file",
    "restore_text",
]
