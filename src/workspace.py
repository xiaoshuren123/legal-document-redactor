# -*- coding: utf-8 -*-
"""Case workspace: multi-file processing with a shared alias dictionary."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path

import base64
import os

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from .crypto import decrypt_mapping_any
from .dictionaries import DictionarySet, load_dictionaries, save_dictionaries
from .pipeline import detect_document, export_detected, restore_any
from .presets import get_preset
from .local_llm.adapter import LocalLLMAdapter


@dataclass
class Workspace:
    root: Path
    password: str
    preset_name: str = "ai_review"
    dictionaries: DictionarySet = field(default_factory=DictionarySet)
    shared_aliases: dict[tuple[str, str], str] = field(default_factory=dict)
    files: list[str] = field(default_factory=list)

    @property
    def dict_path(self) -> Path:
        return self.root / "dictionaries.json"

    @property
    def alias_path(self) -> Path:
        return self.root / "aliases.json"

    @property
    def mapping_path(self) -> Path:
        return self.root / "workspace.mapping.enc"

    def save_state(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        save_dictionaries(self.dict_path, self.dictionaries)
        serializable = {f"{category}::{value}": alias for (category, value), alias in self.shared_aliases.items()}
        self.alias_path.write_text(json.dumps(serializable, ensure_ascii=False, indent=2), encoding="utf-8")

    def load_state(self) -> None:
        if self.dict_path.exists():
            self.dictionaries = load_dictionaries(self.dict_path)
        if self.alias_path.exists():
            raw = json.loads(self.alias_path.read_text(encoding="utf-8"))
            self.shared_aliases = {}
            for key, alias in raw.items():
                category, value = key.split("::", 1)
                self.shared_aliases[(category, value)] = alias


def process_workspace(
    workspace: Workspace,
    sources: list[str | Path],
    *,
    use_llm: bool = True,
    adapter: LocalLLMAdapter | None = None,
    auto_confirm: bool = True,
) -> dict:
    workspace.root.mkdir(parents=True, exist_ok=True)
    workspace.load_state()
    preset = get_preset(workspace.preset_name)
    outputs = []
    mapping_groups: list[MappingGroup] = []
    for source in sources:
        source_path = Path(source)
        detection = detect_document(
            source_path,
            use_llm=use_llm,
            adapter=adapter,
            dictionaries=workspace.dictionaries,
            preset=preset,
        )
        out_dir = workspace.root / "redacted"
        out_dir.mkdir(exist_ok=True)
        output = out_dir / source_path.name
        mapping = out_dir / f"{source_path.stem}.mapping.enc"
        if output.exists():
            output.unlink()
        if mapping.exists():
            mapping.unlink()
        result = export_detected(
            detection,
            output_path=output,
            mapping_path=mapping,
            password=workspace.password,
            preset=preset,
            shared_aliases=workspace.shared_aliases,
            auto_confirm=auto_confirm,
        )
        outputs.append(result)
        workspace.files.append(source_path.name)
        # Per-file mappings remain the restore source of truth.
        decrypt_mapping_any(mapping.read_bytes(), workspace.password)

    workspace.mapping_path.write_bytes(
        _encrypt_workspace_mapping(
            {
                "files": workspace.files,
                "aliases": {
                    f"{category}::{value}": alias
                    for (category, value), alias in workspace.shared_aliases.items()
                },
            },
            workspace.password,
        )
    )
    workspace.save_state()
    return {
        "files": outputs,
        "mapping": str(workspace.mapping_path),
        "aliases": {f"{c}::{v}": a for (c, v), a in workspace.shared_aliases.items()},
    }


def _encrypt_workspace_mapping(payload: dict, password: str) -> bytes:
    salt = os.urandom(16)
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=600_000)
    key = base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))
    token = Fernet(key).encrypt(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    return b"LDWS" + salt + token


def restore_workspace_file(
    workspace: Workspace,
    masked_path: str | Path,
    output_path: str | Path,
) -> Path:
    masked = Path(masked_path)
    mapping = masked.with_name(masked.stem + ".mapping.enc")
    if not mapping.exists():
        mapping = workspace.mapping_path
    return restore_any(
        masked_path=masked,
        mapping_path=mapping,
        output_path=output_path,
        password=workspace.password,
    )
