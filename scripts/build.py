# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Build a standalone EmberDAP executable directory with PyInstaller.

Usage (from the rewrite project directory, inside its venv):
    pip install pyinstaller
    python scripts/build.py
Output: dist/EmberDAP/ (Windows: EmberDAP.exe; Linux: EmberDAP)
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "scripts" / "entry_gui.py"


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller is not installed: run `pip install pyinstaller` first")
        return 2
    assets = ROOT / "assets"
    if not (assets / "chips_db.json").is_file():
        print(f"missing assets: {assets / 'chips_db.json'}")
        return 2
    sep = ";" if sys.platform == "win32" else ":"
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
        "--name", "EmberDAP",
        "--paths", str(ROOT / "src"),
        "--add-data", f"{assets}{sep}assets",
        "--collect-all", "libusb_package",
        "--collect-all", "hidapi",
        "--collect-all", "pyocd",
        "--exclude-module", "cmsis_pack_manager",
        str(ENTRY),
    ]
    print("running:", " ".join(cmd))
    rc = subprocess.call(cmd, cwd=str(ROOT))
    if rc == 0:
        out_dir = ROOT / "dist" / "EmberDAP"
        # Ship GPL license and third-party license texts alongside the executable.
        for fname in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
            src = ROOT / fname
            if src.is_file():
                shutil.copy2(src, out_dir / fname)
        lic_src = ROOT / "licenses"
        if lic_src.is_dir():
            shutil.copytree(lic_src, out_dir / "licenses", dirs_exist_ok=True)
        print("build finished:", out_dir)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
