# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Unit tests for Linux platform policy, path resolution and packaging helpers."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
SCRIPTS = ROOT / "scripts"
for entry in (str(SRC), str(SCRIPTS), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from PySide6.QtCore import Qt  # noqa: E402

from emberdap import dap as dap_module  # noqa: E402
from emberdap.gui.file_dialogs import FileDialogService  # noqa: E402
from emberdap.gui.platform_policy import (  # noqa: E402
    DESKTOP_FILE_NAME,
    UiPlatformPolicy,
)
from emberdap.i18n.catalog import LanguageCatalog, normalize_locale  # noqa: E402
from emberdap.i18n.translator import system_locale  # noqa: E402
from emberdap.support import paths as paths_module  # noqa: E402
from emberdap.support.pack_store import legacy_pack_files  # noqa: E402
from emberdap.support.pack_manager import SupportPackManager  # noqa: E402
from support_fixtures import FIXTURE_PACK, patched_env  # noqa: E402


class _FakeApp:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def setApplicationName(self, value: str) -> None:  # noqa: N802
        self.values["applicationName"] = value

    def setOrganizationName(self, value: str) -> None:  # noqa: N802
        self.values["organizationName"] = value

    def setApplicationDisplayName(self, value: str) -> None:  # noqa: N802
        self.values["applicationDisplayName"] = value

    def setDesktopFileName(self, value: str) -> None:  # noqa: N802
        self.values["desktopFileName"] = value


class UiPlatformPolicyTests(unittest.TestCase):
    def test_popup_flags_for_wayland_and_offscreen_use_qt_popup(self) -> None:
        for platform_name in ("wayland", "offscreen", "minimal"):
            policy = UiPlatformPolicy(os_name="linux", platform_name=platform_name)
            flags = policy.search_popup_flags()
            self.assertEqual(int(flags) & int(Qt.WindowType_Mask),
                             int(Qt.Popup), platform_name)
            if platform_name == "wayland":
                self.assertFalse(policy.can_position_windows)
            else:
                self.assertTrue(policy.can_position_windows)

    def test_popup_flags_for_xcb_use_popup_and_windows_keeps_tool(self) -> None:
        policy = UiPlatformPolicy(os_name="linux", platform_name="xcb")
        flags = policy.search_popup_flags()
        self.assertEqual(int(flags) & int(Qt.WindowType_Mask), int(Qt.Popup))
        self.assertTrue(policy.can_position_windows)
        for os_name, platform_name in (("win32", "windows"), ("darwin", "cocoa")):
            policy = UiPlatformPolicy(os_name=os_name, platform_name=platform_name)
            flags = policy.search_popup_flags()
            self.assertEqual(int(flags) & int(Qt.WindowType_Mask),
                             int(Qt.Tool), platform_name)

    def test_configure_application_sets_identity(self) -> None:
        app = _FakeApp()
        policy = UiPlatformPolicy(os_name="linux", platform_name="wayland")
        policy.configure_application(app)  # type: ignore[arg-type]
        self.assertEqual(app.values["applicationName"], "EmberDAP")
        self.assertEqual(app.values["desktopFileName"], DESKTOP_FILE_NAME)
        self.assertIn("Noto Sans CJK SC", policy.preferred_font_families())


class FileDialogServiceTests(unittest.TestCase):
    def test_ensure_suffix_follows_selected_filter(self) -> None:
        self.assertEqual(
            FileDialogService.ensure_suffix("dump", "BIN (*.bin *.BIN)", ".bin"),
            "dump.bin",
        )
        self.assertEqual(
            FileDialogService.ensure_suffix("dump", "Intel HEX (*.hex *.HEX)", ".bin"),
            "dump.hex",
        )
        self.assertEqual(
            FileDialogService.ensure_suffix("dump.BIN", "Intel HEX (*.hex)", ".hex"),
            "dump.BIN",
        )
        self.assertEqual(
            FileDialogService.ensure_suffix("dump", "", ".hex"), "dump.hex"
        )


class LocaleAndCatalogTests(unittest.TestCase):
    def test_normalize_posix_locale(self) -> None:
        self.assertEqual(normalize_locale("zh_CN.UTF-8"), "zh-CN")
        self.assertEqual(normalize_locale("sr_RS@latin"), "sr-RS")
        self.assertEqual(normalize_locale("en_US.UTF-8@euro"), "en-US")

    def test_system_locale_from_environment(self) -> None:
        env = {"LANG": "en_US.UTF-8"}
        with patch.dict(os.environ, env, clear=False):
            os.environ.pop("LC_ALL", None)
            os.environ.pop("LC_MESSAGES", None)
            self.assertEqual(system_locale(), "en-US")
        with patch.dict(os.environ, {"LC_ALL": "C.UTF-8"}, clear=False):
            self.assertEqual(system_locale(), "en-US")
        with patch.dict(os.environ, {"LANG": "zh_CN.UTF-8"}, clear=False):
            os.environ.pop("LC_ALL", None)
            os.environ.pop("LC_MESSAGES", None)
            self.assertEqual(system_locale(), "zh-CN")

    def test_catalog_accepts_bom_and_uppercase_extension(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            payload = (
                '\ufeff{"meta": {"locale": "en-US", "name": "English"},'
                ' "strings": {"a": "A"}}'
            )
            (directory / "EN-US.JSON").write_text(payload, encoding="utf-8")
            catalog = LanguageCatalog.discover([directory])
            self.assertEqual(catalog.errors, ())
            pack = catalog.pack("en-US")
            self.assertIsNotNone(pack)
            self.assertEqual(pack.strings["a"], "A")


class PathResolutionTests(unittest.TestCase):
    def test_xdg_config_home_is_honored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_home = Path(tmp) / "xdg"
            with patched_env(EMBERDAP_HOME=None, XDG_CONFIG_HOME=str(config_home)):
                with patch.object(paths_module.sys, "platform", "linux"):
                    data_dir = paths_module.app_data_dir()
                    self.assertEqual(data_dir, config_home / "emberdap")
                    self.assertTrue(data_dir.is_dir())
                    self.assertEqual(
                        paths_module.settings_file(),
                        config_home / "emberdap" / "settings.ini",
                    )

    def test_share_data_dirs_include_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / "prefix"
            share = prefix / "share" / "emberdap" / "profiles"
            share.mkdir(parents=True)
            with patch.object(paths_module.sys, "prefix", str(prefix)):
                dirs = paths_module.share_data_dirs()
            self.assertIn(prefix / "share" / "emberdap", dirs)

    def test_default_packs_dir_lives_in_application_root(self) -> None:
        self.assertEqual(paths_module.app_root_dir(), ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            software_root = tmp_path / "EmberDAP"
            with patched_env(
                EMBERDAP_HOME=None,
                EMBERDAP_PACKS=None,
                XDG_CONFIG_HOME=str(tmp_path / ".config"),
            ):
                with patch.object(
                    paths_module, "app_root_dir", return_value=software_root
                ):
                    packs_dir = paths_module.user_packs_dir()
            self.assertEqual(packs_dir, software_root / "packs")
            self.assertTrue(packs_dir.is_dir())

    def test_packs_dir_env_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            custom = Path(tmp) / "custom-packs"
            with patched_env(EMBERDAP_PACKS=str(custom), EMBERDAP_HOME=None):
                self.assertEqual(paths_module.user_packs_dir(), custom)
            self.assertTrue(custom.is_dir())

    def test_frozen_app_root_uses_executable_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "EmberDAP" / "EmberDAP"
            exe.parent.mkdir(parents=True)
            exe.write_text("", encoding="utf-8")
            with patch.object(paths_module.sys, "frozen", True, create=True), \
                    patch.object(paths_module.sys, "executable", str(exe)):
                self.assertEqual(
                    paths_module.app_root_dir().resolve(), exe.parent.resolve()
                )

    def test_profile_override_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env_dir = Path(tmp) / "env-profiles"
            env_dir.mkdir()
            home = Path(tmp) / "home"
            with patched_env(
                EMBERDAP_HOME=str(home),
                EMBERDAP_PROFILES=str(env_dir),
            ):
                dirs = paths_module.builtin_profiles_dirs()
                self.assertEqual(dirs[-1], env_dir)
                self.assertIn(ROOT / "profiles", dirs)
                self.assertLess(
                    dirs.index(ROOT / "profiles"), dirs.index(env_dir)
                )
                effective = paths_module.effective_profile_dirs()
                self.assertEqual(effective[-1], home / "profiles")
                self.assertLess(
                    effective.index(env_dir), effective.index(home / "profiles")
                )


class ProbeLifecycleTests(unittest.TestCase):
    class _Interface:
        def __init__(self) -> None:
            self.closed = False
            self.close_calls = 0

        def close(self) -> None:
            self.closed = True
            self.close_calls += 1

    class _Device:
        def __init__(self) -> None:
            self._interface = ProbeLifecycleTests._Interface()
            self.close_calls = 0
            self.open_calls = 0

        def get_unique_id(self) -> str:
            return "fake-uid"

        def open(self) -> None:
            self.open_calls += 1
            if self.open_calls == 1:
                raise RuntimeError("identify failed after claiming interface")

        def close(self) -> None:
            # Simulate pyOCD returning early while _is_open is still False.
            self.close_calls += 1

    def test_failed_open_releases_claimed_interface(self) -> None:
        dev = self._Device()
        probe = dap_module.CmsisDapProbe(dev)
        with self.assertRaises(RuntimeError):
            probe.open()
        self.assertEqual(dev._interface.close_calls, 1)
        self.assertTrue(dev._interface.closed)
        self.assertFalse(probe._open)
        # A later open attempt must be allowed to retry the underlying device.
        probe.open()
        self.assertTrue(probe._open)
        probe.close()
        self.assertFalse(probe._open)

    def test_safe_unique_id_closes_probe_opened_for_lookup(self) -> None:
        dev = self._Device()
        dev.open = lambda: None  # type: ignore[method-assign]
        calls = {"get": 0}

        def get_uid() -> str:
            calls["get"] += 1
            if calls["get"] == 1:
                raise RuntimeError("not ready before open")
            return "uid-after-open"

        dev.get_unique_id = get_uid  # type: ignore[method-assign]
        self.assertEqual(dap_module.safe_unique_id(dev), "uid-after-open")
        self.assertEqual(dev._interface.close_calls, 1)

    def test_info_falls_back_to_usb_descriptor_names(self) -> None:
        dev = self._Device()
        dev.vendor_name = "Horco"
        dev.product_name = "Horco CMSIS-DAP"
        dev.identify = lambda item: None  # type: ignore[method-assign]
        probe = dap_module.CmsisDapProbe(dev)
        info = probe.info()
        self.assertEqual(info.vendor, "Horco")
        self.assertEqual(info.product, "Horco CMSIS-DAP")


class LegacyPackCaseTests(unittest.TestCase):
    def test_uppercase_pack_suffix_is_discovered_and_migrated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            packs_dir = home / "packs"
            packs_dir.mkdir()
            legacy = packs_dir / "Fixture.PACK"
            legacy.write_bytes(FIXTURE_PACK.read_bytes())
            self.assertEqual(legacy_pack_files(packs_dir), [legacy])
            with patched_env(EMBERDAP_HOME=str(home)):
                manager = SupportPackManager(
                    packs_dir=packs_dir, cache_dir=home / "cache"
                )
                errors = manager.migrate_legacy_packs()
            self.assertEqual(errors, [])
            self.assertFalse(legacy.exists())
            self.assertTrue(list(packs_dir.glob("*/manifest.json")))


class BuildKitTests(unittest.TestCase):
    def test_linux_layout_keeps_ime_and_trims_gtk_plugin(self) -> None:
        from build_kit.layout import LinuxBuildLayout

        layout = LinuxBuildLayout()
        trim = layout.trim_paths()
        required = layout.required_paths()
        self.assertIn(
            "_internal/PySide6/Qt/plugins/platforminputcontexts/libibusplatforminputcontextplugin.so",
            required,
        )
        self.assertFalse(
            any("platforminputcontexts/libibus" in path for path in trim)
        )
        self.assertIn(
            "_internal/PySide6/Qt/plugins/platformthemes/libqgtk3.so", trim
        )
        self.assertIn("_internal/PySide6/Qt/translations", trim)

    def test_setup_collector_ships_all_profiles_and_assets(self) -> None:
        import importlib.util

        if importlib.util.find_spec("setuptools") is None:
            self.skipTest("setuptools is not installed")
        spec = importlib.util.spec_from_file_location(
            "emberdap_setup_for_test", ROOT / "setup.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        entries = module.ShareDataCollector(ROOT).collect()
        destinations = {dest for dest, _files in entries}
        self.assertIn("share/emberdap/assets/branding", destinations)
        self.assertIn("share/emberdap/lang", destinations)
        self.assertIn("share/emberdap/profiles/STMicroelectronics/STM32F4", destinations)
        profile_files = [
            file for dest, files in entries
            if dest.startswith("share/emberdap/profiles")
            for file in files
            if Path(file).suffix.lower() in {".json", ".jsonc"}
        ]
        source_profiles = [
            path for path in (ROOT / "profiles").rglob("*")
            if path.is_file() and path.suffix.lower() in {".json", ".jsonc"}
        ]
        self.assertEqual(len(profile_files), len(source_profiles))


if __name__ == "__main__":
    unittest.main()
