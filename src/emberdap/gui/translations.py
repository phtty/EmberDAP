# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Widget translation bindings and the language selection menu."""
from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QMenu

from ..i18n import Translator, get_translator


def _resolve_params(params: dict[str, Any]) -> dict[str, Any]:
    return {key: (value() if callable(value) else value) for key, value in params.items()}


class WidgetTranslations(QObject):
    """Register translation bindings on a widget and re-apply on locale change.

    Bindings are applied immediately when registered, so widgets constructed
    with an active locale already show translated text. The object is parented
    to the owning widget and disconnects automatically when it is destroyed.
    """

    def __init__(self, parent: QObject, translator: Translator | None = None) -> None:
        super().__init__(parent)
        self._translator = translator or get_translator()
        self._callbacks: list[Callable[[], None]] = []
        self._translator.languageChanged.connect(self.retranslate)

    @property
    def translator(self) -> Translator:
        return self._translator

    def tr(self, key: str, **params: Any) -> str:
        return self._translator.tr(key, **params)

    def bind_call(self, callback: Callable[[], None], *, apply: bool = True) -> None:
        """Run *callback* now (optional) and after every language change."""
        self._callbacks.append(callback)
        if apply:
            callback()

    def bind_setter(
        self, setter: Callable[[str], None], key: str, **params: Any
    ) -> None:
        """Translate *key* and pass the result to *setter* on every change.

        Parameter values may be callables evaluated at retranslation time, so
        dynamic counts or names stay up to date.
        """
        def apply() -> None:
            setter(self._translator.tr(key, **_resolve_params(params)))

        self.bind_call(apply)

    def bind_text(self, widget, key: str, **params: Any) -> None:
        self.bind_setter(widget.setText, key, **params)

    def bind_title(self, widget, key: str, **params: Any) -> None:
        self.bind_setter(widget.setTitle, key, **params)

    def bind_tooltip(self, widget, key: str, **params: Any) -> None:
        self.bind_setter(widget.setToolTip, key, **params)

    def bind_placeholder(self, widget, key: str, **params: Any) -> None:
        self.bind_setter(widget.setPlaceholderText, key, **params)

    def bind_window_title(self, widget, key: str, **params: Any) -> None:
        self.bind_setter(widget.setWindowTitle, key, **params)

    def retranslate(self, *_args: Any) -> None:
        """Re-apply every registered binding in registration order."""
        for callback in list(self._callbacks):
            callback()


class LanguageMenu(QMenu):
    """Settings submenu listing available locales as checkable actions."""

    localeRequested = Signal(str)

    def __init__(
        self,
        parent=None,
        translator: Translator | None = None,
        translations: WidgetTranslations | None = None,
    ) -> None:
        super().__init__(parent)
        self._translator = translator or get_translator()
        self._i18n = translations or WidgetTranslations(self, self._translator)
        self._i18n.bind_title(self, "main.menu.language")
        self._translator.languagesChanged.connect(self._rebuild)
        self._translator.languageChanged.connect(self._sync_checks)
        self._rebuild()

    def _rebuild(self) -> None:
        self.clear()
        for info in self._translator.available_locales():
            action = self.addAction(info.name)
            action.setCheckable(True)
            action.setChecked(info.locale == self._translator.locale)
            action.setData(info.locale)
            action.triggered.connect(
                lambda _checked=False, locale=info.locale: self._request_locale(locale)
            )
        self._sync_checks()

    def _request_locale(self, locale: str) -> None:
        self.localeRequested.emit(locale)
        # Re-sync immediately so re-selecting the already active locale leaves
        # its check mark intact even though no languageChanged signal fires.
        self._sync_checks()

    def _sync_checks(self, *_args: Any) -> None:
        current = self._translator.locale
        for action in self.actions():
            action.setChecked(action.data() == current)


__all__ = ["LanguageMenu", "WidgetTranslations"]
