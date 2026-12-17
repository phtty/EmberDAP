# 芯片支持包与选项字节适配架构

## 目标

EmberDAP 使用 **标准 CMSIS-Pack（`.pack`）** 获取厂商/系列/型号、内存映射、
烧录 FLM 算法和 SVD，用 **侧载 Option Profile（`profiles/**/*.json`）**
描述 CMSIS-Pack 标准未包含的选项字节字段、存储布局、UID 地址和 AP 索引，
再由可注入的 **OptionByteAdapter** 完成各芯片家族特有的选项字节读写。

当前收缩支持的芯片系列：

| 厂商 | 系列 | Option Profile | Adapter |
|---|---|---|---|
| STMicroelectronics | STM32F4 | `profiles/stm32f4/*.json` | `stm32f4` |
| STMicroelectronics | STM32H7 | `profiles/stm32h7/stm32h7_opt.json` | `stm32h7` |
| ArteryTek | AT32F455 | `profiles/at32f455/at32f455_usd.json` | `at32f455` |
| GigaDevice | GD32H7 | `profiles/gd32h7/gd32h7_opt.json` | `gd32h7` |

其他型号即使存在于导入的 CMSIS-Pack 中，也只有当它们匹配某个 Profile 且
对应 Adapter 支持时才会出现在可选芯片列表中。

## 使用流程

1. 从芯片厂商/Keil/Arm 官方渠道下载 CMSIS-Pack（`.pack`）。
2. 打开 EmberDAP 的 **设置 → 芯片支持包(&P)...**，点击“导入支持包(.pack)”。
3. 支持包被复制到用户目录：
   - Windows：`%LOCALAPPDATA%\EmberDAP\packs`
   - Linux：`~/.config/emberdap/packs`
   - macOS：`~/Library/Application Support/EmberDAP/packs`
4. 解析得到的 FLM 缓存在同目录 `cache/` 下；程序目录和源码仓库不保存厂商 Pack。
5. 未导入任何支持包时，程序回退到原有 `assets/` 参考数据（用于回归对照）；
   `assets/` 暂未删除，后续确认 Pack 流程和选项字节适配稳定后再移除。

## 模块结构

```text
src/daplink_rewrite/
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
    ├── bootstrap.py             # 组合根（依赖注入装配）
    └── adapters/
        ├── base.py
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
3. 在 `profiles/<family>/` 添加 Profile JSON，至少包含：
   ```json
   {
     "adapter": "my_chip_adapter_id",
     "match": {
       "vendors": ["VendorName"],
       "families": ["MY_FAMILY_*"],
       "devices": ["MY_DEVICE_*"]
     },
     "uid": {"addr": "0x1FFF0000", "size": 12},
     "ap": 0,
     "option_bytes": [
       {
         "name": "OPT0",
         "size": 32,
         "offset": "0x00",
         "requires_inverse": false,
         "fields": [
           {"name": "RDP", "type": "enum", "bits": [15, 8], "default": "0xAA",
            "options": [{"data": "0xAA", "desc": "Level 0"}]}
         ]
       }
     ]
   }
   ```
   - `offset` 可用于内存映射型选项字节（按字节相对基地址，8 位且
     `requires_inverse=true` 表示 1 字节值 + 1 字节反码）。
   - 寄存器型适配器由 Adapter 自行定义 word 顺序；Profile 的 `option_bytes`
     顺序即为传给 Adapter 的 `words` 顺序。
   - `bits` 使用 `[高位, 低位]` 对；`size` 为每个 option word 的位宽（8/16/32）。
   - `match` 支持 `*`/`?` 通配符，匹配 `vendor`/`vendor_name`、`series`/`family`、
     `model`。

社区也可以把 Profile JSON 放到用户目录 `profiles/` 下（
`%LOCALAPPDATA%\EmberDAP\profiles` 或 Linux `~/.config/emberdap/profiles`），
无需重新打包程序即可被加载。

## 选项字节适配状态

| 系列 | 读取 | 写入 | 状态 |
|---|---|---|---|
| STM32F4 | FLASH_OPTCR 寄存器 | OPT FLM / AHB-AP OPTCR 流程（RDP 0↔1 解锁） | 已沿用原有 STM32F407xG 实机验证流程；新架构下已实机回读与旧路径一致 |
| STM32H7 | OPTSR/BOOT/PRAR/SCAR/WPSN 寄存器 | FLASH_KEYR/OPTKEYR + *PRG + OPTSTART 流程，按单/双 Bank 跳过不存在的 Bank2 寄存器 | 依据 ST HAL/参考手册与 SVD 实现，**待 H7 开发板实机验证** |
| AT32F455 | USD 区域（0x1FFFF800，值+反码） | FLASH_UNLOCK/USD_UNLOCK + USD 擦除/编程寄存器流程；拒绝高级别保护 | 依据 Artery 参考手册与官方固件库实现，**待 AT32F455 开发板实机验证** |
| GD32H7 | FMC OBSTAT/DCRPADDR/SCRADDR/WP/BTADDR 生效寄存器 | FMC KEYR/OBKEY + MDF 寄存器 + OBSTART；拒绝高级别 SPC | 依据 GD32H7 官方 FMC 驱动/头文件与 SVD 实现，**待 GD32H7 开发板实机验证** |

所有 Adapter 都有 FakeTransport 离线单测（`tests/test_support.py`）。
实机测试选项字节前请先备份；修改 RDP/FAP/SPC 等保护位可能触发整片擦除或
不可恢复的锁死（Adapter 已拒绝其中明确不可恢复的 Level 2/高级别保护）。
