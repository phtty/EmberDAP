# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI test: runtime language switching, live dialogs and hot reload."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import fixture_home  # noqa: E402

from PySide6.QtWidgets import QApplication, QLabel, QToolBar  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from emberdap.i18n import get_translator, reset_translator  # noqa: E402


def wait_until(predicate, timeout_ms: int = 3000) -> None:
    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        QApplication.instance().processEvents()
        if predicate():
            return
        QTest.qWait(40)
    raise AssertionError("condition not reached before timeout")


def write_pack(path: _Path, locale: str, name: str, strings: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"meta": {"locale": locale, "name": name}, "strings": strings},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def menu_action(win, locale: str):
    for action in win._language_menu.actions():
        if action.data() == locale:
            return action
    return None


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    reset_translator()
    with fixture_home() as home:
        from emberdap.gui.license_dialog import LicenseDialog
        from emberdap.gui.main_window import MainWindow

        win = MainWindow()
        dlg = None
        try:
            win.show()
            QTest.qWait(150)

            # Default locale is Simplified Chinese.
            assert win.windowTitle() == "EmberDAP · 通用 CMSIS-DAP 烧录与调试工具"
            assert win.act_open.text() == "打开固件(&O)..."
            assert win.act_dark.text() == "深色主题"
            assert win.act_dark.property("icon_name") == "moon"
            assert win._language_menu.title() == "语言"
            assert win.search_edit.placeholderText() == "输入型号搜索，如 F407ZG / STM32F407"
            tb = win.findChildren(QToolBar)[0]
            labels = [a.text() for a in tb.actions() if a.text()]
            assert "烧录" in labels and "清除日志" not in labels
            assert win.chk_auto_reset.isChecked()
            sub = win.findChild(QLabel, "appSubtitle")
            assert sub is not None and sub.text().startswith("通用 CMSIS-DAP")

            dlg = LicenseDialog(win)
            dlg.show()
            app.processEvents()
            assert dlg.windowTitle() == "开源许可 - EmberDAP"
            assert dlg.btn_toggle.text() == "查看 GPL-3.0 全文"

            # Switch to English from the language menu; page and open dialog update live.
            action_en = menu_action(win, "en-US")
            assert action_en is not None
            action_en.trigger()
            QTest.qWait(120)
            assert win.windowTitle() == "EmberDAP · Universal CMSIS-DAP flashing and debugging tool"
            assert win.act_open.text() == "&Open firmware..."
            assert win.act_dark.text() == "Dark theme"
            assert win._language_menu.title() == "Language"
            assert win.search_edit.placeholderText() == "Search, e.g. F407ZG"
            labels = [a.text() for a in tb.actions() if a.text()]
            assert "Flash" in labels and "Clear log" not in labels
            assert sub.text() == "Universal CMSIS-DAP flashing and debugging tool · Windows / Linux"
            assert "Language switched: English" in win.log_view.toPlainText()
            assert str(win.settings.value("ui/language")) == "en-US"
            assert dlg.windowTitle() == "Open Source Licenses - EmberDAP"
            assert dlg.btn_toggle.text() == "View Full GPL-3.0 Text"

            # Re-selecting the active language keeps its check mark and text.
            action_en.trigger()
            QTest.qWait(80)
            assert action_en.isChecked()
            assert win.act_open.text() == "&Open firmware..."

            # Theme labels translate as well.
            win._apply_theme(True)
            app.processEvents()
            assert win.act_dark.text() == "Light theme"
            assert win.act_dark.property("icon_name") == "sun"
            win._apply_theme(False)
            app.processEvents()
            assert win.act_dark.text() == "Dark theme"
            assert win.act_dark.property("icon_name") == "moon"

            # Hot reload: user override merges with the built-in en-US pack.
            translator = get_translator()
            assert translator.is_watching
            home = _Path(home)
            override = home / "lang" / "en-US.json"
            write_pack(override, "en-US", "English", {"main.action.open": "Open firmware (hot)"})
            wait_until(lambda: win.act_open.text() == "Open firmware (hot)")

            # Broken override keeps the previous strings and logs the failure.
            override.write_text("{broken json", encoding="utf-8")
            wait_until(lambda: bool(translator.errors))
            QTest.qWait(200)
            assert win.act_open.text() == "Open firmware (hot)"
            assert "Language pack hot reload failed" in win.log_view.toPlainText()

            # Fixing the file reloads the new strings; deleting it restores built-in text.
            write_pack(override, "en-US", "English", {"main.action.open": "Open firmware (hot 2)"})
            wait_until(lambda: win.act_open.text() == "Open firmware (hot 2)")
            assert not translator.errors
            override.unlink()
            wait_until(lambda: win.act_open.text() == "&Open firmware...")

            # Dropping a brand-new locale into the user language directory extends the menu.
            new_locale = home / "lang" / "fr-FR.json"
            write_pack(
                new_locale,
                "fr-FR",
                "Français",
                {
                    "app.title": "EmberDAP · FR",
                    "main.action.open": "Ouvrir le firmware (FR)",
                },
            )
            wait_until(lambda: menu_action(win, "fr-FR") is not None)
            menu_action(win, "fr-FR").trigger()
            QTest.qWait(120)
            assert win.windowTitle() == "EmberDAP · FR"
            assert win.act_open.text() == "Ouvrir le firmware (FR)"
            # Keys absent from the partial user pack fall back to the source locale.
            assert win.act_exit.text() == "退出(&X)"

            # Persisted locale is applied by the next window.
            menu_action(win, "en-US").trigger()
            QTest.qWait(120)
        finally:
            if dlg is not None:
                dlg.close()
            win.close()
            app.processEvents()

        win2 = MainWindow()
        try:
            win2.show()
            QTest.qWait(100)
            assert win2.windowTitle() == "EmberDAP · Universal CMSIS-DAP flashing and debugging tool"
            assert win2.act_dark.text() == "Dark theme"
            log_text = win2.log_view.toPlainText()
            assert "started." in log_text and "Support packs loaded" in log_text, log_text
        finally:
            win2.close()
            app.processEvents()
        get_translator().stop_watching()
    reset_translator()
    print("I18N UI TEST OK")


if __name__ == "__main__":
    main()
