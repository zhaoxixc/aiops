# Handoff 文档：Windows AI助手 v3.0.58 / v1.48

## 本轮问题（1 项）

1. 主题切换后 AI 诊断与 SSH 终端 AI 执行输出中有些区域显示异常：默认主题行内代码底板偏绿 / 棕等不一致，黑夜主题亮绿底暗字，护眼主题棕底，墨水主题黑底黑字几乎不可见；点击左侧远程主机重新加载后暂时正常，再继续切换主题又会异常。需要从根因解决。

## 根因

- 根因一：RichEdit（RichTextBox）加载 RTF 后重新导出 `Rtf` 时，会按正文首次用色顺序重排并去重 `{\colortbl...}`，仅保留实际用到的颜色并改写正文中的 `\cfN` / `\highlightN` 引用。v3.0.57 的 `Rtf.ReplaceColorTable()` / `ChatFeed.RefreshThemeRtf()` 用固定 24 色语义顺序的 `Rtf.ColorTableFragment()` 直接替换已有 RTF 的 `\colortbl`，而 RichEdit 输出的颜色表顺序已不是固定 24 色顺序，导致 `\highlightN` / `\cfN` 索引错位、颜色映射错误。切主机时 `Rtf.Wrap()` 按当前主题重新生成整段 RTF，所以暂时正常；再次切换主题又按错误索引替换，再次异常。
- 根因二：WinForms 的 `RichTextBox.ForeColor` 赋值会把整篇文本重设为单一颜色（内部应用到全部文本的字符格式）。`Theme.Apply` 的通用 `Recolor` 在调用 `ChatFeed.RefreshThemeRtf()` 之前先设置 `c.ForeColor = n`，把行内代码 / 标题 / 错误提示等语义前景色全部覆盖为主题主文字色，导致仅替换颜色表无法恢复这些语义色。
- 另外四套 RTF 调色板内存在重复色值（例如 night 的 `161d24`、eye 的 `eee4cc` / `3f3524` / `e6ead0` / `f6f0df`、ink 的 `1a1a1a` / `ebebeb` / `ececec` / `262626` / `555555` / `ffffff` / `f0f0f0` / `111111` 等），使「按现有颜色表条目反查旧主题槽位」出现一色多槽的歧义。

## 方案与修复

### 原生主题切换颜色根因修复

- `windows_native/Feed.cs`：
  - 四套主题的 24 个语义色槽去重（保持默认主题 24 色与历史完全一致，night / eye / ink 仅微调重复色值 1~2 个色阶，视觉保持不变），使旧主题色值 -> 新主题槽位的映射唯一。
  - 用 `Rtf.ReplaceThemeColors(rtf, oldTheme, newTheme)` 取代固定表覆盖的 `Rtf.ReplaceColorTable`：解析现有 `{\colortbl...}` 的每个 `\redN\greenN\blueN;` 条目，按 `ColorsForTheme(oldTheme)` -> `ColorsForTheme(newTheme)` 逐项映射 RGB 值，保持条目顺序与数量不变（正文 `\cfN` / `\highlightN` 引用无需改写），无法匹配的额外条目原样保留；同时将控件默认前景色（旧 `Theme.Ink`）映射到新 `Theme.Ink`（RichEdit 会把段落标记等写入颜色表）。
  - `ChatFeed` 新增 `contentTheme` 记录当前内容实际使用的主题（在 `Replace` / `ReplaceMarkdown` / `Extend` / `ClearFeed` 插入后同步为 `Theme.Current`）；`RefreshThemeRtf(Color backColor, Color foreColor)` 先从控件读取旧 RTF（必须在修改 ForeColor 之前），逐项映射颜色表，再更新底色 / 前景色并回写映射后的 RTF（回写恢复全部语义色），保留选区 / 滚动位置与叠加卡片。
- `windows_native/DirectCards.cs`：
  - `Theme` 新增 `InkHex(name)` 提供各主题 `Theme.Ink` 的十六进制色值；移除上一版临时的全局 `PreviousName`。
  - `Recolor` 对 `ChatFeed` 走专用路径：不再由通用逻辑直接修改 `ForeColor` / `BackColor`，而是把当前底色 / 前景色按主题色映射后的目标值传给 `feed.RefreshThemeRtf(...)` 统一处理；其余控件行为不变。
- `windows_native/RegressionDialogs.cs`：
  - 新增 `RtfTokenColorsForTest(feed, token)` 解析 RichEdit 实际输出的压缩颜色表，定位 token 处的有效 `\cf` / `\highlight` RGB。
  - 新增紧凑 RTF 映射断言（RichEdit 重排后的 `;405049;f3f6f5;` 颜色表 default -> night 仍映射为 `c9d4de` / `1b242c`）。
  - 新增真实 `ChatFeed` 探针：写入含行内代码的 Markdown 与用户气泡消息后连续执行 default -> night -> eye -> ink -> default -> night -> eye -> ink -> default 共 9 个状态，逐次校验行内代码（`\cf18` / `\highlight6`）与用户气泡（`\cf1` / `\highlight4`）的前景 / 高亮背景 RGB。

## 测试

