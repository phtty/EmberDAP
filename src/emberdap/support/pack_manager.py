# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Support-pack store and lifecycle management.

Imported CMSIS-Packs are stored as compact slim pack directories
(``manifest.json`` + referenced ``flm/`` files).  Legacy raw ``*.pack`` copies
in the packs directory are migrated automatically on first use.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from ..i18n import tr
from ..option_bytes import collect_profile_files
from .bootstrap import build_pack_database
from .chip_catalog import PackChipDatabase
from .pack_store import (
    FLM_DIR_NAME,
    MANIFEST_NAME,
    iter_slim_files,
    iter_slim_packs,
    legacy_pack_files,
    migrate_legacy_packs as _migrate_legacy_packs,
    parse_pack_source,
    write_slim_pack,
)
from .paths import effective_profile_dirs, pack_cache_dir, user_packs_dir


def _file_signature(path: Path) -> tuple[str, int, int]:
    """Return a cache-key entry for *path* (size/mtime; -1 markers on OSError)."""
    resolved = str(path.resolve())
    try:
        st = path.stat()
    except OSError:
        return (resolved, -1, -1)
    return (resolved, st.st_size, st.st_mtime_ns)


def _pack_signature(path: Path) -> tuple:
    """Cache-key entry covering a slim pack directory's files and mtimes."""
    path = Path(path)
    if not path.is_dir():
        return (_file_signature(path),)
    entries: list[tuple[str, int, int]] = [_file_signature(path)]
    try:
        files = iter_slim_files(path)
    except OSError:
        files = []
    entries.extend(_file_signature(p) for p in files)
    return tuple(entries)


def _database_cache_key(
    packs_dir: Path,
    pack_files: list[Path],
    profile_dirs: list[Path],
) -> tuple:
    """Build the complete on-disk signature used to invalidate the DB cache."""
    return (
        str(packs_dir.resolve()),
        tuple(_pack_signature(p) for p in pack_files),
        tuple(
            _file_signature(p)
            for p in collect_profile_files(profile_dirs)
        ),
    )


class SupportPackManager:
    """Imports CMSIS-Packs into compact slim directories and manages them."""

    def __init__(self, packs_dir: Path | None = None,
                 cache_dir: Path | None = None,
                 profile_dirs: list[Path] | None = None) -> None:
        self.packs_dir = Path(packs_dir) if packs_dir is not None else user_packs_dir()
        self.packs_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir = Path(cache_dir) if cache_dir is not None else pack_cache_dir()
        self.profile_dirs = profile_dirs
        self._db_cache_key: tuple | None = None
        self._db_cache: PackChipDatabase | None = None
        self.last_migration_errors: list[tuple[str, str]] = []
        self.last_migration_skipped: list[tuple[str, str]] = []

    def invalidate_cache(self) -> None:
        """Drop the in-memory catalog cache (next database() rebuilds)."""
        self._db_cache = None
        self._db_cache_key = None

    def migrate_legacy_packs(self) -> list[tuple[str, str]]:
        """Extract legacy ``packs_dir/*.pack`` copies into slim directories.

        Successful archives are removed after validation; failures keep the
        original ``.pack`` and are returned as ``(path, reason)`` pairs.
        Old archives at the same or an older version than an existing slim
        pack are cleaned up without downgrading the slim pack; those notes
        are available in :attr:`last_migration_skipped`.
        """
        had_legacy = bool(legacy_pack_files(self.packs_dir))
        skipped: list[tuple[str, str]] = []
        errors = _migrate_legacy_packs(self.packs_dir, skipped=skipped)
        self.last_migration_errors = list(errors)
        self.last_migration_skipped = list(skipped)
        if had_legacy:
            self.invalidate_cache()
        return list(errors)

    def pack_files(self) -> list[Path]:
        """Return slim pack directories (auto-migrating legacy ``.pack``s)."""
        self.migrate_legacy_packs()
        return iter_slim_packs(self.packs_dir)

    def list_packs(self) -> list[Path]:
        """Alias of :meth:`pack_files` for callers listing imported packs."""
        return self.pack_files()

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

    def storage_stats(self) -> dict[str, int]:
        """Return compact-storage statistics for the imported packs."""
        packs = self.pack_files()
        flm_files = 0
        total_bytes = 0
        for pack_dir in packs:
            for file_path in iter_slim_files(pack_dir):
                try:
                    total_bytes += file_path.stat().st_size
                except OSError:
                    continue
                if (file_path.parent.name == FLM_DIR_NAME
                        and file_path.suffix.lower() == ".flm"):
                    flm_files += 1
        return {
            "packs": len(packs),
            "flm_files": flm_files,
            "bytes": total_bytes,
        }

    def import_pack(self, source: Path) -> Path:
        """Extract *source* ``.pack`` into a slim pack directory and return it.

        The source archive is never modified.  If the same pack identity
        already exists as a slim pack with an equal or newer version, the
        existing slim pack is preserved and its path is returned; a newer
        source atomically replaces it.
        """
        source = Path(source)
        if not source.is_file() or source.suffix.lower() != ".pack":
            raise ValueError(
                tr("support.pack_manager.not_cmsis_pack", name=source.name)
            )
        parsed = parse_pack_source(source)
        dest = write_slim_pack(parsed, self.packs_dir)
        self.invalidate_cache()
        return dest

    def remove_pack(self, path: Path) -> None:
        """Remove a slim pack directory inside :attr:`packs_dir`."""
        path = Path(path)
        candidate = path.parent if path.name == MANIFEST_NAME else path
        if candidate.is_symlink():
            raise ValueError(tr("support.pack_manager.remove_restricted"))
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate.absolute()
        root = self.packs_dir.resolve()
        if resolved.parent != root or resolved.name in ("", ".", ".."):
            raise ValueError(tr("support.pack_manager.remove_restricted"))
        if not resolved.exists():
            self.invalidate_cache()
            return
        if not resolved.is_dir() or not (resolved / MANIFEST_NAME).is_file():
            raise ValueError(tr("support.pack_manager.remove_restricted"))
        shutil.rmtree(resolved)
        self.invalidate_cache()
