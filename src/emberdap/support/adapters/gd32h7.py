# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""GigaDevice GD32H7 option-byte adapter using the FMC option registers."""
from __future__ import annotations

import time
from pathlib import Path

from ...chips import ChipInfo
from ...option_bytes import OptionConfig
from ..interfaces import OptionByteResult, OptionByteTransport
from .base import BaseOptionByteAdapter, profile_masks, wait_until

FMC_BASE = 0x52002000
FMC_KEY = FMC_BASE + 0x04
FMC_OBKEY = FMC_BASE + 0x08
FMC_CTL = FMC_BASE + 0x0C
FMC_STAT = FMC_BASE + 0x10
FMC_OBCTL = FMC_BASE + 0x18

KEY0 = 0x45670123
KEY1 = 0xCDEF89AB
OBKEY0 = 0x08192A3B
OBKEY1 = 0x4C5D6E7F

CTL_LK = 1 << 0
STAT_BUSY = 1 << 0
STAT_OBMERR = 1 << 30
OBCTL_OBLK = 1 << 0
OBCTL_OBSTART = 1 << 1

# Option words in profile order:
# OBSTAT0, OBSTAT1, DCRPADDR, SCRADDR, WP, BTADDR
EFT_REGS = (
    0x5200201C, 0x52002050, 0x52002028, 0x52002030, 0x52002038, 0x52002040,
)
MDF_REGS = (
    0x52002020, 0x52002054, 0x5200202C, 0x52002034, 0x5200203C, 0x52002044,
)


class Gd32H7OptionAdapter(BaseOptionByteAdapter):
    adapter_id = "gd32h7"
    display_name = "GD32H7 FMC 选项字节寄存器"

    def read(self, target: OptionByteTransport, chip: ChipInfo,
             profile: OptionConfig) -> OptionByteResult:
        count = len(profile.option_bytes)
        words = [0] * count
        for i in range(min(count, len(EFT_REGS))):
            words[i] = target.read_memory(EFT_REGS[i])
        raw = b"".join(w.to_bytes(4, "little") for w in words)
        return OptionByteResult(
            words=words, raw=raw,
            detail="读取来源: FMC OBSTAT0/OBSTAT1/DCRPADDR/SCRADDR/WP/BTADDR 生效寄存器",
        )

    def write(self, target: OptionByteTransport, chip: ChipInfo,
              profile: OptionConfig, words: list[int], *,
              flm_path: Path | None = None, reset_after: bool = True) -> OptionByteResult:
        count = len(profile.option_bytes)
        words = (list(words) + [0] * count)[:count]
        old_words = self.read(target, chip, profile).words
        masks = profile_masks(profile)
        old_spc = (old_words[0] >> 8) & 0xFF if old_words else 0
        new_spc = (words[0] >> 8) & 0xFF if words else 0
        if old_spc == 0xCC:
            raise RuntimeError("GD32H7 已启用高级别安全保护（SPC=0xCC），无法解除或修改选项字节")
        if new_spc == 0xCC:
            raise RuntimeError("拒绝写入 GD32H7 高级别安全保护 SPC=0xCC（不可恢复）")

        wait_until(lambda: (target.read_memory(FMC_STAT) & STAT_BUSY) == 0,
                   timeout=5.0, what="GD32H7 FMC 空闲等待")
        # Unlock FMC control and option registers if locked.
        if target.read_memory(FMC_CTL) & CTL_LK:
            target.write_memory(FMC_KEY, KEY0)
            target.write_memory(FMC_KEY, KEY1)
        obctl = target.read_memory(FMC_OBCTL)
        if obctl & OBCTL_OBLK:
            target.write_memory(FMC_OBKEY, OBKEY0)
            target.write_memory(FMC_OBKEY, OBKEY1)
            obctl = target.read_memory(FMC_OBCTL)
            if obctl & OBCTL_OBLK:
                raise RuntimeError("GD32H7 选项字节解锁失败（OBLK 仍置位）")

        # Write modified values to all MDF registers, preserving inactive bits
        # from the caller's composed words.
        for i in range(min(count, len(MDF_REGS))):
            val = int(words[i]) & (masks[i] if masks[i] else 0xFFFFFFFF)
            # Keep non-mask bits from the effective value where a mask is set.
            if masks[i] not in (0, 0xFFFFFFFF):
                cur = old_words[i] if i < len(old_words) else 0
                val = (cur & ~masks[i]) | (int(words[i]) & masks[i])
            target.write_memory(MDF_REGS[i], val & 0xFFFFFFFF)

        # Launch option-byte modification.
        target.write_memory(FMC_OBCTL, target.read_memory(FMC_OBCTL) | OBCTL_OBSTART)
        wait_until(lambda: (target.read_memory(FMC_STAT) & STAT_BUSY) == 0,
                   timeout=30.0, what="GD32H7 选项字节修改")
        stat = target.read_memory(FMC_STAT)
        if stat & STAT_OBMERR:
            target.write_memory(FMC_STAT, STAT_OBMERR)
            raise RuntimeError(f"GD32H7 选项字节修改错误: FMC_STAT=0x{stat:08X}")

        # Relock option and FMC registers.
        target.write_memory(FMC_OBCTL, target.read_memory(FMC_OBCTL) | OBCTL_OBLK)
        target.write_memory(FMC_CTL, target.read_memory(FMC_CTL) | CTL_LK)

        if reset_after:
            target.reset()
            time.sleep(0.2)
        detail = "GD32H7 选项字节已写入。"
        if old_spc != new_spc:
            detail += (
                f" 安全保护等级 SPC: 0x{old_spc:02X} -> 0x{new_spc:02X}；"
                "降低保护等级可能触发整片擦除，请重新烧录固件。"
            )
        expected = list(words)
        try:
            readback = self.read(target, chip, profile).words
            for i in range(count):
                mask = masks[i] or 0xFFFFFFFF
                if (int(readback[i]) & mask) != (int(expected[i]) & mask):
                    raise RuntimeError(
                        f"GD32H7 选项字节回读不一致 word{i}: "
                        f"读 0x{readback[i]:08X}, 期望 0x{expected[i]:08X}"
                    )
            expected = readback
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(f"GD32H7 选项字节回读失败: {exc}") from exc
        return OptionByteResult(
            words=expected,
            raw=b"".join(w.to_bytes(4, "little") for w in expected),
            detail=detail,
        )

    def read_source(self, chip: ChipInfo, profile: OptionConfig) -> str:
        return "GD32H7 FMC OBSTAT/DCRPADDR/SCRADDR/WP/BTADDR 寄存器"
