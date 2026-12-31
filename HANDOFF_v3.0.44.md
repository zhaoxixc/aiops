# Handoff 文档：Windows AI助手 v3.0.44 / v1.34

- **交接日期**：2026-12-27
- **版本**：原生管理端 `3.0.44`（WinForms + Direct2D/DirectWrite + Python 后端）／桌面版 `1.34`（Tk 管理端 + 独立客户端）
- **本轮主题**：六项界面与笔记增强（Web / Tk / 原生三端同步）
- **最终验收**：`build\final_verify_v3044.log` → `TOTAL 95 FAILED 0`
- **工作目录**：`E:\ai-faq\opencode\itexe`（非 git 仓库，改动直接落盘）

---

## 1. 交付摘要

六项需求全部完成并发布：

1. 笔记标题下只保留常用文本编辑按钮（保存 / 加粗 / 代码块 / 文字颜色 / 背景色 / 字号 / 管理），保持一行；其余 10 项收进「管理 ▼ / 管理」菜单。
2. 移除笔记页面大纲栏。
3. 笔记左侧目录栏可用 ☰ 按钮收起 / 展开（与 SSH 终端主机栏一致；Web 记住状态）。
4. 笔记支持 Ctrl+C 复制、Ctrl+X 剪切、Ctrl+V 粘贴；输入或粘贴的网址（http / https / www.）自动识别为可点击链接，点击经 `POST /api/open-url` 在默认浏览器打开（仅允许 http / https），右键菜单新增「打开网址」；Markdown 导入导出支持链接。
5. 主界面「常用工具」内嵌页签（顶部「笔记」右侧；Tk 位于左侧栏「笔记」右侧并排）：可添加程序 / 文件 / 文件夹路径或 CMD 命令（如 `control` 打开控制面板）、选择文件上传或拖拽上传（保存到 `data\quick_tools_files\`，提取原图标，失败显示内置图标），卡片单击打开、右上角 × 删除。
6. 顶栏模型选择按钮左侧新增「主题」按钮：默认主题 / 黑夜主机（`#0f1419`）/ 护眼主题（`#e9e2cf`）/ 墨水主题（`#f1f1f1`）四套配色，所有界面含弹窗统一换色并持久化到 `ui_state.json` 的 `theme`；墨水主题下笔记文字 / 背景强制黑白（`#111111` / `#ffffff`）、代码块浅灰、图片灰度，原文字颜色 / 背景色数据不丢失（未编辑保存保留原内容，切回其它主题恢复原色）。

### 当前最新产物（dist）

| 产物 | 大小（字节） | SHA-256 前 16 位 |
|---|---:|---|
| `dist\Windows AI助手-Setup-3.0.44.exe` | 27,679,555 | `AC0D51F489D21922` |
| `dist\Windows AI助手-v1.34-免安装版.zip` | 29,020,920 | `B49D9A1F9A9AFD8F` |
| `dist\Windows AI助手-v1.34-快速启动版.zip` | 43,615,519 | `0108D2AA51BA06CC` |
| `dist\原生管理端\Windows AI助手-管理端.exe` | 581,632 | `EF3F36080D170AB2` |
| `dist\原生管理端\Windows AI助手-客户端.exe` | 13,924,217 | `872A7DBE0D847B58` |
| `dist\Windows AI助手-管理端.exe`（Tk） | 15,410,768 | `6C25C8BB00120189` |
| `dist\Windows AI助手-客户端.exe`（Tk） | 13,924,217 | `872A7DBE0D847B58` |

- 历史安装包（`Setup-3.0.43.exe` 及更早、`v1.33` 及更早 zip）全部保留。
- `dist\WebView2管理端\`（v2.0.2 宿主 + 新后端）已重建并同步到 v3.0.44 源码。
- `dist\data\` 真实数据未改动：最新修改时间早于 2026-12-27 00:00；冻结哈希 `agent.json` `A07DE38462EFF97D`、`agent_audit.log` `22AE852085F152C3`、`agent_trust.json` `4352B8117B5F7D97`。
- 测试 exe（`dist\原生管理端\管理端回归测试.exe`、`dist\Windows AI助手-Setup-Native-Test.exe`）已清理。

---

## 2. 版本号与文档

- `version.json`：`{"native": "3.0.44", "app": "1.34"}`
- `app/__init__.py`：`_FALLBACK_VERSION = "1.34"`
- `tools/version_sync.py` 文档示例更新为 3.0.44 / 1.34；`python -X utf8 tools\version_sync.py --check` 通过
- 生成资源（构建时自动写入 `build\`）：`NativeVersion.g.cs`（3.0.44.0）、`native_version.iss`（AppVersion 3.0.44）、`version_controller.txt` / `version_agent.txt`（1.34）
- `tools/build_native.py`：`GUIDE_RELEASE_NOTES` 顶部新增 v3.0.44 四行（功能 / 后端 / 测试 / 版本），构建 `dist\原生管理端\使用说明.txt` 时带 BOM + CRLF
- `README.md`：顶部简介改 v3.0.44 / v1.34；新增 `### v3.0.44 原生管理端安装版（WinForms + Direct2D / DirectWrite + Python）` 章节；v3.0.43 章节改为历史版本（「保留备查，最新版为 v3.0.44」）；笔记 / 常用工具 / 主题功能段落更新
- `dist\使用说明.txt`：标题改 `Windows AI助手（v1.34 桌面版）使用说明`，顶部新增「v1.34 更新（原生管理端 v3.0.44：六项界面与笔记增强，原生 / Tk / Web 三端同步）」段落

