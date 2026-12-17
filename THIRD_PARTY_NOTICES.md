# EmberDAP 第三方组件与许可声明

EmberDAP 自身源代码采用 **GNU General Public License v3.0 only（GPL-3.0-only）** 发布，
完整条款见项目根目录的 `LICENSE`。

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
| Python 运行时 | 3.11 | PSF License | https://www.python.org/ |
| cffi | 2.1.1 | MIT | https://github.com/python-cffi/cffi |
| pycparser | 3.12 | BSD | https://github.com/eliben/pycparser |
| PyYAML | 6.0.5 | MIT | https://github.com/yaml/pyyaml |
| Capstone | 5.0.9 | BSD | https://github.com/capstone-engine/capstone |
| packaging | 26.4 | Apache-2.0 或 BSD-2-Clause | https://github.com/pypa/packaging |
| PyInstaller（构建工具） | 6.22.3 | GPLv2-or-later + bootloader exception；仅构建时使用，不约束输出程序 | https://github.com/pyinstaller/pyinstaller |

## LGPL / Qt 说明

- PySide6 / Qt 6 在本程序中以动态库（DLL）方式随程序目录分发，未做静态链接或修改；
  用户可替换 `_internal` 目录中的对应 Qt/PySide6 动态库。
- Qt for Python / Qt 6 的版权归 The Qt Company Ltd. 及其贡献者所有。
- 对应源码可从上述 Qt / PySide6 官方仓库获取；许可证文本见 `licenses/LGPL-3.0.txt`。
- libusb 动态库的许可证文本见 `licenses/LGPL-2.1.txt`，对应源码见 libusb 官方仓库。

## 关于芯片数据库与烧录算法等 assets 的特别说明

`assets/` 中的芯片数据库、FLM 烧录算法、选项字节 JSON 等资源是在兼容性研究中从
参考软件还原/提取的历史数据。它们的版权与再分发条款不一定适用本项目代码的
GPL-3.0 许可，也不一定属于 pyOCD 的 Apache-2.0 覆盖范围（FLM 还可能来自
Keil CMSIS-Pack / 各芯片厂商的授权包）。

如果要将本项目及这些资源公开再分发，请先确认已获得原软件作者及相关芯片厂商的授权，
或者替换为你有权分发的独立数据源（例如由用户自行从官方 CMSIS-Pack 导入）。
