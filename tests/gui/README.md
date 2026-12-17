# GUI 离线回归测试

这些脚本在无真实目标板的情况下运行，使用 Qt 的 `QTest` 模拟键盘/鼠标操作，
并对文件对话框、消息框、硬件任务和模态对话框做 mock；截图输出到
`build/ui-evidence/`。

- 运行环境：项目 `.venv`（PySide6 6.x），可直接用 `.venv\Scripts\python.exe` 执行。
- 公共路径定义在 `_common.py`；小型测试固件位于 `tests/fixtures/`。
- 覆盖情况：
  - `test_all_controls.py`：主窗口及对话框全部控件遍历与交互覆盖
  - `test_search_typing.py`：搜索框真实连续键盘输入、候选选择、外部点击关闭
  - `test_hex_tabs.py` / `test_hex_open_flow.py`：多文件标签页、HEX/BIN 读写与关闭
  - `test_elf_axf_ui.py`：ELF/AXF 段解析、无基址弹窗打开、HEX 导出与分散段保护
  - `test_base_tabclose.py`：基址输入框 0x 前缀兼容与标签关闭按钮
  - `test_combined_ui.py`：主题切换、搜索、品牌标题、工具栏项检查
  - `test_combo_popup.py`：下拉框下方展开、限高与滚动条
  - `test_small_screen.py`：小分辨率窗口布局
  - `test_ui_fixes.py`：勾选框、工具栏图标与帮助菜单等专项回归
  - `test_license.py`：许可证对话框与元数据
  - `test_dialogs.py` / `test_dialogs2.py` / `test_algo_switch.py` / `gui_smoke.py`：对话框与算法切换冒烟
