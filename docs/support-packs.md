# 芯片支持包与选项字节适配架构

## 目标

EmberDAP 使用 **标准 CMSIS-Pack（`.pack`）** 获取厂商/系列/型号、内存映射、
烧录 FLM 算法和 SVD，用 **侧载 Option Profile（`profiles/**/*.json` /
`.jsonc`）**
描述 CMSIS-Pack 标准未包含的选项字节字段、存储布局、UID 地址和 AP 索引，
再由可注入的 **OptionByteAdapter** 完成各芯片家族特有的选项字节读写。

当前收缩支持的芯片系列：

| 厂商 | 系列 | Option Profile | 对应 CMSIS-Pack | Adapter |
|---|---|---|---|---|
| STMicroelectronics | STM32F4 | `profiles/STMicroelectronics/STM32F4/*.json`（8 个） | `Keil.STM32F4xx_DFP` | `stm32f4` |
| STMicroelectronics | STM32H7 | `profiles/STMicroelectronics/STM32H7/stm32h7_opt.json` | `Keil.STM32H7xx_DFP` | `register_sequence` |
| ArteryTek | AT32F435 / AT32F437 | `profiles/ArteryTek/AT32F435_437/at32f437_usd.json` | `ArteryTek.AT32F435_437_DFP` | `memory_mapped` |
| ArteryTek | AT32F455 | `profiles/ArteryTek/AT32F45x/at32f455_usd.json` | `ArteryTek.AT32F45x_DFP` | `memory_mapped` |
| GigaDevice | GD32H7 | `profiles/GigaDevice/GD32H7/gd32h7_opt.json` | `GigaDevice.GD32H7xx_DFP`、`GigaDevice.GD32H73x_75x_DFP`、`GigaDevice.GD32H75E_DFP`、`GigaDevice.GD32H77x_78x_DFP` | `register_sequence` |

其他型号即使存在于导入的 CMSIS-Pack 中，也只有当它们匹配某个已加载 Profile 时
才会出现在可选芯片列表中；选项字节能力则进一步取决于匹配的 Adapter。

## 分层能力模型（解耦设计）

现在把“能不能选中/烧录”和“能不能操作选项字节”拆成两层能力：

| 层 | 来源 | 提供能力 |
|---|---|---|
| CMSIS-Pack（必须） | 厂商 `.pack` | 厂商/系列/型号、Flash/RAM、主 FLM、内存映射、`*_OPT/ *_USD` 算法 |
| Option Profile（准入必须，内容可选） | `profiles/**/*.json` / `*.jsonc` 或用户 profiles 目录 | 匹配范围、UID 地址/长度、AP 索引、可选选项字节字段描述、可选 Adapter ID |
| OptionByteAdapter（可选） | 代码/插件注册 | 选项字节实际读取、解锁、擦除、编程与回读校验 |

关键变化：

- 器件准入只要求 **Pack + 匹配 Profile**，不再强制要求注册 OptionByteAdapter。
- Profile 的 `adapter` 和 `option_bytes` 都是可选的；没有 `option_bytes` / `adapter`
  时芯片仍可用于基础烧录/擦除/校验/读取，但选项字节功能提示“尚未配置”。
- 能力通过 `ChipCapabilities(flash, option_bytes, uid, profile, adapter)` 查询，
  GUI 不再自行推断。
- `SupportRegistry` 提供 `register_adapter()` / `register_profile()` 运行时扩展入口，
  依赖注入容器继续负责内置 Loader/Adapter 的装配。

## Profile 目录结构与模板

内置 Profile 按 **厂商 / 系列** 分组存放，目录名为厂商名与系列名，尽量一个
CMSIS-Pack 对应一个系列目录（GD32H7 系列包含多个 H7 DFP，统一放在
`GigaDevice/GD32H7/`）：

```text
profiles/
├── _template.jsonc                       # Schema v2 模板（JSONC，带完整中文注释）
├── README.md                             # 目录/模板/schema/兼容别名速查
├── STMicroelectronics/
│   ├── STM32F4/                          # 8 个 STM32F4 Profile JSON
│   └── STM32H7/stm32h7_opt.json
├── ArteryTek/
│   ├── AT32F435_437/at32f437_usd.json
│   └── AT32F45x/at32f455_usd.json
└── GigaDevice/
    └── GD32H7/gd32h7_opt.json
```

