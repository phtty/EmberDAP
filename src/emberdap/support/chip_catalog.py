# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Chip catalog facade backed by a :class:`SupportRegistry`."""
from __future__ import annotations

from ..chips import ChipCapabilities, ChipInfo
from ..option_bytes import OptionConfig
from .registry import SupportRegistry


def _model_rank_upper(m: str, q: str) -> int:
    """Rank an already-uppercased model against an uppercased query."""
    if m == q:
        return 1000
    lm = len(m)
    lq = len(q)
    if "X" not in m and "X" not in q:
        pos = m.find(q)
        if pos < 0:
            return 0
        return 700 + (lq * 100 // lm) + (60 if pos == 0 else 0)
    if lm == lq:
        for i in range(lq):
            a = m[i]
            b = q[i]
            if a != b and a != "X" and b != "X":
                break
        else:
            return 900
    best = 0
    if lq <= lm:
        for start in range(lm - lq + 1):
            for i in range(lq):
                a = m[start + i]
                b = q[i]
                if a != b and a != "X" and b != "X":
                    break
            else:
                score = 700 + (lq * 100 // lm) + (60 if start == 0 else 0)
                best = max(best, score)
    if q in m:
        best = max(best, 500)
    return best


def _model_rank(model: str, query: str) -> int:
    """Rank how well *model* matches a user model query.

    Model names in CMSIS-Packs often use ``x`` as a wildcard (e.g.
    ``STM32F407xG`` covers ``STM32F407ZG`` / ``STM32F407VG`` ...).  Queries may
    be a full concrete model, a model with wildcards, or a partial suffix such
    as ``F407ZG``.
    """
    m = model.strip().upper()
    q = query.strip().upper()
    if not q:
        return 0
    return _model_rank_upper(m, q)


class PackChipDatabase:
    """Catalog exposing pack-backed devices, profiles, adapters and capabilities."""

    def __init__(self, registry: SupportRegistry) -> None:
        self.registry = registry
        self._chips: list[ChipInfo] = registry.devices()
        self._by_key: dict[tuple[str, str, str], ChipInfo] = {}
        self._by_model: dict[str, list[ChipInfo]] = {}
        self._by_vendor: dict[str, dict[str, dict[str, ChipInfo]]] = {}
        self._search_models: list[tuple[ChipInfo, str]] = []
        for chip in self._chips:
            key = (chip.vendor, chip.series, chip.model)
            self._by_key[key] = chip
            self._by_model.setdefault(chip.model.lower(), []).append(chip)
            self._by_vendor.setdefault(chip.vendor, {}).setdefault(chip.series, {})[chip.model] = chip
            self._search_models.append((chip, chip.model.strip().upper()))

    # --- queries -----------------------------------------------------------
    def devices(self) -> list[ChipInfo]:
        """Return every supported (pack + matching profile) device."""
        return list(self._chips)

    def vendors(self) -> list[str]:
        return list(self._by_vendor.keys())

    def series(self, vendor: str) -> list[str]:
        return list(self._by_vendor.get(vendor, {}).keys())

    def models(self, vendor: str, series: str) -> list[str]:
        return list(self._by_vendor.get(vendor, {}).get(series, {}).keys())

    def chip_for(self, vendor: str, series: str, model: str) -> ChipInfo | None:
        return self._by_key.get((vendor, series, model))

    def find(self, model: str) -> list[ChipInfo]:
        return list(self._by_model.get(model.strip().lower(), []))

    def search(self, query: str, limit: int = 100) -> list[ChipInfo]:
        q = query.strip().lower()
        out: list[ChipInfo] = []
        for chip in self._chips:
            if q in chip.vendor.lower() or q in chip.series.lower() or q in chip.model.lower():
                out.append(chip)
                if len(out) >= limit:
                    break
        return out

    def search_models(self, query: str, limit: int = 60) -> list[ChipInfo]:
        """Wildcard-aware chip model search (used for the live candidate popup)."""
        q = query.strip().upper()
        if not q:
            return []
        ranked: list[tuple[int, ChipInfo]] = []
        for chip, model_upper in self._search_models:
            rank = _model_rank_upper(model_upper, q)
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
        vendors = len(self._by_vendor)
        series = sum(len(s) for s in self._by_vendor.values())
        models = len(self._by_key)
        return {"vendors": vendors, "series": series, "models": models}

    # --- resource resolution ------------------------------------------------
    def flm_path(self, algorithm: str):
        return self.registry.flm_path(algorithm)

    def obconfig_path(self, profile_id: str):
        return self.registry.profile_path(profile_id)

    def option_profile(self, chip: ChipInfo) -> OptionConfig | None:
        """Resolve the option profile for *chip* via profile id (single entry)."""
        profile_id = getattr(chip, "obconfig", "")
        if profile_id:
            return self.registry.profile_by_id(profile_id)
        return self.registry.profile_for(chip)

    def _adapter_for(self, chip: ChipInfo, profile: OptionConfig | None):
        if profile is None:
            return None
        adapter = self.registry.adapter_for_profile(profile)
        if adapter is None or not adapter.supports(chip, profile):
            return None
        return adapter

    def option_adapter(self, chip: ChipInfo):
        return self._adapter_for(chip, self.option_profile(chip))

    def capabilities(self, chip: ChipInfo) -> ChipCapabilities:
        profile = self.option_profile(chip)
        adapter = self._adapter_for(chip, profile)
        return ChipCapabilities(
            flash=bool(chip.algoprog),
            option_bytes=bool(
                profile is not None and profile.option_bytes and adapter is not None
            ),
            uid=bool(chip.uid_addr and chip.uid_size),
            profile=profile is not None,
            adapter=adapter.adapter_id if adapter is not None else "",
        )

    def profile_details(self) -> list[dict]:
        out = []
        for pack in self.registry.loaded_packs:
            supported = [c for c in self._chips if c.source_pack == str(pack.path)]
            out.append({
                "path": pack.path,
                "name": pack.name,
                "vendor": pack.vendor,
                "version": pack.version,
                "source_pack": pack.meta.get("source_pack", ""),
                "device_count": len(pack.devices),
                "supported_count": len(supported),
                "algorithms": len(pack.algorithms),
            })
        return out
