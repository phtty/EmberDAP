# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Runtime translator service with locale fallback and hot reload."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Iterable, Mapping

from PySide6.QtCore import QFileSystemWatcher, QLocale, QObject, QTimer, Signal

from .catalog import (
    DEFAULT_LOCALE,
    LanguageCatalog,
    LanguageFileError,
    LanguagePack,
    LocaleInfo,
    format_message,
    normalize_locale,
)

_POSIX_LOCALE_RE = re.compile(r"^[A-Za-z]{2,3}(?:[_-][A-Za-z0-9]+)*(?:[.@].*)?$")


def system_locale() -> str | None:
    """Detect the desktop/system UI locale as a normalized locale tag.

    POSIX environment variables take precedence because tests and users can
    override them explicitly; ``C``/``POSIX`` map to English, and Qt's system
    locale is used as a cross-platform fallback.
    """
    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(key, "").strip()
        if not value:
            continue
        tag = value.split(".", 1)[0].split("@", 1)[0]
        if tag.upper() in {"C", "POSIX"}:
            return "en-US"
        if not _POSIX_LOCALE_RE.match(value):
            continue
        normalized = normalize_locale(value)
        if normalized:
            return normalized
    try:
        for language in QLocale.system().uiLanguages():
            normalized = normalize_locale(language)
            if normalized and not normalized.lower().startswith("c"):
                return normalized
    except Exception:  # noqa: BLE001 - Qt locale lookup is best effort
        pass
    return None


