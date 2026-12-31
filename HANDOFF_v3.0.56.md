# Handoff 文档：Windows AI助手 v3.0.56 / v1.46

## 本轮问题（1 项）

远程电脑 AI 诊断生成待确认修改方案后，方案卡片上「批准并执行」按钮呈灰色无法点击。

真实数据定位（`C:\Users\2404056\AppData\Local\Programs\Windows AI助手\data\fixes.json`）：
- `fix-20261231-134404-g3zm` 与 `fix-20261231-134848-3bm7`（远程设备 `WIN-lihuiyu` / `192.168.32.38`）均为 `status=pending`，内容是用 `reg export` 备份后 `reg delete` 清理卡巴斯基残留的 Windows Installer 注册表项（Products / Features / UpgradeCodes），并附 `reg import` 还原命令。
- 两条方案的 `lint_violations` 均为 `["禁止使用 reg delete 删除注册表项"]`。

## 根因

- `app/fixes.py` 的 `_BLOCK_RULES` 中 `reg delete` 规则命中，创建方案时写入 `lint_violations`。
- 三端把 `lint_violations` 当作永久硬拦截：Web `approve-btn` 加 `disabled`、Tk `PillButton(disabled=bool(lint))`、原生 `approveButton.Enabled` 要求 lint 为空；后端 `approve_fix()` 也直接拒绝。
- 合法的高风险修复（如清理残留注册表）因此没有可用的人工二次确认通道，只能重新提交但再次被拦截。

## 方案

- 将高危修改方案由「永久禁用」改为「保持可点击 + 高风险二次确认 + force 批准」，与手动命令行的高风险确认保持一致。
- 后端 `fixes.approve_fix(fix_id, force=False)`：命中 lint 且未带 `force` 时返回 `{"error": "高风险操作需要二次确认：…", "risk": [...], "requires_confirm": True}` 且不启动执行；`force=True` 时批准执行并写入 `lint_override` / `lint_override_at`。
- `server.py` 的 `POST /api/fixes/<id>/approve` 读取请求体 `force` 并透传，错误载荷合并 `requires_confirm` / `risk` 返回 400。

## 修复

### 后端（`app/fixes.py` / `server.py`）

- `app/fixes.py`：`approve_fix(fix_id, force=False)` 新增 `force` 参数与二次确认载荷；强制批准时在 fix 记录写入 `lint_override=True`、`lint_override_at=now_str()`。
- `server.py`：`_api_fix_action` 对 `approve` 读取 `_read_json()` 的 `force`，调用 `fixes.approve_fix(fix_id, force=bool(...))`；失败载荷若为 dict，合并 `requires_confirm` / `risk` / `error` 后返回 400。

### Web（`web/app.js`）

- `fixCardHtml`：移除 `(lint ? ' disabled' : '')`，按钮始终可点击；lint 卡片文案改为「高风险操作提醒（继续批准需二次确认）：…」。
- `onRightPanelClick` 的 `approve`：新增 `askApprove(riskList)`，有风险时 confirm 列出命中规则（远程方案合并显示目标设备与在线要求）；请求体 `{force: risks.length > 0}`；若服务端仍返回 `requires_confirm`，再按返回 `risk` 确认后以 `force: true` 重试；取消则恢复按钮。

### Tk（`app/desktop/controller.py`）

- `_fix_card`：移除 `disabled=bool(lint)`，lint 提示文案改为「高风险操作提醒（继续批准需二次确认）：…」。
- `approve_fix`：有 lint 时弹出「批准高风险修改」二次确认（列出命中规则；远程方案同时提示目标设备与客户端在线要求），确认后调用 `fixes.approve_fix(fix_id, force=bool(lint))`；无 lint 时保留原「批准远程修改」确认与普通批准行为；失败载荷兼容 dict，展示 `error`。

### 原生 WinForms（`windows_native/Operations.cs` / `RegressionDialogs.cs`）

