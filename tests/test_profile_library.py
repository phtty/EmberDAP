# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Tests for the built-in legacy-converted Profile library (Schema v2).

The library is static data under ``profiles/``; these tests only read the
repository files and use synthetic ``ChipInfo`` objects (never the user's
local CMSIS-Pack store).
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from emberdap.chips import ChipInfo  # noqa: E402
from emberdap.option_bytes import (  # noqa: E402
    OptionConfig,
    is_profile_file,
    iter_profile_files,
    load_option_config,
)
from emberdap.support.adapters import (  # noqa: E402
    GenericMemoryOptionAdapter,
    GenericRegisterOptionAdapter,
    Stm32F4OptionAdapter,
)
from emberdap.support.adapters.generic import run_guards  # noqa: E402
from emberdap.support.registry import SupportRegistry, _profile_specificity  # noqa: E402

PROFILES_DIR = ROOT / "profiles"
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")

MANUAL_PROFILE_HASHES = {
    "ArteryTek/AT32F435_437/at32f437_usd.json": "ca9dfaa92bb71405a041200a2c134f1e0b80ff0870043a45fb16bfd8f6d3455a",
    "ArteryTek/AT32F45x/at32f455_usd.json": "7051c22b9defe6253947afb2f3aa592db03794e2c285368c7850c212ca5f91a8",
    "GigaDevice/GD32H7/gd32h7_opt.json": "c06a8ba3a259b119d39074e120255e27d5965ffc070bbf1c5b78c79b3ca265b3",
    "STMicroelectronics/STM32F4/stm32f4_STM32F401xx_OPT.json": "2eee3438f7e697525c2b6f8ca73d576569aec3b2eef789bbbb46c34cb937f24b",
    "STMicroelectronics/STM32F4/stm32f4_STM32F40xxx_41xxx_OPT.json": "9169ba74909b85cbe68b66733d4124bafb658e5b311b9e60ebdaefa9e5e0af8a",
    "STMicroelectronics/STM32F4/stm32f4_STM32F410xx_412xx_OPT.json": "7906e1c8ea598848b2c3185b7257807fa53eb2a884adac7a2a778fd8e7c6bc4f",
    "STMicroelectronics/STM32F4/stm32f4_STM32F411xx_OPT.json": "7c15cff245f2dfa2b4e1aec9651569baff56a26bf8421b340a54c1c04f78f091",
    "STMicroelectronics/STM32F4/stm32f4_STM32F413xx_423xx_OPT.json": "b4c4ec55abbe8eb609c892c134cd74d1cb2fd8815a370f801d162da6961e0c76",
    "STMicroelectronics/STM32F4/stm32f4_STM32F42xxx_43xxx_OPT.json": "e8e001450ba47a9a9c5b4139884682c03761631fc95fc035ba1b0b5240c28a14",
    "STMicroelectronics/STM32F4/stm32f4_STM32F446xx_OPT.json": "343ed8b6437d96a9e49160a3d8b1beaba02e9d202ecd6f280d21cdc48bb8de39",
    "STMicroelectronics/STM32F4/stm32f4_STM32F469xx_479xx_OPT.json": "4cc262e8a12c2cf3fa43901d42bf7b12c07e8d65627a7a27a80536b21bf9e09a",
    "STMicroelectronics/STM32H7/stm32h7_opt.json": "5bea71ae67df0bf0c15397a18e30432fa2ff293540508f2ad66025b71dd7d025",
}


def _chip(vendor="STM32", series="STM32F1 Series", family="STM32F103",
          model="STM32F103C8Tx", **extra) -> ChipInfo:
    return ChipInfo(
        vendor=vendor,
        series=series,
        model=model,
        rambase=0x20000000,
        ramsize=0x5000,
        algooptb="",
        obconfig="",
        algoprog=(),
        ap=0,
        uid_addr=0,
        uid_size=0,
        builtin=False,
        extra={},
        family=family,
        source_pack="",
        adapter_id=extra.pop("adapter_id", ""),
        profile_id=extra.pop("profile_id", ""),
    )


