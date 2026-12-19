# 选项字节 Profile（Schema v2）

本目录保存 EmberDAP 内置的侧载 Option Profile，用于描述 CMSIS-Pack 标准未包含的
选项字节字段、存储布局、UID/AP 和读写序列。Profile 按 **厂商 / 系列** 分组，
建议一个 CMSIS-Pack 对应一个系列目录，便于定位与维护。

加载器只接受 **严格 Canonical Schema v2**：任何未知字段、拼写错误、非法值或不一致的
Adapter 配置段都会抛出 `ProfileError`（包含 `路径: 原因`），不会静默忽略或自动修正。

## 目录布局与 Pack 对应关系

```text
profiles/
├── _template.jsonc                       # Schema v2 模板（JSONC；不会被当作 Profile 加载）
├── README.md
├── STMicroelectronics/                   # Keil STM32 DFP
│   ├── STM32F4/                          # Keil.STM32F4xx_DFP
│   │   ├── stm32f4_STM32F401xx_OPT.json
│   │   ├── stm32f4_STM32F40xxx_41xxx_OPT.json
│   │   ├── stm32f4_STM32F410xx_412xx_OPT.json
│   │   ├── stm32f4_STM32F411xx_OPT.json
│   │   ├── stm32f4_STM32F413xx_423xx_OPT.json
│   │   ├── stm32f4_STM32F42xxx_43xxx_OPT.json
│   │   ├── stm32f4_STM32F446xx_OPT.json
│   │   └── stm32f4_STM32F469xx_479xx_OPT.json
│   └── STM32H7/                          # Keil.STM32H7xx_DFP
│       └── stm32h7_opt.json
├── ArteryTek/                            # 雅特力 DFP
│   ├── AT32F435_437/                     # ArteryTek.AT32F435_437_DFP
│   │   └── at32f437_usd.json
│   └── AT32F45x/                         # ArteryTek.AT32F45x_DFP
│       └── at32f455_usd.json
└── GigaDevice/                           # 兆易创新 DFP
    └── GD32H7/                           # GD32H7 系列多个 pack（见下表）
        └── gd32h7_opt.json
```

> 上树仅列出手工精调 Profile 所在的 5 个系列目录作为示例；其余 88 个厂商的
> `opt_`/`base_` 自动生成 Profile 同样按 `<厂商>/<系列>/` 分布。

| 厂商目录 | 系列目录 | 对应 CMSIS-Pack（`packs` 字段） | Adapter |
|---|---|---|---|
| `STMicroelectronics` | `STM32F4` | `Keil.STM32F4xx_DFP` | `stm32f4` |
| `STMicroelectronics` | `STM32H7` | `Keil.STM32H7xx_DFP` | `register_sequence` |
| `ArteryTek` | `AT32F435_437` | `ArteryTek.AT32F435_437_DFP` | `memory_mapped` |
| `ArteryTek` | `AT32F45x` | `ArteryTek.AT32F45x_DFP` | `memory_mapped` |
| `GigaDevice` | `GD32H7` | `GigaDevice.GD32H7xx_DFP`、`GigaDevice.GD32H73x_75x_DFP`、`GigaDevice.GD32H75E_DFP`、`GigaDevice.GD32H77x_78x_DFP` | `register_sequence` |

约定：

- 每个 Profile 必须提供全局唯一的 `id`（内置 Profile 使用文件名 stem），
  `packs` 为元数据（不参与芯片匹配），仅用于说明该 Profile 面向的 CMSIS-Pack。
- 加载器递归扫描本目录与用户目录 `profiles/` 下的 `.json`/`.jsonc`，跳过文件名以
  `_` 或 `.` 开头的模板/隐藏文件，并跳过隐藏目录（`.` 开头）。
- 用户目录（Windows `%LOCALAPPDATA%\EmberDAP\profiles`，Linux `$XDG_CONFIG_HOME/emberdap/profiles`
  或默认 `~/.config/emberdap/profiles`，macOS `~/Library/Application Support/EmberDAP/profiles`，
  均受 `EMBERDAP_HOME` 覆盖；`EMBERDAP_PROFILES` 可指定最高优先级目录）中的 Profile `id` 与内置 Profile
  相同时覆盖内置定义；同一目录内重复 `id` 会在注册表 `errors` 中记录冲突并忽略后者。
