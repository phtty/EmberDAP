# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI test: opening BIN/HEX files, tab switching and closing all tabs."""
from __future__ import annotations

import pathlib
import sys
import tempfile
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import FIXTURES, fixture_home  # noqa: E402

from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog  # noqa: E402


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    with fixture_home():
        from emberdap.gui.main_window import MainWindow
        from emberdap.firmware import FirmwareImage, Segment

        win = MainWindow()
        try:
            # monkeypatch open dialog to choose both bin files + one generated hex
            with tempfile.TemporaryDirectory(prefix="emberdap-hex-open-") as td:
                hp = pathlib.Path(td) / "test.hex"
                FirmwareImage([Segment(0x08000000, bytes(range(64)))]).save_hex(hp)
                QFileDialog.getOpenFileNames = staticmethod(
                    lambda *a, **k: ([
                        str(FIXTURES / "sample-a.bin"),
                        str(FIXTURES / "sample-b.bin"),
                        str(hp),
                    ], "")
                )
                QInputDialog.getText = staticmethod(lambda *a, **k: ("08000000", True))
                win.open_firmware()
                print("tabs after open_firmware:", win.doc_tabs.count(),
                      [win.doc_tabs.tabText(i) for i in range(win.doc_tabs.count())])
                assert win.doc_tabs.count() == 3
                w_hex = win.doc_tabs.widget(2)
                print("hex tab data len:", len(w_hex.doc.data),
                      "base:", hex(w_hex.doc.base_addr), "fmt:", w_hex.doc.fmt)
                assert w_hex.doc.fmt == "hex" and w_hex.doc.base_addr == 0x08000000
                assert len(w_hex.doc.data) == 64
                # switch tabs and check firmware changes
                win.doc_tabs.setCurrentIndex(0)
                print("tab0 firmware len:", len(win.firmware.segments[0].data))
                assert len(win.firmware.segments[0].data) == 291
                win.doc_tabs.setCurrentIndex(1)
                assert len(win.firmware.segments[0].data) == 120
                # close all tabs -> placeholder
                for i in reversed(range(win.doc_tabs.count())):
                    win._close_doc_tab(i)
                print("tabs after close:", win.doc_tabs.count(),
                      "placeholder:", win.doc_stack.currentWidget() is win.doc_placeholder,
                      "firmware:", win.firmware)
                assert win.doc_tabs.count() == 0 and win.firmware is None
        finally:
            win.close()
            app.quit()
    print("OPEN FLOW TEST OK")


if __name__ == "__main__":
    main()
