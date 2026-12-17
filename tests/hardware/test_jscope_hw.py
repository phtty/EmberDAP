# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
import sys, time, pathlib
from PySide6.QtWidgets import QApplication
from daplink_rewrite.gui.main_window import MainWindow
from daplink_rewrite.gui.jscope_dialog import JScopeDialog
from daplink_rewrite.dap import CmsisDapProbe
from daplink_rewrite.target import CortexMTarget
app = QApplication(sys.argv)
win = MainWindow(r"D:\WorkSpace\Source\DAPLinkUtility\rewrite\assets")
# reset so firmware emits fresh RTT boot log
with CmsisDapProbe.open_first() as probe:
    probe.connect("swd", 1_000_000)
    CortexMTarget(probe).reset()
    probe.disconnect()
time.sleep(0.6)
d = JScopeDialog(win, win.chip, win._selected_probe_id(), 1_000_000, "swd")
d.start_scope()
print("status:", d.lbl_status.text())
for _ in range(10):
    d._poll()
    app.processEvents()
    time.sleep(0.05)
print("samples:", len(d.wave.samples), "first:", list(d.wave.samples)[:8])
out = pathlib.Path(r"D:\WorkSpace\Source\DAPLinkUtility\work\daplink-utility\evidence\ui-rewrite-jscope-hw.png")
d.wave.grab().save(str(out))
print("waveform snapshot:", out, out.stat().st_size)
d.stop_scope()
win.close(); app.quit()
print("JSCOPE HW TEST OK")
