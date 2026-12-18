# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""GUI tests for multi-select and pack removal in SupportPacksDialog."""
from __future__ import annotations

import sys
import shutil
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "gui"))
from _common import fixture_home  # noqa: E402

sys.path.insert(0, str(ROOT / "src"))
from PySide6.QtCore import QItemSelection, QItemSelectionModel  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractItemView, QApplication, QMessageBox,
)

from emberdap.gui.support_packs_dialog import SupportPacksDialog  # noqa: E402

PACK_SPECS = [
    ("VendorA.Alpha_DFP.1.0.0.pack", "Alpha DFP", "VendorA", "1.0.0", 10, 2),
    ("VendorB.Beta_DFP.2.0.0.pack", "Beta DFP", "VendorB", "2.0.0", 20, 4),
    ("VendorC.Gamma_DFP.3.0.0.pack", "Gamma DFP", "VendorC", "3.0.0", 30, 6),
]


class _StubRegistry:
    def __init__(self) -> None:
        self.errors: list[tuple[Path, str]] = []


class _StubDatabase:
    def __init__(self, details: list[dict]) -> None:
        self._details = details
        self.registry = _StubRegistry()

    def profile_details(self) -> list[dict]:
        return list(self._details)

    def stats(self) -> dict:
        return {"models": 60, "vendors": 3, "series": 3}


class _StubManager:
    """Minimal SupportPackManager stand-in backed by a temporary directory."""

    def __init__(self, packs_dir: Path) -> None:
        self.packs_dir = Path(packs_dir)
        self.packs_dir.mkdir(parents=True, exist_ok=True)
        self.details: dict[str, dict] = {}
        self.removed: list[Path] = []
        self.failures: set[str] = set()

    def add_pack(self, filename: str, name: str, vendor: str, version: str,
                 device_count: int, supported_count: int) -> Path:
        path = self.packs_dir / Path(filename).stem
        path.mkdir(parents=True, exist_ok=True)
        (path / "manifest.json").write_text(
            '{"schema_version":1,"source_pack":"%s","name":"%s"}'
            % (filename, name),
            encoding="utf-8",
        )
        (path / "flm").mkdir(exist_ok=True)
        self.details[str(path)] = {
            "path": path,
            "name": name,
            "vendor": vendor,
            "version": version,
            "source_pack": filename,
            "device_count": device_count,
            "supported_count": supported_count,
        }
        return path

    def pack_files(self) -> list[Path]:
        return sorted(
            p for p in self.packs_dir.iterdir()
            if p.is_dir() and (p / "manifest.json").is_file()
        )

    def database(self) -> _StubDatabase:
        return _StubDatabase(list(self.details.values()))

    def remove_pack(self, path: Path) -> None:
        path = Path(path)
        self.removed.append(path)
        if path.name in self.failures:
            raise OSError(f"simulated failure: {path.name}")
        if path.parent.resolve() != self.packs_dir.resolve():
            raise ValueError("只能移除用户支持包目录中的精简支持包")
        if path.exists():
            if not (path / "manifest.json").is_file():
                raise ValueError("只能移除用户支持包目录中的精简支持包")
            shutil.rmtree(path)


