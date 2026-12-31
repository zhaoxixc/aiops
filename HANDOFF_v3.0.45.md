# Handoff 文档：Windows AI助手 v3.0.45 / v1.35

- **交接日期**：2026-12-27
- **版本**：原生管理端 `3.0.45`（WinForms + Direct2D/DirectWrite + Python 后端）／桌面版 `1.35`（Tk 管理端 + 独立客户端）
- **本轮主题**：按钮与快捷键优化 + 常用工具表单 / 卡片 / 编辑优化（Web / Tk / 原生三端同步）
- **最终验收**：`build\final_verify_v3045.log`（构建后补全）
- **工作目录**：`E:\ai-faq\opencode\itexe`（非 git 仓库，改动直接落盘）

---

## 1. 交付摘要

三类需求全部完成并发布：

1. **笔记按钮**：左侧栏收起 / 展开按钮（☰）统一为与 SSH 终端主机栏同款紧凑图标按钮（Tk `width=34, font=F(10,"bold"), border=C["border"], padx=4, radius=10`；原生列宽 40、`Margin(4, 3, 0, 3)`、标准字号），不再被截断成「...」；标题下「管理」下拉按钮为右侧箭头预留 28px 宽度，完整显示「管理」而不是「管...」。
2. **笔记 Ctrl 快捷键**：编辑区支持 Ctrl+A 全选正文、Ctrl+B 加粗、Ctrl+Z 撤销、Ctrl+Y / Ctrl+Shift+Z 重做、Ctrl+方向键按词移动、Ctrl+Shift+方向键按词选择、Ctrl+Backspace / Ctrl+Delete 删除整词，并保留 Ctrl+C / Ctrl+X / Ctrl+V / Ctrl+Shift+V（纯文本）/ Ctrl+S。原生编辑区开启 `ShortcutsEnabled = true` 恢复 RichEdit 原生快捷键，并在窗体级 `ProcessCmdKey` 统一分发到笔记控制器方法；Web 端 Ctrl+A 只选中笔记正文；Tk 端补齐全部事件绑定与按词操作。
3. **常用工具页面**：添加表单重排（名称 + 类型同一行、目标整行 + 「浏览…」、动作行示例与取消 / 添加对齐；原生类型下拉改用圆角自绘 `RoundedDropDown`，不再使用原生 `ComboBox`）；空状态卡片铺满展示区域（原生 `Dock=Fill`，Web flex 铺满，Tk 居中卡片）；工具卡片改为圆角正方形（约 124px，仅图标 + 名称），左键（或 Enter / Space）打开，打开 / 编辑… / 删除收进右键圆角菜单；新增「编辑常用工具」弹窗修改名称 / 类型 / 目标路径，后端新增 `update_tool` 与 `POST /api/quick-tools/update`。

### 当前最新产物（dist）

| 产物 | 大小（字节） | SHA-256 前 16 位 |
|---|---:|---|
| `dist\Windows AI助手-Setup-3.0.45.exe` | 27,684,216 | `B791E6D4C80A9D24` |
| `dist\Windows AI助手-v1.35-免安装版.zip` | 29,027,446 | `A25CC39C9C856661` |
| `dist\Windows AI助手-v1.35-快速启动版.zip` | 43,625,349 | `18D480F63368DAB0` |
| `dist\原生管理端\Windows AI助手-管理端.exe` | 589,312 | `F7E9EDFEA3E00593` |
| `dist\原生管理端\Windows AI助手-客户端.exe` | 13,920,964 | `53B3727B058A459A` |
| `dist\Windows AI助手-管理端.exe`（Tk） | 15,420,379 | `2A582EDA0AC4216C` |
| `dist\Windows AI助手-客户端.exe`（Tk） | 13,920,964 | `53B3727B058A459A` |

