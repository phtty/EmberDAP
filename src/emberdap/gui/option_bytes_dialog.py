# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Option-bytes configuration dialog: read / edit / program via support adapter."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QComboBox, QLineEdit, QMessageBox, QHeaderView,
    QAbstractItemView, QPlainTextEdit,
)

from ..dap import CmsisDapProbe
from ..target import CortexMTarget
from ..option_bytes import OptionConfig, ProfileError, load_option_config

_UNLOCK_PRESETS = (
    ("RDP", 0xAA, "RDP Level 0 (0xAA)"),
    ("FAP", 0xA5, "FAP 解除保护 (0xA5)"),
    ("SPC", 0xAA, "SPC 无保护 (0xAA)"),
)


class OptionBytesDialog(QDialog):
    def __init__(self, parent, cfg_path: Path | None, chip, probe_id: str, clock: int, port: str,
                 opt_flm_path: Path | None = None, db=None, preset_rdp_level0: bool = False,
                 adapter=None):
        super().__init__(parent)
        self.setWindowTitle(f"选项字节配置 - {chip.model}")
        self.resize(920, 600)
        self.chip = chip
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
                msg = "解锁模式：当前配置中没有可预置的 RDP/FAP/SPC 字段。"
            else:
                name, label = preset
                msg = (
                    f"解锁模式：已将 {name} 预置为 {label}。请先“从芯片读取”确认其它字段，"
                    "再点击“编程选项字节”执行擦除+写入（会要求高风险确认）。"
                )
            self.detail.setPlainText(self._with_metadata(msg))

    @staticmethod
    def _load_config(cfg_path: Path | None) -> tuple[OptionConfig | None, str]:
        if cfg_path is None:
            return None, "未提供选项字节 Profile 路径"
        try:
            return load_option_config(cfg_path), ""
        except ProfileError as exc:
            return None, str(exc)
        except Exception as exc:  # noqa: BLE001
            return None, f"{type(exc).__name__}: {exc}"

    def _unavailable_reason(self) -> str:
        if self.config is None:
            return self._config_error or "无法加载选项字节配置"
        if self.adapter is None:
            adapter_id = self.config.adapter_id or "未配置"
            return f"没有可用的选项字节适配器（{adapter_id}）"
        return ""

    def _usable(self) -> bool:
        return self.config is not None and self.adapter is not None

    def _metadata_lines(self) -> list[str]:
        cfg = self.config
        if cfg is None:
            return []
        lines: list[str] = []
        if cfg.register_notes:
            lines.append("配置说明: " + "；".join(cfg.register_notes))
        for wi, ob in enumerate(cfg.option_bytes):
            if ob.reserved:
                lines.append(f"[{wi}] {ob.name} 保留说明: {ob.reserved}")
        return lines

    def _with_metadata(self, text: str) -> str:
        meta = self._metadata_lines()
        if not meta:
            return text
        return (text + "\n" if text else "") + "\n".join(meta)

    def _build(self) -> None:
        v = QVBoxLayout(self)
        self.lbl_info = QLabel()
        self.lbl_info.setWordWrap(True)
        v.addWidget(self.lbl_info)
        cfg = self.config
        if cfg is None:
            info = f"无法加载选项字节配置: {self._config_error}"
        elif self.adapter is None:
            adapter_id = cfg.adapter_id or "未配置"
            info = (
                f"配置: {cfg.path.name}  适配器: 无（{adapter_id}）  "
                f"选项字节数: {cfg.word_count}  —  仅可查看字段，读取/写入已禁用"
            )
        else:
            info = (
                f"配置: {cfg.path.name}  适配器: {self.adapter.display_name}  "
                f"读取来源: {self.adapter.read_source(self.chip, cfg)}  "
                f"选项字节数: {cfg.word_count}"
            )
        self.lbl_info.setText(info)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["字段", "类型", "位", "当前值", "说明 / 选项"])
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
        unlock_text, unlock_tip = "解锁 (RDP=0)", "将 RDP 预置为 Level 0，随后可点击“编程选项字节”执行解除读保护"
        has_unlock_field = False
        if cfg is not None:
            field_names = {
                f.name.upper() for ob in cfg.option_bytes for f in ob.fields
            }
            if "RDP" in field_names:
                has_unlock_field = True
            elif "FAP" in field_names:
                has_unlock_field = True
                unlock_text = "解锁 (FAP=0xA5)"
                unlock_tip = "将 FAP 预置为 0xA5（解除访问保护），随后点击“编程选项字节”写入"
            elif "SPC" in field_names:
                has_unlock_field = True
                unlock_text = "解锁 (SPC=0xAA)"
                unlock_tip = "将 SPC 预置为 0xAA（无保护），随后点击“编程选项字节”写入"
        self.btn_unlock = QPushButton(unlock_text)
        self.btn_unlock.setToolTip(unlock_tip)
        self.btn_unlock.clicked.connect(self._preset_unlock)
        self.btn_read = QPushButton("从芯片读取")
        self.btn_read.clicked.connect(self.read_from_target)
        self.btn_write = QPushButton("编程选项字节")
        self.btn_write.clicked.connect(self.write_to_target)
        self.btn_close = QPushButton("关闭")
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
        for target_name, value, label in _UNLOCK_PRESETS:
            for (_wi, fname), w in self._widgets.items():
                if fname.upper() == target_name and isinstance(w, QComboBox):
                    idx = w.findData(value)
                    if idx >= 0:
                        w.setCurrentIndex(idx)
                        return target_name, label
        return None

    def _preset_unlock(self) -> None:
        preset = self._apply_unlock_preset()
        if preset is None:
            self.detail.appendPlainText("当前芯片的选项字节配置中没有 RDP/FAP/SPC 字段，无法预置解锁。")
            return
        name, label = preset
        self.detail.appendPlainText(
            f"解锁模式：已将 {name} 预置为 {label}。"
            "请先“从芯片读取”确认其它字段，再点击“编程选项字节”执行擦除+写入（会要求高风险确认）。"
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
            parts.append(
                "选项: " + "; ".join(
                    self._choice_text(value, text) for value, text in f.choices
                )
            )
        if not parts and ob.description:
            parts.append(ob.description)
        return "  |  ".join(parts)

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
            bits_item = QTableWidgetItem(f"{f.bit_range} ({f.width}位)")
            desc_text = self._field_description(ob, f)
            desc_item = QTableWidgetItem(desc_text)

            field_tip = [f"字段 {f.name}（选项字 [{wi}] {ob.name}）"]
            if ob.description:
                field_tip.append(f"选项字说明: {ob.description}")
            if f.description:
                field_tip.append(f"字段说明: {f.description}")
            field_tip.append(f"默认值: 0x{f.default:X} ({f.default})")
            if ob.reserved:
                field_tip.append(f"保留说明: {ob.reserved}")
            field_item.setToolTip("\n".join(field_tip))

            type_item.setToolTip(f"字段类型: {f.type}")
            bits_item.setToolTip(
                f"bit_range: {f.bit_range}（msb={f.msb}, lsb={f.lsb}）\n"
                f"位宽: {f.width} 位，掩码: 0x{f.mask:X}"
            )

            desc_tooltip = [desc_text] if desc_text else []
            if ob.description and ob.description not in desc_tooltip:
                desc_tooltip.append(f"选项字说明: {ob.description}")
            if ob.reserved:
                desc_tooltip.append(f"保留说明: {ob.reserved}")
            if f.choices:
                desc_tooltip.append(
                    "全部选项:\n" + "\n".join(
                        f"  0x{value:X}: {text}" for value, text in f.choices
                    )
                )
            desc_item.setToolTip("\n".join(desc_tooltip))

            value_item = QTableWidgetItem("—")
            value_item.setToolTip(f"默认值: 0x{f.default:X}（读取后显示芯片当前值）")

            self.table.setItem(r, 0, field_item)
            self.table.setItem(r, 1, type_item)
            self.table.setItem(r, 2, bits_item)
            self.table.setItem(r, 3, value_item)
            self.table.setItem(r, 4, desc_item)

            value_tip = (
                f"字段 {f.name}: {f.description or ob.description or ''}\n"
                f"默认值 0x{f.default:X}，位 {f.bit_range}（{f.width} 位）"
            ).strip()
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
                edit.setToolTip(value_tip)
                self.table.setCellWidget(r, 3, edit)
                self._widgets[(wi, f.name)] = edit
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
        text = (
            f"读取来源: {src}\n" +
            "当前原始字: " + " ".join(format(w & 0xFFFFFFFF, wfmt) for w in self.raw_words) + "\n" +
            "\n".join(
                f"[{wi}] {ob.name}: " + ", ".join(f"{k}=0x{v:X}" for k, v in decoded[wi].items())
                for wi, ob in enumerate(cfg.option_bytes)
            )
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
                        raise ValueError(f"字段 {f.name} 的值无效: {w.text()!r}")
                else:
                    value = f.decode(self.raw_words[wi]) if wi < len(self.raw_words) else f.default
                max_value = (1 << f.width) - 1
                if value < 0 or value > max_value:
                    raise ValueError(
                        f"字段 {f.name} 的值 0x{value:X} 超出 {f.width} 位范围 0..0x{max_value:X}"
                    )
                d[f.name] = value
            vals.append(d)
        return vals

    # ---- actions ----------------------------------------------------------
    def read_from_target(self) -> None:
        cfg = self.config
        if cfg is None or self.adapter is None:
            reason = self._unavailable_reason()
            QMessageBox.warning(self, "不可读取", reason or "缺少选项字节适配器或配置。")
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
                    self.detail.appendPlainText(f"解锁模式：已将 {name} 预置为 {label}。")
            self.detail.appendPlainText(
                "读取成功；当前值已回填（修改后点击“编程选项字节”写入）。"
                + (f"\n{result.detail}" if result.detail else "")
            )
        except Exception as exc:  # noqa: BLE001
            self._read_done = False
            self.btn_write.setEnabled(False)
            QMessageBox.warning(self, "读取失败", f"{type(exc).__name__}: {exc}")

    def write_to_target(self) -> None:
        cfg = self.config
        if cfg is None or self.adapter is None:
            QMessageBox.warning(self, "不可写入", "缺少选项字节适配器或配置。")
            return
        if not self._read_done:
            QMessageBox.information(self, "提示", "请先点击“从芯片读取”，确认当前配置后再写入。")
            return
        try:
            values = self._collect_values()
            words = cfg.compose(values, self.raw_words)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "输入错误", str(exc))
            return
        source = self.adapter.read_source(self.chip, cfg)
        wfmt = "08X" if any(ob.width_bits > 16 for ob in cfg.option_bytes) else "04X"
        msg = (
            "即将编程目标芯片的选项字节！\n"
            f"来源/地址: {source}\n"
            f"新值: {' '.join(format(w & 0xFFFFFFFF, wfmt) for w in words)}\n"
            "\n写选项字节（尤其是 RDP/FAP/SPC 等保护位）可能导致芯片无法继续调试或不可恢复，"
            "请确认你了解风险并已备份。\n\n是否继续？"
        )
        if QMessageBox.warning(self, "高风险确认", msg, QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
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
            self.detail.appendPlainText(
                "写入、回读校验并复位成功。"
                + (f"\n{adapter_detail}" if adapter_detail else "")
            )
            extra = ("\n\n" + adapter_detail) if adapter_detail else ""
            QMessageBox.information(self, "完成", "选项字节已写入并校验通过（已复位生效）。" + extra)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "写入失败", f"{type(exc).__name__}: {exc}")