def _sample_model(match: dict) -> str:
    models = match.get("models") or []
    if not models:
        return "SYNTHETICMODEL"
    glob = str(models[0])
    return glob.replace("?", "Z").replace("*", "")


class ProfileLibraryLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = iter_profile_files(PROFILES_DIR)
        cls.by_rel = {
            p.relative_to(PROFILES_DIR).as_posix(): p for p in cls.files
        }
        cls.profiles = [load_option_config(p) for p in cls.files]
        cls.by_id = {p.id: p for p in cls.profiles}

    def test_all_profiles_load_with_strict_schema_v2(self):
        self.assertGreaterEqual(len(self.profiles), 400)
        self.assertEqual(len(self.profiles), len(self.by_id))
        for path, prof in zip(self.files, self.profiles):
            self.assertEqual(prof.schema_version, 2, path)
            self.assertEqual(prof.id, path.stem, path)
            self.assertRegex(prof.id, ID_RE)
            self.assertEqual(prof.path, path)
            self.assertTrue(prof.match, path)

    def test_global_ids_filenames_and_layout(self):
        self.assertEqual(len(self.profiles), len({p.id for p in self.profiles}))
        basenames = [p.path.name for p in self.profiles]
        self.assertEqual(len(basenames), len(set(basenames)))
        for path in self.files:
            rel = path.relative_to(PROFILES_DIR)
            self.assertEqual(len(rel.parts), 3, rel.as_posix())
            vendor_dir, series_dir, filename = rel.parts
            self.assertTrue(vendor_dir and series_dir, rel.as_posix())
            self.assertTrue(re.fullmatch(r"[A-Za-z0-9_.-]+\.json", filename), filename)
            self.assertTrue(is_profile_file(path))
            # Templates/hidden files are never loaded.
            self.assertFalse(filename.startswith(("_", ".")))
        self.assertTrue((PROFILES_DIR / "_template.jsonc").is_file())
        self.assertFalse(is_profile_file(PROFILES_DIR / "_template.jsonc"))

    def test_manual_profiles_are_unchanged(self):
        actual_manual = {
            rel for rel in self.by_rel
            if not Path(rel).stem.startswith(("opt_", "base_"))
        }
        self.assertEqual(actual_manual, set(MANUAL_PROFILE_HASHES))
        self.assertEqual(len(actual_manual), 12)
        for rel, expected_hash in MANUAL_PROFILE_HASHES.items():
            # Hash canonical LF content so Windows/Linux checkouts agree.
            data = (PROFILES_DIR / rel).read_bytes().replace(b"\r\n", b"\n")
            self.assertEqual(hashlib.sha256(data).hexdigest(), expected_hash, rel)
        # Curated IDs and adapters are intact.
        expected = {
            "at32f437_usd": "memory_mapped",
            "at32f455_usd": "memory_mapped",
            "gd32h7_opt": "register_sequence",
            "stm32f4_STM32F401xx_OPT": "stm32f4",
            "stm32f4_STM32F40xxx_41xxx_OPT": "stm32f4",
            "stm32f4_STM32F410xx_412xx_OPT": "stm32f4",
            "stm32f4_STM32F411xx_OPT": "stm32f4",
            "stm32f4_STM32F413xx_423xx_OPT": "stm32f4",
            "stm32f4_STM32F42xxx_43xxx_OPT": "stm32f4",
            "stm32f4_STM32F446xx_OPT": "stm32f4",
            "stm32f4_STM32F469xx_479xx_OPT": "stm32f4",
            "stm32h7_opt": "register_sequence",
        }
        for pid, adapter in expected.items():
            self.assertIn(pid, self.by_id)
            self.assertEqual(self.by_id[pid].adapter_id, adapter)

    def test_generated_profile_counts_and_kinds(self):
        option_ids = [p.id for p in self.profiles if p.id.startswith("opt_")]
        base_ids = [p.id for p in self.profiles if p.id.startswith("base_")]
        series_bases = [
            self.by_id[i] for i in base_ids if self.by_id[i].match.get("families")
        ]
        vendor_bases = [
            self.by_id[i] for i in base_ids if not self.by_id[i].match.get("families")
        ]
        self.assertEqual(len(option_ids), 248)
        self.assertEqual(len(series_bases), 60)
        self.assertEqual(len(vendor_bases), 93)
        self.assertEqual(len(option_ids) + len(base_ids), 401)
        self.assertEqual(len(self.profiles), 413)
        for pid in base_ids:
            rel = self.by_id[pid].path.relative_to(PROFILES_DIR).parts
            if self.by_id[pid].match.get("families"):
                self.assertNotEqual(rel[1], "Base", pid)
            else:
                self.assertEqual(rel[1], "Base", pid)

    def test_generated_profile_schema_invariants(self):
        for prof in self.profiles:
            if not prof.id.startswith(("opt_", "base_")):
                continue
            match = prof.match
            self.assertLessEqual(set(match), {"vendors", "families", "models"})
            for key, values in match.items():
                self.assertTrue(values, (prof.id, key))
                for value in values:
                    self.assertIsInstance(value, str)
                    self.assertTrue(value.strip())
            if prof.id.startswith("base_") and not match.get("families"):
                # Vendor base: basic support only.
                self.assertEqual(prof.adapter_id, "")
                self.assertEqual(prof.option_bytes, [])
                self.assertIsNone(prof.address)
                self.assertIsNone(prof.uid_address or None)
                self.assertFalse(prof.memory_mapped)
                continue
            self.assertEqual(prof.id.startswith("base_"), prof.adapter_id == "")
            if prof.id.startswith("base_"):
                self.assertGreater(prof.uid_address, 0)
                self.assertGreater(prof.uid_length_bytes, 0)
                self.assertFalse(prof.option_bytes)
                continue
            # Option profiles.
            self.assertIn(prof.adapter_id, ("memory_mapped", "stm32f4"))
            self.assertTrue(prof.option_bytes)
            if prof.adapter_id == "memory_mapped":
                self.assertIsInstance(prof.memory_mapped, dict)
                self.assertGreater(prof.memory_mapped.get("size_bytes", 0), 0)
                self.assertTrue(prof.memory_mapped.get("read_source_label"))
                self.assertTrue(prof.memory_mapped.get("write_result_note"))
                self.assertTrue(prof.memory_mapped.get("erase_with_flm"))
                self.assertTrue(prof.memory_mapped.get("verify_readback"))
                self.assertTrue(prof.memory_mapped.get("reset_after_write"))
                self.assertEqual(prof.memory_mapped.get("program_method"), "flm")
                self.assertIsNone(prof.address)
            else:
                self.assertGreater(prof.address, 0)
                self.assertIsNone(prof.memory_mapped)
                self.assertIsNone(prof.register_sequence)
                self.assertEqual(len(prof.option_bytes), 2)
                for ob in prof.option_bytes:
                    self.assertIsNone(ob.offset)
            ob_names = set()
            field_names = set()
            for ob in prof.option_bytes:
                self.assertNotIn(ob.name, ob_names, prof.id)
                ob_names.add(ob.name)
                self.assertIn(ob.width_bits, (8, 16, 32), prof.id)
                if ob.stores_complement:
                    self.assertEqual(ob.width_bits, 8, prof.id)
                self.assertTrue(ob.fields, (prof.id, ob.name))
                used_mask = 0
                for field in ob.fields:
                    self.assertNotIn(field.name, field_names, prof.id)
                    field_names.add(field.name)
                    self.assertTrue(field.name.isidentifier(), (prof.id, field.name))
                    self.assertIn(field.type, ("enum", "bool", "integer"))
                    msb, lsb = field.bit_range
                    self.assertLessEqual(lsb, msb)
                    self.assertGreaterEqual(lsb, 0)
                    self.assertLess(msb, ob.width_bits)
                    width = msb - lsb + 1
                    max_value = (1 << width) - 1
                    self.assertGreaterEqual(field.default, 0)
                    self.assertLessEqual(field.default, max_value)
                    mask = max_value << lsb
                    self.assertEqual(used_mask & mask, 0, (prof.id, field.name))
                    used_mask |= mask
                    if field.type == "bool":
                        self.assertEqual(width, 1, (prof.id, field.name))
                    if field.type in ("enum", "bool"):
                        self.assertTrue(field.choices, (prof.id, field.name))
                        values = [v for v, _ in field.choices]
                        self.assertIn(field.default, values, (prof.id, field.name))
                        self.assertEqual(len(values), len(set(values)))
                    for value, description in field.choices:
                        self.assertGreaterEqual(value, 0)
                        self.assertLessEqual(value, max_value)
                        self.assertIsInstance(description, str)

    def test_uids_and_memory_layout_are_well_formed(self):
        for prof in self.profiles:
            if not prof.id.startswith(("opt_", "base_")):
                continue
            if prof.uid_address:
                self.assertGreater(prof.uid_address, 0)
                self.assertNotEqual(prof.uid_address, 0xFFFFFFFF)
                self.assertGreater(prof.uid_length_bytes, 0)
            if prof.adapter_id == "memory_mapped":
                mm = prof.memory_mapped
                base = int(str(mm["base_address"]), 0)
                self.assertIsInstance(base, int)
                size = mm["size_bytes"]
                intervals = []
                for ob in prof.option_bytes:
                    self.assertIsNotNone(ob.offset)
                    footprint = 2 if ob.stores_complement else ob.width_bits // 8
                    self.assertGreaterEqual(ob.offset, 0)
                    self.assertLessEqual(ob.offset + footprint, size)
                    intervals.append((ob.offset, ob.offset + footprint))
                intervals.sort()
                for (s1, e1), (s2, _e2) in zip(intervals, intervals[1:]):
                    self.assertLessEqual(e1, s2, prof.id)


class ProfileLibraryMatchingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.registry = SupportRegistry.from_directories(
            loaders=[],
            adapters=[
                Stm32F4OptionAdapter(),
                GenericMemoryOptionAdapter(),
                GenericRegisterOptionAdapter(),
            ],
            profile_dirs=[PROFILES_DIR],
            pack_paths=[],
            cache_dir=Path(cls._tmp.name) / "cache",
        )
        cls.by_id = {p.id: p for p in cls.registry.profiles}
        cls.manual_ids = {
            p.id for p in cls.registry.profiles
            if not p.id.startswith(("opt_", "base_"))
        }

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _profile_for(self, chip):
        return self.registry.profile_for(chip)

    def test_manual_profiles_win_and_fixtures_use_stm32f4(self):
        for model in ("STM32F407ZG", "STM32F407ZGTx", "STM32F407MULTI"):
            chip = _chip(
                vendor="STM32(意法半导体)",
                series="STM32F4 Series",
                family="STM32F407",
                model=model,
            )
            prof = self._profile_for(chip)
            self.assertEqual(prof.id, "stm32f4_STM32F40xxx_41xxx_OPT")
            adapter = self.registry.adapter_for_chip(chip)
            self.assertIsNotNone(adapter)
            self.assertEqual(adapter.adapter_id, "stm32f4")
        h7 = self._profile_for(_chip(
            vendor="STM32(意法半导体)", series="STM32H7 Series",
            family="STM32H743", model="STM32H743VITx",
        ))
        self.assertEqual(h7.id, "stm32h7_opt")
        gd = self._profile_for(_chip(
            vendor="GigaDevice(兆易创新)", series="GD32H7xx Series",
            family="GD32H737", model="GD32H737VGT6",
        ))
        self.assertEqual(gd.id, "gd32h7_opt")
        at435 = self._profile_for(_chip(
            vendor="Artery(雅特力)", series="AT32F43x Series",
            family="AT32F435", model="AT32F435ZGT7",
        ))
        self.assertEqual(at435.id, "at32f437_usd")
        at455 = self._profile_for(_chip(
            vendor="Artery(雅特力)", series="AT32F45x Series",
            family="AT32F455", model="AT32F455ZCT7",
        ))
        self.assertEqual(at455.id, "at32f455_usd")

    def test_exclusive_series_broad_matching_and_typical_profiles(self):
        # STM32F10x_OPT -> STM32F1 Series
        chip = _chip()
        prof = self._profile_for(chip)
        self.assertEqual(prof.id, "opt_stm32f10x_opt_stm32f1")
        self.assertEqual(prof.adapter_id, "memory_mapped")
        self.assertEqual(prof.uid_address, 0x1FFFF7E8)
        self.assertEqual(prof.uid_length_bytes, 12)
        self.assertEqual(prof.memory_mapped["base_address"], "0x1FFFF800")
        self.assertEqual(prof.memory_mapped["size_bytes"], 16)
        self.assertEqual(len(prof.option_bytes), 8)
        self.assertTrue(all(ob.width_bits == 8 and ob.stores_complement for ob in prof.option_bytes))
        self.assertEqual([ob.offset for ob in prof.option_bytes],
                         [0, 2, 4, 6, 8, 10, 12, 14])
        # Duplicate legacy DATA0 field name was auto-suffixed.
        names = [f.name for ob in prof.option_bytes for f in ob.fields]
        self.assertIn("DATA0", names)
        self.assertIn("DATA0_2", names)
        self.assertEqual(len(names), len(set(names)))
        # Newer arbitrary models are still covered by the broad family match.
        self.assertIsNotNone(self._profile_for(_chip(model="STM32F103NEW")))

        # GD32F10x_OPT -> GD32F10x Series
        gdchip = _chip(vendor="GigaDevice", series="GD32F10x Series",
                       family="GD32F103", model="GD32F103NEW")
        gd = self._profile_for(gdchip)
        self.assertEqual(gd.id, "opt_gd32f10x_opt_gd32f10x")
        self.assertEqual(gd.memory_mapped["base_address"], "0x1FFFF800")
        self.assertEqual(len(gd.option_bytes), 8)
        self.assertIn("DATA0_2", [f.name for ob in gd.option_bytes for f in ob.fields])

        # AIR001xx_OPT: 16-bit complement flag cleared; reserved words kept.
        air = self._profile_for(_chip(vendor="AIR", series="AIR001 Series",
                                      family="AIR001", model="AIR001NEW"))
        self.assertEqual(air.id, "opt_air001xx_opt")
        self.assertEqual(air.memory_mapped["base_address"], "0x1FFF0E80")
        self.assertEqual(air.memory_mapped["size_bytes"], 12)
        self.assertEqual(len(air.option_bytes), 4)
        optr = air.option_bytes[0]
        self.assertEqual(optr.name, "OPTR")
        self.assertEqual(optr.width_bits, 16)
        self.assertEqual(optr.offset, 0)
        self.assertFalse(optr.stores_complement)
        self.assertEqual(air.option_bytes[-1].name, "WRPR")
        self.assertEqual(air.option_bytes[-1].offset, 0xA)
        for reserved in air.option_bytes[1:3]:
            self.assertTrue(reserved.reserved)
        rdp = next(f for f in optr.fields if f.name == "RDP")
        self.assertEqual(rdp.default, 0xAA)
        self.assertEqual({v for v, _ in rdp.choices}, {0xAA, 0xBB})

        # APM32F40xxx_41xxx_OPT: guards and field defaults.
        apm = self._profile_for(_chip(vendor="Geehy", series="APM32F4 Series",
                                      family="APM32F405", model="APM32F405RGT6"))
        self.assertEqual(apm.id, "opt_apm32f40xxx_41xxx_opt")
        self.assertEqual(apm.memory_mapped["base_address"], "0x1FFFC000")
        self.assertEqual(apm.memory_mapped["size_bytes"], 4)
        self.assertEqual(len(apm.option_bytes), 2)
        self.assertEqual([ob.offset for ob in apm.option_bytes], [0, 2])
        self.assertFalse(any(ob.stores_complement for ob in apm.option_bytes))
        rdp = next(f for ob in apm.option_bytes for f in ob.fields if f.name == "RDP")
        self.assertIn(0xCC, {v for v, _ in rdp.choices})
        nwpr = next(f for ob in apm.option_bytes for f in ob.fields if f.name == "nWPR")
        self.assertEqual(nwpr.type, "integer")
        self.assertEqual(nwpr.bit_range, [11, 0])
        self.assertEqual(nwpr.default, 0xFFF)
        guards = apm.memory_mapped["guards"]
        self.assertEqual(len(guards), 1)
        guard = guards[0]
        self.assertEqual(guard["kind"], "field")
        self.assertEqual(guard["field"], "RDP")
        self.assertEqual(guard["source"], "both")
        self.assertEqual(guard["values"], ["0xCC"])
        # The guard rejects writing RDP=Level 2 and allows the default 0xAA.
        safe_words = apm.compose([{"RDP": 0xAA}, {}], base_words=[0, 0])
        run_guards(None, apm, [0, 0], safe_words, guards)
        locked_words = apm.compose([{"RDP": 0xCC}, {}], base_words=[0, 0])
        with self.assertRaises(RuntimeError):
            run_guards(None, apm, [0, 0], locked_words, guards)

    def test_multi_config_models_globs_and_aliases(self):
        # Artery AT32F40x Series has two legacy configs -> models globs.
        f403 = self._profile_for(_chip(
            vendor="Artery(雅特力)", series="AT32F40x Series",
            family="AT32F403", model="AT32F403CCT6",
        ))
        self.assertTrue(f403.id.startswith("opt_at32f403a_407_opt"))
        self.assertIn("AT32F403?C*", f403.match["models"])
        f402 = self._profile_for(_chip(
            vendor="Artery(雅特力)", series="AT32F40x Series",
            family="AT32F402", model="AT32F402CBT7",
        ))
        self.assertEqual(f402.id, "opt_at32f402_405_opt")
        self.assertNotEqual(f403.id, f402.id)

        # STM32F0 Series: two configs + models globs.
        f030 = self._profile_for(_chip(
            vendor="STM32(意法半导体)", series="STM32F0 Series",
            family="STM32F030", model="STM32F030C6Tx",
        ))
        self.assertIn("stm32f0x0_opt", f030.id)
        f031 = self._profile_for(_chip(
            vendor="STM32(意法半导体)", series="STM32F0 Series",
            family="STM32F031", model="STM32F031C6Tx",
        ))
        self.assertIn("stm32f0x1_0x2_0x8_opt", f031.id)
        self.assertNotEqual(f030.id, f031.id)

        # STM32G4: covered models use options; newer G411 family falls back to
        # the UID-carrying series base.
        g431 = self._profile_for(_chip(
            vendor="STM32(意法半导体)", series="STM32G4 Series",
            family="STM32G431", model="STM32G431C6Tx",
        ))
        self.assertEqual(g431.id, "opt_stm32g4xx_sb_opt")
        g411 = self._profile_for(_chip(
            vendor="STM32(意法半导体)", series="STM32G4 Series",
            family="STM32G411", model="STM32G411C6Tx",
        ))
        self.assertEqual(g411.id, "base_stm32_stm32g4")
        self.assertEqual(g411.adapter_id, "")
        self.assertEqual(g411.uid_address, 0x1FFF7590)
        self.assertEqual(g411.uid_length_bytes, 12)

        # GigaDevice legacy series-name aliases derived from current packs.
        c103 = self._profile_for(_chip(
            vendor="GigaDevice", series="GD32C10x Series",
            family="GD32C103", model="GD32C103CB",
        ))
        self.assertEqual(c103.id, "opt_gd32c1xx_opt")
        self.assertEqual(c103.match["families"], ["GD32C10x Series", "GD32C11x Series"])
        c113 = self._profile_for(_chip(
            vendor="GigaDevice", series="GD32C11x Series",
            family="GD32C113", model="GD32C113VB",
        ))
        self.assertEqual(c113.id, "opt_gd32c1xx_opt")
        gd403 = self._profile_for(_chip(
            vendor="GigaDevice", series="GD32F403 Series",
            family="GD32F403", model="GD32F403ZGT6",
        ))
        self.assertEqual(gd403.id, "opt_gd32f403_opt")
        self.assertEqual(gd403.memory_mapped["base_address"], "0x1FFFF800")
        gd528 = self._profile_for(_chip(
            vendor="GigaDevice", series="GD32F527 Series",
            family="GD32F527", model="GD32F527VM",
        ))
        self.assertEqual(gd528.id, "base_gigadevice_gd32f5xx")
        self.assertEqual(gd528.uid_address, 0x1FFF7A10)
        self.assertEqual(gd528.uid_length_bytes, 12)

    def test_vendor_and_series_base_fallbacks(self):
        # Vendor base fallback for a series with no legacy data.
        chip = _chip(vendor="STM32(意法半导体)", series="STM32C5 Series",
                     family="STM32C53x/542", model="STM32C5SYNTH")
        prof = self._profile_for(chip)
        self.assertEqual(prof.id, "base_stm32")
        self.assertEqual(prof.adapter_id, "")
        self.assertEqual(prof.option_bytes, [])
        self.assertIsNone(self.registry.adapter_for_chip(chip))
        # Prefix form also matches (raw CMSIS-Pack vendor style).
        prof2 = self._profile_for(_chip(vendor="STM32", series="STM32C5 Series",
                                        family="STM32C53x/542", model="STM32C5SYNTH"))
        self.assertEqual(prof2.id, "base_stm32")
        # Another legacy vendor's base profile.
        g = self._profile_for(_chip(vendor="Geehy", series="New Series",
                                    family="NEW", model="NEW1"))
        self.assertEqual(g.id, "base_geehy")
        self.assertEqual(g.adapter_id, "")

        # Series base with UID for a series without legacy option bytes.
        h5 = self._profile_for(_chip(vendor="STM32(意法半导体)",
                                     series="STM32H5 Series",
                                     family="STM32H503", model="STM32H503CBTx"))
        self.assertEqual(h5.id, "base_stm32_stm32h5")
        self.assertEqual(h5.match["families"], ["STM32H5 Series"])
        self.assertEqual(h5.adapter_id, "")
        self.assertGreater(h5.uid_address, 0)
        self.assertEqual(h5.uid_length_bytes, 12)
        self.assertIsNone(self.registry.adapter_for_chip(
            _chip(vendor="STM32", series="STM32H5 Series",
                  family="STM32H503", model="STM32H503CBTx")))

        # STM32WB55x/35x profile is restricted to legacy models; other WB
        # models fall back to the series base instead of inheriting it.
        wb = self._profile_for(_chip(vendor="STM32(意法半导体)",
                                     series="STM32WB Series",
                                     family="STM32WB55", model="STM32WB55CGU6"))
        self.assertEqual(wb.id, "opt_stm32wb55x_35x_m4_opt")
        wb_other = self._profile_for(_chip(vendor="STM32(意法半导体)",
                                           series="STM32WB Series",
                                           family="STM32WB15", model="STM32WB15CCU6"))
        self.assertEqual(wb_other.id, "base_stm32_stm32wb")
        self.assertEqual(wb_other.adapter_id, "")

    def test_stm32f2_uses_stm32f4_adapter(self):
        prof = self.by_id["opt_stm32f2xx_opt"]
        self.assertEqual(prof.adapter_id, "stm32f4")
        self.assertEqual(prof.address, 0x1FFFC000)
        self.assertIsNone(prof.memory_mapped)
        self.assertIsNone(prof.register_sequence)
        self.assertEqual(prof.uid_address, 0x1FFF7A10)
        self.assertEqual(prof.uid_length_bytes, 12)
        self.assertEqual([ob.name for ob in prof.option_bytes], ["RDP_USER", "nWPR"])
        self.assertTrue(all(ob.width_bits == 16 for ob in prof.option_bytes))
        self.assertTrue(all(ob.offset is None for ob in prof.option_bytes))
        rdp = prof.option_bytes[0].fields[-1]
        self.assertEqual(rdp.name, "RDP")
        self.assertEqual(rdp.default, 0xAA)
        self.assertIn(0xCC, {v for v, _ in rdp.choices})
        self.assertEqual(prof.memory_mapped, None)
        chip = _chip(vendor="STM32(意法半导体)", series="STM32F2 Series",
                     family="STM32F205", model="STM32F205RGT6")
        chosen = self._profile_for(chip)
        self.assertEqual(chosen.id, "opt_stm32f2xx_opt")
        adapter = self.registry.adapter_for_chip(chip)
        self.assertIsNotNone(adapter)
        self.assertEqual(adapter.adapter_id, "stm32f4")

    def test_legacy_field_repairs(self):
        # Default clamp + out-of-range choice drop.
        hk = self.by_id["opt_hk32f005_opt"]
        iwdg = next(f for ob in hk.option_bytes for f in ob.fields
                    if f.name == "IWDG_RL_IV")
        self.assertEqual(iwdg.bit_range, [11, 0])
        self.assertEqual(iwdg.default, 0xFFF)
        self.assertTrue(all(v <= 0xFFF for v, _ in iwdg.choices))
        # Overlapping field was dropped.
        ciu = self.by_id["opt_ciu32l061_opt"]
        ciu_fields = [f.name for ob in ciu.option_bytes for f in ob.fields]
        self.assertNotIn("IWDG_STANDBY", ciu_fields)
        self.assertEqual(len(ciu_fields), len(set(ciu_fields)))
        # Out-of-range [32,0] field on a 32-bit word dropped; empty words dropped.
        hk39 = self.by_id["opt_hk32f39ax_opt"]
        for ob in hk39.option_bytes:
            self.assertTrue(ob.fields)
            for field in ob.fields:
                self.assertLess(field.bit_range[0], ob.width_bits)
        # Invalid identifier characters sanitized into valid identifiers.
        fcm = self.by_id["opt_fcm32fxxx_opt"]
        fcm_fields = [f.name for ob in fcm.option_bytes for f in ob.fields]
        self.assertTrue(any(name.startswith("nBOOT0_") for name in fcm_fields))
        for name in fcm_fields:
            self.assertTrue(name.isidentifier(), name)
            self.assertNotIn("(", name)
            self.assertNotIn(" ", name)

    def test_no_ambiguity_or_conflicting_specificity(self):
        # Every profile can select itself at its max specificity for a matching
        # synthetic chip, with no tie at the top specificity tier.
        for prof in self.registry.profiles:
            match = prof.match
            vendor_pat = match["vendors"][0]
            vendor = vendor_pat.rstrip("*")
            families = match.get("families") or []
            if families:
                series = families[0]
                family = series
            else:
                series = "__UNKNOWN_SERIES__"
                family = ""
            model = _sample_model(match)
            chip = _chip(vendor=vendor, series=series, family=family, model=model)
            matches = [p for p in self.registry.profiles if p.matches(chip)]
            self.assertTrue(matches, prof.id)
            top_spec = _profile_specificity(matches[0])
            top = [p for p in matches if _profile_specificity(p) == top_spec]
            self.assertEqual(len(top), 1, (prof.id, [p.id for p in top]))
            self.assertEqual(matches[0].id, prof.id, prof.id)
        # Manual profiles are never displaced by generated profiles.
        for prof in self.registry.profiles:
            if prof.id not in self.manual_ids:
                continue
            match = prof.match
            vendor = match["vendors"][0]
            series = (match.get("families") or ["__UNKNOWN_SERIES__"])[0]
            model = _sample_model(match)
            chip = _chip(vendor=vendor, series=series, family=series, model=model)
            chosen = self._profile_for(chip)
            self.assertEqual(chosen.id, prof.id, prof.id)


if __name__ == "__main__":
    unittest.main()
