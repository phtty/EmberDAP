# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Cross-platform helpers for Qt file dialog results."""
from __future__ import annotations

from pathlib import Path


class FileDialogService:
    """Normalizes ``QFileDialog`` results across native and non-native dialogs.

    Linux's portal/GTK/Qt dialogs are case-sensitive and do not reliably append
    the selected filter's extension when the user omits it, unlike the native
    Windows dialog.
    """

    FILTER_SUFFIXES = (
        ("*.bin", ".bin"),
        ("*.ihex", ".ihex"),
        ("*.hex", ".hex"),
        ("*.elf", ".elf"),
        ("*.axf", ".axf"),
        ("*.flm", ".flm"),
        ("*.pack", ".pack"),
    )

    @classmethod
    def ensure_suffix(cls, path: str, selected_filter: str = "",
                      fallback_suffix: str = "") -> str:
        """Append the selected filter's extension when *path* has none."""
        if not path:
            return path
        if Path(path).suffix:
            return path
        lowered = selected_filter.lower()
        for pattern, suffix in cls.FILTER_SUFFIXES:
            if pattern in lowered:
                return f"{path}{suffix}"
        return f"{path}{fallback_suffix}" if fallback_suffix else path


__all__ = ["FileDialogService"]
