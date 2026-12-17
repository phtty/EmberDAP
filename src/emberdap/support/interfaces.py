# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Protocols and value objects for the support-pack subsystem.

The GUI and core only depend on these interfaces.  Concrete pack loaders,
chip providers and option-byte adapters are composed in ``bootstrap.py``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, Sequence, runtime_checkable

from ..chips import ChipInfo
from ..option_bytes import OptionConfig


@dataclass(frozen=True)
class OptionByteResult:
    """Result of an option-byte read/write operation."""

    words: list[int]
    raw: bytes = b""
    detail: str = ""


@dataclass
class LoadedPack:
    """Parsed contents of a support pack (.pack) or legacy provider."""

    name: str
    vendor: str
    version: str
    path: Path
    devices: tuple[ChipInfo, ...] = ()
    # algorithm filename (e.g. STM32F4xx_1024.FLM) -> local/cache path
    algorithms: dict[str, Path] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class OptionByteTransport(Protocol):
    """Minimal target transport used by option-byte adapters."""

    def read_memory(self, addr: int) -> int: ...
    def read_memory_block8(self, addr: int, size: int) -> bytes: ...
    def write_memory(self, addr: int, value: int) -> None: ...
    def reset(self) -> None: ...


@runtime_checkable
class OptionByteAdapter(Protocol):
    """Family-specific option-byte read/write strategy."""

    adapter_id: str
    display_name: str

    def supports(self, chip: ChipInfo, profile: OptionConfig) -> bool: ...

    def read(
        self,
        target: OptionByteTransport,
        chip: ChipInfo,
        profile: OptionConfig,
    ) -> OptionByteResult: ...

    def write(
        self,
        target: OptionByteTransport,
        chip: ChipInfo,
        profile: OptionConfig,
        words: list[int],
        *,
        flm_path: Path | None = None,
        reset_after: bool = True,
    ) -> OptionByteResult: ...

    def read_source(self, chip: ChipInfo, profile: OptionConfig) -> str: ...


@runtime_checkable
class ChipProvider(Protocol):
    """Catalog of chips and resource resolution."""

    def devices(self) -> Sequence[ChipInfo]: ...
    def search(self, query: str, limit: int = 100) -> list[ChipInfo]: ...


@runtime_checkable
class SupportPackLoader(Protocol):
    """Loader for a support-pack format."""

    def can_load(self, source: Path) -> bool: ...

    def load(self, source: Path, cache_dir: Path) -> LoadedPack: ...
