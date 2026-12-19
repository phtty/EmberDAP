# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""EmberDAP main window (PySide6)."""
from __future__ import annotations

import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, QSettings, QSize, QPoint, QEvent, QUrl
from PySide6.QtGui import (
    QAction, QKeySequence, QDesktopServices, QGuiApplication, QPainter,
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGroupBox,
    QFormLayout, QGridLayout, QLabel, QComboBox, QPushButton, QToolBar, QListWidget,
    QTableWidget, QTableWidgetItem, QHeaderView, QPlainTextEdit, QListWidgetItem,
    QLineEdit, QMessageBox, QFileDialog, QInputDialog,
    QAbstractItemView, QSizePolicy, QStatusBar, QStackedWidget, QTabWidget,
    QScrollArea, QFrame, QAbstractButton, QCheckBox, QWidgetAction,
)

from ..chips import ChipInfo
from ..flm import parse_flm, FlashAlgo, FlashSector
from ..firmware import FirmwareImage, Segment
from ..dap import CmsisDapProbe
from .theme import disable_tooltip_animation, get_qss
from .icons import make_icon, set_icon_color
from .logo import logo_pixmap, make_app_icon, watermark_pixmap
from .translations import LanguageMenu, WidgetTranslations
from .hex_view import HexDocument, HexViewWidget
from .probe_utils import close_probe_safe, probe_entries
from .resources import find_resource
from .custom_flm import custom_algo_tooltip, flm_file_filter, validate_custom_algo
from .file_dialogs import FileDialogService
from .platform_policy import UiPlatformPolicy
from ..branding import APP_NAME, APP_VERSION
from ..i18n import DEFAULT_LOCALE, system_locale
from ..support.paths import settings_file

_QSETTINGS_INI_FORMAT = QSettings.IniFormat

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


