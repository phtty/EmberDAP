# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline smoke test for option-bytes and RTT dialogs using the fixture pack."""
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
        from emberdap.gui.rtt_dialog import RttDialog

        win = MainWindow()
        try:
            assert win.chip is not None and win.chip.model in ("STM32F407xG", "STM32F407ZG")
            cfg = win.db.obconfig_path(win.chip.obconfig)
            flm = win.db.flm_path(win.chip.algooptb)
            adapter = win.db.option_adapter(win.chip)
            assert cfg is not None and cfg.is_file()
            assert flm is not None and flm.is_file()
            assert adapter is not None and adapter.adapter_id == "stm32f4"
            d = OptionBytesDialog(
                win, cfg, win.chip, "", 1000000, "swd", flm, win.db,
                adapter=adapter,
            )
            try:
                assert d.config is not None
                assert d.table.rowCount() >= 2
                print("option dialog rows:", d.table.rowCount(),
                      "opt_flm:", d.opt_flm_path.name if d.opt_flm_path else None)
            finally:
                d.close()
            r = RttDialog(win, win.chip, "", 1000000, "swd")
            r.close()
            print("rtt dialog ok")
            win.show()
        finally:
            win.close()
            app.quit()
    print("dialogs smoke OK")


if __name__ == "__main__":
    main()
