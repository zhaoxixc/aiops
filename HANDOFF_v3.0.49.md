# Handoff 文档：Windows AI助手 v3.0.49 / v1.39

## 本轮需求（4 项）

1. 修复常用工具 CMD 命令无法运行（`netsh wlan show interfaces` 弹出「Windows 找不到文件」）；常用工具卡片支持拖拽移动位置，卡片一页放不下时支持翻页 / 页码跳转。
2. 导出报告支持「仅导出当前会话（本次诊断）」。
3. SSH 终端支持从本地上传到主机、从主机下载文件到本地。
4. 三端同步（原生 WinForms / Tk 管理端 / Web）与版本号推进到 v3.0.49 / 桌面版 v1.39。

## 主要改动

### 常用工具
- `app/quick_tools.py`：新增 `command_launch_plan(target)`。普通 CMD 命令用 `cmd.exe /d /s /k "<命令>"` + `CREATE_NEW_CONSOLE` 在独立控制台执行并保留输出；`control` / `ms-settings:` 等 GUI 命令用隐藏 `cmd.exe /d /s /c "<命令>"`（`CREATE_NO_WINDOW`）；网址继续 `os.startfile`。不再把整条命令作为 `start "" <cmd>` 的 list 参数。新增 `reorder_tools(ids)`（必须与现有工具 id 集合完全一致，否则 `ValueError`）。
- `server.py`：新增 `POST /api/quick-tools/reorder`（返回 `{ok:true, tools}`）；`/api/quick-tools/launch` 干跑额外返回 `launch_mode` / `argv` / `command_line`。
- Web：`web/index.html` 新增 `#toolsPager`（`#btnToolsPrev`、`#toolsPageNums`、`#btnToolsNext`、`#toolsPageInput`、`#btnToolsPageGo`）；`web/app.js` 动态计算每页容量（`toolsPageSize()` + `ResizeObserver`）、页码跳转、卡片 `dragstart/dragend` 拖拽排序并调用 `/api/quick-tools/reorder`。
- Tk：`app/desktop/quick_tools_window.py` 按卡片区实际宽高计算分页（`_measure_page_size` / `page_step` / `jump_page`），卡片拖拽（`_drag_press/_drag_motion/_drag_release`）调用 `quick_tools.reorder_tools`。
- 原生：`windows_native/QuickTools.cs` 新增 `BuildPager` / `GoPage` / `JumpPage` / `MeasurePageSize` / `UpdatePager`、`QuickToolTile` 拖拽（`DoDragDrop("ITEXEQuickToolId", ...)`）与 `EnableReorderDrop`、`ReorderAsync` 调 `/api/quick-tools/reorder`、`PagerVisibleForTest` 等测试钩子；保留 `layout = Stack(46, 0, -100);` 与原右键菜单三项。

### 导出报告仅当前会话
- `app/state.py`：`add_report_entry()` 自动写入当前 `session_id`。
- `app/fixes.py`：`create_fix_from_proposal()` 写入 `session_id`。
- `app/report.py`：新增 `_session_filter()`；`report_summary(..., scope="session")` 与 `build_report(..., scope="session")` 只包含当前会话记录与修改方案（旧方案按本轮 `proposal_ids` 兼容归属），报告范围显示「仅当前会话（本次诊断）」，空状态为「当前会话暂无排查记录与修改方案」。
- `server.py`：`GET /api/report/summary` 支持 `scope` / `session_id`，`GET /api/report` 支持 `scope=session`。
- 三端入口：原生 `windows_native/Dialogs.cs` 第三张选项卡片「当前会话排障报告 / 导出当前会话」+ `Operations.cs` 文件名标签「当前会话」；Tk `app/desktop/controller.py` 三个导出范围按钮与 `session` 白名单；Web `#reportSession` + 摘要 `scope=session` + `downloadReport('session')`；`windows_host/Program.cs` 透传 `session` 与「当前会话」文件名标签。

