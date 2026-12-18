# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""STM32F2/F4 option-byte adapter (FLASH_OPTCR based, hardware verified)."""
from __future__ import annotations

from pathlib import Path

from ...chips import ChipInfo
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
            detail=f"读取来源: FLASH_OPTCR @ 0x{STM32F4_OPTCR_ADDR:08X}",
        )

    def write(self, target: OptionByteTransport, chip: ChipInfo,
              profile: OptionConfig, words: list[int], *,
              flm_path: Path | None = None, reset_after: bool = True) -> OptionByteResult:
        if flm_path is None:
            raise RuntimeError("STM32F4 选项字节写入需要支持包中的 *_OPT.FLM 算法")
        result = write_stm32f4_option_words(
            target, profile, words, flm_path, chip, reset_after=reset_after
        )
        raw = stm32f4_words_to_bytes(result)
        return OptionByteResult(
            words=result, raw=raw,
            detail="写入并校验 STM32F2/F4 FLASH_OPTCR；遵循已验证的 OPTKEYR/OPTCR 流程。",
        )

    def read_source(self, chip: ChipInfo, profile: OptionConfig) -> str:
        return f"FLASH_OPTCR @ 0x{STM32F4_OPTCR_ADDR:08X}"
