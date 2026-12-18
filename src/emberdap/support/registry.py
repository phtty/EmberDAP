# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Support-pack registry: loads packs/profiles and matches adapters."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from ..chips import ChipInfo
from ..option_bytes import OptionConfig, iter_profile_files, load_option_config
from .interfaces import LoadedPack, OptionByteAdapter, SupportPackLoader


def _profile_specificity(profile: OptionConfig) -> tuple[int, int, int]:
    match = profile.match or {}
    devices = match.get("models") or match.get("devices") or match.get("device") or []
    families = match.get("families") or match.get("family") or match.get("series") or []
    vendors = match.get("vendors") or match.get("vendor") or []
    if isinstance(devices, str):
        devices = [devices]
    if isinstance(families, str):
        families = [families]
    if isinstance(vendors, str):
        vendors = [vendors]
    return (len(devices), len(families), len(vendors))


class SupportRegistry:
    """Holds loaded support packs, sidecar profiles and injected adapters."""

    def __init__(
        self,
        loaders: list[SupportPackLoader] | tuple[SupportPackLoader, ...],
        adapters: list[OptionByteAdapter] | tuple[OptionByteAdapter, ...],
        profiles: list[OptionConfig] | tuple[OptionConfig, ...],
        cache_dir: Path,
    ) -> None:
        self.loaders = list(loaders)
        self.adapters = list(adapters)
        self.profiles = sorted(
            list(profiles), key=_profile_specificity, reverse=True
        )
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.loaded_packs: list[LoadedPack] = []
        self._profile_by_name: dict[str, OptionConfig] = {}
        for prof in self.profiles:
            self._profile_by_name[prof.path.name] = prof
        self._adapter_by_id = {a.adapter_id: a for a in self.adapters}
        self._devices: list[ChipInfo] | None = None
        self.errors: list[tuple[str, str]] = []
        self.plugin_errors: list[str] = []

    @classmethod
    def from_directories(
        cls,
        loaders: list[SupportPackLoader],
        adapters: list[OptionByteAdapter],
        profile_dirs: list[Path],
        pack_paths: list[Path],
        cache_dir: Path,
    ) -> "SupportRegistry":
        profiles: list[OptionConfig] = []
        seen: set[Path] = set()
        for root in profile_dirs:
            root = Path(root)
            if not root.is_dir():
                continue
            for path in iter_profile_files(root):
                rp = path.resolve()
                if rp in seen:
                    continue
                seen.add(rp)
                cfg = load_option_config(path)
                if cfg is not None and cfg.match:
                    profiles.append(cfg)
        reg = cls(loaders, adapters, profiles, cache_dir)
        for path in pack_paths:
            try:
                reg.load_pack(path)
            except Exception as exc:
                # Keep going: one broken user pack must not block others.
                reg.errors.append((str(path), str(exc)))
        return reg

    def load_pack(self, source: Path) -> LoadedPack:
        source = Path(source)
        for loader in self.loaders:
            if loader.can_load(source):
                pack = loader.load(source, self.cache_dir)
                self.loaded_packs.append(pack)
                self._devices = None
                return pack
        raise ValueError(f"没有加载器支持该支持包: {source.name}")

    def clear_packs(self) -> None:
        self.loaded_packs.clear()
        self._devices = None

    # --- profile/adapter lookup -------------------------------------------
    def profile_for(self, chip: ChipInfo) -> OptionConfig | None:
        for profile in self.profiles:
            if profile.matches(chip):
                return profile
        return None

    def adapter_for_profile(self, profile: OptionConfig) -> OptionByteAdapter | None:
        if not profile.adapter_id:
            return None
        return self._adapter_by_id.get(profile.adapter_id)

    def adapter_for_chip(self, chip: ChipInfo) -> OptionByteAdapter | None:
        profile = self.profile_for(chip)
        if profile is None:
            return None
        adapter = self._adapter_by_id.get(profile.adapter_id) if profile.adapter_id else None
        if adapter is None or not adapter.supports(chip, profile):
            return None
        return adapter

    def profile_path(self, name: str) -> Path | None:
        prof = self._profile_by_name.get(Path(name).name)
        return prof.path if prof is not None else None

    def profile_by_path_name(self, name: str) -> OptionConfig | None:
        return self._profile_by_name.get(Path(name).name)

    def flm_path(self, algorithm: str) -> Path | None:
        if not algorithm:
            return None
        name = Path(algorithm).name
        for pack in self.loaded_packs:
            direct = pack.algorithms.get(name)
            if direct is not None and direct.is_file():
                return direct
        return None

    def pack_for_flm(self, algorithm: str) -> LoadedPack | None:
        name = Path(algorithm).name
        for pack in self.loaded_packs:
            if name in pack.algorithms:
                return pack
        return None

    # --- enriched devices --------------------------------------------------
    def devices(self) -> list[ChipInfo]:
        if self._devices is not None:
            return list(self._devices)
        enriched: list[ChipInfo] = []
        for pack in self.loaded_packs:
            for chip in pack.devices:
                profile = self.profile_for(chip)
                if profile is None:
                    continue
                adapter = None
                if profile.adapter_id:
                    candidate = self._adapter_by_id.get(profile.adapter_id)
                    if candidate is not None and candidate.supports(chip, profile):
                        adapter = candidate
                new_chip = replace(
                    chip,
                    obconfig=profile.path.name,
                    adapter_id=adapter.adapter_id if adapter is not None else "",
                    profile_id=profile.id or profile.path.stem,
                    uid_addr=chip.uid_addr or profile.uid_addr,
                    uid_size=chip.uid_size or profile.uid_size,
                    ap=chip.ap or profile.ap,
                    extra={
                        **(chip.extra or {}),
                        "profile_path": str(profile.path),
                        "pack_name": pack.name,
                        "pack_version": pack.version,
                    },
                )
                enriched.append(new_chip)
        self._devices = enriched
        return list(enriched)

    def adapter_by_id(self, adapter_id: str) -> OptionByteAdapter | None:
        return self._adapter_by_id.get(adapter_id)

    # --- extension API -----------------------------------------------------
    def register_adapter(self, adapter: OptionByteAdapter) -> None:
        """Register an additional option-byte adapter at runtime."""
        self.adapters.append(adapter)
        self._adapter_by_id[adapter.adapter_id] = adapter
        self._devices = None

    def register_profile(self, profile: OptionConfig) -> None:
        """Register an additional sidecar profile at runtime."""
        # Re-registering the same profile file (e.g. after editing it) replaces
        # the previous copy instead of leaving an earlier, lower-specificity one.
        self.profiles = [
            p for p in self.profiles
            if p.path != profile.path
            and not (profile.id and p.id == profile.id)
        ]
        self.profiles.append(profile)
        self.profiles.sort(key=_profile_specificity, reverse=True)
        self._profile_by_name[profile.path.name] = profile
        self._devices = None
