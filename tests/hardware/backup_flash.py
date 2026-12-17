# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
import hashlib, pathlib, time
from daplink_rewrite.dap import CmsisDapProbe
from daplink_rewrite.target import CortexMTarget
from daplink_rewrite.chips import ChipDatabase
from daplink_rewrite.flm import parse_flm
root = pathlib.Path(r"D:\WorkSpace\Source\DAPLinkUtility")
db = ChipDatabase(root/"rewrite"/"assets")
chip = db.find("STM32F407xG")[0]
algo = parse_flm(db.flm_path(chip.algoprog[0].algorithm))
print("chip:", chip.model, "flash: 0x%08X size 0x%X page 0x%X" % (algo.start, algo.size, algo.page_size))
with CmsisDapProbe.open_first() as probe:
    probe.connect("swd", 1_000_000)
    t = CortexMTarget(probe)
    print("DPIDR=0x%08X CPUID=0x%08X" % (probe.read_idcode(), t.read_memory(0xE000ED00)))
    uid = t.read_uid(chip.uid_addr, chip.uid_size)
    print("UID:", uid.hex(" ").upper())
    t0=time.time(); d1 = t.read_memory_block8(algo.start, algo.size); dt1=time.time()-t0
    t0=time.time(); d2 = t.read_memory_block8(algo.start, algo.size); dt2=time.time()-t0
    h1 = hashlib.sha256(d1).hexdigest(); h2 = hashlib.sha256(d2).hexdigest()
    print("read1 %.2fs sha256=%s" % (dt1, h1))
    print("read2 %.2fs sha256=%s" % (dt2, h2))
    assert h1 == h2, "backup reads mismatch!"
    out = root/"work"/"daplink-utility"/"evidence"/("flash-backup-STM32F407xG-"+uid.hex()+".bin")
    out.write_bytes(d1)
    print("backup saved:", out, len(d1), "bytes")
    # read-only option bytes raw
    try:
        ob = t.read_memory_block8(0x1FFFC000, 4)
        print("option bytes raw:", ob.hex(" ").upper())
    except Exception as e:
        print("option bytes read failed:", e)
    probe.disconnect()
print("BACKUP OK")
