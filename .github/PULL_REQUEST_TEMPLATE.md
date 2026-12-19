## 变更说明

<!-- 简要说明本次修改的内容与目的 -->

## 芯片适配 / Profile 贡献（如适用）

- 厂商 / 系列 / 型号：
- CMSIS-Pack 名称与版本：
- 支持级别（勾选）：
  - [ ] 基础烧录 / 擦除 / 校验 / 读取 / UID
  - [ ] 选项字节读取与写入
  - [ ] 专用 OptionByteAdapter / 插件
  - [ ] 自定义 FLM / 外部 Flash 映射
- 测试与验证：
  - [ ] 已运行相关单元测试与 GUI 测试
  - [ ] 已在真实硬件验证（请填写芯片型号、探针型号、时钟频率、验证步骤与结果）：
- 已知限制 / 注意事项：

## 检查清单

- [ ] 未提交厂商 CMSIS-Pack 原始压缩包或不具备分发许可的 FLM 文件
- [ ] 新增 Profile 通过严格 Schema v2 校验，`id` 与文件名唯一
- [ ] 涉及 RDP/FAP/SPC 等危险保护位时已配置 `guards` 或说明人工确认流程
- [ ] 已补充或更新相关测试
- [ ] 已运行 `scripts/check_i18n.py` 与单元测试（`python -m unittest discover -s tests -p "test_*.py"`）
- [ ] 涉及 GUI 时已在 Linux 无显示环境（`tests/gui/run_all.py --platform offscreen`）或 Xvfb/XCB 下验证
- [ ] 涉及打包脚本/平台代码时已运行 `scripts/build.py` 并通过 `--verify-only`
- [ ] 已更新相关文档与 `CHANGELOG.md`（如适用）
