# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Regression tests for EmberDAP runtime core (firmware/target/flash/dap/flm)."""
from __future__ import annotations

import io
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from elftools.elf.elffile import ELFFile

from emberdap.dap import CmsisDapProbe, ID, PORT, ProbeError, REG
from emberdap.firmware import FirmwareImage, Segment
from emberdap.flash_runner import FlashAlgoError, FlashProgrammer, OP_ERASE, OP_PROGRAM
from emberdap.flm import FLASH_DEVICE_STRUCT, FlashAlgo, FlashSector, parse_flm
from emberdap.target import CortexMTarget, TargetError

ROOT = Path(__file__).resolve().parents[1]


class TestPageChunks(unittest.TestCase):
    def test_same_page_disjoint_segments_merge_once(self):
        img = FirmwareImage([
            Segment(0x08000010, b"\x11\x22"),
            Segment(0x08000080, b"\x33\x44\x55"),
        ])
        chunks = img.page_chunks(0x100)
        self.assertEqual([a for a, _ in chunks], [0x08000000])
        expected = bytearray(b"\xff" * 0x100)
        expected[0x10:0x12] = b"\x11\x22"
        expected[0x80:0x83] = b"\x33\x44\x55"
        self.assertEqual(chunks[0][1], bytes(expected))

    def test_segment_spanning_pages(self):
        data = bytes(range(0x20))
        img = FirmwareImage([Segment(0x080000F0, data)])
        chunks = img.page_chunks(0x100)
        self.assertEqual([a for a, _ in chunks], [0x08000000, 0x08000100])
        self.assertEqual(len(chunks[0][1]), 0x100)
        self.assertEqual(len(chunks[1][1]), 0x100)
        self.assertEqual(chunks[0][1][:0xF0], b"\xff" * 0xF0)
        self.assertEqual(chunks[0][1][0xF0:], data[:0x10])
        self.assertEqual(chunks[1][1][:0x10], data[0x10:])
        self.assertEqual(chunks[1][1][0x10:], b"\xff" * 0xF0)

    def test_overlap_and_adjacent_segments_are_merged(self):
        img = FirmwareImage([
            Segment(0x08000000, bytes(range(8))),
            Segment(0x08000002, b"\xAA\xBB"),
        ])
        self.assertEqual(len(img.segments), 1)
        self.assertEqual(img.segments[0].data, b"\x00\x01\xAA\xBB\x04\x05\x06\x07")
        page = img.page_chunks(0x10)[0][1]
        self.assertEqual(page[:8], b"\x00\x01\xAA\xBB\x04\x05\x06\x07")
        self.assertEqual(page[8:], b"\xff" * 8)

        adjacent = FirmwareImage([
            Segment(0x08000000, b"\x01" * 8),
            Segment(0x08000008, b"\x02" * 4),
        ])
        self.assertEqual(len(adjacent.segments), 1)
        self.assertEqual(adjacent.to_bytes(0x08000000, 12), b"\x01" * 8 + b"\x02" * 4)
        adjacent_page = adjacent.page_chunks(0x10)[0][1]
        self.assertEqual(adjacent_page[:12], b"\x01" * 8 + b"\x02" * 4)
        self.assertEqual(adjacent_page[12:], b"\xff" * 4)

    def test_unnormalized_overlap_last_writer_wins(self):
        img = FirmwareImage()
        img.segments = [
            Segment(0x08000000, b"\x01" * 8),
            Segment(0x08000002, b"\x02" * 2),
        ]
        page = img.page_chunks(0x10)[0][1]
        self.assertEqual(page[:2], b"\x01\x01")
        self.assertEqual(page[2:4], b"\x02\x02")
        self.assertEqual(page[4:8], b"\x01" * 4)
        self.assertEqual(page[8:], b"\xff" * 8)

    def test_multipage_merge_gap_and_tail_padding(self):
        img = FirmwareImage([
            Segment(0x08000000, b"\x10" * 0x150),
            Segment(0x08000080, b"\x20" * 0x10),
            Segment(0x080001F0, b"\x30" * 0x20),
        ])
        chunks = img.page_chunks(0x100)
        self.assertEqual(
            [a for a, _ in chunks],
            [0x08000000, 0x08000100, 0x08000200],
        )
        self.assertEqual(len({a for a, _ in chunks}), 3)
        p0 = bytearray(b"\x10" * 0x100)
        p0[0x80:0x90] = b"\x20" * 0x10
        p1 = bytearray(b"\xff" * 0x100)
        p1[:0x50] = b"\x10" * 0x50
        p1[0xF0:] = b"\x30" * 0x10
        p2 = bytearray(b"\xff" * 0x100)
        p2[:0x10] = b"\x30" * 0x10
        self.assertEqual([c[1] for c in chunks], [bytes(p0), bytes(p1), bytes(p2)])
        self.assertTrue(all(len(c[1]) == 0x100 for c in chunks))

    def test_empty_and_invalid_inputs(self):
        self.assertEqual(FirmwareImage().page_chunks(0x100), [])
        self.assertEqual(
            FirmwareImage([Segment(0x08000000, b"")]).page_chunks(0x100), []
        )
        with self.assertRaises(ValueError):
            FirmwareImage([Segment(0x08000000, b"\x00")]).page_chunks(0)
        with self.assertRaises(ValueError):
            FirmwareImage([Segment(0x08000000, b"\x00")]).page_chunks(-16)
        with self.assertRaises(ValueError):
            FirmwareImage([Segment(-4, b"\x00")]).page_chunks(0x100)


