# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 EmberDAP contributors
"""Platform layouts and trim/verification policies for the onedir bundle."""
from __future__ import annotations

import sys
from abc import ABC, abstractmethod
from pathlib import Path


COMMON_TRIM_PATHS = (
    # pyOCD dependencies EmberDAP does not use (disassembler, terminal width).
    "_internal/capstone",
    "_internal/wcwidth",
    # SVD register database (~14.5 MB) used only by pyOCD's target debugger.
    "_internal/pyocd/debug/svd/svd_data.zip",
)

COMMON_REQUIRED_PATHS = (
    "_internal/assets/branding/logo.png",
    "_internal/assets/branding/logo-app.png",
    "_internal/assets/branding/logo.svg",
    "_internal/assets/branding/background.svg",
    "_internal/assets/lang/zh-CN.json",
    "_internal/assets/lang/en-US.json",
    "LICENSE",
    "licenses",
    "THIRD_PARTY_NOTICES.md",
    "README.md",
)

COMMON_FORBIDDEN_PATHS = (
    "_internal/capstone",
    "_internal/wcwidth",
    "_internal/pyocd/debug/svd/svd_data.zip",
)


class BuildLayout(ABC):
    """Platform-specific knowledge about the PyInstaller onedir output."""

    name: str
    executable_name: str
    supports_elf_pruning: bool = False

    @property
    def data_separator(self) -> str:
        return ";" if sys.platform == "win32" else ":"

    @abstractmethod
    def trim_paths(self) -> tuple[str, ...]:
        """Relative output paths that are never needed at runtime."""

    def pyinstaller_icon_args(self, root: Path) -> list[str]:
        return []

    def packaging_entries(self, root: Path) -> list[tuple[Path, str]]:
        """Additional files/directories copied next to the executable."""
        return []

    def runtime_dirs(self) -> tuple[str, ...]:
        """Writable runtime directories shipped next to the executable."""
        return ("packs",)

    def required_paths(self) -> tuple[str, ...]:
        return (
            self.executable_name,
            *COMMON_REQUIRED_PATHS,
            *self.runtime_dirs(),
        )

    def forbidden_paths(self) -> tuple[str, ...]:
        return COMMON_FORBIDDEN_PATHS

    def forbidden_globs(self) -> tuple[str, ...]:
        return ()

    def verify_runtime(self, out_dir: Path) -> list[str]:
        """Optional extra checks; returns human-readable error messages."""
        return []


class WindowsBuildLayout(BuildLayout):
    """Windows layout preserved from the original build script."""

    name = "windows"
    executable_name = "EmberDAP.exe"

    _TRIM_PATHS = (
        # Software OpenGL fallback (~20 MB) - widgets use the native paint engine.
        "_internal/PySide6/opengl32sw.dll",
        # Qt modules not imported by EmberDAP (Core/Gui/Widgets and QtSvg for
        # the background watermark are used; Qt6Svg.dll is intentionally kept).
        "_internal/PySide6/Qt6Quick.dll",
        "_internal/PySide6/Qt6Qml.dll",
        "_internal/PySide6/Qt6QmlModels.dll",
        "_internal/PySide6/Qt6QmlMeta.dll",
        "_internal/PySide6/Qt6QmlWorkerScript.dll",
        "_internal/PySide6/Qt6Pdf.dll",
        "_internal/PySide6/Qt6OpenGL.dll",
        "_internal/PySide6/Qt6Network.dll",
        "_internal/PySide6/Qt6VirtualKeyboard.dll",
        "_internal/PySide6/QtNetwork.pyd",
        # Qt translations (~7 MB): EmberDAP ships its own JSON language packs.
        "_internal/PySide6/translations",
        # Unneeded Qt plugins (image formats, TLS, network info, SVG icons,
        # virtual keyboard, alternate platform plugins).
        "_internal/PySide6/plugins/imageformats",
        "_internal/PySide6/plugins/tls",
        "_internal/PySide6/plugins/networkinformation",
        "_internal/PySide6/plugins/iconengines",
        "_internal/PySide6/plugins/platforminputcontexts",
        "_internal/PySide6/plugins/platforms/qdirect2d.dll",
        "_internal/PySide6/plugins/platforms/qminimal.dll",
        "_internal/PySide6/plugins/platforms/qoffscreen.dll",
    )

    def trim_paths(self) -> tuple[str, ...]:
        return (*COMMON_TRIM_PATHS, *self._TRIM_PATHS)

    def pyinstaller_icon_args(self, root: Path) -> list[str]:
        icon = root / "assets" / "branding" / "logo.ico"
        return ["--icon", str(icon)] if icon.is_file() else []

    def forbidden_paths(self) -> tuple[str, ...]:
        return (*COMMON_FORBIDDEN_PATHS, *self._TRIM_PATHS)


