# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""CMSIS-Pack storage/loader facade.

Slim pack directories (``manifest.json`` + ``flm/``) are loaded without
invoking pyOCD or requiring the original ``.pack`` file.  The legacy raw
``.pack`` loader remains available for direct parsing/import and is used by
migration to extract the slim representation.
"""
from __future__ import annotations

from pathlib import Path

from ..i18n import tr
from .interfaces import LoadedPack
from .pack_store import (
    FLM_DIR_NAME,
    MANIFEST_NAME,
    PackConflictError,
    ParsedPack,
    _VENDOR_DISPLAY,
    _chip_from_record,
    _display_vendor,
    _safe_component,
    is_slim_pack,
    load_slim_pack,
    parse_pack_source,
    write_slim_pack,
)

__all__ = [
    "CmsisPackLoader",
    "SlimPackLoader",
    "PackConflictError",
    "ParsedPack",
    "MANIFEST_NAME",
    "FLM_DIR_NAME",
    "_VENDOR_DISPLAY",
    "_display_vendor",
    "_safe_component",
    "_safe_name",
    "parse_pack_source",
    "write_slim_pack",
]


def _safe_name(text: str) -> str:
    return _safe_component(text, "pack")


class SlimPackLoader:
    """Loader for compact support-pack directories (manifest + referenced FLM)."""

    def can_load(self, source: Path) -> bool:
        return is_slim_pack(Path(source))

    def load(self, source: Path, cache_dir: Path) -> LoadedPack:
        return load_slim_pack(Path(source))


class CmsisPackLoader(SlimPackLoader):
    """Load slim packs and raw ``.pack`` archives into :class:`LoadedPack`.

    Slim directories are preferred and never touch pyOCD.  Raw ``.pack`` files
    are parsed directly (extracting only referenced FLMs into *cache_dir*) so
    explicit callers/tests keep working while user storage stays slim.
    """

    def can_load(self, source: Path) -> bool:
        source = Path(source)
        if super().can_load(source):
            return True
        return source.is_file() and source.suffix.lower() == ".pack"

    def load(self, source: Path, cache_dir: Path) -> LoadedPack:
        source = Path(source)
        if super().can_load(source):
            return super().load(source, cache_dir)
        if not (source.is_file() and source.suffix.lower() == ".pack"):
            raise ValueError(
                tr("support.cmsis_pack.unsupported_pack", source=source)
            )
        parsed = parse_pack_source(source)
        cache_root = Path(cache_dir)
        pack_key = (
            f"{_safe_name(parsed.name)}_{parsed.source_size:x}_"
            f"{parsed.source_sha256[:8]}"
        )
        flm_dir = cache_root / pack_key / FLM_DIR_NAME
        flm_dir.mkdir(parents=True, exist_ok=True)
        algorithms: dict[str, Path] = {}
        for name, data in sorted(parsed.algorithms.items()):
            target = flm_dir / name
            if (not target.exists() or target.stat().st_size != len(data)
                    or target.read_bytes() != data):
                target.write_bytes(data)
            algorithms[name] = target

        devices = tuple(
            _chip_from_record(
                record,
                f"{source}: device",
                str(source),
                set(parsed.algorithms),
            )
            for record in parsed.devices
        )
        meta: dict = {"vendor_raw": parsed.vendor_raw, "flm_dir": str(flm_dir)}
        meta.update(parsed.meta)
        if parsed.device_errors:
            meta["device_errors"] = list(parsed.device_errors)
        return LoadedPack(
            name=parsed.name,
            vendor=parsed.vendor,
            version=parsed.version,
            path=source,
            devices=devices,
            algorithms=algorithms,
            meta=meta,
        )
