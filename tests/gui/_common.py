# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Shared paths and fixture helpers for EmberDAP GUI tests.

Importing this module has no side effects: it does not touch environment
variables, does not create directories and does not write user settings.
Each test wraps its body in :func:`support_fixtures.fixture_home` so a plain
``MainWindow()`` loads the deterministic fixture pack instead of real user
packs, and QSettings is redirected to a temporary INI file.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
TESTS = ROOT / "tests"
FIXTURES = TESTS / "fixtures"
OUT = ROOT / "build" / "ui-evidence"

for _path in (str(SRC), str(TESTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from support_fixtures import (  # noqa: E402
    FIXTURE_FLM,
    FIXTURE_PACK,
    FIXTURE_PACK_NAME,
    FIXTURE_PACKS,
    copy_fixture_packs,
    ensure_ui_evidence_dir,
    fixture_home,
)

__all__ = [
    "ROOT",
    "SRC",
    "FIXTURES",
    "OUT",
    "FIXTURE_FLM",
    "FIXTURE_PACK",
    "FIXTURE_PACK_NAME",
    "FIXTURE_PACKS",
    "fixture_home",
    "copy_fixture_packs",
    "ensure_ui_evidence_dir",
]
