# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Shared paths for EmberDAP GUI tests."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
ASSETS = ROOT / "assets"
FIXTURES = ROOT / "tests" / "fixtures"
OUT = ROOT / "build" / "ui-evidence"
OUT.mkdir(parents=True, exist_ok=True)
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
