# Handoff 文档：Windows AI助手 v3.0.57 / v1.47

## 本轮问题（4 项）

1. 切换主题后，会话中有些文字无法正常显示（黑夜主机主题下用户气泡、待确认方案卡片等出现浅底浅字 / 浅底深字看不清），需要对已有四套主题做适配。
2. 双击 AI 图标后的「开发者信息」弹窗除开发者信息外，还需要显示版本号。
3. SSH 终端页面左侧主机处于连接状态时需要显示「已连接」（类似主页面左侧主机），未连接时不显示任何状态。
4. SSH 终端页中终端会话与下方 AI 执行窗口之间支持上下拖动调整窗口大小，方便查看。

## 根因

- Web：会话区域 `.user-bubble` / `.proposal-chip` / `.md` 系列 / `.tool-chip` / `.user-doc-chip` / `.preamble-text` / `.ssh-ai-log` 等大量使用固定浅色或硬编码颜色，黑夜 / 护眼 / 墨水主题下文字变量 `--text` 变为浅色或深色后与浅底冲突。
- Tk：聊天与 SSH AI 渲染大量使用硬编码浅色（`#eff6f2` / `#fff8ec` / `#f8fbf9` / `#eef2f0` 等）和固定 `#ffffff`，主题切换时无法按语义色替换；ttk 主机树标签颜色也不随 `apply_theme` 自动刷新。
- 原生：`Feed.cs` 的 `Rtf.Header` 是固定 24 色 `\colortbl`，切换主题不会改变已有会话文字颜色；`TableCard.cs` 的表格 / 代码卡片也是静态颜色；SSH AI 结果区背景仍硬编码浅色。
- 开发者信息三端均只输出开发者与联系方式两行；SSH 左侧主机列表三端都没有连接状态展示；SSH 终端与 AI 结果面板之间没有分隔拖动控件。

## 方案与修复

### 主题适配（三端同步）

- **Web**（`web/styles.css`）：`:root` 与 night / eye / ink 新增 `--bubble-bg/--bubble-border/--code-bg/--code-border/--code-text/--pre-bg/--pre-text/--quote-bg/--table-head-bg/--md-text`；在 ink 主题段后追加 v3.0.57 非默认主题覆盖块（仅 `html[data-theme]:not([data-theme="default"])`，默认主题不变），覆盖用户气泡、SSH AI 用户任务气泡、附件 / 文档标签、工具步骤及状态、待确认方案卡片 / 标签 / 图标、思考行、错误 / lint 条、Markdown 正文 / 行内代码 / 代码块 / 引用 / 表格表头、过程说明、SSH AI 输出等。
- **Tk**（`app/desktop/theme.py` / `controller.py` / `markdown_view.py` / `ssh_terminal.py`）：`C` 与 night / eye / ink 新增语义色 `bubble_bg/bubble_border/chip_bg/proposal_bg/proposal_border/proposal_tag_bg/proposal_tag_fg/preamble_bg/preamble_border/ai_bg/step_bg/inline_code_bg/out_bg/note_bg/table_bg/table_head_bg`；`_theme_color_map` extras 补充旧硬编码浅色映射；聊天用户气泡、工具步骤、方案卡片与标签、过程说明、Markdown 行内代码 / 表格表头 / 表格背景、SSH AI 面板 / 任务气泡 / 步骤 / 代码块 / 过程说明全部改用 `C[...]`；`ssh_terminal.py` 的 `#ffffff` 等硬编码色替换为 `C["panel"]` / `C["on_dark"]`；`SshTerminalWindow.refresh_theme()` 重建主机树标签颜色。
- **原生**（`windows_native/Feed.cs` / `DirectCards.cs` / `TableCard.cs`）：`Rtf.Header()` 按 `Theme.Current` 生成 `\colortbl`（默认 24 色与历史完全一致，night / eye / ink 提供对应 24 色映射）；新增 `Rtf.ColorTableFragment()` / `Rtf.ReplaceColorTable(rtf)`；`ChatFeed.RefreshThemeRtf()` 仅替换已有 RTF 的 `{\colortbl...}` 段，保留内容、格式与叠加卡片；`Theme.Apply → Recolor` 中针对 `ChatFeed` 调用刷新；`TableCard` 与 `CodeCard` 的静态颜色改为按 `Theme.*` 动态取色；`SshTerminal.cs` 的 AI 结果区背景 / `NewAiFeed` 改为 `Theme.White`。

