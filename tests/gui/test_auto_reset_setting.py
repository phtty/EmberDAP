# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Test the "auto reset after flashing" setting in the GUI (isolated QSettings)."""
from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import fixture_home  # noqa: E402

from unittest.mock import patch  # noqa: E402

from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


def run_worker_reset_check(auto_reset: bool) -> int:
    reset_count = 0

    class FakeProbe:
        def connect(self, *a, **k):
            pass

        def disconnect(self):
            pass

        def close(self):
            pass

    class FakeTarget:
        def __init__(self, probe):
            pass

        def reset(self):
            nonlocal reset_count
            reset_count += 1

    class FakeAlgo:
        sectors = []
        page_size = 256

    class FakeFirmware:
        def sectors_needed(self, display):
            return []

        def page_chunks(self, page_size):
            return []

    class FakeFlashProgrammer:
        def __init__(self, *a, **k):
            pass

        def erase_sectors(self, sectors):
            pass

        def program_pages(self, chunks):
            pass

        def verify_pages(self, chunks):
            return True

    class FakeChip:
        rambase = 0x20000000
        ramsize = 0x1000

    done = []
    with patch("emberdap.gui.multi_flash_dialog.CmsisDapProbe.open_first",
               staticmethod(lambda *a, **k: FakeProbe())), \
         patch("emberdap.target.CortexMTarget", FakeTarget), \
         patch("emberdap.flash_runner.FlashProgrammer", FakeFlashProgrammer):
        from emberdap.gui.multi_flash_dialog import ProbeFlashWorker

        worker = ProbeFlashWorker(
            "", "p", FakeChip(), FakeAlgo(), FakeFirmware(), 0, "swd", 1_000_000,
            auto_reset=auto_reset,
        )
        worker.done.connect(lambda *a: done.append(a))
        worker.run()
    assert done and done[0][1] is True, done
    return reset_count


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    with fixture_home():
        from emberdap.gui.main_window import MainWindow
        from emberdap.gui.multi_flash_dialog import ProbeFlashWorker

        win = MainWindow()
        try:
            win.show()
            app.processEvents()
            assert hasattr(win, "act_auto_reset")
            assert win.act_auto_reset.isCheckable()
            assert "自动复位" in win.act_auto_reset.text()
            assert win.act_auto_reset.defaultWidget() is win._auto_reset_row
            assert not win.act_auto_reset.icon().isNull()
            assert win.act_auto_reset.property("icon_name") == "reset"
            assert win.chk_auto_reset is win._auto_reset_row.checkbox
            assert win._auto_reset_row.text_label.text() == "烧录完成后自动复位"
            assert not win._auto_reset_row.icon_label.pixmap().isNull()
            assert win._flash_auto_reset_enabled() is True
            assert win.act_auto_reset.isChecked() is True
            assert win.chk_auto_reset.isChecked() is True
            assert "复位" in win.act_flash.toolTip()

            calls = []
            orig_verify = win._verify_or_program
            win._verify_or_program = lambda *args: calls.append(args)
            try:
                win.action_flash()
                assert calls[-1] == (True, True, True, True), calls[-1]

                # Toggle the setting off through the checkable menu action.
                win.act_auto_reset.trigger()
                app.processEvents()
                assert win.act_auto_reset.isChecked() is False
                assert win.chk_auto_reset.isChecked() is False
                assert win._flash_auto_reset_enabled() is False
                assert "不复位" in win.act_flash.toolTip()
                win.action_flash()
                assert calls[-1] == (True, True, True, False), calls[-1]

                # Multi-flash dialog must receive the current setting.
                captured = {}

                class FakeDialog:
                    def __init__(self, parent, chip, algo, firmware, delta, port,
                                 clock, auto_reset=True):
                        captured["auto_reset"] = auto_reset
                        captured["args"] = (chip, algo, firmware, delta, port, clock)

                    def exec(self):
                        captured["exec"] = True

                win.firmware = object()
                if win.chip is not None and win.algo is not None:
                    with patch("emberdap.gui.multi_flash_dialog.MultiFlashDialog",
                               FakeDialog):
                        win._open_multi_flash_dialog()
                    assert captured.get("exec") is True
                    assert captured.get("auto_reset") is False

                    worker = ProbeFlashWorker(
                        "", "p", win.chip, win.algo, win.firmware, 0, "swd",
                        1_000_000, auto_reset=False,
                    )
                    assert worker.auto_reset is False
                    assert run_worker_reset_check(False) == 0
                    assert run_worker_reset_check(True) == 1

                # Toggle back on.
                win.act_auto_reset.trigger()
                app.processEvents()
                assert win.act_auto_reset.isChecked() is True
                assert win.chk_auto_reset.isChecked() is True
                assert win._flash_auto_reset_enabled() is True
                assert "复位" in win.act_flash.toolTip()
                win.action_flash()
                assert calls[-1] == (True, True, True, True), calls[-1]

                if win.chip is not None and win.algo is not None:
                    captured.clear()
                    with patch("emberdap.gui.multi_flash_dialog.MultiFlashDialog",
                               FakeDialog):
                        win._open_multi_flash_dialog()
                    assert captured.get("auto_reset") is True

                # Clicking the menu checkbox toggles the same setting.
                win._settings_menu.popup(win.mapToGlobal(win.rect().center()))
                QTest.qWait(120)
                assert win._settings_menu.isVisible()
                win.chk_auto_reset.click()
                QTest.qWait(120)
                assert win._settings_menu.isVisible(), "menu must stay open while toggling"
                assert win.chk_auto_reset.isChecked() is False
                assert win.act_auto_reset.isChecked() is False
                assert win._flash_auto_reset_enabled() is False
                win.chk_auto_reset.click()
                QTest.qWait(120)
                assert win._settings_menu.isVisible()
                assert win.chk_auto_reset.isChecked() is True
                assert win.act_auto_reset.isChecked() is True
                assert win._flash_auto_reset_enabled() is True
                win._settings_menu.hide()
            finally:
                win._verify_or_program = orig_verify

            # Persisted value must be loaded on next startup.
            win.act_auto_reset.trigger()
            app.processEvents()
            assert win._flash_auto_reset_enabled() is False
            win.settings.sync()
            win.close()
            app.processEvents()

            win2 = MainWindow()
            try:
                win2.show()
                app.processEvents()
                assert win2.act_auto_reset.isChecked() is False
                assert win2.chk_auto_reset.isChecked() is False
                assert win2._flash_auto_reset_enabled() is False
                assert "不复位" in win2.act_flash.toolTip()
            finally:
                win2.close()
                app.processEvents()
        finally:
            try:
                win.close()
            except Exception:
                pass
            app.quit()
    print("AUTO RESET SETTING TEST OK")


if __name__ == "__main__":
    main()
