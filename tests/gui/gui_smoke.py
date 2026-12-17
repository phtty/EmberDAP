# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors

from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ASSETS, FIXTURES, OUT, ROOT
import sys, pathlib
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from daplink_rewrite.gui.main_window import MainWindow
app = QApplication(sys.argv)
win = MainWindow(str(ASSETS))
win.resize(1200, 800)
win.show()
def snap():
    out = OUT / "ui-rewrite-main.png"
    win.grab().save(str(out))
    print("screenshot saved:", out, "size", out.stat().st_size)
    print("chip:", win.chip.model if win.chip else None, "algo:", win.algo_name, "sectors:", win.sector_table.rowCount())
    win.close(); app.quit()
QTimer.singleShot(1500, snap)
app.exec()
print("GUI smoke OK")
