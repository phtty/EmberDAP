# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Platform-aware helpers for the PyInstaller build script."""
from .layout import BuildLayout, LinuxBuildLayout, WindowsBuildLayout, current_layout
from .trimmer import DistributionTrimmer, TrimReport
from .verifier import BuildVerificationError, DistributionVerifier

__all__ = [
    "BuildLayout",
    "BuildVerificationError",
    "DistributionTrimmer",
    "DistributionVerifier",
    "LinuxBuildLayout",
    "TrimReport",
    "WindowsBuildLayout",
    "current_layout",
]
