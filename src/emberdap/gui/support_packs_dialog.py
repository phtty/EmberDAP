# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Chip support-pack management dialog (CMSIS-Pack import/remove)."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import QModelIndex, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QFileDialog, QHBoxLayout,
    QHeaderView, QLabel, QMessageBox, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from ..support.pack_manager import SupportPackManager


class SupportPacksDialog(QDialog):
    """Import/remove user CMSIS-Packs and show supported device counts."""

    def __init__(self, parent, manager: SupportPackManager | None = None):
        super().__init__(parent)
        self.setWindowTitle("芯片支持包管理")
        self.resize(860, 460)
        self.manager = manager or SupportPackManager()
        self.changed = False
        self._busy = False

        v = QVBoxLayout(self)
        intro = QLabel(
            "支持导入芯片厂商提供的标准 CMSIS-Pack（*.pack）。\n"
            "导入时仅提取器件/算法元数据与被引用的 FLM 算法文件，以精简格式保存"
            "（不保留原始 .pack 副本）。\n"
            "只有匹配当前已注册 Profile/Adapter 的型号会出现在可选器件中；\n"
            "其他型号会保留在支持包列表中但不会出现在可选器件中，"
            "可通过依赖注入注册新的 Adapter 与 Profile 扩展支持。"
        )
        intro.setWordWrap(True)
        v.addWidget(intro)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["文件名", "支持包名称", "厂商", "版本", "总型号 / 支持型号"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        v.addWidget(self.table, 1)

        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        v.addWidget(self.status_label)

        row = QHBoxLayout()
        self.btn_import = QPushButton("导入支持包(.pack)...")
        self.btn_import.clicked.connect(self.import_packs)
        self.btn_import_dir = QPushButton("导入目录...")
        self.btn_import_dir.clicked.connect(self.import_directory)
        self.btn_remove = QPushButton("移除选中")
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_remove.setEnabled(False)
        self.table.itemSelectionChanged.connect(self._update_remove_button)
        self.btn_open = QPushButton("打开支持包目录")
        self.btn_open.clicked.connect(self.open_packs_dir)
        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_close = QPushButton("关闭")
        self.btn_close.clicked.connect(self.accept)
        row.addWidget(self.btn_import)
        row.addWidget(self.btn_import_dir)
        row.addWidget(self.btn_remove)
        row.addWidget(self.btn_open)
        row.addWidget(self.btn_refresh)
        row.addStretch(1)
        row.addWidget(self.btn_close)
        v.addLayout(row)
        self.refresh()

    def refresh(self) -> None:
        if self._busy:
            return
        with self._busy_guard("正在加载支持包..."):
            self._refresh_contents()

    def _refresh_contents(self) -> None:
        self.table.clearSelection()
        self.table.setCurrentIndex(QModelIndex())
        try:
            files = self.manager.pack_files()
        except Exception as exc:  # noqa: BLE001
            self.table.setRowCount(0)
            self.status_label.setText(f"读取支持包目录失败: {type(exc).__name__}: {exc}")
            self._update_remove_button()
            return
        try:
            db = self.manager.database()
            details = {str(d["path"]): d for d in db.profile_details()}
            stats = db.stats()
            errors = [f"{Path(p).name}: {e}" for p, e in db.registry.errors]
        except Exception as exc:  # noqa: BLE001
            self.table.setRowCount(0)
            self.status_label.setText(f"加载支持包失败: {type(exc).__name__}: {exc}")
            self._update_remove_button()
            return
        rows: list[tuple[Path, dict | None]] = []
        for p in files:
            rows.append((p, details.get(str(p))))
        self.table.setRowCount(len(rows))
        for r, (path, info) in enumerate(rows):
            source_pack = (info.get("source_pack") if info else "") or ""
            display_name = source_pack or path.name
            name = info["name"] if info else path.stem
            vendor = info["vendor"] if info else "-"
            version = info["version"] if info else "-"
            total = str(info["device_count"]) if info else "-"
            supported = str(info["supported_count"]) if info else "0"
            vals = [display_name, name, vendor, version, f"{total} / {supported}"]
            for c, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                if c == 0:
                    item.setData(Qt.UserRole, str(path))
                    item.setToolTip(str(path))
                else:
                    item.setToolTip(txt)
                self.table.setItem(r, c, item)
        if not rows:
            self.status_label.setText(
                f"尚未导入芯片支持包。请点击“导入支持包(.pack)...”选择 CMSIS-Pack 文件；"
                f"精简支持包保存在：{self.manager.packs_dir}"
            )
        else:
            msg = (
                f"已加载 {len(rows)} 个支持包（精简存储），可选器件 {stats['models']} 个"
                f"（{stats['vendors']} 个厂商 / {stats['series']} 个系列）。"
            )
            if errors:
                msg += " 解析失败：" + "; ".join(errors[:3])
            self.status_label.setText(msg)
        self._update_remove_button()

    def _selected_paths(self) -> list[Path]:
        """Return selected pack paths deduplicated and ordered by table row."""
        model = self.table.selectionModel()
        if model is None:
            return []
        rows = sorted({idx.row() for idx in model.selectedIndexes()})
        paths: list[Path] = []
        seen: set[str] = set()
        for row in rows:
            item = self.table.item(row, 0)
            if item is None:
                continue
            value = item.data(Qt.UserRole)
            if not value:
                continue
            key = str(value)
            if key in seen:
                continue
            seen.add(key)
            paths.append(Path(key))
        return paths

    def _update_remove_button(self) -> None:
        self.btn_remove.setEnabled(not self._busy and bool(self._selected_paths()))

    def _update_buttons(self) -> None:
        self.btn_import.setEnabled(not self._busy)
        self.btn_import_dir.setEnabled(not self._busy)
        self.btn_open.setEnabled(not self._busy)
        self.btn_refresh.setEnabled(not self._busy)
        self.btn_close.setEnabled(not self._busy)
        self._update_remove_button()

    @contextmanager
    def _busy_guard(self, status_text: str | None = None):
        self._busy = True
        if status_text:
            self.status_label.setText(status_text)
            if self.isVisible():
                QApplication.processEvents()
        app = QApplication.instance()
        if app is not None:
            QApplication.setOverrideCursor(Qt.WaitCursor)
        self._update_buttons()
        try:
            yield
        finally:
            if app is not None:
                QApplication.restoreOverrideCursor()
            self._busy = False
            self._update_buttons()

    def import_packs(self) -> None:
        if self._busy:
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择 CMSIS-Pack 支持包", str(Path.home()),
            "CMSIS-Pack (*.pack);;所有文件 (*)",
        )
        if not paths:
            return
        self._import_paths([Path(p) for p in paths])

    def import_directory(self) -> None:
        if self._busy:
            return
        directory = QFileDialog.getExistingDirectory(
            self, "选择包含 .pack 支持包的目录", str(Path.home()),
        )
        if not directory:
            return
        paths = sorted(Path(directory).glob("*.pack"))
        if not paths:
            QMessageBox.information(self, "提示", "该目录下没有找到 *.pack 文件。")
            return
        self._import_paths(paths)

    def _import_paths(self, paths: list[Path]) -> None:
        if self._busy:
            return
        with self._busy_guard("正在导入支持包..."):
            self._do_import_paths(paths)

    def _do_import_paths(self, paths: list[Path]) -> None:
        imported: list[Path] = []
        errors: list[str] = []
        for src in paths:
            try:
                imported.append(self.manager.import_pack(src))
            except Exception as exc:
                errors.append(f"{src.name}: {exc}")
        if errors:
            QMessageBox.warning(self, "导入失败", "\n".join(errors))
        if imported:
            try:
                db = self.manager.database()
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "加载失败", f"{type(exc).__name__}: {exc}")
                self._refresh_contents()
                return
            # Only discard files that failed to parse as CMSIS-Packs.  Valid
            # packs with no matching Profile/Adapter are kept so users can
            # verify parsing and later add adapters/profiles without re-import.
            bad_paths = {Path(p).resolve() for p, _err in db.registry.errors}
            good_imported = [p for p in imported if p.resolve() not in bad_paths]
            bad_imported = [p for p in imported if p.resolve() in bad_paths]
            cleanup_errors: list[str] = []
            for p in bad_imported:
                try:
                    self.manager.remove_pack(p)
                except Exception as exc:  # noqa: BLE001
                    cleanup_errors.append(f"{p.name}: {exc}")
            if bad_imported:
                detail = "以下文件不是有效的 CMSIS-Pack，已移除：\n" + \
                    "\n".join(p.name for p in bad_imported)
                if cleanup_errors:
                    detail += "\n\n以下无效文件移除失败：\n" + "\n".join(cleanup_errors)
                QMessageBox.warning(
                    self, "部分支持包解析失败",
                    detail,
                )
            if good_imported:
                self.changed = True
                if db.stats()["models"] == 0:
                    QMessageBox.information(
                        self, "已导入（暂无适配型号）",
                        "支持包已保存并可被解析，但其中没有匹配当前内置 Profile/Adapter 的型号。\n"
                        "当前可选器件仍受已注册适配器范围限制；后续添加对应 Adapter/Profile 即可直接使用。",
                    )
        self._refresh_contents()

    def remove_selected(self) -> None:
        if self._busy:
            return
        paths = self._selected_paths()
        if not paths:
            return
        names = "\n".join(p.name for p in paths)
        if len(paths) > 1:
            prompt = f"从用户目录移除以下 {len(paths)} 个支持包？\n{names}"
        else:
            prompt = f"从用户目录移除支持包？\n{names}"
        if QMessageBox.question(
            self, "移除支持包", prompt,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        with self._busy_guard("正在移除支持包..."):
            removed: list[Path] = []
            failures: list[str] = []
            for path in paths:
                try:
                    self.manager.remove_pack(path)
                    removed.append(path)
                except Exception as exc:  # noqa: BLE001
                    failures.append(f"{path.name}: {exc}")
            if failures:
                QMessageBox.warning(
                    self, "移除失败",
                    "以下支持包移除失败：\n" + "\n".join(failures),
                )
            if removed:
                self.changed = True
            self._refresh_contents()

    def open_packs_dir(self) -> None:
        if self._busy:
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.manager.packs_dir)))
