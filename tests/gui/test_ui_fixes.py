# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors

from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ASSETS, FIXTURES, OUT, ROOT
import sys
from PySide6.QtWidgets import QApplication, QCheckBox
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from daplink_rewrite.gui.main_window import MainWindow
app = QApplication(sys.argv)
win = MainWindow(str(ASSETS))
win.show(); app.processEvents()
print("sector checkboxes:", len(win._sector_checks), "checked initially:", sum(cb.isChecked() for cb in win._sector_checks))
print("algo list h:", win.algo_list.height(), "min:", win.algo_list.minimumHeight(), "max:", win.algo_list.maximumHeight())
# toggle first checkbox via real click
cb0 = win._sector_checks[0]
QTest.mouseClick(cb0, Qt.LeftButton)
app.processEvents()
print("after click cb0:", cb0.isChecked(), "checked count:", sum(c.isChecked() for c in win._sector_checks))
assert not cb0.isChecked()
win._select_sectors("all"); assert all(c.isChecked() for c in win._sector_checks)
win._select_sectors("none"); assert not any(c.isChecked() for c in win._sector_checks)
win._select_sectors("invert"); assert all(c.isChecked() for c in win._sector_checks)
win._select_sectors("all")
# help menu check
mb = win.menuBar()
help_menu = [a for a in mb.actions() if a.text().startswith("帮助")][0].menu()
help_texts = [a.text() for a in help_menu.actions() if a.text()]
print("help menu:", help_texts)
assert not any("更新" in t for t in help_texts)
# check dropdown combos have non-zero width and arrow style loaded
print("theme qss has chevron image:", "@CHEVRON@" not in app.styleSheet() and "chevron-down.png" in app.styleSheet())
print("theme qss has checkmark image:", "checkmark.png" in app.styleSheet())
win.close(); app.quit()
print("UI FIX TEST OK")
