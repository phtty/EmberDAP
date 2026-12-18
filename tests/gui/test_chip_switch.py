# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI test: chip switching refreshes once and sector rows are lightweight."""
from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import fixture_home  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    with fixture_home():
        from emberdap.gui.main_window import MainWindow
        from emberdap.support.chip_catalog import _model_rank

        # Wildcard matching semantics stay unchanged after the fast-path split.
        assert _model_rank("STM32F407xG", "F407ZG") > 700
        assert _model_rank("STM32F407xG", "STM32F407xG") == 1000
        assert _model_rank("STM32F407xG", "f407") > 700
        assert _model_rank("GD32F205RC", "GD32F205RC") == 1000
        assert _model_rank("GD32F205RC", "H743") == 0

        win = MainWindow()
        try:
            chips = win.db.devices()
            assert len(chips) >= 2
            model_changed_calls: list[str] = []
            populate_calls: list[int] = []
            orig_model_changed = win._on_model_changed
            orig_populate = win._populate_flash_map

            def counted_model_changed() -> None:
                model_changed_calls.append(
                    win.model_combo.currentText()
                )
                orig_model_changed()

            def counted_populate() -> None:
                populate_calls.append(win.sector_table.rowCount())
                orig_populate()

            win._on_model_changed = counted_model_changed
            win._populate_flash_map = counted_populate

            for chip in reversed(chips):
                model_changed_calls.clear()
                populate_calls.clear()
                win._select_search_chip(chip)
                assert model_changed_calls == [chip.model], (
                    chip.model, model_changed_calls
                )
                assert len(populate_calls) == 1, populate_calls
                assert win.chip is not None and win.chip.model == chip.model
                assert win.vendor_combo.currentText() == chip.vendor
                assert win.series_combo.currentText() == chip.series
                assert win.model_combo.currentText() == chip.model

            # Sector rows are checkable QTableWidgetItems, not per-row QWidgets.
            table = win.sector_table
            assert table.rowCount() > 0
            assert table.cellWidget(0, 0) is None
            for r in range(table.rowCount()):
                item = table.item(r, 0)
                assert item is not None
                assert item.flags() & Qt.ItemIsUserCheckable
                assert item.checkState() == Qt.Checked
            assert len(win._checked_sectors()) == table.rowCount()
            win._select_sectors("none")
            assert win._checked_sectors() == []
            win._select_sectors("invert")
            assert len(win._checked_sectors()) == table.rowCount()
            win._select_sectors("invert")
            assert win._checked_sectors() == []
            win._select_sectors("all")
            assert len(win._checked_sectors()) == table.rowCount()
        finally:
            win.close()
            app.quit()
    print("CHIP SWITCH TEST OK")


if __name__ == "__main__":
    main()
