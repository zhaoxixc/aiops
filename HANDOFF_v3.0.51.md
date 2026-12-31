# Handoff 文档：Windows AI助手 v3.0.51 / v1.41

## 本轮需求（2 项）

1. 模型设置 → 数据维护弹窗：确认全部按钮功能正常（打开数据目录 / 远程审计… / 保存保留策略 / 关闭 / 清理临时文件 / 清理旧截图 / 清理主机信息 / 轮转超限日志 / 一键清理旧备份），并整理按钮布局（原先两行按钮右对齐、保存保留策略夹在远程审计与关闭之间，较为散乱）。
2. 客户端（协助端）新增「开机自启」设置项，并且默认启用。

## 主要改动

### 1. 数据维护弹窗布局整理（原生 / Tk / Web 三端同步）
- **原生**（`windows_native/ThemedDialogs.cs`、`windows_native/Dialogs.cs`）：
  - `ThemedDialogs.cs` 拆分 `DialogActionGroup(bool rightAligned, params Button[] buttons)`，保留 `DialogActions` 行为不变；新增 `DialogActionBar(params Button[] buttons)`（Panel 手动均分：每个按钮宽度完全一致，余数像素摊入 8px 间距，整行两端贴合内容边缘，避免 TableLayoutPanel 百分比列舍入导致末列偏宽）与 `DialogFooter(Button[] leftButtons, Button[] rightButtons)`（底栏左侧左对齐、右侧右对齐分组）。
  - `OpenMaintenance()`：运行日志统计卡片 `grid.SetColumnSpan(logCard, 2)` 通栏显示；5 个分类清理按钮放入 `DialogActionBar(cleanTmp, cleanShots, cleanHost, cleanLogs, cleanBackups)` 独占一行等宽；结果文本移到清理行下方；底栏使用 `DialogFooter(new Button[] { openDir, auditBtn }, new Button[] { savePolicy, close })`（左侧 打开数据目录 / 远程审计…，右侧 保存保留策略 / 关闭）；弹窗仍为 780×598，按钮文案、锚点（`Btn("远程审计…", (s, e) => OpenAuditLog(dlg))` 等）全部保留。
  - `windows_native/RegressionDialogs.cs`：新增布局断言（统计卡片通栏、5 个清理按钮同容器同行等宽、间距 ≥4、铺满内容宽度左右边距 ≤24、底栏四按钮同一行、左对齐 / 右对齐 / 位于清理行下方）与按钮功能端到端断言（保存保留策略 → 已保存提示；远程审计… → 审计日志弹窗且维护弹窗保持打开（先挂起关闭任务再点击同步 ShowDialog 入口，避免 PerformClick 阻塞）；清理临时文件 → 确认弹窗预览 → 确定清理 → 删除 data\tmp 探针文件并显示「清理完成：临时文件 1 个」）；新增两条 v3.0.51 PASS 行，旧 PASS 行全部保留。
- **Tk**（`app/desktop/controller.py` `open_maintenance`）：
  - 统计卡片最后一项（运行日志）`columnspan=2` 通栏。
  - 5 个分类清理按钮等宽排成一行铺满内容宽度（`_clean_btn_w = (664 - 4 * 8) // 5` = 126，实测文字宽度 + 16 超出时才放宽），间距 8px（`self._maint_clean_buttons`）。
  - 结果标签移到清理行下方；底栏 `clean_row2` 左侧 打开数据目录 / 远程审计…（保留 `PillButton(clean_row2, "远程审计…", command=self.open_audit_dialog` 锚点），右侧 保存保留策略 / 关闭（`side="right"`，关闭最右），记录 `self._maint_footer_left / _maint_footer_right`。
- **Web**（`web/index.html`、`web/styles.css`、`web/app.js`）：
  - 维护弹窗 `.modal.maint-modal` 宽度 740px；统计卡片最后一项由 `renderMaintenance` 加 `maint-wide`（`grid-column: 1 / -1`）通栏。
  - 新增 `.maint-clean-row`（5 列等宽 grid，gap 8px）容纳 5 个清理按钮（按钮 100% 宽、36px 高、圆角 10px，保留主按钮深色样式）。
  - 底栏 `modal-foot`：左侧 打开数据目录 / 远程审计…，中间 `foot-spacer`，右侧 保存保留策略 / 关闭；`#maintResult` 保留在清理行下方；`setMaintBusy` / `.maint-clean` 绑定 / `#btnSavePolicy` 绑定不变。
  - 修复 Esc 关闭顺序：按弹窗叠加顺序从最上层开始（远程审计 → 数据维护 → 模型设置），避免关闭被遮挡的弹窗。

### 2. 客户端开机自启（默认启用）
- 新增 `app/desktop/autostart.py`：
  - 常量：`RUN_SUBKEY = Software\Microsoft\Windows\CurrentVersion\Run`、`VALUE_NAME = "Windows AI助手-客户端"`、`AUTOSTART_ARG = "--autostart"`、`STATE_PATH = DATA_DIR / "agent.json"`。
  - `enabled(state_path=None)`：读取 agent.json 的 `autostart` 字段，缺失 / None / 非法值默认 True（默认启用）。
  - `save_flag(value)`：合并写入 agent.json（保留 code / code_type / mac 等字段）。
  - `command()`：打包版返回 `"<客户端 exe>" --autostart`；源码方式返回 `"<python>" "<desktop_agent.py>" --autostart`。
  - `read_registry / write_registry / delete_registry`：读写 HKCU Run 值；`ITEXE_AUTOSTART_REG_KEY` 可重定向到独立测试子键，`ITEXE_AUTOSTART_DISABLE=1` 用于测试跳过启动同步。
  - `apply(value)`：写入 / 删除启动项并持久化开关（失败回滚不保存，返回提示文案）；`sync_on_startup()`：启动时按开关校正注册表（启用则写入 / 更新启动命令，关闭则清理残留）。
