# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Offline regression tests for the DAPLinkUtility rewrite core."""
from __future__ import annotations

import pathlib
import struct
import tempfile
import unittest

from daplink_rewrite.chips import ChipDatabase
from daplink_rewrite.firmware import FirmwareImage, Segment
from daplink_rewrite.flash_runner import FlashProgrammer
from daplink_rewrite.flm import parse_flm
from daplink_rewrite.option_bytes import load_option_config
from daplink_rewrite.option_hw import is_stm32f4_opt_flm, STM32F4_OPTCR_MASK

ROOT = pathlib.Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"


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


class TestChipDatabase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = ChipDatabase(ASSETS)

    def test_stats(self):
        self.assertEqual(self.db.stats(), {"vendors": 93, "series": 658, "models": 7031})

    def test_stm32f407(self):
        chips = self.db.find("STM32F407xG")
        self.assertEqual(len(chips), 1)
        c = chips[0]
        self.assertEqual(c.rambase, 0x20000000)
        self.assertEqual(c.ramsize, 0x20000)
        self.assertEqual(c.uid_addr, 0x1FFF7A10)
        self.assertEqual(c.algoprog[0].algorithm, "STM32F4xx_1024.FLM")
        self.assertEqual(c.algoprog[0].flashbase, 0x08000000)
        self.assertIsNotNone(self.db.flm_path(c.algoprog[0].algorithm))
        self.assertIsNotNone(self.db.obconfig_path(c.obconfig))

    def test_search(self):
        results = self.db.search("STM32G0", 20)
        self.assertTrue(results)
        self.assertTrue(all("STM32G0" in c.model or "STM32G0" in c.series for c in results))


class TestFlashAlgo(unittest.TestCase):
    def test_stm32f4_algo(self):
        algo = parse_flm(ASSETS / "flm" / "STM32F4xx_1024.FLM")
        self.assertEqual(algo.start, 0x08000000)
        self.assertEqual(algo.size, 0x100000)
        self.assertEqual(algo.page_size, 0x400)
        self.assertEqual(len(algo.sectors), 12)
        self.assertEqual([s.size for s in algo.sectors],
                         [0x4000] * 4 + [0x10000] + [0x20000] * 7)
        for name in ("Init", "UnInit", "EraseSector", "ProgramPage", "FlashDevice"):
            self.assertIn(name, algo.symbols)

    def test_opt_algo(self):
        algo = parse_flm(ASSETS / "flm" / "STM32F40xxx_41xxx_OPT.FLM")
        self.assertEqual(algo.start, 0x1FFFC000)
        self.assertEqual(algo.size, 4)
        self.assertEqual(algo.page_size, 4)
        self.assertEqual(len(algo.sectors), 1)

    def test_all_flm_parse(self):
        fails = []
        files = list((ASSETS / "flm").glob("*"))
        for p in files:
            try:
                parse_flm(p)
            except Exception as exc:  # noqa: BLE001
                fails.append((p.name, str(exc)))
        self.assertGreater(len(files), 2000)
        self.assertLess(len(fails), 10, f"too many FLM parse failures: {fails[:5]}")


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
        algo = parse_flm(ASSETS / "flm" / "STM32F4xx_1024.FLM")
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
    def test_compose_decode(self):
        cfg = load_option_config(ASSETS / "json" / "STM32F40xxx_41xxx_OPT.json")
        assert cfg is not None
        self.assertEqual(cfg.address, 0x1FFFC000)
        self.assertEqual(cfg.word_count, 2)
        defaults = cfg.compose([{f.name: f.default for f in ob.fields} for ob in cfg.option_bytes])
        self.assertEqual(defaults, [0xAAEC, 0x0FFF])
        edited = cfg.compose([{"BOR_LEV": 0, "WDG_SW": 1, "nRST_STOP": 1, "nRST_STDBY": 1, "RDP": 0xAA},
                              {"nWPR": 0xFFF}], base_words=defaults)
        self.assertEqual(edited, [0xAAE0, 0x0FFF])
        self.assertEqual(cfg.words_to_bytes(edited), bytes.fromhex("e0aaff0f"))

    def test_stm32f4_optcr_roundtrip(self):
        cfg = load_option_config(ASSETS / "json" / "STM32F40xxx_41xxx_OPT.json")
        assert cfg is not None
        self.assertTrue(is_stm32f4_opt_flm("STM32F40xxx_41xxx_OPT.FLM"))
        self.assertFalse(is_stm32f4_opt_flm("STM32F1xx_OPT.FLM"))
        optcr = 0x0FFFAAED
        words = cfg.bytes_to_words(optcr.to_bytes(4, "little"))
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


class TestFlashLayout(unittest.TestCase):
    def test_layout_fits_and_aligned(self):
        algo = parse_flm(ASSETS / "flm" / "STM32F4xx_1024.FLM")
        fp = FlashProgrammer(DummyTarget(), algo, rambase=0x20000000, ramsize=0x20000)
        self.assertEqual(fp.code_addr % 4, 0)
        self.assertLessEqual(fp.end_used, 0x20020000)
        self.assertLess(fp.code_addr, fp.stub_addr)
        self.assertGreaterEqual(fp.code_addr, fp.buffer_addr + fp.buffer_size)


if __name__ == "__main__":
    unittest.main(verbosity=2)
