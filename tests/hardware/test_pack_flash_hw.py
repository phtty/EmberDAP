# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Manual hardware test: Pack/Profile resolved main-flash read/erase/program/verify.

Always reads and saves a full flash backup before modifying the target. The
``sector`` mode touches only the last flash sector and restores it; ``full``
mode performs EraseChip + full backup restore and is intentionally slower.
Evidence (backup + metadata) is written to ``--evidence-dir`` (default:
``build/hw-evidence`` inside the repository).

Example (AT32F437ZMT7 at 4 MHz):
    python tests/hardware/test_pack_flash_hw.py --model AT32F437ZMT7 \
        --mode sector --clock 4000000
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from emberdap.dap import CmsisDapProbe  # noqa: E402
from emberdap.flash_runner import FlashProgrammer  # noqa: E402
from emberdap.flm import FlashSector, parse_flm  # noqa: E402
from emberdap.support.pack_manager import SupportPackManager  # noqa: E402
from emberdap.target import CortexMTarget  # noqa: E402


def _log(*args) -> None:
    print(*args, flush=True)


def _source_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--model", required=True, help="Exact pack model, e.g. AT32F437ZMT7")
    ap.add_argument("--mode", choices=("sector", "full"), default="sector")
    ap.add_argument("--clock", type=int, default=1_000_000, help="SWD clock in Hz")
    ap.add_argument("--probe", default=None, help="Optional CMSIS-DAP unique id")
    ap.add_argument(
        "--evidence-dir",
        default=str(ROOT / "build" / "hw-evidence"),
        help="Directory for flash backups and metadata (default: build/hw-evidence)",
    )
    args = ap.parse_args(argv)

    evid = pathlib.Path(args.evidence_dir)
    evid.mkdir(parents=True, exist_ok=True)

    db = SupportPackManager().database()
    hits = db.find(args.model)
    if not hits:
        _log(f"model not found in pack database: {args.model}")
        return 2
    chip = hits[0]
    prof = db.option_profile(chip)
    opt_adapter = db.option_adapter(chip)
    if not chip.algoprog or prof is None or opt_adapter is None:
        _log(f"incomplete support for {chip.model}: algos={len(chip.algoprog)} profile={prof} adapter={opt_adapter}")
        return 2
    algo = parse_flm(db.flm_path(chip.algoprog[0].algorithm))
    base, size = chip.algoprog[0].flashbase, chip.algoprog[0].flashsize
    page = algo.page_size
    _log(f"chip={chip.model} flash=0x{base:08X}+0x{size:X} page={page} "
         f"sectors={len(algo.sectors)} ram=0x{chip.rambase:X}/0x{chip.ramsize:X}")

    def open_probe():
        p = CmsisDapProbe.open_first(args.probe)
        p.connect("swd", args.clock)
        return p, CortexMTarget(p)

    probe, t = open_probe()
    try:
        if args.mode == "full" and args.clock > 1_000_000:
            _log("note: full-chip programming >1 MHz requires a stable probe (e.g. Horco); "
                 "onboard DAPLink may hit transfer errors, use 1 MHz for it")
        try:
            uid = t.read_uid(chip.uid_addr, chip.uid_size)
            uid_hex = uid.hex()
            _log(f"DPIDR=0x{probe.read_idcode():08X} CPUID=0x{t.read_memory(0xE000ED00):08X} "
                 f"UID={uid.hex(' ').upper()}")
            opts_before = opt_adapter.read(t, chip, prof)
            _log(f"options before: {opts_before.raw.hex(' ')}")
            t0 = time.time()
            backup = t.read_memory_block8(base, size)
            _log(f"full read: {len(backup)} bytes in {time.time() - t0:.1f}s "
                 f"sha256={_source_bytes(backup)}")
            assert len(backup) == size
            backup_path = evid / f"flash-backup-{chip.model}-{uid_hex}.bin"
            backup_path.write_bytes(backup)
            meta_path = backup_path.with_suffix(".json")
            meta_path.write_text(json.dumps({
                "model": chip.model,
                "uid": uid_hex,
                "flash_base": hex(base),
                "flash_size": hex(size),
                "flash_sha256": _source_bytes(backup),
                "flm": chip.algoprog[0].algorithm,
                "options_words": [hex(w) for w in opts_before.words],
                "options_raw": opts_before.raw.hex(),
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            _log(f"backup saved: {backup_path}")
            fp = FlashProgrammer(t, algo, rambase=chip.rambase, ramsize=chip.ramsize,
                                 log=_log)

            def check_full(label: str) -> None:
                t0 = time.time()
                data = t.read_memory_block8(base, size)
                got = _source_bytes(data)
                expected = _source_bytes(backup)
                _log(f"{label} full read {time.time() - t0:.1f}s sha256={got} match={got == expected}")
                if got != expected:
                    raise RuntimeError(f"{label}: flash hash differs from backup")

            if args.mode == "sector":
                sec = algo.sectors[-1]
                _log(f"sector test: 0x{sec.start:08X} size=0x{sec.size:X}")
                orig = backup[sec.start - base:sec.start - base + sec.size]
                try:
                    t0 = time.time(); fp.erase_sector(sec.start)
                    erased = t.read_memory_block8(sec.start, sec.size)
                    blank = all(b == 0xFF for b in erased)
                    _log(f"erase_sector {time.time() - t0:.2f}s blank={blank}")
                    assert blank
                    pattern = bytes(((i * 37 + 0xA5) & 0xFF) for i in range(sec.size))
                    chunks = [(sec.start + off, pattern[off:off + page])
                              for off in range(0, sec.size, page)]
                    t0 = time.time(); fp.program_pages(chunks)
                    ok = t.read_memory_block8(sec.start, sec.size) == pattern
                    _log(f"program/verify {time.time() - t0:.2f}s ok={ok}")
                    assert ok
                    t0 = time.time(); fp.erase_sector(sec.start)
                    blank2 = all(b == 0xFF for b in t.read_memory_block8(sec.start, sec.size))
                    _log(f"second erase_sector {time.time() - t0:.2f}s blank={blank2}")
                    assert blank2
                finally:
                    try:
                        fp.erase_sector(sec.start)
                        chunks = [(sec.start + off, orig[off:off + page])
                                  for off in range(0, sec.size, page)]
                        fp.program_pages(chunks)
                        restored = t.read_memory_block8(sec.start, sec.size) == orig
                        _log(f"sector restore match={restored}")
                        assert restored
                    except Exception as exc:  # noqa: BLE001
                        _log(f"sector restore error: {type(exc).__name__}: {exc}")
                check_full("sector-restore")
            else:
                cur = t.read_memory_block8(base, size)
                if _source_bytes(cur) != _source_bytes(backup):
                    raise RuntimeError("current flash differs from backup; aborting full erase")
                chunks = [(base + off, backup[off:off + page])
                          for off in range(0, size, page)]
                restored = False
                try:
                    t0 = time.time(); fp.erase_chip()
                    _log(f"erase_chip {time.time() - t0:.2f}s")
                    blank = t.read_memory_block8(base, size)
                    nonff = sum(1 for b in blank if b != 0xFF)
                    _log(f"after EraseChip non-FF={nonff}")
                    assert nonff == 0
                    idx = 0
                    failures = 0
                    batch_size = 32
                    batch_start = time.time()
                    while idx < len(chunks):
                        batch = chunks[idx:idx + batch_size]
                        try:
                            fp.program_pages(batch)
                            idx += len(batch)
                            if idx % (batch_size * 4) == 0 or idx == len(chunks):
                                _log(f"program progress {idx}/{len(chunks)} pages "
                                     f"({time.time() - batch_start:.1f}s)")
                        except Exception as exc:  # noqa: BLE001
                            failures += 1
                            _log(f"program error at page {idx} (0x{chunks[idx][0]:08X}): "
                                 f"{type(exc).__name__}: {exc}")
                            if failures > 8:
                                raise
                            try:
                                probe.disconnect(); probe.close()
                            except Exception:
                                pass
                            time.sleep(0.5)
                            probe, t = open_probe()
                            fp = FlashProgrammer(
                                t, algo, rambase=chip.rambase, ramsize=chip.ramsize,
                                log=_log,
                            )
                            sec_size = algo.sectors[0].size if algo.sectors else 0x1000
                            starts = sorted({base + ((addr - base) // sec_size) * sec_size
                                             for addr, _ in batch})
                            _log(f"erasing {len(starts)} sectors and retrying batch")
                            fp.erase_sectors([FlashSector(a, sec_size) for a in starts])
                            batch_start = time.time()
                    _log(f"program_pages {len(chunks)} pages total in {time.time() - t0:.1f}s")
                    t.reset(); time.sleep(0.5)
                    check_full("full-restore")
                    restored = True
                finally:
                    if not restored:
                        _log("attempting recovery restore...")
                        try:
                            fp.erase_chip()
                            fp.program_pages(chunks)
                            t.reset(); time.sleep(0.5)
                            rec = t.read_memory_block8(base, size)
                            _log("recovery restore match:", _source_bytes(rec) == _source_bytes(backup))
                        except Exception as exc:  # noqa: BLE001
                            _log(f"recovery restore failed: {type(exc).__name__}: {exc}")
            opts_after = opt_adapter.read(t, chip, prof)
            _log(f"options after: {opts_after.raw.hex(' ')} unchanged={opts_after.raw == opts_before.raw}")
            assert opts_after.raw == opts_before.raw
            _log(f"UID after: {t.read_uid(chip.uid_addr, chip.uid_size).hex(' ').upper()}")
            _log("PACK FLASH HARDWARE TEST OK")
            return 0
        finally:
            try:
                probe.disconnect()
            except Exception:
                pass
            try:
                probe.close()
            except Exception:
                pass
    finally:
        pass


if __name__ == "__main__":
    raise SystemExit(main())
