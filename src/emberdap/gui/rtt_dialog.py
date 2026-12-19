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
from .translations import WidgetTranslations


class RttDialog(QDialog):
    def __init__(self, parent, chip, probe_id: str, clock: int, port: str):
        super().__init__(parent)
        self._i18n = WidgetTranslations(self)
        self.chip = chip
        self.probe_id = probe_id
        self.clock = clock
        self.port = port
        self._i18n.bind_window_title(
            self, "dialog.rtt.window_title", model=chip.model
        )
        self.resize(760, 520)
        self.probe: CmsisDapProbe | None = None
        self.target: CortexMTarget | None = None
        self.cb_addr: int | None = None
        self.up_buffer = 0
        self.up_size = 0
        self.wr_off = 0
        self.rd_off = 0
        self._status_key: str | None = "dialog.rtt.status.disconnected"
        self._status_params: dict[str, object] = {}
        self._status_text = ""
        self._timer = QTimer(self)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._poll)
        self._build()

    def _build(self) -> None:
        v = QVBoxLayout(self)
        self.lbl_status = QLabel()
        self._i18n.bind_call(self._apply_status)
        v.addWidget(self.lbl_status)
        self.output = QPlainTextEdit()
        self.output.setObjectName("logView")
        self.output.setReadOnly(True)
        v.addWidget(self.output, 1)
        row = QHBoxLayout()
        self.btn_scan = QPushButton()
        self._i18n.bind_text(self.btn_scan, "dialog.rtt.scan")
        self.btn_scan.clicked.connect(self.start_rtt)
        self.btn_stop = QPushButton()
        self._i18n.bind_text(self.btn_stop, "dialog.rtt.stop")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_rtt)
        self.btn_clear = QPushButton()
        self._i18n.bind_text(self.btn_clear, "dialog.rtt.clear")
        self.btn_clear.clicked.connect(self.output.clear)
        self.btn_close = QPushButton()
        self._i18n.bind_text(self.btn_close, "dialog.rtt.close")
        self.btn_close.clicked.connect(self.close)
        row.addWidget(self.btn_scan)
        row.addWidget(self.btn_stop)
        row.addWidget(self.btn_clear)
        row.addStretch(1)
        row.addWidget(self.btn_close)
        v.addLayout(row)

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

    def start_rtt(self) -> None:
        self.cb_addr = None
        self.up_buffer = self.up_size = self.wr_off = self.rd_off = 0
        try:
            self.probe = CmsisDapProbe.open_first(self.probe_id or None)
            self.probe.connect(self.port, self.clock)
            self.target = CortexMTarget(self.probe)
            ram_start = self.chip.rambase
            ram_size = self.chip.ramsize
            self._set_status("dialog.rtt.status.scanning")
            found = self._scan_control_block(ram_start, ram_size)
            if found is None:
                self._set_status("dialog.rtt.status.not_found")
                self._cleanup_probe()
                return
            self.cb_addr = found
            self._load_up_channel(0)
            self._set_status(
                "dialog.rtt.status.connected",
                cb_addr=self.cb_addr,
                up_buffer=self.up_buffer,
                up_size=self.up_size,
            )
            self.btn_scan.setEnabled(False)
            self.btn_stop.setEnabled(True)
            self._timer.start()
        except Exception as exc:  # noqa: BLE001
            self._cleanup_probe()
            QMessageBox.warning(
                self,
                self._i18n.tr("dialog.rtt.error_title"),
                self._i18n.tr(
                    "dialog.rtt.error_message",
                    error_type=type(exc).__name__,
                    error=str(exc),
                ),
            )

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
            self._stop("dialog.rtt.status.poll_error", error=str(exc))

    def _stop(
        self,
        key: str | None = None,
        *,
        text: str | None = None,
        **params: object,
    ) -> None:
        self._timer.stop()
        self._cleanup_probe()
        self.btn_scan.setEnabled(True)
        self.btn_stop.setEnabled(False)
        if key is not None:
            self._set_status(key, **params)
        else:
            self._set_status_text(
                text or self._i18n.tr("dialog.rtt.status.stopped")
            )

    def stop_rtt(self, message: str | bool | None = None) -> None:
        if not isinstance(message, str) or not message:
            self._stop("dialog.rtt.status.stopped")
        else:
            self._stop(text=message)

    def _cleanup_probe(self) -> None:
        close_probe_safe(self.probe)
        self.probe = None
        self.target = None

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        self._cleanup_probe()
        super().closeEvent(event)

    def done(self, result: int) -> None:
        # Esc / reject() bypasses closeEvent unless the dialog is closed via
        # the window close button; always stop polling and release the probe.
        self._timer.stop()
        self._cleanup_probe()
        super().done(result)
