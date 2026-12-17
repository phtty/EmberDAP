# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""CLI entry point for EmberDAP."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .chips import ChipDatabase, iter_algorithms
from .flm import parse_flm

DEFAULT_ASSETS = Path(__file__).resolve().parents[2] / "assets"


def _db(args) -> ChipDatabase:
    assets = Path(args.assets) if args.assets else DEFAULT_ASSETS
    return ChipDatabase(assets)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="emberdap")
    parser.add_argument("--assets", default="", help="assets directory (default: <project>/assets)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("stats", help="print database statistics")
    p_v = sub.add_parser("vendors", help="list vendors")
    p_v.add_argument("query", nargs="?", default="")
    p_c = sub.add_parser("chips", help="search chips")
    p_c.add_argument("query", nargs="?", default="")
    p_c.add_argument("--limit", type=int, default=50)
    p_i = sub.add_parser("info", help="show a chip model in detail")
    p_i.add_argument("model")
    sub.add_parser("algorithms", help="list algorithm names")
    p_f = sub.add_parser("flm", help="show parsed FLM flash algorithm info")
    p_f.add_argument("name", help="FLM file name in assets/flm")

    sub.add_parser("probes", help="list connected CMSIS-DAP probes")
    p_d = sub.add_parser("dpidr", help="connect SWD (read-only) and read DPIDR")
    p_d.add_argument("--clock", type=int, default=1_000_000)
    p_r = sub.add_parser("read32", help="read target memory (read-only)")
    p_r.add_argument("address")
    p_r.add_argument("--count", type=int, default=1)
    p_r.add_argument("--clock", type=int, default=1_000_000)
    p_u = sub.add_parser("uid", help="read chip UID using the chip database (read-only)")
    p_u.add_argument("model")
    p_u.add_argument("--clock", type=int, default=1_000_000)
    sub.add_parser("gui", help="launch the PySide6 GUI")

    args = parser.parse_args(argv)
    db = _db(args)

    if args.cmd == "stats":
        print(db.stats())
    elif args.cmd == "vendors":
        q = args.query.lower()
        for v in db.vendors():
            if q in v.lower():
                print(v)
    elif args.cmd == "chips":
        for chip in db.search(args.query, args.limit):
            print(f"{chip.vendor} | {chip.series} | {chip.model}")
    elif args.cmd == "info":
        matches = db.find(args.model)
        if not matches:
            print(f"model not found: {args.model}", file=sys.stderr)
            return 1
        for chip in matches:
            print(f"vendor : {chip.vendor}")
            print(f"series : {chip.series}")
            print(f"model  : {chip.model}")
            print(f"AP     : {chip.ap}")
            print(f"RAM    : 0x{chip.rambase:08X} size 0x{chip.ramsize:X}")
            print(f"UID    : 0x{chip.uid_addr:08X} size {chip.uid_size}")
            print(f"FLM opt: {chip.algooptb}")
            print(f"OB cfg : {chip.obconfig}")
            for a in chip.algoprog:
                p = db.flm_path(a.algorithm)
                print(f"  prog : 0x{a.flashbase:08X} size 0x{a.flashsize:X} {a.algorithm} -> {'ok' if p else 'MISSING'}")
            if chip.algooptb:
                p = db.flm_path(chip.algooptb)
                print(f"  optb : {chip.algooptb} -> {'ok' if p else 'MISSING'}")
    elif args.cmd == "algorithms":
        for a in sorted(iter_algorithms(db)):
            print(a)
    elif args.cmd == "flm":
        path = db.flm_path(args.name)
        if path is None:
            print(f"FLM not found: {args.name}", file=sys.stderr)
            return 1
        algo = parse_flm(path)
        print(algo.summary())
        for s in algo.sectors:
            print(f"  sector 0x{s.start:08X} size 0x{s.size:X}")
    elif args.cmd == "probes":
        from .dap import CmsisDapProbe
        devs = CmsisDapProbe.list_devices()
        if not devs:
            print("no CMSIS-DAP probe found")
        for d in devs:
            print(f"{d.vendor_name} | {d.product_name} | protocol={d.protocol_version}")
    elif args.cmd == "gui":
        from .gui import run_gui
        return run_gui(assets_dir=Path(args.assets) if args.assets else None)
    elif args.cmd == "uid":
        from .dap import CmsisDapProbe
        from .target import CortexMTarget
        matches = db.find(args.model)
        if not matches:
            print(f"model not found: {args.model}", file=sys.stderr)
            return 1
        chip = matches[0]
        if chip.uid_addr == 0 or chip.uid_size == 0:
            print(f"{chip.model} has no UID address in database", file=sys.stderr)
            return 1
        try:
            with CmsisDapProbe.open_first() as probe:
                probe.connect("swd", args.clock)
                dpidr = probe.read_idcode()
                print(f"DPIDR: 0x{dpidr:08X}")
                target = CortexMTarget(probe)
                uid = target.read_uid(chip.uid_addr, chip.uid_size)
                print(f"chip  : {chip.model} ({chip.vendor})")
                print(f"UID @ 0x{chip.uid_addr:08X} ({chip.uid_size} bytes): {uid.hex(' ').upper()}")
                probe.disconnect()
        except Exception as exc:
            print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
    elif args.cmd in ("dpidr", "read32"):
        from .dap import CmsisDapProbe
        try:
            with CmsisDapProbe.open_first() as probe:
                info = probe.info()
                print(f"probe: {info.product or info.vendor} id={info.unique_id} proto={info.protocol}")
                probe.connect("swd", args.clock)
                dpidr = probe.read_idcode()
                print(f"DPIDR: 0x{dpidr:08X}")
                if args.cmd == "read32":
                    probe.init_mem_ap()
                    addr = int(args.address, 0)
                    if args.count == 1:
                        val = probe.mem_read32(addr)
                        print(f"0x{addr:08X}: 0x{val:08X}")
                    else:
                        vals = probe.mem_read_block32(addr, args.count)
                        for i, val in enumerate(vals):
                            print(f"0x{addr + 4 * i:08X}: 0x{val:08X}")
                probe.disconnect()
        except Exception as exc:
            print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
