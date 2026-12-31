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
