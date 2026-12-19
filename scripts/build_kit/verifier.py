# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Post-build verification of the PyInstaller distribution."""
from __future__ import annotations

from pathlib import Path

from .layout import BuildLayout


class BuildVerificationError(RuntimeError):
    """Raised when the built distribution fails required layout checks."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("distribution verification failed:\n- " + "\n- ".join(errors))


class DistributionVerifier:
    """Checks required resources, profiles, runtime rules and forbidden leftovers."""

    def __init__(self, layout: BuildLayout, out_dir: Path, root: Path) -> None:
        self.layout = layout
        self.out_dir = Path(out_dir)
        self.root = Path(root)

    def verify(self) -> None:
        errors: list[str] = []
        for rel in self.layout.required_paths():
            path = self.out_dir / rel
            if not path.exists():
                errors.append(f"missing required path: {rel}")
        for rel in self.layout.forbidden_paths():
            if (self.out_dir / rel).exists():
                errors.append(f"forbidden leftover not trimmed: {rel}")
        for pattern in self.layout.forbidden_globs():
            for match in self.out_dir.glob(pattern):
                errors.append(
                    f"forbidden leftover matched {pattern}: {match.relative_to(self.out_dir)}"
                )
        errors.extend(self._verify_profiles())
        errors.extend(self.layout.verify_runtime(self.out_dir))
        if errors:
            raise BuildVerificationError(errors)

    def _verify_profiles(self) -> list[str]:
        source_dir = self.root / "profiles"
        bundled_dir = self.out_dir / "_internal" / "profiles"
        if not source_dir.is_dir():
            return [f"missing source profiles directory: {source_dir}"]
        if not bundled_dir.is_dir():
            return ["missing bundled profiles directory: _internal/profiles"]
        suffixes = {".json", ".jsonc"}
        source_count = sum(
            1 for path in source_dir.rglob("*")
            if path.is_file() and path.suffix.lower() in suffixes
        )
        bundled_count = sum(
            1 for path in bundled_dir.rglob("*")
            if path.is_file() and path.suffix.lower() in suffixes
        )
        if source_count != bundled_count:
            return [
                f"profile count mismatch: source={source_count}, bundled={bundled_count}"
            ]
        return []


__all__ = ["BuildVerificationError", "DistributionVerifier"]
