# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline GUI test: loading a user-supplied FLM for the selected chip."""
from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path as _Path
from unittest.mock import patch

sys.path.insert(0, str(_Path(__file__).resolve().parent))
from _common import FIXTURE_FLM, fixture_home  # noqa: E402

from PySide6.QtWidgets import (  # noqa: E402
    QAbstractButton, QApplication, QFileDialog, QMessageBox, QPushButton,
)


def _capture_job(win, trigger):
    captured: dict = {}
    orig = win._run_task

    def fake_run_task(title, fn, on_ok):
        captured.update(title=title, fn=fn, on_ok=on_ok)

    win._run_task = fake_run_task
    try:
        trigger()
    finally:
        win._run_task = orig
    assert "fn" in captured, f"task was not scheduled for {trigger}"
    return captured


class _FakeTarget:
    def __init__(self, probe):
        self.probe = probe
        self.resets = 0

    def reset(self):
        self.resets += 1


class _CaptureProgrammer:
    instances: list["_CaptureProgrammer"] = []

    def __init__(self, target, algo, rambase=0x20000000, ramsize=0x20000,
                 stack_size=0x400, **kwargs):
        self.target = target
        self.algo = algo
        self.rambase = rambase
        self.ramsize = ramsize
        self.stack_size = stack_size
        self.log = kwargs.get("log")
        self.erased_sectors: list = []
        self.erased_single: list[int] = []
        self.programmed: list = []
        self.verified: list = []
        self.erased_chip = False
        _CaptureProgrammer.instances.append(self)

    def erase_sectors(self, sectors):
        self.erased_sectors = list(sectors)

    def erase_sector(self, addr):
        self.erased_single.append(addr)

    def erase_chip(self):
        self.erased_chip = True

    def program_pages(self, chunks):
        self.programmed = list(chunks)

    def verify_pages(self, chunks):
        self.verified = list(chunks)
        return True


@contextmanager
def _fake_hardware(win):
    _CaptureProgrammer.instances = []

    @contextmanager
    def fake_probe_session():
        yield object()

    with patch.object(win, "_probe_session", fake_probe_session), \
         patch("emberdap.target.CortexMTarget", _FakeTarget), \
         patch("emberdap.flash_runner.FlashProgrammer", _CaptureProgrammer):
        yield


def _button_texts(win) -> list[str]:
    return [b.text() for b in win.findChildren(QAbstractButton) if b.text()]


def _algo_texts(win) -> list[str]:
    return [win.algo_list.item(i).text() for i in range(win.algo_list.count())]


def test_empty_home() -> None:
    with fixture_home(with_pack=False):
        from emberdap.gui.main_window import MainWindow

        win = MainWindow()
        try:
            assert win.chip is None
            assert hasattr(win, "btn_load_custom_flm")
            assert hasattr(win, "btn_restore_default_algo")
            assert not win.btn_load_custom_flm.isEnabled()
            assert not win.btn_restore_default_algo.isEnabled()
            assert any("自定义" in t for t in _button_texts(win))
            infos: list[tuple] = []
            with patch.object(
                QMessageBox, "information",
                staticmethod(lambda *a, **k: infos.append(a) or QMessageBox.Ok),
            ), patch.object(
                QFileDialog, "getOpenFileName",
                staticmethod(lambda *a, **k: (_ for _ in ()).throw(
                    AssertionError("file dialog must not open without a chip"))),
            ):
                assert win.load_custom_flm() is False
            assert infos and "先选择芯片" in str(infos[0][-1]), infos
            assert win.algo is None and win.algo_name == ""
        finally:
            win.close()
            app = QApplication.instance()
            if app is not None:
                app.processEvents()