class LinuxBuildLayout(BuildLayout):
    """Linux layout: PySide6 uses ``Qt/{lib,plugins,translations}``.

    IME plugins in ``platforminputcontexts`` are kept except the unneeded
    virtual-keyboard plugin; the xcb/wayland/offscreen platform plugins stay
    available for desktop use and headless packaging smoke tests.
    """

    name = "linux"
    executable_name = "EmberDAP"
    supports_elf_pruning = True

    _QT_LIB_DIR = "_internal/PySide6/Qt/lib"
    _QT_PLUGIN_DIR = "_internal/PySide6/Qt/plugins"

    _UNUSED_QT_LIBS = (
        "libQt6Quick.so.6",
        "libQt6Qml.so.6",
        "libQt6QmlModels.so.6",
        "libQt6QmlMeta.so.6",
        "libQt6QmlWorkerScript.so.6",
        "libQt6Pdf.so.6",
        "libQt6Network.so.6",
        "libQt6VirtualKeyboard.so.6",
        "libQt6VirtualKeyboardQml.so.6",
    )

    _UNUSED_PLUGIN_PATHS = (
        "imageformats",
        "tls",
        "networkinformation",
        "iconengines",
        "egldeviceintegrations",
        "generic",
        "platforms/libqeglfs.so",
        "platforms/libqlinuxfb.so",
        "platforms/libqminimal.so",
        "platforms/libqminimalegl.so",
        "platforms/libqvkkhrdisplay.so",
        "platforms/libqvnc.so",
        "platformthemes/libqgtk3.so",
        "platforminputcontexts/libqtvirtualkeyboardplugin.so",
    )

    def trim_paths(self) -> tuple[str, ...]:
        paths = [
            *COMMON_TRIM_PATHS,
            "_internal/PySide6/QtNetwork.abi3.so",
            "_internal/PySide6/Qt/translations",
        ]
        paths.extend(f"{self._QT_LIB_DIR}/{name}" for name in self._UNUSED_QT_LIBS)
        paths.extend(
            f"{self._QT_PLUGIN_DIR}/{name}" for name in self._UNUSED_PLUGIN_PATHS
        )
        return tuple(paths)

    def packaging_entries(self, root: Path) -> list[tuple[Path, str]]:
        packaging = root / "packaging"
        return [(packaging, "packaging")] if packaging.is_dir() else []

    def required_paths(self) -> tuple[str, ...]:
        return (
            *super().required_paths(),
            "packaging/99-emberdap.rules",
            "packaging/io.github.phtty.EmberDAP.desktop",
            "packaging/emberdap.png",
            f"{self._QT_LIB_DIR}/libQt6Core.so.6",
            f"{self._QT_LIB_DIR}/libQt6Gui.so.6",
            f"{self._QT_LIB_DIR}/libQt6Widgets.so.6",
            f"{self._QT_LIB_DIR}/libQt6Svg.so.6",
            f"{self._QT_PLUGIN_DIR}/platforms/libqxcb.so",
            f"{self._QT_PLUGIN_DIR}/platforms/libqwayland.so",
            f"{self._QT_PLUGIN_DIR}/platforms/libqoffscreen.so",
            f"{self._QT_PLUGIN_DIR}/platformthemes/libqxdgdesktopportal.so",
            f"{self._QT_PLUGIN_DIR}/platforminputcontexts/libcomposeplatforminputcontextplugin.so",
            f"{self._QT_PLUGIN_DIR}/platforminputcontexts/libibusplatforminputcontextplugin.so",
            f"{self._QT_PLUGIN_DIR}/wayland-shell-integration/libxdg-shell.so",
        )

    def forbidden_paths(self) -> tuple[str, ...]:
        return (
            *COMMON_FORBIDDEN_PATHS,
            "_internal/PySide6/Qt/translations",
            "_internal/PySide6/QtNetwork.abi3.so",
            f"{self._QT_PLUGIN_DIR}/platformthemes/libqgtk3.so",
            f"{self._QT_PLUGIN_DIR}/platforminputcontexts/libqtvirtualkeyboardplugin.so",
            *(f"{self._QT_LIB_DIR}/{name}" for name in self._UNUSED_QT_LIBS),
        )

    def forbidden_globs(self) -> tuple[str, ...]:
        return (
            "_internal/libgtk-3.so*",
            "_internal/libglycin-2.so*",
            "_internal/libicudata.so.7[4-9]",  # system ICU pulled by GTK, not Qt's 73
        )

    def verify_runtime(self, out_dir: Path) -> list[str]:
        errors: list[str] = []
        executable = out_dir / self.executable_name
        if executable.exists() and not (executable.stat().st_mode & 0o111):
            errors.append(f"executable bit missing: {executable}")
        dangling = []
        for path in out_dir.rglob("*"):
            if path.is_symlink():
                try:
                    target = path.resolve(strict=True)
                except OSError:
                    dangling.append(str(path.relative_to(out_dir)))
                    continue
                if out_dir.resolve() not in target.parents:
                    dangling.append(str(path.relative_to(out_dir)))
        if dangling:
            errors.append("dangling/escaping symlinks: " + ", ".join(dangling[:5]))
        return errors


def current_layout() -> BuildLayout:
    """Return the build layout matching the running platform."""
    if sys.platform == "win32":
        return WindowsBuildLayout()
    return LinuxBuildLayout()


__all__ = [
    "BuildLayout",
    "LinuxBuildLayout",
    "WindowsBuildLayout",
    "current_layout",
]