- 历史安装包（`Setup-3.0.44.exe` 及更早、`v1.34` 及更早 zip）全部保留。
- `dist\WebView2管理端\` 已重建并同步到 v3.0.45 源码。
- `dist\data\` 真实数据未改动：冻结哈希 `agent.json` `A07DE38462EFF97D`、`agent_audit.log` `22AE852085F152C3`、`agent_trust.json` `4352B8117B5F7D97`。
- 测试 exe（`dist\原生管理端\管理端回归测试.exe`、`dist\Windows AI助手-Setup-Native-Test.exe`）已清理。

---

## 2. 版本号与文档

- `version.json`：`{"native": "3.0.45", "app": "1.35"}`
- `app/__init__.py`：`_FALLBACK_VERSION = "1.35"`
- `tools/version_sync.py` 文档示例更新为 3.0.45 / 1.35
- `tools/build_native.py`：`GUIDE_RELEASE_NOTES` 顶部新增 v3.0.45 四行（功能 / 后端 / 测试 / 版本）
- `README.md`：顶部简介改 v3.0.45 / v1.35；新增 `### v3.0.45 原生管理端安装版（WinForms + Direct2D / DirectWrite + Python）` 章节；v3.0.44 章节标为历史版本
- `dist\使用说明.txt`：标题改 v1.35；顶部新增「v1.35 更新（原生管理端 v3.0.45：按钮与快捷键优化 / 常用工具方卡与编辑，原生 / Tk / Web 三端同步）」段落

---

## 3. 代码改动清单

### 3.1 后端（Python，零第三方依赖）

- **`app/quick_tools.py`**：抽出 `_prepare_target(target, kind)` 供 `add_tool` / `update_tool` 共用；新增 `update_tool(tool_id, name=None, target=None, kind="")`：校验与规范化目标（空目标 / 路径不存在 / 缺 id / 不存在 id 报错）、名称为空自动取文件名或命令名、路径或类型变化才重新 `extract_icon`、command 清空图标与 `source_path`、旧上传副本仍被其他工具引用时保留、不再被引用时清理。
- **`server.py`**：`_api_quick_tools` 新增 `POST /api/quick-tools/update`，返回 `{"ok": True, "tool": tool, "tools": list_tools()}`；400 / 404 错误语义与 add / delete 一致。

### 3.2 原生管理端（`windows_native/`，C# 5）

- **`NotesDialog.cs`**：
  - `ToolButtonWidth` 对 `RoundedButton.Chevron` 使用 `extra = 28`（否则 15），修复「管理」被截断成「管...」；
  - 标题行第一列宽 32→40，`sideToggleBtn` 移除 `Theme.Small` 改用默认字体，`Margin = new Padding(4, 3, 0, 3)`（与 SSH 主机栏一致）；
  - 编辑器 `ShortcutsEnabled = true`；`ProcessCmdKey` 新增 Ctrl+A / Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z / Ctrl+B / Ctrl+Shift+V / Ctrl+Insert / Shift+Insert / Shift+Delete 分发；
  - 新增 `SelectAllFromShortcut / UndoFromShortcut / RedoFromShortcut / ToggleBoldFromShortcut / PastePlainTextFromShortcut`（要求编辑器焦点，写操作校验非只读），保留旧 Copy/Cut/PasteFromShortcut。
- **`QuickTools.cs`**：重写为方形卡片 + 编辑弹窗实现：
  - 类型下拉改用 `RoundedDropDown`（自动识别 / 程序或文件路径 / CMD 命令）；
  - 表单两行（名称 + 类型 / 目标 + 浏览…）+ 动作行提示与取消 / 添加；`SetFormVisible` 行高 190；
  - `cardsHost` 容器叠加 `cards`（FlowLayoutPanel）与 `Dock=Fill` 的 `emptyCard`，拖拽处理覆盖三者；
  - 新增 `QuickToolTile : Control`（124×124、圆角 20、悬停 / 焦点 / 缺失红边、48px 图标或首字色块、底部名称 EndEllipsis、Enter / Space/单击触发打开）；
  - 每张卡挂 `ContextMenuStrip`：打开 / 编辑… / 分隔 / 删除；`EditTool(id)` 用 `SurfaceDialog("编辑常用工具", 580, 362, 300)` + `InputShell` + `RoundedDropDown` + 浏览按钮，确认后 `UpdateAsync(id, name, target, kind)` POST `api/quick-tools/update`；
  - 测试钩子：`ToolCountForTest / ToolsForTest / FormVisibleForTest / CardsHostForTest / EmptyCardForTest / EmptyVisibleForTest / KindIsRoundedDropDownForTest / TileMenuTextsForTest / TilesForTest / UpdateForTest / ToggleFormForTest / ToolNamesForTest / AddForTest` 等。
