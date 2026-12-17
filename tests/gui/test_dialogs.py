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
from daplink_rewrite.gui.rtt_dialog import RttDialog
app = QApplication(sys.argv)
assets = ASSETS
win = MainWindow(assets)
assert win.chip and win.chip.model in ("STM32F407xG","STM32C011x6")
cfg = win.db.obconfig_path(win.chip.obconfig)
flm = win.db.flm_path(win.chip.algooptb)
d = OptionBytesDialog(win, cfg, win.chip, "", 1000000, "swd", flm, win.db)
print("option dialog rows:", d.table.rowCount(), "opt_flm:", d.opt_flm_path.name if d.opt_flm_path else None)
r = RttDialog(win, win.chip, "", 1000000, "swd")
print("rtt dialog ok")
win.show(); win.close(); app.quit()
print("dialogs smoke OK")
