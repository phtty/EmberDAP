# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Minimal update check against the original project's public download page."""
from __future__ import annotations

import re
import urllib.request

UPDATE_URL = "https://example.invalid/emberdap"


def check_for_update(url: str = UPDATE_URL, timeout: float = 8.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "EmberDAP/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(200_000)
            text = raw.decode("utf-8", errors="replace")
        # find version-like strings and title
        versions = sorted(set(re.findall(r"[Vv]?\d+\.\d+\.\d+", text)), reverse=True)
        title = ""
        m = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
        if m:
            title = re.sub(r"\s+", " ", m.group(1)).strip()
        summary_parts = []
        if title:
            summary_parts.append(title)
        if versions:
            summary_parts.append("页面中出现的版本号: " + ", ".join(versions[:8]))
        plain = re.sub(r"<[^>]+>", " ", text)
        plain = re.sub(r"\s+", " ", plain).strip()
        summary_parts.append(plain[:600])
        return {"ok": True, "url": url, "summary": "\n\n".join(summary_parts)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "url": url, "error": f"{type(exc).__name__}: {exc}"}
