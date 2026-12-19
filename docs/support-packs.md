# 芯片支持包与选项字节适配架构

## 目标

EmberDAP 从标准 **CMSIS-Pack（`.pack`）** 提取厂商/系列/型号、内存映射与 FLM
算法（只保留精简元数据与被引用 FLM，不保存原始 `.pack`）；用
**侧载 Option Profile（`profiles/**/*.json` / `.jsonc`，Schema v2）**
描述 CMSIS-Pack 标准未包含的选项字节字段、存储布局、UID 地址和 AP 索引；再由可注入的
**OptionByteAdapter** 完成各芯片家族特有的选项字节读写。

手工精调并完成实机/仿真验证的芯片系列：

| 厂商 | 系列 | Option Profile | 对应 CMSIS-Pack | Adapter |
|---|---|---|---|---|
| STMicroelectronics | STM32F4 | `profiles/STMicroelectronics/STM32F4/*.json`（8 个） | `Keil.STM32F4xx_DFP` | `stm32f4` |
| STMicroelectronics | STM32H7 | `profiles/STMicroelectronics/STM32H7/stm32h7_opt.json` | `Keil.STM32H7xx_DFP` | `register_sequence` |
| ArteryTek | AT32F435 / AT32F437 | `profiles/ArteryTek/AT32F435_437/at32f437_usd.json` | `ArteryTek.AT32F435_437_DFP` | `memory_mapped` |
| ArteryTek | AT32F455 | `profiles/ArteryTek/AT32F45x/at32f455_usd.json` | `ArteryTek.AT32F45x_DFP` | `memory_mapped` |
| GigaDevice | GD32H7 | `profiles/GigaDevice/GD32H7/gd32h7_opt.json` | `GigaDevice.GD32H7xx_DFP`、`GigaDevice.GD32H73x_75x_DFP`、`GigaDevice.GD32H75E_DFP`、`GigaDevice.GD32H77x_78x_DFP` | `register_sequence` |

此外内置 Profile 库共包含 413 个 Profile（12 个手工精调 Profile，均含
`option_bytes`；248 个自动生成的选项字节 Profile；60 个系列基础 Profile；
93 个厂商基础 Profile），覆盖 93 个厂商的器件准入与大量选项字节布局；
部分 Profile 尚未逐型号实机验证，
详见 [`profiles/README.md`](../profiles/README.md)。设备匹配到 Profile 后才会进入可选
芯片列表，选项字节能力进一步取决于匹配的 Adapter。

## 分层能力模型

| 层 | 来源 | 提供能力 |
|---|---|---|
| CMSIS-Pack（必须） | 厂商 `.pack`（导入时提取为精简支持包） | 厂商/系列/型号、Flash/RAM、主 FLM、内存映射、`*_OPT`/`*_USD` 算法引用 |
| Option Profile（准入必须，内容可选） | `profiles/**/*.json(c)` 或用户 profiles 目录 | 匹配范围、UID 地址/长度、AP 索引、可选选项字节字段描述、可选 Adapter ID |
| OptionByteAdapter（可选） | 代码/插件注册 | 选项字节实际读取、解锁、擦除、编程与回读校验 |

- 器件准入只要求 **Pack + 匹配 Profile**，不强制要求注册 OptionByteAdapter。
- 没有 `adapter`/`option_bytes` 时芯片仍可用于基础烧录/擦除/校验/读取；选项字节
  对话框禁用读取/写入并提示“无可用适配器”。
- 能力通过 `ChipCapabilities(flash, option_bytes, uid, profile, adapter)` 查询。
- 最终内置 Adapter 仅三个：`stm32f4`、`memory_mapped`、`register_sequence`。
  AT32F435/437、AT32F455、GD32H7、STM32H7 均由 Profile 驱动的通用 Adapter 处理。
- `SupportRegistry` 提供 `register_adapter()` / `register_profile()` 运行时扩展入口。

## Profile 目录、加载与 ID 索引

