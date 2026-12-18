# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Shared CMSIS-DAP probe discovery and lifecycle helpers for the GUI."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..i18n import tr


def safe_unique_id(dev: Any) -> str:
    """Read a probe UID without letting a transport failure abort enumeration."""
    try:
        return str(dev.get_unique_id() or "")
    except Exception:  # noqa: BLE001
        try:
            dev.open()
            return str(dev.get_unique_id() or "")
        except Exception:  # noqa: BLE001
            return ""


def close_probe_safe(probe: Any) -> None:
    """Disconnect (best effort) and always close the underlying probe."""
    if probe is None:
        return
    try:
        probe.disconnect()
    except Exception:  # noqa: BLE001
        pass
    finally:
        try:
            probe.close()
        except Exception:  # noqa: BLE001
            pass


@dataclass(frozen=True)
class ProbeEntry:
    name: str
    uid: str
    reason: str = ""

    @property
    def usable_uid(self) -> bool:
        return bool(self.uid) and not self.reason

    @property
    def display_name(self) -> str:
        return f"{self.name} [{self.uid}]" if self.uid else self.name


def probe_entries(devices: list[Any]) -> list[ProbeEntry]:
    """Build display entries and flag probes with missing or duplicate UIDs."""
    raw: list[tuple[str, str]] = []
    counts: dict[str, int] = {}
    for dev in devices:
        name = (
            getattr(dev, "product_name", None)
            or getattr(dev, "vendor_name", None)
            or "CMSIS-DAP"
        )
        uid = safe_unique_id(dev)
        raw.append((str(name), uid))
        if uid:
            counts[uid] = counts.get(uid, 0) + 1
    entries: list[ProbeEntry] = []
    for name, uid in raw:
        if not uid:
            reason = tr("probe.reason.uid_unavailable")
        elif counts.get(uid, 0) > 1:
            reason = tr("probe.reason.uid_duplicate")
        else:
            reason = ""
        entries.append(ProbeEntry(name=name, uid=uid, reason=reason))
    return entries


__all__ = ["ProbeEntry", "close_probe_safe", "probe_entries", "safe_unique_id"]