---

## 3. 代码改动清单

### 3.1 后端（Python，零第三方依赖）

- **`app/quick_tools.py`（新增）**
  - 数据：`TOOLS_PATH = DATA_DIR/"quick_tools.json"`、`FILES_DIR = DATA_DIR/"quick_tools_files"`、`ICONS_DIR = DATA_DIR/"quick_tools_icons"`；`MAX_TOOLS = 60`、`MAX_UPLOAD_BYTES = 64MB`
  - 项结构：`{id, name, kind:"path"|"command", target, icon(data URI), source_path, created_at, exists}`
  - 函数：`list_tools / add_tool / upload_tool / delete_tool / launch_tool / normalize_url / extract_icon / normalize_kind`
  - 干跑：`ITEXE_QUICK_TOOLS_DRY_RUN=1`（`launch_tool` 返回 `{ok:true, dry_run:true, kind, target}`）；`ITEXE_OPEN_URL_DRY_RUN=1` 由 `server.py` `/api/open-url` 处理
  - 校验文案：`请填写工具路径或 CMD 命令`、`找不到该文件或目录`、`文件内容为空`、`常用工具不存在`、`缺少工具标识`、`只支持打开 http / https 网址`、`缺少网址`
  - `upload_tool` 把文件复制到 `quick_tools_files\qt-xxx_原名`，`delete_tool` 同步删除该副本；`kind=path` 的 `exists` 每次都按磁盘检查，`command` 恒为 `True`
- **`server.py`**
  - 新增：`GET /api/quick-tools`、`POST /api/quick-tools/add|upload|delete|launch`（`_api_quick_tools`）、`POST /api/open-url`（`_api_open_url`）
  - `PUT /api/ui-state` 新增 `theme`（仅接受 `default|night|eye|ink`，其它忽略并保留上次值）；`GET /api/ui-state` 直接返回含 `theme` 的 state dict
- **`app/notes.py`**：Markdown 导入导出支持 `[文字](网址)` 与裸网址（`_md_inline_to_html` 中 `repl_link` / `repl_bare`，Markdown 导出解析 `<a href>` 回写 `[文字](网址)`）
- **版本号**：`version.json`、`app/__init__.py`

### 3.2 Web（`server.py` + `web/`）

- **`web/index.html`**
  - `.top-actions` 内顺序：`#themePicker`（`#btnTheme` + `#themeLabel` + `#themeMenu`，4 个 `.theme-item[data-theme=default|night|eye|ink]`）→ `.model-picker`（`#modelPill`）→ `#btnNotes` → `#btnQuickTools` → `#btnFixes`
  - 笔记区：`#notesTools` 单行 7 项（`btnNotesSave / notes-tools-sep / btnNotesBold / btnNotesCode / notes-color-wrap(文字颜色,背景色) / notesSizeWrap / notes-tools-sep / notesManageWrap(#btnNotesManage + #notesManageMenu)`）；管理菜单 10 项 `.notes-manage-item` 顺序固定：`btnNotesImport`（导入 Markdown…）、`btnNotesExportMd`（导出 Markdown）、`btnNotesExport`（导出独立 HTML）、（分隔）、`btnNotesInsertImage`（插入图片…）、`btnNotesTag`（编辑标签…）、`btnNotesFilterTag`（按标签筛选）、（分隔）、`btnNotesHistory`（版本历史…）、`btnNotesTrash`（回收站…）、`btnNotesBackup`（备份全部笔记）、（分隔）、`btnNotesOpenDir`（打开笔记目录）；标题行 `#btnNotesToggleSide`（☰）；已删除 `#notesOutline / #notesOutlineSide / #notesQuickActions`
  - 新增 `<section id="panelTools">`（紧跟 `panelNotes`）：`#toolsWorkspace / #btnToolsPickFile / #btnToolsToggleForm / #toolsForm(#toolName,#toolTarget,#toolKind[auto|path|command],#btnToolsCancel,#btnToolsAdd) / #toolsDrop(#toolsGrid,#toolsEmpty,#toolsDropMask) / #toolsFileInput`
- **`web/app.js`**
  - 主题：`THEME_LABELS`、`THEME_NAMES`、`themeApply(name, persist)`（`html[data-theme]`、更新 `#themeLabel` 与菜单勾选、`saveUi({theme})`）、`themeMenuToggle/themeMenuClose`；初始化时 `themeApply(prefs.theme || localStorage...)`
  - 笔记：`notesSetSideCollapsed / notesToggleSide / notesManageMenuClose / notesManageMenuToggle / notesOpenUrl(url) / notesLinkifyEditor(silent)`（编辑器内识别网址包成 `<a class="notes-link" href=...>`；点击 `a.notes-link` 调 `POST /api/open-url` + toast「已打开网址：…」）；已移除大纲函数
  - 常用工具：`toolsRefresh / toolsRender / openToolsView / toolsAdd / toolsUploadFiles / toolsLaunch / toolsDelete / toolsFormToggle / toolsFormReset`；`switchTab` 中 `if (tab === 'tools') openToolsView();`
  - **关键监听（改动监听区时勿丢）**：`#btnSettings → openSettings`、`#btnClear → clearChat`、`#btnReport → openReportModal`、`#btnQuickTools → switchTab('tools')`、`#btnTheme / #themeMenu`、`#btnNotesToggleSide`、`#btnNotesManage`、`#notesManageMenu`（点击 `.notes-manage-item` 时关闭菜单）、`#btnNotesFilterTag`（**先 `notesOpenTagFilterMenu()` 再 `notesManageMenuClose()`**，因 handler 调了 `stopPropagation` 不会冒泡到菜单）
