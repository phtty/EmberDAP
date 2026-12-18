# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Shared SEGGER RTT control-block discovery and UP-channel helpers."""
from __future__ import annotations

from dataclasses import dataclass

from ..i18n import tr

RTT_MAGIC = b"SEGGER RTT\x00\x00\x00\x00\x00\x00"
MAX_BUFFER_SIZE = 16 * 1024
UP_CHANNEL_OFFSET = 24
UP_CHANNEL_STRIDE = 24


@dataclass
class RttUpChannel:
    buffer: int
    size: int
    wr_off: int
    rd_off: int


def scan_rtt_control_block(target, start: int, size: int, chunk: int = 4096) -> int | None:
    """Scan a RAM window for the ``SEGGER RTT`` control-block signature."""
    addr = start & ~3
    end = start + size
    while addr < end:
        n = min(chunk, end - addr)
        try:
            data = target.read_memory_block8(addr, n)
        except Exception:  # noqa: BLE001
            addr += n
            continue
        idx = data.find(RTT_MAGIC)
        if idx >= 0:
            return addr + idx
        addr += n
    return None


def read_up_channel(target, cb_addr: int, index: int = 0) -> RttUpChannel:
    """Read and validate one SEGGER_RTT_BUFFER_UP descriptor."""
    off = UP_CHANNEL_OFFSET + index * UP_CHANNEL_STRIDE
    words = target.read_memory_block32(cb_addr + off, 6)
    # sName, pBuffer, SizeOfBuffer, WrOff, RdOff, Flags
    pbuf, size, wr, rd = words[1], words[2], words[3], words[4]
    if size == 0 or size > MAX_BUFFER_SIZE or pbuf == 0:
        raise RuntimeError(
            tr(
                "rtt.invalid_up_channel",
                index=index,
                pbuf=pbuf,
                size=size,
            )
        )
    return RttUpChannel(buffer=pbuf, size=size, wr_off=wr, rd_off=rd)


def poll_up_channel(target, cb_addr: int, up_buffer: int, up_size: int,
                    index: int = 0) -> bytes:
    """Read new bytes from an RTT UP channel and acknowledge them to the target."""
    off = UP_CHANNEL_OFFSET + index * UP_CHANNEL_STRIDE
    words = target.read_memory_block32(cb_addr + off, 6)
    wr, rd = words[3], words[4]
    if wr == rd:
        return b""
    chunks: list[tuple[int, int]] = []
    if wr > rd:
        chunks.append((rd, wr - rd))
    else:
        if rd < up_size:
            chunks.append((rd, up_size - rd))
        if wr > 0:
            chunks.append((0, wr))
    data = bytearray()
    for chunk_off, length in chunks:
        if 0 < length <= MAX_BUFFER_SIZE:
            data.extend(target.read_memory_block8(up_buffer + chunk_off, length))
    # Advance RdOff (offset +16 in SEGGER_RTT_BUFFER_UP) to acknowledge.
    target.write_memory(cb_addr + off + 16, wr)
    return bytes(data)


__all__ = [
    "MAX_BUFFER_SIZE",
    "RTT_MAGIC",
    "RttUpChannel",
    "poll_up_channel",
    "read_up_channel",
    "scan_rtt_control_block",
]
