# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Tabbed hex viewer/editor widget for EmberDAP.

Each tab shows one firmware/binary file with:
  - Read-only / big-endian check boxes
  - Base address entry + "更改基址"
  - X1 / X2 / X4 byte grouping modes
  - Undo / Redo / Save file
  - Hex + ASCII dump (double-click a hex cell when read-only is off to edit)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtWidgets import (
    QCheckBox, QInputDialog, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
    QVBoxLayout, QHBoxLayout, QWidget, QFileDialog,
)

from ..firmware import FirmwareImage, Segment
from .file_dialogs import FileDialogService
from .icons import make_icon
from .translations import WidgetTranslations

HEX_COL_START = 10          # 8 address hex digits + 2 spaces
ASCII_HEADER = "0123456789ABCDEF"


class HexPlainTextEdit(QPlainTextEdit):
    cellDoubleClicked = Signal(int, int)  # line, column

    def __init__(self, parent=None):
        super().__init__(parent)
        self.allow_edit = False
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setTabChangesFocus(True)

    def mouseDoubleClickEvent(self, event):  # noqa: N802
        if self.allow_edit:
            cur = self.cursorForPosition(event.position().toPoint())
            self.cellDoubleClicked.emit(cur.blockNumber(), cur.positionInBlock())
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


@dataclass
class HexDocument:
    path: Path | None
    filename: str
    data: bytearray
    base_addr: int
    fmt: str = "bin"          # "bin" or "hex"
    read_only: bool = True
    big_endian: bool = False
    width_mode: int = 1
    dirty: bool = False
    undo_stack: list[bytes] = field(default_factory=list)
    redo_stack: list[bytes] = field(default_factory=list)
    firmware: FirmwareImage | None = None

    def build_firmware(self) -> None:
        self.firmware = FirmwareImage([Segment(self.base_addr, bytes(self.data))])


