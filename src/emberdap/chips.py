# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Chip model value objects shared by the catalog and option-byte layers.

Chip metadata comes from CMSIS-Packs (see ``support/cmsis_pack.py``) and is
enriched with option-profile/adaptor information by the support registry.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def _int(value: Any, default: int = 0) -> int:
    """Best-effort integer conversion for model metadata."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if value is None or value == "":
        return default
    try:
        return int(str(value), 0)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class AlgoProgram:
    algorithm: str
    flashbase: int
    flashsize: int


@dataclass(frozen=True)
class ChipCapabilities:
    """Feature availability derived from pack + profile + adapter layers."""

    flash: bool
    option_bytes: bool = False
    uid: bool = False
    profile: bool = False
    adapter: str = ""


@dataclass(frozen=True)
class ChipInfo:
    vendor: str
    series: str
    model: str
    rambase: int
    ramsize: int
    algooptb: str
    obconfig: str
    algoprog: tuple[AlgoProgram, ...]
    ap: int
    uid_addr: int
    uid_size: int
    builtin: bool = True
    extra: dict[str, Any] = field(default_factory=dict)
    family: str = ""
    source_pack: str = ""
    profile_id: str = ""
    adapter_id: str = ""

    @property
    def vendor_name(self) -> str:
        """English vendor prefix, e.g. 'STM32' from 'STM32(意法半导体)'."""
        return self.vendor.split("(", 1)[0]
