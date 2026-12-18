# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline regression tests for the EmberDAP core (fixture packs and profiles)."""
from __future__ import annotations

import io
import pathlib
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

TESTS_DIR = pathlib.Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from support_fixtures import (  # noqa: E402
    FIXTURE_FLM,
    FIXTURE_PROFILES,
    ROOT,
    ensure_src_on_path,
    fixture_home,
)

ensure_src_on_path()

from emberdap.firmware import FirmwareImage, Segment  # noqa: E402
from emberdap.flash_runner import FlashProgrammer  # noqa: E402
from emberdap.flm import FlashAlgo, FlashSector, parse_flm  # noqa: E402
from emberdap.option_bytes import load_option_config  # noqa: E402
from emberdap.option_hw import (  # noqa: E402
    STM32F4_OPTCR_MASK,
    is_stm32f4_opt_flm,
    stm32f4_bytes_to_words,
    stm32f4_words_to_bytes,
)

STM32F4_1024_FLM = FIXTURE_FLM / "STM32F4xx_1024.FLM"
STM32F4_OPT_FLM = FIXTURE_FLM / "STM32F40xxx_41xxx_OPT.FLM"
STM32F4_512_FLM = FIXTURE_FLM / "STM32F4xx_512.FLM"
STM32F4_PROFILE = (
    FIXTURE_PROFILES / "STMicroelectronics" / "STM32F4"
    / "stm32f4_STM32F40xxx_41xxx_OPT.json"
)


class DummyTarget:
    pass


def make_elf32(path: pathlib.Path, segments: list[tuple[int, bytes]], machine: int = 40) -> None:
    """Build a tiny valid ELF32 executable with PT_LOAD segments for tests."""
    ehsize, phentsize = 52, 32
    phnum = len(segments)
    phoff = ehsize
    dataoff = phoff + phentsize * phnum
    ident = b"\x7fELF" + bytes([1, 1, 1, 0]) + b"\x00" * 8
    entry = segments[0][0] if segments else 0
    header = struct.pack(
        "<16sHHIIIIIHHHHHH", ident, 2, machine, 1, entry, phoff, 0, 0x05000000,
        ehsize, phentsize, phnum, 0, 0, 0,
    )
    phdrs = bytearray()
    payload = bytearray()
    off = dataoff
    for addr, data in segments:
        phdrs += struct.pack(
            "<IIIIIIII", 1, off, addr, addr, len(data), len(data) + 0x100, 7, 4
        )
        payload += data
        off += len(data)
    path.write_bytes(bytes(header) + bytes(phdrs) + bytes(payload))


def make_elf32_with_sections(
    path: pathlib.Path,
    segment_addr: int,
    segment_bytes: bytes,
    sections: list[tuple[int, int, int, bytes]],  # (file_offset, sh_addr, size, data)
) -> None:
    """Build a minimal ELF32 with one PT_LOAD and section headers for mapping tests."""
    ehsize, phentsize, shentsize = 52, 32, 40
    phoff = ehsize
    dataoff = phoff + phentsize
    shoff = dataoff + len(segment_bytes)
    ident = b"\x7fELF" + bytes([1, 1, 1, 0]) + b"\x00" * 8
    header = struct.pack(
        "<16sHHIIIIIHHHHHH", ident, 2, 40, 1, segment_addr, phoff, shoff, 0x05000000,
        ehsize, phentsize, 1, shentsize, len(sections) + 1, 0,
    )
    phdr = struct.pack(
        "<IIIIIIII", 1, dataoff, segment_addr, segment_addr, len(segment_bytes),
        len(segment_bytes) + 0x100, 7, 4,
    )
    payload = bytearray(segment_bytes)
    for rel_off, sh_addr, size, data in sections:
        payload[rel_off:rel_off + len(data)] = data
    shdrs = bytearray(40)  # null section
    for rel_off, sh_addr, size, data in sections:
        shdrs += struct.pack(
            "<IIIIIIIIII", 0, 1, 0x6, sh_addr, dataoff + rel_off, size, 0, 0, 4, 0
        )
    path.write_bytes(bytes(header) + phdr + bytes(payload) + bytes(shdrs))


class TestPackCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._home_ctx = fixture_home(isolate_qsettings=False, prefix="emberdap-core-")
        cls.home = cls._home_ctx.__enter__()
        from emberdap.support.pack_manager import SupportPackManager

        cls.db = SupportPackManager().database()

    @classmethod
    def tearDownClass(cls):
        cls._home_ctx.__exit__(None, None, None)

    def test_pack_stats_and_devices(self):
        self.assertEqual(self.db.stats(), {"vendors": 1, "series": 1, "models": 3})
        models = {c.model for c in self.db.devices()}
        self.assertEqual(models, {"STM32F407xG", "STM32F407ZG", "STM32F407MULTI"})
        self.assertEqual(self.db.registry.errors, [])

    def test_stm32f407(self):
        chips = self.db.find("STM32F407ZG")
        self.assertEqual(len(chips), 1)
        c = chips[0]
        self.assertEqual(c.vendor, "STM32(意法半导体)")
        self.assertEqual(c.series, "STM32F4 Series")
        self.assertEqual(c.family, "STM32F407")
        self.assertEqual(c.rambase, 0x20000000)
        self.assertEqual(c.ramsize, 0x20000)
        self.assertEqual(c.uid_addr, 0x1FFF7A10)
        self.assertEqual(c.uid_size, 12)
        self.assertEqual(c.algoprog[0].algorithm, "STM32F4xx_1024.FLM")
        self.assertEqual(c.algoprog[0].flashbase, 0x08000000)
        self.assertEqual(c.algoprog[0].flashsize, 0x100000)
        self.assertEqual(c.algooptb, "STM32F40xxx_41xxx_OPT.FLM")
        self.assertEqual(c.adapter_id, "stm32f4")
        self.assertEqual(c.profile_id, "stm32f4_STM32F40xxx_41xxx_OPT")
        self.assertEqual(c.obconfig, "stm32f4_STM32F40xxx_41xxx_OPT")
        flm = self.db.flm_path(c.algoprog[0].algorithm)
        self.assertIsNotNone(flm)
        self.assertTrue(flm.is_file())
        opt_flm = self.db.flm_path(c.algooptb)
        self.assertIsNotNone(opt_flm)
        self.assertTrue(opt_flm.is_file())
        prof_path = self.db.obconfig_path(c.obconfig)
        self.assertIsNotNone(prof_path)
        self.assertEqual(prof_path.name, "stm32f4_STM32F40xxx_41xxx_OPT.json")
        profile = self.db.option_profile(c)
        self.assertIsNotNone(profile)
        self.assertEqual(profile.id, c.profile_id)
        adapter = self.db.option_adapter(c)
        self.assertIsNotNone(adapter)
        self.assertEqual(adapter.adapter_id, "stm32f4")
        caps = self.db.capabilities(c)
        self.assertTrue(caps.flash)
        self.assertTrue(caps.option_bytes)
        self.assertTrue(caps.uid)
        self.assertTrue(caps.profile)
        self.assertEqual(caps.adapter, "stm32f4")

    def test_wildcard_model_and_search(self):
        chips = self.db.find("STM32F407xG")
        self.assertEqual(len(chips), 1)
        for q in ("F407ZG", "STM32F407ZG", "F407VG", "STM32F407xG", "f407zg"):
            results = self.db.search_models(q, limit=10)
            self.assertTrue(any(c.model == "STM32F407xG" for c in results), q)
        results = self.db.search("STM32F4", 20)
        self.assertTrue(results)
        self.assertTrue(all("STM32F4" in c.model or "STM32F4" in c.series for c in results))
        self.assertEqual(self.db.search("NOMATCH", 20), [])

    def test_multi_algo_device(self):
        chips = self.db.find("STM32F407MULTI")
        self.assertEqual(len(chips), 1)
        c = chips[0]
        self.assertEqual([a.algorithm for a in c.algoprog],
                         ["STM32F4xx_1024.FLM", "STM32F4xx_512.FLM"])
        for algo in c.algoprog:
            path = self.db.flm_path(algo.algorithm)
            self.assertIsNotNone(path)
            self.assertTrue(path.is_file())

    def test_empty_home_has_no_devices(self):
        with fixture_home(with_pack=False, isolate_qsettings=False) as _empty:
            from emberdap.support.pack_manager import SupportPackManager

            db = SupportPackManager().database()
            self.assertEqual(db.stats(), {"vendors": 0, "series": 0, "models": 0})
            self.assertEqual(db.devices(), [])
            self.assertIsNone(db.flm_path("STM32F4xx_1024.FLM"))


