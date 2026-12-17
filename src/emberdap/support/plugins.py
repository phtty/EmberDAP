# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Load optional community adapter plugins without changing core code.

Two discovery mechanisms are supported:

* Local Python files in ``<app-data>/plugins/*.py`` (e.g. on Windows
  ``%LOCALAPPDATA%\\EmberDAP\\plugins``). Each file must define
  ``register(container)`` and may call ``container.register_collection_item(
  OptionByteAdapter, MyAdapter())``.
* Python entry points in the ``emberdap.adapters`` group exposing a callable
  ``register(container)``.

Plugin errors are captured as strings and never prevent the application from
starting with its built-in adapters.
"""
from __future__ import annotations

import importlib.metadata
import importlib.util
from pathlib import Path

from .container import Container
from .paths import user_plugins_dir


def load_adapter_plugins(container: Container,
                         plugin_dir: Path | None = None) -> list[str]:
    errors: list[str] = []
    directory = Path(plugin_dir) if plugin_dir is not None else user_plugins_dir()
    if directory.is_dir():
        for path in sorted(directory.glob("*.py")):
            if path.name.startswith("_"):
                continue
            try:
                mod_name = f"emberdap_user_plugin_{path.stem}"
                spec = importlib.util.spec_from_file_location(mod_name, path)
                if spec is None or spec.loader is None:
                    raise RuntimeError("invalid Python module")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                register = getattr(module, "register", None)
                if not callable(register):
                    raise RuntimeError("plugin must define register(container)")
                register(container)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{path.name}: {type(exc).__name__}: {exc}")
    try:
        entry_points = importlib.metadata.entry_points(group="emberdap.adapters")
    except TypeError:
        # Python < 3.10 compatibility fallback
        entry_points = importlib.metadata.entry_points().get("emberdap.adapters", [])
    except Exception:
        entry_points = []
    for ep in entry_points:
        try:
            target = ep.load()
            register = getattr(target, "register", target)
            if not callable(register):
                raise RuntimeError("entry point must expose register(container)")
            register(container)
        except Exception as exc:  # noqa: BLE001
            errors.append(
                f"entry point {getattr(ep, 'name', '?')}: {type(exc).__name__}: {exc}"
            )
    return errors