- 所有 Profile 文件名（basename）保持唯一，便于 `obconfig` / `profile_path`
  按文件名解析；新增 Profile 请继续使用唯一文件名。
- 加载器递归扫描 `profiles/`（以及用户目录 `profiles/`）下的 `.json` 和 `.jsonc`，
  跳过文件名以 `_` 或 `.` 开头的模板/隐藏文件；`SupportPackManager` 的数据库缓存
  key 使用同一扫描规则。
- `.json` 与 `.jsonc` 均支持 `//` 行注释与 `/* ... */` 块注释；解析时会跳过字符串字面量内的
  注释标记，不会误删字段说明中的 URL 或 `//` 文本。
- 模板位于 [`profiles/_template.jsonc`](../profiles/_template.jsonc)，
  覆盖全部 Schema v2 参数、所有步骤 op、两种 guard、memory_mapped 直接/FLM 模式、
  register_sequence words/steps 以及 STM32F4、AT32 USD、GD32H7 等常见用例。
  模板本身以 `_` 开头，不会被当作普通 Profile 加载；复制后请改文件名并删去
  不需要的注释/配置段。目录与 pack 对应关系详见
  [`profiles/README.md`](../profiles/README.md)。

## Profile Schema v2 与旧字段兼容

所有内置 Profile 已迁移到 Schema v2（`schema_version: 2`，补齐稳定 `id` 与
`packs` 元数据），加载器 `load_option_config()` 同时接受旧字段/旧值别名，并在
内存中归一化为统一内部结构（保留 `OptionConfig` / `OptionByte` / `OptionField`
现有 Python 属性名以兼容 GUI 与 Adapter）。

### 顶层与字段定义

- `schema_version`: `2`
- `id`: 稳定字符串（内置 Profile 使用文件名 stem）
- `packs`: CMSIS-Pack 名称数组（不含版本号，如 `["Keil.STM32F4xx_DFP"]`；
  GD32H7 列出全部 4 个 H7 pack）
- `adapter`: 适配器 ID；省略时仅提供基础烧录/UID/AP 能力
- `match`: `{ "vendors": [...], "families": [...], "models": [...] }`
  （`models` 替代旧 `devices`/`device`；`vendor`/`family`/`series` 旧名仍兼容）
- `uid`: `{ "address": "0x...", "length_bytes": 12 }`
- `ap`: AP 索引
- `address` / `mask`: 选项区域地址与每字掩码（掩码按字节空格分隔）
- `register_notes`: 可选说明字段（原 `register_map`），仅说明用途、不参与执行
- `option_bytes[]`：
  - `name`、`description`（旧 `desc`）、`width_bits`（旧 `size`，单位 bit）、
    `offset`、`stores_complement`（旧 `requires_inverse`）、可选 `reserved` 说明、
    `fields[]`
  - `fields[]`: `name`、`type`（`enum` / `bool` / `integer`；旧值 `edit` 兼容并归一化为
    `integer`）、`bit_range`（`[msb, lsb]`，单 bit 也写 `[n, n]`；旧 `bits` 兼容）、
    `default`、`description`（旧 `desc`）、`choices`（`[{"value": "0x...", "description": "..."}]`；
    旧 `options` + `data`/`desc` 兼容）

### `memory_mapped`

- `base_address`（旧 `base`）、`size_bytes`（旧 `size`；旧顶层 `storage_size`
  也会折叠到这里）
- `program_method`: `"direct"` / `"flm"`（旧 `write_mode`）
- `write_width_bytes`: `1` / `2` / `4`（旧 `write_unit`）
- `write_scope`: `"option_bytes"` / `"all"`（旧 `write_offsets`；
  旧值 `"option_offsets"` 自动映射为 `"option_bytes"`）
- `skip_ff_chunks`（旧 `skip_chunk_if_ff`）、`erase_with_flm`（旧 `erase_via_flm`）
- `read_source_label`（旧 `read_source`）、`write_result_note`（旧 `write_detail`）
- `reset_after_write`（旧 `reset`）、`reset_delay_ms`、`verify_readback`（旧 `verify`）、
  `allow_verify_read_error`
- `variables`、`guards`、`steps`：
  `unlock`、`erase`、`before_programming`（旧 `program_before`）、`after_each_write`、
  `after_programming`（旧 `program_after`）、`lock`

### `register_sequence`

