# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Manual hardware test: option-byte read / write / restore via pack profile.

Resolves the target device, sidecar Profile and OptionByteAdapter from the
user's imported CMSIS-Packs (``SupportPackManager``). Exercises the STM32F4
FLASH_OPTCR path: read current values, write the same values, toggle a
harmless field (nRST_STOP 1 -> 0) and restore the original option words.

Example:
    python tests/hardware/test_option_bytes_hw.py --model STM32F407ZG --clock 1000000
"""
from __future__ import annotations

import argparse
import hashlib
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from emberdap.dap import CmsisDapProbe  # noqa: E402
from emberdap.option_hw import STM32F4_OPTCR_ADDR  # noqa: E402
from emberdap.support.pack_manager import SupportPackManager  # noqa: E402
from emberdap.target import CortexMTarget  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", default="STM32F407ZG", help="Pack model, e.g. STM32F407ZG")
    ap.add_argument("--clock", type=int, default=1_000_000, help="SWD clock in Hz")
    ap.add_argument("--probe", default=None, help="Optional CMSIS-DAP unique id")
    ap.add_argument("--backup", default=None,
                    help="Optional full-flash backup to compare against after the test")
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

    backup = None
    if args.backup:
        backup = pathlib.Path(args.backup).read_bytes()

    with CmsisDapProbe.open_first(args.probe) as probe:
        probe.connect("swd", args.clock)
        t = CortexMTarget(probe)
        print("DPIDR=0x%08X CPUID=0x%08X" % (
            probe.read_idcode(), t.read_memory(0xE000ED00)))

        orig_res = adapter.read(t, chip, prof)
        orig_words = list(orig_res.words)
        orig_optcr = t.read_memory(STM32F4_OPTCR_ADDR)
        print("original OPTCR=0x%08X words=%s fields=%s" % (
            orig_optcr, [hex(w) for w in orig_words], prof.decode(orig_words)))
        orig_vals = prof.decode(orig_words)
        assert orig_vals[0]["RDP"] == 0xAA, "unexpected RDP initial level"

        # --- Step 2: same-value write ---
        same_vals = [dict(v) for v in orig_vals]
        same_words = prof.compose(same_vals, base_words=orig_words)
        rb = adapter.write(t, chip, prof, same_words, flm_path=opt_flm, reset_after=True)
        rb_optcr = t.read_memory(STM32F4_OPTCR_ADDR)
        print("[same-value] wrote=%s readback OPTCR=0x%08X words=%s fields=%s" % (
            [hex(w) for w in same_words], rb_optcr,
            [hex(w) for w in rb.words], prof.decode(rb.words)))
        assert prof.decode(rb.words)[0]["RDP"] == 0xAA
        if len(rb.words) > 1:
            assert (rb.words[0] & 0xFFFFFFFE) == (orig_words[0] & 0xFFFFFFFE), (
                "same-value write changed USER/RDP bits")

        # --- Step 3: toggle nRST_STOP 1 -> 0 ---
        toggled = [dict(v) for v in orig_vals]
        toggled[0]["nRST_STOP"] = 0
        t_words = prof.compose(toggled, base_words=orig_words)
        rb2 = adapter.write(t, chip, prof, t_words, flm_path=opt_flm, reset_after=True)
        rb2_optcr = t.read_memory(STM32F4_OPTCR_ADDR)
        dec2 = prof.decode(rb2.words)
        print("[toggle nRST_STOP] wrote=%s readback OPTCR=0x%08X words=%s fields=%s" % (
            [hex(w) for w in t_words], rb2_optcr,
            [hex(w) for w in rb2.words], dec2))
        assert dec2[0]["nRST_STOP"] == 0, "nRST_STOP did not change"
        assert dec2[0]["RDP"] == 0xAA, "RDP changed unexpectedly!"
        if len(dec2) > 1 and "nWPR" in dec2[1]:
            assert dec2[1]["nWPR"] == 0xFFF, "nWPR changed unexpectedly!"
        print("  option memory now:", t.read_memory_block8(0x1FFFC000, 16).hex(" "))

        # --- Step 4: restore original ---
        restore_vals = prof.decode(orig_words)
        restore_words = prof.compose(restore_vals, base_words=rb2.words)
        rb3 = adapter.write(t, chip, prof, restore_words, flm_path=opt_flm, reset_after=True)
        rb3_optcr = t.read_memory(STM32F4_OPTCR_ADDR)
        print("[restore] wrote=%s readback OPTCR=0x%08X words=%s fields=%s" % (
            [hex(w) for w in restore_words], rb3_optcr,
            [hex(w) for w in rb3.words], prof.decode(rb3.words)))
        assert (rb3_optcr & 0xFFFFFFFE) == (orig_optcr & 0xFFFFFFFE), (
            f"OPTCR not restored: 0x{rb3_optcr:08X} vs 0x{orig_optcr:08X}")
        time.sleep(0.2)
        if backup is not None:
            base, size = chip.algoprog[0].flashbase, chip.algoprog[0].flashsize
            cur = t.read_memory_block8(base, size)
            sha = hashlib.sha256(cur).hexdigest()
            print("flash sha256 after opt tests:", sha)
            print("flash matches backup:", cur == backup)
            assert cur == backup, "main flash changed during option-byte tests!"
        probe.disconnect()
    print("OPTION BYTES HW TEST OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
