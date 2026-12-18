# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Firmware image handling: Intel HEX / BIN / ELF / AXF load, merge, and sector planning."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from intelhex import IntelHex
from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile

from .flm import FlashSector
from .i18n import tr


@dataclass
class Segment:
    address: int
    data: bytes

    @property
    def end(self) -> int:
        return self.address + len(self.data)


class FirmwareImage:
    def __init__(self, segments: list[Segment] | None = None):
        self.segments: list[Segment] = []
        if segments:
            self._normalize(segments)

    def _normalize(self, segments: list[Segment]) -> None:
        segs = sorted((s for s in segments if s.data), key=lambda s: s.address)
        merged: list[Segment] = []
        for s in segs:
            if merged and s.address <= merged[-1].end:
                prev = merged.pop()
                start = prev.address
                end = max(prev.end, s.end)
                buf = bytearray(end - start)
                buf[:len(prev.data)] = prev.data
                # right-hand data wins on overlap; non-overwritten tail is preserved
                buf[s.address - start:s.address - start + len(s.data)] = s.data
                merged.append(Segment(start, bytes(buf)))
            else:
                merged.append(s)
        self.segments = merged

    # ---- loading / saving --------------------------------------------------
    @classmethod
    def from_hex(cls, path: Path | str) -> "FirmwareImage":
        ih = IntelHex(str(path))
        segs = [
            Segment(start, bytes(ih.tobinarray(start=start, end=end - 1)))
            for start, end in ih.segments()
            if end > start
        ]
        return cls(segs)

    @classmethod
    def from_bin(cls, path: Path | str, base: int = 0) -> "FirmwareImage":
        data = Path(path).read_bytes()
        return cls([Segment(base, data)])

    @classmethod
    def from_elf(cls, path: Path | str) -> "FirmwareImage":
        """Load PT_LOAD segments from an ARM ELF / Keil AXF executable.

        When section headers are available, file-backed SHF_ALLOC sections are
        mapped through their containing PT_LOAD segment to the physical load
        address (p_paddr + file offset delta).  This matches the corresponding
        Intel HEX output exactly: alignment gaps between sections are skipped,
        while Keil's appended RW data load image is kept at its Flash LMA.
        If sections are unavailable, raw PT_LOAD file bytes are used.
        .bss/NOBITS zero-fill is never included.
        """
        try:
            with open(path, "rb") as fh:
                elf = ELFFile(fh)
                machine = str(elf.header.e_machine)
                if machine not in ("EM_ARM", "40"):
                    raise ValueError(
                        tr("firmware.unsupported_elf_arch", machine=machine)
                    )
                loads: list[tuple[int, int, int]] = []
                raw_segs: list[Segment] = []
                for seg in elf.iter_segments():
                    if seg["p_type"] != "PT_LOAD":
                        continue
                    filesz = int(seg["p_filesz"])
                    if filesz <= 0:
                        continue
                    offset = int(seg["p_offset"])
                    paddr = int(seg["p_paddr"])
                    vaddr = int(seg["p_vaddr"])
                    addr = paddr if paddr != 0 or vaddr == 0 else vaddr
                    data = bytes(seg.data()[:filesz])
                    if not data:
                        continue
                    if addr < 0 or addr + len(data) > 0x100000000:
                        raise ValueError(
                            tr("firmware.elf_segment_out_of_range", addr=addr)
                        )
                    loads.append((offset, offset + filesz, paddr))
                    raw_segs.append(Segment(addr, data))

                segs: list[Segment] = []
                try:
                    sections = list(elf.iter_sections())
                except Exception:  # noqa: BLE001
                    sections = []
                for sec in sections:
                    flags = int(sec["sh_flags"])
                    if not (flags & 0x2) or sec["sh_type"] == "SHT_NOBITS":
                        continue
                    size = int(sec["sh_size"])
                    off = int(sec["sh_offset"])
                    if size <= 0:
                        continue
                    data = bytes(sec.data()[:size])
                    if not data:
                        continue
                    addr: int | None = None
                    for lo, hi, paddr in loads:
                        if off >= lo and off + len(data) <= hi:
                            addr = paddr + (off - lo)
                            break
                    if addr is None and not loads:
                        addr = int(sec["sh_addr"])
                    if addr is None:
                        continue
                    if addr < 0 or addr + len(data) > 0x100000000:
                        continue
                    segs.append(Segment(addr, data))
                if not segs:
                    segs = raw_segs
                if not segs:
                    raise ValueError(tr("firmware.elf_no_segments"))
                return cls(segs)
        except (ELFError, OSError) as exc:
            raise ValueError(tr("firmware.invalid_elf_file", exc=exc)) from exc

    @classmethod
    def load(cls, path: Path | str, base: int = 0) -> "FirmwareImage":
        suffix = Path(path).suffix.lower()
        if suffix in (".hex", ".ihex"):
            return cls.from_hex(path)
        if suffix in (".bin",):
            return cls.from_bin(path, base)
        if suffix in (".elf", ".axf"):
            return cls.from_elf(path)
        raise ValueError(tr("firmware.unsupported_format", suffix=suffix))

    def save_hex(self, path: Path | str) -> None:
        ih = IntelHex()
        for s in self.segments:
            for i, b in enumerate(s.data):
                ih[s.address + i] = b
        ih.write_hex_file(str(path))

    def save_bin(self, path: Path | str, base: int | None = None) -> None:
        if not self.segments:
            Path(path).write_bytes(b"")
            return
        if base is None:
            base = min(s.address for s in self.segments)
        end = max(s.end for s in self.segments)
        buf = bytearray(b"\xff" * (end - base))
        for s in self.segments:
            buf[s.address - base:s.address - base + len(s.data)] = s.data
        Path(path).write_bytes(bytes(buf))

    # ---- operations --------------------------------------------------------
    def merge(self, other: "FirmwareImage") -> "FirmwareImage":
        return FirmwareImage(list(self.segments) + list(other.segments))

    def to_bytes(self, base: int, size: int | None = None, fill: int = 0xFF) -> bytes:
        if size is None:
            if not self.segments:
                return b""
            size = max(s.end for s in self.segments) - base
        buf = bytearray([fill] * size)
        for s in self.segments:
            lo = max(s.address, base)
            hi = min(s.end, base + size)
            if lo < hi:
                buf[lo - base:hi - base] = s.data[lo - s.address:hi - s.address]
        return bytes(buf)

    def sectors_needed(self, sectors: list[FlashSector]) -> list[FlashSector]:
        needed: list[FlashSector] = []
        for s in self.segments:
            for sec in sectors:
                if sec.start < s.end and sec.start + sec.size > s.address and sec not in needed:
                    needed.append(sec)
        return sorted(needed, key=lambda x: x.start)

    def page_chunks(self, page_size: int) -> list[tuple[int, bytes]]:
        """Merge all segments into full, sorted, page-aligned chunks.

        Every touched page is emitted exactly once with ``page_size`` bytes;
        uncovered bytes (including the last page tail) are padded with 0xFF.
        Multiple segments in the same page are merged by address, so a page
        containing disjoint segments is not written twice (which would erase
        earlier data with 0xFF padding).
        """
        if page_size <= 0:
            raise ValueError(
                tr("firmware.page_size_not_positive", page_size=page_size)
            )
        pages: dict[int, bytearray] = {}
        for s in sorted(self.segments, key=lambda seg: seg.address):
            if not s.data:
                continue
            if s.address < 0:
                raise ValueError(
                    tr("firmware.negative_segment_address", address=s.address)
                )
            data = bytes(s.data)
            addr = s.address
            pos = 0
            while pos < len(data):
                page_addr = addr - (addr % page_size)
                offset = addr - page_addr
                n = min(page_size - offset, len(data) - pos)
                page = pages.get(page_addr)
                if page is None:
                    page = bytearray(b"\xff" * page_size)
                    pages[page_addr] = page
                page[offset:offset + n] = data[pos:pos + n]
                pos += n
                addr += n
        return [(addr, bytes(pages[addr])) for addr in sorted(pages)]
