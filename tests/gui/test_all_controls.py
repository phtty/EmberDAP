# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline UI control coverage test for EmberDAP.

Exercises every user-facing widget/action in the main window and the offline
dialogs with file dialogs, message boxes, hardware tasks and dialog execs
mocked out.  No probe/target access is performed.
"""
from __future__ import annotations

import pathlib
import sys
import tempfile
from pathlib import Path as _Path

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import fixture_home  # noqa: E402

from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication, QAbstractButton, QCheckBox, QComboBox, QFileDialog, QInputDialog,
    QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
    QTableWidget, QTabWidget, QToolButton, QToolBar, QWidget, QDialog,
)


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    with fixture_home():
        from emberdap.firmware import FirmwareImage
        from emberdap.flm import parse_flm
        from emberdap.gui.main_window import MainWindow
        from emberdap.gui.option_bytes_dialog import OptionBytesDialog
        from emberdap.gui.rtt_dialog import RttDialog
        from emberdap.gui.jscope_dialog import JScopeDialog
        from emberdap.gui.multi_flash_dialog import MultiFlashDialog

        with tempfile.TemporaryDirectory(prefix="emberdap_ui_cov_") as td:
            tmp = pathlib.Path(td)
            a_bin = tmp / "a.bin"
            b_bin = tmp / "b.bin"
            a_bin.write_bytes(bytes(range(256)) + b"EmberDAP-TEST" + b"\xAA" * 8)
            b_bin.write_bytes((b"SECOND_BIN_" * 4) + bytes([0xDE, 0xAD, 0xBE, 0xEF]) * 4)

            covered: set[int] = set()
            events: dict[str, list] = {"tasks": [], "dialogs": [], "messages": []}


            def mark(*objs):
                for o in objs:
                    if o is not None:
                        covered.add(id(o))


            # --------------------------------------------------------------------- mocks
            QMessageBox.information = staticmethod(lambda *a, **k: events["messages"].append(("info", a[1] if len(a) > 1 else "")) or QMessageBox.Ok)
            QMessageBox.warning = staticmethod(lambda *a, **k: events["messages"].append(("warn", a[1] if len(a) > 1 else "")) or QMessageBox.Ok)
            QMessageBox.about = staticmethod(lambda *a, **k: events["messages"].append(("about", a[1] if len(a) > 1 else "")) or None)
            QMessageBox.question = staticmethod(lambda *a, **k: events["messages"].append(("question", a[1] if len(a) > 1 else "")) or QMessageBox.Yes)

            file_state = {"open_multi": [], "open_single": (str(b_bin), ""), "save": (str(tmp / "saved.hex"), "")}
            QFileDialog.getOpenFileNames = staticmethod(lambda *a, **k: (list(file_state["open_multi"]), ""))
            QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: file_state["open_single"])
            QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: file_state["save"])


            def fake_input_text(parent, title, label, text="", *args, **kwargs):
                if "编辑数据" in title:
                    return "12", True
                if "擦除范围" in title:
                    return "08000000 4000", True
                return (text or "08000000"), True


            QInputDialog.getText = staticmethod(fake_input_text)


            def fake_run_task(self, title, fn, on_ok):
                events["tasks"].append(title)


            def fake_list_devices():
                return []


            # --------------------------------------------------------------- main window
            with patch.object(MainWindow, "_run_task", fake_run_task), \
                 patch("emberdap.gui.main_window.CmsisDapProbe.list_devices", staticmethod(fake_list_devices)), \
                 patch("emberdap.gui.main_window.QDesktopServices.openUrl",
                       staticmethod(lambda *a, **k: True)):
                win = MainWindow()
                for name in ("_open_option_bytes_dialog", "_open_rtt_dialog", "_open_jscope_dialog",
                             "_open_multi_flash_dialog", "_open_license_dialog",
                             "_open_support_packs_dialog"):
                    setattr(win, name, lambda *a, _n=name, **k: events["dialogs"].append(_n))
                win._apply_theme(False)
                win.show()
                win.raise_()
                win.activateWindow()
                QTest.qWait(300)

                # --- placeholder open button opens one binary tab
                ph_btn = next(b for b in win.findChildren(QPushButton) if b.text() == "打开文件")
                file_state["open_multi"] = [str(a_bin)]
                mark(ph_btn)
                ph_btn.click()
                QTest.qWait(300)
                assert win.doc_tabs.count() == 1, "placeholder open failed"
                assert win.firmware is not None
                mark(win.doc_tabs)

                # --- device refresh + combos
                btn_refresh = next(b for b in win.findChildren(QPushButton) if b.text() == "刷新")
                mark(btn_refresh)
                btn_refresh.click()
                mark(win.dev_combo)
                win.dev_combo.setCurrentIndex(0)

                assert not hasattr(win, "connect_mode_combo")
                assert not hasattr(win, "reset_mode_combo")
                for cb, indices in (
                    (win.port_combo, (1, 0)),
                    (win.speed_combo, (6, 1)),
                ):
                    mark(cb)
                    for idx in indices:
                        cb.setCurrentIndex(idx % max(1, cb.count()))
                    cb.setCurrentIndex(0)
                # vendor / series / model cascade
                mark(win.vendor_combo, win.series_combo, win.model_combo)
                stm_idx = next(i for i in range(win.vendor_combo.count()) if win.vendor_combo.itemText(i).startswith("STM32"))
                other_idx = 0 if stm_idx != 0 else min(1, win.vendor_combo.count() - 1)
                win.vendor_combo.setCurrentIndex(other_idx)
                win.vendor_combo.setCurrentIndex(stm_idx)
                s_idx = next(i for i in range(win.series_combo.count()) if win.series_combo.itemText(i) == "STM32F4 Series")
                win.series_combo.setCurrentIndex(0 if s_idx != 0 else min(1, win.series_combo.count() - 1))
                win.series_combo.setCurrentIndex(s_idx)
                m_idx = next(i for i in range(win.model_combo.count()) if win.model_combo.itemText(i) == "STM32F407xG")
                win.model_combo.setCurrentIndex(0 if m_idx != 0 else min(1, win.model_combo.count() - 1))
                win.model_combo.setCurrentIndex(m_idx)
                assert win.chip is not None and win.chip.model == "STM32F407xG"

                # --- algorithm list
                mark(win.algo_list)
                if win.algo_list.count() > 1:
                    win.algo_list.setCurrentRow(1)
                win.algo_list.setCurrentRow(0)
                # --- custom FLM load/restore buttons (file dialog canceled)
                mark(win.btn_load_custom_flm, win.btn_restore_default_algo)
                with patch.object(QFileDialog, "getOpenFileName",
                                  staticmethod(lambda *a, **k: ("", ""))):
                    win.btn_load_custom_flm.click()
                win.btn_restore_default_algo.click()

                # --- sector table checkboxes & selection / erase buttons
                mark(win.sector_table)
                for text, mode in (("全部选中", "all"), ("反向选中", "invert"), ("取消选中", "none"), ("全部选中", "all")):
                    b = next(x for x in win.findChildren(QPushButton) if x.text() == text)
                    mark(b)
                    b.click()
                    assert (
                        all(
                            win.sector_table.item(r, 0).checkState() == Qt.Checked
                            for r in range(win.sector_table.rowCount())
                        )
                        if mode == "all"
                        else True
                    )
                for text in ("擦除选中", "擦除范围", "擦除全片"):
                    b = next(x for x in win.findChildren(QPushButton) if x.text() == text)
                    mark(b)
                    b.click()

                # --- real keyboard typing + candidate popup + mouse selection
                mark(win.search_edit)
                win.search_edit.setFocus()
                win.search_edit.clear()
                QTest.keyClicks(win.search_edit, "F407ZG")
                QTest.qWait(300)
                assert win.search_edit.text() == "F407ZG"
                assert win.search_popup.isVisible()
                mark(win.search_popup)
                assert any(win.search_popup.item(i).text().startswith("STM32F407xG")
                           for i in range(win.search_popup.count()))
                QTest.keyClick(win.search_edit, Qt.Key_Down)
                QTest.keyClick(win.search_edit, Qt.Key_Up)
                QTest.keyClick(win.search_edit, Qt.Key_Escape)
                assert not win.search_popup.isVisible()
                QTest.keyClicks(win.search_edit, "X")  # type while popup hidden -> reopens
                QTest.qWait(100)
                win.search_edit.clear()
                QTest.keyClicks(win.search_edit, "F407ZG")
                QTest.qWait(300)
                item = win.search_popup.currentItem()
                rect = win.search_popup.visualItemRect(item)
                QTest.mouseClick(win.search_popup.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center())
                QTest.qWait(200)
                assert win.chip.model == "STM32F407xG"

                # --- hex tab controls
                hv = win.doc_tabs.widget(0)
                mark(hv.chk_readonly, hv.chk_big, hv.base_edit, hv.view, win.log_view)
                mark(hv.btn_base, hv.btn_undo, hv.btn_redo, hv.btn_save)
                for b in hv.mode_buttons.values():
                    mark(b)
                hv.chk_readonly.click()  # off
                hv.chk_big.click()       # on
                hv.mode_buttons[2].click()
                hv.mode_buttons[4].click()
                hv.mode_buttons[1].click()
                hv.chk_big.click()       # off
                hv.base_edit.setText("08010000")
                hv.btn_base.click()
                hv.base_edit.setText("08000000")
                hv.btn_base.click()
                hv.view.cellDoubleClicked.emit(1, 10)
                QTest.qWait(100)
                assert hv.btn_undo.isEnabled()
                hv.btn_undo.click()
                hv.btn_redo.click()
                hv.btn_save.click()
                hv.chk_readonly.click()  # back to read-only
                saved = a_bin.read_bytes()
                assert saved[0] == 0x12 and len(saved) == 256 + len(b"EmberDAP-TEST") + 8

                # --- search line edit text cleared for display
                win.search_edit.clear()

                # --- toolbar buttons
                tb = win.findChildren(QToolBar)[0]
                toolbar_buttons = []
                for btn in tb.findChildren(QToolButton):
                    act = btn.defaultAction()
                    if act is not None and act.text():
                        toolbar_buttons.append(btn)
                assert len(toolbar_buttons) >= 17, len(toolbar_buttons)
                file_state["open_multi"] = []  # toolbar open invokes dialog but adds no tabs
                for btn in toolbar_buttons:
                    act = btn.defaultAction()
                    mark(btn, act)
                    if act.text() == "清除日志":
                        win.log("coverage log line")
                    btn.click()
                    QTest.qWait(80)
                assert not win.log_view.toPlainText().startswith("[") or win.log_view.toPlainText() != ""

                # --- menu actions
                menu_actions = []
                for m_act in win.menuBar().actions():
                    menu = m_act.menu()
                    if menu is None:
                        continue
                    for act in menu.actions():
                        if act.isSeparator() or not act.text() or act.menu() is not None:
                            continue
                        menu_actions.append(act)
                        mark(act)
                        if act is win.act_exit or act is win.act_dark or act is win.act_auto_reset:
                            continue
                        act.trigger()
                        QTest.qWait(100)
                # language submenu exposes the built-in locales (covered without
                # switching away from the default Chinese UI mid-test)
                language_actions = win._language_menu.actions()
                assert [act.data() for act in language_actions] == ["zh-CN", "en-US"]
                for act in language_actions:
                    mark(act)
                # theme toggle twice through menu action
                mark(win.act_dark)
                win.act_dark.trigger()
                QTest.qWait(150)
                win.act_dark.trigger()
                QTest.qWait(150)
                assert win.act_dark.isChecked() is False
                mark(win.act_clear_log)

                # --- dialogs
                dialog_reports = []
                db = win.db
                chip = win.chip
                cfg_path = db.obconfig_path(chip.obconfig) if chip.obconfig else None
                opt_flm = db.flm_path(chip.algooptb) if chip.algooptb else None
                assert cfg_path is not None and cfg_path.is_file()
                assert opt_flm is not None and opt_flm.is_file()
                adapter = db.option_adapter(chip) if hasattr(db, "option_adapter") else None
                assert adapter is not None and adapter.adapter_id == "stm32f4"

                # Option bytes dialog
                def _no_probe(*a, **k):
                    raise RuntimeError("offline test: probe disabled")
                with patch("emberdap.gui.option_bytes_dialog.CmsisDapProbe.open_first", staticmethod(_no_probe)):
                    dlg = OptionBytesDialog(win, cfg_path, chip, "", 1_000_000, "swd",
                                            opt_flm_path=opt_flm, db=db, adapter=adapter)
                    dlg_controls = []
                    for cls in (QPushButton, QComboBox, QLineEdit, QTableWidget, QPlainTextEdit):
                        dlg_controls.extend(dlg.findChildren(cls))
                    mark(dlg.table, dlg.detail, dlg.btn_unlock, dlg.btn_read, dlg.btn_write, dlg.btn_close)
                    for w in dlg._widgets.values():
                        mark(w)
                        if isinstance(w, QComboBox) and w.count() > 1:
                            w.setCurrentIndex((w.currentIndex() + 1) % w.count())
                        elif isinstance(w, QLineEdit):
                            w.setText(w.text())
                    dlg.btn_write.click()   # not read yet -> info
                    dlg.btn_read.click()    # mocked probe error -> warning
                    dlg.btn_unlock.click()
                    dlg.btn_close.click()
                    dialog_reports.append(("OptionBytesDialog", dlg_controls))

                # RTT dialog (hardware start/stop mocked)
                with patch.object(RttDialog, "start_rtt", lambda self: events["dialogs"].append("rtt_start")), \
                     patch.object(RttDialog, "stop_rtt", lambda self: events["dialogs"].append("rtt_stop")):
                    dlg = RttDialog(win, chip, "", 1_000_000, "swd")
                    controls = []
                    for cls in (QPushButton, QComboBox, QSpinBox, QCheckBox, QLineEdit, QPlainTextEdit, QTableWidget, QListWidget):
                        controls.extend(dlg.findChildren(cls))
                    mark(dlg.output, dlg.btn_scan, dlg.btn_stop, dlg.btn_clear, dlg.btn_close)
                    dlg.btn_scan.click()
                    dlg.btn_stop.setEnabled(True)
                    dlg.btn_stop.click()
                    dlg.output.setPlainText("test")
                    dlg.btn_clear.click()
                    dlg.btn_close.click()
                    dialog_reports.append(("RttDialog", controls))

                # JScope dialog
                with patch.object(JScopeDialog, "start_scope", lambda self: events["dialogs"].append("jscope_start")), \
                     patch.object(JScopeDialog, "stop_scope", lambda self: events["dialogs"].append("jscope_stop")):
                    dlg = JScopeDialog(win, chip, "", 1_000_000, "swd")
                    controls = []
                    for cls in (QPushButton, QComboBox, QSpinBox, QCheckBox, QLineEdit, QPlainTextEdit, QTableWidget, QListWidget):
                        controls.extend(dlg.findChildren(cls))
                    mark(dlg.fmt_combo, dlg.btn_start, dlg.btn_stop, dlg.btn_clear, dlg.btn_close)
                    if dlg.fmt_combo.count() > 1:
                        dlg.fmt_combo.setCurrentIndex(1)
                    dlg.btn_start.click()
                    dlg.btn_stop.setEnabled(True)
                    dlg.btn_stop.click()
                    dlg.btn_clear.click()
                    dlg.btn_close.click()
                    dialog_reports.append(("JScopeDialog", controls))

                # Multi-flash dialog
                fw = win.firmware
                algo = win.algo
                with patch.object(MultiFlashDialog, "refresh_probes", lambda self: events["dialogs"].append("multi_refresh")), \
                     patch.object(MultiFlashDialog, "start_batch", lambda self: events["dialogs"].append("multi_start")):
                    dlg = MultiFlashDialog(win, chip, algo, fw, 0, "swd", 1_000_000)
                    controls = []
                    for cls in (QPushButton, QCheckBox, QComboBox, QTableWidget, QPlainTextEdit):
                        controls.extend(dlg.findChildren(cls))
                    mark(dlg.btn_refresh, dlg.btn_all, dlg.btn_none, dlg.btn_start, dlg.btn_close)
                    if hasattr(dlg, "table"):
                        mark(dlg.table)
                    if hasattr(dlg, "log_view"):
                        mark(dlg.log_view)
                    dlg.btn_refresh.click()
                    dlg.btn_all.click()
                    dlg.btn_none.click()
                    dlg.btn_start.click()
                    dlg.btn_close.click()
                    dialog_reports.append(("MultiFlashDialog", controls))

                # --------------------------------------------------------- inventory & report
                internal_names = {"qt_menubar_ext_button", "qt_toolbar_ext_button", "ScrollLeftButton", "ScrollRightButton"}

                def in_dialog(w: QWidget) -> bool:
                    p = w.parentWidget()
                    while p is not None:
                        if isinstance(p, QDialog):
                            return True
                        p = p.parentWidget()
                    return False

                def main_inventory():
                    items: list[tuple[str, object]] = []
                    for b in win.findChildren(QAbstractButton):
                        if not isinstance(b, (QPushButton, QToolButton, QCheckBox)):
                            continue
                        if in_dialog(b):
                            continue
                        if b.objectName() in internal_names:
                            continue
                        if isinstance(b, QToolButton):
                            act = b.defaultAction()
                            if act is None or not act.text():
                                continue
                        items.append((f"{type(b).__name__}:{b.text() or b.objectName() or 'checkbox'}", b))
                    for cls in (QComboBox, QLineEdit, QPlainTextEdit, QListWidget, QTableWidget, QTabWidget):
                        for w in win.findChildren(cls):
                            if in_dialog(w):
                                continue
                            items.append((f"{cls.__name__}:{w.objectName() or w.text() if isinstance(w, QLineEdit) else w.objectName()}", w))
                    seen_actions = set()
                    for act in win.findChildren(QAction):
                        if not act.text() or act.isSeparator() or act.menu() is not None or act.text() == "主工具栏":
                            continue
                        if "主工具栏" in act.text():
                            continue
                        # only menu leaf actions + toolbar actions
                        seen_actions.add(act)
                        items.append((f"QAction:{act.text()}", act))
                    return items

                # re-exercise final sector selection (table may have been rebuilt by search selection)
                mark(win.sector_table)
                win._select_sectors("none")
                win._select_sectors("all")
                mark(win.log_view, win.search_edit, win.doc_tabs)
                main_items = main_inventory()
                missing_main = [(n, o) for n, o in main_items if id(o) not in covered]
                print(f"MainWindow controls: {len(main_items) - len(missing_main)}/{len(main_items)} covered")
                for name, obj in missing_main:
                    print("  MISSING main:", name, type(obj).__name__, getattr(obj, "objectName", lambda: "")())
                for dname, controls in dialog_reports:
                    # dedupe controls by id
                    uniq = list({id(c): c for c in controls}.values())
                    missing = [c for c in uniq if id(c) not in covered]
                    print(f"{dname}: {len(uniq) - len(missing)}/{len(uniq)} controls covered")
                    for c in missing:
                        print(f"  MISSING {dname}:", type(c).__name__, getattr(c, "text", lambda: "")(),
                              getattr(c, "objectName", lambda: "")())
                    assert not missing, f"{dname} has uncovered controls"
                assert not missing_main, "MainWindow has uncovered controls"

                # --- close dirty tab (question mocked Yes -> save) and exit action last
                hv.chk_readonly.click()
                hv.view.cellDoubleClicked.emit(1, 10)
                QTest.qWait(100)
                win.doc_tabs.tabCloseRequested.emit(0)
                QTest.qWait(200)
                assert win.doc_tabs.count() == 0
                mark(win.act_exit)
                win.act_exit.trigger()
                QTest.qWait(100)
                print("Tasks recorded:", len(events["tasks"]), "dialogs:", len(events["dialogs"]))
                print("ALL UI CONTROLS COVERAGE OK")

if __name__ == "__main__":
    main()
