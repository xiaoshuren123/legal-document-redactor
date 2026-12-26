# -*- coding: utf-8 -*-
"""Strict per-user / per-workspace filesystem isolation."""

from __future__ import annotations

from pathlib import Path
import re

_SAFE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class IsolationError(PermissionError):
    pass


def _safe_id(value: str, label: str) -> str:
    cleaned = (value or "").strip()
    if not _SAFE.fullmatch(cleaned):
        raise IsolationError(f"invalid {label}")
    return cleaned


class WorkspaceIsolation:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def user_root(self, user_id: str) -> Path:
        path = self.root / "users" / _safe_id(user_id, "user_id")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def workspace_root(self, user_id: str, workspace_id: str) -> Path:
        path = self.user_root(user_id) / "workspaces" / _safe_id(workspace_id, "workspace_id")
        path.mkdir(parents=True, exist_ok=True)
        for child in ("inbox", "redacted", "mappings", "tmp"):
            (path / child).mkdir(exist_ok=True)
        return path

    def resolve_user_path(self, user_id: str, workspace_id: str, relative: str) -> Path:
        base = self.workspace_root(user_id, workspace_id).resolve()
        target = (base / relative).resolve()
        if base not in target.parents and target != base:
            raise IsolationError("path escapes workspace")
        return target

    def assert_owner(self, user_id: str, path: str | Path) -> Path:
        resolved = Path(path).resolve()
        owner_root = self.user_root(user_id).resolve()
        if owner_root not in resolved.parents and resolved != owner_root:
            raise IsolationError("cross-user path access denied")
        return resolved
