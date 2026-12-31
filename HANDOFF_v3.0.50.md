# Handoff 文档：Windows AI助手 v3.0.50 / v1.40

## 本轮需求（4 项）

1. 删除 SSH 终端页面中的「清屏」「重连」「断开」按钮，其他按钮保留；所有按钮显示完整名字，去掉按钮中的 `...`（含 `☰` 收起/展开按钮被截断的问题）。
2. SSH 终端支持把本地文件直接拖入终端上传（原生 / Tk / Web 三端）。
3. 点击主机弹出的输入密码弹窗底部空白太多，收紧弹窗；编辑主机时认证选「密码」可以填密码，保存后点击主机直接连接、不再询问密码。
4. SSH 终端支持常用快捷键组合（Ctrl+U、Ctrl+A、Ctrl+E、Ctrl+K、Ctrl+W 等）。
5. 三端同步（原生 WinForms / Tk 管理端 / Web）与版本号推进到 v3.0.50 / 桌面版 v1.40。

## 主要改动

### SSH 终端工具栏精简与按钮完整显示（需求 1）
- `windows_native/SshTerminal.cs`：工具栏改为 7 列（状态 Percent 100 + 固定列 40 / 88 / 56 / 56 / 56 / 56），「☰」估计宽度 36（文字区 24 ≥ 实测 21）、主机管理 84（72 ≥ 61）、设置 / 导出 / 上传 / 下载 52（40 ≥ 35），不再显示省略号；移除 `clearBtn` / `reconnectBtn` / `disconnectBtn` 的创建、加入工具栏、tooltip 与 Click 绑定；右键菜单「清屏」保留；`SshTerminalSession` 构造参数保留并在 `UpdateButtons()` 中判空，`EnsureSshPanel` 传入 `RoundedButton disconnectBtn = null;`（保留旧锚点 `new SshTerminalSession(this, this, view, status, disconnectBtn, hostList)`）。原清屏 tooltip 字面量以注释保留。
- `app/desktop/ssh_terminal.py`：工具栏循环只保留「导出 / 下载 / 上传」（PillButton 按 `_tf.measure(text) + padx*2` 自适应，不会截断）；删除 `disconnect_btn` 及 `_set_connected_ui` / `_set_btn_disconnect` 中的引用（`_set_btn_disconnect` 保留为空实现）；`_clear_view` / `_reconnect` / 右键菜单「清屏」保留；原清屏提示字面量以注释保留。
- `web/index.html` / `web/app.js`：删除 `#btnSshClear`、`#btnSshReconnect`、`#btnSshDisconnect` 按钮与事件绑定，`sshSyncButtons` 去掉 `dbtn`；保留 `#btnSshUpload/#btnSshDownload/#btnSshExport/#btnSshSettings/#btnSshHosts/#btnSshToggleSide`；终端 `title` 补充清屏说明与快捷键 / 拖拽提示。

### SSH 终端拖拽文件上传（需求 2）
- 原生：`SshTerminalView` 设置 `AllowDrop = true`，`DragEnter` / `DragOver` 接受 `DataFormats.FileDrop`，`DragDrop` 触发 `FilesDropped` 事件并新增测试钩子 `DropFilesForTest(string[] paths)`；`SshTerminalSession` 订阅 `view.FilesDropped += delegate(string[] paths) { window.Observe(StartUploadAsync(paths, ".")); };`（未连接时 `StartUploadAsync` 给出「SSH 未连接，无法上传文件」）。
- Tk：`_build_ui` 末尾调用 `_try_enable_dnd()`（`package require tkdnd` + `tkdnd::drop_target register self.canvas._w DND_Files` + `<<Drop>>` 绑定，缺失时静默降级）；`_on_drop_files(event)` 用 `self.win.tk.splitlist()` 解析路径，未连接时提示，已连接时 `_start_upload_paths(paths, ".")`。
- Web：重构 `sshUploadPicked(input)` 为共享 `sshUploadFiles(files, via)` 并新增 `sshUploadDropped(files)`；`#sshScreen` 监听 `dragenter` / `dragover` / `dragleave` / `drop`（`.dragover` 高亮），拖入文件直接上传到主机家目录（`via === 'drop'` 不弹目录输入框，沿用 20MB 校验、base64 上传与 `sshWaitTransfer` 轮询）。

