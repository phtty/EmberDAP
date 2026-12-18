# 侧载选项字节 Profile（Schema v2）

本目录保存 EmberDAP 内置的侧载 Option Profile，用于描述 CMSIS-Pack 标准未包含的
选项字节字段、存储布局、UID/AP 和读写序列。Profile 按 **厂商 / 系列** 分组，
建议一个 CMSIS-Pack 对应一个系列目录，便于定位与维护。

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

要求与约定：

- 所有 Profile 文件名（basename）保持唯一：`obconfig` / `profile_path` 按文件名解析；
  新增 Profile 时也请避免与已有文件重名。
- 加载器递归扫描本目录（以及用户目录 `profiles/`）下的 `.json` 和 `.jsonc`，
  跳过文件名以 `_` 或 `.` 开头的模板/隐藏文件。
- 每个内置 Profile 都带 `schema_version: 2`、稳定 `id`（采用文件名 stem）和 `packs` 列表。
- 用户目录中的旧版 Profile（旧字段/旧值）仍可加载，运行时会被归一化为 Schema v2 内部结构。

## 模板用法

[`_template.jsonc`](_template.jsonc) 包含全部规范参数、中文注释和常见场景示例
（STM32F4 直写、AT32 USD 值+反码 16 位半字与 FLM、GD32 寄存器序列、条件/循环/安全守卫）：

1. 复制到对应 `厂商/系列/` 目录，文件名不要以 `_` 或 `.` 开头；扩展名可用 `.json`
   或 `.jsonc`（两者均支持 `//` 与 `/* ... */` JSONC 注释）。
2. 按实际芯片修改 `id`、`packs`、`match`、`uid`、`option_bytes`，并只保留与
   `adapter` 匹配的 `memory_mapped` 或 `register_sequence` 段。
3. 模板本身因 `_template` 前缀不会被加载；不要把模板直接当普通 Profile 使用。
4. 仅需基础烧录/UID/AP（无选项字节 Adapter）时，保留顶层基础字段即可，无需写
   `option_bytes` / `adapter`。

## Schema v2 参数概览

完整参数说明与兼容表见 [`docs/support-packs.md`](../docs/support-packs.md)。

- 顶层：`schema_version`、`id`、`packs`、`adapter`、`match`（`vendors`/`families`/`models`）、
  `uid`（`address`/`length_bytes`）、`ap`、`address`、`mask`、可选说明 `register_notes`。
- `option_bytes[]`：`name`、`description`、`width_bits`（单位 bit）、`offset`、
  `stores_complement`、可选 `reserved` 说明、`fields[]`。
- `fields[]`：`name`、`type`（`enum` / `bool` / `integer`）、`bit_range`（`[msb, lsb]`，
  单 bit 也写 `[n, n]`）、`default`、`description`、`choices[]`
  （`{"value": "...", "description": "..."}`）。
- `memory_mapped`：`base_address`、`size_bytes`、`program_method`（`direct`/`flm`）、
  `write_width_bytes`（1/2/4）、`write_scope`（`option_bytes`/`all`）、`skip_ff_chunks`、
  `erase_with_flm`、`read_source_label`、`write_result_note`、`reset_after_write`、
  `reset_delay_ms`、`verify_readback`、`allow_verify_read_error`、`variables`、`guards`、
  `steps`（`unlock`/`erase`/`before_programming`/`after_each_write`/
  `after_programming`/`lock`）。
- `register_sequence`：`variables`、`words[]`、`guards`、`steps`（`unlock`/`write`/`lock`）、
  `read_source_label`、`write_result_note`、`reset_after_write`、`reset_delay_ms`、
  `verify_readback`、`ignore_verify_read_error_expression`。
- `words[]`：`read_address`、`write_address`、`write_mask`、`read_shift`、`read_mask`、
  `skip`、`verify_readback`、`verify_mask`、`when_expression`/`unless_expression`、
  `when_register`/`unless_register`。
- `guards[]`：`kind` 为 `field`（`field`/`source`/`values`/`message`）或
  `register_bits`（`address`/`mask`/`value`/`message`）。
- steps 条件/表达式：`when_expression`/`unless_expression`、`when_register`/
  `unless_register`（条件内 `invert` 保留）、`set` 的 `value_expression`、`if` 的
  `then`/`else`、`repeat` 的 `count`、`for_each` 的 `items`（列表或表达式字符串）/
  `var`/`index_var`/`body`。
- steps op：`write`、`set_bits`、`clear_bits`、`wait_until`、`check`、`delay`（配
  `duration_ms`）、`nop`、`fail`、`set`、`read_reg`、`if`、`repeat`、`for_each`、
  `write_word`（配 `word_index`，可选 `address`/`mask`/`preserve`）。
  `wait_until` 超时统一为 `timeout_seconds`。
- 表达式白名单：`chip`、`words`、`old_words`、`raw`、`int`、`abs`、`min`、`max`、
  `len`、`bool`、`get`、`range`、`read_reg`、`startswith`、`endswith`、`upper`、
  `lower`。

## 旧字段兼容别名（加载时自动归一化）

| 旧字段/旧值 | Schema v2 规范字段/值 |
|---|---|
| `match.devices` / `match.device` | `match.models` |
| `uid.addr` / `uid.size` | `uid.address` / `uid.length_bytes` |
| 顶层 `register_map` | `register_notes` |
| 顶层 `storage_size` | `memory_mapped.size_bytes`（旧 AT32F455 重复字段） |
| option_bytes `desc` / `size` / `requires_inverse` | `description` / `width_bits` / `stores_complement` |
| option_bytes `reserved: true` | `reserved` 可选说明字符串 |
| fields `desc` / `bits` / `options` | `description` / `bit_range`（单 bit 展开为 `[n, n]`） / `choices` |
| fields `type: "edit"` | `type: "integer"` |
| choices `data` / `desc` | `value` / `description` |
| `memory_mapped.base` / `size` | `base_address` / `size_bytes` |
| `write_mode` / `write_unit` / `write_offsets` | `program_method` / `write_width_bytes` / `write_scope`（`"option_offsets"` → `"option_bytes"`） |
| `skip_chunk_if_ff` / `erase_via_flm` | `skip_ff_chunks` / `erase_with_flm` |
| `read_source` / `write_detail` | `read_source_label` / `write_result_note` |
| `reset` / `verify` / `reset_delay_ms` | `reset_after_write` / `verify_readback` / `reset_delay_ms` |
| `steps.program_before` / `steps.program_after` | `steps.before_programming` / `steps.after_programming` |
| `register_sequence.ignore_verify_read_error_expr` | `ignore_verify_read_error_expression` |
| words `read` / `write` / `mask` / `shift` / `verify` | `read_address` / `write_address` / `write_mask` / `read_shift` / `verify_readback` |
| guards `type`（`field` / `register_bits`） | `kind` |
| 条件 `when_expr` / `unless_expr` / `when` / `unless` | `when_expression` / `unless_expression` / `when_register` / `unless_register` |
| `set.value_expr` / `for_each.items_expr` | `set.value_expression` / `for_each.items` |
| `timeout` / `op:"delay_ms"` + `ms` | `timeout_seconds` / `op:"delay"` + `duration_ms` |
| `repeat.times` / `write_word.index` | `repeat.count` / `write_word.word_index` |
| `op:"write_register"` | `op:"write"` |
