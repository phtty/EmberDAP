# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Unit tests for the modular support-pack subsystem and option adapters."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from emberdap.chips import ChipInfo, AlgoProgram
from emberdap.option_bytes import load_option_config
from emberdap.support.adapters import (
    At32F455OptionAdapter,
    Gd32H7OptionAdapter,
    GenericMemoryOptionAdapter,
    GenericRegisterOptionAdapter,
    Stm32F4OptionAdapter,
    Stm32H7OptionAdapter,
)
from emberdap.support.adapters.generic import SafeExprError, _SafeExprEvaluator
from emberdap.support.bootstrap import build_container
from emberdap.support.cmsis_pack import CmsisPackLoader
from emberdap.support.chip_catalog import PackChipDatabase
from emberdap.support.container import Container
from emberdap.support.interfaces import (
    LoadedPack,
    OptionByteAdapter,
    SupportPackLoader,
)
from emberdap.support.plugins import load_adapter_plugins
from emberdap.support.registry import SupportRegistry


def _demo_chip(vendor="TestVendor", family="TESTFAM", series="TEST Series",
               model="TESTCHIP1", **extra) -> ChipInfo:
    return ChipInfo(
        vendor=vendor, series=series, model=model,
        rambase=0x20000000, ramsize=0x4000,
        algooptb=extra.pop("algooptb", ""), obconfig=extra.pop("obconfig", ""),
        algoprog=extra.pop("algoprog", (AlgoProgram("test.FLM", 0x08000000, 0x10000),)),
        ap=0, uid_addr=0, uid_size=0, builtin=False,
        extra={"flash_ranges": [(0x08000000, 0x08010000)]},
        family=family, source_pack=extra.pop("source_pack", ""),
        adapter_id=extra.pop("adapter_id", ""),
        profile_id=extra.pop("profile_id", ""),
    )


class FakeLoader:
    def __init__(self, devices, algorithms=None):
        self._devices = list(devices)
        self._algos = algorithms or {}

    def can_load(self, source: Path) -> bool:
        return source.suffix == ".pack"

    def load(self, source: Path, cache_dir: Path) -> LoadedPack:
        return LoadedPack(
            name="FakePack", vendor="TestVendor", version="1.0.0",
            path=source, devices=tuple(self._devices),
            algorithms=dict(self._algos),
        )


def _make_minimal_pack(tmp: Path) -> Path:
    pdsc = """<?xml version="1.0" encoding="UTF-8"?>
<package schemaVersion="1.4" xmlns:xs="http://www.w3.org/2001/XMLSchema-instance">
  <vendor>TestVendor</vendor><name>TestPack</name>
  <description>Minimal test pack</description><url>https://example.invalid</url>
  <releases><release version="1.0.0">initial</release></releases>
  <devices>
    <family Dfamily="TestFamily" Dvendor="TestVendor:1">
      <device Dname="-TESTCHIP1">
        <memory name="Flash" access="rx" start="0x08000000" size="0x10000" default="1" startup="1"/>
        <memory name="RAM" access="rwx" start="0x20000000" size="0x4000" default="1"/>
        <algorithm name="Flash/test.FLM" start="0x08000000" size="0x10000" default="1"/>
        <algorithm name="Flash/test_OPT.FLM" start="0x1FFFC000" size="0x4" default="0"/>
      </device>
    </family>
  </devices>
</package>
"""
    pack = tmp / "TestVendor.TestPack.1.0.0.pack"
    with zipfile.ZipFile(pack, "w") as z:
        z.writestr("TestVendor.TestPack.pdsc", pdsc)
        z.writestr("Flash/test.FLM", b"FAKE-FLM-MAIN")
        z.writestr("Flash/test_OPT.FLM", b"FAKE-FLM-OPT")
    return pack


