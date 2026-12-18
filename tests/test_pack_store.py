# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Tests for compact CMSIS-Pack storage, loading, migration and removal."""
from __future__ import annotations

import json
import os
import random
import shutil
import stat
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = ROOT / "tests"
for _path in (str(ROOT / "src"), str(TESTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from support_fixtures import (  # noqa: E402
    FIXTURE_FLM,
    FIXTURE_PACK,
    patched_env,
)

from emberdap.support.cmsis_pack import CmsisPackLoader  # noqa: E402
from emberdap.support.pack_manager import SupportPackManager  # noqa: E402
from emberdap.support.pack_store import (  # noqa: E402
    FLM_DIR_NAME,
    MANIFEST_NAME,
    PackConflictError,
    compare_pack_versions,
    iter_slim_packs,
)
from emberdap.support.registry import SupportRegistry  # noqa: E402

MAIN_FLM = (FIXTURE_FLM / "STM32F4xx_1024.FLM").read_bytes()
ALT_FLM = (FIXTURE_FLM / "STM32F4xx_512.FLM").read_bytes()
OPT_FLM = (FIXTURE_FLM / "STM32F40xxx_41xxx_OPT.FLM").read_bytes()

_DEFAULT_DEVICES_XML = """
    <family Dfamily="TestFam" Dvendor="TestVendor:1">
      <subFamily DsubFamily="TestSub">
        <device Dname="TESTDEV1">
          <memory name="Flash" access="rx" start="0x08000000" size="0x10000" default="1" startup="1"/>
          <memory name="RAM" access="rwx" start="0x20000000" size="0x4000" default="1"/>
          <algorithm name="Flash/main.FLM" start="0x08000000" size="0x10000" default="1"/>
          <algorithm name="Flash/opt_OPT.FLM" start="0x1FFFC000" size="0x4" default="0"/>
        </device>
        <device Dname="TESTDEV2">
          <memory name="Flash" access="rx" start="0x08000000" size="0x10000" default="1" startup="1"/>
          <memory name="RAM" access="rwx" start="0x20000000" size="0x4000" default="1"/>
          <algorithm name="Flash/main.FLM" start="0x08000000" size="0x10000" default="1"/>
          <algorithm name="Flash/alt.FLM" start="0x08000000" size="0x8000" default="0"/>
        </device>
      </subFamily>
    </family>
"""


def _make_pack(
    tmp: Path,
    *,
    filename: str = "TestVendor.TestSlimPack.1.0.0.pack",
    vendor: str = "TestVendor",
    pack_name: str = "TestSlimPack",
    version: str = "1.0.0",
    devices_xml: str = _DEFAULT_DEVICES_XML,
    extra_files: dict[str, bytes] | None = None,
    pdsc_name: str | None = None,
) -> Path:
    release_xml = (
        f'  <releases><release version="{version}">test</release></releases>\n'
        if version else ""
    )
    pdsc = f"""<?xml version="1.0" encoding="UTF-8"?>
<package schemaVersion="1.4" xmlns:xs="http://www.w3.org/2001/XMLSchema-instance">
  <vendor>{vendor}</vendor><name>{pack_name}</name>
  <description>Slim storage test pack</description><url>https://example.invalid</url>
{release_xml}  <devices>{devices_xml}
  </devices>
</package>
"""
    files: dict[str, bytes] = {
        pdsc_name or f"{vendor}.{pack_name}.pdsc": pdsc.encode("utf-8"),
        "Flash/main.FLM": MAIN_FLM,
        "Flash/alt.FLM": ALT_FLM,
        "Flash/opt_OPT.FLM": OPT_FLM,
        "Flash/unused.FLM": b"UNREFERENCED-FLM-SHOULD-NOT-BE-STORED",
        "Flash/unused_OPT.FLM": b"UNREFERENCED-OPT-FLM-SHOULD-NOT-BE-STORED",
        "CMSIS/SVD/fake.svd": random.Random(42).randbytes(60000),
        "Documents/readme.md": b"# documentation\n" * 200,
        "Device/Include/fake_device.h": b"/* header */\n" * 200,
    }
    if extra_files:
        files.update(extra_files)
    path = tmp / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return path


def _write_profile(profile_dir: Path) -> Path:
    profile_dir.mkdir(parents=True, exist_ok=True)
    data = {
        "schema_version": 2,
        "id": "testslim_basic",
        "match": {"vendors": ["TestVendor"]},
        "uid": {"address": "0x1FFF0000", "length_bytes": 12},
        "ap": 0,
    }
    path = profile_dir / "testslim_basic.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _hidden_entries(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return [p for p in directory.iterdir() if p.name.startswith(".")]


class PackStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory(prefix="emberdap-packstore-")
        self.tmp = Path(self._td.name)
        self.home = self.tmp / "home"
        self._env = patched_env(EMBERDAP_HOME=str(self.home))
        self._env.__enter__()
        self.packs_dir = self.home / "packs"
        self.cache_dir = self.home / "cache"
        self.profile_dir = self.tmp / "profiles"
        _write_profile(self.profile_dir)
        self.manager = SupportPackManager(
            packs_dir=self.packs_dir,
            cache_dir=self.cache_dir,
            profile_dirs=[self.profile_dir],
        )

    def tearDown(self) -> None:
        self._env.__exit__(None, None, None)
        self._td.cleanup()

    def _fresh_manager(self) -> SupportPackManager:
        return SupportPackManager(
            packs_dir=self.packs_dir,
            cache_dir=self.cache_dir,
            profile_dirs=[self.profile_dir],
        )

    def test_import_extracts_only_referenced_assets_and_loads_database(self):
        source = _make_pack(self.tmp / "src")
        source_bytes = source.read_bytes()
        source_size = source.stat().st_size

        slim = self.manager.import_pack(source)
        self.assertTrue(slim.is_dir())
        self.assertEqual(slim.parent.resolve(), self.packs_dir.resolve())
        self.assertEqual(self.manager.pack_files(), [slim])
        self.assertFalse((self.packs_dir / source.name).exists())
        self.assertFalse(list(self.packs_dir.glob("*.pack")))
        self.assertEqual(_hidden_entries(self.packs_dir), [])
        self.assertTrue(source.is_file())
        self.assertEqual(source.read_bytes(), source_bytes)

        stored_files = {
            p.relative_to(slim).as_posix()
            for p in slim.rglob("*") if p.is_file()
        }
        self.assertEqual(stored_files, {
            MANIFEST_NAME,
            f"{FLM_DIR_NAME}/main.FLM",
            f"{FLM_DIR_NAME}/alt.FLM",
            f"{FLM_DIR_NAME}/opt_OPT.FLM",
        })
        self.assertNotIn("flm/unused.FLM", stored_files)
        self.assertNotIn("flm/unused_OPT.FLM", stored_files)
        self.assertFalse((slim / "flm" / "unused.FLM").exists())

        manifest_text = (slim / MANIFEST_NAME).read_text(encoding="utf-8")
        manifest = json.loads(manifest_text)
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(manifest["name"], "TestSlimPack")
        self.assertEqual(manifest["vendor"], "TestVendor")
        self.assertEqual(manifest["vendor_raw"], "TestVendor")
        self.assertEqual(manifest["version"], "1.0.0")
        self.assertEqual(manifest["source_pack"], source.name)
        self.assertEqual(manifest["algorithms"],
                         ["alt.FLM", "main.FLM", "opt_OPT.FLM"])
        self.assertEqual(manifest["device_errors"], [])
        self.assertEqual(len(manifest["devices"]), 2)
        dev1, dev2 = manifest["devices"]
        self.assertEqual(dev1["model"], "TESTDEV1")
        self.assertEqual(dev1["series"], "TestFam")
        self.assertEqual(dev1["family"], "TestSub")
        self.assertEqual(dev1["vendor"], "TestVendor")
        self.assertEqual(dev1["rambase"], 0x20000000)
        self.assertEqual(dev1["ramsize"], 0x4000)
        self.assertEqual(dev1["uid_addr"], 0)
        self.assertEqual(dev1["uid_size"], 0)
        self.assertEqual(dev1["algooptb"], "opt_OPT.FLM")
        self.assertEqual(dev1["algoprog"], [{
            "algorithm": "main.FLM",
            "flashbase": 0x08000000,
            "flashsize": 0x10000,
        }])
        self.assertEqual(dev1["flash_ranges"], [[0x08000000, 0x08010000]])
        self.assertEqual([a["algorithm"] for a in dev2["algoprog"]],
                         ["main.FLM", "alt.FLM"])
        self.assertNotIn("all_algos", manifest_text)
        self.assertNotIn("pack_path", manifest_text)
        self.assertNotIn("fake.svd", manifest_text)
        self.assertEqual((slim / "flm" / "main.FLM").read_bytes(), MAIN_FLM)
        self.assertEqual((slim / "flm" / "alt.FLM").read_bytes(), ALT_FLM)
        self.assertEqual((slim / "flm" / "opt_OPT.FLM").read_bytes(), OPT_FLM)
        # The synthetic archive contains a large unused SVD, so slim is smaller.
        slim_size = sum(p.stat().st_size for p in slim.rglob("*") if p.is_file())
        self.assertLess(slim_size, source_size)

        db = self.manager.database()
        self.assertEqual(db.registry.errors, [])
        self.assertEqual(db.stats()["models"], 2)
        chip = db.find("TESTDEV1")[0]
        self.assertEqual(chip.algoprog[0].algorithm, "main.FLM")
        self.assertEqual(chip.algooptb, "opt_OPT.FLM")
        self.assertEqual(chip.source_pack, str(slim))
        self.assertEqual(chip.extra["flash_ranges"],
                         [(0x08000000, 0x08010000)])
        self.assertNotIn("pack_path", chip.extra)
        self.assertNotIn("all_algos", chip.extra)
        self.assertEqual(db.flm_path("main.FLM"), slim / "flm" / "main.FLM")
        self.assertEqual(db.flm_path("alt.FLM"), slim / "flm" / "alt.FLM")
        self.assertEqual(db.flm_path("opt_OPT.FLM"), slim / "flm" / "opt_OPT.FLM")
        self.assertIsNone(db.flm_path("unused.FLM"))
        details = db.profile_details()
        self.assertEqual(len(details), 1)
        self.assertEqual(details[0]["path"], slim)
        self.assertEqual(details[0]["source_pack"], source.name)
        self.assertEqual(details[0]["device_count"], 2)
        self.assertEqual(details[0]["algorithms"], 3)
        stats = self.manager.storage_stats()
        self.assertEqual(stats["packs"], 1)
        self.assertEqual(stats["flm_files"], 3)
        self.assertEqual(stats["bytes"], slim_size)

    def test_duplicate_import_replaces_and_updates_cleanly(self):
        source = _make_pack(self.tmp / "src")
        first = self.manager.import_pack(source)
        second = self.manager.import_pack(source)
        self.assertEqual(first, second)
        self.assertEqual(len(self.manager.pack_files()), 1)
        self.assertEqual(len(list(first.iterdir())), 2)
        self.assertEqual(_hidden_entries(self.packs_dir), [])

        # Same pack identity (vendor + pack name), newer version with fewer FLMs.
        updated_devices = """
    <family Dfamily="TestFam" Dvendor="TestVendor:1">
      <subFamily DsubFamily="TestSub">
        <device Dname="TESTDEV1">
          <memory name="Flash" access="rx" start="0x08000000" size="0x10000" default="1" startup="1"/>
          <memory name="RAM" access="rwx" start="0x20000000" size="0x4000" default="1"/>
          <algorithm name="Flash/main.FLM" start="0x08000000" size="0x10000" default="1"/>
          <algorithm name="Flash/opt_OPT.FLM" start="0x1FFFC000" size="0x4" default="0"/>
        </device>
      </subFamily>
    </family>
"""
        updated = _make_pack(
            self.tmp / "src2",
            filename="TestVendor.TestSlimPack.1.0.1.pack",
            version="1.0.1",
            devices_xml=updated_devices,
        )
        dest = self.manager.import_pack(updated)
        self.assertEqual(dest, first)
        self.assertEqual(len(self.manager.pack_files()), 1)
        self.assertEqual(
            sorted(p.name for p in (dest / "flm").iterdir()),
            ["main.FLM", "opt_OPT.FLM"],
        )
        self.assertFalse((dest / "flm" / "alt.FLM").exists())
        manifest = json.loads((dest / MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], "1.0.1")
        self.assertEqual(manifest["source_pack"], updated.name)
        self.assertEqual(manifest["algorithms"], ["main.FLM", "opt_OPT.FLM"])
        self.assertEqual(_hidden_entries(self.packs_dir), [])

    def test_remove_pack_removes_slim_dir_and_invalidates_cache(self):
        source = _make_pack(self.tmp / "src")
        slim = self.manager.import_pack(source)
        db1 = self.manager.database()
        self.assertEqual(db1.stats()["models"], 2)
        self.assertIs(self.manager.database(), db1)

        self.manager.remove_pack(slim)
        self.assertFalse(slim.exists())
        self.assertEqual(self.manager.pack_files(), [])
        db2 = self.manager.database()
        self.assertIsNot(db2, db1)
        self.assertEqual(db2.stats()["models"], 0)

        # Manifest path is accepted as well, and removal is idempotent for a
        # missing direct child.
        slim2 = self.manager.import_pack(source)
        self.manager.remove_pack(slim2 / MANIFEST_NAME)
        self.assertFalse(slim2.exists())
        self.manager.remove_pack(slim2)

        # Paths outside the packs dir (or arbitrary files) are rejected.
        outside = self.tmp / "outside-slim"
        outside.mkdir()
        (outside / MANIFEST_NAME).write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.manager.remove_pack(outside)
        with self.assertRaises(ValueError):
            self.manager.remove_pack(self.packs_dir / ".." / "outside-slim")
        stray = self.packs_dir / "stray.txt"
        stray.write_text("x", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.manager.remove_pack(stray)
        self.assertTrue(stray.exists())

    def test_bad_pack_import_leaves_no_temp_and_keeps_existing(self):
        good = _make_pack(self.tmp / "src")
        slim = self.manager.import_pack(good)
        manifest_before = (slim / MANIFEST_NAME).read_bytes()

        bad_text = self.tmp / "bad" / "NotAZip.1.0.0.pack"
        bad_text.parent.mkdir(parents=True, exist_ok=True)
        bad_text.write_text("not a zip", encoding="utf-8")
        with self.assertRaises(Exception):
            self.manager.import_pack(bad_text)
        self.assertTrue(bad_text.is_file())
        self.assertEqual(_hidden_entries(self.packs_dir), [])

        no_pdsc = self.tmp / "bad" / "NoPdsc.1.0.0.pack"
        with zipfile.ZipFile(no_pdsc, "w") as zf:
            zf.writestr("readme.txt", b"no pdsc here")
        with self.assertRaises(ValueError):
            self.manager.import_pack(no_pdsc)
        self.assertEqual(_hidden_entries(self.packs_dir), [])

        self.assertEqual(self.manager.pack_files(), [slim])
        self.assertEqual((slim / MANIFEST_NAME).read_bytes(), manifest_before)
        self.assertEqual(
            sorted(p.name for p in (slim / "flm").iterdir()),
            ["alt.FLM", "main.FLM", "opt_OPT.FLM"],
        )

    def test_duplicate_flm_basename_conflict_is_reported(self):
        conflict_devices = """
    <family Dfamily="TestFam" Dvendor="TestVendor:1">
      <subFamily DsubFamily="TestSub">
        <device Dname="CONFLICT1">
          <memory name="Flash" access="rx" start="0x08000000" size="0x10000" default="1" startup="1"/>
          <memory name="RAM" access="rwx" start="0x20000000" size="0x4000" default="1"/>
          <algorithm name="A/dup.FLM" start="0x08000000" size="0x10000" default="1"/>
        </device>
        <device Dname="CONFLICT2">
          <memory name="Flash" access="rx" start="0x08000000" size="0x10000" default="1" startup="1"/>
          <memory name="RAM" access="rwx" start="0x20000000" size="0x4000" default="1"/>
          <algorithm name="B/dup.FLM" start="0x08000000" size="0x10000" default="1"/>
        </device>
      </subFamily>
    </family>
"""
        source = _make_pack(
            self.tmp / "conflict",
            filename="TestVendor.TestConflict.1.0.0.pack",
            pack_name="TestConflict",
            devices_xml=conflict_devices,
            extra_files={
                "A/dup.FLM": MAIN_FLM,
                "B/dup.FLM": ALT_FLM,
            },
        )
        with self.assertRaises(PackConflictError) as cm:
            self.manager.import_pack(source)
        self.assertIn("冲突", str(cm.exception))
        self.assertEqual(self.manager.pack_files(), [])
        self.assertEqual(_hidden_entries(self.packs_dir), [])
        self.assertTrue(source.is_file())

    def test_legacy_pack_auto_migration_and_idempotent(self):
        source = _make_pack(self.tmp / "src")
        legacy = self.packs_dir / source.name
        shutil.copy2(source, legacy)
        self.assertTrue(legacy.is_file())
        manager = self._fresh_manager()

        files = manager.pack_files()
        self.assertEqual(len(files), 1)
        slim = files[0]
        self.assertTrue((slim / MANIFEST_NAME).is_file())
        self.assertFalse(legacy.exists())
        self.assertFalse(list(self.packs_dir.glob("*.pack")))
        self.assertEqual(_hidden_entries(self.packs_dir), [])
        self.assertEqual(manager.last_migration_errors, [])
        self.assertEqual(
            sorted(p.name for p in (slim / "flm").iterdir()),
            ["alt.FLM", "main.FLM", "opt_OPT.FLM"],
        )
        db = manager.database()
        self.assertEqual(db.registry.errors, [])
        self.assertEqual(db.find("TESTDEV1")[0].algoprog[0].algorithm, "main.FLM")
        self.assertEqual(db.flm_path("main.FLM"), slim / "flm" / "main.FLM")

        # Idempotent: repeated calls return the same slim pack.
        self.assertEqual(manager.pack_files(), [slim])
        self.assertEqual(manager.database().stats()["models"], 2)

        # Crash recovery style: an identical raw copy left next to an already
        # installed slim pack is removed without creating a duplicate.
        duplicate = self.packs_dir / "AnotherName.1.0.0.pack"
        shutil.copy2(source, duplicate)
        self.assertEqual(manager.pack_files(), [slim])
        self.assertFalse(duplicate.exists())
        self.assertEqual(len(manager.pack_files()), 1)

    def test_partial_migration_failure_keeps_legacy_and_records_error(self):
        source = _make_pack(self.tmp / "src")
        legacy_good = self.packs_dir / source.name
        shutil.copy2(source, legacy_good)
        legacy_bad = self.packs_dir / "BadVendor.BadPack.9.9.9.pack"
        legacy_bad.write_text("not a zip", encoding="utf-8")

        errors = self.manager.migrate_legacy_packs()
        self.assertEqual(len(errors), 1)
        self.assertIn(str(legacy_bad), errors[0][0])
        self.assertTrue(legacy_bad.is_file())
        self.assertEqual(legacy_bad.read_text(encoding="utf-8"), "not a zip")
        self.assertFalse(legacy_good.exists())
        self.assertEqual(len(iter_slim_packs(self.packs_dir)), 1)
        self.assertEqual(_hidden_entries(self.packs_dir), [])

        db = self.manager.database()
        self.assertEqual(db.stats()["models"], 2)
        self.assertTrue(any(
            str(legacy_bad) == str(path) and reason
            for path, reason in db.registry.errors
        ), db.registry.errors)
        self.assertTrue(legacy_bad.is_file())
        self.assertEqual(len(iter_slim_packs(self.packs_dir)), 1)

    def test_readonly_legacy_pack_is_removed_after_migration(self):
        source = _make_pack(self.tmp / "src")
        legacy = self.packs_dir / source.name
        shutil.copy2(source, legacy)
        os.chmod(legacy, stat.S_IREAD)
        files = self.manager.pack_files()
        self.assertEqual(len(files), 1)
        self.assertFalse(legacy.exists())
        self.assertEqual(self.manager.last_migration_errors, [])
        self.assertEqual(_hidden_entries(self.packs_dir), [])

    def test_version_comparison_semantics(self):
        self.assertGreater(compare_pack_versions("1.10.0", "1.9.0"), 0)
        self.assertGreater(compare_pack_versions("2.2.0", "2.1.7"), 0)
        self.assertEqual(compare_pack_versions("2.2", "2.2.0"), 0)
        self.assertLess(compare_pack_versions("", "2.0.0"), 0)
        self.assertGreater(compare_pack_versions("2.0.0", ""), 0)
        self.assertEqual(compare_pack_versions("", ""), 0)
        self.assertLess(compare_pack_versions("1.0.0-rc1", "1.0.0"), 0)

    def test_legacy_migration_never_downgrades_existing_slim(self):
        newer = _make_pack(
            self.tmp / "newer",
            filename="TestVendor.TestSlimPack.2.2.0.pack",
            version="2.2.0",
            extra_files={"Flash/main.FLM": ALT_FLM},
        )
        slim = self.manager.import_pack(newer)
        manifest_path = slim / MANIFEST_NAME
        self.assertEqual(
            json.loads(manifest_path.read_text(encoding="utf-8"))["version"],
            "2.2.0",
        )
        self.assertEqual((slim / "flm" / "main.FLM").read_bytes(), ALT_FLM)

        # Explicitly importing an older version keeps the newer slim intact
        # and still leaves the external source archive untouched.
        older_external = _make_pack(
            self.tmp / "older",
            filename="TestVendor.TestSlimPack.2.1.7.pack",
            version="2.1.7",
            extra_files={"Flash/main.FLM": MAIN_FLM},
        )
        older_bytes = older_external.read_bytes()
        dest = self.manager.import_pack(older_external)
        self.assertEqual(dest, slim)
        self.assertEqual(
            json.loads(manifest_path.read_text(encoding="utf-8"))["version"],
            "2.2.0",
        )
        self.assertEqual((slim / "flm" / "main.FLM").read_bytes(), ALT_FLM)
        self.assertTrue(older_external.is_file())
        self.assertEqual(older_external.read_bytes(), older_bytes)

        # Migrating the legacy old .pack: never downgrade, clean up old raw.
        legacy_old = self.packs_dir / older_external.name
        shutil.copy2(older_external, legacy_old)
        errors = self.manager.migrate_legacy_packs()
        self.assertEqual(errors, [])
        self.assertFalse(legacy_old.exists())
        self.assertEqual(
            json.loads(manifest_path.read_text(encoding="utf-8"))["version"],
            "2.2.0",
        )
        self.assertEqual((slim / "flm" / "main.FLM").read_bytes(), ALT_FLM)
        self.assertTrue(any(
            path == str(legacy_old) and "2.2.0" in reason
            for path, reason in self.manager.last_migration_skipped
        ), self.manager.last_migration_skipped)

        # Equal version must not replace the existing slim either.
        equal = _make_pack(
            self.tmp / "equal",
            filename="TestVendor.TestSlimPack.2.2.0.pack",
            version="2.2.0",
            extra_files={"Flash/main.FLM": OPT_FLM},
        )
        legacy_equal = self.packs_dir / "EqualCopy.2.2.0.pack"
        shutil.copy2(equal, legacy_equal)
        errors = self.manager.migrate_legacy_packs()
        self.assertEqual(errors, [])
        self.assertFalse(legacy_equal.exists())
        self.assertEqual(
            json.loads(manifest_path.read_text(encoding="utf-8"))["version"],
            "2.2.0",
        )
        self.assertEqual((slim / "flm" / "main.FLM").read_bytes(), ALT_FLM)
        self.assertEqual(len(self.manager.last_migration_skipped), 1)

        # A newer legacy .pack atomically replaces the slim directory.
        newest = _make_pack(
            self.tmp / "newest",
            filename="TestVendor.TestSlimPack.3.0.0.pack",
            version="3.0.0",
            extra_files={"Flash/main.FLM": OPT_FLM},
        )
        legacy_new = self.packs_dir / newest.name
        shutil.copy2(newest, legacy_new)
        errors = self.manager.migrate_legacy_packs()
        self.assertEqual(errors, [])
        self.assertFalse(legacy_new.exists())
        self.assertEqual(
            json.loads(manifest_path.read_text(encoding="utf-8"))["version"],
            "3.0.0",
        )
        self.assertEqual(
            json.loads(manifest_path.read_text(encoding="utf-8"))["source_pack"],
            newest.name,
        )
        self.assertEqual((slim / "flm" / "main.FLM").read_bytes(), OPT_FLM)
        self.assertEqual(self.manager.last_migration_skipped, [])
        self.assertEqual(_hidden_entries(self.packs_dir), [])

    def test_missing_version_legacy_does_not_downgrade(self):
        versioned = _make_pack(
            self.tmp / "versioned",
            filename="TestVendor.TestSlimPack.2.0.0.pack",
            version="2.0.0",
            extra_files={"Flash/main.FLM": ALT_FLM},
        )
        slim = self.manager.import_pack(versioned)
        manifest_path = slim / MANIFEST_NAME
        unversioned = _make_pack(
            self.tmp / "unversioned",
            filename="TestVendor.TestSlimPack.pack",
            version="",
            extra_files={"Flash/main.FLM": MAIN_FLM},
        )
        legacy = self.packs_dir / unversioned.name
        shutil.copy2(unversioned, legacy)
        errors = self.manager.migrate_legacy_packs()
        self.assertEqual(errors, [])
        self.assertFalse(legacy.exists())
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], "2.0.0")
        self.assertEqual((slim / "flm" / "main.FLM").read_bytes(), ALT_FLM)
        self.assertEqual(len(self.manager.last_migration_skipped), 1)

        # A concrete-version source can upgrade an unversioned slim pack.
        self.manager.remove_pack(slim)
        slim = self.manager.import_pack(unversioned)
        self.assertEqual(
            json.loads((slim / MANIFEST_NAME).read_text(
                encoding="utf-8"))["version"],
            "",
        )
        legacy_new = self.packs_dir / versioned.name
        shutil.copy2(versioned, legacy_new)
        errors = self.manager.migrate_legacy_packs()
        self.assertEqual(errors, [])
        self.assertFalse(legacy_new.exists())
        manifest = json.loads(
            (slim / MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], "2.0.0")
        self.assertEqual((slim / "flm" / "main.FLM").read_bytes(), ALT_FLM)

    def test_slim_pack_loads_without_source_pack_or_pyocd(self):
        source = _make_pack(self.tmp / "src")
        slim = self.manager.import_pack(source)
        source.unlink()
        self.assertFalse(source.exists())

        with patch(
            "emberdap.support.pack_store.parse_pack_source",
            side_effect=AssertionError("slim pack must not parse a .pack"),
        ), patch(
            "pyocd.target.pack.cmsis_pack.CmsisPack",
            side_effect=AssertionError("slim pack must not invoke pyOCD"),
        ):
            loader = CmsisPackLoader()
            self.assertTrue(loader.can_load(slim))
            loaded = loader.load(slim, self.cache_dir)
            self.assertEqual(loaded.path, slim)
            self.assertEqual(loaded.name, "TestSlimPack")
            self.assertEqual(loaded.vendor, "TestVendor")
            self.assertEqual(loaded.version, "1.0.0")
            self.assertEqual(len(loaded.devices), 2)
            self.assertEqual(loaded.algorithms["main.FLM"],
                             slim / "flm" / "main.FLM")
            self.assertNotIn("device_errors", loaded.meta)
            self.assertEqual(loaded.meta["flm_dir"], str(slim / "flm"))
            self.assertEqual(loaded.meta["source_pack"], source.name)

            reg = SupportRegistry.from_directories(
                [loader], [], [self.profile_dir], [slim], self.cache_dir,
            )
            self.assertEqual(reg.errors, [])
            self.assertEqual(len(reg.loaded_packs), 1)
            self.assertEqual(reg.loaded_packs[0].path, slim)
            self.assertEqual(reg.flm_path("opt_OPT.FLM"),
                             slim / "flm" / "opt_OPT.FLM")

        # The raw .pack loader still works for direct callers/imports.
        raw_loaded = CmsisPackLoader().load(FIXTURE_PACK, self.tmp / "raw-cache")
        self.assertEqual(len(raw_loaded.devices), 3)
        self.assertTrue(raw_loaded.algorithms["STM32F4xx_1024.FLM"].is_file())

    def test_corrupt_slim_pack_records_registry_error(self):
        source = _make_pack(self.tmp / "src")
        slim = self.manager.import_pack(source)
        (slim / "flm" / "alt.FLM").unlink()
        manager = self._fresh_manager()
        db = manager.database()
        self.assertEqual(db.stats()["models"], 0)
        self.assertTrue(any(
            str(path) == str(slim) and "alt.FLM" in reason
            for path, reason in db.registry.errors
        ), db.registry.errors)
        self.assertEqual(manager.pack_files(), [slim])

        # Corrupt manifest JSON is also reported rather than crashing.
        (slim / MANIFEST_NAME).write_text("{ not json", encoding="utf-8")
        manager.invalidate_cache()
        db2 = manager.database()
        self.assertTrue(any(
            str(path) == str(slim) and "manifest" in reason
            for path, reason in db2.registry.errors
        ), db2.registry.errors)

    def test_database_cache_tracks_slim_files_and_import_invalidates(self):
        source = _make_pack(self.tmp / "src")
        slim = self.manager.import_pack(source)
        db1 = self.manager.database()
        self.assertIs(self.manager.database(), db1)

        flm = slim / "flm" / "main.FLM"
        st = flm.stat()
        os.utime(flm, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
        db2 = self.manager.database()
        self.assertIsNot(db2, db1)
        self.assertEqual(db2.stats(), db1.stats())

        manifest_path = slim / MANIFEST_NAME
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["name"] = "RenamedPack"
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        st = manifest_path.stat()
        os.utime(manifest_path, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
        db3 = self.manager.database()
        self.assertIsNot(db3, db2)
        self.assertEqual(db3.registry.loaded_packs[0].name, "RenamedPack")

        # Importing a newer version replaces the slim pack and clears cache.
        newer = _make_pack(
            self.tmp / "newer_cache",
            filename="TestVendor.TestSlimPack.1.0.1.pack",
            version="1.0.1",
        )
        self.manager.import_pack(newer)
        db4 = self.manager.database()
        self.assertIsNot(db4, db3)
        self.assertEqual(db4.registry.loaded_packs[0].name, "TestSlimPack")
        self.assertEqual(db4.registry.loaded_packs[0].version, "1.0.1")

    def test_fixture_pack_import_and_profile_details(self):
        manager = SupportPackManager(
            packs_dir=self.packs_dir,
            cache_dir=self.cache_dir,
            profile_dirs=[ROOT / "profiles"],
        )
        slim = manager.import_pack(FIXTURE_PACK)
        self.assertTrue((slim / MANIFEST_NAME).is_file())
        self.assertFalse(list(self.packs_dir.glob("*.pack")))
        manifest = json.loads((slim / MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "EmberTestSTM32F4_DFP")
        self.assertEqual(manifest["source_pack"], FIXTURE_PACK.name)
        self.assertEqual(
            sorted(manifest["algorithms"]),
            [
                "STM32F40xxx_41xxx_OPT.FLM",
                "STM32F4xx_1024.FLM",
                "STM32F4xx_512.FLM",
            ],
        )
        db = manager.database()
        self.assertEqual(db.registry.errors, [])
        self.assertEqual(db.stats(), {"vendors": 1, "series": 1, "models": 3})
        details = db.profile_details()
        self.assertEqual(len(details), 1)
        self.assertEqual(details[0]["path"], slim)
        self.assertEqual(details[0]["source_pack"], FIXTURE_PACK.name)
        self.assertEqual(details[0]["supported_count"], 3)
        chip = db.find("STM32F407ZG")[0]
        self.assertEqual(db.flm_path(chip.algoprog[0].algorithm),
                         slim / "flm" / "STM32F4xx_1024.FLM")
        self.assertEqual(db.flm_path(chip.algooptb),
                         slim / "flm" / "STM32F40xxx_41xxx_OPT.FLM")
        self.assertTrue(FIXTURE_PACK.is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
