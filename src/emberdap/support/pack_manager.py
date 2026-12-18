# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""User support-pack store and lifecycle management."""
from __future__ import annotations

import shutil
from pathlib import Path

from ..option_bytes import collect_profile_files
from .bootstrap import build_pack_database
from .chip_catalog import PackChipDatabase
from .paths import effective_profile_dirs, pack_cache_dir, user_packs_dir


def _file_signature(path: Path) -> tuple[str, int, int]:
    """Return a cache-key entry for *path* (size/mtime; -1 markers on OSError)."""
    resolved = str(path.resolve())
    try:
        st = path.stat()
    except OSError:
        return (resolved, -1, -1)
    return (resolved, st.st_size, st.st_mtime_ns)


def _database_cache_key(
    packs_dir: Path,
    pack_files: list[Path],
    profile_dirs: list[Path],
) -> tuple:
    """Build the complete on-disk signature used to invalidate the DB cache."""
    return (
        str(packs_dir.resolve()),
        tuple(_file_signature(p) for p in pack_files),
        tuple(
            _file_signature(p)
            for p in collect_profile_files(profile_dirs)
        ),
    )


class SupportPackManager:
    """Copies user-selected CMSIS-Packs into the per-user pack directory."""

    def __init__(self, packs_dir: Path | None = None,
                 cache_dir: Path | None = None,
                 profile_dirs: list[Path] | None = None) -> None:
        self.packs_dir = Path(packs_dir) if packs_dir is not None else user_packs_dir()
        self.packs_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir = Path(cache_dir) if cache_dir is not None else pack_cache_dir()
        self.profile_dirs = profile_dirs
        self._db_cache_key: tuple | None = None
        self._db_cache: PackChipDatabase | None = None

    def pack_files(self) -> list[Path]:
        return sorted(self.packs_dir.glob("*.pack"))

    def database(self) -> PackChipDatabase:
        files = self.pack_files()
        dirs = effective_profile_dirs(self.profile_dirs)
        key = _database_cache_key(self.packs_dir, files, dirs)
        if self._db_cache is not None and key == self._db_cache_key:
            return self._db_cache
        db = build_pack_database(
            packs_dir=self.packs_dir,
            profile_dirs=self.profile_dirs,
            cache_dir=self.cache_dir,
        )
        self._db_cache = db
        self._db_cache_key = key
        return db

    def import_pack(self, source: Path) -> Path:
        source = Path(source)
        if not source.is_file() or source.suffix.lower() != ".pack":
            raise ValueError(f"不是 CMSIS-Pack 文件: {source.name}")
        dest = self.packs_dir / source.name
        tmp_dest = dest.with_suffix(".pack.importing")
        shutil.copy2(source, tmp_dest)
        tmp_dest.replace(dest)
        self._db_cache = None
        self._db_cache_key = None
        return dest

    def remove_pack(self, path: Path) -> None:
        path = Path(path)
        if path.parent.resolve() != self.packs_dir.resolve():
            raise ValueError("只能移除用户支持包目录中的文件")
        if path.is_file():
            path.unlink()
        self._db_cache = None
        self._db_cache_key = None