- `Operations.cs`：
  - 新增 `LintMessages(f)` 统一解析 `lint_violations`；
  - `FixText` / `FixExportMarkdown` 文案改为「高风险操作提醒（继续批准需二次确认）」；
  - `RenderFixDetail`：`approveButton.Enabled` 仅要求待确认选中，不再因 lint 置灰；
  - `FixAction`：批准且存在 lint 时弹出「高风险操作确认」（列出命中规则、提示仍会保存执行前快照，按钮「仍要批准」），确认后以 `J.Make("force", true)` 提交；普通批准 / 跳过 / 还原保持原行为。
- `RegressionDialogs.cs`：新增真实窗口回归：写入一条命中 `reg delete` 的待确认方案，校验「批准并执行」按钮可点击、方案详情含高风险提醒、确认弹窗显示命中规则，点击「仍要批准」后方案执行成功且记录 `lint_override`、输出 `force-ok`。

## 测试

- 新增 `tests/v3056_test.py`：
  - 版本号 / 文档校验（当前版本 `3.0.56` / `1.46`，保留历史文档）；
  - 后端单元 + HTTP：未 force 返回 `requires_confirm` + `risk` 且保持 pending；force 后执行测试命令（`Write-Output 'force-ok' # reg delete demo`），退出码 0、`lint_override` 为真；
  - 三端静态锚点（按钮不禁用、风险文案、二次确认与 force 提交）；
  - Tk `approve_fix` 行为探针（伪确认与拦截 `fixes.approve_fix` 参数：高风险确认标题 / 文案 / force=True、取消不调用、普通远程保留原「批准远程修改」）；
  - Web 真实页面 Playwright 探针（隔离数据目录启动 `server.py`：lint 方案按钮 enabled、点击触发含规则的 confirm、force 提交后状态 done / `lint_override` / 输出 `web-force-ok`）；
  - C# 5 语法、禁用词、缺字风险字符与编码规范检查。
- `tests/v3042_test.py` ~ `tests/v3055_test.py` 适配当前版本号 `3.0.56` / `1.46`（保留各自历史文档断言）。
- 现有回归、原生回归四模式、WebView2 回归与安装器迁移 / 升级场景已在本轮全部重跑（结果见最终结果）。

## 文档与版本

- 版本号推进为原生 `v3.0.56`、桌面版 `v1.46`（`version.json`、`app/__init__.py`、`tools/version_sync.py`、`tools/build_native.py` GUIDE_RELEASE_NOTES）。
- `README.md` 新增 v3.0.56 章节与高危二次确认说明，更新安全设计「高危命令黑名单」与 `/api/fixes/<id>/approve` 接口说明；`dist/使用说明.txt` 新增 v1.46 更新说明。
- `HANDOFF_v3.0.56.md` 本文件。
- `dist/data` 真实数据与历史安装包（v3.0.55 及更早、v1.45 zip 及更早）保持不动，不代装。

## 最终结果

