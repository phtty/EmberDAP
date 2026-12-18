# EmberDAP — 跨平台 CMSIS-DAP 烧录与调试工具（Python + PySide6）

EmberDAP 是面向 Windows + Linux 的通用 CMSIS-DAP 烧录与调试上位机，
支持多文件标签页十六进制查看、Flash 烧录/校验/擦除、选项字节与读保护配置、RTT/JScope 等功能。

## 功能概览

- 多文件 HEX / BIN / ELF / AXF 标签页、十六进制 + ASCII 视图、X1/X2/X4 分组、大端模式、基址修改（支持 `0x` 前缀）、编辑/撤销/重做/保存
- ELF/AXF 解析：读取 ARM ELF 的 PT_LOAD 段（物理加载地址 p_paddr / 文件字节），无需输入基地址；跨度过大的 ELF 会按当前芯片 Flash 区域筛选段；编辑后可导出为 HEX/BIN
- CMSIS-DAP v1/v2 探针连接、SWD/JTAG、DPIDR/CPUID/UID 读取、复位/HALT
- FLM 烧录算法解析与执行：扇区擦除、整片擦除、编程、校验、读取、烧录
- STM32F4 选项字节读取/编程、RDP 读保护设置与解锁
- 芯片型号搜索（支持 `x` 通配符，如 `F407ZG` 匹配 `STM32F407xG`）与候选列表
- RTT 控制台、JScope 波形、量产多路烧录窗口
- 蓝色浅色主题 / 橙黑深色主题，界面字体与控件自适应高 DPI 和小分辨率屏幕
- “设置 → 烧录完成后自动复位”可切换烧录/量产完成后是否复位目标（默认开启）
- 内嵌“帮助 → 开源许可”页面

## 工程结构

```text
EmberDAP/
├── LICENSE                     # GPL-3.0-only 全文
├── THIRD_PARTY_NOTICES.md      # 第三方组件许可说明
├── licenses/                   # 各第三方许可证文本
├── pyproject.toml
├── assets/                     # 芯片数据库、FLM 算法、选项字节 JSON（对照/回退）
├── src/emberdap/
│   ├── __main__.py             # CLI 入口
│   ├── branding.py             # 软件名称与版本
│   ├── chips.py                # 芯片数据库与通配符搜索
│   ├── dap.py                  # CMSIS-DAP 探针访问（基于 pyOCD DAPAccess）
│   ├── target.py               # Cortex-M 调试/内存/UID/复位
│   ├── flm.py                  # FLM ELF 解析与扇区展开
│   ├── flash_runner.py         # FLM 烧录算法加载与 Flash 操作
│   ├── firmware.py             # HEX/BIN 解析、合并、保存
│   ├── option_bytes.py         # 选项字节 JSON 编解码
│   ├── option_hw.py            # STM32F4 选项字节硬件读写与 AP 解锁
│   ├── updater.py              # 更新检查逻辑（界面未启用）
│   └── gui/
│       ├── main_window.py      # 主窗口
│       ├── hex_view.py         # 十六进制标签页
│       ├── theme.py            # 浅色/橙黑主题 QSS 与图标资源
│       ├── icons.py            # 矢量风格图标
│       ├── license_dialog.py   # 开源许可对话框
│       └── *_dialog.py         # 选项字节、RTT、JScope、量产对话框
├── tests/
│   ├── test_core.py            # unittest 核心单元测试
│   ├── fixtures/               # 小型测试固件
│   ├── gui/                    # 离线 GUI 回归/覆盖测试
│   └── hardware/               # 真实目标板硬件验证脚本（慎用）
├── scripts/
│   ├── build.py                # PyInstaller 打包脚本
│   └── entry_gui.py            # 打包入口
├── profiles/                   # 侧载选项字节 Profile（按厂商/系列分组）
│   ├── _template.jsonc         # Schema v2 JSONC 模板（含完整中文注释与用例）
│   ├── README.md               # 目录、pack 对应关系、模板用法与兼容别名
│   ├── STMicroelectronics/     # STM32F4（8 个）、STM32H7
│   ├── ArteryTek/              # AT32F435_437、AT32F45x
│   └── GigaDevice/             # GD32H7
├── packs/                      # 官方 CMSIS-Pack 支持包（不纳入 git）
├── logo.png                    # 软件 logo 素材
├── packaging/99-emberdap.rules # Linux udev 规则
└── dist/EmberDAP/              # 打包输出（不纳入 git）
```

## 运行

```powershell
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m emberdap --assets .\assets gui
```

CLI 示例：

```powershell
.\.venv\Scripts\python.exe -m emberdap --assets .\assets stats
.\.venv\Scripts\python.exe -m emberdap --assets .\assets info STM32F407xG
```

## 测试

