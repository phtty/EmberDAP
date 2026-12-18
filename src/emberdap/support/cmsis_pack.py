# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""CMSIS-Pack (.pack) loader built on pyOCD's Apache-2.0 pack parser."""
from __future__ import annotations

import hashlib
import re
import zipfile
from pathlib import Path
from typing import Any

from ..chips import AlgoProgram, ChipInfo
from .interfaces import LoadedPack
from .utils import to_int

_VENDOR_DISPLAY = {
    "stmicroelectronics": "STM32(意法半导体)",
    "st": "STM32(意法半导体)",
    "arterytek": "Artery(雅特力)",
    "artery": "Artery(雅特力)",
    "gigadevice": "GigaDevice(兆易创新)",
}


def _display_vendor(raw: str) -> str:
    return _VENDOR_DISPLAY.get(raw.strip().lower(), raw)


def _safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", text).strip("_") or "pack"


class CmsisPackLoader:
    """Load a CMSIS-Pack into domain ChipInfo objects.

    The loader is intentionally isolated from UI and option-byte logic.  It
    extracts ``.FLM`` binaries into a per-pack cache directory and exposes
    them through the returned :class:`LoadedPack`.
    """

    def can_load(self, source: Path) -> bool:
        return source.is_file() and source.suffix.lower() == ".pack"

    def load(self, source: Path, cache_dir: Path) -> LoadedPack:
        from pyocd.target.pack.cmsis_pack import CmsisPack

        source = Path(source)
        if not self.can_load(source):
            raise ValueError(f"不支持的芯片支持包: {source}")
        pack_key = f"{_safe_name(source.stem)}_{source.stat().st_size:x}"
        # Short hash avoids collisions for same-size different packs.
        pack_key += "_" + hashlib.sha1(source.read_bytes()[:4096]).hexdigest()[:8]
        out_dir = Path(cache_dir) / pack_key
        flm_dir = out_dir / "flm"
        flm_dir.mkdir(parents=True, exist_ok=True)

        algorithms: dict[str, Path] = {}
        with zipfile.ZipFile(source) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                if not info.filename.lower().endswith(".flm"):
                    continue
                # Keep only the basename; CMSIS-Pack FLM names are unique in
                # practice and EmberDAP resolves FLMs by filename.
                name = Path(info.filename).name
                target = flm_dir / name
                if name not in algorithms:
                    if not target.exists() or target.stat().st_size != info.file_size:
                        target.write_bytes(zf.read(info.filename))
                    algorithms[name] = target

        pack = CmsisPack(source)
        devices: list[ChipInfo] = []
        device_errors: list[str] = []
        pack_vendor = ""
        for dev in pack.devices:
            device_label = "?"
            try:
                # A few vendor packs (e.g. Artery AT32F435/437 DFP) prefix the
                # Dname with a stray '-'; normalize it for UI lists/search.
                part = str(dev.part_number or "").strip().lstrip("-")
                device_label = part or "?"
                raw_vendor = str(dev.vendor or "").strip()
                if not part:
                    continue
                pack_vendor = pack_vendor or raw_vendor
                families = [str(f) for f in (dev.families or [])]
                series = families[0] if families else raw_vendor
                family = families[1] if len(families) > 1 else (families[0] if families else "")
                info = getattr(dev, "_info", None)
                mem_elems = list(getattr(info, "memories", []) or []) if info is not None else []
                algo_elems = list(getattr(info, "algos", []) or []) if info is not None else []

                flash_ranges: list[tuple[int, int]] = []
                ram_candidates: list[tuple[int, int, int]] = []
                for elem in mem_elems:
                    attrs = getattr(elem, "attrib", {}) or {}
                    start = to_int(attrs.get("start"))
                    size = to_int(attrs.get("size"))
                    if size <= 0:
                        continue
                    access = str(attrs.get("access", ""))
                    mem_id = str(attrs.get("id", "") or attrs.get("name", "")).upper()
                    is_ram = ("w" in access and "p" not in access) or ("RAM" in mem_id and "ROM" not in mem_id)
                    if is_ram:
                        is_default = 1 if str(attrs.get("default", "0")).lower() in ("1", "true") else 0
                        ram_candidates.append((is_default, size, start))
                    elif "w" not in access or "ROM" in mem_id or "FLASH" in mem_id or "IROM" in mem_id:
                        flash_ranges.append((start, start + size))

                prog_algos: list[tuple[bool, AlgoProgram]] = []
                option_algo = ""
                algo_ram_start = 0
                algo_ram_size = 0
                for elem in algo_elems:
                    attrs = getattr(elem, "attrib", {}) or {}
                    name_full = str(attrs.get("name", ""))
                    if not name_full:
                        continue
                    base = Path(name_full).name
                    if base not in algorithms:
                        continue
                    upper = base.upper()
                    start = to_int(attrs.get("start"))
                    size = to_int(attrs.get("size"))
                    if "_OPT" in upper or "_USD" in upper:
                        option_algo = option_algo or base
                        continue
                    if any(tag in upper for tag in ("_OTP", "BOOTMEM")):
                        continue
                    if size <= 0:
                        continue
                    overlaps = not flash_ranges or any(
                        start < end and start + size > begin for begin, end in flash_ranges
                    )
                    if not overlaps:
                        continue
                    is_default = str(attrs.get("default", "0")).lower() in ("1", "true")
                    prog_algos.append((is_default, AlgoProgram(base, start, size)))
                    if not algo_ram_start and attrs.get("RAMstart"):
                        algo_ram_start = to_int(attrs.get("RAMstart"))
                        algo_ram_size = to_int(attrs.get("RAMsize"))

                # Deduplicate by algorithm name, preserving default-first order.
                prog_algos.sort(key=lambda item: (not item[0], item[1].flashbase))
                seen_algos: set[str] = set()
                programs: list[AlgoProgram] = []
                for _default, algo in prog_algos:
                    if algo.algorithm in seen_algos:
                        continue
                    seen_algos.add(algo.algorithm)
                    programs.append(algo)

                if ram_candidates:
                    ram_candidates.sort(key=lambda t: (t[0], t[1]), reverse=True)
                    rambase, ramsize = ram_candidates[0][2], ram_candidates[0][1]
                else:
                    rambase, ramsize = algo_ram_start, algo_ram_size

                devices.append(ChipInfo(
                    vendor=_display_vendor(raw_vendor),
                    series=series,
                    model=part,
                    rambase=rambase,
                    ramsize=ramsize,
                    algooptb=option_algo,
                    obconfig="",
                    algoprog=tuple(programs),
                    ap=0,
                    uid_addr=0,
                    uid_size=0,
                    builtin=False,
                    extra={
                        "vendor_raw": raw_vendor,
                        "families": families,
                        "pack_path": str(source),
                        "flash_ranges": list(flash_ranges),
                        "all_algos": [a for a in algorithms],
                    },
                    family=family,
                    source_pack=str(source),
                ))
            except Exception as exc:  # noqa: BLE001
                # A single malformed device must not discard the whole pack.
                device_errors.append(
                    f"{device_label}: {type(exc).__name__}: {exc}"
                )
                continue

        version = ""
        m = re.search(r"\.(\d+(?:\.\d+)+)(?:\.pack)?$", source.name, re.I)
        if m:
            version = m.group(1)
        pdsc_name = ""
        meta: dict[str, Any] = {"vendor_raw": pack_vendor, "flm_dir": str(flm_dir)}
        if device_errors:
            meta["device_errors"] = device_errors
        try:
            pdsc_name = str(getattr(pack.pdsc, "pack_name", "") or "")
        except Exception as exc:  # noqa: BLE001
            pdsc_name = ""
            meta["pdsc_error"] = f"{type(exc).__name__}: {exc}"
        try:
            pack._pack_file.close()
        except Exception as exc:  # noqa: BLE001
            meta["close_error"] = f"{type(exc).__name__}: {exc}"
        return LoadedPack(
            name=pdsc_name or source.stem,
            vendor=_display_vendor(pack_vendor),
            version=version,
            path=source,
            devices=tuple(devices),
            algorithms=algorithms,
            meta=meta,
        )