- 最终验收日志：`build\final_verify_v3056.log`（`TOTAL non-GUI + GUI failures 0`、`TOTAL failures 0`；全部单测、GUI 端到端、C# 编译、版本同步与打包产物检查通过）。
- 单测（exit 0）：`tests/v3056_test.py` 19 项（后端二次确认 / force 执行 / lint_override、三端锚点、Tk approve_fix 行为探针、Web 真实页面 Playwright 探针、C# 5 / 禁用词 / 编码检查）；`v3038_test.py` 69 项、`v3039_test.py` 52 项、`v3040_test.py` 26 项、`v3041_test.py` 21 项、`v3042_test.py` 19 项、`v3043_test.py` 64 项、`v3044_test.py` 48 项、`v3045_test.py` 28 项、`v3046_test.py` 23 项、`v3047_test.py` 15 项、`v3048_test.py` 7 项、`v3049_test.py` 43 项、`v3050_test.py` 24 项、`v3051_test.py` 27 项、`v3052_test.py` 12 项、`v3053_test.py` 7 项、`v3054_test.py` 32 项、`v3055_test.py` 31 项；`optimization_test.py` PASS；`round2_test.py` 48 项；`smoke_test.py` 33 项；`tools_test.py` 143 项；`remote_test.py` 64 项；`ssh_terminal_test.py` 148 项；`desktop_test.py` 268 项；`exe_test.py` 50 项。
- 端到端：`tests/webview2_test.py` 在重建后的 WebView2 管理端 + 同步后端上全部 PASS（47 条 PASS）；`tests/native_regression.py` 的 dialogs / functional / visual / stress 四模式全部 exit 0（`d2d_frames` 284 / 70 / 16 / 17），其中 dialogs 模式新增真实窗口回归：命中 `reg delete` 的待确认方案「批准并执行」按钮可点击，点击后弹出「高风险操作确认」列出命中规则，点击「仍要批准」后以 `force=true` 执行成功并记录 `lint_override`、输出 `force-ok`。`tests/v3056_test.py` 的 Web Playwright 探针与 Tk 行为探针同样验证按钮可点击、二次确认列出规则、force 批准执行与取消不调用。
- 测试环境说明：首次运行 native dialogs 回归时未设置 `ITEXE_NO_ELEVATE=1`，审批执行走 UAC 提权路径导致测试进程临时文件写入失败（`Permission denied`）；按测试规范设置 `ITEXE_NO_ELEVATE=1` 后四模式全部通过，本轮功能代码无需改动。
- C# 编译：`windows_native` 源码（含 `build/NativeVersion.g.cs`）分别以普通与 `/define:ITEXE_TEST` 模式通过 csc 编译（exit 0）；`tools/version_sync.py --check` 通过（`版本一致：native=3.0.56  app=1.46`）。
- 原生安装器：`tests/native_install_test.py` 默认迁移、`--from-native`（v3.0.2 升级）、`--upgrade`（WebView2 v2.0.2 升级）三个场景在 `--test-installer` 生成的独立测试安装包（测试 AppId、无 AppMutex）上全部 PASS（`build/install_{default,fromnative,upgrade}_v3056.log`），覆盖数据迁移 / 重装保留 / 实际启动 / 卸载保留。正式 `dist\Windows AI助手-Setup-3.0.56.exe` 已生成；因用户当前正在运行的已安装 v3.0.54 管理端占用 `Local\WindowsAIAssistant_Controller_v1` 且不应擅自关闭，未执行直接针对正式包的 production 场景（测试包与正式包仅 AppId / AppMutex / 快捷方式等构建配置差异，核心安装脚本、文件与启动流程已由三个场景覆盖）。
- 打包产物（只汇报，不代装；历史安装包与 `dist\data` 真实数据保持不动）：`dist\Windows AI助手-Setup-3.0.56.exe`（27,752,879 字节）、`dist\Windows AI助手-v1.46-免安装版.zip`（29,105,625 字节）、`dist\Windows AI助手-v1.46-快速启动版.zip`（43,704,210 字节）、`dist\Windows AI助手-管理端.exe`（15,480,955 字节）/ `dist\Windows AI助手-客户端.exe`（13,932,968 字节）；同步重建 `dist\原生管理端\`（管理端 exe 628,736 字节、`使用说明.txt` 99,180 字节）、`dist\WebView2管理端\`（管理端 exe 50,176 字节）、`dist\Windows AI助手-Setup-2.0.2.exe`（29,592,566 字节）与 `dist\快速启动版\` 目录；临时测试产物 `dist\Windows AI助手-Setup-Native-Test.exe`、`dist\原生管理端\管理端回归测试.exe`、根目录 `Windows AI助手-*.spec` 已清理。历史 `Setup-3.0.55.exe` 及更早安装包、v1.45 两个 zip 与 `dist\data\` 均未改动。
