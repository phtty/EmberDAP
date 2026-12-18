# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI test: multi-file hex tabs, grouping modes and endianness."""
from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import FIXTURES, ensure_ui_evidence_dir, fixture_home  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    with fixture_home():
        from emberdap.gui.main_window import MainWindow
        from emberdap.gui.hex_view import HexViewWidget

        win = MainWindow()
        try:
            win.resize(1280, 860)
            print("placeholder shown:", win.doc_stack.currentWidget() is win.doc_placeholder)
            ok1 = win._open_file_into_tab(FIXTURES / "sample-a.bin", 0x08000000)
            ok2 = win._open_file_into_tab(FIXTURES / "sample-b.bin", 0x08000000)
            print("open ok:", ok1, ok2, "tabs:", win.doc_tabs.count(),
                  [win.doc_tabs.tabText(i) for i in range(win.doc_tabs.count())])
            print("active firmware segments:",
                  [(hex(s.address), len(s.data)) for s in win.firmware.segments])
            w0 = win.doc_tabs.widget(0)
            w1 = win.doc_tabs.widget(1)
            assert isinstance(w0, HexViewWidget) and isinstance(w1, HexViewWidget)
            text_b = w1.view.toPlainText().splitlines()
            print("b header:", text_b[0])
            print("b rows:", text_b[1:4])
            assert text_b[0].startswith("          00 01 02")
            assert ("08000000  53 45 43 4F 4E 44 5F 42 49 4E 41 52 59 5F 50"
                    in text_b[1])
            # switch to tab 0
            win.doc_tabs.setCurrentIndex(0)
            assert win.firmware.segments[0].address == 0x08000000
            assert len(win.firmware.segments[0].data) == 291
            text_a = w0.view.toPlainText().splitlines()
            print("a row0:", text_a[1])
            print("a row1:", text_a[2])
            # X2 + big endian
            w0._set_mode(2)
            w0.chk_big.setChecked(True)
            w0._on_big_endian_toggled(True)
            lines_a = w0.view.toPlainText().splitlines()
            print("a X2 BE header:", lines_a[0])
            print("a X2 BE row0:", lines_a[1])
            assert "08000000  0001 0203 0405 0607 0809 0A0B 0C0D 0E0F" in lines_a[1]
            # back to X1 little endian
            w0.chk_big.setChecked(False)
            w0._on_big_endian_toggled(False)
            w0._set_mode(1)
            # base address change test then restore
            w0.base_edit.setText("08010000")
            w0.change_base()
            assert w0.view.toPlainText().splitlines()[1].startswith("08010000")
            w0.base_edit.setText("08000000")
            w0.change_base()
            # capture screenshot on tab 0 (unique name, widget grab)
            win.show()
            app.processEvents()
            ev = ensure_ui_evidence_dir()
            out = ev / "ui-emberdap-hex-tabs-edit.png"
            win.grab().save(str(out))
            print("screenshot:", out, out.stat().st_size)
        finally:
            win.close()
            app.quit()
    print("HEX TABS TEST OK")


if __name__ == "__main__":
    main()
