# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Keil FLM (CMSIS flash algorithm ELF) parser.

Layout of the `FlashDevice` struct (CMSIS FlashOS.h, little-endian):
    H      Vers
    128s   DevName
    H      DevType (1 = ONCHIP)
    L      DevAddr
    L      DevSize
    L      PageSize
    L      reserved
    B      EmptyVal
    xxx    padding
    L      ProgramPage timeout (ms)
    L      EraseSector timeout (ms)
followed by (size, address) sector pairs terminated by 0xFFFFFFFF, 0xFFFFFFFF.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile

FLASH_DEVICE_STRUCT = "<H128sHLLLLBxxxLL"
SECTOR_END = 0xFFFFFFFF

REQUIRED_SYMBOLS = ("Init", "UnInit", "EraseSector", "ProgramPage")
OPTIONAL_SYMBOLS = ("EraseChip", "Verify", "BlankCheck", "FlashDevice")


@dataclass(frozen=True)
class FlashSector:
    start: int
    size: int


@dataclass
class FlashAlgo:
    path: Path
    name: str
    version: int
    dev_type: int
    start: int
    size: int
    page_size: int
    empty_value: int
    prog_timeout_ms: int
    erase_timeout_ms: int
    sectors: list[FlashSector] = field(default_factory=list)
    symbols: dict[str, int] = field(default_factory=dict)
    base: int = 0
    rw_start: int = 0
    image: bytes = b""
    extra: dict = field(default_factory=dict)

    def symbol(self, name: str) -> int | None:
        return self.symbols.get(name)

    def sector_size_at(self, addr: int) -> int | None:
        """Size of the sector containing addr, or None if out of range."""
        for s in self.sectors:
            if s.start <= addr < s.start + s.size:
                return s.size
        return None

    def sectors_for_range(self, start: int, length: int) -> list[FlashSector]:
        """All sectors intersecting [start, start+length)."""
        end = start + length
        return [s for s in self.sectors if s.start < end and s.start + s.size > start]

    def summary(self) -> str:
        lines = [
            f"name={self.name!r} version=0x{self.version:04X} devtype={self.dev_type}",
            f"flash=0x{self.start:08X} size=0x{self.size:X} page=0x{self.page_size:X} "
            f"empty=0x{self.empty_value:02X}",
            f"timeouts: prog={self.prog_timeout_ms}ms erase_sector={self.erase_timeout_ms}ms",
            f"symbols: " + ", ".join(f"{k}=0x{v:X}" for k, v in self.symbols.items()),
            f"image: base=0x{self.base:X} size={len(self.image)}",
        ]
        return "\n".join(lines)


def _read_section_bytes(section) -> bytes:
    if section["sh_type"] == "SHT_NOBITS":
        return b"\x00" * section["sh_size"]
    return section.data()


def parse_flm(path: Path | str) -> FlashAlgo:
    path = Path(path)
    try:
        with path.open("rb") as fh:
            return _parse_flm_stream(path, fh)
    except (ELFError, struct.error) as exc:
        raise ValueError(f"{path.name}: invalid FLM ELF: {exc}") from exc


def _parse_flm_stream(path: Path, fh) -> FlashAlgo:
    elf = ELFFile(fh)
    sections = {s.name: s for s in elf.iter_sections()}
    symtab = elf.get_section_by_name(".symtab")
    if symtab is None:
        raise ValueError(f"{path.name}: no .symtab")
    symbols: dict[str, int] = {}
    for sym in symtab.iter_symbols():
        if sym.name in REQUIRED_SYMBOLS + OPTIONAL_SYMBOLS:
            symbols[sym.name] = int(sym["st_value"])

    missing = [s for s in REQUIRED_SYMBOLS if s not in symbols]
    if missing:
        raise ValueError(f"{path.name}: missing symbols {missing}")
    bad_symbols = [s for s in REQUIRED_SYMBOLS if symbols[s] <= 0]
    if bad_symbols:
        raise ValueError(f"{path.name}: invalid symbol addresses: {bad_symbols}")

    # --- FlashDevice struct ---
    dev_section = sections.get("DevDscr")
    if dev_section is not None:
        dev_data = _read_section_bytes(dev_section)
        dev_va = int(symbols.get("FlashDevice", dev_section["sh_addr"]))
        off = dev_va - int(dev_section["sh_addr"])
    else:
        dev_data = b""
        off = 0
    size = struct.calcsize(FLASH_DEVICE_STRUCT)
    if off < 0 or len(dev_data) < off + size:
        raise ValueError(f"{path.name}: DevDscr too small for FlashDevice")
    vals = struct.unpack_from(FLASH_DEVICE_STRUCT, dev_data, off)
    version, name_raw, dev_type, start, dev_size, page_size, _res, empty, t_prog, t_erase = vals
    name = name_raw.split(b"\x00", 1)[0].decode("latin1", "replace")
    if dev_size <= 0:
        raise ValueError(f"{path.name}: invalid flash size 0x{dev_size:X}")
    if page_size <= 0:
        raise ValueError(f"{path.name}: invalid page size 0x{page_size:X}")

    # --- sectors: (size, offset) ranges expanded into individual sectors ---
    ranges: list[tuple[int, int]] = []
    pos = off + size
    while pos + 8 <= len(dev_data):
        sz, adr = struct.unpack_from("<LL", dev_data, pos)
        pos += 8
        if sz == SECTOR_END and adr == SECTOR_END:
            break
        if sz == 0:
            raise ValueError(f"{path.name}: zero-sized flash sector at offset 0x{adr:X}")
        if adr >= dev_size:
            raise ValueError(
                f"{path.name}: sector offset 0x{adr:X} outside flash region "
                f"0x{dev_size:X}"
            )
        ranges.append((adr, sz))
    if not ranges:
        raise ValueError(f"{path.name}: no flash sectors defined")
    ranges.sort()
    sectors: list[FlashSector] = []
    for i, (offset, sec_size) in enumerate(ranges):
        region_start = start + offset
        region_end = (
            start + ranges[i + 1][0] if i + 1 < len(ranges) else start + dev_size
        )
        p = region_start
        while p < region_end:
            sectors.append(FlashSector(start=p, size=sec_size))
            p += sec_size
    if not sectors:
        raise ValueError(f"{path.name}: no flash sectors expanded")

    # --- executable image: PrgCode + PrgData (+ NOBITS zero fill) ---
    prog_parts = []
    for secname in ("PrgCode", "PrgData"):
        sec = sections.get(secname)
        if sec is None:
            continue
        prog_parts.append((int(sec["sh_addr"]), _read_section_bytes(sec)))
    if not prog_parts:
        raise ValueError(f"{path.name}: no PrgCode/PrgData sections")
    base = min(a for a, _ in prog_parts)
    end = max(a + len(d) for a, d in prog_parts)
    if end <= base:
        raise ValueError(f"{path.name}: empty PrgCode/PrgData image")
    image = bytearray(end - base)
    for a, d in prog_parts:
        image[a - base:a - base + len(d)] = d
    rw_sec = sections.get("PrgData")
    rw_start = (int(rw_sec["sh_addr"]) - base) if rw_sec is not None else 0

    return FlashAlgo(
        path=path,
        name=name,
        version=version,
        dev_type=dev_type,
        start=start,
        size=dev_size,
        page_size=page_size,
        empty_value=empty,
        prog_timeout_ms=t_prog,
        erase_timeout_ms=t_erase,
        sectors=sectors,
        symbols=symbols,
        base=base,
        rw_start=rw_start,
        image=bytes(image),
    )