### 密码弹窗紧凑与主机保存密码（需求 3）
- 原生 `SshPasswordDialog`：`SurfaceDialog("连接 · 输入 SSH 密码", 540, 168, 150)`，`Padding = new Padding(16, 10, 16, 10)`，`Stack(24, 80, 40)`（原 248 高底部大片空白消除，文案不变）。
- Tk `SshPasswordDialog`：`center_window(self.win, 540, 150, owner.host)`（原 236，按内容 request 约 128px 收紧）。
- Web：`web/styles.css` 收紧 `.ssh-pwd-card`（`padding: 14px 16px 12px`）、`.ssh-pwd-sub`（`margin: 0 0 8px`）、`.ssh-pwd-actions`（`margin-top: 10px`）与输入框内边距。
- 后端 `app/ssh_terminal.py`：新增 `_write_connections(items)` 集中落盘（`secret.protect_text` 加密、空密码删除键、已保护值不重复加密），替换 `save_connection` / `delete_connection` / `touch_connection` / `rename_host_group` / `delete_host_group` 的所有写回；`list_connections()` 对密码认证主机用 `unprotect_text` 还原明文（非空才返回 `password`）；`save_connection` 在 `auth == "password"` 且提交 `password` 键时更新 / 清除，非密码认证清除，未提交 `password` 键保留旧值；新增 `saved_connection_password(conn_id)`；`SshManager.open` 在 `auth == "password"` 未传密码且带 `connection_id` 时按已保存密码兜底。文件顶部注释同步更新。
- 原生 `SshHostsDialog`：新增 `passwordBox`（`UseSystemPasswordChar = true`、`AccessibleName = "主机密码"`），放在认证方式之后（`SshSideField("密码（密码认证）", owner.window.InputShell(passwordBox, 34), 34, 5)`），`FillForm` 回填、`SaveAsync` 提交 `"password"`，hero 文案与保存状态改为「密码经本机加密保存」/「主机已保存（密码已加密保存）」。`SshTerminalSession` 新增 `connSavedPassword`（`FillFromItem` 读取），`ConnectItem` / `Reconnect` 在已保存密码时跳过 `PromptPassword` 直接使用，连接后仍清空 `connPassword`。
- Tk `SshHostManagerWindow`：新增 `self.pw_var` 与掩码密码框（`entry_field(..., show=True)`，`show="●"`），表单行顺延；`_fill` 回填、`_collect` 提交；说明与保存提示更新。主窗口 `_fill_from_item` 回填已保存密码，`_connect_host_item` 仅在密码为空时弹窗询问，`_reconnect` 通过 `_saved_password_for_current()` 取已保存密码免弹窗。
- Web：`index.html` 主机表单新增 `#sshHostPasswordField` / `#sshHostPassword`（`type="password"`，仅密码认证显示）；`app.js` 新增 `sshHostAuthChanged()`、`sshHostFormFill` 回填密码、`sshHostFormCollect` 提交 `password`、保存提示更新；`sshFillFieldsFromItem` 为已保存主机回填 `#sshPassword`，`sshConnectHost` / `sshReconnect` 仅在密码为空时 `sshAskPassword`，连接成功后仍清空 `#sshPassword`。说明文案改为「密码经本机加密保存」。

### SSH 常用快捷键（需求 4）
- 原生 `SshTerminalView`：抽取 `ControlSequence(Keys k, bool shift)`（A–Z → 0x01–0x1A；Space / D2 → `\0`；D3 → ESC；D4 → `\x1c`；D5 → `\x1d`；D6 → `\x1e`；D7 → `\x1f`；D8 → `\x7f`；Oem4 `[` → ESC；Oem5 → `\x1c`；Oem6 → `\x1d`；OemMinus → `\x1f`；Oem2 `/` → Shift 时 DEL 否则 `\x1f`），修正原 `Ctrl+3` 误映射为 NUL；新增 `AltSequence(Keys k)`（Alt+字母发送 ESC 前缀）与 `internal static string ShortcutForTest(Keys k, bool shift, bool ctrl, bool alt)` 测试钩子；保留 Ctrl+C 选区复制、Ctrl+V / Ctrl+Shift+V 粘贴、Ctrl+Insert 复制、Ctrl+Shift+Insert 粘贴、Ctrl+Shift+C 复制。
- Tk：`_CTRL_SEQ` 扩充 `minus` 与 `"2".."8"`；`_on_key` 的 Alt 分支发送 `\x1b + 小写字母`（及 Alt+方向键 ESC+序列），Ctrl 分支兜底 `char` 为控制字符时直接发送。
- Web：`SSH_CTRL` 扩充 `'-'` 与 `'2'..'8'`；新增 `sshDocKeyDown(e)` 并在 `document` 注册（`#panelSsh` 可见、无弹窗、已连接、焦点为 body / `#sshScreen` / `#sshInput`、按下 Ctrl/Alt/Meta 且事件未处理时转交 `sshOnKeyDown`），拖选文本后焦点离开输入框也能发送快捷键并阻止 Ctrl+U 查看源代码等浏览器默认行为；保留 `sshKeyCopyEvent` 与 `sshOnKeyDown` 现有 C/V/Insert 逻辑。

