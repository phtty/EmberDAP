# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""STM32F2/F4 option-byte adapter (FLASH_OPTCR based, hardware verified)."""
from __future__ import annotations

from pathlib import Path

from ...chips import ChipInfo
from ...i18n import tr
from ...option_bytes import OptionConfig
from ...option_hw import (
    STM32F4_OPTCR_ADDR,
    read_stm32f4_option_words,
    stm32f4_words_to_bytes,
    write_stm32f4_option_words,
)
from ..interfaces import OptionByteResult, OptionByteTransport
from .base import BaseOptionByteAdapter


class Stm32F4OptionAdapter(BaseOptionByteAdapter):
    adapter_id = "stm32f4"
    display_name = "STM32F2/F4 FLASH_OPTCR"

    def read(self, target: OptionByteTransport, chip: ChipInfo,
             profile: OptionConfig) -> OptionByteResult:
        words, raw = read_stm32f4_option_words(target, profile)
        return OptionByteResult(
            words=words, raw=raw,
            detail=tr(
                "support.stm32f4.read_source_detail",
                address=STM32F4_OPTCR_ADDR,
            ),
        )

    def write(self, target: OptionByteTransport, chip: ChipInfo,
              profile: OptionConfig, words: list[int], *,
              flm_path: Path | None = None, reset_after: bool = True) -> OptionByteResult:
        if flm_path is None:
            raise RuntimeError(tr("support.stm32f4.opt_flm_required"))
        result = write_stm32f4_option_words(
            target, profile, words, flm_path, chip, reset_after=reset_after
        )
        raw = stm32f4_words_to_bytes(result)
        return OptionByteResult(
            words=result, raw=raw,
            detail=tr("support.stm32f4.write_result_detail"),
        )

    def read_source(self, chip: ChipInfo, profile: OptionConfig) -> str:
        return f"FLASH_OPTCR @ 0x{STM32F4_OPTCR_ADDR:08X}"
