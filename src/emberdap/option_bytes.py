# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Option-bytes configuration model (strict Profile schema v2, JSON/JSONC).

Only canonical Schema v2 keys and values are accepted.  Any unknown/unsupported
field, invalid value or inconsistent adapter section raises :class:`ProfileError`
with ``"<path>: <reason>"`` in the message (``path`` and ``reason`` are also
available as attributes).  Templates/hidden files are never loaded as ordinary
profiles.

Schema v2 summary (see ``profiles/_template.jsonc`` and
``docs/support-packs.md`` for full details)::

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
      "register_notes": ["optional metadata, shown in the GUI"],
      "option_bytes": [
        {"name": "RDP_USER", "description": "...", "width_bits": 16,
         "offset": "0x0", "stores_complement": false, "reserved": "",
         "fields": [
           {"name": "RDP", "type": "enum", "bit_range": [15, 8],
            "default": "0xAA", "description": "...",
            "choices": [{"value": "0xAA", "description": "Level 0"}]}
         ]}
      ],
      "memory_mapped": {...},
      "register_sequence": {...}
    }
"""
from __future__ import annotations

import ast
import fnmatch
import json
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2
PROFILE_SUFFIXES = (".json", ".jsonc")

_FIELD_TYPES = ("enum", "bool", "integer")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


@lru_cache(maxsize=8192)
def _glob_regex(pattern: str) -> re.Pattern[str]:
    return re.compile(fnmatch.translate(pattern), re.IGNORECASE)


def _match_any_pattern(patterns: list[str], candidates: tuple[str, ...]) -> bool:
    if not patterns:
        return True
    for pattern in patterns:
        regex = _glob_regex(str(pattern).lower())
        for candidate in candidates:
            if regex.match(str(candidate).lower()):
                return True
    return False

_TOP_KEYS = {
    "schema_version", "id", "packs", "adapter", "match", "uid", "ap",
    "address", "option_bytes", "memory_mapped", "register_sequence",
    "register_notes",
}
_MATCH_KEYS = {"vendors", "families", "models"}
_UID_KEYS = {"address", "length_bytes"}
_OB_KEYS = {
    "name", "description", "width_bits", "offset", "stores_complement",
    "reserved", "fields",
}
_FIELD_KEYS = {"name", "type", "bit_range", "default", "description", "choices"}
_CHOICE_KEYS = {"value", "description"}

_GUARD_FIELD_KEYS = {"kind", "field", "source", "values", "message"}
_GUARD_REGISTER_KEYS = {"kind", "address", "mask", "value", "message"}
_CONDITION_KEYS = {"address", "mask", "value", "invert"}

_MM_KEYS = {
    "base_address", "size_bytes", "program_method", "write_width_bytes",
    "write_scope", "skip_ff_chunks", "erase_with_flm", "read_source_label",
    "write_result_note", "reset_after_write", "reset_delay_ms",
    "verify_readback", "ignore_verify_read_error_expression", "variables",
    "guards", "steps",
}
_MM_STEP_PHASES = {
    "unlock", "erase", "before_programming", "after_each_write",
    "after_programming", "lock",
}
_RS_KEYS = {
    "variables", "words", "guards", "steps", "read_source_label",
    "write_result_note", "reset_after_write", "reset_delay_ms",
    "verify_readback", "ignore_verify_read_error_expression",
}
_RS_STEP_PHASES = {"unlock", "write", "lock"}
_WORD_KEYS = {
    "read_address", "write_address", "write_mask", "read_shift", "read_mask",
    "skip", "verify_readback", "verify_mask", "when_expression",
    "unless_expression", "when_register", "unless_register",
}

_CONDITION_STEP_KEYS = {
    "when_expression", "unless_expression", "when_register", "unless_register",
}
_OP_KEYS: dict[str, set[str]] = {
    "write": {"address", "value"},
    "write_word": {"word_index", "address", "mask", "preserve"},
    "set_bits": {"address", "bits"},
    "clear_bits": {"address", "bits"},
    "wait_until": {"address", "mask", "value", "timeout_seconds", "message"},
    "check": {"address", "mask", "value", "message"},
    "delay": {"duration_ms"},
    "nop": set(),
    "fail": {"message"},
    "set": {"name", "value", "value_expression"},
    "read_reg": {"name", "address"},
    "if": {"then", "else"},
    "repeat": {"count", "var", "index_var", "body"},
    "for_each": {"items", "var", "index_var", "body"},
}

# Names available in the safe expression environment (see
# support/adapters/generic.py::_base_env).  Profile variables/step variables
# must not shadow them.
RESERVED_EXPR_NAMES = frozenset({
    "chip", "words", "old_words", "raw", "int", "abs", "min", "max", "len",
    "bool", "get", "range", "read_reg", "startswith", "endswith", "upper",
    "lower",
})


class ProfileError(ValueError):
    """Raised when an option profile cannot be read or fails schema validation."""

    def __init__(self, path: Path | str, reason: str) -> None:
        self.path = str(path)
        self.reason = str(reason)
        super().__init__(f"{self.path}: {self.reason}")


def strip_jsonc_comments(text: str) -> str:
    """Remove JSONC ``//`` and ``/* ... */`` comments, preserving strings.

    The scanner tracks double-quoted JSON strings (including backslash escapes)
    so comment markers inside string literals are left untouched.  Block
    comments are replaced by whitespace/newlines so tokens never merge.
    Unterminated block comments or string literals raise ``ValueError``.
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
            closed = False
            while i < n:
                if text[i] == "*" and i + 1 < n and text[i + 1] == "/":
                    i += 2
                    closed = True
                    break
                if text[i] in "\r\n":
                    out.append(text[i])
                i += 1
            if not closed:
                raise ValueError("未闭合的块注释 /* ... */")
            continue
        out.append(ch)
        i += 1
    if in_string:
        raise ValueError("未闭合的字符串字面量")
    return "".join(out)


def is_profile_file(path: Path | str) -> bool:
    """Return True when *path* looks like a loadable (non-template) profile."""
    p = Path(path)
    if p.name.startswith(("_", ".")):
        return False
    return p.suffix.lower() in PROFILE_SUFFIXES


