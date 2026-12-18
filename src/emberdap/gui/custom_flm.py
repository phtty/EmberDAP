# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Helpers for user-supplied Keil FLM flash algorithms in the GUI."""
from __future__ import annotations

from pathlib import Path

from ..flm import FlashAlgo
from ..i18n import tr


def flm_file_filter() -> str:
    """Return the translated file dialog filter for Keil FLM files."""
    return tr("custom_flm.file_filter")


def _format_size(size: int) -> str:
    if size <= 0:
        return "0 B"
    if size % (1024 * 1024) == 0:
        return f"{size // (1024 * 1024)} MB"
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size % 1024 == 0:
        return f"{size // 1024} KB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


def custom_algo_tooltip(algo: FlashAlgo, path: Path | str) -> str:
    """Human-readable tooltip for a custom FLM list entry."""
    path = Path(path)
    return tr(
        "custom_flm.tooltip",
        path=path,
        name=algo.name,
        start=algo.start,
        size=algo.size,
        size_text=_format_size(algo.size),
        page_size=algo.page_size,
        page_size_text=_format_size(algo.page_size),
        sector_count=len(algo.sectors),
    )


def validate_custom_algo(algo: FlashAlgo, chip, path: Path | str | None = None) -> str | None:
    """Return an error message when *algo* cannot be used with *chip*.

    Mirrors the RAM layout validation performed by ``FlashProgrammer`` without
    touching a probe or target.
    """
    label = Path(path).name if path is not None else algo.path.name
    if algo.start < 0 or algo.start > 0xFFFFFFFF:
        return tr(
            "custom_flm.error.start_invalid", label=label, start=algo.start
        )
    if algo.size <= 0:
        return tr(
            "custom_flm.error.size_invalid", label=label, size=algo.size
        )
    if algo.start + algo.size > 0x100000000:
        return tr(
            "custom_flm.error.region_overflow",
            label=label,
            start=algo.start,
            size=algo.size,
        )
    if algo.page_size <= 0:
        return tr(
            "custom_flm.error.granularity_invalid",
            label=label,
            page_size=algo.page_size,
        )
    if not algo.sectors:
        return tr("custom_flm.error.no_sectors", label=label)
    if not algo.image:
        return tr("custom_flm.error.image_empty", label=label)

    rambase = int(getattr(chip, "rambase", 0) or 0)
    ramsize = int(getattr(chip, "ramsize", 0) or 0)
    if ramsize <= 0:
        return tr(
            "custom_flm.error.ram_layout_missing",
            label=label,
            rambase=rambase,
            ramsize=ramsize,
        )
    try:
        from ..flash_runner import FlashProgrammer

        # Construction performs the same stack/buffer/image layout check as
        # the real flashing path, but does not open a probe or target.
        FlashProgrammer(None, algo, rambase=rambase, ramsize=ramsize)
    except Exception as exc:  # noqa: BLE001
        return tr(
            "custom_flm.error.ram_layout_fit",
            label=label,
            rambase=rambase,
            ram_end=rambase + ramsize - 1,
            error=exc,
        )
    return None
