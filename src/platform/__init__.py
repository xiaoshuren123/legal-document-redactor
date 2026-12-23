# -*- coding: utf-8 -*-
"""Mac Studio intranet AI capability platform.

Shared core used by every legal-department capability. Redaction is
Reference Capability #1 and must not reimplement auth, isolation, model
loading, queueing, audit, MCP, or go-live evaluation.
"""

from .registry import CapabilityRegistry, get_registry, reset_registry
from .spec import BaseCapability, CapabilitySpec, EvalGateResult, HttpRoute, McpToolSpec

__all__ = [
    "BaseCapability",
    "CapabilityRegistry",
    "CapabilitySpec",
    "EvalGateResult",
    "HttpRoute",
    "McpToolSpec",
    "get_registry",
    "reset_registry",
]
