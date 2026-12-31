# Handoff 文档：Windows AI助手 v3.0.54 / v1.44

## 本轮问题（1 个）

用户反馈：在管理端左侧切换不同远程主机时，AI 诊断会话没有随主机切换，仍显示并继续使用上一台主机的对话历史（例如诊断主机 A 到一半，切到主机 B，会话里仍是 A 的信息）。要求每个主机（本机与各远程设备）的 AI 诊断会话完全独立：切换主机即切换该主机的对话；发送消息只携带当前主机历史；「新会话」只清空当前主机对话。

## 根因

1. `app/state.py` 全局只维护一份对话历史 `data/history.json` 与一份会话标识 `data/session.json`，`get_history / set_history / reset_history / get_session_id / get_display_history` 均无 `device_id` 概念；`app/agent.py` 每轮直接读写这唯一一份历史，导致不同主机的上下文互相串联。
2. `server.py` 的 `/api/chat/history`、`/api/chat/reset`、`/api/desktop/init` 与报告 `scope=session` 都只操作默认（本机）历史与会话；报告条目在 `add_report_entry` 中统一登记本机 `session_id`，远程主机的记录混入本机会话。
3. Web `web/app.js` 的 `setActiveDevice`、原生 `windows_native/Operations.cs` 的 `SelectDevice` 与 Tk `app/desktop/controller.py` 的 `set_active_device` 切换主机时只更新选中状态与顶栏，未重新加载对话；「新会话」调用 reset 时未携带当前主机；导出「当前会话」报告未携带当前主机 `device_id`。
4. 单对话互斥语义为全局一条 `/api/chat` 流（`_CHAT_ACTIVE`），若流式诊断过程中允许切换主机或操作设备，回答会继续写入共享的对话区域并混入另一台主机的会话视图。

## 修复

### 后端（`app/state.py` / `app/agent.py` / `app/fixes.py` / `app/report.py` / `server.py` / `app/maintenance.py`）

- `app/state.py`：新增 `normalize_device_id()`、`_device_history_path()`（本机沿用 `data/history.json`；远程主机按 `sha256(device_id)[:32]` 保存到 `data/device_history/<hash>.json`）、`DEVICE_SESSION_PATH = data/device_sessions.json` 与 `remove_device_history(device_id)`。`get_history / set_history / reset_history / get_display_history / get_session_id / reset_session_id` 均增加 `device_id="local"` 参数（默认本机，兼容旧调用与测试）。`reset_history(device_id)` 只清空该主机历史并更换该主机 `session_id`；历史图片 `history_images` 清理改为按本机与所有远程历史的总引用集合判断，清空单台主机不再误删其他主机仍在引用的图片。`add_report_entry` 未显式传 `session_id` 时按记录的 `device_id` 取对应主机的会话标识。
- `app/agent.py`：`iter_agent_events` 先按设备 id 归一化 `device_id`，以 `state.get_session_id(device_id)`、`state.get_history(compact=True, device_id=device_id)`、`state.set_history(history, device_id=device_id)` 读写该主机独立历史；取消 / 用户消息 / 最终回答三个报告条目显式带上 `session_id`。
- `app/fixes.py`：`create_fix_from_proposal` 按方案绑定设备取 `state.get_session_id(device_id)`，方案 `session_id` 与所属主机一致。
- `app/report.py`：`report_summary(..., device_id="")` 与 `build_report(scope="session", device_id=...)` 在未显式传 `session_id` 时用该主机的 `session_id` 过滤当前会话；不传 `device_id` 时默认本机（兼容旧接口与旧测试）。
- `server.py`：
  - `GET /api/chat/history` 支持 `device_id` 查询参数并返回 `device_id`，缺省 `local`；
  - `POST /api/chat/reset` 从请求体读取 `device_id`（缺省 `local`）并调用 `state.reset_history(reset_device)`，响应带 `device_id`；
  - `GET /api/desktop/init` 依据 `ui_state.json` 的 `active_device` 返回对应主机的 `history` 与 `history_device_id`，设备已不存在时回退本机；
  - `DELETE /api/devices/<id>` 成功后调用 `state.remove_device_history(dev_id)`；
  - `/api/checks/<id>/run` 报告条目显式登记对应主机 `session_id`；
  - `/api/report` 与 `/api/report/summary` 的 `scope=session` 支持 `device_id` 并按该主机会话过滤。
- `app/maintenance.py`：`device_history/*.json` 计入「会话历史」体积与消息数，`device_sessions.json` 归入「会话状态」。

### Web / WebView2（`web/app.js`）

