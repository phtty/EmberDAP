# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Shared paths for EmberDAP GUI tests."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

# Legacy assets are kept for regression/comparison tests only; normal
# application launches show no chips unless a CMSIS-Pack is imported.
os.environ.setdefault("EMBERDAP_LEGACY_ASSETS", "1")
# Isolate GUI tests from packs imported by the local user profile.
os.environ.setdefault("EMBERDAP_HOME", tempfile.mkdtemp(prefix="emberdap-test-home-"))

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
ASSETS = ROOT / "assets"
FIXTURES = ROOT / "tests" / "fixtures"
OUT = ROOT / "build" / "ui-evidence"
OUT.mkdir(parents=True, exist_ok=True)
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
