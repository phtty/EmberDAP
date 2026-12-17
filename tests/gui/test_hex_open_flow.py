# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors

from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ASSETS, FIXTURES, OUT, ROOT
import sys, pathlib, tempfile
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog
from daplink_rewrite.gui.main_window import MainWindow
from daplink_rewrite.gui.hex_view import HexViewWidget
from daplink_rewrite.firmware import FirmwareImage, Segment
app = QApplication(sys.argv)
win = MainWindow(str(ASSETS))
ev = OUT
# monkeypatch open dialog to choose both bin files + one generated hex file
with tempfile.TemporaryDirectory() as td:
    hp = pathlib.Path(td)/"test.hex"
    FirmwareImage([Segment(0x08000000, bytes(range(64)))]).save_hex(hp)
    QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: ([str(FIXTURES/"sample-a.bin"), str(FIXTURES/"sample-b.bin"), str(hp)], ""))
    QInputDialog.getText = staticmethod(lambda *a, **k: ("08000000", True))
    win.open_firmware()
    print("tabs after open_firmware:", win.doc_tabs.count(), [win.doc_tabs.tabText(i) for i in range(win.doc_tabs.count())])
    assert win.doc_tabs.count() == 3
    w_hex = win.doc_tabs.widget(2)
    print("hex tab data len:", len(w_hex.doc.data), "base:", hex(w_hex.doc.base_addr), "fmt:", w_hex.doc.fmt)
    assert w_hex.doc.fmt == "hex" and w_hex.doc.base_addr == 0x08000000 and len(w_hex.doc.data) == 64
    # switch tabs and check firmware changes
    win.doc_tabs.setCurrentIndex(0)
    print("tab0 firmware len:", len(win.firmware.segments[0].data))
    assert len(win.firmware.segments[0].data) == 291
    win.doc_tabs.setCurrentIndex(1)
    assert len(win.firmware.segments[0].data) == 120
    # close all tabs -> placeholder
    for i in reversed(range(win.doc_tabs.count())):
        win._close_doc_tab(i)
    print("tabs after close:", win.doc_tabs.count(), "placeholder:", win.doc_stack.currentWidget() is win.doc_placeholder, "firmware:", win.firmware)
    assert win.doc_tabs.count() == 0 and win.firmware is None
win.close(); app.quit()
print("OPEN FLOW TEST OK")
