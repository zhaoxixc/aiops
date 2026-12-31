# Handoff 文档：Windows AI助手 v3.0.55 / v1.45

## 本轮问题（4 项）

1. SSH 终端在左侧点击另一台主机时会调用 `/api/ssh/close` 关闭上一台主机的 SSH 会话，且全局只保存一份终端画面、AI 执行状态与输出，切回旧主机后会话已被断开、AI 结果丢失。
2. SSH 终端底部保留整行提示（「提示：点击左侧主机直接连接…」），原生 / Tk 左侧主机列表上方保留「右键空白处：添加主机 / 新建分组」提示（Web 为 `.ssh-side-tip`），占用界面空间。
3. SSH 终端「AI执行」输出样式与 AI 诊断不一致：用户任务以「你：」纯文本显示、缺少助手头部、最终回答前有「AI 回答：」标签，步骤与回答排版不够贴近 AI 诊断。
4. 导出报告「当前会话」沿用 `排障报告_…` / `当前会话_…` 文件名，无法从文件名直接看出诊断主机、IP 与导出时间。

## 方案

- **每台主机独立 SSH 会话与 AI 输出（原生 / Tk / Web 三端同步）**：以主机 key（`saved:<id>` / `config:<alias或label>:<user>:<port>`）维护每台主机的 HostState（连接参数、SSH 会话 id、终端画面与回滚历史、AI 运行状态 / 请求号 / 结果 / 输出节点）。点击左侧主机只切换活动主机与视图：不关闭旧会话；每台主机的读循环继续更新各自缓存（Web 切回时从 `cursor=0` 重新拉取后端 reset 快照）；AI 事件按主机归属更新对应的状态与输出；切回时恢复该主机的终端画面、状态栏、AI 面板与导出按钮状态。仅应用退出 / 关闭 SSH 终端、删除主机或显式断开时关闭对应会话（退出时关闭全部主机）。
- **后端 AI 互斥按 SSH 会话隔离**：`/api/ssh/ai/stream` 的互斥键由全局改为 `/api/ssh` 会话 id（`_SSH_AI_BY_SESSION`），不同主机可同时执行 AI，同一 SSH 会话并发仍返回 409 `ssh_ai_busy`。
- **去除 SSH 底部 / 左侧提示**：Web 移除 `web/index.html` 的 `.ssh-side-tip` 与 `web/styles.css` 对应样式；Tk 与原生移除底部整行提示 Label 及左侧「右键空白处：添加主机 / 新建分组」Label，并调整布局行数与列。
- **AI 输出样式参考 AI 诊断**：用户任务右对齐浅绿气泡（原生 `Rtf.UserMessage`、Tk 右对齐任务气泡、Web `.ai-user` 右对齐 + `.ai-user-text` 气泡），用户气泡后追加助手头部（`Windows AI助手` + 当前模型名；原生 `SshAiTranscript.AssistantHead`、Tk `_ai_insert_assistant_head`、Web `.ai-head.msg-head`），移除「AI 回答：」标签；保留可折叠思考、过程说明、步骤标签 + 命令 / 输出代码块、最终 Markdown 回答、停止 / 错误提示。
- **导出「当前会话」文件名**：仅 `scope=session` 改为 `AI诊断_<主机名>_<IP>_<YYYYMMDDHHMMSS>.md`；`scope=current` / `scope=all` 保持原名。本机取主机名 + 本机出网 IP（`app/util.py:local_ipv4()`，`/api/status` 新增 `local_ip`，Tk `local_status()` 同步），远程取设备 `info.hostname` / 名称 + `host`。`app/report.py` 新增 `_filename_part()` / `session_export_filename()`；`server.py` 新增 `GET /api/report/filename?scope=session&device_id=` 与 `_session_export_host()`，`/api/report?download=1&scope=session` 的 `Content-Disposition`（`filename*`）与 `X-Export-Filename` 同步新文件名；Web `reportExportFilename()`、Tk `controller.export_report()`、原生 `Operations.SessionReportFileName()`、WebView2 宿主 `SaveReport()` 使用同一命名规则。

## 修复

### 后端（`app/util.py` / `app/report.py` / `server.py`）

