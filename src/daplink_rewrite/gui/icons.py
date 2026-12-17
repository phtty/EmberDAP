# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Simple vector-style icons drawn with QPainter (no external asset files)."""
from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

DEFAULT_COLOR = "#2563eb"
_CURRENT_COLOR = DEFAULT_COLOR


def set_icon_color(color: str) -> None:
    """Switch the default icon color used for themed actions/buttons."""
    global _CURRENT_COLOR
    _CURRENT_COLOR = color
    make_icon.cache_clear()


def current_icon_color() -> str:
    return _CURRENT_COLOR


def _poly(p: QPainter, pts, close: bool = True, fill: bool = False, color: str | None = None):
    if color is None:
        color = _CURRENT_COLOR
    path = QPainterPath()
    path.moveTo(*pts[0])
    for pt in pts[1:]:
        path.lineTo(*pt)
    if close:
        path.closeSubpath()
    p.setBrush(QColor(color) if fill else Qt.NoBrush)
    p.drawPath(path)


@lru_cache(maxsize=None)
def make_icon(name: str, color: str | None = None, size: int = 64) -> QIcon:
    if color is None:
        color = _CURRENT_COLOR
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    pen = QPen(QColor(color), 4.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if name == "open":
        _poly(p, [(8, 20), (24, 20), (30, 28), (56, 28), (56, 52), (8, 52)], close=True)
        p.drawLine(8, 28, 56, 28)
    elif name == "save":
        p.drawRoundedRect(QRectF(12, 10, 40, 44), 4, 4)
        p.drawRect(QRectF(22, 10, 20, 14))
        p.drawRect(QRectF(22, 34, 20, 14))
    elif name == "merge":
        p.drawRoundedRect(QRectF(8, 12, 20, 36), 3, 3)
        p.drawRoundedRect(QRectF(36, 16, 20, 36), 3, 3)
        p.drawLine(28, 32, 40, 32)
        p.drawLine(35, 27, 40, 32)
        p.drawLine(35, 37, 40, 32)
    elif name == "unlock":
        p.drawRoundedRect(QRectF(14, 28, 36, 24), 5, 5)
        p.drawArc(QRectF(19, 9, 24, 26), 0, 180 * 16)
        p.drawLine(19, 22, 19, 28)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(32, 39), 3.2, 3.2)
        p.setBrush(Qt.NoBrush)
        p.drawLine(32, 42, 32, 47)
    elif name == "write":
        p.drawRoundedRect(QRectF(10, 12, 40, 42), 4, 4)
        p.drawLine(22, 42, 48, 16)
        p.drawLine(42, 14, 48, 16)
        p.drawLine(48, 16, 50, 22)
        p.drawLine(22, 42, 24, 36)
        p.drawLine(22, 42, 28, 40)
    elif name == "config":
        for y, x in ((18, 22), (32, 42), (46, 28)):
            p.drawLine(10, y, 54, y)
            p.setBrush(QColor("#ffffff") if color != "#ffffff" else QColor(DEFAULT_COLOR))
            p.drawEllipse(QPointF(x, y), 4.2, 4.2)
            p.setBrush(Qt.NoBrush)
    elif name == "erase":
        _poly(p, [(18, 44), (38, 20), (52, 34), (32, 52), (22, 52)], close=True)
        p.drawLine(28, 30, 42, 44)
        p.drawLine(10, 54, 54, 54)
    elif name == "program":
        p.drawRoundedRect(QRectF(16, 16, 32, 32), 4, 4)
        for v in (24, 32, 40):
            p.drawLine(v, 8, v, 16); p.drawLine(v, 48, v, 56)
            p.drawLine(8, v, 16, v); p.drawLine(48, v, 56, v)
        p.drawLine(32, 22, 32, 38)
        p.drawLine(25, 32, 32, 39)
        p.drawLine(39, 32, 32, 39)
    elif name == "verify":
        p.drawEllipse(QRectF(9, 9, 46, 46))
        p.drawLine(21, 33, 29, 41)
        p.drawLine(29, 41, 44, 24)
    elif name == "read":
        # Target chip with an arrow leaving it upward: read out flash contents
        p.drawRoundedRect(QRectF(16, 16, 32, 32), 4, 4)
        for v in (24, 32, 40):
            p.drawLine(v, 8, v, 16); p.drawLine(v, 48, v, 56)
            p.drawLine(8, v, 16, v); p.drawLine(48, v, 56, v)
        p.drawLine(32, 40, 32, 23)
        p.drawLine(25, 30, 32, 23); p.drawLine(39, 30, 32, 23)
    elif name == "flash":
        _poly(p, [(36, 6), (18, 34), (30, 34), (25, 58), (46, 28), (34, 28)], close=True)
    elif name == "settings":
        p.drawEllipse(QRectF(22, 22, 20, 20))
        p.drawEllipse(QRectF(29, 29, 6, 6))
        for i in range(8):
            a = i * math.pi / 4
            x1, y1 = 32 + 15 * math.cos(a), 32 + 15 * math.sin(a)
            x2, y2 = 32 + 21 * math.cos(a), 32 + 21 * math.sin(a)
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
    elif name == "uid":
        _poly(p, [(12, 22), (32, 10), (52, 30), (30, 52), (12, 34)], close=True)
        p.drawEllipse(QPointF(23, 24), 3.5, 3.5)
    elif name == "read_id":
        p.drawRoundedRect(QRectF(6, 16, 52, 32), 5, 5)
        p.drawEllipse(QPointF(20, 32), 6, 6)
        for y in (25, 32, 39):
            p.drawLine(32, y, 49, y)
    elif name == "reset":
        p.drawArc(QRectF(12, 12, 40, 40), 60 * 16, 270 * 16)
        _poly(p, [(44, 10), (50, 24), (36, 24)], close=True, fill=False)
    elif name == "halt":
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(19, 13, 9, 38), 3, 3)
        p.drawRoundedRect(QRectF(36, 13, 9, 38), 3, 3)
        p.setBrush(Qt.NoBrush)
    elif name == "rtt":
        p.drawRoundedRect(QRectF(8, 12, 48, 40), 6, 6)
        p.drawLine(16, 23, 25, 32); p.drawLine(25, 32, 16, 41)
        p.drawLine(31, 41, 44, 41)
    elif name == "jscope":
        p.drawLine(12, 10, 12, 52); p.drawLine(12, 52, 54, 52)
        _poly(p, [(16, 36), (24, 22), (32, 40), (40, 26), (48, 36), (54, 30)], close=False)
    elif name == "multi":
        for oy in (8, 24, 40):
            p.drawRoundedRect(QRectF(8 + oy * 0.25, oy, 42, 12), 3, 3)
    elif name == "connect":
        p.drawEllipse(QRectF(10, 16, 28, 28))
        p.drawEllipse(QRectF(26, 20, 28, 28))
    elif name == "disconnect":
        p.drawEllipse(QRectF(10, 16, 28, 28))
        p.drawEllipse(QRectF(26, 20, 28, 28))
        p.drawLine(12, 54, 52, 10)
    elif name == "refresh":
        p.drawArc(QRectF(12, 12, 40, 40), 30 * 16, 290 * 16)
        _poly(p, [(44, 10), (50, 24), (36, 22)], close=True, fill=False)
    elif name == "language":
        p.drawEllipse(QRectF(10, 10, 44, 44))
        p.drawLine(10, 32, 54, 32)
        p.drawEllipse(QRectF(21, 10, 22, 44))
    elif name in ("help", "about"):
        p.drawEllipse(QRectF(9, 9, 46, 46))
        f = p.font(); f.setPixelSize(30); f.setBold(True); p.setFont(f)
        p.drawText(QRectF(9, 9, 46, 46), Qt.AlignCenter, "?" if name == "help" else "i")
    elif name == "update":
        p.drawArc(QRectF(12, 12, 40, 40), 30 * 16, 150 * 16)
        p.drawArc(QRectF(12, 12, 40, 40), 210 * 16, 150 * 16)
        _poly(p, [(44, 8), (50, 22), (36, 20)], close=True, fill=False)
        _poly(p, [(20, 56), (14, 42), (28, 44)], close=True, fill=False)
    elif name == "log_clear":
        p.drawRoundedRect(QRectF(12, 18, 40, 34), 4, 4)
        p.drawLine(12, 30, 52, 30)
        p.drawLine(26, 10, 38, 10)
        p.drawLine(32, 10, 32, 18)
    elif name == "select_all":
        p.drawRoundedRect(QRectF(10, 10, 44, 44), 6, 6)
        p.drawLine(20, 33, 29, 42); p.drawLine(29, 42, 45, 23)
    elif name == "invert":
        p.drawLine(12, 22, 48, 22); p.drawLine(40, 14, 48, 22); p.drawLine(40, 30, 48, 22)
        p.drawLine(52, 42, 16, 42); p.drawLine(24, 34, 16, 42); p.drawLine(24, 50, 16, 42)
    elif name == "none":
        p.drawLine(16, 16, 48, 48); p.drawLine(48, 16, 16, 48)
    elif name == "range":
        p.drawLine(14, 12, 14, 52); p.drawLine(50, 12, 50, 52)
        p.drawLine(14, 32, 50, 32)
        p.drawLine(22, 24, 14, 32); p.drawLine(22, 40, 14, 32)
        p.drawLine(42, 24, 50, 32); p.drawLine(42, 40, 50, 32)
    elif name == "chip":
        p.drawRoundedRect(QRectF(16, 16, 32, 32), 4, 4)
        for v in (24, 32, 40):
            p.drawLine(v, 8, v, 16); p.drawLine(v, 48, v, 56)
            p.drawLine(8, v, 16, v); p.drawLine(48, v, 56, v)
    elif name == "exit":
        p.drawLine(32, 10, 32, 36); p.drawLine(22, 27, 32, 37); p.drawLine(42, 27, 32, 37)
        p.drawLine(14, 28, 14, 52); p.drawLine(14, 52, 50, 52); p.drawLine(50, 52, 50, 28)
    else:
        p.drawEllipse(QRectF(10, 10, 44, 44))
        p.drawLine(20, 32, 44, 32)
    p.end()
    return QIcon(pm)