- 新增 `tests/v3058_test.py`：
  - 版本 / 文档校验（当前 `3.0.58` / `1.48`，保留 v3.0.57 / v1.47 历史文档）；
  - 静态锚点：四套主题 24 个语义色槽各 24 个且主题内无重复 RGB、默认主题 24 色不变、行内代码槽位颜色保持；`Rtf.ReplaceThemeColors` 逐项解析映射 / `Theme.InkHex` / `ChatFeed.contentTheme` / `RefreshThemeRtf(Color, Color)` / `Recolor` ChatFeed 专用路径 / `RegressionDialogs.cs` 探针锚点；
  - 行为探针（临时 C# + csc + WinForms）：复现 RichEdit 重排去重颜色表与 v3.0.57 固定表覆盖错配（行内代码高亮被映射到 `143,160,174`）、复现 `RichTextBox.ForeColor` 赋值单色化（行内代码前景被覆盖为 `230,237,243`）；用从 `Feed.cs` 解析出的四套真实调色板执行修复算法，校验两轮 9 个状态下 行内代码 / 用户气泡颜色全部正确；
  - C# 5 语法约束、禁用词 / 缺字字符、编码规范检查。
- `tests/v3042_test.py` ~ `tests/v3057_test.py` 适配版本号 3.0.58 / 1.48 与 v3057_test.py 中主题适配静态锚点；`tests/webview2_test.py` 适配开发者信息版本行 v1.48。
- 原生回归 `tests/native_regression.py dialogs` 已通过（包含真实 `ChatFeed` 连续切换四套主题两轮的断言）；全量回归、WebView2、原生回归四模式与隔离安装器场景结果见 `build\final_verify_v3058.log`。

## 文档与版本

- 版本号推进为原生 `v3.0.58`、桌面版 `v1.48`（`version.json`、`app/__init__.py`、`tools/version_sync.py`、`tools/build_native.py` GUIDE_RELEASE_NOTES）。
- `README.md` 新增 v3.0.58 章节并更新最新版本说明，v3.0.57 章节标记为历史版本；`dist/使用说明.txt` 新增 v1.48 更新说明；`HANDOFF_v3.0.58.md` 本文件。
- `dist/data` 真实数据与历史安装包（v3.0.57 及更早、v1.47 zip 及更早）保持不动，不代装。

## 最终结果