- **`RegressionDialogs.cs`**：`VerifyNotesDialog` 新增管理按钮宽度、☰ 宽度、`editor.ShortcutsEnabled`、Ctrl+A / Ctrl+B / Ctrl+Z / Ctrl+Y 断言与 v3.0.45 PASS 行；`VerifyQuickTools` 改为空状态铺满、圆角下拉、方卡（含右键菜单项 / 打开 / 编辑更新）与主题换色断言，保留 v3.0.44 PASS 行。

### 3.3 Tk 桌面端（`app/desktop/`）

- **`notes_window.py`**：`side_toggle_btn` 改为与 SSH 主机栏同款（`bg="#ffffff", fg=C["text2"], hover_bg=C["hover"], border=C["border"], font=F(10,"bold"), padx=4, pady=3, width=34, radius=10`），`toggle_side` 状态色同步；新增 Ctrl+B / Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z / Ctrl+方向键 / Ctrl+Shift+方向键 / Ctrl+Backspace / Ctrl+Delete 绑定与 `_ctrl_move_word / _ctrl_delete_word` 等方法。
- **`quick_tools_window.py`**：重写：头部 + 表单（名称 + 类型 RoundedSelect / 目标 + 浏览… / 动作行）+ 可换行卡片网格（`_CARD_SIZE = 126`、圆角 18、图标 52px 容器 + 仅名称标签）；每卡绑定 `<Button-1>` 打开、`<Button-3>` `popup_rounded_menu` 打开 / 编辑… / 删除；新增 `edit_tool(id)` 编辑弹窗与 `update_tool(id, name, target, kind)`；保留 `add_from_form / _upload_files / open_tool / delete_tool / refresh_theme / close` 与 tkdnd 可选拖拽。

### 3.4 Web 管理端（`web/`）

- **`index.html`**：常用工具表单顺序改为 名称 + 类型 / 目标整行（`tools-form-target`），动作行示例文案改「CMD 示例：…」；新增 `#toolsMenu` 右键菜单与 `#toolEditModal` 编辑弹窗（名称 / 类型 / 目标 + 取消 / 保存）；空状态文案更新。
- **`app.js`**：`toolsRender` 只渲染 `tool-icon + tool-name`（越界 / 缺失加 `missing`）；新增 `toolsCardMenu`（复用 `sshShowMenu('#toolsMenu', ...)`，项：打开 / 编辑… / sep / 删除）、`toolsEditOpen / toolsEditClose / toolsEditSave`（POST `/api/quick-tools/update`）；`#toolsGrid` 新增 `contextmenu` 监听并移除卡片内删除按钮逻辑；`sshHideMenus` 增加 `#toolsMenu`；Esc 优先关闭编辑弹窗；笔记新增 `notesSelectAllEditor()`，编辑区 `keydown` 捕获 Ctrl+A（以及既有 Ctrl+B / Ctrl+Shift+V），右键「全选」复用同一函数。
- **`styles.css`**：`.tools-form-grid` 两列（`minmax(0,1fr) 160px`）+ `.tools-form-target { grid-column: 1 / -1; }`；动作行按钮 34px 圆角；`.tools-grid` 固定 124px 列 + `empty` 隐藏；`.tool-card` 124×124 圆角 18px 纵排图标 + 名称；`.tools-empty` flex 铺满居中；`.tools-edit-modal` 460px；移除旧 `.tool-del / .tool-copy / .tool-target / .tool-kind`。