- `variables`、`words`、`guards`、`steps`（`unlock` / `write` / `lock`）
- `read_source_label`（旧 `read_source`）、`write_result_note`（旧 `write_detail`）、
  `reset_after_write`（旧 `reset`）、`reset_delay_ms`、`verify_readback`（旧 `verify`）、
  `ignore_verify_read_error_expression`（旧 `ignore_verify_read_error_expr`）
- `words[]`: `read_address`（旧 `read`）、`write_address`（旧 `write`）、
  `write_mask`（旧 `mask`）、`read_shift`（旧 `shift`）、`read_mask`、`skip`、
  `verify_readback`（旧 `verify`）、`verify_mask`、`when_expression`/`unless_expression`
  （旧 `when_expr`/`unless_expr`）、`when_register`/`unless_register`（旧 `when`/`unless`）

### 守卫、条件与步骤 op

- `guards[]`: `kind` 为 `"field"`（旧 `type`；字段 `field`/`source`/`values`/`message`，
  `source` 为 `old`/`new`/`both`）或 `"register_bits"`（`address`/`mask`/`value`/`message`）
- 条件与表达式：
  - 表达式条件 `when_expression` / `unless_expression`（旧 `when_expr` / `unless_expr`）
  - 寄存器条件 `when_register` / `unless_register`（旧 `when` / `unless`；条件内
    `invert` 保留）
  - `set` 的值表达式 `value_expression`（旧 `value_expr`）
  - `for_each` 的 `items` 可为列表或表达式字符串（兼容旧 `items_expr`）
  - `wait_until` 超时统一为 `timeout_seconds`（旧 `timeout`）
- 步骤 op：
  - `write`（旧 `write_register` 兼容）、`set_bits`、`clear_bits`、`wait_until`、
    `check`、`delay` + `duration_ms`（旧 `op:"delay_ms"` + `ms` 兼容）、`nop`、`fail`、
    `set`、`read_reg`、`if`（`then`/`else`）、`repeat`（`count`）、`for_each`
    （`items`/`var`/`index_var`/`body`）、`write_word`（`word_index` 替代旧 `index`；
    可带 `address`/`mask`/`preserve`）
- 表达式白名单函数/变量保持不变：`chip`、`words`、`old_words`、`raw`、`int`、`abs`、
  `min`、`max`、`len`、`bool`、`get`、`range`、`read_reg`、`startswith`、`endswith`、
  `upper`、`lower`

### 旧字段兼容表

| 旧字段/旧值 | Schema v2 规范字段/值 |
|---|---|
| `match.devices` / `match.device` | `match.models` |
| `uid.addr` / `uid.size` | `uid.address` / `uid.length_bytes` |
| 顶层 `register_map` | `register_notes` |
| 顶层 `storage_size` | `memory_mapped.size_bytes` |
| option_bytes `desc` / `size` / `requires_inverse` | `description` / `width_bits` / `stores_complement` |
| option_bytes `reserved: true` | `reserved` 可选说明字符串 |
| fields `desc` / `bits` / `options` | `description` / `bit_range` / `choices` |
| fields `type: "edit"` | `type: "integer"` |
| choices `data` / `desc` | `value` / `description` |
| `memory_mapped.base` / `size` / `write_mode` / `write_unit` | `base_address` / `size_bytes` / `program_method` / `write_width_bytes` |
| `write_offsets`（`"option_offsets"`） | `write_scope`（`"option_bytes"`） |
| `skip_chunk_if_ff` / `erase_via_flm` | `skip_ff_chunks` / `erase_with_flm` |
| `read_source` / `write_detail` | `read_source_label` / `write_result_note` |
| `reset` / `verify` | `reset_after_write` / `verify_readback` |
| `steps.program_before` / `steps.program_after` | `steps.before_programming` / `steps.after_programming` |
| `register_sequence.ignore_verify_read_error_expr` | `ignore_verify_read_error_expression` |
| words `read` / `write` / `mask` / `shift` / `verify` | `read_address` / `write_address` / `write_mask` / `read_shift` / `verify_readback` |
| guards `type` | `kind` |
| 条件 `when_expr` / `unless_expr` / `when` / `unless` | `when_expression` / `unless_expression` / `when_register` / `unless_register` |
| `set.value_expr` / `for_each.items_expr` | `value_expression` / `items` |
| `timeout` / `op:"delay_ms"` + `ms` | `timeout_seconds` / `op:"delay"` + `duration_ms` |
| `repeat.times` / `write_word.index` / `op:"write_register"` | `repeat.count` / `write_word.word_index` / `op:"write"` |

