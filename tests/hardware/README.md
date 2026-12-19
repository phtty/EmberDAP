# 真实硬件验证脚本（慎用）

这些脚本会连接真实的 CMSIS-DAP 探针并读写/擦除目标芯片 Flash 或选项字节，
不属于自动回归测试，请务必先确认已备份、目标板型号和脚本内的参数。

所有脚本均使用 **Pack 模式**：通过 `SupportPackManager().database()` 读取用户
已导入的 CMSIS-Pack，并依据匹配的 Profile / Adapter 解析芯片、FLM 与选项字节
能力；不依赖仓库内内置芯片数据库或开发机绝对路径。运行前请先在 GUI 的
“设置 → 芯片支持包”中导入对应厂商的 `.pack`（例如 `Keil.STM32F4xx_DFP`）。

包含的脚本：

- `test_pack_flash_hw.py`：主 Flash 整片读取/备份、扇区擦写/恢复或整片擦除
  + 回写恢复，并校验选项字节未变（结束前打印 UID）。
  参数：`--model <型号>`、`--mode sector|full`、`--clock <Hz>`、
  `--probe <唯一ID>`、`--evidence-dir <目录>`（默认 `build/hw-evidence`）。
- `test_option_bytes_hw.py`：STM32F4 选项字节读取、同值写入、切换 `nRST_STOP`
  并恢复原始选项字节。
  参数：`--model <型号>`（默认 `STM32F407ZG`）、`--clock <Hz>`、
  `--probe <唯一ID>`、`--backup <整片备份文件>`（可选，用于校验主 Flash 未变）。
- `test_rdp_roundtrip.py`：STM32F4 RDP Level 0 → Level 1 → Level 0 读保护往返
  测试（解锁会触发整片擦除，执行前务必备份，测试结束后需自行从备份恢复主 Flash 固件）。
  参数：`--model <型号>`（默认 `STM32F407ZG`）、`--clock <Hz>`、`--probe <唯一ID>`。

示例：

```powershell
.\.venv\Scripts\python.exe tests\hardware\test_pack_flash_hw.py --model AT32F437ZMT7 --mode sector --clock 4000000
.\.venv\Scripts\python.exe tests\hardware\test_option_bytes_hw.py --model STM32F407ZG --clock 1000000
```

Linux（先按 README 安装 `packaging/99-emberdap.rules` 并确认 `emberdap probes` 或
`.venv/bin/python -m emberdap probes` 能枚举探针）：

```bash
.venv/bin/python tests/hardware/test_pack_flash_hw.py --model AT32F437ZMT7 --mode sector --clock 4000000
.venv/bin/python tests/hardware/test_option_bytes_hw.py --model STM32F407ZG --clock 1000000
```
