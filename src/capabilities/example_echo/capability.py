# -*- coding: utf-8 -*-
"""Minimal second capability used to prove multi-plugin registration."""

from __future__ import annotations

from ...platform.spec import BaseCapability, CapabilitySpec, CliCommand, HttpRoute, McpToolSpec


def echo_ping(message: str = "pong", _principal=None, **_kwargs) -> dict:
    return {"capability": "example_echo", "message": message, "user": getattr(_principal, "user_id", None)}


def echo_http(*, principal, payload, query) -> dict:
    return echo_ping(message=payload.get("message") or query.get("message") or "pong", _principal=principal)


class ExampleEchoCapability(BaseCapability):
    def spec(self) -> CapabilitySpec:
        return CapabilitySpec(
            capability_id="example_echo",
            version="0.1.0",
            title="Example Echo",
            description="Skeleton capability showing registry glue only.",
            mcp_tools=(
                McpToolSpec(
                    name="echo_ping",
                    description="Return a ping payload for the authenticated user.",
                    input_schema={"type": "object", "properties": {"message": {"type": "string"}}},
                    handler=echo_ping,
                ),
            ),
            http_routes=(HttpRoute("POST", "/v1/example/echo", echo_http),),
            cli_commands=(CliCommand("echo", "Example capability ping", echo_ping),),
            tags=("example",),
            memory_budget_gb=0.1,
            concurrency=8,
            priority="interactive",
            audit_fields=("user_id", "capability_id", "status", "latency_ms"),
        )