class TestFlashAlgo(unittest.TestCase):
    def test_stm32f4_algo(self):
        algo = parse_flm(STM32F4_1024_FLM)
        self.assertEqual(algo.start, 0x08000000)
        self.assertEqual(algo.size, 0x100000)
        self.assertEqual(algo.page_size, 0x400)
        self.assertEqual(len(algo.sectors), 12)
        self.assertEqual([s.size for s in algo.sectors],
                         [0x4000] * 4 + [0x10000] + [0x20000] * 7)
        for name in ("Init", "UnInit", "EraseSector", "ProgramPage", "FlashDevice"):
            self.assertIn(name, algo.symbols)

    def test_opt_algo(self):
        algo = parse_flm(STM32F4_OPT_FLM)
        self.assertEqual(algo.start, 0x1FFFC000)
        self.assertEqual(algo.size, 4)
        self.assertEqual(algo.page_size, 4)
        self.assertEqual(len(algo.sectors), 1)

    def test_fixture_flms_parse(self):
        files = sorted(FIXTURE_FLM.glob("*.FLM"))
        self.assertEqual(len(files), 3, files)
        fails = []
        for p in files:
            try:
                parse_flm(p)
            except Exception as exc:  # noqa: BLE001
                fails.append((p.name, str(exc)))
        self.assertEqual(fails, [])


class TestFirmware(unittest.TestCase):
    def test_merge_overlap_preserves_tail(self):
        a = FirmwareImage([Segment(0x08000000, b"\x00\x01\x02\x03\x04\x05\x06\x07")])
        b = FirmwareImage([Segment(0x08000002, b"\xAA\xBB")])
        m = a.merge(b)
        self.assertEqual(m.to_bytes(0x08000000, 8),
                         b"\x00\x01\xAA\xBB\x04\x05\x06\x07")

    def test_hex_bin_roundtrip(self):
        img = FirmwareImage([Segment(0x08000000, bytes(range(16))),
                             Segment(0x08000100, b"\x55\xAA" * 8)])
        with tempfile.TemporaryDirectory() as td:
            hp = pathlib.Path(td) / "a.hex"
            bp = pathlib.Path(td) / "a.bin"
            img.save_hex(hp)
            img.save_bin(bp)
            again = FirmwareImage.from_hex(hp)
            self.assertEqual(again.to_bytes(0x08000000, 0x110), img.to_bytes(0x08000000, 0x110))
            self.assertEqual(bp.read_bytes(), img.to_bytes(0x08000000, 0x110))

    def test_page_chunks_and_sectors(self):
        algo = parse_flm(STM32F4_1024_FLM)
        img = FirmwareImage([Segment(0x08000100, b"\xAA" * 0x800)])
        chunks = img.page_chunks(algo.page_size)
        self.assertEqual(len(chunks), 3)
        self.assertEqual([c[0] for c in chunks], [0x08000000, 0x08000400, 0x08000800])
        needed = img.sectors_needed(algo.sectors)
        self.assertEqual([s.start for s in needed], [0x08000000])

    def test_elf_and_axf_loading(self):
        with tempfile.TemporaryDirectory() as td:
            for ext in (".elf", ".axf", ".ELF", ".AXF"):
                p = pathlib.Path(td) / f"app{ext}"
                make_elf32(p, [
                    (0x08000000, bytes(range(16))),
                    (0x08000100, b"\xAA\x55" * 4),
                ])
                img = FirmwareImage.load(p)
                self.assertEqual([(s.address, len(s.data)) for s in img.segments],
                                 [(0x08000000, 16), (0x08000100, 8)])
                self.assertEqual(img.to_bytes(0x08000000, 0x110)[:16], bytes(range(16)))
                self.assertEqual(img.to_bytes(0x08000000, 0x110)[0x100:0x108], b"\xAA\x55" * 4)
                # p_memsz > p_filesz must not be loaded as zero-filled data
                self.assertTrue(all(s.data for s in img.segments))
            bad = pathlib.Path(td) / "x86.elf"
            make_elf32(bad, [(0x08000000, b"\x00" * 8)], machine=3)
            with self.assertRaises(ValueError):
                FirmwareImage.from_elf(bad)

    def test_elf_sections_skip_padding_and_keep_appended_data(self):
        with tempfile.TemporaryDirectory() as td:
            # 8 bytes code + 4 bytes alignment padding + appended .data load image
            p = pathlib.Path(td) / "padded.elf"
            seg = b"\x11" * 8 + b"\x00" * 4 + b"\x22" * 8
            make_elf32_with_sections(
                p, 0x08000000, seg,
                [(0, 0x08000000, 8, b"\x11" * 8),
                 (12, 0x0800000C, 8, b"\x22" * 8)],
            )
            img = FirmwareImage.from_elf(p)
            self.assertEqual([(s.address, s.data) for s in img.segments],
                             [(0x08000000, b"\x11" * 8), (0x0800000C, b"\x22" * 8)])

            # Keil-style: .data VMA is RAM, but its file bytes are appended in
            # the Flash PT_LOAD at p_paddr + file offset delta.
            k = pathlib.Path(td) / "keil.axf"
            seg2 = b"\x33" * 8 + b"\x44" * 8
            make_elf32_with_sections(
                k, 0x08000000, seg2,
                [(0, 0x08000000, 8, b"\x33" * 8),
                 (8, 0x20000000, 8, b"\x44" * 8)],
            )
            img2 = FirmwareImage.from_elf(k)
            self.assertEqual([(s.address, s.data) for s in img2.segments],
                             [(0x08000000, b"\x33" * 8 + b"\x44" * 8)])