def test_main_flow() -> None:
    from emberdap.flm import FlashAlgo, FlashSector, parse_flm
    from emberdap.firmware import FirmwareImage, Segment
    from emberdap.gui.main_window import MainWindow

    flm_512 = FIXTURE_FLM / "STM32F4xx_512.FLM"
    parsed_512 = parse_flm(flm_512)
    assert parsed_512.start == 0x08000000
    assert parsed_512.size == 0x80000 and parsed_512.page_size == 0x400
    assert len(parsed_512.sectors) == 8

    with fixture_home() as home:
        win = MainWindow()
        try:
            win.show()
            QApplication.instance().processEvents()
            assert win.chip is not None and win.chip.model == "STM32F407xG"
            assert win.algo_name == "STM32F4xx_1024.FLM"

            load_btn = next(
                b for b in win.findChildren(QAbstractButton)
                if "自定义" in b.text() and "FLM" in b.text()
            )
            restore_btn = next(
                b for b in win.findChildren(QAbstractButton)
                if "恢复默认" in b.text()
            )
            assert load_btn is win.btn_load_custom_flm
            assert restore_btn is win.btn_restore_default_algo
            assert load_btn.isEnabled() and restore_btn.isEnabled()
            print("custom flm buttons:", load_btn.text(), "|", restore_btn.text())

            # --- load custom 512 KB FLM through the real file dialog mocking
            dialog_calls: list[tuple] = []

            def fake_open(parent, title, directory, flt, *args, **kwargs):
                dialog_calls.append((title, flt))
                return (str(flm_512), flt)

            with patch.object(QFileDialog, "getOpenFileName", staticmethod(fake_open)):
                load_btn.click()
            QApplication.instance().processEvents()
            assert dialog_calls, "file dialog was not invoked"
            assert "Flash 算法 (*.flm *.FLM)" in dialog_calls[0][1]
            assert "所有文件 (*)" in dialog_calls[0][1]

            assert win.algo_name == "STM32F4xx_512.FLM", win.algo_name
            assert win.algo is not None and win.algo is win._custom_algo
            assert win._custom_algo_path == flm_512
            assert win.algo.page_size == parsed_512.page_size
            assert win.algo.size == parsed_512.size
            assert [(s.start, s.size) for s in win.algo.sectors] == [
                (s.start, s.size) for s in parsed_512.sectors
            ]
            assert win._current_prog is None
            assert win._algo_delta == 0
            assert win.sector_table.rowCount() == 8
            assert win.lbl_flash_start.text() == "起始地址: 0x08000000"
            assert "512 KB" in win.lbl_flash_size.text()
            assert win.lbl_page_size.text() == "编程粒度: 1 KB"
            assert win.lbl_sector_cnt.text() == "扇区数量: 8"
            first_addr = win.sector_table.item(0, 1).text()
            assert first_addr == "08000000", first_addr
            assert win.sector_table.item(0, 1).data(0x0100) == 0x08000000

            # custom entry shown, original Pack entries kept for switching
            texts = _algo_texts(win)
            print("algo list after custom load:", texts)
            assert any(t == "自定义: STM32F4xx_512.FLM" for t in texts), texts
            custom_row = next(
                i for i, t in enumerate(texts) if t == "自定义: STM32F4xx_512.FLM"
            )
            assert win.algo_list.currentRow() == custom_row
            assert "STM32F4xx_1024.FLM" in texts[0]
            item_tip = win.algo_list.item(custom_row).toolTip()
            assert str(flm_512) in item_tip and "0x08000000" in item_tip, item_tip
            assert str(flm_512) in win.algo_list.toolTip()
            assert "自定义" in win.algo_list.toolTip()
            assert win._default_flash_base() == 0x08000000

            # --- firmware range validation follows custom 512 KB size
            fw_ok = FirmwareImage([Segment(0x08000000, bytes(range(256)) * 4)])
            assert win._firmware_range_error(fw_ok, win.algo, win._algo_delta) is None
            fw_bad = FirmwareImage([Segment(0x08080000, b"\x11" * 16)])
            assert win._firmware_range_error(fw_bad, win.algo, win._algo_delta) is not None
            with patch.object(
                QMessageBox, "warning",
                staticmethod(lambda *a, **k: None),
            ):
                captured_none = {}

                def fail_run_task(title, fn, on_ok):
                    captured_none["called"] = True

                orig_run_task = win._run_task
                win._run_task = fail_run_task
                try:
                    win.firmware = fw_bad
                    win.action_program()
                finally:
                    win._run_task = orig_run_task
                assert not captured_none, "out-of-range firmware must not start a task"

            # --- program/verify path uses custom FlashAlgo + delta 0
            win.firmware = fw_ok
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
                 _fake_hardware(win):
                captured = _capture_job(win, win.action_program)
                assert captured["title"] == "烧录"
                logs: list[str] = []
                captured["fn"](logs.append)
                fp = _CaptureProgrammer.instances[-1]
                assert fp.algo is win.algo
                assert fp.rambase == win.chip.rambase
                assert fp.ramsize == win.chip.ramsize
                assert fp.target.resets == 0
                assert fp.erased_sectors and all(
                    s.start >= 0x08000000 and s.start < 0x08080000
                    for s in fp.erased_sectors
                ), fp.erased_sectors
                assert fp.programmed and fp.programmed[0][0] == 0x08000000, fp.programmed
                assert fp.programmed[0][1] == bytes(range(256)) * 4
                assert any("编程完成" in line for line in logs), logs
            win.firmware = None

            # --- erase path uses custom sectors and FlashAlgo
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
                 _fake_hardware(win):
                captured = _capture_job(win, win.action_erase_selected)
                assert captured["title"] == "擦除"
                logs = []
                captured["fn"](logs.append)
                fp = _CaptureProgrammer.instances[-1]
                assert fp.algo is win.algo
                assert fp.erased_single == [s.start for s in parsed_512.sectors], (
                    fp.erased_single
                )
            print("custom erase/program paths OK")

            # --- restore default clears custom and restores Pack default
            restore_btn.click()
            QApplication.instance().processEvents()
            assert win.algo_name == "STM32F4xx_1024.FLM"
            assert win._custom_algo is None and win._custom_algo_path is None
            assert win._current_prog is not None
            assert win._algo_delta == 0
            assert win.sector_table.rowCount() == 12
            texts = _algo_texts(win)
            assert not any(t.startswith("自定义:") for t in texts), texts
            assert win.algo_list.currentRow() == 0

            # --- selecting a Pack list item also clears custom
            assert win.load_custom_flm(flm_512) is True
            assert win.algo is win._custom_algo and win.algo_name == "STM32F4xx_512.FLM"
            pack_row = next(
                i for i, t in enumerate(_algo_texts(win))
                if t.startswith("STM32F4xx_1024.FLM")
            )
            win.algo_list.setCurrentRow(pack_row)
            QApplication.instance().processEvents()
            assert win.algo_name == "STM32F4xx_1024.FLM"
            assert win._custom_algo is None and win._custom_algo_path is None
            assert win.algo is not win._custom_algo
            assert win._custom_algo_path is None
            assert not any(t.startswith("自定义:") for t in _algo_texts(win))

            # --- switch to multi-algo chip, load custom, switch chip clears it
            v_idx = win.vendor_combo.findText("STM32(意法半导体)")
            s_idx = win.series_combo.findText("STM32F4 Series")
            win.vendor_combo.setCurrentIndex(v_idx)
            win.series_combo.setCurrentIndex(s_idx)
            m_idx = win.model_combo.findText("STM32F407MULTI")
            assert m_idx >= 0
            win.model_combo.setCurrentIndex(m_idx)
            QApplication.instance().processEvents()
            assert win.chip.model == "STM32F407MULTI"
            assert win.algo_name == "STM32F4xx_1024.FLM"
            assert win.algo_list.count() == 3
            assert win.load_custom_flm(flm_512) is True
            assert win.algo is win._custom_algo
            assert win._custom_algo_path == flm_512
            assert win.algo_name == "STM32F4xx_512.FLM"
            assert win.algo_list.count() == 4
            assert any(t.startswith("自定义:") for t in _algo_texts(win))
            # Refreshing the algorithm list for the same chip keeps custom state.
            custom_multi = win.algo
            win._load_chip_algorithms()
            assert win._custom_algo is custom_multi
            assert win._custom_algo_path == flm_512
            assert win.algo is custom_multi
            assert win.algo_name == "STM32F4xx_512.FLM"
            assert win.algo_list.count() == 4
            assert _algo_texts(win)[-1] == "自定义: STM32F4xx_512.FLM"
            assert win.algo_list.currentRow() == 3
            # choose the other Pack algorithm directly
            other_row = next(
                i for i, t in enumerate(_algo_texts(win))
                if t.startswith("STM32F4xx_512.FLM  @")
            )
            win.algo_list.setCurrentRow(other_row)
            QApplication.instance().processEvents()
            assert win._custom_algo is None
            assert win.algo_name == "STM32F4xx_512.FLM"
            assert win.algo_list.count() == 3
            assert any(t.startswith("STM32F4xx_1024.FLM") for t in _algo_texts(win))
            # load custom again, then switch model -> custom cleared, default restored
            assert win.load_custom_flm(flm_512) is True
            assert win._custom_algo is not None and win.algo_list.count() == 4
            xg_idx = win.model_combo.findText("STM32F407xG")
            assert xg_idx >= 0
            win.model_combo.setCurrentIndex(xg_idx)
            QApplication.instance().processEvents()
            assert win.chip.model == "STM32F407xG"
            assert win._custom_algo is None and win._custom_algo_path is None
            assert win.algo_name == "STM32F4xx_1024.FLM"
            assert win.algo_list.count() == 2
            assert not any(t.startswith("自定义:") for t in _algo_texts(win))
            print("custom restore/switch OK")

            # --- invalid, canceled and layout-invalid FLMs keep current algorithm
            baseline_algo = win.algo
            baseline_name = win.algo_name
            assert baseline_name == "STM32F4xx_1024.FLM"
            warnings: list[tuple] = []
            with patch.object(
                QMessageBox, "warning",
                staticmethod(lambda *a, **k: warnings.append(a) or QMessageBox.Ok),
            ):
                # canceled dialog leaves everything unchanged
                with patch.object(
                    QFileDialog, "getOpenFileName",
                    staticmethod(lambda *a, **k: ("", "")),
                ):
                    load_btn.click()
                assert not warnings
                assert win.algo_name == baseline_name
                assert win.algo is baseline_algo

                # nonexistent path
                with patch.object(
                    QFileDialog, "getOpenFileName",
                    staticmethod(lambda *a, **k: (str(home / "missing.flm"), "")),
                ):
                    load_btn.click()
                assert warnings and "missing.flm" in str(warnings[-1])
                assert win.algo_name == baseline_name
                assert win.algo is baseline_algo and win._custom_algo is None

                # empty/invalid file (parse failure)
                bad = home / "bad.flm"
                bad.write_bytes(b"not an elf")
                assert win.load_custom_flm(bad) is False
                assert warnings and "bad.flm" in str(warnings[-1])
                assert win.algo_name == baseline_name
                assert win.algo is baseline_algo and win._custom_algo is None

                # load valid custom, then reject invalid one without losing it
                assert win.load_custom_flm(flm_512) is True
                custom_obj = win.algo
                assert win.load_custom_flm(home / "missing.flm") is False
                assert win.algo is custom_obj and win.algo_name == "STM32F4xx_512.FLM"
                assert win._custom_algo is custom_obj

                # RAM layout too small: parse succeeds but FlashProgrammer rejects
                too_big = parse_flm(flm_512)
                too_big.page_size = 0x100000  # 1 MB page buffer > 128 KB RAM
                with patch("emberdap.gui.main_window.parse_flm", return_value=too_big):
                    assert win.load_custom_flm(flm_512) is False
                assert warnings and "RAM" in str(warnings[-1]), warnings[-1]
                assert win.algo is custom_obj
                assert win.algo_name == "STM32F4xx_512.FLM"
                assert win.sector_table.rowCount() == 8
            print("invalid FLM handling OK")

            # --- external QSPI address mapping (DevAddr != chip flashbase)
            shift = 0x90000000 - parsed_512.start
            qspi = FlashAlgo(
                path=parsed_512.path,
                name=parsed_512.name,
                version=parsed_512.version,
                dev_type=parsed_512.dev_type,
                start=0x90000000,
                size=parsed_512.size,
                page_size=parsed_512.page_size,
                empty_value=parsed_512.empty_value,
                prog_timeout_ms=parsed_512.prog_timeout_ms,
                erase_timeout_ms=parsed_512.erase_timeout_ms,
                sectors=[
                    FlashSector(s.start + shift, s.size) for s in parsed_512.sectors
                ],
                symbols=parsed_512.symbols,
                base=parsed_512.base,
                rw_start=parsed_512.rw_start,
                image=parsed_512.image,
            )
            with patch("emberdap.gui.main_window.parse_flm", return_value=qspi):
                assert win.load_custom_flm(flm_512) is True
            assert win.algo is qspi and win._custom_algo is qspi
            assert win._current_prog is None and win._algo_delta == 0
            assert win.lbl_flash_start.text() == "起始地址: 0x90000000"
            assert "512 KB" in win.lbl_flash_size.text()
            assert win.sector_table.rowCount() == 8
            assert win.sector_table.item(0, 1).text() == "90000000"
            assert win.lbl_sector_cnt.text() == "扇区数量: 8"
            assert win._default_flash_base() == 0x90000000
            qspi_fw = FirmwareImage([Segment(0x90000000, b"\x22" * 1024)])
            assert win._firmware_range_error(
                qspi_fw, win.algo, win._algo_delta
            ) is None
            assert win._firmware_range_error(
                fw_ok, win.algo, win._algo_delta
            ) is not None
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
                 _fake_hardware(win):
                captured = _capture_job(win, win.action_erase_selected)
                logs = []
                captured["fn"](logs.append)
                fp = _CaptureProgrammer.instances[-1]
                assert fp.algo is qspi
                assert fp.erased_single == [s.start for s in qspi.sectors], (
                    fp.erased_single
                )
            print("QSPI address mapping OK")
        finally:
            win.close()
            QApplication.instance().processEvents()


def main() -> None:
    global app
    app = QApplication.instance() or QApplication(sys.argv)
    test_empty_home()
    test_main_flow()
    app.quit()
    print("CUSTOM FLM TEST OK")


if __name__ == "__main__":
    main()
