# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors

from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ASSETS, FIXTURES, OUT, ROOT
import sys, pathlib
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from daplink_rewrite.gui.main_window import MainWindow
app = QApplication(sys.argv)
app.setStyle("Fusion")
win = MainWindow(str(ASSETS))
win.show(); win.raise_(); win.activateWindow(); QTest.qWait(400)
ev = OUT
for name in ("speed_combo", "vendor_combo"):
    cb = getattr(win, name)
    QTest.mouseClick(cb, Qt.LeftButton, Qt.NoModifier, QPoint(cb.width() - 8, cb.height() // 2))
    QTest.qWait(400)
    v = cb.view().window(); sb = cb.view().verticalScrollBar()
    print(name, "items", cb.count(), "maxVis", cb.maxVisibleItems(), "popupTop", v.mapToGlobal(QPoint(0,0)).y(), "comboBottom", cb.mapToGlobal(QPoint(0, cb.height())).y(), "popupH", v.height(), "sbVisible", sb.isVisible(), "range", sb.maximum())
    app.primaryScreen().grabWindow(0).save(str(ev/f"combo-popup-final-{name}.png"))
    cb.hidePopup(); QTest.qWait(200)
win.close(); app.quit()
