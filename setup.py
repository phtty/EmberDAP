# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Setuptools entry point that installs the complete runtime data tree.

``pyproject.toml`` carries the project metadata; this script only supplies
``data_files`` dynamically so every optional-behaviour profile, branding
asset, language pack, license text and Linux packaging helper ships with
non-PyInstaller (``pip install .``) installations while preserving the
``profiles/<vendor>/<series>/`` directory layout.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

from setuptools import setup


class ShareDataCollector:
    """Collect project data files for ``<prefix>/share/emberdap``."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self._entries: dict[str, list[str]] = {}

    def _add(self, destination: str, files: Iterable[Path]) -> None:
        bucket = self._entries.setdefault(destination, [])
        for path in files:
            if path.is_file():
                bucket.append(path.relative_to(self.root).as_posix())

    def _add_tree(self, source: Path, destination: str,
                  *, suffixes: set[str] | None = None) -> None:
        if not source.is_dir():
            return
        for path in sorted(source.rglob("*")):
            if not path.is_file():
                continue
            if suffixes is not None and path.suffix.lower() not in suffixes:
                continue
            rel_parent = path.parent.relative_to(source)
            dest = destination if rel_parent == Path(".") else f"{destination}/{rel_parent.as_posix()}"
            self._add(dest, [path])

    def collect(self) -> list[tuple[str, list[str]]]:
        base = "share/emberdap"
        self._add_tree(self.root / "profiles", f"{base}/profiles",
                       suffixes={".json", ".jsonc", ".md"})
        self._add_tree(self.root / "assets" / "branding",
                       f"{base}/assets/branding")
        self._add_tree(self.root / "assets" / "lang", f"{base}/lang",
                       suffixes={".json"})
        self._add(f"{base}", [
            self.root / name for name in (
                "README.md",
                "LICENSE",
                "THIRD_PARTY_NOTICES.md",
                "CHANGELOG.md",
            )
        ])
        self._add_tree(self.root / "licenses", f"{base}/licenses")
        self._add_tree(self.root / "packaging", f"{base}/packaging")
        return sorted(
            (dest, sorted(files))
            for dest, files in self._entries.items()
            if files
        )


if __name__ == "__main__":
    setup(data_files=ShareDataCollector(Path(__file__).resolve().parent).collect())