- `app/util.py`：新增 `local_ipv4()`（UDP connect 探测默认出站网卡 IPv4，不实际发包；失败回退主机名解析，再回退 `127.0.0.1`）。
- `app/report.py`：新增 `_filename_part()`（清理 `\ / : * ? " < > |` 与空白为下划线，去首尾 `._ `，最长 60 字）与 `session_export_filename(host_name, ip, when=None)`，输出 `AI诊断_<主机名>_<IP>_<yyyyMMddHHmmss>.md`。
- `server.py`：
  - `/api/status` 返回 `local_ip`；
  - 新增 `GET /api/report/filename`（`scope=session` 调 `session_export_filename(_session_export_host(device_id))`，`current` / 其他返回原名 `排障报告_当前设备_<时间>.md` / `排障报告_全部设备_<时间>.md`）；
  - 新增 `Handler._session_export_host(device_id)`：本机用 `socket.gethostname()` + `local_ipv4()`；远程设备用 `info.hostname`（缺失回退设备 `name` / id）+ `record.host`；
  - `/api/report?download=1&scope=session` 的 `Content-Disposition` 的 `filename*` 与 `X-Export-Filename` 使用新文件名，`scope=current/all` 保持 `排障报告_<时间>.md`；
  - `/api/ssh/ai` 互斥由全局 `_SSH_AI_ACTIVE` 改为按 SSH 会话 `_SSH_AI_BY_SESSION`（`if _SSH_AI_BY_SESSION.get(sid) in _SSH_AI_ACTIVE`），不同主机并发互不影响，同一会话并发仍 409 `ssh_ai_busy`。
- `windows_host/Program.cs`：WebView2 宿主 `SaveReport("session", ...)` 请求 `api/report/filename?scope=session&device_id=` 取新文件名作为保存对话框默认文件名（失败回退 `AI诊断_本机_IP_<时间>.md`）；`current` / `all` 保持 `排障报告_当前设备_<时间>.md` / `排障报告_全部设备_<时间>.md`。

### Web / WebView2（`web/app.js` / `web/styles.css` / `web/index.html`）

- `web/app.js`：
  - 新增 `ssh.hosts` / `ssh.activeKey` / `sshHostKey()` / `sshFieldsFromItem()` / `sshNewAiState()` / `sshCreateHostState()` / `sshActiveHost()` / `sshActiveAi()` / `sshSwitchHost()` / `sshApplyFieldsToInputs()` / `sshSyncActiveToHost()` / `sshHostStatusFor()` / `sshDropHostById()` / `sshCloseAllHostSessions()`；
  - `sshConnectHost()`：存活主机只切换视图；未连接主机才询问密码并连接；连接中（`hs.connecting`）避免重复发起；`sshConnect()` 记录 `connectKey`，连接返回时若用户已切换主机，会话保存在目标主机后台，不覆盖当前画面、不清空当前主机输入框；
  - `sshSwitchHost()`：`token++` 停止上一台主机轮询但不关闭后端会话，切换输入框字段、`cursor=0` 重新拉取 reset 快照、恢复该主机 AI 输出节点 / 状态 / 导出按钮；`sshPollLoop()` 只在当前活动且 token 匹配时写画面；
  - AI 助手：每台主机独立 `ai.logEl` 节点与状态（`running` / `requestId` / `result` / `panelVisible` / `statusText` / `statusTone`），SSE 流始终写入发起主机的节点与状态，切回时 `sshAiRestoreForActive()` 挂载该节点并恢复面板 / 状态 / 导出按钮；`sshAiRun()` 依次追加用户气泡 → 助手头部（`sshAiAppendHead`）→ 步骤容器，流式事件按主机归属更新；`sshDropHostById()` 关闭被删主机会话与 AI 并清理状态，`sshHostDeleteSelected()` 与右键删除共用；`sshDisconnect()` / `sshCloseAllHostSessions()` 关闭对应 / 全部会话；
  - `downloadReport()` 新增 `reportExportFilename(scope, dev)` 与 `reportFilenamePart()`：`scope=session` 返回 `AI诊断_<hostname/name/host>_<host/local_ip>_<时间>.md`，`current` / `all` 保持 `排障报告_当前设备_…` / `排障报告_…`。
- `web/index.html`：移除 `.ssh-side-tip` 底部提示。
- `web/styles.css`：`.ssh-ai-log` 改写为 AI 诊断风格（助手头部 `.ai-head.msg-head`、右对齐用户气泡 `.ai-user` / `.ai-user-text`、可折叠思考、步骤胶囊 + 浅灰代码块、透明回答直接排版）；新增 `.ssh-tree-host.active` / `.connected` / `.ai-busy` 主机状态样式。

### Tk 桌面端（`app/desktop/ssh_terminal.py` / `app/desktop/controller.py`）

