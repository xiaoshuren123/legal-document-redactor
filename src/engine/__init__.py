# -*- coding: utf-8 -*-
"""Track A non-LLM recognition engine.

Public entry points:
    recognize_text          fused rule + neural NER over one string
    build_review_session    location-aware review session for a loaded document
    NeuralRecognizer        pluggable CPU NER backbone
"""

from .pipeline import (
    NonLlmPipeline,
    RecognitionCandidate,
    build_review_session,
    recognize_text,
)
from .recognizer import NeuralRecognizer, get_default_recognizer

__all__ = [
    "NeuralRecognizer",
    "NonLlmPipeline",
    "RecognitionCandidate",
    "build_review_session",
    "get_default_recognizer",
    "recognize_text",
]
