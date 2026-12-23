# -*- coding: utf-8 -*-
"""Encrypted per-workspace blob storage shared by all capabilities."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from .isolation import WorkspaceIsolation

_MAGIC = b"LDPLAT01"


def _fernet(password: str, salt: bytes) -> Fernet:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=200_000)
    return Fernet(base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8"))))


class EncryptedWorkspaceStorage:
    def __init__(self, isolation: WorkspaceIsolation) -> None:
        self.isolation = isolation

    def write_json(self, user_id: str, workspace_id: str, name: str, payload: dict, password: str) -> Path:
        path = self.isolation.resolve_user_path(user_id, workspace_id, name)
        salt = os.urandom(16)
        token = _fernet(password, salt).encrypt(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        path.write_bytes(_MAGIC + salt + token)
        return path

    def read_json(self, user_id: str, workspace_id: str, name: str, password: str) -> dict:
        path = self.isolation.resolve_user_path(user_id, workspace_id, name)
        data = path.read_bytes()
        if not data.startswith(_MAGIC) or len(data) < 24:
            raise ValueError("unsupported encrypted blob")
        salt, token = data[8:24], data[24:]
        return json.loads(_fernet(password, salt).decrypt(token).decode("utf-8"))
