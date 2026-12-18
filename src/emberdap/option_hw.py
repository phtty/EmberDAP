# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""STM32F2/F4 option-byte hardware helpers.

STM32F2/F4 option-byte FLM (``*_OPT.FLM``) does not program the option-byte
memory like normal flash.  Its ``ProgramPage()`` takes the first 32-bit word
from the data buffer and writes it to FLASH_OPTCR (0x40023C14), masked with
0xCFFFFFFC and with OPTSTRT set.  The matching read source is therefore
FLASH_OPTCR itself, not the value/complement layout visible at 0x1FFFC000.

The option words for this adapter are the two 16-bit half-words of FLASH_OPTCR
(low half-word first); the helpers below are STM32F4-specific and must not be
used for other memory-mapped option layouts.
"""
from __future__ import annotations

import time
from pathlib import Path

from .option_bytes import OptionConfig

STM32F4_OPTCR_ADDR = 0x40023C14
STM32F4_OPTCR_MASK = 0xCFFFFFFC
STM32F4_FLASH_OPTKEYR = 0x40023C08
STM32F4_FLASH_SR = 0x40023C0C
STM32F4_OPTKEY1 = 0x08192A3B
STM32F4_OPTKEY2 = 0x4C5D6E7F


def is_stm32f4_opt_flm(name: str | None) -> bool:
    """Return True when *name* looks like an STM32F2/F4 option-byte FLM."""
    n = (name or "").upper()
    return "STM32F4" in n or "STM32F2" in n


def stm32f4_words_to_bytes(words: list[int]) -> bytes:
    """Pack STM32F4 option half-words (16-bit, low half first) little-endian."""
    return b"".join((int(w) & 0xFFFF).to_bytes(2, "little") for w in words)


def stm32f4_bytes_to_words(data: bytes, word_count: int) -> list[int]:
    """Split STM32F4 OPTCR bytes into 16-bit option half-words."""
    return [
        int.from_bytes(data[2 * i:2 * i + 2], "little")
        for i in range(word_count)
    ]


def read_stm32f4_option_words(
    target,
    cfg: OptionConfig,
) -> tuple[list[int], bytes]:
    """Read FLASH_OPTCR and decode it into the profile's option half-words."""
    raw = target.read_memory_block8(STM32F4_OPTCR_ADDR, 4)
    return stm32f4_bytes_to_words(raw, cfg.word_count), raw


def program_stm32f4_optcr_ap(target, new_optcr: int, timeout: float = 40.0) -> int:
    """Program STM32F4 option bytes by writing FLASH_OPTKEYR/FLASH_OPTCR via AHB-AP.

    This works at RDP Level 1 where execution/debug access to flash/RAM is
    restricted (the same mechanism OpenOCD's stm32f2x unlock uses). Writing a
    Level-1 RDP value back to Level 0 triggers the mandatory mass erase.
    Returns OPTCR after relocking option control.
    """
    # Clear option programming error flags (write-1-to-clear bits 7:4).
    try:
        sr = target.read_memory(STM32F4_FLASH_SR)
        if sr & 0xF0:
            target.write_memory(STM32F4_FLASH_SR, sr | 0xF0)
    except Exception:
        pass
    target.write_memory(STM32F4_FLASH_OPTKEYR, STM32F4_OPTKEY1)
    target.write_memory(STM32F4_FLASH_OPTKEYR, STM32F4_OPTKEY2)
    val = (new_optcr & STM32F4_OPTCR_MASK) | 2  # OPTLOCK=0, OPTSTRT=1
    target.write_memory(STM32F4_OPTCR_ADDR, val)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        sr = target.read_memory(STM32F4_FLASH_SR)
        if not (sr & 0x10000):  # BSY
            break
        time.sleep(0.01)
    else:
        raise TimeoutError("STM32F4 option programming timeout (mass erase still busy?)")
    sr = target.read_memory(STM32F4_FLASH_SR)
    if sr & 0xF0:
        target.write_memory(STM32F4_FLASH_SR, sr | 0xF0)
        raise RuntimeError(f"STM32F4 option programming error: FLASH_SR=0x{sr:08X}")
    locked = target.read_memory(STM32F4_OPTCR_ADDR) | 1
    target.write_memory(STM32F4_OPTCR_ADDR, locked)
    return target.read_memory(STM32F4_OPTCR_ADDR)


def write_stm32f4_option_words(
    target,
    cfg: OptionConfig,
    words: list[int],
    opt_flm_path: Path | str,
    chip,
    reset_after: bool = True,
) -> list[int]:
    """Program STM32F4 option words via the OPT FLM or direct OPTCR access.

    Returns the option words read back from FLASH_OPTCR.
    """
    data = stm32f4_words_to_bytes(words)
    low = int(words[0]) & 0xFFFF if words else 0
    high = int(words[1]) & 0xFFFF if len(words) > 1 else 0
    expected = (high << 16) | low
    cur_optcr = target.read_memory(STM32F4_OPTCR_ADDR)
    cur_rdp = (cur_optcr >> 8) & 0xFF
    new_rdp = (expected >> 8) & 0xFF
    if cur_rdp == 0xCC:
        raise RuntimeError("RDP Level 2 is permanently locked and cannot be unlocked")
    if cur_rdp != 0xAA or new_rdp != cur_rdp:
        # Changing RDP level (or writing while protected) must go through
        # direct option register access; FLM execution is unreliable while
        # the debug protection / lock state is active.
        actual = program_stm32f4_optcr_ap(target, expected)
        if reset_after:
            target.reset()
            time.sleep(0.15)
            actual = target.read_memory(STM32F4_OPTCR_ADDR)
        return stm32f4_bytes_to_words(actual.to_bytes(4, "little"), cfg.word_count)
    from .flm import parse_flm
    from .flash_runner import FlashProgrammer

    algo = parse_flm(opt_flm_path)
    fp = FlashProgrammer(target, algo, rambase=chip.rambase, ramsize=chip.ramsize)
    fp.program_page(cfg.address, data)
    actual = target.read_memory(STM32F4_OPTCR_ADDR)
    if (actual & STM32F4_OPTCR_MASK) != (expected & STM32F4_OPTCR_MASK):
        raise RuntimeError(
            f"OPTCR verify mismatch: read 0x{actual:08X}, expected 0x{expected:08X}"
        )
    if reset_after:
        target.reset()
        time.sleep(0.1)
        actual = target.read_memory(STM32F4_OPTCR_ADDR)
    raw = actual.to_bytes(4, "little")
    return stm32f4_bytes_to_words(raw, cfg.word_count)
