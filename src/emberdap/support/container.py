# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Small dependency-injection container used as the composition root."""
from __future__ import annotations

from typing import Any, Callable, TypeVar

T = TypeVar("T")


class Container:
    """Minimal service/collection container with constructor injection.

    Services are registered by a key (usually an interface/protocol) and can
    be resolved as a single instance or as an ordered collection.  Multiple
    adapters can therefore be added by plugins without editing the GUI.
    """

    def __init__(self) -> None:
        self._factories: dict[Any, Callable[["Container"], Any]] = {}
        self._instances: dict[Any, Any] = {}
        self._collections: dict[Any, list[Any]] = {}
        self.metadata: dict[str, Any] = {}

    def register(self, key: Any, factory: Callable[["Container"], Any] | None = None,
                 *, instance: Any = None) -> None:
        if instance is not None:
            self._instances[key] = instance
            return
        if factory is None:
            raise ValueError("factory or instance is required")
        self._factories[key] = factory
        self._instances.pop(key, None)

    def register_collection_item(self, key: Any, instance: Any) -> None:
        self._collections.setdefault(key, []).append(instance)

    def resolve(self, key: Any) -> Any:
        if key in self._instances:
            return self._instances[key]
        if key not in self._factories:
            raise KeyError(f"service not registered: {key!r}")
        obj = self._factories[key](self)
        self._instances[key] = obj
        return obj

    def resolve_all(self, key: Any) -> list[Any]:
        return list(self._collections.get(key, []))
