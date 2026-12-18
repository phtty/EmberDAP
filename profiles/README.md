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

## 历史资产自动转换（Schema v2）

本目录中 `opt_*.json`、`base_*.json` 由 Git 历史 `25bf9f7` 的旧逆向资产
`assets/chips_db.json` 与 `assets/json/*.json` 批量转换而来；上述 12 个手工
Profile 保持原样（未修改，自动转换时跳过对应系列）。

### 转换结果

- 有效旧选项 JSON：184 个（排除 `assets/json/AIR32F10X_OPT.json__dup1`、
  `STM32F0x0_OPT.json__dup1`、`Untitled-1.json`、`cn_names.json`）。
- 生成 **401** 个文件（总计 413 个 Profile，含 12 个手工 Profile）：
  - 选项字节 Profile：248 个（`adapter: memory_mapped` 247 个、
    `adapter: stm32f4` 1 个，即 STM32F2 系列）；
  - 系列基础 Profile：60 个（`match.vendors + families`，带一致有效 `uid`，无 Adapter）；
  - 厂商基础 Profile：93 个（仅 `match.vendors`，放 `profiles/<厂商>/Base/`）。
- 目录布局：`profiles/<厂商>/<系列>/<id>.json`；`id` 与文件名 stem 相同且全局唯一，
  只含 `[A-Za-z0-9_.-]`；厂商目录沿用 `STMicroelectronics` / `ArteryTek` /
  `GigaDevice`，其他厂商取旧 vendor 括号前的 ASCII 前缀并规范化为安全目录名；
  系列目录去除尾部 `" Series"` 并规范化；厂商基础 Profile 放 `Base/`。
- 转换脚本位于 gitignored 的 `build/convert_legacy_profiles.py`，生成结果确定性；
  可用 `python build/convert_legacy_profiles.py` 重新生成。

### 匹配规则

- `match.vendors`：默认使用 `<旧vendor前缀>*`（同时匹配旧显示名如
  `STM32(意法半导体)` 与 CMSIS-Pack 原始 vendor 名如 `STM32`）。为避免大小写
  不敏感前缀冲突（`AIR` 与 `Airtouch`），这两个厂商改用显式
  `[旧显示名, 前缀]` 两个模式。
- 同一 `(vendor, series)` 旧数据中只有一个可转换配置且没有无配置行/缺失配置时，
  采用 `families: [series]` 广泛覆盖该系列；同系列有多个配置（含旧数据缺失 JSON
  或 `obconfig` 为空的型号）时使用 `models` glob 精确区分。旧型号中的小写 `x`
  转为 `?` 并追加 `*`（例如 `AT32F403xC` → `AT32F403?C*`）。
- 已由手工 Profile 覆盖的系列跳过旧配置转换：
  `STM32F4 Series`、`STM32H7 Series`、`AT32F43x Series`、`AT32F45x Series`、
  `GD32H7*`。
- 依据当前 CMSIS-Pack 名称修正少量旧系列名（目录仍保留旧系列名，README/Profile
  `register_notes` 中记录映射）：
  - `GigaDevice / GD32C1xx Series` → `families: [GD32C10x Series, GD32C11x Series]`；
  - `GigaDevice / GD32F4xx Series` → `families: [GD32F4xx Series, GD32F403 Series]`
    （`GD32F403_OPT` 通过 models glob 覆盖当前独立 `GD32F403 Series` pack）；
  - `GigaDevice / GD32F5xx Series` 系列基础 → `families: [GD32F527 Series]`。
- 匹配具体度依次为：手工/带 models 的选项 Profile > 单系列选项 Profile >
  系列基础 Profile（1 family）> 厂商基础 Profile；已用合成设备与本地支持包
  验证无同具体度冲突，手工 Profile 未被抢占。
- 冲突处理：旧 HK32F030Mxx 配置的 `HK32F0301M?4??*` 通配会覆盖更具体的
  `HK32F0301MxxC_OPT` 型号，转换时已从前者 models 中移除该重叠 glob 并记录。

### 布局与字段修复规则

- 旧 `option_bytes[].size` → `width_bits`（8/16/32）；`requires_inverse` →
  `stores_complement`，但 Schema 仅允许 8 位选项字节带反码，16/32 位的旧
  `requires_inverse` 置 `false` 并记录（`complement_non8`，共 102 处）。