class _FakeMemProbe:
    def __init__(self, base: int = 0x20000000, size: int = 0x100):
        self.base = base
        self.mem = bytearray(b"\xA5" * size)
        self.block_writes: list[tuple[int, list[int]]] = []
        self.word_reads: list[int] = []
        self.read_error: Exception | None = None
        self.ap_inits = 0
        self.reconnects = 0
        self.last_write16: tuple[int, int] | None = None

    def _offset(self, addr: int, length: int) -> int:
        off = addr - self.base
        if off < 0 or off + length > len(self.mem):
            raise AssertionError(f"fake memory access out of range: 0x{addr:08X}")
        return off

    def init_mem_ap(self, apsel: int = 0) -> None:
        self.ap_inits += 1

    def mem_read32(self, addr: int, apsel: int = 0) -> int:
        self.word_reads.append(addr)
        if self.read_error is not None:
            raise self.read_error
        off = self._offset(addr, 4)
        return int.from_bytes(self.mem[off:off + 4], "little")

    def mem_read_block32(self, addr: int, count: int, apsel: int = 0) -> list[int]:
        return [self.mem_read32(addr + 4 * i) for i in range(count)]

    def mem_write32(self, addr: int, value: int, apsel: int = 0) -> None:
        off = self._offset(addr, 4)
        self.mem[off:off + 4] = (value & 0xFFFFFFFF).to_bytes(4, "little")

    def mem_write16(self, addr: int, value: int, apsel: int = 0) -> None:
        self.last_write16 = (addr, value)

    def mem_write_block32(self, addr: int, values, apsel: int = 0) -> None:
        vals = list(values)
        self.block_writes.append((addr, vals))
        off = self._offset(addr, 4 * len(vals))
        for i, value in enumerate(vals):
            self.mem[off + 4 * i:off + 4 * i + 4] = (
                value & 0xFFFFFFFF
            ).to_bytes(4, "little")

    def reconnect(self) -> None:
        self.reconnects += 1


class _NoReconnectProbe(_FakeMemProbe):
    reconnect = None


