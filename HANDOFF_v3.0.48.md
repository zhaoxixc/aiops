# Handoff 文档：Windows AI助手 v3.0.48 / v1.38

- **交接日期**：2026-12-27
- **版本**：原生管理端 `3.0.48`（WinForms + Direct2D/DirectWrite + Python 后端）／桌面版 `1.38`（Tk 管理端 + 独立客户端）
- **本轮主题**：原生管理端对话 Markdown 表格 / 代码卡片层级修复（消除回答中的大片空白）
- **最终验收**：`build\final_verify_v3048.log` → `TOTAL 121 FAILED 0`
- **工作目录**：`E:\ai-faq\opencode\itexe`（非 git 仓库，改动直接落盘）

---

## 1. 交付摘要

修复原生管理端（v3.0.47 及更早）对话最终回答中出现大片空白、缺失排障证据的问题：

- **根因**：WinForms 的 `Controls.Add` 会把新控件放到 z-order 末尾（已有正文控件之后）。对话区用 `RichTextBox` 承载正文，Markdown 表格 / 代码块作为叠加卡片加入 `chatViewport` 后层级排在 `RichTextBox` 与「回到底部」按钮之后；`RichTextBox` 背景不透明，卡片被完全遮住，只剩预留的占位段落高度，视觉上就是回答中间的大片空白。
- **修复**：`windows_native/Feed.cs` 新增 `ChatFeed.RaiseOverlays()`：挂载或新增叠加卡片后对每张卡片调用 `BringToFront()` 提到正文之上，再通过 `overlaysChanged` 回调把「回到底部」按钮放到最上层。`AttachOverlayHost` 与 `ReplaceMarkdown` 均改用该方法；滚动 / 缩放 / 清屏后层级保持正确。
- **效果**：回答中的 Markdown 表格（开机时间 / 运行时长、对比数据等）与代码块（只读查询命令等）恢复为可见的原生卡片，不再只剩空白占位；回到底部按钮仍位于最上层。

### 当前最新产物（dist）

| 产物 | 大小（字节） | SHA-256 前 16 位 |
|---|---:|---|
| `dist\Windows AI助手-Setup-3.0.48.exe` | 27,687,526 | `BD42F0EC7B2279AE` |
| `dist\Windows AI助手-v1.38-免安装版.zip` | 29,033,602 | `548BC1D53975CDD6` |
| `dist\Windows AI助手-v1.38-快速启动版.zip` | 43,627,236 | `58E2A27BCF953DDD` |
| `dist\原生管理端\Windows AI助手-管理端.exe` | 591,360 | `E58F00F3EFA24CED` |
| `dist\原生管理端\Windows AI助手-客户端.exe` | 13,922,893 | `6DC84CE4A3EF2193` |
| `dist\Windows AI助手-管理端.exe` | 15,423,026 | `A40BC3C94D521F98` |
| `dist\Windows AI助手-客户端.exe` | 13,922,893 | `6DC84CE4A3EF2193` |

- 历史安装包（`Setup-3.0.47.exe` 及更早、`v1.37` 及更早 zip）全部保留。
- `dist\WebView2管理端\` 已重建并同步到 v3.0.48 源码。
- `dist\data\` 真实数据保持冻结：冻结哈希 `agent.json` `4E57CE36D3147CA6`、`agent_audit.log` `CA08B9A5C9C07A9B`、`agent_trust.json` `255B80CB5596338B`。
- 测试 exe（`dist\原生管理端\管理端回归测试.exe`、`dist\Windows AI助手-Setup-Native-Test.exe`）已清理。

---

## 2. 版本号与文档

- `version.json`：`{"native": "3.0.48", "app": "1.38"}`
- `app/__init__.py`：`_FALLBACK_VERSION = "1.38"`
- `tools/version_sync.py` 文档示例更新为 3.0.48 / 1.38
- `tools/build_native.py`：`GUIDE_RELEASE_NOTES` 顶部新增 v3.0.48 三行（功能 / 测试 / 版本）
- `README.md`：顶部简介改 v3.0.48 / v1.38；新增 `### v3.0.48 原生管理端安装版（WinForms + Direct2D / DirectWrite + Python）` 章节；v3.0.47 章节标为历史版本并指向 v3.0.48
- `dist\使用说明.txt`：标题改 v1.38；顶部新增「v1.38 更新（原生管理端 v3.0.48：对话表格与代码卡片层级修复，原生）」段落

---

## 3. 代码改动清单

### 3.1 原生管理端（`windows_native/`，C# 5）

- **`Feed.cs`**：新增 `RaiseOverlays()`（遍历 `overlays`，对父级为 `overlayHost` 的卡片调用 `BringToFront()`，最后调用 `overlaysChanged` 回调保持「回到底部」按钮在最上层）；`AttachOverlayHost` 在 `PositionOverlays()` 后调用 `RaiseOverlays()`；`ReplaceMarkdown` 在新增 pending 卡片并 `NotifyScroll()` 后调用 `RaiseOverlays()`（替代原仅调用 `overlaysChanged` 的回调）。
- **`RegressionDialogs.cs`**：`VerifyChatDisplay` 新增代码卡片 / 表格卡片 z-order 断言（`chatViewport.Controls.GetChildIndex(card) < GetChildIndex(feed)`）、滚动后层级保持断言、回到底部按钮在卡片之上断言；新增 v3.0.48 PASS 日志行。

