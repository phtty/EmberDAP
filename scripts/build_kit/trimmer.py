# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Trim unused files/libraries from a PyInstaller onedir distribution."""
from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .layout import BuildLayout


@dataclass
class TrimReport:
    removed_files: int = 0
    removed_symlinks: int = 0
    removed_bytes: int = 0
    notes: list[str] = field(default_factory=list)

    def add(self, files: int, size: int, *, symlinks: int = 0) -> None:
        self.removed_files += files
        self.removed_bytes += size
        self.removed_symlinks += symlinks

    def merge(self, other: "TrimReport") -> None:
        self.removed_files += other.removed_files
        self.removed_symlinks += other.removed_symlinks
        self.removed_bytes += other.removed_bytes
        self.notes.extend(other.notes)


class DistributionTrimmer:
    """Applies platform trim rules and prunes orphaned ELF dependencies."""

    def __init__(self, layout: BuildLayout, out_dir: Path) -> None:
        self.layout = layout
        self.out_dir = Path(out_dir)

    def trim(self) -> TrimReport:
        report = TrimReport()
        pruner = (
            ElfDependencyPruner(self.out_dir)
            if self.layout.supports_elf_pruning else None
        )
        for rel in self.layout.trim_paths():
            report.merge(self._remove_path(self.out_dir / rel))
        if pruner is not None:
            report.merge(pruner.prune())
        report.merge(self._remove_dangling_symlinks())
        return report

    def _remove_path(self, target: Path) -> TrimReport:
        report = TrimReport()
        if target.is_symlink():
            size = target.lstat().st_size
            target.unlink()
            report.add(0, size, symlinks=1)
            return report
        if not target.exists():
            return report
        if target.is_dir():
            files = [path for path in target.rglob("*") if path.is_file()]
            report.add(len(files), sum(path.stat().st_size for path in files))
            shutil.rmtree(target)
            return report
        report.add(1, target.stat().st_size)
        target.unlink()
        return report

    def _remove_dangling_symlinks(self) -> TrimReport:
        report = TrimReport()
        for path in list(self.out_dir.rglob("*")):
            if not path.is_symlink():
                continue
            try:
                path.resolve(strict=True)
            except OSError:
                size = path.lstat().st_size
                path.unlink()
                report.add(0, size, symlinks=1)
        return report


class ElfDependencyPruner:
    """Deletes bundled ELF libraries no longer reachable from remaining roots.

    PyInstaller records every dependency of every collected binary. After the
    trim rules remove unused Qt plugins (for example ``libqgtk3.so``), the
    libraries that were only pulled in by those plugins would otherwise stay
    in the bundle. The pruner builds the ``DT_NEEDED`` graph before trimming
    is applied, then keeps only libraries reachable from the surviving roots.
    """

    def __init__(self, out_dir: Path) -> None:
        self.out_dir = Path(out_dir)
        self._elf_info: dict[Path, tuple[str | None, list[str]]] = {}
        self._edges: dict[Path, set[Path]] = {}
        self._roots: set[Path] = set()
        self._symlinks_by_target: dict[Path, list[Path]] = {}
        self._capture()

    def _capture(self) -> None:
        try:
            from elftools.elf.elffile import ELFFile
        except ImportError:  # pragma: no cover - pyelftools is a project dependency
            self._elf_info = {}
            return

        real_files: list[Path] = []
        symlinks_by_target: dict[Path, list[Path]] = {}
        for path in self.out_dir.rglob("*"):
            if path.is_symlink():
                try:
                    target = path.resolve(strict=True)
                except OSError:
                    continue
                if target.is_file():
                    symlinks_by_target.setdefault(target, []).append(path)
            elif path.is_file():
                real_files.append(path)

        elf_info: dict[Path, tuple[str | None, list[str]]] = {}
        for path in real_files:
            info = self._read_elf_info(path, ELFFile)
            if info is not None:
                elf_info[path] = info
        if not elf_info:
            return

        name_map: dict[str, Path] = {}
        for path, (soname, _needed) in elf_info.items():
            for key in (path.name, soname):
                if key:
                    name_map.setdefault(key, path)
            for link in symlinks_by_target.get(path, ()):
                name_map.setdefault(link.name, path)

        edges: dict[Path, set[Path]] = {path: set() for path in elf_info}
        incoming: dict[Path, int] = {path: 0 for path in elf_info}
        for path, (_soname, needed) in elf_info.items():
            for name in needed:
                target = name_map.get(name)
                if target is not None and target != path:
                    edges[path].add(target)
                    incoming[target] += 1
        self._elf_info = elf_info
        self._edges = edges
        self._roots = {path for path, count in incoming.items() if count == 0}
        self._symlinks_by_target = symlinks_by_target

    def prune(self) -> TrimReport:
        report = TrimReport()
        if not self._elf_info:
            return report
        existing = {path: info for path, info in self._elf_info.items() if path.exists()}
        reachable = self._closure(self._roots, self._edges, existing)
        orphans = [path for path in existing if path not in reachable]
        for path in orphans:
            try:
                size = path.stat().st_size
                path.unlink()
            except OSError:
                continue
            report.add(1, size)
            for link in self._symlinks_by_target.get(path, ()):
                try:
                    link_size = link.lstat().st_size
                    link.unlink()
                except OSError:
                    continue
                report.add(0, link_size, symlinks=1)
        if orphans:
            report.notes.append(f"pruned {len(orphans)} orphaned ELF libraries")
        return report

    @staticmethod
    def _read_elf_info(path: Path, elf_file_cls) -> tuple[str | None, list[str]] | None:
        try:
            with path.open("rb") as fh:
                if fh.read(4) != b"\x7fELF":
                    return None
            with path.open("rb") as fh:
                elf = elf_file_cls(fh)
                needed: list[str] = []
                soname: str | None = None
                for segment in elf.iter_segments():
                    if segment["p_type"] != "PT_DYNAMIC":
                        continue
                    for tag in segment.iter_tags():
                        if tag.entry.d_tag == "DT_NEEDED":
                            needed.append(tag.needed)
                        elif tag.entry.d_tag == "DT_SONAME":
                            soname = tag.soname
                return soname, needed
        except Exception:  # noqa: BLE001 - non-ELF or unreadable files are skipped
            return None

    @staticmethod
    def _closure(roots: Iterable[Path], edges: dict[Path, set[Path]],
                 existing: dict[Path, object]) -> set[Path]:
        seen: set[Path] = set()
        stack = [path for path in roots if path in existing]
        while stack:
            path = stack.pop()
            if path in seen:
                continue
            seen.add(path)
            stack.extend(target for target in edges.get(path, ()) if target in existing)
        return seen


__all__ = ["DistributionTrimmer", "ElfDependencyPruner", "TrimReport"]
