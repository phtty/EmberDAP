# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI test: combo-box popup placement below the combo."""
from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ensure_ui_evidence_dir, fixture_home  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    with fixture_home():
        from emberdap.gui.main_window import MainWindow

        win = MainWindow()
        try:
            win.show()
            win.raise_()
            win.activateWindow()
            QTest.qWait(400)
            ev = ensure_ui_evidence_dir()
            for name in ("speed_combo", "vendor_combo"):
                cb = getattr(win, name)
                QTest.mouseClick(cb, Qt.LeftButton, Qt.NoModifier,
                                 QPoint(cb.width() - 8, cb.height() // 2))
                QTest.qWait(400)
                v = cb.view().window()
                sb = cb.view().verticalScrollBar()
                print(name, "items", cb.count(), "maxVis", cb.maxVisibleItems(),
                      "popupTop", v.mapToGlobal(QPoint(0, 0)).y(),
                      "comboBottom", cb.mapToGlobal(QPoint(0, cb.height())).y(),
                      "popupH", v.height(), "sbVisible", sb.isVisible(),
                      "range", sb.maximum())
                # Grab only the popup window instead of the whole desktop.
                v.grab().save(str(ev / f"combo-popup-final-{name}.png"))
                cb.hidePopup()
                QTest.qWait(200)
        finally:
            win.close()
            app.quit()
    print("COMBO POPUP TEST OK")


if __name__ == "__main__":
    main()
