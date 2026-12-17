# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors

from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ASSETS, FIXTURES, OUT, ROOT
import sys, pathlib
from PySide6.QtWidgets import QApplication
from daplink_rewrite.gui.main_window import MainWindow
app = QApplication(sys.argv)
win = MainWindow(str(ASSETS))
win.show(); app.processEvents()
ev = OUT
win._open_file_into_tab(FIXTURES/"sample-a.bin", 0x08000000)
win._open_file_into_tab(FIXTURES/"sample-b.bin", 0x08000000)
app.processEvents()
out = ev/"ui-rewrite-hex-tabs.png"
win.grab().save(str(out))
print("default:", win.size(), win.frameGeometry(), "fits", app.primaryScreen().availableGeometry().contains(win.frameGeometry()), "saved", out)
win.resize(1240, 630); app.processEvents()
out2 = ev/"ui-rewrite-small-1240x630.png"
win.grab().save(str(out2))
print("small:", win.size(), "log_view h", win.log_view.height(), "saved", out2)
win.close(); app.quit()
