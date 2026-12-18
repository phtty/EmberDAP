# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI test: real continuous keyboard typing in the search box."""
from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import fixture_home  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    with fixture_home():
        from emberdap.gui.main_window import MainWindow

        win = MainWindow()
        try:
            win._apply_theme(False)
            win.show()
            win.raise_()
            win.activateWindow()
            QTest.qWait(400)
            win.search_edit.setFocus()
            QTest.qWait(100)
            QTest.keyClicks(win.search_edit, "F407ZG")
            QTest.qWait(500)
            print("typed text:", repr(win.search_edit.text()))
            print("popup visible:", win.search_popup.isVisible(),
                  "count", win.search_popup.count(),
                  "current", win.search_popup.currentItem().text()
                  if win.search_popup.currentItem() else None)
            assert win.search_edit.text() == "F407ZG", "typing interrupted!"
            assert win.search_popup.isVisible()
            assert any(win.search_popup.item(i).text().startswith("STM32F407xG")
                       for i in range(win.search_popup.count()))
            # continue editing: backspace + G
            QTest.keyClick(win.search_edit, Qt.Key_Backspace)
            QTest.keyClicks(win.search_edit, "G")
            QTest.qWait(300)
            print("after backspace+G:", repr(win.search_edit.text()))
            assert win.search_edit.text() == "F407ZG"
            # keyboard down/up and enter
            QTest.keyClick(win.search_edit, Qt.Key_Up)
            QTest.qWait(100)
            for i in range(win.search_popup.count()):
                if win.search_popup.item(i).text().startswith("STM32F407xG"):
                    win.search_popup.setCurrentRow(i)
                    break
            QTest.keyClick(win.search_edit, Qt.Key_Return)
            QTest.qWait(300)
            print("after Enter: chip", win.chip.model if win.chip else None,
                  "popup", win.search_popup.isVisible(), "text", win.search_edit.text())
            assert win.chip is not None and win.chip.model == "STM32F407xG"
            assert not win.search_popup.isVisible()
            # test actual mouse click selection again
            win.search_edit.clear()
            QTest.qWait(100)
            QTest.keyClicks(win.search_edit, "F407ZG")
            QTest.qWait(400)
            item = win.search_popup.currentItem()
            rect = win.search_popup.visualItemRect(item)
            QTest.mouseClick(win.search_popup.viewport(), Qt.LeftButton,
                             Qt.NoModifier, rect.center())
            QTest.qWait(400)
            print("after click: popup", win.search_popup.isVisible(),
                  "chip", win.chip.model if win.chip else None,
                  "text", win.search_edit.text())
            assert win.chip is not None and win.chip.model == "STM32F407xG"
            assert not win.search_popup.isVisible()
            # click outside should hide popup
            win.search_edit.clear()
            QTest.keyClicks(win.search_edit, "F407")
            QTest.qWait(300)
            assert win.search_popup.isVisible()
            QTest.mouseClick(win.log_view, Qt.LeftButton)
            QTest.qWait(300)
            print("after outside click popup visible:", win.search_popup.isVisible())
            assert not win.search_popup.isVisible()
        finally:
            win.close()
            app.quit()
    print("SEARCH TYPING TEST OK")


if __name__ == "__main__":
    main()