class TestOptionBytes(unittest.TestCase):
    def test_canonical_profile_model(self):
        cfg = load_option_config(STM32F4_PROFILE)
        assert cfg is not None
        self.assertEqual(cfg.schema_version, 2)
        self.assertEqual(cfg.id, "stm32f4_STM32F40xxx_41xxx_OPT")
        self.assertEqual(cfg.address, 0x1FFFC000)
        self.assertEqual(cfg.word_count, 2)
        self.assertEqual(cfg.uid_address, 0x1FFF7A10)
        self.assertEqual(cfg.uid_length_bytes, 12)
        self.assertEqual(cfg.adapter_id, "stm32f4")
        ob0 = cfg.option_bytes[0]
        self.assertEqual(ob0.description, "读保护和用户字节配置")
        self.assertEqual(ob0.width_bits, 16)
        self.assertFalse(ob0.stores_complement)
        fields = {f.name: f for f in ob0.fields}
        self.assertEqual(fields["RDP"].type, "enum")
        self.assertEqual(fields["RDP"].bit_range, [15, 8])
        self.assertEqual(fields["RDP"].width, 8)
        self.assertTrue(fields["RDP"].choices)
        self.assertEqual(fields["BOR_LEV"].type, "enum")
        self.assertEqual(fields["WDG_SW"].type, "bool")

    def test_compose_decode(self):
        cfg = load_option_config(STM32F4_PROFILE)
        assert cfg is not None
        self.assertEqual(cfg.address, 0x1FFFC000)
        self.assertEqual(cfg.word_count, 2)
        defaults = cfg.compose([{f.name: f.default for f in ob.fields}
                                for ob in cfg.option_bytes])
        self.assertEqual(defaults, [0xAAEC, 0x0FFF])
        edited = cfg.compose([
            {"BOR_LEV": 0, "WDG_SW": 1, "nRST_STOP": 1, "nRST_STDBY": 1, "RDP": 0xAA},
            {"nWPR": 0xFFF},
        ], base_words=defaults)
        self.assertEqual(edited, [0xAAE0, 0x0FFF])
        self.assertEqual(stm32f4_words_to_bytes(edited), bytes.fromhex("e0aaff0f"))
        self.assertEqual(stm32f4_bytes_to_words(bytes.fromhex("e0aaff0f"), 2), edited)

    def test_stm32f4_optcr_roundtrip(self):
        cfg = load_option_config(STM32F4_PROFILE)
        assert cfg is not None
        self.assertTrue(is_stm32f4_opt_flm("STM32F40xxx_41xxx_OPT.FLM"))
        self.assertFalse(is_stm32f4_opt_flm("STM32F1xx_OPT.FLM"))
        optcr = 0x0FFFAAED
        words = stm32f4_bytes_to_words(optcr.to_bytes(4, "little"), cfg.word_count)
        self.assertEqual(words, [0xAAED, 0x0FFF])
        decoded = cfg.decode(words)
        self.assertEqual(decoded[0]["RDP"], 0xAA)
        self.assertEqual(decoded[0]["BOR_LEV"], 3)
        self.assertEqual(decoded[0]["WDG_SW"], 1)
        self.assertEqual(decoded[0]["nRST_STOP"], 1)
        self.assertEqual(decoded[1]["nWPR"], 0xFFF)
        toggled = [dict(decoded[0]), dict(decoded[1])]
        toggled[0]["nRST_STOP"] = 0
        t_words = cfg.compose(toggled, base_words=words)
        self.assertEqual(t_words, [0xAAAD, 0x0FFF])
        # FLM ProgramPage masks with 0xCFFFFFFC before adding OPTSTRT(2)
        combined = (t_words[1] << 16) | t_words[0]
        self.assertEqual(combined & STM32F4_OPTCR_MASK, 0x0FFFAAAC)
        packed = stm32f4_words_to_bytes(t_words)
        self.assertEqual(packed, bytes.fromhex("adaaff0f"))
        self.assertEqual(stm32f4_bytes_to_words(packed, 2), t_words)