核心单元测试：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_core.py"
```

GUI 离线回归测试（自带 `tests/fixtures`，无需连接目标板；截图输出到 `build/ui-evidence/`）：

```powershell
.\.venv\Scripts\python.exe tests\gui\test_all_controls.py
.\.venv\Scripts\python.exe tests\gui\test_search_typing.py
.\.venv\Scripts\python.exe tests\gui\test_hex_tabs.py
.\.venv\Scripts\python.exe tests\gui\test_base_tabclose.py
.\.venv\Scripts\python.exe tests\gui\test_combined_ui.py
.\.venv\Scripts\python.exe tests\gui\test_license.py
```

其余 GUI 测试脚本位于 `tests/gui/`，均可直接运行。

## 打包

```powershell
.\.venv\Scripts\python.exe scripts\build.py
```

输出目录 `dist\EmberDAP\`（Windows 为 `EmberDAP.exe`），并会自动复制 `LICENSE`、
`THIRD_PARTY_NOTICES.md` 与 `licenses/` 到可执行文件旁。
当前打包方式为 onedir，打包脚本会自动裁剪未使用的 Qt 模块/翻译与 pyOCD SVD 数据（约 212 MB -> 131 MB），分发时需整体打包该目录（不能只复制 exe）。

## Linux 支持

依赖系统库：`libusb-1.0`（pyusb 需要）及 PySide6 的 XCB/Wayland 运行库。
安装 udev 规则以允许普通用户访问 CMSIS-DAP 探针：

```bash
sudo cp packaging/99-emberdap.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger
# 或把当前用户加入 plugdev 组（注销重新登录生效）
sudo usermod -aG plugdev $USER
```

Windows 下 CMSIS-DAP v2 探针需要 WinUSB 驱动（DAPLink/官方工具通常已安装）。

## 芯片支持包与选项字节适配

新架构支持从用户目录加载标准 **CMSIS-Pack（`.pack`）**，并通过侧载 Profile
与可注入 Adapter 适配选项字节：

- 当前支持范围：**STM32F4、STM32H7、AT32F435/437、AT32F455、GD32H7**
- 分层能力：CMSIS-Pack 提供器件/内存/FLM；Profile 负责匹配范围、UID/AP 与可选
  选项字节字段；OptionByteAdapter 负责选项字节硬件读写。新增芯片族做基础烧录时
  只需导入官方 `.pack` + 添加匹配 Profile（无需写 Adapter 代码），选项字节功能
  再按需提供 Adapter
- 选项字节已支持 Profile 驱动通用 Adapter：`memory_mapped`（内存映射型选项字节，
  可直接写内存或调用选项 FLM）与 `register_sequence`（声明式解锁/写入/等待/
  校验/安全守卫序列，并支持安全表达式、变量、条件与循环）；AT32F455、AT32F435/437、
  GD32H7 与 STM32H7 已迁移为纯 Profile 驱动，STM32F4 保留专用 Adapter。社区 Adapter
  可通过 `%LOCALAPPDATA%\EmberDAP\plugins` 插件或 `emberdap.adapters` entry point 加载
- CMSIS-DAP 连接先发送标准 ADIv5 JTAG-to-SWD 序列，若目标无 ACK 会自动回退到
  ADIv5.2 DORMANT-to-SWD 切换序列，兼容 GD32H7 等 Cortex-M7 器件
- 入口：**设置 → 芯片支持包(&P)...**，支持导入/移除 `.pack`；支持包保存在
  `%LOCALAPPDATA%\EmberDAP\packs`（Linux 为 `~/.config/emberdap/packs`）
- 侧载 Profile 位于 `profiles/`，按 **厂商/系列** 分组（`STMicroelectronics/STM32F4`、
  `STMicroelectronics/STM32H7`、`ArteryTek/AT32F435_437`、`ArteryTek/AT32F45x`、
  `GigaDevice/GD32H7`），描述选项字节字段、布局、匹配规则、UID/AP 及对应 CMSIS-Pack
  （`packs`）；目录与 pack 对应关系见 [`profiles/README.md`](profiles/README.md)
- Profile 已升级到 **Schema v2**：顶层使用 `schema_version: 2`、`id`、`packs`、
  `match`（`vendors`/`families`/`models`）、`uid`（`address`/`length_bytes`）；
  `option_bytes` 使用 `description`/`width_bits`/`offset`/`stores_complement`/
  `reserved`，字段使用 `type`（`enum`/`bool`/`integer`）、`bit_range`、`choices`；
  `memory_mapped` 使用 `base_address`/`size_bytes`/`program_method`（`direct`/`flm`）/
  `write_width_bytes`/`write_scope`/`skip_ff_chunks`/`before_programming`/
  `after_programming`；`register_sequence` 的 `words` 使用 `read_address`/`write_address`/
  `write_mask`，步骤使用 `when_expression`/`when_register`/`timeout_seconds`/`duration_ms`/
  `write_word.word_index` 等规范名。加载器同时兼容旧字段/旧值别名（用户目录旧 Profile
  可直接加载），详见 [`docs/support-packs.md`](docs/support-packs.md)
- Schema v2 模板位于 `profiles/_template.jsonc`（JSONC，支持 `//` 与 `/* */` 注释；
  `_` 前缀模板不会被加载），覆盖全部规范参数、所有步骤 op、两类守卫及常见用例；
  加载器递归扫描 `.json`/`.jsonc` 并跳过 `_`/`.` 开头的模板/隐藏文件
