# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Language pack files, validation, discovery and locale fallback."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

DEFAULT_LOCALE = "zh-CN"

_LOCALE_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")


class LanguagePackError(ValueError):
    """Raised when a language pack file is malformed or missing fields."""


@dataclass(frozen=True)
class LocaleInfo:
    """Public description of an available locale."""

    locale: str
    name: str


@dataclass(frozen=True)
class LanguageFileError:
    """A language pack file that could not be loaded."""

    path: Path
    message: str


def normalize_locale(tag: str) -> str:
    """Normalize a BCP-47-like tag to ``ll-CC``/``ll-Script`` form.

    POSIX locale strings such as ``zh_CN.UTF-8`` or ``sr_RS@latin`` are
    accepted by stripping the codeset and modifier suffixes first.
    """
    cleaned = tag.strip().split(".", 1)[0].split("@", 1)[0]
    parts = [part for part in cleaned.replace("_", "-").split("-") if part]
    if not parts:
        return ""
    normalized = [parts[0].lower()]
    for part in parts[1:]:
        if len(part) == 2:
            normalized.append(part.upper())
        elif len(part) == 4:
            normalized.append(part.capitalize())
        else:
            normalized.append(part)
    return "-".join(normalized)


def format_message(template: str, params: Mapping[str, Any]) -> str:
    """Interpolate ``str.format`` placeholders, falling back to the template."""
    if not params:
        return template
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise LanguagePackError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


class LanguagePack:
    """One locale's validated strings, optionally merged with user overrides."""

    def __init__(
        self,
        locale: str,
        name: str,
        strings: Mapping[str, str],
        sources: Iterable[Path] = (),
    ) -> None:
        self.locale = locale
        self.name = name
        self.strings: dict[str, str] = dict(strings)
        self.sources: tuple[Path, ...] = tuple(Path(p) for p in sources)

    @classmethod
    def from_file(cls, path: Path) -> "LanguagePack":
        path = Path(path)
        try:
            text = path.read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise LanguagePackError(f"cannot read {path.name}: {exc}") from exc
        try:
            raw = json.loads(text, object_pairs_hook=_reject_duplicate_keys)
        except json.JSONDecodeError as exc:
            raise LanguagePackError(
                f"{path.name}: invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}"
            ) from exc
        except LanguagePackError as exc:
            raise LanguagePackError(f"{path.name}: {exc}") from exc
        if not isinstance(raw, dict):
            raise LanguagePackError(f"{path.name}: root must be a JSON object")
        meta = raw.get("meta")
        if not isinstance(meta, dict):
            raise LanguagePackError(f"{path.name}: missing 'meta' object")
        raw_locale = meta.get("locale")
        if not isinstance(raw_locale, str) or not _LOCALE_RE.match(raw_locale.strip()):
            raise LanguagePackError(f"{path.name}: invalid or missing meta.locale")
        locale = normalize_locale(raw_locale)
        name = meta.get("name")
        if not isinstance(name, str) or not name.strip():
            raise LanguagePackError(f"{path.name}: missing meta.name")
        strings = raw.get("strings")
        if not isinstance(strings, dict):
            raise LanguagePackError(f"{path.name}: missing 'strings' object")
        clean: dict[str, str] = {}
        for key, value in strings.items():
            if not isinstance(key, str) or not key.strip():
                raise LanguagePackError(f"{path.name}: empty string key")
            if not isinstance(value, str):
                raise LanguagePackError(
                    f"{path.name}: value for {key!r} must be a string"
                )
            clean[key] = value
        return cls(locale, name.strip(), clean, sources=(path,))

    def get(self, key: str) -> str | None:
        return self.strings.get(key)

    def merged_with(self, overlay: "LanguagePack") -> "LanguagePack":
        """Return a pack with *overlay* strings layered over this one."""
        if normalize_locale(self.locale) != normalize_locale(overlay.locale):
            raise LanguagePackError(
                f"cannot merge {overlay.locale!r} into {self.locale!r}"
            )
        strings = dict(self.strings)
        strings.update(overlay.strings)
        return LanguagePack(
            self.locale,
            overlay.name or self.name,
            strings,
            sources=self.sources + overlay.sources,
        )


class LanguageCatalog:
    """Discovered language packs with locale resolution and load errors."""

    def __init__(
        self,
        packs: Mapping[str, LanguagePack],
        errors: Iterable[LanguageFileError] = (),
        directories: Iterable[Path] = (),
    ) -> None:
        self._packs: dict[str, LanguagePack] = {
            normalize_locale(locale): pack for locale, pack in packs.items()
        }
        self.errors: tuple[LanguageFileError, ...] = tuple(errors)
        self.directories: tuple[Path, ...] = tuple(Path(d) for d in directories)

    @classmethod
    def discover(
        cls,
        directories: Iterable[Path],
        *,
        previous: "LanguageCatalog | None" = None,
    ) -> "LanguageCatalog":
        """Scan *directories* in order; later files override earlier strings.

        When a previously valid file fails to parse during a reload, the old
        pack for that locale is retained so the UI keeps its previous strings.
        """
        dirs = [Path(d) for d in directories]
        packs: dict[str, LanguagePack] = {}
        errors: list[LanguageFileError] = []
        failed_locales: set[str] = set()
        for directory in dirs:
            try:
                if not directory.is_dir():
                    continue
                files = sorted(
                    path
                    for path in directory.iterdir()
                    if path.is_file() and path.suffix.lower() == ".json"
                )
            except OSError:
                continue
            for path in files:
                try:
                    pack = LanguagePack.from_file(path)
                except (OSError, LanguagePackError) as exc:
                    errors.append(LanguageFileError(path, str(exc)))
                    failed_locales.add(normalize_locale(path.stem))
                    continue
                existing = packs.get(pack.locale)
                packs[pack.locale] = existing.merged_with(pack) if existing else pack
        if previous is not None:
            for locale in failed_locales:
                old = previous.pack(locale)
                if old is not None:
                    packs[locale] = old
        return cls(packs, errors, dirs)

    def pack(self, locale: str) -> LanguagePack | None:
        return self._packs.get(normalize_locale(locale))

    def packs(self) -> tuple[LanguagePack, ...]:
        return tuple(self._packs.values())

    def locales(self) -> tuple[LocaleInfo, ...]:
        infos = [LocaleInfo(p.locale, p.name) for p in self._packs.values()]
        infos.sort(key=lambda info: (0 if info.locale == DEFAULT_LOCALE else 1, info.locale))
        return tuple(infos)

    def resolve(self, requested: str | None) -> str | None:
        """Resolve *requested* to an available locale (exact or language prefix)."""
        if not requested:
            return None
        norm = normalize_locale(requested)
        if norm in self._packs:
            return norm
        base = norm.split("-")[0]
        if not base:
            return None
        candidates = sorted(loc for loc in self._packs if loc.split("-")[0] == base)
        return candidates[0] if candidates else None


__all__ = [
    "DEFAULT_LOCALE",
    "LanguageCatalog",
    "LanguageFileError",
    "LanguagePack",
    "LanguagePackError",
    "LocaleInfo",
    "format_message",
    "normalize_locale",
]