class TestFlashLayout(unittest.TestCase):
    def test_layout_fits_and_aligned(self):
        algo = parse_flm(STM32F4_1024_FLM)
        fp = FlashProgrammer(DummyTarget(), algo, rambase=0x20000000, ramsize=0x20000)
        self.assertEqual(fp.code_addr % 4, 0)
        self.assertLessEqual(fp.end_used, 0x20020000)
        self.assertLess(fp.code_addr, fp.stub_addr)
        self.assertGreaterEqual(fp.code_addr, fp.buffer_addr + fp.buffer_size)


class _FakeFlashTarget:
    FLASH_BASE = 0x08000000

    def __init__(self, algo: FlashAlgo):
        self.algo = algo
        self.flash = bytearray(b"\xFF" * (len(algo.sectors) * 0x1000))
        self.ram: dict[int, int] = {}
        self.code_addr: int | None = None
        self.regs = {
            "r0": 0, "r1": 0, "r2": 0, "r3": 0, "r9": 0,
            "sp": 0, "lr": 0, "pc": 0, "xpsr": 0, "cfbp": 0,
        }
        self.ccr = 0x00070200
        self.reset_count = 0
        self.erased: list[int] = []
        self.erase_chip_count = 0
        self.program_calls = 0
        self.fail_erase_chip_remaining = 0
        self.fail_erase_sector_on_call: int | None = None
        self.fail_program_call: int | None = None
        self._erase_call_no = 0
        self._program_call_no = 0

    def reset(self):
        self.reset_count += 1

    def read_memory(self, addr: int) -> int:
        if addr == 0xE000ED14:
            return self.ccr
        return 0

    def write_memory(self, addr: int, value: int) -> None:
        if addr == 0xE000ED14:
            self.ccr = int(value) & 0xFFFFFFFF

    def halt(self):
        pass

    def is_halted(self):
        return True

    def wait_halted(self, timeout=0.0):
        return 0x01000001

    def read_core_reg(self, name: str):
        return self.regs.get(name, 0)

    def write_core_reg(self, name: str, value: int):
        self.regs[name] = int(value) & 0xFFFFFFFF

    def write_core_regs(self, values: dict[str, int]):
        for name, value in values.items():
            self.regs[name] = int(value) & 0xFFFFFFFF

    def _write_flash(self, addr: int, data: bytes):
        off = addr - self.FLASH_BASE
        if off < 0 or off + len(data) > len(self.flash):
            raise RuntimeError(f"fake flash write out of range: 0x{addr:08X}")
        self.flash[off:off + len(data)] = data

    def resume(self):
        pc = self.regs.get("pc", 0) & ~1
        if self.code_addr is None:
            raise RuntimeError("algorithm code address unknown")
        offset = pc - self.code_addr
        fn = next((n for n, v in self.algo.symbols.items() if v == offset), "")
        if fn in ("Init", "UnInit"):
            self.regs["r0"] = 0
        elif fn == "EraseChip":
            self.erase_chip_count += 1
            if self.fail_erase_chip_remaining > 0:
                self.fail_erase_chip_remaining -= 1
                raise RuntimeError("simulated EraseChip transfer error")
            self.flash[:] = b"\xFF" * len(self.flash)
            self.regs["r0"] = 0
        elif fn == "EraseSector":
            self._erase_call_no += 1
            if self.fail_erase_sector_on_call == self._erase_call_no:
                self.fail_erase_sector_on_call = None
                raise RuntimeError("simulated EraseSector transfer error")
            addr = self.regs["r0"]
            off = addr - self.FLASH_BASE
            if off < 0 or off + 0x1000 > len(self.flash):
                raise RuntimeError(f"fake sector erase out of range: 0x{addr:08X}")
            self.flash[off:off + 0x1000] = b"\xFF" * 0x1000
            self.erased.append(addr)
            self.regs["r0"] = 0
        elif fn == "ProgramPage":
            self.program_calls += 1
            self._program_call_no += 1
            addr = self.regs["r0"]
            length = self.regs["r1"]
            buf = self.regs["r2"]
            data = self.read_memory_block8(buf, length)
            if self.fail_program_call == self._program_call_no:
                self.fail_program_call = None
                if length > 4:
                    self._write_flash(addr, data[:4])
                raise RuntimeError("simulated ProgramPage transfer error")
            self._write_flash(addr, data)
            self.regs["r0"] = 0
        else:
            raise RuntimeError(f"unknown fake algorithm function offset 0x{offset:X}")

    def write_memory_block8(self, addr: int, data: bytes):
        if data == self.algo.image:
            self.code_addr = addr
        for i, b in enumerate(data):
            self.ram[addr + i] = b

    def read_memory_block8(self, addr: int, length: int) -> bytes:
        if self.FLASH_BASE <= addr and addr + length <= self.FLASH_BASE + len(self.flash):
            off = addr - self.FLASH_BASE
            return bytes(self.flash[off:off + length])
        return bytes(self.ram.get(addr + i, 0xFF) for i in range(length))


