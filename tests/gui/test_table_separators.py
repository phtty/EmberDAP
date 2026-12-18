# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""GUI regression test: table column separators in light and dark themes.

Renders the real OptionBytesDialog and SupportPacksDialog offscreen-safe and
samples the grabbed pixels at every adjacent header/body column boundary to
verify visible vertical separators (accounting for devicePixelRatio).
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "gui"))
from _common import ASSETS, OUT  # noqa: E402

sys.path.insert(0, str(ROOT / "src"))
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtGui import QColor, QPixmap  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractItemView, QApplication, QComboBox, QHeaderView, QLineEdit,
)

from emberdap.gui.option_bytes_dialog import OptionBytesDialog  # noqa: E402
from emberdap.gui.support_packs_dialog import SupportPacksDialog  # noqa: E402
from emberdap.gui.theme import get_qss  # noqa: E402

PACK_SPECS = [
    ("VendorA.Alpha_DFP.1.0.0.pack", "Alpha DFP", "VendorA", "1.0.0", 10, 2),
    ("VendorB.Beta_DFP.2.0.0.pack", "Beta DFP", "VendorB", "2.0.0", 20, 4),
    ("VendorC.Gamma_DFP.3.0.0.pack", "Gamma DFP", "VendorC", "3.0.0", 30, 6),
]

THEMES = {
    "light": {
        "dark": False,
        "header_bg": "#eef5fd",
        "header_sep": "#c7d8ec",
        "cell_bg": "#ffffff",
        "alt_bg": "#f8fbff",
        "grid": "#d5e2f1",
        "selected_bg": "#e8f1fd",
    },
    "dark": {
        "dark": True,
        "header_bg": "#261e16",
        "header_sep": "#5a4029",
        "cell_bg": "#1b1713",
        "alt_bg": "#1b1713",
        "grid": "#453428",
        "selected_bg": "#3d2a17",
    },
}


class _StubRegistry:
    def __init__(self) -> None:
        self.errors: list[tuple[Path, str]] = []


class _StubDatabase:
    def __init__(self, details: list[dict]) -> None:
        self._details = details
        self.registry = _StubRegistry()

    def profile_details(self) -> list[dict]:
        return list(self._details)

    def stats(self) -> dict:
        return {"models": 60, "vendors": 3, "series": 3}


class _StubManager:
    """Minimal SupportPackManager stand-in backed by a temporary directory."""

    def __init__(self, packs_dir: Path) -> None:
        self.packs_dir = Path(packs_dir)
        self.packs_dir.mkdir(parents=True, exist_ok=True)
        self.details: dict[str, dict] = {}

    def add_pack(self, filename: str, name: str, vendor: str, version: str,
                 device_count: int, supported_count: int) -> Path:
        path = self.packs_dir / filename
        path.write_bytes(b"dummy pack")
        self.details[str(path)] = {
            "path": path,
            "name": name,
            "vendor": vendor,
            "version": version,
            "device_count": device_count,
            "supported_count": supported_count,
        }
        return path

    def pack_files(self) -> list[Path]:
        return sorted(self.packs_dir.glob("*.pack"))

    def database(self) -> _StubDatabase:
        return _StubDatabase(list(self.details.values()))


def _color(value: str | QColor) -> QColor:
    return value if isinstance(value, QColor) else QColor(value)


def _dist(a: str | QColor, b: str | QColor) -> int:
    ca, cb = _color(a), _color(b)
    return (
        abs(ca.red() - cb.red())
        + abs(ca.green() - cb.green())
        + abs(ca.blue() - cb.blue())
    )


def _pixel_at(img, dpr: float, x: float, y: float) -> QColor:
    px = int(round(x * dpr))
    py = int(round(y * dpr))
    px = max(0, min(img.width() - 1, px))
    py = max(0, min(img.height() - 1, py))
    return img.pixelColor(px, py)


def _best_separator_near(
    img, dpr: float, x_logical: float, y_logical: float, bg: QColor,
) -> tuple[int, QColor]:
    """Return max color contrast vs bg along a horizontal scanline."""
    cx = int(round(x_logical * dpr))
    cy = int(round(y_logical * dpr))
    radius = max(2, int(round(2 * dpr)) + 1)
    best_dist = -1
    best_color = QColor(bg)
    for px in range(max(0, cx - radius), min(img.width(), cx + radius + 1)):
        for py in (cy, min(img.height() - 1, cy + 1)):
            color = img.pixelColor(px, py)
            d = _dist(color, bg)
            if d > best_dist:
                best_dist = d
                best_color = color
    return best_dist, best_color