- **`web/styles.css`**：`html[data-theme="night|eye|ink"]` 变量（`--bg` 分别为 `#0f1419 / #e9e2cf / #f1f1f1`）、弹窗 / 卡片 / 面板覆盖（通用 `html[data-theme]:not([data-theme="default"]) :is(...)`）、`.notes-workspace.notes-side-collapsed .notes-side { display: none; }`、`.notes-editor a.notes-link`、`html[data-theme="ink"] .notes-editor * { ... color: #111111 !important; ... }`、`html[data-theme="ink"] img { filter: grayscale(1); }`、`.notes-manage-menu`、`.theme-menu/.theme-item`、`.tools-* / .tool-card / .tools-drop`

### 3.3 Tk 桌面端（`app/desktop/`）

- **`theme.py`**
  - `THEME_LABELS = {"default":"默认","night":"黑夜主机","eye":"护眼","ink":"墨水"}`；`THEMES` 四套调色板（night bg `#0f1419` panel `#161d24` side `#121920`；eye bg `#e9e2cf` panel `#f6f0df` side `#efe7d3`；ink bg `#f1f1f1` panel `#ffffff` side `#f7f7f7`）；`set_palette / normalize_theme / current_theme`
  - `apply_theme(root, name)` 递归重着色（含 `tk.Toplevel` 弹窗、`Canvas`、`Text` 的 `fg_/bg_` 标签，墨水主题带彩色值收敛为灰度）；`_known_toplevels / out_extra_toplevels`
- **`controller.py`**
  - 顶栏：`self.theme_btn = PillButton(right_box, self._theme_button_text(), ...)`，打包在 `self.model_pill` 之后 `pack(side="right")`（模型按钮左侧）；按钮文案 `🎨 默认 / 🎨 黑夜主机 / 🎨 护眼 / 🎨 墨水`
  - `open_theme_menu / set_theme(name, persist)`（`apply_theme(self.root, ...)` + `_save_ui_state` 写 `theme` + 刷新 `theme_btn`、`panel_tools`、`notes.refresh_theme()`、已打开弹窗）
  - 侧栏 `rows`：`("🛡 获取客户端", ..., "⚙ 模型设置", ...)`、`("📝 笔记", self.open_notes, "🧰 常用工具", self.open_tools)`、`("⏻ 退出程序", ..., "🧹 清理报告记录", ...)`；`self.side_notes_btn = b1`、`self.side_tools_btn = b2`
  - 内嵌常用工具：`panel_tools`（`panel_holder` 内）、`_ensure_tools_embedded`、`open_tools()`、`switch_tab` 分支 `elif tab == "tools"`；`open_url(url)` 调后端 `POST /api/open-url`（干跑记录 `self._last_opened_url = target` 并 toast「已打开网址：…」）
  - 顶栏间距（v3.0.44 收紧以在 1280 宽 + 右侧面板展开时不重叠）：`top_in.pack(padx=8)`、tab 按钮 `padx=6` 且 `pack(padx=1)`、tabs_box/right_box `padx=(6,0)`、右侧三按钮 `padx=8/7/7` 与间隔 `4`、模型省略宽 `120→108`
- **`notes_window.py`**
  - 标题行：`side_toggle_btn`（☰，`toggle_side()` 切目录栏）、`save_btn / bold_btn / code_btn / color_btn / bg_btn / size_btn / manage_btn("管理 ▼")` 单行；旧第二行按钮对象保留在 `extra_row` 中但不 `pack`（测试用 `winfo_ismapped()` 判定）
  - `_manage_menu_items()` 13 项（含 3 个分隔符）：导入 Markdown… / 导出 Markdown / 导出独立 HTML / 插入图片… / 编辑标签… / 按标签筛选 / 版本历史… / 回收站… / 备份全部笔记 / 打开笔记目录（加分隔符）
  - 快捷键：`<Control-c>/<Control-C>/<Control-Insert>`、`<Control-v>/<Control-V>/<Shift-Insert>`、`<Control-x>/<Control-X>`；`paste_clipboard()` 先图片后文本
  - 链接：`_LINK_URL_RE`、`_apply_link_tags`（tag `link`）、`_link_at_event`、`_on_editor_click`、`open_link_at_cursor`、右键「打开网址」、`_apply_theme_colors` / `refresh_theme`（墨水主题 `fg_*` 强制 `#111111`、`bg_*` 强制 `#ffffff`，标签名保留原色；`_serialize_rich` 从标签名还原原色）
  - 已移除 `outline_list / _update_outline / _on_outline_select`
- **`quick_tools_window.py`（新增）**：`QuickToolsWindow(controller, parent=None)`，`self.embedded = parent is not None`；属性 `name_var / target_var / kind_select`；方法 `toggle_form(show=None) / add_from_form() / _upload_files(files) / open_tool(id) / delete_tool(id) / refresh() / refresh_theme() / close()`；可选 `tkdnd` 拖拽；调用 `app.quick_tools` 模块函数

