# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Helpers for user-supplied Keil FLM flash algorithms in the GUI."""
from __future__ import annotations

from pathlib import Path

from ..flm import FlashAlgo

FLM_FILE_FILTER = "Flash 算法 (*.flm *.FLM);;所有文件 (*)"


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
    return (
        f"自定义 FLM: {path}\n"
        f"器件名称: {algo.name}\n"
        f"起始地址: 0x{algo.start:08X}\n"
        f"区域大小: 0x{algo.size:X} ({_format_size(algo.size)})\n"
        f"编程粒度: 0x{algo.page_size:X} ({_format_size(algo.page_size)})\n"
        f"扇区数量: {len(algo.sectors)}"
    )


def validate_custom_algo(algo: FlashAlgo, chip, path: Path | str | None = None) -> str | None:
    """Return an error message when *algo* cannot be used with *chip*.

    Mirrors the RAM layout validation performed by ``FlashProgrammer`` without
    touching a probe or target.
    """
    label = Path(path).name if path is not None else algo.path.name
    if algo.start < 0 or algo.start > 0xFFFFFFFF:
        return f"{label}: 无效的起始地址 0x{algo.start:X}"
    if algo.size <= 0:
        return f"{label}: 无效的 Flash 区域大小 0x{algo.size:X}"
    if algo.start + algo.size > 0x100000000:
        return (
            f"{label}: Flash 区域 0x{algo.start:08X} + 0x{algo.size:X} "
            "超出 32 位地址空间"
        )
    if algo.page_size <= 0:
        return f"{label}: 无效的编程粒度 0x{algo.page_size:X}"
    if not algo.sectors:
        return f"{label}: 未定义任何 Flash 扇区"
    if not algo.image:
        return f"{label}: 算法映像为空"

    rambase = int(getattr(chip, "rambase", 0) or 0)
    ramsize = int(getattr(chip, "ramsize", 0) or 0)
    if ramsize <= 0:
        return (
            f"{label}: 当前芯片未提供有效的 RAM 布局 "
            f"(rambase=0x{rambase:08X}, ramsize=0x{ramsize:X})"
        )
    try:
        from ..flash_runner import FlashProgrammer

        # Construction performs the same stack/buffer/image layout check as
        # the real flashing path, but does not open a probe or target.
        FlashProgrammer(None, algo, rambase=rambase, ramsize=ramsize)
    except Exception as exc:  # noqa: BLE001
        return (
            f"{label}: FLM 算法无法放入当前芯片 RAM 布局 "
            f"(0x{rambase:08X} ~ 0x{rambase + ramsize - 1:08X}): {exc}"
        )
    return None
