# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""STM32H7 option-byte adapter using FLASH option registers."""
from __future__ import annotations

import time
from pathlib import Path

from ...chips import ChipInfo
from ...option_bytes import OptionConfig
from ..interfaces import OptionByteResult, OptionByteTransport
from .base import BaseOptionByteAdapter, profile_masks, wait_until

FLASH_BASE = 0x52002000
FLASH_KEYR1 = 0x52002004
FLASH_OPTKEYR = 0x52002008
FLASH_CR1 = 0x5200200C
FLASH_OPTCR = 0x52002018
FLASH_OPTSR_CUR = 0x5200201C
FLASH_OPTCCR = 0x52002024
FLASH_KEYR2 = 0x52002104
FLASH_CR2 = 0x5200210C

KEY1 = 0x45670123
KEY2 = 0xCDEF89AB
OPTKEY1 = 0x08192A3B
OPTKEY2 = 0x4C5D6E7F
OPTLOCK = 1 << 0
OPTSTART = 1 << 1
OPT_BUSY = 1 << 0
OPTCHANGEERR = 1 << 30

# Word order matches STM32H7 option profile:
# OPTSR, BOOT, reserved, PRAR1, PRAR2, SCAR1, SCAR2, WPSN1R, WPSN2R
READ_REGS = (
    0x5200201C, 0x52002040, None, 0x52002028, 0x52002128,
    0x52002030, 0x52002130, 0x52002038, 0x52002138,
)
WRITE_REGS = (
    0x52002020, 0x52002044, None, 0x5200202C, 0x5200212C,
    0x52002034, 0x52002134, 0x5200203C, 0x5200213C,
)
SKIP_WORDS = {2}          # reserved placeholder
BANK2_WORDS = {4, 6, 8}   # PRAR2 / SCAR2 / WPSN2R


