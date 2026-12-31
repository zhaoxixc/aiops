# Handoff 文档：Windows AI助手 v3.0.52 / v1.42

## 本轮需求（1 项）

用户反馈：会话窗口有内容输出时有文字重叠感；输出完毕后拖动滚动条同样有重叠感；有表格时滚动会出现空白区域（停下后有时恢复），询问「是输出功能有缺陷吗？」

结论：属于客户端对话渲染与滚动同步缺陷，不是模型输出内容/流式输出协议缺陷。本轮在原生管理端、WebView2/Web、Tk 桌面版三端同步修复。

## 根因分析

1. **原生管理端（WinForms RichTextBox + 叠加卡片）**：
   - Markdown 表格 / 代码块是覆盖在 RichTextBox 占位段落上的独立子控件，原来的 `ChatFeed.WndProc` 只在少数滚动消息后调用 `PositionOverlays()`；内置滚动条拖动（非客户区消息）、部分重绘路径不会同步移动卡片，RichTextBox 先滚动并绘制新内容，卡片仍停留在旧位置，于是卡片文字与正文错位重叠、占位区短暂空白，停下后触发一次定位才恢复。
   - 流式追加 / 最终 Markdown 替换时逐个片段改写 RTF 并立即重绘，多帧中间状态中占位段落与卡片创建不同步，加重了「输出时重叠 / 切换时空白」的观感。
   - 大字模式下 `CodeCard.PlaceholderTwips()` 直接使用已乘 `zoom` 的 `Height`，而 RichEdit 占位段落还会再被 `ZoomFactor` 放大一次，代码卡片占位过高。
2. **Web / WebView2**：
   - `.msg:not(:last-child)` 与 `.md > .md-offscreen` 使用 `content-visibility: auto` + `contain-intrinsic-size`；滚动时离屏消息按 150px 占位高度参与布局、进入视口后才渲染/回填真实高度，表格块还会被跳过绘制，造成滚动时出现空白块与位置跳动（停后有时恢复）。
   - `scrollFeed()` 每次流式增量都无条件 `scrollTop = scrollHeight`，用户上滚或拖动滚动条查看历史时会被反复拉回底部，与手动拖动互相拉扯。
3. **Tk 桌面版**：
   - `ScrollFrame.scroll_to_bottom()` 无条件贴底，流式输出 / 延迟回调会在用户拖动滚动条或滚轮上翻时把视图拉回底部；Canvas 在内容增长时默认按 yview 比例保持滚动位置，上翻阅读时页面会跳动。
   - `MarkdownText.autosize()` 在 Tk Text 行已因内嵌表格窗口自动撑高的情况下，又按字体行高重复估算并 `+1/+2` 行，导致表格下方出现大块空白。

## 主要改动

### 1. 原生管理端（`windows_native/Feed.cs`、`TableCard.cs`、`RegressionDialogs.cs`）

- `ChatFeed.WndProc`：进入 `WM_PAINT` 绘制前先调用 `PositionOverlays()`；滚动相关消息扩展为 `WM_VSCROLL` / `WM_HSCROLL` / `WM_MOUSEWHEEL` / `WM_MOUSEHWHEEL` / `WM_KEYDOWN` / `WM_KEYUP` / `EM_SCROLL` / `EM_LINESCROLL` / `EM_SCROLLCARET` / `WM_NCMOUSEMOVE` / `WM_NCLBUTTONDOWN` / `WM_NCLBUTTONUP` / `WM_NCLBUTTONDBLCLK` / `WM_NCMOUSELEAVE` / `WM_LBUTTONDOWN` / `WM_LBUTTONUP` / `WM_LBUTTONDBLCLK` / `WM_CAPTURECHANGED`；`WM_PAINT` / `WM_NCPAINT` 重绘后若位置有变化则刷新「回到底部」按钮状态。
- `PositionOverlays()` 改为返回是否重排，增加滚动位置（`EM_GETSCROLLPOS`）/ 可视区宽高 / 缩放缓存与 `overlayDirty` 标记，只有真正变化时才重新计算；`OnHandleCreated`、`OnVisibleChanged`、`Replace`、`ReplaceMarkdown`、`Extend`（仅当插入点之前存在叠加卡片时）、`ClearFeed`、`SetLarge` 均正确标记。
- 新增 `BeginFeedUpdate()` / `EndFeedUpdate()`：通过 `WM_SETREDRAW` 暂停 / 恢复 RichEdit 绘制并用 `Invalidate + Update` 强制在同一帧呈现；`Replace`、`ReplaceMarkdown`、`Extend`（存在叠加卡片时）、`ClearFeed`、`SetLarge` 均在完成占位段落、滚动位置与卡片定位后再恢复绘制，避免中间帧错位。
- 代码卡片 `CodeCard.PlaceholderTwips()` 先用 `Height / zoom` 还原未缩放高度再换算 twips，修复大字模式下占位段落重复放大。
- `RegressionDialogs.cs`：新增 `FeedScrollPoint` / `SendFeedMessage`，模拟未挂钩滚动路径（直接发送 `EM_SETSCROLLPOS`）后触发 `feed.Refresh()`，校验全部叠加卡片显隐与 `Top` 均对齐 `OverlayAnchorAt()`、表格卡片随滚动移动、代码卡片大字占位 twips 换算；新增 v3.0.52 PASS 行，保留全部旧 PASS 行。

