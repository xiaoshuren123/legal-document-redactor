# -*- coding: utf-8 -*-
"""Coordinate-preserving document envelope passed between workflow steps."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class DocumentEnvelope:
    source_uri: str
    metadata: dict[str, Any] = field(default_factory=dict)
    blocks: list[dict[str, Any]] = field(default_factory=list)
    annotations: list[dict[str, Any]] = field(default_factory=list)
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    provenance: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "source_uri": self.source_uri,
            "metadata": self.metadata,
            "blocks": self.blocks,
            "annotations": self.annotations,
            "artifacts": self.artifacts,
            "provenance": self.provenance,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "DocumentEnvelope":
        return cls(
            source_uri=payload.get("source_uri", ""),
            metadata=dict(payload.get("metadata") or {}),
            blocks=list(payload.get("blocks") or []),
            annotations=list(payload.get("annotations") or []),
            artifacts=list(payload.get("artifacts") or []),
            provenance=list(payload.get("provenance") or []),
        )
