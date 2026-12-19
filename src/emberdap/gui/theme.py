# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Light blue/white theme (default) and an optional dark theme stylesheet."""
from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QPolygonF

_THEME_ASSET_DIR: Path | None = None


def ensure_theme_assets() -> dict[str, str]:
    """Generate tiny PNG assets (arrows, check mark, tab-close icons) for QSS url()."""
    d = _theme_asset_dir()
    chevron = d / "chevron-down.png"
    chevron_dark = d / "chevron-down-orange.png"
    check = d / "checkmark.png"
    tab_close = d / "tab-close-light.png"
    tab_close_hover = d / "tab-close-light-hover.png"
    tab_close_dark = d / "tab-close-dark.png"
    tab_close_dark_hover = d / "tab-close-dark-hover.png"
    if not chevron.is_file():
        pm = QPixmap(32, 32)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#4a6788"))
        p.drawPolygon(QPolygonF([QPointF(4, 10), QPointF(28, 10), QPointF(16, 24)]))
        p.end()
        pm.save(str(chevron), "PNG")
    if not chevron_dark.is_file():
        pm = QPixmap(32, 32)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffb04d"))
        p.drawPolygon(QPolygonF([QPointF(4, 10), QPointF(28, 10), QPointF(16, 24)]))
        p.end()
        pm.save(str(chevron_dark), "PNG")
    if not check.is_file():
        pm = QPixmap(32, 32)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(QColor("#ffffff"), 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.drawLine(QPointF(6, 17), QPointF(13, 24))
        p.drawLine(QPointF(13, 24), QPointF(26, 8))
        p.end()
        pm.save(str(check), "PNG")
    def _make_close(path: Path, color: str) -> None:
        if path.is_file():
            return
        pm = QPixmap(28, 28)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setPen(QPen(QColor(color), 2.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawLine(8, 8, 20, 20)
        p.drawLine(20, 8, 8, 20)
        p.end()
        pm.save(str(path), "PNG")
    _make_close(tab_close, "#6b829e")
    _make_close(tab_close_hover, "#2563eb")
    _make_close(tab_close_dark, "#c9ad8e")
    _make_close(tab_close_dark_hover, "#ff9c33")
    return {
        "chevron": chevron.as_posix(),
        "chevron_dark": chevron_dark.as_posix(),
        "check": check.as_posix(),
        "tab_close": tab_close.as_posix(),
        "tab_close_hover": tab_close_hover.as_posix(),
        "tab_close_dark": tab_close_dark.as_posix(),
        "tab_close_dark_hover": tab_close_dark_hover.as_posix(),
    }


def _theme_asset_dir() -> Path:
    """Private per-process temporary directory for generated QSS images.

    On POSIX systems ``/tmp`` is shared between users; a predictable fixed
    path could be pre-created by another user or be a symlink. ``mkdtemp``
    creates a mode-0700 directory atomically, and it is removed on exit.
    """
    global _THEME_ASSET_DIR
    if _THEME_ASSET_DIR is not None and _THEME_ASSET_DIR.is_dir():
        return _THEME_ASSET_DIR
    directory = Path(tempfile.mkdtemp(prefix="emberdap-ui-"))
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    atexit.register(shutil.rmtree, directory, True)
    _THEME_ASSET_DIR = directory
    return directory


def get_qss(dark: bool = False) -> str:
    assets = ensure_theme_assets()
    qss = DARK_QSS if dark else LIGHT_QSS
    arrow = assets["chevron_dark"] if dark else assets["chevron"]
    close = assets["tab_close_dark"] if dark else assets["tab_close"]
    close_hover = assets["tab_close_dark_hover"] if dark else assets["tab_close_hover"]
    return (qss.replace("@CHEVRON@", arrow)
               .replace("@CHECKMARK@", assets["check"])
               .replace("@TABCLOSE@", close)
               .replace("@TABCLOSE_HOVER@", close_hover))


LIGHT_QSS = """
* {
    font-family: "Microsoft YaHei UI", "Segoe UI", "Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC", "WenQuanYi Micro Hei", "Droid Sans Fallback", sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog { background-color: #eef4fb; color: #1f2d3d; }
QWidget#central { background-color: #eef4fb; }
QWidget#headerBar, QWidget#leftPanel, QWidget#rightPanel { background: transparent; }

QMenuBar { background: #ffffff; color: #1e3a5f; padding: 2px 8px; border-bottom: 1px solid #dbe4ef; }
QMenuBar::item { padding: 4px 9px; border-radius: 6px; background: transparent; }
QMenuBar::item:selected { background: #e8f1fd; color: #1d4ed8; }
QMenu { background: #ffffff; border: 1px solid #dbe4ef; border-radius: 8px; padding: 4px; }
QMenu::item { padding: 6px 24px 6px 12px; border-radius: 5px; }
QMenu::item:selected { background: #e8f1fd; color: #1d4ed8; }
QWidget#autoResetMenuItem:hover { background: #e8f1fd; border-radius: 5px; }
QMenu::separator { height: 1px; background: #e6edf6; margin: 4px 8px; }

QToolBar { background: #ffffff; border: none; border-bottom: 1px solid #dbe4ef; spacing: 2px; padding: 6px 10px; }
QToolBar::separator { width: 1px; background: #e1e9f3; margin: 8px 6px; }
QToolButton { background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 3px 6px; color: #27476b; font-size: 12px; }
QToolButton:hover { background: #e8f1fd; border-color: #cfe0f7; color: #1d4ed8; }
QToolButton:pressed, QToolButton:checked { background: #d6e7fc; border-color: #a9c8ef; color: #1d4ed8; }

QLabel { background: transparent; color: #1f2d3d; font-weight: 400; }
QLabel#appTitle { font-size: 19px; font-weight: 700; color: #1d4ed8; }
QLabel#appSubtitle { font-size: 12px; color: #5b7695; padding-bottom: 2px; }
QLabel#cardTitle { font-weight: 600; color: #1e3a5f; }
QFrame#logCard { background: #ffffff; border: 1px solid #dbe4ef; border-radius: 10px; }
QLabel#versionBadge { background: #e8f1fd; color: #2563eb; border: 1px solid #cfe0f7; border-radius: 10px; padding: 2px 10px; font-size: 11px; font-weight: 600; }
QLabel#rowLabel { color: #5b7695; font-size: 12px; font-weight: 600; }
QLabel#statCard { background: #f5f9ff; border: 1px solid #dbe8f8; border-radius: 8px; padding: 7px 8px; color: #1e3a5f; font-weight: 600; font-size: 12px; }
QLabel#warningLabel { color: #b45309; font-weight: 600; }

QGroupBox {
    background: transparent; border: 1px solid #dbe4ef; border-radius: 10px;
    margin-top: 10px; padding: 8px 8px 6px 8px; font-weight: 600; color: #1e3a5f;
}
QGroupBox::title {
    subcontrol-origin: margin; subcontrol-position: top left; left: 8px;
    padding: 0 6px; color: #1e3a5f; background-color: #eef4fb; border-radius: 4px;
}

QLineEdit, QComboBox, QSpinBox, QListWidget, QTableWidget, QPlainTextEdit {
    background: #ffffff; border: 1px solid #cfdced; border-radius: 6px;
    padding: 3px 5px; color: #1f2d3d; selection-background-color: #2563eb; selection-color: #ffffff;
}
QComboBox { padding: 3px 8px 3px 6px; combobox-popup: 0; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QListWidget:focus, QTableWidget:focus, QPlainTextEdit:focus {
    border: 1px solid #2563eb;
}
QComboBox::drop-down {
    border: none; width: 16px; subcontrol-origin: padding; subcontrol-position: top right;
}
QComboBox::down-arrow { image: url(@CHEVRON@); width: 9px; height: 9px; }
QCheckBox { background: transparent; spacing: 6px; color: #1f2d3d; }
QCheckBox::indicator {
    width: 16px; height: 16px; border: 1px solid #9fb8d6; border-radius: 4px; background: #ffffff;
}
QCheckBox::indicator:hover { border-color: #2563eb; }
QCheckBox::indicator:checked { background: #2563eb; border-color: #2563eb; image: url(@CHECKMARK@); }
QCheckBox::indicator:disabled { background: #f2f6fb; border-color: #d6e0ed; }
QCheckBox#autoResetCheck { spacing: 0px; padding: 0px; }
QComboBox QAbstractItemView {
    background: #ffffff; border: 1px solid #cfdced; outline: 0; padding: 2px;
    selection-background-color: #e8f1fd; selection-color: #1d4ed8;
}
QComboBox QAbstractItemView::item { min-height: 24px; padding: 3px 8px; }
QComboBox QAbstractItemView QScrollBar:vertical {
    background: #f3f7fc; width: 10px; margin: 2px; border-radius: 5px;
}
QComboBox QAbstractItemView QScrollBar::handle:vertical {
    background: #a9c2e0; border-radius: 4px; min-height: 22px;
}
QComboBox QAbstractItemView QScrollBar::add-line:vertical,
QComboBox QAbstractItemView QScrollBar::sub-line:vertical { height: 0; }
QListWidget { padding: 2px; }
QListWidget::item { padding: 4px 6px; border-radius: 4px; }
QListWidget::item:selected { background: #e8f1fd; color: #1d4ed8; }
QListWidget::item:hover { background: #f3f8ff; }
QListWidget#searchPopup {
    background: #ffffff; border: 1px solid #cfdced; border-radius: 8px; padding: 4px; outline: 0;
}
QListWidget#searchPopup::item { padding: 5px 8px; border-radius: 4px; }
QListWidget#searchPopup::item:selected { background: #e8f1fd; color: #1d4ed8; }
QListWidget#searchPopup::item:hover { background: #f3f8ff; }

QTableWidget { gridline-color: #d5e2f1; alternate-background-color: #f8fbff; border-radius: 8px; }
QTableWidget::item { padding: 4px 6px; }
QTableWidget::item:selected { background: #e8f1fd; color: #1d4ed8; }
QHeaderView::section {
    background: #eef5fd; color: #1e3a5f; border: none;
    border-bottom: 1px solid #dbe4ef; border-right: 1px solid #c7d8ec;
    padding: 7px 8px; font-weight: 600;
}
QHeaderView::section:last { border-right: none; }
QTableCornerButton::section { background: #eef5fd; border: none; }

QPushButton {
    background: #ffffff; border: 1px solid #c7d8ec; border-radius: 6px;
    padding: 5px 10px; color: #24507a; font-weight: 500;
}
QPushButton:hover { background: #e8f1fd; border-color: #9fc3ee; color: #1d4ed8; }
QPushButton:pressed { background: #d6e7fc; }
QPushButton:disabled { background: #f4f7fb; color: #a3b3c6; border-color: #e1e9f2; }
QPushButton#primaryButton { background: #2563eb; color: #ffffff; border: 1px solid #2563eb; font-weight: 600; }
QPushButton#primaryButton:hover { background: #1d4ed8; border-color: #1d4ed8; }
QPushButton#primaryButton:disabled { background: #a9c4fb; border-color: #a9c4fb; color: #ffffff; }
QPushButton#subtleButton { background: #f8fbff; }
QPushButton#subtleButton:hover { background: #e8f1fd; }
QPushButton#smallButton { padding: 3px 6px; font-size: 12px; }
QPushButton#smallButton:hover { background: #e8f1fd; }

QPlainTextEdit#logView {
    font-family: "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace;
    font-size: 12px; background: #ffffff; color: #26415e;
}
QScrollArea#sideScroll { background: transparent; border: none; }
QWidget#sideViewport { background: transparent; }

QStatusBar { background: #ffffff; color: #5b7695; border-top: 1px solid #dbe4ef; }
QStatusBar::item { border: none; }
QToolTip { background: #1e3a5f; color: #ffffff; border: none; padding: 4px 6px; border-radius: 4px; }

QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #c9d9ec; border-radius: 4px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #9fbde2; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #c9d9ec; border-radius: 4px; min-width: 24px; }
QScrollBar::handle:horizontal:hover { background: #9fbde2; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }

QWidget#docPanel { background: transparent; }
QStackedWidget { background: transparent; }
QWidget#placeholderCard { background: #ffffff; border: 1px solid #dbe4ef; border-radius: 10px; }
QLabel#placeholderTitle { font-size: 16px; font-weight: 700; color: #1e3a5f; }
QLabel#placeholderSubtitle { font-size: 12px; color: #6b829e; }
QTabWidget#docTabs::pane {
    background: #ffffff; border: 1px solid #dbe4ef; border-radius: 10px; top: -1px;
}
QTabWidget#docTabs::tab-bar { left: 0px; }
QTabWidget#docTabs QTabBar { qproperty-drawBase: 0; background: transparent; }
QTabBar::tab {
    background: #eef4fb; color: #4a6788; border: 1px solid #dbe4ef; border-bottom: none;
    border-top-left-radius: 8px; border-top-right-radius: 8px;
    padding: 6px 12px; margin-right: 3px;
}
QTabBar::tab:selected { background: #ffffff; color: #1d4ed8; font-weight: 600; border-color: #c7d9f1; }
QTabBar::tab:hover:!selected { background: #e3effc; }
QTabBar::close-button {
    image: url(@TABCLOSE@); width: 16px; height: 16px;
    subcontrol-position: right; margin: 0px 5px 0px 3px; border-radius: 4px;
}
QTabBar::close-button:hover { image: url(@TABCLOSE_HOVER@); background: #e8f1fd; }
QWidget#hexToolbar { background: #f8fbff; border-bottom: 1px solid #e8eef6; }
QPlainTextEdit#hexView {
    border: none; background: #ffffff; color: #26415e;
    font-family: "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace; font-size: 11px;
    padding: 4px;
}
QPushButton#miniButton { padding: 2px 5px; font-size: 12px; }
QPushButton#modeButton { padding: 2px 3px; font-size: 12px; }
QPushButton#modeButton:checked { background: #2563eb; color: #ffffff; border-color: #2563eb; }
QPushButton#modeButton:hover:!checked { background: #e8f1fd; }
"""

DARK_QSS = """
* {
    font-family: "Microsoft YaHei UI", "Segoe UI", "Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC", "WenQuanYi Micro Hei", "Droid Sans Fallback", sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog { background-color: #12100d; color: #f2e8dc; }
QWidget#central { background-color: #12100d; }
QWidget#headerBar, QWidget#leftPanel, QWidget#rightPanel { background: transparent; }

QMenuBar { background: #1a1612; color: #ffb866; padding: 2px 8px; border-bottom: 1px solid #3a2c1f; }
QMenuBar::item { padding: 4px 9px; border-radius: 6px; background: transparent; }
QMenuBar::item:selected { background: #3b2a17; color: #ff9f2e; }
QMenu { background: #1f1a15; color: #f2e8dc; border: 1px solid #4a3726; border-radius: 8px; padding: 4px; }
QMenu::item { padding: 6px 24px 6px 12px; border-radius: 5px; }
QMenu::item:selected { background: #3b2a17; color: #ffb04d; }
QWidget#autoResetMenuItem:hover { background: #3b2a17; border-radius: 5px; }
QMenu::separator { height: 1px; background: #3a2c1f; margin: 4px 8px; }

QToolBar { background: #1a1612; border: none; border-bottom: 1px solid #3a2c1f; spacing: 2px; padding: 6px 10px; }
QToolBar::separator { width: 1px; background: #3a2c1f; margin: 8px 6px; }
QToolButton { background: transparent; border: 1px solid transparent; border-radius: 8px; padding: 3px 6px; color: #f0d8ba; font-size: 12px; }
QToolButton:hover { background: #33261a; border-color: #6b4a28; color: #ffb866; }
QToolButton:pressed, QToolButton:checked { background: #4a321b; border-color: #c27a2b; color: #ffd08a; }

QLabel { background: transparent; color: #f2e8dc; font-weight: 400; }
QLabel#appTitle { font-size: 19px; font-weight: 700; color: #ff9f2e; }
QLabel#appSubtitle { font-size: 12px; color: #c9ad8e; padding-bottom: 2px; }
QLabel#cardTitle { font-weight: 600; color: #ffb866; }
QLabel#versionBadge { background: #3a2816; color: #ffb35c; border: 1px solid #6b4a28; border-radius: 10px; padding: 2px 10px; font-size: 11px; font-weight: 600; }
QLabel#rowLabel { color: #c9ad8e; font-size: 12px; font-weight: 600; }
QLabel#statCard { background: #1f1a15; border: 1px solid #3d2f22; border-radius: 8px; padding: 7px 8px; color: #ffcf99; font-weight: 600; font-size: 12px; }
QLabel#warningLabel { color: #ffb04d; font-weight: 600; }
QLabel#placeholderTitle { font-size: 16px; font-weight: 700; color: #ffb866; }
QLabel#placeholderSubtitle { font-size: 12px; color: #c9ad8e; }

QGroupBox {
    background: transparent; border: 1px solid #3d2f22; border-radius: 10px;
    margin-top: 10px; padding: 8px 8px 6px 8px; font-weight: 600; color: #ffb866;
}
QGroupBox::title {
    subcontrol-origin: margin; subcontrol-position: top left; left: 8px;
    padding: 0 6px; color: #ffb866; background-color: #12100d; border-radius: 4px;
}

QLineEdit, QComboBox, QSpinBox, QListWidget, QTableWidget, QPlainTextEdit {
    background: #1b1713; border: 1px solid #4a3726; border-radius: 6px;
    padding: 3px 5px; color: #f2e8dc; selection-background-color: #c9741f; selection-color: #12100d;
}
QComboBox { padding: 3px 8px 3px 6px; combobox-popup: 0; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QListWidget:focus, QTableWidget:focus, QPlainTextEdit:focus {
    border: 1px solid #ff9f2e;
}
QComboBox::drop-down {
    border: none; width: 16px; subcontrol-origin: padding; subcontrol-position: top right;
}
QComboBox::down-arrow { image: url(@CHEVRON@); width: 9px; height: 9px; }
QComboBox QAbstractItemView {
    background: #1f1a15; color: #f2e8dc; border: 1px solid #5a4029; outline: 0; padding: 2px;
    selection-background-color: #3d2a17; selection-color: #ffb04d;
}
QComboBox QAbstractItemView::item { min-height: 24px; padding: 3px 8px; }
QComboBox QAbstractItemView QScrollBar:vertical {
    background: #181410; width: 10px; margin: 2px; border-radius: 5px;
}
QComboBox QAbstractItemView QScrollBar::handle:vertical {
    background: #b97932; border-radius: 4px; min-height: 22px;
}
QComboBox QAbstractItemView QScrollBar::add-line:vertical,
QComboBox QAbstractItemView QScrollBar::sub-line:vertical { height: 0; }

QCheckBox { background: transparent; spacing: 6px; color: #f2e8dc; }
QCheckBox::indicator {
    width: 16px; height: 16px; border: 1px solid #8a6a45; border-radius: 4px; background: #1b1713;
}
QCheckBox::indicator:hover { border-color: #ff9f2e; }
QCheckBox::indicator:checked { background: #ff8c1a; border-color: #ff8c1a; image: url(@CHECKMARK@); }
QCheckBox::indicator:disabled { background: #241f1a; border-color: #3d2f22; }
QCheckBox#autoResetCheck { spacing: 0px; padding: 0px; }

QListWidget { padding: 2px; }
QListWidget::item { padding: 4px 6px; border-radius: 4px; }
QListWidget::item:selected { background: #3d2a17; color: #ffb04d; }
QListWidget::item:hover { background: #2e251c; }
QListWidget#searchPopup {
    background: #1f1a15; border: 1px solid #5a4029; border-radius: 8px; padding: 4px; outline: 0;
}
QListWidget#searchPopup::item { padding: 5px 8px; border-radius: 4px; }
QListWidget#searchPopup::item:selected { background: #3d2a17; color: #ffb04d; }
QListWidget#searchPopup::item:hover { background: #2e251c; }

QTableWidget { gridline-color: #453428; alternate-background-color: #1b1713; border-radius: 8px; }
QTableWidget::item { padding: 4px 6px; }
QTableWidget::item:selected { background: #3d2a17; color: #ffb04d; }
QHeaderView::section {
    background: #261e16; color: #ffb866; border: none;
    border-bottom: 1px solid #3d2f22; border-right: 1px solid #5a4029;
    padding: 7px 8px; font-weight: 600;
}
QHeaderView::section:last { border-right: none; }
QTableCornerButton::section { background: #261e16; border: none; }

QPushButton {
    background: #221c16; border: 1px solid #5a4029; border-radius: 6px;
    padding: 5px 10px; color: #f2e8dc; font-weight: 500;
}
QPushButton:hover { background: #33261a; border-color: #c27a2b; color: #ffb866; }
QPushButton:pressed { background: #4a321b; }
QPushButton:disabled { background: #191512; color: #7d6a57; border-color: #33281e; }
QPushButton#primaryButton { background: #ff8c1a; color: #16120e; border: 1px solid #ff8c1a; font-weight: 700; }
QPushButton#primaryButton:hover { background: #ffa640; border-color: #ffa640; }
QPushButton#primaryButton:disabled { background: #6b4a28; border-color: #6b4a28; color: #d6b48c; }
QPushButton#subtleButton { background: #1c1712; }
QPushButton#subtleButton:hover { background: #33261a; }
QPushButton#smallButton { padding: 3px 6px; font-size: 12px; }
QPushButton#smallButton:hover { background: #33261a; }

QPlainTextEdit#logView {
    font-family: "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace;
    font-size: 12px; background: #17130f; color: #f0dcc4;
}
QScrollArea#sideScroll { background: transparent; border: none; }
QWidget#sideViewport { background: transparent; }

QStatusBar { background: #1a1612; color: #c9ad8e; border-top: 1px solid #3a2c1f; }
QStatusBar::item { border: none; }
QToolTip { background: #ff8c1a; color: #16120e; border: none; padding: 4px 6px; border-radius: 4px; }

QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #6b4f35; border-radius: 4px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #a0703f; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #6b4f35; border-radius: 4px; min-width: 24px; }
QScrollBar::handle:horizontal:hover { background: #a0703f; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }

QWidget#docPanel { background: transparent; }
QStackedWidget { background: transparent; }
QWidget#placeholderCard { background: #1b1713; border: 1px solid #3d2f22; border-radius: 10px; }
QTabWidget#docTabs::pane {
    background: #1b1713; border: 1px solid #3d2f22; border-radius: 10px; top: -1px;
}
QTabWidget#docTabs::tab-bar { left: 0px; }
QTabWidget#docTabs QTabBar { qproperty-drawBase: 0; background: transparent; }
QTabBar::tab {
    background: #241d16; color: #c9ad8e; border: 1px solid #3d2f22; border-bottom: none;
    border-top-left-radius: 8px; border-top-right-radius: 8px;
    padding: 6px 12px; margin-right: 3px;
}
QTabBar::tab:selected { background: #1b1713; color: #ffb04d; font-weight: 600; border-color: #6b4a28; }
QTabBar::tab:hover:!selected { background: #2f2419; }
QTabBar::close-button {
    image: url(@TABCLOSE@); width: 16px; height: 16px;
    subcontrol-position: right; margin: 0px 5px 0px 3px; border-radius: 4px;
}
QTabBar::close-button:hover { image: url(@TABCLOSE_HOVER@); background: #3d2a17; }
QWidget#hexToolbar { background: #201a14; border-bottom: 1px solid #33281e; }
QPlainTextEdit#hexView {
    border: none; background: #17130f; color: #f0dcc4;
    font-family: "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace; font-size: 11px;
    padding: 4px;
}
QPushButton#miniButton { padding: 2px 5px; font-size: 12px; }
QPushButton#modeButton { padding: 2px 3px; font-size: 12px; }
QPushButton#modeButton:checked { background: #ff8c1a; color: #16120e; border-color: #ff8c1a; }
QPushButton#modeButton:hover:!checked { background: #33261a; }
"""

__all__ = [
    "LIGHT_QSS",
    "DARK_QSS",
    "ensure_theme_assets",
    "get_qss",
    "disable_tooltip_animation",
]


def disable_tooltip_animation(app=None) -> None:
    """Disable Qt's tooltip show animation (avoids a tooltip flash on show).

    Qt 6.12's ``UI_AnimateTooltip`` effect first shows a temporary tooltip
    window and then swaps it for the final drop-shadow window, which appears
    as a flash after the reveal animation.  Showing the final window directly
    keeps QToolTip styling intact without the flicker.
    """
    if app is None:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
    if app is None:
        return
    for name in ("UI_AnimateTooltip", "UI_FadeTooltip"):
        effect = getattr(Qt, name, None)
        if effect is None:
            continue
        try:
            app.setEffectEnabled(effect, False)
        except Exception:  # noqa: BLE001
            pass