class _BackgroundCentral(QWidget):
    """Central widget that paints the old emblem as a low-contrast watermark."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._dark = False
        self.setAttribute(Qt.WA_StyledBackground, True)

    def set_dark(self, dark: bool) -> None:
        dark = bool(dark)
        if dark != self._dark:
            self._dark = dark
            self.update()

    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        rect = self.rect()
        if rect.width() <= 0 or rect.height() <= 0:
            return
        size = max(1, int(min(rect.width(), rect.height()) * 0.92))
        dpr = float(self.devicePixelRatioF() or 1.0)
        pixmap = watermark_pixmap(size, self._dark, dpr)
        if pixmap.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        x = (rect.width() - size) // 2
        y = (rect.height() - size) // 2
        painter.drawPixmap(x, y, pixmap)
        painter.end()


class AutoResetMenuRow(QWidget):
    """Settings-menu row: reset icon + label + a right-aligned real checkbox."""

    toggled = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("autoResetMenuItem")
        self.setAttribute(Qt.WA_Hover, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 5, 2, 5)
        layout.setSpacing(0)
        self.icon_label = QLabel(self)
        self.icon_label.setFixedSize(16, 16)
        self.icon_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.text_label = QLabel(self)
        self.text_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.checkbox = QCheckBox(self)
        self.checkbox.setObjectName("autoResetCheck")
        self.checkbox.setFixedSize(18, 18)
        layout.addWidget(self.icon_label)
        layout.addSpacing(16)
        layout.addWidget(self.text_label)
        layout.addSpacing(12)
        layout.addStretch(1)
        layout.addWidget(self.checkbox)
        self.checkbox.toggled.connect(self.toggled.emit)
        self.refresh_icon()

    def refresh_icon(self) -> None:
        self.icon_label.setPixmap(make_icon("reset").pixmap(16, 16))

    def set_checked(self, checked: bool) -> None:
        if self.checkbox.isChecked() != checked:
            self.checkbox.blockSignals(True)
            self.checkbox.setChecked(checked)
            self.checkbox.blockSignals(False)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self.isEnabled():
            self.checkbox.toggle()
        super().mouseReleaseEvent(event)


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
        self._platform_policy = UiPlatformPolicy.current()
        self._using_packs = False
        self._pack_errors: list[tuple[str, str]] = []
        self._pack_file_count = 0
        self._plugin_errors: list[str] = []
        self._readme_path = find_resource("README.md")
        self._app_filter_installed = False
        disable_tooltip_animation()
        self._i18n = WidgetTranslations(self)
        self._translator = self._i18n.translator
        self._dark = False
        self._flash_values: tuple[str, str, str, str] = ("—", "—", "—", "0")
        self._device_entries: list | None = []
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
        settings_path = settings_file()
        if settings_path is not None:
            self.settings = QSettings(str(settings_path), _QSETTINGS_INI_FORMAT)
        else:
            self.settings = QSettings(APP_NAME, APP_NAME)
        saved_lang = str(self.settings.value("ui/language", "") or "").strip()
        requested_lang = (
            saved_lang or os.environ.get("EMBERDAP_LANG")
            or system_locale() or DEFAULT_LOCALE
        )
        self._translator.start_watching()
        self._translator.set_locale(requested_lang)
        self._translator.reloadFailed.connect(self._on_language_reload_failed)
        self._i18n.bind_window_title(self, "app.title")
        self.setWindowIcon(make_app_icon())
        self.resize(1360, 860)
        self.setMinimumSize(940, 560)
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            w = max(940, min(1360, avail.width() - 32))
            h = max(560, min(860, avail.height() - 36))
            self.resize(w, h)
            if self._platform_policy.can_position_windows:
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
        self._i18n.bind_call(self._retranslate_dynamic)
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
        if (self._platform_policy.can_position_windows and
                (frame.left() < avail.left() + 4 or frame.top() < avail.top() + 4 or
                 frame.right() > avail.right() - 4 or frame.bottom() > avail.bottom() - 4)):
            x = avail.left() + max(4, (avail.width() - frame.width()) // 2)
            y = avail.top() + max(4, (avail.height() - frame.height()) // 2)
            self.move(x, y)

    # ------------------------------------------------------------------ UI
    def _make_action(
        self,
        icon_name: str,
        text_key: str,
        slot=None,
        checkable: bool = False,
        tooltip_key: str | None = None,
    ) -> QAction:
        act = QAction(make_icon(icon_name), "", self)
        act.setProperty("icon_name", icon_name)
        self._i18n.bind_text(act, text_key)
        if tooltip_key is not None:
            self._i18n.bind_tooltip(act, tooltip_key)
        if slot is not None:
            act.triggered.connect(slot)
        if checkable:
            act.setCheckable(True)
        return act

    def _build_ui(self) -> None:
        # ---------- actions ----------
        self.act_open = self._make_action(
            "open", "main.action.open", self.open_firmware, tooltip_key="main.action.open_tooltip"
        )
        self.act_open.setShortcut(QKeySequence.Open)
        self.act_merge = self._make_action("merge", "main.action.merge", self.merge_firmware)
        self.act_save = self._make_action("save", "main.action.save", self.save_firmware)
        self.act_exit = self._make_action("exit", "main.action.exit", self.close)

        self.act_connect = self._make_action("connect", "main.action.connect", self.action_connect)
        self.act_read_id = self._make_action(
            "read_id", "main.action.read_id", self.action_read_id,
            tooltip_key="main.action.read_id_tooltip",
        )
        self.act_uid = self._make_action(
            "uid", "main.action.uid", self.action_uid, tooltip_key="main.action.uid_tooltip"
        )
        self.act_reset = self._make_action("reset", "main.action.reset", self.action_reset)
        self.act_halt = self._make_action("halt", "main.action.halt", self.action_halt)

        self.act_rtt = self._make_action("rtt", "main.action.rtt", self.action_rtt)
        self.act_jscope = self._make_action("jscope", "main.action.jscope", self._open_jscope_dialog)
        self.act_multi = self._make_action("multi", "main.action.multi", self._open_multi_flash_dialog)
        self.act_clear_log = self._make_action(
            "log_clear", "main.toolbar.clear_log", self.clear_log,
            tooltip_key="main.toolbar.clear_log_tip",
        )

        self.act_ob = self._make_action("config", "main.action.option_bytes", self.action_option_bytes)
        self.act_support_packs = self._make_action(
            "open", "main.action.support_packs", self._open_support_packs_dialog)
        self._auto_reset_row = AutoResetMenuRow(self)
        self.chk_auto_reset = self._auto_reset_row.checkbox
        self.act_auto_reset = QWidgetAction(self)
        self.act_auto_reset.setProperty("icon_name", "reset")
        self.act_auto_reset.setIcon(make_icon("reset"))
        self.act_auto_reset.setCheckable(True)
        self.act_auto_reset.setChecked(self._flash_auto_reset_enabled())
        self._auto_reset_row.set_checked(self._flash_auto_reset_enabled())
        self._i18n.bind_text(self.act_auto_reset, "main.action.auto_reset")
        self._i18n.bind_text(self._auto_reset_row.text_label, "main.action.auto_reset")
        self._i18n.bind_tooltip(self.act_auto_reset, "main.action.auto_reset_tooltip")
        self._i18n.bind_call(self._retranslate_auto_reset_tooltip)
        self._auto_reset_row.toggled.connect(self._on_auto_reset_row_toggled)
        self.act_auto_reset.triggered.connect(self._set_flash_auto_reset)
        self.act_auto_reset.setDefaultWidget(self._auto_reset_row)
        self.act_dark = self._make_action(
            "moon", "main.action.dark_theme", self._apply_theme, checkable=True
        )
        self._i18n.bind_call(self._update_theme_action)
        self.act_about = self._make_action("about", "main.action.about", self.action_about)
        self.act_license = self._make_action("about", "main.action.license", self.action_license)
        self.act_doc = None
        if self._readme_path is not None:
            self.act_doc = self._make_action("open", "main.action.readme", self._open_readme)
            self.act_doc.setToolTip(str(self._readme_path))

        # ---------- menu bar ----------
        mb = self.menuBar()
        m_file = mb.addMenu("")
        self._i18n.bind_title(m_file, "main.menu.file")
        m_file.addActions([self.act_open, self.act_merge, self.act_save])
        m_file.addSeparator()
        m_file.addAction(self.act_exit)
        m_target = mb.addMenu("")
        self._i18n.bind_title(m_target, "main.menu.target")
        m_target.addAction(self.act_connect)
        m_target.addSeparator()
        m_target.addActions([self.act_read_id, self.act_uid, self.act_reset, self.act_halt])
        m_tools = mb.addMenu("")
        self._i18n.bind_title(m_tools, "main.menu.tools")
        m_tools.addActions([self.act_rtt, self.act_jscope, self.act_multi])
        m_tools.addSeparator()
        m_tools.addAction(self.act_clear_log)
        m_settings = mb.addMenu("")
        self._settings_menu = m_settings
        self._i18n.bind_title(m_settings, "main.menu.settings")
        m_settings.addActions([self.act_ob, self.act_support_packs])
        m_settings.addSeparator()
        m_settings.addActions([self.act_auto_reset, self.act_dark])
        self._language_menu = LanguageMenu(
            self, translator=self._translator, translations=self._i18n
        )
        self._language_menu.localeRequested.connect(self._change_language)
        m_settings.addMenu(self._language_menu)
        m_help = mb.addMenu("")
        self._i18n.bind_title(m_help, "main.menu.help")
        help_actions = [self.act_doc, self.act_license] if self.act_doc is not None else [self.act_license]
        m_help.addActions(help_actions)
        m_help.addSeparator()
        m_help.addAction(self.act_about)

        # ---------- grouped toolbar ----------
        tb = QToolBar("", self)
        self._i18n.bind_window_title(tb, "main.toolbar.title")
        tb.setObjectName("mainToolBar")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        tb.setIconSize(QSize(24, 24))
        self.addToolBar(tb)

        def add_tb(icon_name, text_key, slot, tip_key=None):
            act = self._make_action(icon_name, text_key, slot, tooltip_key=tip_key)
            tb.addAction(act)
            return act

        add_tb("open", "main.toolbar.open", self.open_firmware, "main.toolbar.open_tip")
        add_tb("save", "main.toolbar.save", self.save_firmware, "main.toolbar.save_tip")
        tb.addSeparator()
        add_tb("connect", "main.toolbar.connect", self.action_connect, "main.toolbar.connect_tip")
        add_tb("read_id", "main.toolbar.read_id", self.action_read_id, "main.action.read_id_tooltip")
        add_tb("uid", "main.toolbar.uid", self.action_uid, "main.action.uid_tooltip")
        add_tb("reset", "main.toolbar.reset", self.action_reset, "main.toolbar.reset_tip")
        add_tb("halt", "main.toolbar.halt", self.action_halt, "main.toolbar.halt_tip")
        tb.addSeparator()
        add_tb("erase", "main.toolbar.erase", self.action_erase_chip, "main.toolbar.erase_tip")
        add_tb("program", "main.toolbar.program", self.action_program, "main.toolbar.program_tip")
        add_tb("verify", "main.toolbar.verify", self.action_verify, "main.toolbar.verify_tip")
        add_tb("read", "main.toolbar.read", self.action_read_flash, "main.toolbar.read_tip")
        self.act_flash = add_tb("flash", "main.toolbar.flash", self.action_flash, "main.toolbar.flash_tip")
        self._update_flash_action_tip()

        # ---------- central layout ----------
        central = _BackgroundCentral(self)
        central.setObjectName("central")
        self._central = central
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
        lbl_sub = QLabel()
        self._i18n.bind_text(lbl_sub, "app.header.subtitle")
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

        g_dev = QGroupBox()
        self._i18n.bind_title(g_dev, "main.group.devices")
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
        btn_refresh = QPushButton(make_icon("refresh"), "")
        self._i18n.bind_text(btn_refresh, "main.button.refresh")
        btn_refresh.setProperty("icon_name", "refresh")
        btn_refresh.setIconSize(QSize(16, 16))
        btn_refresh.setObjectName("subtleButton")
        self._i18n.bind_tooltip(btn_refresh, "main.tooltip.refresh_devices")
        btn_refresh.clicked.connect(self._refresh_devices)
        row.addWidget(btn_refresh)
        dl.addLayout(row)
        lv.addWidget(g_dev)

        g_basic = QGroupBox()
        self._i18n.bind_title(g_basic, "main.group.connection")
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
        lbl_port = QLabel(); self._i18n.bind_text(lbl_port, "main.label.interface")
        lbl_port.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lbl_speed = QLabel(); self._i18n.bind_text(lbl_speed, "main.label.speed")
        lbl_speed.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        fl.addWidget(lbl_port, 0, 0); fl.addWidget(self.port_combo, 0, 1)
        fl.addWidget(lbl_speed, 0, 2); fl.addWidget(self.speed_combo, 0, 3)
        fl.setColumnStretch(1, 1)
        fl.setColumnStretch(3, 1)
        lv.addWidget(g_basic)

        g_chip = QGroupBox()
        self._i18n.bind_title(g_chip, "main.group.chip")
        cl = QFormLayout(g_chip)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        cl.setHorizontalSpacing(8)
        cl.setVerticalSpacing(4)
        self.search_edit = QLineEdit()
        self.search_edit.setInputMethodHints(
            Qt.ImhLatinOnly | Qt.ImhNoPredictiveText
        )
        self.search_edit.setPlaceholderText("")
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
        for text_key, field in (
            ("main.label.search_chip", self.search_edit),
            ("main.label.vendor", self.vendor_combo),
            ("main.label.series", self.series_combo),
            ("main.label.model", self.model_combo),
        ):
            label = QLabel()
            self._i18n.bind_text(label, text_key)
            cl.addRow(label, field)
        lv.addWidget(g_chip)

        g_algo = QGroupBox()
        self._i18n.bind_title(g_algo, "main.group.algorithm")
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
        self.btn_load_custom_flm = QPushButton(make_icon("open"), "")
        self._i18n.bind_text(self.btn_load_custom_flm, "main.button.load_custom_flm")
        self.btn_load_custom_flm.setProperty("icon_name", "open")
        self.btn_load_custom_flm.setIconSize(QSize(15, 15))
        self._i18n.bind_tooltip(self.btn_load_custom_flm, "main.tooltip.load_custom_flm")
        self.btn_load_custom_flm.clicked.connect(self.action_load_custom_flm)
        al.addWidget(self.btn_load_custom_flm)
        self.btn_restore_default_algo = QPushButton(make_icon("refresh"), "")
        self._i18n.bind_text(self.btn_restore_default_algo, "main.button.restore_default_algo")
        self.btn_restore_default_algo.setProperty("icon_name", "refresh")
        self.btn_restore_default_algo.setIconSize(QSize(15, 15))
        self._i18n.bind_tooltip(self.btn_restore_default_algo, "main.tooltip.restore_default_algo")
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
        ph_title = QLabel()
        self._i18n.bind_text(ph_title, "main.placeholder.no_file_title")
        ph_title.setObjectName("placeholderTitle")
        ph_title.setAlignment(Qt.AlignCenter)
        ph_sub = QLabel()
        self._i18n.bind_text(ph_sub, "main.placeholder.no_file_subtitle")
        ph_sub.setObjectName("placeholderSubtitle")
        ph_sub.setAlignment(Qt.AlignCenter)
        ph_sub.setWordWrap(True)
        ph_btn = QPushButton()
        self._i18n.bind_text(ph_btn, "main.button.open_file")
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

        g_map = QGroupBox()
        self._i18n.bind_title(g_map, "main.group.flash_map")
        ml = QVBoxLayout(g_map)
        ml.setSpacing(10)
        info_grid = QGridLayout()
        info_grid.setHorizontalSpacing(8)
        info_grid.setVerticalSpacing(8)
        self.lbl_flash_start = QLabel()
        self.lbl_flash_size = QLabel()
        self.lbl_page_size = QLabel()
        self.lbl_sector_cnt = QLabel()
        self._i18n.bind_setter(self.lbl_flash_start.setText, "main.stat.flash_start", start="—")
        self._i18n.bind_setter(self.lbl_flash_size.setText, "main.stat.flash_size", size="—")
        self._i18n.bind_setter(self.lbl_page_size.setText, "main.stat.page_size", page="—")
        self._i18n.bind_setter(self.lbl_sector_cnt.setText, "main.stat.sector_count", count="0")
        for i, w in enumerate((self.lbl_flash_start, self.lbl_flash_size, self.lbl_page_size, self.lbl_sector_cnt)):
            w.setObjectName("statCard")
            w.setAlignment(Qt.AlignCenter)
            w.setMinimumHeight(38)
            info_grid.addWidget(w, i // 2, i % 2)
        ml.addLayout(info_grid)

        self.sector_table = QTableWidget(0, 3)
        self._i18n.bind_call(self._retranslate_sector_headers)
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
        lbl_sel = QLabel()
        self._i18n.bind_text(lbl_sel, "main.label.sector_select")
        lbl_sel.setObjectName("rowLabel")
        ml.addWidget(lbl_sel)
        b_all = QPushButton(make_icon("select_all"), "")
        self._i18n.bind_text(b_all, "main.button.select_all")
        b_all.setProperty("icon_name", "select_all")
        b_all.clicked.connect(lambda: self._select_sectors("all"))
        b_inv = QPushButton(make_icon("invert"), "")
        self._i18n.bind_text(b_inv, "main.button.select_invert")
        b_inv.setProperty("icon_name", "invert")
        b_inv.clicked.connect(lambda: self._select_sectors("invert"))
        b_none = QPushButton(make_icon("none"), "")
        self._i18n.bind_text(b_none, "main.button.select_none")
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
        lbl_erase = QLabel()
        self._i18n.bind_text(lbl_erase, "main.label.erase_actions")
        lbl_erase.setObjectName("rowLabel")
        ml.addWidget(lbl_erase)
        b_erase_sel = QPushButton(make_icon("erase"), "")
        self._i18n.bind_text(b_erase_sel, "main.button.erase_selected")
        b_erase_sel.setProperty("icon_name", "erase")
        b_erase_sel.clicked.connect(self.action_erase_selected)
        b_erase_rng = QPushButton(make_icon("range"), "")
        self._i18n.bind_text(b_erase_rng, "main.button.erase_range")
        b_erase_rng.setProperty("icon_name", "range")
        b_erase_rng.clicked.connect(self.action_erase_range)
        b_erase_chip = QPushButton(make_icon("chip"), "")
        self._i18n.bind_text(b_erase_chip, "main.button.erase_chip")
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

        log_group = QGroupBox()
        self._i18n.bind_title(log_group, "main.group.log")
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
        self.statusBar().showMessage(self._i18n.tr("main.status.ready"))
        self.log(self._i18n.tr("main.log.started", name=APP_NAME, version=APP_VERSION))
        self.log(self._db_source_message())
        for path, err in self._pack_errors[:3]:
            self.log(self._i18n.tr("main.log.pack_error", name=Path(path).name, error=err))
        for err in self._plugin_errors[:5]:
            self.log(self._i18n.tr("main.log.plugin_error", error=err))

    # ---------------------------------------------------------- database
    def _show_db_error_status(self) -> None:
        if self._pack_errors:
            self.statusBar().showMessage(self._db_source_message(), 10000)
        elif self._plugin_errors:
            self.statusBar().showMessage(
                self._i18n.tr("main.log.plugin_error", error=self._plugin_errors[0]), 10000
            )

    def _update_search_placeholder(self) -> None:
        if not hasattr(self, "search_edit"):
            return
        db = getattr(self, "db", None)
        has_data = bool(db.vendors()) if db is not None else False
        key = "main.placeholder.search" if has_data else "main.placeholder.search_no_packs"
        self.search_edit.setPlaceholderText(self._i18n.tr(key))

    def _retranslate_sector_headers(self) -> None:
        if not hasattr(self, "sector_table"):
            return
        self.sector_table.setHorizontalHeaderLabels([
            self._i18n.tr("main.sector.header.select"),
            self._i18n.tr("main.sector.header.address"),
            self._i18n.tr("main.sector.header.size"),
        ])
        self._retranslate_sector_tooltips()

    def _retranslate_sector_tooltips(self) -> None:
        table = getattr(self, "sector_table", None)
        if table is None:
            return
        for row in range(table.rowCount()):
            check_item = table.item(row, 0)
            if check_item is not None:
                check_item.setToolTip(self._i18n.tr("main.sector.check_tooltip"))
            size_item = table.item(row, 2)
            if size_item is not None:
                size = size_item.data(Qt.UserRole)
                if isinstance(size, int):
                    size_item.setToolTip(self._i18n.tr(
                        "main.sector.size_tooltip", bytes=size, hex=size
                    ))

    def _update_window_title(self) -> None:
        widget = self.doc_tabs.currentWidget() if hasattr(self, "doc_tabs") else None
        if isinstance(widget, HexViewWidget):
            self.setWindowTitle(
                self._i18n.tr("app.title_with_file", filename=widget.doc.filename)
            )
        else:
            self.setWindowTitle(self._i18n.tr("app.title"))

    def _update_theme_action(self) -> None:
        if not hasattr(self, "act_dark"):
            return
        key = "main.action.light_theme" if self._dark else "main.action.dark_theme"
        icon_name = "sun" if self._dark else "moon"
        self.act_dark.setProperty("icon_name", icon_name)
        self.act_dark.setIcon(make_icon(icon_name))
        self.act_dark.blockSignals(True)
        self.act_dark.setChecked(self._dark)
        self.act_dark.setText(self._i18n.tr(key))
        self.act_dark.blockSignals(False)

    def _change_language(self, locale: str) -> None:
        resolved = self._translator.set_locale(locale)
        if hasattr(self, "settings"):
            self.settings.setValue("ui/language", resolved)
            self.settings.sync()
        self.log(self._i18n.tr(
            "main.log.language_changed",
            language=self._translator.locale_name(resolved),
        ))

    def _on_language_reload_failed(self, message: str) -> None:
        self.log(self._i18n.tr("main.log.language_reload_failed", error=message))

    def _retranslate_dynamic(self) -> None:
        self._update_search_placeholder()
        self._update_window_title()
        self._retranslate_sector_headers()
        self._set_flash_labels(*self._flash_values)
        self._update_flash_action_tip()
        self._update_theme_action()
        self._populate_device_combo()
        if getattr(self, "chip", None) is not None and hasattr(self, "algo_list"):
            current_key = self._algo_list_items.get(self.algo_list.currentRow())
            self._rebuild_algo_list(current_key)
        self._update_algo_tooltip()

    def _db_source_message(self) -> str:
        if self._using_packs:
            summary = self._i18n.tr(
                "main.pack.summary", packs=self._pack_counts[0], models=self._pack_counts[1]
            )
            msg = self._i18n.tr("main.pack.loaded", summary=summary)
            if self._pack_errors:
                msg = self._i18n.tr(
                    "main.pack.loaded_with_errors",
                    summary=summary,
                    count=len(self._pack_errors),
                )
            return msg
        if self._pack_errors:
            return self._i18n.tr("main.pack.load_failed", error=self._pack_errors[0][1])
        if self._pack_file_count:
            return self._i18n.tr(
                "main.pack.no_matching_devices", count=self._pack_file_count
            )
        return self._i18n.tr("main.pack.none_loaded")

    def _create_database(self):
        """Build the support-pack chip catalog (empty when no packs match)."""
        from ..support.bootstrap import build_pack_database
        from ..support.chip_catalog import PackChipDatabase
        from ..support.registry import SupportRegistry

        self._using_packs = False
        self._pack_errors = []
        self._pack_counts = (0, 0)
        self._pack_file_count = 0
        self._plugin_errors = []
        pdb = None
        try:
            self._pack_file_count = len(self._pack_manager.pack_files())
            pdb = self._pack_manager.database()
        except Exception as exc:  # noqa: BLE001
            self._pack_errors = [(self._i18n.tr("main.pack.error_source"), f"{type(exc).__name__}: {exc}")]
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
                self._pack_errors.append((self._i18n.tr("main.pack.error_database"), f"{type(exc).__name__}: {exc}"))
                pdb = PackChipDatabase(
                    SupportRegistry([], [], [], self._pack_manager.cache_dir)
                )
        self._pack_errors.extend(list(pdb.registry.errors))
        self._plugin_errors = list(getattr(pdb.registry, "plugin_errors", []))
        stats = pdb.stats()
        if stats["models"] > 0:
            self._using_packs = True
            self._pack_counts = (len(pdb.registry.loaded_packs), stats["models"])
        return pdb

    def _open_support_packs_dialog(self) -> None:
        if not self._ensure_idle(self._i18n.tr("main.task.support_packs")):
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
        self._set_flash_labels("—", "—", "—", "0")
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
            self.log(self._i18n.tr("main.log.pack_error", name=Path(path).name, error=err))
        for err in self._plugin_errors[:5]:
            self.log(self._i18n.tr("main.log.plugin_error", error=err))
        self._show_db_error_status()

    # ------------------------------------------------------------ DB views
    def _init_db_views(self) -> None:
        vendors = self.db.vendors()
        has_data = bool(vendors)
        for w in (self.vendor_combo, self.series_combo, self.model_combo):
            w.setEnabled(has_data)
        self.search_edit.setEnabled(has_data)
        self._update_search_placeholder()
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
        self.search_popup.setWindowFlags(self._platform_policy.search_popup_flags())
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
            if (self.search_popup.isVisible()
                    and QApplication.activeWindow() is not self.search_popup):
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
            item.setToolTip(self._i18n.tr(
                "main.search.item_tooltip",
                model=chip.model, vendor=chip.vendor, series=chip.series, algorithm=algo,
            ))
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
        screen = QGuiApplication.screenAt(pos) or QApplication.primaryScreen()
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
        self.log(self._i18n.tr(
            "main.log.chip_selected",
            vendor=chip.vendor, series=chip.series, model=chip.model,
        ))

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
            self.log(self._i18n.tr("main.log.chip_not_found", query=q))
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
                    self._i18n.tr(
                        "main.algo.pack_tooltip",
                        algorithm=prog.algorithm,
                        base=prog.flashbase,
                        size=prog.flashsize,
                    ),
                ))
            if chip.algooptb:
                entries.append((
                    ("option", None),
                    self._i18n.tr("main.algo.option_entry", name=chip.algooptb),
                    self._i18n.tr("main.algo.option_tooltip", name=chip.algooptb),
                ))
            if self._custom_algo is not None and self._custom_algo_path is not None:
                entries.append((
                    ("custom", None),
                    self._i18n.tr("main.algo.custom_entry", name=self._custom_algo_path.name),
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
                self._i18n.tr(
                    "main.algo.current_custom_tooltip",
                    name=self._custom_algo_path.name,
                    path=self._custom_algo_path,
                )
            )
            return
        if self.algo_name:
            path = self.db.flm_path(self.algo_name) if self.chip is not None else None
            tip = self._i18n.tr("main.algo.current_tooltip", name=self.algo_name)
            if path is not None:
                tip = self._i18n.tr(
                    "main.algo.current_tooltip_with_path", name=self.algo_name, path=path
                )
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
            self.log(self._i18n.tr("main.log.custom_flm_cleared_pack"))
        prog = self.chip.algoprog[index]
        self._current_prog = prog
        self.algo_name = prog.algorithm
        self.algo = None
        path = self.db.flm_path(self.algo_name)
        if path is not None:
            try:
                self.algo = self._parse_flm_cached(path)
            except Exception as exc:  # noqa: BLE001
                self.log(self._i18n.tr(
                    "main.log.flm_parse_failed", name=self.algo_name, error=exc
                ))
        else:
            self.log(self._i18n.tr("main.log.flm_missing", name=self.algo_name))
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
            self.log(self._i18n.tr("main.log.select_chip_for_custom_flm"))
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.select_chip_first"),
            )
            return False
        if not self._ensure_idle(self._i18n.tr("main.task.load_custom_flm")):
            return False
        if path is None:
            selected, _ = QFileDialog.getOpenFileName(
                self, self._i18n.tr("main.dialog.load_custom_flm_title"), "", flm_file_filter()
            )
            if not selected:
                return False
            flm_path = Path(selected)
        else:
            flm_path = Path(path)
        if not flm_path.is_file():
            msg = self._i18n.tr("main.message.flm_not_found", path=flm_path)
            self.log(self._i18n.tr("main.log.load_custom_flm_failed", message=msg))
            QMessageBox.warning(
                self, self._i18n.tr("main.dialog.load_custom_flm_failed"), msg
            )
            return False
        try:
            algo = parse_flm(flm_path)
        except Exception as exc:  # noqa: BLE001
            msg = self._i18n.tr(
                "main.message.flm_parse_error", name=flm_path.name, error=exc
            )
            self.log(self._i18n.tr("main.log.load_custom_flm_failed", message=msg))
            QMessageBox.warning(
                self, self._i18n.tr("main.dialog.load_custom_flm_failed"), msg
            )
            return False
        try:
            error = validate_custom_algo(algo, self.chip, flm_path)
        except Exception as exc:  # noqa: BLE001
            error = self._i18n.tr(
                "main.message.flm_validate_error",
                name=flm_path.name, type=type(exc).__name__, error=exc,
            )
        if error is not None:
            self.log(self._i18n.tr("main.log.custom_flm_unavailable", error=error))
            QMessageBox.warning(
                self, self._i18n.tr("main.dialog.custom_flm_unavailable"), error
            )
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
            self._i18n.tr(
                "main.log.custom_flm_loaded",
                name=flm_path.name,
                path=flm_path,
                start=algo.start,
                size=_format_size(algo.size),
                page_size=_format_size(algo.page_size),
                sectors=len(algo.sectors),
            )
        )
        return True

    def action_restore_default_algo(self) -> None:
        self.restore_default_algo()

    def restore_default_algo(self) -> bool:
        if self.chip is None:
            self.log(self._i18n.tr("main.log.select_chip_first"))
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.select_chip_first"),
            )
            return False
        had_custom = self._custom_algo is not None
        self._custom_algo = None
        self._custom_algo_path = None
        self._custom_algo_chip_key = None
        self._load_chip_algorithms()
        if self.chip.algoprog:
            if had_custom:
                self.log(self._i18n.tr(
                    "main.log.custom_flm_cleared_current", name=self.algo_name
                ))
            else:
                self.log(self._i18n.tr("main.log.current_algo", name=self.algo_name))
            return True
        self.log(self._i18n.tr("main.log.no_default_algo"))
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
        self._flash_values = (start, size, page, count)
        self.lbl_flash_start.setText(self._i18n.tr("main.stat.flash_start", start=start))
        self.lbl_flash_size.setText(self._i18n.tr("main.stat.flash_size", size=size))
        self.lbl_page_size.setText(self._i18n.tr("main.stat.page_size", page=page))
        self.lbl_sector_cnt.setText(self._i18n.tr("main.stat.sector_count", count=count))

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
        check_item.setToolTip(self._i18n.tr("main.sector.check_tooltip"))
        check_item.setData(Qt.UserRole, addr)
        self.sector_table.setItem(row, 0, check_item)
        addr_item = QTableWidgetItem(f"{addr:08X}")
        addr_item.setData(Qt.UserRole, addr)
        addr_item.setToolTip(f"0x{addr:08X}")
        size_item = QTableWidgetItem(_format_size(size))
        size_item.setData(Qt.UserRole, size)
        size_item.setToolTip(self._i18n.tr(
            "main.sector.size_tooltip", bytes=size, hex=size
        ))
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
            self.log(self._i18n.tr("main.log.enumerate_devices_failed", error=exc))
            self._device_entries = None
            self._populate_device_combo()
            return
        entries = probe_entries(devs)
        self._device_entries = entries
        self._populate_device_combo()
        if not devs:
            self.log(self._i18n.tr("main.log.no_probe"))
        else:
            self.log(self._i18n.tr("main.log.probes_detected", count=len(devs)))
            bad = [e for e in entries if e.reason]
            if bad:
                self.log(self._i18n.tr("main.log.probe_uid_warning", count=len(bad)))

    def _populate_device_combo(self) -> None:
        if not hasattr(self, "dev_combo"):
            return
        selected = self.dev_combo.currentData() or ""
        self.dev_combo.blockSignals(True)
        self.dev_combo.clear()
        if self._device_entries is None:
            self.dev_combo.addItem(self._i18n.tr("main.device.enumerate_failed"), "")
            self.dev_combo.blockSignals(False)
            return
        entries = self._device_entries
        uid_unavailable = self._i18n.tr("main.device.uid_unavailable")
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
                display = f"{name}（{entry.reason or uid_unavailable}）"
                short = f"{name}（{entry.reason or uid_unavailable}）"
            self.dev_combo.addItem(short, uid)
            self.dev_combo.setItemData(self.dev_combo.count() - 1, display, Qt.ToolTipRole)
        if not entries:
            self.dev_combo.addItem(self._i18n.tr("main.device.none_detected"), "")
        elif selected:
            idx = self.dev_combo.findData(selected)
            if idx >= 0:
                self.dev_combo.setCurrentIndex(idx)
        self.dev_combo.blockSignals(False)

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
            msg = self._i18n.tr("main.status.busy")
            if action:
                msg = self._i18n.tr(
                    "main.status.busy_with_action", action=action, message=msg
                )
            self.log(msg)
            return False
        return True

    def _run_task(self, title: str, fn, on_ok) -> None:
        if self._is_busy():
            self.log(self._i18n.tr("main.status.busy"))
            return
        self._busy = True
        self.statusBar().showMessage(self._i18n.tr("main.status.task_running", title=title))
        worker = TaskWorker(fn)
        self._worker = worker
        worker.log.connect(self.log)

        def finish():
            if self._worker is worker:
                self._worker = None
            self._busy = False

        def done_ok(res):
            finish()
            self.statusBar().showMessage(self._i18n.tr("main.status.task_done", title=title))
            try:
                on_ok(res)
            except Exception as exc:  # noqa: BLE001
                self.log(self._i18n.tr("main.log.result_failed", error=exc))

        def done_fail(err):
            finish()
            self.statusBar().showMessage(self._i18n.tr("main.status.task_failed", title=title))
            self.log(self._i18n.tr("main.log.task_failed", title=title, error=err))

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
            self, self._i18n.tr("main.dialog.open_file"), "",
            self._i18n.tr("main.filter.firmware_binary")
        )
        if not paths:
            return
        for p in paths:
            path = Path(p)
            suffix = path.suffix.lower()
            base: int | None = None
            if suffix not in (".hex", ".ihex", ".elf", ".axf"):
                default = self._default_flash_base()
                text, ok = QInputDialog.getText(
                    self,
                    self._i18n.tr("main.dialog.base_address"),
                    self._i18n.tr("main.input.base_address_hex"),
                    text=f"{default:08X}",
                )
                if not ok:
                    continue
                try:
                    base = int(text.strip(), 16)
                except Exception:
                    QMessageBox.warning(
                        self,
                        self._i18n.tr("main.dialog.base_error"),
                        self._i18n.tr("main.message.invalid_hex_address", text=text),
                    )
                    continue
            self._open_file_into_tab(path, base)

    def _open_file_into_tab(self, path: Path, base: int | None = None) -> bool:
        try:
            suffix = path.suffix.lower()
            if suffix in (".hex", ".ihex"):
                img = FirmwareImage.from_hex(path)
                if not img.segments:
                    self.log(self._i18n.tr("main.log.hex_no_data", path=path))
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
                    self.log(self._i18n.tr("main.log.elf_no_data", path=path))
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
                self.log(self._i18n.tr("main.log.elf_segments", segments=seg_desc))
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
            self.log(self._i18n.tr("main.log.parsed", path=path))
            return True
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(
                self, self._i18n.tr("main.dialog.open_failed"), f"{path}: {exc}"
            )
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
            self.log(self._i18n.tr("main.log.segments_wide_filtered", label=label))
            return FirmwareImage(kept)
        first = min(img.segments, key=lambda s: s.address)
        self.log(self._i18n.tr("main.log.segments_wide_first", label=label))
        return FirmwareImage([first])

    def _on_doc_tab_changed(self, idx: int) -> None:
        w = self.doc_tabs.widget(idx)
        if isinstance(w, HexViewWidget):
            self.firmware = w.doc.firmware
            self._update_window_title()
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
            self._update_window_title()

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
                self,
                self._i18n.tr("main.dialog.close_tab"),
                self._i18n.tr("main.message.close_dirty_tab", filename=w.doc.filename),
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
            self._update_window_title()
        else:
            self._on_doc_tab_changed(self.doc_tabs.currentIndex())

    def merge_firmware(self) -> None:
        if self.firmware is None:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.open_main_firmware_first"),
            )
            return
        w = self.doc_tabs.currentWidget()
        if not isinstance(w, HexViewWidget):
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.open_main_firmware_tab_first"),
            )
            return
        path, _ = QFileDialog.getOpenFileName(
            self, self._i18n.tr("main.dialog.select_merge_firmware"), "",
            self._i18n.tr("main.filter.firmware")
        )
        if not path:
            return
        try:
            base = 0
            if path.lower().endswith(".bin"):
                default = self._default_flash_base()
                text, ok = QInputDialog.getText(
                    self,
                    self._i18n.tr("main.dialog.bin_base_address"),
                    self._i18n.tr("main.input.bin_base_address_hex"),
                    text=f"0x{default:08X}",
                )
                if not ok:
                    return
                base = _parse_hex_int(text)
            other = FirmwareImage.load(path, base)
            doc = w.doc
            current = doc.firmware or self.firmware
            merged = current.merge(other)
            if not merged.segments:
                QMessageBox.warning(
                    self,
                    self._i18n.tr("main.dialog.merge_failed"),
                    self._i18n.tr("main.message.merge_no_segments"),
                )
                return
            min_base = min(s.address for s in merged.segments)
            max_end = max(s.end for s in merged.segments)
            span = max_end - min_base
            if span > MAX_DISPLAY_SPAN:
                QMessageBox.warning(
                    self,
                    self._i18n.tr("main.dialog.merge_failed"),
                    self._i18n.tr("main.message.merge_span_too_large"),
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
            self.log(self._i18n.tr(
                "main.log.merged", path=path, segments=len(merged.segments)
            ))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(
                self, self._i18n.tr("main.dialog.merge_failed"), str(exc)
            )

    def save_firmware(self) -> None:
        if self.firmware is None:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.no_firmware_to_save"),
            )
            return
        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            self._i18n.tr("main.dialog.save_firmware"),
            "merged.hex",
            self._i18n.tr("main.filter.save_firmware"),
        )
        if not path:
            return
        path = FileDialogService.ensure_suffix(path, selected_filter, ".hex")
        try:
            if path.lower().endswith(".bin"):
                self.firmware.save_bin(path)
            else:
                self.firmware.save_hex(path)
            self.log(self._i18n.tr("main.log.firmware_saved", path=path))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(
                self, self._i18n.tr("main.dialog.save_failed"), str(exc)
            )

    # -------------------------------------------------------------- actions
    def action_option_bytes(self) -> None:
        self._open_option_bytes_dialog()

    def action_rtt(self) -> None:
        self._open_rtt_dialog()

    def action_connect(self) -> None:
        self._run_task(
            self._i18n.tr("main.task.connect"), self._do_connect_and_id, self._show_connect_result
        )

    def _do_connect_and_id(self, log):
        from ..target import CortexMTarget
        with self._probe_session() as probe:
            info = probe.info()
            dpidr = probe.read_idcode()
            t = CortexMTarget(probe)
            cpuid = t.read_memory(0xE000ED00)
            return {"product": info.product or info.vendor or "CMSIS-DAP",
                    "uid": info.unique_id, "protocol": info.protocol,
                    "dpidr": dpidr, "cpuid": cpuid}

    def _show_connect_result(self, res) -> None:
        self.log(
            self._i18n.tr(
                "main.log.connected",
                product=res["product"],
                uid=res["uid"],
                protocol=res["protocol"],
                dpidr=res["dpidr"],
                cpuid=res["cpuid"],
            )
        )

    def action_read_id(self) -> None:
        self.action_connect()

    def action_uid(self) -> None:
        if self.chip is None:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.select_chip_first"),
            )
            return
        chip = self.chip
        if chip.uid_addr == 0 or chip.uid_size == 0:
            self.log(self._i18n.tr("main.log.no_uid_address", model=chip.model))
            return

        def job(log):
            from ..target import CortexMTarget
            try:
                with self._probe_session() as probe:
                    t = CortexMTarget(probe)
                    return t.read_uid(chip.uid_addr, chip.uid_size)
            except Exception as exc:
                raise RuntimeError(
                    self._i18n.tr(
                        "main.message.uid_read_failed",
                        model=chip.model,
                        addr=chip.uid_addr,
                        type=type(exc).__name__,
                        error=exc,
                    )
                ) from exc

        self._run_task(
            self._i18n.tr("main.task.read_uid"),
            job,
            lambda uid: self.log(self._i18n.tr(
                "main.log.uid_read",
                model=chip.model,
                addr=chip.uid_addr,
                uid=uid.hex(" ").upper(),
            )),
        )

    def action_reset(self) -> None:
        def job(log):
            from ..target import CortexMTarget
            with self._probe_session() as probe:
                CortexMTarget(probe).reset()
            return True
        self._run_task(
            self._i18n.tr("main.task.reset"),
            job,
            lambda _: self.log(self._i18n.tr("main.log.reset_sent")),
        )

    def action_halt(self) -> None:
        def job(log):
            from ..target import CortexMTarget
            with self._probe_session() as probe:
                t = CortexMTarget(probe); t.halt()
                return t.read_core_reg("pc")
        self._run_task(
            self._i18n.tr("main.task.halt"),
            job,
            lambda pc: self.log(self._i18n.tr("main.log.halted", pc=pc)),
        )

    def action_read_flash(self) -> None:
        if self.chip is None or self.algo is None:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.select_chip_and_flm_first"),
            )
            return
        if not self._ensure_idle():
            return
        algo = self.algo
        delta = self._algo_delta
        display_start = algo.start + delta
        if algo.size <= 0:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.invalid_flash_size_dot"),
            )
            return
        if display_start < 0 or display_start + algo.size > 0x100000000:
            QMessageBox.warning(
                self,
                self._i18n.tr("main.dialog.range_error"),
                self._i18n.tr("main.message.flash_read_out_of_32bit"),
            )
            return
        prog = None if self._custom_algo is not None else self._current_prog
        if prog is not None and prog.flashsize > 0:
            if display_start < prog.flashbase or display_start + algo.size > prog.flashbase + prog.flashsize:
                QMessageBox.warning(
                    self,
                    self._i18n.tr("main.dialog.range_error"),
                    self._i18n.tr(
                        "main.message.flash_read_range_error",
                        start=display_start,
                        end=display_start + algo.size - 1,
                        algo_start=prog.flashbase,
                        algo_end=prog.flashbase + prog.flashsize - 1,
                    ),
                )
                return

        def job(log):
            from ..target import CortexMTarget
            with self._probe_session() as probe:
                t = CortexMTarget(probe)
                return t.read_memory_block8(algo.start, algo.size)

        def on_ok(data):
            self.log(self._i18n.tr(
                "main.log.read_complete",
                size=_format_size(len(data)),
                address=display_start,
            ))
            path, selected_filter = QFileDialog.getSaveFileName(
                self,
                self._i18n.tr("main.dialog.save_read_result"),
                "readback.bin",
                self._i18n.tr("main.filter.save_read_result"),
            )
            if path:
                path = FileDialogService.ensure_suffix(
                    path, selected_filter, ".bin"
                )
                img = FirmwareImage([Segment(display_start, data)])
                if path.lower().endswith(".hex"):
                    img.save_hex(path)
                else:
                    img.save_bin(path)
                self.log(self._i18n.tr("main.log.read_result_saved", path=path))

        self._run_task(self._i18n.tr("main.task.read_flash"), job, on_ok)

    def _erase(self, addresses: list[int] | None, chip_erase: bool) -> None:
        scope = self._erase_scope
        self._erase_scope = None
        if self.chip is None or self.algo is None:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.select_chip_and_flm_first"),
            )
            return
        if not self._ensure_idle():
            return
        targets = list(addresses or [])
        if not chip_erase and not targets:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.no_sectors_selected"),
            )
            return
        chip, algo = self.chip, self.algo
        delta = self._algo_delta
        if scope is None:
            scope = (
                self._i18n.tr("main.scope.erase_chip")
                if chip_erase
                else self._i18n.tr("main.scope.erase_selected", count=len(targets))
            )
        msg = self._i18n.tr("main.message.confirm_erase", scope=scope)
        if QMessageBox.question(
            self, self._i18n.tr("main.dialog.confirm_erase"), msg,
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
                    log(self._i18n.tr("main.log.erasing_chip"))
                    fp.erase_chip()
                else:
                    for adr in targets:
                        log(self._i18n.tr("main.log.erasing_sector", address=adr))
                        fp.erase_sector(adr - delta)
                t.reset()
                return count

        if chip_erase:
            self._run_task(
                self._i18n.tr("main.task.erase"),
                job,
                lambda _n: self.log(self._i18n.tr("main.log.erase_done_chip")),
            )
        else:
            self._run_task(
                self._i18n.tr("main.task.erase"),
                job,
                lambda n: self.log(self._i18n.tr("main.log.erase_done_sectors", count=n)),
            )

    def action_erase_chip(self) -> None:
        self._erase_scope = None
        self._erase(None, True)

    def action_erase_selected(self) -> None:
        sel = self._checked_sectors()
        if not sel:
            self.log(self._i18n.tr("main.log.no_sectors_selected"))
            return
        self._erase_scope = self._i18n.tr("main.scope.erase_selected", count=len(sel))
        self._erase([a for a, _ in sel], False)

    def action_erase_range(self) -> None:
        if self.chip is None or self.algo is None:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.select_chip_and_flm_first"),
            )
            return
        if not self._ensure_idle():
            return
        algo = self.algo
        delta = self._algo_delta
        display_start = algo.start + delta
        display_end = display_start + algo.size
        prompt = self._i18n.tr(
            "main.input.erase_range_prompt",
            start=display_start,
            end=display_end - 1,
        )
        text, ok = QInputDialog.getText(
            self, self._i18n.tr("main.button.erase_range"), prompt
        )
        if not ok:
            return
        try:
            parts = text.split()
            if len(parts) < 2:
                raise ValueError(self._i18n.tr("main.message.erase_range_missing_args"))
            start = _parse_hex_int(parts[0])
            size = _parse_hex_int(parts[1])
            if size <= 0:
                raise ValueError(self._i18n.tr("main.message.erase_size_positive"))
            end = start + size
            if algo.size <= 0:
                raise ValueError(self._i18n.tr("main.message.invalid_flash_size"))
            if start < display_start or end > display_end:
                raise ValueError(
                    self._i18n.tr(
                        "main.message.erase_range_out_of_bounds",
                        start=start,
                        end=end - 1,
                        algo_start=display_start,
                        algo_end=display_end - 1,
                    )
                )
            sectors = algo.sectors_for_range(start - delta, size)
            if not sectors:
                self.log(self._i18n.tr(
                    "main.log.no_erasable_sectors",
                    start=start, end=end - 1,
                ))
                return
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(
                self, self._i18n.tr("main.dialog.input_error"), str(exc)
            )
            return
        self._erase_scope = self._i18n.tr(
            "main.scope.erase_range",
            start=start, end=end - 1, count=len(sectors),
        )
        self._erase([s.start + delta for s in sectors], False)

    def _firmware_range_error(self, firmware: FirmwareImage, algo: FlashAlgo, delta: int) -> str | None:
        if not firmware.segments:
            return self._i18n.tr("main.message.firmware_no_segments")
        if algo.size <= 0:
            return self._i18n.tr("main.message.invalid_flash_size")
        if algo.page_size <= 0:
            return self._i18n.tr("main.message.invalid_page_size")
        low = algo.start + delta
        high = low + algo.size
        bad = [s for s in firmware.segments if s.address < low or s.end > high]
        if not bad:
            return None
        separator = self._i18n.tr("main.message.segment_separator")
        spans = separator.join(f"0x{s.address:08X}~0x{s.end - 1:08X}" for s in bad[:4])
        more = self._i18n.tr("main.message.more_segments", count=len(bad)) if len(bad) > 4 else ""
        return self._i18n.tr(
            "main.message.firmware_range_error",
            low=low,
            high=high - 1,
            spans=spans,
            more=more,
        )

    def _verify_or_program(self, do_erase: bool, do_program: bool, do_verify: bool, do_reset: bool) -> None:
        if self.firmware is None:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.open_firmware_first"),
            )
            return
        if self.chip is None or self.algo is None:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.select_chip_and_flm_first"),
            )
            return
        if not self._ensure_idle():
            return
        error = self._firmware_range_error(self.firmware, self.algo, self._algo_delta)
        if error is not None:
            QMessageBox.warning(
                self, self._i18n.tr("main.dialog.firmware_range_error"), error
            )
            self.log(error)
            return
        if do_program or do_erase:
            if QMessageBox.question(
                self,
                self._i18n.tr("main.dialog.confirm_operation"),
                self._i18n.tr("main.message.confirm_program"),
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
                    log(self._i18n.tr("main.log.erased_sectors", count=len(needed)))
                if do_program:
                    chunks = fw.page_chunks(algo.page_size)
                    log(self._i18n.tr("main.log.programming_pages", count=len(chunks)))
                    fp_algo_chunks = [(addr - delta, data) for addr, data in chunks]
                    fp.program_pages(fp_algo_chunks)
                    log(self._i18n.tr("main.log.programmed_pages", count=len(chunks)))
                if do_verify:
                    if not fp.verify_pages([(addr - delta, data) for addr, data in fw.page_chunks(algo.page_size)]):
                        raise RuntimeError(self._i18n.tr("main.message.verify_failed"))
                    log(self._i18n.tr("main.log.verify_passed"))
                if do_reset:
                    t.reset()
                    log(self._i18n.tr("main.log.target_reset"))
                elif do_verify and do_program:
                    log(self._i18n.tr("main.log.auto_reset_disabled_hint"))
                return True

        self._run_task(
            self._i18n.tr("main.task.flash"),
            job,
            lambda _: self.log(self._i18n.tr("main.log.operation_done")),
        )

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
        if hasattr(self, "act_auto_reset") and self.act_auto_reset.isChecked() != checked:
            self.act_auto_reset.blockSignals(True)
            self.act_auto_reset.setChecked(checked)
            self.act_auto_reset.blockSignals(False)
        if hasattr(self, "_auto_reset_row"):
            self._auto_reset_row.set_checked(checked)
        self._update_flash_action_tip()
        self.log(self._i18n.tr(
            "main.log.auto_reset_changed",
            state=self._i18n.tr("main.state.on" if checked else "main.state.off"),
        ))

    def _retranslate_auto_reset_tooltip(self) -> None:
        row = getattr(self, "_auto_reset_row", None)
        if row is None:
            return
        tip = self._i18n.tr("main.action.auto_reset_tooltip")
        for widget in (row, row.icon_label, row.text_label, row.checkbox):
            widget.setToolTip(tip)

    def _on_auto_reset_row_toggled(self, checked: bool) -> None:
        self._set_flash_auto_reset(checked)

    def _update_flash_action_tip(self) -> None:
        if not hasattr(self, "act_flash"):
            return
        if self._flash_auto_reset_enabled():
            self.act_flash.setToolTip(self._i18n.tr("main.toolbar.flash_tip"))
        else:
            self.act_flash.setToolTip(self._i18n.tr("main.toolbar.flash_tip_no_reset"))

    # ------------------------------------------------------ optional dialogs
    def _open_option_bytes_dialog(self, preset_rdp_level0: bool = False) -> None:
        if self.chip is None:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.select_chip_first"),
            )
            return
        if not self._ensure_idle(self._i18n.tr("main.task.option_bytes")):
            return
        caps = self.db.capabilities(self.chip)
        if not caps.option_bytes:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.no_option_bytes_profile"),
            )
            self.log(self._i18n.tr(
                "main.log.no_option_bytes_profile", model=self.chip.model
            ))
            return
        cfg_path = self.db.obconfig_path(self.chip.obconfig) if self.chip.obconfig else None
        opt_flm = self.db.flm_path(self.chip.algooptb) if self.chip.algooptb else None
        adapter = self.db.option_adapter(self.chip)
        if adapter is None:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.no_option_bytes_adapter"),
            )
            self.log(self._i18n.tr(
                "main.log.no_option_bytes_adapter", model=self.chip.model
            ))
            return
        from .option_bytes_dialog import OptionBytesDialog
        dlg = OptionBytesDialog(self, cfg_path, self.chip, self._selected_probe_id(), self._clock_hz(),
                                self._port_name(), opt_flm_path=opt_flm, db=self.db,
                                preset_rdp_level0=preset_rdp_level0, adapter=adapter)
        dlg.exec()

    def _open_rtt_dialog(self) -> None:
        if self.chip is None:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.select_chip_first"),
            )
            return
        if not self._ensure_idle(self._i18n.tr("main.task.rtt")):
            return
        from .rtt_dialog import RttDialog
        dlg = RttDialog(self, self.chip, self._selected_probe_id(), self._clock_hz(), self._port_name())
        dlg.exec()

    def _open_jscope_dialog(self) -> None:
        if self.chip is None:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.select_chip_first"),
            )
            return
        if not self._ensure_idle(self._i18n.tr("main.task.jscope")):
            return
        from .jscope_dialog import JScopeDialog
        dlg = JScopeDialog(self, self.chip, self._selected_probe_id(), self._clock_hz(), self._port_name())
        dlg.exec()

    def _open_multi_flash_dialog(self) -> None:
        if self.chip is None or self.algo is None:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.select_chip_and_flm_first"),
            )
            return
        if self.firmware is None:
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.notice"),
                self._i18n.tr("main.message.open_firmware_first"),
            )
            return
        if not self._ensure_idle(self._i18n.tr("main.task.multi_flash")):
            return
        from .multi_flash_dialog import MultiFlashDialog
        dlg = MultiFlashDialog(self, self.chip, self.algo, self.firmware, self._algo_delta,
                               self._port_name(), self._clock_hz(),
                               auto_reset=self._flash_auto_reset_enabled())
        dlg.exec()

    def _apply_theme(self, dark: bool = False) -> None:
        dark = bool(dark)
        self._dark = dark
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
            self.logo_label.setPixmap(logo_pixmap(32, dpr))
        if hasattr(self, "_central"):
            self._central.set_dark(dark)
            self._central.update()
        for act in self.findChildren(QAction):
            name = act.property("icon_name")
            if name:
                act.setIcon(make_icon(str(name)))
        for btn in (app.allWidgets() if app is not None else self.findChildren(QWidget)):
            if isinstance(btn, QAbstractButton):
                name = btn.property("icon_name")
                if name:
                    btn.setIcon(make_icon(str(name)))
        if hasattr(self, "_auto_reset_row"):
            self._auto_reset_row.refresh_icon()
        if hasattr(self, "ph_icon"):
            self.ph_icon.setPixmap(make_icon("open", size=64).pixmap(64, 64))
        self._update_theme_action()
        if hasattr(self, "settings"):
            self.settings.setValue("ui/theme", "dark" if dark else "light")
            self.settings.sync()

    def action_about(self) -> None:
        QMessageBox.about(
            self,
            self._i18n.tr("main.dialog.about"),
            self._i18n.tr(
                "main.message.about",
                name=APP_NAME,
                version=APP_VERSION,
                subtitle=self._i18n.tr("app.subtitle"),
            ),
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
            QMessageBox.warning(
                self,
                self._i18n.tr("main.dialog.open_failed"),
                self._i18n.tr("main.message.open_readme_failed", path=self._readme_path),
            )
            return
        self.log(self._i18n.tr("main.log.readme_opened", path=self._readme_path))

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._is_busy():
            QMessageBox.information(
                self,
                self._i18n.tr("main.dialog.task_in_progress"),
                self._i18n.tr("main.message.close_while_busy"),
            )
            event.ignore()
            return
        self._cleanup_event_filters()
        super().closeEvent(event)


def run_gui(argv: list[str] | None = None) -> int:
    app = QApplication(argv or sys.argv)
    app.setStyle("Fusion")
    policy = UiPlatformPolicy.current()
    policy.configure_application(app)
    disable_tooltip_animation(app)
    app.setWindowIcon(make_app_icon())
    policy.apply_application_font(app)
    win = MainWindow()
    win.show()
    return app.exec()
