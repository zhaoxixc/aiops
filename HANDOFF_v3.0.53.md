# Handoff 文档：Windows AI助手 v3.0.53 / v1.43

## 本轮问题（1 个）

用户要求对当前打开的已安装原生管理端 v3.0.52 中的现有会话（2 轮问答、3 个表格卡片）上下滚动，确认是否仍有文字重叠、卡片错位或表格空白。

结论：v3.0.52 修复了拖动滚动条、普通滚动与重绘路径，但鼠标滚轮平滑滚动仍会出现卡片错位。在会话底部（pos 2269）向上滚动 3 格物理滚轮（跨过末尾大表格的占位段落，pos 2055 → 1342）后，3 个表格卡片全部停留在上一帧位置（偏差 79px）：卡片窗口 rect 为 206..833，而占位段落实际在 285..912；卡片上沿压住表格前的正文，底部留下 79px 占位空白。停止滚动 1.5 秒不恢复，`GetScrollInfo` 已是最终位置 1342；强制作废重绘（`InvalidateRect + UpdateWindow`）后立即对齐。已定位根因并继续修复验证。

## 根因

1. RichEdit20W 的鼠标滚轮（及键盘）平滑滚动不是同步完成的：`WM_MOUSEWHEEL` 返回时滚动位置尚未改变，随后由 RichEdit 内部定时器（`WM_TIMER`，wParam=433）逐帧推进滚动位置（实测每帧约 79px，跨过表格占位段落时一次跳跃 600+px），每帧触发一次 `WM_PAINT`，v3.0.52 在 `WM_PAINT` 前调用 `PositionOverlays()` 因此能逐帧对齐。
2. 但平滑滚动的最后一帧只更新滚动位置、不再触发 `WM_PAINT`；而 `WM_TIMER` 不在 `ChatFeed.IsScrollMessage()` 中，`WndProc` 在 `base.WndProc` 之后不会调用 `NotifyScroll()`，叠加卡片就停留在上一帧位置（偏差正好等于最后一帧的滚动距离 79px）。
3. 该偏差在停止滚动后持续存在（空闲 1.5 秒不恢复），只有再滚动、重绘（如 `InvalidateRect + UpdateWindow`）或其他触发 `PositionOverlays()` 的路径才恢复。

验证方式：在源码副本中为 `ChatFeed.WndProc` / `PositionOverlays` 加诊断日志并构造与真实会话等价的卡片布局，日志确认最后一帧为 `WND enter 0x113 EM=(0,1392)` → `WND afterbase 0x113 EM=(0,1313) … slotY=43`（卡片 Top 仍为上一帧的 -36，且之后不再有 `WM_PAINT`）；在已安装 v3.0.52 真实窗口上同样稳定复现 `anchorErr = -79`。

## 修复（`windows_native/Feed.cs`）

- 新增 `WM_TIMER = 0x0113` 常量，并将 `WM_TIMER` 加入 `IsScrollMessage()`（附 v3.0.53 注释）：`WndProc` 在 `base.WndProc` 返回后调用 `NotifyScroll()` → `PositionOverlays()`（按 `EM_GETSCROLLPOS` 与占位段落位置同步卡片 Top / 显隐）并触发 `ScrollChanged` 刷新「回到底部」按钮。
- `PositionOverlays()` 的滚动位置 / 宽高 / 缩放缓存保持不变：非滚动类定时器消息缓存命中后直接返回，不产生重复重排。

## 回归测试（`windows_native/RegressionDialogs.cs`）

- 新增 `PASS 对话滚轮平滑滚动同步（v3.0.53）`：按真实会话布局（长表格占位 + 表格后多段正文）构造 Markdown，滚动到底部后直接 `SendMessageW(feed, WM_MOUSEWHEEL, …)` 并等待平滑滚动结束，重复 5 格；每格后断言所有叠加卡片 `Top == feed.Top + OverlayAnchorAt(i).Y`、显隐与视口一致，且至少出现卡片可见状态。
- 新增 `SendFeedMessageRaw` P/Invoke（`SendMessageW` lParam 直传屏幕坐标）。
- 红灯验证：未修复 `Feed.cs` 时该断言在第 1 格即失败（`top=-63 expected=100 anchor=100`）；修复后通过。

## 测试与文档

