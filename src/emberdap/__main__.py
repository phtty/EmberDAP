# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""CLI entry point for EmberDAP (CMSIS-Pack / Profile based)."""
from __future__ import annotations

import argparse
import sys
from typing import Iterable

from .i18n import tr


def _no_packs_hint() -> str:
    return tr("cli.no_packs_hint")


def _load_database():
    """Return (db, error_message). Never loads packs for probe/GUI commands."""
    try:
        from .support.pack_manager import SupportPackManager

        manager = SupportPackManager()
        if not manager.pack_files():
            return None, _no_packs_hint()
        db = manager.database()
        return db, None
    except Exception as exc:  # noqa: BLE001
        return None, tr(
            "cli.load_db_failed",
            exc_type=type(exc).__name__,
            exc=exc,
        )


def _report_db_errors(db) -> None:
    registry = getattr(db, "registry", None)
    errors = list(getattr(registry, "errors", []) or [])
    for path, err in errors[:5]:
        print(tr("cli.pack_parse_failed", path=path, err=err), file=sys.stderr)


def _iter_algorithms(db) -> Iterable[str]:
    devices = list(db.devices()) if hasattr(db, "devices") else []
    seen: set[str] = set()
    for chip in devices:
        for algo in getattr(chip, "algoprog", ()):
            name = getattr(algo, "algorithm", "")
            if name and name not in seen:
                seen.add(name)
                yield name
        opt = getattr(chip, "algooptb", "")
        if opt and opt not in seen:
            seen.add(opt)
            yield opt


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="emberdap")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("stats", help="print support-pack database statistics")
    p_v = sub.add_parser("vendors", help="list vendors")
    p_v.add_argument("query", nargs="?", default="")
    p_c = sub.add_parser("chips", help="search chips")
    p_c.add_argument("query", nargs="?", default="")
    p_c.add_argument("--limit", type=int, default=50)
    p_i = sub.add_parser("info", help="show a chip model in detail")
    p_i.add_argument("model")
    sub.add_parser("algorithms", help="list algorithm names from loaded packs")
    p_f = sub.add_parser("flm", help="show parsed FLM flash algorithm info")
    p_f.add_argument("name", help="FLM file name provided by loaded packs")

    sub.add_parser("probes", help="list connected CMSIS-DAP probes")
    p_d = sub.add_parser("dpidr", help="connect SWD (read-only) and read DPIDR")
    p_d.add_argument("--clock", type=int, default=1_000_000)
    p_r = sub.add_parser("read32", help="read target memory (read-only)")
    p_r.add_argument("address")
    p_r.add_argument("--count", type=int, default=1)
    p_r.add_argument("--clock", type=int, default=1_000_000)
    p_u = sub.add_parser("uid", help="read chip UID using pack/profile data (read-only)")
    p_u.add_argument("model")
    p_u.add_argument("--clock", type=int, default=1_000_000)
    sub.add_parser("gui", help="launch the PySide6 GUI")

    args = parser.parse_args(argv)

    if args.cmd == "probes":
        from .dap import CmsisDapProbe
        devs = CmsisDapProbe.list_devices()
        if not devs:
            print(tr("cli.no_probe_found"))
        for d in devs:
            print(f"{d.vendor_name} | {d.product_name} | protocol={d.protocol_version}")
        return 0
    if args.cmd == "gui":
        from .gui import run_gui
        return run_gui()
    if args.cmd in ("dpidr", "read32"):
        from .dap import CmsisDapProbe
        try:
            with CmsisDapProbe.open_first() as probe:
                info = probe.info()
                print(f"probe: {info.product or info.vendor} "
                      f"id={info.unique_id} proto={info.protocol}")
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
        except Exception as exc:  # noqa: BLE001
            print(
                tr("cli.error", exc_type=type(exc).__name__, exc=exc),
                file=sys.stderr,
            )
            return 1
        return 0

    db, err = _load_database()
    if err is not None:
        print(err, file=sys.stderr)
        return 1

    if args.cmd == "stats":
        print(db.stats())
        _report_db_errors(db)
        return 0
    if args.cmd == "vendors":
        q = args.query.lower()
        for v in db.vendors():
            if q in v.lower():
                print(v)
        return 0
    if args.cmd == "chips":
        for chip in db.search(args.query, args.limit):
            print(f"{chip.vendor} | {chip.series} | {chip.model}")
        return 0
    if args.cmd == "info":
        matches = db.find(args.model)
        if not matches:
            print(tr("cli.model_not_found", model=args.model), file=sys.stderr)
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
            if chip.obconfig:
                profile = db.obconfig_path(chip.obconfig)
                print(f"  profile: {profile if profile is not None else 'MISSING'}")
            for a in chip.algoprog:
                p = db.flm_path(a.algorithm)
                print(f"  prog : 0x{a.flashbase:08X} size 0x{a.flashsize:X} "
                      f"{a.algorithm} -> {'ok' if p else 'MISSING'}")
            if chip.algooptb:
                p = db.flm_path(chip.algooptb)
                print(f"  optb : {chip.algooptb} -> {'ok' if p else 'MISSING'}")
        return 0
    if args.cmd == "algorithms":
        for name in sorted(_iter_algorithms(db)):
            print(name)
        return 0
    if args.cmd == "flm":
        path = db.flm_path(args.name)
        if path is None:
            print(tr("cli.flm_not_found", name=args.name), file=sys.stderr)
            return 1
        from .flm import parse_flm

        algo = parse_flm(path)
        print(algo.summary())
        for s in algo.sectors:
            print(f"  sector 0x{s.start:08X} size 0x{s.size:X}")
        return 0
    if args.cmd == "uid":
        from .dap import CmsisDapProbe
        from .target import CortexMTarget

        matches = db.find(args.model)
        if not matches:
            print(tr("cli.model_not_found", model=args.model), file=sys.stderr)
            return 1
        chip = matches[0]
        if chip.uid_addr == 0 or chip.uid_size == 0:
            print(tr("cli.uid_missing", model=chip.model), file=sys.stderr)
            return 1
        try:
            with CmsisDapProbe.open_first() as probe:
                probe.connect("swd", args.clock)
                dpidr = probe.read_idcode()
                print(f"DPIDR: 0x{dpidr:08X}")
                target = CortexMTarget(probe)
                uid = target.read_uid(chip.uid_addr, chip.uid_size)
                print(f"chip  : {chip.model} ({chip.vendor})")
                print(f"UID @ 0x{chip.uid_addr:08X} ({chip.uid_size} bytes): "
                      f"{uid.hex(' ').upper()}")
                probe.disconnect()
        except Exception as exc:  # noqa: BLE001
            print(
                tr("cli.error", exc_type=type(exc).__name__, exc=exc),
                file=sys.stderr,
            )
            return 1
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
