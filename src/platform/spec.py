# -*- coding: utf-8 -*-
"""Capability plugin contract for the intranet AI platform."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable


Handler = Callable[..., Any]


@dataclass(frozen=True)
class McpToolSpec:
    name: str
    description: str
    input_schema: dict
    handler: Handler


@dataclass(frozen=True)
class HttpRoute:
    method: str
    path: str
    handler: Handler
    auth_required: bool = True


@dataclass(frozen=True)
class CliCommand:
    name: str
    help: str
    handler: Handler
    arguments: tuple[dict, ...] = ()


@dataclass(frozen=True)
class ModelProfile:
    profile_id: str
    backend: str
    description: str
    estimated_ram_gb: float
    shared: bool = True


@dataclass(frozen=True)
class CapabilitySpec:
    capability_id: str
    version: str
    title: str
    description: str
    model_profiles: tuple[ModelProfile, ...] = ()
    mcp_tools: tuple[McpToolSpec, ...] = ()
    http_routes: tuple[HttpRoute, ...] = ()
    cli_commands: tuple[CliCommand, ...] = ()
    tags: tuple[str, ...] = ()
    memory_budget_gb: float = 0.5
    concurrency: int = 2
    priority: str = "interactive"
    audit_fields: tuple[str, ...] = ("user_id", "capability_id", "status", "latency_ms", "model")
    model_slots: tuple[str, ...] = ()


@dataclass
class EvalGateResult:
    capability_id: str
    verdict: str
    gates: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    notes: tuple[str, ...] = ()

    @property
    def passed(self) -> bool:
        return self.verdict == "PASS"

    def to_dict(self) -> dict:
        return {
            "capability_id": self.capability_id,
            "verdict": self.verdict,
            "gates": self.gates,
            "metrics": self.metrics,
            "notes": list(self.notes),
        }


class BaseCapability(ABC):
    """Every intranet capability implements this contract and nothing else for I/O."""

    @abstractmethod
    def spec(self) -> CapabilitySpec:
        raise NotImplementedError

    def startup(self, runtime: Any) -> None:
        return None

    def shutdown(self) -> None:
        return None

    def eval_gates(self, context: dict | None = None) -> EvalGateResult:
        spec = self.spec()
        return EvalGateResult(
            capability_id=spec.capability_id,
            verdict="PASS",
            gates={"registered": True},
            notes=("capability did not declare additional gates",),
        )
