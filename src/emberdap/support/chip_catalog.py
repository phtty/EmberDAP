# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""ChipDatabase-compatible facade backed by a SupportRegistry."""
from __future__ import annotations

from ..chips import ChipCapabilities, ChipInfo, ChipDatabase, _int
from ..option_bytes import OptionConfig, load_option_config
from .registry import SupportRegistry


class PackChipDatabase:
    """Adapter exposing the ChipDatabase query API over support-pack devices."""

    def __init__(self, registry: SupportRegistry) -> None:
        self.registry = registry
        self._chips: list[ChipInfo] = registry.devices()
        self._by_key: dict[tuple[str, str, str], ChipInfo] = {}
        self._by_model: dict[str, list[ChipInfo]] = {}
        self._by_vendor: dict[str, dict[str, dict[str, ChipInfo]]] = {}
        for chip in self._chips:
            key = (chip.vendor, chip.series, chip.model)
            self._by_key[key] = chip
            self._by_model.setdefault(chip.model.lower(), []).append(chip)
            self._by_vendor.setdefault(chip.vendor, {}).setdefault(chip.series, {})[chip.model] = chip

    # --- queries mirroring ChipDatabase -----------------------------------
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
        # Reuse the legacy wildcard ranking on the packed devices.
        if not query.strip():
            return []
        ranked: list[tuple[int, ChipInfo]] = []
        for chip in self._chips:
            rank = ChipDatabase._model_rank(chip.model, query)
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

    def flm_path(self, algorithm: str):
        return self.registry.flm_path(algorithm)

    def obconfig_path(self, name: str):
        return self.registry.profile_path(name)

    def option_profile(self, chip: ChipInfo) -> OptionConfig | None:
        name = chip.obconfig
        prof = self.registry.profile_by_path_name(name) if name else None
        if prof is None:
            prof = self.registry.profile_for(chip)
        return prof

    def option_adapter(self, chip: ChipInfo):
        prof = self.option_profile(chip)
        if prof is None:
            return None
        adapter = self.registry.adapter_for_chip(chip)
        if adapter is None:
            return None
        return adapter if adapter.supports(chip, prof) else None

    def capabilities(self, chip: ChipInfo) -> ChipCapabilities:
        profile = self.option_profile(chip)
        adapter = self.option_adapter(chip)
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
                "device_count": len(pack.devices),
                "supported_count": len(supported),
                "algorithms": len(pack.algorithms),
            })
        return out