## 使用流程

1. 从芯片厂商/Keil/Arm 官方渠道下载 CMSIS-Pack（`.pack`）。
2. 打开 EmberDAP 的 **设置 → 芯片支持包(&P)...**，点击“导入支持包(.pack)”。
3. 支持包被复制到用户目录：
   - Windows：`%LOCALAPPDATA%\EmberDAP\packs`
   - Linux：`~/.config/emberdap/packs`
   - macOS：`~/Library/Application Support/EmberDAP/packs`
4. 解析得到的 FLM 缓存在同目录 `cache/` 下；程序目录和源码仓库不保存厂商 Pack。
5. 未导入支持包或没有匹配 Profile 时，界面不显示任何芯片/厂商/型号，避免误导；
   `assets/` 参考数据仅用于回归测试/对照（需显式设置 `EMBERDAP_LEGACY_ASSETS=1`），
   后续确认 Pack 流程和选项字节适配稳定后再移除。

## 模块结构

```text
src/emberdap/
├── domain 相关：
│   ├── chips.py                 # ChipInfo / AlgoProgram
│   └── option_bytes.py          # OptionConfig / OptionByte / OptionField
└── support/
    ├── interfaces.py            # ChipProvider / SupportPackLoader / OptionByteAdapter
    ├── container.py             # 轻量 DI 容器（单实例 + 有序集合）
    ├── cmsis_pack.py            # CMSIS-Pack 加载器（封装 pyOCD CmsisPack）
    ├── registry.py              # 支持包 + Profile + Adapter 注册/匹配
    ├── chip_catalog.py          # 兼容 ChipDatabase 查询接口的 PackChipDatabase
    ├── pack_manager.py          # 用户支持包目录导入/移除
    ├── paths.py                 # 用户目录 / 内置 Profile 定位
    ├── plugins.py               # 用户 Adapter 插件加载
    ├── bootstrap.py             # 组合根（依赖注入装配）
    └── adapters/
        ├── base.py
        ├── generic.py           # Profile 驱动的 memory_mapped / register_sequence
        ├── stm32f4.py
        ├── stm32h7.py
        ├── at32f455.py
        └── gd32h7.py
```

GUI（`main_window.py`、`option_bytes_dialog.py`）只依赖 `ChipDatabase` 风格接口
和 `OptionByteAdapter` 协议；具体芯片实现由 `bootstrap.py` 注入。

## 扩展新芯片/支持包

新增一个芯片家族通常只需三步，不需要修改主窗口或选项字节对话框：

1. 在 `support/adapters/` 新增 Adapter 类，实现：
   - `adapter_id` / `display_name`
   - `supports(chip, profile)`
   - `read(target, chip, profile) -> OptionByteResult`
   - `write(target, chip, profile, words, *, flm_path=None, reset_after=True) -> OptionByteResult`
   - `read_source(chip, profile)`
2. 在 `support/bootstrap.py` 的 `build_container()` 中注册：
   ```python
   container.register_collection_item(OptionByteAdapter, MyChipAdapter())
   ```
3. 在 `profiles/<Vendor>/<Series>/` 添加 Profile JSON/JSONC（目录按厂商/系列分组，
   模板见 `profiles/_template.jsonc`）。仅基础烧录/UID/AP
   （无选项字节适配器）时，只需：
   ```json
   {
     "schema_version": 2,
     "id": "my_family_basic",
     "packs": ["VendorName.MY_FAMILY_DFP"],
     "match": {
       "vendors": ["VendorName"],
       "families": ["MY_FAMILY_*"]
     },
     "uid": {"address": "0x1FFF0000", "length_bytes": 12},
     "ap": 0
   }
   ```
   这种 Profile 不需要新增 Adapter 代码，也不需要修改 GUI。

