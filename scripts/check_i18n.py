# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Validate built-in language packs and source translation keys.

Usage:
    python scripts/check_i18n.py

Checks:
* every built-in pack has valid JSON, meta fields and string values;
* zh-CN and en-US have identical key sets and identical placeholders;
* every key referenced from the source exists in both packs.

The script exits with status 1 when an error is found, making it suitable for
local checks and CI.
"""
from __future__ import annotations

import ast
import re
import string
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
LANG_DIR = ROOT / "assets" / "lang"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from emberdap.i18n.catalog import (  # noqa: E402
    DEFAULT_LOCALE,
    LanguagePack,
    LanguagePackError,
)

_TR_KEY_RE = re.compile(
    r"^(?:app|main|dialog|hex|custom_flm|probe|rtt|dap|target|firmware|flash|cli|"
    r"option_bytes|support)\.[A-Za-z0-9_.]+$"
)
_TR_FUNCS = {
    "tr",
    "bind_text",
    "bind_title",
    "bind_tooltip",
    "bind_placeholder",
    "bind_window_title",
    "bind_call",
}
_BIND_KEY_FIRST = {"tr", "bind_text", "bind_title", "bind_tooltip", "bind_placeholder", "bind_window_title"}
_BIND_KEY_SECOND = {"bind_setter"}


def _placeholders(template: str) -> set[str]:
    fields: set[str] = set()
    try:
        parsed = list(string.Formatter().parse(template))
    except ValueError:
        return {"<invalid-format>"}
    for _literal, field_name, _format_spec, _conversion in parsed:
        if field_name is None:
            continue
        base = field_name.split(".", 1)[0].split("[", 1)[0]
        if base:
            fields.add(base)
    return fields


def _source_keys() -> dict[str, set[str]]:
    used: dict[str, set[str]] = {}
    for path in sorted(SRC.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        found: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if _TR_KEY_RE.match(node.value):
                    found.add(node.value)
            elif isinstance(node, ast.Call):
                fn = node.func
                name = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else "")
                index = 0 if name in _BIND_KEY_FIRST else (1 if name in _BIND_KEY_SECOND else None)
                if name in _TR_FUNCS and index is not None and len(node.args) > index:
                    arg = node.args[index]
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        found.add(arg.value)
        if found:
            used[str(path.relative_to(ROOT))] = found
    return used


def main() -> int:
    errors: list[str] = []
    packs: dict[str, LanguagePack] = {}
    for path in sorted(LANG_DIR.glob("*.json")):
        try:
            pack = LanguagePack.from_file(path)
        except LanguagePackError as exc:
            errors.append(f"invalid language pack: {exc}")
            continue
        if pack.locale in packs:
            errors.append(f"duplicate locale {pack.locale}: {path.name}")
        packs[pack.locale] = pack
    if DEFAULT_LOCALE not in packs:
        errors.append(f"missing default locale pack: {DEFAULT_LOCALE}")
    if "en-US" not in packs:
        errors.append("missing reference locale pack: en-US")

    base = packs.get("en-US")
    if DEFAULT_LOCALE in packs and base is not None:
        zh = packs[DEFAULT_LOCALE]
        missing = sorted(set(base.strings) - set(zh.strings))
        extra = sorted(set(zh.strings) - set(base.strings))
        for key in missing:
            errors.append(f"key missing in {DEFAULT_LOCALE}: {key}")
        for key in extra:
            errors.append(f"key missing in en-US: {key}")
        for key in sorted(set(zh.strings) & set(base.strings)):
            zh_ph = _placeholders(zh.strings[key])
            en_ph = _placeholders(base.strings[key])
            if zh_ph != en_ph:
                errors.append(f"placeholder mismatch for {key}: zh={sorted(zh_ph)} en={sorted(en_ph)}")
            if not zh.strings[key].strip() or not base.strings[key].strip():
                errors.append(f"empty translation for {key}")
            # Verify every format spec compiles for representative values.
            template = base.strings[key]
            if _placeholders(template):
                sample = {name: 0 for name in _placeholders(template)}
                try:
                    template.format(**sample)
                except (ValueError, IndexError):
                    errors.append(f"invalid format spec for {key}: {template!r}")

    used_by_file = _source_keys()
    all_used = set().union(*used_by_file.values()) if used_by_file else set()
    for locale, pack in packs.items():
        missing_keys = sorted(all_used - set(pack.strings))
        for key in missing_keys:
            errors.append(f"{locale}: source key not translated: {key}")
    if base is not None:
        unused = sorted(set(base.strings) - all_used)
        if unused:
            print(f"note: {len(unused)} key(s) not directly referenced in source:")
            for key in unused:
                print(f"  - {key}")

    if errors:
        print(f"i18n check FAILED ({len(errors)} issue(s)):")
        for error in errors:
            print(f"  - {error}")
        return 1
    total = len(all_used)
    print(f"i18n check OK: {len(packs)} locale(s), {total} referenced key(s), "
          f"{len(base.strings) if base else 0} pack key(s) per locale")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
