# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Chip database loader for the EmberDAP chip database.

The database (assets/chips_db.json) is a 3-level map:
    vendor -> series -> model -> {
        builtin, rambase, ramsize, algooptb, obconfig,
        algoprog: [{algorithm, flashbase, flashsize}, ...],
        AP, uid: {addr, size}
    }
FLM binaries live in assets/flm/<algorithm filename>; option-byte JSON configs
live in assets/json/<obconfig>.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable


def _int(value: Any, default: int = 0) -> int:
    if isinstance(value, int):
        return value
    if not value:
        return default
    try:
        return int(str(value), 0)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class AlgoProgram:
    algorithm: str
    flashbase: int
    flashsize: int


@dataclass(frozen=True)
class ChipCapabilities:
    """Feature availability derived from pack + profile + adapter layers."""

    flash: bool
    option_bytes: bool = False
    uid: bool = False
    profile: bool = False
    adapter: str = ""


@dataclass(frozen=True)
class ChipInfo:
    vendor: str
    series: str
    model: str
    rambase: int
    ramsize: int
    algooptb: str
    obconfig: str
    algoprog: tuple[AlgoProgram, ...]
    ap: int
    uid_addr: int
    uid_size: int
    builtin: bool = True
    extra: dict[str, Any] = field(default_factory=dict)
    family: str = ""
    source_pack: str = ""
    profile_id: str = ""
    adapter_id: str = ""

    @property
    def vendor_name(self) -> str:
        """English vendor prefix, e.g. 'STM32' from 'STM32(意法半导体)'."""
        return self.vendor.split("(", 1)[0]


