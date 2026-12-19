# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Platform-specific Qt UI policy (window flags and default fonts).

Windows and macOS keep the original tool-window behavior. Qt's Wayland, XCB
and headless/offscreen platforms handle ``Qt.Tool`` inconsistently (Wayland
activates and steals focus, offscreen never maps it), so Linux uses a
lightweight ``Qt.Popup`` which behaves consistently across
Wayland/X11/offscreen.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtWidgets import QApplication

from ..branding import APP_NAME

_LEGACY_POPUP_PLATFORMS = frozenset({"windows", "cocoa"})
DESKTOP_FILE_NAME = "io.github.phtty.EmberDAP"

_FONT_FAMILIES_BY_OS = {
    "win32": ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"),
    "darwin": ("PingFang SC", "Helvetica Neue", "Arial"),
    "linux": (
        "Noto Sans CJK SC",
        "Noto Sans SC",
        "Source Han Sans SC",
        "WenQuanYi Micro Hei",
        "Droid Sans Fallback",
        "Microsoft YaHei UI",
        "DejaVu Sans",
    ),
}

DEFAULT_UI_FONT_FAMILIES = (
    "Microsoft YaHei UI",
    "Segoe UI",
    "Noto Sans CJK SC",
    "Noto Sans SC",
    "WenQuanYi Micro Hei",
    "DejaVu Sans",
)


@dataclass(frozen=True)
class UiPlatformPolicy:
    """Qt window/font decisions for one OS and Qt platform plugin."""

    os_name: str = sys.platform
    platform_name: str = ""

    @classmethod
    def current(cls) -> "UiPlatformPolicy":
        platform_name = (
            QGuiApplication.platformName() if QGuiApplication.instance() else ""
        )
        return cls(os_name=sys.platform, platform_name=platform_name)

    @property
    def uses_lightweight_popups(self) -> bool:
        """Whether top-level popups must avoid activating a native window.

        Qt Wayland implements ``Qt.Tool`` as a regular toplevel that takes
        focus when mapped; ``Qt.Popup`` maps to an xdg_popup that does not
        disturb the parent window. Offscreen/minimal never map tool windows,
        and XCB popup behavior is improved by using the same lightweight
        popup consistently across Linux Qt platforms.
        """
        name = self.platform_name.strip().lower()
        return name not in _LEGACY_POPUP_PLATFORMS

    def search_popup_flags(self) -> Qt.WindowType:
        """Return the window flags for the chip search completion popup."""
        flags = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
        if self.uses_lightweight_popups:
            return Qt.Popup | flags
        return Qt.Tool | flags | Qt.WindowDoesNotAcceptFocus

    @property
    def can_position_windows(self) -> bool:
        """Wayland clients cannot move top-level windows themselves."""
        return not self.platform_name.strip().lower().startswith("wayland")

    def configure_application(self, app: QApplication) -> None:
        """Set application identity used by QSettings, WM_CLASS and Wayland app_id."""
        app.setApplicationName(APP_NAME)
        app.setOrganizationName(APP_NAME)
        app.setApplicationDisplayName(APP_NAME)
        app.setDesktopFileName(DESKTOP_FILE_NAME)

    def preferred_font_families(self) -> tuple[str, ...]:
        """Return UI font families in preference order for this OS."""
        return _FONT_FAMILIES_BY_OS.get(self.os_name, DEFAULT_UI_FONT_FAMILIES)

    def apply_application_font(self, app: QApplication, point_size: int = 9) -> None:
        """Select the first installed preferred family as the application font.

        Falls back to Qt's default application font when none of the preferred
        families are available, instead of forcing a missing family name.
        """
        available = set(QFontDatabase.families())
        for family in self.preferred_font_families():
            if family in available:
                font = QFont(family)
                font.setPointSize(point_size)
                app.setFont(font)
                return
        font = QFont()
        font.setPointSize(point_size)
        app.setFont(font)


__all__ = [
    "DEFAULT_UI_FONT_FAMILIES",
    "DESKTOP_FILE_NAME",
    "UiPlatformPolicy",
]