class TestTargetMemory(unittest.TestCase):
    def setUp(self):
        self.probe = _FakeMemProbe()
        self.target = CortexMTarget(self.probe)
        self.base = self.probe.base

    def test_aligned_full_word_write_uses_fast_path(self):
        data = b"\x01\x02\x03\x04\x05\x06\x07\x08"
        addr = self.base + 0x10
        self.target.write_memory_block8(addr, data)
        self.assertEqual(
            self.probe.block_writes,
            [(addr, [0x04030201, 0x08070605])],
        )
        self.assertEqual(self.probe.word_reads, [])
        self.assertEqual(self.probe.mem[0x08:0x10], b"\xA5" * 8)
        self.assertEqual(self.probe.mem[0x10:0x18], data)
        self.assertEqual(self.probe.mem[0x18:0x20], b"\xA5" * 8)
        self.assertEqual(self.probe.ap_inits, 1)
        self.target.write_memory_block8(addr, data)
        self.assertEqual(self.probe.ap_inits, 1)

    def test_unaligned_write_preserves_adjacent_bytes(self):
        addr = self.base + 0x12
        data = b"\x11\x22\x33\x44\x55"
        self.target.write_memory_block8(addr, data)
        self.assertEqual(self.probe.word_reads, [self.base + 0x10, self.base + 0x14])
        self.assertEqual(len(self.probe.block_writes), 1)
        write_addr, words = self.probe.block_writes[0]
        self.assertEqual(write_addr, self.base + 0x10)
        self.assertEqual(len(words), 2)
        self.assertEqual(self.probe.mem[0x0F], 0xA5)
        self.assertEqual(self.probe.mem[0x10:0x12], b"\xA5" * 2)
        self.assertEqual(self.probe.mem[0x12:0x17], data)
        self.assertEqual(self.probe.mem[0x17], 0xA5)
        self.assertEqual(self.probe.mem[0x18:0x1A], b"\xA5" * 2)

    def test_unaligned_single_word_write_preserves_neighbors(self):
        addr = self.base + 0x22
        self.target.write_memory_block8(addr, b"\x77")
        self.assertEqual(self.probe.word_reads, [self.base + 0x20])
        self.assertEqual(self.probe.block_writes[0][0], self.base + 0x20)
        self.assertEqual(self.probe.mem[0x20:0x22], b"\xA5" * 2)
        self.assertEqual(self.probe.mem[0x22], 0x77)
        self.assertEqual(self.probe.mem[0x23:0x24], b"\xA5")

    def test_aligned_addr_non_multiple_length_preserves_tail(self):
        addr = self.base + 0x30
        self.target.write_memory_block8(addr, b"\x01\x02\x03")
        self.assertEqual(self.probe.word_reads, [addr])
        self.assertEqual(self.probe.mem[0x30:0x33], b"\x01\x02\x03")
        self.assertEqual(self.probe.mem[0x33], 0xA5)
        self.assertEqual(self.probe.mem[0x34], 0xA5)

    def test_unaligned_addr_ending_word_aligned_preserves_prefix(self):
        addr = self.base + 0x43
        self.target.write_memory_block8(addr, b"\x99")
        self.assertEqual(self.probe.word_reads, [self.base + 0x40])
        self.assertEqual(self.probe.mem[0x40:0x43], b"\xA5" * 3)
        self.assertEqual(self.probe.mem[0x43], 0x99)
        self.assertEqual(self.probe.mem[0x44], 0xA5)

    def test_rmw_read_failure_raises_without_writing(self):
        self.probe.read_error = RuntimeError("read denied")
        with self.assertRaises(TargetError) as cm:
            self.target.write_memory_block8(self.base + 0x12, b"\x01\x02")
        self.assertIsInstance(cm.exception.__cause__, RuntimeError)
        self.assertIn("read denied", str(cm.exception))
        self.assertEqual(self.probe.block_writes, [])
        self.assertEqual(bytes(self.probe.mem), b"\xA5" * len(self.probe.mem))

    def test_empty_and_negative_writes(self):
        self.target.write_memory_block8(self.base, b"")
        self.assertEqual(self.probe.block_writes, [])
        self.assertEqual(self.probe.word_reads, [])
        with self.assertRaises(ValueError):
            self.target.write_memory_block8(-4, b"\x00")
        self.assertEqual(self.probe.block_writes, [])

    def test_read_block8_uid_write16_and_reconnect(self):
        self.probe.mem[:] = bytes(range(0x100))
        self.assertEqual(self.target.read_memory_block8(self.base + 1, 3), b"\x01\x02\x03")
        self.assertEqual(self.target.read_memory_block8(self.base, 0), b"")
        uid = self.target.read_uid(self.base + 0x12, 5)
        self.assertEqual(uid, bytes(range(0x12, 0x17)))
        self.target.write_memory16(self.base + 2, 0x12345)
        self.assertEqual(self.probe.last_write16, (self.base + 2, 0x2345))
        self.assertEqual(self.probe.ap_inits, 1)
        self.target.reconnect()
        self.assertEqual(self.probe.reconnects, 1)
        self.target.read_memory(self.base)
        self.assertEqual(self.probe.ap_inits, 2)

    def test_reconnect_without_probe_support_raises(self):
        target = CortexMTarget(_NoReconnectProbe())
        with self.assertRaises(TargetError):
            target.reconnect()


