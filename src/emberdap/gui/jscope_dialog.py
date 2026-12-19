# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Simple JScope-style waveform viewer fed from SEGGER RTT UP0 data (read-only)."""
from __future__ import annotations

import struct
from collections import deque

from PySide6.QtCore import Qt, QTimer, QPointF
from PySide6.QtGui import QPainter, QPen, QColor, QFont
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QWidget, QMessageBox,
)

from ..dap import CmsisDapProbe
from ..target import CortexMTarget
from .probe_utils import close_probe_safe
from .rtt_common import (
    poll_up_channel, read_up_channel, scan_rtt_control_block,
)
from .translations import WidgetTranslations


class WaveformWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._i18n = WidgetTranslations(self)
        self.samples: deque[float] = deque(maxlen=2000)
        self.setMinimumHeight(260)
        self._i18n.bind_call(self.update)

    def add_samples(self, values: list[float]) -> None:
        self.samples.extend(values)
        self.update()

    def clear(self) -> None:
        self.samples.clear()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        try:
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
                p.drawText(r, Qt.AlignCenter, self._i18n.tr("dialog.jscope.waiting_data"))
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
        finally:
            p.end()


class JScopeDialog(QDialog):
    def __init__(self, parent, chip, probe_id: str, clock: int, port: str):
        super().__init__(parent)
        self._i18n = WidgetTranslations(self)
        self.chip = chip
        self.probe_id = probe_id
        self.clock = clock
        self.port = port
        self._i18n.bind_window_title(
            self, "dialog.jscope.window_title", model=chip.model
        )
        self.resize(820, 560)
        self.probe: CmsisDapProbe | None = None
        self.target: CortexMTarget | None = None
        self.cb_addr: int | None = None
        self.up_buffer = 0
        self.up_size = 0
        self._buf = bytearray()
        self._status_key: str | None = "dialog.jscope.status.idle"
        self._status_params: dict[str, object] = {}
        self._status_text = ""
        self._timer = QTimer(self)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._poll)
        self._build()

    def _build(self) -> None:
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        self.lbl_status = QLabel()
        self._i18n.bind_call(self._apply_status)
        row.addWidget(self.lbl_status, 1)
        self.fmt_combo = QComboBox()
        self.fmt_combo.addItems(["int16", "int32"])
        self.fmt_combo.currentIndexChanged.connect(self._on_format_changed)
        lbl_format = QLabel()
        self._i18n.bind_text(lbl_format, "dialog.jscope.sample_format")
        row.addWidget(lbl_format)
        row.addWidget(self.fmt_combo)
        v.addLayout(row)
        self.wave = WaveformWidget()
        v.addWidget(self.wave, 1)
        row2 = QHBoxLayout()
        self.btn_start = QPushButton()
        self._i18n.bind_text(self.btn_start, "dialog.jscope.start")
        self.btn_start.clicked.connect(self.start_scope)
        self.btn_stop = QPushButton()
        self._i18n.bind_text(self.btn_stop, "dialog.jscope.stop")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_scope)
        self.btn_clear = QPushButton()
        self._i18n.bind_text(self.btn_clear, "dialog.jscope.clear")
        self.btn_clear.clicked.connect(self.wave.clear)
        self.btn_close = QPushButton()
        self._i18n.bind_text(self.btn_close, "dialog.jscope.close")
        self.btn_close.clicked.connect(self.close)
        row2.addWidget(self.btn_start); row2.addWidget(self.btn_stop); row2.addWidget(self.btn_clear)
        row2.addStretch(1)
        row2.addWidget(self.btn_close)
        v.addLayout(row2)

    def _on_format_changed(self, _index: int) -> None:
        self._buf.clear()

    def _apply_status(self) -> None:
        if self._status_key is not None:
            self.lbl_status.setText(
                self._i18n.tr(self._status_key, **self._status_params)
            )
        else:
            self.lbl_status.setText(self._status_text)

    def _set_status(self, key: str, **params: object) -> None:
        self._status_key = key
        self._status_params = params
        self._apply_status()

    def _set_status_text(self, text: str) -> None:
        self._status_key = None
        self._status_params = {}
        self._status_text = text
        self._apply_status()

    def start_scope(self) -> None:
        self.cb_addr = None
        self.up_buffer = self.up_size = 0
        self._buf.clear()
        try:
            self.probe = CmsisDapProbe.open_first(self.probe_id or None)
            self.probe.connect(self.port, self.clock)
            self.target = CortexMTarget(self.probe)
            start, size = self.chip.rambase, self.chip.ramsize
            found = scan_rtt_control_block(self.target, start, size)
            if found is None:
                self._set_status("dialog.jscope.status.not_found")
                self._cleanup()
                return
            self.cb_addr = found
            channel = read_up_channel(self.target, found, 0)
            self.up_buffer, self.up_size = channel.buffer, channel.size
            self._set_status(
                "dialog.jscope.status.capturing",
                cb_addr=found,
                up_buffer=channel.buffer,
                up_size=channel.size,
            )
            self.btn_start.setEnabled(False)
            self.btn_stop.setEnabled(True)
            self._timer.start()
        except Exception as exc:  # noqa: BLE001
            self._cleanup()
            QMessageBox.warning(
                self,
                self._i18n.tr("dialog.jscope.error_title"),
                self._i18n.tr(
                    "dialog.jscope.error_message",
                    error_type=type(exc).__name__,
                    error=str(exc),
                ),
            )

    def _poll(self) -> None:
        t = self.target
        if t is None or self.cb_addr is None:
            return
        try:
            data = poll_up_channel(t, self.cb_addr, self.up_buffer, self.up_size)
            if data:
                self._buf.extend(data)
            fmt = self.fmt_combo.currentText()
            width = 2 if fmt == "int16" else 4
            n = len(self._buf) // width
            if n:
                raw = bytes(self._buf[:n * width])
                del self._buf[:n * width]
                vals = list(struct.unpack("<" + ("h" if width == 2 else "i") * n, raw))
                self.wave.add_samples([float(v) for v in vals])
        except Exception as exc:  # noqa: BLE001
            self._stop("dialog.jscope.status.acquire_error", error=str(exc))

    def _cleanup(self) -> None:
        close_probe_safe(self.probe)
        self.probe = None
        self.target = None

    def _stop(
        self,
        key: str | None = None,
        *,
        text: str | None = None,
        **params: object,
    ) -> None:
        self._timer.stop()
        self._cleanup()
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        if key is not None:
            self._set_status(key, **params)
        else:
            self._set_status_text(
                text or self._i18n.tr("dialog.jscope.status.stopped")
            )

    def stop_scope(self, message: str | bool | None = None) -> None:
        if not isinstance(message, str) or not message:
            self._stop("dialog.jscope.status.stopped")
        else:
            self._stop(text=message)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        self._cleanup()
        super().closeEvent(event)

    def done(self, result: int) -> None:
        # Esc / reject() bypasses closeEvent; always stop acquisition first.
        self._timer.stop()
        self._cleanup()
        super().done(result)