- `offset` 按旧顺序累加：8 位反码占 2 字节，否则占 `width_bits // 8` 字节；
  `memory_mapped.size_bytes` 覆盖全部偏移，`base_address` 取旧顶层 `address`。
  普通转换 Profile 固定 `program_method: "flm"`、`erase_with_flm`、
  `verify_readback`、`reset_after_write`、`reset_delay_ms: 100`，并生成中文
  `read_source_label` / `write_result_note`。
- 旧 `bits` 单比特展开为 `[n,n]`，多比特排序为 `[msb,lsb]`；`edit` → `integer`；
  `bool`/`enum` 保持并确保 `choices` 非空、默认值在 choices 中；越界默认值按位宽
  钳制；非法/越界字段、重叠字段、非法 choices 被丢弃并记录。
- 字段名：保持合法 Unicode 标识符（如 `保留`）；非法字符替换为 `_`（前后缀/
  关键字修正），Profile 内全局重名自动追加 `_2`、`_3`…；选项字重名同样追加后缀；
  全部字段被丢弃的空选项字跳过并记录。
- STM32F2 特例：旧 `STM32F2xx_OPT.json` 含 4 个重复的 `保留` 占位选项字，剔除后
  恰好剩 `RDP_USER` + `nWPR` 两个 16 位字，与 STM32F4 `FLASH_OPTCR` 语义一致，
  因此使用 `adapter: stm32f4` + 顶层 `address: 0x1FFFC000`，不写 `offset` 与
  `memory_mapped`。
- `uid`：仅当该 Profile 对应旧数据行的 UID（`addr`/`size`）全部一致且有效
  （`addr > 0`、不是 `0xFFFFFFFF`、`size > 0`）时写入；248 个选项 Profile 中
  109 个带 `uid`，其余省略并记录。
- 安全守卫：对字段名含 `RDP`/`FAP`/`SPC` 且 choice 描述含
  `不可恢复`/`永久`/`完全保护`/`Level 2`/`锁死`/`无法解除`/`等级 2`/`慎用`
  的值，在 `memory_mapped.guards` 生成 `field` 守卫（`source: "both"`），
  共 96 个 Profile、105 条 guard 记录，拒绝写入最高保护等级值。`adapter: stm32f4`
  不支持 `memory_mapped.guards` 段，故 STM32F2 的 RDP `0xCC` 未生成守卫（见限制）。

### 修复统计（按旧配置去重统计）

| 修复/丢弃项 | 数量 | 说明 |
|---|---:|---|
| `rename_invalid_ident` | 14 | 非法字段名替换为合法标识符（如 FCM32/HK32 含空格/括号/长描述字段名） |
| `rename_duplicate_field` | 458 | Profile 内重名字段追加 `_2` 等后缀（如 DATA0/DATA1 旧重名、多组 `保留`） |
| `rename_option_word` | 273 | 重名选项字追加 `_2` 等后缀（如多个 `保留` 字） |
| `drop_reserved_placeholder_word` | 4 | STM32F2 重复的 `保留` 占位选项字 |
| `complement_non8` | 102 | 16/32 位 `requires_inverse` 置 false |
| `default_clamp_high` | 28 | 旧默认值超出位宽钳制到最大值（如 QSPIKEY 65535→0xFF、IWDG_RL_IV→0xFFF） |
| `drop_field_out_of_range` | 9 | 位域越界字段丢弃（如 `[32,0]`@32 位、`[31,16]`@16 位） |
| `drop_field_overlap` | 4 | 同选项字内重叠字段丢弃（CIU32L061/HK32ASPIN/JS32M040） |
| `drop_choice_out_of_range` | 8 | 超出字段位宽的 choice 丢弃 |
| `drop_choice_duplicate` | 1 | 重复 choice 值丢弃 |
| `drop_empty_option_word` | 9 | 字段全部非法的空选项字跳过 |
| `remove_overlapping_model_glob` | 1 | HK32F0301MxxC 重叠 glob 冲突修正 |
| `profiles_with_guards` / `total_guard_entries` | 96 / 105 | 不可恢复保护值守卫（`guards_skipped_stm32f4 = 1`） |

