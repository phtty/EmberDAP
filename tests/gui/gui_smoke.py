# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI smoke test: launch main window with fixture pack and screenshot."""
from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ensure_ui_evidence_dir, fixture_home  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    with fixture_home():
        from emberdap.gui.main_window import MainWindow

        win = MainWindow()
        win.resize(1200, 800)
        win.show()

        def snap() -> None:
            out = ensure_ui_evidence_dir() / "ui-emberdap-main.png"
            win.grab().save(str(out))
            print("screenshot saved:", out, "size", out.stat().st_size)
            print("chip:", win.chip.model if win.chip else None,
                  "algo:", win.algo_name, "sectors:", win.sector_table.rowCount())
            win.close()
            app.quit()

        QTimer.singleShot(1500, snap)
        app.exec()
    print("GUI smoke OK")


if __name__ == "__main__":
    main()