- 新增 `tests/v3053_test.py`：版本号与文档记录（v3.0.53 / v1.43，保留 v3.0.52 / v1.42 历史）；`Feed.cs` 的 `WM_TIMER` 常量 / `IsScrollMessage` 纳入 `WM_TIMER` / `WndProc` 滚动后 `NotifyScroll()` 及 v3.0.52 锚点保留；`RegressionDialogs.cs` 的 `SendFeedMessageRaw` / `WM_MOUSEWHEEL` 发送 / 对齐与显隐断言 / v3.0.53 PASS 行及旧 PASS 行保留；C# 5 语法 / 禁用词 / 缺字字符 / 编码检查。
- `tests/v3042_test.py` ~ `v3052_test.py` 版本同步断言适配 3.0.53 / 1.43。
- 文档：`README.md`、`dist\使用说明.txt`、`tools\build_native.py` 发布说明新增 v3.0.53 / v1.43；`dist\原生管理端\使用说明.txt` 由构建生成。

## 验收结果

- 最终验收日志：`build\final_verify_v3053.log`，`TOTAL 152 FAILED 0`（exit 0）。
- 构建：`build_exes_v3053.log`（`Windows AI助手-管理端.exe` 15460009 字节 23:10:09、`Windows AI助手-客户端.exe` 13931222 字节 23:10:33，exe build ok）、`build_native_v3053.log`（`dist\Windows AI助手-Setup-3.0.53.exe`，内嵌 backend v3.0.53 / 1.43，主机 exe 与 `dist\原生管理端\Windows AI助手-管理端.exe` 哈希一致 2796416722690D03）、`pack_release_v3053.log`（`Windows AI助手-v1.43-免安装版.zip`）、`build_fast_v3053.log`（`Windows AI助手-v1.43-快速启动版.zip`）、`build_webview2_v3053.log`（WebView2 管理端 / 后端同步 v3.0.53 与 v1.43）。
- 单测：`v3053_test` 7 项通过；`v3038_test` ~ `v3052_test`、`ssh_terminal_test` 148 项、`exe_test` 50 项、`tools_test` 143 项、`smoke_test` 33 项、`remote_test` 64 项、`round2_test` 48 项、`optimization_test` 全部通过。
- 端到端：`desktop_test` 259 项检查全部通过；`webview2_test` 全部 PASS（含「PASS 对话滚动渲染（v3.0.52）」）；原生回归四模式 `dialogs` / `functional` / `visual` / `stress` 均 `result {'ok': True}`（`dialogs` 含新增「PASS 对话滚轮平滑滚动同步（v3.0.53）」，对应断言在未修复代码上红灯 `top=-63 expected=100`、修复后通过）；安装器 default / upgrade / from-native 三场景均 PASS 并保留历史数据；测试用 `dist\Windows AI助手-Setup-Native-Test.exe` 与 `dist\原生管理端\管理端回归测试.exe` 已清理。
- 真实窗口复验：将本机已安装的原生管理端从 v3.0.52 原地升级为 v3.0.53（数据目录未动，会话恢复为 2 轮问答、3 个表格卡片）；对真实窗口按与复现相同的路径从底向上滚轮 8 格（含 2026 → 1313 的大表格占位跳跃，旧版此处 anchorErr=-79）再向下滚轮 9 格到底，18 次采样全部 `maxerr 0`、卡片显隐与视口相交一致，`final_v3053_wheel3.png` / `wheel5.png` / `wheel8.png` 与滚动前截图无文字重叠、无表格空白。注：复验时桌面已锁屏无法使用物理鼠标事件，故滚轮复验通过向真实窗口发送 `WM_MOUSEWHEEL` 驱动 RichEdit 真实平滑滚动（与物理滚轮同一路径）并配合 `PrintWindow` 截图；物理滚轮与真实鼠标拖动已在 v3.0.52 上用于定位本缺陷，修复的进程内回归（`dialogs`）在真实消息循环中用 `WM_MOUSEWHEEL` + RichEdit 平滑滚动定时器完成。
- 测试过程备注：定位缺陷时曾在外部诊断脚本中用跨进程 `EM_GETSCROLLPOS`（高于 WM_USER 的指针型消息不会被系统封送）探查已打开的 v3.0.52 窗口，导致该窗口进程崩溃（RichEd20.DLL 访问冲突，属诊断脚本问题、非产品缺陷）；会话数据已持久化在 `data\history.json`、未受影响，随后重启并升级到 v3.0.53，会话完整恢复。
- `dist\data\` 真实数据未被本轮构建 / 测试改动（`final_verify` 沿用 21:50 截止时间与真实客户端运行时文件哈希 `C3F67DE0684C635A` / `8BBD347049434B18` / `07A80754FF5AD8DE` 校验通过）；历史安装包与 v1.42 zip 全部保留。
