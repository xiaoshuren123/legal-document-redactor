# -*- coding: utf-8 -*-
"""Case workspace: batch files, shared aliases, unified encrypted mapping."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Iterable

from .crypto import decrypt_mapping_any, encrypt_mapping_current
from .engine.dictionaries import DictionaryStore
from .engine.grouping import build_groups
from .engine.pipeline import build_review_session
from .engine.recognizer import NeuralRecognizer
from .review import OccurrenceStatus, ReplacementMode, ReviewAction
from .workflow_registry import _doc_blocks, export_reviewed, load_document, restore_reviewed


SUPPORTED_SUFFIXES = {".txt", ".docx", ".xlsx", ".pdf"}


@dataclass
class WorkspaceFile:
    source_path: Path
    relative_name: str


@dataclass
class CaseWorkspace:
    root: Path
    password: str
    dictionaries: DictionaryStore = field(default_factory=DictionaryStore)
    shared_aliases: dict[tuple[str, str], str] = field(default_factory=dict)
    files: list[WorkspaceFile] = field(default_factory=list)

    def add_file(self, path: str | Path) -> None:
        source = Path(path)
        if source.suffix.lower() not in SUPPORTED_SUFFIXES:
            raise ValueError(f"工作区暂不支持 {source.suffix}")
        self.files.append(WorkspaceFile(source, source.name))

    def process(
        self,
        *,
        recognizer: NeuralRecognizer | None = None,
        require_model: bool = True,
        replacement_mode: ReplacementMode = ReplacementMode.MARKED_ALIAS,
        auto_confirm: bool = True,
        preset_id: str | None = None,
        irreversible: bool = False,
    ) -> dict:
        output_dir = self.root / "redacted"
        mapping_dir = self.root / "mappings"
        output_dir.mkdir(parents=True, exist_ok=True)
        mapping_dir.mkdir(parents=True, exist_ok=True)
        results = []
        unified_groups = []
        for item in self.files:
            document = load_document(str(item.source_path))
            review = build_review_session(
                _doc_blocks(document),
                recognizer=recognizer,
                dictionaries=self.dictionaries,
                require_model=require_model,
                preset_id=preset_id,
            )
            session = review.session
            if auto_confirm:
                pending = [
                    occ.id
                    for occ in session.occurrences
                    if occ.status is OccurrenceStatus.PENDING
                ]
                if pending:
                    session.decide(ReviewAction.CONFIRM, pending)
                elif not session.occurrences:
                    session.confirm_no_candidates()
            groups = build_groups(
                session,
                replacement_mode=replacement_mode,
                shared_aliases=self.shared_aliases,
                irreversible=irreversible,
            )
            output_path = output_dir / item.relative_name
            mapping_path = mapping_dir / f"{item.relative_name}.mapping.enc"
            export_reviewed(
                source_path=str(item.source_path),
                output_path=str(output_path),
                mapping_path=str(mapping_path),
                session=session,
                groups=groups,
                password=self.password,
            )
            unified_groups.append(
                {
                    "file": item.relative_name,
                    "aliases": [
                        {
                            "category": group.category,
                            "alias": group.display_alias,
                            "originals": [
                                session.get(occ_id).text for occ_id in group.occurrence_ids
                            ],
                        }
                        for group in groups
                    ],
                }
            )
            results.append(
                {
                    "source": str(item.source_path),
                    "output": str(output_path),
                    "mapping": str(mapping_path),
                    "candidates": len(session.occurrences),
                }
            )

        unified_payload = {
            "schema": "workspace-mapping-v1",
            "aliases": {
                f"{category}::{text}": alias
                for (category, text), alias in self.shared_aliases.items()
            },
            "files": unified_groups,
        }
        # Store the unified dictionary as an encrypted sidecar using a dummy
        # MappingData-compatible envelope via JSON in document metadata is not
        # allowed by schema; write a dedicated encrypted blob with the same KDF
        # by wrapping through encrypt of an empty mapping is invalid.  Persist
        # via the existing crypto helper after constructing a one-group map is
        # also invalid when there are no entities.  Use Fernet through
        # encrypt_mapping_current only when at least one file produced groups.
        sidecar = mapping_dir / "workspace.aliases.json.enc"
        blob = _encrypt_json(unified_payload, self.password)
        sidecar.write_bytes(blob)
        manifest = {
            "files": results,
            "alias_count": len(self.shared_aliases),
            "sidecar": str(sidecar),
        }
        (self.root / "workspace.manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return manifest

    def restore_all(self, password: str | None = None) -> list[str]:
        password = password or self.password
        restored_dir = self.root / "restored"
        restored_dir.mkdir(parents=True, exist_ok=True)
        outputs = []
        for item in self.files:
            masked = self.root / "redacted" / item.relative_name
            mapping = self.root / "mappings" / f"{item.relative_name}.mapping.enc"
            restored = restored_dir / item.relative_name
            restore_reviewed(
                masked_path=str(masked),
                mapping_path=str(mapping),
                output_path=str(restored),
                password=password,
            )
            outputs.append(str(restored))
        return outputs


def _encrypt_json(payload: dict, password: str) -> bytes:
    import base64
    import os

    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    salt = os.urandom(16)
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=600_000)
    key = base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))
    token = Fernet(key).encrypt(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    return b"LDWS\x01" + salt + token


def decrypt_workspace_sidecar(data: bytes, password: str) -> dict:
    import base64

    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    if not data.startswith(b"LDWS\x01") or len(data) < 22:
        raise ValueError("工作区映射 sidecar 版本不受支持。")
    salt = data[5:21]
    token = data[21:]
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=600_000)
    key = base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))
    return json.loads(Fernet(key).decrypt(token).decode("utf-8"))
