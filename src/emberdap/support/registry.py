# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Support-pack registry: loads packs/profiles and matches adapters."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from ..chips import ChipInfo
from ..i18n import tr
from ..option_bytes import (
    OptionConfig,
    ProfileError,
    iter_profile_files,
    load_option_config,
)
from .interfaces import LoadedPack, OptionByteAdapter, SupportPackLoader


def _profile_specificity(profile: OptionConfig) -> tuple[int, int, int]:
    """Return (models, families, vendors) pattern counts for canonical match keys."""
    match = profile.match or {}
    models = match.get("models", [])
    families = match.get("families", [])
    vendors = match.get("vendors", [])
    return (len(models), len(families), len(vendors))


def _scan_profiles(
    profile_dirs: list[Path],
) -> tuple[list[OptionConfig], list[tuple[str, str]]]:
    """Load profiles from directories in precedence order.

    Later directories override earlier ones when they define the same profile
    ``id`` (``user_profiles_dir()`` is always last, so user profiles override
    built-ins).  Two files with the same ``id`` inside one directory are a
    conflict and are recorded in the returned error list.
    """
    errors: list[tuple[str, str]] = []
    by_id: dict[str, OptionConfig] = {}
    source_tier: dict[str, int] = {}
    seen_paths: set[Path] = set()
    for tier, root in enumerate(profile_dirs):
        root = Path(root)
        if not root.is_dir():
            continue
        for path in iter_profile_files(root):
            resolved = path.resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            try:
                cfg = load_option_config(path)
            except ProfileError as exc:
                errors.append((str(path), exc.reason))
                continue
            except Exception as exc:  # noqa: BLE001
                errors.append((str(path), f"{type(exc).__name__}: {exc}"))
                continue
            existing = by_id.get(cfg.id)
            if existing is not None:
                if source_tier[cfg.id] == tier:
                    errors.append((
                        str(path),
                        tr(
                            "support.registry.duplicate_profile_id_in_dir",
                            profile_id=cfg.id,
                            path=existing.path,
                        ),
                    ))
                    continue
                # Later directory tier overrides earlier definition.
            by_id[cfg.id] = cfg
            source_tier[cfg.id] = tier
    return list(by_id.values()), errors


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
        self._profile_by_id: dict[str, OptionConfig] = {}
        for prof in self.profiles:
            if not prof.id:
                raise ValueError(
                    tr("support.registry.profile_missing_id", path=prof.path)
                )
            if prof.id in self._profile_by_id:
                other = self._profile_by_id[prof.id]
                raise ValueError(
                    tr(
                        "support.registry.duplicate_profile_id",
                        profile_id=prof.id,
                        first_path=other.path,
                        second_path=prof.path,
                    )
                )
            self._profile_by_id[prof.id] = prof
        self._adapter_by_id = {a.adapter_id: a for a in self.adapters}
        self._devices: list[ChipInfo] | None = None
        self._vendor_profile_cache: dict[tuple[str, str], list[OptionConfig]] = {}
        self._family_profile_cache: dict[
            tuple[tuple[str, str], str, str], list[OptionConfig]
        ] = {}
        # (path, reason) pairs for profile and pack loading failures.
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
        profiles, profile_errors = _scan_profiles(list(profile_dirs))
        reg = cls(loaders, adapters, profiles, cache_dir)
        reg.errors.extend(profile_errors)
        for path in pack_paths:
            try:
                reg.load_pack(path)
            except Exception as exc:  # noqa: BLE001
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
        raise ValueError(
            tr("support.registry.no_loader_supports_pack", name=source.name)
        )

    def clear_packs(self) -> None:
        self.loaded_packs.clear()
        self._devices = None

    # --- profile/adapter lookup -------------------------------------------
    def profile_for(self, chip: ChipInfo) -> OptionConfig | None:
        vendor_name = str(getattr(chip, "vendor", "") or "")
        vendor_short = str(
            getattr(chip, "vendor_name", vendor_name) or vendor_name
        )
        vkey = (vendor_name, vendor_short)
        vendor_profiles = self._vendor_profile_cache.get(vkey)
        if vendor_profiles is None:
            vendor_profiles = [
                p for p in self.profiles if p.matches_vendor(chip)
            ]
            self._vendor_profile_cache[vkey] = vendor_profiles
        series = str(getattr(chip, "series", "") or "")
        family = str(getattr(chip, "family", "") or "")
        fkey = (vkey, series, family)
        family_profiles = self._family_profile_cache.get(fkey)
        if family_profiles is None:
            family_profiles = [
                p for p in vendor_profiles if p.matches_family(chip)
            ]
            self._family_profile_cache[fkey] = family_profiles
        for profile in family_profiles:
            if profile.matches_model(chip):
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

    def profile_by_id(self, profile_id: str) -> OptionConfig | None:
        if not profile_id:
            return None
        return self._profile_by_id.get(profile_id)

    def profile_path(self, profile_id: str) -> Path | None:
        prof = self.profile_by_id(profile_id)
        return prof.path if prof is not None else None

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
                    obconfig=profile.id,
                    adapter_id=adapter.adapter_id if adapter is not None else "",
                    profile_id=profile.id,
                    uid_addr=chip.uid_addr or profile.uid_address,
                    uid_size=chip.uid_size or profile.uid_length_bytes,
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
        if any(a.adapter_id == adapter.adapter_id for a in self.adapters):
            self.adapters = [
                a for a in self.adapters if a.adapter_id != adapter.adapter_id
            ]
        self.adapters.append(adapter)
        self._adapter_by_id[adapter.adapter_id] = adapter
        self._devices = None

    def register_profile(self, profile: OptionConfig) -> None:
        """Register an additional sidecar profile (or replace by path/id)."""
        if not profile.id:
            raise ValueError(
                tr("support.registry.profile_missing_id", path=profile.path)
            )
        self.profiles = [
            p for p in self.profiles
            if p.path != profile.path and p.id != profile.id
        ]
        self.profiles.append(profile)
        self.profiles.sort(key=_profile_specificity, reverse=True)
        self._profile_by_id[profile.id] = profile
        self._vendor_profile_cache.clear()
        self._family_profile_cache.clear()
        self._devices = None
