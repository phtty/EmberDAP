# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""EmberDAP main window (PySide6)."""
from __future__ import annotations

import sys
import time
from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, QSettings, QSize, QPoint, QEvent, QUrl
from PySide6.QtGui import QAction, QKeySequence, QFont, QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGroupBox,
    QFormLayout, QGridLayout, QLabel, QComboBox, QPushButton, QToolBar, QListWidget,
    QTableWidget, QTableWidgetItem, QHeaderView, QPlainTextEdit, QListWidgetItem,
    QLineEdit, QMessageBox, QFileDialog, QInputDialog,
    QAbstractItemView, QSizePolicy, QStatusBar, QStackedWidget, QTabWidget,
    QScrollArea, QFrame, QAbstractButton,
)

from ..chips import ChipInfo
from ..flm import parse_flm, FlashAlgo, FlashSector
from ..firmware import FirmwareImage, Segment
from ..dap import CmsisDapProbe
from .theme import disable_tooltip_animation, get_qss
from .icons import make_icon, set_icon_color
from .logo import logo_pixmap, make_app_icon
from .hex_view import HexDocument, HexViewWidget
from .probe_utils import close_probe_safe, probe_entries
from .resources import find_resource
from .custom_flm import FLM_FILE_FILTER, custom_algo_tooltip, validate_custom_algo
from ..branding import APP_NAME, APP_SUBTITLE, APP_TITLE, APP_VERSION

MAX_DISPLAY_SPAN = 64 * 1024 * 1024

SPEEDS = [
    ("50 MHz", 50_000_000), ("10 MHz", 10_000_000), ("5 MHz", 5_000_000),
    ("2 MHz", 2_000_000), ("1 MHz", 1_000_000), ("500 kHz", 500_000),
    ("200 kHz", 200_000), ("100 kHz", 100_000),
]


def _format_size(size: int) -> str:
    """Human-readable byte size (avoids misleading ``0 KB`` for small values)."""
    if size <= 0:
        return "0 B"
    if size % (1024 * 1024) == 0:
        return f"{size // (1024 * 1024)} MB"
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size % 1024 == 0:
        return f"{size // 1024} KB"
    if size >= 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size} B"


def _parse_hex_int(text: str) -> int:
    """Parse a hex address/size, accepting both ``0x...`` and bare digits."""
    return int(text.strip(), 16)


def _make_action(parent, icon_name: str, text: str, slot=None, checkable: bool = False) -> QAction:
    act = QAction(make_icon(icon_name), text, parent)
    act.setProperty("icon_name", icon_name)
    if slot is not None:
        act.triggered.connect(slot)
    if checkable:
        act.setCheckable(True)
    return act

