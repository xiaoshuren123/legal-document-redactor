# -*- coding: utf-8 -*-
"""Capability registry: auto-wires HTTP, MCP, CLI, models, and eval hooks."""

from __future__ import annotations

from .spec import BaseCapability, CapabilitySpec


class CapabilityRegistry:
    def __init__(self) -> None:
        self._capabilities: dict[str, BaseCapability] = {}

    def register(self, capability: BaseCapability) -> CapabilitySpec:
        spec = capability.spec()
        if spec.capability_id in self._capabilities:
            raise ValueError(f"capability already registered: {spec.capability_id}")
        self._capabilities[spec.capability_id] = capability
        return spec

    def get(self, capability_id: str) -> BaseCapability:
        try:
            return self._capabilities[capability_id]
        except KeyError as exc:
            raise KeyError(f"unknown capability: {capability_id}") from exc

    def all(self) -> tuple[BaseCapability, ...]:
        return tuple(self._capabilities.values())

    def specs(self) -> tuple[CapabilitySpec, ...]:
        return tuple(item.spec() for item in self._capabilities.values())

    def mcp_tools(self) -> list:
        tools = []
        for capability in self._capabilities.values():
            tools.extend(capability.spec().mcp_tools)
        return tools

    def http_routes(self) -> list:
        routes = []
        for capability in self._capabilities.values():
            routes.extend(capability.spec().http_routes)
        return routes

    def cli_commands(self) -> list:
        commands = []
        for capability in self._capabilities.values():
            commands.extend(capability.spec().cli_commands)
        return commands


_REGISTRY: CapabilityRegistry | None = None


def get_registry() -> CapabilityRegistry:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = CapabilityRegistry()
        _bootstrap(_REGISTRY)
    return _REGISTRY


def reset_registry() -> None:
    global _REGISTRY
    _REGISTRY = None


def _bootstrap(registry: CapabilityRegistry) -> None:
    from ..capabilities.redaction.capability import RedactionCapability

    registry.register(RedactionCapability())
    try:
        from ..capabilities.example_echo.capability import ExampleEchoCapability

        registry.register(ExampleEchoCapability())
    except Exception:
        # Example capability is optional in stripped deployments.
        pass
