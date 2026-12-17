# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
import sys, time
from PySide6.QtWidgets import QApplication
from daplink_rewrite.gui.main_window import MainWindow
from daplink_rewrite.gui.rtt_dialog import RttDialog
from daplink_rewrite.dap import CmsisDapProbe
from daplink_rewrite.target import CortexMTarget
RTT_MAGIC = b"SEGGER RTT\x00\x00\x00\x00\x00\x00"
app = QApplication(sys.argv)
win = MainWindow(r"D:\WorkSpace\Source\DAPLinkUtility\rewrite\assets")
chip = win.chip
print("chip:", chip.model, "ram 0x%08X+0x%X" % (chip.rambase, chip.ramsize))
# 1) raw scan & control block info
with CmsisDapProbe.open_first() as probe:
    probe.connect("swd", 1_000_000)
    t = CortexMTarget(probe)
    found = None
    addr = chip.rambase & ~3
    end = chip.rambase + chip.ramsize
    while addr < end:
        n = min(4096, end - addr)
        try: data = t.read_memory_block8(addr, n)
        except Exception as e:
            print("scan read err at 0x%08X: %s" % (addr, e)); addr += n; continue
        idx = data.find(RTT_MAGIC)
        if idx >= 0:
            found = addr + idx; break
        addr += n
    print("RTT control block:", hex(found) if found else None)
    if found:
        hdr = t.read_memory_block32(found, 4)  # magic first 16 bytes as words? print raw
        max_up = t.read_memory(found + 16); max_down = t.read_memory(found + 20)
        print("MaxNumUpBuffers=%d MaxNumDownBuffers=%d" % (max_up, max_down))
        for i in range(min(max_up, 3)):
            w = t.read_memory_block32(found + 24 + i*24, 6)
            name = ""
            if w[0]:
                try:
                    nb = t.read_memory_block8(w[0], 32)
                    name = nb.split(b"\x00")[0].decode("utf-8", "replace")
                except Exception: pass
            print("  UP%d name=%r pBuffer=0x%08X size=%d wr=%d rd=%d flags=0x%X" % (i, name, w[1], w[2], w[3], w[4], w[5]))
        for i in range(min(max_down, 3)):
            w = t.read_memory_block32(found + 24 + 72 + i*24, 6)
            name = ""
            if w[0]:
                try:
                    nb = t.read_memory_block8(w[0], 32)
                    name = nb.split(b"\x00")[0].decode("utf-8", "replace")
                except Exception: pass
            print("  DOWN%d name=%r pBuffer=0x%08X size=%d wr=%d rd=%d flags=0x%X" % (i, name, w[1], w[2], w[3], w[4], w[5]))
    probe.disconnect()

# 2) test RttDialog end-to-end polling
dlg = RttDialog(win, chip, win._selected_probe_id(), 1_000_000, "swd")
dlg.start_rtt()
print("dialog status:", dlg.lbl_status.text())
for _ in range(25):
    time.sleep(0.1)
    if dlg._timer.isActive():
        dlg._poll()
    app.processEvents()
text = dlg.output.toPlainText()
print("RTT captured bytes/chars:", len(text))
print("RTT sample:", repr(text[:500]))
dlg.stop_rtt()
win.close(); app.quit()
