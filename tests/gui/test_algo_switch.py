# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors

from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ASSETS, FIXTURES, OUT, ROOT
import sys
from PySide6.QtWidgets import QApplication
from daplink_rewrite.gui.main_window import MainWindow
app = QApplication(sys.argv)
win = MainWindow(str(ASSETS))
print("default:", win.chip.model, win.algo_name, win.sector_table.rowCount())
# switch to multi-algo chip AIR32F103xC by direct combo selection
v_idx = win.vendor_combo.findText("AIR(上海合宙)")
win.vendor_combo.setCurrentIndex(v_idx)
s_idx = win.series_combo.findText("AIR32F1 Series")
win.series_combo.setCurrentIndex(s_idx)
m_idx = win.model_combo.findText("AIR32F103xC")
win.model_combo.setCurrentIndex(m_idx)
print("multi algo chip:", win.chip.model, "algos:", win.algo_list.count())
print("selected algo0:", win.algo_name, "sectors:", win.sector_table.rowCount())
win.algo_list.setCurrentRow(1)
print("selected algo1:", win.algo_name, "sectors:", win.sector_table.rowCount(), "start:", win.lbl_flash_start.text())
win.close(); app.quit()
print("algo switch OK")