### 开发者信息版本号（三端同步）

- **Tk**（`app/desktop/about_help.py`）：`show_developer_info` 新增「版本信息：{display_version()}」行（v1.47）。
- **Web**（`web/index.html` / `web/app.js`）：`#devInfoModal` 增加 `#devInfoVersion` 行；新增 `devInfoSetVersion()`，`showDeveloperInfo()` 优先取 `state.status.version`，缺失时回退 `/api/meta`；`applyStatus()` 同步填充。
- **原生**（`windows_native/Program.cs`）：`ShowDeveloperInfo()` 的 `ShowNotice` 消息新增「版本信息：v{Program.Version}」行；`RegressionDialogs.cs` 更新断言（弹窗高度仍 <= 200）。

### SSH 左侧主机已连接状态（三端同步）

- **Web**（`web/app.js` / `web/styles.css`）：`sshRenderHostTree` 的 `hostHtml` 仅在 `hs && hs.alive && hs.id` 时渲染「已连接」徽标（运行中另显示「AI执行中」），未连接不输出任何状态；删除旧 `strong::after` 规则并新增 `.ssh-tree-badge.connected` / `.ai-busy` 样式。
- **Tk**（`app/desktop/ssh_terminal.py`）：`_host_is_connected(key)` 仅对存活会话返回 True；`_refresh_host_tree` 在已连接主机文本后追加「  ·  已连接」并使用 `host_conn` 标签（绿色加粗）；会话结束 / 切换 / 断开时刷新主机树。
- **原生**（`windows_native/SshTerminal.cs`）：`SshHostList` 新增 `Row.Key`、`SetStates(connected, aiBusy)`、`ApplyRowStates`、`ConnectedForTest` / `KeyForTitleForTest`，OnPaint 在主机卡片标题行右侧绘制圆角「已连接」徽标（`Theme.Selected` 底 + `Theme.Green` 字）；`SshTerminalSession.SyncHostListStates()` 收集每台主机存活 / AI 状态并在 `UpdateButtons` / `CloseAllHostSessions` 等状态变化处刷新。

### SSH 终端与 AI 执行窗口上下拖动分隔条（三端同步）

- **Web**（`web/index.html` / `web/styles.css` / `web/app.js`）：`#sshScreen` 与 `#sshAiPanel` 之间新增 `#sshAiSplitter`（`role="separator"`、水平方向）；新增 `SSH_AI_HEIGHT_STORE='itexe_ssh_ai_height'`、`sshAiHeightBounds()`、`sshAiApplyHeight()`、`sshAiSyncLayout()`、`sshAiBindSplitter()`；mousedown + document mousemove/mouseup 拖动改 AI 面板高度（向上拖增大，限制最小 90 / 按 `.ssh-main` 高度扣除固定区与终端最小 150），写入 localStorage；双击恢复默认并移除记忆；AI 面板显示 / 恢复 / 窗口缩放时同步。
- **Tk**（`app/desktop/ssh_terminal.py`）：`right` 中创建 `ai_splitter`（高 9，`cursor="sb_v_double_arrow"`，居中抓手）；`_ai_show_panel` 按 `ai_bar → ai_panel → ai_splitter` 的 bottom 打包顺序显示（分隔条位于终端与面板之间），`_hide_ai_panel` 一并隐藏；`_apply_ai_panel_height` / `_set_ai_panel_height` 修改 `ai_scroll_wrap` 高度并夹紧 90~按右侧高度扣除固定区与终端最小 140；拖动公式 `start_h + (start_y - cur_y)`，双击恢复 232。
- **原生**（`windows_native/SshTerminal.cs`）：右侧 `Stack(36, -100, 7, 20, 42, 150)` 增加第 2 行分隔条（aiStatus→3、aiBar→4、aiLog→5）；新增 `SshAiSplitter` 自绘控件（水平拖动、`Cursors.HSplit`、双击、测试辅助 `SimulateDragForTest`）；`SshTerminalSession` 新增 `aiSplitter`、`aiLogHeight`（默认 190，从 `ui_state.json` 读 `ssh_ai_height`，拖动结束 / 双击写回）、`SetAiLogHeight`（夹紧 80~动态最大值）、`BindAiSplitter`；`ShowAiLog` 操作 `RowStyles[2]`（7/0）与 `RowStyles[5]`（日志高度/0）。

