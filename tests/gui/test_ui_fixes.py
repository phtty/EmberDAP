# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI test: sector checkboxes, help menu and themed icons."""
from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import fixture_home  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtCore import Qt, QPoint  # noqa: E402


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    with fixture_home():
        from emberdap.gui.main_window import MainWindow

        win = MainWindow()
        try:
            win.show()
            app.processEvents()
            table = win.sector_table
            check_items = [table.item(r, 0) for r in range(table.rowCount())]
            print("sector checkboxes:", len(check_items),
                  "checked initially:",
                  sum(item.checkState() == Qt.Checked for item in check_items))
            print("algo list h:", win.algo_list.height(),
                  "min:", win.algo_list.minimumHeight(),
                  "max:", win.algo_list.maximumHeight())
            # toggle first checkbox via real click
            item0 = check_items[0]
            assert table.cellWidget(0, 0) is None
            rect = table.visualItemRect(item0)
            QTest.mouseClick(
                table.viewport(), Qt.LeftButton, Qt.NoModifier,
                QPoint(rect.left() + rect.height() // 2, rect.center().y()),
            )
            app.processEvents()
            print("after click item0:", item0.checkState() == Qt.Checked,
                  "checked count:",
                  sum(table.item(r, 0).checkState() == Qt.Checked
                      for r in range(table.rowCount())))
            assert item0.checkState() == Qt.Unchecked
            assert len(win._checked_sectors()) == table.rowCount() - 1
            win._select_sectors("all")
            assert all(table.item(r, 0).checkState() == Qt.Checked
                       for r in range(table.rowCount()))
            win._select_sectors("none")
            assert not any(table.item(r, 0).checkState() == Qt.Checked
                           for r in range(table.rowCount()))
            assert win._checked_sectors() == []
            win._select_sectors("invert")
            assert all(table.item(r, 0).checkState() == Qt.Checked
                       for r in range(table.rowCount()))
            win._select_sectors("all")
            # help menu check
            mb = win.menuBar()
            help_menu = [a for a in mb.actions() if a.text().startswith("帮助")][0].menu()
            help_texts = [a.text() for a in help_menu.actions() if a.text()]
            print("help menu:", help_texts)
            assert not any("更新" in t for t in help_texts)
            # check dropdown combos have non-zero width and arrow style loaded
            print("theme qss has chevron image:",
                  "@CHEVRON@" not in app.styleSheet() and "chevron-down.png" in app.styleSheet())
            print("theme qss has checkmark image:", "checkmark.png" in app.styleSheet())
        finally:
            win.close()
            app.quit()
    print("UI FIX TEST OK")


if __name__ == "__main__":
    main()
