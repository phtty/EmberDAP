# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""CMSIS-DAP probe access built on pyOCD's low-level DAPAccessCMSISDAP transport.

This gives us battle-tested CMSIS-DAP v1 (HID) and v2 (WinUSB/bulk) discovery
and packet transport on Windows and Linux, plus raw DP/AP register access. The
MEM-AP memory helpers and higher level target operations are implemented here.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

import sys
import time
import types

try:
    # pyOCD's pyusb backend prefers libusb_package's bundled library when
    # available; importing it is optional so system-libusb installs work too.
    import libusb_package  # noqa: F401
except ImportError:  # pragma: no cover - falls back to system libusb
    libusb_package = None  # type: ignore[assignment]

# pyOCD eagerly imports its CMSIS pack subsystem, which imports the optional
# cmsis_pack_manager native extension. We never use pack management, and the
# native extension is awkward to bundle with PyInstaller, so fall back to a tiny stub
# when the real extension cannot be loaded.
try:
    import cmsis_pack_manager  # noqa: F401
except Exception:  # pragma: no cover - depends on packaging/runtime environment
    class _CpmStub(types.ModuleType):
        def __getattr__(self, name: str):
            return type(name, (), {})
    sys.modules["cmsis_pack_manager"] = _CpmStub("cmsis_pack_manager")

from pyocd.probe.pydapaccess.dap_access_cmsis_dap import DAPAccessCMSISDAP
from pyocd.probe.pydapaccess.dap_access_api import DAPAccessIntf

from .i18n import tr

REG = DAPAccessIntf.REG
ID = DAPAccessIntf.ID
PORT = DAPAccessIntf.PORT


class ProbeError(RuntimeError):
    pass


@dataclass
class ProbeInfo:
    unique_id: str
    vendor: str | None = None
    product: str | None = None
    firmware: str | None = None
    protocol: str | None = None
    capabilities: int | None = None
    max_packet_count: int | None = None
    max_packet_size: int | None = None


