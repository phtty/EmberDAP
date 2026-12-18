# GUI 离线回归测试

这些脚本在无真实目标板的情况下运行，使用 Qt 的 `QTest` 模拟键盘/鼠标操作，
并对文件对话框、消息框、硬件任务和模态对话框做 mock；截图按需输出到
`build/ui-evidence/`（不会在导入测试模块时创建目录）。

## 运行环境与夹具

- 运行环境：项目 `.venv`（PySide6 6.x），推荐设置
  `$env:PYTHONPATH=''`、`$env:PYTHONIOENCODING='utf-8'`，直接执行
  `.venv\Scripts\python.exe tests\gui\<test>.py`。
- 公共路径/夹具定义在 `_common.py`；它在导入时无副作用（不创建目录、
  不写用户配置）。
- 每个脚本通过 `support_fixtures.fixture_home()` 创建隔离的临时 `EMBERDAP_HOME`：
  - 自动复制 `tests/fixtures/packs/STMicroelectronics.EmberTestSTM32F4_DFP.1.0.0.pack`
    到临时 `packs/`，因此 `MainWindow()` 默认加载夹具设备
    `STM32F407xG` / `STM32F407ZG` / `STM32F407MULTI`（含主算法 1024 KB / 512 KB 与 OPT FLM）；
  - 将 `emberdap.gui.main_window.QSettings` 重定向到临时 INI 文件，不读写真实用户
    QSettings（注册表/INI）且测试持久化时显式 `sync()`；
  - 退出/异常时恢复 `EMBERDAP_HOME` 等环境变量并删除临时目录；
  - 空态测试使用 `fixture_home(with_pack=False)` 的独立空 home。
- 小型测试固件 `sample-a.bin` / `sample-b.bin` 与最小 FLM 位于 `tests/fixtures/`。
- 截图统一使用控件/窗口 `grab()`（不抓取整屏），脚本间使用不同文件名避免覆盖。

## 脚本清单

- `test_all_controls.py`：主窗口及离线对话框全部控件遍历与交互覆盖（含 `OptionBytesDialog`）
- `test_search_typing.py` / `test_search_popup_ui.py`：搜索框真实键盘输入、候选弹窗、通配符匹配与鼠标选择
- `test_hex_tabs.py` / `test_hex_open_flow.py`：多文件标签页、HEX/BIN 读写、分组/大端与关闭
- `test_elf_axf_ui.py`：ELF/AXF 段解析、无基址打开、HEX 导出与分散段保护
- `test_base_tabclose.py`：基址输入框 `0x` 前缀兼容与标签关闭按钮
- `test_combined_ui.py`：主题切换、搜索、品牌标题、工具栏项检查
- `test_combo_popup.py`：下拉框下方展开、限高与滚动条
- `test_small_screen.py` / `test_screens.py`：默认窗口尺寸、小分辨率/小屏布局与截图
- `test_ui_fixes.py`：扇区勾选框、帮助菜单与主题图标
- `test_license.py`：许可证对话框与 `pyproject.toml` 元数据
- `test_logo.py`：Logo 资源、应用图标、主题自适应背景水印、窗口标题栏 Logo 与 QSettings 隔离
- `test_i18n_ui.py`：运行时中英文切换、打开对话框实时重翻译、语言包热加载/错误回退/新增语言与设置持久化
- `test_algo_switch.py`：夹具多算法设备（1024 KB / 512 KB）切换与扇区表更新
- `test_dialogs.py` / `test_dialogs2.py` / `test_ob_unlock_ui.py`：选项字节（Profile + stm32f4 适配器）、
  RDP 预置解锁、RTT/JScope/量产对话框冒烟
- `test_option_bytes_columns.py` / `test_table_separators.py`：选项字节列宽分配与浅色/深色表格分隔线
- `test_auto_reset_setting.py`：自动复位设置持久化、量产参数传递与临时 INI 隔离
- `test_support_packs_ui.py`：夹具支持包单文件/目录导入、移除、主窗口 Pack 模式与空态
- `test_support_packs_remove.py`：支持包表格多选与多选移除/失败提示（桩管理器）
- `gui_smoke.py`：夹具环境下主窗口启动与截图冒烟
