# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Execute a Keil FLM flash algorithm on a Cortex-M target via CMSIS-DAP.

The algorithm image (PrgCode + PrgData) is downloaded into a free area of target
RAM; a small BKPT stub is placed after it and LR is pointed at the stub so the
CPU halts when the algorithm function returns. R0 carries the return status.
"""
from __future__ import annotations

import time
from typing import Callable

from .flm import FlashAlgo, FlashSector
from .i18n import tr
from .target import CortexMTarget

# Flash operation codes passed to Init()
OP_ERASE = 1
OP_PROGRAM = 2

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
        *,
        retries: int = 3,
        reconnect: Callable[[], None] | None = None,
        log: Callable[[str], None] | None = None,
        retry_delay: float = 0.3,
    ):
        self.target = target
        self.algo = algo
        self.rambase = rambase
        self.ramsize = ramsize
        self.stack_size = stack_size
        self.retries = max(0, int(retries))
        self.reconnect = reconnect
        self.log = log
        self.retry_delay = max(0.0, float(retry_delay))
        self._prepared = False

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
                tr(
                    "flash.algo_ram_overflow",
                    need=self.end_used - rambase,
                    have=ramsize,
                )
            )
        self.static_base = self.code_addr + algo.rw_start

    # ---- retry / reconnect support ---------------------------------------
    def _log(self, message: str) -> None:
        if self.log is not None:
            try:
                self.log(message)
            except Exception:
                pass

    def _reconnect_fn(self) -> Callable[[], None] | None:
        if callable(self.reconnect):
            return self.reconnect
        target_reconnect = getattr(self.target, "reconnect", None)
        if callable(target_reconnect):
            return target_reconnect
        probe = getattr(self.target, "probe", None)
        probe_reconnect = getattr(probe, "reconnect", None)
        return probe_reconnect if callable(probe_reconnect) else None

    def _can_reconnect(self) -> bool:
        return self._reconnect_fn() is not None

    def _recover(self) -> bool:
        """Drop algorithm state, reconnect the probe and pause briefly."""
        reconnect = self._reconnect_fn()
        if reconnect is None:
            return False
        self._prepared = False
        try:
            reconnect()
            if self.retry_delay:
                time.sleep(self.retry_delay)
            return True
        except Exception as exc:  # noqa: BLE001
            self._log(
                tr("flash.recover_failed", exc_type=type(exc).__name__, exc=exc)
            )
            return False

    def _safe_uninit(self) -> None:
        if not self._prepared or self.algo.symbol("UnInit") is None:
            return
        try:
            self.uninit()
        except Exception as exc:  # noqa: BLE001
            self._prepared = False
            self._log(
                tr("flash.uninit_cleanup_failed", exc_type=type(exc).__name__, exc=exc)
            )

    def _sector_bounds(self, addr: int) -> tuple[int, int] | None:
        for sector in self.algo.sectors:
            if sector.start <= addr < sector.start + sector.size:
                return sector.start, sector.start + sector.size
        return None

    def _fn(self, name: str) -> int:
        off = self.algo.symbol(name)
        if off is None:
            raise FlashAlgoError(tr("flash.missing_symbol", name=name))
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
        # Firmware running between reset and halt may have enabled the
        # Cortex-M7 D-Cache/I-Cache. Flash algorithms read their RAM buffer
        # through the CPU, so stale cache lines would corrupt programmed data.
        # Disable the cache/prefetch bits in SCB->CCR while the core is halted.
        try:
            ccr_addr = 0xE000ED14
            ccr = int(t.read_memory(ccr_addr))
            cache_mask = (1 << 16) | (1 << 17) | (1 << 18)  # DC, IC, BP
            if ccr & cache_mask:
                t.write_memory(ccr_addr, ccr & ~cache_mask)
        except Exception as exc:  # noqa: BLE001
            self._log(
                tr(
                    "flash.cache_disable_warning",
                    exc_type=type(exc).__name__,
                    exc=exc,
                )
            )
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
            except Exception as exc:  # noqa: BLE001
                self._log(
                    tr(
                        "flash.restore_regs_warning",
                        exc_type=type(exc).__name__,
                        exc=exc,
                    )
                )

    def init(self, operation: int) -> None:
        self.prepare()
        self.target.halt()
        res = self._call(self._fn("Init"), self.algo.start, 1_000_000, operation, 0)
        if res != 0:
            raise FlashAlgoError(
                tr("flash.init_failed", operation=operation, res=res)
            )

    def uninit(self) -> None:
        if not self._prepared:
            return
        if self.algo.symbol("UnInit") is not None:
            self.target.halt()
            res = self._call(self._fn("UnInit"), 0, 0, 0, 0, timeout=10.0)
            if res != 0:
                raise FlashAlgoError(tr("flash.uninit_failed", res=res))

    def erase_chip(self) -> None:
        if self.algo.symbol("EraseChip") is None:
            raise FlashAlgoError(tr("flash.no_erase_chip"))
        last_exc: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                self.init(OP_ERASE)
                res = self._call(
                    self._fn("EraseChip"),
                    timeout=max(self.algo.erase_timeout_ms / 1000 * 4, 30),
                )
                if res != 0:
                    raise FlashAlgoError(tr("flash.erase_chip_failed", res=res))
                # Calling UnInit immediately after a mass erase (while the vector
                # table is blank) is unreliable on some targets. Reset instead.
                try:
                    self.target.reset()
                    time.sleep(0.05)
                except Exception:
                    pass
                self._prepared = False
                return
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                self._safe_uninit()
                if attempt >= self.retries:
                    break
                if not self._can_reconnect():
                    break
                if not self._recover():
                    continue
                self._log(
                    tr(
                        "flash.erase_chip_retry",
                        attempt=attempt + 1,
                        retries=self.retries,
                        exc_type=type(exc).__name__,
                        exc=exc,
                    )
                )
        if last_exc is not None:
            raise last_exc
        raise FlashAlgoError(tr("flash.erase_chip_failed_no_exception"))

    def erase_sector(self, addr: int) -> None:
        last_exc: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                self.init(OP_ERASE)
                try:
                    res = self._call(
                        self._fn("EraseSector"), addr,
                        timeout=max(self.algo.erase_timeout_ms / 1000 * 4, 30),
                    )
                    if res != 0:
                        raise FlashAlgoError(
                            tr("flash.erase_sector_failed", addr=addr, res=res)
                        )
                finally:
                    self.uninit()
                return
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                self._safe_uninit()
                if attempt >= self.retries:
                    break
                if not self._can_reconnect():
                    break
                if not self._recover():
                    continue
                self._log(
                    tr(
                        "flash.erase_sector_retry",
                        addr=addr,
                        attempt=attempt + 1,
                        retries=self.retries,
                        exc_type=type(exc).__name__,
                        exc=exc,
                    )
                )
        if last_exc is not None:
            raise last_exc
        raise FlashAlgoError(
            tr("flash.erase_sector_failed_no_exception", addr=addr)
        )

    def erase_sectors(self, sectors: list[FlashSector]) -> None:
        sectors = list(sectors)
        if not sectors:
            return
        idx = 0
        failures = 0
        last_exc: Exception | None = None
        while idx < len(sectors):
            try:
                self.init(OP_ERASE)
                try:
                    fn = self._fn("EraseSector")
                    timeout = max(self.algo.erase_timeout_ms / 1000 * 4, 30)
                    while idx < len(sectors):
                        sector = sectors[idx]
                        res = self._call(fn, sector.start, timeout=timeout)
                        if res != 0:
                            raise FlashAlgoError(
                                tr(
                                    "flash.erase_sector_failed",
                                    addr=sector.start,
                                    res=res,
                                )
                            )
                        idx += 1
                finally:
                    self.uninit()
                return
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                self._safe_uninit()
                if idx >= len(sectors):
                    # All erases completed; only UnInit/finalization failed.
                    # Never replay completed erases (newly written data could
                    # be lost); reconnect best-effort and surface the error.
                    self._log(
                        tr(
                            "flash.erase_sectors_finalize_failed",
                            exc_type=type(exc).__name__,
                            exc=exc,
                        )
                    )
                    if not self._recover():
                        self._prepared = False
                    raise
                failures += 1
                if failures > self.retries or not self._can_reconnect():
                    break
                if not self._recover():
                    continue
                self._log(
                    tr(
                        "flash.erase_sector_resume_retry",
                        addr=sectors[idx].start,
                        failures=failures,
                        retries=self.retries,
                        exc_type=type(exc).__name__,
                        exc=exc,
                    )
                )
        if last_exc is not None:
            raise last_exc
        raise FlashAlgoError(tr("flash.erase_sectors_failed_no_exception"))

    def program_page(self, addr: int, data: bytes) -> None:
        self.program_pages([(addr, data)])

    def program_pages(self, chunks: list[tuple[int, bytes]]) -> None:
        """Program many (page_addr, page_data) chunks with one Init/UnInit."""
        chunks = list(chunks)
        if not chunks:
            return
        for addr, data in chunks:
            if len(data) > self.buffer_size:
                raise FlashAlgoError(
                    tr(
                        "flash.page_exceeds_buffer",
                        size=len(data),
                        buffer_size=self.buffer_size,
                    )
                )
        idx = 0
        failures = 0
        last_exc: Exception | None = None
        while idx < len(chunks):
            try:
                self.prepare()
                self.init(OP_PROGRAM)
                try:
                    fn = self._fn("ProgramPage")
                    timeout = max(self.algo.prog_timeout_ms / 1000 * 4, 30)
                    while idx < len(chunks):
                        addr, data = chunks[idx]
                        self.target.write_memory_block8(self.buffer_addr, data)
                        res = self._call(
                            fn, addr, len(data), self.buffer_addr, 0, timeout=timeout
                        )
                        if res != 0:
                            raise FlashAlgoError(
                                tr("flash.program_page_failed", addr=addr, res=res)
                            )
                        idx += 1
                finally:
                    self.uninit()
                return
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                self._safe_uninit()
                if idx >= len(chunks):
                    # All pages were submitted; failure is likely in UnInit.
                    # Replaying them could corrupt already programmed flash,
                    # so reconnect best-effort and surface the error.
                    self._log(
                        tr(
                            "flash.program_pages_finalize_failed",
                            exc_type=type(exc).__name__,
                            exc=exc,
                        )
                    )
                    if not self._recover():
                        self._prepared = False
                    raise
                failures += 1
                if failures > self.retries or not self._can_reconnect():
                    break
                if not self._recover():
                    continue
                addr = chunks[idx][0]
                bounds = self._sector_bounds(addr)
                if bounds is None:
                    self._log(
                        tr(
                            "flash.program_sector_unknown",
                            addr=addr,
                            exc_type=type(exc).__name__,
                            exc=exc,
                        )
                    )
                    break
                sector_start, sector_end = bounds
                rewind = idx
                while rewind > 0 and sector_start <= chunks[rewind - 1][0] < sector_end:
                    rewind -= 1
                self._log(
                    tr(
                        "flash.program_retry_after_erase",
                        addr=addr,
                        sector_start=sector_start,
                        failures=failures,
                        retries=self.retries,
                        exc_type=type(exc).__name__,
                        exc=exc,
                    )
                )
                self.erase_sector(sector_start)
                idx = rewind
        if last_exc is not None:
            raise last_exc
        raise FlashAlgoError(tr("flash.program_pages_failed_no_exception"))

    def verify_page(self, addr: int, data: bytes) -> bool:
        """Read back flash and compare (does not rely on optional Verify symbol)."""
        last_exc: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                readback = self.target.read_memory_block8(addr, len(data))
                return readback == data
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if attempt >= self.retries or not self._can_reconnect():
                    break
                if not self._recover():
                    continue
                self._log(
                    tr(
                        "flash.verify_retry",
                        addr=addr,
                        attempt=attempt + 1,
                        retries=self.retries,
                        exc_type=type(exc).__name__,
                        exc=exc,
                    )
                )
        if last_exc is not None:
            raise last_exc
        raise FlashAlgoError(
            tr("flash.verify_failed_no_exception", addr=addr)
        )

    def verify_pages(self, chunks: list[tuple[int, bytes]]) -> bool:
        return all(self.verify_page(addr, data) for addr, data in chunks)
