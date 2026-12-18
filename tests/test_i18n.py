# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Unit tests for language packs, lookup, fallback and hot-reload semantics."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from emberdap.branding import APP_TITLE  # noqa: E402
from emberdap.i18n import (  # noqa: E402
    DEFAULT_LOCALE,
    LanguageCatalog,
    LanguagePack,
    LanguagePackError,
    Translator,
    format_message,
    normalize_locale,
)


def _write_pack(path: Path, locale: str, name: str, strings: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"meta": {"locale": locale, "name": name}, "strings": strings},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


class TempDirsMixin:
    def setUp(self) -> None:  # noqa: N802
        self.tmp = Path(tempfile.mkdtemp(prefix="emberdap-i18n-test-"))
        self.builtin = self.tmp / "builtin"
        self.user = self.tmp / "user"
        self.builtin.mkdir()
        self.user.mkdir()

    def tearDown(self) -> None:  # noqa: N802
        shutil.rmtree(self.tmp, ignore_errors=True)


class LanguagePackTests(TempDirsMixin, unittest.TestCase):
    def test_normalize_locale(self) -> None:
        self.assertEqual(normalize_locale("zh_cn"), "zh-CN")
        self.assertEqual(normalize_locale("EN-us"), "en-US")
        self.assertEqual(normalize_locale("zh-hans-cn"), "zh-Hans-CN")
        self.assertEqual(normalize_locale(""), "")

    def test_format_message(self) -> None:
        self.assertEqual(format_message("0x{addr:08X}", {"addr": 0x1234}), "0x00001234")
        self.assertEqual(format_message("{a} / {b}", {"a": 1, "b": 2}), "1 / 2")
        self.assertEqual(format_message("{{literal}}", {}), "{{literal}}")
        self.assertEqual(format_message("{literal}", {}), "{literal}")
        self.assertEqual(format_message("{a} {b}", {"a": 1}), "{a} {b}")

    def test_pack_validation(self) -> None:
        path = self.tmp / "zh-CN.json"
        _write_pack(path, "zh-CN", "简体中文", {"a": "甲"})
        pack = LanguagePack.from_file(path)
        self.assertEqual(pack.locale, "zh-CN")
        self.assertEqual(pack.name, "简体中文")
        self.assertEqual(pack.get("a"), "甲")

        bad_cases = [
            ("not json", "invalid JSON"),
            (json.dumps({"meta": {"locale": "zh-CN", "name": "中文"}}), "missing 'strings'"),
            (json.dumps({"meta": {"locale": "bad locale!", "name": "中文"}, "strings": {}}), "meta.locale"),
            (json.dumps({"meta": {"locale": "zh-CN", "name": "中文"}, "strings": {"a": 1}}), "must be a string"),
            ('{"meta":{"locale":"zh-CN","name":"中文"},"strings":{"a":"1","a":"2"}}', "duplicate JSON key"),
        ]
        for raw, expected in bad_cases:
            with self.subTest(expected=expected):
                path.write_text(raw, encoding="utf-8")
                with self.assertRaises(LanguagePackError) as ctx:
                    LanguagePack.from_file(path)
                self.assertIn(expected, str(ctx.exception))

    def test_catalog_discovery_merges_user_overrides(self) -> None:
        _write_pack(self.builtin / "zh-CN.json", "zh-CN", "简体中文", {"a": "甲", "b": "乙"})
        _write_pack(self.builtin / "en-US.json", "en-US", "English", {"a": "A", "b": "B"})
        _write_pack(self.builtin / "fr-FR.json", "fr-FR", "Français", {"a": "A-fr"})
        _write_pack(self.user / "zh-CN.json", "zh-CN", "简体中文", {"b": "乙改"})
        (self.builtin / "broken.json").write_text("{", encoding="utf-8")

        catalog = LanguageCatalog.discover([self.builtin, self.user])
        self.assertEqual(len(catalog.errors), 1)
        zh = catalog.pack("zh-CN")
        assert zh is not None
        self.assertEqual(zh.strings, {"a": "甲", "b": "乙改"})
        self.assertEqual([info.locale for info in catalog.locales()], ["zh-CN", "en-US", "fr-FR"])
        self.assertEqual(catalog.resolve("en"), "en-US")
        self.assertEqual(catalog.resolve("zh_cn"), "zh-CN")
        self.assertEqual(catalog.resolve("fr-CA"), "fr-FR")
        self.assertIsNone(catalog.resolve("xx-XX"))


