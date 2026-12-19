# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Unified lookup for files shipped next to the application.

Source runs resolve from the project root; PyInstaller bundles resolve from
the temporary extraction directory (``sys._MEIPASS``) and the executable
directory (including the ``_internal`` onedir layout); pip/wheel installs
resolve from ``<prefix>/share/emberdap``.
"""
from __future__ import annotations

import sys
from pathlib import Path

from ..support.paths import share_data_dirs


def resource_roots() -> list[Path]:
    """Return existing candidate roots, most specific first."""
    roots: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass))
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        roots.extend([exe_dir, exe_dir / "_internal"])
    # Source tree: src/emberdap/gui/resources.py -> project root.
    try:
        roots.append(Path(__file__).resolve().parents[3])
    except (IndexError, OSError):
        pass
    roots.extend(share_data_dirs())
    seen: set[Path] = set()
    out: list[Path] = []
    for root in roots:
        try:
            if root in seen or not root.exists():
                continue
            seen.add(root)
            out.append(root)
        except OSError:
            continue
    return out


def find_resource(*relative_paths: str) -> Path | None:
    """Return the first existing file matching any relative path."""
    for root in resource_roots():
        for rel in relative_paths:
            candidate = root / rel
            if candidate.is_file():
                return candidate
    return None


__all__ = ["resource_roots", "find_resource"]