4. 需要选项字节功能时，在 Profile 中增加 `adapter` 与 `option_bytes`：
   ```json
   {
     "schema_version": 2,
     "id": "my_family_opt",
     "packs": ["VendorName.MY_FAMILY_DFP"],
     "adapter": "my_chip_adapter_id",
     "match": {
       "vendors": ["VendorName"],
       "families": ["MY_FAMILY_*"],
       "models": ["MY_DEVICE_*"]
     },
     "uid": {"address": "0x1FFF0000", "length_bytes": 12},
     "ap": 0,
     "option_bytes": [
       {
         "name": "OPT0",
         "description": "选项字 0",
         "width_bits": 32,
         "offset": "0x00",
         "stores_complement": false,
         "fields": [
           {"name": "RDP", "type": "enum", "bit_range": [15, 8],
            "default": "0xAA", "description": "读保护级别",
            "choices": [{"value": "0xAA", "description": "Level 0"}]}
         ]
       }
     ]
   }
   ```
   - `offset` 可用于内存映射型选项字节（按字节相对基地址，8 位且
     `stores_complement=true` 表示 1 字节值 + 1 字节反码）。
   - 寄存器型适配器由 Adapter 自行定义 word 顺序；Profile 的 `option_bytes`
     顺序即为传给 Adapter 的 `words` 顺序。
   - `bit_range` 使用 `[高位, 低位]` 对（单 bit 也写 `[n, n]`）；`width_bits`
     为每个 option word 的位宽（8/16/32，单位 bit）。
   - 字段 `type` 为 `enum` / `bool` / `integer`；旧 `edit` 值兼容并归一化为
     `integer`。
   - `match` 支持 `*`/`?` 通配符，匹配 `vendor`/`vendor_name`、`series`/`family`、
     `model`；`models` 替代旧 `devices`/`device`。
   - `adapter` 省略时，芯片仅提供基础烧录能力，选项字节入口会被禁用并提示原因。

5. 大多数选项字节协议不需要新写 Adapter，直接使用内置的两个 Profile 驱动 Adapter：
   - `"adapter": "memory_mapped"`：选项字节位于内存映射区域（支持值+反码布局），
     由 Profile 的 `memory_mapped` 段描述基址/大小/写入布局/寄存器操作序列，
     可选 `program_method: "direct"`（直接写内存，配合 unlock/erase/before_programming/
     after_each_write/after_programming/lock 步骤）或 `"flm"`（用 Pack 中的
     `*_OPT.FLM`/`*_USD.FLM` 擦写）。
   - `"adapter": "register_sequence"`：每个 option word 对应读/写寄存器，由 Profile 的
     `register_sequence.words` 给出 `read_address`/`write_address`/`write_mask`，
     `steps.unlock/write/lock` 给出寄存器序列。

   示例（`register_sequence` 片段）：
   ```json
   {
     "schema_version": 2,
     "adapter": "register_sequence",
     "match": {"vendors": ["Vendor"], "families": ["MY_FAMILY"]},
     "option_bytes": [{"name": "OPT0", "description": "选项字 0",
                       "width_bits": 32, "stores_complement": false, "fields": []}],
     "register_sequence": {
       "words": [{"read_address": "0x40000010", "write_address": "0x40000014",
                  "write_mask": "0xFFFFFFFF"}],
       "guards": [
         {"kind": "field", "field": "RDP", "source": "both", "values": ["0xCC"],
          "message": "拒绝写入不可恢复的 RDP Level 2"}
       ],
       "steps": {
         "unlock": [
           {"op": "write", "address": "0x40000008", "value": "0x45670123"},
           {"op": "wait_until", "address": "0x40000010", "mask": "0x1",
            "value": "0x0", "timeout_seconds": 5}
         ],
         "write": [
           {"op": "write_word", "word_index": 0},
           {"op": "set_bits", "address": "0x40000018", "bits": "0x2"},
           {"op": "check", "address": "0x40000010", "mask": "0x40000000", "value": "0x0",
            "message": "选项字节修改错误"}
         ],
         "lock": [{"op": "set_bits", "address": "0x40000018", "bits": "0x1"}]
       },
       "verify_readback": true,
       "reset_after_write": true,
       "reset_delay_ms": 100
     }
   }
   ```

   支持的声明式操作：`write`、`write_word`、`set_bits`、`clear_bits`、`wait_until`、
   `check`、`delay`（`duration_ms`）、`nop`、`if`、`repeat`、`for_each`、`read_reg`、
   `set`、`fail`；每个步骤可带 `when_register` / `unless_register` 条件
   （寄存器位匹配），或 `when_expression` / `unless_expression` 安全表达式条件。
   `memory_mapped` 额外支持 `steps` 的 `erase`、`before_programming`、`after_each_write`、
   `after_programming` 和 `write_width_bytes`/`write_scope`/`program_method`/
   `skip_ff_chunks`。
   AT32F435/437 的 USD 只支持 16 位半字编程：写半字时低字节是选项值，硬件自动生成
   反码字节，因此其 Profile 使用 `write_width_bytes: 2`、`write_scope: "option_bytes"` 和
   `skip_ff_chunks: true`，避免改写擦除态 `FF FF` 及固定用户数据区。
   安全守卫 `kind` 支持 `field`（按字段名检查 old/new 值）和 `register_bits`（寄存器位匹配）。