class Stm32H7OptionAdapter(BaseOptionByteAdapter):
    adapter_id = "stm32h7"
    display_name = "STM32H7 FLASH option registers"

    def _dual_bank(self, chip: ChipInfo) -> bool:
        ranges = (chip.extra or {}).get("flash_ranges") or []
        if len(ranges) > 1:
            return True
        # H74x/H75x normally expose two flash regions; if metadata is absent
        # assume dual bank for those families and single bank for H72x/H73x.
        fam = (chip.family or "").upper()
        if fam.startswith(("STM32H72", "STM32H73")):
            return False
        if fam.startswith(("STM32H74", "STM32H75")):
            return True
        return len(ranges) > 1

    def _active_indices(self, chip: ChipInfo, profile: OptionConfig) -> list[int]:
        count = len(list(profile.option_bytes))
        indices = []
        for i in range(count):
            if i in SKIP_WORDS:
                continue
            if i in BANK2_WORDS and not self._dual_bank(chip):
                continue
            if i < len(READ_REGS) and READ_REGS[i] is None:
                continue
            indices.append(i)
        return indices

    def _read_active(self, target: OptionByteTransport, chip: ChipInfo,
                     profile: OptionConfig) -> list[int]:
        count = len(profile.option_bytes)
        words = [0] * count
        for i in self._active_indices(chip, profile):
            if i < len(READ_REGS) and READ_REGS[i] is not None:
                words[i] = target.read_memory(READ_REGS[i])
        return words

    def read(self, target: OptionByteTransport, chip: ChipInfo,
             profile: OptionConfig) -> OptionByteResult:
        words = self._read_active(target, chip, profile)
        raw = b"".join((w & 0xFFFFFFFF).to_bytes(4, "little") for w in words)
        s = "单 Bank" if not self._dual_bank(chip) else "双 Bank"
        return OptionByteResult(
            words=words, raw=raw,
            detail=f"读取来源: STM32H7 FLASH 选项寄存器（{s}）",
        )

    def write(self, target: OptionByteTransport, chip: ChipInfo,
              profile: OptionConfig, words: list[int], *,
              flm_path: Path | None = None, reset_after: bool = True) -> OptionByteResult:
        count = len(profile.option_bytes)
        words = (list(words) + [0] * count)[:count]
        masks = profile_masks(profile)
        dual = self._dual_bank(chip)

        old_words = self._read_active(target, chip, profile)
        old_rdp = (old_words[0] >> 8) & 0xFF if old_words else 0
        new_rdp = (words[0] >> 8) & 0xFF if words else 0
        if old_rdp == 0xCC:
            raise RuntimeError("STM32H7 RDP Level 2 已永久锁定，无法解除或修改选项字节")
        if new_rdp == 0xCC and old_rdp != 0xCC:
            raise RuntimeError("拒绝写入 STM32H7 RDP Level 2（不可恢复），请确认芯片已备份")

        # Unlock flash control registers (bank 1/2) and option registers.
        cr1 = target.read_memory(FLASH_CR1)
        if cr1 & 1:
            target.write_memory(FLASH_KEYR1, KEY1)
            target.write_memory(FLASH_KEYR1, KEY2)
        if dual:
            try:
                cr2 = target.read_memory(FLASH_CR2)
                if cr2 & 1:
                    target.write_memory(FLASH_KEYR2, KEY1)
                    target.write_memory(FLASH_KEYR2, KEY2)
            except Exception:
                dual = False
        optcr = target.read_memory(FLASH_OPTCR)
        if optcr & OPTLOCK:
            target.write_memory(FLASH_OPTKEYR, OPTKEY1)
            target.write_memory(FLASH_OPTKEYR, OPTKEY2)
            optcr = target.read_memory(FLASH_OPTCR)
            if optcr & OPTLOCK:
                raise RuntimeError("STM32H7 选项字节解锁失败（OPTLOCK 仍置位）")
        # Clear a stale option-change error flag.
        opts = target.read_memory(FLASH_OPTSR_CUR)
        if opts & OPTCHANGEERR:
            target.write_memory(FLASH_OPTCCR, OPTCHANGEERR)

        active = self._active_indices(chip, profile)
        program_values: dict[int, int] = {}
        for i in active:
            if i >= len(WRITE_REGS) or WRITE_REGS[i] is None:
                continue
            val = int(words[i]) & masks[i]
            program_values[i] = val
            target.write_memory(WRITE_REGS[i], val)

        # Launch option-byte programming.
        target.write_memory(FLASH_OPTCR, (target.read_memory(FLASH_OPTCR) | OPTSTART) & ~OPTLOCK)
        wait_until(
            lambda: (target.read_memory(FLASH_OPTSR_CUR) & OPT_BUSY) == 0,
            timeout=60.0, what="STM32H7 选项字节编程",
        )
        opts = target.read_memory(FLASH_OPTSR_CUR)
        if opts & OPTCHANGEERR:
            target.write_memory(FLASH_OPTCCR, OPTCHANGEERR)
            raise RuntimeError(f"STM32H7 选项字节修改错误: OPTSR_CUR=0x{opts:08X}")

        # Relock option control registers.
        target.write_memory(FLASH_OPTCR, target.read_memory(FLASH_OPTCR) | OPTLOCK)
        try:
            target.write_memory(FLASH_CR1, target.read_memory(FLASH_CR1) | 1)
            if dual:
                target.write_memory(FLASH_CR2, target.read_memory(FLASH_CR2) | 1)
        except Exception:
            pass

        if reset_after:
            target.reset()
            time.sleep(0.2)
        expected = list(old_words)
        for i, val in program_values.items():
            expected[i] = val
        detail = "STM32H7 选项字节已写入并校验。"
        try:
            readback = self._read_active(target, chip, profile)
            for i in active:
                if i in program_values and (readback[i] & masks[i]) != (expected[i] & masks[i]):
                    raise RuntimeError(
                        f"STM32H7 选项字节回读不一致 word{i}: "
                        f"读 0x{readback[i]:08X}, 期望 0x{expected[i]:08X}"
                    )
            if reset_after:
                expected = readback
        except RuntimeError:
            raise
        except Exception as exc:
            # Changing RDP level can restrict debug access after reset; do not
            # report a write failure solely because read-back is blocked.
            if old_rdp != new_rdp:
                detail += f"（RDP 已由 0x{old_rdp:02X} 变为 0x{new_rdp:02X}，复位后无法回读）"
                if new_rdp != 0xAA:
                    raise
            else:
                raise RuntimeError(f"STM32H7 选项字节回读失败: {exc}") from exc
        if old_rdp != new_rdp:
            if old_rdp != 0xAA and new_rdp == 0xAA:
                detail += " 已解除读保护，主 Flash 由硬件整片擦除。"
            else:
                detail += f" RDP: 0x{old_rdp:02X} -> 0x{new_rdp:02X}，复位后生效。"
        return OptionByteResult(
            words=expected, raw=b"".join(w.to_bytes(4, "little") for w in expected),
            detail=detail,
        )

    def read_source(self, chip: ChipInfo, profile: OptionConfig) -> str:
        return "STM32H7 FLASH_OPTSR/PRAR/SCAR/WPSN/BOOT 寄存器"
