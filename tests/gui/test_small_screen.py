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
scr = app.primaryScreen()
avail = scr.availableGeometry()
print("screen geometry:", scr.geometry(), "available:", avail, "dpr:", scr.devicePixelRatio())
win = MainWindow(str(ASSETS))
print("default window size:", win.size(), "minimumSizeHint:", win.minimumSizeHint(), "minimumSize:", win.minimumSize())
win.show(); app.processEvents()
ev = OUT
win.grab().save(str(ev/"ui-rewrite-adaptive-default.png"))
# simulate 1080p@150% (1280x720 logical, avail ~1280x680)
win.resize(1240, 616); app.processEvents()
out = ev/"ui-rewrite-small-1240x616.png"
win.grab().save(str(out))
print("resized to", win.size(), "saved", out, out.stat().st_size)
# open two files at small size
win._open_file_into_tab(FIXTURES/"sample-a.bin", 0x08000000)
win._open_file_into_tab(FIXTURES/"sample-b.bin", 0x08000000)
app.processEvents()
out2 = ev/"ui-rewrite-small-hex-1240x616.png"
win.grab().save(str(out2))
print("small hex screenshot:", out2, out2.stat().st_size)
# simulate 1024x600 window
win.resize(1024, 600); app.processEvents()
out3 = ev/"ui-rewrite-small-1024x600.png"
win.grab().save(str(out3))
print("1024x600 screenshot:", out3, out3.stat().st_size, "actual size", win.size())
win.close(); app.quit()
