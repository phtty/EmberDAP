# 真实硬件验证脚本（慎用）

这些脚本会连接真实的 CMSIS-DAP 探针并读写/擦除目标芯片 Flash 或选项字节，
不属于自动回归测试，请务必先确认已备份、目标板型号和脚本内的路径。

原开发过程中使用的目标板为 STM32F407xG（1 MB Flash）+ Horco CMSIS-DAP v2，
脚本中的备份文件/证据路径指向开发机的 `../EmberDAP-legacy/work/daplink-utility/evidence/`；
在其他机器运行时需要先修改这些路径。

包含的脚本：
- `backup_flash.py` / `save_true_backup.py`：整片 Flash 备份
- `recover_flash.py`：将备份恢复回目标板
- `flash_test.py` / `test_full_flash.py`：整片擦除/编程/校验测试
- `test_option_bytes_hw.py`：选项字节读写测试（会恢复原始选项）
- `test_rdp_roundtrip.py`：RDP Level 0→1→0 读保护往返测试（会触发整片擦除）
- `test_rtt_hw.py` / `test_jscope_hw.py`：RTT/JScope 实机采样测试
- `test_real_sector.py`：真实扇区擦写校验测试

历史探索/一次性诊断脚本已归档到开发工作区
`../EmberDAP-legacy/work/daplink-utility/archive-scripts-20261217.zip`（不纳入本仓库）。
