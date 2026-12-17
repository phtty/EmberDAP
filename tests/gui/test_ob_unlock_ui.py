# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors

from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ASSETS, FIXTURES, OUT, ROOT
import sys
from PySide6.QtWidgets import QApplication
from daplink_rewrite.chips import ChipDatabase
from daplink_rewrite.gui.main_window import MainWindow
from daplink_rewrite.gui.option_bytes_dialog import OptionBytesDialog
app = QApplication(sys.argv)
win = MainWindow(str(ASSETS))
cfg = win.db.obconfig_path(win.chip.obconfig)
opt = win.db.flm_path(win.chip.algooptb) if win.chip.algooptb else None
dlg = OptionBytesDialog(win, cfg, win.chip, "", 1_000_000, "swd", opt_flm_path=opt, db=win.db)
print("has unlock button:", dlg.btn_unlock.text())
dlg._preset_unlock()
print("detail snippet:", dlg.detail.toPlainText().splitlines()[-1][:40])
dlg.close(); win.close(); app.quit()
print("OB DIALOG OK")
