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


class ProbeFlashWorker(QThread):
    log = Signal(str)
    done = Signal(str, bool, str)

    def __init__(self, probe_id: str, label: str, chip, algo: FlashAlgo, firmware: FirmwareImage,
                 delta: int, port: str, clock: int, auto_reset: bool = True):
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

    def run(self) -> None:
        from ..target import CortexMTarget
        from ..flash_runner import FlashProgrammer
        try:
            probe = CmsisDapProbe.open_first(self.probe_id or None)
            try:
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
            finally:
                try:
                    probe.disconnect()
                except Exception:  # noqa: BLE001
                    pass
                try:
                    probe.close()
                except Exception:  # noqa: BLE001
                    pass
            self.done.emit(self.probe_id, True, "成功")
        except Exception as exc:  # noqa: BLE001
            self.done.emit(self.probe_id, False, f"{type(exc).__name__}: {exc}")


class MultiFlashDialog(QDialog):
    def __init__(self, parent, chip, algo: FlashAlgo | None, firmware: FirmwareImage | None,
                 delta: int, port: str, clock: int, auto_reset: bool = True):
        super().__init__(parent)
        self.setWindowTitle("量产多路烧录")
        self.resize(860, 620)
        self.chip = chip
        self.algo = algo
        self.firmware = firmware
        self.delta = delta
        self.port = port
        self.clock = clock
        self.auto_reset = auto_reset
        self.workers: list[ProbeFlashWorker] = []
        self._build()
        self.refresh_probes()

    def _build(self) -> None:
        v = QVBoxLayout(self)
        info = f"芯片: {self.chip.model}" if self.chip else "芯片: 未选择"
        fw = f"固件段数: {len(self.firmware.segments)}" if self.firmware else "固件: 未打开"
        self.lbl_info = QLabel(f"{info}    {fw}    FLM: {self.algo.path.name if self.algo else '—'}")
        v.addWidget(self.lbl_info)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["选择", "探针", "状态", "详情"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        v.addWidget(self.table, 2)
        self.log_view = QPlainTextEdit()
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

    def refresh_probes(self) -> None:
        self.table.setRowCount(0)
        try:
            devs = CmsisDapProbe.list_devices()
        except Exception as exc:  # noqa: BLE001
            self.log_view.appendPlainText(f"枚举探针失败: {exc}")
            return
        for d in devs:
            name = d.product_name or d.vendor_name or "CMSIS-DAP"
            try:
                uid = str(d.get_unique_id())
            except Exception:  # noqa: BLE001
                uid = ""
            r = self.table.rowCount()
            self.table.insertRow(r)
            it = QTableWidgetItem("")
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.table.setItem(r, 0, it)
            probe_item = QTableWidgetItem(f"{name} [{uid}]")
            probe_item.setData(Qt.UserRole, uid)
            self.table.setItem(r, 1, probe_item)
            self.table.setItem(r, 2, QTableWidgetItem("未开始"))
            self.table.setItem(r, 3, QTableWidgetItem(""))
        self.log_view.appendPlainText(f"检测到 {len(devs)} 个探针。")

    def _set_all_checked(self, on: bool) -> None:
        for r in range(self.table.rowCount()):
            self.table.item(r, 0).setCheckState(Qt.Checked if on else Qt.Unchecked)

    def _row_for(self, probe_id: str) -> int | None:
        for r in range(self.table.rowCount()):
            if self.table.item(r, 1).data(Qt.UserRole) == probe_id:
                return r
        return None

    def start_batch(self) -> None:
        if self.algo is None or self.firmware is None or self.chip is None:
            QMessageBox.information(self, "提示", "需要先选择芯片、可用 FLM 并打开固件。")
            return
        if self.workers:
            QMessageBox.information(self, "提示", "批量烧录正在执行中。")
            return
        if QMessageBox.question(self, "确认", "确认对选中的多个探针并行执行擦除、编程、校验？目标 Flash 将被改写。") != QMessageBox.Yes:
            return
        selected = []
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).checkState() == Qt.Checked:
                selected.append((r, self.table.item(r, 1).data(Qt.UserRole), self.table.item(r, 1).text()))
        if not selected:
            QMessageBox.information(self, "提示", "未选中任何探针。")
            return
        for r, _uid, _label in selected:
            self.table.item(r, 2).setText("排队中")
        for r, uid, label in selected:
            w = ProbeFlashWorker(uid, label, self.chip, self.algo, self.firmware, self.delta,
                                 self.port, self.clock, auto_reset=self.auto_reset)
            w.log.connect(self.log_view.appendPlainText)
            w.done.connect(self._on_worker_done)
            self.workers.append(w)
            self.table.item(r, 2).setText("烧录中")
            w.start()

    def _on_worker_done(self, probe_id: str, ok: bool, msg: str) -> None:
        row = self._row_for(probe_id)
        if row is not None:
            self.table.item(row, 2).setText("成功" if ok else "失败")
            self.table.item(row, 3).setText(msg)
        self.log_view.appendPlainText(f"[{probe_id}] {'成功' if ok else '失败'}: {msg}")
        self.workers = [w for w in self.workers if w.isRunning()]
        if not self.workers:
            self.log_view.appendPlainText("批量烧录结束。")

    def closeEvent(self, event) -> None:  # noqa: N802
        running = [w for w in self.workers if w.isRunning()]
        if running:
            if QMessageBox.question(self, "确认退出", "仍有烧录任务在进行，确定退出？") != QMessageBox.Yes:
                event.ignore()
                return
        super().closeEvent(event)
