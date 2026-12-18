# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""GUI tests for CMSIS-Pack import dialog and MainWindow pack catalog mode."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "gui"))
from _common import ASSETS, ROOT as GUI_ROOT, OUT  # noqa: E402

sys.path.insert(0, str(ROOT / "src"))
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from emberdap.gui.support_packs_dialog import SupportPacksDialog  # noqa: E402
from emberdap.support.pack_manager import SupportPackManager  # noqa: E402
from emberdap.support.paths import user_packs_dir  # noqa: E402

ARTERY_PACK = Path(
    r"D:\WorkSpace\Project\Lane_Screen\限速屏\19、\Keil5_AT32MCU_AddOn_V2.4.4"
    r"\ArteryTek.AT32F45x_DFP.2.0.0.pack"
)
ST_F4_PACK = Path(r"D:\SoftWare\Keil_Pack\.Download\Keil.STM32F4xx_DFP.3.1.1.pack")


def main() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    with tempfile.TemporaryDirectory(prefix="emberdap_ui_home_") as td:
        home = Path(td)
        os.environ["EMBERDAP_HOME"] = td
        packs_dir = user_packs_dir()
        cache_dir = home / "cache"
        manager = SupportPackManager(
            packs_dir=packs_dir, cache_dir=cache_dir, profile_dirs=[ROOT / "profiles"]
        )
        dlg = SupportPacksDialog(None, manager=manager)
        assert dlg.table.rowCount() == 0
        if ARTERY_PACK.exists():
            with patch.object(
                QFileDialog, "getOpenFileNames",
                staticmethod(lambda *a, **k: ([str(ARTERY_PACK)], "")),
            ):
                dlg.import_packs()
            assert dlg.changed
            assert dlg.table.rowCount() == 1
            assert "AT32F455" in dlg.table.item(0, 1).text() or "AT32" in dlg.table.item(0, 1).text()
            assert "10" in dlg.table.item(0, 4).text()
            assert "10" in dlg.status_label.text()
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                dlg.table.selectRow(0)
                dlg.remove_selected()
            assert dlg.table.rowCount() == 0
            # Batch import from a directory (used for the downloaded vendor pack folder).
            src_dir = home / "import-src"
            src_dir.mkdir()
            shutil.copy2(ARTERY_PACK, src_dir / ARTERY_PACK.name)
            with patch.object(
                QFileDialog, "getExistingDirectory", return_value=str(src_dir)
            ):
                dlg.changed = False
                dlg.import_directory()
            assert dlg.changed
            assert dlg.table.rowCount() == 1
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                dlg.table.selectRow(0)
                dlg.remove_selected()
            assert dlg.table.rowCount() == 0
            print("support packs dialog import/remove OK")
        else:
            print("Artery pack missing; skip import/remove")
        dlg.close()

        # MainWindow pack catalog mode with STM32F4 pack copied into temp home.
        if ST_F4_PACK.exists():
            shutil.copy2(ST_F4_PACK, packs_dir / ST_F4_PACK.name)
            from emberdap.gui.main_window import MainWindow
            win = MainWindow(ASSETS)
            win.show()
            QTest.qWait(200)
            from emberdap.support.chip_catalog import PackChipDatabase
            assert isinstance(win.db, PackChipDatabase), type(win.db)
            assert win._using_packs
            assert win.chip is not None
            assert win.chip.adapter_id == "stm32f4"
            assert win.chip.profile_id.startswith("stm32f4_")
            prof = win.db.option_profile(win.chip)
            adapter = win.db.option_adapter(win.chip)
            assert prof is not None and adapter is not None
            assert adapter.adapter_id == "stm32f4"
            cfg_path = win.db.obconfig_path(win.chip.obconfig)
            assert cfg_path is not None and cfg_path.is_file()
            from emberdap.gui.option_bytes_dialog import OptionBytesDialog
            od = OptionBytesDialog(
                win, cfg_path, win.chip, "", 10_000_000, "SWD",
                opt_flm_path=win.db.flm_path(win.chip.algooptb),
                db=win.db, adapter=adapter,
            )
            assert "stm32f4" in od.lbl_info.text().lower() or "OPTCR" in od.lbl_info.text()
            assert od.btn_read.isEnabled()
            assert not od.btn_write.isEnabled()
            od.close()

            # Verify the dialog routes read/write through the injected adapter
            # without touching hardware.
            from types import SimpleNamespace
            from emberdap.option_bytes import load_option_config

            calls = {"read": 0, "write": 0}

            class RecordingAdapter:
                adapter_id = "fake"
                display_name = "Fake adapter"

                def supports(self, chip, profile):
                    return True

                def read(self, target, chip, profile):
                    from emberdap.support.interfaces import OptionByteResult
                    calls["read"] += 1
                    words = profile.compose([{} for _ in profile.option_bytes])
                    return OptionByteResult(words=words, raw=b"", detail="fake-read-detail")

                def write(self, target, chip, profile, words, *, flm_path=None, reset_after=True):
                    from emberdap.support.interfaces import OptionByteResult
                    calls["write"] += 1
                    return OptionByteResult(words=words, raw=b"", detail="fake-write-detail")

                def read_source(self, chip, profile):
                    return "fake-source"

            class FakeProbeCtx:
                def __enter__(self):
                    return self
                def __exit__(self, *a):
                    return False
                def connect(self, *a):
                    pass
                def disconnect(self):
                    pass

            class FakeProbe:
                @staticmethod
                def open_first(*a, **k):
                    return FakeProbeCtx()

            fake_chip = SimpleNamespace(
                model="FAKECHIP", algooptb="", obconfig="",
                vendor="Fake", series="Fake Series", family="FAKE", adapter_id="fake",
                uid_addr=0, uid_size=0, ap=0, extra={}, rambase=0, ramsize=0,
            )
            prof_path = ROOT / "profiles" / "GigaDevice" / "GD32H7" / "gd32h7_opt.json"
            od2 = OptionBytesDialog(
                win, prof_path, fake_chip, "", 10_000_000, "SWD",
                db=None, adapter=RecordingAdapter(),
            )
            with patch("emberdap.gui.option_bytes_dialog.CmsisDapProbe", FakeProbe), \
                 patch("emberdap.gui.option_bytes_dialog.CortexMTarget", lambda p: SimpleNamespace()), \
                 patch.object(QMessageBox, "warning", staticmethod(lambda *a, **k: QMessageBox.Yes)), \
                 patch.object(QMessageBox, "information", staticmethod(lambda *a, **k: None)):
                od2.read_from_target()
                assert calls["read"] == 1
                assert od2._read_done
                assert od2.btn_write.isEnabled()
                assert "fake-read-detail" in od2.detail.toPlainText()
                od2.write_to_target()
                assert calls["write"] == 1
                assert "fake-write-detail" in od2.detail.toPlainText()
            od2.close()
            win.close()
            QTest.qWait(100)
            print("main window pack mode + option dialog OK")
        else:
            print("STM32F4 pack missing; skip window test")

        # Normal-mode empty state: without packs, no legacy chips/vendors/models
        # may be shown in the selection combos.
        old_home = os.environ.get("EMBERDAP_HOME")
        empty_home = home / "empty-home"
        empty_home.mkdir()
        os.environ["EMBERDAP_HOME"] = str(empty_home)
        from emberdap.gui.main_window import MainWindow
        from emberdap.support.chip_catalog import PackChipDatabase
        ewin = MainWindow(ASSETS, use_legacy_assets=False)
        ewin.show()
        QTest.qWait(150)
        assert isinstance(ewin.db, PackChipDatabase)
        assert ewin.db.stats()["models"] == 0
        assert ewin.vendor_combo.count() == 0
        assert ewin.series_combo.count() == 0
        assert ewin.model_combo.count() == 0
        assert ewin.chip is None
        assert not ewin.search_edit.isEnabled()
        assert "尚未加载芯片支持包" in ewin.log_view.toPlainText()
        sub = next(l for l in ewin.doc_placeholder.findChildren(type(ewin.lbl_flash_start))
                   if "支持" in l.text())
        assert sub.text() == "支持 BIN / HEX / AXF / ELF 格式", sub.text()
        from PySide6.QtWidgets import QPushButton
        pbtn = next(b for b in ewin.findChildren(QPushButton) if b.text() == "打开文件")
        assert pbtn.icon().isNull(), "placeholder open button must not have an icon"
        assert pbtn.width() == 96
        ewin.close()
        QTest.qWait(100)
        if old_home is None:
            os.environ.pop("EMBERDAP_HOME", None)
        else:
            os.environ["EMBERDAP_HOME"] = old_home
        print("empty pack-mode state + placeholder assertions OK")
    os.environ.pop("EMBERDAP_HOME", None)
    print("SUPPORT PACKS UI TEST OK")


if __name__ == "__main__":
    main()
