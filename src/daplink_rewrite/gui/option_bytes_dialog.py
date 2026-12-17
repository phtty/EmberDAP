# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Option-bytes configuration dialog: read / edit / program via FLM OPT algorithm."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QComboBox, QLineEdit, QMessageBox, QHeaderView,
    QAbstractItemView, QPlainTextEdit,
)

from ..dap import CmsisDapProbe
from ..target import CortexMTarget
from ..option_bytes import OptionConfig, load_option_config
from ..option_hw import (
    is_stm32f4_opt_flm, read_option_words, write_option_words,
)


class OptionBytesDialog(QDialog):
    def __init__(self, parent, cfg_path: Path | None, chip, probe_id: str, clock: int, port: str,
                 opt_flm_path: Path | None = None, db=None, preset_rdp_level0: bool = False):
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
        self.config: OptionConfig | None = load_option_config(cfg_path)
        self.raw_words: list[int] = [0] * (self.config.word_count if self.config else 0)
        self._read_done = False
        self.is_stm32f4 = is_stm32f4_opt_flm(
            opt_flm_path.name if opt_flm_path is not None else (chip.algooptb or ""))
        self._widgets: dict[tuple[int, str], object] = {}
        self._build()
        self._render_fields()
        if self.preset_rdp_level0:
            for (wi, fname), w in self._widgets.items():
                if fname == "RDP" and isinstance(w, QComboBox):
                    idx = w.findData(0xAA)
                    if idx >= 0:
                        w.setCurrentIndex(idx)
            self.detail.setPlainText(
                "解锁模式：已将 RDP 预置为 Level 0 (0xAA)。请先“从芯片读取”确认其它字段，"
                "再点击“编程选项字节”执行擦除+写入（会要求高风险确认）。"
            )

    def _build(self) -> None:
        v = QVBoxLayout(self)
        self.lbl_info = QLabel()
        v.addWidget(self.lbl_info)
        if self.config is not None:
            self.lbl_info.setText(
                f"配置: {self.config.path.name}  地址: 0x{self.config.address:08X}  "
                f"掩码: {self.config.mask.hex(' ').upper()}  选项字节数: {self.config.word_count}"
            )
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["字段", "类型", "位", "当前值", "说明 / 选项"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        v.addWidget(self.table, 1)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(110)
        v.addWidget(self.detail)
        row = QHBoxLayout()
        self.btn_unlock = QPushButton("解锁 (RDP=0)")
        self.btn_unlock.setToolTip("将 RDP 预置为 Level 0，随后可点击“编程选项字节”执行解除读保护")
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
        has_cfg = self.config is not None
        self.btn_read.setEnabled(has_cfg)
        self.btn_write.setEnabled(False)  # requires a successful read first

    def _preset_unlock(self) -> None:
        for (_wi, fname), w in self._widgets.items():
            if fname.upper() == "RDP" and isinstance(w, QComboBox):
                idx = w.findData(0xAA)
                if idx >= 0:
                    w.setCurrentIndex(idx)
                    self.detail.appendPlainText(
                        "解锁模式：已将 RDP 预置为 Level 0 (0xAA)。请先“从芯片读取”确认其它字段，"
                        "再点击“编程选项字节”执行擦除+写入（会要求高风险确认）。"
                    )
                    return
        self.detail.appendPlainText("当前芯片的选项字节配置中没有 RDP 字段，无法预置解锁。")

    def _render_fields(self) -> None:
        cfg = self.config
        if cfg is None:
            self.lbl_info.setText("未找到或无法解析选项字节配置")
            self.table.setRowCount(0)
            return
        rows = []
        for wi, ob in enumerate(cfg.option_bytes):
            for f in ob.fields:
                rows.append((wi, ob, f))
        self.table.setRowCount(len(rows))
        self._widgets.clear()
        for r, (wi, ob, f) in enumerate(rows):
            self.table.setItem(r, 0, QTableWidgetItem(f"{wi}:{ob.name}.{f.name}"))
            self.table.setItem(r, 1, QTableWidgetItem(f.ftype))
            self.table.setItem(r, 2, QTableWidgetItem(f"{f.bits} ({f.width}位)"))
            desc = ob.desc
            if f.options:
                desc = "; ".join(f"{d} = {txt}" for d, txt in f.options[:8])
            self.table.setItem(r, 3, QTableWidgetItem("—"))
            self.table.setItem(r, 4, QTableWidgetItem(desc))
            if f.ftype in ("enum", "bool") and f.options:
                combo = QComboBox()
                for data, txt in f.options:
                    combo.addItem(f"{txt} ({data})", data)
                idx = combo.findData(f.default)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
                self.table.setCellWidget(r, 3, combo)
                self._widgets[(wi, f.name)] = combo
            else:
                edit = QLineEdit(f"0x{f.default:X}")
                self.table.setCellWidget(r, 3, edit)
                self._widgets[(wi, f.name)] = edit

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
        src = "FLASH_OPTCR @ 0x40023C14" if self.is_stm32f4 else f"0x{cfg.address:08X}"
        self.detail.setPlainText(
            f"读取来源: {src}\n" +
            "当前原始字: " + " ".join(f"{w:04X}" for w in self.raw_words) + "\n" +
            "\n".join(
                f"[{wi}] {ob.name}: " + ", ".join(f"{k}=0x{v:X}" for k, v in decoded[wi].items())
                for wi, ob in enumerate(cfg.option_bytes)
            )
        )

    def _collect_values(self) -> list[dict[str, int]]:
        cfg = self.config
        assert cfg is not None
        vals: list[dict[str, int]] = []
        for wi, ob in enumerate(cfg.option_bytes):
            d: dict[str, int] = {}
            for f in ob.fields:
                w = self._widgets.get((wi, f.name))
                if isinstance(w, QComboBox):
                    d[f.name] = int(w.currentData() or 0)
                elif isinstance(w, QLineEdit):
                    try:
                        d[f.name] = int(w.text().strip(), 0)
                    except Exception:
                        raise ValueError(f"字段 {f.name} 的值无效: {w.text()!r}")
                else:
                    d[f.name] = f.decode(self.raw_words[wi]) if wi < len(self.raw_words) else f.default
            vals.append(d)
        return vals

    # ---- actions ----------------------------------------------------------
    def read_from_target(self) -> None:
        cfg = self.config
        if cfg is None:
            return
        try:
            if self.db is not None and self.chip.algooptb:
                p = self.db.flm_path(self.chip.algooptb)
                if p is not None:
                    self.opt_flm_path = p
                    self.is_stm32f4 = is_stm32f4_opt_flm(p.name)
            with CmsisDapProbe.open_first(self.probe_id or None) as probe:
                probe.connect(self.port, self.clock)
                t = CortexMTarget(probe)
                words, raw = read_option_words(t, cfg, self.is_stm32f4)
                probe.disconnect()
            self.raw_words = words
            self._read_done = True
            self.btn_write.setEnabled(self.opt_flm_path is not None)
            self._set_widget_values()
            if self.preset_rdp_level0:
                for (wi, fname), w in self._widgets.items():
                    if fname == "RDP" and isinstance(w, QComboBox):
                        idx = w.findData(0xAA)
                        if idx >= 0:
                            w.setCurrentIndex(idx)
            self.detail.appendPlainText("读取成功；当前值已回填（修改后点击“编程选项字节”写入）。")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "读取失败", f"{type(exc).__name__}: {exc}")

    def write_to_target(self) -> None:
        cfg = self.config
        if cfg is None or self.opt_flm_path is None:
            QMessageBox.warning(self, "不可写入", "缺少选项字节 FLM 或配置。")
            return
        if not self._read_done:
            QMessageBox.information(self, "提示", "请先点击“从芯片读取”，确认当前配置后再写入。")
            return
        try:
            values = self._collect_values()
            words = cfg.compose(values, self.raw_words)
            data = cfg.words_to_bytes(words)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "输入错误", str(exc))
            return
        msg = (
            "即将编程目标芯片的选项字节！\n"
            f"来源/地址: {'FLASH_OPTCR(0x40023C14)' if self.is_stm32f4 else hex(cfg.address)}\n"
            f"新值: {' '.join(f'{w:04X}' for w in words)}\n"
        )
        if self.is_stm32f4:
            msg += f"OPTCR 写入值: 0x{(words[1] << 16) | words[0]:08X}\n"
        msg += (
            "\n写选项字节（尤其是 RDP 读保护位）可能导致芯片无法继续调试或不可恢复，"
            "请确认你了解风险并已备份。\n\n是否继续？"
        )
        if QMessageBox.warning(self, "高风险确认", msg, QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            with CmsisDapProbe.open_first(self.probe_id or None) as probe:
                probe.connect(self.port, self.clock)
                t = CortexMTarget(probe)
                old_rdp = self.raw_words[0] >> 8 & 0xFF if self.raw_words else None
                new_words = write_option_words(
                    t, cfg, words, self.opt_flm_path, self.chip,
                    self.is_stm32f4, reset_after=True,
                )
                probe.disconnect()
            self.raw_words = new_words
            self._set_widget_values()
            self.detail.appendPlainText("写入、回读校验并复位成功。")
            new_rdp = self.raw_words[0] >> 8 & 0xFF if self.raw_words else None
            extra = ""
            if self.is_stm32f4 and old_rdp not in (None, 0xAA) and new_rdp == 0xAA:
                extra = "\n\n已解除读保护：主 Flash 已由芯片整片擦除，请重新烧录固件。"
            QMessageBox.information(self, "完成", "选项字节已写入并校验通过（已复位生效）。" + extra)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "写入失败", f"{type(exc).__name__}: {exc}")
