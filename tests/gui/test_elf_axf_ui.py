# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""GUI tests for opening ELF / AXF firmware files."""
from __future__ import annotations

import hashlib
import pathlib
import struct
import sys
import tempfile
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import fixture_home  # noqa: E402

from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402


def make_elf32(path: pathlib.Path, segments: list[tuple[int, bytes]]) -> None:
    ehsize, phentsize = 52, 32
    phnum = len(segments)
    phoff = ehsize
    dataoff = phoff + phentsize * phnum
    ident = b"\x7fELF" + bytes([1, 1, 1, 0]) + b"\x00" * 8
    entry = segments[0][0] if segments else 0
    header = struct.pack(
        "<16sHHIIIIIHHHHHH", ident, 2, 40, 1, entry, phoff, 0, 0x05000000,
        ehsize, phentsize, phnum, 0, 0, 0,
    )
    phdrs = bytearray()
    payload = bytearray()
    off = dataoff
    for addr, data in segments:
        phdrs += struct.pack(
            "<IIIIIIII", 1, off, addr, addr, len(data), len(data) + 0x100, 7, 4
        )
        payload += data
        off += len(data)
    path.write_bytes(bytes(header) + bytes(phdrs) + bytes(payload))


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    with fixture_home():
        from emberdap.gui.main_window import MainWindow
        from emberdap.gui.hex_view import HexViewWidget
        from emberdap.firmware import FirmwareImage

        with tempfile.TemporaryDirectory(prefix="emberdap-elf-") as td:
            tmp = pathlib.Path(td)
            elf_path = tmp / "sample.elf"
            axf_path = tmp / "sample.axf"
            seg1 = bytes(range(256)) + b"ELF-CODE"
            seg2 = b"\xDE\xAD\xBE\xEF" * 4
            make_elf32(elf_path, [(0x08000000, seg1), (0x08000120, seg2)])
            make_elf32(axf_path, [(0x08000000, seg1)])
            elf_hash = hashlib.sha256(elf_path.read_bytes()).hexdigest()

            prompt_calls = []

            def fake_open_multi(*a, **k):
                return [str(elf_path), str(axf_path)], ""

            def fake_get_text(parent, title, label, text="", *a, **k):
                prompt_calls.append(title)
                if "编辑" in title:
                    return "5A", True
                return (text or "08000000"), True

            def fake_open_single(*a, **k):
                return str(axf_path), ""

            out_hex = tmp / "exported.hex"
            QFileDialog.getOpenFileNames = staticmethod(fake_open_multi)
            QFileDialog.getOpenFileName = staticmethod(fake_open_single)
            QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(out_hex), ""))
            QInputDialog.getText = staticmethod(fake_get_text)
            QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
            QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
            QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)

            win = MainWindow()
            try:
                win._apply_theme(False)
                win.show()
                win.raise_()
                win.activateWindow()
                QTest.qWait(300)

                win.open_firmware()
                QTest.qWait(300)
                assert win.doc_tabs.count() == 2, win.doc_tabs.count()
                assert not prompt_calls, f"ELF/AXF should not prompt for base address: {prompt_calls}"
                titles = [win.doc_tabs.tabText(i) for i in range(2)]
                print("tabs:", titles)
                assert titles[0] == f"{0x130} Bytes @ sample.elf"
                assert titles[1] == f"{len(seg1)} Bytes @ sample.axf"

                w = win.doc_tabs.widget(0)
                assert isinstance(w, HexViewWidget)
                assert w.doc.fmt == "elf"
                assert w.doc.base_addr == 0x08000000
                assert w.base_edit.text() == "0x08000000"
                assert w.base_edit.maxLength() == 10
                assert len(w.doc.firmware.segments) == 2  # 0x08000000 and 0x08000120
                assert w.doc.data[:len(seg1)] == seg1
                assert w.doc.data[0x120:0x120 + len(seg2)] == seg2
                text = w.view.toPlainText()
                assert "08000000  00 01 02 03" in text
                assert "08000120  DE AD BE EF" in text
                assert "ELF/AXF 加载段" in win.log_view.toPlainText()

                # ELF firmware segments
                assert w.doc.firmware.segments[0].address == 0x08000000
                assert w.doc.firmware.segments[1].address == 0x08000120
                assert len(w.doc.firmware.segments[1].data) == len(seg2)
                # active tab is the second opened file (AXF); it supplies programming firmware
                assert win.firmware is not None
                assert win.firmware.segments[0].address == 0x08000000
                assert win.firmware.segments[0].data == seg1

                # switch tab and check AXF content
                win.doc_tabs.setCurrentIndex(1)
                QTest.qWait(100)
                w1 = win.doc_tabs.widget(1)
                assert w1.doc.fmt == "elf"
                assert w1.doc.filename == "sample.axf"
                assert w1.doc.data[:len(seg1)] == seg1
                assert win.firmware.segments[0].data == seg1

                # edit ELF and export as HEX (original ELF must remain intact)
                win.doc_tabs.setCurrentIndex(0)
                w.chk_readonly.click()
                w.view.cellDoubleClicked.emit(1, 10)
                QTest.qWait(100)
                assert w.doc.dirty
                w.btn_save.click()
                QTest.qWait(100)
                assert out_hex.is_file() and out_hex.stat().st_size > 0
                assert not w.doc.dirty
                assert hashlib.sha256(elf_path.read_bytes()).hexdigest() == elf_hash
                exported = FirmwareImage.from_hex(out_hex)
                assert exported.segments[0].address == 0x08000000
                assert exported.segments[0].data[0] == 0x5A

                # merge an AXF into the current firmware
                win.merge_firmware()
                QTest.qWait(100)
                assert len(win.firmware.segments) >= 1

                # distant-segment ELF: only flash-intersecting segments are loaded for display
                huge_path = tmp / "distant.elf"
                make_elf32(huge_path, [(0x08000000, b"\x11" * 0x40),
                                       (0x20000000, b"\x22" * 0x40)])
                ok = win._open_file_into_tab(huge_path)
                assert ok
                huge_doc = win.doc_tabs.widget(win.doc_tabs.count() - 1).doc
                assert len(huge_doc.data) == 0x40
                assert huge_doc.firmware.segments[0].address == 0x08000000
                assert "跨度过大" in win.log_view.toPlainText()

                win._apply_theme(False)
            finally:
                win.close()
                app.quit()
    print("ELF/AXF UI TEST OK")


if __name__ == "__main__":
    main()
