# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Application name and default (zh-CN) branding constants.

Runtime UI text comes from the JSON language packs under ``assets/lang``; these
constants remain the stable defaults for compatibility and CLI/docs use.
"""

from . import __version__

APP_NAME = "EmberDAP"
APP_VERSION = __version__
APP_SUBTITLE = "通用 CMSIS-DAP 烧录与调试工具"
APP_TITLE = f"{APP_NAME} · {APP_SUBTITLE}"

__all__ = ["APP_NAME", "APP_VERSION", "APP_SUBTITLE", "APP_TITLE"]
