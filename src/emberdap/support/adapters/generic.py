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

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...chips import ChipInfo
from ...option_bytes import OptionConfig
from ..interfaces import OptionByteResult, OptionByteTransport
from .base import BaseOptionByteAdapter, wait_until


def _int(value: Any, default: int = 0) -> int:
    if isinstance(value, int):
        return value
    if value is None:
        return default
    try:
        return int(str(value), 0)
    except (TypeError, ValueError):
        return default


def _mask(value: Any, default: int = 0xFFFFFFFF) -> int:
    return _int(value, default) & 0xFFFFFFFF


@dataclass
class StepContext:
    target: OptionByteTransport
    profile: OptionConfig
    chip: ChipInfo
    old_words: list[int]
    new_words: list[int]
    raw: bytes = b""
    registers: list[dict[str, Any]] = field(default_factory=list)


def _condition_ok(target: OptionByteTransport, cond: Any) -> bool:
    if cond is None:
        return True
    if isinstance(cond, list):
        return all(_condition_ok(target, item) for item in cond)
    if not isinstance(cond, dict):
        raise ValueError(f"invalid condition: {cond!r}")
    address = _int(cond.get("address"))
    mask = _int(cond.get("mask"), 0xFFFFFFFF)
    value = _int(cond.get("value"))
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
            raise ValueError(f"invalid step #{idx}: {raw_step!r}")
        step = raw_step
        if "when" in step and not _condition_ok(target, step["when"]):
            continue
        if "unless" in step and _condition_ok(target, step["unless"]):
            continue
        op = str(step.get("op") or "").lower()
        addr = _int(step.get("address", step.get("addr")))
        if op == "nop":
            continue
        if op in ("write", "write_register"):
            target.write_memory(addr, _int(step.get("value")) & 0xFFFFFFFF)
        elif op == "write_word":
            wi = int(step.get("index", 0))
            word_cfg = ctx.registers[wi] if 0 <= wi < len(ctx.registers) else {}
            if word_cfg.get("skip"):
                continue
            write_addr = _int(step.get("address", word_cfg.get("write")))
            if not write_addr:
                continue
            mask = _mask(step.get("mask", word_cfg.get("mask", "0xFFFFFFFF")))
            val = (ctx.new_words[wi] if 0 <= wi < len(ctx.new_words) else 0) & mask
            if step.get("preserve"):
                cur = target.read_memory(write_addr)
                val = (cur & ~mask & 0xFFFFFFFF) | val
            target.write_memory(write_addr, val & 0xFFFFFFFF)
        elif op == "set_bits":
            bits = _int(step.get("bits", step.get("mask")))
            target.write_memory(addr, (target.read_memory(addr) | bits) & 0xFFFFFFFF)
        elif op == "clear_bits":
            bits = _int(step.get("bits", step.get("mask")))
            target.write_memory(addr, target.read_memory(addr) & ~bits & 0xFFFFFFFF)
        elif op == "wait_until":
            mask = _int(step.get("mask"), 0xFFFFFFFF)
            expect = _int(step.get("value")) & mask
            timeout = float(step.get("timeout", default_timeout))
            msg = str(step.get("message") or f"等待寄存器 0x{addr:08X} 超时")
            wait_until(lambda: (target.read_memory(addr) & mask) == expect,
                       timeout=timeout, what=msg)
        elif op in ("delay", "delay_ms"):
            ms = float(step.get("ms", step.get("value", 0)))
            if ms > 0:
                time.sleep(ms / 1000.0)
        elif op == "check":
            mask = _int(step.get("mask"), 0xFFFFFFFF)
            expect = _int(step.get("value")) & mask
            actual = target.read_memory(addr)
            if (actual & mask) != expect:
                msg = str(step.get("message") or f"寄存器 0x{addr:08X} 检查失败")
                raise RuntimeError(
                    f"{msg}: 读 0x{actual:08X}, 期望 (值 & 0x{mask:08X}) = 0x{expect:08X}"
                )
        else:
            raise ValueError(f"unsupported profile step op: {op!r} (step #{idx})")


