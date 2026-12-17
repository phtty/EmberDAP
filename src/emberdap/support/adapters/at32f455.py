# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Artery AT32F455 user-system-data (USD) option-byte adapter."""
from __future__ import annotations

import time
from pathlib import Path

from ...chips import ChipInfo
from ...option_bytes import OptionConfig, OptionByte
from ..interfaces import OptionByteResult, OptionByteTransport
from .base import BaseOptionByteAdapter, wait_until

FLASH_BASE = 0x40023C00
FLASH_UNLOCK = FLASH_BASE + 0x04
FLASH_USD_UNLOCK = FLASH_BASE + 0x08
FLASH_STS = FLASH_BASE + 0x0C
FLASH_CTRL = FLASH_BASE + 0x10
FLASH_USD = FLASH_BASE + 0x1C

KEY1 = 0x45670123
KEY2 = 0xCDEF89AB
USD_BASE = 0x1FFFF800
USD_SIZE = 96

CTRL_USDPRGM = 1 << 4
CTRL_USDERS = 1 << 5
CTRL_ERSTR = 1 << 6
CTRL_OPLK = 1 << 7
CTRL_USDULKS = 1 << 9
STS_OBF = 1 << 0
STS_PRGMERR = 1 << 2
STS_EPPERR = 1 << 4
STS_ODF = 1 << 5
STS_CLEAR = STS_PRGMERR | STS_EPPERR | STS_ODF


