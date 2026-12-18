# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Option-bytes configuration model (Profile schema v2, JSON/JSONC).

Schema v2 (all legacy field names/values are still accepted and normalized):

    {
      "schema_version": 2,
      "id": "stm32f4_STM32F40xxx_41xxx_OPT",
      "packs": ["Keil.STM32F4xx_DFP"],
      "adapter": "stm32f4",
      "match": {"vendors": ["STM32"], "families": ["STM32F407"],
                "models": ["STM32F407*"]},
      "uid": {"address": "0x1FFF7A10", "length_bytes": 12},
      "ap": 0,
      "address": "0x1FFFC000",
      "mask": "ED FF FF 0F",
      "option_bytes": [
        {"name": "RDP_USER", "description": "...", "width_bits": 16,
         "offset": "0x0", "stores_complement": false, "reserved": "...",
         "fields": [
           {"name": "RDP", "type": "enum", "bit_range": [15, 8],
            "default": "0xAA", "description": "...",
            "choices": [{"value": "0xAA", "description": "Level 0"}]}
         ]}
      ],
      "memory_mapped": {...},
      "register_sequence": {...}
    }

Legacy aliases (``desc``/``size``/``requires_inverse``/``bits``/``options``/
``data``/``device``/``devices``/``addr``/``write_mode``/``write_unit``/
``write_offsets``/``program_before``/``when_expr``/``timeout``/``delay_ms``/
``index``/``read``/``write`` ...) are normalized on load so adapters only need
to understand the canonical schema v2 keys.
"""
from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PROFILE_SUFFIXES = (".json", ".jsonc")


def _int(value, default: int = 0) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    try:
        return int(str(value), 0)
    except Exception:
        return default


def strip_jsonc_comments(text: str) -> str:
    """Remove JSONC ``//`` and ``/* ... */`` comments, preserving strings.

    The scanner tracks double-quoted JSON strings (including backslash escapes)
    so comment markers inside string literals are left untouched.  Block
    comments are replaced by whitespace/newlines so tokens never merge.
    """
    out: list[str] = []
    i = 0
    n = len(text)
    in_string = False
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] not in "\r\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            out.append(" ")
            i += 2
            while i < n:
                if text[i] == "*" and i + 1 < n and text[i + 1] == "/":
                    i += 2
                    break
                if text[i] in "\r\n":
                    out.append(text[i])
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def is_profile_file(path: Path | str) -> bool:
    """Return True when *path* looks like a loadable (non-template) profile."""
    p = Path(path)
    if p.name.startswith(("_", ".")):
        return False
    return p.suffix.lower() in PROFILE_SUFFIXES


def iter_profile_files(root: Path | str) -> list[Path]:
    """Recursively list profile ``.json``/``.jsonc`` files, skipping templates."""
    base = Path(root)
    if not base.is_dir():
        return []
    return sorted(
        p for p in base.rglob("*") if p.is_file() and is_profile_file(p)
    )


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
    schema_version: int = 1
    packs: list[str] = field(default_factory=list)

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
        """Return True if this profile matches a chip (vendor/family/model globs)."""
        match = self.match or {}
        if not match:
            return False
        vendors = match.get("vendors") or match.get("vendor") or []
        families = match.get("families") or match.get("family") or match.get("series") or []
        devices = match.get("models") or match.get("devices") or match.get("device") or []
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


# ---------------------------------------------------------------------------
# schema v2 normalization (accepts legacy aliases)
# ---------------------------------------------------------------------------

def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _pick(d: dict[str, Any], keys: tuple[str, ...], default: Any = None) -> Any:
    for key in keys:
        if key in d:
            return d[key]
    return default


def _normalize_match(raw_match: Any) -> dict[str, Any]:
    if not isinstance(raw_match, dict):
        return {}
    out: dict[str, Any] = {}
    groups = (
        ("vendors", ("vendors", "vendor")),
        ("families", ("families", "family", "series")),
        ("models", ("models", "devices", "device")),
    )
    known: set[str] = set()
    for target, aliases in groups:
        known.update(aliases)
        for alias in aliases:
            if alias in raw_match:
                out[target] = _as_list(raw_match[alias])
                break
    for key, value in raw_match.items():
        if key not in known:
            out[key] = value
    return out


def _normalize_field_type(value: Any) -> str:
    ftype = str(value if value is not None else "integer").strip().lower()
    if ftype in ("edit", "int", "number"):
        return "integer"
    return ftype


def _normalize_bits(value: Any) -> list[int]:
    if not isinstance(value, (list, tuple)):
        return []
    bits = [_int(v, 0) for v in value]
    if len(bits) == 1:
        return [bits[0], bits[0]]
    if len(bits) >= 2:
        return [bits[0], bits[1]]
    return []


def _normalize_choices(raw: Any) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        value = item["value"] if "value" in item else item.get("data")
        desc = item["description"] if "description" in item else item.get("desc", "")
        out.append((_int(value), str(desc)))
    return out


def _normalize_condition(cond: Any) -> Any:
    if isinstance(cond, list):
        return [_normalize_condition(item) for item in cond]
    if not isinstance(cond, dict):
        return cond
    out: dict[str, Any] = {}
    for key, value in cond.items():
        target = "address" if key == "addr" else key
        if target in out and key != target:
            continue
        out[target] = value
    return out


_STEP_ALIASES = {
    "when_expr": "when_expression",
    "unless_expr": "unless_expression",
    "when": "when_register",
    "unless": "unless_register",
    "value_expr": "value_expression",
    "timeout": "timeout_seconds",
    "items_expr": "items",
    "times": "count",
    "index": "word_index",
    "addr": "address",
}

_STEP_OP_ALIASES = {
    "write_register": "write",
    "delay_ms": "delay",
}


def _normalize_step(step: Any) -> Any:
    if not isinstance(step, dict):
        return step
    raw = step
    op_raw = str(raw.get("op") or "").lower()
    op = _STEP_OP_ALIASES.get(op_raw, op_raw)
    delay_fallback = (
        op == "delay"
        and "duration_ms" not in raw
        and "ms" not in raw
        and "value" in raw
    )
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if key == "op":
            out["op"] = op
            continue
        if key == "ms" and op == "delay":
            target = "duration_ms"
        elif key == "value" and delay_fallback:
            target = "duration_ms"
        elif key == "mask" and op in ("set_bits", "clear_bits"):
            target = "bits"
        else:
            target = _STEP_ALIASES.get(key, key)
        if target != key and target in raw:
            # Canonical key wins over a legacy alias.
            continue
        if target in out:
            continue
        if target in ("when_register", "unless_register"):
            value = _normalize_condition(value)
        elif target in ("then", "else", "body") and isinstance(value, list):
            value = _normalize_steps(value)
        out[target] = value
    return out


def _normalize_steps(steps: Any) -> Any:
    if not isinstance(steps, list):
        return steps
    return [_normalize_step(step) for step in steps]


_GUARD_KIND_ALIASES = {
    "option_field": "field",
    "register": "register_bits",
}


def _normalize_guards(guards: Any) -> Any:
    if not isinstance(guards, list):
        return guards
    out: list[Any] = []
    for guard in guards:
        if not isinstance(guard, dict):
            out.append(guard)
            continue
        kind_raw = str(
            guard["kind"] if "kind" in guard else guard.get("type", "field")
        ).strip().lower()
        kind = _GUARD_KIND_ALIASES.get(kind_raw, kind_raw or "field")
        if kind == "field":
            field = guard["field"] if "field" in guard else guard.get("name")
            source = guard["source"] if "source" in guard else "both"
            values = guard["values"] if "values" in guard else []
            message = guard["message"] if "message" in guard else "Profile 安全检查拒绝写入选项字节"
            out.append({
                "kind": kind,
                "field": field if field is not None else "",
                "source": source,
                "values": values,
                "message": message,
            })
            continue
        if kind == "register_bits":
            out.append({
                "kind": kind,
                "address": guard.get("address"),
                "mask": guard["mask"] if "mask" in guard else 0xFFFFFFFF,
                "value": guard.get("value", 0),
                "message": guard["message"] if "message" in guard else "Profile 安全检查拒绝写入选项字节",
            })
            continue
        normalized = dict(guard)
        normalized.pop("type", None)
        normalized["kind"] = kind
        out.append(normalized)
    return out


_MEMORY_STEP_PHASES = {
    "program_before": "before_programming",
    "program_after": "after_programming",
}


def _normalize_memory_steps(steps: Any) -> Any:
    if not isinstance(steps, dict):
        return steps
    out: dict[str, Any] = {}
    for key, value in steps.items():
        target = _MEMORY_STEP_PHASES.get(key, key)
        if target != key and target in steps:
            continue
        if target in out:
            continue
        out[target] = _normalize_steps(value)
    return out


def _normalize_register_steps(steps: Any) -> Any:
    if not isinstance(steps, dict):
        return steps
    out: dict[str, Any] = {}
    for key, value in steps.items():
        if key in out:
            continue
        out[key] = _normalize_steps(value)
    return out


_MEMORY_MM_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("base_address", ("base_address", "base")),
    ("size_bytes", ("size_bytes", "size")),
    ("program_method", ("program_method", "write_mode")),
    ("write_width_bytes", ("write_width_bytes", "write_unit")),
    ("write_scope", ("write_scope", "write_offsets")),
    ("skip_ff_chunks", ("skip_ff_chunks", "skip_chunk_if_ff")),
    ("erase_with_flm", ("erase_with_flm", "erase_via_flm")),
    ("read_source_label", ("read_source_label", "read_source")),
    ("write_result_note", ("write_result_note", "write_detail")),
    ("reset_after_write", ("reset_after_write", "reset")),
    ("reset_delay_ms", ("reset_delay_ms",)),
    ("verify_readback", ("verify_readback", "verify")),
    ("allow_verify_read_error", ("allow_verify_read_error",)),
    ("variables", ("variables",)),
    ("guards", ("guards",)),
    ("steps", ("steps",)),
)


def _normalize_memory_mapped(raw: dict[str, Any],
                             legacy_storage_size: Any = None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    handled: set[str] = set()
    for target, aliases in _MEMORY_MM_GROUPS:
        handled.update(aliases)
        found = False
        value: Any = None
        for alias in aliases:
            if alias in raw:
                value = raw[alias]
                found = True
                break
        if target == "size_bytes" and not found and legacy_storage_size is not None:
            value = legacy_storage_size
            found = True
        if not found:
            continue
        if target == "program_method" and isinstance(value, str):
            value = value.strip().lower()
        elif target == "write_scope" and isinstance(value, str):
            scope = value.strip().lower()
            value = "option_bytes" if scope == "option_offsets" else scope
        elif target == "guards":
            value = _normalize_guards(value)
        elif target == "steps":
            value = _normalize_memory_steps(value)
        out[target] = value
    for key, value in raw.items():
        if key not in handled:
            out[key] = value
    return out


_WORD_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("read_address", ("read_address", "read")),
    ("write_address", ("write_address", "write")),
    ("write_mask", ("write_mask", "mask")),
    ("read_shift", ("read_shift", "shift")),
    ("read_mask", ("read_mask",)),
    ("skip", ("skip",)),
    ("verify_readback", ("verify_readback", "verify")),
    ("verify_mask", ("verify_mask",)),
    ("when_expression", ("when_expression", "when_expr")),
    ("unless_expression", ("unless_expression", "unless_expr")),
    ("when_register", ("when_register", "when")),
    ("unless_register", ("unless_register", "unless")),
)


def _normalize_word(raw: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    handled: set[str] = set()
    for target, aliases in _WORD_GROUPS:
        handled.update(aliases)
        for alias in aliases:
            if alias in raw:
                value = raw[alias]
                if target in ("when_register", "unless_register"):
                    value = _normalize_condition(value)
                out[target] = value
                break
    for key, value in raw.items():
        if key not in handled:
            out[key] = value
    return out


_REG_SEQ_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("variables", ("variables",)),
    ("words", ("words",)),
    ("guards", ("guards",)),
    ("steps", ("steps",)),
    ("read_source_label", ("read_source_label", "read_source")),
    ("write_result_note", ("write_result_note", "write_detail")),
    ("reset_after_write", ("reset_after_write", "reset")),
    ("reset_delay_ms", ("reset_delay_ms",)),
    ("verify_readback", ("verify_readback", "verify")),
    ("ignore_verify_read_error_expression", (
        "ignore_verify_read_error_expression",
        "ignore_verify_read_error_expr",
    )),
)


def _normalize_register_sequence(raw: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    handled: set[str] = set()
    for target, aliases in _REG_SEQ_GROUPS:
        handled.update(aliases)
        found = False
        value: Any = None
        for alias in aliases:
            if alias in raw:
                value = raw[alias]
                found = True
                break
        if not found:
            continue
        if target == "words" and isinstance(value, list):
            value = [
                _normalize_word(item) if isinstance(item, dict) else item
                for item in value
            ]
        elif target == "guards":
            value = _normalize_guards(value)
        elif target == "steps":
            value = _normalize_register_steps(value)
        out[target] = value
    for key, value in raw.items():
        if key not in handled:
            out[key] = value
    return out


_TOP_LEVEL_KNOWN = {
    "schema_version", "id", "packs", "adapter", "match", "uid", "ap",
    "address", "mask", "option_bytes", "storage_size", "register_notes",
    "register_map", "memory_mapped", "register_sequence",
}


def load_option_config(path: Path | str | None) -> OptionConfig | None:
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    # Templates and hidden helper files are never loaded as ordinary profiles.
    if p.name.startswith(("_", ".")):
        return None
    if p.suffix.lower() not in PROFILE_SUFFIXES:
        return None
    try:
        text = p.read_text(encoding="utf-8-sig")
        raw = json.loads(strip_jsonc_comments(text))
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
    ob_known = {
        "name", "description", "desc", "width_bits", "size", "offset",
        "stores_complement", "requires_inverse", "reserved", "fields",
    }
    for ob in (raw.get("option_bytes") or []):
        if not isinstance(ob, dict):
            continue
        fields: list[OptionField] = []
        for f in ob.get("fields") or []:
            if not isinstance(f, dict):
                continue
            raw_choices = f["choices"] if "choices" in f else f.get("options")
            bits_raw = f["bit_range"] if "bit_range" in f else f.get("bits")
            desc_value = f["description"] if "description" in f else f.get("desc", "")
            fields.append(OptionField(
                name=str(f.get("name", "")),
                ftype=_normalize_field_type(f.get("type")),
                bits=_normalize_bits(bits_raw),
                default=_int(f.get("default")),
                options=_normalize_choices(raw_choices),
                desc=str(desc_value or ""),
            ))
        offset_raw = ob.get("offset")
        offset: int | None = None
        if offset_raw is not None:
            try:
                offset = int(str(offset_raw), 0)
            except Exception:
                offset = None
        meta = {k: v for k, v in ob.items() if k not in ob_known}
        if "reserved" in ob:
            meta["reserved"] = ob["reserved"]
        desc = ob["description"] if "description" in ob else ob.get("desc", "")
        obs.append(OptionByte(
            name=str(ob.get("name", "")),
            desc=str(desc or ""),
            size=_int(
                ob["width_bits"] if "width_bits" in ob else ob.get("size", 16),
                16,
            ) or 16,
            requires_inverse=bool(
                ob["stores_complement"] if "stores_complement" in ob
                else ob.get("requires_inverse", False)
            ),
            fields=fields,
            offset=offset,
            meta=meta,
        ))
    mask_hex = str(raw.get("mask", "")).replace(" ", "")
    try:
        mask = bytes.fromhex(mask_hex)
    except Exception:
        mask = b""
    uid = raw.get("uid") if isinstance(raw.get("uid"), dict) else {}
    uid_addr_value = uid["address"] if "address" in uid else uid.get("addr")
    uid_size_value = uid["length_bytes"] if "length_bytes" in uid else uid.get("size")
    schema_version = _int(raw.get("schema_version"), 1) if raw.get("schema_version") is not None else 1
    packs_raw = raw.get("packs")
    if isinstance(packs_raw, str):
        packs = [packs_raw]
    elif isinstance(packs_raw, (list, tuple)):
        packs = [str(item) for item in packs_raw]
    else:
        packs = []
    memory_raw = raw.get("memory_mapped")
    memory_mm = (
        _normalize_memory_mapped(memory_raw, raw.get("storage_size"))
        if isinstance(memory_raw, dict) else None
    )
    register_raw = raw.get("register_sequence")
    register_seq = (
        _normalize_register_sequence(register_raw)
        if isinstance(register_raw, dict) else None
    )
    register_notes = (
        raw["register_notes"] if "register_notes" in raw
        else raw.get("register_map")
    )
    extra = {
        key: value for key, value in raw.items()
        if key not in _TOP_LEVEL_KNOWN
    }
    if register_notes is not None:
        extra["register_notes"] = register_notes
    if memory_mm is not None:
        extra["memory_mapped"] = memory_mm
    if register_seq is not None:
        extra["register_sequence"] = register_seq
    extra["schema_version"] = schema_version
    extra["packs"] = list(packs)
    return OptionConfig(
        path=p,
        address=_int(raw.get("address")),
        mask=mask,
        option_bytes=obs,
        id=str(raw.get("id") or ""),
        adapter_id=str(raw.get("adapter") or ""),
        match=_normalize_match(raw.get("match")),
        uid_addr=_int(uid_addr_value),
        uid_size=_int(uid_size_value),
        ap=_int(raw.get("ap")),
        extra=extra,
        schema_version=schema_version,
        packs=packs,
    )