- 最终验收日志：`build\final_verify_v3058.log`（`TOTAL non-GUI + GUI failures 0`、`TOTAL failures 0`；全部单测、GUI 端到端、C# 编译、版本同步与打包产物检查通过）。
- 单测（exit 0）：`tests/v3058_test.py` 14 项（四套主题 24 语义色槽唯一性与行内代码槽位保持、ReplaceThemeColors / contentTheme / RefreshThemeRtf / Recolor 专用路径 / RegressionDialogs 锚点、RichEdit 重排去重与 ForeColor 单色化根因探针、真实调色板两轮 9 状态颜色行为探针、C# 5 / 禁用词 / 编码检查）；`v3038_test.py` 69 项、`v3039_test.py` 52 项、`v3040_test.py` 26 项、`v3041_test.py` 21 项、`v3042_test.py` 19 项、`v3043_test.py` 64 项、`v3044_test.py` 48 项、`v3045_test.py` 28 项、`v3046_test.py` 23 项、`v3047_test.py` 15 项、`v3048_test.py` 7 项、`v3049_test.py` 43 项、`v3050_test.py` 24 项、`v3051_test.py` 27 项、`v3052_test.py` 12 项、`v3053_test.py` 7 项、`v3054_test.py` 32 项、`v3055_test.py` 31 项、`v3056_test.py` 19 项、`v3057_test.py` 30 项；`optimization_test.py` PASS；`round2_test.py` 48 项；`smoke_test.py` 33 项；`tools_test.py` 143 项；`remote_test.py` 64 项；`ssh_terminal_test.py` 148 项；`desktop_test.py` 268 项；`exe_test.py` 50 项。
- 端到端：`tests/webview2_test.py` 在重建后的 WebView2 管理端 + 同步后端上全部 PASS（47 条 PASS，开发者信息弹窗三项文案含「版本信息：v1.48」）；`tests/native_regression.py` 的 dialogs / functional / visual / stress 四模式全部 exit 0（`d2d_frames` 314 / 72 / 15 / 16），其中 dialogs 模式真实窗口回归覆盖：真实 `ChatFeed` 写入含行内代码的 Markdown 与用户气泡后连续执行 default -> night -> eye -> ink -> default -> night -> eye -> ink -> default 共 9 个状态，逐次校验行内代码（`\cf18` / `\highlight6`）与用户气泡（`\cf1` / `\highlight4`）前景 / 高亮背景颜色，并保留主题按钮 / 开发者信息 / SSH 徽标 / 分隔条等原有断言；`tests/v3058_test.py` 的独立 RichEdit 行为探针复现两个根因并校验四套真实调色板两轮映射全部正确。
- C# 编译：`windows_native` 源码（含 `build/NativeVersion.g.cs`）分别以普通与 `/define:ITEXE_TEST` 模式通过 csc 编译（exit 0）；`tools/version_sync.py --check` 通过（`版本一致：native=3.0.58  app=1.48`）。
- 原生安装器：`tests/native_install_test.py` 默认迁移、`--from-native`（v3.0.2 升级）、`--upgrade`（WebView2 v2.0.2 升级）三个场景在 `--test-installer` 生成的独立测试安装包（测试 AppId、无 AppMutex）上全部 PASS（`build/install_{default,fromnative,upgrade}_v3058.log`），覆盖数据迁移 / 重装保留 / 实际启动 / 卸载保留。正式 `dist\Windows AI助手-Setup-3.0.58.exe` 已生成；因用户当前正在运行的已安装 v3.0.54 管理端仍占用 `Local\WindowsAIAssistant_Controller_v1` 且不应擅自关闭，未执行直接针对正式包的 production 场景（测试包与正式包仅 AppId / AppMutex / 快捷方式等构建配置差异，核心安装脚本、文件与启动流程已由三个场景覆盖）。
- 打包产物（只汇报，不代装；历史安装包与 `dist\data` 真实数据保持不动）：`dist\Windows AI助手-Setup-3.0.58.exe`（27,763,334 字节）、`dist\Windows AI助手-v1.48-免安装版.zip`（29,108,923 字节）、`dist\Windows AI助手-v1.48-快速启动版.zip`（43,707,699 字节）、`dist\Windows AI助手-管理端.exe`（15,483,866 字节）/ `dist\Windows AI助手-客户端.exe`（13,933,269 字节）；同步重建 `dist\原生管理端\`（管理端 exe 636,416 字节、`使用说明.txt` 103,578 字节）、`dist\WebView2管理端\`（管理端 exe 50,176 字节）、`dist\Windows AI助手-Setup-2.0.2.exe`（29,597,281 字节）与 `dist\快速启动版\` 目录；临时测试产物 `dist\Windows AI助手-Setup-Native-Test.exe`、`dist\原生管理端\管理端回归测试.exe`、根目录 `Windows AI助手-*.spec` 已清理。历史 `Setup-3.0.57.exe` 及更早安装包、v1.47 两个 zip 与 `dist\data\` 均未改动。

---

## v3.0.58 安全与可靠性增补（优化建议第 1、2、3 项）

版本号保持原生 v3.0.58 / 桌面版 v1.48（未升版本、未改动历史安装包与 `dist\data`），在四项体验修复基础上继续落地三项优化：

### 1. 传输加密 / 本地 API 加固 / 敏感信息脱敏

- 新增 `app/remote_crypto.py`：HKDF-SHA256 由规范化配对码派生 `enc_key` / `mac_key`，HMAC-SHA256-CTR 加密请求 / 响应正文，Encrypt-then-MAC 标签覆盖信封头与密文；固定测试向量与 Python / PowerShell 输出逐字节一致。
- `app/remote.py`：默认先发 v3 请求，旧 v2 协助端返回「版本过旧 / 不支持安全」时自动回退 v2 并按键缓存（`ITEXE_REMOTE_REQUIRE_V3=1` 禁用回退），审计记录 `transport_fallback` 与 `remote_call.transport`；`app/desktop/agent.py` 与 `remote_agent/pc_remote_agent.ps1` 同时支持 v3 与 v2，v3 请求校验失败时继续使用明文错误返回，成功认证后的响应全部加密。
- `server.py`：所有 JSON / 文本 / 文件 / SSE / 页面响应附加 `SECURITY_HEADERS`（nosniff / DENY / no-referrer / CORP / COOP / Permissions-Policy），HTML 始终应用 `HTML_CSP`；`parse_request` 拒绝 `Sec-Fetch-Site: cross-site`，保留并加固 Web / 桌面 token 校验；全部异常错误响应经过 `secret.redact_text`。
- `app/secret.py`：`redact_text` 覆盖 Bearer / `sk-` / 键值敏感字段 / `X-ITEXE-Token` / `itexe_web_session` / URL 查询参数；新增 `redact_record` 与 2 秒已知密钥缓存（配置保存时 `clear_secret_cache` 主动失效）；`app/audit.py`、`app/desktop/agent.py` 审计与 `app/fixes.py` 执行 / 还原输出统一脱敏。

### 2. 发布元数据单一数据源 / 数据 schema 迁移与备份

- 新增 `release_meta.json` 单一数据源与 `tools/release_meta.py`（`--write` / `--check`）：生成并校验 README / CHANGELOG 的 `RELEASE_META` 区块、`dist/使用说明.txt` 增补段落、安装包名与 WebView2 版本；`tools/build_native.py` 通过 `release_meta.guide_release_notes()` 追加指南发布说明（保留所有历史字符串锚点，文件维持 BOM + CRLF）。
- 新增 `tools/release_manifest.py`：生成 `dist/SHA256SUMS.txt` 与 `dist/release_manifest.json`（逐产物 SHA256 / 字节数 / 缺失清单），支持 `ITEXE_SIGN_CMD` 可选外部签名并记录签名状态；`tools/pack_release.py` 打包后自动调用。
- `app/state.py`：`SCHEMA_VERSION = 2`，`_MIGRATIONS` v1 -> v2 规范化顶层数据文件类型（迁移前调用 `data_backup.create_backup(label=schema-v1)`，记录 `migrated_from` / `backup` / `migration_history`，`reset_caches()` 清理内存缓存）；`app/util.save_json` 改为线程唯一临时文件 + fsync + 失败清理并支持 `sync=False`。
- 新增 `app/data_backup.py`：数据目录 ZIP 备份（`manifest.json` + 逐文件 SHA256，保留 20 份）、列表、校验还原（拒绝路径穿越与哈希不符、还原前自动 pre-restore 安全备份、还原后清缓存并补跑 schema 迁移）；`server.py` 新增 `GET /api/data/backups`、`POST /api/data/backup`、`POST /api/data/restore`（需 `confirm=true`）、`GET /api/data/backup/download`。
- `app/audit.py`：每条审计记录追加 `chain_prev` / `chain_hash`（`remote_audit_chain.json` 保存链头），`verify_chain()` 支持跨 `.1/.2/.3` 轮转文件、遗留无链记录、头部哈希容忍进程中断窗口；`/api/remote/audit` 返回 `integrity`，`clear_events` 重置哈希链。

### 3. 操作记录与历史性能 / CI 分层

- `app/state.py`：新增 `fixes_revision()`（内容摘要 + 文件签名缓存）与对话展示投影缓存 `_display_cache`（`get_display_history` 支持 `revision` 与 `offset` 分页）；`app/fixes.py` 自动清理 / 清空 / 列表清理前把被移除记录脱敏归档到 `data/archive/fixes_archive.jsonl`（5MB 轮转），新增 `archive_info()`；`app/audit.py` 增加筛选查询缓存与哈希链校验缓存。
- `server.py`：`GET /api/fixes` 返回 `revision` / `total` / `unchanged`，支持 `?since=<revision>` 条件查询（未变化只返回 ~90B 小响应）与 `?limit=&offset=` 分页；`GET /api/chat/history` 支持 `since` / `offset`；三端轮询同步优化：`windows_native/Operations.cs`（`fixRevision` + `Uri.EscapeDataString`）、`web/app.js`（`state.lastFixRevision`）、`app/desktop/controller.py`（`last_fixes_revision` 短路）。
- 新增 `tools/ci.py`（`--layer static|unit|backend|gui|versions|native|webview2|all`、`--strict`、`--list`）与 `.github/workflows/ci.yml`（static / unit-backend / native / gui-versions / webview2 五个 job）。
- 新增 `tests/security_test.py`（v3 固定向量 / 篡改与重放拒绝 / Python 与 PowerShell 协助端 v3 / 旧 v2 回退 / HTTP 安全响应头与 token / 脱敏）、`tests/data_reliability_test.py`（发布元数据与清单 / 数据备份还原 / schema v2 / 审计哈希链 / 新接口）、`tests/performance_test.py`（1500 条操作记录与 20000 行审计日志等基准）。

## 增补回归与产物（v3.0.58 未升版本）

- 新增测试：`tests/security_test.py`、`tests/data_reliability_test.py`、`tests/performance_test.py` 全部通过；`python tools/ci.py --layer static` 通过（编码 / 禁用字符 / C# 5 / JSON / 语法 / 版本与发布元数据）。
- 既有回归：`v3038_test.py` ~ `v3058_test.py`、`design_system_test.py`、`tools_test.py`、`optimization_test.py`、`features5_test.py`、`desktop_test.py`、`ssh_terminal_test.py`、`round2_test.py`、`remote_test.py`（PowerShell 协助端经 v3 加密协议端到端）全部通过。
- 产物：重建 `dist\Windows AI助手-管理端.exe`、`dist\Windows AI助手-客户端.exe`、`dist\Windows AI助手-v1.48-免安装版.zip`、`dist\Windows AI助手-v1.48-快速启动版.zip`、`dist\Windows AI助手-Setup-3.0.58.exe`、`dist\Windows AI助手-Setup-2.0.2.exe`、`dist\原生管理端`、`dist\WebView2管理端`，并生成 `dist\SHA256SUMS.txt` 与 `dist\release_manifest.json`；`dist\data` 与历史安装包保持不动。
- 版本号保持原生 v3.0.58 / 桌面版 v1.48。

---

## 弹窗底部留白修复（v3.0.58 未升版本）

- 修复原生管理端「未保存的修改」确认弹窗（笔记切换 / 新建前提示）高度 194 大于内容所需 134 导致按钮下方约 60px 大片空白、且按钮行高 36 不足以容纳 36px 按钮（含 4px 顶部间距）的问题：按「上内边距 14 + 卡片 64 + 间距 8 + 按钮行 40 + 下内边距 8 = 134」精确设置窗口高度与行高。
- 同步排查其余 `SurfaceDialog` 弹窗的固定高度与内容行高，收紧存在多余底部留白的弹窗：「编辑标签」218 → 192、「获取客户端」320 → 314、「导出报告」590 → 580；其余弹窗（使用帮助 / 关于 / 运行数据维护 / 远程审计日志 / 模型设置 / 连接其他电脑 / Prompt / 设备分组 / SSH 设置与主机管理 / 修改方案 / 版本历史 / 回收站 / 图片预览等）行高与窗口高度已一致或使用百分比行自适应。
- 「导出报告」弹窗顶部说明文字超出单行宽度被截断的问题同步修复（缩短为单行可完整显示的文案）。
- `windows_native/RegressionDialogs.cs` 新增 `RequireDialogButtonBottomGap` 校验辅助：「未保存的修改」「编辑标签」「获取客户端」「导出报告」四个弹窗新增按钮底部留白 / 按钮高度与窗口高度断言（`notes-unsaved.png`、`notes-edit-tags.png` 等预览图已重新生成）；原生 dialogs 回归通过。
- 已重建 `dist\原生管理端\Windows AI助手-管理端.exe` 与 `dist\Windows AI助手-Setup-3.0.58.exe`，并刷新 `dist\SHA256SUMS.txt`、`dist\release_manifest.json`；版本号保持原生 v3.0.58 / 桌面版 v1.48。

---

## 优化推进（第 1、3、4、5、7 项，v3.0.58 未升版本）

版本号保持原生 v3.0.58 / 桌面版 v1.48（未升版本、未改动历史安装包与 `dist\data\`），在既有基础上继续推进第 1、3、4、5、7 项优化（第 2、6、8 项不做）：

### 1. 远程传输 Windows CNG AES-256-GCM（v4 协议）

- `app/remote_crypto.py`：新增 AES-256-GCM（Windows CNG / BCrypt 优先，纯 Python 兜底，`ITEXE_AES_GCM_PURE=1` 强制纯 Python）；HKDF-SHA256 salt `itexe-remote-v4`，请求 AAD `itexe-remote-v4\n{id}\n{ts}\n{nonce}\n{client_id}`、响应 AAD `itexe-remote-v4-resp\n{id}`；v4 请求信封 `{"v":4,"id","ts","nonce","client_id","iv"(24 hex),"box","tag"(32 hex)}`，响应 `{"v":4,"id","iv","box","tag"}`。
- `open_request` / `open_response` 按 `v` 分派并返回 `"version"`，保留 v3（HMAC-SHA256-CTR）与 v2 兼容；`app/remote.py` 客户端按 v4 → v3 → v2 协商并缓存 `_PEER_VERSIONS`；`allow_legacy_v2()` 读环境变量 `ITEXE_REMOTE_REQUIRE_V3` 或 `config.json → remote.allow_legacy_v2`；回退记录 `transport_fallback` 审计；`remote_agent/pc_remote_agent.ps1` 同步支持 v4（优先 BCrypt AES-GCM，纯 PowerShell 兜底）。
- `app/devices.py` / 三端设备卡片与审计弹窗：显示传输加密状态（`v4` / `v3` / `v2`）、搜索支持加密状态、审计弹窗提供「允许回退 v2」开关与「导出锚点」。

### 3. 数据备份 / 还原三端界面与自动备份

- 原生 `windows_native/Dialogs.cs`：数据维护弹窗底部新增「数据备份…」按钮（`DialogFooter(openDir, auditBtn, backupsBtn)`），`OpenDataBackups` 弹窗提供备份列表、立即备份、校验还原确认、刷新、自动备份开关与间隔保存（`api/maintenance/policy`）；维护统计卡片显示数据备份份数 / 占用。
- Tk `app/desktop/controller.py`：维护弹窗底部左侧新增「数据备份…」（`_maint_footer_left = [b_data, b_audit, b_backups_dlg]`），新增 `open_data_backups_dialog()` 完整弹窗；保留策略保存只回写六项输入框，不清空新增的自动备份 / 审计锚点策略字段。
- Web `web/index.html` / `web/app.js` / `web/styles.css`：维护弹窗新增数据备份入口与 `dataBackupModal` 弹窗（列表 / 立即备份 / 还原 / 自动备份开关 / 间隔 / 刷新）。
- `app/maintenance.py`：`POLICY_DEFAULTS` 新增 `data_backup_enabled` / `data_backup_interval_hours` / `audit_anchor_interval_hours`，`data_backup_stats()` 与 `/api/maintenance` 的 `data_backups`；后台按策略自动定期执行数据备份与审计锚点导出。

### 4. 审计 HMAC 链与锚点导出

- `app/audit.py`：审计哈希链改为 HMAC-SHA256（`chain_alg = "hmac-sha256-v2"`），密钥 `data/remote_audit_chain_key.dat` 由 DPAPI 保护；兼容旧 SHA-256 链记录，密钥不可用计 `unverified`；`verify_chain()` 返回 `unverified` / `hmac_checked` / `key_fp` / `anchors`；锚点导出到 `data/audit_anchors/anchor-YYYYMMDD_HHMMSS_ffffff.json`（head / checked / times / key_fp / hmac，保留 200 份）。
- `app/data_backup.py`：`remote_audit_chain.json` 纳入备份与还原校验；`server.py` 新增 `GET /api/remote/security`、`POST /api/remote/audit/anchor`。

### 5. SQLite 存储 / 索引

- 新增 `app/storage.py`：管理 `data/itexe.db`（meta / fixes / history / audit_files / audit_events），JSON 镜像文件与审计 JSONL 继续作为权威来源，SQLite 依据文件签名检测外部改动并重建；`_connect()` 每次短连接并在退出时关闭。
- `app/state.py`：schema v3（`_migrate_v2_to_v3` → `storage.migrate_to_sqlite()`），`fixes` / 按主机历史读取与保存走 `storage`；数据还原后调用 `storage.rebuild_from_files()`；`app/audit.py` 审计查询走 `storage.audit_load_events` 增量索引。

### 7. 笔记草稿 / 全局搜索 / 托盘通知 / 缩放与多显示器视觉回归

- 草稿：`app/notes.py` 新增 `get_draft` / `save_draft` / `discard_draft`，草稿存 `data/notes/.meta/drafts/<sha1(path)[:24]>.json`，`save_note` / 重命名 / 删除同步清理或迁移；`server.py` 新增 `GET/POST /api/notes/draft` 与 `POST /api/notes/draft/discard`；Tk `notes_window.py` 与原生 `NotesDialog.cs` 定时保存草稿、打开时提示恢复 / 丢弃；Web 笔记编辑同步草稿保存与恢复确认。
- 全局搜索：新增 `app/search.py` 与 `GET /api/search?q=&limit=`（笔记 / 设备 / 操作记录 / 常用工具分组，多词 AND）；原生新增 `windows_native/PaletteDialog.cs`（Ctrl+K 命令面板，支持键盘上下选择与回车跳转），Tk `controller.py` 绑定 `<Control-k>` 打开面板，Web `web/app.js` 新增 `commandPaletteModal`。
- 托盘通知：原生 `windows_native/Operations.cs` `NotifyFixTransitions` / `NotifyTray`（`tray.ShowBalloonTip`），`Program.cs` 的 `poll.Tick` 在窗口隐藏 / 最小化时仍轮询方案状态；Tk `refresh_fixes` 新增托盘通知；`RefreshFixes(force)` 在强制刷新遇到在途轮询时等待其结束再拉取，避免被静默丢弃。
- 缩放 / 多显示器：`windows_native/ThemedDialogs.cs` 新增 `FitDialogBounds(Rectangle workingArea, int width, int height, int minHeight)`，`SurfaceDialog` 改为 `StartPosition.Manual` 并按 `Screen.FromControl(this).WorkingArea` 居中夹紧；`RegressionDialogs.cs` 新增 `VisualScaleProbe`（主屏 / 左侧副屏 / 小屏 × 100% / 125% / 150%，真实维护弹窗 `Scale(1.25/1.5)` 后控件越界 / 按钮重叠断言并输出 `visual-scale/maintenance-125.png` / `maintenance-150.png`）；缩放截图在数据状态与 `maintenance.png` 一致时捕获，避免动态统计文字漂移。
- 视觉回归：新增 `tools/visual_regression.py`（`compare` / `update`，Pillow 比对、差异图输出）与 `tests/visual_baselines/`（`maintenance.png` / `audit.png` / `settings.png` / `visual-scale/maintenance-125.png` / `visual-scale/maintenance-150.png`）。

### 回归与产物

- 新增 `tests/v3058_optimize_test.py` 全部通过（62 项检查）；`security_test.py`、`data_reliability_test.py`、`performance_test.py`、`round2_test.py`、`remote_test.py`、`design_system_test.py`、`tools_test.py`、`features5_test.py`、`ssh_terminal_test.py`、`desktop_test.py`、`v3038_test.py` ~ `v3058_test.py`、`v3051_test.py`、`v3058_test.py` 全部通过。
- 原生回归：`tests/native_regression.py dialogs`（含 `PASS 视觉回归探针（v3.0.58）`）与 `functional` 全部通过；`tools/visual_regression.py compare` 5 张基线截图全部一致。
- 已重新构建 Tk 单文件 exe（管理端 16,597,078 字节 / 客户端 15,002,250 字节）、原生管理端、WebView2 管理端与快速启动版，重新生成 `dist\Windows AI助手-Setup-3.0.58.exe`（28,944,274 字节）、`dist\Windows AI助手-v1.48-免安装版.zip`（31,292,126 字节）、`dist\Windows AI助手-v1.48-快速启动版.zip`（47,035,441 字节），并刷新 `dist\SHA256SUMS.txt`、`dist\release_manifest.json`（6 个产物）；版本号保持原生 v3.0.58 / 桌面版 v1.48。

---

## 数据备份与还原弹窗底部按钮裁切修复（v3.0.58 未升版本）

- 现象：原生管理端「数据备份与还原」弹窗底部按钮（刷新 / 立即备份 / 还原所选 / 关闭）只显示上半部分，下方留出约 46px 空白，中部出现大块空白。
- 根因：`windows_native/Dialogs.cs` 中 `OpenDataBackups` 的 `Stack(24, 6, 62, 6, -100, 8, 34, 6, 40, 6, 22, 6, 40)` 行高与控件错位（说明标签占 -100 拉伸行、操作按钮占 22px 行、末尾多出未使用 40px 行）。
- 修复：改为 `Stack(24, 6, -100, 6, 40, 8, 34, 6, 22, 6, 40)`，备份列表拉伸、说明 40px 两行、自动备份行 34px、结果 22px、操作按钮 40px（按钮高 36 完整显示，底部留白 16px）。
- 回归：`RegressionDialogs.cs` 新增数据备份弹窗端到端断言（按钮高度 34~40 / 不越界 / 父容器不裁切 / 同一行 / 底部留白 ≤ 24 / 列表高度 ≥ 160），输出 `data-backups.png`；`tests/visual_baselines/` 新增 `data-backups.png`（6 张基线），`tools/visual_regression.py compare` 6 张全部通过；`tests/v3058_optimize_test.py` 更新为 63 项通过；`dialogs` / `functional` 原生回归通过。
- 产物：重建原生管理端与 `dist\Windows AI助手-Setup-3.0.58.exe`（28,944,270 字节），刷新 `dist\SHA256SUMS.txt` 与 `dist\release_manifest.json`；版本号保持原生 v3.0.58 / 桌面版 v1.48。

---

## 弹窗自适应布局 / 数据备份增强 / 视觉精细度（第 1、2、13 项，v3.0.58 未升版本）

版本号保持原生 v3.0.58 / 桌面版 v1.48（未升版本、未改动历史安装包与 `dist\data\`），在既有基础上推进第 1、2、13 项：

### 1. 弹窗布局自适应 + 全量视觉回归

- `windows_native/ThemedDialogs.cs`：新增 `RequiredDialogRowHeight(Control c, int width)` 测量按钮 / 输入 / 标签 / 列表 / 流式容器 / 网格 / 卡片 / 自绘控件的行高需求（多行百分比网格按最高一行而非逐行累加，避免卡片网格被放大）；新增 `AutoFitDialog(Form dialog)`，在 `SurfaceDialog.Load` 时修正过小的固定行高，并在无百分比拉伸行时把弹窗收紧到内容所需高度（限制在所在显示器工作区内）；`InputShell` 增加 `frame.Layout += layout` 并在缩放探针中逐个控件 `PerformLayout()`，修复 175% 真实缩放下输入框只缩放子控件宽度而未随壳宽收敛导致的横向溢出。
- `windows_native/RegressionDialogs.cs`：新增 `RequireDialogLayoutHealth(Form f, string label)` 并在 `ClosePopup` 中调用——所有弹窗回归统一校验可见控件位于父容器 / 客户区内、按钮尺寸 ≥ 30×40、同容器按钮不重叠、底部按钮距底边 2–38px；`WaitDialog` 等待窗口 `Opacity >= 0.999`（淡入 180ms 完成）后再验证 / 截图，消除半透明中间帧导致的截图抖动。
- `VisualScaleProbe`：多显示器工作区适配扩展至 100% / 125% / 150% / 175%；维护弹窗真实缩放 125% / 150% / 175% 截图（`visual-scale/maintenance-*.png`）并新增四主题（default / night / eye / ink）× 100% / 125% / 150% 矩阵（`visual-scale/theme-<theme>-<pct>.png`），每张都由 `ClosePopup` 执行统一布局健康断言。
- `tools/visual_regression.py`：新增 `parse_mask`（像素或百分比坐标）、`compare_images(..., masks=)`、`compare_dirs(..., masks=)`、CLI `--mask REL=x,y,w,h`（可重复，REL 为相对路径或 `*`），并自动读取基线目录 `masks.json`；掩码区域不计入差异统计并记录 `masked_pixels` / `masks`。
- `tests/visual_baselines/`：收录 dialogs 回归全部 66 张稳定截图（含主题矩阵与 175% 缩放），`masks.json` 屏蔽 `data-backups.png` 的备份名称 / 时间戳列表区域与自动备份「下次约 N 小时后」状态行；连续两次运行 dialogs 回归 66 张逐像素一致。

### 2. 数据备份与还原增强

- 后端 `app/data_backup.py`：`list_backups()` 增加 `auto` 状态；新增 `auto_status()`、`preview_restore()`、`export_backup()`、`_verify_zip_backup()`、`import_backup()`、`import_uploaded_backup()`、`delete_backup()`；`IMPORT_MAX_BYTES = 512 MB`；导入备份落盘为 `data-backup-<stamp>-import.zip` 并在清单记录 `imported_at` / `imported_from`。
- `server.py`：新增 `POST /api/data/restore/preview`、`POST /api/data/backups/export`、`POST /api/data/backup/import`、`POST /api/data/backup/upload`（Base64，上限 20 MB）、`POST /api/data/backups/delete`；`serve_forever` 前启动后台周期维护线程（默认 300s，`ITEXE_MAINTENANCE_TICK_SEC` 可调）执行 `maintenance.run_due_tasks()`。
- `app/maintenance.py`：抽取 `run_due_tasks()`（数据自动备份 + 审计锚点导出，幂等），`startup_cleanup` 与后台线程共用。
- 原生 `windows_native/BackupViews.cs` + `Dialogs.cs`：`DataBackupList`（名称 / 元信息 + 标签胶囊与校验失败胶囊 + 选中条 + 悬停，`Compact` 行高 44）/ `DataBackupPanel`（空状态插画 + 引导文案）；`OpenDataBackups` 新增搜索框、筛选下拉（全部 / 手动 / 自动 / 导入 / 还原前 / 校验失败）、差异预览确认、导出所选（SaveFileDialog）、导入备份（OpenFileDialog）、删除所选（二次确认）、自动备份状态行；`Stack(24, 6, 34, 6, -100, 6, 56, 8, 34, 6, 22, 6, 40, 6, 40)`。
- Tk `app/desktop/controller.py`：`open_data_backups_dialog` 新增搜索框 + 筛选下拉、自动备份状态行 `auto_status_text`、差异预览确认、导出 / 导入 / 删除、`760×640`。
- Web `web/index.html` / `app.js` / `styles.css`：`dataBackupAutoInfo`、`dataBackupSearch`、`dataBackupFilter`、`btnDataBackupExport` / `btnDataBackupImport` / `btnDataBackupDelete` / `dataBackupFile`；`visibleDataBackups` 过滤、`status-chip` 胶囊、`empty-glyph` 空状态、还原前 `/api/data/restore/preview` 差异确认、导出走浏览器下载、上传导入 `/api/data/backup/upload`、删除二次确认、`toastOk` / `toastErr` 统一提示。

### 13. 视觉精细度

- 密度：`app/design_tokens.json` foundation 新增 `density`（comfortable / compact），`app/design_tokens.py` 新增 `DENSITY` / `normalize_density` / `density_metrics`；Tk `theme.py` 新增 `UI_DENSITY` / `density_metrics`；原生 `DesignTokens.cs` 新增 `DensityComfortableControl/Row`、`DensityCompactControl/Row` 与 `DataBackupList.Compact`；Web 主题菜单新增「界面密度」舒适 / 紧凑切换（`html[data-density]`、`itexe_density`、`ui-state.prefs.density`）与紧凑样式。
- 统一轻提示与状态胶囊：原生新增 `windows_native/Toast.cs` 的 `AppToast`（info / success / error 语义色 + `Motion.FadeIn` + 自动关闭，`OpenDataBackups` 创建 / 还原 / 删除 / 导出 / 导入 / 保存策略成功与失败均调用）；Tk `show_toast(..., kind)` 增加语义边框色；Web `toast(msg, ms, kind)` 支持 `data-kind` 语义色并新增 `toastOk` / `toastErr`；备份列表使用标签 / 校验失败状态胶囊，空状态使用插画引导。
- 主题截图走查修复：运行数据维护弹窗说明条原先硬编码浅绿底 / 浅绿边（`Color.FromArgb(241, 248, 243)` / `(214, 232, 221)`），黑夜主题矩阵截图暴露出浅色文字配浅绿底对比度不足；改用语义 token `Theme.SuccessBg` / `Theme.SuccessBorder` 与 `Theme.TextSecondary` 后四主题均清晰可读（已更新维护弹窗与主题矩阵基线）。
- DPI 走查：`VisualScaleProbe` 覆盖 125% / 150% / 175% 缩放与四主题矩阵；`tests/design_system_test.py` 中 Web 滚动跟随 rAF 等待改为轮询，消除低负载下的偶发误报。

### 8. 设备卡片信息显示优化（三端同步）

- 问题：远程主机加入分组后，原生左侧设备卡片第三行把「分组：名称 · MAC: ... · 加密 v4」全部拼在一行，宽度不足时右侧的传输加密状态与 MAC 被截断。
- 原生 `windows_native/Operations.cs`：新增 `DeviceCardDetail` / `DeviceCardTooltip` / `JoinDeviceCardInfo` / `DeviceCardDetailFits`，移除「分组：」前缀，按「分组名·加密状态·MAC」顺序紧凑排版，按 `deviceList` 可用宽度用 `TextRenderer.MeasureText` 自适应（先省略「MAC: 」标签，再渐进省略分组名，始终保留加密状态与 MAC，极端宽度下也保留加密状态）；`windows_native/DirectCards.cs` 的 `Card` 新增 `Tooltip`，`CardList` 悬停卡片时显示完整详情（含「分组：」、MAC 与加密状态）。
- Tk `app/desktop/controller.py` 分组徽标直接显示分组名；Web `web/app.js` 的 `.device-group-tag` 直接显示分组名并保留 `title="分组：…"` 悬停完整名称；三端均不再用「分组：」占用卡片宽度。
- 回归：原生 `RegressionDialogs.cs` 新增 `无锡` + `B0:47:E9:4B:26:61` + `transport=v4` 卡片断言（详情为 `无锡·加密 v4·MAC: B0:47:E9:4B:26:61`、文本宽度不超出卡片、`Tooltip` 完整）；`tests/desktop_test.py` 适配 Tk 分组徽标直接显示分组名（871 项通过）。

### 回归与产物

- `tests/v3058_optimize_test.py` 72 项通过；`tests/data_reliability_test.py` 79 项通过；`tests/design_system_test.py` 38 项通过；`tests/security_test.py` 57 项通过；`tools/ci.py --layer static unit backend versions` 通过；原生 `dialogs` / `functional` 回归通过；连续两次 dialogs 回归 66 张截图一致，`tools/visual_regression.py compare` 66 张全部通过。
- 已重建全部产物：`dist\Windows AI助手-管理端.exe`（16,614,522 字节）、`dist\Windows AI助手-客户端.exe`（15,011,446 字节）、`dist\Windows AI助手-Setup-3.0.58.exe`（28,968,704 字节）、`dist\Windows AI助手-Setup-2.0.2.exe`（30,775,176 字节）、`dist\Windows AI助手-v1.48-免安装版.zip`（31,319,702 字节）、`dist\Windows AI助手-v1.48-快速启动版.zip`（47,068,468 字节）；同步重建 `dist\原生管理端\`（管理端 737,280 字节、使用说明 106,906 字节）、`dist\WebView2管理端\`（50,176 字节）并刷新 `dist\SHA256SUMS.txt`、`dist\release_manifest.json`；安装器 default / from-native / upgrade 测试包场景全部 PASS（正式 **Setup-3.0.58.exe** 隔离安装时本机管理端正在运行并持有 AppMutex，按预期拒绝且未关闭用户进程），临时产物 `dist\Windows AI助手-Setup-Native-Test.exe`、`dist\原生管理端\管理端回归测试.exe` 与根目录 `*.spec` 已清理；版本号保持原生 v3.0.58 / 桌面版 v1.48。
- CI 修复（GitHub Actions）：`app/util.py` 的 `file_signature` 增加内容采样摘要，修复同尺寸快速改写缓存误命中（`tests/data_reliability_test.py` 79 项通过）；`tests/optimization_test.py` 放宽 Tk `maxsize` 并按布局阈值动态设置宽 / 窄窗口宽度，适配 1024×768 Runner；`.github/workflows/ci.yml` native job 安装 `pillow` / `playwright` / `pyinstaller`，`tools/build_native.py --host-only` 在干净检出缺少 `build/python-runtime` 时用当前 Python 生成测试后端，`tools/ci.py` 在缺少客户端 exe 时用 PyInstaller 构建客户端；视觉回归探针使用 `DialogForm` 在小屏 Runner 放开最大跟踪尺寸并补回目标客户区，避免 150% / 175% 缩放被系统夹小；小屏右栏自动收起时回归先归一化展开再验证按钮高亮切换；`windows_native/NotesRich.cs` 在 RichTextBox 省略 `\ansicpg` 头时按 CP936（GBK）解码 `\'xx` 字节，修复英文 Runner 上笔记保存中文乱码；原生 dialogs 测试宿主在小屏 Runner 上放开窗口最大跟踪尺寸并按 1400×860 标准桌面窗口运行，VisualScaleProbe 跳过测试宿主超大窗口越界断言；`tests/design_system_test.py` 滚动跟随等待改为轮询。