内置 Profile 按 **厂商 / 系列** 分组，目录与 Pack 对应关系见
[`profiles/README.md`](../profiles/README.md)。模板为
[`profiles/_template.jsonc`](../profiles/_template.jsonc)，覆盖全部 Schema v2 参数、
所有步骤 op、两种 guard、`memory_mapped` 直接/FLM 模式与 `register_sequence` 示例。
模板正文同时列出两个 Adapter 配置段仅作文档展示；实际 Profile 中 `memory_mapped` 与
`register_sequence` 不得同时出现，必须只保留与 `adapter` 匹配的一段。

加载与索引规则：

- 递归扫描 `.json`/`.jsonc`，跳过文件名以 `_`/`.` 开头的模板/隐藏文件以及 `.`
  开头的隐藏目录；`SupportPackManager` 的数据库缓存签名复用同一扫描结果。
- 所有 Profile 必须有稳定且全局唯一的 `id`（内置 Profile 使用文件名 stem）；注册表
  按 `id` 索引，`chip.obconfig` 保存 Profile `id`，`db.obconfig_path(id)` 按 `id`
  解析路径。
- 用户目录 `profiles/` 总是最后扫描：同 `id` 覆盖内置定义；同一目录内重复 `id`
  记录冲突到 `registry.errors` 并忽略后者。
- 解析失败（文件缺失/模板文件/JSONC 未闭合注释或字符串/JSON 语法错误/Schema 校验
  失败）抛出 `ProfileError`（消息形如 `路径: 原因`）；`from_directories` 将
  `(路径, 原因)` 记录到 `registry.errors`，不进入可用 Profile 列表。支持包管理
  对话框会展示这些错误。
- `.json`/`.jsonc` 均支持 `//` 与 `/* ... */` JSONC 注释；解析跳过字符串内的注释
  标记，未闭合注释/字符串和语法错误明确报错。

## 严格 Schema v2

加载器只接受 Canonical Schema v2，严格校验键白名单与值，不做自动映射或修正。
完整参数与用例见模板，摘要如下：

### 顶层

- `schema_version`: 必须为 `2`；`id`: 必填且唯一；`packs`: 可选字符串数组
  （CMSIS-Pack 名称，仅元数据，**不参与芯片匹配**）。
- `adapter`: 适配器 ID；省略表示仅基础烧录/UID/AP。
- `match`: 必填对象，只允许 `vendors`/`families`/`models`，每组必须是非空字符串数组，
  至少提供一组；未知键（例如拼错键名）直接拒绝。
- `uid`: 可选 `{address, length_bytes}`；`ap`: 可选 `0..255`。
- `address`: 仅 `stm32f4` 必填（自定义插件 Adapter 可选）且必须为静态地址；
  `memory_mapped`/`register_sequence`/无 Adapter 的 Profile 不允许顶层 `address`。
- `register_notes`: 可选字符串数组，元数据，在选项字节对话框详情中显示。
- `option_bytes`: 仅在声明 `adapter` 时必须非空；无 `adapter` 时不允许出现。
  `stm32f4` 适配器要求至少 2 个选项字（`RDP`/`USER` 与 `nWPR`）。
- `memory_mapped` 与 `register_sequence` 互斥，且必须与 `adapter` 对应：
  `adapter="memory_mapped"` 必须有 `memory_mapped` 段；`adapter="register_sequence"`
  必须有 `register_sequence` 段；`stm32f4`/自定义 Adapter 不接受这两段。

### option_bytes 与 fields

- 选项字：`name`（同一 Profile 内唯一）、`description`、`width_bits`（8/16/32）、
  `offset`（`memory_mapped` 必填，其他可选）、`stores_complement`（仅 8 位可 true）、
  `reserved`（可选元数据说明，在 GUI 提示与详情中显示）、`fields`。
- 字段：`name`（合法标识符且同一 Profile 内唯一）、`type`（`enum`/`bool`/`integer`，
  `bool` 必须 1 位）、`bit_range`（`[msb, lsb]`，`msb >= lsb`、位于 `width_bits`
  内）、`default`（必填且在字段位宽内）、`description`、`choices`
  （`[{value, description}]`；`enum`/`bool` 必须非空且 `default` 在 choices 中；
  值在字段位宽内且不重复）。
- 同一选项字内字段位范围不得重叠；选项字名与字段名在 Profile 内均唯一。

### memory_mapped