def iter_profile_files(root: Path | str) -> list[Path]:
    """Recursively list loadable profile files, skipping hidden directories."""
    base = Path(root)
    if not base.is_dir():
        return []
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(base):
        # Hidden directories are not scanned (templates/backups etc.).
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            candidate = Path(dirpath) / name
            if is_profile_file(candidate):
                found.append(candidate)
    return sorted(found)


def collect_profile_files(roots: list[Path] | tuple[Path, ...]) -> list[Path]:
    """Collect profile files from *roots* in order, de-duplicating resolved paths."""
    seen: set[Path] = set()
    out: list[Path] = []
    for root in roots:
        for path in iter_profile_files(root):
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            out.append(path)
    return out


@dataclass
class OptionField:
    """Single bit field inside an :class:`OptionByte`.

    ``type`` mirrors the Schema v2 ``type`` key (``enum``/``bool``/``integer``)
    and ``bit_range`` mirrors ``[msb, lsb]``.
    """

    name: str
    type: str
    bit_range: list[int]
    default: int = 0
    description: str = ""
    choices: list[tuple[int, str]] = field(default_factory=list)

    @property
    def msb(self) -> int:
        return self.bit_range[0]

    @property
    def lsb(self) -> int:
        return self.bit_range[1]

    @property
    def lo(self) -> int:
        return self.bit_range[1]

    @property
    def width(self) -> int:
        return self.bit_range[0] - self.bit_range[1] + 1

    @property
    def mask(self) -> int:
        return ((1 << self.width) - 1) << self.lo

    def decode(self, word: int) -> int:
        return (word >> self.lsb) & ((1 << self.width) - 1)

    def encode(self, word: int, value: int) -> int:
        m = (1 << self.width) - 1
        return (word & ~self.mask) | ((value & m) << self.lsb)


@dataclass
class OptionByte:
    """One option word/byte entry from ``option_bytes``."""

    name: str
    description: str = ""
    width_bits: int = 16
    offset: int | None = None
    stores_complement: bool = False
    reserved: str = ""
    fields: list[OptionField] = field(default_factory=list)


@dataclass
class OptionConfig:
    """Validated Schema v2 option profile."""

    path: Path
    schema_version: int
    id: str
    packs: list[str] = field(default_factory=list)
    adapter_id: str = ""
    match: dict[str, list[str]] = field(default_factory=dict)
    uid_address: int = 0
    uid_length_bytes: int = 0
    ap: int = 0
    address: int | None = None
    option_bytes: list[OptionByte] = field(default_factory=list)
    memory_mapped: dict[str, Any] | None = None
    register_sequence: dict[str, Any] | None = None
    register_notes: list[str] = field(default_factory=list)

    @property
    def word_count(self) -> int:
        return len(self.option_bytes)

    def decode(self, words: list[int]) -> list[dict[str, int]]:
        out: list[dict[str, int]] = []
        for i, ob in enumerate(self.option_bytes):
            word = words[i] if i < len(words) else 0
            out.append({f.name: f.decode(word) for f in ob.fields})
        return out

    def compose(
        self,
        values: list[dict[str, int]],
        base_words: list[int] | None = None,
    ) -> list[int]:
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
            words[i] = w & ((1 << ob.width_bits) - 1)
        return words

    def matches(self, chip: Any) -> bool:
        """Return True if this profile matches a chip (canonical match keys)."""
        match = self.match or {}
        if not any(match.get(k) for k in ("vendors", "families", "models")):
            return False
        return (
            self.matches_vendor(chip)
            and self.matches_family(chip)
            and self.matches_model(chip)
        )

    def matches_vendor(self, chip: Any) -> bool:
        """Match only the vendor portion of ``match`` (fast pre-filter)."""
        match = self.match or {}
        vendor_name = str(getattr(chip, "vendor", "") or "")
        vendor_short = str(getattr(chip, "vendor_name", vendor_name) or vendor_name)
        return _match_any_pattern(
            match.get("vendors", []), (vendor_name, vendor_short)
        )

    def matches_family(self, chip: Any) -> bool:
        """Match only the family/series portion of ``match``."""
        match = self.match or {}
        series = str(getattr(chip, "series", "") or "")
        family = str(getattr(chip, "family", "") or "")
        return _match_any_pattern(
            match.get("families", []),
            (series, family, f"{series} {family}"),
        )

    def matches_model(self, chip: Any) -> bool:
        """Match only the model portion of ``match``."""
        match = self.match or {}
        model = str(getattr(chip, "model", "") or "")
        return _match_any_pattern(match.get("models", []), (model,))


# ---------------------------------------------------------------------------
# strict Schema v2 validation helpers
# ---------------------------------------------------------------------------

def _parse_int(value: Any, where: str, path: Path) -> int:
    if isinstance(value, bool):
        raise ProfileError(path, f"{where}: 必须是整数（不能是布尔值）")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text:
            try:
                return int(text, 0)
            except ValueError:
                pass
    raise ProfileError(path, f"{where}: 无效整数: {value!r}")