- 每个 `.json`/`.jsonc` 支持 `//` 行注释与 `/* ... */` 块注释；解析跳过字符串内的
  注释标记，未闭合的注释或字符串、JSON 语法错误都会导致加载失败并记录具体原因。
- 加载失败的 Profile 不进入可用列表，错误以 `(路径, 原因)` 记录在
  `SupportRegistry.errors`，可在支持包管理对话框中查看。

## 模板用法

[`_template.jsonc`](_template.jsonc) 包含全部规范参数、中文注释与常见场景示例
（STM32F4 专用适配器、memory_mapped 值+反码/FLM、register_sequence、条件/循环/守卫）：

1. 复制到对应 `厂商/系列/` 目录，文件名不要以 `_` 或 `.` 开头；扩展名可用 `.json`
   或 `.jsonc`。
2. 按实际芯片修改 `id`、`match`、`uid`、`option_bytes`，并按 `adapter` 只保留匹配的
   配置段：`memory_mapped` 与 `register_sequence` 不得同时存在。
3. 模板正文同时展示两段仅作参数文档；模板本身因 `_template` 前缀不会被加载。
4. 仅需基础烧录/UID/AP（无选项字节 Adapter）时，保留 `schema_version`、`id`、
   `match`（可选 `packs`/`uid`/`ap`）即可，不要写 `adapter`/`option_bytes`。

## 最终 Schema v2 概览

完整说明见 [`docs/support-packs.md`](../docs/support-packs.md)。

顶层字段白名单（未知键拒绝）：

- `schema_version`: 必须为 `2`
- `id`: 必填，全局唯一标识符（字母/数字/`_`/`.`/`-`）
- `packs`: 可选字符串数组（CMSIS-Pack 名称，元数据，不参与匹配）
- `adapter`: 适配器 ID；省略表示仅基础烧录/UID/AP
- `match`: 必填对象，只允许 `vendors`/`families`/`models`，至少一组非空字符串数组；
  支持 `*`/`?` 通配符，不区分大小写
- `uid`: 可选对象，必须同时提供 `address` 与 `length_bytes`
- `ap`: 可选整数 `0..255`
- `address`: 仅 `stm32f4` 必填（自定义插件 Adapter 可选）；`memory_mapped` /
  `register_sequence` / 无 Adapter 的 Profile 不允许顶层 `address`
- `register_notes`: 可选字符串数组（元数据，不参与执行，在 GUI 详情中显示）
- `option_bytes`: 选项字数组；仅定义 `adapter` 时必填
- `memory_mapped` / `register_sequence`: 与 Adapter 一一对应，不得混用

`option_bytes[]` 与 `fields[]`：

- 选项字：`name`（必填，同一 Profile 内唯一）、`description`、`width_bits`（必填，8/16/32）、
  `offset`（memory_mapped 必填，其他模式可选）、`stores_complement`（可选布尔，
  仅 `width_bits=8` 支持 `true`）、`reserved`（可选元数据说明，在 GUI 提示/详情可见）、
  `fields`（必填数组）。
- 字段：`name`（必填，合法标识符，同一 Profile 内唯一）、`type`（`enum`/`bool`/`integer`；
  `bool` 必须为 1 位）、`bit_range`（必填 `[msb, lsb]`，`msb >= lsb` 且在
  `width_bits` 内）、`default`（必填，在字段位宽内）、`description`、`choices`
  （`[{"value": "...", "description": "..."}]`；`enum`/`bool` 必须非空且 `default`
  必须在 choices 中；值在字段位宽内且不重复）。
- 同一选项字内字段位范围不得重叠；字段名与选项字名在 Profile 内均不得重复。

`memory_mapped`（`adapter: "memory_mapped"` 时必填）：

- 必填 `base_address`、`size_bytes`；每个 option byte 必须有 `offset`，偏移区间
  （值+反码占 2 字节）不得重叠或越界。
- `program_method`（`direct`/`flm`）、`write_width_bytes`（1/2/4）、
  `write_scope`（`option_bytes`/`all`）、`skip_ff_chunks`、`erase_with_flm`、
  `read_source_label`、`write_result_note`、`reset_after_write`、`reset_delay_ms`、
  `verify_readback`、`ignore_verify_read_error_expression`、`variables`、`guards`、
  `steps`（`unlock`/`erase`/`before_programming`/`after_each_write`/
  `after_programming`/`lock`）。

