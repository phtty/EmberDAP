# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Profile-driven option-byte adapters.

Two generic adapters let chip families be described in ``*.json`` profiles
instead of Python code:

* ``memory_mapped``: option bytes live in a memory-mapped region; the profile
  supplies the byte layout and either declarative register sequences
  (unlock/erase/program/lock) or an option FLM for programming.
* ``register_sequence``: each option word maps to read/write registers; the
  profile supplies register addresses, masks, guards and operation sequences.

Both share a small declarative operation executor supporting conditions,
waits, bit operations, static/word writes and post-condition checks.  The
executor is deliberately data-only: profiles cannot execute Python code.
"""
from __future__ import annotations

import ast
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...chips import ChipInfo
from ...i18n import tr
from ...option_bytes import OptionConfig
from ..interfaces import OptionByteResult, OptionByteTransport
from ..utils import to_int
from .base import BaseOptionByteAdapter, wait_until


def _mask(value: Any, default: int = 0xFFFFFFFF) -> int:
    return to_int(value, default) & 0xFFFFFFFF


class SafeExprError(ValueError):
    """Raised when a profile expression uses unsupported syntax/operations."""


def _safe_read_reg(target: OptionByteTransport):
    def read_reg(addr: Any) -> int:
        a = to_int(addr)
        if a <= 0 or a > 0xFFFFFFFF:
            raise SafeExprError(
                tr("support.generic.read_reg_invalid_address", address=addr)
            )
        return target.read_memory(a) & 0xFFFFFFFF
    return read_reg


def _safe_range(start: Any, stop: Any | None = None, step: Any = 1) -> list[int]:
    s = to_int(start)
    e = to_int(stop) if stop is not None else 0
    st = to_int(step, 1) or 1
    if stop is None:
        s, e = 0, s
    if st == 0:
        raise SafeExprError(tr("support.generic.range_zero_step"))
    count = len(range(s, e, st))
    if count < 0 or count > 1024:
        raise SafeExprError(tr("support.generic.range_length_limit"))
    return list(range(s, e, st))


class _SafeExprEvaluator:
    """Tiny whitelist AST evaluator (no attributes/imports/arbitrary calls)."""

    def __init__(self, env: dict[str, Any]) -> None:
        self.env = env

    def eval(self, expr: str) -> Any:
        if not isinstance(expr, str) or len(expr) > 1024:
            raise SafeExprError(tr("support.generic.expression_too_long"))
        try:
            tree = ast.parse(expr, mode="eval")
        except SyntaxError as exc:
            raise SafeExprError(
                tr(
                    "support.generic.expression_syntax_error",
                    expression=expr,
                    message=exc.msg,
                )
            ) from exc
        return self._node(tree.body)

    def _node(self, node: ast.AST) -> Any:
        method = getattr(self, f"_n_{type(node).__name__}", None)
        if method is None:
            raise SafeExprError(
                tr(
                    "support.generic.unsupported_expression_syntax",
                    syntax=type(node).__name__,
                )
            )
        return method(node)

    def _n_Constant(self, node: ast.Constant) -> Any:
        if isinstance(node.value, (int, bool, str, type(None), float)):
            return node.value
        raise SafeExprError(
            tr(
                "support.generic.unsupported_constant_type",
                type_name=type(node.value).__name__,
            )
        )

    def _n_Name(self, node: ast.Name) -> Any:
        name = node.id
        if name.startswith("__") or name not in self.env:
            raise SafeExprError(
                tr("support.generic.unknown_variable", name=name)
            )
        return self.env[name]

    def _n_UnaryOp(self, node: ast.UnaryOp) -> Any:
        val = self._node(node.operand)
        if isinstance(node.op, ast.UAdd):
            return +val
        if isinstance(node.op, ast.USub):
            return -val
        if isinstance(node.op, ast.Invert):
            return ~int(val)
        if isinstance(node.op, ast.Not):
            return not val
        raise SafeExprError(tr("support.generic.unsupported_unary_operator"))

    def _n_BinOp(self, node: ast.BinOp) -> Any:
        left = self._node(node.left)
        right = self._node(node.right)
        op = node.op
        if isinstance(op, ast.Add):
            return left + right
        if isinstance(op, ast.Sub):
            return left - right
        if isinstance(op, ast.Mult):
            if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
                raise SafeExprError(tr("support.generic.multiply_numeric_only"))
            return left * right
        if isinstance(op, ast.FloorDiv):
            if right == 0:
                raise SafeExprError(tr("support.generic.division_by_zero"))
            return left // right
        if isinstance(op, ast.Mod):
            if right == 0:
                raise SafeExprError(tr("support.generic.division_by_zero"))
            return left % right
        if isinstance(op, (ast.LShift, ast.RShift)):
            if not isinstance(right, int) or right < 0 or right > 64:
                raise SafeExprError(tr("support.generic.shift_range"))
            return (int(left) << right) if isinstance(op, ast.LShift) else (int(left) >> right)
        if isinstance(op, ast.BitAnd):
            return int(left) & int(right)
        if isinstance(op, ast.BitOr):
            return int(left) | int(right)
        if isinstance(op, ast.BitXor):
            return int(left) ^ int(right)
        raise SafeExprError(
            tr(
                "support.generic.unsupported_binary_operator",
                operator=type(op).__name__,
            )
        )

    def _n_BoolOp(self, node: ast.BoolOp) -> bool:
        if isinstance(node.op, ast.And):
            for value in node.values:
                if not self._node(value):
                    return False
            return True
        if isinstance(node.op, ast.Or):
            for value in node.values:
                if self._node(value):
                    return True
            return False
        raise SafeExprError(tr("support.generic.unsupported_boolean_operator"))

    def _n_Compare(self, node: ast.Compare) -> bool:
        left = self._node(node.left)
        for op, comp in zip(node.ops, node.comparators):
            right = self._node(comp)
            if isinstance(op, ast.Eq):
                ok = left == right
            elif isinstance(op, ast.NotEq):
                ok = left != right
            elif isinstance(op, ast.Lt):
                ok = left < right
            elif isinstance(op, ast.LtE):
                ok = left <= right
            elif isinstance(op, ast.Gt):
                ok = left > right
            elif isinstance(op, ast.GtE):
                ok = left >= right
            elif isinstance(op, ast.In):
                ok = left in right
            elif isinstance(op, ast.NotIn):
                ok = left not in right
            else:
                raise SafeExprError(
                    tr(
                        "support.generic.unsupported_compare_operator",
                        operator=type(op).__name__,
                    )
                )
            if not ok:
                return False
            left = right
        return True

    def _n_IfExp(self, node: ast.IfExp) -> Any:
        return self._node(node.body) if self._node(node.test) else self._node(node.orelse)

    def _n_Subscript(self, node: ast.Subscript) -> Any:
        if isinstance(node.slice, ast.Slice):
            raise SafeExprError(tr("support.generic.slice_unsupported"))
        value = self._node(node.value)
        index = self._node(node.slice)
        try:
            return value[index]
        except Exception as exc:  # noqa: BLE001
            raise SafeExprError(
                tr("support.generic.subscript_failed", error=exc)
            ) from exc

    def _n_List(self, node: ast.List) -> list[Any]:
        return [self._node(x) for x in node.elts]

    def _n_Tuple(self, node: ast.Tuple) -> tuple[Any, ...]:
        return tuple(self._node(x) for x in node.elts)

    def _n_Dict(self, node: ast.Dict) -> dict[Any, Any]:
        return {self._node(k): self._node(v) for k, v in zip(node.keys, node.values)}

    def _n_Call(self, node: ast.Call) -> Any:
        if not isinstance(node.func, ast.Name):
            raise SafeExprError(tr("support.generic.whitelist_calls_only"))
        name = node.func.id
        if name not in self.env or not callable(self.env[name]):
            raise SafeExprError(
                tr("support.generic.forbidden_function_call", name=name)
            )
        if node.keywords:
            raise SafeExprError(
                tr("support.generic.keyword_arguments_unsupported")
            )
        args = [self._node(a) for a in node.args]
        return self.env[name](*args)


def _base_env(target: OptionByteTransport, profile: OptionConfig,
              chip: ChipInfo | None, words: list[int] | None = None,
              old_words: list[int] | None = None,
              raw: bytes = b"") -> dict[str, Any]:
    ranges = []
    if chip is not None:
        for item in (chip.extra or {}).get("flash_ranges") or []:
            try:
                ranges.append([int(item[0]), int(item[1])])
            except Exception:
                pass
        chip_meta = {
            "vendor": chip.vendor,
            "vendor_name": chip.vendor_name,
            "series": chip.series,
            "family": chip.family,
            "model": chip.model,
            "rambase": chip.rambase,
            "ramsize": chip.ramsize,
            "ap": chip.ap,
            "uid_addr": chip.uid_addr,
            "uid_size": chip.uid_size,
            "flash_ranges": ranges,
            "flash_region_count": len(ranges),
        }
    else:
        chip_meta = {"flash_ranges": [], "flash_region_count": 0}
    def _get(obj: Any, key: Any, default: Any = None) -> Any:
        try:
            return obj[key]
        except Exception:
            return default
    return {
        "chip": chip_meta,
        "words": list(words or []),
        "old_words": list(old_words or []),
        "raw": raw,
        "int": int,
        "abs": abs,
        "min": min,
        "max": max,
        "len": len,
        "bool": bool,
        "get": _get,
        "range": _safe_range,
        "read_reg": _safe_read_reg(target),
        "startswith": lambda s, p: str(s).startswith(str(p)),
        "endswith": lambda s, p: str(s).endswith(str(p)),
        "upper": lambda s: str(s).upper(),
        "lower": lambda s: str(s).lower(),
    }


@dataclass
class StepContext:
    target: OptionByteTransport
    profile: OptionConfig
    chip: ChipInfo
    old_words: list[int]
    new_words: list[int]
    raw: bytes = b""
    registers: list[dict[str, Any]] = field(default_factory=list)
    variables: dict[str, Any] = field(default_factory=dict)
    steps_executed: int = 0
    max_steps: int = 10000

    def make_env(self) -> dict[str, Any]:
        env = _base_env(self.target, self.profile, self.chip,
                        self.new_words, self.old_words, self.raw)
        for key, value in self.variables.items():
            if key not in env:
                env[key] = value
        return env

    def eval(self, expr: str) -> Any:
        return _SafeExprEvaluator(self.make_env()).eval(expr)

    def resolve_any(self, value: Any, default: Any = 0) -> Any:
        if value is None:
            return default
        if isinstance(value, str):
            s = value.strip()
            if not s:
                return default
            if s.startswith("="):
                return self.eval(s[1:].strip())
            return to_int(s, default)
        return value

    def resolve_int(self, value: Any, default: int = 0) -> int:
        resolved = self.resolve_any(value, default)
        if isinstance(resolved, bool):
            return int(resolved)
        if isinstance(resolved, int):
            return resolved
        if isinstance(resolved, float) and resolved.is_integer():
            return int(resolved)
        raise SafeExprError(
            tr(
                "support.generic.expression_not_integer",
                value=value,
                resolved=resolved,
            )
        )

    def check_expr_conditions(self, step: dict[str, Any]) -> bool:
        if "when_expression" in step and not bool(self.eval(str(step["when_expression"]))):
            return False
        if "unless_expression" in step and bool(self.eval(str(step["unless_expression"]))):
            return False
        return True


def _condition_ok(ctx: StepContext, cond: Any) -> bool:
    target = ctx.target
    if cond is None:
        return True
    if isinstance(cond, list):
        return all(_condition_ok(ctx, item) for item in cond)
    if not isinstance(cond, dict):
        raise ValueError(
            tr("support.generic.invalid_condition", condition=cond)
        )
    address = ctx.resolve_int(cond.get("address"))
    mask = ctx.resolve_int(cond.get("mask"), 0xFFFFFFFF)
    value = ctx.resolve_int(cond.get("value"))
    ok = (target.read_memory(address) & mask) == (value & mask)
    if cond.get("invert"):
        ok = not ok
    return ok


def run_steps(steps: list[dict[str, Any]] | None, ctx: StepContext,
              default_timeout: float = 10.0) -> None:
    """Execute declarative register/memory operations from a profile."""
    target = ctx.target
    for idx, raw_step in enumerate(steps or []):
        if not isinstance(raw_step, dict):
            raise ValueError(
                tr(
                    "support.generic.invalid_step",
                    index=idx,
                    step=raw_step,
                )
            )
        step = raw_step
        ctx.steps_executed += 1
        if ctx.steps_executed > ctx.max_steps:
            raise RuntimeError(tr("support.generic.too_many_steps"))
        op = str(step.get("op") or "").lower()
        # For `if`, the condition keys select the then/else branch; for all
        # other ops they act as step guards (skip the step when false).
        if op != "if":
            if not ctx.check_expr_conditions(step):
                continue
            if "when_register" in step and not _condition_ok(ctx, step["when_register"]):
                continue
            if "unless_register" in step and _condition_ok(ctx, step["unless_register"]):
                continue
        addr = ctx.resolve_int(step.get("address"), 0)
        if op == "nop":
            continue
        if op == "fail":
            raise RuntimeError(
                str(step.get("message") or tr("support.generic.profile_check_failed"))
            )
        if op == "set":
            name = str(step.get("name") or "")
            if not name.isidentifier() or name.startswith("_") or name in _base_env(
                    target, ctx.profile, ctx.chip):
                raise SafeExprError(
                    tr(
                        "support.generic.invalid_variable_name",
                        name=name,
                    )
                )
            if "value_expression" in step:
                value = ctx.eval(str(step["value_expression"]))
            else:
                value = ctx.resolve_any(step.get("value", 0))
            ctx.variables[name] = value
            continue
        if op == "read_reg":
            name = str(step.get("name") or "")
            if not name.isidentifier() or name.startswith("_") or name in _base_env(
                    target, ctx.profile, ctx.chip):
                raise SafeExprError(
                    tr(
                        "support.generic.invalid_variable_name",
                        name=name,
                    )
                )
            ctx.variables[name] = target.read_memory(ctx.resolve_int(step.get("address"))) & 0xFFFFFFFF
            continue
        if op == "if":
            ok = True
            if "when_expression" in step and not bool(ctx.eval(str(step["when_expression"]))):
                ok = False
            if "when_register" in step and not _condition_ok(ctx, step["when_register"]):
                ok = False
            # Keep expression and register conditions independent so both take
            # effect when supplied together.
            if "unless_expression" in step and bool(ctx.eval(str(step["unless_expression"]))):
                ok = False
            if "unless_register" in step and _condition_ok(ctx, step["unless_register"]):
                ok = False
            run_steps(step.get("then") if ok else step.get("else"), ctx, default_timeout)
            continue
        if op in ("repeat", "for_each"):
            if op == "repeat":
                count = ctx.resolve_int(step.get("count", 0), 0)
                if count < 0 or count > 1024:
                    raise SafeExprError(
                        tr("support.generic.repeat_count_range")
                    )
                items = list(range(count))
            else:
                raw_items = step.get("items", [])
                if isinstance(raw_items, str) and raw_items.strip().startswith("="):
                    items = ctx.eval(raw_items.strip()[1:].strip())
                elif isinstance(raw_items, str):
                    items = ctx.eval(raw_items)
                else:
                    items = raw_items
                if not isinstance(items, (list, tuple, range)):
                    raise SafeExprError(
                        tr("support.generic.for_each_items_type")
                    )
                items = list(items)
                if len(items) > 1024:
                    raise SafeExprError(
                        tr("support.generic.for_each_iteration_limit")
                    )
            var = str(step.get("var") or "i")
            idx_var = step.get("index_var")
            for i, item in enumerate(items):
                ctx.variables[var] = item
                if idx_var:
                    ctx.variables[str(idx_var)] = i
                run_steps(step.get("body"), ctx, default_timeout)
            continue
        if op == "write":
            target.write_memory(addr, ctx.resolve_int(step.get("value")) & 0xFFFFFFFF)
        elif op == "write_word":
            wi = to_int(step.get("word_index", 0))
            word_cfg = ctx.registers[wi] if 0 <= wi < len(ctx.registers) else {}
            if word_cfg.get("skip"):
                continue
            write_addr = ctx.resolve_int(step.get("address", word_cfg.get("write_address")), 0)
            if not write_addr:
                continue
            mask = ctx.resolve_int(step.get("mask", word_cfg.get("write_mask", "0xFFFFFFFF")),
                                   0xFFFFFFFF) & 0xFFFFFFFF
            val = (ctx.new_words[wi] if 0 <= wi < len(ctx.new_words) else 0) & mask
            if step.get("preserve"):
                cur = target.read_memory(write_addr)
                val = (cur & ~mask & 0xFFFFFFFF) | val
            target.write_memory(write_addr, val & 0xFFFFFFFF)
        elif op == "set_bits":
            bits = ctx.resolve_int(step.get("bits"))
            target.write_memory(addr, (target.read_memory(addr) | bits) & 0xFFFFFFFF)
        elif op == "clear_bits":
            bits = ctx.resolve_int(step.get("bits"))
            target.write_memory(addr, target.read_memory(addr) & ~bits & 0xFFFFFFFF)
        elif op == "wait_until":
            mask = ctx.resolve_int(step.get("mask"), 0xFFFFFFFF) & 0xFFFFFFFF
            expect = ctx.resolve_int(step.get("value")) & mask
            timeout = float(step.get("timeout_seconds", default_timeout))
            msg = str(
                step.get("message")
                or tr("support.generic.wait_register_timeout", address=addr)
            )
            wait_until(lambda: (target.read_memory(addr) & mask) == expect,
                       timeout=timeout, what=msg)
        elif op == "delay":
            ms = float(ctx.resolve_int(step.get("duration_ms", 0), 0))
            if ms > 0:
                time.sleep(ms / 1000.0)
        elif op == "check":
            mask = ctx.resolve_int(step.get("mask"), 0xFFFFFFFF) & 0xFFFFFFFF
            expect = ctx.resolve_int(step.get("value")) & mask
            actual = target.read_memory(addr)
            if (actual & mask) != expect:
                msg = str(
                    step.get("message")
                    or tr(
                        "support.generic.register_check_failed",
                        address=addr,
                    )
                )
                raise RuntimeError(
                    tr(
                        "support.generic.register_check_failed_detail",
                        message=msg,
                        actual=actual,
                        mask=mask,
                        expected=expect,
                    )
                )
        else:
            raise ValueError(
                tr(
                    "support.generic.unsupported_step_op",
                    op=op,
                    index=idx,
                )
            )


def apply_profile_variables(ctx: StepContext, cfg: dict[str, Any]) -> None:
    """Evaluate optional ordered profile variables into the step context."""
    variables = cfg.get("variables")
    if not isinstance(variables, dict):
        return
    reserved = _base_env(ctx.target, ctx.profile, ctx.chip)
    for name, expr in variables.items():
        if not str(name).isidentifier() or str(name).startswith("_") or name in reserved:
            raise SafeExprError(
                tr(
                    "support.generic.invalid_profile_variable_name",
                    name=name,
                )
            )
        ctx.variables[str(name)] = ctx.eval(str(expr))


def run_guards(target: OptionByteTransport, profile: OptionConfig,
               old_words: list[int], new_words: list[int],
               guards: list[dict[str, Any]] | None) -> None:
    """Evaluate safety rules before programming option bytes."""
    for guard in guards or []:
        if not isinstance(guard, dict):
            continue
        gkind = str(guard.get("kind") or "field").lower()
        message = str(
            guard.get("message") or tr("support.generic.guard_refused")
        )
        if gkind == "field":
            name = str(guard.get("field") or "")
            values = {to_int(v) for v in (guard.get("values") or [])}
            source = str(guard.get("source") or "both").lower()
            decoded_sets: list[list[dict[str, int]]] = []
            if source in ("old", "both"):
                decoded_sets.append(profile.decode(old_words))
            if source in ("new", "both"):
                decoded_sets.append(profile.decode(new_words))
            for decoded in decoded_sets:
                for item in decoded:
                    if name in item and item[name] in values:
                        raise RuntimeError(message)
        elif gkind == "register_bits":
            addr = to_int(guard.get("address"))
            mask = to_int(guard.get("mask"), 0xFFFFFFFF)
            value = to_int(guard.get("value"))
            if (target.read_memory(addr) & mask) == (value & mask):
                raise RuntimeError(message)
        else:
            raise ValueError(
                tr("support.generic.unsupported_guard_kind", kind=gkind)
            )


# ---------------------------------------------------------------------------
# memory-mapped layout helpers (shared by generic memory adapter)
# ---------------------------------------------------------------------------

def _layout_offsets(profile: OptionConfig) -> list[int]:
    offsets: list[int] = []
    cursor = 0
    for ob in profile.option_bytes:
        if ob.offset is not None:
            offsets.append(ob.offset)
            cursor = ob.offset + _footprint_bytes(ob)
        else:
            offsets.append(cursor)
            cursor += _footprint_bytes(ob)
    return offsets


def _footprint_bytes(ob) -> int:
    """Bytes occupied by one option byte in a memory-mapped image."""
    if ob.stores_complement and ob.width_bits <= 8:
        return 2
    return max(1, ob.width_bits // 8)


def _memory_storage_size(config: dict[str, Any]) -> int:
    return to_int(config.get("size_bytes"))


def _logical_words(profile: OptionConfig, raw: bytes) -> list[int]:
    words: list[int] = []
    for ob, off in zip(profile.option_bytes, _layout_offsets(profile)):
        if ob.stores_complement and ob.width_bits <= 8:
            val = raw[off] if off < len(raw) else 0xFF
        else:
            width = _footprint_bytes(ob)
            chunk = raw[off:off + width]
            val = int.from_bytes(chunk.ljust(width, b"\xff"), "little")
        words.append(val & ((1 << ob.width_bits) - 1))
    return words


def _apply_words(profile: OptionConfig, image: bytearray, words: list[int]) -> None:
    for i, (ob, off) in enumerate(zip(profile.option_bytes, _layout_offsets(profile))):
        val = int(words[i]) if i < len(words) else 0
        if ob.stores_complement and ob.width_bits <= 8:
            b = val & 0xFF
            if off < len(image):
                # Keep the erased-state exception pair (FF FF) intact when the
                # logical option byte is 0xFF, matching factory USD layout.
                if b == 0xFF and off + 1 < len(image) and image[off] == 0xFF and image[off + 1] == 0xFF:
                    continue
                image[off] = b
            if off + 1 < len(image):
                image[off + 1] = (~b) & 0xFF
        else:
            width = _footprint_bytes(ob)
            chunk = (val & ((1 << (width * 8)) - 1)).to_bytes(width, "little")
            image[off:off + width] = chunk


class GenericMemoryOptionAdapter(BaseOptionByteAdapter):
    """Profile-driven adapter for memory-mapped option bytes."""

    adapter_id = "memory_mapped"

    @property
    def display_name(self) -> str:
        return tr("support.generic.memory_adapter.display_name")

    def _config(self, profile: OptionConfig) -> dict[str, Any]:
        cfg = profile.memory_mapped
        return cfg if isinstance(cfg, dict) else {}

    def supports(self, chip: ChipInfo, profile: OptionConfig) -> bool:
        if not super().supports(chip, profile):
            return False
        cfg = self._config(profile)
        if not profile.option_bytes or not isinstance(profile.memory_mapped, dict):
            return False
        if "base_address" not in cfg or "size_bytes" not in cfg:
            return False
        return to_int(cfg.get("base_address")) > 0 and to_int(cfg.get("size_bytes")) > 0

    def _base(self, cfg: dict[str, Any]) -> int:
        base = to_int(cfg.get("base_address"))
        if base <= 0:
            raise RuntimeError(tr("support.generic.memory_base_address_missing"))
        return base

    def read(self, target: OptionByteTransport, chip: ChipInfo,
             profile: OptionConfig) -> OptionByteResult:
        cfg = self._config(profile)
        base = self._base(cfg)
        size = _memory_storage_size(cfg)
        if size <= 0:
            raise RuntimeError(tr("support.generic.memory_size_bytes_missing"))
        raw = target.read_memory_block8(base, size)
        words = _logical_words(profile, raw)
        detail = str(
            cfg.get("read_source_label")
            or tr("support.generic.memory_read_source_detail", address=base)
        )
        return OptionByteResult(words=words, raw=raw, detail=detail)

    def write(self, target: OptionByteTransport, chip: ChipInfo,
              profile: OptionConfig, words: list[int], *,
              flm_path: Path | None = None, reset_after: bool = True) -> OptionByteResult:
        cfg = self._config(profile)
        base = self._base(cfg)
        size = _memory_storage_size(cfg)
        count = len(profile.option_bytes)
        words = (list(words) + [0] * count)[:count]
        if size <= 0:
            raise RuntimeError(tr("support.generic.memory_size_bytes_missing"))
        try:
            old_raw = target.read_memory_block8(base, size)
        except Exception:
            # Access-protected targets may block reading; start from erased.
            old_raw = b"\xff" * size
        old_raw = old_raw.ljust(size, b"\xff")[:size]
        old_words = _logical_words(profile, old_raw)
        run_guards(target, profile, old_words, words, cfg.get("guards"))
        image = bytearray(old_raw)
        _apply_words(profile, image, words)

        mode = str(cfg.get("program_method") or "direct").lower()
        steps = cfg.get("steps") if isinstance(cfg.get("steps"), dict) else {}
        ctx = StepContext(
            target=target, profile=profile, chip=chip,
            old_words=old_words, new_words=words,
            raw=bytes(image), registers=[],
        )
        apply_profile_variables(ctx, cfg)
        run_steps(steps.get("unlock"), ctx)
        if mode == "flm":
            if flm_path is None:
                raise RuntimeError(tr("support.generic.memory_flm_required"))
            from ...flash_runner import FlashProgrammer
            from ...flm import parse_flm

            algo = parse_flm(flm_path)
            fp = FlashProgrammer(target, algo, rambase=chip.rambase, ramsize=chip.ramsize)
            if cfg.get("erase_with_flm", True):
                fp.erase_sectors(algo.sectors)
            data = bytes(image)
            page_size = max(1, algo.page_size or len(data))
            for off in range(0, len(data), page_size):
                chunk = data[off:off + page_size].ljust(page_size, b"\xff")
                fp.program_page(base + off, chunk)
        else:
            run_steps(steps.get("erase"), ctx)
            run_steps(steps.get("before_programming"), ctx)
            unit = int(cfg.get("write_width_bytes", 4))
            if unit not in (1, 2, 4):
                raise ValueError(
                    tr("support.generic.unsupported_write_width", unit=unit)
                )
            if cfg.get("write_scope", "option_bytes") == "all":
                chunk_offsets = list(range(0, size, unit))
            else:
                chunk_set: set[int] = set()
                for ob, off in zip(profile.option_bytes, _layout_offsets(profile)):
                    width = _footprint_bytes(ob)
                    start = off - (off % unit)
                    end = ((off + width + unit - 1) // unit) * unit
                    for wo in range(start, end, unit):
                        chunk_set.add(wo)
                chunk_offsets = sorted(chunk_set)
            for wo in chunk_offsets:
                chunk = image[wo:wo + unit].ljust(unit, b"\xff")
                if cfg.get("skip_ff_chunks") and all(b == 0xFF for b in chunk):
                    continue
                val = int.from_bytes(chunk, "little")
                addr = base + wo
                if unit == 4:
                    target.write_memory(addr, val)
                elif unit == 2 and callable(getattr(target, "write_memory16", None)):
                    target.write_memory16(addr, val)
                else:
                    word_addr = addr & ~3
                    shift = (addr & 3) * 8
                    cur = target.read_memory(word_addr)
                    field_mask = ((1 << (8 * unit)) - 1) << shift
                    new_word = (cur & ~field_mask & 0xFFFFFFFF) | (val << shift)
                    target.write_memory(word_addr, new_word & 0xFFFFFFFF)
                run_steps(steps.get("after_each_write"), ctx)
            run_steps(steps.get("after_programming"), ctx)
        run_steps(steps.get("lock"), ctx)

        if reset_after and cfg.get("reset_after_write", True):
            target.reset()
            delay_ms = float(cfg.get("reset_delay_ms", 100))
            if delay_ms > 0:
                time.sleep(delay_ms / 1000.0)
        expected = _logical_words(profile, bytes(image))
        detail = str(
            cfg.get("write_result_note")
            or tr("support.generic.memory_write_result_note")
        )
        if cfg.get("verify_readback", True):
            try:
                readback = self.read(target, chip, profile)
            except Exception as exc:
                allow_expr = cfg.get("ignore_verify_read_error_expression")
                if allow_expr and bool(ctx.eval(str(allow_expr))):
                    detail = tr(
                        "support.generic.memory_verify_read_skipped",
                        detail=detail,
                    )
                else:
                    raise RuntimeError(
                        tr("support.generic.memory_readback_failed", error=exc)
                    ) from exc
            else:
                for i in range(count):
                    if int(readback.words[i]) != int(expected[i]):
                        raise RuntimeError(
                            tr(
                                "support.generic.memory_readback_mismatch",
                                index=i,
                                field=profile.option_bytes[i].name,
                                actual=readback.words[i],
                                expected=expected[i],
                            )
                        )
                expected = readback.words
        return OptionByteResult(words=expected, raw=bytes(image), detail=detail)

    def read_source(self, chip: ChipInfo, profile: OptionConfig) -> str:
        cfg = self._config(profile)
        return str(
            cfg.get("read_source_label")
            or tr(
                "support.generic.memory_read_source",
                address=self._base(cfg),
            )
        )


class GenericRegisterOptionAdapter(BaseOptionByteAdapter):
    """Profile-driven adapter for register-mapped option words."""

    adapter_id = "register_sequence"

    @property
    def display_name(self) -> str:
        return tr("support.generic.register_adapter.display_name")

    def _config(self, profile: OptionConfig) -> dict[str, Any]:
        cfg = profile.register_sequence
        return cfg if isinstance(cfg, dict) else {}

    def _word_defs(self, profile: OptionConfig) -> list[dict[str, Any]]:
        raw = self._config(profile).get("words")
        if not isinstance(raw, list):
            return []
        defs: list[dict[str, Any]] = []
        for i in range(len(profile.option_bytes)):
            item = raw[i] if i < len(raw) and isinstance(raw[i], dict) else {"skip": True}
            defs.append(item)
        return defs

    def supports(self, chip: ChipInfo, profile: OptionConfig) -> bool:
        return super().supports(chip, profile) and bool(self._word_defs(profile))

    def _word_active(self, target: OptionByteTransport, profile: OptionConfig,
                     chip: ChipInfo, cfg: dict[str, Any],
                     old_words: list[int] | None = None,
                     new_words: list[int] | None = None) -> bool:
        if cfg.get("skip"):
            return False
        ctx = StepContext(
            target=target, profile=profile, chip=chip,
            old_words=list(old_words or []),
            new_words=list(new_words or []),
        )
        apply_profile_variables(ctx, self._config(profile))
        if not ctx.check_expr_conditions(cfg):
            return False
        if "when_register" in cfg and not _condition_ok(ctx, cfg["when_register"]):
            return False
        if "unless_register" in cfg and _condition_ok(ctx, cfg["unless_register"]):
            return False
        return True

    def _read_words(self, target: OptionByteTransport,
                    profile: OptionConfig, chip: ChipInfo,
                    old_words: list[int] | None = None,
                    new_words: list[int] | None = None) -> list[int]:
        defs = self._word_defs(profile)
        words: list[int] = []
        for cfg in defs:
            if not self._word_active(target, profile, chip, cfg, old_words, new_words):
                words.append(0)
                continue
            addr = to_int(cfg.get("read_address"))
            if not addr:
                words.append(0)
                continue
            val = target.read_memory(addr) & 0xFFFFFFFF
            shift = cfg.get("read_shift")
            if shift is not None:
                val >>= to_int(shift)
            rmask = cfg.get("read_mask")
            if rmask is not None:
                val &= to_int(rmask) & 0xFFFFFFFF
            words.append(val)
        return words

    def read(self, target: OptionByteTransport, chip: ChipInfo,
             profile: OptionConfig) -> OptionByteResult:
        words = self._read_words(target, profile, chip)
        raw = b"".join((w & 0xFFFFFFFF).to_bytes(4, "little") for w in words)
        cfg = self._config(profile)
        detail = str(
            cfg.get("read_source_label")
            or tr(
                "support.generic.register_read_source_detail",
                filename=profile.path.name,
            )
        )
        return OptionByteResult(words=words, raw=raw, detail=detail)

    def write(self, target: OptionByteTransport, chip: ChipInfo,
              profile: OptionConfig, words: list[int], *,
              flm_path: Path | None = None, reset_after: bool = True) -> OptionByteResult:
        cfg = self._config(profile)
        defs = self._word_defs(profile)
        if not defs:
            raise RuntimeError(tr("support.generic.register_words_missing"))
        count = len(profile.option_bytes)
        words = (list(words) + [0] * count)[:count]
        old_words = self._read_words(target, profile, chip)
        run_guards(target, profile, old_words, words, cfg.get("guards"))
        ctx = StepContext(
            target=target, profile=profile, chip=chip,
            old_words=old_words, new_words=words, registers=defs,
        )
        apply_profile_variables(ctx, cfg)
        steps = cfg.get("steps") if isinstance(cfg.get("steps"), dict) else {}
        run_steps(steps.get("unlock"), ctx)
        run_steps(steps.get("write"), ctx)
        run_steps(steps.get("lock"), ctx)
        if reset_after and cfg.get("reset_after_write", True):
            target.reset()
            delay_ms = float(cfg.get("reset_delay_ms", 100))
            if delay_ms > 0:
                time.sleep(delay_ms / 1000.0)
        expected = list(words)
        detail = str(
            cfg.get("write_result_note")
            or tr("support.generic.register_write_result_note")
        )
        if cfg.get("verify_readback", True):
            try:
                readback = self._read_words(target, profile, chip, old_words, words)
            except Exception as exc:
                allow_expr = cfg.get("ignore_verify_read_error_expression")
                if allow_expr and bool(ctx.eval(str(allow_expr))):
                    detail = tr(
                        "support.generic.register_verify_read_skipped",
                        detail=detail,
                    )
                    readback = None
                else:
                    raise RuntimeError(
                        tr("support.generic.register_readback_failed", error=exc)
                    ) from exc
            if readback is not None:
                for i, word_cfg in enumerate(defs):
                    if word_cfg.get("verify_readback") is False:
                        continue
                    if not self._word_active(target, profile, chip, word_cfg, old_words, words):
                        continue
                    mask = _mask(word_cfg.get("write_mask", "0xFFFFFFFF"))
                    vmask = _mask(word_cfg.get("verify_mask", mask))
                    exp = expected[i] & mask
                    if (readback[i] & vmask) != (exp & vmask):
                        raise RuntimeError(
                            tr(
                                "support.generic.register_readback_mismatch",
                                index=i,
                                actual=readback[i],
                                expected=exp,
                            )
                        )
                expected = readback
        raw = b"".join((w & 0xFFFFFFFF).to_bytes(4, "little") for w in expected)
        return OptionByteResult(words=expected, raw=raw, detail=detail)

    def read_source(self, chip: ChipInfo, profile: OptionConfig) -> str:
        cfg = self._config(profile)
        return str(
            cfg.get("read_source_label")
            or tr(
                "support.generic.register_read_source",
                filename=profile.path.name,
            )
        )
