# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Regression test: OptionBytesDialog column width allocation.

Type/bit columns should size to their short content, field/value columns keep
moderate interactive widths, and the description column takes the remaining
width so it is always the widest and grows when the dialog is resized.
"""
from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ROOT  # noqa: E402

from types import SimpleNamespace  # noqa: E402

from PySide6.QtWidgets import QApplication, QHeaderView  # noqa: E402

from emberdap.gui.option_bytes_dialog import OptionBytesDialog  # noqa: E402

PROFILE = (
    ROOT / "profiles" / "STMicroelectronics" / "STM32F4"
    / "stm32f4_STM32F40xxx_41xxx_OPT.json"
)


def test_option_bytes_columns() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    assert PROFILE.is_file(), PROFILE

    chip = SimpleNamespace(model="TEST", algooptb="", obconfig="")
    dlg = OptionBytesDialog(
        None, PROFILE, chip, "", 1_000_000, "swd",
        opt_flm_path=None, db=None, adapter=None,
    )
    try:
        assert dlg.config is not None
        header = dlg.table.horizontalHeader()
        assert header.sectionResizeMode(1) == QHeaderView.ResizeToContents
        assert header.sectionResizeMode(2) == QHeaderView.ResizeToContents
        assert header.sectionResizeMode(4) == QHeaderView.Stretch
        assert header.sectionResizeMode(0) == QHeaderView.Interactive
        assert header.sectionResizeMode(3) == QHeaderView.Interactive

        dlg.show()
        app.processEvents()

        w_type = header.sectionSize(1)
        w_bits = header.sectionSize(2)
        w_field = header.sectionSize(0)
        w_value = header.sectionSize(3)
        w_desc = header.sectionSize(4)
        print("920px widths:", [header.sectionSize(i) for i in range(5)])

        assert w_type < 100, f"type column too wide: {w_type}"
        assert w_bits < 140, f"bits column too wide: {w_bits}"
        assert w_type + w_bits < w_desc, (w_type, w_bits, w_desc)
        assert 150 <= w_field <= 200, f"field column width: {w_field}"
        assert 190 <= w_value <= 250, f"value column width: {w_value}"
        assert w_desc > w_field and w_desc > w_value, (w_desc, w_field, w_value)
        assert w_desc == max(header.sectionSize(i) for i in range(5))

        dlg.resize(1300, 600)
        app.processEvents()
        w_desc_wide = header.sectionSize(4)
        w_type_wide = header.sectionSize(1)
        w_bits_wide = header.sectionSize(2)
        w_field_wide = header.sectionSize(0)
        w_value_wide = header.sectionSize(3)
        print("1300px widths:", [header.sectionSize(i) for i in range(5)])

        assert w_desc_wide > w_desc, (w_desc, w_desc_wide)
        assert w_type_wide <= w_type + 4, (w_type, w_type_wide)
        assert w_bits_wide <= w_bits + 4, (w_bits, w_bits_wide)
        assert w_field_wide == w_field, (w_field, w_field_wide)
        assert w_value_wide == w_value, (w_value, w_value_wide)
        assert w_type_wide < 100 and w_bits_wide < 140
        assert w_desc_wide == max(header.sectionSize(i) for i in range(5))
    finally:
        dlg.close()
        app.processEvents()


if __name__ == "__main__":
    test_option_bytes_columns()
    print("OPTION BYTES COLUMNS TEST OK")
