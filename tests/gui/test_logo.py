# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Regression test: vector logo assets, app icon and window header logo."""
from __future__ import annotations

from pathlib import Path as _Path
import sys as _sys
import tempfile
from unittest.mock import patch

_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ASSETS, ROOT  # noqa: E402

from PySide6.QtCore import QSettings, QSize
from PySide6.QtWidgets import QApplication
from PySide6.QtSvg import QSvgRenderer

import emberdap.gui.main_window as _mw_mod  # noqa: E402
from emberdap.gui.main_window import MainWindow  # noqa: E402
from emberdap.gui.logo import logo_path, logo_pixmap, make_app_icon  # noqa: E402


def test_logo() -> None:
    app = QApplication.instance() or QApplication(_sys.argv)
    branding = ROOT / "assets" / "branding"
    assert (ROOT / "logo.svg").is_file()
    assert (branding / "logo.svg").is_file()
    assert (branding / "logo-app.svg").is_file()
    ico = branding / "logo.ico"
    assert ico.is_file() and ico.read_bytes()[:4] == b"\x00\x00\x01\x00"

    text = (branding / "logo.svg").read_text(encoding="utf-8")
    assert "<path" in text and "<image" not in text
    for name in ("logo.svg", "logo-app.svg"):
        renderer = QSvgRenderer(str(branding / name))
        assert renderer.isValid(), name

    lp = logo_path()
    assert lp is not None and lp.name == "logo.svg"
    for size in (16, 24, 32, 64, 128, 256):
        pm = logo_pixmap(size, "#1d4ed8", 1.0)
        assert not pm.isNull()
        img = pm.toImage()
        assert (img.width(), img.height()) == (size, size)
        assert any(img.pixelColor(x, y).alpha() > 0
                   for y in range(0, size, max(1, size // 16))
                   for x in range(0, size, max(1, size // 16)))
    hi = logo_pixmap(32, "#ff9f2e", 2.0)
    assert hi.width() == 64 and abs(hi.devicePixelRatio() - 2.0) < 0.01

    icon = make_app_icon()
    sizes = set(icon.availableSizes())
    assert QSize(16, 16) in sizes and QSize(32, 32) in sizes and QSize(256, 256) in sizes

    with tempfile.TemporaryDirectory(prefix="emberdap-logo-test-") as td:
        ini = str(_Path(td) / "settings.ini")
        with patch("emberdap.gui.main_window.CmsisDapProbe.list_devices",
                   staticmethod(lambda: [])), \
             patch.object(_mw_mod, "QSettings",
                          lambda *a, **k: QSettings(ini, QSettings.IniFormat)):
            win = MainWindow(ASSETS)
            win.show()
            app.processEvents()
            assert not win.windowIcon().isNull()
            assert win.logo_label.pixmap() is not None
            light_key = win.logo_label.pixmap().cacheKey()
            assert win.logo_label.pixmap().width() > 0
            win._apply_theme(True)
            app.processEvents()
            assert win.logo_label.pixmap().cacheKey() != light_key
            win.close()
            app.processEvents()


if __name__ == "__main__":
    test_logo()
    print("LOGO BRANDING TEST OK")