class CmsisDapProbe:
    # Some CMSIS-DAP probes mis-handle very large DAP_TransferBlock requests
    # (observed with Horco CMSIS-DAP v2: >1024 words returned repeating data).
    # Chunk block transfers with a fresh TAR write per chunk.
    MAX_BLOCK_READ_WORDS = 1024
    MAX_BLOCK_WRITE_WORDS = 256

    def __init__(self, dev: Any):
        self._dev = dev
        self._open = False
        self._needs_release = False
        self._connected_port: str | None = None
        self._csw_value = 0x23000052
        self._port_name = "swd"
        self._clock_hz = 1_000_000
        self._unique_id = _safe_unique_id(dev)

    # ---- discovery / lifecycle -------------------------------------------
    @classmethod
    def list_devices(cls) -> list[Any]:
        return list(DAPAccessCMSISDAP.get_connected_devices())

    @classmethod
    def open_first(cls, unique_id: str | None = None) -> "CmsisDapProbe":
        devs = cls.list_devices()
        if unique_id:
            devs = [d for d in devs if _safe_unique_id(d) == unique_id]
        if not devs:
            raise ProbeError(tr("dap.no_probe_found"))
        probe = cls(devs[0])
        probe.open()
        return probe

    def open(self) -> None:
        if self._open:
            return
        self._needs_release = True
        try:
            self._dev.open()
        except Exception:
            # pyOCD may have claimed the USB interface (and started its RX
            # thread) before failing its identification phase. Make sure a
            # half-open probe is released so a retry does not hit EBUSY.
            self._open = False
            self._force_close_device()
            self._needs_release = False
            raise
        self._open = True

    def close(self) -> None:
        """Best-effort idempotent teardown; never masks the caller's error."""
        if self._connected_port:
            try:
                self._dev.disconnect()
            except Exception:  # noqa: BLE001 - close must be safe
                pass
        self._connected_port = None
        was_open = self._open or self._needs_release
        self._open = False
        self._needs_release = False
        if was_open:
            self._force_close_device()

    def _force_close_device(self) -> None:
        """Release the pyOCD device even after a partially failed open/close."""
        _release_device(self._dev)

    def __enter__(self) -> "CmsisDapProbe":
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ---- probe info -------------------------------------------------------
    def identify(self, item: Any):
        """Best-effort optional probe info query; unsupported items return None."""
        try:
            return self._dev.identify(item)
        except Exception:
            return None

    def info(self) -> ProbeInfo:
        vendor = self.identify(ID.VENDOR)
        product = self.identify(ID.PRODUCT)
        # Some probes (for example Horco CMSIS-DAP) return an empty DAP_Info
        # product/vendor string; the USB descriptor names are still valid and
        # are also what probe enumeration displays.
        if not vendor:
            vendor = getattr(self._dev, "vendor_name", None) or None
        if not product:
            product = getattr(self._dev, "product_name", None) or None
        return ProbeInfo(
            unique_id=_safe_unique_id(self._dev),
            vendor=vendor,
            product=product,
            firmware=self.identify(ID.PRODUCT_FW_VERSION),
            protocol=self.identify(ID.CMSIS_DAP_PROTOCOL_VERSION),
            capabilities=self.identify(ID.CAPABILITIES),
            max_packet_count=self.identify(ID.MAX_PACKET_COUNT),
            max_packet_size=self.identify(ID.MAX_PACKET_SIZE),
        )

    # ---- connect / clocks -------------------------------------------------
    def connect(self, port: str = "swd", clock_hz: int = 1_000_000) -> None:
        port_enum = {"swd": PORT.SWD, "jtag": PORT.JTAG}.get(port.lower())
        if port_enum is None:
            raise ValueError(tr("dap.unsupported_port", port=port))
        self._dev.set_clock(int(clock_hz))
        if port_enum == PORT.SWD:
            last_exc: Exception | None = None
            for _ in range(3):
                try:
                    self._swj_switch_to_swd(int(clock_hz))
                    self._connected_port = "swd"
                    self._port_name = "swd"
                    self._clock_hz = int(clock_hz)
                    return
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
                    try:
                        self._dev.disconnect()
                    except Exception:
                        pass
                    time.sleep(0.05)
            # Last-resort plain connect (probes without JTAG support).
            try:
                self._dev.set_clock(int(clock_hz))
                self._dev.connect(PORT.SWD)
                self._dev.write_reg(REG.DP_0x0, 0x0000001E)
                self._dev.read_reg(REG.DP_0x0)
            except Exception:
                if last_exc is not None:
                    raise last_exc
                raise
        else:
            self._dev.connect(port_enum)
            self._power_up_debug()
        self._connected_port = port.lower()
        self._port_name = port.lower()
        self._clock_hz = int(clock_hz)

    def reconnect(self, attempts: int = 3) -> None:
        """Re-open the same probe and restore the previous SWD/JTAG link.

        When a unique id is known, only that exact probe is accepted: falling
        back to another connected probe could program the wrong target.
        """
        uid = self._unique_id
        port = self._port_name
        clock = self._clock_hz
        last_exc: Exception | None = None
        self.close()
        total = max(1, int(attempts))
        for attempt in range(total):
            try:
                devs = self.list_devices()
                if not devs:
                    raise ProbeError(tr("dap.no_probe_found_reconnect"))
                if uid:
                    dev = next((d for d in devs if _safe_unique_id(d) == uid), None)
                    if dev is None:
                        raise ProbeError(
                            tr(
                                "dap.probe_not_found_reconnect",
                                uid=uid,
                                count=len(devs),
                            )
                        )
                else:
                    dev = devs[0]
                self._dev = dev
                self._open = False
                self._connected_port = None
                self.open()
                self.connect(port, clock)
                self._unique_id = _safe_unique_id(self._dev) or uid
                return
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                self.close()
                if attempt + 1 < total:
                    time.sleep(0.2 * (attempt + 1))
        raise ProbeError(
            tr(
                "dap.reconnect_failed",
                exc_type=type(last_exc).__name__,
                exc=last_exc,
            )
        ) from last_exc

    def _power_up_debug(self, timeout: float = 1.0) -> None:
        """Request debug + system power domains and wait for power-up ACKs."""
        self._dev.write_reg(
            REG.DP_0x4,
            0x40000000 | 0x10000000 | 0x00000F00 | 0x32,  # CSYSPWRUPREQ|CDBGPWRUPREQ|MASKLANE|sticky clears
        )
        deadline = time.monotonic() + timeout
        stat = 0
        while time.monotonic() < deadline:
            stat = int(self._dev.read_reg(REG.DP_0x4))
            if (stat & 0xA0000000) == 0xA0000000:  # CSYSPWRUPACK|CDBGPWRUPACK
                return
            time.sleep(0.01)
        raise ProbeError(tr("dap.power_domain_not_ready", stat=stat))

    def _swj_switch_to_swd(self, clock_hz: int) -> None:
        last_exc: Exception | None = None
        # Standard ADIv5 JTAG-to-SWD first; some Cortex-M7 parts (e.g. GD32H7)
        # only ACK after the ADIv5.2 dormant-state transition sequence.
        for use_dormant in (False, True):
            try:
                self._send_swj_to_swd(clock_hz, use_dormant=use_dormant)
                return
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                try:
                    self._dev.disconnect()
                except Exception:
                    pass
                time.sleep(0.05)
        if last_exc is not None:
            raise last_exc

    def _send_swj_to_swd(self, clock_hz: int, *, use_dormant: bool) -> None:
        def line_reset() -> None:
            self._dev.swj_sequence(51, 0xFFFFFFFFFFFFFF)
            time.sleep(0.01)

        try:
            self._dev.connect(PORT.JTAG)
        except Exception:
            pass
        try:
            line_reset()
            if use_dormant:
                # ADIv5.2 JTAG-to-DORMANT then DORMANT-to-SWD selection.
                self._dev.swj_sequence(39, 0x33BBBBBA)
                time.sleep(0.01)
                self._dev.swj_sequence(
                    136, 0x19BC0EA2E3DDAFE986852D956209F392FF
                )
                time.sleep(0.01)
                self._dev.swj_sequence(12, 0x01A0)
                time.sleep(0.01)
                line_reset()
                self._dev.swj_sequence(2, 0)
                time.sleep(0.01)
            else:
                self._dev.swj_sequence(16, 0xE79E)
                time.sleep(0.01)
                line_reset()
                self._dev.swj_sequence(8, 0x00)
                time.sleep(0.01)
        finally:
            try:
                self._dev.disconnect()
            except Exception:
                pass
        time.sleep(0.01)
        self._dev.set_clock(clock_hz)
        self._dev.connect(PORT.SWD)
        # The first access after a JTAG->SWD switch must be a DPIDR read;
        # issuing an ABORT write here can get a No-ACK response.
        self._dev.read_reg(REG.DP_0x0)  # verify target responds
        # Clear any sticky DP error now that the link state is valid.
        self._dev.write_reg(REG.DP_0x0, 0x0000001E)
        self._dev.read_reg(REG.DP_0x0)
        self._power_up_debug()

    def disconnect(self) -> None:
        if self._connected_port:
            try:
                self._dev.disconnect()
            finally:
                self._connected_port = None

    def set_clock(self, clock_hz: int) -> None:
        self._dev.set_clock(int(clock_hz))

    # ---- raw DP / AP registers --------------------------------------------
    def dp_read(self, addr: int) -> int:
        return int(self._dev.read_reg(_dp_reg(addr)))

    def dp_write(self, addr: int, value: int) -> None:
        self._dev.write_reg(_dp_reg(addr), int(value))

    def _select(self, apsel: int = 0, ap_bank: int = 0) -> None:
        self.dp_write(0x8, ((apsel & 0xFF) << 24) | ((ap_bank & 0xF) << 4))

    def ap_read(self, addr: int, apsel: int = 0, bank: int = 0) -> int:
        self._select(apsel, bank)
        return int(self._dev.read_reg(_ap_reg(addr)))

    def ap_write(self, addr: int, value: int, apsel: int = 0, bank: int = 0) -> None:
        self._select(apsel, bank)
        self._dev.write_reg(_ap_reg(addr), int(value))

    # ---- MEM-AP memory access ---------------------------------------------
    def init_mem_ap(self, apsel: int = 0) -> None:
        self.ap_write(0x00, self._csw_value, apsel=apsel)

    def mem_read32(self, addr: int, apsel: int = 0) -> int:
        """Single 32-bit read through the MEM-AP.

        CMSIS-DAP's DAP_Transfer already resolves posted MEM-AP reads, so one
        AP DRW read returns the target word.
        """
        self._select(apsel, 0)
        self._dev.write_reg(REG.AP_0x0, self._csw_value)           # CSW
        self._dev.write_reg(REG.AP_0x4, addr & 0xFFFFFFFF)        # TAR
        return int(self._dev.read_reg(REG.AP_0xC))                 # DRW

    def mem_read_block32(self, addr: int, count: int, apsel: int = 0) -> list[int]:
        if count <= 0:
            return []
        out: list[int] = []
        pos = addr
        remaining = count
        while remaining > 0:
            n = min(remaining, self.MAX_BLOCK_READ_WORDS)
            self._select(apsel, 0)
            self._dev.write_reg(REG.AP_0x0, self._csw_value)       # CSW
            self._dev.write_reg(REG.AP_0x4, pos & 0xFFFFFFFF)      # TAR
            # reg_read_repeat uses CMSIS-DAP block transfers when possible.
            out.extend(int(v) for v in self._dev.reg_read_repeat(n, REG.AP_0xC))
            pos += n * 4
            remaining -= n
        return out

    def mem_write32(self, addr: int, value: int, apsel: int = 0) -> None:
        self._select(apsel, 0)
        self._dev.write_reg(REG.AP_0x0, self._csw_value)           # CSW
        self._dev.write_reg(REG.AP_0x4, addr & 0xFFFFFFFF)        # TAR
        self._dev.write_reg(REG.AP_0xC, value & 0xFFFFFFFF)       # DRW

    def mem_write16(self, addr: int, value: int, apsel: int = 0) -> None:
        """Single 16-bit MEM-AP write (used by USD half-word programming)."""
        self._select(apsel, 0)
        self._dev.write_reg(REG.AP_0x0, (self._csw_value & ~0x7) | 0x1)  # CSW SIZE=16bit
        self._dev.write_reg(REG.AP_0x4, addr & 0xFFFFFFFF)
        # AHB lane alignment: a half-word at address+2 uses DRW[31:16].
        data = (value & 0xFFFF) << (16 if (addr & 2) else 0)
        self._dev.write_reg(REG.AP_0xC, data)

    def mem_write_block32(self, addr: int, values: Sequence[int], apsel: int = 0) -> None:
        if not values:
            return
        vals = [v & 0xFFFFFFFF for v in values]
        pos = addr
        idx = 0
        while idx < len(vals):
            chunk = vals[idx:idx + self.MAX_BLOCK_WRITE_WORDS]
            self._select(apsel, 0)
            self._dev.write_reg(REG.AP_0x0, self._csw_value)       # CSW
            self._dev.write_reg(REG.AP_0x4, pos & 0xFFFFFFFF)
            self._dev.reg_write_repeat(len(chunk), REG.AP_0xC, chunk)
            pos += len(chunk) * 4
            idx += len(chunk)

    def read_idcode(self) -> int:
        return self.dp_read(0x0)