### 跳过与未转换项

- 坏地址配置跳过：`HC32F460_OPT.json`（`address=0x00000000`，HC32F4xx 2 行）；
  `STM32H723-33-25-35-30_OPT.json`（`address=0xFFFFFFFF`，STM32H7 23 行，且
  STM32H7 Series 已由手工 Profile 覆盖）。
- 已覆盖系列旧配置跳过（共 5 个系列、84 行）：STM32F4 8 个配置、
  STM32H7 1 个、AT32F43x 1 个、AT32F45x 1 个、GD32H7xx 1 个。
- `chips_db.json` 引用但 `assets/json/` 缺失的旧配置 30 个（56 行），如
  `APM32F00x_OPT.json`、`APM32F402/403/465xx_OPT.json`、`PY088xx_OB.json`、
  `PY32M*_OPT.json`、`BS32F*_OPT.json` 等；对应系列仅由系列/厂商基础 Profile
  提供基础烧录与 UID（若 UID 一致）。
- 旧 `assets/json/` 中未被 `chips_db.json` 引用的 6 个文件：
  `MM32L0180_OPT.json`、`MS32F0xx_OPT.json`、`STM32F0xx_OPT.json`、
  `STM32H742-43-53-50_OPT.json`、`STM32H7A3-B3-B0_OPT.json`、
  `STM32H7x5-7x7_OPT.json`（后三者地址为 `0xFFFFFFFF`），未转换。
- 系列基础 Profile 跳过 460 个 UID 不一致或无效的系列。

### 验证结果与已知限制

- 严格校验：全部 413 个 Profile 通过当前 `load_option_config()`（`ProfileError`
  0 个）；`tests/test_profile_library.py` 覆盖逐文件加载、ID/文件名唯一、目录布局、
  手工 Profile 哈希不变、典型 Profile 修正、合成设备匹配/优先级/无冲突、守卫。
- 匹配覆盖（测试时当前本地支持包快照经并行精简 Pack 存储迁移后为 84 包 /
  5421 设备；迁移前 106 包 / 6251 设备也已完成分析）：变更前手工 12 Profile
  匹配 672 设备，变更后 5421/5421 设备全部匹配、同具体度冲突 0、手工 Profile
  仍命中 672 设备且未被抢占、其中 3264 台设备具备选项字节 Adapter 能力。
  新覆盖的典型系列包括 ARTERY AT32F40x、GigaDevice GD32F10x/F30x/F4xx/
  GD32C10x/GD32C11x/GD32F403、STM32F0/F1/F2/F3/F7/G0/G4/L0/L1/L4 等。
- 性能：413 个 Profile 严格加载约 0.9 s；`SupportPackManager().database()`
  全量构建约 10.8 s（手工 12 Profile 基线约 2.6 s，增量主要来自逐设备匹配
  413 个 Profile）；为保持 `厂商/系列/` 目录 1:1 定位清晰，未合并同内容跨系列
  Profile（后续如需可合并 Holtek 等重复布局以减少文件数）。
- 自动转换 Profile 使用通用 FLM 写入流程，**未逐型号实机验证**；写入前请
  核对器件手册与 `uid`/地址/保护位语义。
- 16/32 位旧 `requires_inverse` 无法在 Schema v2 表达，已置 `stores_complement:
  false`；若实际器件要求反码存储需人工确认。
- 旧数据中字段全部无效而被跳过的选项字会使后续偏移按紧凑布局重排，相关型号
  需核对实际寄存器偏移；`enum/bool` 无效时转换器会补充默认 choice 或退化为
  integer（本次旧数据未触发）。
- `adapter: stm32f4` 的 STM32F2 Profile 无法携带 `guards`（Schema 限制）；
  RDP `0xCC` 仍在 choices 中，界面写入前需人工确认。
- 旧数据 `STM32WB55x_35x_M4_OPT` 同系列存在无 `obconfig` 行，因此仅按旧型号
  glob 匹配 WB55x/35x；其他 STM32WB 型号回落到带 UID 的系列基础 Profile。
- 系列名映射依赖当前 CMSIS-Pack 命名（如 GD32C10x/C11x、GD32F403、
  GD32F527）；若厂商后续 Pack 改名，需同步调整对应 `match`。
