# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Cortex-M target access (halt/resume, core registers, memory) over AHB-AP."""
from __future__ import annotations

import time

from .dap import CmsisDapProbe
from .i18n import tr

DHCSR = 0xE000EDF0
DCRSR = 0xE000EDF4
DCRDR = 0xE000EDF8
AIRCR = 0xE000ED0C

DBGKEY = 0xA05F0000
C_DEBUGEN = 1 << 0
C_HALT = 1 << 1
S_REGRDY = 1 << 16
S_HALT = 1 << 17
S_LOCKUP = 1 << 19

# DCRSR register select values (ARMv7-M)
REG_SEL = {
    "r0": 0, "r1": 1, "r2": 2, "r3": 3, "r4": 4, "r5": 5, "r6": 6, "r7": 7,
    "r8": 8, "r9": 9, "r10": 10, "r11": 11, "r12": 12,
    "sp": 13, "lr": 14, "pc": 15, "xpsr": 16, "msp": 17, "psp": 18,
    "cfbp": 20,
}
DCRSR_REGWnR = 1 << 16


class TargetError(RuntimeError):
    pass


class CortexMTarget:
    def __init__(self, probe: CmsisDapProbe):
        self.probe = probe
        self._mem_ap_ready = False

    # ---- memory -----------------------------------------------------------
    def _ensure_ap(self) -> None:
        if not self._mem_ap_ready:
            self.probe.init_mem_ap()
            self._mem_ap_ready = True

    def read_memory(self, addr: int) -> int:
        self._ensure_ap()
        return self.probe.mem_read32(addr)

    def read_memory_block32(self, addr: int, count: int) -> list[int]:
        self._ensure_ap()
        return self.probe.mem_read_block32(addr, count)

    def read_memory_block8(self, addr: int, size: int) -> bytes:
        if size <= 0:
            return b""
        self._ensure_ap()
        start = addr & ~3
        end = (addr + size + 3) & ~3
        words = self.probe.mem_read_block32(start, (end - start) // 4)
        raw = b"".join(w.to_bytes(4, "little") for w in words)
        off = addr - start
        return raw[off:off + size]

    def write_memory(self, addr: int, value: int) -> None:
        self._ensure_ap()
        self.probe.mem_write32(addr, value)

    def write_memory16(self, addr: int, value: int) -> None:
        self._ensure_ap()
        self.probe.mem_write16(addr, value & 0xFFFF)

    def reconnect(self) -> None:
        """Reconnect the underlying probe and invalidate cached AP state."""
        reconnect = getattr(self.probe, "reconnect", None)
        if not callable(reconnect):
            raise TargetError(tr("target.reconnect_unsupported"))
        reconnect()
        self._mem_ap_ready = False

    def write_memory_block32(self, addr: int, values: list[int]) -> None:
        self._ensure_ap()
        self.probe.mem_write_block32(addr, values)

    def write_memory_block8(self, addr: int, data: bytes) -> None:
        """Write bytes without modifying adjacent memory bytes.

        Aligned word blocks use the fast block-write path.  Unaligned edges
        and partial trailing words are read-modify-written so untouched bytes
        in the boundary words are preserved.
        """
        self._ensure_ap()
        if not data:
            return
        if addr < 0:
            raise ValueError(tr("target.negative_address", addr=addr))
        payload = bytes(data)
        start = addr & ~3
        end = (addr + len(payload) + 3) & ~3
        if start == addr and len(payload) % 4 == 0:
            words = [
                int.from_bytes(payload[i:i + 4], "little")
                for i in range(0, len(payload), 4)
            ]
            self.probe.mem_write_block32(start, words)
            return

        lead = addr - start
        tail = (addr + len(payload)) & 3
        raw = bytearray(end - start)
        raw[lead:lead + len(payload)] = payload
        words = [
            int.from_bytes(raw[i:i + 4], "little")
            for i in range(0, len(raw), 4)
        ]

        def merge_word(old: int, word: int, lo: int, hi: int) -> int:
            merged = bytearray(old.to_bytes(4, "little"))
            merged[lo:hi] = word.to_bytes(4, "little")[lo:hi]
            return int.from_bytes(merged, "little")

        first_partial = lead != 0
        last_partial = tail != 0
        if len(words) == 1:
            if first_partial or last_partial:
                old = self._read_word_for_rmw(start)
                words[0] = merge_word(old, words[0], lead, lead + len(payload))
        else:
            if first_partial:
                old = self._read_word_for_rmw(start)
                words[0] = merge_word(old, words[0], lead, 4)
            if last_partial:
                old = self._read_word_for_rmw(end - 4)
                words[-1] = merge_word(old, words[-1], 0, tail)
        self.probe.mem_write_block32(start, words)

    def _read_word_for_rmw(self, addr: int) -> int:
        try:
            return self.probe.mem_read32(addr)
        except Exception as exc:  # noqa: BLE001
            raise TargetError(
                tr(
                    "target.rmw_read_failed",
                    addr=addr,
                    exc_type=type(exc).__name__,
                    exc=exc,
                )
            ) from exc

    # ---- debug control ----------------------------------------------------
    def read_dhcsr(self) -> int:
        return self.read_memory(DHCSR)

    def halt(self, timeout: float = 5.0) -> None:
        self._ensure_ap()
        if self.read_dhcsr() & S_HALT:
            return
        self.write_memory(DHCSR, DBGKEY | C_DEBUGEN | C_HALT)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.read_dhcsr() & S_HALT:
                return
            time.sleep(0.01)
        raise TargetError(tr("target.not_halted"))

    def resume(self) -> None:
        self._ensure_ap()
        self.write_memory(DHCSR, DBGKEY | C_DEBUGEN)

    def is_halted(self) -> bool:
        return bool(self.read_dhcsr() & S_HALT)

    def wait_halted(self, timeout: float = 10.0) -> int:
        """Wait for S_HALT and return DHCSR; raises TargetError on timeout/lockup."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            dhcsr = self.read_dhcsr()
            if dhcsr & S_LOCKUP:
                raise TargetError(tr("target.lockup", dhcsr=dhcsr))
            if dhcsr & S_HALT:
                return dhcsr
            time.sleep(0.005)
        raise TargetError(tr("target.wait_halt_timeout"))

    def read_core_reg(self, name: str) -> int:
        sel = REG_SEL[name]
        self.write_memory(DCRSR, sel)
        # Poll S_REGRDY
        for _ in range(200):
            if self.read_dhcsr() & S_REGRDY:
                break
        return self.read_memory(DCRDR)

    def write_core_reg(self, name: str, value: int) -> None:
        sel = REG_SEL[name]
        self.write_memory(DCRDR, value & 0xFFFFFFFF)
        self.write_memory(DCRSR, DCRSR_REGWnR | sel)
        for _ in range(200):
            if self.read_dhcsr() & S_REGRDY:
                break

    def write_core_regs(self, regs: dict[str, int]) -> None:
        for name, value in regs.items():
            self.write_core_reg(name, value)

    def reset(self) -> None:
        self.write_memory(AIRCR, 0x05FA0004)  # SYSRESETREQ
        time.sleep(0.05)

    def read_uid(self, addr: int, size: int) -> bytes:
        if addr == 0 or size <= 0:
            return b""
        words = self.read_memory_block32(addr & ~3, (size + 3 + (addr & 3)) // 4)
        raw = b"".join(w.to_bytes(4, "little") for w in words)
        off = addr & 3
        return raw[off:off + size]
