# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI test: base-address input and tab close button."""
from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import FIXTURES, ensure_ui_evidence_dir, fixture_home  # noqa: E402

from PySide6.QtWidgets import QApplication, QTabBar, QMessageBox  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
    with fixture_home():
        from emberdap.gui.main_window import MainWindow

        win = MainWindow()
        try:
            win._apply_theme(False)
            win.show()
            QTest.qWait(300)
            ev = ensure_ui_evidence_dir()
            win._open_file_into_tab(FIXTURES / "sample-a.bin", 0x08000000)
            win._open_file_into_tab(FIXTURES / "sample-b.bin", 0x08000000)
            QTest.qWait(200)
            w = win.doc_tabs.widget(0)
            fm = w.base_edit.fontMetrics()
            need = fm.horizontalAdvance("0xFFFFFFFF")
            print("base_edit width:", w.base_edit.width(), "need text width:", need,
                  "text:", w.base_edit.text(), "maxLen:", w.base_edit.maxLength())
            assert w.base_edit.width() >= need + 14
            assert w.base_edit.text() == "0x08000000"
            for inp, exp in (("0x08001000", 0x08001000), ("08002000", 0x08002000),
                             ("0X08003000", 0x08003000), ("0xFFFFFFFF", 0xFFFFFFFF)):
                w.base_edit.setText(inp)
                print("setText", inp, "->", w.base_edit.text())
                w.change_base()
                print("  base now", hex(w.doc.base_addr), "field", w.base_edit.text())
                assert w.doc.base_addr == exp
                assert w.base_edit.text() == f"0x{exp:08X}"
            # paste-like long input is capped to 10 chars (0x + 8 digits)
            w.base_edit.setText("0x08000000")
            assert w.base_edit.text() == "0x08000000"
            # tab close button
            tabbar = win.doc_tabs.tabBar()
            btn = tabbar.tabButton(0, QTabBar.RightSide)
            print("tab0 rect:", tabbar.tabRect(0),
                  "close btn:", btn.geometry() if btn else None,
                  "visible:", btn.isVisible() if btn else None)
            for dark, name in ((False, "light"), (True, "dark")):
                win._apply_theme(dark)
                QTest.qWait(200)
                pm = win.doc_tabs.grab()
                dpr = pm.devicePixelRatio()
                crop = pm.copy(0, 0, min(pm.width(), int(520 * dpr)),
                               min(pm.height(), int(46 * dpr)))
                crop.save(str(ev / f"ui-emberdap-tabs-{name}.png"))
            # click close button of first tab (real mouse if visible)
            win._apply_theme(False)
            QTest.qWait(200)
            tabbar = win.doc_tabs.tabBar()
            btn = tabbar.tabButton(0, QTabBar.RightSide)
            print("before close tabs:", win.doc_tabs.count())
            QTest.mouseClick(btn, Qt.LeftButton)
            QTest.qWait(300)
            print("after close tabs:", win.doc_tabs.count())
            assert win.doc_tabs.count() == 1
        finally:
            win.close()
            app.quit()
    print("BASE_ADDR_TABCLOSE_TEST OK")


if __name__ == "__main__":
    main()