class TaskWorker(QThread):
    log = Signal(str)
    ok = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self._fn = fn

    def run(self):
        try:
            result = self._fn(self.log.emit)
            self.ok.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(f"{type(exc).__name__}: {exc}")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self._using_packs = False
        self._pack_errors: list[tuple[str, str]] = []
        self._pack_summary = ""
        self._pack_file_count = 0
        self._plugin_errors: list[str] = []
        self._readme_path = find_resource("README.md")
        self._app_filter_installed = False
        disable_tooltip_animation()
        from ..support.pack_manager import SupportPackManager
        self._pack_manager = SupportPackManager()
        self.db = self._create_database()
        self.chip: ChipInfo | None = None
        self.algo: FlashAlgo | None = None
        self.algo_name: str = ""
        self._current_prog = None
        self.firmware: FirmwareImage | None = None
        self._algo_delta = 0
        self._custom_algo: FlashAlgo | None = None
        self._custom_algo_path: Path | None = None
        self._custom_algo_chip_key: tuple[str, str, str] | None = None
        self._flm_cache: dict[tuple[str, int, int], FlashAlgo] = {}
        self._algo_list_items: dict[int, tuple[str, int | None]] = {}
        self._erase_scope: str | None = None
        self._busy = False
        self._worker: TaskWorker | None = None
        self.settings = QSettings(APP_NAME, APP_NAME)
        self.setWindowTitle(APP_TITLE)
        self.setWindowIcon(make_app_icon())
        self.resize(1360, 860)
        self.setMinimumSize(940, 560)
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            w = max(940, min(1360, avail.width() - 32))
            h = max(560, min(860, avail.height() - 36))
            self.resize(w, h)
            self.move(avail.x() + max(0, (avail.width() - w) // 2),
                      avail.y() + max(0, (avail.height() - h) // 2))
        self._build_ui()
        self._setup_search_popup()
        for cb in self.findChildren(QComboBox):
            cb.setMaxVisibleItems(6)
            view = cb.view()
            view.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._init_db_views()
        self._refresh_devices()
        self._show_db_error_status()
        dark = str(self.settings.value("ui/theme", "light")).strip().lower() == "dark"
        self._apply_theme(dark)

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if getattr(self, "_screen_fitted", False):
            return
        self._screen_fitted = True
        app = QApplication.instance()
        screen = app.primaryScreen() if app is not None else None
        if screen is None:
            return
        avail = screen.availableGeometry()
        frame = self.frameGeometry()
        extra_w = frame.width() - self.width()
        extra_h = frame.height() - self.height()
        max_w = max(900, avail.width() - extra_w - 12)
        max_h = max(540, avail.height() - extra_h - 12)
        new_w = min(self.width(), max_w)
        new_h = min(self.height(), max_h)
        if (new_w, new_h) != (self.width(), self.height()):
            self.resize(new_w, new_h)
        frame = self.frameGeometry()
        if (frame.left() < avail.left() + 4 or frame.top() < avail.top() + 4 or
                frame.right() > avail.right() - 4 or frame.bottom() > avail.bottom() - 4):
            x = avail.left() + max(4, (avail.width() - frame.width()) // 2)
            y = avail.top() + max(4, (avail.height() - frame.height()) // 2)
            self.move(x, y)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        # ---------- actions ----------
        self.act_open = _make_action(self, "open", "打开固件(&O)...", self.open_firmware)
        self.act_open.setShortcut(QKeySequence.Open)
        self.act_open.setToolTip("打开 HEX / BIN / ELF / AXF 固件文件")
        self.act_merge = _make_action(self, "merge", "合并固件(&M)...", self.merge_firmware)
        self.act_save = _make_action(self, "save", "保存固件(&S)...", self.save_firmware)
        self.act_exit = _make_action(self, "exit", "退出(&X)", self.close)

        self.act_connect = _make_action(self, "connect", "连接设备(&C)", self.action_connect)
        self.act_read_id = _make_action(self, "read_id", "读取调试器 ID(&I)", self.action_read_id)
        self.act_read_id.setToolTip("读取调试器信息、DPIDR 与目标 CPUID")
        self.act_uid = _make_action(self, "uid", "读取芯片 UID(&U)", self.action_uid)
        self.act_uid.setToolTip("读取目标芯片唯一 UID")
        self.act_reset = _make_action(self, "reset", "复位(&R)", self.action_reset)
        self.act_halt = _make_action(self, "halt", "HALT(&H)", self.action_halt)

        self.act_rtt = _make_action(self, "rtt", "RTT 控制台...", self.action_rtt)
        self.act_jscope = _make_action(self, "jscope", "JScope 波形...", self._open_jscope_dialog)
        self.act_multi = _make_action(self, "multi", "量产多路烧录...", self._open_multi_flash_dialog)

        self.act_ob = _make_action(self, "config", "选项字节配置...", self.action_option_bytes)
        self.act_support_packs = _make_action(
            self, "open", "芯片支持包(&P)...", self._open_support_packs_dialog)
        self.act_auto_reset = _make_action(
            self, "settings", "烧录完成后自动复位",
            self._set_flash_auto_reset, checkable=True)
        self.act_auto_reset.setToolTip("控制“烧录”和“量产”完成后是否自动复位目标")
        self.act_auto_reset.setChecked(self._flash_auto_reset_enabled())
        self.act_dark = _make_action(self, "settings", "橙黑主题（深色）", self._apply_theme, checkable=True)
        self.act_about = _make_action(self, "about", "关于(&A)", self.action_about)
        self.act_license = _make_action(self, "about", "开源许可(&L)...", self.action_license)
        self.act_doc = None
        if self._readme_path is not None:
            self.act_doc = _make_action(self, "open", "打开 README", self._open_readme)
            self.act_doc.setToolTip(str(self._readme_path))

        # ---------- menu bar ----------
        mb = self.menuBar()
        m_file = mb.addMenu("文件(&F)")
        m_file.addActions([self.act_open, self.act_merge, self.act_save])
        m_file.addSeparator()
        m_file.addAction(self.act_exit)
        m_target = mb.addMenu("目标(&T)")
        m_target.addAction(self.act_connect)
        m_target.addSeparator()
        m_target.addActions([self.act_read_id, self.act_uid, self.act_reset, self.act_halt])
        m_tools = mb.addMenu("工具(&U)")
        m_tools.addActions([self.act_rtt, self.act_jscope, self.act_multi])
        m_settings = mb.addMenu("设置(&S)")
        m_settings.addActions([self.act_ob, self.act_support_packs])
        m_settings.addSeparator()
        m_settings.addActions([self.act_auto_reset, self.act_dark])
        m_help = mb.addMenu("帮助(&H)")
        help_actions = [self.act_doc, self.act_license] if self.act_doc is not None else [self.act_license]
        m_help.addActions(help_actions)
        m_help.addSeparator()
        m_help.addAction(self.act_about)

        # ---------- grouped toolbar ----------
        tb = QToolBar("主工具栏", self)
        tb.setObjectName("mainToolBar")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        tb.setIconSize(QSize(24, 24))
        self.addToolBar(tb)

        def add_tb(icon_name, text, slot, tip=None):
            act = _make_action(self, icon_name, text, slot)
            if tip:
                act.setToolTip(tip)
            tb.addAction(act)
            return act

        add_tb("open", "打开", self.open_firmware, "打开固件")
        add_tb("save", "保存", self.save_firmware, "保存固件")
        tb.addSeparator()
        add_tb("connect", "连接", self.action_connect, "连接设备并读取调试器 ID / CPUID")
        add_tb("read_id", "调试器ID", self.action_read_id, "读取调试器信息、DPIDR 与目标 CPUID")
        add_tb("uid", "芯片UID", self.action_uid, "读取目标芯片唯一 UID")
        add_tb("reset", "复位", self.action_reset, "复位目标")
        add_tb("halt", "HALT", self.action_halt, "暂停目标 CPU")
        tb.addSeparator()
        add_tb("erase", "擦除", self.action_erase_chip, "擦除全片")
        add_tb("program", "编程", self.action_program, "擦除并编程固件")
        add_tb("verify", "校验", self.action_verify, "校验固件")
        add_tb("read", "读取", self.action_read_flash, "读取 Flash")
        self.act_flash = add_tb("flash", "烧录", self.action_flash, "擦除 + 编程 + 校验 + 复位")
        self._update_flash_action_tip()
        tb.addSeparator()
        add_tb("config", "选项字节", self.action_option_bytes, "选项字节配置 / 读保护解锁")
        tb.addSeparator()
        add_tb("rtt", "RTT", self.action_rtt, "RTT 控制台")
        add_tb("jscope", "JScope", self._open_jscope_dialog, "JScope 波形")
        add_tb("multi", "量产", self._open_multi_flash_dialog, "量产多路烧录")
        tb.addSeparator()
        self.act_clear_log = add_tb("log_clear", "清除日志", self.clear_log, "清空运行日志")

        # ---------- central layout ----------
        central = QWidget(self)
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 8, 14, 10)
        root.setSpacing(10)

        header = QWidget()
        header.setObjectName("headerBar")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(4, 2, 4, 2)
        hl.setSpacing(10)
        self.logo_label = QLabel()
        self.logo_label.setObjectName("appLogo")
        self.logo_label.setFixedSize(34, 34)
        self.logo_label.setAlignment(Qt.AlignCenter)
        self.logo_label.setToolTip(APP_NAME)
        hl.addWidget(self.logo_label)
        lbl_title = QLabel(APP_NAME)
        lbl_title.setObjectName("appTitle")
        lbl_sub = QLabel(f"{APP_SUBTITLE} · Windows / Linux")
        lbl_sub.setObjectName("appSubtitle")
        lbl_ver = QLabel(APP_VERSION)
        lbl_ver.setObjectName("versionBadge")
        hl.addWidget(lbl_title)
        hl.addWidget(lbl_sub, 0, Qt.AlignBottom)
        hl.addStretch(1)
        hl.addWidget(lbl_ver)
        root.addWidget(header)

        body = QHBoxLayout()
        body.setSpacing(12)
        root.addLayout(body, 1)

        # ---------------- left panel ----------------
        left_scroll = QScrollArea()
        left_scroll.setObjectName("sideScroll")
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        left_scroll.setFixedWidth(288)
        left_scroll.viewport().setObjectName("sideViewport")
        left = QWidget()
        left.setObjectName("leftPanel")
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(6)

        g_dev = QGroupBox("设备接入")
        dl = QVBoxLayout(g_dev)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.dev_combo = QComboBox()
        self.dev_combo.setMinimumHeight(30)
        self.dev_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.dev_combo.setMinimumContentsLength(7)
        self.dev_combo.currentIndexChanged.connect(
            lambda *_: self.dev_combo.setToolTip(
                self.dev_combo.itemData(self.dev_combo.currentIndex(), Qt.ToolTipRole)
                or self.dev_combo.currentText()))
        row.addWidget(self.dev_combo, 1)
        btn_refresh = QPushButton(make_icon("refresh"), "刷新")
        btn_refresh.setProperty("icon_name", "refresh")
        btn_refresh.setIconSize(QSize(16, 16))
        btn_refresh.setObjectName("subtleButton")
        btn_refresh.setToolTip("重新枚举 CMSIS-DAP 探针")
        btn_refresh.clicked.connect(self._refresh_devices)
        row.addWidget(btn_refresh)
        dl.addLayout(row)
        lv.addWidget(g_dev)

        g_basic = QGroupBox("连接与调试设置")
        fl = QGridLayout(g_basic)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setHorizontalSpacing(6)
        fl.setVerticalSpacing(4)
        self.port_combo = QComboBox()
        self.port_combo.addItems(["SWD", "JTAG"])
        self.port_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.port_combo.setMinimumContentsLength(3)
        self.port_combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.speed_combo = QComboBox()
        for label, _hz in SPEEDS:
            self.speed_combo.addItem(label)
        self.speed_combo.setCurrentIndex(1)
        self.speed_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.speed_combo.setMinimumContentsLength(3)
        self.speed_combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        lbl_port = QLabel("接口"); lbl_port.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lbl_speed = QLabel("速度"); lbl_speed.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        fl.addWidget(lbl_port, 0, 0); fl.addWidget(self.port_combo, 0, 1)
        fl.addWidget(lbl_speed, 0, 2); fl.addWidget(self.speed_combo, 0, 3)
        fl.setColumnStretch(1, 1)
        fl.setColumnStretch(3, 1)
        lv.addWidget(g_basic)

        g_chip = QGroupBox("器件选择")
        cl = QFormLayout(g_chip)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        cl.setHorizontalSpacing(8)
        cl.setVerticalSpacing(4)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("输入型号搜索，如 F407ZG / STM32F407")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.returnPressed.connect(self._on_search)
        self.vendor_combo = QComboBox()
        self.vendor_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.vendor_combo.setMinimumContentsLength(8)
        self.vendor_combo.currentIndexChanged.connect(self._on_vendor_changed)
        self.series_combo = QComboBox()
        self.series_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.series_combo.setMinimumContentsLength(8)
        self.series_combo.currentIndexChanged.connect(self._on_series_changed)
        self.model_combo = QComboBox()
        self.model_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.model_combo.setMinimumContentsLength(8)
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        cl.addRow("搜索芯片", self.search_edit)
        cl.addRow("厂商", self.vendor_combo)
        cl.addRow("系列", self.series_combo)
        cl.addRow("型号", self.model_combo)
        lv.addWidget(g_chip)

        g_algo = QGroupBox("烧录算法")
        al = QVBoxLayout(g_algo)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(6)
        self.algo_list = QListWidget()
        self.algo_list.setMinimumHeight(72)
        self.algo_list.setTextElideMode(Qt.ElideMiddle)
        self.algo_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.algo_list.setSpacing(2)
        self.algo_list.currentRowChanged.connect(self._on_algo_selected)
        al.addWidget(self.algo_list)
        self.btn_load_custom_flm = QPushButton(make_icon("open"), "加载自定义 FLM...")
        self.btn_load_custom_flm.setProperty("icon_name", "open")
        self.btn_load_custom_flm.setIconSize(QSize(15, 15))
        self.btn_load_custom_flm.setToolTip(
            "为当前芯片加载用户指定的 Keil FLM 算法文件（.flm / .FLM）"
        )
        self.btn_load_custom_flm.clicked.connect(self.action_load_custom_flm)
        al.addWidget(self.btn_load_custom_flm)
        self.btn_restore_default_algo = QPushButton(make_icon("refresh"), "恢复默认算法")
        self.btn_restore_default_algo.setProperty("icon_name", "refresh")
        self.btn_restore_default_algo.setIconSize(QSize(15, 15))
        self.btn_restore_default_algo.setToolTip(
            "清除自定义 FLM，恢复当前芯片的默认 Pack 烧录算法"
        )
        self.btn_restore_default_algo.clicked.connect(self.action_restore_default_algo)
        al.addWidget(self.btn_restore_default_algo)
        self._update_algo_controls_state()
        lv.addWidget(g_algo, 1)
        left_scroll.setWidget(left)
        body.addWidget(left_scroll)

        # ---------------- center document tabs ----------------
        center = QWidget()
        center.setObjectName("docPanel")
        cv = QVBoxLayout(center)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)
        self.doc_stack = QStackedWidget()

        self.doc_placeholder = QWidget()
        self.doc_placeholder.setObjectName("placeholderCard")
        ph = QVBoxLayout(self.doc_placeholder)
        ph.setContentsMargins(24, 24, 24, 24)
        ph.setSpacing(10)
        ph.setAlignment(Qt.AlignCenter)
        self.ph_icon = QLabel()
        self.ph_icon.setPixmap(make_icon("open", size=64).pixmap(64, 64))
        self.ph_icon.setAlignment(Qt.AlignCenter)
        ph_title = QLabel("还没有打开文件")
        ph_title.setObjectName("placeholderTitle")
        ph_title.setAlignment(Qt.AlignCenter)
        ph_sub = QLabel("支持 BIN / HEX / AXF / ELF 格式")
        ph_sub.setObjectName("placeholderSubtitle")
        ph_sub.setAlignment(Qt.AlignCenter)
        ph_sub.setWordWrap(True)
        ph_btn = QPushButton("打开文件")
        ph_btn.setObjectName("primaryButton")
        ph_btn.setFixedWidth(96)
        ph_btn.clicked.connect(self.open_firmware)
        ph.addWidget(self.ph_icon)
        ph.addWidget(ph_title)
        ph.addWidget(ph_sub)
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.addStretch(1)
        btn_row.addWidget(ph_btn)
        btn_row.addStretch(1)
        ph.addLayout(btn_row)
        self.doc_stack.addWidget(self.doc_placeholder)

        self.doc_tabs = QTabWidget()
        self.doc_tabs.setObjectName("docTabs")
        self.doc_tabs.setTabsClosable(True)
        self.doc_tabs.setMovable(True)
        self.doc_tabs.setDocumentMode(True)
        self.doc_tabs.tabCloseRequested.connect(self._close_doc_tab)
        self.doc_tabs.currentChanged.connect(self._on_doc_tab_changed)
        self.doc_stack.addWidget(self.doc_tabs)
        self.doc_stack.setCurrentWidget(self.doc_placeholder)
        cv.addWidget(self.doc_stack)
        body.addWidget(center, 1)

        # ---------------- right panel ----------------
        right_scroll = QScrollArea()
        right_scroll.setObjectName("sideScroll")
        right_scroll.setWidgetResizable(True)
        right_scroll.setFrameShape(QFrame.NoFrame)
        right_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right_scroll.setFixedWidth(352)
        right_scroll.viewport().setObjectName("sideViewport")
        right = QWidget()
        right.setObjectName("rightPanel")
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(10)

        g_map = QGroupBox("闪存映射")
        ml = QVBoxLayout(g_map)
        ml.setSpacing(10)
        info_grid = QGridLayout()
        info_grid.setHorizontalSpacing(8)
        info_grid.setVerticalSpacing(8)
        self.lbl_flash_start = QLabel("起始地址: —")
        self.lbl_flash_size = QLabel("设备大小: —")
        self.lbl_page_size = QLabel("编程粒度: —")
        self.lbl_sector_cnt = QLabel("扇区数量: 0")
        for i, w in enumerate((self.lbl_flash_start, self.lbl_flash_size, self.lbl_page_size, self.lbl_sector_cnt)):
            w.setObjectName("statCard")
            w.setAlignment(Qt.AlignCenter)
            w.setMinimumHeight(38)
            info_grid.addWidget(w, i // 2, i % 2)
        ml.addLayout(info_grid)

        self.sector_table = QTableWidget(0, 3)
        self.sector_table.setHorizontalHeaderLabels(["选择", "地址", "大小"])
        self.sector_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.sector_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.sector_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.sector_table.horizontalHeader().setHighlightSections(False)
        self.sector_table.verticalHeader().setVisible(False)
        self.sector_table.verticalHeader().setDefaultSectionSize(30)
        self.sector_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.sector_table.setAlternatingRowColors(True)
        self.sector_table.setShowGrid(True)
        self.sector_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        ml.addWidget(self.sector_table, 1)

        sel_row = QHBoxLayout()
        sel_row.setSpacing(8)
        lbl_sel = QLabel("扇区选择")
        lbl_sel.setObjectName("rowLabel")
        sel_row.addWidget(lbl_sel)
        b_all = QPushButton(make_icon("select_all"), "全部选中")
        b_all.setProperty("icon_name", "select_all")
        b_all.clicked.connect(lambda: self._select_sectors("all"))
        b_inv = QPushButton(make_icon("invert"), "反向选中")
        b_inv.setProperty("icon_name", "invert")
        b_inv.clicked.connect(lambda: self._select_sectors("invert"))
        b_none = QPushButton(make_icon("none"), "取消选中")
        b_none.setProperty("icon_name", "none")
        b_none.clicked.connect(lambda: self._select_sectors("none"))
        for b in (b_all, b_inv, b_none):
            b.setIconSize(QSize(15, 15))
            b.setObjectName("smallButton")
            sel_row.addWidget(b)
        sel_row.addStretch(1)
        ml.addLayout(sel_row)

        erase_row = QHBoxLayout()
        erase_row.setSpacing(8)
        lbl_erase = QLabel("擦除操作")
        lbl_erase.setObjectName("rowLabel")
        erase_row.addWidget(lbl_erase)
        b_erase_sel = QPushButton(make_icon("erase"), "擦除选中")
        b_erase_sel.setProperty("icon_name", "erase")
        b_erase_sel.clicked.connect(self.action_erase_selected)
        b_erase_rng = QPushButton(make_icon("range"), "擦除范围")
        b_erase_rng.setProperty("icon_name", "range")
        b_erase_rng.clicked.connect(self.action_erase_range)
        b_erase_chip = QPushButton(make_icon("chip"), "擦除全片")
        b_erase_chip.setProperty("icon_name", "chip")
        b_erase_chip.clicked.connect(self.action_erase_chip)
        for b in (b_erase_sel, b_erase_rng, b_erase_chip):
            b.setIconSize(QSize(15, 15))
            b.setObjectName("smallButton")
            erase_row.addWidget(b)
        erase_row.addStretch(1)
        ml.addLayout(erase_row)
        rv.addWidget(g_map, 1)
        right_scroll.setWidget(right)
        body.addWidget(right_scroll)

        log_group = QGroupBox("运行日志")
        log_group.setMaximumHeight(176)
        gl = QVBoxLayout(log_group)
        gl.setContentsMargins(4, 4, 4, 4)
        gl.setSpacing(0)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("logView")
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(64)
        gl.addWidget(self.log_view, 1)
        root.addWidget(log_group)

        self.setStatusBar(QStatusBar(self))
        self.statusBar().showMessage("就绪")
        self.log(f"{APP_NAME} {APP_VERSION} 已启动。")
        self.log(self._db_source_message())
        for path, err in self._pack_errors[:3]:
            self.log(f"支持包错误: {Path(path).name}: {err}")
        for err in self._plugin_errors[:5]:
            self.log(f"插件加载失败: {err}")

    # ---------------------------------------------------------- database
    def _show_db_error_status(self) -> None:
        if self._pack_errors:
            self.statusBar().showMessage(self._db_source_message(), 10000)
        elif self._plugin_errors:
            self.statusBar().showMessage(f"插件加载失败: {self._plugin_errors[0]}", 10000)

    def _db_source_message(self) -> str:
        if self._using_packs:
            msg = f"已加载芯片支持包: {self._pack_summary}"
            if self._pack_errors:
                msg += f"（{len(self._pack_errors)} 个支持包解析失败）"
            return msg
        if self._pack_errors:
            return f"芯片支持包加载失败: {self._pack_errors[0][1]}"
        if self._pack_file_count:
            return (
                f"已加载 {self._pack_file_count} 个支持包，但没有匹配当前内置 "
                "Profile/Adapter 的器件；可选器件为空，请检查支持包或添加对应适配器。"
            )
        return "尚未加载芯片支持包：请在“设置 → 芯片支持包”导入 CMSIS-Pack；当前可选器件为空。"

    def _create_database(self):
        """Build the support-pack chip catalog (empty when no packs match)."""
        from ..support.bootstrap import build_pack_database
        from ..support.chip_catalog import PackChipDatabase
        from ..support.registry import SupportRegistry

        self._using_packs = False
        self._pack_errors = []
        self._pack_summary = ""
        self._pack_file_count = 0
        self._plugin_errors = []
        pdb = None
        try:
            self._pack_file_count = len(self._pack_manager.pack_files())
            pdb = self._pack_manager.database()
        except Exception as exc:  # noqa: BLE001
            self._pack_errors = [("支持包", f"{type(exc).__name__}: {exc}")]
        if pdb is None:
            # Fallback: canonical composition over an empty pack directory.
            try:
                empty_dir = Path(self._pack_manager.cache_dir) / "empty-packs"
                empty_dir.mkdir(parents=True, exist_ok=True)
                pdb = build_pack_database(
                    packs_dir=empty_dir,
                    profile_dirs=self._pack_manager.profile_dirs,
                    cache_dir=self._pack_manager.cache_dir,
                )
            except Exception as exc:  # noqa: BLE001
                self._pack_errors.append(("数据库", f"{type(exc).__name__}: {exc}"))
                pdb = PackChipDatabase(
                    SupportRegistry([], [], [], self._pack_manager.cache_dir)
                )
        self._pack_errors.extend(list(pdb.registry.errors))
        self._plugin_errors = list(getattr(pdb.registry, "plugin_errors", []))
        stats = pdb.stats()
        if stats["models"] > 0:
            self._using_packs = True
            self._pack_summary = (
                f"{len(pdb.registry.loaded_packs)} 个支持包 / "
                f"{stats['models']} 个受支持型号"
            )
        return pdb

    def _open_support_packs_dialog(self) -> None:
        if not self._ensure_idle("芯片支持包"):
            return
        from .support_packs_dialog import SupportPacksDialog

        dlg = SupportPacksDialog(self, manager=self._pack_manager)
        dlg.exec()
        if dlg.changed:
            self._reload_database()

    def _clear_chip_selection(self) -> None:
        self.chip = None
        self.algo = None
        self.algo_name = ""
        self._current_prog = None
        self._algo_delta = 0
        self._custom_algo = None
        self._custom_algo_path = None
        self._custom_algo_chip_key = None
        self._algo_list_items = {}
        if hasattr(self, "algo_list"):
            self.algo_list.blockSignals(True)
            self.algo_list.clear()
            self.algo_list.blockSignals(False)
            self.algo_list.setToolTip("")
        for name, text in (
            ("lbl_flash_start", "起始地址: —"),
            ("lbl_flash_size", "设备大小: —"),
            ("lbl_page_size", "编程粒度: —"),
            ("lbl_sector_cnt", "扇区数量: 0"),
        ):
            w = getattr(self, name, None)
            if w is not None:
                w.setText(text)
        if hasattr(self, "sector_table"):
            self.sector_table.setRowCount(0)
        self._update_algo_controls_state()

    def _reload_database(self) -> None:
        self._clear_chip_selection()
        self.db = self._create_database()
        self.vendor_combo.blockSignals(True)
        self.vendor_combo.clear()
        self.vendor_combo.blockSignals(False)
        self.series_combo.clear()
        self.model_combo.clear()
        self._init_db_views()
        self.log(self._db_source_message())
        for path, err in self._pack_errors[:3]:
            self.log(f"支持包错误: {Path(path).name}: {err}")
        for err in self._plugin_errors[:5]:
            self.log(f"插件加载失败: {err}")
        self._show_db_error_status()

    # ------------------------------------------------------------ DB views
    def _init_db_views(self) -> None:
        vendors = self.db.vendors()
        has_data = bool(vendors)
        for w in (self.vendor_combo, self.series_combo, self.model_combo):
            w.setEnabled(has_data)
        self.search_edit.setEnabled(has_data)
        self.search_edit.setPlaceholderText(
            "输入型号搜索，如 F407ZG / STM32F407" if has_data else "请先导入芯片支持包")
        if not has_data:
            self.series_combo.blockSignals(True)
            self.series_combo.clear()
            self.series_combo.blockSignals(False)
            self.model_combo.blockSignals(True)
            self.model_combo.clear()
            self.model_combo.blockSignals(False)
            self._clear_chip_selection()
            return
        # Populate all three combos with signals blocked and activate the final
        # selection once, so the flash map is not rebuilt at every step.
        combos = (self.vendor_combo, self.series_combo, self.model_combo)
        for combo in combos:
            combo.blockSignals(True)
        try:
            self.vendor_combo.clear()
            self.vendor_combo.addItems(vendors)
            vendor_index = 0
            for i, v in enumerate(vendors):
                if v.startswith("STM32"):
                    vendor_index = i
                    break
            self.vendor_combo.setCurrentIndex(vendor_index)
            vendor = self.vendor_combo.currentText()
            series_list = self.db.series(vendor) if vendor else []
            self.series_combo.clear()
            self.series_combo.addItems(series_list)
            series_index = 0
            for i, s in enumerate(series_list):
                if s.startswith("STM32F4"):
                    series_index = i
                    break
            if series_list:
                self.series_combo.setCurrentIndex(series_index)
            series = self.series_combo.currentText()
            model_list = (
                self.db.models(vendor, series) if vendor and series else []
            )
            self.model_combo.clear()
            self.model_combo.addItems(model_list)
            chosen = -1
            for i, text in enumerate(model_list):
                if text == "STM32F407xG":
                    chosen = i
                    break
                if chosen < 0 and text.startswith("STM32F407"):
                    chosen = i
            if chosen >= 0:
                self.model_combo.setCurrentIndex(chosen)
        finally:
            for combo in combos:
                combo.blockSignals(False)
        self._on_model_changed()

    def _on_vendor_changed(self) -> None:
        vendor = self.vendor_combo.currentText()
        self.series_combo.blockSignals(True)
        self.series_combo.clear()
        self.series_combo.addItems(self.db.series(vendor))
        self.series_combo.blockSignals(False)
        self._on_series_changed()

    def _on_series_changed(self) -> None:
        vendor = self.vendor_combo.currentText()
        series = self.series_combo.currentText()
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        if vendor and series:
            self.model_combo.addItems(self.db.models(vendor, series))
        self.model_combo.blockSignals(False)
        self._on_model_changed()

    def _on_model_changed(self) -> None:
        vendor = self.vendor_combo.currentText()
        series = self.series_combo.currentText()
        model = self.model_combo.currentText()
        if not (vendor and series and model):
            self._clear_chip_selection()
            return
        chip = self.db.chip_for(vendor, series, model)
        if chip is None:
            self._clear_chip_selection()
            return
        self.chip = chip
        # Re-selecting a device always clears a custom FLM from the old selection.
        self._custom_algo = None
        self._custom_algo_path = None
        self._custom_algo_chip_key = None
        self._load_chip_algorithms()

    def _setup_search_popup(self) -> None:
        self._search_candidates: list[ChipInfo] = []
        self.search_popup = QListWidget(self)
        self.search_popup.setWindowFlags(
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
        )
        self.search_popup.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.search_popup.setObjectName("searchPopup")
        self.search_popup.setFocusPolicy(Qt.NoFocus)
        self.search_popup.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.search_popup.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.search_popup.itemClicked.connect(self._on_search_candidate_clicked)
        self.search_popup.hide()
        self.search_edit.installEventFilter(self)
        self.search_edit.textChanged.connect(self._on_search_text_changed)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
            self._app_filter_installed = True

    def _show_search_popup(self) -> None:
        self.search_popup.show()
        self.search_popup.raise_()

    def _hide_search_popup(self) -> None:
        if hasattr(self, "search_popup") and self.search_popup.isVisible():
            self.search_popup.hide()

    def _cleanup_event_filters(self) -> None:
        self._hide_search_popup()
        if self._app_filter_installed:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            self._app_filter_installed = False
        try:
            self.search_edit.removeEventFilter(self)
        except Exception:  # noqa: BLE001
            pass

    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self and event.type() == QEvent.WindowDeactivate:
            if self.search_popup.isVisible():
                self._hide_search_popup()
            return False
        if self.search_popup.isVisible() and event.type() == QEvent.MouseButtonPress:
            if isinstance(obj, QWidget):
                inside_popup = obj is self.search_popup or self.search_popup.isAncestorOf(obj)
                inside_edit = obj is self.search_edit or self.search_edit.isAncestorOf(obj)
                if not (inside_popup or inside_edit):
                    self._hide_search_popup()
        if obj is self.search_edit and self.search_popup.isVisible() and event.type() == QEvent.KeyPress:
            key = event.key()
            if key in (Qt.Key_Down, Qt.Key_Up):
                n = self.search_popup.count()
                if n:
                    row = self.search_popup.currentRow()
                    row = (row + (1 if key == Qt.Key_Down else -1)) % n
                    self.search_popup.setCurrentRow(row)
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self._accept_search_candidate()
                return True
            if key == Qt.Key_Escape:
                self._hide_search_popup()
                return True
        return super().eventFilter(obj, event)

    def _on_search_text_changed(self, text: str) -> None:
        q = text.strip()
        if not q:
            self._search_candidates = []
            self._hide_search_popup()
            return
        candidates = self.db.search_models(q, limit=80)
        self._search_candidates = candidates
        self.search_popup.clear()
        if not candidates:
            self._hide_search_popup()
            return
        for chip in candidates:
            algo = chip.algoprog[0].algorithm if chip.algoprog else "—"
            item = QListWidgetItem(f"{chip.model}    {chip.vendor} / {chip.series}")
            item.setData(Qt.UserRole, chip)
            item.setToolTip(f"{chip.model}\n厂商: {chip.vendor}\n系列: {chip.series}\n算法: {algo}")
            self.search_popup.addItem(item)
        current_vendor = self.vendor_combo.currentText()
        default_row = 0
        for i, chip in enumerate(candidates):
            if chip.vendor == current_vendor:
                default_row = i
                break
        self.search_popup.setCurrentRow(default_row)
        longest = max(
            self.search_popup.fontMetrics().horizontalAdvance(self.search_popup.item(i).text())
            for i in range(self.search_popup.count()))
        width = min(max(self.search_edit.width(), longest + 36), 560)
        self.search_popup.setFixedWidth(width)
        row_h = self.search_popup.sizeHintForRow(0)
        if row_h <= 0:
            row_h = 26
        rows = min(len(candidates), 8)
        self.search_popup.setFixedHeight(rows * row_h + 12)
        pos = self.search_edit.mapToGlobal(QPoint(0, self.search_edit.height() + 2))
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            if pos.x() + width > avail.right():
                pos.setX(max(avail.left(), avail.right() - width))
            if pos.y() + self.search_popup.height() > avail.bottom():
                pos.setY(self.search_edit.mapToGlobal(QPoint(0, 0)).y() - self.search_popup.height() - 2)
        self.search_popup.move(pos)
        self._show_search_popup()

    def _accept_search_candidate(self) -> None:
        item = self.search_popup.currentItem()
        if item is None and self.search_popup.count() > 0:
            item = self.search_popup.item(0)
        if item is not None:
            chip = item.data(Qt.UserRole)
            if isinstance(chip, ChipInfo):
                self._select_search_chip(chip)

    def _on_search_candidate_clicked(self, item) -> None:
        chip = item.data(Qt.UserRole)
        if isinstance(chip, ChipInfo):
            self._select_search_chip(chip)

    def _select_search_chip(self, chip: ChipInfo) -> None:
        self._hide_search_popup()
        self.search_edit.blockSignals(True)
        self.search_edit.setText(chip.model)
        self.search_edit.blockSignals(False)
        combos = (self.vendor_combo, self.series_combo, self.model_combo)
        for combo in combos:
            combo.blockSignals(True)
        try:
            vi = self.vendor_combo.findText(chip.vendor)
            if vi >= 0:
                self.vendor_combo.setCurrentIndex(vi)
            self.series_combo.clear()
            self.series_combo.addItems(self.db.series(chip.vendor))
            si = self.series_combo.findText(chip.series)
            if si >= 0:
                self.series_combo.setCurrentIndex(si)
            self.model_combo.clear()
            self.model_combo.addItems(self.db.models(chip.vendor, chip.series))
            mi = self.model_combo.findText(chip.model)
            if mi >= 0:
                self.model_combo.setCurrentIndex(mi)
        finally:
            for combo in combos:
                combo.blockSignals(False)
        self._on_model_changed()
        self.log(f"已选择芯片: {chip.vendor} / {chip.series} / {chip.model}")

    def _on_search(self) -> None:
        q = self.search_edit.text().strip()
        if not q:
            self._hide_search_popup()
            return
        if self.search_popup.isVisible():
            self._accept_search_candidate()
            return
        candidates = self._search_candidates or self.db.search_models(q, limit=1)
        if not candidates:
            self.log(f"未找到匹配芯片: {q}")
            return
        self._select_search_chip(candidates[0])

    # --------------------------------------------------------- chip actions
    def _rebuild_algo_list(self, select: tuple[str, int | None] | None = None) -> int:
        """Rebuild the algorithm list from the chip's Pack entries + custom state.

        Returns the selected row (or -1) without emitting ``currentRowChanged``;
        callers activate the selection explicitly via ``_on_algo_selected``.
        """
        self._algo_list_items = {}
        self.algo_list.blockSignals(True)
        try:
            self.algo_list.clear()
            chip = self.chip
            if chip is None:
                return -1
            entries: list[tuple[tuple[str, int | None], str, str]] = []
            for index, prog in enumerate(chip.algoprog):
                entries.append((
                    ("pack", index),
                    f"{prog.algorithm}  @0x{prog.flashbase:08X}",
                    f"编程算法: {prog.algorithm}\n起始地址: 0x{prog.flashbase:08X}\n"
                    f"区域大小: 0x{prog.flashsize:X}",
                ))
            if chip.algooptb:
                entries.append((
                    ("option", None),
                    f"选项: {chip.algooptb}",
                    f"选项字节算法: {chip.algooptb}",
                ))
            if self._custom_algo is not None and self._custom_algo_path is not None:
                entries.append((
                    ("custom", None),
                    f"自定义: {self._custom_algo_path.name}",
                    custom_algo_tooltip(self._custom_algo, self._custom_algo_path),
                ))
            for key, text, tip in entries:
                self.algo_list.addItem(text)
                row = self.algo_list.count() - 1
                item = self.algo_list.item(row)
                if item is not None:
                    item.setToolTip(tip)
                    item.setData(Qt.UserRole, key)
                self._algo_list_items[row] = key
            if select is None:
                if self._custom_algo is not None:
                    select = ("custom", None)
                elif chip.algoprog:
                    select = ("pack", 0)
            target_row = -1
            if select is not None:
                for row, key in self._algo_list_items.items():
                    if key[0] == select[0] and (
                        select[0] != "pack" or key[1] == select[1]
                    ):
                        target_row = row
                        break
            self.algo_list.setCurrentRow(target_row)
            return target_row
        finally:
            self.algo_list.blockSignals(False)

    def _update_algo_controls_state(self) -> None:
        has_chip = self.chip is not None
        load_btn = getattr(self, "btn_load_custom_flm", None)
        if load_btn is not None:
            load_btn.setEnabled(has_chip)
        restore_btn = getattr(self, "btn_restore_default_algo", None)
        if restore_btn is not None:
            restore_btn.setEnabled(has_chip and bool(self.chip.algoprog))

    def _update_algo_tooltip(self) -> None:
        if not hasattr(self, "algo_list"):
            return
        if self._custom_algo is not None and self._custom_algo_path is not None:
            self.algo_list.setToolTip(
                f"当前算法: 自定义 {self._custom_algo_path.name}\n"
                f"路径: {self._custom_algo_path}"
            )
            return
        if self.algo_name:
            path = self.db.flm_path(self.algo_name) if self.chip is not None else None
            tip = f"当前算法: {self.algo_name}"
            if path is not None:
                tip += f"\n路径: {path}"
            self.algo_list.setToolTip(tip)
        else:
            self.algo_list.setToolTip("")

    def _load_chip_algorithms(self) -> None:
        assert self.chip is not None
        chip_key = (self.chip.vendor, self.chip.series, self.chip.model)
        if self._custom_algo is not None and self._custom_algo_chip_key == chip_key:
            select = ("custom", None)
        else:
            self._custom_algo = None
            self._custom_algo_path = None
            self._custom_algo_chip_key = None
            select = ("pack", 0) if self.chip.algoprog else None
        self.algo = None
        self.algo_name = ""
        self._current_prog = None
        self._algo_delta = 0
        row = self._rebuild_algo_list(select)
        if row >= 0:
            self._on_algo_selected(row)
        else:
            self._update_algo_tooltip()
            self._populate_flash_map()
        self._update_algo_controls_state()

    def _on_algo_selected(self, row: int) -> None:
        if self.chip is None:
            return
        kind, index = self._algo_list_items.get(row, (None, None))
        if kind == "custom":
            if self._custom_algo is None or self._custom_algo_path is None:
                return
            self._current_prog = None
            self.algo = self._custom_algo
            self.algo_name = self._custom_algo_path.name
            self._update_algo_tooltip()
            self._populate_flash_map()
            self._update_algo_controls_state()
            return
        if kind != "pack" or not isinstance(index, int):
            return
        if index < 0 or index >= len(self.chip.algoprog):
            return
        if self._custom_algo is not None or self._custom_algo_path is not None:
            self._custom_algo = None
            self._custom_algo_path = None
            self._custom_algo_chip_key = None
            self._rebuild_algo_list(("pack", index))
            self.log("已清除自定义 FLM，切换为 Pack 算法。")
        prog = self.chip.algoprog[index]
        self._current_prog = prog
        self.algo_name = prog.algorithm
        self.algo = None
        path = self.db.flm_path(self.algo_name)
        if path is not None:
            try:
                self.algo = self._parse_flm_cached(path)
            except Exception as exc:  # noqa: BLE001
                self.log(f"解析 FLM 失败 {self.algo_name}: {exc}")
        else:
            self.log(f"FLM 文件缺失: {self.algo_name}")
        self._update_algo_tooltip()
        self._populate_flash_map()
        self._update_algo_controls_state()

    def _parse_flm_cached(self, path: Path) -> FlashAlgo:
        stat = path.stat()
        key = (str(path), stat.st_mtime_ns, stat.st_size)
        algo = self._flm_cache.get(key)
        if algo is None:
            algo = parse_flm(path)
            self._flm_cache[key] = algo
        return algo

    def action_load_custom_flm(self) -> None:
        self.load_custom_flm()

    def load_custom_flm(self, path: str | Path | None = None) -> bool:
        """Load a user-supplied FLM file for the currently selected chip."""
        if self.chip is None:
            self.log("请先选择芯片，再加载自定义 FLM。")
            QMessageBox.information(self, "提示", "请先选择芯片。")
            return False
        if not self._ensure_idle("加载自定义 FLM"):
            return False
        if path is None:
            selected, _ = QFileDialog.getOpenFileName(
                self, "加载自定义 FLM 算法", "", FLM_FILE_FILTER
            )
            if not selected:
                return False
            flm_path = Path(selected)
        else:
            flm_path = Path(path)
        if not flm_path.is_file():
            msg = f"FLM 文件不存在: {flm_path}"
            self.log(f"加载自定义 FLM 失败: {msg}")
            QMessageBox.warning(self, "加载自定义 FLM 失败", msg)
            return False
        try:
            algo = parse_flm(flm_path)
        except Exception as exc:  # noqa: BLE001
            msg = f"无法解析 FLM 文件 {flm_path.name}: {exc}"
            self.log(f"加载自定义 FLM 失败: {msg}")
            QMessageBox.warning(self, "加载自定义 FLM 失败", msg)
            return False
        try:
            error = validate_custom_algo(algo, self.chip, flm_path)
        except Exception as exc:  # noqa: BLE001
            error = f"{flm_path.name}: 校验自定义 FLM 失败: {type(exc).__name__}: {exc}"
        if error is not None:
            self.log(f"自定义 FLM 不可用: {error}")
            QMessageBox.warning(self, "自定义 FLM 不可用", error)
            return False
        self._custom_algo = algo
        self._custom_algo_path = flm_path
        self._custom_algo_chip_key = (
            self.chip.vendor, self.chip.series, self.chip.model
        )
        row = self._rebuild_algo_list(("custom", None))
        if row >= 0:
            self._on_algo_selected(row)
        else:
            self._current_prog = None
            self.algo = algo
            self.algo_name = flm_path.name
            self._update_algo_tooltip()
            self._populate_flash_map()
            self._update_algo_controls_state()
        self.log(
            f"已加载自定义 FLM: {flm_path.name} ({flm_path})，"
            f"起始地址 0x{algo.start:08X}，大小 {_format_size(algo.size)}，"
            f"编程粒度 {_format_size(algo.page_size)}，扇区 {len(algo.sectors)} 个"
        )
        return True

    def action_restore_default_algo(self) -> None:
        self.restore_default_algo()

    def restore_default_algo(self) -> bool:
        if self.chip is None:
            self.log("请先选择芯片。")
            QMessageBox.information(self, "提示", "请先选择芯片。")
            return False
        had_custom = self._custom_algo is not None
        self._custom_algo = None
        self._custom_algo_path = None
        self._custom_algo_chip_key = None
        self._load_chip_algorithms()
        if self.chip.algoprog:
            prefix = "已清除自定义 FLM，" if had_custom else ""
            self.log(f"{prefix}当前算法: {self.algo_name}")
            return True
        self.log("当前芯片没有可用的 Pack 默认算法。")
        return False

    def _default_flash_base(self) -> int:
        if self._custom_algo is not None:
            return self._custom_algo.start
        if self.chip is not None and self.chip.algoprog:
            return self.chip.algoprog[0].flashbase
        return 0x08000000

    def _populate_flash_map(self) -> None:
        chip = self.chip
        self._algo_delta = 0
        self.sector_table.setUpdatesEnabled(False)
        try:
            self.sector_table.setRowCount(0)
            if self._custom_algo is not None:
                algo = self._custom_algo
                self._set_flash_labels(
                    f"0x{algo.start:08X}",
                    _format_size(algo.size),
                    _format_size(algo.page_size) if algo.page_size > 0 else "—",
                    str(len(algo.sectors)),
                )
                self._set_sector_rows(
                    [(sector.start, sector.size) for sector in algo.sectors]
                )
                return
            if chip is None or not chip.algoprog:
                self._set_flash_labels("—", "—", "—", "0")
                return
            prog = self._current_prog or chip.algoprog[0]
            algo = self.algo
            if algo is not None:
                self._algo_delta = prog.flashbase - algo.start
                self._set_flash_labels(
                    f"0x{prog.flashbase:08X}",
                    _format_size(algo.size or prog.flashsize),
                    _format_size(algo.page_size) if algo.page_size > 0 else "—",
                    str(len(algo.sectors)),
                )
                self._set_sector_rows(
                    [(s.start + self._algo_delta, s.size) for s in algo.sectors]
                )
            else:
                self._set_flash_labels(
                    f"0x{prog.flashbase:08X}",
                    _format_size(prog.flashsize),
                    "—",
                    "1",
                )
                self._set_sector_rows([(prog.flashbase, prog.flashsize)])
        finally:
            self.sector_table.setUpdatesEnabled(True)

    def _set_flash_labels(self, start: str, size: str, page: str, count: str) -> None:
        self.lbl_flash_start.setText(f"起始地址: {start}")
        self.lbl_flash_size.setText(f"设备大小: {size}")
        self.lbl_page_size.setText(f"编程粒度: {page}")
        self.lbl_sector_cnt.setText(f"扇区数量: {count}")

    def _set_sector_rows(self, sectors: list[tuple[int, int]]) -> None:
        self.sector_table.setRowCount(len(sectors))
        for row, (addr, size) in enumerate(sectors):
            self._add_sector_row(row, addr, size)

    def _add_sector_row(self, row: int, addr: int, size: int) -> None:
        check_item = QTableWidgetItem()
        check_item.setFlags(
            Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable
        )
        check_item.setCheckState(Qt.Checked)
        check_item.setToolTip("选择该扇区")
        check_item.setData(Qt.UserRole, addr)
        self.sector_table.setItem(row, 0, check_item)
        addr_item = QTableWidgetItem(f"{addr:08X}")
        addr_item.setData(Qt.UserRole, addr)
        addr_item.setToolTip(f"0x{addr:08X}")
        size_item = QTableWidgetItem(_format_size(size))
        size_item.setData(Qt.UserRole, size)
        size_item.setToolTip(f"{size} 字节 (0x{size:X})")
        self.sector_table.setItem(row, 1, addr_item)
        self.sector_table.setItem(row, 2, size_item)

    def _select_sectors(self, mode: str) -> None:
        table = self.sector_table
        for row in range(table.rowCount()):
            item = table.item(row, 0)
            if item is None:
                continue
            if mode == "all":
                item.setCheckState(Qt.Checked)
            elif mode == "none":
                item.setCheckState(Qt.Unchecked)
            else:
                item.setCheckState(
                    Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked
                )

    def _checked_sectors(self) -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        table = self.sector_table
        for row in range(table.rowCount()):
            check_item = table.item(row, 0)
            if check_item is None or check_item.checkState() != Qt.Checked:
                continue
            addr_item = table.item(row, 1)
            size_item = table.item(row, 2)
            if addr_item is None or size_item is None:
                continue
            addr = addr_item.data(Qt.UserRole)
            size = size_item.data(Qt.UserRole)
            if isinstance(addr, int) and isinstance(size, int):
                out.append((addr, size))
        return out

    # -------------------------------------------------------------- devices
    def _refresh_devices(self) -> None:
        self.dev_combo.clear()
        try:
            devs = CmsisDapProbe.list_devices()
        except Exception as exc:  # noqa: BLE001
            self.log(f"枚举设备失败: {exc}")
            self.dev_combo.addItem("枚举设备失败", "")
            return
        entries = probe_entries(devs)
        for entry in entries:
            name = entry.name
            uid = entry.uid
            if uid:
                display = f"{name} v2 [{uid}]" if "v2" in name.lower() else f"{name} [{uid}]"
                short = f"{name} [{uid[-4:]}]"
                if entry.reason:
                    display += f"（{entry.reason}）"
                    short += f"（{entry.reason}）"
            else:
                display = f"{name}（{entry.reason or 'UID 不可用'}）"
                short = f"{name}（{entry.reason or 'UID 不可用'}）"
            self.dev_combo.addItem(short, uid)
            self.dev_combo.setItemData(self.dev_combo.count() - 1, display, Qt.ToolTipRole)
        if not devs:
            self.dev_combo.addItem("未检测到 CMSIS-DAP", "")
            self.log("未检测到 CMSIS-DAP 探针。")
        else:
            self.log(f"已检测到 {len(devs)} 个 CMSIS-DAP 探针。")
            bad = [e for e in entries if e.reason]
            if bad:
                self.log(f"注意：{len(bad)} 个探针 UID 不可用或重复，可能无法唯一选择。")

    def _selected_probe_id(self) -> str:
        return self.dev_combo.currentData() or ""

    def _clock_hz(self) -> int:
        return SPEEDS[self.speed_combo.currentIndex()][1]

    def _port_name(self) -> str:
        return "jtag" if self.port_combo.currentText().upper() == "JTAG" else "swd"

    def _open_probe(self):
        probe = CmsisDapProbe.open_first(self._selected_probe_id() or None)
        try:
            probe.connect(self._port_name(), self._clock_hz())
        except Exception:
            close_probe_safe(probe)
            raise
        return probe

    @contextmanager
    def _probe_session(self):
        probe = self._open_probe()
        try:
            yield probe
        finally:
            close_probe_safe(probe)

    # ---------------------------------------------------------------- logging
    def log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        self.log_view.appendPlainText(f"[{ts}]: {msg}")
        self.statusBar().showMessage(msg, 5000)

    def clear_log(self) -> None:
        self.log_view.clear()

    # --------------------------------------------------------------- workers
    def _is_busy(self) -> bool:
        worker = self._worker
        return bool(self._busy or (worker is not None and worker.isRunning()))

    def _ensure_idle(self, action: str = "") -> bool:
        if self._is_busy():
            msg = "当前有任务在执行，请稍候。"
            if action:
                msg = f"{action}：{msg}"
            self.log(msg)
            return False
        return True

    def _run_task(self, title: str, fn, on_ok) -> None:
        if self._is_busy():
            self.log("当前有任务在执行，请稍候。")
            return
        self._busy = True
        self.statusBar().showMessage(title + " ...")
        worker = TaskWorker(fn)
        self._worker = worker
        worker.log.connect(self.log)

        def finish():
            if self._worker is worker:
                self._worker = None
            self._busy = False

        def done_ok(res):
            finish()
            self.statusBar().showMessage(title + " 完成")
            try:
                on_ok(res)
            except Exception as exc:  # noqa: BLE001
                self.log(f"处理结果失败: {exc}")

        def done_fail(err):
            finish()
            self.statusBar().showMessage(title + " 失败")
            self.log(f"{title} 失败: {err}")

        worker.ok.connect(done_ok)
        worker.failed.connect(done_fail)
        worker.finished.connect(self._on_task_worker_finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_task_worker_finished(self) -> None:
        worker = self.sender()
        if worker is self._worker:
            self._worker = None
            self._busy = False

    # ------------------------------------------------------------- firmware
    def open_firmware(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "打开文件", "",
            "固件/二进制文件 (*.bin *.hex *.ihex *.elf *.axf);;所有文件 (*)"
        )
        if not paths:
            return
        for p in paths:
            path = Path(p)
            suffix = path.suffix.lower()
            base: int | None = None
            if suffix not in (".hex", ".ihex", ".elf", ".axf"):
                default = self._default_flash_base()
                text, ok = QInputDialog.getText(self, "基地址", "地址（16进制）：", text=f"{default:08X}")
                if not ok:
                    continue
                try:
                    base = int(text.strip(), 16)
                except Exception:
                    QMessageBox.warning(self, "基址错误", f"无效的十六进制地址: {text!r}")
                    continue
            self._open_file_into_tab(path, base)

    def _open_file_into_tab(self, path: Path, base: int | None = None) -> bool:
        try:
            suffix = path.suffix.lower()
            if suffix in (".hex", ".ihex"):
                img = FirmwareImage.from_hex(path)
                if not img.segments:
                    self.log(f"HEX 文件没有数据: {path}")
                    return False
                img = self._limit_distant_segments(img, "HEX")
                min_base = min(s.address for s in img.segments)
                max_end = max(s.end for s in img.segments)
                data = bytearray(img.to_bytes(min_base, max_end - min_base))
                doc = HexDocument(
                    path=path, filename=path.name, data=data,
                    base_addr=min_base, fmt="hex",
                )
                doc.firmware = img
            elif suffix in (".elf", ".axf"):
                img = FirmwareImage.from_elf(path)
                if not img.segments:
                    self.log(f"ELF/AXF 文件没有可加载数据: {path}")
                    return False
                img = self._limit_distant_segments(img, "ELF/AXF")
                min_base = min(s.address for s in img.segments)
                max_end = max(s.end for s in img.segments)
                data = bytearray(img.to_bytes(min_base, max_end - min_base))
                doc = HexDocument(
                    path=path, filename=path.name, data=data,
                    base_addr=min_base, fmt="elf",
                )
                doc.firmware = img
                seg_desc = ", ".join(f"0x{s.address:08X}+0x{len(s.data):X}" for s in img.segments[:8])
                self.log(f"ELF/AXF 加载段: {seg_desc}")
            else:
                if base is None:
                    base = self._default_flash_base()
                data = bytearray(path.read_bytes())
                doc = HexDocument(
                    path=path, filename=path.name, data=data,
                    base_addr=base & 0xFFFFFFFF, fmt="bin",
                )
                doc.build_firmware()
            view = HexViewWidget(doc)
            view.message.connect(self.log)
            view.documentChanged.connect(self._on_doc_changed)
            view.documentSaved.connect(self._on_doc_saved)
            idx = self.doc_tabs.addTab(view, f"{len(doc.data)} Bytes @ {path.name}")
            self.doc_tabs.setTabToolTip(idx, str(path))
            self.doc_stack.setCurrentWidget(self.doc_tabs)
            self.doc_tabs.setCurrentIndex(idx)
            self._on_doc_tab_changed(idx)
            end = doc.base_addr + len(doc.data) - 1
            self.log(f"[0x{doc.base_addr:08X} ~ 0x{end:08X}] {len(doc.data)} Bytes")
            self.log(f"解析完毕！{path}")
            return True
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "打开失败", f"{path}: {exc}")
            return False

    def _limit_distant_segments(self, img: FirmwareImage, label: str) -> FirmwareImage:
        """Avoid allocating a huge contiguous view for distant firmware segments."""
        if not img.segments:
            return img
        min_base = min(s.address for s in img.segments)
        max_end = max(s.end for s in img.segments)
        if max_end - min_base <= MAX_DISPLAY_SPAN:
            return img
        kept: list[Segment] = []
        ranges: list[tuple[int, int]] = []
        if self._custom_algo is not None:
            if self._custom_algo.size > 0:
                ranges = [(self._custom_algo.start, self._custom_algo.size)]
        elif self.chip is not None:
            ranges = [(p.flashbase, p.flashsize) for p in self.chip.algoprog if p.flashsize > 0]
        if ranges:
            for seg in img.segments:
                if any(lo < seg.end and seg.address < lo + size for lo, size in ranges):
                    kept.append(seg)
        if kept:
            self.log(f"{label} 段跨度过大，仅加载与当前芯片 Flash 区域相交的段。")
            return FirmwareImage(kept)
        first = min(img.segments, key=lambda s: s.address)
        self.log(f"{label} 段跨度过大，标签页仅显示第一个加载段。")
        return FirmwareImage([first])

    def _on_doc_tab_changed(self, idx: int) -> None:
        w = self.doc_tabs.widget(idx)
        if isinstance(w, HexViewWidget):
            self.firmware = w.doc.firmware
            self.setWindowTitle(f"{APP_NAME} · {w.doc.filename}")
        elif idx < 0:
            self.firmware = None

    def _update_doc_tab_title(self, w: HexViewWidget) -> None:
        idx = self.doc_tabs.indexOf(w)
        if idx < 0:
            return
        doc = w.doc
        self.doc_tabs.setTabText(idx, f"{len(doc.data)} Bytes @ {doc.filename}")
        self.doc_tabs.setTabToolTip(idx, str(doc.path) if doc.path is not None else doc.filename)
        if self.doc_tabs.currentWidget() is w:
            self.setWindowTitle(f"{APP_NAME} · {doc.filename}")

    def _on_doc_changed(self) -> None:
        w = self.doc_tabs.currentWidget()
        if isinstance(w, HexViewWidget):
            self.firmware = w.doc.firmware
            self._update_doc_tab_title(w)

    def _on_doc_saved(self) -> None:
        w = self.sender()
        if isinstance(w, HexViewWidget):
            self._update_doc_tab_title(w)
            if self.doc_tabs.currentWidget() is w:
                self.firmware = w.doc.firmware

    def _close_doc_tab(self, idx: int) -> None:
        w = self.doc_tabs.widget(idx)
        if isinstance(w, HexViewWidget) and w.doc.dirty:
            ans = QMessageBox.question(
                self, "关闭标签页", f"{w.doc.filename} 已修改，关闭前是否保存？",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel, QMessageBox.Yes,
            )
            if ans == QMessageBox.Cancel:
                return
            if ans == QMessageBox.Yes:
                w.save_file()
                if w.doc.dirty:
                    return
        self.doc_tabs.removeTab(idx)
        if w is not None:
            w.deleteLater()
        if self.doc_tabs.count() == 0:
            self.doc_stack.setCurrentWidget(self.doc_placeholder)
            self.firmware = None
            self.setWindowTitle(APP_TITLE)
        else:
            self._on_doc_tab_changed(self.doc_tabs.currentIndex())

    def merge_firmware(self) -> None:
        if self.firmware is None:
            QMessageBox.information(self, "提示", "请先打开主固件。")
            return
        w = self.doc_tabs.currentWidget()
        if not isinstance(w, HexViewWidget):
            QMessageBox.information(self, "提示", "请先打开主固件标签页。")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "选择要合并的固件", "", "固件文件 (*.hex *.bin *.elf *.axf);;所有文件 (*)"
        )
        if not path:
            return
        try:
            base = 0
            if path.lower().endswith(".bin"):
                default = self._default_flash_base()
                text, ok = QInputDialog.getText(self, "BIN 基地址", "输入 BIN 文件基地址(hex):", text=f"0x{default:08X}")
                if not ok:
                    return
                base = _parse_hex_int(text)
            other = FirmwareImage.load(path, base)
            doc = w.doc
            current = doc.firmware or self.firmware
            merged = current.merge(other)
            if not merged.segments:
                QMessageBox.warning(self, "合并失败", "合并结果没有有效数据段。")
                return
            min_base = min(s.address for s in merged.segments)
            max_end = max(s.end for s in merged.segments)
            span = max_end - min_base
            if span > MAX_DISPLAY_SPAN:
                QMessageBox.warning(
                    self, "合并失败",
                    "合并后的固件地址跨度过大（超过 64 MB），无法在单个标签页中显示。\n"
                    "请分次合并相邻地址区域的固件。",
                )
                return
            doc.firmware = merged
            doc.data = bytearray(merged.to_bytes(min_base, span))
            doc.base_addr = min_base
            doc.base_addr &= 0xFFFFFFFF
            doc.undo_stack.clear()
            doc.redo_stack.clear()
            doc.dirty = True
            w.refresh()
            self.firmware = merged
            self._update_doc_tab_title(w)
            self.log(f"已合并固件: {path} -> 共 {len(merged.segments)} 段")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "合并失败", str(exc))

    def save_firmware(self) -> None:
        if self.firmware is None:
            QMessageBox.information(self, "提示", "没有可保存的固件。")
            return
        path, _ = QFileDialog.getSaveFileName(self, "保存固件", "merged.hex", "Intel HEX (*.hex);;二进制 BIN (*.bin)")
        if not path:
            return
        try:
            if path.lower().endswith(".bin"):
                self.firmware.save_bin(path)
            else:
                self.firmware.save_hex(path)
            self.log(f"固件已保存: {path}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", str(exc))

    # -------------------------------------------------------------- actions
    def action_option_bytes(self) -> None:
        self._open_option_bytes_dialog()

    def action_rtt(self) -> None:
        self._open_rtt_dialog()

    def action_connect(self) -> None:
        self._run_task("连接设备", self._do_connect_and_id, self._show_connect_result)

    def _do_connect_and_id(self, log):
        from ..target import CortexMTarget
        with self._probe_session() as probe:
            info = probe.info()
            dpidr = probe.read_idcode()
            t = CortexMTarget(probe)
            cpuid = t.read_memory(0xE000ED00)
            return {"product": info.product, "uid": info.unique_id, "protocol": info.protocol,
                    "dpidr": dpidr, "cpuid": cpuid}

    def _show_connect_result(self, res) -> None:
        self.log(
            f"已连接: 调试器 {res['product']} 探针ID={res['uid']} 协议={res['protocol']} "
            f"DPIDR=0x{res['dpidr']:08X} 目标CPUID=0x{res['cpuid']:08X}"
        )

    def action_read_id(self) -> None:
        self.action_connect()

    def action_uid(self) -> None:
        if self.chip is None:
            QMessageBox.information(self, "提示", "请先选择芯片。")
            return
        chip = self.chip
        if chip.uid_addr == 0 or chip.uid_size == 0:
            self.log(f"{chip.model} 无 UID 地址（当前 Profile 未提供 UID 配置）")
            return

        def job(log):
            from ..target import CortexMTarget
            try:
                with self._probe_session() as probe:
                    t = CortexMTarget(probe)
                    return t.read_uid(chip.uid_addr, chip.uid_size)
            except Exception as exc:
                raise RuntimeError(
                    f"读取 {chip.model} UID @ 0x{chip.uid_addr:08X} 失败："
                    "请确认界面所选芯片型号与实际目标板一致、开发板供电和 SWD 连接正常；"
                    f"底层错误: {type(exc).__name__}: {exc}"
                ) from exc

        self._run_task("读取 UID", job, lambda uid: self.log(f"芯片 {chip.model} UID @ 0x{chip.uid_addr:08X}: {uid.hex(' ').upper()}"))

    def action_reset(self) -> None:
        def job(log):
            from ..target import CortexMTarget
            with self._probe_session() as probe:
                CortexMTarget(probe).reset()
            return True
        self._run_task("复位", job, lambda _: self.log("已发送复位请求。"))

    def action_halt(self) -> None:
        def job(log):
            from ..target import CortexMTarget
            with self._probe_session() as probe:
                t = CortexMTarget(probe); t.halt()
                return t.read_core_reg("pc")
        self._run_task("HALT", job, lambda pc: self.log(f"已 HALT，PC=0x{pc:08X}"))

    def action_read_flash(self) -> None:
        if self.chip is None or self.algo is None:
            QMessageBox.information(self, "提示", "请先选择芯片并确认 FLM 可用。")
            return
        if not self._ensure_idle():
            return
        algo = self.algo
        delta = self._algo_delta
        display_start = algo.start + delta
        if algo.size <= 0:
            QMessageBox.information(self, "提示", "当前 FLM 未提供有效的 Flash 区域大小。")
            return
        if display_start < 0 or display_start + algo.size > 0x100000000:
            QMessageBox.warning(self, "范围错误", "Flash 读取范围超出 32 位地址空间。")
            return
        prog = None if self._custom_algo is not None else self._current_prog
        if prog is not None and prog.flashsize > 0:
            if display_start < prog.flashbase or display_start + algo.size > prog.flashbase + prog.flashsize:
                QMessageBox.warning(
                    self, "范围错误",
                    f"读取范围 0x{display_start:08X} ~ 0x{display_start + algo.size - 1:08X} "
                    f"超出当前算法区域 0x{prog.flashbase:08X} ~ 0x{prog.flashbase + prog.flashsize - 1:08X}。",
                )
                return

        def job(log):
            from ..target import CortexMTarget
            with self._probe_session() as probe:
                t = CortexMTarget(probe)
                return t.read_memory_block8(algo.start, algo.size)

        def on_ok(data):
            self.log(f"读取完成: {_format_size(len(data))} @ 0x{display_start:08X}")
            path, _ = QFileDialog.getSaveFileName(self, "保存读取结果", "readback.bin", "BIN (*.bin);;Intel HEX (*.hex)")
            if path:
                img = FirmwareImage([Segment(display_start, data)])
                if path.lower().endswith(".hex"):
                    img.save_hex(path)
                else:
                    img.save_bin(path)
                self.log(f"读取结果已保存: {path}")

        self._run_task("读取 Flash", job, on_ok)

    def _erase(self, addresses: list[int] | None, chip_erase: bool) -> None:
        scope = self._erase_scope
        self._erase_scope = None
        if self.chip is None or self.algo is None:
            QMessageBox.information(self, "提示", "请先选择芯片并确认 FLM 可用。")
            return
        if not self._ensure_idle():
            return
        targets = list(addresses or [])
        if not chip_erase and not targets:
            QMessageBox.information(self, "提示", "未选中或指定任何扇区。")
            return
        chip, algo = self.chip, self.algo
        delta = self._algo_delta
        if scope is None:
            scope = "擦除全片" if chip_erase else f"擦除选中的 {len(targets)} 个扇区"
        msg = (
            f"{scope}。\n"
            "确认对目标芯片执行擦除？此操作会清空对应 Flash 区域且不可撤销。"
        )
        if QMessageBox.question(
            self, "确认擦除", msg,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        count = 1 if chip_erase else len(targets)

        def job(log):
            from ..target import CortexMTarget
            from ..flash_runner import FlashProgrammer
            with self._probe_session() as probe:
                t = CortexMTarget(probe)
                fp = FlashProgrammer(t, algo, rambase=chip.rambase, ramsize=chip.ramsize,
                                     log=log)
                if chip_erase:
                    log("擦除全片...")
                    fp.erase_chip()
                else:
                    for adr in targets:
                        log(f"擦除扇区 0x{adr:08X}...")
                        fp.erase_sector(adr - delta)
                t.reset()
                return count

        if chip_erase:
            self._run_task("擦除", job, lambda _n: self.log("擦除完成（全片）"))
        else:
            self._run_task("擦除", job, lambda n: self.log(f"擦除完成（{n} 个扇区）"))

    def action_erase_chip(self) -> None:
        self._erase_scope = None
        self._erase(None, True)

    def action_erase_selected(self) -> None:
        sel = self._checked_sectors()
        if not sel:
            self.log("未选中扇区。")
            return
        self._erase_scope = f"擦除选中的 {len(sel)} 个扇区"
        self._erase([a for a, _ in sel], False)

    def action_erase_range(self) -> None:
        if self.chip is None or self.algo is None:
            QMessageBox.information(self, "提示", "请先选择芯片并确认 FLM 可用。")
            return
        if not self._ensure_idle():
            return
        algo = self.algo
        delta = self._algo_delta
        display_start = algo.start + delta
        display_end = display_start + algo.size
        prompt = (
            "输入起始地址和大小(hex，以空格分隔):\n"
            f"当前算法范围: 0x{display_start:08X} ~ 0x{display_end - 1:08X}"
        )
        text, ok = QInputDialog.getText(self, "擦除范围", prompt)
        if not ok:
            return
        try:
            parts = text.split()
            if len(parts) < 2:
                raise ValueError("请输入起始地址和大小，以空格分隔")
            start = _parse_hex_int(parts[0])
            size = _parse_hex_int(parts[1])
            if size <= 0:
                raise ValueError("擦除大小必须大于 0")
            end = start + size
            if algo.size <= 0:
                raise ValueError("当前 FLM 未提供有效的 Flash 区域大小")
            if start < display_start or end > display_end:
                raise ValueError(
                    f"范围 0x{start:08X} ~ 0x{end - 1:08X} 超出当前算法区域 "
                    f"0x{display_start:08X} ~ 0x{display_end - 1:08X}"
                )
            sectors = algo.sectors_for_range(start - delta, size)
            if not sectors:
                self.log(f"范围 0x{start:08X} ~ 0x{end - 1:08X} 内没有可擦除的扇区。")
                return
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "输入错误", str(exc))
            return
        self._erase_scope = (
            f"擦除范围 0x{start:08X} ~ 0x{end - 1:08X} 内的 {len(sectors)} 个扇区"
        )
        self._erase([s.start + delta for s in sectors], False)

    def _firmware_range_error(self, firmware: FirmwareImage, algo: FlashAlgo, delta: int) -> str | None:
        if not firmware.segments:
            return "固件没有可烧录的数据段。"
        if algo.size <= 0:
            return "当前 FLM 未提供有效的 Flash 区域大小。"
        if algo.page_size <= 0:
            return "当前 FLM 未提供有效的编程粒度。"
        low = algo.start + delta
        high = low + algo.size
        bad = [s for s in firmware.segments if s.address < low or s.end > high]
        if not bad:
            return None
        spans = "、".join(f"0x{s.address:08X}~0x{s.end - 1:08X}" for s in bad[:4])
        more = f" 等 {len(bad)} 段" if len(bad) > 4 else ""
        return (
            f"固件数据段超出当前芯片 Flash 范围 0x{low:08X}~0x{high - 1:08X}："
            f"{spans}{more}。请检查芯片选择、固件地址或合并结果。"
        )

    def _verify_or_program(self, do_erase: bool, do_program: bool, do_verify: bool, do_reset: bool) -> None:
        if self.firmware is None:
            QMessageBox.information(self, "提示", "请先打开固件。")
            return
        if self.chip is None or self.algo is None:
            QMessageBox.information(self, "提示", "请先选择芯片并确认 FLM 可用。")
            return
        if not self._ensure_idle():
            return
        error = self._firmware_range_error(self.firmware, self.algo, self._algo_delta)
        if error is not None:
            QMessageBox.warning(self, "固件范围错误", error)
            self.log(error)
            return
        if do_program or do_erase:
            if QMessageBox.question(
                self, "确认操作",
                "确认对目标芯片执行擦除/编程？目标 Flash 将被改写且不可撤销。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            ) != QMessageBox.Yes:
                return
        chip, algo, fw = self.chip, self.algo, self.firmware
        delta = self._algo_delta

        def job(log):
            from ..target import CortexMTarget
            from ..flash_runner import FlashProgrammer
            with self._probe_session() as probe:
                t = CortexMTarget(probe)
                fp = FlashProgrammer(t, algo, rambase=chip.rambase, ramsize=chip.ramsize,
                                     log=log)
                display_sectors = [FlashSector(s.start + delta, s.size) for s in algo.sectors]
                needed_disp = fw.sectors_needed(display_sectors)
                needed = [FlashSector(s.start - delta, s.size) for s in needed_disp]
                if do_erase:
                    fp.erase_sectors(needed)
                    log(f"已擦除 {len(needed)} 个扇区")
                if do_program:
                    chunks = fw.page_chunks(algo.page_size)
                    log(f"开始编程 {len(chunks)} 页...")
                    fp_algo_chunks = [(addr - delta, data) for addr, data in chunks]
                    fp.program_pages(fp_algo_chunks)
                    log(f"编程完成: {len(chunks)} 页")
                if do_verify:
                    if not fp.verify_pages([(addr - delta, data) for addr, data in fw.page_chunks(algo.page_size)]):
                        raise RuntimeError("校验失败")
                    log("校验通过")
                if do_reset:
                    t.reset()
                    log("已复位目标")
                elif do_verify and do_program:
                    log("未自动复位目标（可在 设置 → 烧录完成后自动复位 中开启）")
                return True

        self._run_task("烧录", job, lambda _: self.log("操作完成。"))

    def action_program(self) -> None:
        self._verify_or_program(True, True, False, False)

    def action_verify(self) -> None:
        self._verify_or_program(False, False, True, False)

    def action_flash(self) -> None:
        self._verify_or_program(True, True, True, self._flash_auto_reset_enabled())

    def _flash_auto_reset_enabled(self) -> bool:
        value = self.settings.value("flash/auto_reset", True)
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("1", "true", "yes", "on")

    def _set_flash_auto_reset(self, checked: bool) -> None:
        checked = bool(checked)
        self.settings.setValue("flash/auto_reset", checked)
        self.settings.sync()
        self._update_flash_action_tip()
        self.log(f"烧录完成后自动复位: {'开启' if checked else '关闭'}")

    def _update_flash_action_tip(self) -> None:
        if not hasattr(self, "act_flash"):
            return
        if self._flash_auto_reset_enabled():
            self.act_flash.setToolTip("擦除 + 编程 + 校验 + 复位")
        else:
            self.act_flash.setToolTip("擦除 + 编程 + 校验（不复位）")

    # ------------------------------------------------------ optional dialogs
    def _open_option_bytes_dialog(self, preset_rdp_level0: bool = False) -> None:
        if self.chip is None:
            QMessageBox.information(self, "提示", "请先选择芯片。")
            return
        if not self._ensure_idle("选项字节配置"):
            return
        caps = self.db.capabilities(self.chip)
        if not caps.option_bytes:
            QMessageBox.information(
                self, "提示",
                "当前芯片族尚未配置选项字节 Profile/Adapter，仅支持基础烧录功能。",
            )
            self.log(f"{self.chip.model} 未配置选项字节 Profile/Adapter")
            return
        cfg_path = self.db.obconfig_path(self.chip.obconfig) if self.chip.obconfig else None
        opt_flm = self.db.flm_path(self.chip.algooptb) if self.chip.algooptb else None
        adapter = self.db.option_adapter(self.chip)
        if adapter is None:
            QMessageBox.information(
                self, "提示",
                "当前芯片族尚未配置选项字节 Adapter，仅支持基础烧录功能。",
            )
            self.log(f"{self.chip.model} 未配置可用的选项字节 Adapter")
            return
        from .option_bytes_dialog import OptionBytesDialog
        dlg = OptionBytesDialog(self, cfg_path, self.chip, self._selected_probe_id(), self._clock_hz(),
                                self._port_name(), opt_flm_path=opt_flm, db=self.db,
                                preset_rdp_level0=preset_rdp_level0, adapter=adapter)
        dlg.exec()

    def _open_rtt_dialog(self) -> None:
        if self.chip is None:
            QMessageBox.information(self, "提示", "请先选择芯片。")
            return
        if not self._ensure_idle("RTT 控制台"):
            return
        from .rtt_dialog import RttDialog
        dlg = RttDialog(self, self.chip, self._selected_probe_id(), self._clock_hz(), self._port_name())
        dlg.exec()

    def _open_jscope_dialog(self) -> None:
        if self.chip is None:
            QMessageBox.information(self, "提示", "请先选择芯片。")
            return
        if not self._ensure_idle("JScope 波形"):
            return
        from .jscope_dialog import JScopeDialog
        dlg = JScopeDialog(self, self.chip, self._selected_probe_id(), self._clock_hz(), self._port_name())
        dlg.exec()

    def _open_multi_flash_dialog(self) -> None:
        if self.chip is None or self.algo is None:
            QMessageBox.information(self, "提示", "请先选择芯片并确认 FLM 可用。")
            return
        if self.firmware is None:
            QMessageBox.information(self, "提示", "请先打开固件。")
            return
        if not self._ensure_idle("量产多路烧录"):
            return
        from .multi_flash_dialog import MultiFlashDialog
        dlg = MultiFlashDialog(self, self.chip, self.algo, self.firmware, self._algo_delta,
                               self._port_name(), self._clock_hz(),
                               auto_reset=self._flash_auto_reset_enabled())
        dlg.exec()

    def _apply_theme(self, dark: bool = False) -> None:
        dark = bool(dark)
        set_icon_color("#ffa24a" if dark else "#2563eb")
        qss = get_qss(dark)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(qss)
        else:
            self.setStyleSheet(qss)
        self.setWindowIcon(make_app_icon())
        if hasattr(self, "logo_label"):
            dpr = float(self.devicePixelRatioF() or 1.0)
            tint = "#ff9f2e" if dark else "#1d4ed8"
            self.logo_label.setPixmap(logo_pixmap(32, tint, dpr))
        for act in self.findChildren(QAction):
            name = act.property("icon_name")
            if name:
                act.setIcon(make_icon(str(name)))
        for btn in (app.allWidgets() if app is not None else self.findChildren(QWidget)):
            if isinstance(btn, QAbstractButton):
                name = btn.property("icon_name")
                if name:
                    btn.setIcon(make_icon(str(name)))
        if hasattr(self, "ph_icon"):
            self.ph_icon.setPixmap(make_icon("open", size=64).pixmap(64, 64))
        if hasattr(self, "act_dark"):
            self.act_dark.blockSignals(True)
            self.act_dark.setChecked(dark)
            self.act_dark.setText("浅色主题" if dark else "橙黑主题（深色）")
            self.act_dark.blockSignals(False)
        if hasattr(self, "settings"):
            self.settings.setValue("ui/theme", "dark" if dark else "light")
            self.settings.sync()

    def action_about(self) -> None:
        QMessageBox.about(
            self, "关于",
            f"{APP_NAME} {APP_VERSION}\n"
            f"{APP_SUBTITLE}\n"
            "\n本程序是自由软件：你可以依据 GNU 通用公共许可证第 3 版（GPL-3.0-only）\n"
            "重新分发和/或修改它；本程序不附带任何担保。\n"
            "详见“帮助 → 开源许可”。\n\n"
            "支持 Windows / Linux，CMSIS-DAP v1/v2。"
        )

    def action_license(self) -> None:
        self._open_license_dialog()

    def _open_license_dialog(self) -> None:
        from .license_dialog import LicenseDialog
        dlg = LicenseDialog(self)
        dlg.exec()

    def _open_readme(self) -> None:
        if self._readme_path is None:
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._readme_path))):
            QMessageBox.warning(self, "打开失败", f"无法打开 README:\n{self._readme_path}")
            return
        self.log(f"已打开 README: {self._readme_path}")

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._is_busy():
            QMessageBox.information(
                self, "任务进行中",
                "当前有任务正在执行，请等待任务完成后再关闭窗口。",
            )
            event.ignore()
            return
        self._cleanup_event_filters()
        super().closeEvent(event)


def run_gui(argv: list[str] | None = None) -> int:
    app = QApplication(argv or sys.argv)
    app.setStyle("Fusion")
    disable_tooltip_animation(app)
    app.setWindowIcon(make_app_icon())
    app.setFont(QFont("Microsoft YaHei UI", 9))
    win = MainWindow()
    win.show()
    return app.exec()