class _FakeAlgoTarget:
    FLASH_BASE = 0x08000000
    SECTOR_SIZE = 0x1000

    def __init__(self, algo: FlashAlgo):
        self.algo = algo
        self.flash = bytearray(b"\xFF" * (len(algo.sectors) * self.SECTOR_SIZE))
        self.ram: dict[int, int] = {}
        self.code_addr: int | None = None
        self.regs = {
            "r0": 0, "r1": 0, "r2": 0, "r3": 0, "r9": 0,
            "sp": 0, "lr": 0, "pc": 0, "xpsr": 0, "cfbp": 0,
        }
        self.ccr = 0x00070200
        self.reset_count = 0
        self.erased: list[int] = []
        self.program_calls = 0
        self.uninit_calls = 0
        self.uninit_fail = False
        self.uninit_rc = 0
        self.read_ccr_error: Exception | None = None
        self.restore_core_reg_error = False
        self._run_finished = False

    def reset(self) -> None:
        self.reset_count += 1

    def read_memory(self, addr: int) -> int:
        if addr == 0xE000ED14:
            if self.read_ccr_error is not None:
                raise self.read_ccr_error
            return self.ccr
        return 0

    def write_memory(self, addr: int, value: int) -> None:
        if addr == 0xE000ED14:
            self.ccr = int(value) & 0xFFFFFFFF

    def halt(self) -> None:
        self._run_finished = False

    def is_halted(self) -> bool:
        return True

    def wait_halted(self, timeout: float = 0.0) -> int:
        return 0x01000001

    def read_core_reg(self, name: str) -> int:
        return self.regs.get(name, 0)

    def write_core_reg(self, name: str, value: int) -> None:
        if self.restore_core_reg_error and self._run_finished:
            raise RuntimeError("simulated restore failure")
        self.regs[name] = int(value) & 0xFFFFFFFF

    def write_core_regs(self, values: dict[str, int]) -> None:
        for name, value in values.items():
            self.regs[name] = int(value) & 0xFFFFFFFF

    def _write_flash(self, addr: int, data: bytes) -> None:
        off = addr - self.FLASH_BASE
        if off < 0 or off + len(data) > len(self.flash):
            raise RuntimeError(f"fake flash write out of range: 0x{addr:08X}")
        self.flash[off:off + len(data)] = data

    def resume(self) -> None:
        pc = self.regs.get("pc", 0) & ~1
        if self.code_addr is None:
            raise RuntimeError("algorithm code address unknown")
        offset = pc - self.code_addr
        fn = next((n for n, v in self.algo.symbols.items() if v == offset), "")
        self._run_finished = True
        if fn == "Init":
            self.regs["r0"] = 0
        elif fn == "UnInit":
            self.uninit_calls += 1
            if self.uninit_fail:
                raise RuntimeError("simulated UnInit failure")
            self.regs["r0"] = self.uninit_rc
        elif fn == "EraseSector":
            addr = self.regs["r0"]
            off = addr - self.FLASH_BASE
            if off < 0 or off + self.SECTOR_SIZE > len(self.flash):
                raise RuntimeError(f"fake sector erase out of range: 0x{addr:08X}")
            self.flash[off:off + self.SECTOR_SIZE] = b"\xFF" * self.SECTOR_SIZE
            self.erased.append(addr)
            self.regs["r0"] = 0
        elif fn == "ProgramPage":
            self.program_calls += 1
            addr = self.regs["r0"]
            length = self.regs["r1"]
            buf = self.regs["r2"]
            self._write_flash(addr, self.read_memory_block8(buf, length))
            self.regs["r0"] = 0
        else:
            raise RuntimeError(f"unknown fake algorithm function offset 0x{offset:X}")

    def write_memory_block8(self, addr: int, data: bytes) -> None:
        if data == self.algo.image:
            self.code_addr = addr
        for i, b in enumerate(data):
            self.ram[addr + i] = b

    def read_memory_block8(self, addr: int, length: int) -> bytes:
        if self.FLASH_BASE <= addr and addr + length <= self.FLASH_BASE + len(self.flash):
            off = addr - self.FLASH_BASE
            return bytes(self.flash[off:off + length])
        return bytes(self.ram.get(addr + i, 0xFF) for i in range(length))