def run_guards(target: OptionByteTransport, profile: OptionConfig,
               old_words: list[int], new_words: list[int],
               guards: list[dict[str, Any]] | None) -> None:
    """Evaluate safety rules before programming option bytes."""
    for guard in guards or []:
        if not isinstance(guard, dict):
            continue
        gtype = str(guard.get("type") or "field").lower()
        message = str(guard.get("message") or "Profile 安全检查拒绝写入选项字节")
        if gtype in ("field", "option_field"):
            name = str(guard.get("field") or guard.get("name") or "")
            values = {_int(v) for v in (guard.get("values") or [])}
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
        elif gtype in ("register_bits", "register"):
            addr = _int(guard.get("address"))
            mask = _int(guard.get("mask"), 0xFFFFFFFF)
            value = _int(guard.get("value"))
            if (target.read_memory(addr) & mask) == (value & mask):
                raise RuntimeError(message)
        else:
            raise ValueError(f"unsupported profile guard type: {gtype!r}")


# ---------------------------------------------------------------------------
# memory-mapped layout helpers (shared by generic memory adapter)
# ---------------------------------------------------------------------------

def _layout_offsets(profile: OptionConfig) -> list[int]:
    offsets: list[int] = []
    cursor = 0
    for ob in profile.option_bytes:
        if ob.offset is not None:
            offsets.append(ob.offset)
            cursor = ob.offset + (2 if (ob.requires_inverse and ob.size <= 8)
                                  else max(1, ob.size // 8))
        else:
            offsets.append(cursor)
            cursor += 2 if (ob.requires_inverse and ob.size <= 8) else max(1, ob.size // 8)
    return offsets


def _memory_storage_size(profile: OptionConfig, config: dict[str, Any]) -> int:
    if config.get("size") is not None:
        return _int(config.get("size"))
    if profile.mask:
        return len(profile.mask)
    end = 0
    for ob, off in zip(profile.option_bytes, _layout_offsets(profile)):
        width = 2 if (ob.requires_inverse and ob.size <= 8) else max(1, ob.size // 8)
        end = max(end, off + width)
    return ((end + 3) // 4) * 4 if end else 0


def _logical_words(profile: OptionConfig, raw: bytes) -> list[int]:
    words: list[int] = []
    for ob, off in zip(profile.option_bytes, _layout_offsets(profile)):
        if ob.requires_inverse and ob.size <= 8:
            val = raw[off] if off < len(raw) else 0xFF
        else:
            width = max(1, min(8, (ob.size or 16) // 8))
            chunk = raw[off:off + width]
            val = int.from_bytes(chunk.ljust(width, b"\xff"), "little")
        words.append(val & ((1 << max(1, min(64, ob.size or 16))) - 1))
    return words


def _apply_words(profile: OptionConfig, image: bytearray, words: list[int]) -> None:
    for i, (ob, off) in enumerate(zip(profile.option_bytes, _layout_offsets(profile))):
        val = int(words[i]) if i < len(words) else 0
        if ob.requires_inverse and ob.size <= 8:
            b = val & 0xFF
            if off < len(image):
                image[off] = b
            if off + 1 < len(image):
                image[off + 1] = (~b) & 0xFF
        else:
            width = max(1, min(8, (ob.size or 16) // 8))
            chunk = (val & ((1 << (width * 8)) - 1)).to_bytes(width, "little")
            image[off:off + width] = chunk


class GenericMemoryOptionAdapter(BaseOptionByteAdapter):
    """Profile-driven adapter for memory-mapped option bytes."""

    adapter_id = "memory_mapped"
    display_name = "Profile 内存映射选项字节"

    def _config(self, profile: OptionConfig) -> dict[str, Any]:
        cfg = profile.extra.get("memory_mapped")
        return cfg if isinstance(cfg, dict) else {}

    def _base(self, profile: OptionConfig, cfg: dict[str, Any]) -> int:
        return _int(cfg.get("base")) or profile.address

    def read(self, target: OptionByteTransport, chip: ChipInfo,
             profile: OptionConfig) -> OptionByteResult:
        cfg = self._config(profile)
        base = self._base(profile, cfg)
        size = _memory_storage_size(profile, cfg)
        raw = target.read_memory_block8(base, size)
        words = _logical_words(profile, raw)
        detail = str(cfg.get("read_source") or f"读取来源: 内存映射 @ 0x{base:08X}")
        return OptionByteResult(words=words, raw=raw, detail=detail)

    def write(self, target: OptionByteTransport, chip: ChipInfo,
              profile: OptionConfig, words: list[int], *,
              flm_path: Path | None = None, reset_after: bool = True) -> OptionByteResult:
        cfg = self._config(profile)
        base = self._base(profile, cfg)
        size = _memory_storage_size(profile, cfg)
        count = len(profile.option_bytes)
        words = (list(words) + [0] * count)[:count]
        if size <= 0:
            raise RuntimeError("memory_mapped Profile 缺少有效的区域大小/偏移配置")
        try:
            old_raw = target.read_memory_block8(base, size)
        except Exception:
            old_raw = b"\xff" * size
        old_raw = old_raw.ljust(size, b"\xff")[:size]
        old_words = _logical_words(profile, old_raw)
        run_guards(target, profile, old_words, words, cfg.get("guards"))
        image = bytearray(old_raw)
        _apply_words(profile, image, words)

        mode = str(cfg.get("write_mode") or "direct").lower()
        steps = cfg.get("steps") if isinstance(cfg.get("steps"), dict) else {}
        ctx = StepContext(
            target=target, profile=profile, chip=chip,
            old_words=old_words, new_words=words,
            raw=bytes(image), registers=[],
        )
        run_steps(steps.get("unlock"), ctx)
        if mode == "flm":
            if flm_path is None:
                raise RuntimeError(
                    "memory_mapped FLM 模式需要 Pack 中的选项算法 FLM（*_OPT.FLM / *_USD.FLM）"
                )
            from ...flash_runner import FlashProgrammer
            from ...flm import parse_flm

            algo = parse_flm(flm_path)
            fp = FlashProgrammer(target, algo, rambase=chip.rambase, ramsize=chip.ramsize)
            if cfg.get("erase_via_flm", True):
                fp.erase_sectors(algo.sectors)
            data = bytes(image)
            page_size = max(1, algo.page_size or len(data))
            for off in range(0, len(data), page_size):
                chunk = data[off:off + page_size].ljust(page_size, b"\xff")
                fp.program_page(base + off, chunk)
        else:
            run_steps(steps.get("erase"), ctx)
            run_steps(steps.get("program_before"), ctx)
            unit = int(cfg.get("write_unit", 4))
            if unit not in (1, 2, 4):
                raise ValueError(f"unsupported memory_mapped write_unit: {unit}")
            if cfg.get("write_offsets", "option_offsets") == "all":
                chunk_offsets = list(range(0, size, unit))
            else:
                chunk_set: set[int] = set()
                for ob, off in zip(profile.option_bytes, _layout_offsets(profile)):
                    width = 2 if (ob.requires_inverse and ob.size <= 8) else max(1, ob.size // 8)
                    start = off - (off % unit)
                    end = ((off + width + unit - 1) // unit) * unit
                    for wo in range(start, end, unit):
                        chunk_set.add(wo)
                chunk_offsets = sorted(chunk_set)
            for wo in chunk_offsets:
                chunk = image[wo:wo + unit].ljust(unit, b"\xff")
                val = int.from_bytes(chunk, "little")
                addr = base + wo
                if unit == 4:
                    target.write_memory(addr, val)
                else:
                    word_addr = addr & ~3
                    shift = (addr & 3) * 8
                    cur = target.read_memory(word_addr)
                    field_mask = ((1 << (8 * unit)) - 1) << shift
                    new_word = (cur & ~field_mask & 0xFFFFFFFF) | (val << shift)
                    target.write_memory(word_addr, new_word & 0xFFFFFFFF)
                run_steps(steps.get("after_each_write"), ctx)
            run_steps(steps.get("program_after"), ctx)
        run_steps(steps.get("lock"), ctx)

        if reset_after and cfg.get("reset", True):
            target.reset()
            delay_ms = float(cfg.get("reset_delay_ms", 100))
            if delay_ms > 0:
                time.sleep(delay_ms / 1000.0)
        expected = _logical_words(profile, bytes(image))
        detail = str(cfg.get("write_detail") or "Profile 内存映射写入并校验。")
        if cfg.get("verify", True):
            try:
                readback = self.read(target, chip, profile)
                for i in range(count):
                    if int(readback.words[i]) != int(expected[i]):
                        raise RuntimeError(
                            f"内存映射选项字节回读不一致 [{i}] {profile.option_bytes[i].name}: "
                            f"读 0x{readback.words[i]:X}, 期望 0x{expected[i]:X}"
                        )
                expected = readback.words
            except RuntimeError:
                raise
            except Exception as exc:
                if cfg.get("allow_verify_read_error"):
                    detail += "（无法回读校验）"
                else:
                    raise RuntimeError(f"内存映射选项字节回读失败: {exc}") from exc
        return OptionByteResult(words=expected, raw=bytes(image), detail=detail)

    def read_source(self, chip: ChipInfo, profile: OptionConfig) -> str:
        cfg = self._config(profile)
        return str(cfg.get("read_source")
                   or f"Profile 内存映射 @ 0x{self._base(profile, cfg):08X}")


class GenericRegisterOptionAdapter(BaseOptionByteAdapter):
    """Profile-driven adapter for register-mapped option words."""

    adapter_id = "register_sequence"
    display_name = "Profile 寄存器序列"

    def _config(self, profile: OptionConfig) -> dict[str, Any]:
        cfg = profile.extra.get("register_sequence")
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

    def _read_words(self, target: OptionByteTransport,
                    profile: OptionConfig) -> list[int]:
        defs = self._word_defs(profile)
        words: list[int] = []
        for cfg in defs:
            if cfg.get("skip"):
                words.append(0)
                continue
            addr = _int(cfg.get("read"))
            if not addr:
                words.append(0)
                continue
            val = target.read_memory(addr) & 0xFFFFFFFF
            rmask = cfg.get("read_mask")
            if rmask is not None:
                val &= _int(rmask) & 0xFFFFFFFF
            words.append(val)
        return words

    def read(self, target: OptionByteTransport, chip: ChipInfo,
             profile: OptionConfig) -> OptionByteResult:
        words = self._read_words(target, profile)
        raw = b"".join((w & 0xFFFFFFFF).to_bytes(4, "little") for w in words)
        cfg = self._config(profile)
        detail = str(cfg.get("read_source") or f"读取来源: Profile 寄存器序列 ({profile.path.name})")
        return OptionByteResult(words=words, raw=raw, detail=detail)

    def write(self, target: OptionByteTransport, chip: ChipInfo,
              profile: OptionConfig, words: list[int], *,
              flm_path: Path | None = None, reset_after: bool = True) -> OptionByteResult:
        cfg = self._config(profile)
        defs = self._word_defs(profile)
        if not defs:
            raise RuntimeError("register_sequence Profile 缺少 words 寄存器映射")
        count = len(profile.option_bytes)
        words = (list(words) + [0] * count)[:count]
        old_words = self._read_words(target, profile)
        run_guards(target, profile, old_words, words, cfg.get("guards"))
        ctx = StepContext(
            target=target, profile=profile, chip=chip,
            old_words=old_words, new_words=words, registers=defs,
        )
        steps = cfg.get("steps") if isinstance(cfg.get("steps"), dict) else {}
        run_steps(steps.get("unlock"), ctx)
        run_steps(steps.get("write"), ctx)
        run_steps(steps.get("lock"), ctx)
        if reset_after and cfg.get("reset", True):
            target.reset()
            delay_ms = float(cfg.get("reset_delay_ms", 100))
            if delay_ms > 0:
                time.sleep(delay_ms / 1000.0)
        expected = list(words)
        detail = str(cfg.get("write_detail") or "Profile 寄存器序列写入并校验。")
        if cfg.get("verify", True):
            readback = self._read_words(target, profile)
            for i, word_cfg in enumerate(defs):
                if word_cfg.get("skip") or word_cfg.get("verify") is False:
                    continue
                mask = _mask(word_cfg.get("mask", "0xFFFFFFFF"))
                vmask = _mask(word_cfg.get("verify_mask", mask))
                exp = expected[i] & mask
                if (readback[i] & vmask) != (exp & vmask):
                    raise RuntimeError(
                        f"寄存器选项字节回读不一致 word{i}: "
                        f"读 0x{readback[i]:08X}, 期望 0x{exp:08X}"
                    )
            expected = readback
        raw = b"".join((w & 0xFFFFFFFF).to_bytes(4, "little") for w in expected)
        return OptionByteResult(words=expected, raw=raw, detail=detail)

    def read_source(self, chip: ChipInfo, profile: OptionConfig) -> str:
        cfg = self._config(profile)
        return str(cfg.get("read_source") or f"Profile 寄存器序列 ({profile.path.name})")
