# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Build a trimmed standalone EmberDAP executable directory with PyInstaller.

Usage (from the project root directory, inside its venv):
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

# Files/directories collected by PyInstaller hooks that EmberDAP never uses at
# runtime. Qt core/gui/widgets and the Windows platform plugin remain intact.
TRIM_PATHS = [
    # Software OpenGL fallback (~20 MB) - widgets use the native paint engine.
    "_internal/PySide6/opengl32sw.dll",
    # Qt modules not imported by EmberDAP (Core/Gui/Widgets and QtSvg for the
    # background watermark are used; Qt6Svg.dll is intentionally kept).
    "_internal/PySide6/Qt6Quick.dll",
    "_internal/PySide6/Qt6Qml.dll",
    "_internal/PySide6/Qt6QmlModels.dll",
    "_internal/PySide6/Qt6QmlMeta.dll",
    "_internal/PySide6/Qt6QmlWorkerScript.dll",
    "_internal/PySide6/Qt6Pdf.dll",
    "_internal/PySide6/Qt6OpenGL.dll",
    "_internal/PySide6/Qt6Network.dll",
    "_internal/PySide6/Qt6VirtualKeyboard.dll",
    "_internal/PySide6/QtNetwork.pyd",
    # Qt translations (~7 MB): EmberDAP ships its own JSON language packs.
    "_internal/PySide6/translations",
    # Unneeded Qt plugins (image formats, TLS, network info, SVG icons,
    # virtual keyboard, alternate platform plugins).
    "_internal/PySide6/plugins/imageformats",
    "_internal/PySide6/plugins/tls",
    "_internal/PySide6/plugins/networkinformation",
    "_internal/PySide6/plugins/iconengines",
    "_internal/PySide6/plugins/platforminputcontexts",
    "_internal/PySide6/plugins/platforms/qdirect2d.dll",
    "_internal/PySide6/plugins/platforms/qminimal.dll",
    "_internal/PySide6/plugins/platforms/qoffscreen.dll",
    # pyOCD dependencies we do not use (capstone disassembler, terminal width).
    "_internal/capstone",
    "_internal/wcwidth",
    # SVD register database (~14.5 MB) used only by pyOCD's target debugger.
    "_internal/pyocd/debug/svd/svd_data.zip",
]


def trim_distribution(out_dir: Path) -> tuple[int, int]:
    """Delete unused files collected by PyInstaller; return (count, bytes)."""
    removed_count = 0
    removed_bytes = 0
    for rel in TRIM_PATHS:
        target = out_dir / rel
        if not target.exists():
            continue
        if target.is_dir():
            files = [p for p in target.rglob("*") if p.is_file()]
            removed_count += len(files)
            removed_bytes += sum(p.stat().st_size for p in files)
            shutil.rmtree(target)
        else:
            removed_count += 1
            removed_bytes += target.stat().st_size
            target.unlink()
    return removed_count, removed_bytes


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller is not installed: run `pip install pyinstaller` first")
        return 2
    branding = ROOT / "assets" / "branding"
    lang_dir = ROOT / "assets" / "lang"
    profiles = ROOT / "profiles"
    if not (branding / "logo.png").is_file():
        print(f"missing branding assets: {branding / 'logo.png'}")
        return 2
    if not (branding / "logo-app.png").is_file():
        print(f"missing branding assets: {branding / 'logo-app.png'}")
        return 2
    if not (branding / "background.svg").is_file():
        print(f"missing branding assets: {branding / 'background.svg'}")
        return 2
    if not list(lang_dir.glob("*.json")):
        print(f"missing language packs: {lang_dir}")
        return 2
    if not profiles.is_dir():
        print(f"missing profiles directory: {profiles}")
        return 2
    sep = ";" if sys.platform == "win32" else ":"
    cmd = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
        "--name", "EmberDAP",
        "--paths", str(ROOT / "src"),
        # Only the branding assets are shipped with the application.
        "--add-data", f"{branding}{sep}assets/branding",
        "--add-data", f"{lang_dir}{sep}assets/lang",
        "--add-data", f"{profiles}{sep}profiles",
        "--collect-all", "libusb_package",
        "--collect-all", "hidapi",
        "--collect-all", "pyocd",
        "--exclude-module", "cmsis_pack_manager",
        str(ENTRY),
    ]
    icon = branding / "logo.ico"
    if sys.platform == "win32" and icon.is_file():
        cmd[cmd.index(str(ENTRY)):cmd.index(str(ENTRY))] = ["--icon", str(icon)]
    print("running:", " ".join(cmd))
    rc = subprocess.call(cmd, cwd=str(ROOT))
    if rc == 0:
        out_dir = ROOT / "dist" / "EmberDAP"
        # Ship GPL license, third-party notices and README alongside the executable.
        for fname in ("LICENSE", "THIRD_PARTY_NOTICES.md", "README.md"):
            src = ROOT / fname
            if src.is_file():
                shutil.copy2(src, out_dir / fname)
        lic_src = ROOT / "licenses"
        if lic_src.is_dir():
            shutil.copytree(lic_src, out_dir / "licenses", dirs_exist_ok=True)
        removed_count, removed_bytes = trim_distribution(out_dir)
        remaining = sum(p.stat().st_size for p in out_dir.rglob("*") if p.is_file())
        print(
            f"trimmed {removed_count} unused files "
            f"({removed_bytes / 1024 / 1024:.1f} MB), final size {remaining / 1024 / 1024:.1f} MB"
        )
        print("build finished:", out_dir)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
