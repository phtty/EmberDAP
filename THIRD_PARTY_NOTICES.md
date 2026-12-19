# EmberDAP 第三方组件与许可声明

EmberDAP 自身源代码与项目自有素材（含 Logo/图标）采用
**GNU General Public License v3.0 only（GPL-3.0-only）** 发布，完整条款见项目根目录的 `LICENSE`。

运行包中包含以下第三方组件，它们分别适用各自的许可证。完整许可证文本位于
`licenses/` 目录，发布二进制时请将该目录与 `LICENSE`、本文件一起放在可执行文件旁。

| 组件 | 版本 | 许可证 | 项目/源码 |
|---|---|---|---|
| pyOCD | 0.47.0 | Apache-2.0 | https://github.com/pyocd/pyOCD |
| PySide6 / shiboken6 / Qt 6 | 6.12.1 | LGPL-3.0-only（另可选 GPL-2.0-only / GPL-3.0-only 或 Qt 商业许可） | https://code.qt.io/cgit/pyside/pyside-setup.git/ ，https://download.qt.io/official_releases/qt/ |
| libusb（经 libusb-package 打包） | 1.0.30.1 | libusb 核心为 LGPL-2.1-or-later；libusb-package 包装层为 Apache-2.0 | https://github.com/libusb/libusb ，https://github.com/pyusb/libusb_package |
| pyusb | 1.3.1 | BSD-3-Clause | https://github.com/pyusb/pyusb |
| hidapi / cython-hidapi | 0.16.0 | 三选一：BSD / GPLv3 / 原始宽松许可；本项目按 BSD 条款使用 | https://github.com/trezor/cython-hidapi |
| intelhex | 2.3.0 | BSD | https://github.com/python-intelhex/intelhex |
| pyelftools | 0.33 | Public Domain | https://github.com/eliben/pyelftools |
| Python 运行时 | 3.11+（CI 使用 3.11，实际以构建环境为准） | PSF License | https://www.python.org/ |
| cffi | 2.1.1 | MIT / MIT-0（以包元数据为准） | https://github.com/python-cffi/cffi |
| pycparser | 3.12 | BSD | https://github.com/eliben/pycparser |
| PyYAML | 6.0.5 | MIT | https://github.com/yaml/pyyaml |
| Capstone | 5.0.9 | BSD | https://github.com/capstone-engine/capstone |
| packaging | 26.4 | Apache-2.0 或 BSD-2-Clause | https://github.com/pypa/packaging |
| PyInstaller（构建工具） | 6.22.3 | GPLv2-or-later + bootloader exception；仅构建时使用，不约束输出程序 | https://github.com/pyinstaller/pyinstaller |

PyInstaller 产物还包含上述组件及 pyOCD 等的传递依赖（如 `pylink-square`、`prettytable`、
`lark`、`intervaltree`、`sortedcontainers`、`psutil`、`natsort`、`appdirs`、`importlib_resources`、
`importlib_metadata`、`colorama` 等），适用各自项目许可证（例如 `lark` 为 MIT、
`importlib_metadata` 为 Apache-2.0，具体以各项目发布信息为准）；`cmsis-pack-manager`
在 PyInstaller 构建中被排除，`pip install .` 时会作为 pyOCD 依赖安装。

## LGPL / Qt 说明

- PySide6 / Qt 6 在本程序中以动态库（Windows DLL / Linux `.so`）方式随程序目录分发，未做静态链接或修改；
  用户可替换 `_internal` 目录中的对应 Qt/PySide6 动态库。
- Qt for Python / Qt 6 的版权归 The Qt Company Ltd. 及其贡献者所有。
- 对应源码可从上述 Qt / PySide6 官方仓库获取；许可证文本见 `licenses/LGPL-3.0.txt`。
- libusb 动态库的许可证文本见 `licenses/LGPL-2.1.txt`，对应源码见 libusb 官方仓库。

## 项目 Logo 与界面素材

`logo.svg`、`logo.jpg`、`logo.png`、`assets/branding/logo.svg`、
`assets/branding/logo.png`、`assets/branding/logo-app.png`、
`assets/branding/logo.ico`、`assets/branding/background.svg`、`packaging/emberdap.png`
以及界面图标为 EmberDAP
项目自有原创素材，随项目源代码以
GPL-3.0-only 提供，不包含第三方商标或受限制的参考软件资源。

## Linux 系统运行库说明

Linux PyInstaller 产物会随包附带构建环境中的部分运行库，当前构建实际包含 Qt/ICU 数据
（`libicudata/libicui18n/libicuuc.so.73`）、`libstdc++`、`libglib-2.0`、`libgthread-2.0`、
`libfontconfig`、`libfreetype`、`libX11`、`libX11-xcb`、多数 `libxcb-*` 辅助库、
`libxkbcommon`/`libxkbcommon-x11`、`libssl`/`libcrypto`、`libsystemd`/`libudev` 以及
PySide6 的 `libQt6WaylandClient`/`libQt6XcbQpa` 等（具体随构建环境与 PySide6 版本变化），
其版权与许可证归各自项目所有。目标系统通过发行版包管理器提供的系统库仍为运行时依赖，
包括 `libGL.so.1`、`libEGL.so.1`、核心 `libxcb.so.1`、`libwayland-client.so.0`、
`libwayland-cursor.so.0`、`libwayland-egl.so.1` 及发行版 Qt/XCB 运行库，详见 `README.md`
的 Linux 支持章节。PySide6/Qt 动态库以 LGPL-3.0 随包分发，用户可按 LGPL 要求替换。

## 芯片支持包与烧录算法

EmberDAP 程序本身不内置或再分发任何厂商 CMSIS-Pack、芯片数据库或 FLM 烧录算法。
用户通过 GUI/CLI 从芯片厂商官方渠道获取 `.pack` 并在本地导入，其版权与许可条款由
各芯片厂商及 ARM/Keil CMSIS-Pack 的相应许可决定。测试夹具 `tests/fixtures/` 中的
最小 FLM 与 `.pack` 仅用于本地自动化测试。
