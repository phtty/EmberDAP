# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline smoke test for preset-unlock, multi-flash and JScope dialogs."""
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
        from emberdap.gui.multi_flash_dialog import MultiFlashDialog
        from emberdap.gui.jscope_dialog import JScopeDialog
        from emberdap.firmware import FirmwareImage, Segment

        win = MainWindow()
        try:
            assert win.chip is not None
            print("default chip:", win.chip.model, "sectors:", win.sector_table.rowCount())
            assert win.chip.model == "STM32F407xG"
            cfg = win.db.obconfig_path(win.chip.obconfig)
            flm = win.db.flm_path(win.chip.algooptb)
            adapter = win.db.option_adapter(win.chip)
            assert cfg is not None and flm is not None and adapter is not None
            d = OptionBytesDialog(
                win, cfg, win.chip, "", 1000000, "swd", flm, win.db,
                preset_rdp_level0=True, adapter=adapter,
            )
            try:
                rdp_values = [
                    w.currentData()
                    for (_wi, nm), w in d._widgets.items()
                    if nm == "RDP" and hasattr(w, "currentData")
                ]
                assert rdp_values and rdp_values[0] == 0xAA, rdp_values
                print("RDP preset value:", hex(rdp_values[0]))
            finally:
                d.close()
            fw = FirmwareImage([Segment(0x08000000, bytes(64))])
            m = MultiFlashDialog(win, win.chip, win.algo, fw, win._algo_delta, "swd", 1000000)
            try:
                print("multi probes rows:", m.table.rowCount())
            finally:
                m.close()
            j = JScopeDialog(win, win.chip, "", 1000000, "swd")
            j.close()
            print("jscope widget ok")
            win.show()
        finally:
            win.close()
            app.quit()
    print("round5 dialog smoke OK")


if __name__ == "__main__":
    main()