### 2. Web / WebView2（`web/app.js`、`web/styles.css`）

- 删除 `prepareLongMarkdown()` 与 `md-offscreen` 类 / `contain-intrinsic-size` 内联样式；`styles.css` 移除 `.md > .md-offscreen`、`.msg:not(:last-child)` 的 `content-visibility` 规则，并将 `.feed` 的 `scroll-behavior` 设为 `auto`。
- 新增 `feedPinned` / `feedUserScrolling` / `feedAtBottom()` / `initFeedScrollFollow()`：仅将用户主动操作（滚轮上滚、鼠标按下滚动条拖动、触摸滑动、键盘上翻）视为离开底部，滚轮 / 触摸 / 拖动 / 键盘操作离开底部后暂停自动跟随；`scroll` 事件仅「用户操作中且不在底部」时暂停跟随、回到底部时恢复跟随，不再因自动贴底或内容增长触发的滚动事件（或真实 WebView2 中滚动锚定）误关闭跟随；`scrollFeed(force)` 在非跟随状态直接返回，rAF 回调内再次检查 `feedPinned`；发送新消息与恢复历史调用 `scrollFeed(true)`，`renderWelcome()` 重置跟随状态与用户滚动标记。

### 3. Tk 桌面版（`app/desktop/theme.py`、`markdown_view.py`、`controller.py`）

- `ScrollFrame`：新增 `follow` 状态、`_at_bottom()` 与 `_on_vbar()`（滚动条命令包装，拖动后按是否到底更新跟随）；滚轮处理同步更新 `follow`；`_on_body()` 在跟随时立即 `yview_moveto(1.0)` 贴底，非跟随时以 `canvas.canvasy(0)` 记录像素偏移并按新 scrollregion 高度还原比例；`scroll_to_bottom(force=False)` 默认尊重 `follow`；`scroll_to_top()` 清除跟随。
- `controller.py`：`_feed_clear()` 与 `send_chat()` 重置 `feed_scroll.follow = True`，使新会话 / 发送新消息自动回底，而流式输出或延迟回调不再拉走正在上翻查看的用户。
- `MarkdownText.autosize()`：按 `linespace + spacing1 + spacing3` 计算真实行高，内嵌表格窗口只补足 `wh + 2 * TABLE_PADY + spacing1 + spacing3 - line_h` 的像素差并向上取整为行数，再 `+1` 行覆盖末尾换行，消除表格下方大块空白；`window_create` 与公式共用 `_TABLE_PADY = 4`。

## 测试