- `app/desktop/agent.py`：
  - `save_saved_code()` 改为读取原 agent.json 合并写入，避免覆盖 `autostart` 等字段。
  - 客户端主窗口底部右侧在「退出」左侧新增 Checkbutton「开机自启」（`self.autostart_var` / `self.autostart_chk`，默认值 `autostart.enabled()`）；切换调用 `_toggle_autostart()` → `autostart.apply(want)`，失败回滚勾选并给出 toast / 日志。
  - `AgentApp.__init__(..., autostart_launch=False)`；`--autostart` 登录自启时：跳过自动 UAC 提权（静默以当前权限运行，窗口内仍可「以管理员身份重启」），启动时调用 `autostart.sync_on_startup()`；`_finish_startup` 在托盘可用时保持窗口隐藏并显示气泡「已开机自启，正在后台等待连接；点击托盘图标打开窗口。」并写运行日志；托盘不可用时正常显示窗口；非自启启动流程不变。
- `app/desktop/about_help.py`：客户端帮助「关闭与退出」新增默认开启开机自启与取消勾选说明。
- `packaging/uninstall.ps1`：卸载时在 `NoRegistry` 分支删除 HKCU Run 的「Windows AI助手-客户端」值。
- `packaging/native.iss`：`#ifndef TestBuild` 下新增 `CurUninstallStepChanged`，卸载时 `RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Windows AI助手-客户端')`。
- 测试隔离：`tests/exe_test.py`、`tests/desktop_test.py`、`tests/webview2_test.py`、`tests/native_regression.py` 启动协助端时设置 `ITEXE_AUTOSTART_DISABLE=1`，避免测试写入真实启动项。

## 测试

- 新增 `tests/v3051_test.py`（27 项）：版本号与文档；`/api/maintenance` 统计 / 保留策略保存回读截断 / 五类清理预览不删除与执行（临时文件 / 旧截图 / 主机信息 / 日志轮转 / 旧备份跳过受保护方案）/ 最新统计 / 打开数据目录 / 远程审计接口；客户端开机自启默认启用、开关持久化与 agent.json 合并写入、启动命令、HKCU Run 测试子键读写 / 启动同步 / 跳过开关（测试后清理子键）、三端布局静态锚点、C# 5 语法 / 禁用词 / 编码。
- `tests/v3042_test.py` ~ `tests/v3050_test.py`：版本同步断言适配 3.0.51 / 1.41，检查数不变。
- `tests/desktop_test.py`：新增 Tk 数据维护弹窗布局断言（通栏统计 / 5 按钮等宽同行 / 底栏左右分组）、各按钮功能（保存保留策略、清理临时文件 / 旧截图 / 主机信息 / 轮转日志 / 旧备份预览确认清理）、客户端「开机自启」复选框默认勾选与开关写入 / 删除测试注册表子键并持久化 agent.json、客户端帮助包含开机自启说明。
- `tests/webview2_test.py`：新增 Web 数据维护弹窗端到端断言（弹窗宽度 740、统计卡片通栏、5 个清理按钮同行等宽铺满、底栏左右分组、保存保留策略持久化、清理临时文件 / 旧截图 / 主机信息 / 轮转超限日志 / 一键清理旧备份均确认清理并删除探针、远程审计入口叠加与 Esc 按远程审计 → 数据维护 → 模型设置顺序关闭）。
- `windows_native/RegressionDialogs.cs`：Verify maintenance 新增布局断言与按钮功能端到端断言（保存保留策略 / 远程审计… / 清理临时文件探针删除）。

## 验收结果

- 最终验收：`build\final_verify_v3051.log` 为 `TOTAL 140 FAILED 0`（140 项检查全部 PASS）
- 构建产物：`dist\Windows AI助手-Setup-3.0.51.exe`（27727669 字节）、`dist\Windows AI助手-v1.41-免安装版.zip`、`dist\Windows AI助手-v1.41-快速启动版.zip`、`dist\原生管理端\`、`dist\WebView2管理端\` 全部重新构建并通过版本同步校验
- 自动化测试：`tests/v3051_test.py` 27 项；`tests/v3042_test.py` ~ `tests/v3050_test.py`（19 / 64 / 48 / 28 / 23 / 15 / 7 / 43 / 24 项）；`tests/desktop_test.py` 256 项（本次环境剪贴板不可用与锁屏截屏跳过 3 项，全量 264 项）；`tests/webview2_test.py` 41 PASS（含 v3.0.51 数据维护布局 / 按钮功能 / 远程审计与 Esc 顺序 3 条）；`ssh_terminal_test.py` 148 项；`exe_test.py` 50 项；`tools_test.py` 143 项；`smoke_test.py` 33 项；`remote_test.py` 64 项；`round2_test.py` 48 项；`optimization_test.py` 全部通过
- 原生回归四模式（dialogs / functional / visual / stress）全部通过：含「PASS 运行数据维护弹窗布局（v3.0.51）」「PASS 运行数据维护按钮功能（v3.0.51）」
- 安装器三场景（default / upgrade / from-native）全部通过，测试用 exe（`管理端回归测试.exe`、`Windows AI助手-Setup-Native-Test.exe`）已清理
- 版本号：`version.json` = native `3.0.51` / app `1.41`
- `dist\data\` 真实数据保持冻结（`agent.json` `4E57CE36D3147CA6` / `agent_audit.log` `CA08B9A5C9C07A9B` / `agent_trust.json` `255B80CB5596338B`），未改写；历史安装包保留。
