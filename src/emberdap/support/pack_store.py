# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Compact CMSIS-Pack storage.

A slim support pack is a directory below the active support-pack directory::

    <pack_id>/
        manifest.json
        flm/<referenced>.FLM

Only the device/algorithm metadata and the FLM binaries actually referenced
by device algorithm elements are persisted.  SVD files, headers, examples,
documents, unreferenced FLMs and the original ``.pack`` archive are never
stored in the support-pack directory.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import uuid
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..chips import AlgoProgram, ChipInfo
from ..i18n import tr
from .interfaces import LoadedPack
from .utils import to_int

MANIFEST_NAME = "manifest.json"
FLM_DIR_NAME = "flm"
MANIFEST_SCHEMA_VERSION = 1

_VENDOR_DISPLAY = {
    "stmicroelectronics": "STM32(意法半导体)",
    "st": "STM32(意法半导体)",
    "arterytek": "Artery(雅特力)",
    "artery": "Artery(雅特力)",
    "gigadevice": "GigaDevice(兆易创新)",
}

_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


class PackConflictError(ValueError):
    """Raised when zip entries collide on a referenced FLM file name."""


def _display_vendor(raw: str) -> str:
    return _VENDOR_DISPLAY.get(raw.strip().lower(), raw)


def _safe_component(text: str, fallback: str = "") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", text.strip())
    cleaned = cleaned.strip("._-")
    if not cleaned:
        return fallback
    if cleaned.upper() in _WINDOWS_RESERVED:
        cleaned = "_" + cleaned
    return cleaned


def _safe_pack_id(vendor_raw: str, pack_name: str, source_stem: str) -> str:
    """Return a stable, filesystem-safe pack id (never contains a separator)."""
    identity = "\x00".join((vendor_raw or "", pack_name or "", source_stem or ""))
    tag = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:8]
    raw_name = (pack_name or "").strip()
    if not raw_name:
        raw_name = re.sub(r"\.\d+(?:\.\d+)+$", "", source_stem or "") or source_stem or ""
    raw_vendor = (vendor_raw or "").strip()
    vendor_part = _safe_component(raw_vendor) if raw_vendor else ""
    name_part = _safe_component(raw_name)
    if not name_part:
        name_part = f"pack_{tag}"
    if vendor_part and not name_part.lower().startswith(vendor_part.lower() + "."):
        pack_id = f"{vendor_part}.{name_part}"
    else:
        pack_id = name_part
    if len(pack_id) > 120:
        pack_id = pack_id[:100].rstrip("._-") + "_" + tag
    if pack_id in (".", "..") or pack_id.startswith("."):
        pack_id = f"pack_{tag}"
    return pack_id


def _is_safe_pack_id(pack_id: str) -> bool:
    if not pack_id or pack_id in (".", "..") or pack_id.startswith("."):
        return False
    if any(ch in pack_id for ch in ("/", "\\", ":", "\x00")):
        return False
    return True


def _is_safe_basename(name: str) -> bool:
    if not name or name in (".", ".."):
        return False
    if name != Path(name).name:
        return False
    if any(ch in name for ch in ("/", "\\", ":", "\x00")):
        return False
    return True


def _parse_version(value: Any) -> tuple[tuple[int, ...], int] | None:
    """Parse a pack version into a comparable semantic key.

    Numeric components compare as integers (so ``1.10`` > ``1.9``) and
    trailing zero components are ignored.  A SemVer-style ``-suffix`` sorts
    below the corresponding release.  Missing or non-numeric versions return
    ``None`` (treated as older than any concrete version).
    """
    text = str(value or "").strip()
    if not text:
        return None
    if text[0] in "vV":
        text = text[1:].strip()
    m = re.match(r"^(\d+(?:\.\d+)*)(.*)$", text)
    if not m:
        return None
    nums = [int(part) for part in m.group(1).split(".")]
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    suffix = m.group(2).strip()
    prerelease = suffix.startswith("-")
    return (tuple(nums), 0 if prerelease else 1)


def compare_pack_versions(source_version: Any, existing_version: Any) -> int:
    """Compare two pack versions; missing/unparseable sorts below concrete."""
    src = _parse_version(source_version)
    old = _parse_version(existing_version)
    if src is None and old is None:
        return 0
    if src is None:
        return -1
    if old is None:
        return 1
    return (src > old) - (src < old)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_zip_path(name: str) -> str:
    norm = name.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm.lstrip("/")


def _normalize_source_path(source: Path) -> Path:
    source = Path(source)
    if source.is_file():
        if source.name != MANIFEST_NAME:
            raise ValueError(tr("support.pack_store.unsupported_pack", source=source))
        return source.parent
    return source