## 测试

- 新增 `tests/v3057_test.py`：
  - 版本号 / 文档校验（当前 `3.0.57` / `1.47`，保留 v3.0.56 / v1.46 历史）；
  - 三端静态锚点（Web 主题变量与覆盖块 / 开发者版本 / SSH 徽标 / 分隔条；Tk 语义色与渲染 / 版本行 / 主机连接判定 / 分隔条；原生 RTF 动态色表与刷新 / 表格代码卡片主题色 / 开发者版本 / 主机徽标 / 分隔条）；
  - Tk 行为探针：四套主题语义色对比度（主文字 >= 7、辅助 >= 4.5）、默认语义色不变、旧硬编码色映射、开发者信息弹窗含「版本信息：v1.47」、主机连接状态判定、分隔条拖动公式与高度夹紧；
  - Web 真实页面 Playwright 探针（隔离数据目录启动 `server.py`）：四套主题下用户气泡 / 方案卡片 / 标签 / Markdown 正文 / 行内代码 / 代码块 / 引用 / 表头 / 工具步骤 / 过程说明 / 附件标签的真实计算样式对比度 >= 4.5，默认主题保持原色；开发者信息弹窗显示 v1.47；未连接主机不显示徽标；分隔条拖动到 170px 并写 localStorage、双击重置；全程无脚本错误；
  - C# 5 语法、禁用词、缺字风险字符与编码规范检查。
- `tests/v3042_test.py` ~ `tests/v3056_test.py` 适配当前版本号 `3.0.57` / `1.47`（保留各自历史文档断言）；`tests/v3041_test.py` / `tests/ssh_terminal_test.py` / `tests/webview2_test.py` 适配语义色与开发者信息版本行断言。

## 文档与版本

- 版本号推进为原生 `v3.0.57`、桌面版 `v1.47`（`version.json`、`app/__init__.py`、`tools/version_sync.py`、`tools/build_native.py` GUIDE_RELEASE_NOTES）。
- `README.md` 新增 v3.0.57 章节并更新最新版本说明；`dist/使用说明.txt` 新增 v1.47 更新说明；`HANDOFF_v3.0.57.md` 本文件。
- `dist/data` 真实数据与历史安装包（v3.0.56 及更早、v1.46 zip 及更早）保持不动，不代装。

## 最终结果

