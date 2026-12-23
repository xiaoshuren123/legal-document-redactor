# -*- coding: utf-8 -*-
"""Whitelist, blacklist, and custom dictionaries for Track B."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path

from .entity import RecognizedEntity


@dataclass
class DictionarySet:
    whitelist: set[str] = field(default_factory=set)
    blacklist: set[str] = field(default_factory=set)
    custom: dict[str, str] = field(default_factory=dict)  # value -> category

    def to_dict(self) -> dict:
        return {
            "whitelist": sorted(self.whitelist),
            "blacklist": sorted(self.blacklist),
            "custom": dict(sorted(self.custom.items())),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "DictionarySet":
        return cls(
            whitelist=set(data.get("whitelist") or []),
            blacklist=set(data.get("blacklist") or []),
            custom=dict(data.get("custom") or {}),
        )


def load_dictionaries(path: str | Path | None) -> DictionarySet:
    if not path:
        return DictionarySet()
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return DictionarySet.from_dict(payload)


def save_dictionaries(path: str | Path, dictionaries: DictionarySet) -> None:
    Path(path).write_text(
        json.dumps(dictionaries.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def apply_dictionaries(text: str, entities: list[RecognizedEntity], dictionaries: DictionarySet) -> list[RecognizedEntity]:
    kept = [
        entity for entity in entities
        if entity.text not in dictionaries.whitelist
    ]
    occupied = [(item.start, item.end) for item in kept]
    for value in dictionaries.blacklist:
        cursor = 0
        while True:
            index = text.find(value, cursor)
            if index < 0:
                break
            end = index + len(value)
            if not any(index < other_end and end > other_start for other_start, other_end in occupied):
                kept.append(RecognizedEntity(text=value, start=index, end=end, category="CUSTOM"))
                occupied.append((index, end))
            cursor = end
    for value, category in dictionaries.custom.items():
        cursor = 0
        while True:
            index = text.find(value, cursor)
            if index < 0:
                break
            end = index + len(value)
            if value not in dictionaries.whitelist and not any(
                index < other_end and end > other_start for other_start, other_end in occupied
            ):
                kept.append(RecognizedEntity(text=value, start=index, end=end, category=category or "CUSTOM"))
                occupied.append((index, end))
            cursor = end
    kept.sort(key=lambda item: (item.start, item.end))
    return kept
