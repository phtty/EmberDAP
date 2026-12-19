# 更新日志

## [1.0.1] - 2026-12-19

### 改进
- 应用 Logo 更换为矢量 DAPLink 形象（`assets/branding/logo.svg` 与根目录 `logo.svg`），重新生成 `logo.png`、圆角底板 `logo-app.png`、7 帧 `logo.ico`、根目录 `logo.jpg` 预览与 Linux 桌面图标；原徽标继续作为主窗口低对比度背景水印（浅色主题蓝色 / 深色主题橙色）。
- 默认芯片支持包目录改到软件根目录 `packs/`（源码为项目根目录，PyInstaller 分发包为 `EmberDAP/packs`，pip 安装为 `<prefix>/share/emberdap/packs`），支持 `EMBERDAP_PACKS` 覆盖；设置 `EMBERDAP_HOME` 时仍回退到 `<home>/packs`。
- 芯片支持包导入界面明确“导入支持包/导入目录”使用临时选择的源路径、不复制原始 `.pack`；精简后的支持包统一保存在软件根目录 `packs/`，“打开支持包目录”打开该已导入目录。
- “设置 → 烧录完成后自动复位”改为带复位图标与右侧真实勾选框的菜单项，图标与其他菜单项左对齐、勾选框右对齐；勾选/取消勾选时菜单保持打开，不再用文字显示状态。
- 深色/浅色主题菜单项分别使用月亮/太阳图标。
- 精简主工具栏：移除与菜单重复的“选项字节 / RTT / JScope / 量产”按钮，并将“清除日志”移入“工具”菜单。
- 新增多语言界面（简体中文 / English）：基于 JSON 语言包，支持设置菜单即时切换、语言文件热加载与用户自定义/新增语言，覆盖 GUI、错误提示与 CLI 文案。
- **Linux 适配完整化**：平台化打包/裁剪（`scripts/build_kit`，保留输入法/XCB/Wayland 插件并自动清理 GTK 孤儿库）、完整 wheel 数据文件、XDG 路径与系统区域探测、Linux 平台字体回退、udev 规则与桌面入口、`pip install .` 全量 profiles/branding 安装。
- 新增 CI 工作流与 Linux 发布验证：`ci.yml` 在 push main / PR 运行单元测试、GUI 测试、打包与产物校验；`release.yml` 构建 Linux tar.gz 并校验规则与冻结产物启动。

### 修复
- 搜索弹窗在 Linux（Wayland/XCB/offscreen）下统一使用 `Qt.Popup`，修复 Wayland 下抢占焦点并立即隐藏的问题；Windows/macOS 保持 `Qt.Tool` 工具窗口行为。
- 修复 Linux 下 `pip install .` 只安装 12/413 个 Profile 且缺少 branding/README/LICENSE 的问题。
- 修复探针 `open()` 半途失败或热拔插后 USB 接口/RX 线程泄漏的问题，`close()` 保持幂等。
- 修复 Linux 大小写敏感文件系统下 `.PACK` 迁移、插件/语言包扫描与文件对话框过滤器遗漏大写扩展名的问题；保存对话框按所选过滤器自动补后缀。
- 修复 `QSettings` 在 Linux 下落盘到独立大小写目录、主题 QSS 临时图片写入共享 `/tmp`、RTT/JScope 按 Esc 关闭不释放探针的问题。
- 修复标题栏中文字体在无 Windows 字体 Linux 上依赖强制字体名的问题，按平台选择可用 CJK 字体。
- 修复“读取调试器 ID”在部分探针（如 Horco CMSIS-DAP）DAP_Info 返回空产品名时日志显示“调试器 None”的问题，回退使用 USB 描述符中的厂商/产品名称。

### 验证
- Linux（Arch / KDE Plasma Wayland、XCB、offscreen）下 159 项单元测试、28 项离线 GUI 脚本与 `scripts/check_i18n.py`（736/736 key）全部通过；`scripts/build.py` 打包产物约 170 MB，offscreen/XCB/Wayland 启动冒烟通过；`pip install .` 安装包含全部 413 个 Profile、branding、语言包、文档与 packaging 资产。
- 在 STM32F407ZG 实机上使用 Keil.STM32F4xx_DFP 3.1.1 完成主 Flash 扇区/整片擦除与恢复、选项字节读写恢复、RDP Level 0→1→0 往返与最终固件/选项字节/UID 恢复校验。

## [1.0.0] - 2026-12-18

首个正式发布版本。

### 新增
- 为当前选中芯片加载自定义 FLM 算法（支持自定义 `DevAddr` / 外部 Flash 映射场景），并可随时恢复 Pack 默认算法。
- CMSIS-Pack 精简导入与存储：只保留器件元数据与引用的 FLM 二进制，丢弃原始 `.pack`、SVD、SDK/头文件、文档与未引用 FLM；已有 `.pack` 自动迁移，并防止版本回退。
- 内置 Profile 库共 **413** 个严格 Schema v2 Profile（12 个手工精调 + 248 个选项字节 + 60 个系列基础 + 93 个厂商基础），覆盖 93 个厂商。
- 新增 GitHub Actions 发布工作流：支持 tag 推送自动打包发布，或手动触发仅构建产物。

### 改进
- 优化芯片搜索、厂商/系列切换：避免组合框重复刷新与重复重建扇区表，扇区表改用轻量可勾选项目；搜索排序增加快路径。
- 支持为选项字节等控件使用自定义 FLM / 精简支持包，并保留全部既有烧录、选项字节、RTT、JScope、量产功能。
- 关闭 Windows 上 Qt 工具提示的出现动画，避免动画结束切换窗口时的闪烁。

### 验证
- 核心/支持包/运行时单元测试与 27 个离线 GUI 脚本全部通过。
- 在 STM32F407ZG 实机上完成主 Flash 扇区/整片擦除恢复、选项字节读写恢复与自定义 FLM 烧录恢复验证。
