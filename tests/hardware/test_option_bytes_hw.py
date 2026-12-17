# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Real-target option-byte write test (STM32F407xG), restores original options.

Steps:
 1. Read current FLASH_OPTCR via our option_hw helper.
 2. Write the same option words back (exercises full OPT-FLM program path).
 3. Toggle a harmless field (nRST_STOP 1 -> 0), verify via readback.
 4. Restore original option words, verify OPTCR exactly equals original.
 5. Verify main flash is still byte-identical to the saved backup.
"""
from __future__ import annotations

import hashlib
import pathlib
import time

from daplink_rewrite.chips import ChipDatabase
from daplink_rewrite.dap import CmsisDapProbe
from daplink_rewrite.target import CortexMTarget
from daplink_rewrite.option_bytes import load_option_config
from daplink_rewrite.option_hw import (
    is_stm32f4_opt_flm, read_option_words, write_option_words,
    STM32F4_OPTCR_ADDR,
)

ROOT = pathlib.Path(r"D:\WorkSpace\Source\DAPLinkUtility")
EVID = ROOT / "work" / "daplink-utility" / "evidence"
BACKUP = EVID / "flash-backup-true-STM32F407xG-310018000347353139343839.bin"


def main() -> int:
    backup = BACKUP.read_bytes()
    db = ChipDatabase(ROOT / "rewrite" / "assets")
    chip = db.find("STM32F407xG")[0]
    cfg = load_option_config(db.obconfig_path(chip.obconfig))
    opt_flm = db.flm_path(chip.algooptb)
    stm32f4 = is_stm32f4_opt_flm(opt_flm.name)
    assert cfg is not None and stm32f4

    with CmsisDapProbe.open_first() as probe:
        probe.connect("swd", 1_000_000)
        t = CortexMTarget(probe)
        print("DPIDR=0x%08X CPUID=0x%08X" % (probe.read_idcode(), t.read_memory(0xE000ED00)))

        orig_words, orig_raw = read_option_words(t, cfg, True)
        orig_optcr = t.read_memory(STM32F4_OPTCR_ADDR)
        print("original OPTCR=0x%08X words=%s fields=%s" % (
            orig_optcr, [hex(w) for w in orig_words], cfg.decode(orig_words)))
        assert cfg.decode(orig_words)[0]["RDP"] == 0xAA, "unexpected RDP initial level"
        orig_vals = cfg.decode(orig_words)

        # --- Step 2: same-value write ---
        same_vals = [dict(v) for v in orig_vals]
        same_words = cfg.compose(same_vals, base_words=orig_words)
        rb_words = write_option_words(t, cfg, same_words, opt_flm, chip, True, reset_after=True)
        rb_optcr = t.read_memory(STM32F4_OPTCR_ADDR)
        print("[same-value] wrote=%s readback OPTCR=0x%08X words=%s fields=%s" % (
            [hex(w) for w in same_words], rb_optcr, [hex(w) for w in rb_words], cfg.decode(rb_words)))
        assert cfg.decode(rb_words)[0]["RDP"] == 0xAA
        assert rb_words[0] & 0xFFFFFFFE == orig_words[0] & 0xFFFFFFFE, "same-value write changed USER/RDP bits"

        # --- Step 3: toggle nRST_STOP 1 -> 0 ---
        toggled = [dict(v) for v in orig_vals]
        toggled[0]["nRST_STOP"] = 0
        t_words = cfg.compose(toggled, base_words=orig_words)
        rb2_words = write_option_words(t, cfg, t_words, opt_flm, chip, True, reset_after=True)
        rb2_optcr = t.read_memory(STM32F4_OPTCR_ADDR)
        dec2 = cfg.decode(rb2_words)
        print("[toggle nRST_STOP] wrote=%s readback OPTCR=0x%08X words=%s fields=%s" % (
            [hex(w) for w in t_words], rb2_optcr, [hex(w) for w in rb2_words], dec2))
        assert dec2[0]["nRST_STOP"] == 0, "nRST_STOP did not change"
        assert dec2[0]["RDP"] == 0xAA, "RDP changed unexpectedly!"
        assert dec2[1]["nWPR"] == 0xFFF, "nWPR changed unexpectedly!"
        opt_mem = t.read_memory_block8(0x1FFFC000, 16)
        print("  option memory now:", opt_mem.hex(" "))

        # --- Step 4: restore original ---
        restore_vals = cfg.decode(orig_words)
        restore_words = cfg.compose(restore_vals, base_words=rb2_words)
        rb3_words = write_option_words(t, cfg, restore_words, opt_flm, chip, True, reset_after=True)
        rb3_optcr = t.read_memory(STM32F4_OPTCR_ADDR)
        print("[restore] wrote=%s readback OPTCR=0x%08X words=%s fields=%s" % (
            [hex(w) for w in restore_words], rb3_optcr, [hex(w) for w in rb3_words], cfg.decode(rb3_words)))
        assert (rb3_optcr & 0xFFFFFFFE) == (orig_optcr & 0xFFFFFFFE), (
            f"OPTCR not restored: 0x{rb3_optcr:08X} vs 0x{orig_optcr:08X}")
        # reset has been issued by write_option_words; allow target to run
        time.sleep(0.2)
        cur = t.read_memory_block8(0x08000000, 0x100000)
        sha = hashlib.sha256(cur).hexdigest()
        print("flash sha256 after opt tests:", sha)
        print("flash matches backup:", cur == backup)
        assert cur == backup, "main flash changed during option-byte tests!"
        probe.disconnect()
    print("OPTION BYTES HW TEST OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
