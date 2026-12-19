# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Option-bytes configuration dialog: read / edit / program via support adapter."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QComboBox, QLineEdit, QMessageBox, QHeaderView,
    QAbstractItemView, QPlainTextEdit,
)

from ..dap import CmsisDapProbe
from ..i18n import tr
from ..target import CortexMTarget
from ..option_bytes import OptionConfig, ProfileError, load_option_config
from .translations import WidgetTranslations

_UNLOCK_PRESETS = (
    ("RDP", 0xAA, "dialog.option_bytes.unlock_preset.rdp"),
    ("FAP", 0xA5, "dialog.option_bytes.unlock_preset.fap"),
    ("SPC", 0xAA, "dialog.option_bytes.unlock_preset.spc"),
)


class OptionBytesDialog(QDialog):
    def __init__(self, parent, cfg_path: Path | None, chip, probe_id: str, clock: int, port: str,
                 opt_flm_path: Path | None = None, db=None, preset_rdp_level0: bool = False,
                 adapter=None):
        super().__init__(parent)
        self._i18n = WidgetTranslations(self)
        self.resize(920, 600)
        self.chip = chip
        self._i18n.bind_window_title(
            self, "dialog.option_bytes.window_title", model=self.chip.model
        )
        self.probe_id = probe_id
        self.clock = clock
        self.port = port
        self.opt_flm_path = opt_flm_path
        self.db = db
        self.preset_rdp_level0 = preset_rdp_level0
        self.adapter = adapter
        self.config, self._config_error = self._load_config(cfg_path)
        self.raw_words: list[int] = [0] * (self.config.word_count if self.config else 0)
        self._read_done = False
        self._widgets: dict[tuple[int, str], object] = {}
        self._build()
        self._render_fields()
        if self.preset_rdp_level0:
            preset = self._apply_unlock_preset()
            if preset is None:
                msg = self._i18n.tr("dialog.option_bytes.msg.unlock_no_fields")
            else:
                name, label = preset
                msg = self._i18n.tr(
                    "dialog.option_bytes.msg.unlock_preset_applied",
                    name=name,
                    label=label,
                )
            self.detail.setPlainText(self._with_metadata(msg))

    @staticmethod
    def _load_config(cfg_path: Path | None) -> tuple[OptionConfig | None, str]:
        if cfg_path is None:
            return None, tr("dialog.option_bytes.error.no_profile_path")
        try:
            return load_option_config(cfg_path), ""
        except ProfileError as exc:
            return None, str(exc)
        except Exception as exc:  # noqa: BLE001
            return None, f"{type(exc).__name__}: {exc}"

    def _unavailable_reason(self) -> str:
        if self.config is None:
            return self._config_error or self._i18n.tr(
                "dialog.option_bytes.error.load_config_failed"
            )
        if self.adapter is None:
            adapter_id = self.config.adapter_id or self._i18n.tr(
                "dialog.option_bytes.not_configured"
            )
            return self._i18n.tr(
                "dialog.option_bytes.error.no_adapter", adapter=adapter_id
            )
        return ""

    def _usable(self) -> bool:
        return self.config is not None and self.adapter is not None

    def _metadata_lines(self) -> list[str]:
        cfg = self.config
        if cfg is None:
            return []
        lines: list[str] = []
        if cfg.register_notes:
            separator = self._i18n.tr("dialog.option_bytes.meta.notes_separator")
            notes = separator.join(cfg.register_notes)
            lines.append(
                self._i18n.tr("dialog.option_bytes.meta.config_notes", notes=notes)
            )
        for wi, ob in enumerate(cfg.option_bytes):
            if ob.reserved:
                lines.append(
                    self._i18n.tr(
                        "dialog.option_bytes.meta.reserved_note",
                        wi=wi,
                        name=ob.name,
                        reserved=ob.reserved,
                    )
                )
        return lines

    def _with_metadata(self, text: str) -> str:
        meta = self._metadata_lines()
        if not meta:
            return text
        return (text + "\n" if text else "") + "\n".join(meta)

    def _update_info(self) -> None:
        cfg = self.config
        if cfg is None:
            info = self._i18n.tr(
                "dialog.option_bytes.info.load_failed", error=self._config_error
            )
        elif self.adapter is None:
            adapter_id = cfg.adapter_id or self._i18n.tr(
                "dialog.option_bytes.not_configured"
            )
            info = self._i18n.tr(
                "dialog.option_bytes.info.view_only",
                profile=cfg.path.name,
                adapter=adapter_id,
                count=cfg.word_count,
            )
        else:
            info = self._i18n.tr(
                "dialog.option_bytes.info.ready",
                profile=cfg.path.name,
                adapter=self.adapter.display_name,
                source=self.adapter.read_source(self.chip, cfg),
                count=cfg.word_count,
            )
        self.lbl_info.setText(info)

    def _update_table_headers(self) -> None:
        self.table.setHorizontalHeaderLabels([
            self._i18n.tr("dialog.option_bytes.table.field"),
            self._i18n.tr("dialog.option_bytes.table.type"),
            self._i18n.tr("dialog.option_bytes.table.bits"),
            self._i18n.tr("dialog.option_bytes.table.current_value"),
            self._i18n.tr("dialog.option_bytes.table.description"),
        ])

    def _update_unlock_texts(self) -> None:
        if self._unlock_kind == "fap":
            self.btn_unlock.setText(
                self._i18n.tr("dialog.option_bytes.button.unlock_fap")
            )
            self.btn_unlock.setToolTip(
                self._i18n.tr("dialog.option_bytes.tooltip.unlock_fap")
            )
        elif self._unlock_kind == "spc":
            self.btn_unlock.setText(
                self._i18n.tr("dialog.option_bytes.button.unlock_spc")
            )
            self.btn_unlock.setToolTip(
                self._i18n.tr("dialog.option_bytes.tooltip.unlock_spc")
            )
        else:
            self.btn_unlock.setText(
                self._i18n.tr("dialog.option_bytes.button.unlock_rdp")
            )
            self.btn_unlock.setToolTip(
                self._i18n.tr("dialog.option_bytes.tooltip.unlock_rdp")
            )

    def _build(self) -> None:
        v = QVBoxLayout(self)
        self.lbl_info = QLabel()
        self.lbl_info.setWordWrap(True)
        v.addWidget(self.lbl_info)
        self._i18n.bind_call(self._update_info)
        cfg = self.config

        self.table = QTableWidget(0, 5)
        self._i18n.bind_call(self._update_table_headers)
        header = self.table.horizontalHeader()
        # Content-sized narrow columns for type/bit; interactive fixed defaults
        # for field/value; the description column absorbs all remaining width.
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.Stretch)
        header.setStretchLastSection(True)
        header.resizeSection(0, 180)
        header.resizeSection(3, 220)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        v.addWidget(self.table, 1)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(110)
        v.addWidget(self.detail)

        row = QHBoxLayout()
        self._unlock_kind = "rdp"
        has_unlock_field = False
        if cfg is not None:
            field_names = {
                f.name.upper() for ob in cfg.option_bytes for f in ob.fields
            }
            if "RDP" in field_names:
                has_unlock_field = True
            elif "FAP" in field_names:
                has_unlock_field = True
                self._unlock_kind = "fap"
            elif "SPC" in field_names:
                has_unlock_field = True
                self._unlock_kind = "spc"
        self.btn_unlock = QPushButton()
        self._i18n.bind_call(self._update_unlock_texts)
        self.btn_unlock.clicked.connect(self._preset_unlock)
        self.btn_read = QPushButton()
        self._i18n.bind_text(self.btn_read, "dialog.option_bytes.button.read")
        self.btn_read.clicked.connect(self.read_from_target)
        self.btn_write = QPushButton()
        self._i18n.bind_text(self.btn_write, "dialog.option_bytes.button.write")
        self.btn_write.clicked.connect(self.write_to_target)
        self.btn_close = QPushButton()
        self._i18n.bind_text(self.btn_close, "dialog.option_bytes.button.close")
        self.btn_close.clicked.connect(self.accept)
        row.addWidget(self.btn_unlock)
        row.addWidget(self.btn_read)
        row.addWidget(self.btn_write)
        row.addStretch(1)
        row.addWidget(self.btn_close)
        v.addLayout(row)
        usable = self._usable()
        self.btn_unlock.setEnabled(usable and has_unlock_field)
        self.btn_read.setEnabled(usable)
        self.btn_write.setEnabled(False)  # requires a successful read first

    def _apply_unlock_preset(self) -> tuple[str, str] | None:
        """Pre-select the unlocked value for RDP/FAP/SPC; returns (field, label)."""
        for target_name, value, label_key in _UNLOCK_PRESETS:
            for (_wi, fname), w in self._widgets.items():
                if fname.upper() == target_name and isinstance(w, QComboBox):
                    idx = w.findData(value)
                    if idx >= 0:
                        w.setCurrentIndex(idx)
                        return target_name, self._i18n.tr(label_key)
        return None

    def _preset_unlock(self) -> None:
        preset = self._apply_unlock_preset()
        if preset is None:
            self.detail.appendPlainText(
                self._i18n.tr("dialog.option_bytes.msg.unlock_no_field_in_chip")
            )
            return
        name, label = preset
        self.detail.appendPlainText(
            self._i18n.tr(
                "dialog.option_bytes.msg.unlock_preset_applied",
                name=name,
                label=label,
            )
        )

    @staticmethod
    def _choice_text(value: int, text: str) -> str:
        label = text or f"0x{value:X}"
        return f"{label} (0x{value:X})"

    def _field_description(self, ob, f) -> str:
        parts: list[str] = []
        if f.description:
            parts.append(f.description)
        if f.choices:
            options = "; ".join(
                self._choice_text(value, text) for value, text in f.choices
            )
            parts.append(
                self._i18n.tr("dialog.option_bytes.field.options", options=options)
            )
        if not parts and ob.description:
            parts.append(ob.description)
        return "  |  ".join(parts)

    def _field_tooltip(self, wi: int, ob, f) -> str:
        field_tip = [
            self._i18n.tr(
                "dialog.option_bytes.tooltip.field_header",
                name=f.name,
                wi=wi,
                option_byte=ob.name,
            )
        ]
        if ob.description:
            field_tip.append(
                self._i18n.tr(
                    "dialog.option_bytes.tooltip.option_byte_description",
                    description=ob.description,
                )
            )
        if f.description:
            field_tip.append(
                self._i18n.tr(
                    "dialog.option_bytes.tooltip.field_description",
                    description=f.description,
                )
            )
        field_tip.append(
            self._i18n.tr(
                "dialog.option_bytes.tooltip.default_value", default=f.default
            )
        )
        if ob.reserved:
            field_tip.append(
                self._i18n.tr(
                    "dialog.option_bytes.tooltip.reserved_notes",
                    reserved=ob.reserved,
                )
            )
        return "\n".join(field_tip)

    def _bits_tooltip(self, f) -> str:
        return self._i18n.tr(
            "dialog.option_bytes.tooltip.bit_range",
            bit_range=f.bit_range,
            msb=f.msb,
            lsb=f.lsb,
            width=f.width,
            mask=f.mask,
        )

    def _desc_tooltip(self, ob, f, desc_text: str) -> str:
        desc_tooltip = [desc_text] if desc_text else []
        if ob.description and ob.description not in desc_tooltip:
            desc_tooltip.append(
                self._i18n.tr(
                    "dialog.option_bytes.tooltip.option_byte_description",
                    description=ob.description,
                )
            )
        if ob.reserved:
            desc_tooltip.append(
                self._i18n.tr(
                    "dialog.option_bytes.tooltip.reserved_notes",
                    reserved=ob.reserved,
                )
            )
        if f.choices:
            options = "\n".join(
                f"  0x{value:X}: {text}" for value, text in f.choices
            )
            desc_tooltip.append(
                self._i18n.tr(
                    "dialog.option_bytes.tooltip.all_options", options=options
                )
            )
        return "\n".join(desc_tooltip)

    def _bits_value_text(self, f) -> str:
        return self._i18n.tr(
            "dialog.option_bytes.table.bits_value",
            bit_range=f.bit_range,
            width=f.width,
        )

    def _value_item_tooltip(self, f) -> str:
        return self._i18n.tr(
            "dialog.option_bytes.tooltip.value_item", default=f.default
        )

    def _value_widget_tooltip(self, ob, f) -> str:
        return self._i18n.tr(
            "dialog.option_bytes.tooltip.value_widget",
            name=f.name,
            description=f.description or ob.description or "",
            default=f.default,
            bit_range=f.bit_range,
            width=f.width,
        ).strip()

    def _retranslate_fields(self) -> None:
        cfg = self.config
        if cfg is None:
            return
        r = 0
        for wi, ob in enumerate(cfg.option_bytes):
            for f in ob.fields:
                field_item = self.table.item(r, 0)
                if field_item is not None:
                    field_item.setToolTip(self._field_tooltip(wi, ob, f))
                type_item = self.table.item(r, 1)
                if type_item is not None:
                    type_item.setToolTip(
                        self._i18n.tr(
                            "dialog.option_bytes.tooltip.field_type", type=f.type
                        )
                    )
                bits_item = self.table.item(r, 2)
                if bits_item is not None:
                    bits_item.setText(self._bits_value_text(f))
                    bits_item.setToolTip(self._bits_tooltip(f))
                value_item = self.table.item(r, 3)
                if value_item is not None:
                    value_item.setToolTip(self._value_item_tooltip(f))
                desc_item = self.table.item(r, 4)
                if desc_item is not None:
                    desc_text = self._field_description(ob, f)
                    desc_item.setText(desc_text)
                    desc_item.setToolTip(self._desc_tooltip(ob, f, desc_text))
                widget = self.table.cellWidget(r, 3)
                if widget is not None:
                    widget.setToolTip(self._value_widget_tooltip(ob, f))
                r += 1

    def _render_fields(self) -> None:
        cfg = self.config
        if cfg is None:
            self.table.setRowCount(0)
            return
        rows = []
        for wi, ob in enumerate(cfg.option_bytes):
            for f in ob.fields:
                rows.append((wi, ob, f))
        self.table.setRowCount(len(rows))
        self._widgets.clear()
        for r, (wi, ob, f) in enumerate(rows):
            field_item = QTableWidgetItem(f"{wi}:{ob.name}.{f.name}")
            type_item = QTableWidgetItem(f.type)
            bits_item = QTableWidgetItem(self._bits_value_text(f))
            desc_text = self._field_description(ob, f)
            desc_item = QTableWidgetItem(desc_text)

            field_item.setToolTip(self._field_tooltip(wi, ob, f))
            type_item.setToolTip(
                self._i18n.tr("dialog.option_bytes.tooltip.field_type", type=f.type)
            )
            bits_item.setToolTip(self._bits_tooltip(f))
            desc_item.setToolTip(self._desc_tooltip(ob, f, desc_text))

            value_item = QTableWidgetItem("—")
            value_item.setToolTip(self._value_item_tooltip(f))

            self.table.setItem(r, 0, field_item)
            self.table.setItem(r, 1, type_item)
            self.table.setItem(r, 2, bits_item)
            self.table.setItem(r, 3, value_item)
            self.table.setItem(r, 4, desc_item)

            value_tip = self._value_widget_tooltip(ob, f)
            if f.type in ("enum", "bool") and f.choices:
                combo = QComboBox()
                for data, txt in f.choices:
                    combo.addItem(self._choice_text(data, txt), data)
                idx = combo.findData(f.default)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
                combo.setToolTip(value_tip)
                self.table.setCellWidget(r, 3, combo)
                self._widgets[(wi, f.name)] = combo
            else:
                edit = QLineEdit(f"0x{f.default:X}")
                edit.setInputMethodHints(
                    Qt.ImhLatinOnly | Qt.ImhNoPredictiveText
                )
                edit.setToolTip(value_tip)
                self.table.setCellWidget(r, 3, edit)
                self._widgets[(wi, f.name)] = edit
        self._i18n.bind_call(self._retranslate_fields)
        meta = self._metadata_lines()
        if meta:
            self.detail.setPlainText("\n".join(meta))

    # ---- helpers ----------------------------------------------------------
    def _set_widget_values(self) -> None:
        cfg = self.config
        if cfg is None:
            return
        decoded = cfg.decode(self.raw_words)
        for wi, ob in enumerate(cfg.option_bytes):
            for f in ob.fields:
                val = decoded[wi].get(f.name, 0)
                w = self._widgets.get((wi, f.name))
                if isinstance(w, QComboBox):
                    idx = w.findData(val)
                    if idx >= 0:
                        w.setCurrentIndex(idx)
                elif isinstance(w, QLineEdit):
                    w.setText(f"0x{val:X}")
        src = (
            self.adapter.read_source(self.chip, cfg)
            if self.adapter is not None else "—"
        )
        wfmt = "08X" if any(ob.width_bits > 16 for ob in cfg.option_bytes) else "04X"
        raw_words = " ".join(format(w & 0xFFFFFFFF, wfmt) for w in self.raw_words)
        words = "\n".join(
            f"[{wi}] {ob.name}: " + ", ".join(f"{k}=0x{v:X}" for k, v in decoded[wi].items())
            for wi, ob in enumerate(cfg.option_bytes)
        )
        text = self._i18n.tr(
            "dialog.option_bytes.detail.read_summary",
            source=src,
            raw_words=raw_words,
            words=words,
        )
        self.detail.setPlainText(self._with_metadata(text))

    def _collect_values(self) -> list[dict[str, int]]:
        cfg = self.config
        assert cfg is not None
        vals: list[dict[str, int]] = []
        for wi, ob in enumerate(cfg.option_bytes):
            d: dict[str, int] = {}
            for f in ob.fields:
                w = self._widgets.get((wi, f.name))
                if isinstance(w, QComboBox):
                    value = int(w.currentData() or 0)
                elif isinstance(w, QLineEdit):
                    try:
                        value = int(w.text().strip(), 0)
                    except Exception:
                        raise ValueError(
                            self._i18n.tr(
                                "dialog.option_bytes.error.invalid_value",
                                name=f.name,
                                value=repr(w.text()),
                            )
                        )
                else:
                    value = f.decode(self.raw_words[wi]) if wi < len(self.raw_words) else f.default
                max_value = (1 << f.width) - 1
                if value < 0 or value > max_value:
                    raise ValueError(
                        self._i18n.tr(
                            "dialog.option_bytes.error.out_of_range",
                            name=f.name,
                            value=value,
                            width=f.width,
                            max_value=max_value,
                        )
                    )
                d[f.name] = value
            vals.append(d)
        return vals

    # ---- actions ----------------------------------------------------------
    def read_from_target(self) -> None:
        cfg = self.config
        if cfg is None or self.adapter is None:
            reason = self._unavailable_reason()
            QMessageBox.warning(
                self,
                self._i18n.tr("dialog.option_bytes.msg.cannot_read_title"),
                reason or self._i18n.tr(
                    "dialog.option_bytes.msg.missing_adapter_or_config"
                ),
            )
            return
        try:
            with CmsisDapProbe.open_first(self.probe_id or None) as probe:
                probe.connect(self.port, self.clock)
                t = CortexMTarget(probe)
                result = self.adapter.read(t, self.chip, cfg)
            self.raw_words = list(result.words)
            self._read_done = True
            self.btn_write.setEnabled(True)
            self._set_widget_values()
            if self.preset_rdp_level0:
                preset = self._apply_unlock_preset()
                if preset is not None:
                    name, label = preset
                    self.detail.appendPlainText(
                        self._i18n.tr(
                            "dialog.option_bytes.msg.unlock_preset_applied_short",
                            name=name,
                            label=label,
                        )
                    )
            detail = f"\n{result.detail}" if result.detail else ""
            self.detail.appendPlainText(
                self._i18n.tr(
                    "dialog.option_bytes.msg.read_success", detail=detail
                )
            )
        except Exception as exc:  # noqa: BLE001
            self._read_done = False
            self.btn_write.setEnabled(False)
            QMessageBox.warning(
                self,
                self._i18n.tr("dialog.option_bytes.msg.read_failed_title"),
                f"{type(exc).__name__}: {exc}",
            )

    def write_to_target(self) -> None:
        cfg = self.config
        if cfg is None or self.adapter is None:
            QMessageBox.warning(
                self,
                self._i18n.tr("dialog.option_bytes.msg.cannot_write_title"),
                self._i18n.tr("dialog.option_bytes.msg.missing_adapter_or_config"),
            )
            return
        if not self._read_done:
            QMessageBox.information(
                self,
                self._i18n.tr("dialog.option_bytes.msg.notice_title"),
                self._i18n.tr("dialog.option_bytes.msg.read_before_write"),
            )
            return
        try:
            values = self._collect_values()
            words = cfg.compose(values, self.raw_words)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(
                self,
                self._i18n.tr("dialog.option_bytes.msg.input_error_title"),
                str(exc),
            )
            return
        source = self.adapter.read_source(self.chip, cfg)
        wfmt = "08X" if any(ob.width_bits > 16 for ob in cfg.option_bytes) else "04X"
        words_text = " ".join(format(w & 0xFFFFFFFF, wfmt) for w in words)
        msg = self._i18n.tr(
            "dialog.option_bytes.msg.confirm_write",
            source=source,
            words=words_text,
        )
        if QMessageBox.warning(
            self,
            self._i18n.tr("dialog.option_bytes.msg.high_risk_title"),
            msg,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        try:
            with CmsisDapProbe.open_first(self.probe_id or None) as probe:
                probe.connect(self.port, self.clock)
                t = CortexMTarget(probe)
                result = self.adapter.write(
                    t, self.chip, cfg, words,
                    flm_path=self.opt_flm_path, reset_after=True,
                )
            self.raw_words = list(result.words)
            self._set_widget_values()
            adapter_detail = result.detail or ""
            detail = f"\n{adapter_detail}" if adapter_detail else ""
            self.detail.appendPlainText(
                self._i18n.tr(
                    "dialog.option_bytes.msg.write_success_log", detail=detail
                )
            )
            extra = ("\n\n" + adapter_detail) if adapter_detail else ""
            QMessageBox.information(
                self,
                self._i18n.tr("dialog.option_bytes.msg.complete_title"),
                self._i18n.tr(
                    "dialog.option_bytes.msg.write_complete", detail=extra
                ),
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(
                self,
                self._i18n.tr("dialog.option_bytes.msg.write_failed_title"),
                f"{type(exc).__name__}: {exc}",
            )