- 新增 `loadChatHistory(deviceId)`（带递增序号 `chatHistorySeq` 与 `activeDeviceId` 双重校验，防止快速切换时旧响应覆盖新主机视图）：请求 `/api/chat/history?limit=200&device_id=`，有历史则 `restoreChatHistory`，无历史则 `renderWelcome`。
- `setActiveDevice(id, opts)`：切换主机时立即 `renderWelcome()` 清空上一台主机的对话视图，更新 `lastChatDevice` 并调用 `loadChatHistory(id)`；`state.busy` 且非强制切换时提示「当前正在诊断中，请先停止生成或等待完成后再切换主机」并阻止切换。`sendChat` / `runCheck` / `clearChat` 开始时递增 `chatHistorySeq`，丢弃尚未返回的历史加载，避免覆盖刚开始的实时对话、体检卡片或刚重置的欢迎页。
- `refreshDevices` 当前设备失效回退本机时重新加载本机对话；`onDeviceListClick` 在诊断中阻止断开 / 删除 / 重连操作；`doConnect` / `reconnectDevice` 根据是否成功切换给出准确提示。
- `clearChat` 携带当前主机 `device_id` 调用 `/api/chat/reset`，确认文案标明当前主机；`refreshReportSummary` 的「当前会话」统计请求携带当前主机 `device_id`；`init` 通过 `loadChatHistory(activeDeviceIdForApi())` 恢复当前主机对话。

### 原生 WinForms（`windows_native/Chat.cs` / `Operations.cs` / `Program.cs` / `Dialogs.cs`）

- 新增 `chatReloadSeq`、`LoadChatHistory(deviceId)` 与 `ShowChatHistory(view)`：请求 `api/chat/history?limit=200&device_id=`，无历史显示欢迎页；`RestoreChatHistory` 恢复前先 `feed.ClearFeed()` 并切换为消息流视图，避免残留上一台主机内容。
- `SelectDevice`：诊断（`chatBusy`）或体检（`checksRunning.Count > 0`）期间阻止切换主机并提示；切换成功时先 `ShowChatHistory(null)` 清空上一台主机的对话视图，设置 `lastChatDevice` 并 `Observe(LoadChatHistory(id))`。`ApplyDevices` 当前设备失效回退本机时同样清空并加载本机历史；`OnShown` 使用 `ShowChatHistory(initial.history)` 并初始化 `lastChatDevice = TargetId`。
- `SendChat` 与 `RunCheck` 开始时递增 `chatReloadSeq` 丢弃过期历史加载（`ClearConversation` 在发起重置请求前递增）；`SendChat` 结束后若当前主机已变（设备在诊断中被移除回退本机）则重新加载当前主机历史。
- `ClearConversation` 携带 `TargetId` 调用 `api/chat/reset`，确认文案注明当前主机。
- `ExportReport` 对 `current` 与 `session` 均追加 `device_id=TargetId`；`RefreshReportSummary` 的统计请求与「当前主机会话」文案按当前主机 `device_id` 取会话。

### Tk 管理端（`app/desktop/controller.py`）

- `_init_load` 按 `active_device_id` 读取首屏历史；新增 `reload_chat_history(device_id)`（先 `render_welcome()` 清空上一台主机视图，再后台读取 + 序号与 `busy` 校验，有历史恢复展示、无历史保留欢迎页）。
- `set_active_device` 返回是否切换成功：诊断中阻止切换并提示；切换成功时记录 `_last_chat_device_id` 并调用 `reload_chat_history`。`_on_device_card_click` 遵循返回值。`send_chat` / `run_check` / `clear_chat` 开始时递增 `_chat_history_seq`，丢弃尚未返回的历史加载，避免覆盖实时对话、体检卡片或刚重置的欢迎页。
- `_disconnect_device` / `_remove_device` 在诊断中阻止操作当前主机；断开当前主机或刷新设备发现当前主机失效时加载本机历史；`_finish_chat` 在主机已变时刷新当前主机历史。
- `clear_chat` 调用 `state.reset_history(target_id)`，确认文案注明当前主机；运行体检写入报告条目带对应主机 `session_id`。
- `app/desktop/theme.py`：补齐四套主题调色板缺失的 `blue_border` 键（对话恢复横幅 `highlightbackground=C["blue_border"]` 使用），修复切换主机后恢复有内容的历史时横幅构造抛出 `KeyError` 的问题。
- 报告范围弹窗的当前会话统计按当前主机 `device_id` 调用 `report_summary`；选择「当前会话」导出时 payload 携带当前主机 `device_id`，`export_report` 按该主机独立会话导出（未携带时保持本机会话默认，兼容旧调用与旧测试）。

