# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Application logo and window watermark rendering.

The app logo is rendered from the vector artwork in
``assets/branding/logo.svg`` (pre-rendered to ``logo.png`` and composed onto a
light rounded tile in ``logo-app.png`` for window headers and application
icons). The previous emblem stays available as
``assets/branding/background.svg`` and is painted as a low-contrast window
watermark, tinted per theme (blue in the light theme, orange in the dark one).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .resources import resource_roots

# Background watermark tint per theme; the low alpha keeps contrast subtle.
WATERMARK_LIGHT = "#2563eb"
WATERMARK_DARK = "#ff9f2e"
WATERMARK_LIGHT_ALPHA = 22
WATERMARK_DARK_ALPHA = 28


def _branding_dirs() -> list[Path]:
    return [root / "assets" / "branding" for root in resource_roots()]


def _branding_file(name: str) -> Path | None:
    for directory in _branding_dirs():
        candidate = directory / name
        if candidate.is_file():
            return candidate
    return None


def logo_path() -> Path | None:
    """Path to the transparent logo artwork (``assets/branding/logo.png``)."""
    return _branding_file("logo.png")


def background_path() -> Path | None:
    """Path to the old emblem used as the window background watermark."""
    return _branding_file("background.svg")


@lru_cache(maxsize=4)
def _load_branding_image(name: str) -> QImage:
    path = _branding_file(name)
    if path is None:
        return QImage()
    return QImage(str(path))


def _render_image(image: QImage, size: int, dpr: float) -> QPixmap:
    if image.isNull():
        return QPixmap()
    px = max(1, int(round(max(1, size) * max(1.0, dpr))))
    scaled = image.scaled(px, px, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    canvas = QImage(px, px, QImage.Format_ARGB32_Premultiplied)
    canvas.fill(Qt.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
    painter.drawImage((px - scaled.width()) // 2, (px - scaled.height()) // 2, scaled)
    painter.end()
    pixmap = QPixmap.fromImage(canvas)
    pixmap.setDevicePixelRatio(max(1.0, dpr))
    return pixmap


def _render_svg(path: Path, size: int, color: QColor | None, dpr: float) -> QPixmap:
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
    if color is not None:
        tinted = QImage(px, px, QImage.Format_ARGB32)
        tinted.fill(Qt.transparent)
        tp = QPainter(tinted)
        tp.drawImage(0, 0, image)
        tp.setCompositionMode(QPainter.CompositionMode_SourceIn)
        tp.fillRect(tinted.rect(), color)
        tp.end()
        image = tinted
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(max(1.0, dpr))
    return pixmap


@lru_cache(maxsize=128)
def logo_pixmap(size: int = 32, dpr: float = 1.0) -> QPixmap:
    """Render the full-color app logo (rounded tile artwork) at *size* pixels."""
    return _render_image(_load_branding_image("logo-app.png"), size, dpr)


@lru_cache(maxsize=1)
def make_app_icon() -> QIcon:
    """Return the multi-resolution application icon from the logo artwork."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        for dpr in (1.0, 2.0):
            pm = logo_pixmap(size, dpr)
            if not pm.isNull():
                icon.addPixmap(pm)
    return icon


@lru_cache(maxsize=128)
def watermark_pixmap(size: int = 256, dark: bool = False, dpr: float = 1.0) -> QPixmap:
    """Render the old emblem as a low-contrast watermark tinted per theme."""
    path = background_path()
    if path is None:
        return QPixmap()
    color = QColor(WATERMARK_DARK if dark else WATERMARK_LIGHT)
    color.setAlpha(WATERMARK_DARK_ALPHA if dark else WATERMARK_LIGHT_ALPHA)
    return _render_svg(path, size, color, dpr)


__all__ = [
    "WATERMARK_DARK",
    "WATERMARK_DARK_ALPHA",
    "WATERMARK_LIGHT",
    "WATERMARK_LIGHT_ALPHA",
    "background_path",
    "logo_path",
    "logo_pixmap",
    "make_app_icon",
    "watermark_pixmap",
]
