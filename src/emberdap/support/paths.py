# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Application data, support-pack, profile and language-pack path resolution."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def app_data_dir() -> Path:
    """Per-user writable data directory (never the installation directory)."""
    override = os.environ.get("EMBERDAP_HOME")
    if override:
        path = Path(override)
    elif sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
        path = Path(base) / "EmberDAP"
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / "EmberDAP"
    else:
        path = Path.home() / ".config" / "emberdap"
    path.mkdir(parents=True, exist_ok=True)
    return path


def user_packs_dir() -> Path:
    path = app_data_dir() / "packs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def user_profiles_dir() -> Path:
    path = app_data_dir() / "profiles"
    path.mkdir(parents=True, exist_ok=True)
    return path


def user_plugins_dir() -> Path:
    path = app_data_dir() / "plugins"
    path.mkdir(parents=True, exist_ok=True)
    return path


def user_lang_dir() -> Path:
    """Per-user language pack directory (overrides built-in strings)."""
    path = app_data_dir() / "lang"
    path.mkdir(parents=True, exist_ok=True)
    return path


def pack_cache_dir() -> Path:
    path = app_data_dir() / "cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def builtin_profiles_dirs() -> list[Path]:
    """Candidate locations of the shipped sidecar option profiles."""
    dirs: list[Path] = []
    env = os.environ.get("EMBERDAP_PROFILES")
    if env:
        dirs.append(Path(env))
    # Source tree: src/emberdap/support/paths.py -> project root
    dirs.append(Path(__file__).resolve().parents[3] / "profiles")
    # PyInstaller onedir: data files are next to _internal or inside it.
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(Path(meipass) / "profiles")
    exe = Path(sys.executable).resolve().parent
    dirs.append(exe / "profiles")
    dirs.append(exe / "_internal" / "profiles")
    # Wheel/regular installation data-files: <prefix>/share/emberdap/profiles
    dirs.append(Path(sys.prefix) / "share" / "emberdap" / "profiles")
    return [d for d in dirs if d.is_dir()]


def builtin_lang_dirs() -> list[Path]:
    """Candidate locations of the shipped UI language packs (JSON)."""
    dirs: list[Path] = []
    env = os.environ.get("EMBERDAP_LANG_DIR")
    if env:
        dirs.append(Path(env))
    # Source tree: src/emberdap/support/paths.py -> project root
    dirs.append(Path(__file__).resolve().parents[3] / "assets" / "lang")
    # PyInstaller onedir: data files are inside the extraction dir / next to _internal.
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(Path(meipass) / "assets" / "lang")
    exe = Path(sys.executable).resolve().parent
    dirs.append(exe / "assets" / "lang")
    dirs.append(exe / "_internal" / "assets" / "lang")
    # Wheel/regular installation data-files: <prefix>/share/emberdap/lang
    dirs.append(Path(sys.prefix) / "share" / "emberdap" / "lang")
    return [d for d in dirs if d.is_dir()]


def effective_profile_dirs(profile_dirs: list[Path] | None = None) -> list[Path]:
    """Return the profile scan roots in precedence order.

    Explicit *profile_dirs* replace the built-in directories; the per-user
    profile directory is always scanned last so a user profile with the same
    ``id`` overrides a built-in one.
    """
    dirs = [Path(d) for d in profile_dirs] if profile_dirs else builtin_profiles_dirs()
    user_dir = user_profiles_dir()
    if user_dir not in dirs:
        dirs.append(user_dir)
    return dirs


def effective_lang_dirs(lang_dirs: list[Path] | None = None) -> list[Path]:
    """Return the language pack scan roots in precedence order.

    Explicit *lang_dirs* replace the built-in directories; the per-user
    language directory is always scanned last so a user pack can override or
    extend the built-in strings for the same locale.
    """
    dirs = [Path(d) for d in lang_dirs] if lang_dirs else builtin_lang_dirs()
    user_dir = user_lang_dir()
    if user_dir not in dirs:
        dirs.append(user_dir)
    return dirs