## 测试与文档

- 新增 `tests/v3054_test.py`：版本与文档记录（v3.0.54 / v1.44，保留 v3.0.53 / v1.43 历史）；`app/state.py` 按主机独立历史 / 会话标识 / 图片隔离 / 删除设备清理；报告 `scope=session` 与修改方案 `session_id` 按主机隔离；数据维护统计；HTTP 接口 `/api/chat/history`、`/api/chat/reset`、`/api/desktop/init`、`/api/report/summary`、`/api/report`；Web / 原生 C# / Tk 三端静态锚点；C# 5 语法、禁用词、缺字风险字符与文件编码检查。
- `tests/v3042_test.py` ~ `v3053_test.py` 版本同步断言适配 3.0.54 / 1.44（`v3053_test.py` 使用说明标题同步为 v1.44）。
- `tests/webview2_test.py`：远程主机对话结束后的历史断言适配为「本机 `history.json` 保持为空、远程主机自己的 `device_history` 与 `/api/chat/history?device_id=` 保留该主机对话」。
- 文档：`README.md`、`dist\使用说明.txt`、`tools\build_native.py` 发布说明新增 v3.0.54 / v1.44，保留历史版本记录。

## 验收结果

- 最终验收日志：`build\final_verify_v3054.log`（全部单测与打包验证汇总，失败 0；TOTAL 汇总见日志）；另见 `build\desktop_test_v3054.log`、`build\webview2_test_v3054.log`、`build\exe_test_v3054.log`、`build\native_dialogs_v3054.log`、`build\native_functional_v3054.log`、`build\native_visual_v3054.log`、`build\native_stress_v3054.log`、`build\install_default_v3054.log`、`build\install_fromnative_v3054.log`、`build\install_upgrade_v3054.log`、`build\install_production_v3054.log`。
- 单测：`tests/v3054_test.py` 32 项全部通过；`tests/v3042_test.py` ~ `v3053_test.py`、`v3038_test.py` ~ `v3041_test.py`、`optimization_test.py`、`round2_test.py`（48 项）、`smoke_test.py`（33 项）、`tools_test.py`（143 项）、`remote_test.py`（64 项）全部通过（exit 0）。
- 端到端：`tests/desktop_test.py` 262 项全部通过，重跑日志无 KeyError / 回调异常；`tests/webview2_test.py` 全部 PASS（含 v3.0.54 远程主机对话保存在该主机自己的 device_history、本机 history.json 保持本机会话的断言）。
- 定向验证：临时 Tk 探针确认 `set_active_device('dev-a')` 切换后恢复该主机历史（含「已恢复上次对话」横幅）、诊断中阻止切换、`reset_history('dev-a')` 只清空该主机。
- 构建校验：`tools/version_sync.py` 版本资源与 dist 后端同步校验通过（`版本一致：native=3.0.54  app=1.44`；后端源码已同步到 `dist\原生管理端\backend` 与 `dist\WebView2管理端\backend`）。
- C# 编译：`windows_native` 源码分别以普通与 `/define:ITEXE_TEST` 模式通过 csc 编译（exit 0），C# 5 语法约束保持。
- 原生回归与安装器：`tests/native_regression.py` 的 `dialogs`、`functional`、`visual`、`stress` 四模式全部 exit 0；`tests/native_install_test.py` 默认迁移、`--from-native`（v3.0.2 升级）、`--upgrade`（v2.0.2 升级）以及直接针对正式 `dist\Windows AI助手-Setup-3.0.54.exe` 的迁移 / 重装 / 启动 / 卸载场景全部 PASS。
- 打包产物：已执行 `tools\make_icon.py`、`tools\version_sync.py --no-dist`、PyInstaller 单文件打包（管理端 v1.44 / 客户端 v1.44）、`tools\pack_release.py`、`tools\build_fast.py`、`tools\build_webview2.py`、`tools\build_native.py`，全部成功；生成 `dist\Windows AI助手-Setup-3.0.54.exe`（27,737,950 字节）、`dist\Windows AI助手-v1.44-免安装版.zip`（29,087,077 字节）、`dist\Windows AI助手-v1.44-快速启动版.zip`（43,688,693 字节），并同步更新 `dist\Windows AI助手-管理端.exe` / `dist\Windows AI助手-客户端.exe`、`dist\原生管理端\` 与 `dist\WebView2管理端\`；`tests\exe_test.py` 50 项全部通过。历史 v3.0.53 安装包、v1.43 zip 与 `dist\data\` 真实数据保持不动。
