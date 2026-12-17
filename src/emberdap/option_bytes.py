# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Option-bytes configuration model (parses assets/json/*_OPT.json).

Schema:
    { "address": "0x1FFFC000", "mask": "ED FF FF 0F",
      "option_bytes": [
         { "name": "RDP_USER", "desc": "...", "size": 16, "requires_inverse": false,
           "fields": [ {"name": "RDP", "type": "enum", "bits": [15, 8],
                        "default": "0xAA", "options": [{"data": "0xAA", "desc": "..."}]} ] }
      ] }
"""
from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def _int(value, default: int = 0) -> int:
    try:
        return int(str(value), 0)
    except Exception:
        return default


@dataclass
class OptionField:
    name: str
    ftype: str
    bits: list[int] = field(default_factory=list)
    default: int = 0
    options: list[tuple[int, str]] = field(default_factory=list)
    desc: str = ""

    @property
    def width(self) -> int:
        if not self.bits:
            return 0
        return max(self.bits) - min(self.bits) + 1

    @property
    def mask(self) -> int:
        return ((1 << self.width) - 1) << self.lo

    @property
    def lo(self) -> int:
        return min(self.bits) if self.bits else 0

    def decode(self, word: int) -> int:
        return (word >> self.lo) & ((1 << self.width) - 1) if self.bits else 0

    def encode(self, word: int, value: int) -> int:
        if not self.bits:
            return word
        m = (1 << self.width) - 1
        return (word & ~self.mask) | ((value & m) << self.lo)


@dataclass
class OptionByte:
    name: str
    desc: str
    size: int = 16
    requires_inverse: bool = False
    fields: list[OptionField] = field(default_factory=list)
    # Optional storage offset (bytes) used by register/memory based adapters.
    offset: int | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class OptionConfig:
    path: Path
    address: int
    mask: bytes = b""
    option_bytes: list[OptionByte] = field(default_factory=list)
    id: str = ""
    adapter_id: str = ""
    match: dict[str, Any] = field(default_factory=dict)
    uid_addr: int = 0
    uid_size: int = 0
    ap: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def word_count(self) -> int:
        return len(self.option_bytes)

    @property
    def byte_size(self) -> int:
        return sum(max(1, ob.size // 8) for ob in self.option_bytes)

    def decode(self, words: list[int]) -> list[dict[str, int]]:
        out = []
        for i, ob in enumerate(self.option_bytes):
            word = words[i] if i < len(words) else 0
            out.append({f.name: f.decode(word) for f in ob.fields})
        return out

    def compose(self, values: list[dict[str, int]], base_words: list[int] | None = None) -> list[int]:
        words = list(base_words) if base_words is not None else [0] * len(self.option_bytes)
        while len(words) < len(self.option_bytes):
            words.append(0)
        for i, ob in enumerate(self.option_bytes):
            w = words[i]
            for f in ob.fields:
                if i < len(values) and f.name in values[i]:
                    w = f.encode(w, int(values[i][f.name]))
                elif base_words is None:
                    w = f.encode(w, f.default)
            width = max(1, min(64, int(ob.size or 16)))
            words[i] = w & ((1 << width) - 1)
        return words

    def words_to_bytes(self, words: list[int]) -> bytes:
        return b"".join((w & 0xFFFF).to_bytes(2, "little") for w in words)

    def bytes_to_words(self, data: bytes) -> list[int]:
        return [int.from_bytes(data[2 * i:2 * i + 2], "little") for i in range(len(self.option_bytes))]

    def matches(self, chip: Any) -> bool:
        """Return True if this profile matches a chip (vendor/family/device globs)."""
        match = self.match or {}
        if not match:
            return False
        vendors = match.get("vendors") or match.get("vendor") or []
        families = match.get("families") or match.get("family") or match.get("series") or []
        devices = match.get("devices") or match.get("device") or match.get("models") or []
        if isinstance(vendors, str):
            vendors = [vendors]
        if isinstance(families, str):
            families = [families]
        if isinstance(devices, str):
            devices = [devices]

        def _any(patterns: list[str], candidates: list[str]) -> bool:
            if not patterns:
                return True
            for pat in patterns:
                p = str(pat).lower()
                for cand in candidates:
                    if fnmatch.fnmatch(str(cand).lower(), p):
                        return True
            return False

        vendor_name = str(getattr(chip, "vendor", "") or "")
        vendor_short = getattr(chip, "vendor_name", vendor_name)
        series = str(getattr(chip, "series", "") or "")
        model = str(getattr(chip, "model", "") or "")
        family = str(getattr(chip, "family", "") or "")
        if not _any(vendors, [vendor_name, str(vendor_short)]):
            return False
        if not _any(families, [series, family, f"{series} {family}"]):
            return False
        if devices and not _any(devices, [model]):
            return False
        return True


def load_option_config(path: Path | str | None) -> OptionConfig | None:
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(raw, dict):
        return None
    has_option_bytes = "option_bytes" in raw
    if has_option_bytes and not isinstance(raw.get("option_bytes"), list):
        return None
    if not has_option_bytes and not (raw.get("match") or raw.get("adapter") or raw.get("uid")):
        return None
    obs: list[OptionByte] = []
    for ob in (raw.get("option_bytes") or []):
        if not isinstance(ob, dict):
            continue
        fields: list[OptionField] = []
        for f in ob.get("fields") or []:
            if not isinstance(f, dict):
                continue
            opts = []
            for o in f.get("options") or []:
                if isinstance(o, dict):
                    opts.append((_int(o.get("data")), str(o.get("desc", ""))))
            fields.append(OptionField(
                name=str(f.get("name", "")),
                ftype=str(f.get("type", "edit")),
                bits=[int(b) for b in (f.get("bits") or [])],
                default=_int(f.get("default")),
                options=opts,
                desc=str(f.get("desc", "")),
            ))
        obs.append(OptionByte(
            name=str(ob.get("name", "")),
            desc=str(ob.get("desc", "")),
            size=int(ob.get("size", 16) or 16),
            requires_inverse=bool(ob.get("requires_inverse", False)),
            fields=fields,
            offset=(int(str(ob["offset"]), 0) if ob.get("offset") is not None else None),
            meta={k: v for k, v in ob.items() if k not in {
                "name", "desc", "size", "requires_inverse", "fields", "offset",
            }},
        ))
    mask_hex = str(raw.get("mask", "")).replace(" ", "")
    try:
        mask = bytes.fromhex(mask_hex)
    except Exception:
        mask = b""
    uid = raw.get("uid") if isinstance(raw.get("uid"), dict) else {}
    known = {"address", "mask", "option_bytes", "id", "adapter", "match", "uid", "ap"}
    return OptionConfig(
        path=p,
        address=_int(raw.get("address")),
        mask=mask,
        option_bytes=obs,
        id=str(raw.get("id") or ""),
        adapter_id=str(raw.get("adapter") or ""),
        match=raw.get("match") if isinstance(raw.get("match"), dict) else {},
        uid_addr=_int(uid.get("addr")),
        uid_size=_int(uid.get("size")),
        ap=_int(raw.get("ap")),
        extra={k: v for k, v in raw.items() if k not in known},
    )
