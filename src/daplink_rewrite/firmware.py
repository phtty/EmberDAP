# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Firmware image handling: Intel HEX / BIN load, merge, and sector planning."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from intelhex import IntelHex

from .flm import FlashSector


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
    def load(cls, path: Path | str, base: int = 0) -> "FirmwareImage":
        suffix = Path(path).suffix.lower()
        if suffix in (".hex", ".ihex"):
            return cls.from_hex(path)
        if suffix in (".bin",):
            return cls.from_bin(path, base)
        raise ValueError(f"unsupported firmware format: {suffix}")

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
        """Split segments into (page_aligned_addr, data) chunks padded to page size."""
        chunks: list[tuple[int, bytes]] = []
        for s in self.segments:
            addr = s.address
            pos = 0
            while pos < len(s.data):
                page_addr = addr - (addr % page_size)
                offset = addr - page_addr
                n = min(page_size - offset, len(s.data) - pos)
                chunk = s.data[pos:pos + n]
                # pad head/tail with 0xFF to full page
                full = b"\xff" * offset + chunk + b"\xff" * (page_size - offset - n)
                chunks.append((page_addr, full))
                pos += n
                addr += n
        return chunks
