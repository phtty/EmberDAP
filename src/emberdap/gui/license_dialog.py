# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""GPL-3.0 and third-party license viewer dialog."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
)

from ..branding import APP_NAME, APP_VERSION
from .logo import make_app_icon


def _candidate_roots(assets_dir=None) -> list[Path]:
    roots: list[Path] = []
    if assets_dir:
        p = Path(assets_dir).resolve()
        roots.extend([p.parent, p])
    roots.append(Path(__file__).resolve().parents[3])
    if getattr(sys, "frozen", False):
        roots.append(Path(sys.executable).resolve().parent)
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            roots.append(Path(meipass))
    seen: set[Path] = set()
    out: list[Path] = []
    for r in roots:
        if r not in seen and r.exists():
            seen.add(r)
            out.append(r)
    return out


def _find_license_file(name: str, assets_dir=None) -> Path | None:
    for root in _candidate_roots(assets_dir):
        for rel in (Path(name), Path("licenses") / name):
            p = root / rel
            if p.is_file():
                return p
    return None


class LicenseDialog(QDialog):
    def __init__(self, parent=None, assets_dir=None):
        super().__init__(parent)
        self.assets_dir = assets_dir
        self.setWindowTitle(f"开源许可 - {APP_NAME}")
        self.setWindowIcon(make_app_icon())
        self.resize(820, 600)
        self._showing_gpl = False

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)
        self.lbl_head = QLabel(
            f"{APP_NAME} {APP_VERSION} —— 自由软件，依据 GNU GPL v3（GPL-3.0-only）发布"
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
        self.text.setPlainText(self._summary_text())
        root.addWidget(self.text, 1)

        row = QHBoxLayout()
        self.btn_toggle = QPushButton("查看 GPL-3.0 全文")
        self.btn_toggle.clicked.connect(self._toggle_text)
        self.btn_close = QPushButton("关闭")
        self.btn_close.clicked.connect(self.accept)
        row.addWidget(self.btn_toggle)
        row.addStretch(1)
        row.addWidget(self.btn_close)
        root.addLayout(row)

    def _summary_text(self) -> str:
        lines = [
            f"{APP_NAME} {APP_VERSION}",
            "",
            "本程序是自由软件：你可以依据 GNU 通用公共许可证第 3 版（GPL-3.0-only）",
            "的条款重新分发和/或修改它。本程序按“原样”提供，不附带任何担保，",
            "包括适销性或特定用途适用性的担保。",
            "",
            "项目源代码许可证：GPL-3.0-only（见 LICENSE）",
            "",
            "第三方组件：",
            "  - pyOCD 0.47.0：Apache-2.0",
            "  - PySide6 / shiboken6 / Qt 6.12.1：LGPL-3.0-only（或 GPL / Qt 商业许可）",
            "  - libusb 1.0.30.1：LGPL-2.1-or-later（libusb-package 包装层 Apache-2.0）",
            "  - pyusb 1.3.1：BSD-3-Clause",
            "  - hidapi / cython-hidapi 0.16.0：BSD（本项目采用 BSD 条款）",
            "  - intelhex 2.3.0：BSD",
            "  - pyelftools 0.33：Public Domain",
            "  - Python 3.11：PSF License",
            "  - PyInstaller 6.22.3：GPLv2 + bootloader exception（构建工具）",
            "",
            "完整第三方清单见 THIRD_PARTY_NOTICES.md 及 licenses/ 目录。",
            "",
            "注意：assets/ 中从参考软件还原的芯片数据库、FLM 算法、选项字节 JSON 等资源，",
            "其授权情况可能不适用于本项目 GPL-3.0 许可，公开再分发前请确认授权或替换数据源。",
        ]
        notices = _find_license_file("THIRD_PARTY_NOTICES.md", self.assets_dir)
        if notices is not None:
            lines.extend(["", "=== THIRD_PARTY_NOTICES.md ===", notices.read_text(encoding="utf-8", errors="replace")])
        return "\n".join(lines)

    def _toggle_text(self) -> None:
        if self._showing_gpl:
            self.text.setPlainText(self._summary_text())
            self.btn_toggle.setText("查看 GPL-3.0 全文")
            self._showing_gpl = False
            return
        lic = _find_license_file("LICENSE", self.assets_dir) or _find_license_file("GPL-3.0.txt", self.assets_dir)
        if lic is not None:
            self.text.setPlainText(lic.read_text(encoding="utf-8", errors="replace"))
        else:
            self.text.setPlainText(
                "未在程序目录找到 LICENSE 文件。\n"
                "GNU GPL v3 全文可从 https://www.gnu.org/licenses/gpl-3.0.txt 获取。"
            )
        self.btn_toggle.setText("返回许可摘要")
        self._showing_gpl = True
