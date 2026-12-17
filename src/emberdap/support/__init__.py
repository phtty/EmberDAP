# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Modular chip support-pack and option-byte adapter subsystem."""

from ..chips import ChipCapabilities
from .bootstrap import build_container, build_pack_database, build_registry
from .chip_catalog import PackChipDatabase
from .container import Container
from .interfaces import (
    ChipProvider,
    LoadedPack,
    OptionByteAdapter,
    OptionByteResult,
    OptionByteTransport,
    SupportPackLoader,
)
from .pack_manager import SupportPackManager
from .registry import SupportRegistry

__all__ = [
    "Container",
    "ChipCapabilities",
    "ChipProvider",
    "LoadedPack",
    "OptionByteAdapter",
    "OptionByteResult",
    "OptionByteTransport",
    "PackChipDatabase",
    "SupportPackManager",
    "SupportPackLoader",
    "SupportRegistry",
    "build_container",
    "build_pack_database",
    "build_registry",
]
