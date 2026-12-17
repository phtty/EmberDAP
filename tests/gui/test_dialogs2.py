# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors

from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ASSETS, FIXTURES, OUT, ROOT
import sys, pathlib
from PySide6.QtWidgets import QApplication
from daplink_rewrite.gui.main_window import MainWindow
from daplink_rewrite.gui.option_bytes_dialog import OptionBytesDialog
from daplink_rewrite.gui.multi_flash_dialog import MultiFlashDialog
from daplink_rewrite.gui.jscope_dialog import JScopeDialog
from daplink_rewrite.firmware import FirmwareImage, Segment
app = QApplication(sys.argv)
assets = ASSETS
win = MainWindow(assets)
print("default chip:", win.chip.model, "sectors:", win.sector_table.rowCount())
cfg = win.db.obconfig_path(win.chip.obconfig); flm = win.db.flm_path(win.chip.algooptb)
d = OptionBytesDialog(win, cfg, win.chip, "", 1000000, "swd", flm, win.db, preset_rdp_level0=True)
for (wi, nm), w in d._widgets.items():
    if nm == "RDP":
        print("RDP preset value:", hex(w.currentData()))
fw = FirmwareImage([Segment(0x08000000, bytes(64))])
m = MultiFlashDialog(win, win.chip, win.algo, fw, win._algo_delta, "swd", 1000000)
print("multi probes rows:", m.table.rowCount())
j = JScopeDialog(win, win.chip, "", 1000000, "swd")
print("jscope widget ok")
win.show(); win.close(); app.quit()
print("round5 dialog smoke OK")
