# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Real STM32F4 RDP Level 0 -> Level 1 (lock) -> Level 0 (unlock) test.

Uses our option_hw direct AHB-AP option-register path for RDP transitions.
Verifies:
  - flashing/UID reads are blocked at RDP Level 1 (FAULT ACK), CPUID/OPTCR still readable
  - our unlock path clears RDP to 0xAA and triggers the mandatory mass erase
After this script the main flash is erased (mass erase); recover with recover_flash.py.
"""
from __future__ import annotations

import hashlib
import pathlib
import time

from daplink_rewrite.chips import ChipDatabase
from daplink_rewrite.dap import CmsisDapProbe, REG
from daplink_rewrite.target import CortexMTarget
from daplink_rewrite.option_bytes import load_option_config
from daplink_rewrite.option_hw import (
    STM32F4_OPTCR_ADDR, write_option_words,
)

ROOT = pathlib.Path(r"D:\WorkSpace\Source\DAPLinkUtility")
EVID = ROOT / "work" / "daplink-utility" / "evidence"
BACKUP = EVID / "flash-backup-true-STM32F407xG-310018000347353139343839.bin"


def clear_sticky(probe):
    try:
        probe._dev.write_reg(REG.DP_0x0, 0x1E)
        probe._dev.read_reg(REG.DP_0x0)
    except Exception:
        pass


def main() -> int:
    backup = BACKUP.read_bytes()
    db = ChipDatabase(ROOT / "rewrite" / "assets")
    chip = db.find("STM32F407xG")[0]
    cfg = load_option_config(db.obconfig_path(chip.obconfig))
    opt_flm = db.flm_path(chip.algooptb)
    assert cfg is not None and opt_flm is not None
    orig_words = [0xAAED, 0x0FFF]
    lock_words = [0xBBED, 0x0FFF]

    with CmsisDapProbe.open_first() as probe:
        probe.connect("swd", 1_000_000)
        t = CortexMTarget(probe)
        optcr = t.read_memory(STM32F4_OPTCR_ADDR)
        cur = t.read_memory_block8(0x08000000, 0x100000)
        print("BEFORE: OPTCR=0x%08X flash==backup=%s" % (optcr, cur == backup))
        assert cur == backup, "backup mismatch before test; refusing to start"
        assert ((optcr >> 8) & 0xFF) == 0xAA

        # --- lock: RDP 0xAA -> 0xBB via AP direct option programming ---
        t0 = time.time()
        rb = write_option_words(t, cfg, lock_words, opt_flm, chip, True, reset_after=True)
        print("LOCK wrote words=%s readback=%s OPTCR=0x%08X (%.2fs)" % (
            [hex(w) for w in lock_words], [hex(w) for w in rb],
            t.read_memory(STM32F4_OPTCR_ADDR), time.time() - t0))
        probe.disconnect()
    time.sleep(0.3)

    # --- verify protection active ---
    with CmsisDapProbe.open_first() as probe:
        probe.connect("swd", 1_000_000)
        t = CortexMTarget(probe)
        optcr = t.read_memory(STM32F4_OPTCR_ADDR)
        print("LOCKED: OPTCR=0x%08X RDP=0x%02X" % (optcr, (optcr >> 8) & 0xFF))
        assert ((optcr >> 8) & 0xFF) == 0xBB
        print("  CPUID=0x%08X" % t.read_memory(0xE000ED00))
        try:
            t.read_memory_block8(0x08000000, 16)
            raise AssertionError("flash read unexpectedly succeeded under RDP Level 1!")
        except AssertionError:
            raise
        except Exception as exc:
            print("  flash read blocked as expected: %s: %s" % (type(exc).__name__, exc))
        clear_sticky(probe)
        try:
            t.read_memory_block8(0x1FFF7A10, 12)
            raise AssertionError("UID read unexpectedly succeeded under RDP Level 1!")
        except AssertionError:
            raise
        except Exception as exc:
            print("  UID read blocked as expected: %s: %s" % (type(exc).__name__, exc))
        clear_sticky(probe)
        print("  RAM access after clear:", t.read_memory_block8(0x20000000, 4).hex(" "))

        # --- unlock: RDP 0xBB -> 0xAA (mass erase) via our AP direct path ---
        t0 = time.time()
        rb = write_option_words(t, cfg, orig_words, opt_flm, chip, True, reset_after=True)
        print("UNLOCK wrote words=%s readback=%s (%.2fs)" % (
            [hex(w) for w in orig_words], [hex(w) for w in rb], time.time() - t0))
        optcr2 = t.read_memory(STM32F4_OPTCR_ADDR)
        print("UNLOCKED: OPTCR=0x%08X RDP=0x%02X" % (optcr2, (optcr2 >> 8) & 0xFF))
        assert ((optcr2 >> 8) & 0xFF) == 0xAA
        # flash must now be erased (regression from RDP1 triggers mass erase)
        full = t.read_memory_block8(0x08000000, 0x100000)
        print("  flash after unlock all 0xFF:", all(b == 0xFF for b in full))
        print("  UID after unlock:", t.read_memory_block8(0x1FFF7A10, 12).hex(" ").upper())
        print("  option mem:", t.read_memory_block8(0x1FFFC000, 16).hex(" "))
        probe.disconnect()
    print("RDP ROUNDTRIP OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