- 最终验收日志：`build\final_verify_v3057.log`（`TOTAL non-GUI + GUI failures 0`、`TOTAL failures 0`；全部单测、GUI 端到端、C# 编译、版本同步与打包产物检查通过）。
- 单测（exit 0）：`tests/v3057_test.py` 30 项（四套主题语义色对比度与默认色不变、主题映射、开发者信息弹窗版本行、SSH 主机连接判定、分隔条拖动公式与夹紧、Web 真实页面 Playwright 四主题计算样式对比度 / 版本号 / 未连接主机无徽标 / 分隔条拖动持久化与双击重置、C# 5 / 禁用词 / 编码检查）；`v3038_test.py` 69 项、`v3039_test.py` 52 项、`v3040_test.py` 26 项、`v3041_test.py` 21 项、`v3042_test.py` 19 项、`v3043_test.py` 64 项、`v3044_test.py` 48 项、`v3045_test.py` 28 项、`v3046_test.py` 23 项、`v3047_test.py` 15 项、`v3048_test.py` 7 项、`v3049_test.py` 43 项、`v3050_test.py` 24 项、`v3051_test.py` 27 项、`v3052_test.py` 12 项、`v3053_test.py` 7 项、`v3054_test.py` 32 项、`v3055_test.py` 31 项、`v3056_test.py` 19 项；`optimization_test.py` PASS；`round2_test.py` 48 项；`smoke_test.py` 33 项；`tools_test.py` 143 项；`remote_test.py` 64 项；`ssh_terminal_test.py` 148 项；`desktop_test.py` 268 项；`exe_test.py` 50 项。
- 端到端：`tests/webview2_test.py` 在重建后的 WebView2 管理端 + 同步后端上全部 PASS（47 条 PASS，开发者信息弹窗显示「开发者：一颗种子」「联系方式：fudanwuxi@126.com」「版本信息：v1.47」三项文案）；`tests/native_regression.py` 的 dialogs / functional / visual / stress 四模式全部 exit 0（`d2d_frames` 280 / 74 / 15 / 16），其中 dialogs 模式真实窗口回归覆盖：四套主题下会话 RTF 颜色表与已有会话 `\colortbl` 替换、开发者信息弹窗含「版本信息：v3.0.57」、SSH 左侧主机卡片仅已连接时显示「已连接」徽标（断开后清除）、SSH 分隔条显示与上下拖动调整 AI 结果窗口高度 / 双击重置；`tests/v3057_test.py` 的 Web Playwright 与 Tk 行为探针同样验证四主题对比度、版本号、主机连接状态与分隔条拖动。
- C# 编译：`windows_native` 源码（含 `build/NativeVersion.g.cs`）分别以普通与 `/define:ITEXE_TEST` 模式通过 csc 编译（exit 0）；`tools/version_sync.py --check` 通过（`版本一致：native=3.0.57  app=1.47`）。
- 原生安装器：`tests/native_install_test.py` 默认迁移、`--from-native`（v3.0.2 升级）、`--upgrade`（WebView2 v2.0.2 升级）三个场景在 `--test-installer` 生成的独立测试安装包（测试 AppId、无 AppMutex）上全部 PASS（`build/install_{default,fromnative,upgrade}_v3057.log`），覆盖数据迁移 / 重装保留 / 实际启动 / 卸载保留。正式 `dist\Windows AI助手-Setup-3.0.57.exe` 已生成；因用户当前正在运行的已安装 v3.0.54 管理端占用 `Local\WindowsAIAssistant_Controller_v1` 且不应擅自关闭，未执行直接针对正式包的 production 场景（测试包与正式包仅 AppId / AppMutex / 快捷方式等构建配置差异，核心安装脚本、文件与启动流程已由三个场景覆盖）。
- 打包产物（只汇报，不代装；历史安装包与 `dist\data` 真实数据保持不动）：`dist\Windows AI助手-Setup-3.0.57.exe`（27,763,075 字节）、`dist\Windows AI助手-v1.47-免安装版.zip`（29,110,435 字节）、`dist\Windows AI助手-v1.47-快速启动版.zip`（43,709,253 字节）、`dist\Windows AI助手-管理端.exe`（15,485,559 字节）/ `dist\Windows AI助手-客户端.exe`（13,933,726 字节）；同步重建 `dist\原生管理端\`（管理端 exe 634,880 字节、`使用说明.txt` 101,341 字节）、`dist\WebView2管理端\`（管理端 exe 50,176 字节）、`dist\Windows AI助手-Setup-2.0.2.exe`（29,597,507 字节）与 `dist\快速启动版\` 目录；临时测试产物 `dist\Windows AI助手-Setup-Native-Test.exe`、`dist\原生管理端\管理端回归测试.exe`、根目录 `Windows AI助手-*.spec` 已清理。历史 `Setup-3.0.56.exe` 及更早安装包、v1.46 两个 zip 与 `dist\data\` 均未改动。
