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
from .translations import WidgetTranslations


class SupportPacksDialog(QDialog):
    """Import/remove CMSIS-Packs in the support-pack directory and show device counts."""

    def __init__(self, parent, manager: SupportPackManager | None = None):
        super().__init__(parent)
        self._i18n = WidgetTranslations(self)
        self._i18n.bind_window_title(self, "dialog.support_packs.title")
        self.resize(860, 460)
        self.manager = manager or SupportPackManager()
        self.changed = False
        self._busy = False

        v = QVBoxLayout(self)
        intro = QLabel()
        self._i18n.bind_text(intro, "dialog.support_packs.intro")
        intro.setWordWrap(True)
        v.addWidget(intro)

        self.table = QTableWidget(0, 5)
        self._i18n.bind_call(self._retranslate_headers)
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
        self.btn_import = QPushButton()
        self._i18n.bind_text(self.btn_import, "dialog.support_packs.btn.import")
        self.btn_import.clicked.connect(self.import_packs)
        self.btn_import_dir = QPushButton()
        self._i18n.bind_text(self.btn_import_dir, "dialog.support_packs.btn.import_dir")
        self.btn_import_dir.clicked.connect(self.import_directory)
        self.btn_remove = QPushButton()
        self._i18n.bind_text(self.btn_remove, "dialog.support_packs.btn.remove")
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_remove.setEnabled(False)
        self.table.itemSelectionChanged.connect(self._update_remove_button)
        self.btn_open = QPushButton()
        self._i18n.bind_text(self.btn_open, "dialog.support_packs.btn.open_dir")
        self.btn_open.clicked.connect(self.open_packs_dir)
        self.btn_open.setToolTip(str(self.manager.packs_dir))
        self.btn_refresh = QPushButton()
        self._i18n.bind_text(self.btn_refresh, "dialog.support_packs.btn.refresh")
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_close = QPushButton()
        self._i18n.bind_text(self.btn_close, "dialog.support_packs.btn.close")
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

    def _retranslate_headers(self) -> None:
        self.table.setHorizontalHeaderLabels([
            self._i18n.tr("dialog.support_packs.col.file_name"),
            self._i18n.tr("dialog.support_packs.col.pack_name"),
            self._i18n.tr("dialog.support_packs.col.vendor"),
            self._i18n.tr("dialog.support_packs.col.version"),
            self._i18n.tr("dialog.support_packs.col.models"),
        ])

    def refresh(self) -> None:
        if self._busy:
            return
        with self._busy_guard(self._i18n.tr("dialog.support_packs.status.loading")):
            self._refresh_contents()

    def _refresh_contents(self) -> None:
        self.table.clearSelection()
        self.table.setCurrentIndex(QModelIndex())
        try:
            files = self.manager.pack_files()
        except Exception as exc:  # noqa: BLE001
            self.table.setRowCount(0)
            self.status_label.setText(self._i18n.tr(
                "dialog.support_packs.status.read_dir_failed",
                error_type=type(exc).__name__, error=exc,
            ))
            self._update_remove_button()
            return
        try:
            db = self.manager.database()
            details = {str(d["path"]): d for d in db.profile_details()}
            stats = db.stats()
            errors = [f"{Path(p).name}: {e}" for p, e in db.registry.errors]
        except Exception as exc:  # noqa: BLE001
            self.table.setRowCount(0)
            self.status_label.setText(self._i18n.tr(
                "dialog.support_packs.status.load_failed",
                error_type=type(exc).__name__, error=exc,
            ))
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
            self.status_label.setText(self._i18n.tr(
                "dialog.support_packs.status.empty", packs_dir=self.manager.packs_dir,
            ))
        else:
            if errors:
                msg = self._i18n.tr(
                    "dialog.support_packs.status.loaded_with_errors",
                    count=len(rows),
                    models=stats["models"],
                    vendors=stats["vendors"],
                    series=stats["series"],
                    errors="; ".join(errors[:3]),
                )
            else:
                msg = self._i18n.tr(
                    "dialog.support_packs.status.loaded",
                    count=len(rows),
                    models=stats["models"],
                    vendors=stats["vendors"],
                    series=stats["series"],
                )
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
            self,
            self._i18n.tr("dialog.support_packs.file_dialog.open_title"),
            str(Path.home()),
            self._i18n.tr("dialog.support_packs.file_dialog.filter"),
        )
        if not paths:
            return
        self._import_paths([Path(p) for p in paths])

    def import_directory(self) -> None:
        if self._busy:
            return
        directory = QFileDialog.getExistingDirectory(
            self,
            self._i18n.tr("dialog.support_packs.file_dialog.dir_title"),
            str(Path.home()),
        )
        if not directory:
            return
        try:
            paths = sorted(
                path
                for path in Path(directory).iterdir()
                if path.is_file() and path.suffix.lower() == ".pack"
            )
        except OSError:
            paths = []
        if not paths:
            QMessageBox.information(
                self,
                self._i18n.tr("dialog.support_packs.msg.notice_title"),
                self._i18n.tr("dialog.support_packs.msg.no_pack_files"),
            )
            return
        self._import_paths(paths)

    def _import_paths(self, paths: list[Path]) -> None:
        if self._busy:
            return
        with self._busy_guard(self._i18n.tr("dialog.support_packs.status.importing")):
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
            QMessageBox.warning(
                self,
                self._i18n.tr("dialog.support_packs.msg.import_failed_title"),
                "\n".join(errors),
            )
        if imported:
            try:
                db = self.manager.database()
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(
                    self,
                    self._i18n.tr("dialog.support_packs.msg.load_failed_title"),
                    f"{type(exc).__name__}: {exc}",
                )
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
                names = "\n".join(p.name for p in bad_imported)
                if cleanup_errors:
                    detail = self._i18n.tr(
                        "dialog.support_packs.msg.invalid_removed_cleanup_failed",
                        names=names,
                        cleanup_errors="\n".join(cleanup_errors),
                    )
                else:
                    detail = self._i18n.tr(
                        "dialog.support_packs.msg.invalid_removed", names=names,
                    )
                QMessageBox.warning(
                    self,
                    self._i18n.tr("dialog.support_packs.msg.parse_failed_title"),
                    detail,
                )
            if good_imported:
                self.changed = True
                if db.stats()["models"] == 0:
                    QMessageBox.information(
                        self,
                        self._i18n.tr("dialog.support_packs.msg.imported_no_models_title"),
                        self._i18n.tr("dialog.support_packs.msg.imported_no_models"),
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
            prompt = self._i18n.tr(
                "dialog.support_packs.msg.remove_confirm_multiple",
                count=len(paths), names=names,
            )
        else:
            prompt = self._i18n.tr(
                "dialog.support_packs.msg.remove_confirm_single", names=names,
            )
        if QMessageBox.question(
            self, self._i18n.tr("dialog.support_packs.msg.remove_title"), prompt,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        with self._busy_guard(self._i18n.tr("dialog.support_packs.status.removing")):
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
                    self,
                    self._i18n.tr("dialog.support_packs.msg.remove_failed_title"),
                    self._i18n.tr(
                        "dialog.support_packs.msg.remove_failed",
                        failures="\n".join(failures),
                    ),
                )
            if removed:
                self.changed = True
            self._refresh_contents()

    def open_packs_dir(self) -> None:
        if self._busy:
            return
        packs_dir = Path(self.manager.packs_dir)
        packs_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(packs_dir)))