def _index_flm_entries(
    zf: zipfile.ZipFile,
) -> tuple[dict[str, zipfile.ZipInfo], dict[str, list[zipfile.ZipInfo]]]:
    by_path: dict[str, zipfile.ZipInfo] = {}
    by_base: dict[str, list[zipfile.ZipInfo]] = {}
    for info in zf.infolist():
        if info.is_dir():
            continue
        norm = _normalize_zip_path(info.filename)
        if not norm.lower().endswith(".flm"):
            continue
        base = norm.rsplit("/", 1)[-1]
        by_path.setdefault(norm.lower(), info)
        by_base.setdefault(base.lower(), []).append(info)
    return by_path, by_base


def _resolve_flm_entry(
    name_full: str,
    zf: zipfile.ZipFile,
    by_path: dict[str, zipfile.ZipInfo],
    by_base: dict[str, list[zipfile.ZipInfo]],
) -> tuple[str, zipfile.ZipInfo] | None:
    norm = _normalize_zip_path(name_full.strip())
    if not norm:
        return None
    base = norm.rsplit("/", 1)[-1]
    if not base:
        return None
    info = by_path.get(norm.lower())
    if info is not None:
        return base, info
    candidates = by_base.get(base.lower(), [])
    if not candidates:
        return None
    if len(candidates) == 1:
        return base, candidates[0]
    suffix_matches = [
        entry for entry in candidates
        if _normalize_zip_path(entry.filename).lower().endswith("/" + norm.lower())
        or norm.lower().endswith("/" + _normalize_zip_path(entry.filename).lower())
    ]
    selected = suffix_matches or candidates
    contents: dict[str, bytes] = {}
    for entry in selected:
        try:
            contents[entry.filename] = zf.read(entry)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(
                tr(
                    "support.pack_store.read_flm_failed",
                    path=entry.filename,
                    error=exc,
                )
            ) from exc
    first = next(iter(contents.values()))
    if any(data != first for data in contents.values()):
        raise PackConflictError(
            tr(
                "support.pack_store.flm_name_conflict",
                name=name_full,
                files=", ".join(sorted(contents)),
            )
        )
    return base, selected[0]


def _merge_used(
    target: dict[str, list[zipfile.ZipInfo]],
    local: list[tuple[str, zipfile.ZipInfo]],
) -> None:
    for base, info in local:
        bucket = target.setdefault(base, [])
        if all(existing.filename != info.filename for existing in bucket):
            bucket.append(info)


def _read_used_algorithms(
    zf: zipfile.ZipFile,
    used_candidates: dict[str, list[zipfile.ZipInfo]],
) -> dict[str, bytes]:
    algorithms: dict[str, bytes] = {}
    lower_seen: dict[str, tuple[str, bytes]] = {}
    for base in sorted(used_candidates):
        contents: dict[str, bytes] = {}
        for info in used_candidates[base]:
            try:
                contents[info.filename] = zf.read(info)
            except Exception as exc:  # noqa: BLE001
                raise ValueError(
                    tr(
                        "support.pack_store.read_flm_failed",
                        path=info.filename,
                        error=exc,
                    )
                ) from exc
        first = next(iter(contents.values()))
        if any(data != first for data in contents.values()):
            raise PackConflictError(
                tr(
                    "support.pack_store.flm_algorithm_conflict",
                    name=base,
                    files=", ".join(sorted(contents)),
                )
            )
        if not first:
            raise ValueError(tr("support.pack_store.flm_empty", name=base))
        low = base.lower()
        if low in lower_seen:
            prev_base, prev_data = lower_seen[low]
            if prev_base != base:
                raise PackConflictError(
                    tr(
                        "support.pack_store.flm_case_conflict",
                        first=prev_base,
                        second=base,
                    )
                )
        lower_seen[low] = (base, first)
        algorithms[base] = first
    return algorithms


def _pdsc_release_version(zf: zipfile.ZipFile) -> str:
    for info in zf.infolist():
        if info.is_dir() or not info.filename.lower().endswith(".pdsc"):
            continue
        try:
            root = ET.fromstring(zf.read(info))
        except Exception:  # noqa: BLE001
            return ""
        for elem in root.iter():
            if not isinstance(elem.tag, str):
                continue
            if elem.tag.rsplit("}", 1)[-1] == "release":
                version = str(elem.attrib.get("version", "")).strip()
                if version:
                    return version
        return ""
    return ""


@dataclass
class ParsedPack:
    """In-memory result of parsing and extracting a ``.pack`` archive."""

    pack_id: str
    name: str
    vendor: str
    vendor_raw: str
    version: str
    source_pack: str
    source_sha256: str
    source_size: int
    devices: list[dict[str, Any]] = field(default_factory=list)
    algorithms: dict[str, bytes] = field(default_factory=dict)
    device_errors: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SlimWriteOutcome:
    """Result of attempting to install a parsed pack into the slim store."""

    path: Path
    replaced: bool
    skipped: bool
    reason: str = ""