`register_sequence`（`adapter: "register_sequence"` 时必填）：

- 必填 `words`，数量必须与 `option_bytes` 一致；未 `skip` 的字必须提供
  `read_address` 与 `write_address`。
- `words[]` 允许键：`read_address`、`write_address`、`write_mask`、`read_shift`、
  `read_mask`、`skip`、`verify_readback`、`verify_mask`、`when_expression`/
  `unless_expression`、`when_register`/`unless_register`（条件内 `invert` 有效）。
- 其他键：`variables`、`guards`、`steps`（`unlock`/`write`/`lock`）、
  `read_source_label`、`write_result_note`、`reset_after_write`、`reset_delay_ms`、
  `verify_readback`、`ignore_verify_read_error_expression`。

守卫、条件、步骤与表达式：

- `guards[]`: `kind` 为 `field`（`field`/`source`(`old`/`new`/`both`)/`values`/
  可选 `message`，`field` 必须是已定义字段，`values` 在字段位宽内）或
  `register_bits`（`address`/`mask`/`value`/可选 `message`，`address` 非零且
  `mask` 非零 32 位）。
- steps 条件键：`when_expression`/`unless_expression`（表达式）与
  `when_register`/`unless_register`（`address`/`mask`/`value`/`invert`）可组合；
  `if` 步骤用这些条件选择 `then`/`else` 分支，其余步骤为条件不满足则跳过。
- steps op（白名单）：`write`、`write_word`、`set_bits`、`clear_bits`、
  `wait_until`（`timeout_seconds`）、`check`、`delay`（`duration_ms`）、`nop`、
  `fail`、`set`（`value` 或 `value_expression` 二选一）、`read_reg`、`if`
  （`then`/`else`）、`repeat`（`count`/`var`/`index_var`/`body`）、`for_each`
  （`items` 列表或表达式/`var`/`index_var`/`body`）；`write_word` 使用
  `word_index`（可带 `address`/`mask`/`preserve`）。
- 读回忽略异常机制统一为可选 `ignore_verify_read_error_expression`（表达式为真时
  跳过回读异常校验），`memory_mapped` 与 `register_sequence` 均使用该键。
- 表达式环境：`chip`、`words`、`old_words`、`raw`、Profile `variables` 以及
  `int`/`abs`/`min`/`max`/`len`/`bool`/`get`/`range`/`read_reg`/`startswith`/
  `endswith`/`upper`/`lower`；禁止属性访问、导入、lambda、推导式、任意调用、
  切片与指数运算。

最终内置 Adapter 仅三个：`stm32f4`（专用，FLASH_OPTCR）、`memory_mapped`、
`register_sequence`（后两者完全由 Profile 驱动）。AT32F435/437、AT32F455、GD32H7、
STM32H7 等均由 Profile 驱动的通用 Adapter 处理。

## 内置 Profile 库

本目录共包含 **413** 个严格通过 Schema v2 校验的 Profile：

- **选项字节 Profile（自动生成 `opt_`）**：248 个（247 个 `adapter: memory_mapped`，1 个 STM32F2 Profile 使用 `adapter: stm32f4`）；提供选项字节字段布局、默认值、选项列表与保护值守卫。另有 12 个手工精调 Profile 也包含 `option_bytes`（全库含 `option_bytes` 的 Profile 共 260 个）。
- **系列基础 Profile**：60 个（`match.vendors + families`，带一致有效的 `uid`，无 Adapter）；提供系列级器件准入、UID 读取与基础烧录。
- **厂商基础 Profile**：93 个（仅 `match.vendors`，位于 `profiles/<厂商>/Base/`）；提供厂商级器件准入与基础烧录。
- **手工精调 Profile**：12 个（STM32F4 8 个、STM32H7 1 个、AT32F437 1 个、AT32F455 1 个、GD32H7 1 个），保持独立维护。

### 目录与命名

