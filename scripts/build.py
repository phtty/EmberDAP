# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Build a trimmed standalone EmberDAP executable directory with PyInstaller.

Usage (from the project root directory, inside its venv):
    pip install pyinstaller
    python scripts/build.py
Output: dist/EmberDAP/ (Windows: EmberDAP.exe; Linux: EmberDAP)

Platform-specific layout knowledge, trim rules and verification live in the
``scripts/build_kit`` package so the Windows and Linux policies stay explicit
and testable.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from build_kit import (
    BuildVerificationError,
    DistributionTrimmer,
    DistributionVerifier,
    current_layout,
)
from build_kit.layout import BuildLayout


ROOT = Path(__file__).resolve().parents[1]


class EmberDapBuilder:
    """Orchestrates source validation, PyInstaller invocation, trimming and verification."""

    def __init__(self, root: Path = ROOT, layout: BuildLayout | None = None) -> None:
        self.root = Path(root)
        self.layout = layout or current_layout()
        self.entry = self.root / "scripts" / "entry_gui.py"
        self.out_dir = self.root / "dist" / "EmberDAP"

    def validate_sources(self) -> list[str]:
        errors: list[str] = []
        branding = self.root / "assets" / "branding"
        lang_dir = self.root / "assets" / "lang"
        profiles = self.root / "profiles"
        for name in ("logo.png", "logo-app.png", "background.svg"):
            if not (branding / name).is_file():
                errors.append(f"missing branding asset: {branding / name}")
        try:
            has_lang = any(
                path.is_file() and path.suffix.lower() == ".json"
                for path in lang_dir.iterdir()
            )
        except OSError:
            has_lang = False
        if not has_lang:
            errors.append(f"missing language packs: {lang_dir}")
        if not profiles.is_dir():
            errors.append(f"missing profiles directory: {profiles}")
        return errors

    def pyinstaller_command(self) -> list[str]:
        branding = self.root / "assets" / "branding"
        lang_dir = self.root / "assets" / "lang"
        profiles = self.root / "profiles"
        sep = self.layout.data_separator
        command = [
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
            "--windowed", "--name", "EmberDAP",
            "--paths", str(self.root / "src"),
            "--add-data", f"{branding}{sep}assets/branding",
            "--add-data", f"{lang_dir}{sep}assets/lang",
            "--add-data", f"{profiles}{sep}profiles",
            "--collect-all", "libusb_package",
            "--collect-all", "hidapi",
            "--collect-all", "pyocd",
            "--exclude-module", "cmsis_pack_manager",
            *self.layout.pyinstaller_icon_args(self.root),
            str(self.entry),
        ]
        return command

    def copy_runtime_docs(self, out_dir: Path) -> None:
        for fname in ("LICENSE", "THIRD_PARTY_NOTICES.md", "README.md"):
            src = self.root / fname
            if src.is_file():
                shutil.copy2(src, out_dir / fname)
        lic_src = self.root / "licenses"
        if lic_src.is_dir():
            shutil.copytree(lic_src, out_dir / "licenses", dirs_exist_ok=True)
        for src, relative_dest in self.layout.packaging_entries(self.root):
            shutil.copytree(src, out_dir / relative_dest, dirs_exist_ok=True)
        for dirname in self.layout.runtime_dirs():
            (out_dir / dirname).mkdir(parents=True, exist_ok=True)

    def verify(self, out_dir: Path | None = None) -> None:
        DistributionVerifier(
            self.layout, out_dir or self.out_dir, self.root
        ).verify()

    def build(self) -> int:
        try:
            import PyInstaller  # noqa: F401
        except ImportError:
            print("PyInstaller is not installed: run `pip install pyinstaller` first")
            return 2
        errors = self.validate_sources()
        if errors:
            for error in errors:
                print(error)
            return 2
        if self.out_dir.exists():
            shutil.rmtree(self.out_dir)
        command = self.pyinstaller_command()
        print("running:", " ".join(command))
        rc = subprocess.call(command, cwd=str(self.root))
        if rc != 0:
            return rc
        self.copy_runtime_docs(self.out_dir)
        report = DistributionTrimmer(self.layout, self.out_dir).trim()
        try:
            self.verify()
        except BuildVerificationError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        remaining = sum(
            path.stat().st_size
            for path in self.out_dir.rglob("*")
            if path.is_file() and not path.is_symlink()
        )
        print(
            f"trimmed {report.removed_files} unused files"
            f" (+{report.removed_symlinks} symlinks), "
            f"{report.removed_bytes / 1024 / 1024:.1f} MB, "
            f"final size {remaining / 1024 / 1024:.1f} MB"
        )
        for note in report.notes:
            print(f"trim note: {note}")
        print(f"build finished: {self.out_dir} ({self.layout.name})")
        return 0

    def verify_existing(self) -> int:
        if not self.out_dir.is_dir():
            print(f"output directory does not exist: {self.out_dir}")
            return 2
        try:
            self.verify()
        except BuildVerificationError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(f"distribution verified: {self.out_dir} ({self.layout.name})")
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--verify-only", action="store_true",
        help="only verify an existing dist/EmberDAP bundle",
    )
    args = parser.parse_args(argv)
    builder = EmberDapBuilder()
    if args.verify_only:
        return builder.verify_existing()
    return builder.build()


if __name__ == "__main__":
    raise SystemExit(main())