class HexViewWidget(QWidget):
    documentChanged = Signal()
    documentSaved = Signal()
    message = Signal(str)

    def __init__(self, doc: HexDocument, parent=None):
        super().__init__(parent)
        self._i18n = WidgetTranslations(self)
        self.doc = doc
        self._build()
        if self.doc.firmware is None:
            self.doc.build_firmware()
        self._apply_state()
        self.refresh()
        self._i18n.bind_call(self._retranslate_view, apply=False)

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        bar = QWidget()
        bar.setObjectName("hexToolbar")
        bv = QVBoxLayout(bar)
        bv.setContentsMargins(8, 4, 8, 4)
        bv.setSpacing(3)
        bl = QHBoxLayout()
        bl.setSpacing(5)

        self.chk_readonly = QCheckBox()
        self.chk_readonly.setMinimumHeight(22)
        self.chk_readonly.setChecked(self.doc.read_only)
        self.chk_readonly.toggled.connect(self._on_readonly_toggled)
        self._i18n.bind_text(self.chk_readonly, "hex.read_only")
        bl.addWidget(self.chk_readonly)

        self.base_edit = QLineEdit(f"0x{self.doc.base_addr:08X}")
        self.base_edit.setFixedWidth(108)
        self.base_edit.setMaxLength(10)
        self.base_edit.setAlignment(Qt.AlignCenter)
        self.base_edit.setInputMethodHints(
            Qt.ImhLatinOnly | Qt.ImhNoPredictiveText
        )
        self.base_edit.returnPressed.connect(self.change_base)
        bl.addWidget(self.base_edit)

        self.btn_base = QPushButton()
        self.btn_base.setObjectName("miniButton")
        self.btn_base.clicked.connect(self.change_base)
        self._i18n.bind_text(self.btn_base, "hex.change_base")
        bl.addWidget(self.btn_base)

        self.chk_big = QCheckBox()
        self.chk_big.setMinimumHeight(22)
        self.chk_big.setChecked(self.doc.big_endian)
        self.chk_big.toggled.connect(self._on_big_endian_toggled)
        self._i18n.bind_text(self.chk_big, "hex.big_endian")
        bl.addWidget(self.chk_big)

        bl.addStretch(1)
        bl2 = QHBoxLayout()
        bl2.setSpacing(5)

        self.mode_buttons: dict[int, QPushButton] = {}
        for mode in (1, 2, 4):
            b = QPushButton(f"X{mode}")
            b.setObjectName("modeButton")
            b.setCheckable(True)
            b.setFixedWidth(28)
            b.setChecked(self.doc.width_mode == mode)
            b.clicked.connect(lambda _=False, m=mode: self._set_mode(m))
            self.mode_buttons[mode] = b
            bl2.addWidget(b)

        bl2.addStretch(1)
        self.btn_undo = QPushButton()
        self.btn_undo.setObjectName("miniButton")
        self.btn_undo.clicked.connect(self.undo)
        self._i18n.bind_text(self.btn_undo, "hex.undo")
        self.btn_redo = QPushButton()
        self.btn_redo.setObjectName("miniButton")
        self.btn_redo.clicked.connect(self.redo)
        self._i18n.bind_text(self.btn_redo, "hex.redo")
        self.btn_save = QPushButton(make_icon("save"), "")
        self.btn_save.setProperty("icon_name", "save")
        self.btn_save.setObjectName("miniButton")
        self.btn_save.setIconSize(QSize(15, 15))
        self.btn_save.clicked.connect(self.save_file)
        self._i18n.bind_text(self.btn_save, "hex.save_file")
        bl2.addWidget(self.btn_undo)
        bl2.addWidget(self.btn_redo)
        bl2.addWidget(self.btn_save)
        bv.addLayout(bl)
        bv.addLayout(bl2)
        root.addWidget(bar)

        self.view = HexPlainTextEdit()
        self.view.setObjectName("hexView")
        self.view.cellDoubleClicked.connect(self._on_cell_double_clicked)
        root.addWidget(self.view, 1)

    # ---- state / formatting ------------------------------------------------
    def _apply_state(self) -> None:
        ro = self.doc.read_only
        self.chk_readonly.setChecked(ro)
        self.chk_big.setChecked(self.doc.big_endian)
        for m, b in self.mode_buttons.items():
            b.setChecked(self.doc.width_mode == m)
        self.view.allow_edit = not ro
        self.view.setReadOnly(True)
        self.view.setCursor(Qt.ArrowCursor if ro else Qt.IBeamCursor)
        self.btn_undo.setEnabled(bool(self.doc.undo_stack))
        self.btn_redo.setEnabled(bool(self.doc.redo_stack))

    def _on_readonly_toggled(self, checked: bool) -> None:
        self.doc.read_only = checked
        self.view.allow_edit = not checked
        self.view.setCursor(Qt.ArrowCursor if checked else Qt.IBeamCursor)
        if not checked:
            self.message.emit(self._i18n.tr("hex.message.readonly_off"))
        else:
            self.message.emit(self._i18n.tr("hex.message.readonly_on"))

    def _on_big_endian_toggled(self, checked: bool) -> None:
        self.doc.big_endian = checked
        self.refresh()

    def _set_mode(self, mode: int) -> None:
        self.doc.width_mode = mode
        for m, b in self.mode_buttons.items():
            b.setChecked(m == mode)
        self.refresh()

    def refresh(self) -> None:
        data = self.doc.data
        base = self.doc.base_addr
        mode = self.doc.width_mode
        big = self.doc.big_endian
        units_per_row = 16 // mode
        unit_width = mode * 2
        hex_width = units_per_row * (unit_width + 1) - 1

        lines: list[str] = []
        header_units = " ".join(f"{(i * mode):0{unit_width}X}" for i in range(units_per_row))
        lines.append(" " * HEX_COL_START + header_units.ljust(hex_width) + "  " + ASCII_HEADER)
        for row_start in range(0, len(data), 16):
            chunk = data[row_start:row_start + 16]
            units: list[str] = []
            for i in range(0, len(chunk), mode):
                part = bytes(chunk[i:i + mode])
                if len(part) == mode:
                    val = int.from_bytes(part, "big" if big else "little")
                    units.append(f"{val:0{unit_width}X}")
                else:
                    val = int.from_bytes(part, "big" if big else "little")
                    units.append(f"{val:0{len(part) * 2}X}".ljust(unit_width))
            while len(units) < units_per_row:
                units.append(" " * unit_width)
            hex_part = " ".join(units)
            ascii_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
            lines.append(f"{base + row_start:08X}  {hex_part}  {ascii_part}")
        if not data:
            lines.append(self._i18n.tr("hex.empty_file"))

        vbar = self.view.verticalScrollBar()
        hbar = self.view.horizontalScrollBar()
        vpos, hpos = vbar.value(), hbar.value()
        self.view.setPlainText("\n".join(lines))
        vbar.setValue(vpos)
        hbar.setValue(hpos)
        self.base_edit.setText(f"0x{base:08X}")
        self._apply_state()

    def _retranslate_view(self) -> None:
        if not self.doc.data:
            self.refresh()

    # ---- editing / base / save --------------------------------------------
    def _push_undo(self) -> None:
        self.doc.undo_stack.append(bytes(self.doc.data))
        if len(self.doc.undo_stack) > 100:
            self.doc.undo_stack.pop(0)
        self.doc.redo_stack.clear()

    def _on_cell_double_clicked(self, line: int, col: int) -> None:
        if self.doc.read_only or line < 1:
            return
        mode = self.doc.width_mode
        unit_width = mode * 2
        units_per_row = 16 // mode
        if col < HEX_COL_START or col >= HEX_COL_START + units_per_row * (unit_width + 1) - 1:
            return
        unit_idx = (col - HEX_COL_START) // (unit_width + 1)
        if unit_idx >= units_per_row:
            return
        row = line - 1
        off = row * 16 + unit_idx * mode
        if off >= len(self.doc.data):
            return
        part = bytes(self.doc.data[off:off + mode])
        cur_val = int.from_bytes(part, "big" if self.doc.big_endian else "little")
        cur_str = f"{cur_val:0{len(part) * 2}X}"
        addr = self.doc.base_addr + off
        text, ok = QInputDialog.getText(
            self,
            self._i18n.tr("hex.dialog.edit.title"),
            self._i18n.tr(
                "hex.dialog.edit.prompt", addr=addr, digits=len(part) * 2
            ),
            text=cur_str,
        )
        if not ok:
            return
        try:
            new_val = int(text.strip(), 16)
        except Exception:
            QMessageBox.warning(
                self,
                self._i18n.tr("hex.dialog.input_error.title"),
                self._i18n.tr("hex.dialog.input_error.invalid_hex", value=text),
            )
            return
        if new_val < 0 or new_val >= (1 << (8 * len(part))):
            QMessageBox.warning(
                self,
                self._i18n.tr("hex.dialog.input_error.title"),
                self._i18n.tr("hex.dialog.input_error.out_of_range"),
            )
            return
        new_bytes = new_val.to_bytes(len(part), "big" if self.doc.big_endian else "little")
        self._push_undo()
        self.doc.data[off:off + len(part)] = new_bytes
        self.doc.dirty = True
        self.doc.build_firmware()
        self.refresh()
        self.documentChanged.emit()
        self.message.emit(
            self._i18n.tr(
                "hex.message.modified",
                addr=addr,
                data=new_bytes.hex(" ").upper(),
            )
        )

    def undo(self) -> None:
        if not self.doc.undo_stack:
            return
        self.doc.redo_stack.append(bytes(self.doc.data))
        self.doc.data[:] = self.doc.undo_stack.pop()
        self.doc.dirty = True
        self.doc.build_firmware()
        self.refresh()
        self.documentChanged.emit()
        self.message.emit(self._i18n.tr("hex.message.undone"))

    def redo(self) -> None:
        if not self.doc.redo_stack:
            return
        self.doc.undo_stack.append(bytes(self.doc.data))
        self.doc.data[:] = self.doc.redo_stack.pop()
        self.doc.dirty = True
        self.doc.build_firmware()
        self.refresh()
        self.documentChanged.emit()
        self.message.emit(self._i18n.tr("hex.message.redone"))

    def change_base(self) -> None:
        text = self.base_edit.text().strip()
        try:
            base = int(text, 16)  # accepts both "08000000" and "0x08000000"
        except Exception:
            QMessageBox.warning(
                self,
                self._i18n.tr("hex.dialog.base_error.title"),
                self._i18n.tr("hex.dialog.base_error.invalid_hex", value=text),
            )
            self.base_edit.setText(f"0x{self.doc.base_addr:08X}")
            return
        if base < 0 or base > 0xFFFFFFFF:
            QMessageBox.warning(
                self,
                self._i18n.tr("hex.dialog.base_error.title"),
                self._i18n.tr("hex.dialog.base_error.out_of_range"),
            )
            self.base_edit.setText(f"0x{self.doc.base_addr:08X}")
            return
        self.doc.base_addr = base
        self.doc.build_firmware()
        self.refresh()
        self.documentChanged.emit()
        self.message.emit(self._i18n.tr("hex.message.base_changed", base=base))

    def save_file(self) -> None:
        path = self.doc.path
        if self.doc.fmt == "elf":
            default = str(path.with_suffix(".hex")) if path is not None else (self.doc.filename + ".hex")
            p, selected_filter = QFileDialog.getSaveFileName(
                self,
                self._i18n.tr("hex.dialog.export.title"),
                default,
                self._i18n.tr("hex.dialog.export.filter"),
            )
            if not p:
                return
            p = FileDialogService.ensure_suffix(p, selected_filter, ".hex")
            try:
                if self.doc.firmware is None:
                    self.doc.build_firmware()
                if p.lower().endswith(".bin"):
                    self.doc.firmware.save_bin(p)
                else:
                    self.doc.firmware.save_hex(p)
                self.doc.dirty = False
                self.message.emit(self._i18n.tr("hex.message.saved", path=p))
                self.documentSaved.emit()
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(
                    self,
                    self._i18n.tr("hex.dialog.save_failed.title"),
                    self._i18n.tr(
                        "hex.dialog.save_failed.detail",
                        error_type=type(exc).__name__,
                        error=exc,
                    ),
                )
            return
        if path is None:
            p, selected_filter = QFileDialog.getSaveFileName(
                self,
                self._i18n.tr("hex.save_file"),
                self.doc.filename,
                self._i18n.tr("hex.dialog.save.filter"),
            )
            if not p:
                return
            p = FileDialogService.ensure_suffix(p, selected_filter, ".bin")
            path = Path(p)
            self.doc.path = path
            self.doc.filename = path.name
        try:
            suffix = path.suffix.lower()
            if suffix in (".hex", ".ihex") or (self.doc.fmt == "hex" and suffix != ".bin"):
                if self.doc.firmware is None:
                    self.doc.build_firmware()
                self.doc.firmware.save_hex(path)
            else:
                path.write_bytes(bytes(self.doc.data))
            self.doc.dirty = False
            self.message.emit(self._i18n.tr("hex.message.saved", path=path))
            self.documentSaved.emit()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(
                self,
                self._i18n.tr("hex.dialog.save_failed.title"),
                self._i18n.tr(
                    "hex.dialog.save_failed.detail",
                    error_type=type(exc).__name__,
                    error=exc,
                ),
            )