def _select_rows(table, rows: list[int]) -> None:
    """Emulate Ctrl-click multi-selection using the selection model."""
    selection_model = table.selectionModel()
    model = table.model()
    selection_model.clearSelection()
    for row in rows:
        selection_model.select(
            model.index(row, 0),
            QItemSelectionModel.Select | QItemSelectionModel.Rows,
        )


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    with fixture_home(with_pack=False, isolate_qsettings=False) as home:
        manager = _StubManager(home / "packs")
        paths = [manager.add_pack(*spec) for spec in PACK_SPECS]

        dlg = SupportPacksDialog(None, manager=manager)
        dlg.show()
        app.processEvents()

        # Table layout: five columns, no path column, full path as tooltip.
        assert dlg.table.columnCount() == 5
        headers = [dlg.table.horizontalHeaderItem(c).text() for c in range(5)]
        assert headers == [
            "文件名", "支持包名称", "厂商", "版本", "总型号 / 支持型号",
        ], headers
        assert not any("路径" in h for h in headers)
        assert dlg.table.selectionMode() == QAbstractItemView.ExtendedSelection
        assert dlg.table.selectionBehavior() == QAbstractItemView.SelectRows
        assert dlg.table.rowCount() == 3
        assert dlg.table.item(0, 0).toolTip() == str(paths[0])
        assert dlg.table.item(0, 0).text() == PACK_SPECS[0][0]
        assert dlg.table.item(0, 4).text() == "10 / 2"
        assert not dlg.btn_remove.isEnabled()
        assert dlg._selected_paths() == []

        # With no selection remove_selected must do nothing and not ask.
        with patch.object(
            QMessageBox, "question",
            side_effect=AssertionError("unexpected confirmation dialog"),
        ):
            dlg.remove_selected()
        assert manager.removed == []
        assert not dlg.changed

        # Single row selection enables the remove button.
        dlg.table.selectRow(1)
        app.processEvents()
        assert dlg.btn_remove.isEnabled()
        assert dlg._selected_paths() == [paths[1]]
        assert not hasattr(dlg, "_selected_path")

        # Ctrl/Shift-style multi-row selection (rows ordered by index).
        _select_rows(dlg.table, [2, 0])
        app.processEvents()
        assert dlg._selected_paths() == [paths[0], paths[2]]
        assert dlg.btn_remove.isEnabled()

        # Range (Shift-style) selection covering all three rows.
        selection_model = dlg.table.selectionModel()
        model = dlg.table.model()
        selection_model.clearSelection()
        selection_model.select(
            QItemSelection(model.index(0, 0), model.index(2, 4)),
            QItemSelectionModel.Select | QItemSelectionModel.Rows,
        )
        app.processEvents()
        assert dlg._selected_paths() == paths
        assert dlg.btn_remove.isEnabled()

        # refresh() rebuilds rows, clears selection and disables the button.
        dlg.refresh()
        app.processEvents()
        assert dlg.table.rowCount() == 3
        assert dlg._selected_paths() == []
        assert not dlg.btn_remove.isEnabled()

        # Remove two selected packs: confirm lists both names, calls
        # remove_pack in row order, updates changed/table/button/status.
        _select_rows(dlg.table, [0, 2])
        app.processEvents()
        assert dlg._selected_paths() == [paths[0], paths[2]]
        questions: list[tuple] = []
        warnings: list[tuple] = []

        def fake_question(*args, **kwargs):
            questions.append(args)
            return QMessageBox.Yes

        def fake_warning(*args, **kwargs):
            warnings.append(args)
            return QMessageBox.Ok

        with patch.object(QMessageBox, "question", staticmethod(fake_question)), \
             patch.object(QMessageBox, "warning", staticmethod(fake_warning)):
            dlg.remove_selected()
        app.processEvents()
        assert manager.removed == [paths[0], paths[2]], manager.removed
        assert len(questions) == 1
        prompt = questions[0][2]
        assert paths[0].name in prompt and paths[2].name in prompt, prompt
        assert "2" in prompt, prompt
        assert warnings == []
        assert dlg.changed is True
        assert dlg.table.rowCount() == 1
        assert not paths[0].exists() and not paths[2].exists()
        assert paths[1].exists()
        assert dlg._selected_paths() == []
        assert not dlg.btn_remove.isEnabled()
        assert "已加载 1 个支持包" in dlg.status_label.text()

        # Cancelling the confirmation keeps selection and files unchanged.
        _select_rows(dlg.table, [0])
        app.processEvents()
        dlg.changed = False
        with patch.object(
            QMessageBox, "question",
            staticmethod(lambda *a, **k: QMessageBox.No),
        ):
            dlg.remove_selected()
        assert manager.removed == [paths[0], paths[2]]
        assert paths[1].exists()
        assert dlg.changed is False
        assert dlg.table.rowCount() == 1
        assert dlg._selected_paths() == [paths[1]]
        assert dlg.btn_remove.isEnabled()

        # Partial failure: successful removals still refresh, failures warn.
        recreated = manager.add_pack(*PACK_SPECS[0])
        assert recreated == paths[0]
        dlg.refresh()
        app.processEvents()
        assert dlg.table.rowCount() == 2
        assert not dlg.btn_remove.isEnabled()
        _select_rows(dlg.table, [0, 1])
        manager.removed.clear()
        manager.failures.add(paths[0].name)
        warnings = []
        with patch.object(
            QMessageBox, "question",
            staticmethod(lambda *a, **k: QMessageBox.Yes),
        ), patch.object(QMessageBox, "warning", staticmethod(fake_warning)):
            dlg.remove_selected()
        app.processEvents()
        assert manager.removed == [paths[0], paths[1]], manager.removed
        assert len(warnings) == 1
        assert paths[0].name in warnings[0][2], warnings[0]
        assert paths[0].exists()
        assert not paths[1].exists()
        assert dlg.changed is True
        assert dlg.table.rowCount() == 1
        assert not dlg.btn_remove.isEnabled()
        assert "已加载 1 个支持包" in dlg.status_label.text()

        dlg.close()
        app.processEvents()
        print("support packs remove test OK")
    print("SUPPORT PACKS REMOVE TEST OK")


if __name__ == "__main__":
    main()
