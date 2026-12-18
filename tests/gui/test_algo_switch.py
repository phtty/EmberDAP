# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI test: switching between multiple algorithms of one fixture device."""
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

        win = MainWindow()
        try:
            assert win.chip is not None and win.chip.model == "STM32F407xG", (
                win.chip.model if win.chip else None
            )
            print("default:", win.chip.model, win.algo_name, win.sector_table.rowCount())
            assert win.algo_name == "STM32F4xx_1024.FLM"

            # Select the multi-algorithm fixture device through the real combos.
            v_idx = win.vendor_combo.findText("STM32(意法半导体)")
            assert v_idx >= 0, [win.vendor_combo.itemText(i) for i in range(win.vendor_combo.count())]
            win.vendor_combo.setCurrentIndex(v_idx)
            s_idx = win.series_combo.findText("STM32F4 Series")
            assert s_idx >= 0
            win.series_combo.setCurrentIndex(s_idx)
            m_idx = win.model_combo.findText("STM32F407MULTI")
            assert m_idx >= 0
            win.model_combo.setCurrentIndex(m_idx)
            assert win.chip is not None and win.chip.model == "STM32F407MULTI"
            assert win.chip.algoprog and len(win.chip.algoprog) == 2
            # Two program algorithms + the trailing "选项: ..." entry.
            print("multi algo chip:", win.chip.model, "list items:", win.algo_list.count())
            assert win.algo_list.count() == 3

            assert win.algo_name == "STM32F4xx_1024.FLM"
            sectors_1024 = win.sector_table.rowCount()
            assert sectors_1024 == 12, sectors_1024
            print("selected algo0:", win.algo_name, "sectors:", sectors_1024)

            win.algo_list.setCurrentRow(1)
            assert win.algo_name == "STM32F4xx_512.FLM"
            sectors_512 = win.sector_table.rowCount()
            assert sectors_512 == 8, sectors_512
            assert "512 KB" in win.lbl_flash_size.text()
            assert win.lbl_flash_start.text() == "起始地址: 0x08000000"
            print("selected algo1:", win.algo_name, "sectors:", sectors_512,
                  "start:", win.lbl_flash_start.text())
        finally:
            win.close()
            app.quit()
    print("algo switch OK")


if __name__ == "__main__":
    main()