class TestFlashProgrammerRetry(unittest.TestCase):
    def _algo_and_target(self):
        algo = FlashAlgo(
            path=pathlib.Path("fake.FLM"),
            name="fake",
            version=0x0100,
            dev_type=1,
            start=_FakeFlashTarget.FLASH_BASE,
            size=0x2000,
            page_size=0x100,
            empty_value=0xFF,
            prog_timeout_ms=100,
            erase_timeout_ms=100,
            sectors=[
                FlashSector(_FakeFlashTarget.FLASH_BASE, 0x1000),
                FlashSector(_FakeFlashTarget.FLASH_BASE + 0x1000, 0x1000),
            ],
            symbols={
                "Init": 0x100, "UnInit": 0x110, "EraseChip": 0x120,
                "EraseSector": 0x130, "ProgramPage": 0x140,
            },
            base=0,
            rw_start=0,
            image=b"\x00" * 64,
        )
        target = _FakeFlashTarget(algo)
        reconnects = []
        logs = []
        fp = FlashProgrammer(
            target, algo, rambase=0x20000000, ramsize=0x20000,
            retries=2, reconnect=lambda: reconnects.append(1),
            log=logs.append, retry_delay=0.0,
        )
        return fp, target, reconnects, logs

    def test_erase_chip_reconnects_and_retries(self):
        fp, target, reconnects, logs = self._algo_and_target()
        target.fail_erase_chip_remaining = 1
        fp.erase_chip()
        self.assertEqual(len(reconnects), 1)
        self.assertEqual(target.erase_chip_count, 2)
        self.assertTrue(all(b == 0xFF for b in target.flash))
        self.assertEqual(target.ccr & 0x70000, 0)
        self.assertTrue(any("自动重连" in line for line in logs))

    def test_erase_sectors_resumes_after_reconnect(self):
        fp, target, reconnects, logs = self._algo_and_target()
        target.fail_erase_sector_on_call = 2
        sectors = [
            FlashSector(target.FLASH_BASE, 0x1000),
            FlashSector(target.FLASH_BASE + 0x1000, 0x1000),
        ]
        fp.erase_sectors(sectors)
        self.assertEqual(len(reconnects), 1)
        self.assertEqual(target.erased, [target.FLASH_BASE, target.FLASH_BASE + 0x1000])
        self.assertTrue(any("自动重连" in line for line in logs))

    def test_program_pages_reconnects_erases_sector_and_replays(self):
        fp, target, reconnects, logs = self._algo_and_target()
        chunks = []
        expected = bytearray()
        for page in range(32):
            data = bytes(((page * 17 + i) & 0xFF) for i in range(0x100))
            chunks.append((target.FLASH_BASE + page * 0x100, data))
            expected.extend(data)
        # Fail while programming page 17 (inside the second sector) after a
        # partial page write, forcing sector erase + replay from page 16.
        target.fail_program_call = 18
        fp.program_pages(chunks)
        self.assertEqual(len(reconnects), 1)
        self.assertEqual(bytes(target.flash), bytes(expected))
        self.assertEqual(target.erased, [target.FLASH_BASE + 0x1000])
        self.assertEqual(target.program_calls, 34)
        self.assertTrue(any("擦除扇区" in line and "重试" in line for line in logs))

    def test_verify_page_retries_read_after_reconnect(self):
        fp, target, reconnects, logs = self._algo_and_target()
        target.flash[0:4] = b"\x12\x34\x56\x78"
        original = target.read_memory_block8
        calls = []

        def flaky_read(addr, length):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("simulated read transfer error")
            return original(addr, length)

        target.read_memory_block8 = flaky_read
        self.assertTrue(fp.verify_page(target.FLASH_BASE, b"\x12\x34\x56\x78"))
        self.assertEqual(len(reconnects), 1)
        self.assertTrue(any("校验读取" in line for line in logs))