- 必填 `base_address`、`size_bytes`；每个 option byte 必须提供 `offset`，所有偏移区间
  （`stores_complement=true` 的 8 位值+反码占 2 字节，其余按 `width_bits/8`，即无补码
  8 位占 1 字节）不得重叠且不得超出 `size_bytes`。
- `program_method`（`direct`/`flm`）、`write_width_bytes`（1/2/4）、
  `write_scope`（`option_bytes`/`all`）、`skip_ff_chunks`、`erase_with_flm`、
  `read_source_label`、`write_result_note`、`reset_after_write`、`reset_delay_ms`、
  `verify_readback`、`ignore_verify_read_error_expression`、`variables`、`guards`、
  `steps`（`unlock`/`erase`/`before_programming`/`after_each_write`/
  `after_programming`/`lock`）。
- 值+反码布局（`stores_complement=true`）在写入逻辑值 `0xFF` 且原位置已是 `FF FF`
  时保持擦除态不变，避免破坏出厂 USD 布局。

### register_sequence

- 必填 `words`，数量必须与 `option_bytes` 一致；未 `skip` 的字必须提供
  `read_address` 与 `write_address`（静态 32 位非零地址）。
- `words[]` 键：`read_address`、`write_address`、`write_mask`、`read_shift`、
  `read_mask`、`skip`、`verify_readback`、`verify_mask`、`when_expression`/
  `unless_expression`、`when_register`/`unless_register`（条件内 `invert` 有效）。
- 其他键：`variables`、`guards`、`steps`（`unlock`/`write`/`lock`）、
  `read_source_label`、`write_result_note`、`reset_after_write`、`reset_delay_ms`、
  `verify_readback`、`ignore_verify_read_error_expression`。

### 守卫、条件、步骤与表达式

- `guards[]`: `kind` 为 `field`（`field`/`source`(`old`/`new`/`both`)/`values`/
  可选 `message`；`field` 必须存在，`values` 在字段位宽内）或 `register_bits`
  （`address`/`mask`/`value`/可选 `message`；地址和掩码必须为非零 32 位有效值）。
- 条件键：`when_expression`/`unless_expression`（表达式）与 `when_register`/
  `unless_register`（`address`/`mask`/`value`/`invert`）可独立组合。对 `if` 步骤，
  条件用于选择 `then`/`else` 分支（各条件均独立生效）；对其他步骤，条件不满足则跳过。
- 步骤 op 白名单：`write`、`write_word`（`word_index` 加可选 `address`/`mask`/
  `preserve`）、`set_bits`、`clear_bits`、`wait_until`
  （`timeout_seconds`）、`check`、`delay`（`duration_ms`）、`nop`、`fail`、`set`
  （`value` 或 `value_expression` 二选一）、`read_reg`、`if`（`then`/`else`）、
  `repeat`（`count`/`var`/`index_var`/`body`）、`for_each`（`items` 列表或表达式/
  `var`/`index_var`/`body`）。步骤键与参数类型均在加载时严格校验。
- 回读忽略异常统一使用 `ignore_verify_read_error_expression`：回读抛异常时若表达式
  求值为真则跳过校验并继续返回；否则报错。`memory_mapped` 与 `register_sequence`
  使用同一机制。
- 安全表达式（白名单 AST 解释器，不执行任意代码）：
  - 变量：`chip`（`vendor`/`vendor_name`/`series`/`family`/`model`/`rambase`/
    `ramsize`/`ap`/`uid_addr`/`uid_size`/`flash_ranges`/`flash_region_count`）、
    `words`、`old_words`、`raw`、Profile `variables`。
  - 函数：`int`、`abs`、`min`、`max`、`len`、`bool`、`get`、`range`（≤1024）、
    `read_reg(addr)`、`startswith`、`endswith`、`upper`、`lower`。
  - 禁止属性访问、导入、lambda、推导式、任意调用、切片、指数运算；表达式
    ≤1024 字符，`range` ≤1024，循环次数 ≤1024，步骤总数上限 10000。
- 以 `=` 开头的字段值/地址表示表达式，例如
  `"address": "=0x52002020 + 4 * bank"`、`"value": "=words[0] & 0xFFFF"`。

## 使用流程

