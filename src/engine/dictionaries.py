# -*- coding: utf-8 -*-
"""Whitelist, blacklist, custom dictionaries, and import/export."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Iterable

from ..entity import RecognizedEntity


@dataclass
class DictionaryStore:
    whitelist: set[str] = field(default_factory=set)
    blacklist: dict[str, str] = field(default_factory=dict)
    custom: dict[str, str] = field(default_factory=dict)

    def add_whitelist(self, terms: Iterable[str]) -> None:
        self.whitelist.update(term.strip() for term in terms if term and term.strip())

    def add_blacklist(self, terms: Iterable[str], category: str = "CUSTOM") -> None:
        for term in terms:
            cleaned = term.strip()
            if cleaned:
                self.blacklist[cleaned] = category

    def add_custom(self, mapping: dict[str, str]) -> None:
        for term, category in mapping.items():
            cleaned = term.strip()
            if cleaned:
                self.custom[cleaned] = category or "CUSTOM"

    def to_dict(self) -> dict:
        return {
            "whitelist": sorted(self.whitelist),
            "blacklist": dict(sorted(self.blacklist.items())),
            "custom": dict(sorted(self.custom.items())),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "DictionaryStore":
        store = cls()
        store.add_whitelist(data.get("whitelist") or [])
        blacklist = data.get("blacklist") or {}
        if isinstance(blacklist, list):
            store.add_blacklist(blacklist)
        else:
            for term, category in blacklist.items():
                store.add_blacklist([term], category)
        custom = data.get("custom") or {}
        if isinstance(custom, dict):
            store.add_custom(custom)
        return store

    def export_json(self, path: str | Path) -> None:
        Path(path).write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def import_json(cls, path: str | Path) -> "DictionaryStore":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(data)

    def recognize(self, text: str) -> list[RecognizedEntity]:
        entities: list[RecognizedEntity] = []
        occupied: list[tuple[int, int]] = []

        def _scan(term: str, category: str) -> None:
            start = 0
            while True:
                index = text.find(term, start)
                if index < 0:
                    break
                end = index + len(term)
                if not any(index < right and end > left for left, right in occupied):
                    entities.append(RecognizedEntity(term, index, end, category))
                    occupied.append((index, end))
                start = index + 1

        for term, category in sorted(self.blacklist.items(), key=lambda item: -len(item[0])):
            _scan(term, category)
        for term, category in sorted(self.custom.items(), key=lambda item: -len(item[0])):
            _scan(term, category)
        return entities