---

## 4. 测试

- 新增 `tests/v3045_test.py`：版本 / 文档、`update_tool` 单测（含图标按需重提与旧上传副本清理）、`/api/quick-tools/update` HTTP 成功 / 400 / 404、三端静态锚点、C# 5 语法约束、字面量禁用词、禁用词 / 缺字字符与编码检查。
- 适配：`tests/v3040_test.py`、`tests/v3042_test.py`、`tests/v3043_test.py`、`tests/v3044_test.py` 版本断言升级为 3.0.45 / 1.35；`ShortcutsEnabled = false` 锚点改为 `true`。
- 扩展：`tests/desktop_test.py`（Tk ☰ 样式一致 / Ctrl+A·B·Z·Y / 按词移动与删除 / 常用工具方卡、右键菜单项、编辑弹窗与更新）；`tests/webview2_test.py`（Web 编辑区 Ctrl+A / Ctrl+B；常用工具方卡几何 / 仅图标 + 名称 / 右键菜单 / 编辑弹窗更新 / 右键删除）。
- 原生回归 `dialogs`：`VerifyNotesDialog` 与 `VerifyQuickTools` 新增 v3.0.45 断言（日志含两条 v3.0.45 PASS）。

---

## 5. 构建与验收结果

- 构建：`build_exes_v3045.py`（PyInstaller 管理端 / 客户端 v1.35）→ `tools/build_native.py`（原生宿主 + 安装器，生成 `Setup-3.0.45.exe`）→ `tools/pack_release.py`（`v1.35-免安装版.zip`）→ `tools/build_fast.py`（`v1.35-快速启动版.zip`）→ `tools/build_webview2.py --skip-installer`（WebView2 宿主 + 后端同步），全部成功（`build\build_exes_v3045.log`、`build\build_native_v3045.log`、`build\pack_release_v3045.log`、`build\build_fast_v3045.log`、`build\build_webview2_v3045.log`）。
- 后端 / 静态测试（`build\*_v3045.log`）：`v3045_test` 28 项、`v3044_test` 48 项、`v3043_test` 64 项、`v3042_test` 19 项、`v3041_test` 21 项、`v3040_test` 26 项、`v3039_test` 52 项、`v3038_test` 69 项、`ssh_terminal_test` 148 项、`exe_test` 50 项、`tools_test` 143 项、`smoke_test` 33 项、`remote_test` 64 项、`round2_test` 48 项、`optimization_test` 全部通过。
- Tk 桌面端：`tests/desktop_test.py` 全部通过 243 项（含 v3.0.45 ☰ 样式一致 / Ctrl+A·B·Z·Y / 按词移动与删除 / 常用工具方卡 / 右键菜单 / 编辑弹窗 / 更新）。
- Web 端：`tests/webview2_test.py` 全部通过（含 v3.0.45 编辑区 Ctrl+A 全选正文 + Ctrl+B 加粗、常用工具方卡几何 / 仅图标 + 名称 / 右键菜单 打开·编辑…·删除 / 编辑弹窗更新 / 右键删除端到端）。
- 原生回归：`dialogs`（含 v3.0.45 两条 PASS：笔记快捷操作与按钮布局、常用工具卡片与表单优化；v3.0.42 / v3.0.44 PASS 行保留）、`functional`、`visual`、`stress` 四模式全部 `result {'ok': True}`（`build\native_*_v3045.log`）。
- 安装器三场景：`default` / `upgrade` / `from-native` 全部通过（`build\install_*_v3045.log`），测试用 `Windows AI助手-Setup-Native-Test.exe` 与 `原生管理端\管理端回归测试.exe` 已删除。
- 最终验收：`build\final_verify_v3045.log` → `TOTAL 98 FAILED 0`。
- `dist\data\` 真实数据已核对：`agent.json` `A07DE38462EFF97D`、`agent_audit.log` `22AE852085F152C3`、`agent_trust.json` `4352B8117B5F7D97`，均早于本轮（2026-12-27 00:00）。