- 新增 `tests/v3052_test.py`：版本号与三端文档记录；Feed.cs / TableCard.cs / RegressionDialogs.cs 静态锚点与旧 v3.0.48 / v3.0.51 锚点保留；Web 去掉 content-visibility / smooth 滚动与跟随逻辑锚点（Node 语法检查）；Tk 静态锚点 + 实际 Tk 控件探针（MarkdownText 两张表格完整显示且底部空白不超过 2 行；ScrollFrame 初始贴底、上拖后暂停跟随、内容增长保持像素位置、`scroll_to_bottom` 尊重 follow 且 force 可回底）；C# 5 语法 / 禁用词 / 缺字字符 / 编码检查。
- `tests/v3042_test.py` ~ `tests/v3051_test.py` 版本同步断言适配 3.0.52 / 1.42。
- 原生回归：`dialogs` 新增 v3.0.52 滚动重绘同步断言；`functional`、`visual`、`stress` 保持通过。
- `tests/desktop_test.py` 新增 3 项 v3.0.52 Tk 断言：MarkdownText 两张表格完整显示且底部空白不超过 2 行；ScrollFrame 滚动条上拖暂停跟随、内容增长按像素保持阅读位置、`scroll_to_bottom` 尊重跟随且 force 可回底；对话流启用 `follow_bottom` 而设备 / 体检列表保持默认关闭。
- `tests/webview2_test.py` 新增真实 WebView2 端到端断言：含表格回答完成后 `.msg` / `.md` / 表格的 `content-visibility` 均为 visible、无 `.md-offscreen`、`#feed` 滚动为 auto，且回答结束后仍自动停留在底部（该断言在实际 WebView2 中抓出「自动贴底触发的 scroll 事件误关闭跟随」竞态，已改为用户手势判定后通过）。
- 其余回归：`ssh_terminal_test.py`、`exe_test.py`、`tools_test.py`、`smoke_test.py`、`remote_test.py`、`round2_test.py`、`optimization_test.py`、`desktop_test.py`、`webview2_test.py` 与安装器三场景（default / upgrade / from-native）。

## 验收结果

- 最终验收日志：`build\final_verify_v3052.log`，`TOTAL 148 FAILED 0`（exit 0，221 行）。
- 构建：`build_exes_v3052.log`（exe build ok）、`build_native_v3052.log`（`Setup-3.0.52.exe`；JS 跟随修正后以 `--skip-backend` 重新编译安装包，内嵌后端为最新 web 源码）、`pack_release_v3052.log`（v1.42 免安装版 zip）、`build_fast_v3052.log`（v1.42 快速启动版 zip）、`build_webview2_v3052.log`（WebView2 管理端重建并同步最新 web 应用）。
- 单测：`v3052_test` 12 项通过；`v3038` ~ `v3051`、`ssh_terminal_test` 148、`exe_test` 50、`tools_test` 143、`smoke_test` 33、`remote_test` 64、`round2_test` 48、`optimization_test` 全部通过。
- 端到端：`desktop_test` 267 项检查全部通过；`webview2_test` 全部 PASS（含新增「PASS 对话滚动渲染（v3.0.52）」）；原生回归四模式 `dialogs` / `functional` / `visual` / `stress` 均 `result {'ok': True}`（`dialogs` 含「PASS 对话滚动重绘同步（v3.0.52）」）；安装器 default / upgrade / from-native 三场景均 PASS 并保留历史数据；测试用 `dist\Windows AI助手-Setup-Native-Test.exe` 与 `dist\原生管理端\管理端回归测试.exe` 已清理。
- `dist\data\` 真实数据未被本轮构建 / 测试改动：除本机真实客户端运行时文件 `agent.json`（mtime 2026-12-28 16:55:19，sha256 前缀 C3F67DE0684C635A）、`agent_audit.log`（21:36:26，8BBD347049434B18）、`agent_trust.json`（21:36:58，07A80754FF5AD8DE）为真实客户端在 21:52 本轮构建开始前写入外，其余文件最新 mtime 为 2026-12-26 19:02:11；`final_verify` 以 21:50:00 截止时间与上述哈希校验通过，历史安装包与 v1.41 zip 全部保留。
- 备注：原生 `functional` 首跑出现一次操作记录刷新轮询竞态（`ClearFixHistory` 后 `RefreshFixes` 被 `fixPolling` 守卫跳过，断言残留 1 条记录），单独重跑通过（`result {'ok': True}`）；该竞态与本轮 Feed / 滚动改动无关，未修改测试逻辑。
