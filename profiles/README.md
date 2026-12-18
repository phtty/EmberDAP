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
- 用户目录（`%LOCALAPPDATA%\EmberDAP\profiles` 等）中的 Profile `id` 与内置 Profile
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

- 选项字：`name`（必填，全局唯一）、`description`、`width_bits`（必填，8/16/32）、
  `offset`（memory_mapped 必填，其他模式可选）、`stores_complement`（可选布尔，
  仅 `width_bits=8` 支持 `true`）、`reserved`（可选元数据说明，在 GUI 提示/详情可见）、
  `fields`（必填数组）。
- 字段：`name`（必填，合法标识符，全局唯一）、`type`（`enum`/`bool`/`integer`；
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
