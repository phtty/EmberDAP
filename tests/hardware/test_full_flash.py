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
print("full test: %d pages, flash size 0x%X" % (len(chunks), algo.size))
with CmsisDapProbe.open_first() as probe:
    probe.connect("swd", 1_000_000)
    t = CortexMTarget(probe)
    fp = FlashProgrammer(t, algo, rambase=chip.rambase, ramsize=chip.ramsize)
    t0=time.time(); fp.erase_chip(); print("erase_chip %.2fs" % (time.time()-t0))
    head = t.read_memory_block8(algo.start, 0x1000)
    print("first 4KB blank after erase_chip:", all(b==0xFF for b in head))
    t0=time.time(); fp.program_pages(chunks); print("program_pages %.2fs" % (time.time()-t0))
    t0=time.time(); ok = fp.verify_pages(chunks); print("verify_pages:", ok, "%.2fs" % (time.time()-t0))
    t.reset(); print("reset sent")
    time.sleep(0.5)
    t0=time.time(); full = t.read_memory_block8(algo.start, algo.size); print("full readback %.2fs" % (time.time()-t0))
    hb = hashlib.sha256(backup).hexdigest(); hf = hashlib.sha256(full).hexdigest()
    print("backup   sha256:", hb)
    print("readback sha256:", hf)
    print("FULL FLASH RESTORE MATCH:", hb == hf)
    print("CPUID after reset: 0x%08X" % t.read_memory(0xE000ED00))
    probe.disconnect()
print("RESULT:", "OK" if (ok and hb == hf) else "FAIL")
