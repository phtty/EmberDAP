# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Minimal SEGGER RTT console dialog (read-only)."""
from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QPlainTextEdit,
    QMessageBox,
)

from ..dap import CmsisDapProbe
from ..target import CortexMTarget
from .probe_utils import close_probe_safe
from .rtt_common import (
    poll_up_channel, read_up_channel, scan_rtt_control_block,
)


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
        self.output.setObjectName("logView")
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
        self.cb_addr = None
        self.up_buffer = self.up_size = self.wr_off = self.rd_off = 0
        try:
            self.probe = CmsisDapProbe.open_first(self.probe_id or None)
            self.probe.connect(self.port, self.clock)
            self.target = CortexMTarget(self.probe)
            ram_start = self.chip.rambase
            ram_size = self.chip.ramsize
            self.lbl_status.setText("正在扫描 RAM 中的 SEGGER RTT 控制块...")
            found = self._scan_control_block(ram_start, ram_size)
            if found is None:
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
        return scan_rtt_control_block(t, start, size)

    def _load_up_channel(self, idx: int) -> None:
        t = self.target
        assert t is not None and self.cb_addr is not None
        channel = read_up_channel(t, self.cb_addr, idx)
        self.up_buffer = channel.buffer
        self.up_size = channel.size
        self.wr_off = channel.wr_off
        self.rd_off = channel.rd_off

    def _poll(self) -> None:
        t = self.target
        if t is None or self.cb_addr is None:
            return
        try:
            data = poll_up_channel(t, self.cb_addr, self.up_buffer, self.up_size)
            if data:
                text = data.decode("utf-8", errors="replace")
                self.output.moveCursor(QTextCursor.End)
                self.output.insertPlainText(text)
        except Exception as exc:  # noqa: BLE001
            self.stop_rtt(f"RTT 轮询错误: {exc}")

    def stop_rtt(self, message: str | bool | None = None) -> None:
        if not isinstance(message, str) or not message:
            message = "已停止"
        self._timer.stop()
        self._cleanup_probe()
        self.btn_scan.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.lbl_status.setText(message)

    def _cleanup_probe(self) -> None:
        close_probe_safe(self.probe)
        self.probe = None
        self.target = None

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        self._cleanup_probe()
        super().closeEvent(event)
