# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Unit tests for the modular support-pack subsystem and option adapters."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from emberdap.chips import AlgoProgram, ChipCapabilities, ChipInfo
from emberdap.option_bytes import (
    OptionByte,
    OptionConfig,
    OptionField,
    ProfileError,
    collect_profile_files,
    is_profile_file,
    iter_profile_files,
    load_option_config,
    strip_jsonc_comments,
)
from emberdap.option_hw import (
    STM32F4_OPTCR_ADDR,
    STM32F4_OPTCR_MASK,
    is_stm32f4_opt_flm,
    read_stm32f4_option_words,
    stm32f4_bytes_to_words,
    stm32f4_words_to_bytes,
    write_stm32f4_option_words,
)
from emberdap.support.adapters import (
    GenericMemoryOptionAdapter,
    GenericRegisterOptionAdapter,
    Stm32F4OptionAdapter,
)
from emberdap.support.adapters.generic import (
    SafeExprError,
    StepContext,
    _SafeExprEvaluator,
    _apply_words,
    _logical_words,
    apply_profile_variables,
    run_guards,
    run_steps,
)
from emberdap.support.bootstrap import build_container
from emberdap.support.chip_catalog import PackChipDatabase, _model_rank
from emberdap.support.cmsis_pack import CmsisPackLoader
from emberdap.support.container import Container
from emberdap.support.interfaces import (
    ChipProvider,
    LoadedPack,
    OptionByteAdapter,
    SupportPackLoader,
)
from emberdap.support.pack_manager import SupportPackManager
from emberdap.support.plugins import load_adapter_plugins
from emberdap.support.registry import SupportRegistry


_CURATED_PROFILE_FILES = [
    "STMicroelectronics/STM32F4/stm32f4_STM32F401xx_OPT.json",
    "STMicroelectronics/STM32F4/stm32f4_STM32F40xxx_41xxx_OPT.json",
    "STMicroelectronics/STM32F4/stm32f4_STM32F410xx_412xx_OPT.json",
    "STMicroelectronics/STM32F4/stm32f4_STM32F411xx_OPT.json",
    "STMicroelectronics/STM32F4/stm32f4_STM32F413xx_423xx_OPT.json",
    "STMicroelectronics/STM32F4/stm32f4_STM32F42xxx_43xxx_OPT.json",
    "STMicroelectronics/STM32F4/stm32f4_STM32F446xx_OPT.json",
    "STMicroelectronics/STM32F4/stm32f4_STM32F469xx_479xx_OPT.json",
    "STMicroelectronics/STM32H7/stm32h7_opt.json",
    "ArteryTek/AT32F435_437/at32f437_usd.json",
    "ArteryTek/AT32F45x/at32f455_usd.json",
    "GigaDevice/GD32H7/gd32h7_opt.json",
]


def _demo_chip(vendor="TestVendor", family="TESTFAM", series="TEST Series",
               model="TESTCHIP1", **extra) -> ChipInfo:
    return ChipInfo(
        vendor=vendor, series=series, model=model,
        rambase=0x20000000, ramsize=0x4000,
        algooptb=extra.pop("algooptb", ""), obconfig=extra.pop("obconfig", ""),
        algoprog=extra.pop("algoprog", (AlgoProgram("test.FLM", 0x08000000, 0x10000),)),
        ap=0, uid_addr=0, uid_size=0, builtin=False,
        extra=extra.pop("extra", {"flash_ranges": [(0x08000000, 0x08010000)]}),
        family=family, source_pack=extra.pop("source_pack", ""),
        adapter_id=extra.pop("adapter_id", ""),
        profile_id=extra.pop("profile_id", ""),
    )


def _sample_profile() -> dict:
    return {
        "schema_version": 2,
        "id": "test_mem",
        "packs": ["TestVendor.TestPack"],
        "adapter": "memory_mapped",
        "match": {"vendors": ["TestVendor"], "families": ["TESTFAM"]},
        "uid": {"address": "0x1000", "length_bytes": 4},
        "ap": 2,
        "register_notes": ["MAP0"],
        "option_bytes": [
            {
                "name": "OB0",
                "description": "选项字0",
                "width_bits": 16,
                "offset": "0x0",
                "stores_complement": False,
                "fields": [
                    {"name": "MODE", "type": "enum", "bit_range": [15, 8],
                     "default": "0xAA", "description": "模式",
                     "choices": [{"value": "0xAA", "description": "A"},
                                 {"value": "0x55", "description": "B"}]},
                    {"name": "FLAG", "type": "bool", "bit_range": [1, 1],
                     "default": "1", "description": "标志",
                     "choices": [{"value": "1", "description": "on"},
                                 {"value": "0", "description": "off"}]},
                    {"name": "NUM", "type": "integer", "bit_range": [7, 2],
                     "default": "0x3", "description": "数值"},
                ],
            },
            {
                "name": "OB1",
                "description": "用户数据",
                "width_bits": 8,
                "offset": "0x2",
                "stores_complement": True,
                "reserved": "保留说明",
                "fields": [
                    {"name": "DATA0", "type": "integer", "bit_range": [7, 0],
                     "default": "0xFF", "description": "数据",
                     "choices": [{"value": "0xFF", "description": "默认"}]},
                ],
            },
        ],
        "memory_mapped": {
            "base_address": "0x1FFFC000",
            "size_bytes": 16,
            "program_method": "direct",
            "write_width_bytes": 2,
            "write_scope": "option_bytes",
            "skip_ff_chunks": True,
            "erase_with_flm": True,
            "read_source_label": "测试读取来源",
            "write_result_note": "测试写入结果",
            "reset_after_write": True,
            "reset_delay_ms": 0,
            "verify_readback": True,
            "ignore_verify_read_error_expression": "old_words[0] == 0x1234",
            "variables": {"count": "len(words)"},
            "guards": [
                {"kind": "field", "field": "MODE", "source": "both",
                 "values": ["0x55"], "message": "M1"},
                {"kind": "register_bits", "address": "0x40000000",
                 "mask": "0x1", "value": "0x1", "message": "M2"},
            ],
            "steps": {
                "unlock": [{"op": "write", "address": "0x40000000", "value": "0x1"}],
                "erase": [],
                "before_programming": [],
                "after_each_write": [],
                "after_programming": [],
                "lock": [],
            },
        },
    }


def _sample_register_profile() -> dict:
    return {
        "schema_version": 2,
        "id": "test_reg",
        "adapter": "register_sequence",
        "match": {"vendors": ["TestVendor"]},
        "option_bytes": [
            {"name": "W0", "width_bits": 32,
             "fields": [{"name": "VAL", "type": "integer",
                         "bit_range": [31, 0], "default": "0"}]},
            {"name": "W1", "width_bits": 32,
             "fields": [{"name": "MASK", "type": "integer",
                         "bit_range": [7, 0], "default": "0"}]},
        ],
        "register_sequence": {
            "words": [
                {"read_address": "0x40000010", "write_address": "0x40000020",
                 "write_mask": "0xFFFFFFFF"},
                {"read_address": "0x40000014", "write_address": "0x40000024",
                 "write_mask": "0x000000FF"},
            ],
            "steps": {
                "unlock": [{"op": "write", "address": "0x40000004", "value": "0x1"}],
                "write": [
                    {"op": "write_word", "word_index": 0},
                    {"op": "write_word", "word_index": 1},
                ],
                "lock": [],
            },
            "reset_after_write": False,
            "verify_readback": True,
        },
    }


def _sample_minimal_profile(profile_id: str = "minimal_basic") -> dict:
    return {
        "schema_version": 2,
        "id": profile_id,
        "match": {"vendors": ["TestVendor"], "families": ["Test*"]},
        "uid": {"address": "0x1FFF0000", "length_bytes": 12},
        "ap": 0,
    }


def _sample_fake_adapter_profile() -> dict:
    data = _sample_minimal_profile("test_fake")
    data["adapter"] = "fake"
    data["option_bytes"] = [{
        "name": "OB0", "description": "OB0", "width_bits": 8,
        "fields": [{
            "name": "VAL", "type": "integer", "bit_range": [7, 0],
            "default": "0x12",
        }],
    }]
    return data


def _write_path(directory: Path, name: str, data: dict | str,
                *, jsonc_prefix: str = "") -> Path:
    path = directory / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        text = data
    else:
        text = json.dumps(data, ensure_ascii=False)
    path.write_text(jsonc_prefix + text, encoding="utf-8")
    return path


