# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Mass-production multi-probe flashing dialog (parallel QThread workers)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QHeaderView, QMessageBox, QPlainTextEdit, QAbstractItemView,
)

from ..dap import CmsisDapProbe
from ..flm import FlashAlgo, FlashSector
from ..firmware import FirmwareImage
from ..i18n import tr
from .probe_utils import close_probe_safe, probe_entries
from .translations import WidgetTranslations


class ProbeFlashWorker(QThread):
    log = Signal(str)
    done = Signal(int, bool, str)  # row, ok, message

    def __init__(self, probe_id: str, label: str, chip, algo: FlashAlgo, firmware: FirmwareImage,
                 delta: int, port: str, clock: int, auto_reset: bool = True, row: int = -1):
        super().__init__()
        self.probe_id = probe_id
        self.label = label
        self.chip = chip
        self.algo = algo
        self.firmware = firmware
        self.delta = delta
        self.port = port
        self.clock = clock
        self.auto_reset = auto_reset
        self.row = row

    def run(self) -> None:
        from ..target import CortexMTarget
        from ..flash_runner import FlashProgrammer
        probe = None
        ok = False
        message = ""
        try:
            probe = CmsisDapProbe.open_first(self.probe_id or None)
            probe.connect(self.port, self.clock)
            t = CortexMTarget(probe)
            fp = FlashProgrammer(
                t, self.algo, rambase=self.chip.rambase, ramsize=self.chip.ramsize,
                log=lambda msg: self.log.emit(f"[{self.label}] {msg}"),
            )
            display = [FlashSector(s.start + self.delta, s.size) for s in self.algo.sectors]
            needed_disp = self.firmware.sectors_needed(display)
            needed = [FlashSector(s.start - self.delta, s.size) for s in needed_disp]
            self.log.emit(tr(
                "dialog.multi_flash.log.erase", label=self.label, count=len(needed),
            ))
            fp.erase_sectors(needed)
            chunks = self.firmware.page_chunks(self.algo.page_size)
            self.log.emit(tr(
                "dialog.multi_flash.log.program", label=self.label, count=len(chunks),
            ))
            algo_chunks = [(addr - self.delta, data) for addr, data in chunks]
            fp.program_pages(algo_chunks)
            if not fp.verify_pages(algo_chunks):
                raise RuntimeError(tr("dialog.multi_flash.error.verify_failed"))
            if self.auto_reset:
                t.reset()
                self.log.emit(tr("dialog.multi_flash.log.reset", label=self.label))
            else:
                self.log.emit(tr("dialog.multi_flash.log.no_reset", label=self.label))
            ok = True
            message = tr("dialog.multi_flash.status.success")
        except Exception as exc:  # noqa: BLE001
            message = f"{type(exc).__name__}: {exc}"
        finally:
            close_probe_safe(probe)
        self.done.emit(self.row, ok, message)


