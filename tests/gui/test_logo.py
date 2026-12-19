# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Regression test: logo assets, app icon, theme watermark and window header logo."""
from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ROOT, fixture_home  # noqa: E402

from PySide6.QtCore import QSize  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtSvg import QSvgRenderer  # noqa: E402

from emberdap.gui.logo import (  # noqa: E402
    WATERMARK_DARK_ALPHA,
    WATERMARK_LIGHT_ALPHA,
    background_path,
    logo_path,
    logo_pixmap,
    make_app_icon,
    watermark_pixmap,
)


def _mean_rgb(pixmap) -> tuple[float, float, float]:
    image = pixmap.toImage()
    r = g = b = 0.0
    n = 0
    for y in range(0, image.height(), 4):
        for x in range(0, image.width(), 4):
            color = image.pixelColor(x, y)
            if color.alpha() > 0:
                r += color.red()
                g += color.green()
                b += color.blue()
                n += 1
    assert n > 0
    return r / n, g / n, b / n


def test_logo() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    branding = ROOT / "assets" / "branding"
    assert (ROOT / "logo.jpg").is_file()
    assert (ROOT / "logo.png").is_file()
    assert (ROOT / "logo.svg").is_file()
    assert (branding / "logo.png").is_file()
    assert (branding / "logo-app.png").is_file()
    assert (branding / "logo.svg").is_file()
    assert (branding / "background.svg").is_file()
    ico = branding / "logo.ico"
    assert ico.is_file() and ico.read_bytes()[:4] == b"\x00\x00\x01\x00"

    text = (branding / "background.svg").read_text(encoding="utf-8")
    assert "<path" in text and "<image" not in text
    assert QSvgRenderer(str(branding / "background.svg")).isValid()
    assert QSvgRenderer(str(branding / "logo.svg")).isValid()

    logo_img = QImage(str(branding / "logo.png"))
    assert not logo_img.isNull() and logo_img.hasAlphaChannel()
    assert logo_img.pixelColor(0, 0).alpha() == 0
    app_img = QImage(str(branding / "logo-app.png"))
    assert not app_img.isNull() and app_img.hasAlphaChannel()
    assert app_img.pixelColor(0, 0).alpha() == 0

    lp = logo_path()
    assert lp is not None and lp.name == "logo.png"
    bp = background_path()
    assert bp is not None and bp.name == "background.svg"

    for size in (16, 24, 32, 64, 128, 256):
        pm = logo_pixmap(size, 1.0)
        assert not pm.isNull()
        img = pm.toImage()
        assert (img.width(), img.height()) == (size, size)
        assert any(img.pixelColor(x, y).alpha() > 0
                   for y in range(0, size, max(1, size // 16))
                   for x in range(0, size, max(1, size // 16)))
    hi = logo_pixmap(32, 2.0)
    assert hi.width() == 64 and abs(hi.devicePixelRatio() - 2.0) < 0.01

    icon = make_app_icon()
    sizes = set(icon.availableSizes())
    assert QSize(16, 16) in sizes and QSize(32, 32) in sizes and QSize(256, 256) in sizes

    # Theme watermark: low-contrast, blue in the light theme and orange in dark.
    light_wm = watermark_pixmap(128, False, 1.0)
    dark_wm = watermark_pixmap(128, True, 1.0)
    assert not light_wm.isNull() and not dark_wm.isNull()
    assert light_wm.cacheKey() != dark_wm.cacheKey()
    lr, lg, lb = _mean_rgb(light_wm)
    dr, dg, db = _mean_rgb(dark_wm)
    assert lb > lr, (lr, lg, lb)
    assert dr > db, (dr, dg, db)
    light_img = light_wm.toImage()
    dark_img = dark_wm.toImage()
    light_alphas = [
        light_img.pixelColor(x, y).alpha()
        for y in range(0, 128, 4) for x in range(0, 128, 4)
    ]
    dark_alphas = [
        dark_img.pixelColor(x, y).alpha()
        for y in range(0, 128, 4) for x in range(0, 128, 4)
    ]
    assert max(light_alphas) > 0 and max(light_alphas) <= WATERMARK_LIGHT_ALPHA + 2
    assert max(dark_alphas) > 0 and max(dark_alphas) <= WATERMARK_DARK_ALPHA + 2

    with fixture_home():
        from emberdap.gui.main_window import MainWindow

        win = MainWindow()
        try:
            win.show()
            app.processEvents()
            assert not win.windowIcon().isNull()
            assert win.logo_label.pixmap() is not None
            assert win.logo_label.pixmap().width() > 0
            assert win._central._dark is False
            assert win._central.objectName() == "central"
            win._apply_theme(True)
            app.processEvents()
            assert win._central._dark is True
            win._apply_theme(False)
            app.processEvents()
            assert win._central._dark is False
        finally:
            win.close()
            app.processEvents()


if __name__ == "__main__":
    test_logo()
    print("LOGO BRANDING TEST OK")
