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
sec = algo.sectors[4]; start, size = sec.start, sec.size; page = algo.page_size
print("sector 4: start=0x%08X size=0x%X" % (start, size))
data = backup[start-algo.start:start-algo.start+size]
chunks = [(start+i, data[i:i+page]) for i in range(0, size, page)]
print("non-FF bytes in this sector:", sum(1 for b in data if b != 0xFF), "pages:", len(chunks))
with CmsisDapProbe.open_first() as probe:
    probe.connect("swd", 1_000_000)
    t = CortexMTarget(probe)
    fp = FlashProgrammer(t, algo, rambase=chip.rambase, ramsize=chip.ramsize)
    t0=time.time(); fp.erase_sectors([sec]); print("erase %.2fs" % (time.time()-t0))
    after_erase = t.read_memory_block8(start, size)
    print("blank after erase:", all(b==0xFF for b in after_erase))
    t0=time.time(); fp.program_pages(chunks); print("program %.2fs" % (time.time()-t0))
    t0=time.time(); ok = fp.verify_pages(chunks); print("verify:", ok, "%.2fs" % (time.time()-t0))
    t0=time.time(); full = t.read_memory_block8(0x08000000, 0x100000); print("full read %.2fs" % (time.time()-t0))
    hb = hashlib.sha256(backup).hexdigest(); hf = hashlib.sha256(full).hexdigest()
    print("backup   sha256:", hb)
    print("readback sha256:", hf)
    print("FULL MATCH:", hb == hf)
    t.reset()
    probe.disconnect()
print("RESULT:", "OK" if (ok and hb == hf) else "FAIL")
