# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""PyInstaller entry point: locate bundled assets next to the executable."""
from __future__ import annotations

import sys
from pathlib import Path


def _assets_dir() -> Path | None:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    for cand in (base / "assets", base.parent / "assets", Path(__file__).resolve().parents[1] / "assets"):
        if (cand / "chips_db.json").is_file():
            return cand
    return None


def main() -> int:
    from daplink_rewrite.gui import run_gui
    return run_gui(assets_dir=_assets_dir())


if __name__ == "__main__":
    raise SystemExit(main())