class Translator(QObject):
    """Loads language packs and exposes translated strings.

    Signals:
        languageChanged(locale) -- active locale or its strings changed; bound
            widgets should re-apply their translations.
        languagesChanged() -- the set of available locales changed.
        reloadFailed(message) -- a hot reload encountered an invalid file; the
            previous strings are retained.
    """

    languageChanged = Signal(str)
    languagesChanged = Signal()
    reloadFailed = Signal(str)

    def __init__(
        self,
        *,
        lang_dirs: Iterable[Path] | None = None,
        user_dir: Path | None = None,
        locale: str | None = None,
        watch: bool = False,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._explicit_lang_dirs = [Path(d) for d in lang_dirs] if lang_dirs is not None else None
        self._explicit_user_dir = Path(user_dir) if user_dir is not None else None
        env_locale = os.environ.get("EMBERDAP_LANG")
        # Core/CLI default stays zh-CN for backwards compatibility; the GUI
        # explicitly consults system_locale() when no saved/override locale
        # exists (see MainWindow).
        preferred = locale or env_locale or DEFAULT_LOCALE
        self._locale = normalize_locale(preferred) or DEFAULT_LOCALE
        self._catalog = LanguageCatalog.discover(self._scan_dirs())
        resolved = self._catalog.resolve(self._locale)
        self._locale = resolved or DEFAULT_LOCALE
        self._pack = self._catalog.pack(self._locale)
        self._default_pack = self._catalog.pack(DEFAULT_LOCALE)
        self._errors: list[str] = self._format_errors(self._catalog.errors)
        self._watcher: QFileSystemWatcher | None = None
        self._debounce: QTimer | None = None
        if watch:
            self.start_watching()

    # ------------------------------------------------------------------ paths
    def _scan_dirs(self) -> list[Path]:
        # Imported lazily: ``emberdap.support`` imports package modules that in
        # turn use ``tr`` at module import time, so a top-level import here
        # would create a circular import.
        from ..support.paths import builtin_lang_dirs, user_lang_dir

        if self._explicit_lang_dirs is not None:
            dirs = list(self._explicit_lang_dirs)
        else:
            # ``builtin_lang_dirs()`` lists candidates from highest to lowest
            # priority; the catalog applies later directories over earlier ones.
            dirs = list(reversed(builtin_lang_dirs()))
        user = self._explicit_user_dir if self._explicit_user_dir is not None else user_lang_dir()
        if user not in dirs:
            dirs.append(user)
        return dirs

    # --------------------------------------------------------------- properties
    @property
    def locale(self) -> str:
        return self._locale

    @property
    def errors(self) -> tuple[str, ...]:
        return tuple(self._errors)

    @property
    def is_watching(self) -> bool:
        return self._watcher is not None

    def available_locales(self) -> tuple[LocaleInfo, ...]:
        return self._catalog.locales()

    def locale_name(self, locale: str | None = None) -> str:
        pack = self._catalog.pack(locale or self._locale)
        return pack.name if pack is not None else (locale or self._locale)

    # -------------------------------------------------------------- translation
    def tr(self, key: str, **params: object) -> str:
        """Return the string for *key* in the active locale."""
        template = self._lookup(key)
        if template is None:
            return key
        return format_message(template, params)

    def _lookup(self, key: str) -> str | None:
        template = self._pack.get(key) if self._pack is not None else None
        if template is None and self._default_pack is not None:
            template = self._default_pack.get(key)
        return template

    def set_locale(self, locale: str) -> str:
        """Activate *locale* (with fallback to the default) and notify listeners."""
        resolved = self._catalog.resolve(locale) or DEFAULT_LOCALE
        changed = resolved != self._locale
        self._locale = resolved
        self._pack = self._catalog.pack(resolved)
        if changed:
            self.languageChanged.emit(resolved)
        return resolved

    # -------------------------------------------------------------------- reload
    def reload(self) -> None:
        """Rescan language directories; keep old strings for broken files."""
        old_locales = [(info.locale, info.name) for info in self._catalog.locales()]
        old_locale = self._locale
        old_pack = self._pack
        old_strings = dict(old_pack.strings) if old_pack is not None else None

        self._catalog = LanguageCatalog.discover(
            self._scan_dirs(), previous=self._catalog
        )
        self._locale = self._catalog.resolve(self._locale) or DEFAULT_LOCALE
        self._pack = self._catalog.pack(self._locale)
        self._default_pack = self._catalog.pack(DEFAULT_LOCALE)
        self._errors = self._format_errors(self._catalog.errors)
        self._refresh_watches()

        new_locales = [(info.locale, info.name) for info in self._catalog.locales()]
        if new_locales != old_locales:
            self.languagesChanged.emit()
        new_strings = dict(self._pack.strings) if self._pack is not None else None
        if new_strings != old_strings or self._locale != old_locale:
            self.languageChanged.emit(self._locale)
        if self._errors:
            self.reloadFailed.emit("; ".join(self._errors))

    @staticmethod
    def _format_errors(errors: Iterable[LanguageFileError]) -> list[str]:
        return [error.message for error in errors]

    # ----------------------------------------------------------------- watching
    def start_watching(self) -> None:
        """Watch language directories and files and reload on changes."""
        if self._watcher is not None:
            return
        self._watcher = QFileSystemWatcher(self)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(150)
        self._debounce.timeout.connect(self.reload)
        self._watcher.directoryChanged.connect(self._schedule_reload)
        self._watcher.fileChanged.connect(self._schedule_reload)
        self._refresh_watches()

    def stop_watching(self) -> None:
        if self._watcher is None:
            return
        directories = self._watcher.directories()
        files = self._watcher.files()
        if directories:
            self._watcher.removePaths(directories)
        if files:
            self._watcher.removePaths(files)
        if self._debounce is not None:
            self._debounce.stop()
        self._watcher.deleteLater()
        self._watcher = None
        if self._debounce is not None:
            self._debounce.deleteLater()
            self._debounce = None

    def _schedule_reload(self, _path: str = "") -> None:
        if self._debounce is not None:
            self._debounce.start()

    def _refresh_watches(self) -> None:
        if self._watcher is None:
            return
        wanted: set[str] = set()
        for directory in self._catalog.directories:
            try:
                if directory.is_dir():
                    wanted.add(str(directory))
            except OSError:
                continue
        for pack in self._catalog.packs():
            for source in pack.sources:
                try:
                    if source.is_file():
                        wanted.add(str(source))
                except OSError:
                    continue
        current = set(self._watcher.directories()) | set(self._watcher.files())
        removed = sorted(current - wanted)
        added = sorted(wanted - current)
        if removed:
            self._watcher.removePaths(removed)
        if added:
            self._watcher.addPaths(added)


_translator: Translator | None = None


def get_translator() -> Translator:
    """Return the process-wide translator service (created lazily)."""
    global _translator
    if _translator is None:
        _translator = Translator()
    return _translator


def peek_translator() -> Translator | None:
    """Return the existing process-wide translator without creating one."""
    return _translator


def set_translator(translator: Translator | None) -> None:
    """Replace the process-wide translator (primarily for tests/embedding)."""
    global _translator
    _translator = translator


def reset_translator() -> None:
    """Drop the process-wide translator so the next call recreates it."""
    set_translator(None)


def tr(key: str, **params: object) -> str:
    """Translate *key* using the process-wide translator."""
    return get_translator().tr(key, **params)


__all__ = [
    "Translator",
    "get_translator",
    "peek_translator",
    "reset_translator",
    "set_translator",
    "system_locale",
    "tr",
]
