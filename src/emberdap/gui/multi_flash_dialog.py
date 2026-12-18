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
from .probe_utils import close_probe_safe, probe_entries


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
            self.log.emit(f"[{self.label}] 擦除 {len(needed)} 个扇区...")
            fp.erase_sectors(needed)
            chunks = self.firmware.page_chunks(self.algo.page_size)
            self.log.emit(f"[{self.label}] 编程 {len(chunks)} 页...")
            algo_chunks = [(addr - self.delta, data) for addr, data in chunks]
            fp.program_pages(algo_chunks)
            if not fp.verify_pages(algo_chunks):
                raise RuntimeError("校验失败")
            if self.auto_reset:
                t.reset()
                self.log.emit(f"[{self.label}] 已复位目标")
            else:
                self.log.emit(f"[{self.label}] 未自动复位目标")
            ok = True
            message = "成功"
        except Exception as exc:  # noqa: BLE001
            message = f"{type(exc).__name__}: {exc}"
        finally:
            close_probe_safe(probe)
        self.done.emit(self.row, ok, message)


class MultiFlashDialog(QDialog):
    def __init__(self, parent, chip, algo: FlashAlgo | None, firmware: FirmwareImage | None,
                 delta: int, port: str, clock: int, auto_reset: bool = True):
        super().__init__(parent)
        self.setWindowTitle("量产多路烧录")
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
        self._build()
        self.refresh_probes()

    def _build(self) -> None:
        v = QVBoxLayout(self)
        info = f"芯片: {self.chip.model}" if self.chip else "芯片: 未选择"
        fw = f"固件段数: {len(self.firmware.segments)}" if self.firmware else "固件: 未打开"
        self.lbl_info = QLabel(f"{info}    {fw}    FLM: {self.algo.path.name if self.algo else '—'}")
        v.addWidget(self.lbl_info)
        self.lbl_warning = QLabel()
        self.lbl_warning.setObjectName("warningLabel")
        self.lbl_warning.setWordWrap(True)
        self.lbl_warning.hide()
        v.addWidget(self.lbl_warning)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["选择", "探针", "状态", "详情"])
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
        self.btn_refresh = QPushButton("刷新探针")
        self.btn_refresh.clicked.connect(self.refresh_probes)
        self.btn_all = QPushButton("全选")
        self.btn_all.clicked.connect(lambda: self._set_all_checked(True))
        self.btn_none = QPushButton("全不选")
        self.btn_none.clicked.connect(lambda: self._set_all_checked(False))
        self.btn_start = QPushButton("开始批量烧录")
        self.btn_start.clicked.connect(self.start_batch)
        self.btn_close = QPushButton("关闭")
        self.btn_close.clicked.connect(self.close)
        row.addWidget(self.btn_refresh); row.addWidget(self.btn_all); row.addWidget(self.btn_none)
        row.addStretch(1)
        row.addWidget(self.btn_start); row.addWidget(self.btn_close)
        v.addLayout(row)

    def _set_batch_controls_enabled(self, enabled: bool) -> None:
        for btn in (self.btn_refresh, self.btn_all, self.btn_none,
                    self.btn_start, self.btn_close):
            btn.setEnabled(enabled)
        self.table.setEnabled(enabled)

    def refresh_probes(self) -> None:
        if self._busy:
            return
        self.table.setRowCount(0)
        self.lbl_warning.clear()
        self.lbl_warning.hide()
        try:
            devs = CmsisDapProbe.list_devices()
        except Exception as exc:  # noqa: BLE001
            self.log_view.appendPlainText(f"枚举探针失败: {exc}")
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
            check.setToolTip("选择该探针参与批量烧录" if selectable else entry.reason)
            self.table.setItem(r, 0, check)
            probe_text = entry.display_name
            if entry.reason:
                probe_text += f"（{entry.reason}）"
            probe_item = QTableWidgetItem(probe_text)
            probe_item.setData(Qt.UserRole, entry.uid)
            probe_item.setData(Qt.UserRole + 1, selectable)
            probe_item.setToolTip(probe_text if not entry.reason else f"{probe_text}\n{entry.reason}")
            self.table.setItem(r, 1, probe_item)
            status_text = "未开始" if selectable else entry.reason
            detail_text = "" if selectable else "UID 不可用或重复，禁止选择"
            status_item = QTableWidgetItem(status_text)
            status_item.setToolTip(status_text)
            self.table.setItem(r, 2, status_item)
            detail_item = QTableWidgetItem(detail_text)
            detail_item.setToolTip(detail_text)
            self.table.setItem(r, 3, detail_item)
        self.log_view.appendPlainText(f"检测到 {len(devs)} 个探针。")
        bad = [e for e in entries if e.reason]
        if bad:
            msg = f"{len(bad)} 个探针因 UID 不可用或重复被禁止选择。"
            self.lbl_warning.setText("⚠ " + msg)
            self.lbl_warning.show()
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
            return "固件没有可烧录的数据段。"
        low = self.algo.start + self.delta
        high = low + self.algo.size
        if self.algo.size <= 0:
            return "当前 FLM 未提供有效的 Flash 区域大小。"
        bad = [s for s in segments if s.address < low or s.end > high]
        if not bad:
            return None
        spans = "、".join(f"0x{s.address:08X}~0x{s.end - 1:08X}" for s in bad[:4])
        return f"固件数据段超出当前芯片 Flash 范围 0x{low:08X}~0x{high - 1:08X}：{spans}"

    def start_batch(self) -> None:
        if self._busy:
            QMessageBox.information(self, "提示", "批量烧录正在执行中。")
            return
        if self.algo is None or self.firmware is None or self.chip is None:
            QMessageBox.information(self, "提示", "需要先选择芯片、可用 FLM 并打开固件。")
            return
        error = self._firmware_range_error()
        if error is not None:
            QMessageBox.warning(self, "固件范围错误", error)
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
            QMessageBox.information(self, "提示", "未选中任何可用探针。")
            return
        if QMessageBox.question(
            self, "确认",
            "确认对选中的多个探针并行执行擦除、编程、校验？目标 Flash 将被改写且不可撤销。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        self._busy = True
        self._set_batch_controls_enabled(False)
        for r, _uid, _label in selected:
            self._set_row_status(r, "排队中", "")
        for r, uid, label in selected:
            w = ProbeFlashWorker(uid, label, self.chip, self.algo, self.firmware, self.delta,
                                 self.port, self.clock, auto_reset=self.auto_reset, row=r)
            w.log.connect(self.log_view.appendPlainText)
            w.done.connect(self._on_worker_done)
            w.finished.connect(self._on_worker_finished)
            self.workers.append(w)
            self._set_row_status(r, "烧录中", "")
            w.start()

    def _on_worker_done(self, row: int, ok: bool, msg: str) -> None:
        status = "成功" if ok else "失败"
        self._set_row_status(row, status, msg)
        label = ""
        item = self.table.item(row, 1) if 0 <= row < self.table.rowCount() else None
        if item is not None:
            label = item.text()
        prefix = f"[{label}] " if label else ""
        self.log_view.appendPlainText(f"{prefix}{status}: {msg}")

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
            self.log_view.appendPlainText("批量烧录结束。")

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._is_running():
            QMessageBox.information(
                self, "批量烧录进行中",
                "仍有烧录任务在进行，请等待任务完成后再关闭窗口。",
            )
            event.ignore()
            return
        super().closeEvent(event)

    def _is_running(self) -> bool:
        return bool(self._busy or any(w.isRunning() for w in self.workers))

    def reject(self) -> None:
        if self._is_running():
            QMessageBox.information(
                self, "批量烧录进行中",
                "仍有烧录任务在进行，请等待任务完成后再关闭窗口。",
            )
            return
        super().reject()

    def done(self, result: int) -> None:
        if self._is_running():
            QMessageBox.information(
                self, "批量烧录进行中",
                "仍有烧录任务在进行，请等待任务完成后再关闭窗口。",
            )
            return
        super().done(result)