class _RejectMixin:
    def _assert_rejected(self, data: dict, needle: str | None = None) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = _write_path(Path(td), "bad.json", data)
            with self.assertRaises(ProfileError) as cm:
                load_option_config(path)
            exc = cm.exception
            self.assertEqual(exc.path, str(path))
            self.assertTrue(str(exc).startswith(f"{path}: "))
            if needle is not None:
                self.assertIn(needle, exc.reason)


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
    def test_container_collections_metadata_and_builtin_adapters(self):
        c = Container()
        c.register_collection_item("key", "a")
        c.register_collection_item("key", "b")
        self.assertEqual(c.resolve_all("key"), ["a", "b"])
        self.assertEqual(c.resolve_all("missing"), [])
        c.metadata["m"] = 1
        self.assertEqual(c.metadata, {"m": 1})
        self.assertFalse(hasattr(c, "register"))
        self.assertFalse(hasattr(c, "resolve"))

        c = build_container(load_plugins=False)
        adapters = c.resolve_all(OptionByteAdapter)
        self.assertEqual({a.adapter_id for a in adapters},
                         {"stm32f4", "memory_mapped", "register_sequence"})
        self.assertEqual(len(c.resolve_all(SupportPackLoader)), 1)
        self.assertEqual(c.metadata["plugin_errors"], [])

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
            (plugin_dir / "noreg.py").write_text("X = 1\n", encoding="utf-8")
            container = build_container(load_plugins=False)
            errors = load_adapter_plugins(container, plugin_dir)
            self.assertEqual(len(errors), 2)
            self.assertTrue(any("bad.py" in e for e in errors))
            self.assertTrue(any("noreg.py" in e for e in errors))
            ids = {a.adapter_id for a in container.resolve_all(OptionByteAdapter)}
            self.assertIn("plug", ids)
            self.assertIn("register_sequence", ids)

    def test_plugin_loader_entry_points_python311_api(self):
        calls = []

        class FakeEP:
            def __init__(self, name, target, fail=False):
                self.name = name
                self._target = target
                self._fail = fail

            def load(self):
                if self._fail:
                    raise RuntimeError("load boom")
                return self._target

        class ModuleTarget:
            @staticmethod
            def register(container):
                container.register_collection_item("ep", "module")

        def direct_register(container):
            container.register_collection_item("ep", "callable")

        def fake_entry_points(*, group=None):
            calls.append(group)
            return [
                FakeEP("mod", ModuleTarget),
                FakeEP("fn", direct_register),
                FakeEP("bad", None, fail=True),
                FakeEP("notcallable", 123),
            ]

        container = Container()
        with tempfile.TemporaryDirectory() as td, \
             patch("emberdap.support.plugins.importlib.metadata.entry_points",
                   side_effect=fake_entry_points):
            errors = load_adapter_plugins(container, Path(td) / "plugins")
        self.assertEqual(calls, ["emberdap.adapters"])
        self.assertEqual(container.resolve_all("ep"), ["module", "callable"])
        self.assertEqual(len(errors), 2)
        self.assertTrue(any("bad" in e for e in errors))
        self.assertTrue(any("notcallable" in e for e in errors))

    def test_registry_matches_profiles_and_injects_adapter(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prof_dir = tmp / "profiles"
            prof_dir.mkdir()
            _write_path(prof_dir, "test.json", _sample_fake_adapter_profile())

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
            self.assertEqual(reg.errors, [])
            reg.load_pack(tmp / "x.pack")
            db = PackChipDatabase(reg)
            self.assertIsInstance(db, ChipProvider)
            self.assertEqual(db.stats()["models"], 1)
            chip = db.find("TESTCHIP1")[0]
            self.assertEqual(chip.adapter_id, "fake")
            self.assertEqual(chip.obconfig, "test_fake")
            self.assertEqual(chip.profile_id, "test_fake")
            self.assertEqual(chip.uid_addr, 0x1FFF0000)
            self.assertEqual(chip.uid_size, 12)
            self.assertEqual(chip.ap, 0)
            self.assertEqual(reg.profile_path("test_fake"), prof_dir / "test.json")
            self.assertIsNone(reg.profile_path("missing"))
            self.assertIs(db.option_profile(chip), reg.profile_by_id("test_fake"))
            self.assertIsInstance(db.option_adapter(chip), FakeAdapter)
            self.assertEqual(db.devices(), [chip])

    def test_minimal_profile_without_adapter_enables_basic_flash(self):
        """Pack + matching Profile (no adapter / no option bytes) is enough
        to admit a chip for basic flash/erase/verify operations."""
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prof_dir = tmp / "profiles"
            prof_dir.mkdir()
            _write_path(prof_dir, "newfam.json",
                        _sample_minimal_profile("newfam_basic"))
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
            self.assertEqual(chip.algoprog[0].algorithm, "test.FLM")

    def test_profile_with_unregistered_adapter_keeps_basic_support(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prof_dir = tmp / "profiles"
            prof_dir.mkdir()
            data = _sample_minimal_profile("newfam_ob")
            data["adapter"] = "not_registered_yet"
            data["option_bytes"] = [{
                "name": "OPT", "width_bits": 8,
                "fields": [{"name": "X", "type": "integer",
                            "bit_range": [7, 0], "default": "0"}],
            }]
            _write_path(prof_dir, "newfam_ob.json", data)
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
        prof = load_option_config(ROOT / "profiles" / "GigaDevice" / "GD32H7" / "gd32h7_opt.json")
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
            self.assertEqual(chips[0].obconfig, "gd32h7_opt")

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

            prof2 = load_option_config(ROOT / "profiles" / "GigaDevice" / "GD32H7" / "gd32h7_opt.json")
            prof2.adapter_id = "dummy"
            reg.register_adapter(DummyAdapter())
            reg.register_profile(prof2)
            chips = reg.devices()
            self.assertTrue(any(c.adapter_id == "dummy" for c in chips))

    def test_registry_validates_unique_nonempty_profile_ids(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prof = load_option_config(ROOT / "profiles" / "GigaDevice" / "GD32H7" / "gd32h7_opt.json")
            with self.assertRaisesRegex(ValueError, "重复"):
                SupportRegistry([], [], [prof, prof], tmp / "cache")
            broken = OptionConfig(path=tmp / "x.json", schema_version=2, id="")
            with self.assertRaisesRegex(ValueError, "缺少必填 id"):
                SupportRegistry([], [], [broken], tmp / "cache")

    def test_registry_profile_errors_and_user_override_policy(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            builtin = tmp / "builtin"
            user = tmp / "user"
            _write_path(builtin, "override.json",
                        _sample_minimal_profile("shared_id"))
            data = _sample_minimal_profile("shared_id")
            data["match"] = {"vendors": ["UserVendor"]}
            _write_path(user, "override.json", data)
            bad_path = _write_path(user, "broken.json", "{ not json }")
            invalid = _sample_minimal_profile("invalid_id")
            invalid["-invalid"] = True
            invalid_path = _write_path(user, "invalid.json", invalid)
            reg = SupportRegistry.from_directories([], [], [builtin, user], [], tmp / "cache")
            self.assertEqual([p.id for p in reg.profiles], ["shared_id"])
            self.assertEqual(reg.profiles[0].match, {"vendors": ["UserVendor"]})
            self.assertEqual(reg.profiles[0].path, user / "override.json")
            error_paths = {p for p, _ in reg.errors}
            self.assertIn(str(bad_path), error_paths)
            self.assertIn(str(invalid_path), error_paths)
            self.assertTrue(all(reason for _p, reason in reg.errors))
            # Same-directory duplicate id is a conflict.
            dup = tmp / "dupdir"
            _write_path(dup, "a.json", _sample_minimal_profile("dup_id"))
            _write_path(dup, "b.json", _sample_minimal_profile("dup_id"))
            reg2 = SupportRegistry.from_directories([], [], [dup], [], tmp / "cache2")
            self.assertEqual(len(reg2.profiles), 1)
            self.assertEqual(len(reg2.errors), 1)
            self.assertIn("重复的 Profile id", reg2.errors[0][1])

    def test_pack_loader_errors_are_recorded(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            bad_pack = _write_path(tmp, "bad.pack", "not a zip")
            reg = SupportRegistry.from_directories(
                [CmsisPackLoader()], [], [], [bad_pack], tmp / "cache",
            )
            self.assertEqual(len(reg.errors), 1)
            self.assertEqual(reg.errors[0][0], str(bad_pack))
            self.assertTrue(reg.errors[0][1])
            self.assertEqual(reg.loaded_packs, [])
            reg.clear_packs()

    def test_cmsis_pack_loader_minimal_pack_and_can_load(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            pack = _make_minimal_pack(tmp)
            loader = CmsisPackLoader()
            self.assertTrue(loader.can_load(pack))
            fake_zip = tmp / "archive.zip"
            fake_zip.write_bytes(b"")
            self.assertFalse(loader.can_load(fake_zip))
            loaded = loader.load(pack, tmp / "cache")
            self.assertEqual(len(loaded.devices), 1)
            dev = loaded.devices[0]
            self.assertEqual(dev.model, "TESTCHIP1")
            self.assertEqual(dev.rambase, 0x20000000)
            self.assertEqual(dev.algoprog[0].algorithm, "test.FLM")
            self.assertEqual(dev.algooptb, "test_OPT.FLM")
            self.assertTrue(loaded.algorithms["test.FLM"].is_file())
            self.assertEqual(loaded.algorithms["test.FLM"].read_bytes(), b"FAKE-FLM-MAIN")
            self.assertNotIn("device_errors", loaded.meta)

    def test_real_cmsis_pack_plus_minimal_profile_without_adapter(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            pack = _make_minimal_pack(tmp)
            prof_dir = tmp / "profiles"
            prof_dir.mkdir()
            _write_path(prof_dir, "minimal.json", _sample_minimal_profile("minimal_basic"))
            c = build_container(load_plugins=False)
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
            self.assertEqual(chip.uid_addr, 0x1FFF0000)
            self.assertEqual(chip.uid_size, 12)
            caps = db.capabilities(chip)
            self.assertTrue(caps.flash)
            self.assertTrue(caps.profile)
            self.assertTrue(caps.uid)
            self.assertFalse(caps.option_bytes)

    def test_catalog_model_ranking_search_devices_and_capabilities(self):
        self.assertEqual(_model_rank("STM32F407xG", "STM32F407ZG"), 900)
        self.assertEqual(_model_rank("STM32F407xG", "STM32F407xG"), 1000)
        self.assertGreater(_model_rank("STM32F407xG", "F407ZG"), 700)
        self.assertEqual(_model_rank("STM32F407xG", "ZZZ"), 0)
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prof_dir = tmp / "profiles"
            prof_dir.mkdir()
            _write_path(prof_dir, "fake.json", _sample_fake_adapter_profile())
            chips = [
                _demo_chip(model="STM32F407xG", vendor="TestVendor"),
                _demo_chip(model="STM32F405RG", vendor="TestVendor"),
            ]

            class CountingAdapter:
                adapter_id = "fake"
                display_name = "Fake"
                supports_calls = 0

                def supports(self, chip, profile):
                    CountingAdapter.supports_calls += 1
                    return profile.adapter_id == self.adapter_id

                def read(self, target, chip, profile):
                    from emberdap.support.interfaces import OptionByteResult
                    return OptionByteResult([])

                def write(self, target, chip, profile, words, *, flm_path=None, reset_after=True):
                    from emberdap.support.interfaces import OptionByteResult
                    return OptionByteResult(words)

                def read_source(self, chip, profile):
                    return "fake"

            reg = SupportRegistry.from_directories(
                [FakeLoader(chips)], [CountingAdapter()], [prof_dir], [], tmp / "cache",
            )
            reg.load_pack(tmp / "x.pack")
            db = PackChipDatabase(reg)
            self.assertEqual(len(db.devices()), 2)
            found = db.search_models("F407ZG")
            self.assertEqual(found[0].model, "STM32F407xG")
            self.assertEqual(db.find("STM32F407xG")[0].model, "STM32F407xG")
            self.assertEqual([c.model for c in db.search("F407")], ["STM32F407xG"])
            stats = db.stats()
            self.assertEqual(stats, {"vendors": 1, "series": 1, "models": 2})
            self.assertEqual(db.vendors(), ["TestVendor"])
            self.assertEqual(db.series("TestVendor"), ["TEST Series"])
            self.assertIsNotNone(db.chip_for("TestVendor", "TEST Series", "STM32F407xG"))
            chip = db.find("STM32F407xG")[0]
            CountingAdapter.supports_calls = 0
            caps = db.capabilities(chip)
            self.assertEqual(CountingAdapter.supports_calls, 1)
            self.assertTrue(caps.option_bytes)
            self.assertEqual(caps.adapter, "fake")
            details = db.profile_details()
            self.assertEqual(len(details), 1)
            self.assertEqual(details[0]["device_count"], 2)
            self.assertEqual(details[0]["name"], "FakePack")
            self.assertIn("supported_count", details[0])

    def test_profile_scan_jsonc_skip_templates_and_hidden_dirs(self):
        minimal = _sample_minimal_profile("minimal_jsonc")
        template_like = _sample_minimal_profile("template_should_not_load")
        hidden_like = _sample_minimal_profile("hidden_should_not_load")
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            prof_dir = tmp / "profiles"
            sub = prof_dir / "Vendor" / "Series"
            sub.mkdir(parents=True)
            _write_path(sub, "sample.jsonc", minimal, jsonc_prefix="// jsonc comment\n")
            _write_path(prof_dir, "_template.jsonc", template_like)
            _write_path(prof_dir, ".hidden.json", hidden_like)
            _write_path(prof_dir / ".hidden_dir", "secret.json",
                        _sample_minimal_profile("hidden_dir_should_not_load"))
            self.assertEqual([p.name for p in iter_profile_files(prof_dir)],
                             ["sample.jsonc"])
            self.assertEqual([p.name for p in collect_profile_files([prof_dir])],
                             ["sample.jsonc"])
            reg = SupportRegistry.from_directories([], [], [prof_dir], [], tmp / "cache")
            self.assertEqual([p.path.name for p in reg.profiles], ["sample.jsonc"])
            self.assertEqual(reg.profiles[0].id, "minimal_jsonc")
            self.assertEqual(reg.errors, [])
            # SupportPackManager must use the same recursive scan/filter and
            # include .jsonc files in its database cache key.
            packs_dir = tmp / "packs"
            packs_dir.mkdir()
            with patch.dict(os.environ, {"EMBERDAP_HOME": str(tmp / "home")}):
                manager = SupportPackManager(
                    packs_dir=packs_dir,
                    cache_dir=tmp / "cache2",
                    profile_dirs=[prof_dir],
                )
                db1 = manager.database()
                names = {p.path.name for p in db1.registry.profiles}
                self.assertEqual(names, {"sample.jsonc"})
                self.assertIs(manager.database(), db1)
                changed = _sample_minimal_profile("minimal_jsonc_changed")
                _write_path(sub, "sample.jsonc", changed, jsonc_prefix="// changed\n")
                stat = (sub / "sample.jsonc").stat()
                os.utime(sub / "sample.jsonc",
                         ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000))
                db2 = manager.database()
                self.assertIsNot(db2, db1)
                self.assertEqual(
                    {p.id for p in db2.registry.profiles},
                    {"minimal_jsonc_changed"},
                )


class ProfileSchemaV2Tests(unittest.TestCase, _RejectMixin):
    def test_jsonc_comments_and_strings(self):
        text = r'''
        // line comment: 中文注释
        {
          /* block comment
             with // markers and /* nested-looking text */
          "schema_version": 2,
          "id": "jsonc_demo",
          "adapter": "memory_mapped",
          "match": {"vendors": ["Vendor/*x*//"], "families": ["FAM//1"]},
          "uid": {"address": "0x1000", "length_bytes": 4},
          "option_bytes": [{
            "name": "OB",
            "description": "URL: http://example.invalid/*not-comment*/ // tail",
            "width_bits": 8,
            "offset": "0x0",
            "stores_complement": false,
            "fields": [{
              "name": "X", "type": "integer", "bit_range": [0, 0],
              "default": "1", "description": "quote \" // still string"
            }]
          }],
          "memory_mapped": {
            "base_address": "0x2000", "size_bytes": 8, "program_method": "direct"
          }
        }
        '''
        stripped = strip_jsonc_comments(text)
        self.assertNotIn("line comment", stripped)
        self.assertNotIn("block comment", stripped)
        parsed = json.loads(stripped)
        self.assertEqual(parsed["match"]["vendors"], ["Vendor/*x*//"])
        self.assertEqual(
            parsed["option_bytes"][0]["description"],
            "URL: http://example.invalid/*not-comment*/ // tail",
        )
        self.assertEqual(
            parsed["option_bytes"][0]["fields"][0]["description"],
            'quote " // still string',
        )
        self.assertEqual(json.loads(strip_jsonc_comments('{"a":1/*x*/,"b":2}')),
                         {"a": 1, "b": 2})
        with self.assertRaises(ValueError):
            strip_jsonc_comments('{"a": 1 /* unclosed')
        with self.assertRaises(ValueError):
            strip_jsonc_comments('{"a": "unclosed')
        with tempfile.TemporaryDirectory() as td:
            path = _write_path(Path(td), "demo.jsonc", text)
            cfg = load_option_config(path)
            self.assertEqual(cfg.id, "jsonc_demo")
            self.assertEqual(cfg.uid_address, 0x1000)
            self.assertEqual(cfg.uid_length_bytes, 4)
            self.assertEqual(cfg.option_bytes[0].description,
                             "URL: http://example.invalid/*not-comment*/ // tail")
            self.assertEqual(cfg.option_bytes[0].fields[0].description,
                             'quote " // still string')
            self.assertEqual(cfg.memory_mapped["program_method"], "direct")

    def test_loader_errors_include_path_and_reason(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            missing = tmp / "missing.json"
            with self.assertRaises(ProfileError) as cm:
                load_option_config(missing)
            self.assertEqual(cm.exception.path, str(missing))
            self.assertIn("不存在", cm.exception.reason)
            self.assertTrue(str(cm.exception).startswith(str(missing) + ": "))

            template = _write_path(tmp, "_template.jsonc", _sample_minimal_profile())
            with self.assertRaises(ProfileError):
                load_option_config(template)
            hidden = _write_path(tmp, ".hidden.json", _sample_minimal_profile())
            with self.assertRaises(ProfileError):
                load_option_config(hidden)
            other_ext = _write_path(tmp, "x.txt", _sample_minimal_profile())
            with self.assertRaises(ProfileError):
                load_option_config(other_ext)

            bad_json = _write_path(tmp, "syntax.json", '{"schema_version": 2,}')
            with self.assertRaises(ProfileError) as cm:
                load_option_config(bad_json)
            self.assertIn("JSON 语法错误", cm.exception.reason)

            unclosed_comment = _write_path(tmp, "comment.jsonc",
                                           '{"schema_version": 2 /* never closed')
            with self.assertRaises(ProfileError) as cm:
                load_option_config(unclosed_comment)
            self.assertIn("未闭合的块注释", cm.exception.reason)

            unclosed_string = _write_path(tmp, "string.jsonc",
                                          '{"schema_version": "2 }')
            with self.assertRaises(ProfileError) as cm:
                load_option_config(unclosed_string)
            self.assertIn("未闭合的字符串", cm.exception.reason)

            top_array = _write_path(tmp, "array.json", "[]")
            with self.assertRaises(ProfileError) as cm:
                load_option_config(top_array)
            self.assertIn("顶层必须是 JSON 对象", cm.exception.reason)
            with self.assertRaises(ProfileError):
                load_option_config(None)

    def test_template_jsonc_valid_covers_schema_and_not_loaded(self):
        template_path = ROOT / "profiles" / "_template.jsonc"
        self.assertTrue(template_path.is_file())
        self.assertFalse(is_profile_file(template_path))
        with self.assertRaises(ProfileError):
            load_option_config(template_path)
        text = template_path.read_text(encoding="utf-8")
        self.assertIn("//", text)
        self.assertIn("/*", text)
        self.assertNotIn("allow_verify_read_error", text)
        self.assertNotIn("旧", text)
        self.assertIn('"program_method": "direct"', text)
        self.assertIn('"flm"', text)
        self.assertIn('"address"', text)
        stripped = strip_jsonc_comments(text)
        data = json.loads(stripped)
        self.assertIsInstance(data, dict)
        self.assertEqual(set(data), {
            "schema_version", "id", "packs", "adapter", "match", "uid", "ap",
            "register_notes", "option_bytes", "memory_mapped",
            "register_sequence",
        })
        self.assertNotIn("address", data)
        self.assertNotIn("mask", data)
        self.assertNotIn("allow_verify_read_error", data["memory_mapped"])
        self.assertNotIn("register_notes", data["memory_mapped"])
        self.assertIn("ignore_verify_read_error_expression", data["memory_mapped"])
        self.assertIn("ignore_verify_read_error_expression", data["register_sequence"])
        all_keys: set[str] = set()
        ops: set[str] = set()
        types: set[str] = set()
        guard_kinds: set[str] = set()

        def walk(obj):
            if isinstance(obj, dict):
                for key, value in obj.items():
                    all_keys.add(key)
                    if key == "op":
                        ops.add(str(value))
                    if key == "type":
                        types.add(str(value))
                    if key == "kind":
                        guard_kinds.add(str(value))
                    walk(value)
            elif isinstance(obj, list):
                for item in obj:
                    walk(item)

        walk(data)
        required_keys = {
            "schema_version", "id", "packs", "adapter", "match", "vendors",
            "families", "models", "uid", "address", "length_bytes", "ap", "mask",
            "register_notes", "option_bytes", "name", "description", "width_bits",
            "offset", "stores_complement", "reserved", "fields", "type",
            "bit_range", "default", "choices", "value", "memory_mapped",
            "base_address", "size_bytes", "program_method", "write_width_bytes",
            "write_scope", "skip_ff_chunks", "erase_with_flm", "read_source_label",
            "write_result_note", "reset_after_write", "reset_delay_ms",
            "verify_readback", "ignore_verify_read_error_expression", "variables",
            "guards", "kind", "field", "source", "values", "message", "steps",
            "unlock", "erase", "before_programming", "after_each_write",
            "after_programming", "lock", "when_register", "unless_register",
            "when_expression", "unless_expression", "duration_ms",
            "timeout_seconds", "bits", "count", "var", "index_var", "body",
            "items", "then", "else", "value_expression", "register_sequence",
            "words", "write", "read_address", "write_address", "write_mask",
            "read_shift", "read_mask", "skip", "verify_mask", "word_index",
            "preserve",
        }
        self.assertEqual(required_keys - all_keys, set())
        self.assertNotIn("allow_verify_read_error", all_keys)
        self.assertEqual(ops, {
            "write", "set_bits", "clear_bits", "wait_until", "check", "delay",
            "nop", "fail", "set", "read_reg", "if", "repeat", "for_each",
            "write_word",
        })
        self.assertEqual(types, {"enum", "bool", "integer"})
        self.assertEqual(guard_kinds, {"field", "register_bits"})
        self.assertEqual(data["schema_version"], 2)
        with tempfile.TemporaryDirectory() as td:
            reg = SupportRegistry.from_directories(
                [], [], [ROOT / "profiles"], [], Path(td) / "cache",
            )
            names = [p.path.name for p in reg.profiles]
            self.assertNotIn("_template.jsonc", names)
            rels = {
                p.path.resolve().relative_to((ROOT / "profiles").resolve()).as_posix()
                for p in reg.profiles
            }
            self.assertTrue(set(_CURATED_PROFILE_FILES) <= rels)
            self.assertEqual(len(reg.profiles), len({p.id for p in reg.profiles}))
            self.assertEqual(reg.errors, [])

    def test_builtin_profile_layout_packs_and_canonical_keys(self):
        profiles_dir = ROOT / "profiles"
        expected = {
            "STMicroelectronics/STM32F4": [
                "stm32f4_STM32F401xx_OPT.json",
                "stm32f4_STM32F40xxx_41xxx_OPT.json",
                "stm32f4_STM32F410xx_412xx_OPT.json",
                "stm32f4_STM32F411xx_OPT.json",
                "stm32f4_STM32F413xx_423xx_OPT.json",
                "stm32f4_STM32F42xxx_43xxx_OPT.json",
                "stm32f4_STM32F446xx_OPT.json",
                "stm32f4_STM32F469xx_479xx_OPT.json",
            ],
            "STMicroelectronics/STM32H7": ["stm32h7_opt.json"],
            "ArteryTek/AT32F435_437": ["at32f437_usd.json"],
            "ArteryTek/AT32F45x": ["at32f455_usd.json"],
            "GigaDevice/GD32H7": ["gd32h7_opt.json"],
        }
        expected_packs = {
            "STMicroelectronics/STM32F4": ["Keil.STM32F4xx_DFP"],
            "STMicroelectronics/STM32H7": ["Keil.STM32H7xx_DFP"],
            "ArteryTek/AT32F435_437": ["ArteryTek.AT32F435_437_DFP"],
            "ArteryTek/AT32F45x": ["ArteryTek.AT32F45x_DFP"],
            "GigaDevice/GD32H7": [
                "GigaDevice.GD32H7xx_DFP",
                "GigaDevice.GD32H73x_75x_DFP",
                "GigaDevice.GD32H75E_DFP",
                "GigaDevice.GD32H77x_78x_DFP",
            ],
        }
        actual = [
            p.relative_to(profiles_dir).as_posix()
            for p in iter_profile_files(profiles_dir)
        ]
        curated_paths = sorted(
            f"{folder}/{name}" for folder, names in expected.items() for name in names
        )
        self.assertTrue(set(curated_paths) <= set(actual))
        self.assertEqual(len(actual), len(set(actual)))
        with tempfile.TemporaryDirectory() as td:
            reg = SupportRegistry.from_directories(
                [], [], [profiles_dir], [], Path(td) / "cache",
            )
            self.assertEqual(reg.errors, [])
            self.assertEqual(len(reg.profiles), len(actual))
            ids = [p.id for p in reg.profiles]
            self.assertEqual(len(ids), len(set(ids)))
        for rel in actual:
            folder = str(Path(rel).parent).replace("\\", "/")
            path = profiles_dir / rel
            prof = load_option_config(path)
            self.assertEqual(prof.schema_version, 2, rel)
            if rel not in set(curated_paths):
                continue
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(raw["schema_version"], 2, rel)
            self.assertEqual(set(raw["match"]) <= {"vendors", "families", "models"},
                             True, rel)
            self.assertEqual(prof.id, path.stem, rel)
            self.assertEqual(prof.packs, expected_packs[folder], rel)
            self.assertEqual(raw["packs"], expected_packs[folder], rel)
            self.assertNotIn("mask", raw, rel)
            self.assertEqual(set(raw["uid"]), {"address", "length_bytes"}, rel)
            if prof.adapter_id == "stm32f4":
                self.assertGreater(prof.address, 0, rel)
                self.assertIn("address", raw, rel)
                self.assertNotIn("memory_mapped", raw, rel)
                self.assertNotIn("register_sequence", raw, rel)
            else:
                self.assertIsNone(prof.address, rel)
                self.assertNotIn("address", raw, rel)
            if prof.adapter_id == "memory_mapped":
                self.assertIn("memory_mapped", raw, rel)
                self.assertIn("base_address", raw["memory_mapped"], rel)
                self.assertIn("size_bytes", raw["memory_mapped"], rel)
                self.assertNotIn("register_sequence", raw, rel)
            if prof.adapter_id == "register_sequence":
                self.assertIn("register_sequence", raw, rel)
                self.assertIn("words", raw["register_sequence"], rel)
                self.assertNotIn("memory_mapped", raw, rel)
            ob_names = set()
            field_names = set()
            for ob in raw["option_bytes"]:
                self.assertLessEqual(
                    set(ob),
                    {"name", "description", "width_bits", "offset",
                     "stores_complement", "reserved", "fields"},
                    rel,
                )
                self.assertNotIn(ob["name"], ob_names, rel)
                ob_names.add(ob["name"])
                self.assertIsInstance(ob["width_bits"], int, rel)
                self.assertIsInstance(ob["stores_complement"], bool, rel)
                if "reserved" in ob:
                    self.assertIsInstance(ob["reserved"], str, rel)
                for field in ob["fields"]:
                    self.assertLessEqual(
                        set(field),
                        {"name", "type", "bit_range", "default",
                         "description", "choices"},
                        rel,
                    )
                    self.assertNotIn(field["name"], field_names, rel)
                    field_names.add(field["name"])
                    self.assertIn(field["type"], ("enum", "bool", "integer"), rel)
                    self.assertEqual(len(field["bit_range"]), 2, rel)
                    for choice in field.get("choices", []):
                        self.assertEqual(set(choice), {"value", "description"}, rel)
            if prof.adapter_id == "register_sequence":
                for word in prof.register_sequence["words"]:
                    self.assertTrue(
                        set(word) <= {
                            "read_address", "write_address", "write_mask",
                            "read_shift", "read_mask", "skip", "verify_readback",
                            "verify_mask", "when_expression", "unless_expression",
                            "when_register", "unless_register",
                        },
                        prof.path.name,
                    )

    def test_builtin_profile_data_fixes(self):
        at437 = load_option_config(
            ROOT / "profiles/ArteryTek/AT32F435_437/at32f437_usd.json")
        by_ob = {ob.name: ob for ob in at437.option_bytes}
        self.assertEqual(by_ob["DATA0"].fields[0].name, "DATA0")
        self.assertEqual(by_ob["DATA1"].fields[0].name, "DATA1")
        for i in range(8):
            ob = by_ob[f"QSPIKEY{i}"]
            self.assertEqual(ob.fields[0].name, f"QSPIKEY{i}")
            self.assertEqual(ob.fields[0].default, 0xFF)
            self.assertEqual(ob.fields[0].choices[0][0], 0xFF)
        reserved_names = [ob.name for ob in at437.option_bytes
                          if ob.name.startswith("RESERVED_")]
        self.assertEqual(len(reserved_names), 7)
        self.assertTrue(all(ob.reserved for ob in at437.option_bytes
                            if ob.name.startswith("RESERVED_")))

        at455 = load_option_config(
            ROOT / "profiles/ArteryTek/AT32F45x/at32f455_usd.json")
        by_ob = {ob.name: ob for ob in at455.option_bytes}
        for i in range(4):
            ob = by_ob[f"QSPIKEY{i}"]
            self.assertEqual(ob.fields[0].name, f"QSPIKEY{i}")
            self.assertEqual(ob.fields[0].default, 0xFF)

        for rel in (
            "STMicroelectronics/STM32F4/stm32f4_STM32F42xxx_43xxx_OPT.json",
            "STMicroelectronics/STM32F4/stm32f4_STM32F469xx_479xx_OPT.json",
        ):
            prof = load_option_config(ROOT / "profiles" / rel)
            names = {f.name for ob in prof.option_bytes for f in ob.fields}
            self.assertIn("nWPR", names)
            self.assertIn("nWPR_12_23", names)

    def test_unknown_top_level_fields_and_schema_version_rejected(self):
        data = _sample_profile()
        del data["schema_version"]
        self._assert_rejected(data, "schema_version")
        for value in (1, 3, True, "2"):
            data = _sample_profile()
            data["schema_version"] = value
            self._assert_rejected(data, "schema_version")
        for key in ("mask", "storage_size", "register_map", "unknown_key"):
            data = _sample_profile()
            data[key] = "FF"
            self._assert_rejected(data, key)

    def test_match_validation_and_canonical_matching(self):
        data = _sample_profile()
        del data["match"]
        self._assert_rejected(data, "match")
        data = _sample_profile()
        data["match"] = {}
        self._assert_rejected(data, "match")
        data = _sample_profile()
        data["match"] = {"vendors": []}
        self._assert_rejected(data, "match.vendors")
        data = _sample_profile()
        data["match"] = {"vendor": ["TestVendor"]}
        self._assert_rejected(data, "未知字段")
        data = _sample_profile()
        data["match"] = {"vendors": ["TestVendor"], "device": ["X"]}
        self._assert_rejected(data, "未知字段")
        data = _sample_profile()
        data["match"] = {"vendors": "TestVendor"}
        self._assert_rejected(data, "match.vendors")
        data = _sample_profile()
        data["match"] = {"families": [""]}
        self._assert_rejected(data, "match.families")

        with tempfile.TemporaryDirectory() as td:
            path = _write_path(Path(td), "m.json", _sample_profile())
            prof = load_option_config(path)
        self.assertEqual(prof.match, {"vendors": ["TestVendor"], "families": ["TESTFAM"]})
        chip = _demo_chip("TestVendor", "TESTFAM", "Series", "TESTCHIP1")
        self.assertTrue(prof.matches(chip))
        self.assertFalse(prof.matches(_demo_chip("Other", "TESTFAM", "Series", "X")))
        self.assertFalse(prof.matches(_demo_chip("TestVendor", "Other", "Series", "X")))
        data = _sample_profile()
        data["match"] = {"models": ["TESTCHIP*"]}
        with tempfile.TemporaryDirectory() as td:
            prof2 = load_option_config(_write_path(Path(td), "m2.json", data))
        self.assertTrue(prof2.matches(chip))
        self.assertFalse(prof2.matches(_demo_chip(model="OTHER")))

    def test_uid_and_ap_validation(self):
        for bad_uid in (
            {"addr": "0x1000", "size": 4},
            {"address": "0x1000"},
            {"address": "=0x1000", "length_bytes": 4},
            {"address": "0", "length_bytes": 4},
            {"address": "0x1000", "length_bytes": 0},
            {"address": "0x1000", "length_bytes": 4, "extra": 1},
            [],
        ):
            data = _sample_profile()
            data["uid"] = bad_uid
            self._assert_rejected(data, "uid")
        for bad_ap in (-1, 256, True, "0", 1.5):
            data = _sample_profile()
            data["ap"] = bad_ap
            self._assert_rejected(data, "ap")
        data = _sample_profile()
        data["packs"] = "NotAList"
        self._assert_rejected(data, "packs")
        data = _sample_profile()
        data["packs"] = ["bad pack"]
        self._assert_rejected(data, "packs[0]")
        data = _sample_profile()
        data["packs"] = ["A.Pack", "A.Pack"]
        self._assert_rejected(data, "packs[1]")
        data = _sample_profile()
        data["id"] = ""
        self._assert_rejected(data, "id")
        data = _sample_profile()
        data["id"] = "bad id"
        self._assert_rejected(data, "id")
        data = _sample_profile()
        data["register_notes"] = "note"
        self._assert_rejected(data, "register_notes")
        data = _sample_profile()
        data["register_notes"] = [1]
        self._assert_rejected(data, "register_notes[0]")

    def test_option_bytes_and_fields_validation(self):
        mutations = [
            (lambda d: d["option_bytes"].__setitem__(0, "x"), "option_bytes[0]"),
            (lambda d: d["option_bytes"][0].__setitem__("unknown", 1), "未知字段"),
            (lambda d: d["option_bytes"][1].__setitem__("name", "OB0"), "名称重复"),
            (lambda d: d["option_bytes"][0].__setitem__("width_bits", 24), "width_bits"),
            (lambda d: d["option_bytes"][0].__setitem__("width_bits", True), "width_bits"),
            (lambda d: d["option_bytes"][1].__setitem__("stores_complement", "yes"),
             "stores_complement"),
            (lambda d: d["option_bytes"][0].__setitem__("stores_complement", True),
             "stores_complement"),
            (lambda d: d["option_bytes"][0].__setitem__("offset", -1), "offset"),
            (lambda d: d["option_bytes"][0].__setitem__("reserved", 1), "reserved"),
            (lambda d: d["option_bytes"][0].pop("fields"), "fields"),
            (lambda d: d["option_bytes"][0].__setitem__("fields", {}), "fields"),
            (lambda d: d["option_bytes"][0].__setitem__("description", 1),
             "description"),
            (lambda d: d["option_bytes"][0]["fields"].append({
                "name": "BAD NAME", "type": "integer", "bit_range": [0, 0],
                "default": "0"}), "标识符"),
            (lambda d: d["option_bytes"][1]["fields"][0].__setitem__("name", "MODE"),
             "字段名重复"),
            (lambda d: d["option_bytes"][0]["fields"].append({
                "name": "EXTRA", "type": "integer", "bit_range": [3, 2],
                "default": "0"}), "重叠"),
            (lambda d: d["option_bytes"][0]["fields"][0].__setitem__(
                "bit_range", [7, 0]), "重叠"),
            (lambda d: d["option_bytes"][0]["fields"][0].__setitem__(
                "bit_range", [7, 8]), "msb >= lsb"),
            (lambda d: d["option_bytes"][0]["fields"][0].__setitem__(
                "bit_range", [16, 8]), "超出"),
            (lambda d: d["option_bytes"][0]["fields"][0].__setitem__(
                "bit_range", [15]), "bit_range"),
            (lambda d: d["option_bytes"][0]["fields"][0].__setitem__(
                "bit_range", [15, 8.0]), "bit_range"),
            (lambda d: d["option_bytes"][0]["fields"][0].__setitem__(
                "bit_range", [True, 8]), "bit_range"),
            (lambda d: d["option_bytes"][0]["fields"][0].__setitem__("type", "edit"),
             "type"),
            (lambda d: d["option_bytes"][0]["fields"][1].__setitem__(
                "bit_range", [2, 1]), "bool"),
            (lambda d: d["option_bytes"][0]["fields"][0].__setitem__("default", "0x100"),
             "default"),
            (lambda d: d["option_bytes"][0]["fields"][0].__setitem__("default", "0x54"),
             "choices"),
            (lambda d: d["option_bytes"][0]["fields"][0].pop("choices"), "choices"),
            (lambda d: d["option_bytes"][0]["fields"][0]["choices"][0].__setitem__(
                "value", "0x100"), "value"),
            (lambda d: d["option_bytes"][0]["fields"][0]["choices"].append(
                {"value": "0xAA", "description": "dup"}), "重复"),
            (lambda d: d["option_bytes"][0]["fields"][0]["choices"][0].__setitem__(
                "data", "0xAA"), "未知字段"),
            (lambda d: d["option_bytes"][0]["fields"][0]["choices"][0].pop(
                "description"), "description"),
            (lambda d: d["option_bytes"][0]["fields"][0].__setitem__("desc", "x"),
             "未知字段"),
            (lambda d: d["option_bytes"][0]["fields"][0].__setitem__("bits", [15, 8]),
             "未知字段"),
            (lambda d: d["option_bytes"][0]["fields"][0].__setitem__(
                "options", []), "未知字段"),
            (lambda d: d["option_bytes"][0]["fields"][0].pop("default"), "default"),
        ]
        for mutate, needle in mutations:
            data = _sample_profile()
            mutate(data)
            with self.subTest(needle=needle):
                self._assert_rejected(data, needle)

    def test_adapter_section_and_memory_mapped_validation(self):
        mutations = [
            (lambda d: d.pop("memory_mapped"), "memory_mapped"),
            (lambda d: d.__setitem__("address", "0x1000"), "address"),
            (lambda d: d["memory_mapped"].pop("base_address"), "base_address"),
            (lambda d: d["memory_mapped"].pop("size_bytes"), "size_bytes"),
            (lambda d: d["memory_mapped"].__setitem__("base", "0x1"), "未知字段"),
            (lambda d: d["memory_mapped"].__setitem__("size", 16), "未知字段"),
            (lambda d: d["memory_mapped"].__setitem__("program_method", "fast"),
             "program_method"),
            (lambda d: d["memory_mapped"].__setitem__("write_width_bytes", 3),
             "write_width_bytes"),
            (lambda d: d["memory_mapped"].__setitem__("write_scope", "option_offsets"),
             "write_scope"),
            (lambda d: d["memory_mapped"].__setitem__("size_bytes", 0), "size_bytes"),
            (lambda d: d["memory_mapped"].__setitem__("size_bytes", "16"),
             "size_bytes"),
            (lambda d: d["memory_mapped"].__setitem__("base_address", "0"),
             "base_address"),
            (lambda d: d["memory_mapped"].__setitem__("base_address", "=0x1"),
             "base_address"),
            (lambda d: d["memory_mapped"].__setitem__("allow_verify_read_error", True),
             "未知字段"),
            (lambda d: d["memory_mapped"].__setitem__("write_mode", "flm"), "未知字段"),
            (lambda d: d["memory_mapped"].__setitem__("write_unit", 2), "未知字段"),
            (lambda d: d["memory_mapped"].__setitem__("write_offsets", "all"),
             "未知字段"),
            (lambda d: d["memory_mapped"].__setitem__("skip_chunk_if_ff", True),
             "未知字段"),
            (lambda d: d["memory_mapped"].__setitem__("erase_via_flm", True),
             "未知字段"),
            (lambda d: d["memory_mapped"].__setitem__("read_source", "x"),
             "未知字段"),
            (lambda d: d["memory_mapped"].__setitem__("write_detail", "x"),
             "未知字段"),
            (lambda d: d["memory_mapped"].__setitem__("reset", True), "未知字段"),
            (lambda d: d["memory_mapped"].__setitem__("verify", True), "未知字段"),
            (lambda d: d["option_bytes"][0].pop("offset"), "offset"),
            (lambda d: d["option_bytes"][0].__setitem__("offset", "0x2"), "重叠"),
            (lambda d: d["option_bytes"][1].__setitem__("offset", "0xF"), "超出"),
            (lambda d: d["memory_mapped"]["steps"].__setitem__("program_before", []),
             "未知字段"),
            (lambda d: d["memory_mapped"]["steps"].__setitem__("nope", []), "未知字段"),
            (lambda d: d["memory_mapped"].__setitem__("steps", []), "steps"),
            (lambda d: d["memory_mapped"].__setitem__("variables", {"bad name": "1"}),
             "variables"),
            (lambda d: d["memory_mapped"].__setitem__("variables", {"words": "1"}),
             "保留名"),
            (lambda d: d["memory_mapped"].__setitem__("variables", {"x": "1 +"}),
             "语法错误"),
            (lambda d: d["memory_mapped"].__setitem__(
                "ignore_verify_read_error_expression", "1 +"), "语法错误"),
            (lambda d: d["memory_mapped"].__setitem__("reset_delay_ms", -1),
             "reset_delay_ms"),
            (lambda d: d["memory_mapped"].__setitem__("reset_delay_ms", True),
             "reset_delay_ms"),
            (lambda d: d["memory_mapped"].__setitem__("read_source_label", ""),
             "read_source_label"),
        ]
        for mutate, needle in mutations:
            data = _sample_profile()
            mutate(data)
            with self.subTest(needle=needle):
                self._assert_rejected(data, needle)

    def test_register_sequence_validation(self):
        valid = _sample_register_profile()
        with tempfile.TemporaryDirectory() as td:
            cfg = load_option_config(_write_path(Path(td), "r.json", valid))
            self.assertEqual(cfg.register_sequence["words"][0]["read_address"], "0x40000010")
        mutations = [
            (lambda d: d.pop("register_sequence"), "register_sequence"),
            (lambda d: d.__setitem__("address", "0x1000"), "address"),
            (lambda d: d["register_sequence"].pop("words"), "words"),
            (lambda d: d["register_sequence"]["words"].pop(), "数量"),
            (lambda d: d["register_sequence"].__setitem__("words", []), "数量"),
            (lambda d: d["register_sequence"].__setitem__("write_mode", "x"), "未知字段"),
            (lambda d: d["register_sequence"]["words"][0].__setitem__("read", "0x1"),
             "未知字段"),
            (lambda d: d["register_sequence"]["words"][0].__setitem__("write", "0x1"),
             "未知字段"),
            (lambda d: d["register_sequence"]["words"][0].__setitem__("mask", "0x1"),
             "未知字段"),
            (lambda d: d["register_sequence"]["words"][0].__setitem__("shift", 1),
             "未知字段"),
            (lambda d: d["register_sequence"]["words"][0].__setitem__("verify", False),
             "未知字段"),
            (lambda d: d["register_sequence"]["words"][0].pop("read_address"),
             "read_address"),
            (lambda d: d["register_sequence"]["words"][0].pop("write_address"),
             "write_address"),
            (lambda d: d["register_sequence"]["words"][0].__setitem__(
                "read_address", "0"), "read_address"),
            (lambda d: d["register_sequence"]["words"][0].__setitem__(
                "read_address", "=0x10"), "read_address"),
            (lambda d: d["register_sequence"]["words"][0].__setitem__(
                "write_mask", "0"), "write_mask"),
            (lambda d: d["register_sequence"]["words"][0].__setitem__("read_shift", 32),
             "read_shift"),
            (lambda d: d["register_sequence"]["words"][0].__setitem__(
                "verify_readback", "yes"), "verify_readback"),
            (lambda d: d["register_sequence"]["words"][0].__setitem__(
                "when_expr", "True"), "未知字段"),
            (lambda d: d["register_sequence"]["words"][0].__setitem__(
                "when", {"address": "0x1"}), "未知字段"),
            (lambda d: d["register_sequence"]["words"][0].__setitem__(
                "when_register", {"addr": "0x1", "mask": "0x1", "value": "0x1"}),
             "未知字段"),
            (lambda d: d["register_sequence"]["words"][0].__setitem__(
                "when_register", {"address": "0x1", "mask": "0x0"}),
             "when_register.mask"),
            (lambda d: d["register_sequence"]["words"][0].__setitem__(
                "when_register", {"address": "0x1", "mask": "0x1",
                                  "invert": "yes"}), "invert"),
            (lambda d: d["register_sequence"]["words"][1].__setitem__("skip", "yes"),
             "skip"),
            (lambda d: d["register_sequence"]["steps"].__setitem__("erase", []),
             "未知字段"),
            (lambda d: d["register_sequence"].__setitem__("program_before", []),
             "未知字段"),
            (lambda d: d["register_sequence"].__setitem__(
                "ignore_verify_read_error_expr", "True"), "未知字段"),
            (lambda d: d["register_sequence"].__setitem__("verify", True), "未知字段"),
        ]
        for mutate, needle in mutations:
            data = _sample_register_profile()
            mutate(data)
            with self.subTest(needle=needle):
                self._assert_rejected(data, needle)
        # A skipped word does not need read/write addresses.
        data = _sample_register_profile()
        data["register_sequence"]["words"][1] = {"skip": True}
        with tempfile.TemporaryDirectory() as td:
            cfg = load_option_config(_write_path(Path(td), "skip.json", data))
            self.assertTrue(cfg.register_sequence["words"][1]["skip"])

    def test_adapter_consistency_rules(self):
        # stm32f4 requires address and at least 2 option bytes, and rejects generic sections.
        data = _sample_fake_adapter_profile()
        data["adapter"] = "stm32f4"
        self._assert_rejected(data, "address")
        data = _sample_fake_adapter_profile()
        data["adapter"] = "stm32f4"
        data["address"] = "0x1FFFC000"
        self._assert_rejected(data, "2 个 option_bytes")
        data = _sample_fake_adapter_profile()
        data["adapter"] = "stm32f4"
        data["address"] = "0x1FFFC000"
        data["option_bytes"].append({
            "name": "OB1", "width_bits": 8,
            "fields": [{"name": "X", "type": "integer",
                        "bit_range": [7, 0], "default": "0"}],
        })
        data["memory_mapped"] = _sample_profile()["memory_mapped"]
        self._assert_rejected(data, "不允许")
        # Both generic sections present.
        data = _sample_profile()
        data["register_sequence"] = _sample_register_profile()["register_sequence"]
        self._assert_rejected(data, "不能同时出现")
        # No adapter rules.
        for extra in ({"option_bytes": _sample_profile()["option_bytes"]},
                      {"address": "0x1000"},
                      {"memory_mapped": _sample_profile()["memory_mapped"]}):
            data = _sample_minimal_profile()
            data.update(extra)
            with self.subTest(extra=list(extra)):
                self._assert_rejected(data, "未指定 adapter")
        # Custom adapter rules.
        data = _sample_fake_adapter_profile()
        data["memory_mapped"] = _sample_profile()["memory_mapped"]
        self._assert_rejected(data, "不接受")
        data = _sample_fake_adapter_profile()
        data.pop("option_bytes")
        self._assert_rejected(data, "option_bytes")
        # register_sequence requires section.
        data = _sample_fake_adapter_profile()
        data["adapter"] = "register_sequence"
        self._assert_rejected(data, "register_sequence")
        # memory_mapped requires section.
        data = _sample_fake_adapter_profile()
        data["adapter"] = "memory_mapped"
        self._assert_rejected(data, "memory_mapped")
        # Custom adapter may use top-level address.
        data = _sample_fake_adapter_profile()
        data["address"] = "0x1000"
        with tempfile.TemporaryDirectory() as td:
            cfg = load_option_config(_write_path(Path(td), "custom.json", data))
            self.assertEqual(cfg.address, 0x1000)

    def test_guard_validation(self):
        def guard_mut(fn):
            def mutate(d):
                fn(d["memory_mapped"]["guards"][0])
            return mutate

        def reg_mut(fn):
            def mutate(d):
                fn(d["memory_mapped"]["guards"][1])
            return mutate

        mutations = [
            (lambda d: d["memory_mapped"].__setitem__(
                "guards", [{"field": "MODE", "values": ["0x55"]}]), "kind"),
            (lambda d: d["memory_mapped"]["guards"][0].__setitem__("kind", "bogus"),
             "kind"),
            (lambda d: d["memory_mapped"]["guards"][0].__setitem__("type", "field"),
             "未知字段"),
            (guard_mut(lambda g: g.pop("field")), "field"),
            (guard_mut(lambda g: g.__setitem__("field", "MISSING")), "未定义字段"),
            (guard_mut(lambda g: g.__setitem__("source", "all")), "source"),
            (guard_mut(lambda g: g.__setitem__("values", [])), "values"),
            (guard_mut(lambda g: g.__setitem__("values", ["0x100"])), "values"),
            (guard_mut(lambda g: g.__setitem__("values", ["x"])), "values"),
            (guard_mut(lambda g: g.__setitem__("name", "MODE")), "未知字段"),
            (guard_mut(lambda g: g.__setitem__("message", "")), "message"),
            (reg_mut(lambda g: g.pop("mask")), "mask"),
            (reg_mut(lambda g: g.__setitem__("mask", "0")), "mask"),
            (reg_mut(lambda g: g.__setitem__("address", "0")), "address"),
            (reg_mut(lambda g: g.__setitem__("address", "=0x1")), "address"),
            (reg_mut(lambda g: g.__setitem__("value", "0x100000000")), "value"),
            (reg_mut(lambda g: g.__setitem__("addr", "0x1")), "未知字段"),
            (reg_mut(lambda g: g.pop("kind")), "kind"),
            (lambda d: d["memory_mapped"].__setitem__("guards", {}), "guards"),
        ]
        for mutate, needle in mutations:
            data = _sample_profile()
            mutate(data)
            with self.subTest(needle=needle):
                self._assert_rejected(data, needle)
        data = _sample_profile()
        data["memory_mapped"]["guards"][0]["source"] = "old"
        data["memory_mapped"]["guards"][0]["message"] = "custom"
        with tempfile.TemporaryDirectory() as td:
            cfg = load_option_config(_write_path(Path(td), "guard.json", data))
            self.assertEqual(cfg.memory_mapped["guards"][0]["source"], "old")

    def test_step_validation_and_op_whitelist(self):
        def set_step(step, phase="unlock"):
            def mutate(d):
                d["memory_mapped"]["steps"][phase] = [step]
            return mutate

        mutations = [
            (set_step("nope"), "步骤必须是对象"),
            (set_step({"op": "write_register", "address": "0x1", "value": "0x1"}),
             "不支持的 op"),
            (set_step({"op": "delay_ms", "ms": 1}), "不支持的 op"),
            (set_step({"address": "0x1"}), "op"),
            (set_step({"op": "write", "address": "0x1"}), "value"),
            (set_step({"op": "write", "value": "0x1"}), "address"),
            (set_step({"op": "write", "address": "0", "value": "0x1"}), "address"),
            (set_step({"op": "write", "address": "0x1", "value": "0x100000000"}),
             "value"),
            (set_step({"op": "write", "address": "0x1", "value": "0x1",
                       "when_expr": "True"}), "未知字段"),
            (set_step({"op": "write", "address": "0x1", "value": "0x1",
                       "when": {"address": "0x2", "mask": "0x1", "value": "0x1"}}),
             "未知字段"),
            (set_step({"op": "write", "address": "0x1", "value": "0x1",
                       "when_expression": "1 +"}), "语法错误"),
            (set_step({"op": "write", "address": "=0x1 +", "value": "0x1"}),
             "语法错误"),
            (set_step({"op": "write", "address": "abc", "value": "0x1"}), "address"),
            (set_step({"op": "write", "address": "0x1", "value": "=0x1",
                       "when_register": {"address": "0x2", "mask": "0x1",
                                         "value": "0x1", "invert": 1}}), "invert"),
            (set_step({"op": "write_word", "word_index": 2}), "word_index"),
            (set_step({"op": "write_word"}), "word_index"),
            (set_step({"op": "write_word", "word_index": True}), "word_index"),
            (set_step({"op": "write_word", "word_index": 0, "preserve": "yes"}),
             "preserve"),
            (set_step({"op": "write_word", "word_index": 0, "index": 0}), "未知字段"),
            (set_step({"op": "write_word", "word_index": 0, "mask": "0"}), "mask"),
            (set_step({"op": "set_bits", "address": "0x1"}), "bits"),
            (set_step({"op": "clear_bits", "address": "0x1"}), "bits"),
            (set_step({"op": "wait_until", "address": "0x1", "value": "0x0",
                       "timeout": 1}), "未知字段"),
            (set_step({"op": "wait_until", "address": "0x1", "value": "0x0",
                       "timeout_seconds": 0}), "timeout_seconds"),
            (set_step({"op": "check", "address": "0x1"}), "value"),
            (set_step({"op": "delay"}), "duration_ms"),
            (set_step({"op": "delay", "duration_ms": -1}), "duration_ms"),
            (set_step({"op": "delay", "duration_ms": 1, "ms": 1}), "未知字段"),
            (set_step({"op": "fail", "message": 1}), "message"),
            (set_step({"op": "nop", "value": 1}), "未知字段"),
            (set_step({"op": "set", "name": "x"}), "value"),
            (set_step({"op": "set", "name": "x", "value": "1",
                       "value_expression": "1"}), "不能同时"),
            (set_step({"op": "set", "name": "x", "value_expr": "1"}), "未知字段"),
            (set_step({"op": "set", "name": "words", "value": "1"}), "保留名"),
            (set_step({"op": "set", "name": "1x", "value": "1"}), "变量名"),
            (set_step({"op": "read_reg", "address": "0x1"}), "name"),
            (set_step({"op": "read_reg", "name": "v"}), "address"),
            (set_step({"op": "if", "then": []}), "条件"),
            (set_step({"op": "if", "when_expression": "True"}), "then"),
            (set_step({"op": "if", "when_expression": "True", "then": "x"}), "then"),
            (set_step({"op": "if", "when_expression": "True", "then": [],
                       "else": {}}), "else"),
            (set_step({"op": "repeat", "count": 1}), "body"),
            (set_step({"op": "repeat", "count": 1025, "body": []}), "count"),
            (set_step({"op": "repeat", "count": -1, "body": []}), "count"),
            (set_step({"op": "repeat", "count": 1, "times": 1, "body": []}),
             "未知字段"),
            (set_step({"op": "repeat", "count": 1, "var": "words", "body": []}),
             "保留名"),
            (set_step({"op": "for_each"}), "items"),
            (set_step({"op": "for_each", "items": 1, "body": []}), "items"),
            (set_step({"op": "for_each", "items": "1 +", "body": []}), "语法错误"),
            (set_step({"op": "for_each", "items": [], "items_expr": "x",
                       "body": []}), "未知字段"),
            (set_step({"op": "for_each", "items": [], "body": "x"}), "body"),
            (lambda d: d["memory_mapped"]["steps"]["unlock"].append({
                "op": "if", "when_expression": "True", "then": [
                    {"op": "bogus"}]}), "不支持的 op"),
        ]
        for mutate, needle in mutations:
            data = _sample_profile()
            mutate(data)
            with self.subTest(needle=needle):
                self._assert_rejected(data, needle)

        # Valid conditional/loop/if-step shapes load.
        data = _sample_profile()
        data["memory_mapped"]["steps"]["unlock"] = [
            {"op": "if", "when_expression": "True", "unless_expression": "False",
             "when_register": {"address": "0x1", "mask": "0x1", "value": "0x1"},
             "unless_register": {"address": "0x2", "mask": "0x2", "value": "0x2",
                                 "invert": True},
             "then": [{"op": "nop"}], "else": [{"op": "nop"}]},
            {"op": "repeat", "count": "=len(words)", "var": "i", "index_var": "idx",
             "body": [{"op": "write", "address": "=0x100 + idx", "value": "=i"}]},
            {"op": "for_each", "items": ["0x1", "0x2"], "var": "v",
             "body": [{"op": "nop"}]},
            {"op": "for_each", "items": "=range(2)", "var": "v",
             "body": [{"op": "nop"}]},
            {"op": "set", "name": "x", "value_expression": "1 << 2"},
            {"op": "set", "name": "y", "value": "=x + 1"},
            {"op": "read_reg", "name": "r", "address": "0x10"},
            {"op": "write_word", "word_index": 1, "address": "0x20",
             "mask": "0xFF", "preserve": True},
            {"op": "wait_until", "address": "0x1", "mask": "0x1", "value": "0x0",
             "timeout_seconds": 1.5, "message": "等待"},
            {"op": "check", "address": "0x1", "mask": "0x1", "value": "0x0"},
            {"op": "delay", "duration_ms": "=1 + 1"},
            {"op": "fail", "message": "失败"},
            {"op": "nop"},
        ]
        with tempfile.TemporaryDirectory() as td:
            cfg = load_option_config(_write_path(Path(td), "steps.json", data))
            self.assertEqual(len(cfg.memory_mapped["steps"]["unlock"]), 13)

    def test_dataclass_field_helpers_and_removed_attributes(self):
        field = OptionField(
            name="RDP", type="enum", bit_range=[15, 8], default=0xAA,
            description="desc", choices=[(0xAA, "A")],
        )
        self.assertEqual(field.lo, 8)
        self.assertEqual(field.msb, 15)
        self.assertEqual(field.lsb, 8)
        self.assertEqual(field.width, 8)
        self.assertEqual(field.mask, 0xFF00)
        self.assertEqual(field.decode(0xAA00), 0xAA)
        self.assertEqual(field.encode(0xFFFF, 0x55), 0x55FF)
        # bits outside bit_range are masked by encode
        self.assertEqual(field.encode(0, 0x1FF), 0xFF00)

        with tempfile.TemporaryDirectory() as td:
            cfg = load_option_config(_write_path(Path(td), "a.json", _sample_profile()))
        self.assertEqual(cfg.option_bytes[0].description, "选项字0")
        self.assertEqual(cfg.option_bytes[0].width_bits, 16)
        self.assertFalse(cfg.option_bytes[0].stores_complement)
        self.assertEqual(cfg.option_bytes[1].reserved, "保留说明")
        self.assertTrue(cfg.option_bytes[1].stores_complement)
        self.assertEqual(cfg.register_notes, ["MAP0"])
        self.assertEqual(cfg.uid_address, 0x1000)
        self.assertEqual(cfg.uid_length_bytes, 4)
        self.assertEqual(cfg.option_bytes[0].fields[0].type, "enum")
        self.assertEqual(cfg.option_bytes[0].fields[0].bit_range, [15, 8])
        self.assertEqual(cfg.option_bytes[0].fields[0].choices,
                         [(0xAA, "A"), (0x55, "B")])
        self.assertEqual(cfg.option_bytes[0].fields[0].description, "模式")
        for removed in ("extra", "mask", "byte_size", "words_to_bytes",
                        "bytes_to_words"):
            self.assertFalse(hasattr(cfg, removed), removed)
        for removed in ("desc", "size", "requires_inverse", "meta"):
            self.assertFalse(hasattr(cfg.option_bytes[0], removed), removed)
        for removed in ("ftype", "bits", "options", "desc"):
            self.assertFalse(hasattr(cfg.option_bytes[0].fields[0], removed), removed)

        values = [{"MODE": 0x55, "FLAG": 0, "NUM": 0x2}, {"DATA0": 0x12}]
        words = cfg.compose(values)
        self.assertEqual(words[0], 0x5508)
        self.assertEqual(words[1], 0x12)
        decoded = cfg.decode(words)
        self.assertEqual(decoded[0], {"MODE": 0x55, "FLAG": 0, "NUM": 0x2})
        self.assertEqual(decoded[1], {"DATA0": 0x12})
        defaults = cfg.compose([{}, {}])
        # MODE 0xAA<<8=0xAA00, FLAG 1<<1=2, NUM 3<<2=0xC => 0xAA0E.
        self.assertEqual(defaults, [0xAA0E, 0xFF])


class AdapterTests(unittest.TestCase):
    def _profile(self, rel: str):
        prof = load_option_config(ROOT / "profiles" / rel)
        return prof

    def test_profiles_load_and_match(self):
        f4 = self._profile("STMicroelectronics/STM32F4/stm32f4_STM32F40xxx_41xxx_OPT.json")
        self.assertEqual(f4.adapter_id, "stm32f4")
        self.assertEqual(f4.address, 0x1FFFC000)
        self.assertTrue(f4.matches(_demo_chip("STM32(意法半导体)", "STM32F407",
                                              "STM32F4 Series", "STM32F407VG")))
        h7 = self._profile("STMicroelectronics/STM32H7/stm32h7_opt.json")
        self.assertEqual(h7.word_count, 9)
        self.assertIsNone(h7.address)
        at = self._profile("ArteryTek/AT32F45x/at32f455_usd.json")
        self.assertEqual(at.adapter_id, "memory_mapped")
        self.assertEqual(at.word_count, 22)
        self.assertEqual(at.option_bytes[0].offset, 0)
        self.assertEqual(at.memory_mapped["base_address"], "0x1FFFF800")
        gd = self._profile("GigaDevice/GD32H7/gd32h7_opt.json")
        self.assertEqual(gd.adapter_id, "register_sequence")
        self.assertEqual(gd.word_count, 6)
        values = [{"BOR_TH": 1}] + [{} for _ in gd.option_bytes[1:]]
        words = gd.compose(values)
        self.assertEqual(words[0] & 0xC, 0x4)
        self.assertGreater(words[0], 0xFFFF)

    def test_stm32f4_adapter_basic_and_helpers(self):
        adapter = Stm32F4OptionAdapter()
        prof = self._profile("STMicroelectronics/STM32F4/stm32f4_STM32F40xxx_41xxx_OPT.json")
        chip = _demo_chip("STM32(意法半导体)", "STM32F407", "STM32F4 Series", "STM32F407VG")
        chip = ChipInfo(**{**chip.__dict__, "adapter_id": "stm32f4"})
        self.assertTrue(adapter.supports(chip, prof))
        t = FakeRegsTarget()
        t.bytes_mem.update({
            0x40023C14: 0xED, 0x40023C15: 0xAA,
            0x40023C16: 0xFF, 0x40023C17: 0x0F,
        })
        res = adapter.read(t, chip, prof)
        self.assertEqual(res.words, [0xAAED, 0x0FFF])
        self.assertEqual(res.raw, bytes.fromhex("ed aaff0f".replace(" ", "")))
        self.assertIn("OPTCR", res.detail)
        words, raw = read_stm32f4_option_words(t, prof)
        self.assertEqual(words, [0xAAED, 0x0FFF])
        self.assertEqual(raw, bytes([0xED, 0xAA, 0xFF, 0x0F]))
        self.assertEqual(stm32f4_words_to_bytes([0xAAE0, 0x0FFF]),
                         bytes.fromhex("e0aaff0f"))
        self.assertEqual(stm32f4_bytes_to_words(bytes.fromhex("e0aaff0f"), 2),
                         [0xAAE0, 0x0FFF])
        self.assertTrue(is_stm32f4_opt_flm("STM32F40xxx_41xxx_OPT.FLM"))
        self.assertFalse(is_stm32f4_opt_flm("STM32F1xx_OPT.FLM"))
        self.assertIn("0x40023c14", adapter.read_source(chip, prof).lower())

        # Defaults match canonical expected OPTCR words.
        defaults = prof.compose([{}, {}])
        self.assertEqual(defaults, [0xAAEC, 0x0FFF])

        # Direct OPTCR write path when RDP changes (0xBB -> 0xAA).
        class OptcrTarget(FakeRegsTarget):
            def __init__(self):
                super().__init__()
                self.regs[0x40023C14] = (0x0FFF << 16) | 0xBB00
                self.regs[0x40023C0C] = 0
                self.regs[0x40023C08] = 0

            def write_memory(self, addr, value):
                if addr == 0x40023C08:
                    self.regs[addr] = value
                    return
                if addr == 0x40023C14 and (value & 2):
                    self.regs[addr] = value & ~2
                    return
                self.regs[addr] = value

        t2 = OptcrTarget()
        new_words = [0xAAEC, 0x0FFF]
        out = write_stm32f4_option_words(t2, prof, new_words, "dummy_OPT.FLM",
                                         chip, reset_after=False)
        # Relocking sets OPTCR.OPTLCK (bit 0), which is outside the mask.
        self.assertEqual(out, [0xAAED, 0x0FFF])
        self.assertEqual(t2.regs[0x40023C14] & 1, 1)  # relocked

        # Same RDP level uses the OPT FLM ProgramPage path.
        class FakeOptAlgo:
            sectors = []
            page_size = 4

        class FakeOptFP:
            def __init__(self, tgt, algo, rambase=0, ramsize=0):
                self.tgt = tgt

            def program_page(self, addr, data):
                self.tgt.regs[0x40023C14] = int.from_bytes(data[:4], "little") & STM32F4_OPTCR_MASK

        t3 = FakeRegsTarget()
        t3.regs[0x40023C14] = (0x0FFF << 16) | 0xAAEC
        with patch("emberdap.flm.parse_flm", return_value=FakeOptAlgo()), \
             patch("emberdap.flash_runner.FlashProgrammer", FakeOptFP):
            out3 = write_stm32f4_option_words(t3, prof, new_words, "dummy_OPT.FLM",
                                              chip, reset_after=False)
        self.assertEqual(out3, [0xAAEC, 0x0FFF])
        self.assertEqual(t3.regs[0x40023C14], 0x0FFFAAEC)

        # RDP Level 2 refuses writes.
        t4 = FakeRegsTarget()
        t4.regs[0x40023C14] = 0xCC << 8
        with self.assertRaisesRegex(RuntimeError, "Level 2"):
            write_stm32f4_option_words(t4, prof, new_words, "dummy_OPT.FLM",
                                       chip, reset_after=False)

    def test_stm32h7_adapter_dual_bank(self):
        adapter = GenericRegisterOptionAdapter()
        prof = self._profile("STMicroelectronics/STM32H7/stm32h7_opt.json")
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
        prof = self._profile("STMicroelectronics/STM32H7/stm32h7_opt.json")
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
        prof = self._profile("STMicroelectronics/STM32H7/stm32h7_opt.json")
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
        prof = self._profile("STMicroelectronics/STM32H7/stm32h7_opt.json")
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

    def test_at32f455_adapter_roundtrip(self):
        adapter = GenericMemoryOptionAdapter()
        prof = self._profile("ArteryTek/AT32F45x/at32f455_usd.json")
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
        self.assertTrue(prof.option_bytes[0].stores_complement)

    def test_at32f455_refuses_high_level_protection(self):
        adapter = GenericMemoryOptionAdapter()
        prof = self._profile("ArteryTek/AT32F45x/at32f455_usd.json")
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
        prof = self._profile("ArteryTek/AT32F435_437/at32f437_usd.json")
        self.assertEqual(prof.adapter_id, "memory_mapped")
        self.assertIsNone(prof.address)
        self.assertEqual(prof.memory_mapped["base_address"], "0x1FFFC000")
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

    def test_generic_memory_erase_state_ff_ff_exception(self):
        prof = load_option_config(ROOT / "profiles/ArteryTek/AT32F45x/at32f455_usd.json")
        # DATA0 is an 8-bit complement byte at offset 0x4.
        image = bytearray(b"\xff" * 96)
        _apply_words(prof, image, [0xA5, 0xFF, 0xFF])
        self.assertEqual(image[0:2], bytes([0xA5, 0x5A]))
        self.assertEqual(image[4:6], bytes([0xFF, 0xFF]))
        self.assertEqual(_logical_words(prof, bytes(image))[2], 0xFF)
        image2 = bytearray(b"\x00\x00" + b"\xff" * 94)
        _apply_words(prof, image2, [0xA5, 0xFF, 0x12])
        self.assertEqual(image2[4:6], bytes([0x12, 0xED]))
        image3 = bytearray(b"\x00\x00" + b"\xff" * 94)
        image3[4:6] = b"\x00\x00"
        _apply_words(prof, image3, [0xA5, 0xFF, 0xFF])
        self.assertEqual(image3[4:6], bytes([0xFF, 0x00]))

    def test_generic_memory_adapter_supports_requires_section_keys(self):
        adapter = GenericMemoryOptionAdapter()
        chip = _demo_chip("TestVendor", "TESTFAM", "Series", "TESTCHIP1",
                          adapter_id="memory_mapped")
        data = _sample_profile()
        with tempfile.TemporaryDirectory() as td:
            prof = load_option_config(_write_path(Path(td), "s.json", data))
        self.assertTrue(adapter.supports(chip, prof))
        broken = OptionConfig(
            path=prof.path, schema_version=2, id="b", adapter_id="memory_mapped",
            match=prof.match, option_bytes=prof.option_bytes,
            memory_mapped={"base_address": "0x1FFFC000"},
        )
        self.assertFalse(adapter.supports(chip, broken))
        broken2 = OptionConfig(
            path=prof.path, schema_version=2, id="b", adapter_id="memory_mapped",
            match=prof.match, option_bytes=prof.option_bytes,
            memory_mapped=None,
        )
        self.assertFalse(adapter.supports(chip, broken2))

    def test_generic_memory_adapter_flm_mode(self):
        with tempfile.TemporaryDirectory() as td:
            data = {
                "schema_version": 2,
                "id": "flm_test",
                "adapter": "memory_mapped",
                "match": {"vendors": ["TestVendor"]},
                "option_bytes": [{
                    "name": "FAP", "width_bits": 8, "stores_complement": True,
                    "offset": "0x0",
                    "fields": [{
                        "name": "FAP", "type": "integer", "bit_range": [7, 0],
                        "default": "0xA5",
                    }],
                }],
                "memory_mapped": {
                    "base_address": "0x1FFFF800", "size_bytes": 16,
                    "program_method": "flm", "verify_readback": True,
                    "reset_after_write": True, "reset_delay_ms": 0,
                },
            }
            prof = load_option_config(_write_path(Path(td), "flm_test.json", data))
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
                sum(1 for c in DummyFlashProgrammer.calls if c[0] == "program"), 4)

    def test_generic_memory_ignore_verify_read_error_expression(self):
        class BlockingTarget(FakeRegsTarget):
            def __init__(self):
                super().__init__()
                self.block_reads = False
                self.bytes_mem.update({
                    0x1FFFC000 + i: 0xFF for i in range(4)
                })

            def write_memory_block8(self, addr, data):
                super().write_memory_block8(addr, data)

            def read_memory_block8(self, addr, size):
                if self.block_reads:
                    raise RuntimeError("blocked")
                return super().read_memory_block8(addr, size)

        def make_profile(expr):
            data = {
                "schema_version": 2,
                "id": "verify_expr",
                "adapter": "memory_mapped",
                "match": {"vendors": ["TestVendor"]},
                "option_bytes": [{
                    "name": "OB", "width_bits": 8, "offset": "0x0",
                    "fields": [{"name": "V", "type": "integer",
                                "bit_range": [7, 0], "default": "0"}],
                }],
                "memory_mapped": {
                    "base_address": "0x1FFFC000", "size_bytes": 4,
                    "program_method": "direct", "write_width_bytes": 1,
                    "verify_readback": True, "reset_after_write": False,
                    "reset_delay_ms": 0,
                },
            }
            if expr is not None:
                data["memory_mapped"]["ignore_verify_read_error_expression"] = expr
            return data

        chip = _demo_chip("TestVendor", "TESTFAM", "Series", "TESTCHIP1",
                          adapter_id="memory_mapped")
        adapter = GenericMemoryOptionAdapter()
        with tempfile.TemporaryDirectory() as td:
            for expr, should_pass in (("True", True), ("False", False), (None, False)):
                prof = load_option_config(
                    _write_path(Path(td), f"v_{expr}.json", make_profile(expr)))
                words = prof.compose([{"V": 0x12}])
                target = BlockingTarget()

                def block_on_write(addr, value, *_, _t=target):
                    _t.regs[addr] = value
                    _t.block_reads = True

                target._on_write = block_on_write
                if should_pass:
                    out = adapter.write(target, chip, prof, words, reset_after=False)
                    self.assertIn("跳过", out.detail)
                else:
                    with self.assertRaisesRegex(RuntimeError, "回读失败"):
                        adapter.write(target, chip, prof, words, reset_after=False)

    def test_safe_expression_engine_features_and_restrictions(self):
        with tempfile.TemporaryDirectory() as td:
            data = {
                "schema_version": 2,
                "id": "expr_test",
                "adapter": "register_sequence",
                "match": {"vendors": ["TestVendor"]},
                "option_bytes": [{
                    "name": "OPT", "width_bits": 32,
                    "fields": [{"name": "VAL", "type": "integer",
                                "bit_range": [31, 0], "default": "0"}],
                }],
                "register_sequence": {
                    "variables": {
                        "target_val": "read_reg(0x40000010) & 0xFF",
                        "count": "len(words)",
                    },
                    "words": [
                        {"read_address": "0x40000010", "write_address": "0x40000010",
                         "write_mask": "0xFFFFFFFF"}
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
                            {"op": "if", "when_expression": "target_val == 0xAA", "then": [
                                {"op": "write", "address": "0x40000300", "value": "0x1"},
                            ], "else": [{"op": "fail", "message": "bad target"}]},
                        ],
                        "write": [
                            {"op": "write_word", "word_index": 0},
                            {"op": "if", "when_expression": "(read_reg(0x40000010) & 0xFFFF) == 0x1234",
                             "then": [{"op": "set", "name": "ok", "value": "=1"}],
                             "else": [{"op": "fail", "message": "write_word failed"}]},
                        ],
                        "lock": [],
                    },
                    "reset_after_write": False,
                    "verify_readback": True,
                },
            }
            prof = load_option_config(_write_path(Path(td), "expr.json", data))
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

    def test_if_step_condition_semantics_and_unless_independence(self):
        with tempfile.TemporaryDirectory() as td:
            data = _sample_register_profile()
            profile = load_option_config(_write_path(Path(td), "if.json", data))
        chip = _demo_chip(adapter_id=profile.adapter_id)
        target = FakeRegsTarget()

        def run(steps, regs=None):
            target.regs.clear()
            if regs:
                target.regs.update(regs)
            ctx = StepContext(
                target=target, profile=profile, chip=chip,
                old_words=[0], new_words=[0],
            )
            run_steps(steps, ctx)

        # if with false when_expression takes else branch.
        run([
            {"op": "if", "when_expression": "False",
             "then": [{"op": "write", "address": "0x100", "value": "0x1"}],
             "else": [{"op": "write", "address": "0x101", "value": "0x2"}]},
        ])
        self.assertNotIn(0x100, target.regs)
        self.assertEqual(target.regs.get(0x101), 0x2)

        # unless_expression and unless_register are independent: a false
        # unless_expression must not hide a true unless_register.
        steps = [
            {"op": "if", "when_expression": "True",
             "unless_expression": "False",
             "unless_register": {"address": "0x200", "mask": "0x1", "value": "0x1"},
             "then": [{"op": "write", "address": "0x110", "value": "0x1"}],
             "else": [{"op": "write", "address": "0x111", "value": "0x2"}]},
        ]
        run(steps, {0x200: 1})
        self.assertNotIn(0x110, target.regs)
        self.assertEqual(target.regs.get(0x111), 0x2)
        run(steps, {0x200: 0})
        self.assertEqual(target.regs.get(0x110), 0x1)
        self.assertNotIn(0x111, target.regs)

        # Multiple conditions combine: when_expression false forces else even
        # if when_register is true.
        run([
            {"op": "if", "when_expression": "False",
             "when_register": {"address": "0x200", "mask": "0x1", "value": "0x1"},
             "then": [{"op": "write", "address": "0x120", "value": "0x1"}],
             "else": [{"op": "write", "address": "0x121", "value": "0x2"}]},
        ], {0x200: 1})
        self.assertNotIn(0x120, target.regs)
        self.assertEqual(target.regs.get(0x121), 0x2)

        # Non-if steps treat conditions as skip guards.
        run([
            {"op": "write", "address": "0x130", "value": "0x1",
             "when_expression": "False"},
            {"op": "write", "address": "0x131", "value": "0x1",
             "when_expression": "True",
             "unless_register": {"address": "0x200", "mask": "0x1", "value": "0x1"}},
            {"op": "write", "address": "0x132", "value": "0x1",
             "when_register": {"address": "0x200", "mask": "0x1", "value": "0x1"}},
        ], {0x200: 1})
        self.assertNotIn(0x130, target.regs)
        self.assertNotIn(0x131, target.regs)
        self.assertEqual(target.regs.get(0x132), 0x1)

    def test_run_guards_and_write_word_preserve(self):
        with tempfile.TemporaryDirectory() as td:
            prof = load_option_config(_write_path(Path(td), "g.json", _sample_profile()))
        chip = _demo_chip(adapter_id=prof.adapter_id)
        target = FakeRegsTarget()
        old_words = [0xAA00, 0xFF]
        new_words = [0x5500, 0xFF]
        with self.assertRaisesRegex(RuntimeError, "field refused"):
            run_guards(target, prof, old_words, new_words, [
                {"kind": "field", "field": "MODE", "source": "both",
                 "values": ["0x55"], "message": "field refused"},
            ])
        # source=old ignores the new value.
        run_guards(target, prof, old_words, new_words, [
            {"kind": "field", "field": "MODE", "source": "old",
             "values": ["0x55"], "message": "field refused"},
        ])
        # source=new catches a new protected value even when old is safe.
        with self.assertRaisesRegex(RuntimeError, "field refused"):
            run_guards(target, prof, [0xAA00, 0xFF], [0x5500, 0xFF], [
                {"kind": "field", "field": "MODE", "source": "new",
                 "values": ["0x55"], "message": "field refused"},
            ])
        target.regs[0x40000000] = 1
        with self.assertRaisesRegex(RuntimeError, "reg refused"):
            run_guards(target, prof, [0xAA00, 0xFF], [0xAA00, 0xFF], [
                {"kind": "register_bits", "address": "0x40000000",
                 "mask": "0x1", "value": "0x1", "message": "reg refused"},
            ])

        # write_word preserve keeps bits outside the write mask.
        with tempfile.TemporaryDirectory() as td:
            data = _sample_register_profile()
            data["register_sequence"]["words"][0] = {
                "read_address": "0x40000010", "write_address": "0x40000020",
                "write_mask": "0x000000FF",
            }
            data["register_sequence"]["steps"] = {
                "unlock": [],
                "write": [{"op": "write_word", "word_index": 0, "preserve": True}],
                "lock": [],
            }
            rprof = load_option_config(_write_path(Path(td), "r.json", data))
        rt = FakeRegsTarget()
        rt.regs[0x40000020] = 0xABCD0000
        ctx = StepContext(
            target=rt, profile=rprof, chip=_demo_chip(adapter_id=rprof.adapter_id),
            old_words=[0], new_words=[0x12], registers=rprof.register_sequence["words"],
        )
        run_steps(rprof.register_sequence["steps"]["write"], ctx)
        self.assertEqual(rt.regs[0x40000020], 0xABCD0012)

    def test_gd32h7_adapter_roundtrip(self):
        adapter = GenericRegisterOptionAdapter()
        prof = self._profile("GigaDevice/GD32H7/gd32h7_opt.json")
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
        prof = self._profile("GigaDevice/GD32H7/gd32h7_opt.json")
        chip = _demo_chip("GigaDevice(兆易创新)", "GD32H737", "GD32H7xx Series", "GD32H737VG")
        chip = ChipInfo(**{**chip.__dict__, "adapter_id": prof.adapter_id})
        t = Gd32FakeTarget()
        val = (t.regs[0x5200201C] & ~0xFF00) | (0xCC << 8)
        t.regs[0x5200201C] = val
        res = adapter.read(t, chip, prof)
        with self.assertRaises(RuntimeError):
            adapter.write(t, chip, prof, res.words, reset_after=True)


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


if __name__ == "__main__":
    unittest.main()