1. 从芯片厂商/Keil/Arm 官方渠道下载 CMSIS-Pack（`.pack`）。
2. 打开 EmberDAP **设置 → 芯片支持包(&P)...**，点击“导入支持包(.pack)...”临时选择一个或多个文件；
   批量导入则点击“导入目录...”临时选择一个目录，导入其中顶层所有 `.pack`（不递归子目录）。
3. 导入时解析 `.pack` 并提取为精简目录：
   `<支持包目录>/<pack_id>/manifest.json` + `flm/<被引用算法>.FLM`。
   默认支持包目录为软件根目录 `packs/`（源码运行为项目根目录，PyInstaller 分发包为
   `EmberDAP/packs`，pip/wheel 安装为 `<prefix>/share/emberdap/packs`）；
   可用 `EMBERDAP_PACKS` 显式指定，设置 `EMBERDAP_HOME` 时为 `<EMBERDAP_HOME>/packs`
   （测试/隔离用）。不会复制或保留原始 `.pack`，导入完成后原始 `.pack` 由用户自行处理。
   界面中的“打开支持包目录”打开的就是这个已导入支持包目录。
   兼容旧版：已有放在 `<支持包目录>` 中的 `.pack` 原样副本会在首次访问时自动迁移为精简目录，成功校验后删除原 `.pack`；
   失败保留原包并记录错误；源版本不高于现有版本时不会覆盖已存在的更新版本。
4. 未导入支持包或没有匹配 Profile 时界面不显示任何芯片/厂商/型号。
5. 用户可把自定义 Profile JSON/JSONC 放入用户目录 `profiles/`
   （Windows `%LOCALAPPDATA%\EmberDAP\profiles`，Linux `$XDG_CONFIG_HOME/emberdap/profiles`
   或默认 `~/.config/emberdap/profiles`，macOS `~/Library/Application Support/EmberDAP/profiles`，
   均受 `EMBERDAP_HOME` 覆盖；另可用 `EMBERDAP_PROFILES` 指定最高优先级目录），下次启动或
   重新加载支持包数据库后生效（当前没有 Profile 文件监听热重载）；同 `id` 覆盖内置 Profile。

### CMSIS-Pack 实际使用的资源

- **保留**：PDSC 里的器件元数据（厂商/系列/家族/型号、RAM base/size、Flash 范围、
  主算法/选项算法元素与引用）→ `manifest.json`；以及被设备算法元素引用的 FLM 文件
  （主 Flash 算法、选项算法 `*_OPT.FLM`/`*_USD.FLM`）→ `flm/`。
- **丢弃**：原始 `.pack` 压缩包本身；未被任何设备引用的 FLM；SVD 文件；设备头文件/
  SDK；示例、文档与其他 pack 资源；原始 PDSC XML。
- 效果：历史样本实测 106 个支持包（约 226 MiB）精简为约 7.8 MiB（约 3.5%），并避免重复
保存原始压缩包；同一个厂商+包名的更新版本会原子替换现有精简目录。

### 自定义 FLM 算法

GUI 左侧“烧录算法”区提供“加载自定义 FLM...”与“恢复默认算法”：

- 选中芯片后加载任意 `.flm`/`.FLM`；解析 `FlashAlgo` 并校验 RAM 布局（RAM 信息仍取
  当前芯片），用于更新 Flash 映射/扇区表以及后续擦除、编程、校验、读取和烧录。
- 自定义 FLM 的 `DevAddr` 即映射起始地址，可用于 Bootloader + 外部 Flash 映射等
  场景（可与 Pack 算法的 `flashbase` 不同）。
- 选择 Pack 算法列表项或点击“恢复默认算法”会清除自定义算法；切换芯片自动清除；
  自定义 FLM 仅当前会话生效，不修改 Pack/Profile。

## 模块结构

