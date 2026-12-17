# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors

from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ASSETS, FIXTURES, OUT, ROOT
import sys, pathlib
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from daplink_rewrite.gui.main_window import MainWindow
from daplink_rewrite.chips import ChipDatabase
app = QApplication(sys.argv)
app.setStyle("Fusion")
db = ChipDatabase(str(ASSETS))
for q in ("F407ZG", "STM32F407ZG", "F407VG", "STM32F407xG", "f407zg"):
    r = db.search_models(q, limit=10)
    print(q, "->", [(c.model) for c in r[:5]])
    assert any(c.model == "STM32F407xG" for c in r), q
win = MainWindow(str(ASSETS))
win._apply_theme(False)
win.show(); win.raise_(); win.activateWindow(); QTest.qWait(400)
win.search_edit.setText("F407ZG")
QTest.qWait(400)
print("default row text:", win.search_popup.currentItem().text() if win.search_popup.currentItem() else None)
assert win.search_popup.currentItem().text().startswith("STM32F407xG")
ev = OUT
app.primaryScreen().grabWindow(0).save(str(ev/"ui-emberdap-search-popup.png"))
# click a candidate via real mouse click
item = win.search_popup.item(win.search_popup.currentRow())
rect = win.search_popup.visualItemRect(item)
QTest.mouseClick(win.search_popup.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center())
QTest.qWait(400)
print("after click: popup visible", win.search_popup.isVisible(), "chip", win.chip.model if win.chip else None)
assert win.chip is not None and win.chip.model == "STM32F407xG"
assert not win.search_popup.isVisible()
print("search text:", win.search_edit.text())
win.close(); app.quit()
print("SEARCH POPUP UI TEST OK")
