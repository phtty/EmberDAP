# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Hardware access helpers for option-byte configuration.

STM32F2/F4 option-byte FLM (`*_OPT.FLM`) does not program the option-byte
memory like normal flash. Its ProgramPage() takes the first 32-bit word from
the data buffer and writes it to FLASH_OPTCR (0x40023C14), masked with
0xCFFFFFFC and with OPTSTRT set. The matching read source is therefore
FLASH_OPTCR itself, not the value/complement layout visible at 0x1FFFC000.
"""
from __future__ import annotations

import time

from .option_bytes import OptionConfig

STM32F4_OPTCR_ADDR = 0x40023C14
STM32F4_OPTCR_MASK = 0xCFFFFFFC
STM32F4_FLASH_OPTKEYR = 0x40023C08
STM32F4_FLASH_SR = 0x40023C0C
STM32F4_OPTKEY1 = 0x08192A3B
STM32F4_OPTKEY2 = 0x4C5D6E7F


def is_stm32f4_opt_flm(name: str | None) -> bool:
    n = (name or "").upper()
    return "STM32F4" in n or "STM32F2" in n


def read_option_words(target, cfg: OptionConfig, stm32f4: bool) -> tuple[list[int], bytes]:
    if stm32f4:
        raw = target.read_memory_block8(STM32F4_OPTCR_ADDR, 4)
    else:
        raw = target.read_memory_block8(cfg.address, cfg.byte_size)
    return cfg.bytes_to_words(raw), raw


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


def write_option_words(target, cfg: OptionConfig, words: list[int], opt_flm_path,
                       chip, stm32f4: bool, reset_after: bool = True):
    """Program option words via the OPT FLM. Returns option words read back."""
    from .flm import parse_flm
    from .flash_runner import FlashProgrammer

    algo = parse_flm(opt_flm_path)
    fp = FlashProgrammer(target, algo, rambase=chip.rambase, ramsize=chip.ramsize)
    data = cfg.words_to_bytes(words)
    if stm32f4:
        expected = (words[1] << 16) | words[0]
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
            return cfg.bytes_to_words(actual.to_bytes(4, "little"))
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
        return cfg.bytes_to_words(raw)
    # Generic path: erase the option flash sector(s), then program and verify.
    fp.erase_sectors(algo.sectors)
    prog_len = max(algo.page_size, len(data))
    padded = data + b"\xff" * (prog_len - len(data))
    fp.program_page(cfg.address, padded[:algo.page_size])
    readback = target.read_memory_block8(cfg.address, len(data))
    if readback != data:
        raise RuntimeError(f"readback mismatch: {readback.hex()} != {data.hex()}")
    if reset_after:
        target.reset()
        time.sleep(0.1)
    return cfg.bytes_to_words(readback)
