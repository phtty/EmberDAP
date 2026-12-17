# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors

from pathlib import Path as _Path
import sys as _sys
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import ASSETS, FIXTURES, OUT, ROOT
import sys, pathlib
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from daplink_rewrite.gui.main_window import MainWindow
from daplink_rewrite.gui.theme import get_qss
from daplink_rewrite.branding import APP_NAME, APP_TITLE
app = QApplication(sys.argv)
app.setStyle("Fusion")
win = MainWindow(str(ASSETS))
win.show(); win.raise_(); win.activateWindow(); QTest.qWait(400)
print("title:", win.windowTitle())
assert win.windowTitle() == APP_TITLE
print("header:", APP_NAME, "startup log:", win.log_view.toPlainText().splitlines()[0])
tb = win.findChild(type(win.findChildren(object)[0]), "") if False else None
# toolbar action labels
from PySide6.QtWidgets import QToolBar
tb = win.findChildren(QToolBar)[0]
labels = [a.text() for a in tb.actions() if a.text()]
print("toolbar:", labels)
assert "选项字节" in labels and "清除日志" in labels
for old in ("解锁", "写入", "设置"):
    assert old not in labels, old
# search
win.search_edit.setText("F407ZG")
QTest.qWait(300)
print("popup visible:", win.search_popup.isVisible(), "count:", win.search_popup.count())
print("candidates:", [win.search_popup.item(i).text() for i in range(min(4, win.search_popup.count()))])
assert win.search_popup.isVisible()
texts = [win.search_popup.item(i).text() for i in range(win.search_popup.count())]
assert any(t.startswith("STM32F407xG") for t in texts)
# pick STM32F407xG candidate
idx = next(i for i,t in enumerate(texts) if t.startswith("STM32F407xG"))
win.search_popup.setCurrentRow(idx)
win._accept_search_candidate()
QTest.qWait(200)
print("selected:", win.chip.model if win.chip else None, "vendor:", win.vendor_combo.currentText(), "series:", win.series_combo.currentText(), "model:", win.model_combo.currentText())
assert win.chip and win.chip.model == "STM32F407xG"
assert not win.search_popup.isVisible()
# full model query STM32F407ZG
win.search_edit.setText("STM32F407ZG"); QTest.qWait(200)
texts2 = [win.search_popup.item(i).text() for i in range(win.search_popup.count())]
print("full query matches xG:", any(t.startswith("STM32F407xG") for t in texts2), "count", len(texts2))
assert any(t.startswith("STM32F407xG") for t in texts2)
win.search_popup.hide()
# log group layout
from PySide6.QtWidgets import QGroupBox, QPushButton
log_group = win.log_view.parentWidget()
print("log_group children buttons:", [b.text() for b in log_group.findChildren(QPushButton)], "log_view h:", win.log_view.height())
assert not [b for b in log_group.findChildren(QPushButton)]
# screenshots light
ev = OUT
win.grab().save(str(ev/"ui-emberdap-light.png"))
# dark theme
win._apply_theme(True); QTest.qWait(300)
win.grab().save(str(ev/"ui-emberdap-dark.png"))
pm = win.grab().toImage(); dpr = pm.devicePixelRatio()
pt = win.mapTo(win, QPoint(6, 300)); c = pm.pixelColor(int(pt.x()*dpr), int(pt.y()*dpr))
print("dark page bg:", c.red(), c.green(), c.blue())
assert (c.red(), c.green(), c.blue()) == (18, 16, 13)
pt = win.log_view.mapTo(win, win.log_view.rect().center() + QPoint(0, 10)); c = pm.pixelColor(int(pt.x()*dpr), int(pt.y()*dpr))
print("dark log bg:", c.red(), c.green(), c.blue())
assert (c.red(), c.green(), c.blue()) == (23, 19, 15)
# dark mode: open files and ensure no white base line around the tab bar
win._open_file_into_tab(FIXTURES / "sample-a.bin", 0x08000000)
QTest.qWait(300)
win.grab().save(str(ev / "ui-emberdap-dark-tabs.png"))
pm2 = win.grab().toImage(); dpr2 = pm2.devicePixelRatio()
tb = win.doc_tabs.tabBar()
for yy in range(1, 7):
    pt = tb.mapTo(win, QPoint(tb.width() - 30, yy))
    c = pm2.pixelColor(int(pt.x() * dpr2), int(pt.y() * dpr2))
    assert c.red() < 150 and c.green() < 150 and c.blue() < 150, (yy, c.red(), c.green(), c.blue())
# reset light
win._apply_theme(False); QTest.qWait(200)
win.close(); app.quit()
print("COMBINED UI TEST OK")