### 3.2 其他端

- Tk / Web / 后端逻辑无需改动；版本号随 `version.json` 同步到 v1.38，重新构建产物。

---

## 4. 测试

- 新增 `tests/v3048_test.py`：版本 / 文档、`Feed.cs` 层级修复锚点、`RegressionDialogs.cs` z-order 断言与 v3.0.48 PASS 行、C# 5 语法约束、字面量禁用词、禁用词 / 缺字字符与文件编码检查。
- 适配：`tests/v3042_test.py`、`v3043_test.py`、`v3044_test.py`、`v3045_test.py`、`v3046_test.py`、`v3047_test.py` 版本断言升级为 3.0.48 / 1.38。
- 扩展：原生回归 `dialogs` 新增表格 / 代码卡片层级断言与 v3.0.48 PASS 行。
- 结果：`tests/v3048_test.py` 7 项通过；`tests/v3047_test.py` 15 项、`v3046_test.py` 23 项、`v3045_test.py` 28 项、`v3044_test.py` 48 项、`v3043_test.py` 64 项、`v3042_test.py` 19 项及历史测试全部通过；Tk `desktop_test.py` 244 项全部通过（含版本信息 v1.38）；Web `webview2_test.py` 全部通过并保留 v3.0.47 / v3.0.46 / v3.0.45 端到端断言；原生回归 `dialogs / functional / visual / stress` 四模式与安装器三场景全部通过。

---

## 5. 构建与验收结果

- 构建：`build_exes_v3048.py`（PyInstaller 管理端 / 客户端 v1.38）→ `tools/build_native.py`（原生宿主 + 安装器，生成 `Setup-3.0.48.exe`）→ `tools/pack_release.py`（`v1.38-免安装版.zip`）→ `tools/build_fast.py`（`v1.38-快速启动版.zip`）→ `tools/build_webview2.py --skip-installer`（WebView2 宿主 + 后端同步），全部成功（`build\build_exes_v3048.log`、`build\build_native_v3048.log`、`build\pack_release_v3048.log`、`build\build_fast_v3048.log`、`build\build_webview2_v3048.log`）。
- 后端 / 静态测试（`build\*_v3048.log`）：`v3048_test` 7 项、`v3047_test` 15 项、`v3046_test` 23 项、`v3045_test` 28 项、`v3044_test` 48 项、`v3043_test` 64 项、`v3042_test` 19 项、`v3041_test` 21 项、`v3040_test` 26 项、`v3039_test` 52 项、`v3038_test` 69 项、`ssh_terminal_test` 148 项、`exe_test` 50 项、`tools_test` 141 项（当前锁屏会话按测试逻辑跳过 2 项真实截屏检查）、`smoke_test` 33 项、`remote_test` 64 项、`round2_test` 48 项、`optimization_test` 全部通过。
- Tk 桌面端：`tests/desktop_test.py` 244 项全部通过（含托盘、剪贴板、截屏等完整用例），版本信息与关于弹窗均显示 v1.38。
- Web 端：`tests/webview2_test.py` 全部通过，保留 v3.0.47 / v3.0.46 / v3.0.45 端到端断言，无页面错误。
- 原生回归：`dialogs`（含 v3.0.48 PASS：代码卡片 / 表格卡片 z-order 位于 RichTextBox 之上、回到底部按钮位于卡片之上、滚动后层级保持；保留 v3.0.42 / v3.0.44 / v3.0.45 / v3.0.46 / v3.0.47 PASS 行）、`functional`、`visual`、`stress` 四模式全部 `result {'ok': True}`（`build\native_*_v3048.log`）。
- 安装器三场景：`default` / `upgrade` / `from-native` 全部通过（`build\install_*_v3048.log`）；测试用 `Windows AI助手-Setup-Native-Test.exe` 与 `原生管理端\管理端回归测试.exe` 已删除。
- 最终验收：`build\final_verify_v3048.log` → `TOTAL 121 FAILED 0`。
- `dist\data\` 真实数据已核对：`agent.json` `4E57CE36D3147CA6`、`agent_audit.log` `CA08B9A5C9C07A9B`、`agent_trust.json` `255B80CB5596338B`，均已核对并保持早于本轮构建开始（2026-12-27 14:18）的冻结状态（真实数据在本轮构建前由实际运行程序更新至 14:07–14:12，本轮未改写）。

---

## 6. 注意事项与后续

- 叠加卡片与正文控件的 z-order 由 `ChatFeed.RaiseOverlays()` 统一维护；后续新增其他叠加卡片（如新的 Markdown 块类型）时，只要仍通过 `overlays` 列表管理即可自动获得正确层级。
- 「回到底部」按钮由 `overlaysChanged` 回调负责置顶，新增卡片时先提卡片、再提按钮，避免按钮被卡片遮挡。
- `dist\data\` 真实数据继续保持冻结，不要被测试改写。
