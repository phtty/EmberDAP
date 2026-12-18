# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Small shared helpers for the support subsystem."""
from __future__ import annotations

from typing import Any


def to_int(value: Any, default: int = 0) -> int:
    """Best-effort integer conversion for runtime/profile numeric values.

    Accepts integers, booleans (as 0/1) and strings in decimal/hex notation.
    Invalid or missing values return *default*.
    """
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if value is None:
        return default
    try:
        return int(str(value).strip(), 0)
    except (TypeError, ValueError):
        return default
