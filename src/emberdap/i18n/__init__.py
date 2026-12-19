# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""User-interface localization: language packs, lookup and hot reload."""
from .catalog import (
    DEFAULT_LOCALE,
    LanguageCatalog,
    LanguageFileError,
    LanguagePack,
    LanguagePackError,
    LocaleInfo,
    format_message,
    normalize_locale,
)
from .translator import (
    Translator,
    get_translator,
    peek_translator,
    reset_translator,
    set_translator,
    system_locale,
    tr,
)

__all__ = [
    "DEFAULT_LOCALE",
    "LanguageCatalog",
    "LanguageFileError",
    "LanguagePack",
    "LanguagePackError",
    "LocaleInfo",
    "Translator",
    "format_message",
    "get_translator",
    "normalize_locale",
    "peek_translator",
    "reset_translator",
    "set_translator",
    "system_locale",
    "tr",
]