def _fake_algo(page_size: int = 0x100) -> FlashAlgo:
    return FlashAlgo(
        path=Path("fake.FLM"),
        name="fake",
        version=0x0100,
        dev_type=1,
        start=_FakeAlgoTarget.FLASH_BASE,
        size=0x2000,
        page_size=page_size,
        empty_value=0xFF,
        prog_timeout_ms=100,
        erase_timeout_ms=100,
        sectors=[
            FlashSector(_FakeAlgoTarget.FLASH_BASE, 0x1000),
            FlashSector(_FakeAlgoTarget.FLASH_BASE + 0x1000, 0x1000),
        ],
        symbols={
            "Init": 0x100, "UnInit": 0x110, "EraseSector": 0x120,
            "EraseChip": 0x130, "ProgramPage": 0x140,
        },
        base=0,
        rw_start=0,
        image=b"\x00" * 64,
    )


class TestFlashProgrammerRuntime(unittest.TestCase):
    def _make(self, **kwargs):
        algo = _fake_algo()
        target = _FakeAlgoTarget(algo)
        reconnects: list[int] = []
        logs: list[str] = []
        options = {
            "rambase": 0x20000000,
            "ramsize": 0x20000,
            "retries": 2,
            "reconnect": lambda: reconnects.append(1),
            "log": logs.append,
            "retry_delay": 0.0,
        }
        options.update(kwargs)
        fp = FlashProgrammer(target, algo, **options)
        return fp, target, reconnects, logs

    def _chunks(self, count: int = 4):
        chunks = []
        expected = bytearray()
        for page in range(count):
            data = bytes(((page * 31 + i) & 0xFF) for i in range(0x100))
            chunks.append((_FakeAlgoTarget.FLASH_BASE + page * 0x100, data))
            expected.extend(data)
        return chunks, bytes(expected)

    def test_program_pages_normal_path(self):
        fp, target, reconnects, logs = self._make()
        chunks, expected = self._chunks()
        fp.program_pages(chunks)
        self.assertEqual(bytes(target.flash[:len(expected)]), expected)
        self.assertEqual(target.program_calls, 4)
        self.assertEqual(target.uninit_calls, 1)
        self.assertEqual(reconnects, [])
        self.assertEqual(target.ccr & 0x70000, 0)
        self.assertTrue(fp.verify_page(chunks[0][0], chunks[0][1]))

    def test_program_pages_raises_when_uninit_fails_after_all_pages(self):
        fp, target, reconnects, logs = self._make()
        chunks, expected = self._chunks()
        target.uninit_fail = True
        with self.assertRaises(RuntimeError) as cm:
            fp.program_pages(chunks)
        self.assertIn("UnInit", str(cm.exception))
        self.assertEqual(target.program_calls, 4)
        self.assertEqual(bytes(target.flash[:len(expected)]), expected)
        self.assertEqual(len(reconnects), 1)
        self.assertTrue(any("UnInit/收尾失败" in line for line in logs))

    def test_program_pages_raises_when_uninit_returns_error(self):
        fp, target, reconnects, logs = self._make()
        chunks, expected = self._chunks()
        target.uninit_rc = 5
        with self.assertRaises(FlashAlgoError) as cm:
            fp.program_pages(chunks)
        self.assertIn("UnInit failed: 0x00000005", str(cm.exception))
        self.assertEqual(bytes(target.flash[:len(expected)]), expected)
        self.assertEqual(target.program_calls, 4)
        self.assertTrue(any("UnInit/收尾失败" in line for line in logs))

    def test_erase_sectors_normal_and_empty(self):
        fp, target, reconnects, logs = self._make()
        fp.erase_sectors([])
        self.assertEqual(target.erased, [])
        sectors = [
            FlashSector(target.FLASH_BASE, 0x1000),
            FlashSector(target.FLASH_BASE + 0x1000, 0x1000),
        ]
        fp.erase_sectors(sectors)
        self.assertEqual(target.erased, [target.FLASH_BASE, target.FLASH_BASE + 0x1000])
        self.assertEqual(reconnects, [])
        self.assertEqual(target.uninit_calls, 1)

    def test_erase_sectors_raises_when_uninit_fails_after_all_sectors(self):
        fp, target, reconnects, logs = self._make()
        target.uninit_fail = True
        sectors = [
            FlashSector(target.FLASH_BASE, 0x1000),
            FlashSector(target.FLASH_BASE + 0x1000, 0x1000),
        ]
        with self.assertRaises(RuntimeError) as cm:
            fp.erase_sectors(sectors)
        self.assertIn("UnInit", str(cm.exception))
        self.assertEqual(target.erased, [target.FLASH_BASE, target.FLASH_BASE + 0x1000])
        self.assertEqual(len(reconnects), 1)
        self.assertTrue(any("UnInit/收尾失败" in line for line in logs))

    def test_prepare_cache_disable_warning_and_normal_clear(self):
        fp, target, reconnects, logs = self._make()
        fp.prepare()
        self.assertEqual(target.ccr, 0x00000200)
        self.assertEqual(target.code_addr, fp.code_addr)
        fp2, target2, _, logs2 = self._make()
        target2.read_ccr_error = RuntimeError("simulated CCR read failure")
        fp2.prepare()
        self.assertTrue(fp2._prepared)
        self.assertEqual(target2.code_addr, fp2.code_addr)
        self.assertTrue(any("SCB->CCR" in line and "警告" in line for line in logs2))

    def test_call_restore_failure_is_logged(self):
        fp, target, _, logs = self._make()
        fp.prepare()
        target.restore_core_reg_error = True
        fp.init(OP_PROGRAM)
        self.assertTrue(any("恢复 CFBP/XPSR 失败" in line for line in logs))

    def test_recover_checks_capability_before_clearing_state(self):
        fp, target, _, _ = self._make(reconnect=None)
        fp._prepared = True
        self.assertFalse(fp._can_reconnect())
        self.assertFalse(fp._recover())
        self.assertTrue(fp._prepared)

        calls: list[str] = []
        fp.reconnect = lambda: calls.append("injected")
        self.assertTrue(fp._recover())
        self.assertEqual(calls, ["injected"])
        self.assertFalse(fp._prepared)

        class TargetReconnect:
            def reconnect(self):
                calls.append("target")

        fp_target = FlashProgrammer(
            TargetReconnect(), _fake_algo(), retries=0, reconnect=None,
            retry_delay=0.0,
        )
        self.assertTrue(fp_target._can_reconnect())
        self.assertTrue(fp_target._recover())
        self.assertEqual(calls, ["injected", "target"])

        class ProbeReconnect:
            def reconnect(self):
                calls.append("probe")

        fp_probe = FlashProgrammer(
            SimpleNamespace(probe=ProbeReconnect()), _fake_algo(), retries=0,
            reconnect=None, retry_delay=0.0,
        )
        self.assertTrue(fp_probe._can_reconnect())
        self.assertTrue(fp_probe._recover())
        self.assertEqual(calls, ["injected", "target", "probe"])


