# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Execute a Keil FLM flash algorithm on a Cortex-M target via CMSIS-DAP.

The algorithm image (PrgCode + PrgData) is downloaded into a free area of target
RAM; a small BKPT stub is placed after it and LR is pointed at the stub so the
CPU halts when the algorithm function returns. R0 carries the return status.
"""
from __future__ import annotations

import time

from .flm import FlashAlgo, FlashSector
from .target import CortexMTarget, TargetError

# Flash operation codes passed to Init()
OP_ERASE = 1
OP_PROGRAM = 2
OP_VERIFY = 3

_BKPT_STUB = bytes([0x00, 0xBE, 0xFD, 0xE7])  # bkpt #0 ; b .-2


def _align_up(v: int, a: int) -> int:
    return (v + a - 1) & ~(a - 1)


class FlashAlgoError(RuntimeError):
    pass


class FlashProgrammer:
    def __init__(
        self,
        target: CortexMTarget,
        algo: FlashAlgo,
        rambase: int = 0x20000000,
        ramsize: int = 0x20000,
        stack_size: int = 0x400,
    ):
        self.target = target
        self.algo = algo
        self.rambase = rambase
        self.ramsize = ramsize
        self.stack_size = stack_size
        self._prepared = False
        self._init_fn: int | None = None

        # Layout (mirrors the original utility's stack -> buffer -> algo ordering):
        #   [stack][page buffer][algo image][bkpt stub]
        self.begin_stack = rambase + stack_size
        self.buffer_addr = _align_up(self.begin_stack, 16)
        self.buffer_size = max(algo.page_size, 4)
        self.code_addr = _align_up(self.buffer_addr + self.buffer_size, 16)
        self.stub_addr = _align_up(self.code_addr + len(algo.image), 4)
        self.end_used = self.stub_addr + len(_BKPT_STUB)
        if self.end_used > rambase + ramsize:
            raise FlashAlgoError(
                f"flash algorithm does not fit in RAM: need 0x{self.end_used - rambase:X}, "
                f"have 0x{ramsize:X}"
            )
        self.static_base = self.code_addr + algo.rw_start

    def _fn(self, name: str) -> int:
        off = self.algo.symbol(name)
        if off is None:
            raise FlashAlgoError(f"algorithm missing symbol {name}")
        return self.code_addr + off

    def prepare(self) -> None:
        if self._prepared:
            return
        t = self.target
        # Starting from a system reset clears any latched flash-controller
        # error state (e.g. writing unlock keys while already unlocked leaves
        # STM32F4 FLASH_CR locked until reset) and guarantees a clean core state.
        t.reset()
        time.sleep(0.05)
        t.halt()
        # download algo image at code_addr
        t.write_memory_block8(self.code_addr, self.algo.image)
        t.write_memory_block8(self.stub_addr, _BKPT_STUB)
        self._prepared = True

    def _call(self, fn_addr: int, r0: int = 0, r1: int = 0, r2: int = 0, r3: int = 0,
              timeout: float = 30.0) -> int:
        t = self.target
        t.halt()
        # Flash algorithms are not interrupt-safe: an interrupt firing while
        # the algorithm runs would vector through the application's table and
        # never return to the BKPT stub. Mask interrupts via PRIMASK (CFBP bit 0)
        # for the duration of the call, then restore it.
        saved_cfbp = t.read_core_reg("cfbp")
        saved_xpsr = t.read_core_reg("xpsr")
        try:
            # Force Thread/MSP mode (CONTROL=0) with PRIMASK=1 and Thumb state so
            # the algorithm always runs with our stack regardless of the app's
            # CONTROL.SPSEL setting.
            t.write_core_reg("cfbp", 0x00000001)
            t.write_core_regs({
                "r0": r0, "r1": r1, "r2": r2, "r3": r3,
                "r9": self.static_base,
                "sp": self.begin_stack,
                "lr": self.stub_addr | 1,
                "pc": fn_addr | 1,  # force Thumb state
                "xpsr": 0x01000000,
            })
            t.resume()
            t.wait_halted(timeout=timeout)
            return t.read_core_reg("r0") & 0xFFFFFFFF
        finally:
            try:
                if t.is_halted():
                    t.write_core_reg("cfbp", saved_cfbp)
                    t.write_core_reg("xpsr", saved_xpsr)
            except Exception:
                pass

    def init(self, operation: int) -> None:
        self.prepare()
        self.target.halt()
        res = self._call(self._fn("Init"), self.algo.start, 1_000_000, operation, 0)
        if res != 0:
            raise FlashAlgoError(f"Init(op={operation}) failed: 0x{res:08X}")
        self._init_fn = operation

    def uninit(self) -> None:
        if not self._prepared:
            return
        if self.algo.symbol("UnInit") is not None:
            self.target.halt()
            self._call(self._fn("UnInit"), 0, 0, 0, 0, timeout=10.0)
        self._init_fn = None

    def erase_chip(self) -> None:
        if self.algo.symbol("EraseChip") is None:
            raise FlashAlgoError("algorithm has no EraseChip")
        self.init(OP_ERASE)
        res = self._call(self._fn("EraseChip"), timeout=max(self.algo.erase_timeout_ms / 1000 * 4, 30))
        if res != 0:
            raise FlashAlgoError(f"EraseChip failed: 0x{res:08X}")
        # Calling UnInit immediately after a mass erase (while the vector table
        # is blank) is unreliable on this target. Instead, reset the target so
        # the flash controller returns to its reset (locked) state and force a
        # fresh prepare before any subsequent operation.
        try:
            self.target.reset()
            time.sleep(0.05)
        except Exception:
            pass
        self._prepared = False
        self._init_fn = None

    def erase_sector(self, addr: int) -> None:
        self.init(OP_ERASE)
        try:
            res = self._call(self._fn("EraseSector"), addr, timeout=max(self.algo.erase_timeout_ms / 1000 * 4, 30))
            if res != 0:
                raise FlashAlgoError(f"EraseSector(0x{addr:08X}) failed: 0x{res:08X}")
        finally:
            self.uninit()

    def erase_sectors(self, sectors: list[FlashSector]) -> None:
        self.init(OP_ERASE)
        try:
            for s in sectors:
                res = self._call(self._fn("EraseSector"), s.start,
                                 timeout=max(self.algo.erase_timeout_ms / 1000 * 4, 30))
                if res != 0:
                    raise FlashAlgoError(f"EraseSector(0x{s.start:08X}) failed: 0x{res:08X}")
        finally:
            self.uninit()

    def program_page(self, addr: int, data: bytes) -> None:
        self.prepare()
        if len(data) > self.buffer_size:
            raise FlashAlgoError(f"page data {len(data)} exceeds buffer {self.buffer_size}")
        self.init(OP_PROGRAM)
        self.target.write_memory_block8(self.buffer_addr, data)
        res = self._call(self._fn("ProgramPage"), addr, len(data), self.buffer_addr, 0,
                         timeout=max(self.algo.prog_timeout_ms / 1000 * 4, 30))
        if res != 0:
            raise FlashAlgoError(f"ProgramPage(0x{addr:08X}) failed: 0x{res:08X}")
        self.uninit()

    def program_pages(self, chunks: list[tuple[int, bytes]]) -> None:
        """Program many (page_addr, page_data) chunks with one Init/UnInit."""
        if not chunks:
            return
        self.prepare()
        self.init(OP_PROGRAM)
        try:
            fn = self._fn("ProgramPage")
            timeout = max(self.algo.prog_timeout_ms / 1000 * 4, 30)
            for addr, data in chunks:
                if len(data) > self.buffer_size:
                    raise FlashAlgoError(f"page data {len(data)} exceeds buffer {self.buffer_size}")
                self.target.write_memory_block8(self.buffer_addr, data)
                res = self._call(fn, addr, len(data), self.buffer_addr, 0, timeout=timeout)
                if res != 0:
                    raise FlashAlgoError(f"ProgramPage(0x{addr:08X}) failed: 0x{res:08X}")
        finally:
            self.uninit()

    def verify_page(self, addr: int, data: bytes) -> bool:
        """Read back flash and compare (does not rely on optional Verify symbol)."""
        readback = self.target.read_memory_block8(addr, len(data))
        return readback == data

    def verify_pages(self, chunks: list[tuple[int, bytes]]) -> bool:
        return all(self.verify_page(addr, data) for addr, data in chunks)
