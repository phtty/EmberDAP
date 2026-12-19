# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Deterministic offline fixtures for EmberDAP tests.

The helper never touches the real per-user EmberDAP directory or the user's
QSettings store: an isolated ``EMBERDAP_HOME`` and a temporary INI settings
file are created for the duration of a context and always cleaned up.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Sequence
from unittest.mock import patch

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent
SRC = ROOT / "src"
FIXTURES = TESTS_DIR / "fixtures"
FIXTURE_FLM = FIXTURES / "flm"
FIXTURE_PACKS = FIXTURES / "packs"
FIXTURE_PACK_NAME = "STMicroelectronics.EmberTestSTM32F4_DFP.1.0.0.pack"
FIXTURE_PACK = FIXTURE_PACKS / FIXTURE_PACK_NAME
FIXTURE_PROFILES = ROOT / "profiles"
UI_EVIDENCE_DIR = ROOT / "build" / "ui-evidence"

_ENV_KEYS = (
    "EMBERDAP_HOME",
    "EMBERDAP_PACKS",
    "EMBERDAP_PROFILES",
    "EMBERDAP_LANG",
    "EMBERDAP_LANG_DIR",
    "XDG_CONFIG_HOME",
)


def ensure_src_on_path() -> None:
    """Make ``import emberdap`` work even when PYTHONPATH is empty."""
    if str(SRC) not in sys.path:
        sys.path.insert(0, str(SRC))


@contextmanager
def patched_env(**updates: str | None) -> Iterator[None]:
    """Temporarily set/unset environment variables and restore them safely."""
    old = {key: os.environ.get(key) for key in updates}
    try:
        for key, value in updates.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        yield
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def copy_fixture_packs(
    packs_dir: Path, names: Sequence[str] | None = None
) -> list[Path]:
    """Install fixture CMSIS-Pack(s) into *packs_dir* as slim packs.

    The source ``.pack`` fixture files are only read and extracted through
    :meth:`SupportPackManager.import_pack`; no raw ``.pack`` copy is left in
    *packs_dir*.  Returns the installed slim pack directories.
    """
    ensure_src_on_path()
    packs_dir = Path(packs_dir)
    packs_dir.mkdir(parents=True, exist_ok=True)
    selected = list(names) if names is not None else [FIXTURE_PACK_NAME]
    from emberdap.support.pack_manager import SupportPackManager

    manager = SupportPackManager(
        packs_dir=packs_dir,
        cache_dir=packs_dir.parent / "cache",
    )
    installed: list[Path] = []
    for name in selected:
        source = FIXTURE_PACKS / name
        if not source.is_file():
            raise FileNotFoundError(f"fixture pack missing: {source}")
        installed.append(manager.import_pack(source))
    return installed


@contextmanager
def fixture_home(
    *,
    with_pack: bool = True,
    isolate_qsettings: bool = True,
    prefix: str = "emberdap-test-home-",
) -> Iterator[Path]:
    """Isolated ``EMBERDAP_HOME`` with optional fixture pack and QSettings INI.

    * Removes any inherited ``EMBERDAP_PROFILES`` override so the built-in
      ``profiles/`` tree is used deterministically.
    * Installs the fixture STM32F4 pack as a slim pack into ``<home>/packs``
      by default so a plain ``MainWindow()`` / ``SupportPackManager()`` sees
      test devices without leaving a raw ``.pack`` in the test home.
    * When *isolate_qsettings* is true, patches
      ``emberdap.gui.main_window.QSettings`` to an INI file inside the temp
      home, keeping the real user registry/ini untouched.
    """
    ensure_src_on_path()
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    previous = {key: os.environ.get(key) for key in _ENV_KEYS}
    os.environ["EMBERDAP_HOME"] = str(tmp)
    os.environ["EMBERDAP_LANG"] = "zh-CN"
    os.environ["XDG_CONFIG_HOME"] = str(tmp / ".config")
    os.environ.pop("EMBERDAP_PACKS", None)
    os.environ.pop("EMBERDAP_LANG_DIR", None)
    os.environ.pop("EMBERDAP_PROFILES", None)
    try:
        from emberdap.i18n import peek_translator, reset_translator

        translator = peek_translator()
        if translator is not None and translator.is_watching:
            translator.stop_watching()
        reset_translator()
    except Exception:  # noqa: BLE001 - translator is optional in core fixtures
        pass
    patcher = None
    try:
        packs_dir = tmp / "packs"
        packs_dir.mkdir(parents=True, exist_ok=True)
        if with_pack:
            copy_fixture_packs(packs_dir)
        if isolate_qsettings:
            from PySide6.QtCore import QSettings

            import emberdap.gui.main_window as main_window

            ini_path = tmp / "settings.ini"
            patcher = patch.object(
                main_window,
                "QSettings",
                lambda *args, **kwargs: QSettings(
                    str(ini_path), QSettings.IniFormat
                ),
            )
            patcher.start()
        yield tmp
    finally:
        if patcher is not None:
            patcher.stop()
        try:
            from emberdap.i18n import peek_translator, reset_translator

            translator = peek_translator()
            if translator is not None and translator.is_watching:
                translator.stop_watching()
            reset_translator()
        except Exception:  # noqa: BLE001
            pass
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(tmp, ignore_errors=True)


def ensure_ui_evidence_dir() -> Path:
    """Create ``build/ui-evidence`` lazily (never at module import time)."""
    UI_EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    return UI_EVIDENCE_DIR


def reset_qsettings_ini(ini_path: Path) -> None:
    """Remove a temporary QSettings INI file (and its sync sidecar) if present."""
    for path in (Path(ini_path), Path(str(ini_path) + ".lock")):
        try:
            path.unlink()
        except FileNotFoundError:
            pass


__all__ = [
    "ROOT",
    "SRC",
    "FIXTURES",
    "FIXTURE_FLM",
    "FIXTURE_PACKS",
    "FIXTURE_PACK",
    "FIXTURE_PACK_NAME",
    "FIXTURE_PROFILES",
    "UI_EVIDENCE_DIR",
    "ensure_src_on_path",
    "patched_env",
    "copy_fixture_packs",
    "fixture_home",
    "ensure_ui_evidence_dir",
    "reset_qsettings_ini",
]
