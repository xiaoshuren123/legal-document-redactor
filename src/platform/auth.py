# -*- coding: utf-8 -*-
"""Intranet per-user token authentication."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path


@dataclass(frozen=True)
class Principal:
    user_id: str
    display_name: str
    token_fingerprint: str


class AuthError(PermissionError):
    pass


class TokenStore:
    """Maps bearer tokens to user ids. Tokens never appear in audit logs."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else None
        self._users: dict[str, dict] = {}
        if self.path and self.path.is_file():
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            for item in payload.get("users", []):
                self.add_user(item["user_id"], item["token"], item.get("display_name") or item["user_id"])

    def add_user(self, user_id: str, token: str, display_name: str | None = None) -> None:
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        self._users[digest] = {
            "user_id": user_id,
            "display_name": display_name or user_id,
        }

    def authenticate(self, token: str | None) -> Principal:
        if not token:
            raise AuthError("missing bearer token")
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        record = self._users.get(digest)
        if record is None:
            raise AuthError("invalid token")
        return Principal(
            user_id=record["user_id"],
            display_name=record["display_name"],
            token_fingerprint=digest[:12],
        )

    def export_public(self) -> dict:
        return {
            "users": [
                {"user_id": item["user_id"], "display_name": item["display_name"]}
                for item in self._users.values()
            ]
        }


def default_dev_store() -> TokenStore:
    store = TokenStore()
    raw = os.environ.get("LEGAL_PLATFORM_TOKENS")
    if raw:
        for pair in raw.split(","):
            if ":" not in pair:
                continue
            user_id, token = pair.split(":", 1)
            store.add_user(user_id.strip(), token.strip())
        return store
    # Deterministic local-dev tokens. Production Mac Studio must replace these.
    for index in range(1, 31):
        store.add_user(f"counsel{index:02d}", f"dev-token-{index:02d}", f"Counsel {index:02d}")
    store.add_user("admin", os.environ.get("LEGAL_PLATFORM_ADMIN_TOKEN", "dev-admin-token"), "Admin")
    return store


def constant_time_equals(left: str, right: str) -> bool:
    return hmac.compare_digest(left.encode("utf-8"), right.encode("utf-8"))