### SSH 文件上传 / 下载
- `app/ssh_terminal.py`：新增 `find_scp()`、`build_scp_argv()`（`-P` 端口、`-r` 递归、`-i` 私钥、`-o ProxyJump=...`、密码认证不启用 BatchMode、密钥 / Agent 使用 `BatchMode=yes`，密码绝不进入 argv）、`SshTransfer`（复用 `_ConPtyProcess` 运行 scp，自动应答密码 / 主机指纹提示，支持输出收集、取消、超时、暂存清理）、`start_upload()` / `start_download()` / `transfer_info()` / `cancel_transfer()` / `resolve_transfer_file()` / `transfer_archive()` / `release_transfer()`。
- `server.py`：新增 `POST /api/ssh/upload`（支持 `paths` 本机路径与 `files` base64，Web 端单次上限 20MB）、`POST /api/ssh/download`，`GET /api/ssh/transfer/status|file|archive`，`POST /api/ssh/transfer/cancel|release`。
- 三端入口：原生 `windows_native/SshTerminal.cs` 工具栏「上传 / 下载」（工具栏列宽收紧为 36 / 74 / 46×7，保证 1384px 窗口下状态文字仍完整显示）、右键菜单「上传文件到主机… / 从主机下载文件…」、`UploadDialogAsync` / `DownloadDialogAsync` / `StartUploadAsync` / `StartDownloadAsync` / `WaitTransferAsync`；Tk `app/desktop/ssh_terminal.py` 工具栏与右键菜单入口、`_upload_files` / `_download_file` / `_start_upload_paths` / `_start_download_path` / `watch_transfer` / `download_files_to`，`app/desktop/theme.py` 新增 `upload` / `download` 图标；Web `#btnSshUpload` / `#btnSshDownload` / `#sshUploadInput`、右键菜单项、`sshPickUpload` / `sshUploadPicked` / `sshWaitTransfer` / `sshPickDownload` 与 blob 下载。
- 测试桩：新增 `tests/fake_scp.py`（本地目录模拟远端根，支持密码 / 主机指纹提示、失败、延时、递归与调用日志）。

## 测试

- 新增 `tests/v3049_test.py`：版本与文档、CMD 启动计划与干跑、排序 / 分页接口与三端静态锚点、当前会话报告后端 / HTTP / 三端入口、SSH 文件传输单元与 HTTP 端到端（上传 / base64 / 目录 / 下载 / ZIP / 取消 / 失败 / 密码 / 主机指纹）、C# 5 语法 / 禁用词 / 编码检查。
- `tests/desktop_test.py`：新增 Tk 常用工具分页 / 页码跳转 / 排序、Tk SSH 上传下载、Tk 当前会话报告导出端到端。
- `tests/webview2_test.py`：SSH 工具栏上传 / 下载按钮与右键菜单新项断言。
- `tests/v3042_test.py` ~ `tests/v3048_test.py`：适配版本号 3.0.49 / 1.39。
- 原生 `RegressionDialogs.cs`：VerifyQuickTools 分页 / 跳转 / 排序持久化断言、导出报告三张选项卡片与当前会话按钮、SSH 上传 / 下载按钮与菜单项断言。

## 验收结果

- 最终验收：`TOTAL 114 FAILED 0`（详见 `build\final_verify_v3049.log`）
- 构建产物：`dist\Windows AI助手-Setup-3.0.49.exe`、`dist\Windows AI助手-v1.39-免安装版.zip`、`dist\Windows AI助手-v1.39-快速启动版.zip`、`dist\原生管理端\`、`dist\WebView2管理端\` 全部重新构建并通过版本同步校验
- 自动化测试：`tests/v3049_test.py` 43 项；`tests/v3042_test.py` ~ `tests/v3048_test.py`（19 / 64 / 48 / 28 / 23 / 15 / 7 项）；`tests/desktop_test.py` 243 项（剪贴板 / 截屏不可用时 240 项）；`tests/webview2_test.py`；`ssh_terminal_test.py` 148 项；`exe_test.py` 50 项；`tools_test.py` 141 项（锁屏截屏跳过）；`smoke_test.py` 33 项；`remote_test.py` 64 项；`round2_test.py` 48 项；`optimization_test.py` 全部通过
- 原生回归四模式（dialogs / functional / visual / stress）全部通过：含「PASS 常用工具分页与拖拽排序（v3.0.49）」「PASS 导出报告当前会话（v3.0.49）」及 SSH 上传 / 下载按钮与菜单断言
- 安装器三场景（default / upgrade / from-native）全部通过，测试用 exe（`管理端回归测试.exe`、`Windows AI助手-Setup-Native-Test.exe`）已清理
- 版本号：`version.json` = native `3.0.49` / app `1.39`
- `dist\data\` 真实数据保持冻结（`agent.json` `4E57CE36D3147CA6` / `agent_audit.log` `CA08B9A5C9C07A9B` / `agent_trust.json` `255B80CB5596338B`），未改写；历史安装包保留。
