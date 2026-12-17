# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Shared base class and helpers for option-byte adapters."""
from __future__ import annotations

import time
from typing import Callable

from ...chips import ChipInfo
from ...option_bytes import OptionConfig
from ..interfaces import OptionByteResult, OptionByteTransport


def wait_until(predicate: Callable[[], bool], timeout: float = 10.0,
               what: str = "operation") -> None:
    deadline = time.monotonic() + timeout
    while True:
        if predicate():
            return
        if time.monotonic() >= deadline:
            raise TimeoutError(f"{what} timeout ({timeout:g}s)")
        time.sleep(0.005)


class BaseOptionByteAdapter:
    adapter_id = ""
    display_name = ""

    def supports(self, chip: ChipInfo, profile: OptionConfig) -> bool:
        return (
            (not getattr(chip, "adapter_id", "") or chip.adapter_id == self.adapter_id)
            and profile.adapter_id == self.adapter_id
            and profile.matches(chip)
        )

    def read_source(self, chip: ChipInfo, profile: OptionConfig) -> str:
        return self.display_name

    def read(self, target: OptionByteTransport, chip: ChipInfo,
             profile: OptionConfig) -> OptionByteResult:
        raise NotImplementedError

    def write(self, target: OptionByteTransport, chip: ChipInfo,
              profile: OptionConfig, words: list[int], *,
              flm_path=None, reset_after: bool = True) -> OptionByteResult:
        raise NotImplementedError


def profile_masks(profile: OptionConfig) -> list[int]:
    """Decode profile.mask into little-endian 32-bit word masks."""
    count = len(profile.option_bytes)
    raw = profile.mask or b""
    if len(raw) >= 4 * count:
        return [int.from_bytes(raw[4 * i:4 * i + 4], "little") for i in range(count)]
    return [0xFFFFFFFF] * count