- 目录布局：`profiles/<厂商>/<系列>/<id>.json`；厂商基础 Profile 位于 `profiles/<厂商>/Base/`。
- `id` 与文件名 stem 相同、全局唯一，只允许 `[A-Za-z0-9_.-]`；文件名以 `opt_` 表示选项字节 Profile，`base_` 表示基础 Profile。
- 上述 `opt_`/`base_` 命名规则适用于自动生成的 Profile；12 个手工精调 Profile 使用独立文件名（如 `stm32f4_*_OPT.json`、`stm32h7_opt.json`、`at32f437_usd.json`、`gd32h7_opt.json`）。
- 系列目录去除尾部 `" Series"` 并规范化为安全名称；厂商目录使用 `STMicroelectronics`、`ArteryTek`、`GigaDevice` 等规范化名称。

### 匹配规则

- `match.vendors` 使用厂商显示名/前缀通配模式，同时匹配 CMSIS-Pack 的原始 vendor 名；`AIR` 与 `Airtouch` 使用显式名称避免大小写不敏感前缀冲突。
- 单配置系列使用 `families` 匹配整个系列；同系列存在多个配置时使用 `models` glob 精确区分；型号通配中的 `x` 转为 `?` 并追加 `*`。
- 匹配具体度：手工/带 `models` 的选项字节 Profile > 单系列选项字节 Profile > 系列基础 Profile（1 个 family）> 厂商基础 Profile。
- 当前 Pack 系列别名：`GD32C1xx Series` 映射到 `GD32C10x Series`/`GD32C11x Series`；`GD32F4xx Series` 同时匹配 `GD32F4xx Series` 与 `GD32F403 Series`；`GD32F5xx Series` 基础匹配 `GD32F527 Series`。
- 已通过合成设备与支持包设备匹配验证：手工 Profile 优先级不变，无同具体度冲突。

### 布局与安全约束

- `memory_mapped` Profile 按选项字顺序紧凑排布 `offset`：8 位带反码占 2 字节，其余占 `width_bits // 8` 字节；`size_bytes` 覆盖全部偏移。
- 普通选项字节 Profile 使用 `program_method: "flm"`、`erase_with_flm`、`verify_readback`、`reset_after_write` 与 `reset_delay_ms: 100`。
- STM32F2 Profile 使用 `stm32f4` 适配器与顶层 `address: 0x1FFFC000`，包含 `RDP_USER` 与 `nWPR` 两个 16 位选项字。
- 字段名均为合法且 Profile 内唯一的标识符；位域按 `[msb, lsb]` 存储，字段不重叠；`enum`/`bool` 具有非空 `choices` 且默认值在合法范围内。
- 保护位守卫：自动生成的 `opt_` Profile 中，字段名含 `RDP`/`FAP`/`SPC` 且选项描述包含不可恢复/永久保护/最高等级等语义时，在 `memory_mapped.guards` 中生成 `field` 守卫（`source: "both"`），覆盖 96 个 Profile、105 条守卫；全库（含手工 Profile）合计 98 个 Profile、109 条守卫（107 条 `field` + 2 条 `register_bits`）。
- `uid` 仅在 UID 地址与长度有效时写入；当前自动生成 `opt_` 109 个、手工 12 个与系列基础 60 个（合计 181 个 Profile）带 `uid`。

### 验证与限制

- `tests/test_profile_library.py` 覆盖全部 413 个 Profile 的严格加载、ID/文件名唯一、目录布局、手工 Profile 校验、匹配优先级与守卫行为；全部通过。
- 部分 Profile 使用通用 FLM/内存映射流程，**未逐型号实机验证**；写入前请核对器件手册与 `uid`/地址/保护位语义。
- 16/32 位选项字节不支持自动反码存储（`stores_complement` 仅适用于 8 位）；若实际器件要求反码请人工确认。
- 字段全部无效而被省略的选项字会使后续偏移按紧凑布局生成，相关型号需核对实际寄存器偏移。
- STM32F2 使用 `stm32f4` 适配器，Schema 中该适配器不含 `memory_mapped.guards` 段；RDP `0xCC` 仍在 choices 中，界面写入前需人工确认。
- STM32WB55x/35x M4 Profile 仅以型号 glob 匹配对应型号，其余 STM32WB 型号使用带 UID 的系列基础 Profile。
- 系列名匹配依赖当前 CMSIS-Pack 命名；厂商后续更新 Pack 系列名时需同步调整对应 `match`。
