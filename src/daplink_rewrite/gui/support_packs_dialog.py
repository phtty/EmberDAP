# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Chip support-pack management dialog (CMSIS-Pack import/remove)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ..support.pack_manager import SupportPackManager


class SupportPacksDialog(QDialog):
    """Import/remove user CMSIS-Packs and show supported device counts."""

    def __init__(self, parent, manager: SupportPackManager | None = None,
                 current_db=None):
        super().__init__(parent)
        self.setWindowTitle("芯片支持包管理")
        self.resize(860, 460)
        self.manager = manager or SupportPackManager()
        self.current_db = current_db
        self.changed = False

        v = QVBoxLayout(self)
        intro = QLabel(
            "支持导入芯片厂商提供的标准 CMSIS-Pack（*.pack）。\n"
            "当前内置选项字节适配：STM32F4 / STM32H7、AT32F455、GD32H7。\n"
            "其他型号会保留在支持包列表中但不会出现在可选器件中，"
            "可通过依赖注入注册新的 Adapter 与 Profile 扩展支持。"
        )
        intro.setWordWrap(True)
        v.addWidget(intro)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["文件名", "支持包名称", "厂商", "版本", "总型号 / 支持型号", "路径"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        v.addWidget(self.table, 1)

        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        v.addWidget(self.status_label)

        row = QHBoxLayout()
        self.btn_import = QPushButton("导入支持包(.pack)...")
        self.btn_import.clicked.connect(self.import_packs)
        self.btn_remove = QPushButton("移除选中")
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_open = QPushButton("打开支持包目录")
        self.btn_open.clicked.connect(self.open_packs_dir)
        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_close = QPushButton("关闭")
        self.btn_close.clicked.connect(self.accept)
        row.addWidget(self.btn_import)
        row.addWidget(self.btn_remove)
        row.addWidget(self.btn_open)
        row.addWidget(self.btn_refresh)
        row.addStretch(1)
        row.addWidget(self.btn_close)
        v.addLayout(row)
        self.refresh()

    def refresh(self) -> None:
        files = self.manager.pack_files()
        db = self.manager.database()
        details = {str(d["path"]): d for d in db.profile_details()}
        rows: list[tuple[Path, dict | None]] = []
        for p in files:
            rows.append((p, details.get(str(p))))
        self.table.setRowCount(len(rows))
        for r, (path, info) in enumerate(rows):
            name = info["name"] if info else path.stem
            vendor = info["vendor"] if info else "-"
            version = info["version"] if info else "-"
            total = str(info["device_count"]) if info else "-"
            supported = str(info["supported_count"]) if info else "0"
            vals = [path.name, name, vendor, version, f"{total} / {supported}", str(path)]
            for c, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c == 0:
                    item.setData(Qt.UserRole, str(path))
                if c == 5:
                    item.setToolTip(txt)
                self.table.setItem(r, c, item)
        if not rows:
            self.status_label.setText(
                f"尚未导入芯片支持包。请点击“导入支持包(.pack)...”选择 CMSIS-Pack 文件；"
                f"支持包保存在：{self.manager.packs_dir}"
            )
        else:
            stats = db.stats()
            errors = [f"{Path(p).name}: {e}" for p, e in db.registry.errors]
            msg = (
                f"已加载 {len(rows)} 个支持包，可选器件 {stats['models']} 个"
                f"（{stats['vendors']} 个厂商 / {stats['series']} 个系列）。"
            )
            if errors:
                msg += " 解析失败：" + "; ".join(errors[:3])
            self.status_label.setText(msg)
        has_sel = self.table.currentRow() >= 0
        self.btn_remove.setEnabled(has_sel and bool(rows))

    def _selected_path(self) -> Path | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        if item is None:
            return None
        value = item.data(Qt.UserRole)
        return Path(value) if value else None

    def import_packs(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择 CMSIS-Pack 支持包", str(Path.home()),
            "CMSIS-Pack (*.pack);;所有文件 (*)",
        )
        if not paths:
            return
        imported: list[Path] = []
        errors: list[str] = []
        for raw in paths:
            src = Path(raw)
            try:
                imported.append(self.manager.import_pack(src))
            except Exception as exc:
                errors.append(f"{src.name}: {exc}")
        if errors:
            QMessageBox.warning(self, "导入失败", "\n".join(errors))
        if imported:
            db = self.manager.database()
            supported = db.stats()["models"]
            if supported == 0:
                # Remove packs that produced no supported device/profile match.
                for p in imported:
                    try:
                        self.manager.remove_pack(p)
                    except Exception:
                        pass
                QMessageBox.warning(
                    self, "不支持的支持包",
                    "已导入的 .pack 中没有可匹配当前内置 Profile/Adapter 的器件，"
                    "请确认文件是否正确，或等待添加对应芯片系列的适配器。",
                )
            else:
                self.changed = True
        self.refresh()

    def remove_selected(self) -> None:
        path = self._selected_path()
        if path is None:
            return
        if QMessageBox.question(
            self, "移除支持包", f"从用户目录移除支持包？\n{path.name}",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        try:
            self.manager.remove_pack(path)
            self.changed = True
            self.refresh()
        except Exception as exc:
            QMessageBox.warning(self, "移除失败", str(exc))

    def open_packs_dir(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.manager.packs_dir)))
