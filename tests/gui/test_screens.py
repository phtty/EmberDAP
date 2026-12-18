# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI test: default window geometry and small-screen screenshots."""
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

        win = MainWindow()
        try:
            win.show()
            app.processEvents()
            ev = ensure_ui_evidence_dir()
            win._open_file_into_tab(FIXTURES / "sample-a.bin", 0x08000000)
            win._open_file_into_tab(FIXTURES / "sample-b.bin", 0x08000000)
            app.processEvents()
            out = ev / "ui-emberdap-screens-tabs.png"
            win.grab().save(str(out))
            print("default:", win.size(), win.frameGeometry(),
                  "fits", app.primaryScreen().availableGeometry().contains(win.frameGeometry()),
                  "saved", out)
            win.resize(1240, 630)
            app.processEvents()
            out2 = ev / "ui-emberdap-small-1240x630.png"
            win.grab().save(str(out2))
            print("small:", win.size(), "log_view h", win.log_view.height(), "saved", out2)
        finally:
            win.close()
            app.quit()
    print("SCREENS TEST OK")


if __name__ == "__main__":
    main()