class TestCli(unittest.TestCase):
    def _run(self, argv):
        from emberdap.__main__ import main

        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_cli_with_fixture_pack(self):
        with fixture_home(isolate_qsettings=False, prefix="emberdap-cli-"):
            rc, out, err = self._run(["stats"])
            self.assertEqual(rc, 0, err)
            self.assertIn("'models': 3", out)
            rc, out, err = self._run(["info", "STM32F407ZG"])
            self.assertEqual(rc, 0, err)
            self.assertIn("STM32F407ZG", out)
            self.assertIn("STM32F4xx_1024.FLM -> ok", out)
            self.assertIn("STM32F40xxx_41xxx_OPT.FLM -> ok", out)
            rc, out, err = self._run(["algorithms"])
            self.assertEqual(rc, 0, err)
            self.assertIn("STM32F4xx_1024.FLM", out)
            self.assertIn("STM32F4xx_512.FLM", out)
            self.assertIn("STM32F40xxx_41xxx_OPT.FLM", out)
            rc, out, err = self._run(["flm", "STM32F4xx_512.FLM"])
            self.assertEqual(rc, 0, err)
            self.assertIn("sector", out)
            rc, out, err = self._run(["chips", "F407"])
            self.assertEqual(rc, 0, err)
            self.assertIn("STM32F407xG", out)
            rc, out, err = self._run(["vendors"])
            self.assertEqual(rc, 0, err)
            self.assertIn("STM32", out)

    def test_cli_without_packs_gives_clear_message(self):
        with fixture_home(with_pack=False, isolate_qsettings=False, prefix="emberdap-cli-empty-"):
            for argv in (["stats"], ["info", "STM32F407ZG"], ["algorithms"],
                         ["flm", "x.FLM"]):
                rc, out, err = self._run(argv)
                self.assertEqual(rc, 1, argv)
                self.assertIn("未加载任何 CMSIS-Pack 支持包", err, argv)
                self.assertNotIn("Traceback", err)
            with patch("emberdap.dap.CmsisDapProbe.list_devices",
                       staticmethod(lambda: [])):
                rc, out, err = self._run(["probes"])
            self.assertEqual(rc, 0, err)
            self.assertIn("no CMSIS-DAP probe found", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