```text
src/emberdap/
├── chips.py                     # ChipInfo / AlgoProgram / ChipCapabilities（纯模型）
├── dap.py                       # CMSIS-DAP 探针访问与自动重连
├── target.py                    # Cortex-M 调试/内存/UID/复位
├── flm.py                       # FLM ELF 解析与扇区展开
├── flash_runner.py              # FLM 烧录执行、擦除/编程/校验/重连重试
├── option_bytes.py              # Schema v2 模型、严格加载/校验、JSONC、Profile 扫描
├── option_hw.py                 # STM32F4 FLASH_OPTCR 选项字节硬件读写与 AP 解锁
└── support/
    ├── interfaces.py            # ChipProvider / SupportPackLoader / OptionByteAdapter
    ├── container.py             # 轻量集合容器（集合注册 + resolve_all + metadata）
    ├── utils.py                 # 共用整数解析 helper
    ├── pack_store.py            # .pack 解析提取、精简 manifest + 引用 FLM 持久化、已有包迁移/版本保护
    ├── cmsis_pack.py            # SlimPackLoader（精简目录）与 CmsisPackLoader（源 .pack 解析）
    ├── registry.py              # 支持包 + Profile(id) + Adapter 注册/匹配/错误记录
    ├── chip_catalog.py          # PackChipDatabase（查询/搜索/能力/设备列表）
    ├── pack_manager.py          # 支持包导入/移除/自动迁移/缓存签名
    ├── paths.py                 # 软件根目录 packs/、XDG 用户目录、内置 Profile/语言包与 share 路径
    ├── plugins.py               # 用户 Adapter 插件加载
    ├── bootstrap.py             # 组合根（依赖注入装配）
    └── adapters/
        ├── base.py              # 基类与 wait_until
        ├── generic.py           # Profile 驱动的 memory_mapped / register_sequence
        └── stm32f4.py           # STM32F2/F4 FLASH_OPTCR 专用适配器
```

GUI（`main_window.py`、`option_bytes_dialog.py`、`custom_flm.py`）只依赖 `PackChipDatabase` 目录接口
和 `OptionByteAdapter` 协议；具体芯片实现由 `bootstrap.py` 注入。选项字节对话框通过
`adapter.read_source()` 展示读取来源，不再猜测 FLM 文件名或硬编码寄存器地址；无可用
Adapter/配置加载失败时禁用读取与写入并显示原因。

主窗口额外支持为当前选中芯片加载自定义 `.FLM` 文件（`gui/custom_flm.py` 负责解析/布局
校验与提示），并让该算法用于当前芯片的全部 Flash 操作；选择 Pack 算法或切换芯片后恢复。

## Adapter 插件加载

- 用户插件目录：`%LOCALAPPDATA%\EmberDAP\plugins\*.py`（Linux
  `$XDG_CONFIG_HOME/emberdap/plugins/` 或默认 `~/.config/emberdap/plugins/`），
  模块必须定义可调用的 `register(container)`。
- Python entry point 组：`emberdap.adapters`（Python 3.11+ `entry_points(group=...)`
  API）；entry point 可指向暴露 `register(container)` 的模块，或直接指向可调用对象。
- 插件注册示例：
  ```python
  from emberdap.support.interfaces import OptionByteAdapter

  class MyAdapter:
      adapter_id = "my_adapter"
      display_name = "My adapter"
      ...

  def register(container):
      container.register_collection_item(OptionByteAdapter, MyAdapter())
  ```
- 插件加载失败不会影响启动，错误记录在 `registry.plugin_errors` / 主窗口日志。

## 扩展新芯片/支持包（Profile-first）

1. 在 `profiles/<Vendor>/<Series>/` 添加 Profile JSON/JSONC（模板见
   `profiles/_template.jsonc`）；仅基础烧录/UID/AP 时可省略 `adapter`/`option_bytes`：
   ```json
   {
     "schema_version": 2,
     "id": "my_family_basic",
     "packs": ["VendorName.MY_FAMILY_DFP"],
     "match": {"vendors": ["VendorName"], "families": ["MY_FAMILY_*"]},
     "uid": {"address": "0x1FFF0000", "length_bytes": 12},
     "ap": 0
   }
   ```
2. 需要选项字节时优先复用内置通用 Adapter：
   - `"adapter": "memory_mapped"`：在 Profile 中写 `option_bytes` 与
     `memory_mapped` 段（`direct` 直接写内存或 `flm` 调用 Pack 中
     `*_OPT.FLM`/`*_USD.FLM`）。
   - `"adapter": "register_sequence"`：在 Profile 中写 `option_bytes` 与
     `register_sequence.words`/`steps`。
