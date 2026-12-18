# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI test: option-bytes dialog unlock preset with fixture pack/adapter."""
from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import fixture_home  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    with fixture_home():
        from emberdap.gui.main_window import MainWindow
        from emberdap.gui.option_bytes_dialog import OptionBytesDialog

        win = MainWindow()
        try:
            assert win.chip is not None
            cfg = win.db.obconfig_path(win.chip.obconfig)
            opt = win.db.flm_path(win.chip.algooptb) if win.chip.algooptb else None
            adapter = win.db.option_adapter(win.chip)
            assert cfg is not None and opt is not None and adapter is not None
            dlg = OptionBytesDialog(
                win, cfg, win.chip, "", 1_000_000, "swd",
                opt_flm_path=opt, db=win.db, adapter=adapter,
            )
            try:
                assert "解锁" in dlg.btn_unlock.text()
                print("has unlock button:", dlg.btn_unlock.text())
                dlg._preset_unlock()
                last_line = dlg.detail.toPlainText().splitlines()[-1]
                assert "RDP" in last_line and "Level 0" in last_line, last_line
                print("detail snippet:", last_line[:40])
            finally:
                dlg.close()
        finally:
            win.close()
            app.quit()
    print("OB DIALOG OK")


if __name__ == "__main__":
    main()