### 3.4 原生（C#，`windows_native/`，C# 5 语法）

- **`Program.cs`**
  - 顶栏：`themeButton`（`ThemeButtonText()` → `"主题：" + Theme.LabelOf(Theme.Current)`，`Chevron=true`）放 `top.Controls.Add(themeButton, 2, 0)`（模型按钮左侧）
  - 页签：`Bar(chatTab, reportTabButton, 新会话, commandTab, sshTab, notesTabButton, toolsTabButton, fixesButton)`；`toolsTabButton = Btn("常用工具", (s,e) => OpenTools())`；`SwitchTabMode` 支持 `"tools"`（`if (notes) EnsureNotesPanel(); if (tools) EnsureToolsPanel();` 并更新 `SelectedStyle`）
  - 主题：`ShowThemeMenu()` 4 项（当前项前缀「✓ 」）；`ApplyTheme(string name, bool persist)`：`Theme.Apply(this, target)`、离开墨水前 `notesContentBefore = notesController.EditorContentForSave()` → `notesController.RefreshTheme(notesContentBefore)` → `toolsController.RefreshTheme()`、`SavePreference(J.Make("theme", target))`；`OnShown` 里 `ApplyTheme(J.Str(prefs, "theme", "default"), false)` 恢复
  - `OnFileDrop` / 拖拽：文件落入 `toolsPanel` 区域时 `toolsController.UploadFiles(dropped)`
- **`DirectCards.cs`**：`Theme` 静态类（`Current / Normalize / LabelOf / Mix / Apply(Control, name)`），`Palette` 扩为动态属性（四套：night bg 15,20,25 / white 22,29,36 / side 18,25,32；eye 233,226,207 / 246,240,223 / 239,231,211；ink 241,241,241 / 255,255,255 / 247,247,247）；`Apply` 递归重着色（ink 模式下带彩色收敛灰阶）；`ApplyTitleBar(Form, bool)`（DwmSetWindowAttribute 深色标题栏）；`ThemeMenuRenderer` / `ThemeColorTable`（`ToolStripManager.Renderer` 跟随主题）
- **`NativeVisuals.cs / RoundedMenu.cs / ThemedDialogs.cs`**：改用 `Theme` 动态颜色（`Theme.Background` 等属性），不再硬编码默认色
- **`NotesDialog.cs`**
  - 标题行单行 7 按钮：`saveBtn / boldBtn / codeBtn / colorBtn / bgColorBtn / sizeBtn / manageBtn("管理", Chevron=true, ShowManageMenu())`；旧 `extraPanel` 不加入布局
  - `BuildManageMenu()`（10 项）/ `ManageMenuTextsForTest()`；`sideToggleBtn("☰") + ToggleSidebar()`（切 `bodyLayout.ColumnStyles[0].Width` 240/0，`SideCollapsed`）
  - 快捷键：`ProcessCmdKey` 委托 `notesController.CopyFromShortcut() / CutFromShortcut() / PasteFromShortcut()`（`EditorFocused` 判定，Ctrl+C/X/V）；`PasteClipboard()` 先图片后文本，文本用 `editor.SelectedText = text;` 插入并 `ApplyLinkFormatting()`
  - 链接：`DetectUrls = true`、`editor.LinkClicked → HandleLinkClicked → OpenUrlViaBackendAsync(url)`（`backend.Post("api/open-url", ...)`，status「已打开网址：…」）、右键「打开网址」、`ApplyLinkFormatting()`（ink 链接色 `#111111`）
  - 墨水主题：`SetEditor` 记录 `inkOriginContent/inkOriginText`、`EditorContentForSave()`（墨水态且正文未变返回原内容）、`RefreshTheme()` / `RefreshTheme(string htmlOverride)`（重渲染 `NotesRich.BuildEditorRtf(html, ink)`；**不要**在 `RefreshTheme` 里改 `editor.ReadOnly`，由 `SetEditor` 管理）
  - 仍保留 `MainWindow.PasteNotesImageFromShortcut()`（现未调用）
