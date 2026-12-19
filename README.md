# EmberDAP — 跨平台 CMSIS-DAP 烧录与调试工具（Python + PySide6）

EmberDAP 是面向 Windows + Linux 的通用 CMSIS-DAP 烧录与调试上位机，
支持多文件标签页十六进制查看、Flash 烧录/校验/擦除、选项字节与读保护配置、RTT/JScope 等功能。
芯片数据来自用户导入的标准 **CMSIS-Pack（`.pack`，导入时提取为精简支持包）** 与
**Option Profile**（严格 Schema v2）。

## 下载与发布

- 最新发布包见 [GitHub Releases](https://github.com/phtty/EmberDAP/releases/latest)：
  - Windows：`EmberDAP-<version>-windows-x64.zip`（解压后运行 `EmberDAP/EmberDAP.exe`）
  - Linux：`EmberDAP-<version>-linux-x86_64.tar.gz`
- 当前版本 **1.0.1**；完整更新记录见 [CHANGELOG.md](CHANGELOG.md)。

## 功能概览

- 多文件 HEX / BIN / ELF / AXF 标签页、十六进制 + ASCII 视图、X1/X2/X4 分组、大端模式、基址修改（支持 `0x` 前缀）、编辑/撤销/重做/保存
- ELF/AXF 解析：读取 ARM ELF 的 PT_LOAD 段（物理加载地址 p_paddr / 文件字节），无需输入基地址；跨度过大的 ELF 会按当前芯片 Flash 区域筛选段；编辑后可导出为 HEX/BIN
- CMSIS-DAP v1/v2 探针连接、SWD/JTAG、DPIDR/CPUID/UID 读取、复位/HALT；探针列表可处理 UID 不可用或重复的情况
- FLM 烧录算法解析与执行：扇区擦除、整片擦除、编程、校验、读取、烧录；`FlashProgrammer` 自动清除 SCB->CCR 缓存位并在通信失败时自动重连、回滚重放当前扇区页
- 支持为当前选中芯片加载**自定义 FLM 算法**（适用于 Bootloader + 外部 Flash 地址映射等场景），并可随时恢复 Pack 默认算法
- 基于 Profile 的选项字节读取/编程与读保护解锁：读取来源/解锁序列由选项适配器定义，支持预置 RDP/FAP/SPC 解锁值
- 内置 Profile 库：**413** 个严格 Schema v2 Profile，覆盖 93 个厂商，支持选项字节配置、基础烧录与 UID 读取，按 `厂商/系列/` 存放
- 芯片型号搜索（支持 `x` 通配符，如 `F407ZG` 匹配 `STM32F407xG`）与实时候选列表
- RTT 控制台、JScope 波形、量产多路烧录窗口（多探针 UID 唯一性校验与按行状态）
- 蓝色浅色主题 / 橙黑深色主题，界面字体与控件自适应高 DPI 和小分辨率屏幕
- “设置 → 烧录完成后自动复位”可切换烧录/量产完成后是否复位目标（默认开启，持久化到
  `flash/auto_reset`；设置菜单中该项左侧为与“复位”相同的图标，右侧带可直接勾选的复选框）
- 矢量 DAPLink 风格应用 Logo 与标题栏图标；原徽标作为低对比度背景水印，随主题切换颜色（浅色主题蓝色 / 深色主题橙色）
- 多语言界面（简体中文 / English）：JSON 语言包 + 运行时切换 + 语言文件热加载，支持用户自定义/新增语言
- 精简 CMSIS-Pack 管理：导入 `.pack`（单/多文件或目录）时精简存储器件/算法元数据与被引用的 FLM，支持多选移除、刷新、错误展示与已支持型号统计

## 芯片支持与新增适配

EmberDAP 通过两种数据描述芯片支持：**CMSIS-Pack** 提供器件、内存与 FLM 算法，
**Option Profile**（严格 Schema v2）定义器件匹配、UID/AP 与可选的选项字节能力。
实际可选型号取决于用户导入的官方 CMSIS-Pack 与内置/用户 Profile 的匹配结果。

### 当前支持情况

- **手工精调并经过实机/仿真验证**：STM32F4（8 个系列选项配置）、STM32H7、AT32F435/437、
  AT32F455、GD32H7；支持主 Flash 烧录/读取/校验与选项字节配置。
- **内置 Profile 库**：共 **413** 个 Profile（248 个选项字节、60 个系列基础、93 个厂商基础、
  12 个手工精调），覆盖 93 个厂商；已覆盖常见系列如 STM32F0/F1/F2/F3/F7/G0/G4/L0/L1/L4、
  AT32F40x/F41x/F42x/F49x、GD32F10x/F30x/F4xx/C10x/C11x/F403/F50x 等。
- **基础支持**：匹配到系列/厂商基础 Profile 的器件支持基础烧录、擦除、校验、读取与 UID/AP；
  提供选项字节 Profile 的系列额外支持选项字节读写与保护位守卫。
- **自定义 FLM**：任意已选中芯片均可通过“加载自定义 FLM...”使用自己的 FLM 算法，
  适合 Bootloader 或外部 Flash 地址映射等场景。
- 部分 Profile 使用通用 FLM/内存映射流程，未逐型号实机验证；写入前请对照芯片手册并备份，
  详细限制见 [`profiles/README.md`](profiles/README.md)。

### 新增芯片支持

1. 获取目标芯片的官方 CMSIS-Pack（`.pack`），确认其中包含器件描述与主 Flash FLM
   （需要选项字节时还需确认 `*_OPT.FLM`/`*_USD.FLM` 或寄存器资料）。请勿直接提交厂商
   原始 `.pack` 或不具备分发许可的 FLM 文件。
2. 在 `profiles/<厂商>/<系列>/` 下新建 Profile JSON/JSONC，参考
   [`profiles/_template.jsonc`](profiles/_template.jsonc)、
   [`profiles/README.md`](profiles/README.md) 与
   [`docs/support-packs.md`](docs/support-packs.md)：
   - **仅基础烧录/UID**：最小 Profile 只需填写 `schema_version`、`id`、
     `match`（`vendors`/`families`/`models`）；需要基础 UID/AP 时再填写 `uid`、`ap`，无需 `adapter`；
   - **需要选项字节**：优先使用内置通用适配器 `memory_mapped` 或 `register_sequence`，
     在 Profile 中声明 `option_bytes` 与对应配置段；保护位通过 `guards` 限制危险值；
   - **专用协议**：在 `src/emberdap/support/adapters/` 实现 `OptionByteAdapter` 并在
     `support/bootstrap.py` 注册，或通过插件机制提供。
3. 为新增 Profile/Adapter 补充测试（`tests/test_profile_library.py`、
   `tests/test_support.py` 等），运行现有测试确认严格 Schema v2 校验通过、ID/文件名唯一、
   匹配优先级无冲突。
4. 若进行实机验证，先读取并备份主 Flash 与选项字节，验证 FLM 烧录/擦除/校验、UID 读取与
   选项字节读回/恢复，并记录芯片型号、探针型号、时钟与结果。
5. 提交 PR：从 fork 创建分支，按 [`.github/PULL_REQUEST_TEMPLATE.md`](.github/PULL_REQUEST_TEMPLATE.md)
   填写目标厂商/系列/型号、CMSIS-Pack 名称与版本、支持级别、测试与实机验证摘要及已知限制。

也欢迎社区为各类芯片补充 Profile、通用/专用 Adapter、FLM 兼容性验证与文档，提交 PR 一起
完善 EmberDAP 的芯片支持。

## 工程结构

```text
EmberDAP/
├── LICENSE                     # GPL-3.0-only 全文
├── THIRD_PARTY_NOTICES.md      # 第三方组件与许可说明
├── licenses/                   # 各第三方许可证文本
├── pyproject.toml
├── logo.svg / logo.png / logo.jpg # 矢量 Logo 源 / 透明底 PNG / 白底 JPG
├── assets/
│   ├── branding/               # logo.svg / logo.png / logo-app.png / logo.ico / background.svg（随程序打包）
│   └── lang/                   # 内置语言包 zh-CN.json / en-US.json（随程序打包）
├── src/emberdap/
│   ├── __main__.py             # CLI 入口（仅使用已导入的 CMSIS-Pack / Profile）
│   ├── branding.py             # 软件名称、版本与标题
│   ├── i18n/                   # 语言包解析、回退与热加载服务
│   │   ├── __init__.py         # 对外导出 Translator / tr / LanguagePack 等
│   │   ├── catalog.py          # LanguagePack / LanguageCatalog / 占位符格式化
│   │   └── translator.py       # 运行时翻译服务、文件监听与信号
│   ├── chips.py                # ChipInfo / AlgoProgram / ChipCapabilities 数据模型
│   ├── dap.py                  # CMSIS-DAP 探针访问与自动重连（基于 pyOCD DAPAccess）
│   ├── target.py               # Cortex-M 调试/内存/UID/复位
│   ├── flm.py                  # FLM ELF 解析、校验与扇区展开
│   ├── flash_runner.py         # FLM 烧录算法加载、重试/重连与 Flash 操作
│   ├── firmware.py             # HEX/BIN/ELF/AXF 解析、合并、保存
│   ├── option_bytes.py         # 严格 Schema v2 Profile 模型、校验与组合
│   ├── option_hw.py            # STM32F4 FLASH_OPTCR 选项字节硬件读写与 AP 解锁
│   ├── support/                # 支持包/Profile 注册表、CMSIS-Pack 加载器、通用适配器
│   │   ├── adapters/           # stm32f4 专用适配器 + memory_mapped / register_sequence 通用适配器
│   │   ├── bootstrap.py        # 组合根（loader/adapters/registry/database）
│   │   ├── chip_catalog.py     # PackChipDatabase（查询、能力、Profile/Adapter 解析）
│   │   ├── cmsis_pack.py       # 精简包 / 直接 .pack 加载（SlimPackLoader/CmsisPackLoader）
│   │   ├── pack_store.py       # .pack 提取、精简 manifest + 引用 FLM 存储、已有包迁移
│   │   ├── pack_manager.py     # 支持包目录管理（默认软件根目录 packs/）、导入/移除/迁移与缓存
│   │   ├── paths.py            # 软件根目录 packs/、XDG 用户目录、内置 Profile 与语言包路径解析
│   │   └── registry.py         # 支持包/Profile/Adapter 注册与匹配
│   └── gui/
│       ├── main_window.py      # 主窗口（无 assets 参数，按导入的支持包构建芯片目录）
│       ├── hex_view.py         # 十六进制标签页
│       ├── theme.py            # 浅色/深色主题 QSS 与图标资源
│       ├── icons.py            # 矢量风格图标
│       ├── logo.py             # Logo/应用图标与主题自适应背景水印渲染
│       ├── custom_flm.py       # 自定义 FLM 校验与提示信息辅助
│       ├── platform_policy.py  # 平台相关字体/弹窗/应用身份策略
│       ├── file_dialogs.py     # 文件对话框过滤器与默认后缀辅助
│       ├── resources.py        # README/LICENSE/branding 等随程序资源定位
│       ├── translations.py     # 控件翻译绑定（WidgetTranslations）与语言菜单
│       ├── probe_utils.py      # 探针列表与安全关闭辅助
│       ├── rtt_common.py       # RTT 公共常量/解析辅助
│       ├── license_dialog.py   # 开源许可对话框
│       └── *_dialog.py         # 选项字节、RTT、JScope、量产、支持包对话框
├── profiles/                   # 内置 Profile 库（Schema v2，按厂商/系列分组，413 个）
│   ├── _template.jsonc         # Schema v2 JSONC 模板
│   ├── README.md               # 目录布局、pack 对应关系、模板用法与 Profile 库说明
│   ├── STMicroelectronics/     # STM32F4（8 个）、STM32H7
│   ├── ArteryTek/              # AT32F435_437、AT32F45x
│   ├── GigaDevice/             # GD32H7
│   └── <其他厂商>/<系列>/       # 各厂商/系列的 opt_*/base_* Profile
├── docs/
│   ├── support-packs.md        # 支持包与 Schema v2 Profile 说明
│   └── i18n.md                 # 多语言架构、语言包格式与新增语言指南
├── packs/                      # 默认精简支持包目录（软件根目录；运行时自动创建，不纳入 git）
├── tests/
│   ├── test_core.py            # 核心单元测试（夹具 pack/FLM + canonical Profile + CLI）
│   ├── test_runtime.py         # 运行时核心回归测试（firmware/target/flash/dap/flm）
│   ├── test_support.py         # 支持包/Profile/Adapter 单元测试
│   ├── test_pack_store.py      # 精简 Pack 提取/迁移/移除/版本保护测试
│   ├── test_profile_library.py # 全部内置 Profile 严格加载/匹配/冲突/守卫测试
│   ├── test_i18n.py            # 语言包校验、回退、信号与热重载语义测试
│   ├── test_platform.py        # 平台策略/路径/探针生命周期/打包辅助测试
│   ├── support_fixtures.py     # 隔离 EMBERDAP_HOME/QSettings 与夹具 pack 安装
│   ├── fixtures/
│   │   ├── sample-a.bin / sample-b.bin
│   │   ├── flm/                # 最小真实 FLM（STM32F4xx_1024/512、STM32F40xxx_41xxx_OPT）
│   │   └── packs/              # 最小 CMSIS-Pack 夹具（PDSC + 上述 FLM）
│   ├── gui/                    # 离线 GUI 回归/覆盖测试（run_all.py 批跑器，见 README.md）
│   └── hardware/               # 真实目标板硬件验证脚本（Pack 模式，见 README.md）
├── scripts/
│   ├── build.py                # PyInstaller 打包入口（平台布局/裁剪/校验见 build_kit/）
│   ├── build_kit/              # 平台布局策略、裁剪规则与产物校验（SOLID 拆分）
│   ├── check_i18n.py           # 校验语言包、占位符与源码 key 覆盖
│   └── entry_gui.py            # 打包入口（直接 run_gui()）
├── packaging/
│   ├── 99-emberdap.rules       # Linux udev 规则（CMSIS-DAP 探针权限）
│   ├── io.github.phtty.EmberDAP.desktop # Linux 桌面入口
│   └── emberdap.png            # Linux 图标（256×256）
├── setup.py                    # pip/wheel 安装时收集完整 profiles/assets/docs 数据文件
├── .github/workflows/          # CI（ci.yml）与发布（release.yml）工作流
└── dist/EmberDAP/              # 打包输出（不纳入 git）
```

## 运行

```powershell
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m emberdap gui
```

首次使用请在 GUI 的 **设置 → 芯片支持包(&P)...** 导入官方 CMSIS-Pack；
未导入支持包时可选器件为空并给出提示，芯片目录完全由导入的支持包与 Profile 生成。
源码运行需要 Python 3.11+（见 `pyproject.toml`）。

CLI 示例（与 GUI 共用支持包目录）：

```powershell
.\.venv\Scripts\python.exe -m emberdap stats
.\.venv\Scripts\python.exe -m emberdap info STM32F407ZG
.\.venv\Scripts\python.exe -m emberdap algorithms
.\.venv\Scripts\python.exe -m emberdap flm STM32F4xx_1024.FLM
.\.venv\Scripts\python.exe -m emberdap probes
```

Linux / 其他 POSIX 环境：

```bash
PYTHONPATH=src .venv/bin/python -m emberdap gui
PYTHONPATH=src .venv/bin/python -m emberdap stats
```

`pip install .` 后也可直接使用 `emberdap gui` / `emberdap stats` 命令。

- 默认芯片支持包目录为**软件根目录**下的 `packs/`：源码运行为项目根目录 `packs/`，
  PyInstaller 分发包为 `EmberDAP/packs/`（打包时自动创建），pip/wheel 安装为
  `<prefix>/share/emberdap/packs/`；目录不存在时首次访问会自动创建；若软件根目录不可写
  （如只读系统前缀），回退到用户数据目录下的 `packs/`。可用环境变量 `EMBERDAP_PACKS`
  指定其他支持包目录。
- 其他用户数据（`profiles/`、`cache/`、`plugins/`、`lang/`）默认位于
  `%LOCALAPPDATA%\EmberDAP`（Linux 为 `$XDG_CONFIG_HOME/emberdap`，未设置时
  `~/.config/emberdap`），可用 `EMBERDAP_HOME` 覆盖；设置 `EMBERDAP_HOME` 时支持包目录
  也回退到 `<EMBERDAP_HOME>/packs`（测试/隔离用）。
- Linux 下界面设置保存在同一用户目录的 `settings.ini`；Windows 保持 `QSettings` 注册表路径不变。
- `EMBERDAP_PROFILES` 可指定最高优先级的内置 Profile 扫描目录（覆盖内置 Profile）；
  用户 `profiles/` 始终最后扫描，同 `id` 覆盖内置定义。
- 未导入任何 `.pack` 时，CLI 的数据库类命令会输出明确提示（随语言设置）并返回非零，而不是抛出 traceback。

### 自定义 FLM 算法

当芯片只有 Bootloader、应用代码映射到外部 Flash 等需要自定义 FLM 时：

1. 在左侧选择目标芯片（Pack 只用于提供器件/RAM 信息；自定义 FLM 可拥有与 Pack 不同的
   `DevAddr`，例如外部 QSPI 映射地址 `0x90000000`）。
2. 点击“烧录算法”区的 **加载自定义 FLM...**，选择 `.flm`/`.FLM` 文件。
3. 工具会解析 FLM、校验必需符号与芯片 RAM 布局（RAM base/size 取当前芯片），刷新 Flash
   映射/扇区表；之后擦除、编程、校验与读取 Flash 均使用该自定义算法。
4. 点击 **恢复默认算法** 或选择列表中的 Pack 算法即可恢复；切换芯片会自动清除自定义算法。
   自定义 FLM 仅在当前会话内生效，不改写 CMSIS-Pack。

### CMSIS-Pack 精简导入与存储

导入 `.pack` 时只保留应用真正使用的资源，**不再原样复制或保存原始 `.pack`**：

- 保留：PDSC 中的器件目录/内存信息/算法引用，整理为 `manifest.json`；以及被这些设备算法
  引用的主 Flash FLM、选项字节 FLM（`*_OPT.FLM`/`*_USD.FLM`），存放在 `flm/`。
- 丢弃：原始 `.pack`、未被任何设备引用的 FLM、SVD、设备头文件/SDK、示例、文档和其他资源。
- 存储位置：`<支持包目录>/<pack_id>/manifest.json` + `flm/*.FLM`（默认 `<软件根目录>/packs`）；同一厂商+包名
  重新导入时原子替换，仅保留较新版本。
- 导入入口：**设置 → 芯片支持包(&P)...** 中通过“导入支持包(.pack)...”临时选择文件，
  或通过“导入目录...”临时选择目录并批量导入其中所有 `.pack`；原始 `.pack` 不会被复制到
  软件目录，也不需要应用继续管理，用户可自行处理。界面中的“打开支持包目录”打开已导入
  精简支持包所在的默认目录（源码/分发包的根目录 `packs/`）；删除支持包请使用界面中的
  “移除选中”，而不是手动改目录结构。
- 兼容旧版用法：直接放在 `<支持包目录>` 中的 `.pack` 会在首次访问时自动整理为精简目录
  （校验成功后删除原 `.pack`；失败则保留原包并记录错误；源版本不高于现有版本时不会覆盖已有更新版本）。
- 实测本机 106 个支持包（约 226 MiB）精简后约 7.8 MiB（约为原体积 3.3%）。

## 多语言与语言包

- GUI 在 **设置 → 语言** 中即时切换 **简体中文 / English**，无需重启；选择保存在 `ui/language`。
- 界面文案来自 UTF-8 JSON 语言包：内置 `assets/lang/*.json`，用户语言目录为
  `<用户数据目录>/lang/`；同一 `locale` 的用户文件按 key 合并覆盖内置文案。
- 语言文件支持热加载：修改当前语言包或向用户语言目录新增 `<locale>.json` 后，已打开界面的
  文案与语言菜单自动刷新；JSON 损坏时保留旧文案并记录错误，不会破坏界面。
- 新增语言只需提供 `<locale>.json`（`meta.locale` / `meta.name` / `strings`），无需修改代码；
  缺省 key 自动回退到 `zh-CN`。`EMBERDAP_LANG` 设置启动/CLI 语言，`EMBERDAP_LANG_DIR`
  可额外指定语言包目录；GUI 未保存语言且未设置 `EMBERDAP_LANG` 时按系统区域
  （`LC_ALL`/`LC_MESSAGES`/`LANG` 或 Qt 系统语言）选择，找不到匹配语言包时回退 `zh-CN`；
  CLI 未设置 `EMBERDAP_LANG` 时保持 `zh-CN`。
- 架构、语言包格式、占位符约定与贡献指南见 [`docs/i18n.md`](docs/i18n.md)；可用
  `.venv/bin/python scripts/check_i18n.py`（Windows 为 `.\.venv\Scripts\python.exe`）
  校验语言包与源码 key 覆盖。

## 测试

设置干净的测试环境（不依赖 `PYTHONPATH`、强制 UTF-8 输出）：

```powershell
$env:PYTHONPATH = ''
$env:PYTHONIOENCODING = 'utf-8'
```

核心 / 运行时 / 支持包 / 精简 Pack / Profile 库 / 平台单元测试：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
```

Linux：

```bash
PYTHONPATH='' PYTHONIOENCODING=utf-8 .venv/bin/python -m unittest discover -s tests -p 'test_*.py'
```

GUI 离线回归测试（全部脚本位于 `tests/gui/`，推荐用批量运行器）：

```powershell
.\.venv\Scripts\python.exe tests\gui\run_all.py
```

Linux 无显示环境（`offscreen` 已支持全部脚本）或 Xvfb + XCB：

```bash
.venv/bin/python tests/gui/run_all.py --platform offscreen
xvfb-run -a -s "-screen 0 1920x1080x24" .venv/bin/python tests/gui/run_all.py --platform xcb
```

测试夹具完全离线且确定：

- `tests/fixtures/flm/` 提供 3 个小体积真实 STM32F4 FLM（主算法 1024 KB / 512 KB 与 OPT FLM）；
- `tests/fixtures/packs/STMicroelectronics.EmberTestSTM32F4_DFP.1.0.0.pack` 是由
  PDSC 与上述 FLM 组成的最小 CMSIS-Pack，包含 `STM32F407xG`、`STM32F407ZG` 与
  多算法设备 `STM32F407MULTI`，可匹配内置 STM32F4 Profile 与 `stm32f4` 适配器；
- `tests/support_fixtures.py::fixture_home()` 为每个测试创建临时 `EMBERDAP_HOME`、
  固定 `EMBERDAP_LANG=zh-CN`、隔离 `XDG_CONFIG_HOME`、复制夹具 pack 并把
  `QSettings` 重定向到临时 INI，异常安全恢复环境变量并清理目录，
  不写入真实用户目录或系统注册表；
- GUI 截图按需写入 `build/ui-evidence/`（导入测试模块不创建目录），使用控件/窗口 `grab()`
  而不是整屏抓取；具体脚本清单见 [`tests/gui/README.md`](tests/gui/README.md)。

硬件脚本位于 `tests/hardware/`，均为 Pack 模式且默认将证据写入 `build/hw-evidence/`，
不依赖任何开发机绝对路径；使用说明见 [`tests/hardware/README.md`](tests/hardware/README.md)。

CI 工作流 [`.github/workflows/ci.yml`](.github/workflows/ci.yml) 在 push `main` / PR 时
运行 `scripts/check_i18n.py`、单元测试、offscreen GUI 测试、打包及产物校验，
并在 Ubuntu 24.04 上执行 `udevadm verify` 校验 udev 规则。

## 打包

```powershell
.\.venv\Scripts\python.exe scripts\build.py
```

打包前需在虚拟环境中安装 PyInstaller（`pip install pyinstaller`）。

Linux：

```bash
.venv/bin/python scripts/build.py
.venv/bin/python scripts/build.py --verify-only   # 只校验已有 dist/EmberDAP
```

输出目录 `dist/EmberDAP/`（Windows 为 `dist\EmberDAP\EmberDAP.exe`，Linux 为
`dist/EmberDAP/EmberDAP`），并会自动复制 `LICENSE`、`THIRD_PARTY_NOTICES.md`、
`README.md`、`licenses/`；Linux 额外复制 `packaging/`（udev 规则、桌面入口与图标）。

- 仅打包 `assets/branding`（Logo 与背景水印）、`assets/lang`（内置语言包）与 `profiles/`（内置 Schema v2
  Profile 与选项字节定义 JSON）；不携带厂商 CMSIS-Pack、原始 FLM 库或旧版芯片数据库，包体显著减小。
- 保留 PySide6 `QtSvg` 库以渲染背景水印矢量图（`gui/logo.py`），Windows 构建使用
  `--icon assets/branding/logo.ico`。
- 当前打包方式为 onedir；`scripts/build_kit/` 按平台布局裁剪未使用的 Qt 模块/翻译/插件、
  pyOCD SVD 数据等。PyInstaller 原始布局为 `_internal/PySide6/Qt/{lib,plugins,translations}`，
  构建后保留 XCB/Wayland/offscreen 平台插件与输入法插件（`platforminputcontexts`，但裁掉
  virtualkeyboard 插件），裁剪整个 `translations` 目录、`QtQuick/Qml/Pdf/Network/VirtualKeyboard`、
  `platformthemes/libqgtk3.so` 及其独占的 GTK/系统 ICU 依赖（通过 ELF `DT_NEEDED` 可达性清理），
  并校验必需资源、源/包内 Profile 数量一致与禁用残留。
- 分发时需整体打包该目录（不能只复制可执行文件）；Linux 构建产物约 170 MB。
- GitHub Actions 工作流 [`.github/workflows/release.yml`](.github/workflows/release.yml)
  会在推送 `v*` tag 时自动运行单元测试与 `check_i18n.py`（Windows + Linux）、Linux GUI 测试
  （offscreen）、构建 Windows zip 与 Linux tar.gz、校验构建产物、在 Ubuntu 24.04 上执行
  `udevadm verify` 校验 `packaging/99-emberdap.rules`、对冻结产物做 offscreen 与 Xvfb/XCB
  启动冒烟、生成 SHA-256 校验文件并发布到 GitHub Release；也可在 Actions 页面手动运行 `Build and Release`
  （填写 `release_tag` 可手动发布 Release，留空则仅上传 Actions 产物）。
- `pip install .` / wheel 安装通过 `setup.py` 的 `ShareDataCollector` 携带全部 **413** 个
  正式 Profile（保留 `厂商/系列/` 目录布局）、branding、lang、README/LICENSE/notices、
  `licenses/` 与 `packaging/`，安装到 `<prefix>/share/emberdap/`。

## Linux 支持

### 运行依赖

官方 Linux 产物在 GitHub Actions 的 Ubuntu 22.04（glibc 2.35）环境构建，适合 Ubuntu 22.04+、
Debian 12+、Fedora 及 Arch 等较新发行版（源码运行不受此限制）。冻结包已自带 bundled
libusb 与 hidapi 动态库；系统仍需安装 Qt 的图形/平台运行库（X11 与 Wayland 二选一或都装）：

```bash
# Debian / Ubuntu
sudo apt-get install -y libegl1 libgl1 libxkbcommon0 libxkbcommon-x11-0 \
  libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 \
  libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 \
  libwayland-client0 libwayland-cursor0 libwayland-egl1 libusb-1.0-0
# 中文字体（推荐，缺失时界面中文可能显示为方框）
sudo apt-get install -y fonts-noto-cjk
```

### udev 权限（必需）

CMSIS-DAP v1/v2 探针通过 `/dev/bus/usb/*` 与 `/dev/hidraw*` 访问。仓库与发布包的
`packaging/99-emberdap.rules` 覆盖 pyOCD 已知 CMSIS-DAP 设备、Horco 测试探针等，
通过 `TAG+="uaccess"` 给当前本地桌面会话授予访问 ACL：

```bash
# 源码仓库：packaging/99-emberdap.rules；发布包：EmberDAP/packaging/99-emberdap.rules
sudo install -m 0644 packaging/99-emberdap.rules /etc/udev/rules.d/99-emberdap.rules
sudo udevadm control --reload-rules && sudo udevadm trigger --action=add
# 重新插拔探针后检查权限（应包含当前用户 ACL）
ls -l /dev/bus/usb/*/*
```

无 systemd-logind 或 SSH 等非本地会话下 `uaccess` 不生效，可自行创建专用组并把 `GROUP=`
加入本地规则（或按发行版习惯使用 `plugdev` 组，`MODE="0660"`）。探针被其他进程占用或
权限不足时，先确认 `lsusb` 能看到设备；源码或 CLI 安装环境可用
`.venv/bin/python -m emberdap probes` / `emberdap probes` 枚举探针（PyInstaller 发布包请用 GUI 查看探针列表）。

### 桌面集成

`packaging/io.github.phtty.EmberDAP.desktop` 与 `packaging/emberdap.png` 提供桌面入口和图标
（应用启动时设置 `desktopFileName=io.github.phtty.EmberDAP`、`applicationName=EmberDAP`）：

```bash
install -Dm0644 packaging/emberdap.png ~/.local/share/icons/hicolor/256x256/apps/emberdap.png
install -Dm0644 packaging/io.github.phtty.EmberDAP.desktop \
  ~/.local/share/applications/io.github.phtty.EmberDAP.desktop
# 使用 PyInstaller 解压包时把 Exec 改为 EmberDAP 可执行文件的绝对路径
```

### 已知行为说明

- 搜索候选弹窗在 Linux（Wayland/XCB/offscreen）下使用 `Qt.Popup`（避免 Qt 的 `Qt.Tool` 激活并抢走
  搜索框焦点）；Windows/macOS 保持原有工具窗口行为。
- Linux 下字体按 `Noto Sans CJK SC` / `Noto Sans SC` / `Source Han Sans SC` /
  `WenQuanYi Micro Hei` / `Droid Sans Fallback` / `Microsoft YaHei UI` / `DejaVu Sans` 回退选择；
  若缺少 CJK 字体请安装 `fonts-noto-cjk`。
- X11（XCB）下的 fcitx5/IBus 输入法使用 PySide6 自带的平台输入法插件
  （`platforminputcontexts` 已随包保留，仅裁掉 virtualkeyboard 插件）；Wayland 会话使用 QtWayland 的 text-input。
- Wayland 不允许客户端自行移动顶层窗口，主窗口位置交给合成器；搜索候选弹窗按搜索框下方全局坐标
  所在屏幕的可用区域校正边界，找不到对应屏幕时回退主屏。
- Linux 文件对话框按大小写敏感过滤：内置过滤器同时列出大小写扩展名；保存时按所选过滤器自动
  补默认后缀（`gui/file_dialogs.py`）。
- PyInstaller 在 Linux 下忽略 `--windowed`，产物为普通 ELF 可执行文件（不影响 GUI 使用）。

Windows 下 CMSIS-DAP v2 探针需要 WinUSB 驱动（DAPLink/官方工具通常已安装）。

## Logo 与品牌素材

- 根目录 `logo.svg` 为矢量 Logo 源文件，`logo.png` 为透明底 PNG，`logo.jpg` 为白底 JPG 预览（GPL-3.0-only）。
- `assets/branding/` 包含运行时使用的 `logo.svg`（矢量源）、`logo.png`（透明底 Logo）、`logo-app.png`
  （圆角浅色底板应用图标）、`logo.ico`（Windows 可执行文件图标）与 `background.svg`
  （原徽标，用作主窗口低对比度背景水印）；`src/emberdap/gui/logo.py` 生成多分辨率
  `QPixmap`/`QIcon`，并按主题为背景水印着色（浅色主题蓝色、深色主题橙色），用于窗口图标、
  标题栏 Logo、许可对话框与主窗口背景。

## 芯片支持包与选项字节（Schema v2）

EmberDAP 使用标准 **CMSIS-Pack（`.pack`）** 提供器件/内存/FLM，并通过侧载
**Option Profile（Schema v2，JSON/JSONC）** 与 **OptionByteAdapter** 扩展选项字节能力：

- 当前 Profile 库：**413** 个（12 个手工精调 + 248 个选项字节 + 60 个系列基础 + 93 个厂商基础），覆盖 93 个厂商；
  手工实机/仿真验证的型号包括 STM32F407、STM32H743、AT32F437、AT32F455、GD32H757 等。
- 分层能力：Pack 提供器件/内存/FLM；Profile 负责匹配范围、UID/AP 与可选选项字节字段；
  Adapter 负责选项字节硬件读写。新增芯片族做基础烧录时只需导入官方 `.pack` +
  添加匹配 Profile（无需写 Adapter 代码）；选项字节功能再按需提供 Adapter。
- Schema v2 为**唯一严格格式**：不存在字段别名或隐式兼容，非法字段、错误类型或
  不一致的适配器配置会在加载时报 `ProfileError` 并记录到 `registry.errors`。
  规范键包括 `schema_version: 2`、`id`、`packs`、`adapter`、`match`
  （`vendors`/`families`/`models`）、`uid`（`address`/`length_bytes`）、`ap`、
  `address`、`option_bytes`（`description`/`width_bits`/`offset`/`stores_complement`/
  `reserved`/`fields`）、字段（`type`: `enum`/`bool`/`integer`、`bit_range`、`default`、
  `description`、`choices`）、`memory_mapped` 与 `register_sequence`。
- 内置 Adapter 仅三个：`stm32f4`（STM32F4 FLASH_OPTCR 专用）、`memory_mapped`
  与 `register_sequence`（声明式通用适配器，支持安全表达式、变量、条件、循环与安全守卫）。
  STM32H7、AT32F435/437、AT32F455、GD32H7 全部由 Profile 驱动通用适配器。
- 所有 Profile 必须有唯一 `id`，`chip.obconfig` 保存 Profile `id`，
  `db.obconfig_path(id)` 解析路径；内置 Profile 位于 `profiles/<厂商>/<系列>/`，
  用户 Profile 位于用户数据目录 `profiles/`，同 `id` 覆盖内置定义。
- 入口：**设置 → 芯片支持包(&P)...**，支持一次导入一个或多个 `.pack`、通过“导入目录...”批量导入
  与多选移除；
  支持包保存在软件根目录 `packs/`（源码项目根目录、分发包 `EmberDAP/packs`、pip 安装
  `<prefix>/share/emberdap/packs`；`EMBERDAP_PACKS` 可覆盖，设置 `EMBERDAP_HOME` 时为
  `<EMBERDAP_HOME>/packs`），
  每个包为精简目录（`manifest.json` + `flm/`）而非原始 `.pack`。
- 未导入支持包时可选器件为空并提示导入支持包，芯片目录完全由导入的支持包与 Profile 生成；
  支持包只提供芯片厂商官方器件/内存/FLM，仓库不携带厂商 Pack；SVD/SDK/文档等不读取不保存。
- Profile 库共 413 个：12 个手工精调 + 248 个选项字节 + 60 个系列基础 UID + 93 个厂商基础。
  部分 Profile 使用通用 FLM/内存映射流程，尚未逐型号实机验证；使用前请核对芯片手册并做好
  备份，目录与匹配规则见 [`profiles/README.md`](profiles/README.md)。
- 社区 Adapter 可通过用户目录 `plugins/` 插件（`register(container)`）或
  `emberdap.adapters` entry point 注入；`SupportRegistry` 也提供
  `register_adapter()` / `register_profile()` 运行时扩展入口。
- 详细架构、模板与步骤语义见 [`docs/support-packs.md`](docs/support-packs.md) 与
  [`profiles/README.md`](profiles/README.md)。

`FlashProgrammer` 已实现自动重连与分块重试：探针断开时自动重连同一 UID 设备，
擦除/编程/校验失败时从失败扇区回滚重放当前扇区页，并把重试信息输出到运行日志；
运行 FLM 前会清除 SCB->CCR 缓存位，避免 Cortex-M7 缓存一致性导致 RAM 缓冲读取错误。

硬件验证覆盖五块开发板的主 Flash 全流程（整片读取/备份、扇区擦除编程校验恢复、
`EraseChip` 全片擦除、全量回写恢复，SHA-256 与选项字节/UID 一致）：
AT32F437ZMT7（4 MB，4 MHz 下长时连续编程建议 ≤1 MHz 或启用自动重连恢复）、
GD32H757ZM（3840 KB）、STM32H743IITx（2048 KB）、AT32F455CET7（实际 512 KB）与
STM32F407ZG（1024 KB）。AT32F435/437 的 USD 使用 `write_width_bytes: 2`、
`write_scope: "option_bytes"` 与 `skip_ff_chunks: true`，由硬件自动生成反码字节。
STM32F407ZG 还在 Linux 上完成了 RDP Level 0 → Level 1 → Level 0 往返验证
（保护态读取被阻断、解锁触发整片擦除）、Keil.STM32F4xx_DFP 3.1.1 包导入与固件恢复校验。

## 许可证

EmberDAP 源代码与项目自有素材（含 Logo）采用 **GNU General Public License v3.0 only
（GPL-3.0-only）** 发布。完整许可证条款见根目录 `LICENSE` 文件。

Copyright (C) 2026 EmberDAP contributors

本程序是自由软件：你可以依据 GNU 通用公共许可证第 3 版的条款重新分发和/或修改它；
本程序按“原样”提供，不附带任何担保。

第三方组件（PySide6 / Qt、pyOCD、libusb、pyusb、hidapi、intelhex、pyelftools、Python 等）
的许可证与源码链接见 `THIRD_PARTY_NOTICES.md`，完整许可证文本见 `licenses/` 目录。
界面内“帮助 → 开源许可”也可以查看。厂商 CMSIS-Pack 与 FLM 由用户自行从官方渠道获取，
其版权与许可归各芯片厂商所有，不在本仓库分发范围内。
