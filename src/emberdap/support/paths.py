# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Application data, support-pack, profile and language-pack path resolution."""
from __future__ import annotations

import os
import site
import sys
import sysconfig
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
        xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
        base = Path(xdg).expanduser() if xdg else Path.home() / ".config"
        path = base / "emberdap"
    path.mkdir(parents=True, exist_ok=True)
    return path


def settings_file() -> Path | None:
    """Return the INI settings file path for POSIX installs.

    Windows keeps the historical registry-backed ``QSettings(APP_NAME,
    APP_NAME)`` layout; Linux/other POSIX systems use one INI file inside the
    same per-user directory as profiles, plugins, cache and language overrides.
    """
    if sys.platform == "win32":
        return None
    return app_data_dir() / "settings.ini"


def app_root_dir() -> Path:
    """Return the application root directory for the current run mode.

    * PyInstaller bundle: directory containing the executable
      (``dist/EmberDAP`` for the onedir layout).
    * Source checkout: project root (contains ``src/emberdap``).
    * Wheel/system install: the first ``<prefix>/share/emberdap`` data root,
      falling back to ``sys.prefix``.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    source_root = Path(__file__).resolve().parents[3]
    try:
        if (source_root / "src" / "emberdap").is_dir():
            return source_root
    except OSError:
        pass
    share_roots = share_data_dirs()
    if share_roots:
        return share_roots[0]
    return Path(sys.prefix)


def user_packs_dir() -> Path:
    """Return the active CMSIS-Pack directory.

    The default lives under the application root (``<app root>/packs``) so
    packs stay next to the executable/source tree.  ``EMBERDAP_PACKS`` sets an
    explicit directory; ``EMBERDAP_HOME`` keeps its historical per-user/test
    isolation with ``<home>/packs``.  If the application root is read-only,
    fall back to the per-user data directory.
    """
    override = os.environ.get("EMBERDAP_PACKS", "").strip()
    if override:
        path = Path(override).expanduser()
        path.mkdir(parents=True, exist_ok=True)
        return path
    if os.environ.get("EMBERDAP_HOME"):
        path = app_data_dir() / "packs"
        path.mkdir(parents=True, exist_ok=True)
        return path
    path = app_root_dir() / "packs"
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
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


def share_data_dirs() -> list[Path]:
    """Candidate ``share/emberdap`` data roots for pip/wheel installations."""
    candidates: list[Path] = []

    def add(path: object) -> None:
        if not path:
            return
        candidate = Path(str(path)) / "share" / "emberdap"
        if candidate not in candidates:
            candidates.append(candidate)

    add(sys.prefix)
    try:
        add(sysconfig.get_path("data"))
    except Exception:  # noqa: BLE001 - sysconfig may be unavailable
        pass
    try:
        add(site.getuserbase())
    except Exception:  # noqa: BLE001 - user site may be disabled
        pass
    return [path for path in candidates if path.is_dir()]


def _existing_unique_dirs(dirs: list[Path]) -> list[Path]:
    out: list[Path] = []
    seen: set[Path] = set()
    for directory in dirs:
        try:
            if directory in seen or not directory.is_dir():
                continue
        except OSError:
            continue
        seen.add(directory)
        out.append(directory)
    return out


def builtin_profiles_dirs() -> list[Path]:
    """Return built-in sidecar profile roots in scan order (later wins).

    Installed ``share/emberdap`` data has the lowest priority, followed by
    PyInstaller bundle data, the source tree, and finally an explicit
    ``EMBERDAP_PROFILES`` directory.  The per-user profile directory is
    appended by :func:`effective_profile_dirs` and therefore has the highest
    priority.
    """
    dirs: list[Path] = []
    # Wheel/regular installation data-files: <prefix>/share/emberdap/profiles
    dirs.extend(root / "profiles" for root in share_data_dirs())
    # PyInstaller onedir: data files are next to _internal or inside it.
    meipass = getattr(sys, "_MEIPASS", None)
    exe = Path(sys.executable).resolve().parent
    dirs.append(exe / "profiles")
    dirs.append(exe / "_internal" / "profiles")
    if meipass:
        dirs.append(Path(meipass) / "profiles")
    # Source tree: src/emberdap/support/paths.py -> project root
    source_root = Path(__file__).resolve().parents[3]
    if (source_root / "src" / "emberdap").is_dir():
        dirs.append(source_root / "profiles")
    # Explicit environment override has the highest built-in priority.
    env = os.environ.get("EMBERDAP_PROFILES")
    if env:
        dirs.append(Path(env))
    return _existing_unique_dirs(dirs)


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
    dirs.extend(root / "lang" for root in share_data_dirs())
    return _existing_unique_dirs(dirs)


def effective_profile_dirs(profile_dirs: list[Path] | None = None) -> list[Path]:
    """Return the profile scan roots in scan order (later directories win).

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
