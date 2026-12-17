# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Composition root wiring loaders, adapters, packs and profiles."""
from __future__ import annotations

from pathlib import Path

from .adapters import (
    At32F455OptionAdapter,
    Gd32H7OptionAdapter,
    GenericMemoryOptionAdapter,
    GenericRegisterOptionAdapter,
    Stm32F4OptionAdapter,
    Stm32H7OptionAdapter,
)
from .chip_catalog import PackChipDatabase
from .cmsis_pack import CmsisPackLoader
from .container import Container
from .interfaces import OptionByteAdapter, SupportPackLoader
from .paths import (
    builtin_profiles_dirs,
    pack_cache_dir,
    user_packs_dir,
    user_profiles_dir,
)
from .registry import SupportRegistry


def build_container(*, load_plugins: bool = True,
                    plugin_dir: Path | None = None) -> Container:
    """Create the default DI container with all built-in plugins."""
    container = Container()
    container.register_collection_item(SupportPackLoader, CmsisPackLoader())
    container.register_collection_item(OptionByteAdapter, Stm32F4OptionAdapter())
    container.register_collection_item(OptionByteAdapter, Stm32H7OptionAdapter())
    container.register_collection_item(OptionByteAdapter, At32F455OptionAdapter())
    container.register_collection_item(OptionByteAdapter, Gd32H7OptionAdapter())
    container.register_collection_item(OptionByteAdapter, GenericMemoryOptionAdapter())
    container.register_collection_item(OptionByteAdapter, GenericRegisterOptionAdapter())
    if load_plugins:
        from .plugins import load_adapter_plugins
        container.metadata["plugin_errors"] = load_adapter_plugins(container, plugin_dir)
    else:
        container.metadata["plugin_errors"] = []
    return container


def build_registry(
    *,
    container: Container | None = None,
    packs_dir: Path | None = None,
    profile_dirs: list[Path] | None = None,
    cache_dir: Path | None = None,
) -> SupportRegistry:
    container = container or build_container()
    loaders = container.resolve_all(SupportPackLoader)
    adapters = container.resolve_all(OptionByteAdapter)
    dirs = list(profile_dirs or [])
    if not profile_dirs:
        dirs.extend(builtin_profiles_dirs())
    dirs.append(user_profiles_dir())
    packs_dir = Path(packs_dir) if packs_dir is not None else user_packs_dir()
    pack_paths = sorted(packs_dir.glob("*.pack")) if packs_dir.is_dir() else []
    registry = SupportRegistry.from_directories(
        loaders=loaders,
        adapters=adapters,
        profile_dirs=dirs,
        pack_paths=pack_paths,
        cache_dir=Path(cache_dir) if cache_dir is not None else pack_cache_dir(),
    )
    registry.plugin_errors = list(container.metadata.get("plugin_errors", []))
    return registry


def build_pack_database(
    *,
    container: Container | None = None,
    packs_dir: Path | None = None,
    profile_dirs: list[Path] | None = None,
    cache_dir: Path | None = None,
) -> PackChipDatabase:
    registry = build_registry(
        container=container,
        packs_dir=packs_dir,
        profile_dirs=profile_dirs,
        cache_dir=cache_dir,
    )
    return PackChipDatabase(registry)