### 安全表达式与动态控制流

Profile 支持一组受限的安全表达式（Python 语法子集，由白名单 AST 解释器求值，
不会执行任意代码）：

- 支持：整数/布尔/字符串常量、变量、算术与位运算（`+ - * // % << >> & | ^ ~`）、
  比较、`and`/`or`/`not`、三元表达式 `a if cond else b`、下标 `chip['series']`、
  列表/元组/字典字面量
- 白名单函数：`int`、`abs`、`min`、`max`、`len`、`bool`、`get`、`range`（≤1024）、
  `read_reg(addr)`、`startswith`、`endswith`、`upper`、`lower`
- 禁止：属性访问、导入、lambda、推导式、任意函数调用、切片、指数运算、
  超长表达式/过大位移/循环次数（步骤总数上限 10000，循环上限 1024）

表达式写法：
- 字段字符串以 `=` 开头表示表达式，例如
  `"address": "=0x52002020 + 4 * bank"`、`"value": "=words[0] & 0xFFFF"`
- `when_expression` / `unless_expression` 直接写表达式，例如
  `"when_expression": "chip['flash_region_count'] > 1"`；寄存器条件使用
  `when_register` / `unless_register`（条件内 `invert` 保留）
- Profile 可在 `register_sequence.variables` 或 `memory_mapped.variables` 中定义
  顺序求值的变量，后续步骤/字条件/守卫表达式可直接引用

步骤示例：
```json
{"op": "repeat", "count": "=chip['flash_region_count']", "var": "bank", "body": [
  {"op": "set", "name": "base", "value": "=0x08000000 + bank * 0x100000"},
  {"op": "write", "address": "=0x52002020 + bank * 0x100", "value": "=words[0] & 0x37FEFFFC"}
]},
{"op": "if", "when_expression": "(read_reg(0x5200201C) & 0x40000000) != 0", "then": [
  {"op": "write", "address": "0x52002024", "value": "0x40000000"},
  {"op": "fail", "message": "选项字节修改错误"}
]}
```

STM32H7 已迁移到 `register_sequence` + 安全表达式：通过 `dual_bank` 变量和
`when_expression` 自动处理单/双 Bank 寄存器，RDP Level 2 通过字段守卫拒绝，回读校验
与 RDP 变化后的特殊处理由表达式控制。STM32F4/F2 仍保留专用 Adapter 作为已验证
路径；社区也可以通过插件注册自定义 Adapter。

社区也可以把 Profile JSON/JSONC 放到用户目录 `profiles/` 下（
`%LOCALAPPDATA%\EmberDAP\profiles` 或 Linux `~/.config/emberdap/profiles`），
无需重新打包程序即可被加载；旧字段/旧值会在加载时自动归一化为 Schema v2。

### Adapter 插件加载

- 用户插件目录：`%LOCALAPPDATA%\EmberDAP\plugins\*.py`（Linux `~/.config/emberdap/plugins/`）
- Python entry point 组：`emberdap.adapters`，entry point 目标应为可调用的
  `register(container)`
- 插件文件需定义 `register(container)`，示例：
  ```python
  from emberdap.support.interfaces import OptionByteAdapter

  class MyAdapter:
      adapter_id = "my_adapter"
      ...

  def register(container):
      container.register_collection_item(OptionByteAdapter, MyAdapter())
  ```
- 插件加载失败不会影响程序启动，错误会记录到运行日志并继续使用内置 Adapter。

## 选项字节适配状态

