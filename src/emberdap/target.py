# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Cortex-M target access (halt/resume, core registers, memory) over AHB-AP."""
from __future__ import annotations

import time

from .dap import CmsisDapProbe, ProbeError

DHCSR = 0xE000EDF0
DCRSR = 0xE000EDF4
DCRDR = 0xE000EDF8
DEMCR = 0xE000EDFC
AIRCR = 0xE000ED0C

DBGKEY = 0xA05F0000
C_DEBUGEN = 1 << 0
C_HALT = 1 << 1
C_STEP = 1 << 2
S_REGRDY = 1 << 16
S_HALT = 1 << 17
S_SLEEP = 1 << 18
S_LOCKUP = 1 << 19
S_RESET_ST = 1 << 25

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
            raise TargetError("current probe transport does not support reconnect")
        reconnect()
        self._mem_ap_ready = False

    def write_memory_block32(self, addr: int, values: list[int]) -> None:
        self._ensure_ap()
        self.probe.mem_write_block32(addr, values)

    def write_memory_block8(self, addr: int, data: bytes) -> None:
        self._ensure_ap()
        if not data:
            return
        start = addr & ~3
        end = (addr + len(data) + 3) & ~3
        prefix = b"\xff" * (addr - start)
        suffix = b"\xff" * (end - (addr + len(data)))
        padded = prefix + data + suffix
        words = [int.from_bytes(padded[i:i + 4], "little") for i in range(0, len(padded), 4)]
        self.probe.mem_write_block32(start, words)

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
        raise TargetError("target did not halt")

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
                raise TargetError(f"target lockup (DHCSR=0x{dhcsr:08X})")
            if dhcsr & S_HALT:
                return dhcsr
            time.sleep(0.005)
        raise TargetError("timeout waiting for target halt")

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
