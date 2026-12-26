# -*- coding: utf-8 -*-
"""Zero-hallucination guardrails for legal-document redaction."""

from .coreference import CoreferenceDecision, verify_alias_link
from .grounding import GroundingResult, ground_quote
from .mutation import MutationReport, verify_no_unrelated_mutation
from .negative import is_protected_span, normalize_span_boundaries
from .validators import FORMAT_CATEGORIES, category_consistent, validate_format_identifier

__all__ = [
    "CoreferenceDecision",
    "FORMAT_CATEGORIES",
    "GroundingResult",
    "MutationReport",
    "category_consistent",
    "ground_quote",
    "is_protected_span",
    "normalize_span_boundaries",
    "validate_format_identifier",
    "verify_alias_link",
    "verify_no_unrelated_mutation",
]