class TestFlmValidation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = ROOT / "tests" / "fixtures" / "flm" / "STM32F4xx_1024.FLM"
        cls.asset = fixture
        cls.raw = cls.asset.read_bytes()
        with cls.asset.open("rb") as fh:
            elf = ELFFile(fh)
            dev = next(s for s in elf.iter_sections() if s.name == "DevDscr")
            symtab = elf.get_section_by_name(".symtab")
            symbols = list(symtab.iter_symbols())
            sym_values = {sym.name: int(sym["st_value"]) for sym in symbols}
            cls.dev_off = int(dev["sh_offset"]) + (
                sym_values["FlashDevice"] - int(dev["sh_addr"])
            )
            cls.symtab_off = int(symtab["sh_offset"])
            cls.sym_ent = int(symtab["sh_entsize"])
            cls.init_idx = next(i for i, s in enumerate(symbols) if s.name == "Init")
            cls.sector_off = struct.calcsize(FLASH_DEVICE_STRUCT)
            cls.off_start = struct.calcsize("<H128sH")
            cls.off_size = cls.off_start + 4
            cls.off_page = cls.off_start + 8

    def _assert_bad(self, patches, fragment=None):
        buf = bytearray(self.raw)
        for offset, blob in patches:
            buf[offset:offset + len(blob)] = blob
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "bad.FLM"
            path.write_bytes(bytes(buf))
            with self.assertRaises(ValueError) as cm:
                parse_flm(path)
        if fragment is not None:
            self.assertIn(fragment, str(cm.exception).lower())

    def test_asset_parses_normally(self):
        algo = parse_flm(self.asset)
        self.assertEqual(algo.page_size, 0x400)
        self.assertEqual(algo.size, 0x100000)
        self.assertEqual(len(algo.sectors), 12)
        self.assertEqual(algo.sector_size_at(0x08000000), 0x4000)
        self.assertIsInstance(algo.extra, dict)

    def test_rejects_zero_page_size_and_size(self):
        self._assert_bad(
            [(self.dev_off + self.off_page, struct.pack("<I", 0))], "page size"
        )
        self._assert_bad(
            [(self.dev_off + self.off_size, struct.pack("<I", 0))], "flash size"
        )

    def test_rejects_invalid_sector_entries(self):
        sector_entry = self.dev_off + self.sector_off
        self._assert_bad(
            [(sector_entry, struct.pack("<I", 0))], "zero-sized"
        )
        self._assert_bad(
            [(sector_entry + 4, struct.pack("<I", 0x200000))], "outside flash region"
        )

    def test_rejects_invalid_and_missing_symbols(self):
        init_entry = self.symtab_off + self.init_idx * self.sym_ent
        self._assert_bad(
            [(init_entry + 4, struct.pack("<I", 0))], "invalid symbol"
        )
        self._assert_bad(
            [(init_entry, struct.pack("<I", 0))], "missing symbols"
        )

    def test_rejects_invalid_elf(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "bad.FLM"
            path.write_bytes(b"not an elf file")
            with self.assertRaises(ValueError) as cm:
                parse_flm(path)
            self.assertIn("invalid flm elf", str(cm.exception).lower())
            path.write_bytes(self.raw[:64])
            with self.assertRaises(ValueError):
                parse_flm(path)


class _FakeDapDevice:
    def __init__(self, uid: str, *, fail_disconnect: bool = False,
                 fail_close: bool = False, fail_identify: bool = False):
        self.uid = uid
        self.open_calls = 0
        self.close_calls = 0
        self.disconnect_calls = 0
        self.connect_calls: list[object] = []
        self.clock: int | None = None
        self.regs: dict[object, int] = {}
        self.swj: list[tuple[int, int]] = []
        self.fail_disconnect = fail_disconnect
        self.fail_close = fail_close
        self.fail_identify = fail_identify

    def get_unique_id(self) -> str:
        return self.uid

    def open(self) -> None:
        self.open_calls += 1

    def close(self) -> None:
        self.close_calls += 1
        if self.fail_close:
            raise RuntimeError("simulated close failure")

    def disconnect(self) -> None:
        self.disconnect_calls += 1
        if self.fail_disconnect:
            raise RuntimeError("simulated disconnect failure")

    def set_clock(self, hz: int) -> None:
        self.clock = int(hz)

    def connect(self, port) -> None:
        self.connect_calls.append(port)

    def swj_sequence(self, count: int, bits: int) -> None:
        self.swj.append((count, bits))

    def write_reg(self, reg, value: int) -> None:
        self.regs[reg] = int(value)

    def read_reg(self, reg) -> int:
        if reg == REG.DP_0x4:
            return 0xA0000000
        if reg == REG.DP_0x0:
            return 0x12345678
        return self.regs.get(reg, 0)

    def identify(self, item):
        if self.fail_identify:
            raise RuntimeError("identify unsupported")
        values = {
            ID.VENDOR: "Ember",
            ID.PRODUCT: "DAP",
            ID.PRODUCT_FW_VERSION: "1.0",
            ID.CMSIS_DAP_PROTOCOL_VERSION: "2",
            ID.CAPABILITIES: 1,
            ID.MAX_PACKET_COUNT: 8,
            ID.MAX_PACKET_SIZE: 64,
        }
        return values.get(item)


class TestDapProbe(unittest.TestCase):
    def test_reconnect_missing_uid_raises_without_fallback(self):
        probe = CmsisDapProbe(_FakeDapDevice("UID-A"))
        probe._open = True
        probe._connected_port = "swd"
        wrong = _FakeDapDevice("UID-B")
        with patch.object(
            CmsisDapProbe, "list_devices", return_value=[wrong]
        ) as list_mock, patch("emberdap.dap.time.sleep"):
            with self.assertRaises(ProbeError) as cm:
                probe.reconnect(attempts=2)
        self.assertIn("UID-A", str(cm.exception))
        self.assertIn("not found", str(cm.exception))
        self.assertEqual(list_mock.call_count, 2)
        self.assertEqual(wrong.open_calls, 0)
        self.assertEqual(wrong.connect_calls, [])
        self.assertEqual(probe._unique_id, "UID-A")
        self.assertFalse(probe._open)

    def test_reconnect_no_uid_uses_first_device(self):
        dev1 = _FakeDapDevice("UID-1")
        dev2 = _FakeDapDevice("UID-2")
        probe = CmsisDapProbe(_FakeDapDevice("OLD"))
        probe._unique_id = ""
        probe._port_name = "jtag"
        probe._clock_hz = 2_000_000
        with patch.object(CmsisDapProbe, "list_devices", return_value=[dev1, dev2]):
            probe.reconnect(attempts=1)
        self.assertIs(probe._dev, dev1)
        self.assertEqual(dev1.connect_calls, [PORT.JTAG])
        self.assertEqual(dev1.clock, 2_000_000)
        self.assertEqual(probe._port_name, "jtag")
        self.assertEqual(probe._connected_port, "jtag")
        self.assertEqual(probe._clock_hz, 2_000_000)
        self.assertEqual(probe._unique_id, "UID-1")
        self.assertEqual(dev2.open_calls, 0)

    def test_reconnect_selects_matching_uid_and_restores_swd(self):
        other = _FakeDapDevice("UID-B")
        match = _FakeDapDevice("UID-A")
        probe = CmsisDapProbe(_FakeDapDevice("UID-A"))
        probe._open = True
        probe._connected_port = "swd"
        probe._port_name = "swd"
        probe._clock_hz = 750_000
        with patch.object(
            CmsisDapProbe, "list_devices", return_value=[other, match]
        ), patch("emberdap.dap.time.sleep"):
            probe.reconnect(attempts=1)
        self.assertIs(probe._dev, match)
        self.assertEqual(other.open_calls, 0)
        self.assertEqual(match.connect_calls[-1], PORT.SWD)
        self.assertEqual(match.clock, 750_000)
        self.assertEqual(probe._port_name, "swd")
        self.assertEqual(probe._connected_port, "swd")
        self.assertEqual(probe._clock_hz, 750_000)
        self.assertEqual(probe._unique_id, "UID-A")

    def test_close_is_safe_idempotent_and_context_manager(self):
        dev = _FakeDapDevice("UID-C", fail_disconnect=True, fail_close=True)
        probe = CmsisDapProbe(dev)
        probe._open = True
        probe._connected_port = "swd"
        probe.close()
        self.assertFalse(probe._open)
        self.assertIsNone(probe._connected_port)
        self.assertEqual(dev.disconnect_calls, 1)
        self.assertEqual(dev.close_calls, 1)
        probe.close()
        self.assertEqual(dev.close_calls, 1)

        ctx_dev = _FakeDapDevice("UID-D")
        ctx_probe = CmsisDapProbe(ctx_dev)
        with ctx_probe as entered:
            self.assertIs(entered, ctx_probe)
            self.assertTrue(ctx_probe._open)
            ctx_probe.open()
        self.assertEqual(ctx_dev.open_calls, 1)
        self.assertEqual(ctx_dev.close_calls, 1)
        self.assertFalse(ctx_probe._open)

    def test_open_first_and_info_api(self):
        dev1 = _FakeDapDevice("UID-1")
        dev2 = _FakeDapDevice("UID-2")
        with patch.object(CmsisDapProbe, "list_devices", return_value=[dev1, dev2]):
            probe = CmsisDapProbe.open_first("UID-2")
        try:
            self.assertIs(probe._dev, dev2)
            self.assertEqual(dev1.open_calls, 0)
            self.assertEqual(dev2.open_calls, 1)
            info = probe.info()
            self.assertEqual(info.unique_id, "UID-2")
            self.assertEqual(info.vendor, "Ember")
            self.assertEqual(info.product, "DAP")
            self.assertEqual(info.capabilities, 1)
        finally:
            probe.close()
        dev2.fail_identify = True
        info2 = CmsisDapProbe(dev2).info()
        self.assertIsNone(info2.vendor)
        self.assertIsNone(info2.max_packet_size)
        self.assertEqual(info2.unique_id, "UID-2")


if __name__ == "__main__":
    unittest.main(verbosity=2)
