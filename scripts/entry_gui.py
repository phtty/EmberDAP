# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""PyInstaller / source entry point for the EmberDAP GUI."""
from __future__ import annotations


def main() -> int:
    from emberdap.gui import run_gui

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