- **`NotesRich.cs`**：`BuildEditorRtf(content)` 委托 `BuildEditorRtf(content, ink)`；`BuildRtf(List<RichBlock> sourceBlocks, bool ink)`；ink 时文字纯黑 `Color.FromArgb(17,17,17)`、忽略原色与背景、代码块底 `Color.FromArgb(240,240,240)`、`TryMakeDib(uri, gray, ...)` 图片灰度；默认主题保留 `InkR=31/InkG=45/InkB=39`、`CodeBgR=243/244/246`；`IsCodeBgColor` 同时识别 `#f3f6f4` 与 `#f0f0f0`
- **`QuickTools.cs`（新增，`MainWindow` partial）**：`OpenTools() / EnsureToolsPanel()`、`QuickToolsPanel`（`nameBox / kindCombo / targetBox / cards(FlowLayoutPanel, AllowDrop) / formVisible`；卡片单击 `LaunchAsync`、删除 `DeleteAsync`；`RefreshTheme()`）；测试钩子 `ToolCountForTest / ToolsForTest / FormVisibleForTest / CardsHostForTest / ToggleFormForTest / ToolNamesForTest / AddForTest / UploadFiles / LaunchAsync / DeleteAsync / FocusPrimary`；调用 `api/quick-tools`、`/add`、`/upload`、`/launch`、`/delete`；空态文案「还没有常用工具」
- **`RegressionDialogs.cs`**：`VerifyNotesDialog` 升级为 v3.0.44（7 按钮单行、管理菜单 10 项、无大纲、☰ 侧栏收起/展开、Ctrl+C/V 快捷校验（无焦点时 SKIP）、网址点击 → status「已打开网址：https://example.com/native-link」、墨水黑白与原色保留、PASS「笔记体验优化（v3.0.44）」）；新增 `VerifyQuickTools`（等待空态、CMD `control` 添加与打开干跑 status「已打开：控制面板」、上传 `sample-tool.txt`、删除、四套主题切换 root bg/面板/卡片/themeButton/弹窗、`ui_state` theme 轮询重试、切回 chat、PASS「常用工具与主题（v3.0.44）」）；`DialogTest` 在 notesVerify 后调用
- **`Regression.cs`（仅测试宿主 `#if ITEXE_TEST`）**：functional 测试中 `RefreshFixes(true)` 会因 `fixPolling` 守卫直接返回，已改为最多等待 15 秒循环直到 `fixes.Count == 1`（`Require(fixes.Count==1, "修改方案数量异常: "+fixes.Count)`）

### 3.5 测试文件改动

- **`tests/v3044_test.py`（新增，48 项检查）**：版本/文档、`quick_tools` 单测、`/api/open-url` 与 `/api/ui-state` theme、三端 v3.0.44 静态锚点（含 Web 顶栏/笔记 DOM/面板 DOM/app.js/css、Tk theme/controller/notes/tools、原生 Program/DirectCards/NotesDialog/NotesRich/QuickTools/RegressionDialogs）、C# 5 token、`NotesDialog/NotesRich/QuickTools` 双引号字面量禁用词、改动文件禁用词/缺字字符/编码
- **`tests/desktop_test.py`**：v3.0.44 Tk 测试（主界面、7 按钮/管理菜单/☰ 侧栏/Ctrl+C·V + 网址点击干跑/墨水主题黑白与原色保留、8.10 常用工具与四套主题）；侧栏底部按钮检查改为 6 按钮（笔记/常用工具同行）；顶栏响应式检查适配新主题按钮；236 项通过
- **`tests/webview2_test.py`**：笔记工具栏 7 项 + 管理 ▼ + 管理菜单 10 项、侧栏收起、网址识别 + 点击 toast、四套主题 + 弹窗/墨水黑白、常用工具添加/打开/上传/删除端到端；`notes_manage_click()` helper；启动 host 增加 `ITEXE_QUICK_TOOLS_DRY_RUN=1 / ITEXE_OPEN_URL_DRY_RUN=1`
- **`tests/ssh_terminal_test.py`**：适配侧栏「笔记/常用工具」元组锚点、`Bar(... toolsTabButton ...)`
- **`tests/v3038_test.py` ~ `v3043_test.py`**：适配版本号 3.0.44/1.34 与新工具栏/管理菜单/移除大纲锚点、`panelNotes` 切片到 `id="panelTools"` 为止
- **`tests/native_regression.py`**：host env 已含 `ITEXE_QUICK_TOOLS_DRY_RUN="1", ITEXE_OPEN_URL_DRY_RUN="1"`

---

## 4. 构建流程（可复现）

一键脚本（如仍在）：`C:\Users\2404056\AppData\Local\Temp\opencode\build_all_v3044.py`

它依次执行：

1. `build_exes`（等价 `C:\Users\2404056\AppData\Local\Temp\opencode\build_exes_v3044.py`）：
   - `python -X utf8 tools/make_icon.py`
   - `python -X utf8 -c "import sys; sys.path.insert(0,'tools'); import build_native; build_native.write_version_sources()"`
   - `python -X utf8 tools/version_sync.py --no-dist`
   - 删除 `dist\Windows AI助手.exe` / `Windows AI助手-协助端.exe`（旧名）
   - PyInstaller `--onefile --windowed` 打 `Windows AI助手-管理端.exe`（`desktop_controller.py`，版本资源 `build/version_controller.txt`，附带 `app.ico`、`remote_agent`、`app/resources`、`version.json`）与 `Windows AI助手-客户端.exe`（`desktop_agent.py`）
2. `python -X utf8 tools/build_native.py` → 编译原生宿主、写 `dist\原生管理端\使用说明.txt`、`sync_backend_sources()`、ISCC 生成 `dist\Windows AI助手-Setup-3.0.44.exe`
3. `python -X utf8 tools/pack_release.py` → `dist\Windows AI助手-v1.34-免安装版.zip`
4. 删除 `dist\快速启动版` 后 `python -X utf8 tools/build_fast.py` → `dist\Windows AI助手-v1.34-快速启动版.zip`
5. `python -X utf8 tools/build_webview2.py --skip-installer` → 重建 `dist\WebView2管理端`（同步 backend + 复制客户端 exe）

测试宿主 / 测试安装包：

