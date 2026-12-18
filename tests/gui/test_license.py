# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI test: license dialog metadata and text toggling."""
from __future__ import annotations

import sys
import tomllib
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ROOT, fixture_home  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402


def main() -> None:
    root = ROOT
    meta = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    print("pyproject license:", meta["project"].get("license"),
          meta["project"].get("license-files"))
    assert meta["project"]["license"] == "GPL-3.0-only"
    assert (root / "LICENSE").read_text(encoding="utf-8").startswith(
        "                    GNU GENERAL PUBLIC LICENSE"
    )
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    with fixture_home():
        from emberdap.gui.main_window import MainWindow
        from emberdap.gui.license_dialog import LicenseDialog

        win = MainWindow()
        try:
            dlg = LicenseDialog()
            try:
                txt = dlg.text.toPlainText()
                assert "GPL-3.0-only" in txt and "pyOCD" in txt and "PySide6" in txt
                dlg.btn_toggle.click()
                QTest.qWait(100)
                full = dlg.text.toPlainText()
                print("summary len:", len(txt), "full license len:", len(full))
                assert "GNU GENERAL PUBLIC LICENSE" in full
                assert "Version 3, 29 June 2007" in full
                dlg.btn_toggle.click()
                QTest.qWait(100)
                assert "GPL-3.0-only" in dlg.text.toPlainText()
                dlg.btn_close.click()
            finally:
                dlg.close()
        finally:
            win.close()
            app.quit()
    print("LICENSE TEST OK")


if __name__ == "__main__":
    main()