- `app/desktop/ssh_terminal.py`：
  - 新增 `_host_key_of()` / `_fields_from_vars()` / `_apply_fields_to_vars()` / `_ai_default_state()` / `_new_host_state()` / `_sync_ai_state_to_host()` / `_restore_ai_state_from_host()` / `_activate_host()` / `_ensure_active_host()` / `_drop_host_state()` / `_close_all_host_sessions()`；
  - 每台主机独立 HostState（`fields` / `session` / `token` / `cursor` / `screen` / `history` / `log_path` / `alive` / `end_status` / `ai` 独立 frame + status StringVar + 属性快照 + 事件队列 / 输入队列与锁）；
  - `_connect_host_item()` 存活主机只切换不重连，未连接才提示密码并连接；`_activate_host()` 保存旧主机界面状态并恢复目标主机终端缓存（画面 / 历史 / 光标 / 日志路径）、输入框字段、AI 面板与按钮；后台主机读线程持续把数据写入各自 HostState 缓存（`_read_loop` / `_apply_data` / `_on_session_end` 按 `host_key` + `token` 校验）；
  - `_ai_poll()` 遍历全部主机的 AI 事件队列并合并 reasoning / delta；`_run_in_ai_host()` 在非活动主机上下文临时切换 AI 控件 / 状态变量并处理事件，完成后恢复活动主机界面；开启 AI 时先插入右对齐浅绿用户气泡，再调用 `_ai_insert_assistant_head()` 插入助手头部（Windows AI助手 · 模型），移除「AI 回答：」标签；
  - 移除左侧「右键空白处：添加主机 / 新建分组」提示与底部整行提示；退出 / 销毁调用 `_close_all_host_sessions()` 关闭全部主机；删除主机调用 `_drop_host_state()` 关闭该主机会话并销毁其 AI frame。
- `app/desktop/controller.py`：`local_status()` 新增 `local_ip = local_ipv4()`；`export_report()` 对 `scope=session` 用 `report.session_export_filename(host_name, ip_addr)`（远程取 `self.devices` / `devices.get_device` 的 `hostname` / `info.hostname` / `name` / `host` 与 `host`，本机取 `status.hostname` / `status.local_ip`），`current` / `all` 保持 `排障报告_<设备或全部设备>_<yyyyMMdd_HHmm>.md`。

### 原生 WinForms（`windows_native/SshTerminal.cs` / `windows_native/Operations.cs` / `windows_native/RegressionDialogs.cs`）

- `windows_native/SshTerminal.cs`：
  - `SshAiTranscript.UserBlock()` 改用 `Rtf.UserMessage()`（右对齐浅绿用户气泡），新增 `AssistantHead(model)`（`Windows AI助手` + 模型）并在 `Build()` 中紧跟用户气泡追加；
  - `SshTerminalSession` 新增 `SshAiState` / `SshHostState`、`hostStates` / `activeHostKey` / `aiCtxHost` / `aiLogParent` 等，新增 `ActiveHost()` / `HostKeyOf()` / `TargetOfHost()` / `ApplyItemToHost()` / `NewAiFeed()` / `EnsureHostFeed()` / `CreateHostState()` / `ApplyConnFieldsFromHost()` / `SaveActiveConnectionToHost()` / `SnapshotAiFieldsTo()` / `LoadAiFieldsFrom()` / `SetAiStatus()` / `ActivateHost()` / `DropHostState()` / `CloseAllHostSessions()` 等；
  - `ConnectItem()` / `Connect()` / `PollLoop()` / `ApplyData()` / `UpdateButtons()` / `Disconnect()` / `DeleteHostById()` / `Shutdown()` 按主机改造：点击主机只切换活动主机（`ActivateHost`）不关闭旧会话，切换时停止旧 `PollLoop`（`gen++`）但保留后端会话，切回从 `cursor=0` 重新拉取 reset 快照；后台主机 AI 事件由 `DrainAllAiEvents()` 按 `ExecuteInAiHost()` 临时切换 AI 上下文排空，后台完成不污染活动主机状态；退出 / 关闭全部主机时 `CloseAllHostSessions()` 逐个关闭；
  - `RunAiAsync()` / `StopAi()` 按主机队列与状态实现，流式结束后恢复正确主机上下文；`aiTimer.Tick` 调 `DrainAllAiEvents()` + `AnyAiBusy()`；
  - `EnsureSshPanel()` 删除左侧「右键空白处：添加主机 / 新建分组」与底部提示 Label，调整左侧面板与整体行数；AI 结果区仍保留 ChatFeed 与导出 MD。