| 系列 | 读取 | 写入 | 状态 |
|---|---|---|---|
| STM32F4 | FLASH_OPTCR 寄存器 | OPT FLM / AHB-AP OPTCR 流程（RDP 0↔1 解锁） | 已沿用原有 STM32F407xG 实机验证流程；新架构下已实机回读与旧路径一致 |
| STM32H7 | OPTSR/BOOT/PRAR/SCAR/WPSN 寄存器 | **Profile 驱动 `register_sequence` + 表达式**（单/双 Bank 条件与 RDP 守卫均在 Profile JSON 中） | 已迁移到通用 Adapter；FakeTransport 单测通过，**STM32H743II 实机只读与同值写入/校验通过（主 Flash 未变）** |
| AT32F455 | USD 区域（0x1FFFF800，值+反码） | **Profile 驱动 `memory_mapped`**（unlock/erase/编程序列与 FAP 守卫均在 Profile JSON 中） | 已迁移到通用 Adapter；FakeTransport 单测通过，**AT32F455 实机只读与同值写入/校验通过（主 Flash 未变）** |
| AT32F435/437 | USD 区域（0x1FFFC000，16 位半字编程，值+反码） | **Profile 驱动 `memory_mapped`**（unlock/erase/半字编程序列与 FAP 守卫均在 Profile JSON 中） | 已迁移到通用 Adapter；FakeTransport 单测通过，**AT32F437 实机只读与同值写入/校验通过（USD 原始字节与主 Flash 均未变）** |
| GD32H7 | FMC OBSTAT/DCRPADDR/SCRADDR/WP/BTADDR 生效寄存器 | **Profile 驱动 `register_sequence`**（条件解锁/写入/OBSTART/校验与 SPC 守卫均在 Profile JSON 中） | 已迁移到通用 Adapter；FakeTransport 单测通过，**GD32H757ZM 实机只读与同值写入/校验通过（主 Flash 未变）** |

所有 Adapter 都有 FakeTransport 离线单测（`tests/test_support.py`）。
实机测试选项字节前请先备份；修改 RDP/FAP/SPC 等保护位可能触发整片擦除或
不可恢复的锁死（Adapter 已拒绝其中明确不可恢复的 Level 2/高级别保护）。

## 主 Flash 实机验证

除以选项字节测试外，AT32F437ZMT7（4 MB，`AT32F437_4032.FLM`，扇区 1 KB 页 /
4 KB 扇区）已完成主 Flash 全链路测试：

- 全片读取 0x3F0000 字节并保存备份（SHA-256 与写入前一致）
- 扇区擦除 → 校验全 FF → 4 页图案编程 → 回读校验 → 再次擦除 → 原始扇区恢复
  → 全片读取哈希与备份一致
- 整片擦除 `EraseChip` → 校验整个 0x3F0000 区域全为 FF（non-FF = 0）
- 4 MB 全量备份回写（4032 页）→ 复位 → 全片读取 SHA-256 与备份完全一致
- 选项字节 80 字节与 UID 在测试前后保持一致

注意：在 4 MHz SWD 下进行 4 MB 长时连续编程时，曾出现 CMSIS-DAP 底层
`TransferError`；使用 1 MHz 并分批（每批 32 页）重新连接/擦除当前批次扇区后
可稳定恢复。长时全片编程建议使用 ≤1 MHz 或后续在烧录层增加自动重连重试。
可复用的手动脚本位于 `tests/hardware/test_pack_flash_hw.py`。

GD32H757ZM（3840 KB，`GD32H73x_75x_3840KB.FLM`，4 KB 页 / 960 × 4 KB 扇区，
RAM 0x24000000/0xD0000）在 Horco CMSIS-DAP 10 MHz 下也已完成全链路验证：

- 全片读取 0x3C0000 字节并保存备份（SHA-256 一致）
- 扇区擦除 → 编程 4 KB → 回读校验 → 再次擦除 → 原始扇区恢复 → 全片哈希一致
- `EraseChip` 全片擦除 2.69 s，整片读取 non-FF = 0
- 960 页（3840 KB）全量回写 110.6 s → 复位 → 全片读取哈希与备份一致
- 选项字节 80 字节与 UID 保持完全一致

此次测试发现并修复了一个 Cortex-M7 缓存一致性问题：GD32H757 上电后固件会在
短时间窗口内开启 D-Cache/I-Cache；FlashProgrammer 在复位并 halt 后若未关闭缓存，
算法通过 CPU 读取 RAM 缓冲时会命中旧缓存行，导致写入 Flash 的数据出现 32 字节
缓存行粒度的重复错位。现在 `FlashProgrammer.prepare()` 会在运行 FLM 前清除
`SCB->CCR` 的 DC/IC/BP 位，问题已彻底解决。