class TranslatorTests(TempDirsMixin, unittest.TestCase):
    def _make_base(self) -> None:
        _write_pack(
            self.builtin / "zh-CN.json",
            "zh-CN",
            "简体中文",
            {"greet": "你好 {name}", "only_zh": "仅中文", "num": "0x{value:08X}"},
        )
        _write_pack(
            self.builtin / "en-US.json",
            "en-US",
            "English",
            {"greet": "Hello {name}", "num": "0x{value:08X}"},
        )

    def test_switch_fallback_format_and_signals(self) -> None:
        self._make_base()
        translator = Translator(
            lang_dirs=[self.builtin], user_dir=self.user, locale="zh-CN"
        )
        events: list[str] = []
        translator.languageChanged.connect(events.append)
        self.assertEqual(translator.locale, "zh-CN")
        self.assertEqual(translator.tr("greet", name="Ember"), "你好 Ember")
        self.assertEqual(translator.tr("only_zh"), "仅中文")
        self.assertEqual(translator.tr("num", value=0x1A), "0x0000001A")
        self.assertEqual(translator.tr("greet"), "你好 {name}")
        self.assertEqual(translator.tr("missing.key"), "missing.key")

        self.assertEqual(translator.set_locale("en"), "en-US")
        self.assertEqual(events, ["en-US"])
        self.assertEqual(translator.tr("greet", name="Ember"), "Hello Ember")
        self.assertEqual(translator.tr("only_zh"), "仅中文")
        self.assertEqual(translator.locale_name(), "English")
        self.assertEqual([info.locale for info in translator.available_locales()], ["zh-CN", "en-US"])

        self.assertEqual(translator.set_locale("unknown-XX"), DEFAULT_LOCALE)
        self.assertEqual(events, ["en-US", "zh-CN"])

    def test_reload_updates_and_keeps_previous_strings_on_error(self) -> None:
        self._make_base()
        _write_pack(self.user / "en-US.json", "en-US", "English", {"greet": "Hi {name}"})
        translator = Translator(
            lang_dirs=[self.builtin], user_dir=self.user, locale="en-US"
        )
        changed: list[str] = []
        failures: list[str] = []
        translator.languageChanged.connect(changed.append)
        translator.reloadFailed.connect(failures.append)
        self.assertEqual(translator.tr("greet", name="Ember"), "Hi Ember")

        _write_pack(self.user / "en-US.json", "en-US", "English", {"greet": "Hey {name}"})
        translator.reload()
        self.assertEqual(translator.tr("greet", name="Ember"), "Hey Ember")
        self.assertEqual(changed, ["en-US"])

        (self.user / "en-US.json").write_text("{broken", encoding="utf-8")
        translator.reload()
        self.assertEqual(translator.tr("greet", name="Ember"), "Hey Ember")
        self.assertTrue(translator.errors)
        self.assertTrue(failures)
        self.assertEqual(changed, ["en-US"])

        (self.user / "en-US.json").unlink()
        translator.reload()
        self.assertEqual(translator.tr("greet", name="Ember"), "Hello Ember")
        self.assertEqual(translator.errors, ())
        self.assertEqual(changed, ["en-US", "en-US"])

    def test_new_user_locale_is_discovered(self) -> None:
        self._make_base()
        translator = Translator(
            lang_dirs=[self.builtin], user_dir=self.user, locale="zh-CN"
        )
        locales_changed: list[bool] = []
        translator.languagesChanged.connect(lambda: locales_changed.append(True))
        _write_pack(self.user / "de-DE.json", "de-DE", "Deutsch", {"greet": "Hallo {name}"})
        translator.reload()
        self.assertEqual(locales_changed, [True])
        self.assertIn("de-DE", [info.locale for info in translator.available_locales()])
        self.assertEqual(translator.set_locale("de"), "de-DE")
        self.assertEqual(translator.tr("greet", name="Ember"), "Hallo Ember")
        # Missing keys fall back to the default (source) language pack.
        self.assertEqual(translator.tr("only_zh"), "仅中文")

    def test_watch_option_starts_and_stops(self) -> None:
        self._make_base()
        translator = Translator(
            lang_dirs=[self.builtin], user_dir=self.user, locale="zh-CN", watch=True
        )
        self.assertTrue(translator.is_watching)
        translator.stop_watching()
        self.assertFalse(translator.is_watching)


class ShippedLanguagePackTests(TempDirsMixin, unittest.TestCase):
    def test_shipped_packs_validate_and_match_default_title(self) -> None:
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "check_i18n.py")],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("i18n check OK", result.stdout)

        translator = Translator(
            lang_dirs=[ROOT / "assets" / "lang"],
            user_dir=self.user,
            locale="zh-CN",
        )
        self.assertEqual(translator.locale, DEFAULT_LOCALE)
        self.assertEqual(translator.tr("app.title"), APP_TITLE)
        self.assertIn("通用", translator.tr("app.title"))
        self.assertIn("简体中文", translator.locale_name("zh-CN"))
        self.assertEqual(translator.set_locale("en"), "en-US")
        self.assertIn("Universal CMSIS-DAP", translator.tr("app.title"))
        self.assertEqual(translator.locale_name(), "English")
        self.assertNotEqual(translator.tr("app.title"), translator.tr("app.title_with_file"))


if __name__ == "__main__":
    unittest.main()