def _storage_size(profile: OptionConfig) -> int:
    end = USD_SIZE
    for ob in profile.option_bytes:
        if ob.offset is None:
            continue
        if ob.requires_inverse and ob.size <= 8:
            end = max(end, ob.offset + 2)
        else:
            end = max(end, ob.offset + max(1, ob.size // 8))
    return ((end + 3) // 4) * 4


def _offset_table(profile: OptionConfig) -> list[int]:
    """Return byte offset for each option byte, falling back to sequential."""
    offsets: list[int] = []
    cursor = 0
    for ob in profile.option_bytes:
        if ob.offset is not None:
            offsets.append(ob.offset)
            cursor = ob.offset + (2 if (ob.requires_inverse and ob.size <= 8) else max(1, ob.size // 8))
        else:
            offsets.append(cursor)
            cursor += 2 if (ob.requires_inverse and ob.size <= 8) else max(1, ob.size // 8)
    return offsets


def _logical_words(profile: OptionConfig, raw: bytes) -> list[int]:
    words: list[int] = []
    for ob, off in zip(profile.option_bytes, _offset_table(profile)):
        if ob.requires_inverse and ob.size <= 8:
            val = raw[off] if off < len(raw) else 0xFF
        else:
            width = max(1, min(8, (ob.size or 16) // 8))
            chunk = raw[off:off + width]
            val = int.from_bytes(chunk.ljust(width, b"\xff"), "little")
        words.append(val & ((1 << max(1, min(64, ob.size or 16))) - 1))
    return words


def _apply_words(profile: OptionConfig, image: bytearray, words: list[int]) -> None:
    for i, (ob, off) in enumerate(zip(profile.option_bytes, _offset_table(profile))):
        val = int(words[i]) if i < len(words) else 0
        if ob.requires_inverse and ob.size <= 8:
            b = val & 0xFF
            image[off] = b
            if off + 1 < len(image):
                image[off + 1] = (~b) & 0xFF
        else:
            width = max(1, min(8, (ob.size or 16) // 8))
            chunk = (val & ((1 << (width * 8)) - 1)).to_bytes(width, "little")
            image[off:off + width] = chunk


class At32F455OptionAdapter(BaseOptionByteAdapter):
    adapter_id = "at32f455"
    display_name = "AT32F455 USD (FLASH 寄存器编程)"

    def _base(self, profile: OptionConfig) -> int:
        return profile.address or USD_BASE

    def read(self, target: OptionByteTransport, chip: ChipInfo,
             profile: OptionConfig) -> OptionByteResult:
        base = self._base(profile)
        size = _storage_size(profile)
        raw = target.read_memory_block8(base, size)
        words = _logical_words(profile, raw)
        return OptionByteResult(
            words=words, raw=raw,
            detail=f"读取来源: USD @ 0x{base:08X}（经 AHB 总线读取，长度 {size} 字节）",
        )

    def write(self, target: OptionByteTransport, chip: ChipInfo,
              profile: OptionConfig, words: list[int], *,
              flm_path: Path | None = None, reset_after: bool = True) -> OptionByteResult:
        base = self._base(profile)
        size = _storage_size(profile)
        count = len(profile.option_bytes)
        words = (list(words) + [0] * count)[:count]
        offsets = _offset_table(profile)

        # Read current image to preserve untouched slots; if access protection
        # blocks reading, start from erased 0xFF image.
        try:
            old_raw = target.read_memory_block8(base, size)
        except Exception:
            old_raw = b"\xff" * size
        old_raw = old_raw.ljust(size, b"\xff")[:size]
        image = bytearray(old_raw)
        _apply_words(profile, image, words)

        fap_idx = 0
        for i, ob in enumerate(profile.option_bytes):
            if ob.name.strip().upper() == "FAP":
                fap_idx = i
                break
        fap_off = offsets[fap_idx] if offsets else 0
        old_fap = old_raw[fap_off] if fap_off < len(old_raw) else 0xFF
        old_nfap = old_raw[fap_off + 1] if fap_off + 1 < len(old_raw) else 0xFF
        new_fap = int(words[fap_idx]) & 0xFF

        # High-level access protection is irreversible and blocks USD writes.
        try:
            usd_reg = target.read_memory(FLASH_USD)
        except Exception:
            usd_reg = 0
        if (usd_reg & (1 << 26)) or (old_fap == 0xCC and old_nfap == 0x33):
            raise RuntimeError("AT32F455 已启用高级别访问保护（FAP=0xCC / FAP_HL=1），无法解除或修改 USD")
        if new_fap == 0xCC:
            raise RuntimeError("拒绝写入 AT32F455 高级别访问保护 FAP=0xCC（不可恢复）")

        # Wait for idle, clear status flags.
        wait_until(lambda: (target.read_memory(FLASH_STS) & STS_OBF) == 0,
                   timeout=5.0, what="AT32F455 FLASH 空闲等待")
        target.write_memory(FLASH_STS, STS_CLEAR)

        # Unlock main flash and USD.
        target.write_memory(FLASH_UNLOCK, KEY1)
        target.write_memory(FLASH_UNLOCK, KEY2)
        target.write_memory(FLASH_USD_UNLOCK, KEY1)
        target.write_memory(FLASH_USD_UNLOCK, KEY2)
        wait_until(lambda: (target.read_memory(FLASH_CTRL) & CTRL_USDULKS) != 0,
                   timeout=3.0, what="AT32F455 USD 解锁")

        # Erase user system data area.
        ctrl = target.read_memory(FLASH_CTRL)
        target.write_memory(FLASH_CTRL, ctrl | CTRL_USDERS | CTRL_ERSTR)
        wait_until(lambda: (target.read_memory(FLASH_STS) & STS_OBF) == 0,
                   timeout=20.0, what="AT32F455 USD 擦除")
        sts = target.read_memory(FLASH_STS)
        if sts & (STS_PRGMERR | STS_EPPERR):
            target.write_memory(FLASH_STS, STS_CLEAR)
            target.write_memory(FLASH_CTRL, target.read_memory(FLASH_CTRL) & ~CTRL_USDERS)
            raise RuntimeError(f"AT32F455 USD 擦除错误: FLASH_STS=0x{sts:08X}")
        target.write_memory(FLASH_CTRL, target.read_memory(FLASH_CTRL) & ~CTRL_USDERS)
        target.write_memory(FLASH_STS, STS_CLEAR)

        # Program only 32-bit words that carry configured option bytes.
        word_offsets: set[int] = set()
        for ob, off in zip(profile.option_bytes, offsets):
            width = 2 if (ob.requires_inverse and ob.size <= 8) else max(1, ob.size // 8)
            start = off & ~3
            end = (off + width + 3) & ~3
            for wo in range(start, end, 4):
                word_offsets.add(wo)

        target.write_memory(FLASH_CTRL, target.read_memory(FLASH_CTRL) | CTRL_USDPRGM)
        for wo in sorted(word_offsets):
            word = int.from_bytes(image[wo:wo + 4].ljust(4, b"\xff"), "little")
            target.write_memory(base + wo, word)
            wait_until(lambda: (target.read_memory(FLASH_STS) & STS_OBF) == 0,
                       timeout=20.0, what="AT32F455 USD 编程")
            sts = target.read_memory(FLASH_STS)
            if sts & (STS_PRGMERR | STS_EPPERR):
                target.write_memory(FLASH_CTRL, target.read_memory(FLASH_CTRL) & ~CTRL_USDPRGM)
                target.write_memory(FLASH_STS, STS_CLEAR)
                raise RuntimeError(f"AT32F455 USD 编程错误 @ 0x{base + wo:08X}: FLASH_STS=0x{sts:08X}")
        target.write_memory(FLASH_CTRL, target.read_memory(FLASH_CTRL) & ~CTRL_USDPRGM)
        target.write_memory(FLASH_STS, STS_CLEAR)

        # Lock USD and flash controller.
        ctrl = target.read_memory(FLASH_CTRL)
        target.write_memory(FLASH_CTRL, (ctrl & ~CTRL_USDULKS) | CTRL_OPLK)

        if reset_after:
            target.reset()
            time.sleep(0.2)
        expected = _logical_words(profile, bytes(image))
        detail = "AT32F455 USD 已写入。"
        if old_fap != new_fap:
            if old_fap != 0xA5 and new_fap == 0xA5:
                detail += " 已解除低级别访问保护，复位后主 Flash 将被整片擦除，需要重新烧录固件。"
            else:
                detail += f" FAP: 0x{old_fap:02X} -> 0x{new_fap:02X}，复位后生效。"
        try:
            readback = self.read(target, chip, profile)
            for i in range(count):
                if int(readback.words[i]) != int(expected[i]):
                    raise RuntimeError(
                        f"AT32F455 USD 回读不一致 [{i}] {profile.option_bytes[i].name}: "
                        f"读 0x{readback.words[i]:X}, 期望 0x{expected[i]:X}"
                    )
            expected = readback.words
        except RuntimeError:
            raise
        except Exception as exc:
            if old_fap != new_fap:
                detail += "（访问保护状态变化后无法回读 USD）"
            else:
                raise RuntimeError(f"AT32F455 USD 回读失败: {exc}") from exc
        return OptionByteResult(
            words=expected, raw=bytes(image), detail=detail,
        )

    def read_source(self, chip: ChipInfo, profile: OptionConfig) -> str:
        return f"AT32F455 USD @ 0x{self._base(profile):08X}"