class MultiFlashDialog(QDialog):
    def __init__(self, parent, chip, algo: FlashAlgo | None, firmware: FirmwareImage | None,
                 delta: int, port: str, clock: int, auto_reset: bool = True):
        super().__init__(parent)
        self._i18n = WidgetTranslations(self)
        self._i18n.bind_window_title(self, "dialog.multi_flash.title")
        self.resize(900, 640)
        self.chip = chip
        self.algo = algo
        self.firmware = firmware
        self.delta = delta
        self.port = port
        self.clock = clock
        self.auto_reset = auto_reset
        self.workers: list[ProbeFlashWorker] = []
        self._busy = False
        self._bad_probe_count = 0
        self._build()
        self.refresh_probes()

    def _build(self) -> None:
        v = QVBoxLayout(self)
        self.lbl_info = QLabel()
        self._i18n.bind_call(self._retranslate_info)
        v.addWidget(self.lbl_info)
        self.lbl_warning = QLabel()
        self._i18n.bind_call(self._retranslate_warning)
        self.lbl_warning.setObjectName("warningLabel")
        self.lbl_warning.setWordWrap(True)
        self.lbl_warning.hide()
        v.addWidget(self.lbl_warning)
        self.table = QTableWidget(0, 4)
        self._i18n.bind_call(self._retranslate_headers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.resizeSection(0, 68)
        header.resizeSection(1, 240)
        header.resizeSection(2, 110)
        header.setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        v.addWidget(self.table, 2)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("logView")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(150)
        v.addWidget(self.log_view, 1)
        row = QHBoxLayout()
        self.btn_refresh = QPushButton()
        self._i18n.bind_text(self.btn_refresh, "dialog.multi_flash.btn.refresh_probes")
        self.btn_refresh.clicked.connect(self.refresh_probes)
        self.btn_all = QPushButton()
        self._i18n.bind_text(self.btn_all, "dialog.multi_flash.btn.select_all")
        self.btn_all.clicked.connect(lambda: self._set_all_checked(True))
        self.btn_none = QPushButton()
        self._i18n.bind_text(self.btn_none, "dialog.multi_flash.btn.select_none")
        self.btn_none.clicked.connect(lambda: self._set_all_checked(False))
        self.btn_start = QPushButton()
        self._i18n.bind_text(self.btn_start, "dialog.multi_flash.btn.start")
        self.btn_start.clicked.connect(self.start_batch)
        self.btn_close = QPushButton()
        self._i18n.bind_text(self.btn_close, "dialog.multi_flash.btn.close")
        self.btn_close.clicked.connect(self.close)
        row.addWidget(self.btn_refresh); row.addWidget(self.btn_all); row.addWidget(self.btn_none)
        row.addStretch(1)
        row.addWidget(self.btn_start); row.addWidget(self.btn_close)
        v.addLayout(row)

    def _retranslate_info(self) -> None:
        flm = self.algo.path.name if self.algo else "—"
        if self.chip is not None and self.firmware is not None:
            text = self._i18n.tr(
                "dialog.multi_flash.info",
                chip=self.chip.model,
                segments=len(self.firmware.segments),
                flm=flm,
            )
        elif self.chip is not None:
            text = self._i18n.tr(
                "dialog.multi_flash.info.no_firmware",
                chip=self.chip.model,
                flm=flm,
            )
        elif self.firmware is not None:
            text = self._i18n.tr(
                "dialog.multi_flash.info.no_chip",
                segments=len(self.firmware.segments),
                flm=flm,
            )
        else:
            text = self._i18n.tr(
                "dialog.multi_flash.info.no_chip_no_firmware", flm=flm,
            )
        self.lbl_info.setText(text)

    def _retranslate_warning(self) -> None:
        if self._bad_probe_count > 0:
            self.lbl_warning.setText(self._i18n.tr(
                "dialog.multi_flash.warning.duplicate_uids_banner",
                count=self._bad_probe_count,
            ))
            self.lbl_warning.show()
        else:
            self.lbl_warning.clear()
            self.lbl_warning.hide()

    def _retranslate_headers(self) -> None:
        self.table.setHorizontalHeaderLabels([
            self._i18n.tr("dialog.multi_flash.col.select"),
            self._i18n.tr("dialog.multi_flash.col.probe"),
            self._i18n.tr("dialog.multi_flash.col.status"),
            self._i18n.tr("dialog.multi_flash.col.detail"),
        ])

    def _set_batch_controls_enabled(self, enabled: bool) -> None:
        for btn in (self.btn_refresh, self.btn_all, self.btn_none,
                    self.btn_start, self.btn_close):
            btn.setEnabled(enabled)
        self.table.setEnabled(enabled)

    def refresh_probes(self) -> None:
        if self._busy:
            return
        self.table.setRowCount(0)
        self._bad_probe_count = 0
        self._retranslate_warning()
        try:
            devs = CmsisDapProbe.list_devices()
        except Exception as exc:  # noqa: BLE001
            self.log_view.appendPlainText(self._i18n.tr(
                "dialog.multi_flash.log.enumerate_failed", error=exc,
            ))
            return
        entries = probe_entries(devs)
        for entry in entries:
            r = self.table.rowCount()
            self.table.insertRow(r)
            selectable = entry.usable_uid
            check = QTableWidgetItem("")
            check.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable
                           if selectable else Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            check.setCheckState(Qt.Checked if selectable else Qt.Unchecked)
            check.setToolTip(
                self._i18n.tr("dialog.multi_flash.tooltip.select_probe")
                if selectable else entry.reason
            )
            self.table.setItem(r, 0, check)
            if entry.reason:
                probe_text = self._i18n.tr(
                    "dialog.multi_flash.probe_with_reason",
                    name=entry.display_name, reason=entry.reason,
                )
            else:
                probe_text = entry.display_name
            probe_item = QTableWidgetItem(probe_text)
            probe_item.setData(Qt.UserRole, entry.uid)
            probe_item.setData(Qt.UserRole + 1, selectable)
            probe_item.setToolTip(probe_text if not entry.reason else f"{probe_text}\n{entry.reason}")
            self.table.setItem(r, 1, probe_item)
            status_text = (
                self._i18n.tr("dialog.multi_flash.status.not_started")
                if selectable else entry.reason
            )
            detail_text = "" if selectable else self._i18n.tr(
                "dialog.multi_flash.detail.uid_unavailable"
            )
            status_item = QTableWidgetItem(status_text)
            status_item.setToolTip(status_text)
            self.table.setItem(r, 2, status_item)
            detail_item = QTableWidgetItem(detail_text)
            detail_item.setToolTip(detail_text)
            self.table.setItem(r, 3, detail_item)
        self.log_view.appendPlainText(self._i18n.tr(
            "dialog.multi_flash.log.detected", count=len(devs),
        ))
        bad = [e for e in entries if e.reason]
        if bad:
            self._bad_probe_count = len(bad)
            msg = self._i18n.tr(
                "dialog.multi_flash.warning.duplicate_uids", count=len(bad),
            )
            self._retranslate_warning()
            self.log_view.appendPlainText(msg)

    def _row_selectable(self, row: int) -> bool:
        item = self.table.item(row, 1)
        return bool(item is not None and item.data(Qt.UserRole + 1))

    def _set_row_status(self, row: int, status: str, detail: str) -> None:
        if row < 0 or row >= self.table.rowCount():
            return
        status_item = self.table.item(row, 2)
        detail_item = self.table.item(row, 3)
        if status_item is not None:
            status_item.setText(status)
            status_item.setToolTip(status)
        if detail_item is not None:
            detail_item.setText(detail)
            detail_item.setToolTip(detail)

    def _set_all_checked(self, on: bool) -> None:
        if self._busy:
            return
        for r in range(self.table.rowCount()):
            if not self._row_selectable(r):
                continue
            item = self.table.item(r, 0)
            if item is not None:
                item.setCheckState(Qt.Checked if on else Qt.Unchecked)

    def _firmware_range_error(self) -> str | None:
        if self.algo is None or self.firmware is None:
            return None
        segments = getattr(self.firmware, "segments", None)
        if not segments:
            return self._i18n.tr("dialog.multi_flash.error.no_segments")
        low = self.algo.start + self.delta
        high = low + self.algo.size
        if self.algo.size <= 0:
            return self._i18n.tr("dialog.multi_flash.error.invalid_flash_size")
        bad = [s for s in segments if s.address < low or s.end > high]
        if not bad:
            return None
        separator = self._i18n.tr("dialog.multi_flash.list_separator")
        spans = separator.join(
            f"0x{s.address:08X}~0x{s.end - 1:08X}" for s in bad[:4]
        )
        return self._i18n.tr(
            "dialog.multi_flash.error.firmware_out_of_range",
            low=low, high=high - 1, spans=spans,
        )

    def start_batch(self) -> None:
        if self._busy:
            QMessageBox.information(
                self,
                self._i18n.tr("dialog.multi_flash.msg.notice_title"),
                self._i18n.tr("dialog.multi_flash.msg.busy"),
            )
            return
        if self.algo is None or self.firmware is None or self.chip is None:
            QMessageBox.information(
                self,
                self._i18n.tr("dialog.multi_flash.msg.notice_title"),
                self._i18n.tr("dialog.multi_flash.msg.requirements"),
            )
            return
        error = self._firmware_range_error()
        if error is not None:
            QMessageBox.warning(
                self,
                self._i18n.tr("dialog.multi_flash.msg.firmware_range_title"),
                error,
            )
            return
        selected: list[tuple[int, str, str]] = []
        seen_uids: set[str] = set()
        for r in range(self.table.rowCount()):
            if not self._row_selectable(r):
                continue
            check = self.table.item(r, 0)
            if check is None or check.checkState() != Qt.Checked:
                continue
            item = self.table.item(r, 1)
            if item is None:
                continue
            uid = str(item.data(Qt.UserRole) or "")
            label = item.text()
            if not uid or uid in seen_uids:
                continue
            seen_uids.add(uid)
            selected.append((r, uid, label))
        if not selected:
            QMessageBox.information(
                self,
                self._i18n.tr("dialog.multi_flash.msg.notice_title"),
                self._i18n.tr("dialog.multi_flash.msg.no_probe_selected"),
            )
            return
        if QMessageBox.question(
            self,
            self._i18n.tr("dialog.multi_flash.msg.confirm_title"),
            self._i18n.tr("dialog.multi_flash.msg.confirm_flash"),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        self._busy = True
        self._set_batch_controls_enabled(False)
        for r, _uid, _label in selected:
            self._set_row_status(
                r, self._i18n.tr("dialog.multi_flash.status.queued"), "",
            )
        for r, uid, label in selected:
            w = ProbeFlashWorker(uid, label, self.chip, self.algo, self.firmware, self.delta,
                                 self.port, self.clock, auto_reset=self.auto_reset, row=r)
            w.log.connect(self.log_view.appendPlainText)
            w.done.connect(self._on_worker_done)
            w.finished.connect(self._on_worker_finished)
            self.workers.append(w)
            self._set_row_status(
                r, self._i18n.tr("dialog.multi_flash.status.flashing"), "",
            )
            w.start()

    def _on_worker_done(self, row: int, ok: bool, msg: str) -> None:
        status = self._i18n.tr(
            "dialog.multi_flash.status.success" if ok
            else "dialog.multi_flash.status.failed"
        )
        self._set_row_status(row, status, msg)
        label = ""
        item = self.table.item(row, 1) if 0 <= row < self.table.rowCount() else None
        if item is not None:
            label = item.text()
        prefix = f"[{label}] " if label else ""
        self.log_view.appendPlainText(self._i18n.tr(
            "dialog.multi_flash.log.result",
            prefix=prefix, status=status, message=msg,
        ))

    def _on_worker_finished(self) -> None:
        worker = self.sender()
        if isinstance(worker, ProbeFlashWorker):
            if worker in self.workers:
                self.workers.remove(worker)
            worker.deleteLater()
        else:
            self.workers = [w for w in self.workers if w.isRunning()]
        if not self.workers:
            self._busy = False
            self._set_batch_controls_enabled(True)
            self.log_view.appendPlainText(self._i18n.tr(
                "dialog.multi_flash.log.batch_finished"
            ))

    def _show_running_warning(self) -> None:
        QMessageBox.information(
            self,
            self._i18n.tr("dialog.multi_flash.msg.running_title"),
            self._i18n.tr("dialog.multi_flash.msg.running_close"),
        )

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._is_running():
            self._show_running_warning()
            event.ignore()
            return
        super().closeEvent(event)

    def _is_running(self) -> bool:
        return bool(self._busy or any(w.isRunning() for w in self.workers))

    def reject(self) -> None:
        if self._is_running():
            self._show_running_warning()
            return
        super().reject()

    def done(self, result: int) -> None:
        if self._is_running():
            self._show_running_warning()
            return
        super().done(result)