def _safe_unique_id(dev: Any) -> str:
    """Best-effort unique id lookup; returns "" when the probe cannot report it.

    Discovery/info needs to keep working with probes that fail before or
    during open; reconnect treats a missing id as an error instead of
    guessing another device.
    """
    return safe_unique_id(dev)


def safe_unique_id(dev: Any) -> str:
    """Best-effort unique id lookup that never leaves a probe half-open."""
    try:
        return str(dev.get_unique_id() or "")
    except Exception:
        opened = False
        try:
            dev.open()
            opened = True
            return str(dev.get_unique_id() or "")
        except Exception:
            if not opened:
                _release_device(dev)
            return ""
        finally:
            if opened:
                _release_device(dev)


def _release_device(dev: Any) -> None:
    """Best-effort release of a (possibly half-open) pyOCD DAP device."""
    if hasattr(dev, "close"):
        try:
            dev.close()
        except Exception:  # noqa: BLE001
            pass
    interface = getattr(dev, "_interface", None)
    if interface is not None and getattr(interface, "closed", True) is False:
        try:
            interface.close()
        except Exception:  # noqa: BLE001
            pass


def _dp_reg(addr: int):
    mapping = {0x0: REG.DP_0x0, 0x4: REG.DP_0x4, 0x8: REG.DP_0x8, 0xC: REG.DP_0xC}
    if addr not in mapping:
        raise ValueError(tr("dap.invalid_dp_register", addr=addr))
    return mapping[addr]


def _ap_reg(addr: int):
    mapping = {0x0: REG.AP_0x0, 0x4: REG.AP_0x4, 0x8: REG.AP_0x8, 0xC: REG.AP_0xC}
    if addr not in mapping:
        raise ValueError(tr("dap.invalid_ap_register", addr=addr))
    return mapping[addr]
