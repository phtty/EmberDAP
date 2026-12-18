# EmberDAP — 跨平台 CMSIS-DAP 烧录与调试工具（Python + PySide6）

EmberDAP 是面向 Windows + Linux 的通用 CMSIS-DAP 烧录与调试上位机，
支持多文件标签页十六进制查看、Flash 烧录/校验/擦除、选项字节与读保护配置、RTT/JScope 等功能。
芯片数据来自用户导入的标准 **CMSIS-Pack（`.pack`，导入时提取为精简支持包）** 与
**Option Profile**（严格 Schema v2）。

## 下载与发布

- 最新发布包见 [GitHub Releases](https://github.com/phtty/EmberDAP/releases/latest)：
  - Windows：`EmberDAP-<version>-windows-x64.zip`（解压后运行 `EmberDAP/EmberDAP.exe`）
  - Linux：`EmberDAP-<version>-linux-x86_64.tar.gz`
- 当前版本 **1.0.0**；完整更新记录见 [CHANGELOG.md](CHANGELOG.md)。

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
- “设置 → 烧录完成后自动复位”可切换烧录/量产完成后是否复位目标（默认开启，持久化到 `flash/auto_reset`）
- 手绘风格应用 Logo 与标题栏图标；原徽标作为低对比度背景水印，随主题切换颜色（浅色主题蓝色 / 深色主题橙色）
- 多语言界面（简体中文 / English）：JSON 语言包 + 运行时切换 + 语言文件热加载，支持用户自定义/新增语言
- 精简 CMSIS-Pack 管理：导入 `.pack`（单文件/目录）时精简存储器件/算法元数据与被引用的 FLM，支持多选移除、刷新、错误展示与已支持型号统计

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
     `match`（`vendors`/`families`/`models`）、`uid`、`ap`，无需 `adapter`；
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
├── logo.jpg / logo.png         # 原始手绘 Logo 素材 / 透明底 Logo
├── assets/
│   ├── branding/               # logo.png / logo-app.png / logo.ico / background.svg（随程序打包）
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
│   │   ├── pack_manager.py     # 用户支持包目录管理、导入/移除/迁移与数据库缓存
│   │   ├── paths.py            # 用户目录/内置 Profile 与语言包路径解析
│   │   └── registry.py         # 支持包/Profile/Adapter 注册与匹配
│   └── gui/
│       ├── main_window.py      # 主窗口（无 assets 参数，按用户支持包构建芯片目录）
│       ├── hex_view.py         # 十六进制标签页
│       ├── theme.py            # 浅色/深色主题 QSS 与图标资源
│       ├── icons.py            # 矢量风格图标
│       ├── logo.py             # Logo/应用图标与主题自适应背景水印渲染
│       ├── custom_flm.py       # 自定义 FLM 校验与提示信息辅助
│       ├── resources.py        # README/LICENSE/profiles 等随程序资源定位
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
├── packs/                      # 官方 CMSIS-Pack 支持包（仅本地下载测试，不纳入 git）
├── tests/
│   ├── test_core.py            # 核心单元测试（夹具 pack/FLM + canonical Profile + CLI）
│   ├── test_runtime.py         # 运行时核心回归测试（firmware/target/flash/dap/flm）
│   ├── test_support.py         # 支持包/Profile/Adapter 单元测试
│   ├── test_pack_store.py      # 精简 Pack 提取/迁移/移除/版本保护测试
│   ├── test_profile_library.py # 全部内置 Profile 严格加载/匹配/冲突/守卫测试
│   ├── test_i18n.py            # 语言包校验、回退、信号与热重载语义测试
│   ├── support_fixtures.py     # 隔离 EMBERDAP_HOME/QSettings 与夹具 pack 安装
│   ├── fixtures/
│   │   ├── sample-a.bin / sample-b.bin
│   │   ├── flm/                # 最小真实 FLM（STM32F4xx_1024/512、STM32F40xxx_41xxx_OPT）
│   │   └── packs/              # 最小 CMSIS-Pack 夹具（PDSC + 上述 FLM）
│   ├── gui/                    # 离线 GUI 回归/覆盖测试（含 test_i18n_ui.py、test_custom_flm.py，见 README.md）
│   └── hardware/               # 真实目标板硬件验证脚本（Pack 模式，见 README.md）
├── scripts/
│   ├── build.py                # PyInstaller 打包脚本（打包 branding + lang + profiles）
│   ├── check_i18n.py           # 校验语言包、占位符与源码 key 覆盖
│   └── entry_gui.py            # 打包入口（直接 run_gui()）
├── packaging/99-emberdap.rules # Linux udev 规则
└── dist/EmberDAP/              # 打包输出（不纳入 git）
```

## 运行

```powershell
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m emberdap gui
```

首次使用请在 GUI 的 **设置 → 芯片支持包(&P)...** 导入官方 CMSIS-Pack；
未导入支持包时可选器件为空并给出提示，芯片目录完全由导入的支持包与 Profile 生成。

CLI 示例（与 GUI 共用用户支持包目录）：

```powershell
.\.venv\Scripts\python.exe -m emberdap stats
.\.venv\Scripts\python.exe -m emberdap info STM32F407ZG
.\.venv\Scripts\python.exe -m emberdap algorithms
.\.venv\Scripts\python.exe -m emberdap flm STM32F4xx_1024.FLM
.\.venv\Scripts\python.exe -m emberdap probes
```

- 用户数据目录默认是 `%LOCALAPPDATA%\EmberDAP`（Linux 为 `~/.config/emberdap`），
  可用环境变量 `EMBERDAP_HOME` 覆盖（其中包含 `packs/`、`profiles/`、`cache/`、`plugins/`、`lang/`）。
- `EMBERDAP_PROFILES` 可覆盖内置 Profile 目录；用户 `profiles/` 始终最后扫描，同 `id` 覆盖内置定义。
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
- 存储位置：`<用户数据目录>/packs/<pack_id>/manifest.json` + `flm/*.FLM`；同一厂商+包名
  重新导入时原子替换，仅保留较新版本。
- 直接放置在 `packs/` 目录中的 `.pack` 会自动整理为精简目录（校验成功后删除原 `.pack`；失败则
  保留原包并记录错误；源版本不高于现有版本时不会覆盖已有更新版本）。
- 实测本机 106 个支持包（约 226 MiB）精简后约 7.8 MiB（约为原体积 3.3%）。

## 多语言与语言包

- GUI 在 **设置 → 语言** 中即时切换 **简体中文 / English**，无需重启；选择保存在 `ui/language`。
- 界面文案来自 UTF-8 JSON 语言包：内置 `assets/lang/*.json`，用户语言目录为
  `<用户数据目录>/lang/`；同一 `locale` 的用户文件按 key 合并覆盖内置文案。
- 语言文件支持热加载：修改当前语言包或向用户语言目录新增 `<locale>.json` 后，已打开界面的
  文案与语言菜单自动刷新；JSON 损坏时保留旧文案并记录错误，不会破坏界面。
- 新增语言只需提供 `<locale>.json`（`meta.locale` / `meta.name` / `strings`），无需修改代码；
  缺省 key 自动回退到 `zh-CN`。`EMBERDAP_LANG` 设置启动/CLI 语言，`EMBERDAP_LANG_DIR`
  可额外指定语言包目录。
- 架构、语言包格式、占位符约定与贡献指南见 [`docs/i18n.md`](docs/i18n.md)；可用
  `.\.venv\Scripts\python.exe scripts\check_i18n.py` 校验语言包与源码 key 覆盖。

## 测试

设置干净的测试环境（不依赖 `PYTHONPATH`、强制 UTF-8 输出）：

```powershell
$env:PYTHONPATH = ''
$env:PYTHONIOENCODING = 'utf-8'
```

核心 / 运行时 / 支持包 / 精简 Pack / Profile 库单元测试：

```powershell
.\.venv\Scripts\python.exe tests\test_core.py
.\.venv\Scripts\python.exe tests\test_runtime.py
.\.venv\Scripts\python.exe tests\test_support.py
.\.venv\Scripts\python.exe tests\test_pack_store.py
.\.venv\Scripts\python.exe tests\test_profile_library.py
.\.venv\Scripts\python.exe tests\test_i18n.py
# 或
.\.venv\Scripts\python.exe -m unittest tests.test_core -v
```

GUI 离线回归测试（全部脚本位于 `tests/gui/`，均可直接运行）：

```powershell
.\.venv\Scripts\python.exe tests\gui\test_all_controls.py
.\.venv\Scripts\python.exe tests\gui\test_search_typing.py
.\.venv\Scripts\python.exe tests\gui\test_hex_tabs.py
.\.venv\Scripts\python.exe tests\gui\test_combined_ui.py
.\.venv\Scripts\python.exe tests\gui\test_table_separators.py
.\.venv\Scripts\python.exe tests\gui\test_support_packs_ui.py
.\.venv\Scripts\python.exe tests\gui\test_custom_flm.py
.\.venv\Scripts\python.exe tests\gui\test_i18n_ui.py
```

测试夹具完全离线且确定：

- `tests/fixtures/flm/` 提供 3 个小体积真实 STM32F4 FLM（主算法 1024 KB / 512 KB 与 OPT FLM）；
- `tests/fixtures/packs/STMicroelectronics.EmberTestSTM32F4_DFP.1.0.0.pack` 是由
  PDSC 与上述 FLM 组成的最小 CMSIS-Pack，包含 `STM32F407xG`、`STM32F407ZG` 与
  多算法设备 `STM32F407MULTI`，可匹配内置 STM32F4 Profile 与 `stm32f4` 适配器；
- `tests/support_fixtures.py::fixture_home()` 为每个测试创建临时 `EMBERDAP_HOME`、
  复制夹具 pack 并把 `QSettings` 重定向到临时 INI，异常安全恢复环境变量并清理目录，
  不写入真实用户目录或系统注册表；
- GUI 截图按需写入 `build/ui-evidence/`（导入测试模块不创建目录），使用控件/窗口 `grab()`
  而不是整屏抓取；具体脚本清单见 [`tests/gui/README.md`](tests/gui/README.md)。

硬件脚本位于 `tests/hardware/`，均为 Pack 模式且默认将证据写入 `build/hw-evidence/`，
不依赖任何开发机绝对路径；使用说明见 [`tests/hardware/README.md`](tests/hardware/README.md)。

## 打包

```powershell
.\.venv\Scripts\python.exe scripts\build.py
```

输出目录 `dist\EmberDAP\`（Windows 为 `EmberDAP.exe`），并会自动复制 `LICENSE`、
`THIRD_PARTY_NOTICES.md`、`README.md` 与 `licenses/` 到可执行文件旁。

- 仅打包 `assets/branding`（Logo 与背景水印）、`assets/lang`（内置语言包）与 `profiles/`，不携带芯片数据库、
  FLM 库或选项字节 JSON 资产，包体显著减小。
- 保留 PySide6 `QtSvg` 库以渲染背景水印矢量图（`gui/logo.py`），Windows 构建使用
  `--icon assets/branding/logo.ico`。
- 当前打包方式为 onedir，打包脚本会自动裁剪未使用的 Qt 模块/翻译、pyOCD SVD 数据等；
  分发时需整体打包该目录（不能只复制 exe）。
- GitHub Actions 工作流 [`.github/workflows/release.yml`](.github/workflows/release.yml)
  会在推送 `v*` tag 时自动运行单元测试、构建 Windows zip 与 Linux tar.gz、生成 SHA-256
  校验文件并发布到 GitHub Release；也可在 Actions 页面手动运行 `Build and Release`
  （填写 `release_tag` 可手动发布 Release，留空则仅上传 Actions 产物）。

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

## Logo 与品牌素材

- 根目录 `logo.jpg` 为项目原始手绘 Logo 素材，`logo.png` 为去除白底的透明 Logo（GPL-3.0-only）。
- `assets/branding/` 包含运行时使用的 `logo.png`（透明底 Logo）、`logo-app.png`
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
- 入口：**设置 → 芯片支持包(&P)...**，支持导入单个 `.pack`、导入目录与多选移除；
  支持包保存在 `%LOCALAPPDATA%\EmberDAP\packs`（Linux 为 `~/.config/emberdap/packs`），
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
