# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""GPL-3.0 and third-party license viewer dialog."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
)

from ..branding import APP_NAME, APP_VERSION
from .logo import make_app_icon
from .resources import resource_roots
from .translations import WidgetTranslations


def _candidate_roots() -> list[Path]:
    return resource_roots()


def _find_license_file(name: str) -> Path | None:
    for root in _candidate_roots():
        for rel in (Path(name), Path("licenses") / name):
            p = root / rel
            if p.is_file():
                return p
    return None


class LicenseDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._i18n = WidgetTranslations(self)
        self._i18n.bind_window_title(
            self, "dialog.license.window_title", app_name=APP_NAME
        )
        self.setWindowIcon(make_app_icon())
        self.resize(820, 600)
        self._showing_gpl = False

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)
        self.lbl_head = QLabel()
        self._i18n.bind_text(
            self.lbl_head,
            "dialog.license.header",
            app_name=APP_NAME,
            app_version=APP_VERSION,
        )
        self.lbl_head.setObjectName("cardTitle")
        head_row = QHBoxLayout()
        head_row.setSpacing(10)
        logo = QLabel()
        logo.setObjectName("licenseLogo")
        logo.setFixedSize(36, 36)
        logo.setAlignment(Qt.AlignCenter)
        logo.setPixmap(make_app_icon().pixmap(32, 32))
        head_row.addWidget(logo)
        head_row.addWidget(self.lbl_head, 1)
        root.addLayout(head_row)

        self.text = QPlainTextEdit()
        self.text.setObjectName("licenseView")
        self.text.setReadOnly(True)
        self._i18n.bind_call(self._refresh_text)
        root.addWidget(self.text, 1)

        row = QHBoxLayout()
        self.btn_toggle = QPushButton()
        self._i18n.bind_call(self._update_toggle_text)
        self.btn_toggle.clicked.connect(self._toggle_text)
        self.btn_close = QPushButton()
        self._i18n.bind_text(self.btn_close, "dialog.license.close")
        self.btn_close.clicked.connect(self.accept)
        row.addWidget(self.btn_toggle)
        row.addStretch(1)
        row.addWidget(self.btn_close)
        root.addLayout(row)

    def _summary_text(self) -> str:
        lines = [
            self._i18n.tr(
                "dialog.license.summary",
                app_name=APP_NAME,
                app_version=APP_VERSION,
            )
        ]
        notices = _find_license_file("THIRD_PARTY_NOTICES.md")
        if notices is not None:
            lines.extend(["", "=== THIRD_PARTY_NOTICES.md ===", notices.read_text(encoding="utf-8", errors="replace")])
        return "\n".join(lines)

    def _gpl_text(self) -> str:
        lic = _find_license_file("LICENSE") or _find_license_file("GPL-3.0.txt")
        if lic is not None:
            return lic.read_text(encoding="utf-8", errors="replace")
        return self._i18n.tr("dialog.license.missing_license")

    def _refresh_text(self) -> None:
        if self._showing_gpl:
            self.text.setPlainText(self._gpl_text())
        else:
            self.text.setPlainText(self._summary_text())

    def _update_toggle_text(self) -> None:
        key = (
            "dialog.license.show_summary"
            if self._showing_gpl
            else "dialog.license.show_gpl"
        )
        self.btn_toggle.setText(self._i18n.tr(key))

    def _toggle_text(self) -> None:
        self._showing_gpl = not self._showing_gpl
        self._refresh_text()
        self._update_toggle_text()
