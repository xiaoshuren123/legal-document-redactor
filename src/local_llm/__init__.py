# -*- coding: utf-8 -*-
"""Lightweight local-LLM structured extraction for legal redaction."""

from .adapter import LocalLLMAdapter, get_default_adapter, reset_default_adapter
from .extractor import extract_entities, ExtractionResult

__all__ = [
    "LocalLLMAdapter",
    "get_default_adapter",
    "reset_default_adapter",
    "extract_entities",
    "ExtractionResult",
]