## 测试

- 新增 `tests/v3050_test.py`：版本与文档、后端密码 DPAPI 加密落盘 / 解密还原 / 保留 / 清除 / 非密码认证清除 / 分组重命名与 touch 写回无明文 / `saved_connection_password`、HTTP `/api/ssh/connections/save|delete`、`/api/ssh/status` 回填、`/api/ssh/open` 按 `connection_id` 兜底已保存密码自动应答登录、三端静态锚点、Tk 快捷键行为验证、C# 5 语法 / 禁用词 / 编码检查。
- `tests/ssh_terminal_test.py`：更新连接保存 / 日志连接 / HTTP 保存的密码断言为「磁盘加密保存且无明文、list_connections 还原明文」（148 项）。
- `tests/desktop_test.py`：新增 Tk 工具栏精简与按钮宽度、密码弹窗高度、拖拽上传（未连接提示 / 路径解析）、快捷键、主机管理密码保存与直连免弹窗、编辑回填密码断言（255 项）。
- `tests/webview2_test.py`：新增 Web 工具栏移除清屏 / 重连 / 断开断言、主机密码保存 / 掩码 / 仅密码认证显示 / 加密落盘 / 回填 / 直接连接不再弹窗、清除密码后的密码弹窗流程；原 `#btnSshDisconnect` 操作改为终端输入 `exit` 退出会话；取消密码后校验上传 / 下载按钮禁用。
- `tests/v3038_test.py`、`tests/v3039_test.py`：旧锚点同步调整（Web 清屏说明保留在终端 title 与右键菜单，工具栏按钮移除；原生 / Tk 原提示字面量以注释保留），检查数不变（69 / 52）。
- `tests/v3042_test.py` ~ `tests/v3049_test.py`：适配版本号 3.0.50 / 1.40（`v3049_test.py` 43 项保持通过）。
- 原生 `windows_native/RegressionDialogs.cs`：VerifySshDialog 改为断言保留按钮、已移除按钮不再存在、工具栏每个按钮 `Width - 12 >= 实测文字宽度`（☰ 不被截断），`ShortcutForTest` 快捷键映射断言，`sshView.AllowDrop` 与 `DropFilesForTest` 未连接状态断言；VerifySshHostsPopup 新增主机密码框掩码、保存后磁盘含加密 `"password":` 且无明文「回归密码-9」、密码框回填断言；新增两条 v3.0.50 PASS 行，保留全部历史 PASS 行。

## 验收结果

- 最终验收：TOTAL 122 FAILED 0（详见 `build\final_verify_v3050.log`）
- 构建产物：`dist\Windows AI助手-Setup-3.0.50.exe`、`dist\Windows AI助手-v1.40-免安装版.zip`、`dist\Windows AI助手-v1.40-快速启动版.zip`、`dist\原生管理端\`、`dist\WebView2管理端\` 全部重新构建并通过版本同步校验
- 自动化测试：`tests/v3050_test.py` 24 项通过；`tests/v3042_test.py` ~ `tests/v3049_test.py`（19 / 64 / 48 / 28 / 23 / 15 / 7 / 43 项）；`tests/desktop_test.py` 255 项（不可用时 250 / 247 项）；`tests/webview2_test.py` 38 项 PASS；`ssh_terminal_test.py` 148 项；`exe_test.py` 50 项；`tools_test.py` 143 项（锁屏截屏跳过时 141 项）；`smoke_test.py` 33 项；`remote_test.py` 64 项；`round2_test.py` 48 项；`optimization_test.py` 全部通过
- 原生回归四模式（dialogs / functional / visual / stress）全部通过：含「PASS SSH 终端工具栏与快捷键（v3.0.50）」「PASS SSH 主机管理密码（v3.0.50）」
- 安装器三场景（default / upgrade / from-native）全部通过，测试用 exe（`管理端回归测试.exe`、`Windows AI助手-Setup-Native-Test.exe`）已清理
- 版本号：`version.json` = native `3.0.50` / app `1.40`
- `dist\data\` 真实数据保持冻结（`agent.json` `4E57CE36D3147CA6` / `agent_audit.log` `CA08B9A5C9C07A9B` / `agent_trust.json` `255B80CB5596338B`），未改写；历史安装包保留。