3. 只有专用协议无法用上述两段描述时才新增 Adapter：
   - 实现 `adapter_id`/`display_name`、`supports(chip, profile)`、`read`、
     `write`、`read_source`，继承 `support.adapters.base.BaseOptionByteAdapter`；
   - 在 `support/bootstrap.py::build_container()` 中
     `container.register_collection_item(OptionByteAdapter, MyAdapter())`，或通过
     插件注册；在 Profile 中设置对应 `adapter` 与 `option_bytes`（可选 `address`）。
   - 已验证的专用示例为 `stm32f4`（驱动方式见 `option_hw.py`）。
4. 新增 Profile 不需要修改主窗口或选项字节对话框。

## 选项字节适配状态（验证摘要）

| 系列 | 读取 | 写入 | 验证摘要 |
|---|---|---|---|
| STM32F4 | FLASH_OPTCR 寄存器 | OPT FLM / AHB-AP OPTCR 流程（RDP 0↔1 解锁） | STM32F407ZG 实机完成扇区/整片擦除回写、选项字节切换恢复与 RDP Level 0→1→0 往返（含固件恢复） |
| STM32H7 | OPTSR/BOOT/PRAR/SCAR/WPSN 寄存器 | Profile 驱动 `register_sequence` + 表达式（单/双 Bank、RDP 守卫） | 假目标对象单测（`H7FakeTarget` 等）；STM32H743II 实机只读与同值写入/校验通过 |
| AT32F455 | USD 区域（0x1FFFF800，值+反码） | Profile 驱动 `memory_mapped`（unlock/erase/编程与 FAP 守卫） | 假目标对象单测（`At32FakeTarget` 等）；AT32F455 实机只读与同值写入/校验通过 |
| AT32F435/437 | USD 区域（0x1FFFC000，16 位半字，值+反码） | Profile 驱动 `memory_mapped`（半字编程与 FAP 守卫） | 假目标对象单测（`At32F437FakeTarget` 等）；AT32F437 实机只读与同值写入/校验通过 |
| GD32H7 | FMC OBSTAT/DCRPADDR/SCRADDR/WP/BTADDR 寄存器 | Profile 驱动 `register_sequence`（条件解锁/OBSTART/SPC 守卫） | 假目标对象单测（`Gd32FakeTarget` 等）；GD32H757ZM 实机只读与同值写入/校验通过 |

所有 Adapter 都有假目标/假传输对象离线单测（`tests/test_support.py` 中的
`FakeRegsTarget`、`H7FakeTarget`、`At32FakeTarget`、`At32F437FakeTarget`、`Gd32FakeTarget` 等）。修改
RDP/FAP/SPC 等保护位可能触发整片擦除或不可恢复的锁死；Profile 守卫与 Adapter
会拒绝明确不可恢复的 Level 2/高级别保护，但实机操作前请先备份。

主 Flash 链路（读取、扇区擦除/编程/校验/恢复、`EraseChip`、全量回写）已在
STM32F407ZG、STM32H743IITx、AT32F437ZMT7、AT32F455CET7、GD32H757ZM 板卡上完成
实机验证；STM32F407ZG 还完成了 RDP Level 0→1→0 往返与固件恢复验证。
`FlashProgrammer` 在运行 FLM 前会关闭 D-Cache/I-Cache，避免 Cortex-M7
缓存一致性问题。

## FlashProgrammer 自动重连与分块重试

- `CmsisDapProbe.reconnect()` 与 `CortexMTarget.reconnect()` 已实现，可保存探针
  UID/接口/速率并重开探针、清空 MEM-AP 缓存状态。
- `FlashProgrammer(..., retries=3, reconnect=None, log=None)`：
  - `erase_chip` / `erase_sector` / `erase_sectors`：通信失败自动重连并从当前未完成
    扇区继续重试；
  - `program_pages`：通信失败自动重连，擦除失败页所在扇区并从该扇区首页回滚重放；
  - `verify_page`：读取校验失败自动重连重试；
  - 重试过程通过 `log` 回调输出到 GUI 运行日志/硬件测试日志。
- 单元测试覆盖 EraseChip 重连、EraseSectors 断点续擦、ProgramPage 半写页扇区回滚
  重放、VerifyPage 重连重读，以及运行 FLM 前关闭 D-Cache/I-Cache。实机上
  AT32F455CET7 擦除过程中的 `TargetError: target lockup` 已由自动重连恢复。
