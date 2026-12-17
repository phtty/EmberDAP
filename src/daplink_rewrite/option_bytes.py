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

import json
from dataclasses import dataclass, field
from pathlib import Path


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


@dataclass
class OptionConfig:
    path: Path
    address: int
    mask: bytes = b""
    option_bytes: list[OptionByte] = field(default_factory=list)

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
            words[i] = w & 0xFFFF
        return words

    def words_to_bytes(self, words: list[int]) -> bytes:
        return b"".join((w & 0xFFFF).to_bytes(2, "little") for w in words)

    def bytes_to_words(self, data: bytes) -> list[int]:
        return [int.from_bytes(data[2 * i:2 * i + 2], "little") for i in range(len(self.option_bytes))]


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
    if not isinstance(raw, dict) or not isinstance(raw.get("option_bytes"), list):
        return None
    obs: list[OptionByte] = []
    for ob in raw["option_bytes"]:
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
        ))
    mask_hex = str(raw.get("mask", "")).replace(" ", "")
    try:
        mask = bytes.fromhex(mask_hex)
    except Exception:
        mask = b""
    return OptionConfig(
        path=p,
        address=_int(raw.get("address")),
        mask=mask,
        option_bytes=obs,
    )
