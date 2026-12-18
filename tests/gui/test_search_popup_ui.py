# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI test: wildcard chip search and popup selection."""
from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ensure_ui_evidence_dir, fixture_home  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    with fixture_home():
        from emberdap.gui.main_window import MainWindow
        from emberdap.support.chip_catalog import PackChipDatabase

        win = MainWindow()
        try:
            db = win.db
            assert isinstance(db, PackChipDatabase), type(db)
            for q in ("F407ZG", "STM32F407ZG", "F407VG", "STM32F407xG", "f407zg"):
                results = db.search_models(q, limit=10)
                print(q, "->", [(c.model) for c in results[:5]])
                assert any(c.model == "STM32F407xG" for c in results), q
            win._apply_theme(False)
            win.show()
            win.raise_()
            win.activateWindow()
            QTest.qWait(400)
            win.search_edit.setText("F407ZG")
            QTest.qWait(400)
            current = win.search_popup.currentItem()
            print("default row text:", current.text() if current else None)
            assert current is not None
            assert current.text().startswith("STM32F407xG")
            ev = ensure_ui_evidence_dir()
            # Grab only the popup window, not the whole desktop.
            win.search_popup.grab().save(str(ev / "ui-emberdap-search-popup.png"))
            # click a candidate via real mouse click
            item = win.search_popup.item(win.search_popup.currentRow())
            rect = win.search_popup.visualItemRect(item)
            QTest.mouseClick(win.search_popup.viewport(), Qt.LeftButton,
                             Qt.NoModifier, rect.center())
            QTest.qWait(400)
            print("after click: popup visible", win.search_popup.isVisible(),
                  "chip", win.chip.model if win.chip else None)
            assert win.chip is not None and win.chip.model == "STM32F407xG"
            assert not win.search_popup.isVisible()
            print("search text:", win.search_edit.text())
        finally:
            win.close()
            app.quit()
    print("SEARCH POPUP UI TEST OK")


if __name__ == "__main__":
    main()