- `python -X utf8 tools\build_native.py --test-installer` → `dist\Windows AI助手-Setup-Native-Test.exe`（测试完必须删除）
- `python -X utf8 tools\build_native.py --host-only --test-host` → `dist\原生管理端\管理端回归测试.exe`（测试完必须删除）
- 注意：两者都会先执行 `sync_backend_sources()`（把 `app/`、`web/`、`remote_agent/`、`server.py`、`version.json` 同步到 `dist\原生管理端\backend`，不会动 `dist\data`）；正式 `tools\build_native.py` 最后一次运行后生成的 `Windows AI助手-管理端.exe` 即为发布版，`--host-only --test-host` 不会覆盖它（只生成测试宿主）

清理：

```powershell
Remove-Item -LiteralPath "dist\Windows AI助手-Setup-Native-Test.exe" -Force
Remove-Item -LiteralPath "dist\原生管理端\管理端回归测试.exe" -Force
```

---

## 5. 测试与验收

所有测试使用临时 `ITEXE_DATA_DIR`（不碰 `dist\data`）；GUI / 重型原生测试不要并行运行。

| 测试 | 结果 | 日志（build\） |
|---|---|---|
| `tests/v3044_test.py` | 48 项通过 | `v3044_test_v3044.log` |
| `tests/v3043_test.py` | 64 项 | `v3043_test_v3044.log` |
| `tests/v3042_test.py` | 19 项 | `v3042_test_v3044.log` |
| `tests/v3041_test.py` | 21 项 | `v3041_test_v3044.log` |
| `tests/v3040_test.py` | 26 项 | `v3040_test_v3044.log` |
| `tests/v3039_test.py` | 52 项 | `v3039_test_v3044.log` |
| `tests/v3038_test.py` | 69 项 | `v3038_test_v3044.log` |
| `tests/desktop_test.py` | 236 项通过 | `desktop_test_v3044.log` |
| `tests/webview2_test.py` | 全流程通过（无 PAGEERROR / 回溯） | `webview2_test_v3044.log` |
| `tests/ssh_terminal_test.py` | 148 项 | `ssh_terminal_test_v3044.log` |
| `tests/exe_test.py` | 50 项 | `exe_test_v3044.log` |
| `tests/tools_test.py` | 143 项 | `tools_test_v3044.log` |
| `tests/smoke_test.py` | 33 项 | `smoke_test_v3044.log` |
| `tests/remote_test.py` | 64 项 | `remote_test_v3044.log` |
| `tests/round2_test.py` | 48 项 | `round2_test_v3044.log` |
| `tests/optimization_test.py` | PASS | `optimization_test_v3044.log` |
| 原生回归 `tests/native_regression.py`（dialogs / functional / visual / stress） | 4 模式 `ok: true` | `native_dialogs_v3044.log` 等 |
| 安装器 `tests/native_install_test.py`（default / upgrade / from-native） | 3 场景通过 | `install_default_v3044.log` 等 |
| 最终验收 | `TOTAL 95 FAILED 0` | `final_verify_v3044.log` |

- 构建日志：`build_exes_v3044.log`、`build_native_v3044.log`、`pack_release_v3044.log`、`build_fast_v3044.log`、`build_native_testinstaller_v3044.log`、`build_native_testhost_v3044.log`
- 编排脚本（如仍在临时目录）：
  - `run_other_tests_v3044.py`（ssh + v3038~v3044 + exe/tools/smoke/remote/round2/optimization，UTF-8 日志）
  - `run_install_v3044.py`（安装器三场景）
  - `run_native_regress_v3044.py dialogs functional visual stress`
  - `run_test_named_v3044.py <test名> <日志名> [超时]`
  - `run_final_verify_v3044.py` + `final_verify_v3044.py`（95 项最终验收，含产物/版本资源/后端同步/文档/zip/静态锚点/C#5/字面量/编码/dist\data 冻结哈希/全部日志）
- 探针（临时目录）：`probe_web_v3044.py`（真实 Chromium 打开 Web 全功能）、`probe_tk_v3044.py`、`probe_link_3044.py`、`probe_clear_v3044.py`（`#btnSettings/#btnClear/#btnReport`）、`probe_filtertag_v3044.py`、`probe_tools_add_v3044.py`

手动快速验证（需要临时服务）：

```powershell
$env:ITEXE_QUICK_TOOLS_DRY_RUN="1"; $env:ITEXE_OPEN_URL_DRY_RUN="1"
python -X utf8 tests\v3044_test.py
```

---

## 6. 工程约束（后续改动务必遵守）

