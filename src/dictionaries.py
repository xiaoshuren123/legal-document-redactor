# -*- coding: utf-8 -*-
"""Compatibility wrapper around the shared dictionary store."""

from __future__ import annotations

from dataclasses import dataclass, field

from .engine.dictionaries import DictionaryStore
from .entity import RecognizedEntity


@dataclass
class DictionarySet:
    whitelist: set[str] = field(default_factory=set)
    blacklist: set[str] = field(default_factory=set)
    custom: set[str] = field(default_factory=set)

    def to_store(self) -> DictionaryStore:
        store = DictionaryStore()
        store.add_whitelist(self.whitelist)
        store.add_blacklist(self.blacklist)
        store.add_custom({item: "CUSTOM" for item in self.custom})
        return store


def apply_dictionaries(text: str, entities: list[RecognizedEntity], dictionaries: DictionarySet) -> list[RecognizedEntity]:
    store = dictionaries.to_store()
    kept = [item for item in entities if item.text not in store.whitelist]
    kept.extend(store.recognize(text))
    return kept