def parse_pack_source(source: Path) -> ParsedPack:
    """Parse a raw CMSIS-Pack and collect only referenced FLM binaries.

    Device/algorithm metadata is parsed through pyOCD's CMSIS-Pack reader
    (same rules as the application catalog).  FLM binaries are read directly
    from the zip entries named by device algorithm elements; unreferenced zip
    entries are never extracted.
    """
    source = Path(source)
    if not source.is_file():
        raise ValueError(tr("support.pack_store.not_cmsis_pack", source=source))
    source_size = source.stat().st_size
    source_sha = _sha256_file(source)
    version = ""
    m = re.search(r"\.(\d+(?:\.\d+)+)(?:\.pack)?$", source.name, re.I)
    if m:
        version = m.group(1)

    devices: list[dict[str, Any]] = []
    device_errors: list[str] = []
    parse_meta: dict[str, Any] = {}
    used_candidates: dict[str, list[zipfile.ZipInfo]] = {}
    pack_vendor = ""
    pdsc_name = ""
    algorithms: dict[str, bytes] = {}

    try:
        with zipfile.ZipFile(source) as zf:
            by_path, by_base = _index_flm_entries(zf)
            resolve_cache: dict[str, tuple[str, zipfile.ZipInfo] | None] = {}

            def resolve_algorithm(name_full: str):
                if name_full not in resolve_cache:
                    resolve_cache[name_full] = _resolve_flm_entry(
                        name_full, zf, by_path, by_base
                    )
                return resolve_cache[name_full]

            if not version:
                version = _pdsc_release_version(zf)
            from pyocd.target.pack.cmsis_pack import CmsisPack

            try:
                pack = CmsisPack(source)
            except Exception as exc:  # noqa: BLE001
                raise ValueError(
                    tr(
                        "support.pack_store.parse_cmsis_pack_failed",
                        name=source.name,
                        error_type=type(exc).__name__,
                        error=exc,
                    )
                ) from exc
            try:
                for dev in pack.devices:
                    device_label = "?"
                    try:
                        # A few vendor packs prefix Dname with a stray '-'.
                        part = str(dev.part_number or "").strip().lstrip("-")
                        device_label = part or "?"
                        raw_vendor = str(dev.vendor or "").strip()
                        if not part:
                            continue
                        pack_vendor = pack_vendor or raw_vendor
                        families = [str(f) for f in (dev.families or [])]
                        series = families[0] if families else raw_vendor
                        family = (
                            families[1] if len(families) > 1
                            else (families[0] if families else "")
                        )
                        info = getattr(dev, "_info", None)
                        mem_elems = (
                            list(getattr(info, "memories", []) or [])
                            if info is not None else []
                        )
                        algo_elems = (
                            list(getattr(info, "algos", []) or [])
                            if info is not None else []
                        )

                        flash_ranges: list[tuple[int, int]] = []
                        ram_candidates: list[tuple[int, int, int]] = []
                        for elem in mem_elems:
                            attrs = getattr(elem, "attrib", {}) or {}
                            start = to_int(attrs.get("start"))
                            msize = to_int(attrs.get("size"))
                            if msize <= 0:
                                continue
                            access = str(attrs.get("access", ""))
                            mem_id = str(
                                attrs.get("id", "") or attrs.get("name", "")
                            ).upper()
                            is_ram = (
                                ("w" in access and "p" not in access)
                                or ("RAM" in mem_id and "ROM" not in mem_id)
                            )
                            if is_ram:
                                is_default = (
                                    1 if str(attrs.get("default", "0")).lower()
                                    in ("1", "true") else 0
                                )
                                ram_candidates.append((is_default, msize, start))
                            elif (
                                "w" not in access or "ROM" in mem_id
                                or "FLASH" in mem_id or "IROM" in mem_id
                            ):
                                flash_ranges.append((start, start + msize))

                        prog_algos: list[
                            tuple[bool, AlgoProgram, zipfile.ZipInfo]
                        ] = []
                        option_algo = ""
                        option_used: list[tuple[str, zipfile.ZipInfo]] = []
                        algo_ram_start = 0
                        algo_ram_size = 0
                        for elem in algo_elems:
                            attrs = getattr(elem, "attrib", {}) or {}
                            name_full = str(attrs.get("name", ""))
                            if not name_full:
                                continue
                            resolved = resolve_algorithm(name_full)
                            if resolved is None:
                                continue
                            base, zinfo = resolved
                            upper = base.upper()
                            start = to_int(attrs.get("start"))
                            asize = to_int(attrs.get("size"))
                            if "_OPT" in upper or "_USD" in upper:
                                option_algo = option_algo or base
                                option_used.append((base, zinfo))
                                continue
                            if any(tag in upper for tag in ("_OTP", "BOOTMEM")):
                                continue
                            if asize <= 0:
                                continue
                            overlaps = not flash_ranges or any(
                                start < end and start + asize > begin
                                for begin, end in flash_ranges
                            )
                            if not overlaps:
                                continue
                            is_default = (
                                str(attrs.get("default", "0")).lower()
                                in ("1", "true")
                            )
                            prog_algos.append((
                                is_default,
                                AlgoProgram(base, start, asize),
                                zinfo,
                            ))
                            if not algo_ram_start and attrs.get("RAMstart"):
                                algo_ram_start = to_int(attrs.get("RAMstart"))
                                algo_ram_size = to_int(attrs.get("RAMsize"))

                        prog_algos.sort(
                            key=lambda item: (not item[0], item[1].flashbase)
                        )
                        seen_algos: set[str] = set()
                        programs: list[AlgoProgram] = []
                        local_used: list[tuple[str, zipfile.ZipInfo]] = []
                        for _default, algo, zinfo in prog_algos:
                            if algo.algorithm in seen_algos:
                                continue
                            seen_algos.add(algo.algorithm)
                            programs.append(algo)
                            local_used.append((algo.algorithm, zinfo))
                        local_used.extend(option_used)

                        if ram_candidates:
                            ram_candidates.sort(
                                key=lambda t: (t[0], t[1]), reverse=True
                            )
                            rambase, ramsize = (
                                ram_candidates[0][2], ram_candidates[0][1]
                            )
                        else:
                            rambase, ramsize = algo_ram_start, algo_ram_size

                        devices.append({
                            "vendor": _display_vendor(raw_vendor),
                            "series": series,
                            "family": family,
                            "model": part,
                            "rambase": rambase,
                            "ramsize": ramsize,
                            "algooptb": option_algo,
                            "algoprog": [
                                {
                                    "algorithm": a.algorithm,
                                    "flashbase": a.flashbase,
                                    "flashsize": a.flashsize,
                                }
                                for a in programs
                            ],
                            "flash_ranges": [
                                [int(begin), int(end)]
                                for begin, end in flash_ranges
                            ],
                            "ap": 0,
                            "uid_addr": 0,
                            "uid_size": 0,
                        })
                        _merge_used(used_candidates, local_used)
                    except PackConflictError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        # A single malformed device must not discard the pack.
                        device_errors.append(
                            f"{device_label}: {type(exc).__name__}: {exc}"
                        )
                        continue

                try:
                    pdsc_name = str(getattr(pack.pdsc, "pack_name", "") or "")
                except Exception as exc:  # noqa: BLE001
                    parse_meta["pdsc_error"] = f"{type(exc).__name__}: {exc}"
                algorithms = _read_used_algorithms(zf, used_candidates)
            finally:
                try:
                    pack._pack_file.close()
                except Exception as exc:  # noqa: BLE001
                    parse_meta["close_error"] = f"{type(exc).__name__}: {exc}"
    except PackConflictError:
        raise
    except ValueError:
        raise
    except zipfile.BadZipFile as exc:
        raise ValueError(
            tr(
                "support.pack_store.open_cmsis_pack_failed",
                name=source.name,
                error=exc,
            )
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise ValueError(
            tr(
                "support.pack_store.parse_cmsis_pack_failed",
                name=source.name,
                error_type=type(exc).__name__,
                error=exc,
            )
        ) from exc

    name = pdsc_name or source.stem
    vendor_display = _display_vendor(pack_vendor)
    pack_id = _safe_pack_id(pack_vendor, pdsc_name, source.stem)
    return ParsedPack(
        pack_id=pack_id,
        name=name,
        vendor=vendor_display,
        vendor_raw=pack_vendor,
        version=version,
        source_pack=source.name,
        source_sha256=source_sha,
        source_size=source_size,
        devices=devices,
        algorithms=algorithms,
        device_errors=device_errors,
        meta=parse_meta,
    )


def manifest_dict(parsed: ParsedPack) -> dict[str, Any]:
    return {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "id": parsed.pack_id,
        "name": parsed.name,
        "vendor": parsed.vendor,
        "vendor_raw": parsed.vendor_raw,
        "version": parsed.version,
        "source_pack": parsed.source_pack,
        "source_sha256": parsed.source_sha256,
        "source_size": parsed.source_size,
        "algorithms": sorted(parsed.algorithms),
        "devices": parsed.devices,
        "device_errors": list(parsed.device_errors),
        "meta": dict(parsed.meta),
    }


def _load_manifest(pack_dir: Path) -> dict[str, Any]:
    manifest_path = Path(pack_dir) / MANIFEST_NAME
    if not manifest_path.is_file():
        raise ValueError(
            tr(
                "support.pack_store.manifest_missing",
                name=Path(pack_dir).name,
                manifest=MANIFEST_NAME,
            )
        )
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ValueError(
            tr(
                "support.pack_store.manifest_parse_failed",
                name=Path(pack_dir).name,
                manifest=MANIFEST_NAME,
                error_type=type(exc).__name__,
                error=exc,
            )
        ) from exc
    if not isinstance(data, dict):
        raise ValueError(
            tr(
                "support.pack_store.manifest_root_not_object",
                name=Path(pack_dir).name,
            )
        )
    schema_version = data.get("schema_version")
    if isinstance(schema_version, bool) or schema_version != MANIFEST_SCHEMA_VERSION:
        raise ValueError(
            tr(
                "support.pack_store.manifest_unsupported_schema_version",
                name=Path(pack_dir).name,
                version=schema_version,
            )
        )
    return data


def _int_value(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(
            tr("support.pack_store.value_must_be_int", label=label)
        )
    return value


def _str_value(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(
            tr("support.pack_store.value_must_be_str", label=label)
        )
    return value


def _chip_from_record(
    record: Any,
    label: str,
    source_pack: str,
    available_algos: set[str],
) -> ChipInfo:
    if not isinstance(record, dict):
        raise ValueError(
            tr("support.pack_store.value_must_be_object", label=label)
        )
    model = _str_value(record.get("model"), f"{label}.model")
    vendor = _str_value(record.get("vendor"), f"{label}.vendor")
    series = _str_value(record.get("series", ""), f"{label}.series")
    family = _str_value(record.get("family", ""), f"{label}.family")
    algooptb = _str_value(record.get("algooptb", ""), f"{label}.algooptb")
    rambase = _int_value(record.get("rambase", 0), f"{label}.rambase")
    ramsize = _int_value(record.get("ramsize", 0), f"{label}.ramsize")
    ap = _int_value(record.get("ap", 0), f"{label}.ap")
    uid_addr = _int_value(record.get("uid_addr", 0), f"{label}.uid_addr")
    uid_size = _int_value(record.get("uid_size", 0), f"{label}.uid_size")

    prog_raw = record.get("algoprog", [])
    if not isinstance(prog_raw, list):
        raise ValueError(
            tr("support.pack_store.algoprog_must_be_list", label=label)
        )
    programs: list[AlgoProgram] = []
    for idx, item in enumerate(prog_raw):
        if not isinstance(item, dict):
            raise ValueError(
                tr(
                    "support.pack_store.algoprog_item_must_be_object",
                    label=label,
                    index=idx,
                )
            )
        algo = _str_value(item.get("algorithm"), f"{label}.algoprog[{idx}].algorithm")
        if not _is_safe_basename(algo):
            raise ValueError(
                tr(
                    "support.pack_store.algoprog_algorithm_invalid",
                    label=label,
                    index=idx,
                    algorithm=algo,
                )
            )
        if algo not in available_algos:
            raise ValueError(
                tr(
                    "support.pack_store.device_unknown_algorithm",
                    label=label,
                    model=model,
                    algorithm=algo,
                )
            )
        programs.append(AlgoProgram(
            algorithm=algo,
            flashbase=_int_value(
                item.get("flashbase", 0), f"{label}.algoprog[{idx}].flashbase"
            ),
            flashsize=_int_value(
                item.get("flashsize", 0), f"{label}.algoprog[{idx}].flashsize"
            ),
        ))
    if algooptb and not _is_safe_basename(algooptb):
        raise ValueError(
            tr(
                "support.pack_store.algooptb_invalid",
                label=label,
                algorithm=algooptb,
            )
        )
    if algooptb and algooptb not in available_algos:
        raise ValueError(
            tr(
                "support.pack_store.device_unknown_algorithm",
                label=label,
                model=model,
                algorithm=algooptb,
            )
        )

    ranges_raw = record.get("flash_ranges", [])
    if not isinstance(ranges_raw, list):
        raise ValueError(
            tr("support.pack_store.flash_ranges_must_be_list", label=label)
        )
    flash_ranges: list[tuple[int, int]] = []
    for idx, pair in enumerate(ranges_raw):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError(
                tr(
                    "support.pack_store.flash_range_must_be_pair",
                    label=label,
                    index=idx,
                )
            )
        begin = _int_value(pair[0], f"{label}.flash_ranges[{idx}][0]")
        end = _int_value(pair[1], f"{label}.flash_ranges[{idx}][1]")
        flash_ranges.append((begin, end))

    return ChipInfo(
        vendor=vendor,
        series=series,
        model=model,
        rambase=rambase,
        ramsize=ramsize,
        algooptb=algooptb,
        obconfig="",
        algoprog=tuple(programs),
        ap=ap,
        uid_addr=uid_addr,
        uid_size=uid_size,
        builtin=False,
        extra={"flash_ranges": list(flash_ranges)},
        family=family,
        source_pack=source_pack,
    )


def load_slim_pack(
    source: Path,
    *,
    validate_flm: bool = False,
) -> LoadedPack:
    """Load a :class:`LoadedPack` from a slim pack directory."""
    pack_dir = _normalize_source_path(Path(source))
    if not pack_dir.is_dir():
        raise ValueError(
            tr("support.pack_store.slim_pack_dir_missing", path=pack_dir)
        )
    data = _load_manifest(pack_dir)
    flm_dir = pack_dir / FLM_DIR_NAME
    if not flm_dir.is_dir():
        raise ValueError(
            tr(
                "support.pack_store.flm_dir_missing",
                name=pack_dir.name,
                directory=FLM_DIR_NAME,
            )
        )

    alg_list = data.get("algorithms", [])
    if not isinstance(alg_list, list):
        raise ValueError(
            tr("support.pack_store.algorithms_must_be_list", name=pack_dir.name)
        )
    algorithms: dict[str, Path] = {}
    for idx, raw_name in enumerate(alg_list):
        name = _str_value(raw_name, f"{pack_dir.name}: algorithms[{idx}]")
        if not _is_safe_basename(name):
            raise ValueError(
                tr(
                    "support.pack_store.invalid_algorithm_filename",
                    pack_dir=pack_dir.name,
                    filename=name,
                )
            )
        if name in algorithms:
            raise ValueError(
                tr(
                    "support.pack_store.duplicate_algorithm_filename",
                    pack_dir=pack_dir.name,
                    filename=name,
                )
            )
        path = flm_dir / name
        if not path.is_file():
            raise ValueError(
                tr(
                    "support.pack_store.missing_algorithm_file",
                    pack_dir=pack_dir.name,
                    filename=name,
                )
            )
        if path.stat().st_size <= 0:
            raise ValueError(
                tr(
                    "support.pack_store.empty_algorithm_file",
                    pack_dir=pack_dir.name,
                    filename=name,
                )
            )
        algorithms[name] = path

    devices_raw = data.get("devices", [])
    if not isinstance(devices_raw, list):
        raise ValueError(
            tr("support.pack_store.devices_must_be_list", name=pack_dir.name)
        )
    available = set(algorithms)
    devices: list[ChipInfo] = []
    for idx, record in enumerate(devices_raw):
        devices.append(_chip_from_record(
            record,
            f"{pack_dir.name}: devices[{idx}]",
            str(pack_dir),
            available,
        ))

    name = str(data.get("name") or pack_dir.name)
    vendor = str(data.get("vendor") or "")
    version = str(data.get("version") or "")
    vendor_raw = str(data.get("vendor_raw") or "")
    device_errors = data.get("device_errors") or []
    if not isinstance(device_errors, list):
        raise ValueError(
            tr(
                "support.pack_store.device_errors_must_be_list",
                name=pack_dir.name,
            )
        )
    meta: dict[str, Any] = {
        "vendor_raw": vendor_raw,
        "flm_dir": str(flm_dir),
        "source_pack": str(data.get("source_pack") or ""),
        "source_sha256": str(data.get("source_sha256") or ""),
    }
    extra_meta = data.get("meta")
    if isinstance(extra_meta, dict):
        meta.update(extra_meta)
    if device_errors:
        meta["device_errors"] = [str(item) for item in device_errors]

    loaded = LoadedPack(
        name=name,
        vendor=vendor,
        version=version,
        path=pack_dir,
        devices=tuple(devices),
        algorithms=algorithms,
        meta=meta,
    )
    if validate_flm:
        _validate_flm_files(pack_dir, algorithms)
    return loaded


def _validate_flm_files(pack_dir: Path, algorithms: dict[str, Path]) -> None:
    from ..flm import parse_flm

    for name, path in sorted(algorithms.items()):
        if not path.is_file():
            raise ValueError(
                tr(
                    "support.pack_store.missing_algorithm_file",
                    pack_dir=pack_dir.name,
                    filename=name,
                )
            )
        if path.stat().st_size <= 0:
            raise ValueError(
                tr(
                    "support.pack_store.empty_algorithm_file",
                    pack_dir=pack_dir.name,
                    filename=name,
                )
            )
        try:
            data = path.read_bytes()
        except OSError as exc:
            raise ValueError(
                tr(
                    "support.pack_store.read_algorithm_file_failed",
                    pack_dir=pack_dir.name,
                    filename=name,
                    error=exc,
                )
            ) from exc
        if not data:
            raise ValueError(
                tr(
                    "support.pack_store.empty_algorithm_file",
                    pack_dir=pack_dir.name,
                    filename=name,
                )
            )
        if data[:4] == b"\x7fELF":
            try:
                parse_flm(path)
            except Exception as exc:  # noqa: BLE001
                raise ValueError(
                    tr(
                        "support.pack_store.invalid_algorithm_file",
                        pack_dir=pack_dir.name,
                        filename=name,
                        error=exc,
                    )
                ) from exc


def validate_slim_pack(loaded: LoadedPack, *, source: Path | None = None) -> None:
    """Strict validation used before a slim pack is installed."""
    pack_dir = Path(source) if source is not None else Path(loaded.path)
    _validate_flm_files(pack_dir, loaded.algorithms)


def load_slim_pack_checked(source: Path) -> LoadedPack:
    """Load a slim pack and validate its FLM files."""
    pack_dir = _normalize_source_path(Path(source))
    loaded = load_slim_pack(pack_dir)
    _validate_flm_files(pack_dir, loaded.algorithms)
    return loaded


def _existing_manifest_data(pack_dir: Path) -> dict[str, Any] | None:
    """Return an existing slim pack's manifest or None if absent/unusable."""
    try:
        if not pack_dir.is_dir() or pack_dir.is_symlink():
            return None
        return _load_manifest(pack_dir)
    except Exception:  # noqa: BLE001
        return None


def write_slim_pack_ex(parsed: ParsedPack, packs_dir: Path) -> SlimWriteOutcome:
    """Install *parsed* unless an existing slim pack is at least as new.

    Downgrade protection: when ``<packs_dir>/<pack_id>`` already exists with
    a readable manifest, versions are compared semantically.  A source
    version that is not newer (``<=``; missing version is treated as oldest)
    keeps the existing slim pack untouched and returns ``skipped=True``.
    Equal versions therefore do not rewrite existing files.  A newer source
    is validated in a staging directory and atomically swaps the old
    directory out, restoring it on failure.
    """
    packs_dir = Path(packs_dir)
    packs_dir.mkdir(parents=True, exist_ok=True)
    pack_id = parsed.pack_id
    if not _is_safe_pack_id(pack_id):
        raise ValueError(
            tr("support.pack_store.invalid_pack_id", pack_id=pack_id)
        )
    root = packs_dir.resolve()
    final = packs_dir / pack_id
    if final.parent.resolve() != root:
        raise ValueError(
            tr("support.pack_store.invalid_pack_id", pack_id=pack_id)
        )

    existing = _existing_manifest_data(final)
    if existing is not None:
        existing_version = str(existing.get("version") or "")
        if compare_pack_versions(parsed.version, existing_version) <= 0:
            # Never let an equal/older source replace a valid slim pack.
            # If the existing slim is corrupt, refuse instead of silently
            # discarding it (migration then keeps the raw archive too).
            try:
                load_slim_pack_checked(final)
            except Exception as exc:  # noqa: BLE001
                existing_version_label = existing_version or tr(
                    "support.pack_store.version_unknown"
                )
                source_version_label = parsed.version or tr(
                    "support.pack_store.version_unknown"
                )
                raise ValueError(
                    tr(
                        "support.pack_store.existing_slim_invalid_refused",
                        pack_id=pack_id,
                        existing_version=existing_version_label,
                        source_version=source_version_label,
                        error=exc,
                    )
                ) from exc
            reason = tr(
                "support.pack_store.keep_existing_version",
                existing_version=existing_version or tr(
                    "support.pack_store.version_unknown"
                ),
                source_version=parsed.version or tr(
                    "support.pack_store.version_unknown"
                ),
            )
            return SlimWriteOutcome(
                path=final, replaced=False, skipped=True, reason=reason
            )

    staging = Path(tempfile.mkdtemp(
        prefix=f".staging-{pack_id[:40]}-", dir=str(packs_dir)
    ))
    try:
        flm_dir = staging / FLM_DIR_NAME
        flm_dir.mkdir()
        flm_root = flm_dir.resolve()
        for name, data in sorted(parsed.algorithms.items()):
            if not _is_safe_basename(name):
                raise ValueError(
                    tr(
                        "support.pack_store.invalid_flm_filename",
                        filename=name,
                    )
                )
            target = flm_dir / name
            if target.resolve().parent != flm_root:
                raise ValueError(
                    tr(
                        "support.pack_store.invalid_flm_filename",
                        filename=name,
                    )
                )
            target.write_bytes(data)
        manifest_text = json.dumps(
            manifest_dict(parsed), ensure_ascii=False, separators=(",", ":")
        ) + "\n"
        (staging / MANIFEST_NAME).write_text(manifest_text, encoding="utf-8")
        # Validate manifest round-trip and structurally check every FLM.
        load_slim_pack_checked(staging)

        backup: Path | None = None
        if final.exists() or final.is_symlink():
            backup = packs_dir / (
                f".backup-{pack_id[:40]}-{uuid.uuid4().hex[:8]}"
            )
            final.rename(backup)
        try:
            staging.rename(final)
        except Exception:
            if backup is not None and backup.exists() and not final.exists():
                try:
                    backup.rename(final)
                except OSError:
                    pass
            raise
        if backup is not None:
            try:
                if backup.is_dir() and not backup.is_symlink():
                    shutil.rmtree(backup)
                else:
                    backup.unlink()
            except OSError:
                pass
        return SlimWriteOutcome(path=final, replaced=True, skipped=False)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def write_slim_pack(parsed: ParsedPack, packs_dir: Path) -> Path:
    """Atomically persist *parsed* as a slim pack directory and return its path.

    If an existing slim pack is already at the same or a newer version, that
    slim pack is preserved and its path is returned unchanged.
    """
    return write_slim_pack_ex(parsed, packs_dir).path


def is_slim_pack(source: Path) -> bool:
    source = Path(source)
    if source.is_dir():
        return (source / MANIFEST_NAME).is_file()
    if source.is_file() and source.name == MANIFEST_NAME:
        return True
    return False


def iter_slim_packs(packs_dir: Path) -> list[Path]:
    packs_dir = Path(packs_dir)
    if not packs_dir.is_dir():
        return []
    result: list[Path] = []
    for entry in packs_dir.iterdir():
        if entry.name.startswith("."):
            continue
        try:
            if entry.is_dir() and (entry / MANIFEST_NAME).is_file():
                result.append(entry)
        except OSError:
            continue
    result.sort(key=lambda p: (p.name.lower(), p.name))
    return result


def iter_slim_files(pack_dir: Path) -> list[Path]:
    """Return all regular files stored in a slim pack directory."""
    pack_dir = Path(pack_dir)
    if not pack_dir.is_dir():
        return []
    files: list[Path] = []
    for path in pack_dir.rglob("*"):
        try:
            if path.is_file():
                files.append(path)
        except OSError:
            continue
    files.sort(key=lambda p: str(p.relative_to(pack_dir)).lower())
    return files


def legacy_pack_files(packs_dir: Path) -> list[Path]:
    """Return legacy raw ``.pack`` archives (case-insensitive extension)."""
    packs_dir = Path(packs_dir)
    if not packs_dir.is_dir():
        return []
    try:
        entries = packs_dir.iterdir()
    except OSError:
        return []
    return sorted(
        (
            path for path in entries
            if path.is_file() and not path.is_symlink()
            and path.suffix.lower() == ".pack"
        ),
        key=lambda path: path.name.lower(),
    )


def migrate_legacy_packs(
    packs_dir: Path,
    *,
    skipped: list[tuple[str, str]] | None = None,
) -> list[tuple[str, str]]:
    """Convert legacy ``packs_dir/*.pack`` copies into slim pack directories.

    Each archive is extracted into a staging directory, validated, swapped
    into place, and only then is the legacy ``.pack`` removed.  Failures keep
    the original archive untouched and are returned as ``(path, reason)``
    pairs.  The operation is idempotent: an already-migrated slim directory
    matching the archive's SHA-256 lets the leftover ``.pack`` be deleted
    without extracting again.  If an existing slim pack is at the same or a
    newer version, the existing slim is kept (never downgraded), the legacy
    archive is still cleaned up once the slim pack validates, and a
    ``(path, reason)`` note is appended to *skipped* when provided.
    """
    packs_dir = Path(packs_dir)
    errors: list[tuple[str, str]] = []
    if not packs_dir.is_dir():
        return errors
    legacy = legacy_pack_files(packs_dir)
    if not legacy:
        return errors

    by_sha: dict[str, list[Path]] = {}
    for slim in iter_slim_packs(packs_dir):
        try:
            data = _load_manifest(slim)
        except Exception:  # noqa: BLE001
            continue
        sha = data.get("source_sha256")
        if isinstance(sha, str) and sha:
            by_sha.setdefault(sha, []).append(slim)

    for pack_file in legacy:
        try:
            sha = _sha256_file(pack_file)
            existing: Path | None = None
            for candidate in by_sha.get(sha, []):
                try:
                    load_slim_pack(candidate)
                    existing = candidate
                    break
                except Exception:  # noqa: BLE001
                    continue
            if existing is None:
                parsed = parse_pack_source(pack_file)
                outcome = write_slim_pack_ex(parsed, packs_dir)
                if outcome.skipped and skipped is not None:
                    skipped.append((str(pack_file), outcome.reason))
                by_sha.setdefault(parsed.source_sha256, []).append(outcome.path)
            try:
                pack_file.unlink()
            except PermissionError:
                # Legacy copies are often marked read-only on Windows; on
                # POSIX unlink depends on the parent directory permissions.
                if os.name == "nt":
                    os.chmod(pack_file, stat.S_IREAD | stat.S_IWRITE)
                    pack_file.unlink()
                else:
                    raise
        except Exception as exc:  # noqa: BLE001
            errors.append((
                str(pack_file),
                tr(
                    "support.pack_store.legacy_migration_failed",
                    error_type=type(exc).__name__,
                    error=exc,
                ),
            ))
    return errors
