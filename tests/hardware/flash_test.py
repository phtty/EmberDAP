# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Real-target flash test using a previously saved full-flash backup.

Usage: python flash_test.py sector|full
Both modes write the exact backup data back to the target, so the original
firmware is restored at the end.
"""
from __future__ import annotations

import hashlib
import pathlib
import sys
import time

from daplink_rewrite.chips import ChipDatabase
from daplink_rewrite.dap import CmsisDapProbe
from daplink_rewrite.flm import parse_flm
from daplink_rewrite.flash_runner import FlashProgrammer
from daplink_rewrite.target import CortexMTarget

ROOT = pathlib.Path(r"D:\WorkSpace\Source\DAPLinkUtility")
EVID = ROOT / "work" / "daplink-utility" / "evidence"
BACKUP = EVID / "flash-backup-STM32F407xG-310018000347353139343839.bin"


def main() -> int:
    stage = sys.argv[1] if len(sys.argv) > 1 else "sector"
    backup = BACKUP.read_bytes()
    assert len(backup) == 0x100000
    db = ChipDatabase(ROOT / "rewrite" / "assets")
    chip = db.find("STM32F407xG")[0]
    algo = parse_flm(db.flm_path(chip.algoprog[0].algorithm))
    page = algo.page_size
    print(f"chip={chip.model} algo={algo.path.name} flash=0x{algo.start:08X}+0x{algo.size:X} page=0x{page:X}")

    with CmsisDapProbe.open_first() as probe:
        probe.connect("swd", 1_000_000)
        t = CortexMTarget(probe)
        print("DPIDR=0x%08X CPUID=0x%08X" % (probe.read_idcode(), t.read_memory(0xE000ED00)))
        fp = FlashProgrammer(t, algo, rambase=chip.rambase, ramsize=chip.ramsize)
        print("layout: stack=0x%08X buf=0x%08X code=0x%08X stub=0x%08X static=0x%08X end=0x%08X" % (
            fp.begin_stack, fp.buffer_addr, fp.code_addr, fp.stub_addr, fp.static_base, fp.end_used))

        if stage == "sector":
            sec = algo.sectors[-1]
            start, size = sec.start, sec.size
            off = start - algo.start
            data = backup[off:off + size]
            chunks = [(start + i, data[i:i + page]) for i in range(0, size, page)]
            print(f"[sector] erase 0x{start:08X} size 0x{size:X}; program {len(chunks)} pages")
            t0 = time.time()
            fp.erase_sectors([sec])
            print("  erase done %.2fs" % (time.time() - t0))
            blank = t.read_memory_block8(start, size)
            print("  blank check all 0xFF:", all(b == 0xFF for b in blank), "non-FF count:", sum(1 for b in blank if b != 0xFF))
            t0 = time.time()
            fp.program_pages(chunks)
            print("  program done %.2fs" % (time.time() - t0))
            t0 = time.time()
            ok = fp.verify_pages(chunks)
            print("  verify:", ok, "%.2fs" % (time.time() - t0))
            t.reset()
            print("  reset done")
            probe.disconnect()
            return 0 if ok else 1

        if stage == "full":
            chunks = [(algo.start + i, backup[i:i + page]) for i in range(0, algo.size, page)]
            print(f"[full] erase chip; program {len(chunks)} pages")
            t0 = time.time()
            fp.erase_chip()
            print("  erase chip done %.2fs" % (time.time() - t0))
            blank = t.read_memory_block8(algo.start, 1024)
            print("  first 1KB blank:", all(b == 0xFF for b in blank))
            t0 = time.time()
            fp.program_pages(chunks)
            print("  program done %.2fs" % (time.time() - t0))
            t0 = time.time()
            ok = fp.verify_pages(chunks)
            print("  verify pages:", ok, "%.2fs" % (time.time() - t0))
            t.reset()
            print("  reset done")
            time.sleep(0.3)
            readback = t.read_memory_block8(algo.start, algo.size)
            hb = hashlib.sha256(backup).hexdigest()
            hr = hashlib.sha256(readback).hexdigest()
            print("backup sha256  :", hb)
            print("readback sha256:", hr)
            same = hb == hr
            print("FULL FLASH RESTORE MATCH:", same)
            probe.disconnect()
            return 0 if (ok and same) else 1

    print("unknown stage", stage)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