- 支持包只提供芯片厂商官方器件/内存/FLM/SVD；程序源码仓库不携带厂商 Pack
- 未导入支持包时仍回退到 `assets/` 参考数据，便于与旧实现对照
- 新增芯片只需新增 Adapter 并在 `bootstrap.py` 注册 + 添加 Profile JSON，
  无需修改 GUI；详细说明见 [`docs/support-packs.md`](docs/support-packs.md)

选项字节适配状态：STM32H7、AT32F455、AT32F435/437、GD32H7 已通过对应开发板
实机只读与同值写入/回读校验，STM32F4 沿用已验证流程并在新架构下完成实机回读对比。
AT32F435/437 的 USD 仅支持 16 位半字编程，硬件自动生成反码字节，Profile 使用
`write_width_bytes: 2`、`write_scope: "option_bytes"` 与 `skip_ff_chunks: true`，
保证原始 USD 字节不变。

AT32F437ZMT7（4 MB）已完成主 Flash 全流程验证：整片读取/备份、扇区擦除/
编程/校验/恢复、`EraseChip` 全片擦除验证，以及 4 MB 全量备份回写恢复（全片
SHA-256 与备份一致、选项字节与 UID 未变）。长时连续编程在 4 MHz SWD 下曾出现
CMSIS-DAP TransferError，1 MHz 分批重连恢复稳定；建议全片烧录使用 ≤1 MHz。

GD32H757ZM（3840 KB）已在 Horco CMSIS-DAP 10 MHz 下完成全流程验证：整片读取/
备份、扇区擦除编程校验恢复、`EraseChip` 全片擦除、960 页全量回写恢复，全片
SHA-256、选项字节和 UID 均与测试前一致。测试中发现 Cortex-M7 固件可能启用
D-Cache/I-Cache 导致 FLM 读取 RAM 缓冲时出现缓存一致性问题，现已由
`FlashProgrammer.prepare()` 在运行算法前清除 SCB->CCR 缓存位修复。

`FlashProgrammer` 已增加自动重连与分块重试：探针断开时自动重连同一 UID 设备，
擦除/编程/校验失败时从失败扇区回滚重放当前扇区页，并把重试信息输出到运行日志。

STM32H743IITx（2048 KB）也已在 Horco DAPLink 10 MHz 下完成全流程验证：整片读取/
备份、128 KB 扇区擦除编程校验恢复、`EraseChip` 全片擦除、2048 页全量回写恢复，
全片 SHA-256、选项字节与 UID 均与测试前一致。

AT32F455CET7（实际 512 KB）也已在 Horco 10 MHz 下完成全流程验证；测试中第二次
扇区擦除遇到 `target lockup`，FlashProgrammer 自动重连重试一次后成功，验证了
自动重连机制的实际效果。整片擦除、512 页全量回写恢复后 SHA-256、选项字节与 UID
均与测试前一致。

STM32F407ZG（1024 KB）也已在 Horco 10 MHz 下完成全流程验证：整片读取/备份、
128 KB 扇区擦除编程校验恢复、`EraseChip` 全片擦除、1024 页全量回写恢复，
SHA-256、选项字节与 UID 均与测试前一致。至此五块开发板主 Flash 验证全部完成。

## 已还原的资产（assets/）

- `chips_db.json` — 芯片数据库：93 个厂商、658 个系列、7031 个型号
- `flm/` — 2323 个 Keil FLM 烧录算法 ELF
- `json/` — 189 个选项字节配置 JSON
- `cn_names.json` — 厂商英文名 → 中文名映射
- `resources_manifest.json` — 资源清单

数据库引用的 2280 个算法名中 2277 个可精确匹配到 FLM 文件
（3 个缺失：`HVC5xxxx_OPT.FLM`、`S32K116_OPT.FLM`、`S32K118_OPT.FLM`）。

## 许可证

EmberDAP 源代码采用 **GNU General Public License v3.0 only（GPL-3.0-only）** 发布。
完整许可证条款见根目录 `LICENSE` 文件。

Copyright (C) 2026 EmberDAP contributors

本程序是自由软件：你可以依据 GNU 通用公共许可证第 3 版的条款重新分发和/或修改它；
本程序按“原样”提供，不附带任何担保。

第三方组件（PySide6 / Qt、pyOCD、libusb、pyusb、hidapi、intelhex、pyelftools、Python 等）
的许可证与源码链接见 `THIRD_PARTY_NOTICES.md`，完整许可证文本见 `licenses/` 目录。
界面内“帮助 → 开源许可”也可以查看。

注意：`assets/` 中从参考软件还原的芯片数据库、FLM 算法和选项字节 JSON 等资源，
其版权与再分发授权不一定适用本项目的 GPL-3.0 许可证；公开再分发前请确认授权或替换数据源。
