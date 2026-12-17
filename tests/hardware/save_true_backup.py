# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
import hashlib, pathlib, shutil
from daplink_rewrite.flm import parse_flm
from daplink_rewrite.dap import CmsisDapProbe
from daplink_rewrite.target import CortexMTarget
root = pathlib.Path(r"D:\WorkSpace\Source\DAPLinkUtility")
evid = root/"work"/"daplink-utility"/"evidence"
algo = parse_flm(root/"rewrite"/"assets"/"flm"/"STM32F4xx_1024.FLM")
img = algo.image
print("literals:")
for off in range(0x12c, 0x14c, 4):
    print("  0x%03X: 0x%08X" % (off, int.from_bytes(img[off:off+4], "little")))
with CmsisDapProbe.open_first() as probe:
    probe.connect("swd", 1_000_000)
    t = CortexMTarget(probe)
    data = t.read_memory_block8(0x08000000, 0x100000)
    # verify random single-word spots
    import random
    random.seed(7)
    for _ in range(30):
        off = random.randrange(0, 0x100000, 4)
        assert t.read_memory(0x08000000+off).to_bytes(4,"little") == data[off:off+4], hex(off)
    print("random verification OK; sha256=", hashlib.sha256(data).hexdigest())
    true_path = evid/"flash-backup-true-STM32F407xG-310018000347353139343839.bin"
    true_path.write_bytes(data)
    old = evid/"flash-backup-STM32F407xG-310018000347353139343839.bin"
    if old.exists(): old.rename(evid/"flash-backup-corrupt-STM32F407xG.bin")
    print("saved true backup:", true_path, len(data))
    probe.disconnect()
