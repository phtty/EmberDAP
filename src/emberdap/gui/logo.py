# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Vector application logo rendering (SVG -> HiDPI QPixmap/QIcon)."""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer


def _branding_dirs() -> list[Path]:
    dirs: list[Path] = []
    try:
        dirs.append(Path(__file__).resolve().parents[3] / "assets" / "branding")
    except (IndexError, OSError):
        pass
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(Path(meipass) / "assets" / "branding")
    exe = Path(sys.executable).resolve().parent
    dirs.extend([exe / "assets" / "branding", exe / "_internal" / "assets" / "branding"])
    return dirs


def _branding_file(name: str) -> Path | None:
    for directory in _branding_dirs():
        candidate = directory / name
        if candidate.is_file():
            return candidate
    return None


def logo_path() -> Path | None:
    """Path to the transparent vector logo (``assets/branding/logo.svg``)."""
    return _branding_file("logo.svg")


def _render_svg(path: Path, size: int, color: str | None, dpr: float) -> QPixmap:
    renderer = QSvgRenderer(str(path))
    if not renderer.isValid():
        return QPixmap()
    px = max(1, int(round(max(1, size) * max(1.0, dpr))))
    image = QImage(px, px, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    renderer.render(painter, QRectF(0, 0, px, px))
    painter.end()
    if color:
        tinted = QImage(px, px, QImage.Format_ARGB32)
        tinted.fill(Qt.transparent)
        tp = QPainter(tinted)
        tp.drawImage(0, 0, image)
        tp.setCompositionMode(QPainter.CompositionMode_SourceIn)
        tp.fillRect(tinted.rect(), QColor(color))
        tp.end()
        image = tinted
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(max(1.0, dpr))
    return pixmap


@lru_cache(maxsize=128)
def logo_pixmap(size: int = 32, color: str | None = None, dpr: float = 1.0) -> QPixmap:
    """Render the transparent logo at *size* logical pixels, optionally tinted."""
    path = _branding_file("logo.svg")
    if path is None:
        return QPixmap()
    return _render_svg(path, size, color, dpr)


def _app_icon_pixmap(size: int, dpr: float) -> QPixmap:
    path = _branding_file("logo-app.svg") or _branding_file("logo.svg")
    if path is None:
        return QPixmap()
    return _render_svg(path, size, None, dpr)


@lru_cache(maxsize=1)
def make_app_icon() -> QIcon:
    """Return the multi-resolution application icon from the vector logo."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        for dpr in (1.0, 2.0):
            pm = _app_icon_pixmap(size, dpr)
            if not pm.isNull():
                icon.addPixmap(pm)
    return icon


__all__ = ["logo_path", "logo_pixmap", "make_app_icon"]