- `windows_native/Operations.cs`：新增 `SafeReportPart()` / `SessionReportFileName()`，`SaveReport()` 对 `scope=="session"` 使用 `AI诊断_<主机名>_<IP>_<yyyyMMddHHmmss>.md`（本机取 `status.hostname` / `status.local_ip`，远程取设备 `info.hostname` / `name` + `host`），`current` / `all` 保持 `排障报告_当前设备_<时间>.md` / `排障报告_全部设备_<时间>.md`。
- `windows_native/RegressionDialogs.cs`：更新 SSH 提示断言为「底部 / 左侧提示不存在」，AI 结果 RTF 断言增加用户右对齐气泡（`\qr` / `\highlight4`）与助手头部（`Windows AI`）检查。

## 测试与文档

- 新增 `tests/v3055_test.py`：版本号与文档记录；后端 `session_export_filename` / `_filename_part` / `local_ipv4`；HTTP `/api/status` 的 `local_ip`、`/api/report/filename`（本机 / 远程 / 非 session 原名）、`/api/report?download=1&scope=session` 的 `Content-Disposition` 与 `X-Export-Filename`、`scope=current/all` 保持原名；后端 `/api/ssh/ai` 按会话互斥锚点；三端（Web / Tk / 原生）每主机独立会话 / 切换不关闭 / 删除关闭 / AI 独立输出 / 去除提示 / 新 AI 样式 / 会话文件名锚点；Tk 每主机独立会话与 AI 输出行为探针（真实 Tk 窗口 + fake_ssh，切主机后旧会话保持、画面缓存恢复、后台 AI 完成后切回显示）；C# 5 语法 / 禁用词 / 缺字字符 / 编码检查。
- `tests/ssh_terminal_test.py`：适配 Web 无 `.ssh-side-tip` / 左侧提示、新 AI 样式锚点、原生导出按钮表达式、Tk 无「AI 回答：」标签；新增每主机 AI 并发互斥 / 会话保持相关锚点。
- `tests/desktop_test.py`：适配 Tk 新 AI 样式断言（助手头部、右对齐气泡、去除「你：」/「AI 回答：」、新配色），其余端到端保持；新增 Tk 多主机独立会话 / AI 按主机隔离 / 退出关闭全部会话行为检查（见 `tests/v3055_test.py` Tk 探针）与「当前会话」导出默认文件名断言。
- `tests/webview2_test.py`：适配 Web 去除 `.ssh-side-tip`、新 AI 样式（助手头部 / 用户气泡 / 步骤胶囊 / 回答透明）与无「AI 回答：」标签；新增多主机独立 SSH 会话 / 切换恢复终端画面 / AI 输出按主机隔离 / 删除主机只关闭对应会话、`/api/report/filename` 与下载响应头、宿主导出对话框默认文件名（当前会话 / 当前设备 / 全部设备）端到端断言；在打包后的 WebView2 管理端上重新验证。
- `windows_native/RegressionDialogs.cs`：适配去提示与 AI 气泡 / 助手头部断言，重新运行 `dialogs` / `functional` / `visual` / `stress` 四模式。
- `tests/v3042_test.py` ~ `v3054_test.py`：版本号同步校验更新为 `3.0.55 / 1.45`（`v3053_test.py` / `v3054_test.py` 使用说明标题同步为 v1.45，历史记录保留）。
- 文档：`README.md` 新增 v3.0.55 版本段并保留 v3.0.54 及更早历史；`dist\使用说明.txt` 新增 v1.45 更新段并保留 v1.44 及更早记录；`tools\build_native.py` 的 `GUIDE_RELEASE_NOTES` 追加 v3.0.55 / v1.45 说明；版本号同步更新为原生 `v3.0.55`、桌面版 `v1.45`；`dist\data\` 真实数据与历史安装包（v3.0.54 及更早 Setup、v1.44 zip 等）保持不动。

## 最终结果

- 最终验收日志：`build\final_verify_v3055.log`（`TOTAL non-GUI + GUI failures 0`、`TOTAL failures 0`；全部单测、GUI 端到端、原生回归与安装器场景通过）。
- 单测（exit 0）：`tests/v3055_test.py` 31 项；`v3038_test.py` 69 项、`v3039_test.py` 52 项、`v3040_test.py` 26 项、`v3041_test.py` 21 项、`v3042_test.py` 19 项、`v3043_test.py` 64 项、`v3044_test.py` 48 项、`v3045_test.py` 28 项、`v3046_test.py` 23 项、`v3047_test.py` 15 项、`v3048_test.py` 7 项、`v3049_test.py` 43 项、`v3050_test.py` 24 项、`v3051_test.py` 27 项、`v3052_test.py` 12 项、`v3053_test.py` 7 项、`v3054_test.py` 32 项；`optimization_test.py` PASS；`round2_test.py` 48 项；`smoke_test.py` 33 项；`tools_test.py` 143 项；`remote_test.py` 64 项；`ssh_terminal_test.py` 148 项；`desktop_test.py` 268 项；`exe_test.py` 50 项。
- 端到端：`tests/webview2_test.py` 在重建后的 WebView2 管理端 + 同步后端上全部 PASS（47 条 PASS），含 v3.0.55 多主机切换（后端保留 2 个存活会话、切回恢复终端画面）、AI 输出按主机隔离、删除主机只关闭对应会话、`/api/report/filename` 与下载响应头、宿主导出对话框默认文件名（当前会话 `AI诊断_主机名_IP地址_年月日时分秒.md`，当前设备 / 全部设备保持排障报告原名）。
- 回归中修复的两个联动问题：① Web `sshConnectHost()` 在存活会话提前返回前用主机记录覆盖 `hs.fields.password`（保留“临时密码”兜底），导致同会话结束后旧临时密码残留在内存，清空保存密码后再次点击「连接」不再弹出密码框；已将存活 / 连接中判断提前到字段刷新之前，`tests/webview2_test.py` 对应端到端流程（清空密码后重新弹出密码框）通过。② WebView2 宿主 `SaveReport()` 用 `WebClient.DownloadString` 读取 `/api/report/filename` 时默认按系统 ANSI 解码 UTF-8 JSON，中文文件名出现乱码；已设置 `client.Encoding = System.Text.Encoding.UTF8`，并在 `tests/webview2_test.py` 新增原生保存框默认文件名端到端断言。
- C# 编译：`windows_native` 源码（含 `build/NativeVersion.g.cs`）分别以普通与 `/define:ITEXE_TEST` 模式通过 csc 编译（exit 0）；`windows_host/Program.cs` 编译通过（WebView2 宿主由 `tools/build_webview2.py` 重建）。
- 原生回归：`tests/native_regression.py` 的 `dialogs` / `functional` / `visual` / `stress` 四模式全部 exit 0（`d2d_frames` 205 / 77 / 15 / 16）；日志 `build/native_{dialogs,functional,visual,stress}_v3055.log`。
- 原生安装器：`tests/native_install_test.py` 默认迁移、`--from-native`（v3.0.2 升级）、`--upgrade`（WebView2 v2.0.2 升级）以及直接针对正式 `dist\Windows AI助手-Setup-3.0.55.exe` 的迁移 / 重装 / 启动 / 卸载场景全部 PASS（`build/install_{default,fromnative,upgrade,production}_v3055.log`；正式安装器场景运行前先关闭了本机正在运行的已安装 v3.0.54 管理端以释放安装互斥锁）。
- 版本与构建校验：`tools/version_sync.py --check` 通过（`版本一致：native=3.0.55  app=1.45`）；`tools/make_icon.py`、`tools/version_sync.py --no-dist`、PyInstaller 单文件打包（管理端 / 客户端）、`tools/pack_release.py`、`tools/build_fast.py`、`tools/build_webview2.py`（含 WebView2 宿主安装包）、`tools/build_native.py` 全部成功；`node --check web/app.js` 通过。
- 打包产物（只汇报，不代装；历史安装包与 `dist\data` 真实数据保持不动）：`dist\Windows AI助手-Setup-3.0.55.exe`（27,750,261 字节）、`dist\Windows AI助手-v1.45-免安装版.zip`（29,102,009 字节）、`dist\Windows AI助手-v1.45-快速启动版.zip`（43,702,574 字节）、`dist\Windows AI助手-管理端.exe`（15,480,170 字节）/ `dist\Windows AI助手-客户端.exe`（13,931,207 字节）；同步重建 `dist\原生管理端\`（管理端 exe 628,224 字节、`使用说明.txt` 97,597 字节）、`dist\WebView2管理端\`（管理端 exe 50,176 字节）、`dist\Windows AI助手-Setup-2.0.2.exe`（29,589,600 字节）与 `dist\快速启动版\` 目录；历史 `Setup-3.0.54.exe` 及更早安装包、v1.44 两个 zip 与 `dist\data\` 均未改动。
