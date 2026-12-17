
from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ASSETS, FIXTURES, OUT, ROOT
import sys, pathlib, tomllib
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from daplink_rewrite.gui.main_window import MainWindow
from daplink_rewrite.gui.license_dialog import LicenseDialog
root = ROOT
meta = tomllib.loads((root/"pyproject.toml").read_text(encoding="utf-8"))
print("pyproject license:", meta["project"].get("license"), meta["project"].get("license-files"))
assert meta["project"]["license"] == "GPL-3.0-only"
assert (root/"LICENSE").read_text(encoding="utf-8").startswith("                    GNU GENERAL PUBLIC LICENSE")
app = QApplication(sys.argv)
app.setStyle("Fusion")
win = MainWindow(root/"assets")
dlg = LicenseDialog(win, root/"assets")
txt = dlg.text.toPlainText()
assert "GPL-3.0-only" in txt and "pyOCD" in txt and "PySide6" in txt
dlg.btn_toggle.click(); QTest.qWait(100)
full = dlg.text.toPlainText()
print("summary len:", len(txt), "full license len:", len(full))
assert "GNU GENERAL PUBLIC LICENSE" in full and "Version 3, 29 June 2007" in full
dlg.btn_toggle.click(); QTest.qWait(100)
assert "GPL-3.0-only" in dlg.text.toPlainText()
dlg.btn_close.click()
win.close(); app.quit()
print("LICENSE TEST OK")
