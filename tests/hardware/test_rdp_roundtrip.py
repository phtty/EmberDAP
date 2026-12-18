# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Manual hardware test: STM32F4 RDP Level 0 -> Level 1 -> Level 0 roundtrip.

Uses the pack-resolved STM32F4 OptionByteAdapter (FLASH_OPTCR/AP path) to
lock RDP to Level 1 (0xBB), verifies flash/UID reads are blocked, then unlocks
back to Level 0 (0xAA), which triggers the mandatory mass erase.
This script erases the target's main flash; back up the device beforehand.

Example:
    python tests/hardware/test_rdp_roundtrip.py --model STM32F407ZG --clock 1000000
"""
from __future__ import annotations

import argparse
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from emberdap.dap import CmsisDapProbe, REG  # noqa: E402
from emberdap.option_hw import STM32F4_OPTCR_ADDR  # noqa: E402
from emberdap.support.pack_manager import SupportPackManager  # noqa: E402
from emberdap.target import CortexMTarget  # noqa: E402


def clear_sticky(probe):
    try:
        probe._dev.write_reg(REG.DP_0x0, 0x1E)
        probe._dev.read_reg(REG.DP_0x0)
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", default="STM32F407ZG", help="Pack model, e.g. STM32F407ZG")
    ap.add_argument("--clock", type=int, default=1_000_000, help="SWD clock in Hz")
    ap.add_argument("--probe", default=None, help="Optional CMSIS-DAP unique id")
    args = ap.parse_args(argv)

    db = SupportPackManager().database()
    hits = db.find(args.model) or db.find("STM32F407xG")
    if not hits:
        print(f"model not found in pack database: {args.model}")
        return 2
    chip = hits[0]
    prof = db.option_profile(chip)
    adapter = db.option_adapter(chip)
    opt_flm = db.flm_path(chip.algooptb) if chip.algooptb else None
    if prof is None or adapter is None or opt_flm is None:
        print(f"incomplete option-byte support for {chip.model}: "
              f"profile={prof} adapter={adapter} opt_flm={opt_flm}")
        return 2
    if getattr(adapter, "adapter_id", "") != "stm32f4":
        print(f"this script targets the STM32F4 adapter; got {adapter.adapter_id}")
        return 2

    with CmsisDapProbe.open_first(args.probe) as probe:
        probe.connect("swd", args.clock)
        t = CortexMTarget(probe)
        optcr = t.read_memory(STM32F4_OPTCR_ADDR)
        print("BEFORE: OPTCR=0x%08X" % optcr)
        assert ((optcr >> 8) & 0xFF) == 0xAA, "target must start at RDP Level 0"

        orig_res = adapter.read(t, chip, prof)
        orig_words = list(orig_res.words)
        lock_words = list(orig_words)
        lock_words[0] = (lock_words[0] & ~0xFF00) | 0xBB00

        # --- lock: RDP 0xAA -> 0xBB ---
        t0 = time.time()
        rb = adapter.write(t, chip, prof, lock_words, flm_path=opt_flm, reset_after=True)
        print("LOCK wrote words=%s readback=%s OPTCR=0x%08X (%.2fs)" % (
            [hex(w) for w in lock_words], [hex(w) for w in rb.words],
            t.read_memory(STM32F4_OPTCR_ADDR), time.time() - t0))
        probe.disconnect()
    time.sleep(0.3)

    # --- verify protection active ---
    with CmsisDapProbe.open_first(args.probe) as probe:
        probe.connect("swd", args.clock)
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

        # --- unlock: RDP 0xBB -> 0xAA (mass erase) ---
        t0 = time.time()
        rb = adapter.write(t, chip, prof, orig_words, flm_path=opt_flm, reset_after=True)
        print("UNLOCK wrote words=%s readback=%s (%.2fs)" % (
            [hex(w) for w in orig_words], [hex(w) for w in rb.words], time.time() - t0))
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