class ChipDatabase:
    def __init__(self, assets_dir: Path | str):
        self.assets_dir = Path(assets_dir)
        self.flm_dir = self.assets_dir / "flm"
        self.json_dir = self.assets_dir / "json"
        self.database_path = self.assets_dir / "chips_db.json"
        raw = json.loads(self.database_path.read_text(encoding="utf-8"))
        self._raw: dict[str, dict[str, dict[str, dict]]] = raw
        self._index: dict[str, list[tuple[str, str, ChipInfo]]] = {}
        for vendor, series_map in raw.items():
            for series, models in series_map.items():
                for model, info in models.items():
                    if not isinstance(info, dict):
                        continue
                    chip = self._to_chip(vendor, series, model, info)
                    self._index.setdefault(model.lower(), []).append((vendor, series, chip))

    @staticmethod
    def _to_chip(vendor: str, series: str, model: str, info: dict) -> ChipInfo:
        programs = tuple(
            AlgoProgram(
                algorithm=str(a.get("algorithm", "")),
                flashbase=_int(a.get("flashbase")),
                flashsize=_int(a.get("flashsize")),
            )
            for a in (info.get("algoprog") or [])
            if isinstance(a, dict)
        )
        uid = info.get("uid") or {}
        known = {
            "builtin", "rambase", "ramsize", "algooptb", "obconfig",
            "algoprog", "AP", "uid", "stacksize",
        }
        return ChipInfo(
            vendor=vendor,
            series=series,
            model=model,
            rambase=_int(info.get("rambase")),
            ramsize=_int(info.get("ramsize")),
            algooptb=str(info.get("algooptb") or ""),
            obconfig=str(info.get("obconfig") or ""),
            algoprog=programs,
            ap=_int(info.get("AP")),
            uid_addr=_int(uid.get("addr")),
            uid_size=_int(uid.get("size")),
            builtin=bool(info.get("builtin", True)),
            extra={k: v for k, v in info.items() if k not in known},
        )

    # --- queries -----------------------------------------------------------
    def vendors(self) -> list[str]:
        return list(self._raw.keys())

    def series(self, vendor: str) -> list[str]:
        return list(self._raw.get(vendor, {}).keys())

    def models(self, vendor: str, series: str) -> list[str]:
        return list(self._raw.get(vendor, {}).get(series, {}).keys())

    def chip_for(self, vendor: str, series: str, model: str) -> ChipInfo | None:
        info = self._raw.get(vendor, {}).get(series, {}).get(model)
        if not isinstance(info, dict):
            return None
        return self._to_chip(vendor, series, model, info)

    def capabilities(self, chip: ChipInfo) -> ChipCapabilities:
        """Capability view for the legacy asset provider."""
        return ChipCapabilities(
            flash=bool(chip.algoprog),
            option_bytes=bool(chip.obconfig and chip.algooptb),
            uid=bool(chip.uid_addr and chip.uid_size),
            profile=bool(chip.obconfig),
            adapter="legacy" if chip.algooptb else "",
        )

    def find(self, model: str) -> list[ChipInfo]:
        key = model.strip().lower()
        return [chip for _, _, chip in self._index.get(key, [])]

    def search(self, query: str, limit: int = 100) -> list[ChipInfo]:
        """Case-insensitive substring search over vendor/series/model."""
        q = query.strip().lower()
        found: list[ChipInfo] = []
        for vendor, series_map in self._raw.items():
            for series, models in series_map.items():
                for model, info in models.items():
                    if not isinstance(info, dict):
                        continue
                    if q in vendor.lower() or q in series.lower() or q in model.lower():
                        found.append(self._to_chip(vendor, series, model, info))
                        if len(found) >= limit:
                            return found
        return found

    @staticmethod
    def _model_rank(model: str, query: str) -> int:
        """Rank how well `model` matches a user model query.

        Model names in the database use 'x' as a wildcard (e.g. STM32F407xG
        covers STM32F407ZG / STM32F407VG ...). Queries may be a full concrete
        model, a model with wildcards, or a partial suffix such as F407ZG.
        """
        m = model.strip().upper()
        q = query.strip().upper()
        if not q:
            return 0
        if m == q:
            return 1000

        def match(a: str, b: str) -> bool:
            return a == b or a == "X" or b == "X"

        if len(m) == len(q) and all(match(a, b) for a, b in zip(m, q)):
            return 900
        best = 0
        if len(q) <= len(m):
            for start in range(len(m) - len(q) + 1):
                if all(match(m[start + i], q[i]) for i in range(len(q))):
                    score = 700 + (len(q) * 100 // len(m)) + (60 if start == 0 else 0)
                    best = max(best, score)
        if q in m:
            best = max(best, 500)
        return best

    def search_models(self, query: str, limit: int = 60) -> list[ChipInfo]:
        """Wildcard-aware chip model search (used for the live candidate popup)."""
        q = query.strip()
        if not q:
            return []
        ranked: list[tuple[int, ChipInfo]] = []
        for entries in self._index.values():
            for _vendor, _series, chip in entries:
                rank = self._model_rank(chip.model, q)
                if rank:
                    ranked.append((rank, chip))
        ranked.sort(key=lambda t: (-t[0], len(t[1].model), t[1].model.upper(), t[1].vendor))
        out: list[ChipInfo] = []
        seen: set[tuple[str, str, str]] = set()
        for _rank, chip in ranked:
            key = (chip.vendor, chip.series, chip.model)
            if key in seen:
                continue
            seen.add(key)
            out.append(chip)
            if len(out) >= limit:
                break
        return out

    def stats(self) -> dict[str, int]:
        vendors = len(self._raw)
        series = sum(len(s) for s in self._raw.values())
        models = sum(len(m) for s in self._raw.values() for m in s.values())
        return {"vendors": vendors, "series": series, "models": models}

    # --- resource resolution ------------------------------------------------
    def _resolve(self, directory: Path, name: str) -> Path | None:
        if not name:
            return None
        direct = directory / name
        if direct.is_file():
            return direct
        # case-insensitive search (covers duplicate suffixes like name__dup1)
        low = name.lower()
        for candidate in directory.iterdir():
            if candidate.is_file() and candidate.name.lower() == low:
                return candidate
        return None

    def flm_path(self, algorithm: str) -> Path | None:
        return self._resolve(self.flm_dir, algorithm)

    def obconfig_path(self, name: str) -> Path | None:
        return self._resolve(self.json_dir, name)


def iter_algorithms(db: ChipDatabase) -> Iterable[str]:
    seen: set[str] = set()
    for vendor, series_map in db._raw.items():
        for series, models in series_map.items():
            for model, info in models.items():
                if not isinstance(info, dict):
                    continue
                for a in info.get("algoprog") or []:
                    name = a.get("algorithm") if isinstance(a, dict) else None
                    if name and name not in seen:
                        seen.add(name)
                        yield name
                name = info.get("algooptb")
                if name and name not in seen:
                    seen.add(name)
                    yield name
