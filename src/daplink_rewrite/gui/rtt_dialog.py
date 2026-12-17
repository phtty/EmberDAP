# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Minimal SEGGER RTT console dialog (read-only)."""
from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QPlainTextEdit,
    QMessageBox, QSpinBox,
)

from ..dap import CmsisDapProbe
from ..target import CortexMTarget

RTT_MAGIC = b"SEGGER RTT\x00\x00\x00\x00\x00\x00"
MAX_BUFFER_SIZE = 16 * 1024


class RttDialog(QDialog):
    def __init__(self, parent, chip, probe_id: str, clock: int, port: str):
        super().__init__(parent)
        self.setWindowTitle(f"RTT 控制台 - {chip.model}")
        self.resize(760, 520)
        self.chip = chip
        self.probe_id = probe_id
        self.clock = clock
        self.port = port
        self.probe: CmsisDapProbe | None = None
        self.target: CortexMTarget | None = None
        self.cb_addr: int | None = None
        self.up_buffer = 0
        self.up_size = 0
        self.wr_off = 0
        self.rd_off = 0
        self._timer = QTimer(self)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._poll)
        self._build()

    def _build(self) -> None:
        v = QVBoxLayout(self)
        self.lbl_status = QLabel("未连接")
        v.addWidget(self.lbl_status)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        v.addWidget(self.output, 1)
        row = QHBoxLayout()
        self.btn_scan = QPushButton("扫描 RTT 控制块并开始")
        self.btn_scan.clicked.connect(self.start_rtt)
        self.btn_stop = QPushButton("停止")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_rtt)
        self.btn_clear = QPushButton("清空")
        self.btn_clear.clicked.connect(self.output.clear)
        self.btn_close = QPushButton("关闭")
        self.btn_close.clicked.connect(self.close)
        row.addWidget(self.btn_scan)
        row.addWidget(self.btn_stop)
        row.addWidget(self.btn_clear)
        row.addStretch(1)
        row.addWidget(self.btn_close)
        v.addLayout(row)

    def start_rtt(self) -> None:
        try:
            self.probe = CmsisDapProbe.open_first(self.probe_id or None)
            self.probe.connect(self.port, self.clock)
            self.target = CortexMTarget(self.probe)
            ram_start = self.chip.rambase
            ram_size = self.chip.ramsize
            self.lbl_status.setText("正在扫描 RAM 中的 SEGGER RTT 控制块...")
            found = self._scan_control_block(ram_start, ram_size)
            if not found:
                self.lbl_status.setText("未找到 RTT 控制块（请确认目标程序已初始化 RTT）")
                self._cleanup_probe()
                return
            self.cb_addr = found
            self._load_up_channel(0)
            self.lbl_status.setText(
                f"RTT 控制块 @ 0x{self.cb_addr:08X}  UP0 buffer=0x{self.up_buffer:08X} size={self.up_size}"
            )
            self.btn_scan.setEnabled(False)
            self.btn_stop.setEnabled(True)
            self._timer.start()
        except Exception as exc:  # noqa: BLE001
            self._cleanup_probe()
            QMessageBox.warning(self, "RTT 错误", f"{type(exc).__name__}: {exc}")

    def _scan_control_block(self, start: int, size: int) -> int | None:
        t = self.target
        assert t is not None
        chunk = 4096
        addr = start & ~3
        end = start + size
        while addr < end:
            n = min(chunk, end - addr)
            try:
                data = t.read_memory_block8(addr, n)
            except Exception:  # noqa: BLE001
                addr += n
                continue
            idx = data.find(RTT_MAGIC)
            if idx >= 0:
                return addr + idx
            addr += n
        return None

    def _load_up_channel(self, idx: int) -> None:
        t = self.target
        assert t is not None and self.cb_addr is not None
        off = 24 + idx * 24
        words = t.read_memory_block32(self.cb_addr + off, 6)
        # sName, pBuffer, SizeOfBuffer, WrOff, RdOff, Flags
        pbuf, size, wr, rd = words[1], words[2], words[3], words[4]
        if size == 0 or size > MAX_BUFFER_SIZE or pbuf == 0:
            raise RuntimeError(f"RTT UP{idx} 无效: pBuffer=0x{pbuf:08X} size={size}")
        self.up_buffer, self.up_size, self.wr_off, self.rd_off = pbuf, size, wr, rd

    def _poll(self) -> None:
        t = self.target
        if t is None or self.cb_addr is None:
            return
        try:
            off = 24 + 0 * 24
            words = t.read_memory_block32(self.cb_addr + off, 6)
            wr, rd = words[3], words[4]
            if wr == rd:
                return
            chunks = []
            if wr > rd:
                chunks.append((rd, wr - rd))
            else:
                if rd < self.up_size:
                    chunks.append((rd, self.up_size - rd))
                if wr > 0:
                    chunks.append((0, wr))
            data = bytearray()
            for off2, ln in chunks:
                if ln <= 0 or ln > MAX_BUFFER_SIZE:
                    continue
                data += t.read_memory_block8(self.up_buffer + off2, ln)
            if data:
                text = data.decode("utf-8", errors="replace")
                self.output.moveCursor(QTextCursor.End)
                self.output.insertPlainText(text)
            # advance RdOff (offset +16 in SEGGER_RTT_BUFFER_UP) to acknowledge
            t.write_memory(self.cb_addr + off + 16, wr)
        except Exception as exc:  # noqa: BLE001
            self.lbl_status.setText(f"RTT 轮询错误: {exc}")
            self.stop_rtt()

    def stop_rtt(self) -> None:
        self._timer.stop()
        self._cleanup_probe()
        self.btn_scan.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.lbl_status.setText("已停止")

    def _cleanup_probe(self) -> None:
        if self.probe is not None:
            try:
                self.probe.disconnect()
            except Exception:  # noqa: BLE001
                pass
            try:
                self.probe.close()
            except Exception:  # noqa: BLE001
                pass
        self.probe = None
        self.target = None

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        self._cleanup_probe()
        super().closeEvent(event)