STM32H743IITx（2048 KB，`STM32H7x_2048.FLM`，1 KB 页 / 16 × 128 KB 扇区，
RAM 0x24000000/0x80000，CCR=0x00070200 同样启用了缓存）也在 Horco 10 MHz 下
完成全链路验证：

- 全片读取 0x200000 字节 8.2 s，备份 SHA-256：
  `8cddf9aa84d25262cbfc3a2eb9f3f8c667a7ca8fb9af43f40b6708586ecef66f`
- 扇区擦除 2.69 s → 编程 128 KB 并校验 9.85 s → 再次擦除 2.43 s → 原始扇区恢复
  → 全片读取 SHA-256 一致
- `EraseChip` 全片擦除 25.22 s，整片读取 non-FF = 0
- 2048 页（2048 KB）全量回写 157.8 s → 复位 → 全片读取 7.8 s，SHA-256 一致
- 选项字节与 UID 全程保持不变

AT32F455CET7（实际识别为 512 KB 版本：`F_SIZE=0x200`、`DEBUG_IDCODE=0x700632C6`，
`AT32F455_512.FLM`，1 KB 页 / 256 × 2 KB 扇区，RAM 0x20000000/0x24000）也在
Horco 10 MHz 下完成全链路验证：

- 全片读取 0x80000 字节 1.7 s，备份 SHA-256：
  `8ee2545bd17d8ea0c758a4042492360ed5fc2d4e7eb701ab172fb9e09beff5d1`
- 扇区 `0x0807F800` 擦除 0.27 s → 编程 2 KB 并校验 0.27 s → 再次擦除时遇到
  `TargetError: target lockup`，**自动重连/重试机制实际触发并成功恢复**（1/3）
  → 原始扇区恢复 → 全片哈希一致
- `EraseChip` 全片擦除 0.36 s，整片读取 non-FF = 0
- 512 页（512 KB）全量回写 51.4 s → 复位 → 全片读取 1.9 s，SHA-256 一致
- 选项字节与 UID 全程保持不变

STM32F407ZG（1024 KB，`STM32F4xx_1024.FLM`，1 KB 页 / 12 扇区（4×16 KB、
1×64 KB、7×128 KB），RAM 0x20000000/0x20000）在 Horco 10 MHz 下完成全链路验证：

- 全片读取 0x100000 字节 4.1 s，备份 SHA-256：
  `af3e6aab5608488b141701bffa0b89003f45a6469979de8a53da78b926caec53`
- 最后 128 KB 扇区 `0x080E0000` 擦除 2.60 s → 编程 128 KB 并校验 7.63 s →
  再次擦除 2.59 s → 原始扇区恢复 → 全片哈希一致
- `EraseChip` 全片擦除 15.21 s，整片读取 non-FF = 0
- 1024 页（1024 KB）全量回写 83.5 s → 复位 → 全片读取 3.7 s，SHA-256 一致
- 选项字节与 UID 全程保持不变（OPTCR=`0x0FFFAAED`，选项字节 `ed aa ff 0f`）

至此五块开发板均已在 Horco 10 MHz 下完成主 Flash 的读取、扇区擦除/编程/校验/
恢复、`EraseChip` 及全量备份回写恢复验证。

## FlashProgrammer 自动重连与分块重试

- `CmsisDapProbe.reconnect()`：保存探针 UID、接口和速率，关闭并重新打开同一探针
  后重连；`CortexMTarget.reconnect()` 同步清空 MEM-AP 缓存状态。
- `FlashProgrammer(..., retries=3, reconnect=None, log=None)`：
  - `erase_chip` / `erase_sector` / `erase_sectors`：通信失败自动重连并从当前
    未完成扇区继续重试
  - `program_pages`：通信失败自动重连，擦除失败页所在扇区并从该扇区首页回滚重放，
    避免把半写页/被擦除扇区后的数据留成脏状态
  - `verify_page`：读取校验失败自动重连重试
  - 重试过程通过 `log` 回调输出到 GUI 运行日志/硬件测试日志
- 单元测试覆盖 EraseChip 重连、EraseSectors 断点续擦、ProgramPage 半写页扇区
  回滚重放、VerifyPage 重连重读，以及运行 FLM 前关闭 D-Cache/I-Cache。