1. **三端同步**：Web、Tk、原生功能 / 文案 / 锚点保持同步。
2. **禁用词**：全项目不得出现由「同」+「事」连写的内部用语（改用「对方」「其他人」；	ests/v3044_test.py 等会扫描）。
3. **缺字风险字符**：码位 U+25B8、U+25BE、U+21BB、U+25CB 四个字符禁用（这里只用码位表示）；下拉可用 ▼（U+25BC），三横线用 ☰（U+2630）。
4. **不得改动 `dist\data\` 真实数据**；历史安装包（`Setup-3.0.43.exe` 及更早、`v1.33` 及更早 zip）必须保留；保留任务栏 / 托盘防闪屏相关代码。
5. **C# 兼容 .NET 4.0 / C# 5**（`windows_native/*.cs`）：禁止 `$"`、`?.`、`nameof(`、`out var`、`out _`、模式匹配、元组、局部函数、C# 6 表达式体方法。`tests/v3044_test.py` 会扫描 9 个改动原生文件。
6. **双引号字面量禁用词**：`NotesDialog.cs` / `NotesRich.cs` / `QuickTools.cs` 的字符串字面量中不得含「支持 Ctrl」「本地保存」「从左侧选择」「点击」「双击」「提示」「说明」（注释不受限，`v3044_test` 用 `re.findall(r'"([^"\n]*)"', text)` 检查）。
7. **原生命中约束**：`FindButton` 不可与旧按钮重名；原生 `notesPanel` 禁止 `ComboBox`；目录树三端右键菜单精确项：
   - 空白：`["新建笔记","新建目录"]`
   - 目录：`["在此新建笔记","新建目录","删除目录"]`
   - 笔记：`["打开","重命名","导出","删除笔记"]`
8. **文件编码**：
   - `windows_native/*.cs`、`web/*`、`app/**/*.py`、`tests/*.py`、`server.py`、`version.json`、`README.md` 之外的 `*.md` 等源码：UTF-8 **无 BOM + LF**
   - `README.md`、`dist\使用说明.txt`：UTF-8 **无 BOM + CRLF**
   - `tools\build_native.py`：UTF-8 **有 BOM + CRLF**（注意别被编辑器改成无 BOM / LF）
   - `dist\原生管理端\使用说明.txt`：由 `build_native.py` 生成，UTF-8 **有 BOM + CRLF**
   - 本文件 `HANDOFF_v3.0.44.md`：UTF-8 无 BOM + CRLF，与 README 一致
9. **Python 零第三方依赖**（仅测试脚本 `webview2_test.py` 用 Playwright；PyInstaller / Pillow 仅打包构建期需要）。
10. **测试规范**：用临时 `ITEXE_DATA_DIR`；不并行运行 GUI / 重型原生测试；日志用 UTF-8 捕获（注意 PowerShell `*>` 会写 UTF-16LE）；测试 exe 测完删除；`tools/build_native.py` 修改后要验证 BOM + CRLF。

---

## 7. 本次踩过的坑与回归防线（避免重踩）

1. **Web `app.js` 顶栏监听区被覆盖**：v3.0.44 加主题 / 常用工具监听时曾误删 `#btnSettings → openSettings`、`#btnClear → clearChat`、`#btnReport → openReportModal` 三个绑定（测试在 `webview2_test.py` 的模型设置 / 新会话 / 导出报告处才暴露）。现已恢复，并在 `tests/v3044_test.py` 添加三条静态锚点守卫；改动 `bindEvents()` 顶栏区后先跑 `v3044_test.py`。
2. **管理菜单项「按标签筛选」**：该按钮 handler 调了 `e.stopPropagation()`，不会冒泡到 `#notesManageMenu` 的关闭监听；handler 中须 `notesOpenTagFilterMenu(); notesManageMenuClose();`（先按仍可见的按钮定位弹出标签菜单，再关管理菜单）。
3. **Tk 顶栏 1280 宽溢出**：新增主题按钮（约 75px）后，1280×720 且右侧「修改确认与还原」面板展开时顶栏总请求宽超过可用宽导致右侧按钮溢出。通过收紧 `top_in` 左右 `padx`（14→8）、tab 按钮 `padx`（8→6）与间隔（2→1）、右钮 `padx` 与间距、模型省略宽（120→108）解决；`desktop_test.py` 的响应式检查（`no_overlap`）会回归此点。改动顶栏控件宽度时务必重跑。
4. **原生 functional 测试竞态**：`RefreshFixes(bool force)` 在 `fixPolling` 为真时直接 return；`SendChat` finally 里 `Observe(RefreshFixes(true))` 与测试的 `await RefreshFixes(true)` 竞争，偶发 `fixes.Count == 0` 报「修改方案数量异常」。已在 `Regression.cs`（仅测试宿主）改为最多 15 秒轮询等待 `fixes.Count == 1`。
5. **WebView2 测试的 Playwright `fill` 焦点竞争**：`toolsFormToggle()` 通过 `setTimeout(..., 30)` 聚焦 `#toolTarget`；测试紧接着 `fill("#toolName")` 时，Playwright 在焦点被抢后会 `keyboard.insertText` 到错误输入框导致名称丢失（卡片名变 `control`）。测试已在展开表单后 `expect(page.locator("#toolTarget")).to_be_focused()` 再填 `#toolName`。
6. **WebView2 测试确认弹窗**：页面已有全局 `page.on("dialog", lambda d: d.accept())`；删除常用工具时不要再额外加 `page.once("dialog", ...)`（会报 `Dialog.accept: Cannot accept dialog which is already handled!` 并向日志写回溯）。
7. **Tk 剪贴板 / 链接测试**：
   - `clipboard_available()` 依赖外部 PowerShell 探测，当前会话可能返回 False 而 Tk 剪贴板实际可用；v3.0.44 测试改为用 `_tk44_copied` 是否非空判定跳过/执行。
   - Ctrl+C 复制后 `sel` 选区仍在，直接粘贴会替换掉选中的带色文本导致后续「墨水主题序列化保留原色」断言失败；测试在粘贴前 `tag_remove("sel", ...)`。
   - 粘贴网址后需调用 `_apply_link_tags()`，且用 `bbox("1.0+Nc")` 计算点击坐标 → `_on_editor_click(ev)` → 断言 `app._last_opened_url`。
8. **Tk 历史测试锚点**：`ssh_terminal_test.py` 的 Tk 侧栏行已改为 `("📝 笔记", self.open_notes, "🧰 常用工具", self.open_tools),`、原生 `Bar(..., notesTabButton, toolsTabButton, fixesButton)`；`v3038`~`v3043` 中 `panelNotes` 切片改为截到 `id="panelTools"` 之前（`panelNotes` 后紧跟 `panelTools`）。
9. **原生墨水文**：`NotesRich.BuildRtf(blocks, ink)` 在 ink 时必须输出纯黑 `Color.FromArgb(17,17,17)` 与统一代码底 `Color.FromArgb(240,240,240)`，`IsCodeBgColor` 两种底色都要识别；`RefreshTheme` 只重渲染不要改 `editor.ReadOnly`；`Program.ApplyTheme` 离开 ink 前取 `notesController.EditorContentForSave()` 传给 `RefreshTheme(notesContentBefore)` 以保留原色内容。
10. **安装器测试需要测试安装包**：`tests/native_install_test.py` 找 `dist\Windows AI助手-Setup-Native-Test.exe`（或 `build\Windows AI助手-Setup-Native-Test-{native}.exe`），正式构建不会生成它；需先执行 `python -X utf8 tools\build_native.py --test-installer`，测完删除该 exe。原生回归需要 `dist\原生管理端\管理端回归测试.exe`（`--host-only --test-host`），同样测完删除。
11. **PowerShell 输出编码**：`python ... *>` 在 Windows PowerShell 5.1 下写 UTF-16LE，读取时注意 `read_text(encoding="utf-16")`；建议用临时 `run_*_v3044.py` 这类 Python 包装器以 `subprocess` 捕获并以 UTF-8 写 `build\*.log`。

---

## 8. 关键文件速查

| 路径 | 说明 |
|---|---|
| `version.json` | `native` / `app` 版本号唯一来源 |
| `server.py` | HTTP 路由（`/api/quick-tools*`、`/api/open-url`、`/api/ui-state`） |
| `app/quick_tools.py` | 常用工具存储 / 上传 / 启动 / 干跑 / URL 校验 |
| `app/notes.py` | 笔记 CRUD、历史、回收站、标签、搜索、Markdown 导入导出（含链接） |
| `web/index.html` / `web/app.js` / `web/styles.css` | Web 版（主题、笔记、常用工具） |
| `app/desktop/theme.py` | Tk 四套主题调色板 + 递归换肤 |
| `app/desktop/controller.py` | Tk 主控（顶栏、侧栏、页签、主题、内嵌笔记 / 常用工具、`open_url`） |
| `app/desktop/notes_window.py` | Tk 内嵌笔记（7 按钮、管理菜单、☰、Ctrl+C/V、链接、墨水标签色） |
| `app/desktop/quick_tools_window.py` | Tk 常用工具面板 |
| `windows_native/Program.cs` | 原生主窗体（themeButton、toolsTabButton、ApplyTheme、ShowThemeMenu） |
| `windows_native/DirectCards.cs` | 原生 `Theme` 四套调色板、`Theme.Apply`、标题栏、`ThemeMenuRenderer` |
| `windows_native/NotesDialog.cs` | 原生笔记（7 按钮、管理菜单、☰ 侧栏、ProcessCmdKey 复制粘贴、LinkClicked、RefreshTheme） |
| `windows_native/NotesRich.cs` | 富文本 ↔ RTF（ink 黑白 / 灰度 / 代码底色 / `IsCodeBgColor`） |
| `windows_native/QuickTools.cs` | 原生常用工具内嵌页 + 测试钩子 |
| `windows_native/RegressionDialogs.cs` | 原生 `dialogs` 回归（`VerifyNotesDialog`、`VerifyQuickTools`、PASS v3.0.44） |
| `windows_native/Regression.cs` | 原生 `functional` 等回归（`#if ITEXE_TEST`） |
| `tests/v3044_test.py` | v3.0.44 回归（48 项，含三端静态锚点 + 编码/禁用词/C#5） |
| `tools/build_native.py` | 原生构建（含 `GUIDE_RELEASE_NOTES`；BOM+CRLF） |
| `build/final_verify_v3044.log` | 最终验收日志（95 项，0 失败） |
| `C:\Users\2404056\AppData\Local\Temp\opencode\*_v3044.py` | 本轮构建 / 测试 / 验收编排脚本与探针（临时目录，可能被清理；如缺失可参照 build 日志与 tests 脚本重建） |

---

## 9. 建议的下一步（如有后续迭代）

1. 人工冒烟：在真实桌面会话安装 `dist\Windows AI助手-Setup-3.0.44.exe`，验证覆盖升级后 `data\notes` 与 `data\quick_tools.json` 保留；拖拽文件到常用工具面板；默认浏览器打开笔记链接；四套主题下逐个弹窗观感。
2. 发布前可再跑一次完整回归顺序（见第 4、5 节），并确认 `dist\Windows AI助手-Setup-Native-Test.exe`、`dist\原生管理端\管理端回归测试.exe` 已删除。
3. 若下一轮新增/调整 `v3044_test.py` 检查项数量，同步更新 `final_verify_v3044.py`（临时脚本）中「48 项检查」的文案；README 的 v3.0.44 段落未写死 v3044 数量，无需改。
4. `build\快速启动版` 目录为 `tools/build_fast.py` 打包中间目录（打包后保留），不属于测试残留；如需清理发布目录可手动删除。