def _require_int_range(
    value: Any,
    where: str,
    path: Path,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProfileError(path, f"{where}: 必须是整数，实际为 {value!r}")
    number = value
    if min_value is not None and number < min_value:
        raise ProfileError(path, f"{where}: 数值 {number} 小于下限 {min_value}")
    if max_value is not None and number > max_value:
        raise ProfileError(path, f"{where}: 数值 {number} 大于上限 {max_value}")
    return number


def _parse_bool(value: Any, where: str, path: Path) -> bool:
    if not isinstance(value, bool):
        raise ProfileError(path, f"{where}: 必须是布尔值 true/false")
    return value


def _parse_str(
    value: Any,
    where: str,
    path: Path,
    *,
    non_empty: bool = True,
) -> str:
    if not isinstance(value, str):
        raise ProfileError(path, f"{where}: 必须是字符串")
    if non_empty and not value.strip():
        raise ProfileError(path, f"{where}: 不能为空字符串")
    return value


def _parse_number(
    value: Any,
    where: str,
    path: Path,
    *,
    min_value: float | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ProfileError(path, f"{where}: 必须是数值")
    if min_value is not None and value < min_value:
        raise ProfileError(path, f"{where}: 数值 {value} 小于下限 {min_value}")
    return float(value)


def _check_unknown_keys(
    raw: dict[str, Any],
    allowed: set[str],
    where: str,
    path: Path,
) -> None:
    unknown = sorted(set(raw) - allowed)
    if unknown:
        label = f"{where}." if where else ""
        raise ProfileError(
            path, f"未知字段 {label}{', '.join(repr(k) for k in unknown)}"
        )


def _require_key(raw: dict[str, Any], key: str, where: str, path: Path) -> Any:
    if key not in raw:
        prefix = f"{where}." if where else ""
        raise ProfileError(path, f"缺少必填字段 {prefix}{key}")
    return raw[key]


def _validate_expression(value: Any, where: str, path: Path) -> str:
    expr = _parse_str(value, where, path)
    if len(expr) > 1024:
        raise ProfileError(path, f"{where}: 表达式长度超过 1024 字符限制")
    try:
        ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ProfileError(
            path, f"{where}: 表达式语法错误 {expr!r}: {exc.msg}"
        ) from exc
    return expr


def _validate_int_or_expr(
    value: Any,
    where: str,
    path: Path,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int | None:
    """Validate a static integer or ``"=expression"`` value.

    Returns the static integer, or ``None`` when an expression is used.
    """
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("="):
            expr = stripped[1:].strip()
            if not expr:
                raise ProfileError(path, f"{where}: 表达式不能为空")
            _validate_expression(expr, where, path)
            return None
    number = _parse_int(value, where, path)
    if min_value is not None and number < min_value:
        raise ProfileError(path, f"{where}: 数值 {number} 小于下限 {min_value}")
    if max_value is not None and number > max_value:
        raise ProfileError(path, f"{where}: 数值 {number} 大于上限 {max_value}")
    return number


def _validate_static_int(
    value: Any,
    where: str,
    path: Path,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    number = _validate_int_or_expr(
        value, where, path, min_value=min_value, max_value=max_value
    )
    if number is None:
        raise ProfileError(path, f"{where}: 必须是静态整数，不支持表达式")
    return number


def _validate_var_name(value: Any, where: str, path: Path) -> str:
    name = _parse_str(value, where, path)
    if not name.isidentifier() or name.startswith("_"):
        raise ProfileError(path, f"{where}: 无效变量名 {name!r}")
    if name in RESERVED_EXPR_NAMES:
        raise ProfileError(path, f"{where}: 变量名 {name!r} 与表达式保留名冲突")
    return name


def _validate_condition(raw: Any, where: str, path: Path) -> None:
    if not isinstance(raw, dict):
        raise ProfileError(path, f"{where}: 必须是对象")
    _check_unknown_keys(raw, _CONDITION_KEYS, where, path)
    _validate_int_or_expr(
        _require_key(raw, "address", where, path), f"{where}.address", path,
        min_value=1, max_value=0xFFFFFFFF,
    )
    if "mask" in raw:
        _validate_int_or_expr(
            raw["mask"], f"{where}.mask", path, min_value=1, max_value=0xFFFFFFFF
        )
    if "value" in raw:
        _validate_int_or_expr(
            raw["value"], f"{where}.value", path, min_value=0, max_value=0xFFFFFFFF
        )
    if "invert" in raw:
        _parse_bool(raw["invert"], f"{where}.invert", path)


def _validate_variables(raw: Any, where: str, path: Path) -> None:
    if not isinstance(raw, dict):
        raise ProfileError(path, f"{where}: 必须是对象（变量名 -> 表达式字符串）")
    for name, expr in raw.items():
        key = _validate_var_name(name, f"{where}.{name}", path)
        _validate_expression(expr, f"{where}.{key}", path)


def _validate_guard(raw: Any, where: str, path: Path,
                    field_defs: dict[str, OptionField]) -> None:
    if not isinstance(raw, dict):
        raise ProfileError(path, f"{where}: 必须是对象")
    kind = _parse_str(_require_key(raw, "kind", where, path), f"{where}.kind", path)
    if kind == "field":
        _check_unknown_keys(raw, _GUARD_FIELD_KEYS, where, path)
        field_name = _parse_str(
            _require_key(raw, "field", where, path), f"{where}.field", path
        )
        field_def = field_defs.get(field_name)
        if field_def is None:
            raise ProfileError(path, f"{where}.field: 未定义字段 {field_name!r}")
        source = raw.get("source", "both")
        if source not in ("old", "new", "both"):
            raise ProfileError(
                path, f"{where}.source: 必须是 'old'、'new' 或 'both'，实际为 {source!r}"
            )
        values = _require_key(raw, "values", where, path)
        if not isinstance(values, list) or not values:
            raise ProfileError(path, f"{where}.values: 必须是非空数组")
        max_value = (1 << field_def.width) - 1
        for i, item in enumerate(values):
            number = _parse_int(item, f"{where}.values[{i}]", path)
            if number < 0 or number > max_value:
                raise ProfileError(
                    path,
                    f"{where}.values[{i}]: 值 {number} 超出字段 {field_name} "
                    f"位宽范围 0..0x{max_value:X}",
                )
        if "message" in raw:
            _parse_str(raw["message"], f"{where}.message", path)
        return
    if kind == "register_bits":
        _check_unknown_keys(raw, _GUARD_REGISTER_KEYS, where, path)
        _validate_static_int(
            _require_key(raw, "address", where, path), f"{where}.address", path,
            min_value=1, max_value=0xFFFFFFFF,
        )
        _validate_static_int(
            _require_key(raw, "mask", where, path), f"{where}.mask", path,
            min_value=1, max_value=0xFFFFFFFF,
        )
        _validate_static_int(
            _require_key(raw, "value", where, path), f"{where}.value", path,
            min_value=0, max_value=0xFFFFFFFF,
        )
        if "message" in raw:
            _parse_str(raw["message"], f"{where}.message", path)
        return
    raise ProfileError(
        path, f"{where}.kind: 必须是 'field' 或 'register_bits'，实际为 {kind!r}"
    )


def _validate_guards(raw: Any, where: str, path: Path,
                     field_defs: dict[str, OptionField]) -> None:
    if not isinstance(raw, list):
        raise ProfileError(path, f"{where}: 必须是数组")
    for i, guard in enumerate(raw):
        _validate_guard(guard, f"{where}[{i}]", path, field_defs)


def _validate_steps(
    raw: Any,
    where: str,
    path: Path,
    *,
    option_count: int,
) -> None:
    if not isinstance(raw, list):
        raise ProfileError(path, f"{where}: 必须是数组")
    for i, step in enumerate(raw):
        _validate_step(step, f"{where}[{i}]", path, option_count=option_count)


def _step_resolve(value: Any, key: str, where: str, path: Path,
                  *, min_value: int | None = None,
                  max_value: int | None = None) -> int | None:
    if key not in value:
        return None
    return _validate_int_or_expr(
        value[key], f"{where}.{key}", path,
        min_value=min_value, max_value=max_value,
    )


def _validate_step(step: Any, where: str, path: Path, *, option_count: int) -> None:
    if not isinstance(step, dict):
        raise ProfileError(path, f"{where}: 步骤必须是对象")
    op = _require_key(step, "op", where, path)
    if not isinstance(op, str) or op not in _OP_KEYS:
        raise ProfileError(
            path,
            f"{where}.op: 不支持的 op {op!r}（允许: {', '.join(sorted(_OP_KEYS))}）",
        )
    allowed = {"op"} | _CONDITION_STEP_KEYS | _OP_KEYS[op]
    _check_unknown_keys(step, allowed, where, path)

    for expr_key in ("when_expression", "unless_expression"):
        if expr_key in step:
            _validate_expression(step[expr_key], f"{where}.{expr_key}", path)
    for cond_key in ("when_register", "unless_register"):
        if cond_key in step:
            _validate_condition(step[cond_key], f"{where}.{cond_key}", path)

    def _require(key: str) -> Any:
        return _require_key(step, key, where, path)

    if op == "write":
        _validate_int_or_expr(_require("address"), f"{where}.address", path,
                              min_value=1, max_value=0xFFFFFFFF)
        _validate_int_or_expr(_require("value"), f"{where}.value", path,
                              min_value=0, max_value=0xFFFFFFFF)
    elif op == "write_word":
        index = _require_int_range(
            _require("word_index"), f"{where}.word_index", path,
            min_value=0, max_value=option_count - 1,
        )
        del index
        if "address" in step:
            _validate_int_or_expr(step["address"], f"{where}.address", path,
                                  min_value=1, max_value=0xFFFFFFFF)
        if "mask" in step:
            _validate_int_or_expr(step["mask"], f"{where}.mask", path,
                                  min_value=1, max_value=0xFFFFFFFF)
        if "preserve" in step:
            _parse_bool(step["preserve"], f"{where}.preserve", path)
    elif op in ("set_bits", "clear_bits"):
        _validate_int_or_expr(_require("address"), f"{where}.address", path,
                              min_value=1, max_value=0xFFFFFFFF)
        _validate_int_or_expr(_require("bits"), f"{where}.bits", path,
                              min_value=0, max_value=0xFFFFFFFF)
    elif op in ("wait_until", "check"):
        _validate_int_or_expr(_require("address"), f"{where}.address", path,
                              min_value=1, max_value=0xFFFFFFFF)
        if "mask" in step:
            _validate_int_or_expr(step["mask"], f"{where}.mask", path,
                                  min_value=1, max_value=0xFFFFFFFF)
        _validate_int_or_expr(_require("value"), f"{where}.value", path,
                              min_value=0, max_value=0xFFFFFFFF)
        if op == "wait_until" and "timeout_seconds" in step:
            _parse_number(step["timeout_seconds"], f"{where}.timeout_seconds",
                          path, min_value=0.001)
        if "message" in step:
            _parse_str(step["message"], f"{where}.message", path)
    elif op == "delay":
        _validate_int_or_expr(_require("duration_ms"), f"{where}.duration_ms",
                              path, min_value=0)
    elif op == "nop":
        pass
    elif op == "fail":
        if "message" in step:
            _parse_str(step["message"], f"{where}.message", path)
    elif op == "set":
        _validate_var_name(_require("name"), f"{where}.name", path)
        has_value = "value" in step
        has_expr = "value_expression" in step
        if not has_value and not has_expr:
            raise ProfileError(path, f"{where}: set 需要 value 或 value_expression")
        if has_value and has_expr:
            raise ProfileError(path, f"{where}: set 不能同时提供 value 与 value_expression")
        if has_expr:
            _validate_expression(step["value_expression"],
                                 f"{where}.value_expression", path)
        else:
            _validate_int_or_expr(step["value"], f"{where}.value", path)
    elif op == "read_reg":
        _validate_var_name(_require("name"), f"{where}.name", path)
        _validate_int_or_expr(_require("address"), f"{where}.address", path,
                              min_value=1, max_value=0xFFFFFFFF)
    elif op == "if":
        if not any(k in step for k in _CONDITION_STEP_KEYS):
            raise ProfileError(
                path, f"{where}: if 步骤至少需要一个条件字段"
                "（when_expression/unless_expression/when_register/unless_register）"
            )
        if "then" not in step:
            raise ProfileError(path, f"{where}: if 步骤缺少 then")
        _validate_steps(step["then"], f"{where}.then", path, option_count=option_count)
        if "else" in step:
            _validate_steps(step["else"], f"{where}.else", path,
                            option_count=option_count)
    elif op == "repeat":
        count = _validate_int_or_expr(_require("count"), f"{where}.count", path,
                                      min_value=0, max_value=1024)
        del count
        if "var" in step:
            _validate_var_name(step["var"], f"{where}.var", path)
        if "index_var" in step:
            _validate_var_name(step["index_var"], f"{where}.index_var", path)
        if "body" not in step:
            raise ProfileError(path, f"{where}: repeat 步骤缺少 body")
        _validate_steps(step["body"], f"{where}.body", path, option_count=option_count)
    elif op == "for_each":
        items = _require("items")
        if isinstance(items, list):
            if len(items) > 1024:
                raise ProfileError(path, f"{where}.items: 列表长度超过 1024 限制")
        elif isinstance(items, str):
            expr = items.strip()
            if not expr:
                raise ProfileError(path, f"{where}.items: 表达式不能为空")
            if expr.startswith("="):
                expr = expr[1:].strip()
                if not expr:
                    raise ProfileError(path, f"{where}.items: 表达式不能为空")
            _validate_expression(expr, f"{where}.items", path)
        else:
            raise ProfileError(
                path, f"{where}.items: 必须是数组或表达式字符串"
            )
        if "var" in step:
            _validate_var_name(step["var"], f"{where}.var", path)
        if "index_var" in step:
            _validate_var_name(step["index_var"], f"{where}.index_var", path)
        if "body" not in step:
            raise ProfileError(path, f"{where}: for_each 步骤缺少 body")
        _validate_steps(step["body"], f"{where}.body", path, option_count=option_count)


def _validate_step_phases(
    raw: Any,
    where: str,
    path: Path,
    *,
    allowed_phases: set[str],
    option_count: int,
) -> None:
    if not isinstance(raw, dict):
        raise ProfileError(path, f"{where}: 必须是对象（阶段名 -> 步骤数组）")
    _check_unknown_keys(raw, allowed_phases, where, path)
    for phase, steps in raw.items():
        _validate_steps(steps, f"{where}.{phase}", path, option_count=option_count)


def _validate_memory_mapped(
    raw: Any,
    path: Path,
    *,
    option_bytes: list[OptionByte],
    field_defs: dict[str, OptionField],
) -> dict[str, Any]:
    where = "memory_mapped"
    if not isinstance(raw, dict):
        raise ProfileError(path, f"{where}: 必须是对象")
    _check_unknown_keys(raw, _MM_KEYS, where, path)
    _validate_static_int(
        _require_key(raw, "base_address", where, path), f"{where}.base_address",
        path, min_value=1, max_value=0xFFFFFFFF,
    )
    size_bytes = _require_int_range(
        _require_key(raw, "size_bytes", where, path), f"{where}.size_bytes",
        path, min_value=1,
    )
    if "program_method" in raw:
        method = _parse_str(raw["program_method"], f"{where}.program_method", path)
        if method not in ("direct", "flm"):
            raise ProfileError(
                path, f"{where}.program_method: 必须是 'direct' 或 'flm'，实际为 {method!r}"
            )
    if "write_width_bytes" in raw:
        unit = _require_int_range(
            raw["write_width_bytes"], f"{where}.write_width_bytes", path,
            min_value=1, max_value=4,
        )
        if unit not in (1, 2, 4):
            raise ProfileError(
                path, f"{where}.write_width_bytes: 必须是 1/2/4，实际为 {unit}"
            )
    if "write_scope" in raw:
        scope = _parse_str(raw["write_scope"], f"{where}.write_scope", path)
        if scope not in ("option_bytes", "all"):
            raise ProfileError(
                path, f"{where}.write_scope: 必须是 'option_bytes' 或 'all'，实际为 {scope!r}"
            )
    for bool_key in ("skip_ff_chunks", "erase_with_flm", "reset_after_write",
                     "verify_readback"):
        if bool_key in raw:
            _parse_bool(raw[bool_key], f"{where}.{bool_key}", path)
    for label_key in ("read_source_label", "write_result_note"):
        if label_key in raw:
            _parse_str(raw[label_key], f"{where}.{label_key}", path)
    if "reset_delay_ms" in raw:
        _parse_number(raw["reset_delay_ms"], f"{where}.reset_delay_ms", path,
                      min_value=0)
    if "ignore_verify_read_error_expression" in raw:
        _validate_expression(
            raw["ignore_verify_read_error_expression"],
            f"{where}.ignore_verify_read_error_expression", path,
        )
    if "variables" in raw:
        _validate_variables(raw["variables"], f"{where}.variables", path)
    if "guards" in raw:
        _validate_guards(raw["guards"], f"{where}.guards", path, field_defs)
    intervals: list[tuple[int, int, str]] = []
    for i, ob in enumerate(option_bytes):
        if ob.offset is None:
            raise ProfileError(
                path, f"option_bytes[{i}].offset: memory_mapped 模式必须提供字节偏移"
            )
        footprint = 2 if (ob.stores_complement and ob.width_bits <= 8) else ob.width_bits // 8
        if ob.offset < 0 or ob.offset + footprint > size_bytes:
            raise ProfileError(
                path,
                f"option_bytes[{i}].offset: 偏移 0x{ob.offset:X} + {footprint} 字节"
                f" 超出 size_bytes={size_bytes} (0x{size_bytes:X})",
            )
        intervals.append((ob.offset, ob.offset + footprint, ob.name))
    intervals.sort()
    for (s1, e1, n1), (s2, e2, n2) in zip(intervals, intervals[1:]):
        if s2 < e1:
            raise ProfileError(
                path,
                f"option_bytes offset 重叠: {n1} [0x{s1:X},0x{e1:X}) 与 "
                f"{n2} [0x{s2:X},0x{e2:X})",
            )
    if "steps" in raw:
        _validate_step_phases(
            raw["steps"], f"{where}.steps", path,
            allowed_phases=_MM_STEP_PHASES, option_count=len(option_bytes),
        )
    return raw


def _validate_register_sequence(
    raw: Any,
    path: Path,
    *,
    option_bytes: list[OptionByte],
    field_defs: dict[str, OptionField],
) -> dict[str, Any]:
    where = "register_sequence"
    if not isinstance(raw, dict):
        raise ProfileError(path, f"{where}: 必须是对象")
    _check_unknown_keys(raw, _RS_KEYS, where, path)
    _require_key(raw, "words", where, path)
    if "variables" in raw:
        _validate_variables(raw["variables"], f"{where}.variables", path)
    if "guards" in raw:
        _validate_guards(raw["guards"], f"{where}.guards", path, field_defs)
    for label_key in ("read_source_label", "write_result_note"):
        if label_key in raw:
            _parse_str(raw[label_key], f"{where}.{label_key}", path)
    for bool_key in ("reset_after_write", "verify_readback"):
        if bool_key in raw:
            _parse_bool(raw[bool_key], f"{where}.{bool_key}", path)
    if "reset_delay_ms" in raw:
        _parse_number(raw["reset_delay_ms"], f"{where}.reset_delay_ms", path,
                      min_value=0)
    if "ignore_verify_read_error_expression" in raw:
        _validate_expression(
            raw["ignore_verify_read_error_expression"],
            f"{where}.ignore_verify_read_error_expression", path,
        )
    words = raw["words"]
    if not isinstance(words, list):
        raise ProfileError(path, f"{where}.words: 必须是数组")
    if len(words) != len(option_bytes):
        raise ProfileError(
            path,
            f"{where}.words: 数量 {len(words)} 与 option_bytes 数量 "
            f"{len(option_bytes)} 不一致",
        )
    for i, word in enumerate(words):
        wwhere = f"{where}.words[{i}]"
        if not isinstance(word, dict):
            raise ProfileError(path, f"{wwhere}: 必须是对象")
        _check_unknown_keys(word, _WORD_KEYS, wwhere, path)
        skip = _parse_bool(word["skip"], f"{wwhere}.skip", path) if "skip" in word else False
        if not skip:
            for addr_key in ("read_address", "write_address"):
                _validate_static_int(
                    _require_key(word, addr_key, wwhere, path),
                    f"{wwhere}.{addr_key}", path,
                    min_value=1, max_value=0xFFFFFFFF,
                )
        else:
            for addr_key in ("read_address", "write_address"):
                if addr_key in word:
                    _validate_static_int(
                        word[addr_key], f"{wwhere}.{addr_key}", path,
                        min_value=1, max_value=0xFFFFFFFF,
                    )
        for mask_key in ("write_mask", "read_mask", "verify_mask"):
            if mask_key in word:
                _validate_static_int(
                    word[mask_key], f"{wwhere}.{mask_key}", path,
                    min_value=1, max_value=0xFFFFFFFF,
                )
        if "read_shift" in word:
            _require_int_range(word["read_shift"], f"{wwhere}.read_shift", path,
                               min_value=0, max_value=31)
        if "verify_readback" in word:
            _parse_bool(word["verify_readback"], f"{wwhere}.verify_readback", path)
        for expr_key in ("when_expression", "unless_expression"):
            if expr_key in word:
                _validate_expression(word[expr_key], f"{wwhere}.{expr_key}", path)
        for cond_key in ("when_register", "unless_register"):
            if cond_key in word:
                _validate_condition(word[cond_key], f"{wwhere}.{cond_key}", path)
    if "steps" in raw:
        _validate_step_phases(
            raw["steps"], f"{where}.steps", path,
            allowed_phases=_RS_STEP_PHASES, option_count=len(option_bytes),
        )
    return raw


def _parse_option_bytes(
    raw: Any,
    path: Path,
) -> tuple[list[OptionByte], dict[str, OptionField]]:
    where = "option_bytes"
    if not isinstance(raw, list):
        raise ProfileError(path, "option_bytes: 必须是数组")
    option_bytes: list[OptionByte] = []
    ob_names: set[str] = set()
    field_defs: dict[str, OptionField] = {}
    for ob_index, raw_ob in enumerate(raw):
        ow = f"{where}[{ob_index}]"
        if not isinstance(raw_ob, dict):
            raise ProfileError(path, f"{ow}: 必须是对象")
        _check_unknown_keys(raw_ob, _OB_KEYS, ow, path)
        name = _parse_str(_require_key(raw_ob, "name", ow, path), f"{ow}.name", path)
        if name in ob_names:
            raise ProfileError(path, f"{ow}.name: 选项字名称重复 {name!r}")
        ob_names.add(name)
        description = ""
        if "description" in raw_ob:
            description = _parse_str(
                raw_ob["description"], f"{ow}.description", path, non_empty=False
            )
        width_bits = _require_int_range(
            _require_key(raw_ob, "width_bits", ow, path), f"{ow}.width_bits",
            path, min_value=8, max_value=32,
        )
        if width_bits not in (8, 16, 32):
            raise ProfileError(
                path, f"{ow}.width_bits: 必须是 8/16/32，实际为 {width_bits}"
            )
        offset: int | None = None
        if "offset" in raw_ob:
            offset = _parse_int(raw_ob["offset"], f"{ow}.offset", path)
            if offset < 0:
                raise ProfileError(path, f"{ow}.offset: 数值 {offset} 不能为负")
        stores_complement = False
        if "stores_complement" in raw_ob:
            stores_complement = _parse_bool(
                raw_ob["stores_complement"], f"{ow}.stores_complement", path
            )
        if stores_complement and width_bits != 8:
            raise ProfileError(
                path,
                f"{ow}.stores_complement: 仅 8 位选项字节支持值+反码存储"
                f"（width_bits={width_bits}）",
            )
        reserved = ""
        if "reserved" in raw_ob:
            reserved = _parse_str(
                raw_ob["reserved"], f"{ow}.reserved", path, non_empty=False
            )
        if "fields" not in raw_ob:
            raise ProfileError(path, f"{ow}.fields: 缺少必填字段 fields")
        raw_fields = raw_ob["fields"]
        if not isinstance(raw_fields, list):
            raise ProfileError(path, f"{ow}.fields: 必须是数组")
        fields: list[OptionField] = []
        used_mask = 0
        for fi, raw_field in enumerate(raw_fields):
            fw = f"{ow}.fields[{fi}]"
            if not isinstance(raw_field, dict):
                raise ProfileError(path, f"{fw}: 必须是对象")
            _check_unknown_keys(raw_field, _FIELD_KEYS, fw, path)
            fname = _parse_str(
                _require_key(raw_field, "name", fw, path), f"{fw}.name", path
            )
            if not fname.isidentifier():
                raise ProfileError(
                    path,
                    f"{fw}.name: 字段名必须是合法标识符，实际为 {fname!r}",
                )
            if fname in field_defs:
                raise ProfileError(path, f"{fw}.name: 字段名重复 {fname!r}")
            ftype = _parse_str(
                _require_key(raw_field, "type", fw, path), f"{fw}.type", path
            )
            if ftype not in _FIELD_TYPES:
                raise ProfileError(
                    path,
                    f"{fw}.type: 必须是 enum/bool/integer，实际为 {ftype!r}",
                )
            bit_range = _require_key(raw_field, "bit_range", fw, path)
            if (
                not isinstance(bit_range, list)
                or len(bit_range) != 2
                or any(isinstance(v, bool) or not isinstance(v, int) for v in bit_range)
            ):
                raise ProfileError(
                    path, f"{fw}.bit_range: 必须是 [msb, lsb] 两个整数"
                )
            msb, lsb = bit_range
            if msb < lsb:
                raise ProfileError(
                    path, f"{fw}.bit_range: 必须满足 msb >= lsb，实际为 [{msb}, {lsb}]"
                )
            if lsb < 0 or msb >= width_bits:
                raise ProfileError(
                    path,
                    f"{fw}.bit_range: [{msb}, {lsb}] 超出 width_bits={width_bits}",
                )
            field_width = msb - lsb + 1
            max_value = (1 << field_width) - 1
            if ftype == "bool" and field_width != 1:
                raise ProfileError(
                    path, f"{fw}.bit_range: bool 字段位宽必须为 1，实际为 {field_width}"
                )
            default = _parse_int(
                _require_key(raw_field, "default", fw, path), f"{fw}.default", path
            )
            if default < 0 or default > max_value:
                raise ProfileError(
                    path,
                    f"{fw}.default: 值 {default} 超出字段位宽范围 0..0x{max_value:X}",
                )
            fdesc = ""
            if "description" in raw_field:
                fdesc = _parse_str(
                    raw_field["description"], f"{fw}.description", path,
                    non_empty=False,
                )
            choices: list[tuple[int, str]] = []
            if "choices" in raw_field:
                raw_choices = raw_field["choices"]
                if not isinstance(raw_choices, list):
                    raise ProfileError(path, f"{fw}.choices: 必须是数组")
                seen_choice: set[int] = set()
                for ci, raw_choice in enumerate(raw_choices):
                    cw = f"{fw}.choices[{ci}]"
                    if not isinstance(raw_choice, dict):
                        raise ProfileError(path, f"{cw}: 必须是对象")
                    _check_unknown_keys(raw_choice, _CHOICE_KEYS, cw, path)
                    value = _parse_int(
                        _require_key(raw_choice, "value", cw, path),
                        f"{cw}.value", path,
                    )
                    if value < 0 or value > max_value:
                        raise ProfileError(
                            path,
                            f"{cw}.value: 值 {value} 超出字段位宽范围 0..0x{max_value:X}",
                        )
                    if value in seen_choice:
                        raise ProfileError(
                            path, f"{cw}.value: 选项值重复 {value} (0x{value:X})"
                        )
                    seen_choice.add(value)
                    cdesc = _parse_str(
                        _require_key(raw_choice, "description", cw, path),
                        f"{cw}.description", path, non_empty=False,
                    )
                    choices.append((value, cdesc))
            if ftype in ("enum", "bool"):
                if not choices:
                    raise ProfileError(path, f"{fw}.choices: {ftype} 字段必须提供 choices")
                if default not in {v for v, _ in choices}:
                    raise ProfileError(
                        path,
                        f"{fw}.default: {ftype} 字段默认值 {default} 未出现在 choices 中",
                    )
            field_mask = ((1 << field_width) - 1) << lsb
            if used_mask & field_mask:
                raise ProfileError(
                    path, f"{fw}.bit_range: 字段 {fname!r} 与同一选项字内的其他字段重叠"
                )
            used_mask |= field_mask
            option_field = OptionField(
                name=fname,
                type=ftype,
                bit_range=[msb, lsb],
                default=default,
                description=fdesc,
                choices=choices,
            )
            fields.append(option_field)
            field_defs[fname] = option_field
        option_bytes.append(OptionByte(
            name=name,
            description=description,
            width_bits=width_bits,
            offset=offset,
            stores_complement=stores_complement,
            reserved=reserved,
            fields=fields,
        ))
    return option_bytes, field_defs


def _parse_profile(path: Path, raw: dict[str, Any]) -> OptionConfig:
    _check_unknown_keys(raw, _TOP_KEYS, "", path)

    raw_schema = _require_key(raw, "schema_version", "", path)
    if isinstance(raw_schema, bool) or not isinstance(raw_schema, int):
        raise ProfileError(
            path, f"schema_version: 必须是整数 {SCHEMA_VERSION}，实际为 {raw_schema!r}"
        )
    if raw_schema != SCHEMA_VERSION:
        raise ProfileError(
            path, f"schema_version: 必须为 {SCHEMA_VERSION}，实际为 {raw_schema}"
        )
    schema_version = raw_schema

    profile_id = _parse_str(_require_key(raw, "id", "", path), "id", path)
    if not _ID_RE.match(profile_id):
        raise ProfileError(
            path,
            f"id: 必须是 [A-Za-z0-9_.-] 组成的标识符（不能含空白或特殊字符），"
            f"实际为 {profile_id!r}",
        )

    packs: list[str] = []
    if "packs" in raw:
        raw_packs = raw["packs"]
        if not isinstance(raw_packs, list):
            raise ProfileError(path, "packs: 必须是字符串数组")
        seen_packs: set[str] = set()
        for i, item in enumerate(raw_packs):
            pack_name = _parse_str(item, f"packs[{i}]", path)
            if not _ID_RE.match(pack_name):
                raise ProfileError(
                    path, f"packs[{i}]: 无效的 CMSIS-Pack 名称 {pack_name!r}"
                )
            if pack_name in seen_packs:
                raise ProfileError(path, f"packs[{i}]: Pack 名称重复 {pack_name!r}")
            seen_packs.add(pack_name)
            packs.append(pack_name)

    adapter_id = ""
    if "adapter" in raw:
        adapter_id = _parse_str(raw["adapter"], "adapter", path)
        if not _ID_RE.match(adapter_id):
            raise ProfileError(path, f"adapter: 无效的适配器 ID {adapter_id!r}")

    raw_match = _require_key(raw, "match", "", path)
    if not isinstance(raw_match, dict):
        raise ProfileError(path, "match: 必须是对象")
    _check_unknown_keys(raw_match, _MATCH_KEYS, "match", path)
    if not raw_match:
        raise ProfileError(
            path, "match: 至少需要 vendors/families/models 中的一组非空匹配规则"
        )
    match: dict[str, list[str]] = {}
    for key in ("vendors", "families", "models"):
        if key not in raw_match:
            continue
        patterns = raw_match[key]
        if not isinstance(patterns, list) or not patterns:
            raise ProfileError(path, f"match.{key}: 必须是非空字符串数组")
        cleaned: list[str] = []
        for i, pattern in enumerate(patterns):
            cleaned.append(_parse_str(pattern, f"match.{key}[{i}]", path))
        match[key] = cleaned

    uid_address = 0
    uid_length_bytes = 0
    if "uid" in raw:
        raw_uid = raw["uid"]
        if not isinstance(raw_uid, dict):
            raise ProfileError(path, "uid: 必须是对象")
        _check_unknown_keys(raw_uid, _UID_KEYS, "uid", path)
        uid_address = _validate_static_int(
            _require_key(raw_uid, "address", "uid", path), "uid.address", path,
            min_value=1, max_value=0xFFFFFFFF,
        )
        uid_length_bytes = _require_int_range(
            _require_key(raw_uid, "length_bytes", "uid", path),
            "uid.length_bytes", path, min_value=1,
        )

    ap = 0
    if "ap" in raw:
        ap = _require_int_range(raw["ap"], "ap", path, min_value=0, max_value=255)

    address: int | None = None
    if "address" in raw:
        address = _validate_static_int(
            raw["address"], "address", path, min_value=1, max_value=0xFFFFFFFF
        )

    register_notes: list[str] = []
    if "register_notes" in raw:
        raw_notes = raw["register_notes"]
        if not isinstance(raw_notes, list):
            raise ProfileError(path, "register_notes: 必须是字符串数组")
        for i, note in enumerate(raw_notes):
            register_notes.append(_parse_str(note, f"register_notes[{i}]", path,
                                             non_empty=False))

    option_bytes: list[OptionByte] = []
    field_defs: dict[str, OptionField] = {}
    if "option_bytes" in raw:
        option_bytes, field_defs = _parse_option_bytes(raw["option_bytes"], path)

    has_mm = "memory_mapped" in raw
    has_rs = "register_sequence" in raw
    memory_mapped: dict[str, Any] | None = None
    register_sequence: dict[str, Any] | None = None

    if has_mm and has_rs:
        raise ProfileError(path, "memory_mapped 与 register_sequence 不能同时出现")
    if adapter_id == "memory_mapped":
        if not has_mm:
            raise ProfileError(
                path, "adapter='memory_mapped' 必须提供 memory_mapped 段"
            )
        if not option_bytes:
            raise ProfileError(
                path, "adapter='memory_mapped' 必须提供非空 option_bytes"
            )
        if address is not None:
            raise ProfileError(
                path,
                "adapter='memory_mapped' 不允许顶层 address"
                "（请使用 memory_mapped.base_address / size_bytes）",
            )
    elif adapter_id == "register_sequence":
        if not has_rs:
            raise ProfileError(
                path, "adapter='register_sequence' 必须提供 register_sequence 段"
            )
        if not option_bytes:
            raise ProfileError(
                path, "adapter='register_sequence' 必须提供非空 option_bytes"
            )
        if address is not None:
            raise ProfileError(
                path, "adapter='register_sequence' 不允许顶层 address"
            )
    elif adapter_id == "stm32f4":
        if has_mm or has_rs:
            raise ProfileError(
                path, "adapter='stm32f4' 不允许 memory_mapped/register_sequence 段"
            )
        if address is None:
            raise ProfileError(path, "adapter='stm32f4' 必须提供顶层 address")
        if len(option_bytes) < 2:
            raise ProfileError(
                path, "adapter='stm32f4' 至少需要 2 个 option_bytes（OPTCR 两个半字）"
            )
    elif adapter_id:
        if has_mm or has_rs:
            raise ProfileError(
                path,
                f"adapter={adapter_id!r} 不接受 memory_mapped/register_sequence 段"
                "（仅内置通用适配器使用这两个段）",
            )
        if not option_bytes:
            raise ProfileError(path, f"adapter={adapter_id!r} 必须提供非空 option_bytes")
    else:
        if has_mm or has_rs:
            raise ProfileError(
                path, "未指定 adapter 时不允许 memory_mapped/register_sequence 段"
            )
        if option_bytes:
            raise ProfileError(path, "未指定 adapter 时不允许 option_bytes")
        if address is not None:
            raise ProfileError(path, "未指定 adapter 时不允许顶层 address")

    if has_mm:
        memory_mapped = _validate_memory_mapped(
            raw["memory_mapped"], path,
            option_bytes=option_bytes, field_defs=field_defs,
        )
    if has_rs:
        register_sequence = _validate_register_sequence(
            raw["register_sequence"], path,
            option_bytes=option_bytes, field_defs=field_defs,
        )

    return OptionConfig(
        path=path,
        schema_version=schema_version,
        id=profile_id,
        packs=packs,
        adapter_id=adapter_id,
        match=match,
        uid_address=uid_address,
        uid_length_bytes=uid_length_bytes,
        ap=ap,
        address=address,
        option_bytes=option_bytes,
        memory_mapped=memory_mapped,
        register_sequence=register_sequence,
        register_notes=register_notes,
    )


def load_option_config(path: Path | str | None) -> OptionConfig:
    """Load and strictly validate a Schema v2 option profile.

    Raises :class:`ProfileError` with ``"<path>: <reason>"`` on any failure.
    """
    if path is None:
        raise ProfileError("<未指定>", "缺少 Profile 文件路径")
    p = Path(path)
    if not p.is_file():
        raise ProfileError(p, "文件不存在或不是普通文件")
    if not is_profile_file(p):
        raise ProfileError(
            p,
            "不是可加载的 Profile 文件（模板/隐藏文件或扩展名不受支持；"
            f"允许扩展名: {', '.join(PROFILE_SUFFIXES)}）",
        )
    try:
        text = p.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ProfileError(p, f"读取文件失败: {exc}") from exc
    try:
        stripped = strip_jsonc_comments(text)
    except ValueError as exc:
        raise ProfileError(p, f"JSONC 注释解析失败: {exc}") from exc
    try:
        raw = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise ProfileError(
            p,
            f"JSON 语法错误（第 {exc.lineno} 行第 {exc.colno} 列）: {exc.msg}",
        ) from exc
    if not isinstance(raw, dict):
        raise ProfileError(p, "顶层必须是 JSON 对象")
    return _parse_profile(p, raw)
