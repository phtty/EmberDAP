# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Simple JScope-style waveform viewer fed from SEGGER RTT UP0 data (read-only)."""
from __future__ import annotations

import struct
from collections import deque

from PySide6.QtCore import Qt, QTimer, QPointF, QRectF
from PySide6.QtGui import QPainter, QPen, QColor, QFont
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QWidget, QMessageBox,
)

from ..dap import CmsisDapProbe
from ..target import CortexMTarget

RTT_MAGIC = b"SEGGER RTT\x00\x00\x00\x00\x00\x00"
MAX_BUFFER_SIZE = 16 * 1024


class WaveformWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.samples: deque[float] = deque(maxlen=2000)
        self.setMinimumHeight(260)

    def add_samples(self, values: list[float]) -> None:
        self.samples.extend(values)
        self.update()

    def clear(self) -> None:
        self.samples.clear()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0e1c22"))
        r = self.rect()
        p.setRenderHint(QPainter.Antialiasing, True)
        # grid
        p.setPen(QPen(QColor("#1f3d47"), 1))
        for i in range(1, 10):
            x = r.left() + r.width() * i / 10
            p.drawLine(int(x), r.top(), int(x), r.bottom())
        for i in range(1, 8):
            y = r.top() + r.height() * i / 8
            p.drawLine(r.left(), int(y), r.right(), int(y))
        if len(self.samples) < 2:
            p.setPen(QColor("#7fa3ad"))
            p.setFont(QFont("Arial", 10))
            p.drawText(r, Qt.AlignCenter, "等待数据...（RTT UP0 输入 16/32 位采样）")
            return
        vals = list(self.samples)
        vmin, vmax = min(vals), max(vals)
        if vmax - vmin < 1e-9:
            vmax = vmin + 1.0
        pad = 12
        w = r.width() - 2 * pad
        h = r.height() - 2 * pad
        p.setPen(QPen(QColor("#38e0c8"), 1.5))
        prev = None
        n = len(vals)
        for i, v in enumerate(vals):
            x = r.left() + pad + (w * i / (n - 1))
            y = r.bottom() - pad - ((v - vmin) / (vmax - vmin)) * h
            pt = QPointF(x, y)
            if prev is not None:
                p.drawLine(prev, pt)
            prev = pt
        p.setPen(QColor("#cfe2e8"))
        p.drawText(r.adjusted(6, 4, -6, -4), Qt.AlignTop | Qt.AlignLeft,
                   f"min={vmin:g} max={vmax:g} n={n}")


class JScopeDialog(QDialog):
    def __init__(self, parent, chip, probe_id: str, clock: int, port: str):
        super().__init__(parent)
        self.setWindowTitle(f"JScope 波形 - {chip.model}")
        self.resize(820, 560)
        self.chip = chip
        self.probe_id = probe_id
        self.clock = clock
        self.port = port
        self.probe: CmsisDapProbe | None = None
        self.target: CortexMTarget | None = None
        self.cb_addr: int | None = None
        self.up_buffer = 0
        self.up_size = 0
        self._buf = bytearray()
        self._timer = QTimer(self)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._poll)
        self._build()

    def _build(self) -> None:
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        self.lbl_status = QLabel("未启动")
        row.addWidget(self.lbl_status, 1)
        self.fmt_combo = QComboBox()
        self.fmt_combo.addItems(["int16", "int32"])
        row.addWidget(QLabel("采样格式:"))
        row.addWidget(self.fmt_combo)
        v.addLayout(row)
        self.wave = WaveformWidget()
        v.addWidget(self.wave, 1)
        row2 = QHBoxLayout()
        self.btn_start = QPushButton("开始采集")
        self.btn_start.clicked.connect(self.start_scope)
        self.btn_stop = QPushButton("停止")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_scope)
        self.btn_clear = QPushButton("清空")
        self.btn_clear.clicked.connect(self.wave.clear)
        self.btn_close = QPushButton("关闭")
        self.btn_close.clicked.connect(self.close)
        row2.addWidget(self.btn_start); row2.addWidget(self.btn_stop); row2.addWidget(self.btn_clear)
        row2.addStretch(1)
        row2.addWidget(self.btn_close)
        v.addLayout(row2)

    def start_scope(self) -> None:
        try:
            self.probe = CmsisDapProbe.open_first(self.probe_id or None)
            self.probe.connect(self.port, self.clock)
            self.target = CortexMTarget(self.probe)
            start, size = self.chip.rambase, self.chip.ramsize
            found = None
            chunk = 4096
            addr = start & ~3
            while addr < start + size:
                n = min(chunk, start + size - addr)
                try:
                    data = self.target.read_memory_block8(addr, n)
                except Exception:  # noqa: BLE001
                    addr += n
                    continue
                idx = data.find(RTT_MAGIC)
                if idx >= 0:
                    found = addr + idx
                    break
                addr += n
            if found is None:
                self.lbl_status.setText("未找到 RTT 控制块（JScope 需要目标程序初始化 RTT）")
                self._cleanup()
                return
            self.cb_addr = found
            words = self.target.read_memory_block32(found + 24, 6)
            pbuf, size2, wr, rd = words[1], words[2], words[3], words[4]
            if pbuf == 0 or size2 == 0 or size2 > MAX_BUFFER_SIZE:
                raise RuntimeError(f"RTT UP0 无效 pBuffer=0x{pbuf:08X} size={size2}")
            self.up_buffer, self.up_size = pbuf, size2
            self.lbl_status.setText(f"采集中: RTT @0x{found:08X} UP0=0x{pbuf:08X} size={size2}")
            self.btn_start.setEnabled(False)
            self.btn_stop.setEnabled(True)
            self._timer.start()
        except Exception as exc:  # noqa: BLE001
            self._cleanup()
            QMessageBox.warning(self, "JScope 错误", f"{type(exc).__name__}: {exc}")

    def _poll(self) -> None:
        t = self.target
        if t is None or self.cb_addr is None:
            return
        try:
            words = t.read_memory_block32(self.cb_addr + 24, 6)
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
            for off, ln in chunks:
                if 0 < ln <= MAX_BUFFER_SIZE:
                    self._buf.extend(t.read_memory_block8(self.up_buffer + off, ln))
            t.write_memory(self.cb_addr + 24 + 16, wr)
            fmt = self.fmt_combo.currentText()
            width = 2 if fmt == "int16" else 4
            n = len(self._buf) // width
            if n:
                raw = bytes(self._buf[:n * width]); del self._buf[:n * width]
                vals = list(struct.unpack("<" + ("h" if width == 2 else "i") * n, raw))
                self.wave.add_samples([float(v) for v in vals])
        except Exception as exc:  # noqa: BLE001
            self.lbl_status.setText(f"采集错误: {exc}")
            self.stop_scope()

    def _cleanup(self) -> None:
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

    def stop_scope(self) -> None:
        self._timer.stop()
        self._cleanup()
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.lbl_status.setText("已停止")

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        self._cleanup()
        super().closeEvent(event)
