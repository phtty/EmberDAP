# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI test: tooltip show animation is disabled to avoid the flash."""
from __future__ import annotations

import sys
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import fixture_home  # noqa: E402

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    # Start with the platform default (enabled) and let MainWindow disable it.
    animate = getattr(Qt, "UI_AnimateTooltip", None)
    fade = getattr(Qt, "UI_FadeTooltip", None)
    if animate is not None:
        app.setEffectEnabled(animate, True)
    if fade is not None:
        app.setEffectEnabled(fade, True)

    with fixture_home():
        from emberdap.gui.main_window import MainWindow

        win = MainWindow()
        try:
            if animate is not None:
                assert not app.isEffectEnabled(animate), (
                    "UI_AnimateTooltip should be disabled to avoid QToolTip flash"
                )
            if fade is not None:
                assert not app.isEffectEnabled(fade), (
                    "UI_FadeTooltip should be disabled to avoid QToolTip flash"
                )
            # Tooltip content on controls remains intact.
            assert win.btn_load_custom_flm.toolTip()
            assert win.algo_list.toolTip()
        finally:
            win.close()
            app.quit()
    print("TOOLTIP ANIMATION TEST OK")


if __name__ == "__main__":
    main()
