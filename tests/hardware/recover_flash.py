# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
import pathlib, time, hashlib
from daplink_rewrite.dap import CmsisDapProbe
from daplink_rewrite.target import CortexMTarget
from daplink_rewrite.chips import ChipDatabase
from daplink_rewrite.flm import parse_flm
from daplink_rewrite.flash_runner import FlashProgrammer
root = pathlib.Path(r"D:\WorkSpace\Source\DAPLinkUtility")
evid = root/"work"/"daplink-utility"/"evidence"
db = ChipDatabase(root/"rewrite"/"assets"); chip = db.find("STM32F407xG")[0]
algo = parse_flm(db.flm_path(chip.algoprog[0].algorithm))
backup = (evid/"flash-backup-true-STM32F407xG-310018000347353139343839.bin").read_bytes()
page = algo.page_size
chunks = [(algo.start+i, backup[i:i+page]) for i in range(0, algo.size, page)]
print("recovery: programming %d pages (%d bytes)" % (len(chunks), algo.size))
with CmsisDapProbe.open_first() as probe:
    probe.connect("swd", 1_000_000)
    t = CortexMTarget(probe)
    print("starting DHCSR=0x%08X" % t.read_dhcsr())
    fp = FlashProgrammer(t, algo, rambase=chip.rambase, ramsize=chip.ramsize)
    err = None
    t0=time.time()
    try:
        fp.program_pages(chunks)
        print("program_pages done %.2fs" % (time.time()-t0))
    except Exception as e:
        err = e
        print("program_pages raised after %.2fs: %s: %s" % (time.time()-t0, type(e).__name__, e))
    try:
        t.halt()
    except Exception as e:
        print("halt after program:", e)
    try:
        print("DHCSR now=0x%08X FLASH_SR=0x%08X FLASH_CR=0x%08X" % (t.read_dhcsr(), t.read_memory(0x40023C0C), t.read_memory(0x40023C10)))
    except Exception as e:
        print("regs read error:", e)
    ok = fp.verify_pages(chunks)
    print("verify_pages:", ok)
    t.reset(); print("reset sent")
    time.sleep(0.5)
    full = t.read_memory_block8(algo.start, algo.size)
    hb = hashlib.sha256(backup).hexdigest(); hf = hashlib.sha256(full).hexdigest()
    print("backup   sha256:", hb)
    print("readback sha256:", hf)
    print("RESTORE MATCH:", hb == hf)
    print("CPUID after reset: 0x%08X" % t.read_memory(0xE000ED00))
    probe.disconnect()
print("RESULT:", "OK" if (ok and hb == hf) else "FAIL")