class SupportCoreTests(unittest.TestCase):
    def test_container_collections_and_singletons(self):
        c = Container()
        c.register("svc", instance="hello")
        self.assertEqual(c.resolve("svc"), "hello")
        c = build_container()
        adapters = c.resolve_all(OptionByteAdapter)
        self.assertEqual({a.adapter_id for a in adapters},
                         {"stm32f4", "stm32h7", "at32f455", "gd32h7",
                          "memory_mapped", "register_sequence"})
        self.assertEqual(len(c.resolve_all(SupportPackLoader)), 1)

    def test_plugin_loader_registers_adapter_and_reports_errors(self):
        with tempfile.TemporaryDirectory() as td:
            plugin_dir = Path(td) / "plugins"
            plugin_dir.mkdir()
            (plugin_dir / "good.py").write_text(
                "from emberdap.support.interfaces import OptionByteAdapter, OptionByteResult\n"
                "class PlugAdapter:\n"
                "    adapter_id = 'plug'\n"
                "    display_name = 'Plug'\n"
                "    def supports(self, chip, profile):\n"
                "        return profile.adapter_id == self.adapter_id\n"
                "    def read(self, target, chip, profile):\n"
                "        return OptionByteResult([])\n"
                "    def write(self, target, chip, profile, words, *, flm_path=None, reset_after=True):\n"
                "        return OptionByteResult(words)\n"
                "    def read_source(self, chip, profile):\n"
                "        return 'plug'\n"
                "def register(container):\n"
                "    container.register_collection_item(OptionByteAdapter, PlugAdapter())\n",
                encoding="utf-8",
            )
            (plugin_dir / "bad.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
            container = build_container(load_plugins=False)
            errors = load_adapter_plugins(container, plugin_dir)
            self.assertEqual(len(errors), 1)
            self.assertIn("bad.py", errors[0])
            ids = {a.adapter_id for a in container.resolve_all(OptionByteAdapter)}
            self.assertIn("plug", ids)
            self.assertIn("register_sequence", ids)

    def test_registry_matches_profiles_and_injects_adapter(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prof_dir = tmp / "profiles"
            prof_dir.mkdir()
            (prof_dir / "test.json").write_text(json.dumps({
                "adapter": "fake",
                "match": {"vendors": ["TestVendor"], "families": ["TESTFAM"]},
                "uid": {"addr": "0x1000", "size": 4}, "ap": 2,
                "option_bytes": [{
                    "name": "OB0", "size": 32,
                    "fields": [{"name": "VAL", "type": "edit", "bits": [7, 0], "default": "0x12"}],
                }],
            }), encoding="utf-8")

            class FakeAdapter:
                adapter_id = "fake"
                display_name = "Fake"

                def supports(self, chip, profile):
                    return profile.adapter_id == self.adapter_id

                def read(self, target, chip, profile):
                    from emberdap.support.interfaces import OptionByteResult
                    return OptionByteResult([0])

                def write(self, target, chip, profile, words, *, flm_path=None, reset_after=True):
                    from emberdap.support.interfaces import OptionByteResult
                    return OptionByteResult(words)

                def read_source(self, chip, profile):
                    return "fake"

            c = Container()
            c.register_collection_item(SupportPackLoader, FakeLoader([_demo_chip()]))
            c.register_collection_item(OptionByteAdapter, FakeAdapter())
            reg = SupportRegistry.from_directories(
                c.resolve_all(SupportPackLoader), c.resolve_all(OptionByteAdapter),
                [prof_dir], [], tmp / "cache",
            )
            reg.load_pack(tmp / "x.pack")
            db = PackChipDatabase(reg)
            self.assertEqual(db.stats()["models"], 1)
            chip = db.find("TESTCHIP1")[0]
            self.assertEqual(chip.adapter_id, "fake")
            self.assertEqual(chip.uid_addr, 0x1000)
            self.assertEqual(chip.ap, 2)
            self.assertIsNotNone(db.option_profile(chip))
            self.assertIsInstance(db.option_adapter(chip), FakeAdapter)

    def test_minimal_profile_without_adapter_enables_basic_flash(self):
        """Pack + matching Profile (no adapter / no option bytes) is enough
        to admit a chip for basic flash/erase/verify operations."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prof_dir = tmp / "profiles"
            prof_dir.mkdir()
            (prof_dir / "newfam.json").write_text(json.dumps({
                "id": "newfam_basic",
                "match": {"vendors": ["TestVendor"], "families": ["TESTFAM"]},
                "uid": {"addr": "0x1FFF0000", "size": 12},
                "ap": 0,
            }), encoding="utf-8")
            c = Container()
            c.register_collection_item(SupportPackLoader, FakeLoader([_demo_chip()]))
            reg = SupportRegistry.from_directories(
                c.resolve_all(SupportPackLoader), c.resolve_all(OptionByteAdapter),
                [prof_dir], [], tmp / "cache",
            )
            reg.load_pack(tmp / "x.pack")
            db = PackChipDatabase(reg)
            chips = db.find("TESTCHIP1")
            self.assertEqual(len(chips), 1)
            chip = chips[0]
            self.assertEqual(chip.profile_id, "newfam_basic")
            self.assertEqual(chip.adapter_id, "")
            self.assertEqual(chip.uid_addr, 0x1FFF0000)
            self.assertEqual(chip.uid_size, 12)
            self.assertIsNotNone(db.option_profile(chip))
            self.assertIsNone(db.option_adapter(chip))
            caps = db.capabilities(chip)
            self.assertTrue(caps.flash)
            self.assertTrue(caps.profile)
            self.assertTrue(caps.uid)
            self.assertFalse(caps.option_bytes)
            self.assertEqual(caps.adapter, "")
            # Basic FLM resolution still works without any code changes.
            self.assertEqual(chip.algoprog[0].algorithm, "test.FLM")

    def test_profile_with_unregistered_adapter_keeps_basic_support(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prof_dir = tmp / "profiles"
            prof_dir.mkdir()
            (prof_dir / "newfam_ob.json").write_text(json.dumps({
                "id": "newfam_ob",
                "adapter": "not_registered_yet",
                "match": {"vendors": ["TestVendor"], "families": ["TESTFAM"]},
                "option_bytes": [{
                    "name": "OPT", "size": 8,
                    "fields": [{"name": "X", "type": "edit", "bits": [7, 0], "default": "0"}],
                }],
            }), encoding="utf-8")
            c = Container()
            c.register_collection_item(SupportPackLoader, FakeLoader([_demo_chip()]))
            reg = SupportRegistry.from_directories(
                c.resolve_all(SupportPackLoader), c.resolve_all(OptionByteAdapter),
                [prof_dir], [], tmp / "cache",
            )
            reg.load_pack(tmp / "x.pack")
            chip = PackChipDatabase(reg).find("TESTCHIP1")[0]
            self.assertEqual(chip.adapter_id, "")
            self.assertEqual(chip.profile_id, "newfam_ob")
            caps = PackChipDatabase(reg).capabilities(chip)
            self.assertFalse(caps.option_bytes)
            self.assertTrue(caps.flash)

    def test_profile_matches_without_adapter_and_runtime_registration(self):
        prof = load_option_config(ROOT / "profiles" / "gd32h7" / "gd32h7_opt.json")
        self.assertIsNotNone(prof)
        prof.adapter_id = ""
        chip = _demo_chip("GigaDevice(兆易创新)", "GD32H737", "GD32H7xx Series", "GD32H737VG")
        self.assertTrue(prof.matches(chip))
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            reg = SupportRegistry([FakeLoader([chip])], [], [], tmp / "cache")
            reg.load_pack(tmp / "x.pack")
            self.assertEqual(reg.devices(), [])
            reg.register_profile(prof)
            chips = reg.devices()
            self.assertEqual(len(chips), 1)
            self.assertEqual(chips[0].adapter_id, "")

            class DummyAdapter:
                adapter_id = "dummy"
                display_name = "Dummy"
                def supports(self, chip, profile):
                    return profile.adapter_id == self.adapter_id
                def read(self, target, chip, profile):
                    from emberdap.support.interfaces import OptionByteResult
                    return OptionByteResult([])
                def write(self, target, chip, profile, words, *, flm_path=None, reset_after=True):
                    from emberdap.support.interfaces import OptionByteResult
                    return OptionByteResult(words)
                def read_source(self, chip, profile):
                    return "dummy"

            prof2 = load_option_config(ROOT / "profiles" / "gd32h7" / "gd32h7_opt.json")
            prof2.adapter_id = "dummy"
            reg.register_adapter(DummyAdapter())
            reg.register_profile(prof2)
            chips = reg.devices()
            self.assertTrue(any(c.adapter_id == "dummy" for c in chips))

    def test_cmsis_pack_loader_minimal_pack(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            pack = _make_minimal_pack(tmp)
            loaded = CmsisPackLoader().load(pack, tmp / "cache")
            self.assertEqual(len(loaded.devices), 1)
            dev = loaded.devices[0]
            self.assertEqual(dev.model, "TESTCHIP1")
            self.assertEqual(dev.rambase, 0x20000000)
            self.assertEqual(dev.algoprog[0].algorithm, "test.FLM")
            self.assertEqual(dev.algooptb, "test_OPT.FLM")
            self.assertTrue(loaded.algorithms["test.FLM"].is_file())
            self.assertEqual(loaded.algorithms["test.FLM"].read_bytes(), b"FAKE-FLM-MAIN")

    def test_real_cmsis_pack_plus_minimal_profile_without_adapter(self):
        """End-to-end: real CMSIS-Pack + minimal Profile JSON (no adapter code)
        provides a selectable/flash-capable chip."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            pack = _make_minimal_pack(tmp)
            prof_dir = tmp / "profiles"
            prof_dir.mkdir()
            (prof_dir / "minimal.json").write_text(json.dumps({
                "id": "minimal_basic",
                "match": {"vendors": ["TestVendor"], "families": ["Test*"]},
                "uid": {"addr": "0x1FFF0000", "size": 12},
                "ap": 0,
            }), encoding="utf-8")
            c = build_container()
            reg = SupportRegistry.from_directories(
                c.resolve_all(SupportPackLoader), [],
                [prof_dir], [pack], tmp / "cache",
            )
            self.assertEqual(reg.errors, [])
            db = PackChipDatabase(reg)
            chips = db.find("TESTCHIP1")
            self.assertEqual(len(chips), 1)
            chip = chips[0]
            self.assertEqual(chip.adapter_id, "")
            self.assertEqual(chip.profile_id, "minimal_basic")
            caps = db.capabilities(chip)
            self.assertTrue(caps.flash)
            self.assertTrue(caps.profile)
            self.assertTrue(caps.uid)
            self.assertFalse(caps.option_bytes)

class FakeRegsTarget:
    """Small register/memory model for adapter unit tests."""

    def __init__(self):
        self.regs: dict[int, int] = {}
        self.bytes_mem: dict[int, int] = {}
        self.reset_count = 0
        self.extra = {}

    def read_memory(self, addr: int) -> int:
        if hasattr(self, "_on_read"):
            return self._on_read(addr)
        return self.regs.get(addr, 0)

    def read_memory_block8(self, addr: int, size: int) -> bytes:
        if hasattr(self, "_read_block8"):
            return self._read_block8(addr, size)
        return bytes(self.bytes_mem.get(addr + i, 0) for i in range(size))

    def write_memory(self, addr: int, value: int) -> None:
        if hasattr(self, "_on_write"):
            self._on_write(addr, value)
        else:
            self.regs[addr] = value

    def write_memory_block8(self, addr: int, data: bytes) -> None:
        for i, b in enumerate(data):
            self.bytes_mem[addr + i] = b

    def reset(self) -> None:
        self.reset_count += 1


class H7FakeTarget(FakeRegsTarget):
    def __init__(self):
        super().__init__()
        self.regs.update({
            0x5200200C: 1, 0x52002018: 1, 0x5200210C: 1,
            0x5200201C: 0xAA << 8, 0x52002040: 0,
            0x52002028: 0, 0x52002128: 0, 0x52002030: 0, 0x52002130: 0,
            0x52002038: 0, 0x52002138: 0,
        })
        self._key_seq = []
        self._opt_seq = []
        self.bank2_writes = []
        self.prg_to_cur = {
            0x52002020: 0x5200201C, 0x52002044: 0x52002040,
            0x5200202C: 0x52002028, 0x5200212C: 0x52002128,
            0x52002034: 0x52002030, 0x52002134: 0x52002130,
            0x5200203C: 0x52002038, 0x5200213C: 0x52002138,
        }

    def _on_write(self, addr, value):
        if addr in (0x52002004, 0x52002104):
            self._key_seq.append((addr, value))
            if len(self._key_seq) >= 2 and self._key_seq[-2][1] == 0x45670123 and value == 0xCDEF89AB:
                cr = 0x5200200C if addr == 0x52002004 else 0x5200210C
                self.regs[cr] = self.regs.get(cr, 1) & ~1
            return
        if addr == 0x52002008:
            self._opt_seq.append(value)
            if len(self._opt_seq) >= 2 and self._opt_seq[-2] == 0x08192A3B and value == 0x4C5D6E7F:
                self.regs[0x52002018] = self.regs.get(0x52002018, 1) & ~1
            return
        if addr == 0x52002018 and (value & 2):
            for prg, cur in self.prg_to_cur.items():
                self.regs[cur] = self.regs.get(prg, 0)
            self.regs[0x5200201C] &= ~1
            self.regs[0x52002018] = value & ~2
            return
        if addr in (0x5200212C, 0x52002134, 0x5200213C):
            self.bank2_writes.append(addr)
        self.regs[addr] = value


class At32FakeTarget(FakeRegsTarget):
    def __init__(self):
        super().__init__()
        self.regs = {0x40023C0C: 0, 0x40023C10: 0, 0x40023C1C: 0}
        self.usd = bytearray(b"\xff" * 96)
        self._unlock_seq = []
        self._usdunlock_seq = []
        self.usd_base = 0x1FFFF800

    def _read_block8(self, addr, size):
        off = addr - self.usd_base
        return bytes(self.usd[off:off + size]).ljust(size, b"\xff")

    def _on_write(self, addr, value):
        if addr == 0x40023C04:
            self._unlock_seq.append(value)
            if len(self._unlock_seq) >= 2 and self._unlock_seq[-2:] == [0x45670123, 0xCDEF89AB]:
                self.regs[0x40023C10] = self.regs.get(0x40023C10, 0) & ~(1 << 7)
            return
        if addr == 0x40023C08:
            self._usdunlock_seq.append(value)
            if len(self._usdunlock_seq) >= 2 and self._usdunlock_seq[-2:] == [0x45670123, 0xCDEF89AB]:
                self.regs[0x40023C10] = self.regs.get(0x40023C10, 0) | (1 << 9)
            return
        if addr == 0x40023C0C:
            sts = self.regs.get(addr, 0)
            self.regs[addr] = sts & ~value
            return
        if addr == 0x40023C10:
            if value & (1 << 5) and value & (1 << 6):
                self.usd[:] = b"\xff" * 96
                self.regs[0x40023C0C] |= 0x20
            self.regs[addr] = value
            return
        if self.usd_base <= addr < self.usd_base + 96:
            if self.regs.get(0x40023C10, 0) & (1 << 4):
                off = addr - self.usd_base
                self.usd[off:off + 4] = (value & 0xFFFFFFFF).to_bytes(4, "little")
            return
        self.regs[addr] = value


class At32F437FakeTarget(FakeRegsTarget):
    """AT32F437 USD model: 16-bit program stores low byte + auto inverse."""

    def __init__(self):
        super().__init__()
        self.regs = {0x40023C0C: 0, 0x40023C10: 0x80, 0x40023C1C: 0x3FFFFFC}
        self.usd = bytearray(b"\xff" * 80)
        self.usd[0:2] = bytes([0xA5, 0x5A])
        self.usd[16:18] = bytes([0xFA, 0x05])
        self.usd[72:76] = b"\x00" * 4
        self.usd_base = 0x1FFFC000
        self._unlock_seq = []
        self._usdunlock_seq = []

    def _read_block8(self, addr, size):
        if self.usd_base <= addr < self.usd_base + len(self.usd):
            off = addr - self.usd_base
            return bytes(self.usd[off:off + size]).ljust(size, b"\xff")
        return super().read_memory_block8(addr, size)

    def _on_write(self, addr, value):
        if addr == 0x40023C04:
            self._unlock_seq.append(value)
            if self._unlock_seq[-2:] == [0x45670123, 0xCDEF89AB]:
                self.regs[0x40023C10] &= ~0x80
            return
        if addr == 0x40023C08:
            self._usdunlock_seq.append(value)
            if self._usdunlock_seq[-2:] == [0x45670123, 0xCDEF89AB]:
                self.regs[0x40023C10] |= 0x200
            return
        if addr == 0x40023C0C:
            self.regs[addr] = self.regs.get(addr, 0) & ~value
            return
        if addr == 0x40023C10:
            if (value & 0x20) and (value & 0x40):
                self.usd[:] = b"\xff" * 80
                self.usd[72:76] = b"\x00" * 4
                self.regs[0x40023C0C] |= 0x20
            self.regs[addr] = value
            return
        self.regs[addr] = value

    def write_memory16(self, addr, value):
        if self.usd_base <= addr < self.usd_base + len(self.usd):
            if self.regs.get(0x40023C10, 0) & 0x10:
                off = addr - self.usd_base
                b = value & 0xFF
                self.usd[off] = b
                if off + 1 < len(self.usd):
                    self.usd[off + 1] = (~b) & 0xFF
            return
        word = addr & ~3
        shift = (addr & 2) * 8
        cur = self.bytes_mem.get(word, 0)
        self.bytes_mem[word] = (cur & ~(0xFFFF << shift)) | ((value & 0xFFFF) << shift)


class Gd32FakeTarget(FakeRegsTarget):
    EFT = (0x5200201C, 0x52002050, 0x52002028, 0x52002030, 0x52002038, 0x52002040)
    MDF = (0x52002020, 0x52002054, 0x5200202C, 0x52002034, 0x5200203C, 0x52002044)

    def __init__(self):
        super().__init__()
        init = (0x01C6AAD0, 0x00000087, 0xFF, 0xFF, 0x3FFFFFFF, 0x1FF00800)
        for a, v in zip(self.EFT, init):
            self.regs[a] = v
        self.regs[0x5200200C] = 1
        self.regs[0x52002018] = 1
        self._key_seq = []
        self._obkey_seq = []

    def _on_write(self, addr, value):
        if addr == 0x52002004:
            self._key_seq.append(value)
            if len(self._key_seq) >= 2 and self._key_seq[-2:] == [0x45670123, 0xCDEF89AB]:
                self.regs[0x5200200C] &= ~1
            return
        if addr == 0x52002008:
            self._obkey_seq.append(value)
            if len(self._obkey_seq) >= 2 and self._obkey_seq[-2:] == [0x08192A3B, 0x4C5D6E7F]:
                self.regs[0x52002018] &= ~1
            return
        if addr == 0x52002018 and (value & 2):
            for eft, mdf in zip(self.EFT, self.MDF):
                self.regs[eft] = self.regs.get(mdf, 0)
            self.regs[addr] = value & ~2
            return
        self.regs[addr] = value


class AdapterTests(unittest.TestCase):
    def _profile(self, rel: str):
        prof = load_option_config(ROOT / "profiles" / rel)
        self.assertIsNotNone(prof)
        return prof

    def test_profiles_load_and_match(self):
        f4 = self._profile("stm32f4/stm32f4_STM32F40xxx_41xxx_OPT.json")
        self.assertEqual(f4.adapter_id, "stm32f4")
        self.assertTrue(f4.matches(_demo_chip("STM32(意法半导体)", "STM32F407", "STM32F4 Series", "STM32F407VG")))
        h7 = self._profile("stm32h7/stm32h7_opt.json")
        self.assertEqual(h7.word_count, 9)
        at = self._profile("at32f455/at32f455_usd.json")
        self.assertEqual(at.adapter_id, "memory_mapped")
        self.assertEqual(at.word_count, 22)
        self.assertEqual(at.option_bytes[0].offset, 0)
        gd = self._profile("gd32h7/gd32h7_opt.json")
        self.assertEqual(gd.adapter_id, "register_sequence")
        self.assertEqual(gd.word_count, 6)
        values = [{"BOR_TH": 1}] + [{} for _ in gd.option_bytes[1:]]
        words = gd.compose(values)
        self.assertEqual(words[0] & 0xC, 0x4)
        self.assertGreater(words[0], 0xFFFF)

    def test_stm32f4_adapter_basic(self):
        adapter = Stm32F4OptionAdapter()
        prof = self._profile("stm32f4/stm32f4_STM32F40xxx_41xxx_OPT.json")
        chip = _demo_chip("STM32(意法半导体)", "STM32F407", "STM32F4 Series", "STM32F407VG")
        chip = ChipInfo(**{**chip.__dict__, "adapter_id": "stm32f4"})
        self.assertTrue(adapter.supports(chip, prof))
        t = FakeRegsTarget()
        t.regs[0x40023C14] = 0x0FFFA5AA
        t.bytes_mem.update({
            0x40023C14: 0xAA, 0x40023C15: 0xA5, 0x40023C16: 0xFF, 0x40023C17: 0x0F,
        })
        res = adapter.read(t, chip, prof)
        self.assertEqual(res.words[0], 0xA5AA)
        self.assertEqual(res.words[1], 0x0FFF)

    def test_stm32h7_adapter_dual_bank(self):
        adapter = GenericRegisterOptionAdapter()
        prof = self._profile("stm32h7/stm32h7_opt.json")
        self.assertEqual(prof.adapter_id, "register_sequence")
        chip = _demo_chip("STM32(意法半导体)", "STM32H743", "STM32H7 Series", "STM32H743VITx")
        chip = ChipInfo(**{**chip.__dict__, "adapter_id": prof.adapter_id,
                           "extra": {"flash_ranges": [(0x08000000, 0x08100000),
                                                       (0x08100000, 0x08200000)]}})
        self.assertTrue(adapter.supports(chip, prof))
        t = H7FakeTarget()
        res = adapter.read(t, chip, prof)
        self.assertEqual(len(res.words), 9)
        self.assertEqual((res.words[0] >> 8) & 0xFF, 0xAA)
        base = prof.compose([{} for _ in prof.option_bytes], res.words)
        base[0] = prof.option_bytes[0].fields[4].encode(base[0], 0xAA)
        base[1] = prof.option_bytes[1].fields[0].encode(base[1], 0x0800)
        base[1] = prof.option_bytes[1].fields[1].encode(base[1], 0x0800)
        out = adapter.write(t, chip, prof, base, reset_after=True)
        self.assertEqual(t.reset_count, 1)
        self.assertTrue(any(addr == 0x5200213C for addr in t.bank2_writes))
        self.assertEqual(out.words[1] & 0xFFFF, 0x0800)
        self.assertEqual((out.words[0] >> 8) & 0xFF, 0xAA)

    def test_stm32h7_adapter_single_bank_skips_bank2(self):
        adapter = GenericRegisterOptionAdapter()
        prof = self._profile("stm32h7/stm32h7_opt.json")
        chip = _demo_chip("STM32(意法半导体)", "STM32H723", "STM32H7 Series", "STM32H723ZGT6")
        chip = ChipInfo(**{**chip.__dict__, "adapter_id": prof.adapter_id,
                           "extra": {"flash_ranges": [(0x08000000, 0x08100000)]}})
        t = H7FakeTarget()
        res = adapter.read(t, chip, prof)
        self.assertEqual(res.words[4], 0)
        self.assertEqual(res.words[6], 0)
        self.assertEqual(res.words[8], 0)
        out = adapter.write(t, chip, prof, res.words, reset_after=True)
        self.assertEqual(t.bank2_writes, [])
        self.assertEqual(len(out.words), 9)

    def test_stm32h7_generic_guard_refuses_rdp_level2(self):
        adapter = GenericRegisterOptionAdapter()
        prof = self._profile("stm32h7/stm32h7_opt.json")
        chip = _demo_chip("STM32(意法半导体)", "STM32H743", "STM32H7 Series", "STM32H743VITx")
        chip = ChipInfo(**{**chip.__dict__, "adapter_id": prof.adapter_id,
                           "extra": {"flash_ranges": [(0x08000000, 0x08100000),
                                                       (0x08100000, 0x08200000)]}})
        t = H7FakeTarget()
        t.regs[0x5200201C] = 0xCC << 8
        with self.assertRaisesRegex(RuntimeError, "Level 2"):
            adapter.write(t, chip, prof, [0] * 9, reset_after=True)
        t2 = H7FakeTarget()
        res = adapter.read(t2, chip, prof)
        vals = [{} for _ in prof.option_bytes]
        vals[0] = {"RDP": 0xCC}
        with self.assertRaisesRegex(RuntimeError, "Level 2"):
            adapter.write(t2, chip, prof, prof.compose(vals, res.words), reset_after=True)

    def test_stm32h7_dual_bank_variable_fallback_without_flash_ranges(self):
        adapter = GenericRegisterOptionAdapter()
        prof = self._profile("stm32h7/stm32h7_opt.json")
        # No flash_ranges metadata -> fall back to family name heuristic.
        chip_h743 = _demo_chip("STM32(意法半导体)", "STM32H743", "STM32H7 Series", "STM32H743VITx")
        chip_h743 = ChipInfo(**{**chip_h743.__dict__, "family": "STM32H743",
                                "adapter_id": prof.adapter_id, "extra": {}})
        chip_h723 = _demo_chip("STM32(意法半导体)", "STM32H723", "STM32H7 Series", "STM32H723ZGT6")
        chip_h723 = ChipInfo(**{**chip_h723.__dict__, "family": "STM32H723",
                                "adapter_id": prof.adapter_id, "extra": {}})
        t = H7FakeTarget()
        t.regs[0x52002138] = 0x55
        self.assertEqual(adapter.read(t, chip_h743, prof).words[8], 0x55)
        self.assertEqual(adapter.read(t, chip_h723, prof).words[8], 0)

    def test_safe_expression_engine_features_and_restrictions(self):
        with tempfile.TemporaryDirectory() as td:
            prof_path = Path(td) / "expr_test.json"
            prof_path.write_text(json.dumps({
                "id": "expr_test",
                "adapter": "register_sequence",
                "match": {"vendors": ["TestVendor"]},
                "option_bytes": [{
                    "name": "OPT", "size": 32,
                    "fields": [{"name": "VAL", "type": "edit", "bits": [31, 0], "default": "0"}],
                }],
                "register_sequence": {
                    "variables": {
                        "target_val": "read_reg(0x40000010) & 0xFF",
                        "count": "len(words)",
                    },
                    "words": [
                        {"read": "0x40000010", "write": "0x40000010", "mask": "0xFFFFFFFF"}
                    ],
                    "steps": {
                        "unlock": [
                            {"op": "repeat", "count": "=3", "var": "i", "body": [
                                {"op": "set", "name": "v", "value": "=(i << 4) | 0x5"},
                                {"op": "write", "address": "=0x40000100 + i * 4", "value": "=v"},
                            ]},
                            {"op": "for_each", "items": "=[0x11, 0x22]", "var": "x",
                             "index_var": "j", "body": [
                                {"op": "write", "address": "=0x40000200 + j * 4", "value": "=x"},
                            ]},
                            {"op": "if", "when_expr": "target_val == 0xAA", "then": [
                                {"op": "write", "address": "0x40000300", "value": "0x1"},
                            ], "else": [{"op": "fail", "message": "bad target"}]},
                        ],
                        "write": [
                            {"op": "write_word", "index": 0},
                            {"op": "if", "when_expr": "(read_reg(0x40000010) & 0xFFFF) == 0x1234",
                             "then": [{"op": "set", "name": "ok", "value": "=1"}],
                             "else": [{"op": "fail", "message": "write_word failed"}]},
                        ],
                        "lock": [],
                    },
                    "reset": False,
                    "verify": True,
                },
            }), encoding="utf-8")
            prof = load_option_config(prof_path)
            adapter = GenericRegisterOptionAdapter()
            chip = _demo_chip("TestVendor", "TESTFAM", "TEST Series", "TESTCHIP1",
                              adapter_id=prof.adapter_id)
            t = FakeRegsTarget()
            t.regs[0x40000010] = 0xAA
            words = prof.compose([{"VAL": 0x1234}])
            out = adapter.write(t, chip, prof, words, reset_after=False)
            self.assertEqual(out.words[0], 0x1234)
            self.assertEqual(t.regs[0x40000100], 0x5)
            self.assertEqual(t.regs[0x40000104], 0x15)
            self.assertEqual(t.regs[0x40000108], 0x25)
            self.assertEqual(t.regs[0x40000200], 0x11)
            self.assertEqual(t.regs[0x40000204], 0x22)
            self.assertEqual(t.regs[0x40000300], 1)

        evaluator = _SafeExprEvaluator({"a": 5, "read_reg": lambda _: 1})
        self.assertEqual(evaluator.eval("a * 2 + 1"), 11)
        self.assertEqual(evaluator.eval("0xAA if a > 3 else 0"), 0xAA)
        for bad in [
            "().__class__",
            "[x for x in [1, 2]]",
            "open('x')",
            "lambda: 1",
            "a ** 100",
            "1 << 100",
            "range(5000)",
            "__import__('os')",
        ]:
            with self.assertRaises(SafeExprError, msg=bad):
                evaluator.eval(bad)

    def test_at32f455_adapter_roundtrip(self):
        adapter = GenericMemoryOptionAdapter()
        prof = self._profile("at32f455/at32f455_usd.json")
        chip = _demo_chip("Artery(雅特力)", "AT32F455", "AT32F45x Series", "AT32F455CCT7")
        chip = ChipInfo(**{**chip.__dict__, "adapter_id": prof.adapter_id})
        self.assertTrue(adapter.supports(chip, prof))
        t = At32FakeTarget()
        t.usd[0:2] = bytes([0xA5, 0x5A])
        res = adapter.read(t, chip, prof)
        self.assertEqual(res.words[0], 0xA5)
        values = [{} for _ in prof.option_bytes]
        values[0] = {"FAP": 0xA5}
        values[1] = {"nWDT_ATO_EN": 0}
        values[2] = {"DATA0": 0x12}
        words = prof.compose(values, res.words)
        out = adapter.write(t, chip, prof, words, reset_after=True)
        self.assertEqual(t.reset_count, 1)
        self.assertEqual(out.words[2], 0x12)
        off = prof.option_bytes[2].offset
        self.assertEqual(t.usd[off], 0x12)
        self.assertEqual(t.usd[off + 1], 0xED)
        self.assertTrue(prof.option_bytes[0].requires_inverse)

    def test_at32f455_refuses_high_level_protection(self):
        adapter = GenericMemoryOptionAdapter()
        prof = self._profile("at32f455/at32f455_usd.json")
        chip = _demo_chip("Artery(雅特力)", "AT32F455", "AT32F45x Series", "AT32F455CCT7")
        chip = ChipInfo(**{**chip.__dict__, "adapter_id": prof.adapter_id})
        t = At32FakeTarget()
        t.usd[0:2] = bytes([0xCC, 0x33])
        res = adapter.read(t, chip, prof)
        values = [{} for _ in prof.option_bytes]
        values[0] = {"FAP": 0xA5}
        words = prof.compose(values, res.words)
        with self.assertRaises(RuntimeError):
            adapter.write(t, chip, prof, words, reset_after=True)
        t2 = At32FakeTarget()
        t2.usd[0:2] = bytes([0xA5, 0x5A])
        res2 = adapter.read(t2, chip, prof)
        vals2 = [{} for _ in prof.option_bytes]
        vals2[0] = {"FAP": 0xCC}
        with self.assertRaises(RuntimeError):
            adapter.write(t2, chip, prof, prof.compose(vals2, res2.words), reset_after=True)

    def test_at32f437_profile_roundtrip_and_guard(self):
        adapter = GenericMemoryOptionAdapter()
        prof = self._profile("at32f437/at32f437_usd.json")
        self.assertEqual(prof.adapter_id, "memory_mapped")
        self.assertEqual(prof.address, 0x1FFFC000)
        self.assertEqual(prof.word_count, 28)
        chip = _demo_chip("Artery(雅特力)", "AT32F43x Series", "AT32F437", "AT32F437RGT7")
        chip = ChipInfo(**{**chip.__dict__, "adapter_id": prof.adapter_id})
        self.assertTrue(adapter.supports(chip, prof))
        t = At32F437FakeTarget()
        orig_raw = bytes(t.usd)
        res = adapter.read(t, chip, prof)
        self.assertEqual(res.raw, orig_raw)
        self.assertEqual(prof.decode(res.words)[0]["FAP"], 0xA5)
        same = prof.compose(prof.decode(res.words), base_words=res.words)
        out = adapter.write(t, chip, prof, same, reset_after=True)
        self.assertEqual(t.reset_count, 1)
        self.assertEqual(bytes(t.usd), orig_raw)
        self.assertEqual(out.words, res.words)
        # Guard: level-2 FAP must be refused both old and new.
        t2 = At32F437FakeTarget()
        t2.usd[0:2] = bytes([0xCC, 0x33])
        with self.assertRaises(RuntimeError):
            adapter.write(t2, chip, prof, res.words, reset_after=True)

    def test_gd32h7_adapter_roundtrip(self):
        adapter = GenericRegisterOptionAdapter()
        prof = self._profile("gd32h7/gd32h7_opt.json")
        chip = _demo_chip("GigaDevice(兆易创新)", "GD32H737", "GD32H7xx Series", "GD32H737VG")
        chip = ChipInfo(**{**chip.__dict__, "adapter_id": prof.adapter_id})
        self.assertTrue(adapter.supports(chip, prof))
        t = Gd32FakeTarget()
        res = adapter.read(t, chip, prof)
        self.assertEqual((res.words[0] >> 8) & 0xFF, 0xAA)
        values = [{} for _ in prof.option_bytes]
        values[0] = {"BOR_TH": 1, "NWDG_HW": 1, "SPC": 0xAA,
                     "NRST_DPSLP": 1, "NRST_STDBY": 1,
                     "FWDGSPD_DPSLP": 1, "FWDGSPD_STDBY": 1,
                     "ITCMECCEN": 1, "DTCM0ECCEN": 1, "DTCM1ECCEN": 0,
                     "IOSPDOPEN": 1, "SCR": 0}
        values[1] = {"ITCM_SZ_SHRRAM": 7, "DTCM_SZ_SHRRAM": 8, "DATA": 0x1234}
        values[5] = {"BOOT_ADDR0": 0x0800, "BOOT_ADDR1": 0x0800}
        words = prof.compose(values, res.words)
        out = adapter.write(t, chip, prof, words, reset_after=True)
        self.assertEqual(t.reset_count, 1)
        self.assertEqual((out.words[1] >> 16) & 0xFFFF, 0x1234)
        self.assertEqual(out.words[0] & 0xC, 0x4)
        self.assertEqual(t.regs[0x52002018] & 1, 1)
        self.assertEqual(t.regs[0x5200200C] & 1, 1)

    def test_gd32h7_generic_guard_refuses_high_protection(self):
        adapter = GenericRegisterOptionAdapter()
        prof = self._profile("gd32h7/gd32h7_opt.json")
        chip = _demo_chip("GigaDevice(兆易创新)", "GD32H737", "GD32H7xx Series", "GD32H737VG")
        chip = ChipInfo(**{**chip.__dict__, "adapter_id": prof.adapter_id})
        t = Gd32FakeTarget()
        # Put SPC field (bits 15:8 of OBSTAT0) into high-protection code 0xCC.
        val = (t.regs[0x5200201C] & ~0xFF00) | (0xCC << 8)
        t.regs[0x5200201C] = val
        res = adapter.read(t, chip, prof)
        with self.assertRaises(RuntimeError):
            adapter.write(t, chip, prof, res.words, reset_after=True)

    def test_generic_memory_adapter_flm_mode(self):
        with tempfile.TemporaryDirectory() as td:
            prof_path = Path(td) / "flm_test.json"
            prof_path.write_text(json.dumps({
                "id": "flm_test",
                "adapter": "memory_mapped",
                "match": {"vendors": ["TestVendor"]},
                "address": "0x1FFFF800",
                "mask": " ".join(["FF"] * 16),
                "option_bytes": [{
                    "name": "FAP", "size": 8, "requires_inverse": True,
                    "offset": "0x0",
                    "fields": [{
                        "name": "FAP", "type": "edit", "bits": [7, 0],
                        "default": "0xA5",
                    }],
                }],
                "memory_mapped": {
                    "base": "0x1FFFF800", "size": 16,
                    "write_mode": "flm", "verify": True,
                    "reset": True, "reset_delay_ms": 0,
                },
            }), encoding="utf-8")
            prof = load_option_config(prof_path)
            self.assertIsNotNone(prof)
            adapter = GenericMemoryOptionAdapter()
            chip = _demo_chip("TestVendor", "TESTFAM", "TEST Series", "TESTCHIP1",
                              adapter_id=prof.adapter_id)
            self.assertTrue(adapter.supports(chip, prof))
            target = FakeRegsTarget()
            base = 0x1FFFF800
            for i in range(16):
                target.bytes_mem[base + i] = 0xFF
            words = prof.compose([{"FAP": 0xA5}])

            class DummyAlgo:
                sectors = ["opt-sector"]
                page_size = 4

            class DummyFlashProgrammer:
                calls = []
                def __init__(self, tgt, algo, rambase=0, ramsize=0):
                    self.t = tgt
                def erase_sectors(self, sectors):
                    DummyFlashProgrammer.calls.append(("erase", list(sectors)))
                def program_page(self, addr, data):
                    DummyFlashProgrammer.calls.append(("program", addr, bytes(data)))
                    self.t.write_memory_block8(addr, data)

            DummyFlashProgrammer.calls = []
            with patch("emberdap.flm.parse_flm", return_value=DummyAlgo()), \
                 patch("emberdap.flash_runner.FlashProgrammer", DummyFlashProgrammer):
                out = adapter.write(target, chip, prof, words,
                                    flm_path=Path("dummy_OPT.FLM"), reset_after=True)
            self.assertEqual(out.words[0], 0xA5)
            self.assertEqual(target.reset_count, 1)
            self.assertEqual(target.bytes_mem[base], 0xA5)
            self.assertEqual(target.bytes_mem[base + 1], 0x5A)
            self.assertTrue(any(c[0] == "erase" for c in DummyFlashProgrammer.calls))
            self.assertEqual(
                sum(1 for c in DummyFlashProgrammer.calls if c[0] == "program"), 4
            )


if __name__ == "__main__":
    unittest.main()