def _assert_theme_qss(dark: bool, palette: dict, label: str) -> None:
    qss = get_qss(dark)
    assert f"gridline-color: {palette['grid']};" in qss, label
    assert f"border-right: 1px solid {palette['header_sep']};" in qss, label
    assert "alternate-background-color:" in qss, label


def _assert_header_separators(dialog, img, dpr: float, palette: dict, label: str) -> None:
    table = dialog.table
    header = table.horizontalHeader()
    assert header.isVisible(), f"{label}: header not visible"
    assert table.columnCount() == 5, f"{label}: {table.columnCount()} columns"
    bg = _color(palette["header_bg"])
    for c in range(table.columnCount()):
        assert header.sectionSize(c) > 0, (label, c, header.sectionSize(c))

    # Verify header background sampling matches the active theme.
    bg_pt = header.viewport().mapTo(
        dialog, QPoint(header.sectionViewportPosition(0) + 3, header.height() // 2),
    )
    bg_pixel = _pixel_at(img, dpr, bg_pt.x(), bg_pt.y())
    assert _dist(bg_pixel, bg) <= 6, (label, bg_pixel.name(), palette["header_bg"])

    top = header.viewport().mapTo(dialog, QPoint(0, 0)).y()
    height = header.height()
    for c in range(table.columnCount() - 1):
        boundary_x = header.sectionViewportPosition(c) + header.sectionSize(c) - 1
        bx = header.viewport().mapTo(dialog, QPoint(boundary_x, 0)).x()
        # The separator must run through the interior of the header height.
        for y_logical in range(top + 3, top + height - 3):
            contrast, _ = _best_separator_near(img, dpr, bx, y_logical, bg)
            assert contrast >= 25, (
                f"{label}: missing header separator between col {c}/{c + 1} "
                f"at y={y_logical} (contrast={contrast})"
            )
        mid_pt = header.viewport().mapTo(
            dialog, QPoint(boundary_x, height // 2),
        )
        contrast, color = _best_separator_near(
            img, dpr, mid_pt.x(), mid_pt.y(), bg,
        )
        assert contrast >= 40, (
            f"{label}: weak header separator {c}/{c + 1}: {contrast} "
            f"({color.name()} vs {bg.name()})"
        )


def _assert_body_separators(dialog, img, dpr: float, palette: dict, label: str) -> None:
    table = dialog.table
    header = table.horizontalHeader()
    assert table.showGrid() is True, f"{label}: showGrid disabled"
    bg = _color(palette["cell_bg"])
    row = 0
    y_row = table.rowViewportPosition(row) + table.rowHeight(row) // 2
    # Sample a blank pixel near the top of the cell to confirm cell bg color.
    bg_x = header.sectionViewportPosition(2) + header.sectionSize(2) // 2
    bg_y = table.rowViewportPosition(row) + 4
    bg_pt = table.viewport().mapTo(dialog, QPoint(bg_x, bg_y))
    bg_pixel = _pixel_at(img, dpr, bg_pt.x(), bg_pt.y())
    assert _dist(bg_pixel, bg) <= 6, (label, bg_pixel.name(), palette["cell_bg"])

    for c in range(table.columnCount() - 1):
        boundary_x = header.sectionViewportPosition(c) + header.sectionSize(c) - 1
        pt = table.viewport().mapTo(dialog, QPoint(boundary_x, y_row))
        contrast, color = _best_separator_near(
            img, dpr, pt.x(), pt.y(), bg,
        )
        assert contrast >= 25, (
            f"{label}: missing body separator between col {c}/{c + 1} "
            f"({color.name()} vs {bg.name()}, contrast={contrast})"
        )


def _assert_option_structure(dialog: OptionBytesDialog, label: str) -> None:
    table = dialog.table
    headers = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    assert table.columnCount() == 5, (label, table.columnCount())
    assert headers == ["字段", "类型", "位", "当前值", "说明 / 选项"], headers
    assert not any("路径" in h for h in headers), headers
    assert table.rowCount() >= 2, (label, table.rowCount())
    header = table.horizontalHeader()
    assert header.sectionResizeMode(0) == QHeaderView.Interactive
    assert header.sectionResizeMode(1) == QHeaderView.ResizeToContents
    assert header.sectionResizeMode(2) == QHeaderView.ResizeToContents
    assert header.sectionResizeMode(3) == QHeaderView.Interactive
    assert header.sectionResizeMode(4) == QHeaderView.Stretch
    assert header.stretchLastSection()
    assert table.selectionBehavior() == QAbstractItemView.SelectRows
    assert not table.verticalHeader().isVisible()
    assert table.showGrid()

    widgets = [table.cellWidget(r, 3) for r in range(table.rowCount())]
    assert all(w is not None for w in widgets), "missing value cell widgets"
    assert any(isinstance(w, QComboBox) for w in widgets), "no combo cell widget"
    assert any(isinstance(w, QLineEdit) for w in widgets), "no line-edit cell widget"
    assert all(w.isVisible() and w.width() > 0 and w.height() > 0 for w in widgets)


def _assert_packs_structure(dialog: SupportPacksDialog, paths: list[Path],
                            label: str) -> None:
    table = dialog.table
    headers = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    assert table.columnCount() == 5, (label, table.columnCount())
    assert headers == ["文件名", "支持包名称", "厂商", "版本", "总型号 / 支持型号"], headers
    assert not any("路径" in h for h in headers), headers
    assert table.rowCount() == len(paths), (label, table.rowCount())
    assert table.selectionMode() == QAbstractItemView.ExtendedSelection
    assert table.selectionBehavior() == QAbstractItemView.SelectRows
    header = table.horizontalHeader()
    assert header.sectionResizeMode(0) == QHeaderView.ResizeToContents
    assert header.stretchLastSection()
    assert not table.verticalHeader().isVisible()
    assert table.showGrid()
    assert table.item(0, 0).toolTip() == str(paths[0])
    assert table.item(0, 4).text() == "10 / 2"
    assert "已加载 3 个支持包" in dialog.status_label.text()


def _assert_selection_highlight(
    dialog, app: QApplication, palette: dict, label: str,
) -> QPixmap:
    table = dialog.table
    header = table.horizontalHeader()
    row = 1
    col = 2
    x = header.sectionViewportPosition(col) + header.sectionSize(col) // 2
    y = table.rowViewportPosition(row) + 4

    pm_before = dialog.grab()
    img_before = pm_before.toImage()
    dpr = pm_before.devicePixelRatio()
    pt = table.viewport().mapTo(dialog, QPoint(x, y))
    unselected = _pixel_at(img_before, dpr, pt.x(), pt.y())
    assert _dist(unselected, palette["cell_bg"]) <= 6, (
        label, unselected.name(), palette["cell_bg"],
    )

    table.selectRow(row)
    app.processEvents()
    QTest.qWait(20)
    pm_after = dialog.grab()
    img_after = pm_after.toImage()
    dpr2 = pm_after.devicePixelRatio()
    selected = _pixel_at(img_after, dpr2, pt.x(), pt.y())
    assert _dist(selected, palette["selected_bg"]) <= 8, (
        label, selected.name(), palette["selected_bg"],
    )
    assert _dist(selected, unselected) >= 20, (label, selected.name(), unselected.name())
    return pm_after


def _assert_alternating_row_colors(
    dialog, app: QApplication, palette: dict, label: str,
) -> None:
    table = dialog.table
    header = table.horizontalHeader()
    x = header.sectionViewportPosition(2) + header.sectionSize(2) // 2
    y = table.rowViewportPosition(1) + 4
    table.setAlternatingRowColors(True)
    app.processEvents()
    try:
        pm = dialog.grab()
        img = pm.toImage()
        pt = table.viewport().mapTo(dialog, QPoint(x, y))
        color = _pixel_at(img, pm.devicePixelRatio(), pt.x(), pt.y())
        assert _dist(color, palette["alt_bg"]) <= 6, (
            label, color.name(), palette["alt_bg"],
        )
        # Grid lines remain visible over alternating rows.
        boundary_x = header.sectionViewportPosition(2) + header.sectionSize(2) - 1
        bpt = table.viewport().mapTo(
            dialog, QPoint(boundary_x, table.rowViewportPosition(1)
                           + table.rowHeight(1) // 2),
        )
        contrast, _ = _best_separator_near(
            img, pm.devicePixelRatio(), bpt.x(), bpt.y(), _color(palette["alt_bg"]),
        )
        assert contrast >= 25, (label, "gridline invisible on alternate row", contrast)
    finally:
        table.clearSelection()
        table.setAlternatingRowColors(False)
        app.processEvents()


def _assert_widgets_still_visible(dialog: OptionBytesDialog, label: str) -> None:
    table = dialog.table
    for r in range(table.rowCount()):
        widget = table.cellWidget(r, 3)
        assert widget is not None and widget.isVisible(), (label, r)
        assert widget.width() > 0 and widget.height() > 0, (label, r)


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)

    old_home = os.environ.get("EMBERDAP_HOME")
    old_legacy = os.environ.get("EMBERDAP_LEGACY_ASSETS")
    old_qss = app.styleSheet()
    try:
        with tempfile.TemporaryDirectory(prefix="emberdap_separators_") as td:
            tmp = Path(td)
            os.environ["EMBERDAP_HOME"] = str(tmp / "home")
            os.environ["EMBERDAP_LEGACY_ASSETS"] = "1"
            manager = _StubManager(tmp / "packs")
            paths = [manager.add_pack(*spec) for spec in PACK_SPECS]
            assert all(str(p).startswith(str(tmp)) for p in paths)

            cfg = ASSETS / "json" / "STM32F40xxx_41xxx_OPT.json"
            assert cfg.is_file(), cfg
            chip = SimpleNamespace(model="TEST", algooptb="")
            OUT.mkdir(parents=True, exist_ok=True)

            for theme_name, palette in THEMES.items():
                dark = palette["dark"]
                app.setStyleSheet(get_qss(dark))
                QTest.qWait(30)
                _assert_theme_qss(dark, palette, theme_name)

                opt = OptionBytesDialog(
                    None, cfg, chip, "", 1_000_000, "swd",
                    opt_flm_path=None, db=None, adapter=None,
                )
                try:
                    opt.show()
                    app.processEvents()
                    QTest.qWait(40)
                    label = f"option-{theme_name}"
                    _assert_option_structure(opt, label)
                    pm = opt.grab()
                    img = pm.toImage()
                    dpr = pm.devicePixelRatio()
                    _assert_header_separators(opt, img, dpr, palette, label)
                    _assert_body_separators(opt, img, dpr, palette, label)
                    _assert_alternating_row_colors(opt, app, palette, label)
                    pm.save(str(OUT / f"table-separators-option-{theme_name}.png"))
                    pm_sel = _assert_selection_highlight(opt, app, palette, label)
                    _assert_widgets_still_visible(opt, label)
                    pm_sel.save(
                        str(OUT / f"table-separators-option-{theme_name}-selected.png")
                    )
                finally:
                    opt.close()
                    app.processEvents()

                packs = SupportPacksDialog(None, manager=manager)
                try:
                    packs.show()
                    app.processEvents()
                    QTest.qWait(40)
                    label = f"packs-{theme_name}"
                    _assert_packs_structure(packs, paths, label)
                    pm = packs.grab()
                    img = pm.toImage()
                    dpr = pm.devicePixelRatio()
                    _assert_header_separators(packs, img, dpr, palette, label)
                    _assert_body_separators(packs, img, dpr, palette, label)
                    _assert_alternating_row_colors(packs, app, palette, label)
                    pm.save(str(OUT / f"table-separators-packs-{theme_name}.png"))
                    pm_sel = _assert_selection_highlight(
                        packs, app, palette, label,
                    )
                    assert packs._selected_paths() == [paths[1]]
                    pm_sel.save(
                        str(OUT / f"table-separators-packs-{theme_name}-selected.png")
                    )
                finally:
                    packs.close()
                    app.processEvents()

                print(f"{theme_name} theme: header/body separators OK")
            app.setStyleSheet(get_qss(False))
    finally:
        app.setStyleSheet(old_qss)
        if old_home is None:
            os.environ.pop("EMBERDAP_HOME", None)
        else:
            os.environ["EMBERDAP_HOME"] = old_home
        if old_legacy is None:
            os.environ.pop("EMBERDAP_LEGACY_ASSETS", None)
        else:
            os.environ["EMBERDAP_LEGACY_ASSETS"] = old_legacy
    print("TABLE SEPARATORS TEST OK")


if __name__ == "__main__":
    main()
