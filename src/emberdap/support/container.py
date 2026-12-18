# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Small collection container used as the composition root."""
from __future__ import annotations

from typing import Any


class Container:
    """Minimal collection container for loaders/adapters and metadata.

    Items are registered by a key (usually an interface/protocol) and resolved
    as an ordered collection.  Multiple adapters can therefore be added by
    plugins without editing the GUI.
    """

    def __init__(self) -> None:
        self._collections: dict[Any, list[Any]] = {}
        self.metadata: dict[str, Any] = {}

    def register_collection_item(self, key: Any, instance: Any) -> None:
        self._collections.setdefault(key, []).append(instance)

    def resolve_all(self, key: Any) -> list[Any]:
        return list(self._collections.get(key, []))
