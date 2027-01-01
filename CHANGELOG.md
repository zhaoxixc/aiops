# Windows AI助手 · 更新日志

> 本文件保存原生管理端 v3.0.18 ～ v3.0.58 与 WebView2 管理端 v2.0.2 的完整版本更新记录（桌面版 v1.xx 版本号与原生版本一一对应，见各版本条目）。
> 返回 [README.md](./README.md)。

---

<!-- RELEASE_META:START -->
### v3.0.58 安全与可靠性增补（未变更版本号，原生 v3.0.58 / 桌面版 v1.48）

在 v3.0.58 基础上增补三项安全、可靠性与性能优化（远程传输加密与本地 API 加固、发布元数据单一数据源与数据 schema 迁移 / 备份、操作记录与历史性能优化与 CI 分层），版本号与原安装包保持不变（`dist\data\` 真实数据与历史安装包保持不动）：

- **远程传输加密（v3 协议）**：新增 `app/remote_crypto.py`，以规范化配对码经 HKDF-SHA256 派生加密 / 认证密钥，HMAC-SHA256-CTR 加密请求与响应正文并用 HMAC-SHA256 标签认证信封头与密文（Encrypt-then-MAC）；Python 客户端 / 协助端与 PowerShell 协助脚本同时支持 v3 与 v2，客户端遇到旧版协助端自动回退 v2（`ITEXE_REMOTE_REQUIRE_V3=1` 可禁止回退）并记录 `transport_fallback` 审计；`/api/remote/audit` 返回协议传输标记。
- **本地 API 加固与敏感信息脱敏**：`server.py` 的 JSON / 文本 / 文件 / SSE / 页面响应统一附加 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`、`Cross-Origin-Resource-Policy: same-origin`、`Cross-Origin-Opener-Policy: same-origin` 与 `Permissions-Policy`，HTML 页面始终应用严格 CSP；拒绝 `Sec-Fetch-Site: cross-site`、非法 Host / Origin 与缺少会话凭据的浏览器请求；`secret.redact_text` / `redact_record` / `redact_obj` 覆盖 Bearer、`api_key` / `token` / `password` 键值、URL 查询参数、`X-ITEXE-Token`、`itexe_web_session` 与 `sk-` 密钥，应用于远程审计、协助端审计、操作输出与 HTTP 错误。
- **发布元数据单一数据源与 SHA256 清单**：新增 `release_meta.json`（版本号、安装包名、WebView2 版本与增补说明），`tools/release_meta.py --write / --check` 同步并校验 README、CHANGELOG、`tools/build_native.py` 指南发布说明与 `dist\使用说明.txt`；`tools/release_manifest.py` 生成 `dist\SHA256SUMS.txt` 与 `dist\release_manifest.json`，支持通过 `ITEXE_SIGN_CMD` 调用外部签名命令生成签名。
- **数据 schema 迁移与备份**：新增 `app/data_backup.py`，提供数据目录 ZIP 备份（清单 + 逐文件 SHA256、保留 20 份）、列表与校验还原（还原前自动创建安全备份、阻止路径穿越），新增 `GET /api/data/backups`、`POST /api/data/backup`、`POST /api/data/restore`；`state.ensure_schema()` 升级至 schema v2，迁移前自动备份并记录迁移历史；`save_json` 使用线程唯一临时文件 + fsync + 失败清理；审计日志新增哈希链（`chain_prev` / `chain_hash`）与 `audit.verify_chain()` 完整性校验并在 `/api/remote/audit` 返回 `integrity`。
- **操作记录与历史性能优化**：`state.fixes_revision()` 提供内容修订号，`GET /api/fixes` 返回 `revision` 并支持 `?since=` 条件查询（未变化返回 `unchanged: true`）与 `limit` / `offset` 分页；原生、Web 与 Tk 轮询改用 revision 条件请求；`/api/chat/history` 新增展示投影缓存、`revision`、`?since=` 与 `offset` 分页；`fixes.prune_history` / `clear_history` 清理前将移除的历史记录归档到 `data\archive\fixes_archive.jsonl`；`audit.query_events` 增加筛选结果缓存与哈希链校验缓存；新增 `tests\performance_test.py` 大数据量基准。
- **CI 分层与回归测试**：新增 `.github/workflows/ci.yml` 与 `tools/ci.py`，按静态检查 / 单元与后端 / GUI / 原生 / WebView2 分层执行；新增 `tests\security_test.py`、`tests\data_reliability_test.py`、`tests\performance_test.py`，并保持既有版本与功能回归全部通过。
<!-- RELEASE_META:END -->

### v3.0.58 弹窗自适应布局 / 数据备份增强 / 视觉精细度（第 1、2、13 项，未变更版本号，原生 v3.0.58 / 桌面版 v1.48）

在 v3.0.58 基础上继续落地三项优化（弹窗布局自适应与全量视觉回归、数据备份与还原增强、视觉精细度），版本号与原安装包保持不变（`dist\data\` 真实数据与历史安装包保持不动）：

- **弹窗布局自适应与统一健康断言**：`windows_native/ThemedDialogs.cs` 新增 `RequiredDialogRowHeight(Control, int width)` 按控件内容测量最小行高，`AutoFitDialog(Form)` 在 `SurfaceDialog.Load` 时修正过小的固定行高、在无拉伸行弹窗中自动收紧多余底部空白；`InputShell` 增加 `Layout` 回调，缩放后重新收敛内部控件宽度 / 位置避免横向溢出。`windows_native/RegressionDialogs.cs` 新增 `RequireDialogLayoutHealth(Form, string label)` 并接入 `ClosePopup`：所有通过弹窗回归打开的窗口统一校验可见控件位于父容器与客户区内、按钮高度 ≥ 30、同容器按钮不重叠、底部操作按钮距底边 2–38px；`WaitDialog` 等待窗口 `Opacity >= 0.999`，避免捕获淡入中间帧。
- **全量视觉回归（四主题 × 100/125/150% 缩放 + 175% 走查）**：`VisualScaleProbe` 扩展为 100/125/150/175% 多显示器工作区适配 + 维护弹窗 125/150/175% 真实缩放不越界 / 不重叠截图，并输出四主题（default / night / eye / ink）× 100/125/150% 视觉矩阵 `visual-scale/theme-<theme>-<pct>.png`；`tools/visual_regression.py` 新增动态区域掩码 `parse_mask` / `compare_images(masks=)` / `compare_dirs(masks=)` / CLI `--mask REL=x,y,w,h`（支持像素与百分比），并自动读取基线目录 `tests/visual_baselines/masks.json`；`tests/visual_baselines/` 收录 dialogs 回归全部 66 张稳定截图（含新增状态胶囊 / 空状态插画 / 搜索筛选行后的 data-backups 基线），`masks.json` 屏蔽 data-backups 列表与自动备份状态行的动态时间戳区域；连续两次原生 dialogs 回归 66 张截图逐像素一致。
- **数据备份增强（后端）**：`app/data_backup.py` 新增 `auto_status()`（自动备份开关 / 间隔 / 最近一次 / 下次约剩余小时 / 是否到期）、`preview_restore()`（对比备份清单与当前目录输出将更新 / 将新增 / 保持不变 / 当前多余文件）、`export_backup()`（绝对路径校验 + 临时文件原子复制 + SHA256）、`import_backup()` / `import_uploaded_backup()`（`_verify_zip_backup` 校验清单 / 路径安全 / 逐文件 SHA256，拒绝重复导入与超过 512 MB，落盘 `-import.zip` 并记录 `imported_at` / `imported_from`）、`delete_backup()`；`list_backups()` 返回 `auto` 状态。`server.py` 新增 `POST /api/data/restore/preview`、`POST /api/data/backups/export`、`POST /api/data/backup/import`、`POST /api/data/backup/upload`（Web Base64 上传，上限 20 MB）、`POST /api/data/backups/delete`，并在 `serve_forever` 前启动后台周期维护线程（默认每 300 秒，可由 `ITEXE_MAINTENANCE_TICK_SEC` 调整）调用 `maintenance.run_due_tasks()`；`app/maintenance.py` 抽取幂等的 `run_due_tasks()` 供启动清理与后台线程共用。
- **数据备份增强（三端界面）**：新增 `windows_native/BackupViews.cs`：`DataBackupList` 自绘两行备份行（名称 + 创建时间 / 文件数 / 占用 + 语义标签胶囊「手动 / 自动 / 导入 / 还原前」与「校验失败」失败胶囊、选中品牌条、悬停底色，支持 `Compact` 紧凑行高 44）与 `DataBackupPanel` 空状态插画 + 引导文案；原生 `OpenDataBackups` 重写为搜索框 + 标签 / 状态筛选下拉（全部备份 / 手动备份 / 自动备份 / 导入备份 / 还原前备份 / 校验失败）、差异预览确认窗（列出将更新 / 新增文件及数量并说明当前多余文件不删除）、导出所选 / 导入备份 / 删除所选按钮与二次确认、自动备份状态行（开启 / 关闭 · 间隔 · 下次约 N 小时后）及结果行，布局 `Stack(24, 6, 34, 6, -100, 6, 56, 8, 34, 6, 22, 6, 40, 6, 40)`；Tk `open_data_backups_dialog` 同步新增搜索筛选、自动备份状态行、差异预览确认、导出 / 导入 / 删除与 760×640 排布；Web `#dataBackupModal` 新增自动状态、搜索筛选、导出 / 导入（文件上传）/ 删除按钮，列表项渲染状态胶囊与空状态插画，还原前请求差异预览并在确认框展示。
- **视觉精细度（第 13 项）**：`app/design_tokens.json` foundation 新增 `density`（comfortable：38 / 44 / 12 / 12 / 52；compact：32 / 36 / 8 / 8 / 44），`design_tokens.py` 新增 `DENSITY` / `normalize_density` / `density_metrics`；Web 主题菜单新增「界面密度」舒适 / 紧凑切换（`html[data-density]`、`densityApply`、`itexe_density` 与 `ui-state.prefs.density` 持久化）与紧凑密度样式；Web `toast(msg, ms, kind)` 支持 `data-kind` 成功 / 失败语义色并新增 `toastOk` / `toastErr`；Tk `theme.py` 新增 `UI_DENSITY` / `density_metrics` 与 `show_toast(..., kind="info|success|error")` 语义边框色；原生 `DesignTokens.cs` 新增密度常量，新增 `windows_native/Toast.cs` 统一 `AppToast`（info / success / error 语义色 + `Motion.FadeIn` 淡入并尊重减弱动态效果，底部居中自动关闭），数据备份创建 / 还原 / 删除 / 导出 / 导入成功与失败均弹出语义轻提示；运行数据维护说明条改用 `Theme.SuccessBg` / `Theme.SuccessBorder` / `Theme.TextSecondary` 语义 token（修复黑夜主题下硬编码浅绿底导致文字对比度不足，四主题矩阵基线同步更新）。
- **测试**：`tests/data_reliability_test.py` 新增 `test_data_backup_enhancements` 与差异预览 / 导出 / 导入 / 上传 / 删除 / 自动备份状态 / `run_due_tasks` 的 HTTP 端点断言（79 项通过）；`tests/v3058_optimize_test.py` 更新为 72 项通过（浮层 / 掩码 / 全量 66 张基线 / 四主题矩阵 / 175% 缩放 / 第 13 项锚点）；`tests/design_system_test.py` 修复 Web 滚动跟随 rAF 偶发等待（38 项通过）；原生 dialogs 回归 66 张截图连续两次一致，`tools/visual_regression.py compare` 66 张全部通过。
- **GitHub Actions CI 修复**：`app/util.py` 的 `file_signature` 增加文件内容采样摘要（首 / 中 / 尾内容 + inode），修复 Windows 文件时间戳同刻度内同尺寸快速改写导致审计校验 / 数据缓存误命中（`tests/data_reliability_test.py` 新增回归断言，79 项通过）；`tests/optimization_test.py` 构造 Tk 窗口前放宽 `maxsize` 并按布局阈值动态选择宽 / 窄窗口宽度，适配 1024×768 GitHub Windows Runner；`.github/workflows/ci.yml` 的 native job 安装 `pillow` / `playwright` / `pyinstaller`，`tools/build_native.py --host-only` 在干净检出缺少 `build/python-runtime` 时用当前 Python 生成可运行测试后端，`tools/ci.py` 在缺少客户端 exe 时用 PyInstaller 构建客户端，确保 `tools/make_icon.py` 图标生成与原生 dialogs / functional 回归在 GitHub 干净检出可运行；视觉回归探针使用 `DialogForm` 在 1024×768 小屏 Runner 上放开最大跟踪尺寸并在缩放后补回目标客户区，避免 150% / 175% 缩放被 Windows 夹小导致布局健康断言误报；小屏 Runner 右栏自动收起时回归先归一化展开再验证按钮高亮切换；`windows_native/NotesRich.cs` 在 RichTextBox 省略 `\ansicpg` 头时按 CP936（GBK）解码 `\'xx` 字节（严格校验失败再退回系统默认代码页），修复英文系统 Runner 上笔记保存中文乱码；原生 dialogs 测试宿主在 1024×768 小屏 Runner 上放开窗口最大跟踪尺寸并按 1400×860 标准桌面窗口运行，VisualScaleProbe 跳过测试宿主超大窗口越界断言；`tests/design_system_test.py` 的 Web 滚动跟随测试改为轮询等待 rAF 贴底。
- **设备卡片信息显示优化（三端同步）**：左侧远程设备卡片不再显示「分组：」前缀，直接显示分组名；原生卡片第三行改为按「分组名 · 传输加密状态 · MAC」顺序紧凑排版并按卡片可用宽度自适应（优先保证「加密 v4 / 加密 v3 / 未加密 v2」与 MAC 完整显示，分组名过长时省略并悬停显示完整信息）；Tk 分组徽标与 Web `.device-group-tag` 同步直接显示分组名（原 `title` 提示保留「分组：」完整名称）。

### v3.0.58 数据备份与还原弹窗布局修复（未变更版本号，原生 v3.0.58 / 桌面版 v1.48）

- 修复原生管理端「数据备份与还原」弹窗底部「刷新 / 立即备份 / 还原所选 / 关闭」按钮显示不全（被裁切）的问题：弹窗 Stack 行高与控件错位（列表 62、说明 -100、结果 40、按钮 22，且末尾多出 40px 空行），导致大块空白出现在说明区域、底部按钮被压缩在 22px 行内裁切。改为 `Stack(24, 6, -100, 6, 40, 8, 34, 6, 22, 6, 40)`：备份列表区域随窗口拉伸，说明 40、自动备份行 34、结果 22、底部操作按钮 40（按钮高 36 完整显示，底部留白 16px）。
- `windows_native/RegressionDialogs.cs` 新增「数据备份与还原弹窗（v3.0.58）」端到端断言：从运行数据维护点击「数据备份…」打开弹窗，校验备份列表 / 启用自动备份 / 自动备份间隔输入 / 保存自动备份设置 / 刷新 / 立即备份 / 还原所选 / 关闭按钮，校验底部按钮高度、不越界、父容器不裁切、同一行、底部留白 ≤ 24 与列表区域拉伸，并输出 `data-backups.png`；`tests/visual_baselines/` 新增 `data-backups.png` 基线（共 6 张），`tests/v3058_optimize_test.py` 同步更新为 63 项检查。
- 已重建 `dist\原生管理端\Windows AI助手-管理端.exe` 与 `dist\Windows AI助手-Setup-3.0.58.exe`（28,944,270 字节），刷新 `dist\SHA256SUMS.txt`、`dist\release_manifest.json`；版本号保持原生 v3.0.58 / 桌面版 v1.48。

### v3.0.58 优化推进增补（第 1、3、4、5、7 项，未变更版本号，原生 v3.0.58 / 桌面版 v1.48）

在 v3.0.58 基础上继续推进五项优化（远程传输升级 Windows CNG AES-256-GCM、数据备份 / 还原三端界面与自动备份、审计 HMAC 链与锚点导出、操作记录 / 按主机历史 / 审计日志迁移 SQLite、笔记草稿 / 全局搜索 / 托盘通知 / 缩放与多显示器视觉回归），版本号与原安装包保持不变（`dist\data\` 真实数据与历史安装包保持不动）：

- **远程传输 AES-256-GCM（v4 协议）**：`app/remote_crypto.py` 改用 Windows CNG / BCrypt AES-256-GCM（不可用时回退纯 Python 实现，`ITEXE_AES_GCM_PURE=1` 强制纯 Python），由规范化配对码经 HKDF-SHA256 派生密钥；v4 信封（`v` / `id` / `ts` / `nonce` / `client_id` / `iv` / `box` / `tag`）加密并认证请求与响应，`open_request` / `open_response` 按协议版本分派；客户端按 v4 → v3 → v2 协商并缓存对方版本，`allow_legacy_v2` 设置项（`config.json → remote.allow_legacy_v2` 或 `ITEXE_REMOTE_REQUIRE_V3=1`）控制是否允许回退 v2，回退记录 `transport_fallback`；PowerShell 协助脚本同步支持 v4；三端设备卡片 / 审计弹窗显示加密状态与「允许回退 v2」开关。
- **数据备份 / 还原三端界面与自动定期执行**：原生、Tk、Web 数据维护弹窗新增「数据备份…」入口，提供备份列表、立即备份、校验还原确认、自动备份开关与间隔；维护占用统计增加数据备份份数 / 占用，`/api/maintenance` 返回 `data_backups`；`/api/maintenance/policy` 保存 `data_backup_enabled` / `data_backup_interval_hours` / `audit_anchor_interval_hours`，后台按策略自动定期执行数据备份与审计锚点导出；还原前自动创建安全备份并在还原后重建 SQLite 索引。
- **审计 HMAC 链与锚点导出**：`app/audit.py` 改为 HMAC-SHA256 哈希链（`chain_alg = hmac-sha256-v2`），密钥保存于 `data/remote_audit_chain_key.dat`（DPAPI 保护）；兼容旧 SHA-256 链，密钥不可用时计 `unverified`；`verify_chain()` 返回 `unverified` / `hmac_checked` / `key_fp` / `anchors`；新增 `data/audit_anchors/anchor-*.json` 锚点导出与保留（200 份）、`POST /api/remote/audit/anchor` 与 `GET /api/remote/security`；`remote_audit_chain.json` 纳入数据备份与还原校验。
- **SQLite 本地存储 / 索引**：新增 `app/storage.py` 管理 `data/itexe.db`（meta / fixes / history / audit_files / audit_events）；JSON 文件（`fixes.json` / `history.json` / `device_history/*.json`）与审计 JSONL 继续作为权威镜像，SQLite 通过文件签名检测外部改动并自动重建索引；数据 schema 升级至 v3（`_migrate_v2_to_v3` → `storage.migrate_to_sqlite()`），数据还原后调用 `storage.rebuild_from_files()`；操作记录、按主机历史与审计日志查询走 SQLite 索引。
- **笔记草稿恢复、全局搜索（Ctrl+K）与托盘通知**：三端笔记自动保存草稿到 `data/notes/.meta/drafts/`，重新打开含未保存草稿的笔记时提示恢复 / 丢弃，保存、重命名、删除笔记或目录同步清理 / 迁移草稿（`GET/POST /api/notes/draft`、`POST /api/notes/draft/discard`）；新增 `app/search.py` 与 `GET /api/search?q=&limit=` 聚合笔记 / 设备 / 操作记录 / 常用工具（多词 AND），三端支持 Ctrl+K 打开全局搜索 / 命令面板并回车跳转；原生与 Tk 在修改方案执行完成 / 失败、一键还原完成 / 失败时弹出系统托盘通知，窗口收纳到托盘或最小化时仍轮询方案状态。
- **125% / 150% 缩放与多显示器视觉回归**：原生 `windows_native/ThemedDialogs.cs` 新增 `FitDialogBounds`，`SurfaceDialog` 改为按 `Screen.FromControl` 所在显示器工作区居中并夹紧窗口；`RegressionDialogs.cs` 新增 `VisualScaleProbe`，模拟主屏 / 左侧副屏 / 小屏 × 100% / 125% / 150% 工作区适配并真实缩放维护弹窗校验控件不越界、按钮不重叠，输出 `visual-scale/maintenance-125.png` / `maintenance-150.png`；新增 `tools/visual_regression.py`（Pillow 截图比对、差异图输出、`compare` / `update` 子命令）与 `tests/visual_baselines/` 基线（`maintenance.png` / `audit.png` / `settings.png` 与两张缩放截图）。
- **测试**：新增 `tests/v3058_optimize_test.py`（全局搜索、笔记草稿、HTTP 接口、三端静态锚点、视觉回归工具合成图用例与基线校验、版本 / C# 5 / 编码检查）；更新 `tests/security_test.py`、`tests/data_reliability_test.py`、`tests/v3051_test.py`、`tests/desktop_test.py` 适配 v4 传输、备份 / 审计 / 数据维护入口与视觉基线。

### v3.0.58 体验修复增补（未变更版本号，原生 v3.0.58 / 桌面版 v1.48）

在 v3.0.58 基础上继续修复用户反馈的四项界面与客户端体验问题，三端（原生 / WebView2 / Tk）同步，版本号与原安装包保持不变（`dist\data\` 真实数据与历史安装包保持不动）：

- **黑夜主题名称统一**：将主题名「黑夜主机」统一更正为「黑夜主题」，同步更新原生 / Web / Tk 主题菜单、按钮文案、`THEME_LABELS` / `THEME_NAMES`、README、CHANGELOG 与相关回归测试。
- **黑夜主题右侧详情可读性修复（原生）**：修复原生管理端右侧「修改方案详情」RichTextBox 初始只设置白底、未设置主题前景色导致黑夜主题下黑字暗底不可读的问题；`fixDetail` 初始化与 `RenderFixDetail()` 每次统一使用当前主题 token（`Theme.Surface1` 背景 / `Theme.TextPrimary` 前景），「完整方案」弹窗正文同步使用主题 token，主题切换时由 `Recolor` 同步映射并在四主题切换回归中校验。
- **右侧操作记录筛选栏修复（原生）**：搜索框改为圆角输入壳（`InputShell`），状态下拉改为圆角自绘 `RoundedDropDown`（搜索框占 64% / 状态下拉占 36%，单行提示文字垂直居中并省略溢出），解决搜索框文字显示不全与缺少搜索框样式的问题；操作记录筛选无匹配记录时保留搜索框、状态下拉与列表空态提示「没有符合条件的操作记录」，不再由 `EmptyFixView` 整块覆盖筛选行（待确认空状态仍显示空态覆盖层）。
- **客户端设置菜单（Tk 客户端）**：将「信任管理」与「开机自启」从主界面底部迁入客户端设置菜单，双击右上角「管理员 / 标准用户」身份徽标打开；菜单展示已信任管理端数量（点击打开信任管理弹窗）与开机自启当前状态（点击切换并写入 HKCU Run 及 `agent.json`），底部移除原「信任管理」按钮与「开机自启」复选框，保持开机自启默认启用；同步更新界面安全提示与客户端使用帮助。
- **测试**：`tests\desktop_test.py` 新增双击徽标打开设置菜单、菜单切换开机自启与信任管理入口行为断言，并更新帮助文案断言；`tests\v3051_test.py` 更新客户端开机自启静态锚点；`tests\v3044_test.py` / `tests\webview2_test.py` 同步主题名断言；`windows_native\RegressionDialogs.cs` 新增黑夜主题右侧详情 / 完整方案弹窗前景与背景 token 校验、筛选栏圆角样式与无匹配保留筛选行行为断言。

### v3.0.58 功能增补（未变更版本号，原生 v3.0.58 / 桌面版 v1.48）

在 v3.0.58 基础上增补五项功能，版本号与原安装包保持不变（`dist\data\` 真实数据与历史安装包保持不动）：

- **SSH 终端上传下载进度显示与断点续传（三端同步）**：上传 / 下载实时显示百分比、已传 / 总量、速度、剩余时间、文件序号与当前文件；失败或取消后保留任务与暂存 / 临时目录，Web 提供「续传」按钮、Tk 与原生在终端右键菜单选择「续传上次传输」；上传自动跳过已完成文件，下载在新临时目录重新拉取；新增 `POST /api/ssh/transfer/resume` 与 `SshTransfer.resume()`；
- **报告导出新增「诊断摘要」首页并支持 HTML / PDF（三端同步）**：报告头后插入诊断摘要（设备信息、主要问题、处理结果、证据索引、时间轴）再以分页标记进入正文；`/api/report?format=md|html|pdf` 与 `/api/report/filename?format=` 支持三种格式，PDF 由本机 Edge / Chrome 无头模式生成；三端导出入口均可选择格式；
- **AI 回答内联操作与工具证据卡片（三端同步）**：新增 `app/answer_actions.py`，`tool_start` / `tool_end` / `final` SSE 事件扩展 `command` / `path` / `evidence` / `actions`；回答下方渲染打开路径、查看原图、复制命令、重新检测、创建快捷工具等按钮，工具结果渲染「证据卡片」；新增 `POST /api/open-path`；
- **对话区明确区分用户消息、助手回答、工具步骤、证据卡片、截图与方案卡片（三端同步）**：各类型以独立标签与样式分区呈现；
- **体检模块可收起为摘要列表并生成「体检摘要卡」（三端同步）**：左侧体检列表可一键收起 / 展开并持久化 `check_collapsed`，模块显示最近一次健康度与问题数；新增 `checks.check_summary_card` / `checks.summarize_checks`、`GET /api/checks/summary`、`/api/desktop/init` 的 `check_summary` 与 `POST /api/checks/{id}/run` 的 `summary_card`，体检完成后以摘要卡展示评分、问题计数与关键发现，完整发现与实测证据默认折叠；
- **测试**：新增 `tests/features5_test.py`（SSH 进度解析与上传 / 下载 / 取消续传、报告摘要首页与 HTML / PDF 接口、`answer_actions` 与 `/api/open-path`、`/api/checks/summary` 与 `summary_card`、三端静态锚点、C# 5 语法约束与编码检查）。
### v3.0.58 设计规范增补（未变更版本号，原生 v3.0.58 / 桌面版 v1.48）

在 v3.0.58 基础上落地统一设计规范（Design Tokens、排版密度、组件统一、动效与减弱动态效果、流式布局稳定与统一滚动跟随），三端（原生 / WebView2 / Tk）同步，版本号与原安装包保持不变：

- **统一 Design Tokens（唯一数据源）**：新增 `app/design_tokens.json`（foundation：圆角 4/6/8/10/12/16、间距 4~32、字号 11~28、行高 1.35/1.55/1.65、阅读宽度 920/760/640、动效 150/180/200ms、图标线宽 1.75、焦点环 2px；default / night / eye / ink 四套主题 60 个语义色与阴影）与 `app/design_tokens.py`（加载、对比度校验、Windows 减弱动态效果检测 `SPI_GETCLIENTAREAANIMATION` 与 `ITEXE_REDUCE_MOTION` 覆盖）。Web 新增 `--color-*` / `--radius-*` / `--text-*` / `--motion-*` 等 CSS 变量；Tk `THEMES` 追加 `ui_*` 语义键；原生新增 `windows_native/DesignTokens.cs` 与 `Theme` 的 `SurfaceCanvas` / `Brand` / `Danger` / `Focus` 等 token 属性；旧调色板键与旧 CSS 变量全部保留兼容。
- **四套主题层级与对比度**：逐项检查层级、边框、禁用态、焦点态可读性；墨水主题保留克制的彩色语义 accent（焦点/信息蓝 `#1f4e79`、危险红 `#992b2b`、警告琥珀 `#7a5200`、成功绿 `#1f5d3a`），避免全靠灰阶导致层次丢失；对比度自动校验 80 项全部通过（正文 ≥ 4.5:1、关键文字 ≥ 7:1、状态/禁用 ≥ 4.5:1、焦点/强边框 ≥ 3:1），主题切换纳入截图对比回归。
- **排版密度**：正文 13.5px / 行高 1.55；`.md` 最大宽度 920px、段落 760px；代码、命令与日志统一等宽字体（Cascadia Mono / Consolas）；用留白与 surface 1/2 分组，减少粗边框和分隔线。
- **组件统一**：输入框、按钮、下拉、卡片、徽标、表格、弹窗、滚动条统一圆角（控件 8px / 卡片 12px / 弹窗 16px / 胶囊 999px）与悬停 / 焦点 / 禁用态；主操作品牌绿、次要操作 ghost、破坏性克制红；状态徽标（在线 / 离线 / AI执行中 / 待确认 / 高风险）统一为纯文字胶囊（不再绘制文字前置圆点，保留颜色 + 文字双编码），Web 统一 12px 字号 / 1.35 行高 / 1px 9px 留白（胶囊约 20px），Tk / 原生同步收紧徽标字号与内边距比例；Web 动态彩色 emoji 替换为内联 SVG 线性图标（1.75px 线宽），Tk `PillButton` 保留旧 `_text` emoji 锚点在绘制时改绘矢量线性图标，原生 `CardList` 徽标改为令牌化胶囊并保存语义角色（绘制时解析当前主题 token，切换主题无需刷新即可变色），SSH「已连接」徽标同步改用成功 token；`ScrollFrame` 改用 `ThinScrollBar` 细条圆角滚动条并固定保留 10px 稳定槽位（与 Web `scrollbar-gutter: stable` 一致，内容不足一屏时不绘制滑块，避免自动隐藏滚动条造成的布局振荡）。
- **动效与减弱动态效果**：主题切换、页签切换、弹层出现统一 150~200ms 缓动（Web 主题切换采用 180ms 遮罩淡出，页签 `ds-tab-enter`，弹窗 / 菜单 `dsModalIn` / `dsPopIn`；Tk `fade_in_window`；原生 `Motion.FadeIn`）；尊重系统「减弱动态效果」（CSS `prefers-reduced-motion`、Tk / 原生 `SPI_GETCLIENTAREAANIMATION` 与 `ITEXE_REDUCE_MOTION` 覆盖），开启时立即显示且禁用平滑滚动。
- **流式布局稳定与统一滚动跟随**：Web 新增统一 `bindScrollFollow` / `scrollFollowStick` / `scrollAtBottom` 控制器，SSH 终端屏幕、SSH AI 日志、思考过程、命令日志等页面共用（只在位于底部时自动跟随，用户上滚 / 拖动滚动条后暂停并保持阅读位置，回到底部恢复；`scrollbar-gutter: stable` + `overflow-anchor: none` 防止流式输出抖动）；Tk `ScrollFrame` 与原生 `Feed` 保持 v3.0.52 的底部跟随语义。
- **测试**：新增 `tests/design_system_test.py`（JSON 校验与对比度自动回归、三端 token 一致性、C# 探针编译运行、Tk 行为探针、Playwright 四主题截图对比与真实计算样式、减弱动态效果、统一滚动跟随 helper 行为、源码 emoji / 禁用字符 / 编码 / C# 5 检查）；`tests/v3042_test.py` ~ `v3058_test.py`、`tests/desktop_test.py`、`tests/ssh_terminal_test.py`、`tests/webview2_test.py`、`tests/features5_test.py` 全部回归通过；已重新生成 `dist\Windows AI助手-Setup-3.0.58.exe`、`dist\Windows AI助手-v1.48-免安装版.zip`、`dist\Windows AI助手-v1.48-快速启动版.zip` 以及桌面版单文件 exe（管理端 / 客户端，均已内置 `app/design_tokens.json`），`tests\exe_test.py` 与 `tests\native_regression.py dialogs / functional` 通过；`dist\data\` 真实数据与历史安装包保持不动。

### v3.0.58 原生管理端安装版（WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.58.exe` 为最新原生管理端安装包，沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记与 `data\quick_tools.json` 常用工具；桌面版同步发布 `dist\Windows AI助手-v1.48-免安装版.zip` 与 `dist\Windows AI助手-v1.48-快速启动版.zip`。v3.0.57 安装包、v1.47 zip 等历史产物全部保留。本版本从根因修复主题切换后 AI 诊断与 SSH 终端 AI 执行输出局部颜色错乱问题（桌面版同步版本号 v1.48）：

- **主题切换后会话颜色错乱根因修复（原生）**：修复在默认 / 黑夜主题 / 护眼 / 墨水主题间切换后，AI 诊断会话与 SSH 终端 AI 执行输出中行内代码、用户气泡、高亮与语义色区域显示异常（默认行内代码底板偏绿 / 棕、黑夜亮绿底暗字、护眼棕底、墨水黑底黑字）的问题。根因：① RichEdit 加载 RTF 后按首次用色顺序重排并去重 `\colortbl`，v3.0.57 用固定 24 色顺序的新主题颜色表整体覆盖，导致正文 `\cfN` / `\highlightN` 索引错位；切换主机时按当前主题重新生成 RTF 所以暂时正常，再切主题又异常。② WinForms `RichTextBox.ForeColor` 赋值会把整篇文本重设为单一颜色，主题切换时通用 `Recolor` 在刷新 RTF 前改 `ForeColor`，破坏行内代码 / 标题 / 错误提示等语义色。现四套主题 24 个语义色槽去重保证映射唯一；`Rtf.ReplaceThemeColors(rtf, oldTheme, newTheme)` 逐项解析现有 `\colortbl` 并按旧主题槽位 → 新主题槽位映射颜色值（保持条目顺序与正文引用不变，并同步映射控件默认前景色条目）；`ChatFeed` 记录内容实际主题 `contentTheme`，`RefreshThemeRtf(backColor, foreColor)` 先读取旧 RTF 再更新底色 / 前景色并回写映射后的 RTF，`Recolor` 对 `ChatFeed` 走专用路径。
- **测试**：新增 `tests\v3058_test.py`（四套主题 24 色唯一性、`ReplaceThemeColors` / `ChatFeed.contentTheme` / `RefreshThemeRtf` / `Recolor` 专用路径 / `RegressionDialogs` 探针静态锚点、RichEdit 重排去重与 `ForeColor` 单色化根因探针、四套主题两轮切换颜色行为探针、文档与版本校验、C# 5 语法 / 禁用词 / 编码检查）；`tests\v3042_test.py` ~ `v3057_test.py` 适配版本号 3.0.58 / 1.48 与主题适配锚点；`windows_native\RegressionDialogs.cs` 新增真实 `ChatFeed` 连续切换四套主题两轮的行内代码 / 用户气泡颜色回归。
- **打包**：已重新生成 `dist\Windows AI助手-Setup-3.0.58.exe`、`dist\Windows AI助手-v1.48-免安装版.zip`、`dist\Windows AI助手-v1.48-快速启动版.zip` 以及桌面版单文件 exe（管理端 / 客户端版本资源 1.48）；完整回归、原生回归四模式与安装器迁移 / 升级 / 正式包验证全部通过；历史 v3.0.57 安装包与 v1.47 zip 保留。
- 版本号同步更新为原生 `v3.0.58`、桌面版 `v1.48`；`dist\data\` 真实数据与历史安装包（含 v3.0.57 安装包、v1.47 zip）保持不动。

### v3.0.57 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.57.exe` 为 v3.0.57 原生管理端历史安装包（保留备查，最新版为 v3.0.58），沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记与 `data\quick_tools.json` 常用工具；桌面版同步发布 `dist\Windows AI助手-v1.47-免安装版.zip` 与 `dist\Windows AI助手-v1.47-快速启动版.zip`。v3.0.56 安装包、v1.46 zip 等历史产物全部保留。本版本完成四套主题会话文字对比度适配、开发者信息版本号与 SSH 终端体验优化（桌面版同步版本号 v1.47）：

- **四套主题会话文字对比度适配（三端同步）**：修复切换黑夜 / 护眼 / 墨水主题后会话中用户气泡、待确认方案卡片、Markdown 正文 / 行内代码 / 代码块 / 引用 / 表格表头、工具步骤标签、过程说明、附件与文档标签等出现浅底浅字或硬编码浅底导致文字看不清的问题。Web 在 `:root` 与黑夜 / 护眼 / 墨水主题补充 `--bubble-bg` / `--code-bg` / `--pre-bg` / `--quote-bg` / `--table-head-bg` / `--md-text` 等语义变量，并在非默认主题统一覆盖用户气泡、步骤标签、待确认方案卡片与 Markdown 区域；Tk `theme.py` 新增用户气泡、工具标签、待确认方案、代码块、过程说明、AI 结果区、表格等语义色并映射旧硬编码色，聊天区 / Markdown / SSH AI 区域统一改走 `C[...]`；原生 `Feed.cs` 按当前主题动态生成会话 RTF 颜色表（默认主题 24 色与历史完全一致），切换主题时 `ChatFeed.RefreshThemeRtf()` 仅替换已有会话的 `\colortbl` 并保留内容、格式与叠加卡片，`TableCard.cs` 的表格 / 代码卡片颜色同步改为跟随 `Theme.*`。
- **开发者信息弹窗显示版本号（三端同步）**：双击 AI 图标（Web 品牌图标 / Tk 与原生欢迎页绿底 AI 图标）弹出的「开发者信息」在「开发者」「联系方式」之外新增「版本信息」行，桌面版显示 `v1.47`、原生显示 `v3.0.57`；Web 从状态 / `/api/meta` 获取版本并同步填充。
- **SSH 左侧主机仅连接时显示「已连接」（三端同步）**：SSH 终端左侧主机卡片在会话存活时显示「已连接」徽标（Web 与原生为主页面同款圆角徽标，Tk 使用绿色加粗文字），未连接时不显示任何状态；会话结束 / 断开 / 删除主机时同步清除。
- **SSH 终端与 AI 执行窗口支持上下拖动调整大小（三端同步）**：SSH 终端与下方 AI 执行结果面板之间新增可上下拖动分隔条（居中胶囊抓手），向上拖动放大 AI 结果区、向下拖动缩小并限制最小高度，双击恢复默认高度；Web 高度记忆到 `localStorage`（`itexe_ssh_ai_height`），原生记忆到 `ui_state.json` 的 `ssh_ai_height`。
- **测试**：新增 `tests\v3057_test.py`（四套主题语义色与对比度探针、开发者信息版本号、SSH 主机连接徽标与未连接无状态、AI 窗口上下拖动与持久化、Web / Tk / 原生三端静态锚点、Tk 行为探针、Web 真实页面 Playwright 探针、文档与版本校验、C# 5 语法 / 禁用词 / 编码检查）；`tests\v3042_test.py` ~ `v3056_test.py` 适配版本号 3.0.57 / 1.47；`windows_native\RegressionDialogs.cs` 新增主题 RTF 颜色表切换 / 开发者信息版本行 / SSH 主机连接徽标 / AI 窗口拖动分隔条回归。
- **打包**：已重新生成 `dist\Windows AI助手-Setup-3.0.57.exe`、`dist\Windows AI助手-v1.47-免安装版.zip`、`dist\Windows AI助手-v1.47-快速启动版.zip` 以及桌面版单文件 exe（管理端 / 客户端版本资源 1.47）；完整回归、原生回归四模式与安装器迁移 / 升级 / 正式包验证全部通过；历史 v3.0.56 安装包与 v1.46 zip 保留。
- 版本号同步更新为原生 `v3.0.57`、桌面版 `v1.47`；`dist\data\` 真实数据与历史安装包（含 v3.0.56 安装包、v1.46 zip）保持不动。

### v3.0.56 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.56.exe` 为 v3.0.56 原生管理端历史安装包（保留备查，最新版为 v3.0.57），沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记与 `data\quick_tools.json` 常用工具；桌面版同步发布 `dist\Windows AI助手-v1.46-免安装版.zip` 与 `dist\Windows AI助手-v1.46-快速启动版.zip`。v3.0.55 安装包、v1.45 zip 等历史产物全部保留。本版本修复远程 AI 诊断生成的待确认方案命中高危命令黑名单（如 `reg delete` 清理卡巴斯基残留安装记录）时「批准并执行」按钮置灰无法点击的问题（桌面版同步版本号 v1.46）：

- **高危方案不再永久禁用，改为二次确认后批准（三端同步）**：待确认方案的「批准并执行」按钮不再因 `lint_violations` 置灰；卡片与详情改为显示「高风险操作提醒（继续批准需二次确认）」及命中规则。点击批准时，Web / Tk / 原生均先弹出包含命中规则（远程方案同时说明目标设备与对方客户端在线要求）的高风险二次确认，确认后以 `force=true` 调用 `POST /api/fixes/<id>/approve`；后端 `fixes.approve_fix(fix_id, force=False)` 在未带 `force` 时返回 400 + `requires_confirm` + `risk` 且不启动执行，带 `force=true` 后才批准并在记录中写入 `lint_override` / `lint_override_at`。
- **测试**：新增 `tests\v3056_test.py`（后端二次确认 / force 执行 / lint_override、Web / Tk / 原生三端锚点、Tk `approve_fix` 行为探针、Web 真实页面 Playwright 探针、文档与版本校验、C# 5 语法 / 禁用词 / 编码检查）；`tests\v3042_test.py` ~ `v3055_test.py` 适配版本号 3.0.56 / 1.46；`windows_native\RegressionDialogs.cs` 新增真实原生窗口高风险方案按钮可点击 + 二次确认后 `force=true` 执行回归。
- **打包**：已重新生成 `dist\Windows AI助手-Setup-3.0.56.exe`、`dist\Windows AI助手-v1.46-免安装版.zip`、`dist\Windows AI助手-v1.46-快速启动版.zip` 以及桌面版单文件 exe（管理端 / 客户端版本资源 1.46）；完整回归、原生回归四模式与安装器迁移 / 升级 / 正式包验证全部通过；历史 v3.0.55 安装包与 v1.45 zip 保留。
- 版本号同步更新为原生 `v3.0.56`、桌面版 `v1.46`；`dist\data\` 真实数据与历史安装包（含 v3.0.55 安装包、v1.45 zip）保持不动。

### v3.0.55 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.55.exe` 为 v3.0.55 原生管理端历史安装包（保留备查，最新版为 v3.0.56），沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记与 `data\quick_tools.json` 常用工具；桌面版同步发布 `dist\Windows AI助手-v1.45-免安装版.zip` 与 `dist\Windows AI助手-v1.45-快速启动版.zip`。v3.0.54 安装包、v1.44 zip 等历史产物全部保留。本版本完成 SSH 终端多主机会话保持、去底部提示、AI 输出样式与「当前会话」导出文件名优化（桌面版同步版本号 v1.45）：

- **SSH 终端每台主机独立会话（三端同步）**：点击左侧主机只切换视图，不调用 `/api/ssh/close` 关闭旧会话；每台主机独立保存 SSH 会话、终端画面与回滚历史、AI 执行状态与输出，切回时恢复；仅应用退出、删除主机或显式断开时关闭对应会话；后端 `/api/ssh/ai` 互斥改为按 SSH 会话（`_SSH_AI_BY_SESSION`），不同主机可并发执行 AI，同一会话并发仍返回 409 `ssh_ai_busy`。
- **去除 SSH 底部提示（三端同步）**：Web 移除 `.ssh-side-tip`，原生 / Tk 移除底部整行「提示：点击左侧主机直接连接…」，并同步移除原生 / Tk 左侧「右键空白处：添加主机 / 新建分组」提示。
- **SSH AI 执行输出样式参考 AI 诊断（三端同步）**：用户任务改为右对齐浅绿气泡，新增助手头部（Windows AI助手 · 模型），去掉「AI 回答：」标签，保留可折叠思考、过程说明、步骤标签 + 命令/输出代码块、最终 Markdown 回答与停止/错误提示。
- **「当前会话」导出文件名改为 `AI诊断_主机名_IP地址_年月日时分秒.md`**：仅 `scope=session` 生效（`scope=current` / `scope=all` 保持 `排障报告_当前设备_…` / `排障报告_…` 原名）；本机取主机名 + 本机出网 IP（`/api/status` 新增 `local_ip`），远程取设备 `hostname` / 名称 + `host`；后端新增 `GET /api/report/filename?scope=session&device_id=`，下载响应 `Content-Disposition` 与 `X-Export-Filename` 同步，Web / Tk / 原生 / WebView2 宿主均使用新文件名。
- **测试**：新增 `tests\v3055_test.py`（SSH 多主机会话保持与切换、去除底部/左侧提示、AI 输出样式三端锚点、会话导出文件名 / 本机出网 IP / HTTP 接口 / 宿主透传、后端按会话 AI 互斥、文档与版本校验、C# 5 语法 / 禁用词 / 编码检查）；`tests\v3042_test.py` ~ `v3054_test.py` 适配版本号 3.0.55 / 1.45；`tests\ssh_terminal_test.py`、`tests\desktop_test.py`、`tests\webview2_test.py` 与 `windows_native\RegressionDialogs.cs` 适配新样式与去除提示断言并新增多主机切换回归；其余回归、`tests\exe_test.py`、原生回归四模式与安装器迁移 / 升级场景全部通过。
- **打包**：已重新生成 `dist\Windows AI助手-Setup-3.0.55.exe`、`dist\Windows AI助手-v1.45-免安装版.zip`、`dist\Windows AI助手-v1.45-快速启动版.zip` 以及桌面版单文件 exe（管理端 / 客户端版本资源 1.45）；`tests\exe_test.py`、原生回归四模式与安装器迁移 / 升级 / 正式包验证场景全部通过；历史 v3.0.54 安装包与 v1.44 zip 保留。
- 版本号同步更新为原生 `v3.0.55`、桌面版 `v1.45`；`dist\data\` 真实数据与历史安装包（含 v3.0.54 安装包、v1.44 zip）保持不动。

### v3.0.54 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.54.exe` 为 v3.0.54 原生管理端历史安装包（保留备查，最新版为 v3.0.55），沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记与 `data\quick_tools.json` 常用工具；桌面版同步发布 `dist\Windows AI助手-v1.44-免安装版.zip` 与 `dist\Windows AI助手-v1.44-快速启动版.zip`。v3.0.53 安装包、v1.43 zip 等历史产物全部保留。本版本实现每个主机的 AI 诊断会话独立（桌面版同步版本号 v1.44）：

- **每个主机的 AI 诊断会话独立（原生 / Tk / Web 三端同步）**：本机与每台远程设备分别保存 AI 对话历史（本机沿用 `data\history.json`，远程设备为 `data\device_history\<hash>.json`）与独立会话标识（`data\session.json` / `data\device_sessions.json`）。在左侧切换主机时，AI 诊断区自动切换为该主机自己的对话记录；发送消息只使用该主机的历史；顶部「新会话」只清空当前主机的对话并更换该主机会话标识；删除设备时一并清理其对话历史；历史图片清理按所有主机的引用判定。诊断 / 体检进行中会阻止切换主机或操作设备，避免流式回答混入另一台主机的会话；当前主机被移除回退本机时同步刷新为本机对话。
- **当前会话报告与方案按主机隔离**：AI 对话记录、一键体检与修改方案写入时登记所属主机独立的 `session_id`；报告弹窗的「当前会话（本次诊断）」统计与导出、三端导出入口均携带当前主机 `device_id`，只包含该主机当前会话的记录与方案，不混入其他主机。
- **测试**：新增 `tests\v3054_test.py`（按主机独立历史 / 会话标识 / 报告会话过滤 / 方案 session_id / 图片隔离 / 删除设备清理、HTTP 接口、三端静态锚点、文档与版本校验、C# 5 语法 / 禁用词 / 编码检查）；`tests\v3042_test.py` ~ `v3053_test.py` 适配版本号 3.0.54 / 1.44；其余回归、`tests\exe_test.py`（50 项）、原生回归四模式与安装器迁移 / 升级场景全部通过。
- **打包**：已重新生成 `dist\Windows AI助手-Setup-3.0.54.exe`、`dist\Windows AI助手-v1.44-免安装版.zip`、`dist\Windows AI助手-v1.44-快速启动版.zip` 以及桌面版单文件 exe（管理端 / 客户端版本资源 1.44）；`tests\exe_test.py`（50 项）、原生回归四模式与安装器迁移 / 升级 / 正式包验证场景全部通过；历史 v3.0.53 安装包与 v1.43 zip 保留。
- 版本号同步更新为原生 `v3.0.54`、桌面版 `v1.44`；`dist\data\` 真实数据与历史安装包（含 v3.0.53 安装包、v1.43 zip）保持不动。

### v3.0.53 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.53.exe` 为 v3.0.53 原生管理端历史安装包（保留备查，最新版为 v3.0.54），沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记与 `data\quick_tools.json` 常用工具；桌面版同步发布 `dist\Windows AI助手-v1.43-免安装版.zip` 与 `dist\Windows AI助手-v1.43-快速启动版.zip`。v3.0.52 安装包、v1.42 zip 等历史产物全部保留。本版本修复原生管理端对话滚轮平滑滚动后的卡片错位问题（桌面版同步版本号 v1.43）：

- **对话滚轮平滑滚动同步修复（原生）**：RichEdit20W 的鼠标滚轮（及键盘）平滑滚动由内部定时器 `WM_TIMER` 逐帧驱动，最后一帧只移动滚动位置、不再触发 `WM_PAINT`；`ChatFeed` 此前未把 `WM_TIMER` 纳入滚动消息，叠加卡片停留在上一帧位置，滚轮跨过表格占位段落（如会话末尾的大表格）后卡片压住正文、表格下方出现空白，直到下一次重绘或滚动才恢复。现将 `WM_TIMER` 纳入 `IsScrollMessage`，定时器每次滚动后同步叠加卡片位置并刷新「回到底部」按钮状态，滚轮每一帧及最后一帧卡片均与正文占位段落对齐。
- **测试**：新增 `tests\v3053_test.py`（`Feed.cs` / `RegressionDialogs.cs` 的 `WM_TIMER` 滚动同步锚点与回归断言、文档与版本校验、C# 5 语法 / 禁用词 / 编码检查）；`tests\v3042_test.py` ~ `v3052_test.py` 适配版本号 3.0.53 / 1.43；原生回归 `dialogs` 新增 v3.0.53 对话滚轮平滑滚动同步断言与 PASS 行（按真实会话布局直接发送 `WM_MOUSEWHEEL` 并等待平滑滚动结束，逐步校验卡片对齐与显隐）；其余回归与安装器三场景保持通过。
- 版本号同步更新为原生 `v3.0.53`、桌面版 `v1.43`；`dist\data\` 真实数据与历史安装包（含 v3.0.52 安装包、v1.42 zip）保持不动。

### v3.0.52 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.52.exe` 为 v3.0.52 原生管理端历史安装包（保留备查，最新版为 v3.0.53），沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记与 `data\quick_tools.json` 常用工具；桌面版同步发布 `dist\Windows AI助手-v1.42-免安装版.zip` 与 `dist\Windows AI助手-v1.42-快速启动版.zip`。v3.0.51 安装包、v1.41 zip 等历史产物全部保留。本版本完成对话输出与滚动重绘修复（原生 / Tk / Web 三端同步，桌面版同步版本号 v1.42）：

- **对话输出 / 滚动时卡片错位重叠与表格空白修复（原生）**：`ChatFeed` 在 `WM_PAINT` 进入 RichEdit 绘制前先同步所有 Markdown 表格 / 代码块叠加卡片，并补齐非客户区滚动条拖动、`EM_SCROLL`、鼠标 / 键盘滚动与 `WM_NCPAINT` 重绘路径；按滚动位置 / 宽高 / 缩放缓存跳过无变化的重复重排，替换 Markdown、流式追加（含叠加卡片时）、清屏与大字号缩放通过 `WM_SETREDRAW` 合并到同一帧绘制，消除流式输出与拖动滚动条时卡片压住正文、表格占位区空白并在停下后恢复的现象；同时修正大字模式下代码卡片占位段落高度被重复缩放的问题。新增回归断言模拟未挂钩滚动路径后触发重绘，校验全部卡片与占位段落重新对齐。
- **Web / WebView2 滚动空白与跟随修复**：移除 `.msg:not(:last-child)` 与长回答块上的 `content-visibility: auto` / `contain-intrinsic-size` 离屏优化（滚动时占位高度与实际高度切换会造成空白块与位置跳动），并将自动跟随改为仅在位于底部时生效；用户上滚或拖动滚动条查看历史后暂停自动回底，发送新消息 / 恢复历史时恢复跟随并回到底部。
- **Tk 对话滚动与表格高度修复**：`ScrollFrame` 新增跟随状态，滚动条拖动 / 滚轮上滚后暂停自动回底，用户上翻查看时内容增长按像素保持当前阅读位置（不再因 Canvas 按比例保持而跳动）；`MarkdownText` 按表格窗口实际撑高的行高公式补足差量，消除表格下方多预留的大块空白。
- **测试**：新增 `tests\v3052_test.py`（三端静态锚点、Tk 表格高度与滚动跟随探针、C# 5 语法 / 禁用词 / 编码检查）；`tests\v3042_test.py` ~ `v3051_test.py` 适配版本号 3.0.52 / 1.42；原生回归 `dialogs` 新增 v3.0.52 滚动重绘同步断言与 PASS 行；其余回归与安装器三场景保持通过。
- 版本号同步更新为原生 `v3.0.52`、桌面版 `v1.42`；`dist\data\` 真实数据与历史安装包（含 v3.0.51 安装包、v1.41 zip）保持不动。

### v3.0.51 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.51.exe` 为 v3.0.51 原生管理端历史安装包（保留备查，最新版为 v3.0.52），沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记与 `data\quick_tools.json` 常用工具；桌面版同步发布 `dist\Windows AI助手-v1.41-免安装版.zip` 与 `dist\Windows AI助手-v1.41-快速启动版.zip`。v3.0.50 安装包、v1.40 zip 等历史产物全部保留。本版本完成数据维护弹窗按钮布局整理与功能校验、客户端开机自启（默认启用）（原生 / Tk / Web 三端同步，桌面版同步版本号 v1.41）：

- **运行数据维护弹窗布局整理（三端同步）**：占用统计卡片最后一项「运行日志」通栏显示，不再留下右下角空白；5 个分类清理按钮（清理临时文件 / 清理旧截图 / 清理主机信息 / 轮转超限日志 / 一键清理旧备份）单独成行、等宽对齐并铺满内容宽度；底部操作栏按左侧辅助入口（打开数据目录 / 远程审计…）与右侧保存 / 关闭（保存保留策略 / 关闭）分组对齐，不再散乱换行。原生新增 `DialogActionBar`（等宽按钮行）与 `DialogFooter`（左右分组底栏），`RegressionDialogs` 断言统计卡片通栏、清理按钮等宽同行铺满、底栏左 / 右对齐与上下顺序；Tk 按实测文字宽度统一 5 个清理按钮宽度并把保存保留策略移到底部右侧与关闭相邻；Web 维护弹窗加宽为 740px、新增 5 列等宽 `.maint-clean-row`、底栏左侧数据目录 / 远程审计与右侧保存策略 / 关闭，并修复 Esc 按弹窗叠加顺序关闭（远程审计 → 数据维护 → 模型设置）。
- **数据维护按钮功能校验**：原生回归端到端验证「保存保留策略 → 已保存提示」「远程审计… → 打开审计日志弹窗」「清理临时文件 → 预览确认 → 清理完成并删除 data\tmp 探针文件」；后端 `/api/maintenance` 与 `/api/maintenance/policy|preview|cleanup|open-data-dir` 覆盖六项保留策略保存 / 回读 / 非法值忽略 / 超限截断、五类清理预览（不删除）与执行（临时文件 / 旧截图 / 主机信息报告 / 日志轮转 / 旧备份且跳过受保护方案）、最新统计返回与远程审计接口。
- **客户端开机自启（默认启用）**：客户端主窗口右下角新增「开机自启」复选框并默认勾选；开关保存到 `agent.json` 的 `autostart` 字段（与配对码 code / code_type / mac 合并保存互不覆盖），启用时写入 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` 的「Windows AI助手-客户端」值（客户端 exe 或 `desktop_agent.py` + `--autostart`），关闭时删除该值；客户端启动时自动校正启动项（开关已关闭时清理残留项）；`--autostart` 登录自启时静默收纳到系统托盘后台等待连接、不弹 UAC 打断登录（托盘不可用时正常显示窗口，可随时「以管理员身份重启」）；帮助文本同步说明；`packaging\uninstall.ps1` 与原生安装器卸载时清理该启动项；测试可通过 `ITEXE_AUTOSTART_DISABLE=1` 跳过启动同步、`ITEXE_AUTOSTART_REG_KEY` 重定向到独立测试子键。
- **测试**：新增 `tests\v3051_test.py`（数据维护接口 / 五类清理 / 保留策略 / 远程审计 / 打开数据目录、开机自启默认启用与持久化 / 注册表读写（独立测试子键）/ 启动同步 / 跳过开关、三端布局与客户端静态锚点、C# 5 语法 / 禁用词 / 编码检查）；`tests\v3042_test.py` ~ `v3050_test.py` 适配版本号 3.0.51 / 1.41；`tests\desktop_test.py` 新增 Tk 数据维护布局与按钮功能（保存保留策略 / 各分类清理）、客户端开机自启复选框与注册表开关断言；`tests\webview2_test.py` 新增 Web 数据维护布局与按钮端到端断言；原生回归 `dialogs` 新增数据维护布局与按钮功能断言及 v3.0.51 PASS 行；`tests\exe_test.py`、`tests\tools_test.py`、`tests\smoke_test.py`、`tests\remote_test.py`、`tests\round2_test.py`、`tests\optimization_test.py` 及原生回归四模式、安装器三场景保持通过。
- 版本号同步更新为原生 `v3.0.51`、桌面版 `v1.41`；`dist\data\` 真实数据与历史安装包（含 v3.0.50 安装包、v1.40 zip）保持不动。

### v3.0.50 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.50.exe` 为 v3.0.50 原生管理端历史安装包（保留备查，最新版为 v3.0.51），沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记与 `data\quick_tools.json` 常用工具；桌面版同步发布 `dist\Windows AI助手-v1.40-免安装版.zip` 与 `dist\Windows AI助手-v1.40-快速启动版.zip`。v3.0.49 安装包、v1.39 zip 等历史产物全部保留。本版本完成 SSH 终端工具栏精简与按钮完整显示、终端拖拽上传、密码弹窗紧凑与主机密码加密保存、常用快捷键组合（原生 / Tk / Web 三端同步，桌面版同步版本号 v1.40）：

- **SSH 终端工具栏精简与按钮完整显示（三端同步）**：SSH 终端工具栏移除「清屏」「重连」「断开」按钮——清屏保留在终端右键菜单（继续采用类似 clear、清空屏幕与回滚历史并在顶部保留提示符的行为），切换主机或在终端输入 exit 即可断开，再次点击左侧主机即可重新连接。全部保留按钮（☰ 收起/展开主机栏、主机管理、设置、导出、上传、下载）按文字实测宽度留足空间，不再被截断成「...」：原生工具栏 7 列（状态自适应 + 固定列 40 / 88 / 56 / 56 / 56 / 56），Tk 胶囊按钮按文字宽度自适应，Web 保持原紧凑按钮。
- **SSH 终端拖拽文件上传（三端同步）**：把本地文件 / 文件夹直接拖入终端画面 / 画布即可上传到主机家目录。原生 `SshTerminalView` 开启 `AllowDrop`，在 `DragEnter` / `DragOver` / `DragDrop` 接收 `FileDrop` 并触发 `FilesDropped` → `StartUploadAsync(paths, ".")`；Tk 在运行环境带 `tkdnd` 时注册终端画布为放置目标并绑定 `<<Drop>>` 解析 Tcl 文件列表（缺失时静默降级，不影响其他功能）；Web `#sshScreen` 监听 `dragenter` / `dragover` / `drop` 并调用 `sshUploadFiles`（沿用单次 20MB 上限、目标目录与传输轮询）。未连接时拖入文件给出「SSH 未连接，无法上传文件」提示。
- **密码弹窗紧凑与主机保存密码（三端同步）**：点击主机的密码弹窗收紧高度与间距，消除底部大片空白（原生 540×168，原 248；Tk 540×150，原 236；Web 收紧 `.ssh-pwd-card` 内边距与 `.ssh-pwd-sub` / `.ssh-pwd-actions` 间距）。后端 `app/ssh_terminal.py` 支持保存密码认证主机的密码：经 `secret.protect_text`（Windows DPAPI）加密后写入 `ssh_connections.json`（磁盘不含明文；分组重命名 / 删除 / `touch_connection` 写回统一经 `_write_connections` 保护），`list_connections()` 解密还原（空密码不返回字段），`save_connection` 按 `password` 字段更新 / 清除（非密码认证清除），新增 `saved_connection_password` 且 `/api/ssh/open` 在 `auth=password` 未传密码时可按 `connection_id` 取回本机保存的密码。三端主机管理新增「密码（密码认证）」掩码输入框（仅密码认证显示、编辑回填、保存提交），点击已保存密码的主机直接连接不再弹窗询问；未保存密码仍弹窗询问本次密码；连接成功后清空内存 / 输入框中的明文密码。
- **SSH 终端常用快捷键（三端同步）**：支持 Ctrl+A 行首 / Ctrl+E 行尾 / Ctrl+U 删至行首 / Ctrl+K 删至行尾 / Ctrl+W 删除前一词 / Ctrl+L 清屏 / Ctrl+R 反向搜索 / Ctrl+Z 挂起 / Ctrl+D EOF / Ctrl+[ ESC / Ctrl+2..8 控制字符 / Alt+字母 ESC 前缀（Alt+B、Alt+F、Alt+D 按词操作等），并保留 Ctrl+C 复制选区、Ctrl+V 粘贴、Ctrl+Insert / Shift+Insert、Ctrl+Shift+C / V。原生抽取 `ControlSequence` / `AltSequence` 并新增 `ShortcutForTest` 测试钩子（修正 Ctrl+3 → ESC、Ctrl+2 → NUL、Ctrl+8 → DEL）；Tk 扩充 `_CTRL_SEQ` 并支持 Alt 分支；Web 扩充 `SSH_CTRL` 并新增 document 级 `sshDocKeyDown`，拖选文本后焦点离开输入框同样生效，同时阻止 Ctrl+U 查看源代码、Ctrl+A 全选页面等浏览器默认行为。
- **测试**：新增 `tests\v3050_test.py`（密码 DPAPI 加密落盘 / 解密还原 / 清除与保留 / connection_id 兜底 / 分组写回无明文、三端静态锚点与快捷键映射、C# 5 语法 / 禁用词 / 编码检查）；`tests\v3042_test.py` ~ `v3049_test.py` 适配版本号 3.0.50 / 1.40；`tests\ssh_terminal_test.py` 更新为密码加密保存断言（148 项）；`tests\desktop_test.py` 新增 Tk 工具栏精简与按钮宽度、密码弹窗高度、拖拽上传、快捷键、主机密码保存与直连断言（255 项）；`tests\webview2_test.py` 新增 Web 工具栏按钮移除、主机密码保存 / 回填 / 直接连接不再弹窗与密码弹窗流程断言；原生回归 `dialogs` 新增工具栏按钮完整显示（☰ 不被截断）、拖拽上传接线、快捷键映射、主机密码加密保存与回填断言及 v3.0.50 PASS 行；`tests\exe_test.py`、`tests\tools_test.py`、`tests\smoke_test.py`、`tests\round2_test.py` 及原生回归四模式、安装器三场景保持通过。
- 版本号同步更新为原生 `v3.0.50`、桌面版 `v1.40`；`dist\data\` 真实数据与历史安装包（含 v3.0.49 安装包、v1.39 zip）保持不动。

### v3.0.49 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.49.exe` 为 v3.0.49 原生管理端历史安装包（保留备查，最新版为 v3.0.50），沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记与 `data\quick_tools.json` 常用工具；桌面版同步发布 `dist\Windows AI助手-v1.39-免安装版.zip` 与 `dist\Windows AI助手-v1.39-快速启动版.zip`。v3.0.48 安装包、v1.38 zip 等历史产物全部保留。本版本完成常用工具命令修复、排序分页、当前会话导出与 SSH 文件传输（原生 / Tk / Web 三端同步，桌面版同步版本号 v1.39）：

- **常用工具 CMD 命令修复（三端同步）**：修复在常用工具添加 CMD 命令（例如 `netsh wlan show interfaces`）后点击运行弹出「Windows 找不到文件」的问题。后端新增 `quick_tools.command_launch_plan()`：普通命令不再把整条命令作为 `start "" <命令>` 的可执行文件名传入，而是用 `cmd.exe /d /s /k "<命令>"` 在独立控制台窗口执行并保留输出（`CREATE_NEW_CONSOLE`）；控制面板 / `ms-settings:` 等 GUI 命令用隐藏的 `cmd.exe /d /s /c "<命令>"` 启动；网址继续由默认浏览器打开。干跑模式返回 `launch_mode` / `argv` / `command_line` 便于验证。
- **常用工具拖拽排序与分页（三端同步）**：卡片支持拖拽调整位置并把新顺序持久化（后端新增 `quick_tools.reorder_tools(ids)` 与 `POST /api/quick-tools/reorder`，顺序必须与现有工具集合完全一致）；卡片区按可用宽高动态计算每页可完整显示的卡片数（列 × 行），底部固定翻页栏提供「上一页 / 下一页」、当前页码与页码输入跳转，窗口缩放时自动重排并保持所在页，添加或上传工具后自动跳到末页。
- **导出报告仅当前会话（三端同步）**：报告记录与修改方案写入时登记当前 `session_id`；`report.report_summary(..., scope="session")` 与 `GET /api/report?scope=session` 只包含本次诊断（自上次「新会话」以来）的排查记录、一键体检与修改方案，兼容旧方案按本轮 `proposal_ids` 归属。原生「导出报告」弹窗、Tk 导出范围选择与 Web 报告弹窗均新增「导出当前会话（本次诊断）」入口，保存文件名带「当前会话」标记。
- **SSH 终端文件上传与下载（三端同步）**：SSH 终端工具栏与右键菜单新增「上传」（本地文件 / 目录上传到主机指定目录，默认家目录）与「下载」（主机文件或目录下载到本地，目录以压缩包保存）；后端复用系统 OpenSSH 的 `scp.exe` 与 ConPTY，沿用会话的主机 / 端口 / 用户 / 认证 / 私钥 / 代理跳转配置，密码只在终端提示中自动应答、不写入命令行与日志，支持密钥 / Agent（`BatchMode=yes`）、主机指纹确认、传输状态轮询、取消与临时文件清理；新增 `/api/ssh/upload`、`/api/ssh/download`、`/api/ssh/transfer/status|file|archive|cancel|release` 接口，Web 端支持 base64 上传（单次上限 20MB）与文件 / ZIP 下载。
- **测试**：新增 `tests\v3049_test.py`（CMD 启动计划与 `/api/quick-tools/launch` 干跑、排序与分页接口及三端静态锚点、当前会话报告后端 / 接口 / 三端入口、SSH 上传 / 下载 / 取消 / 失败 / 密码与指纹确认端到端（`tests\fake_scp.py` 测试桩）、C# 5 语法 / 禁用词 / 编码检查）；`tests\v3042_test.py` ~ `v3048_test.py` 适配版本号 3.0.49 / 1.39；`tests\desktop_test.py` 新增 Tk 常用工具分页 / 排序与当前会话导出端到端；`tests\webview2_test.py` 更新 SSH 右键菜单断言并新增 Web 文件传输入口断言；原生回归 `dialogs` 新增分页 / 拖拽排序、当前会话导出选项卡片、SSH 上传 / 下载按钮与菜单断言；`tests\ssh_terminal_test.py`、`tests\exe_test.py`、`tests\tools_test.py`、`tests\smoke_test.py`、`tests\round2_test.py` 及原生回归四模式、安装器三场景保持通过。
- 版本号同步更新为原生 `v3.0.49`、桌面版 `v1.39`；`dist\data\` 真实数据与历史安装包（含 v3.0.48 安装包、v1.38 zip）保持不动。

### v3.0.48 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.48.exe` 为 v3.0.48 原生管理端历史安装包（保留备查，最新版为 v3.0.49），沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记与 `data\quick_tools.json` 常用工具；桌面版同步发布 `dist\Windows AI助手-v1.38-免安装版.zip` 与 `dist\Windows AI助手-v1.38-快速启动版.zip`。v3.0.47 安装包、v1.37 zip 等历史产物全部保留。本版本修复原生管理端对话输出中的大片空白问题（桌面版同步版本号 v1.38）：

- **对话表格与代码卡片层级修复（原生）**：根因是 WinForms 的 `Controls.Add` 把 Markdown 表格 / 代码块叠加卡片放到 z-order 末尾（RichTextBox 正文之后），正文背景不透明，导致占位段落高度保留而卡片被遮住，表现为回答中间的大片空白。现新增 `ChatFeed.RaiseOverlays()`：挂载或新增叠加卡片后把卡片 `BringToFront()` 提到正文之上，再通过 `overlaysChanged` 回调把「回到底部」按钮放到最上层；滚动、缩放、清屏后依然保持正确层级。
- **排障证据完整显示**：最终回答中的 Markdown 表格（开机时间 / 运行时长、对比数据等）与代码块（只读查询命令等）恢复为可读的原生卡片，不再只剩空白占位。
- **测试**：新增 `tests\v3048_test.py`（`Feed.cs` 层级修复锚点、`RegressionDialogs.cs` 代码卡片 / 表格卡片 z-order 断言、C# 5 语法 / 禁用词 / 编码检查）；`tests\v3042_test.py` / `v3043_test.py` / `v3044_test.py` / `v3045_test.py` / `v3046_test.py` / `v3047_test.py` 适配版本号 3.0.48 / 1.38；原生回归 `dialogs` 新增 v3.0.48 PASS 行（确认卡片位于 RichTextBox 之前、回到底部按钮位于最上层）；`tests\ssh_terminal_test.py`、`tests\exe_test.py`、`tests\tools_test.py` 及原生回归四模式、安装器三场景保持通过。
- 版本号同步更新为原生 `v3.0.48`、桌面版 `v1.38`；`dist\data\` 真实数据与历史安装包（含 v3.0.47 安装包、v1.37 zip）保持不动。

### v3.0.47 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.47.exe` 为 v3.0.47 原生管理端历史安装包（保留备查，最新版为 v3.0.48），沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记与 `data\quick_tools.json` 常用工具；桌面版同步发布 `dist\Windows AI助手-v1.37-免安装版.zip` 与 `dist\Windows AI助手-v1.37-快速启动版.zip`。v3.0.46 安装包、v1.36 zip 等历史产物全部保留。本版本完成笔记弹窗比例优化、常用工具说明文字精简与安装目录自定义（原生 / Tk / Web 三端同步，桌面版同步版本号 v1.37）：

- **笔记右键弹窗比例优化（原生 / Web）**：新建目录 / 新建笔记 / 重命名等弹窗在无说明文字时不再保留空白说明行，原生弹窗收紧为 400×152 紧凑排布（圆角卡片 82px 紧贴顶部内边距、输入框 40px、底部按钮 36px），Web 弹窗同步收紧为 400px 宽并压缩标题 / 输入 / 按钮间距，消除多余留白。
- **常用工具说明文字精简（三端同步）**：移除页面顶部说明段、空状态说明、目标字段长示例与表单底部 CMD 示例等说明性文字；添加与编辑表单标签统一为简洁的 名称（可选）/ 类型 / 目标；原生编辑弹窗去除重复说明头并收紧间距。
- **安装目录可选（原生安装器）**：`packaging\native.iss` 显式设置 `DisableDirPage=no`，安装向导显示「选择目标位置」页面，可自定义选择安装目录；默认目录仍为当前用户 `LocalAppData\Programs\Windows AI助手`，保持无需管理员权限。
- **测试**：新增 `tests\v3047_test.py`（三端静态锚点、弹窗尺寸与说明文字移除断言、安装器 `DisableDirPage=no` 断言、C# 5 语法 / 禁用词 / 编码检查）；`tests\v3042_test.py` / `v3043_test.py` / `v3044_test.py` / `v3045_test.py` / `v3046_test.py` 适配版本号 3.0.47 / 1.37；`tests\webview2_test.py` 新增 Web 弹窗比例与常用工具文字精简端到端断言；原生回归 `dialogs` 新增输入弹窗紧凑尺寸与说明文字移除断言；`tests\ssh_terminal_test.py`、`tests\exe_test.py`、`tests\tools_test.py` 及原生回归四模式、安装器三场景保持通过。
- 版本号同步更新为原生 `v3.0.47`、桌面版 `v1.37`；`dist\data\` 真实数据与历史安装包（含 v3.0.46 安装包、v1.36 zip）保持不动。

### v3.0.46 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.46.exe` 为 v3.0.46 原生管理端历史安装包（保留备查，最新版为 v3.0.47），沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记与 `data\quick_tools.json` 常用工具；桌面版同步发布 `dist\Windows AI助手-v1.36-免安装版.zip` 与 `dist\Windows AI助手-v1.36-快速启动版.zip`。v3.0.45 安装包、v1.35 zip 等历史产物全部保留。本版本完成笔记目录重命名与常用工具目标行显示修复（原生 / Tk / Web 三端同步，桌面版同步版本号 v1.36）：

- **笔记目录重命名（三端同步）**：笔记左侧目录树右键目录菜单新增「重命名目录」（原有的 在此新建笔记 / 新建目录 / 删除目录 保留）。输入新名称后同步重命名磁盘目录并刷新目录树，目录下笔记、子目录、当前打开笔记的保存路径、最近打开与标签 / 版本历史索引一并迁移；根目录不可重命名，同名与非法字符校验与新建目录一致。后端新增 `app\notes.py` 的 `rename_folder(rel_dir, new_name)` 与 `POST /api/notes/rename-dir`。
- **常用工具目标行显示修复（原生）**：修复「目标」输入框与右侧「浏览…」按钮显示异常、不完整的问题——目标行容器原默认高度过高导致外层字段被裁切，现显式固定为 34px，添加表单与「编辑常用工具」弹窗中的输入框和按钮完整对齐显示。
- **测试**：新增 `tests\v3046_test.py`（`rename_folder` 单测与元数据迁移、`/api/notes/rename-dir` 成功与错误处理、三端静态锚点、常用工具目标行高度锚点、C# 5 语法 / 禁用词 / 编码检查）；`tests\v3042_test.py` / `v3043_test.py` / `v3044_test.py` / `v3045_test.py` 适配版本号 3.0.46 / 1.36；`tests\desktop_test.py` 新增 Tk 目录右键重命名端到端；`tests\webview2_test.py` 新增 Web 目录右键重命名端到端；原生回归 `dialogs` 新增目录重命名与常用工具目标行 / 编辑弹窗布局断言；`tests\ssh_terminal_test.py`、`tests\exe_test.py`、`tests\tools_test.py` 及原生回归四模式、安装器三场景保持通过。
- 版本号同步更新为原生 `v3.0.46`、桌面版 `v1.36`；`dist\data\` 真实数据与历史安装包（含 v3.0.45 安装包、v1.35 zip）保持不动。

### v3.0.45 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.45.exe` 为 v3.0.45 原生管理端历史安装包（保留备查，最新版为 v3.0.47），沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记与 `data\quick_tools.json` 常用工具；桌面版同步发布 `dist\Windows AI助手-v1.35-免安装版.zip` 与 `dist\Windows AI助手-v1.35-快速启动版.zip`。v3.0.44 安装包、v1.34 zip 等历史产物全部保留。本版本完成按钮 / 快捷键与常用工具卡片优化（原生 / Tk / Web 三端同步，桌面版同步版本号 v1.35）：

- **笔记收起按钮与管理按钮（三端同步）**：标题行 ☰ 收起 / 展开按钮统一为与 SSH 终端主机栏同款——Tk `PillButton(width=34, font=F(10, "bold"), border=C["border"], padx=4, radius=10)`，原生列宽 40、`Margin(4, 3, 0, 3)` 并使用标准字号，不再出现「...」；「管理」下拉按钮（原生 `RoundedButton.Chevron`）为右侧箭头预留 28px 宽度，文字完整显示为「管理」而不是「管...」。
- **笔记 Ctrl 快捷键组合（三端同步）**：Ctrl+A 全选（仅笔记正文，不会选中页面其余界面）、Ctrl+B 加粗、Ctrl+Z 撤销、Ctrl+Y / Ctrl+Shift+Z 重做、Ctrl+方向键按词移动、Ctrl+Shift+方向键按词选择、Ctrl+Backspace / Ctrl+Delete 删除整词，并保留 Ctrl+C / Ctrl+X / Ctrl+V / Ctrl+Shift+V（纯文本）/ Ctrl+S（原生编辑区开启 `ShortcutsEnabled = true` 恢复 RichEdit 原生快捷键，并在窗体级 `ProcessCmdKey` 统一分发到笔记控制器方法，写操作校验只读状态）。
- **常用工具表单与空状态优化（三端同步）**：添加表单重排为「名称 + 类型」同一行、目标整行并带「浏览…」按钮、底部动作行左侧示例与右侧「取消 / 添加」对齐；原生类型下拉改用圆角自绘 `RoundedDropDown`（不再使用带生硬边框的原生 `ComboBox`）；空状态卡片改为 `Dock=Fill`（Web 端 flex 铺满、Tk 居中卡片）自适应铺满展示区域，不再因固定宽度显示不全。
- **常用工具圆角正方形卡片与编辑（三端同步）**：卡片约 124px 圆角正方形，仅展示图标与名称（超长省略号显示，路径 / 类型不再显示在卡片上，悬停 tooltip 或右键编辑查看）；左键单击（或 Enter / Space）直接打开；打开 / 编辑… / 删除统一收进右键圆角菜单（删除仍需确认）；新增「编辑常用工具」弹窗可修改名称、类型（自动识别 / 程序文件路径 / CMD 命令）与目标路径并即时刷新卡片与图标。
- **后端**：`app\quick_tools.py` 抽出 `_prepare_target` 并新增 `update_tool(tool_id, name, target, kind)`（校验 / 规范化目标、目标或类型变化才重新提取图标、command 清空图标、清理不再被引用的旧上传副本）；`server.py` 新增 `POST /api/quick-tools/update` 返回 `{ok, tool, tools}`（缺少工具标识 / 空目标 / 坏路径 400，常用工具不存在 404）。
- **测试**：新增 `tests\v3045_test.py`（`update_tool` 单测、`/api/quick-tools/update` 成功与错误处理、三端 v3.0.45 静态锚点、C# 5 语法约束、禁用词 / 缺字字符与编码检查）；`tests\v3040_test.py` / `v3042_test.py` / `v3043_test.py` / `v3044_test.py` 适配版本号 3.0.45 / 1.35 与 `ShortcutsEnabled = true`；`tests\desktop_test.py` 新增 Tk ☰ 样式一致 / Ctrl 快捷键 / 常用工具方卡与编辑；`tests\webview2_test.py` 新增 Web 编辑区 Ctrl+A / Ctrl+B 与常用工具方卡 / 右键菜单 / 编辑弹窗端到端；原生回归 `dialogs` 的 `VerifyNotesDialog` 新增管理按钮宽度 / ☰ 宽度 / Ctrl+A·B·Z·Y 断言，`VerifyQuickTools` 改为空状态铺满 / 圆角下拉 / 方卡 / 右键菜单 / 编辑更新断言；`tests\ssh_terminal_test.py`、`tests\exe_test.py`、`tests\tools_test.py` 及原生回归四模式、安装器三场景保持通过。
- 版本号同步更新为原生 `v3.0.45`、桌面版 `v1.35`；`dist\data\` 真实数据与历史安装包（含 v3.0.44 安装包、v1.34 zip）保持不动。

### v3.0.44 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.44.exe` 为 v3.0.44 原生管理端历史安装包（保留备查，最新版为 v3.0.45），沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记与 `data\quick_tools.json` 常用工具；桌面版同步发布 `dist\Windows AI助手-v1.34-免安装版.zip` 与 `dist\Windows AI助手-v1.34-快速启动版.zip`。v3.0.43 安装包、v1.33 zip 等历史产物全部保留。本版本完成六项界面与笔记增强（原生 / Tk / Web 三端同步，桌面版同步版本号 v1.34）：

- **笔记工具栏精简 + 管理菜单**：标题下仅保留常用文本编辑类按钮「保存 / 加粗 / 代码块 / 文字颜色 / 背景色 / 字号 / 管理」并保持单行不换行；导入 Markdown / 导出 Markdown / 导出 HTML / 插入图片 / 编辑标签 / 按标签筛选 / 版本历史 / 回收站 / 备份全部笔记 / 打开笔记目录统一收进「管理 ▼ / 管理」圆角下拉菜单（原生按钮带下拉箭头）。
- **移除大纲栏**：笔记页面右侧大纲栏移除，编辑区占满整个右侧。
- **笔记左侧目录栏可收起 / 展开**：标题行最左新增 ☰ 按钮（与 SSH 终端主机栏收起按钮一致），收起后隐藏目录栏、再次点击恢复；Web 端记住收起状态。
- **Ctrl+C / Ctrl+V 与网址识别跳转**：笔记编辑区支持 Ctrl+C 复制、Ctrl+X 剪切、Ctrl+V 粘贴（原生在窗体级 `ProcessCmdKey` 统一分发并改用 `SelectedText` 插入纯文本，`ShortcutsEnabled=false` 下依然可靠）；输入或粘贴的网址（http / https / www.）自动识别为可点击链接（Web `a.notes-link`、Tk `link` 标签、原生 `DetectUrls` + `LinkClicked`），点击直接经 `POST /api/open-url` 在默认浏览器打开（仅允许 http / https），右键菜单新增「打开网址」；Markdown 导入导出同步支持 `[文字](网址)` 与裸网址链接。
- **主界面「常用工具」内嵌页签**：位于顶部「笔记」右侧（Tk 在左侧栏「笔记」右侧并排），点击在主界面内嵌打开（不弹新窗口）；可手动输入程序 / 文件 / 文件夹路径或 CMD 命令（例如 `control` 打开控制面板），也可选择文件或直接拖拽文件到面板上传（保存到 `data\quick_tools_files\` 并提取原图标，失败显示内置图标）；卡片显示图标 / 名称 / 目标 / 类型，单击打开、可删除；后端新增 `app\quick_tools.py` 与 `GET /api/quick-tools`、`POST /api/quick-tools/add|upload|delete|launch`，`ITEXE_QUICK_TOOLS_DRY_RUN=1` 干跑。
- **顶栏主题按钮（四套主题，含弹窗与墨水主题笔记黑白）**：位于模型选择按钮左侧；提供默认主题 / 黑夜主题（#0f1419）/ 护眼主题（#e9e2cf）/ 墨水主题（#f1f1f1）四套配色，实时切换全部界面与弹窗（原生动态调色板 + 深色标题栏 + 圆角右键菜单同步，Tk `theme.py` 递归重着色含 Toplevel 弹窗，Web `html[data-theme]` 与 CSS 变量），选择结果写入 `ui_state.json` 的 `theme` 字段并在启动时恢复；墨水主题下笔记文字与背景强制黑白（#111111 / #ffffff，代码块浅灰）、图片转灰度，原有文字颜色 / 背景色保存数据不丢失（未编辑时保存仍保留原色，切回其它主题恢复原色显示）。
- **测试**：新增 `tests\v3044_test.py`（`quick_tools` 后端单测、`/api/open-url` 与 `/api/ui-state` 的 `theme`、三端 v3.0.44 静态锚点、C# 5 语法约束、禁用词 / 缺字字符与编码检查）；`tests\v3041_test.py`、`tests\v3042_test.py`、`tests\v3043_test.py` 等历史测试适配版本号 3.0.44 / 1.34 与新工具栏 / 管理菜单 / 移除大纲锚点；`tests\desktop_test.py` 新增 Tk 七按钮单行 + 管理菜单 + 侧栏收起 + Ctrl+C/V 与网址点击干跑 + 墨水主题黑白与原色保留 + 常用工具内嵌 + 四套主题与弹窗换色；`tests\webview2_test.py` 新增 Web 管理菜单 / 侧栏收起 / 网址识别点击 / 四套主题含墨水黑白与弹窗配色 / 常用工具添加打开上传删除端到端；原生回归 `dialogs` 更新 `VerifyNotesDialog`（7 项单行工具栏、管理菜单、侧栏收起、Ctrl+C/V、网址点击、墨水文黑白与原色保留）并新增 `VerifyQuickTools`（常用工具页签、CMD 命令添加与打开干跑、上传 / 删除、四套主题换色与 `ui_state` 持久化）；`tests\ssh_terminal_test.py`、`tests\exe_test.py`、`tests\tools_test.py` 及原生回归四模式、安装器三场景保持通过。
- 版本号同步更新为原生 `v3.0.44`、桌面版 `v1.34`；`dist\data\` 真实数据与历史安装包（含 v3.0.43 安装包、v1.33 zip）保持不动。

### v3.0.43 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.43.exe` 为 v3.0.43 原生管理端历史安装包（保留备查，最新版为 v3.0.44），沿用原安装标识及数据目录，覆盖升级会保留 `data\notes` 中已有笔记；桌面版同步发布 `dist\Windows AI助手-v1.33-免安装版.zip` 与 `dist\Windows AI助手-v1.33-快速启动版.zip`。v3.0.42 安装包、v1.32 zip 等历史产物全部保留。本版本为笔记体验全面优化（原生 / Tk / Web 三端同步，桌面版同步版本号 v1.33）：

- **自动保存与版本历史**：编辑停止后自动保存（Web / Tk 4 秒、原生 3 秒），标题状态显示「已保存 · 自动保存 HH:MM:SS」；保存修改前后自动保留旧内容版本快照（30 秒内合并、每篇最多 30 个，空旧内容不记快照），历史弹窗可预览并一键恢复，恢复前先保存当前内容为新快照。
- **回收站**：删除笔记改为移入 `data\notes\.trash\`（可恢复 / 彻底删除 / 清空回收站；重名恢复自动追加「(已恢复)」），旧路径立即从目录树消失但可随时找回。
- **标签、最近打开与全文搜索**：每篇笔记可设置最多 12 个标签（每个不超过 20 字），标题行显示标签并可在侧栏按标签筛选；侧栏列出最近打开的笔记；搜索支持标题 / 目录 / 正文不区分大小写、空格分隔多关键词 AND 匹配、与标签组合过滤，结果附带目录 / 标签 / 正文片段。
- **Markdown 导入导出与 ZIP 备份**：导出标准 Markdown（`para_size>=24/20/18` 的大字号段落转 `#` / `##` / `###` 标题、`**加粗**`、代码围栏、内嵌图片）；导入支持一次选择多个 `.md / .markdown / .txt` 文件并解析为三端统一富文本 HTML；备份将全部笔记（含标签、历史版本与回收站）打包为 ZIP 下载 / 保存。
- **图片管理与大纲**：原生 / Tk 新增「插图」按钮选择本地图片（原生支持把图片文件拖入编辑区），最长边限制 1600px；Web 选中图片弹出图片条，支持 25% / 50% / 75% / 100% 宽度（`data-width`）与左 / 中 / 右对齐（`data-align`）及删除图片；三端右侧新增「大纲」列表，按 18px 以上大字号、整段加粗短段落或 `# 标题` 生成，可点击跳转。
- **快捷键与右键增强**：Ctrl+Shift+V 粘贴为纯文本；代码块内 Tab / Shift+Tab 缩进 / 取消缩进；Web 工具栏加粗 / 代码块按钮显示激活态；右键菜单新增「粘贴为纯文本」「粘贴图片」「插入图片…」。
- **界面兼容**：新增「导入 / 导出MD / 标签 / 筛标签 / 历史 / 回收站 / 备份 / 插图」独立成第二行快捷操作；原有标题下 8 项主工具栏、目录树右键菜单（空白 / 目录 / 笔记）保持原样，三端原有笔记数据格式完全兼容。
- **后端接口**：`app\notes.py` 新增 `history_list / history_read / history_restore / list_trash / restore_trash / purge_trash / empty_trash / set_tags / search_notes / import_markdown_text / export_markdown_note / backup_zip`；`server.py` 新增 `GET /api/notes/search|history|history/read|trash|backup|export-markdown` 与 `POST /api/notes/tags|history/restore|trash/restore|trash/purge|trash/empty|import`。
- **测试**：新增 `tests\v3043_test.py`（版本历史 / 回收站 / 标签 / 搜索 / Markdown 往返 / ZIP 备份、全部新增 HTTP 路由、三端静态锚点、C# 5 语法与编码规范、禁用词与缺字字符检查）；原生回归 `dialogs` 的 `VerifyNotesDialog` 补充搜索框、最近按钮、第二行 8 项快捷操作、标签显示、大纲列表与右键粘贴为纯文本 / 插入图片校验；`tests\v3042_test.py` 版本断言更新为原生 `v3.0.43` / 桌面版 `v1.33`；`tests\v3038_test.py` 69 项、`tests\v3039_test.py` 52 项、`tests\v3040_test.py` 26 项、`tests\v3041_test.py` 21 项、`tests\desktop_test.py`、`tests\webview2_test.py`、`tests\ssh_terminal_test.py`、`tests\exe_test.py`、`tests\tools_test.py` 及原生回归四模式、安装器三场景保持通过。
- 版本号同步更新为原生 `v3.0.43`、桌面版 `v1.33`；`dist\data\` 真实数据与历史安装包（含 v3.0.42 安装包、v1.32 zip）保持不动。

### v3.0.42 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.42.exe` 为 v3.0.42 原生管理端历史安装包（保留备查，最新版为 v3.0.44），沿用原安装标识及数据目录。v3.0.41 安装包、v1.31 zip 等历史产物全部保留。本版本为笔记粘贴图片修复（v3.0.42）：修复笔记中粘贴图片仍失败 / 粘贴后显示空白的问题（原生端为主，桌面版同步版本号 v1.32）：

- **修复 CF_DIBV5 / 32 位 DIB 全 0 alpha 导致粘贴图片空白（原生）**：截图工具与聊天软件写入的 32 位剪贴板位图常把 alpha 字节写成 0 或保留未定义值；v3.0.41 直接按 alpha 解码，插入 RichTextBox 并扁平化到白底后变成一张全白图片，看起来像没有粘贴成功。v3.0.42 在 `DibToPng` 中对未定义 alpha（`BI_RGB` / `bV5AlphaMask=0`）一律补 `0xFF`，标准 alpha 掩码下全 0 也补不透明；真实带透明通道的图片保持原样；同时修复 `RichTextBox` 把粘贴图片转成 EMF 保存时右 / 下各 1 像素落在闭合边界外造成的白边（先按 `(w+1)×(h+1)` 渲染再裁回 `w×h`，逐像素还原）。
- **剪贴板占用重试与更多图片格式兜底（原生）**：`ClipboardImagePng` 遇到剪贴板被其他程序短暂占用（`ExternalException`）自动重试 5 次；补充 `CF_ENHMETAFILE` / `CF_METAFILEPICT` 图元文件渲染（Office / WPS / 画图复制矢量图）与 HTML `data:image/...;base64` / `file:///` 本地图片兜底。
- **Ctrl+V 图片快捷粘贴提升到主窗体（原生）**：笔记视图下由主窗体 `ProcessCmdKey` 优先捕获 Ctrl+V 并调用 `PasteClipboardImageOnly`；剪贴板含图片时直接插入（无论焦点在编辑器还是目录树，避免被 RichTextBox 快捷键拦截），无图片时返回 false 继续普通文本粘贴；先校验图片片段再替换选区，失败提示更明确。
- **测试**：新增 `tests\v3042_test.py`（19 项检查：版本号同步、主窗体 Ctrl+V 图片快捷路径、CF_DIBV5 / 32bpp DIB alpha 处理、剪贴板占用重试、图元文件 / HTML 图片兜底、原生 `VerifyNotesDialog` 回归锚点、Tk `clipboard_image.dib_to_rgba` 的 DIBV5 全 0 alpha / 半透明 / alphaMask=0 一致性、C# 5 语法约束与编码检查）；原生回归 `dialogs` 的 `VerifyNotesDialog` 新增 CF_DIBV5 全 0 alpha 不透明、`PasteClipboardImageOnly` 快捷粘贴并保存、HTML data URI 兜底校验；`tests\v3041_test.py` 21 项、`tests\desktop_test.py` 233 项、`tests\webview2_test.py`、`tests\v3038_test.py` 69 项、`tests\v3039_test.py` 52 项、`tests\v3040_test.py` 26 项、`tests\ssh_terminal_test.py` 148 项、`tests\exe_test.py` 50 项、`tests\tools_test.py` 143 项及原生回归四模式、安装器三场景保持通过。
- 版本号同步更新为原生 `v3.0.42`、桌面版 `v1.32`；`dist\data\` 真实数据与历史安装包（含 v3.0.41 安装包、v1.31 zip）保持不动。

### v3.0.41 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.41.exe` 为 v3.0.41 原生管理端历史安装包（保留备查，最新版为 v3.0.42），沿用原安装标识及数据目录。v3.0.40 安装包、v1.30 zip 等历史产物全部保留。本版本完成「AI诊断」与「导出报告」布局调整、笔记单行工具栏与字号、代码块可填写区域、粘贴图片修复与导出内嵌图片、双击绿底 AI 图标开发者信息，原生 / Tk / Web 三端同步：

- **主界面「AI诊断」与「导出报告」位置（三端同步）**：主界面「对话排查」页签更名为「AI诊断」；「导出报告」按钮从左侧栏移到「AI诊断」右侧，顶栏顺序统一为「AI诊断 ｜ 导出报告 ｜ 新会话 ｜ 命令行 ｜ SSH 终端」（原生 `Bar(chatTab, reportTabButton, 新会话, commandTab, sshTab, ...)`、Web `#mainTabs` 内 `#btnReport`、Tk `top_report_btn`）；Tk 左侧栏调整为「获取客户端 / 模型设置」「📝 笔记」（独占一行，`side_notes_btn`）「退出程序 / 清理报告记录」。
- **笔记标题下按钮同一行与「字号」（三端同步）**：笔记标题下所有按钮合并为同一行 8 项——保存 / 导出 / 打开目录 / 加粗 / 代码块 / 文字颜色 / 背景色 / 字号；新增「字号」菜单（12 / 14 / 16 / 18 / 20 / 24 / 28 px，作用于选中文字并保留加粗 / 文字颜色 / 背景色，14 px 为默认且不写入 HTML；三端统一写入 `<span style="color:…;background-color:…;font-size:18px;">`，解析兼容 px 与 pt 换算）。
- **点击代码块插入可填写区域（三端同步）**：无选区点击「代码块」时在光标处插入一个可填写的代码块区域（8 个空格占位默认选中，直接输入即可覆盖；Web / 原生 / Tk 自动按代码样式输入并支持回车续行；光标在代码块内再次点击「代码块」恢复为普通段落），有选区时仍将选中行切换为代码块。
- **粘贴图片修复与导出图片自包含（三端同步）**：修复笔记中粘贴图片无反应——Web 支持剪贴板图片文件与 `text/html` 内 data-URI 图片回退并提示失败，Tk 优先读取注册 PNG / CF_DIBV5 / CF_DIB / CF_BITMAP 多格式剪贴板图片（旧 CF_DIB 逻辑作回退，失败弹出提示），原生多格式剪贴板转 PNG 后以 RTF 图片注入并校验；导出独立 HTML 文档时自动把笔记正文中引用的相对路径本地图片（仅限 `notes` 目录内，含 `file://`）嵌入为 data URI，导出文件移动到任意位置仍可正常显示图片。
- **双击绿底 AI 图标显示开发者信息（三端同步）**：双击管理端 / 客户端中的绿底 AI 图标（左上角品牌图标、欢迎页大图标；Tk 另含对话中的助手头像；Web 管理端双击左上角品牌图标 / 欢迎页绿底 AI 图标）弹出两行开发者信息——「开发者：一颗种子」「联系方式：fudanwuxi@126.com」。
- **测试**：新增 `tests\v3041_test.py`（21 项检查：导出内嵌本地图片（相对 / `../` / `file://` 限 `notes` 目录内，越界与远程链接不变）、Tk 字号规范化与 font-size 解析、`/api/notes/export-html`、三端 v3.0.41 静态锚点、原生 C# 5 语法约束、编码与禁用词检查）；`tests\desktop_test.py` 更新为 233 项检查（新增 顶栏「AI诊断 → 导出报告 → 新会话」顺序与侧栏「笔记」独占一行、8 按钮同一行、字号 18px 与加粗 / 颜色 / 背景色保存重载往返、无选区代码块区域输入、多格式剪贴板图片粘贴、导出内嵌相对本地图片、开发者信息弹窗与双击绑定）；`tests\webview2_test.py` 新增 Web 端到端（顶栏顺序、开发者信息双击弹窗、8 按钮同一行与字号菜单、代码块区域、粘贴图片、导出内嵌本地图片）；原生回归 `dialogs` 更新 `VerifyNotesDialog`（单行 8 按钮、18px 加粗 / 颜色 / 背景色往返、无选区代码块区域）与 `VerifySshDialog`（AI诊断 / 导出报告 / 新会话顺序），并新增品牌图标 / 欢迎页绿底 AI 图标双击开发者信息校验；`tests\v3038_test.py` 69 项、`tests\v3039_test.py` 52 项、`tests\v3040_test.py` 26 项、`tests\ssh_terminal_test.py` 148 项、`tests\exe_test.py` 50 项、`tests\tools_test.py` 143 项及原生回归四模式、安装器三场景保持通过。
- 三端版本号同步更新为原生 `v3.0.41`、桌面版 `v1.31`；`dist\data\` 真实数据与历史安装包（含 v3.0.40 安装包、v1.30 zip）保持不动。

### v3.0.40 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.40.exe` 为 v3.0.40 原生管理端历史安装包（保留备查，最新版为 v3.0.42），沿用原安装标识及数据目录。v3.0.39 安装包、v1.29 zip 等历史产物全部保留。本版本完成笔记界面精简、笔记富文本（图片 / 代码块 / 颜色 / 背景色 / 加粗）与独立 HTML 导出、客户端运行日志空白修复，原生 / Tk / Web 三端同步：

- **笔记界面精简（三端同步）**：去掉默认「我的笔记」根目录，目录树顶层直接显示目录与笔记；移除「新建笔记 / 新建目录」按钮与左侧格式下拉，全部改为右键圆角菜单操作（空白处「新建笔记 / 新建目录」固定创建到根目录，目录右键「在此新建笔记 / 新建目录 / 删除目录」，笔记右键「打开 / 重命名 / 导出 / 删除笔记」）；新建笔记默认 `.md`，名称显式带扩展名时按该扩展名创建。标题下按钮仅保留「保存 / 导出 / 打开目录」（原「打开笔记目录」更名为「打开目录」并与保存 / 导出同排），复制 / 剪切 / 粘贴 / 全选 / 撤销 / 重做仅保留在右键菜单与快捷键中。
- **笔记富文本与图片（三端同步）**：新增格式工具栏「加粗 / 代码块 / 文字颜色 / 背景色」；笔记正文保存为带 `<!-- itexe-notes-rich:v1 -->` 标记的富文本 HTML 片段（`<p>`、`<b>`、`<span style="color:#rrggbb;background-color:#rrggbb;">`、`<pre><code>`、`<img src="data:image/...;base64,...">`），旧纯文本笔记自动按段落降级显示；粘贴图片三端均内嵌为 data URI（Web 非 PNG 经 canvas 转 PNG（≤1600px），Tk 读取剪贴板 `CF_DIB` 并纯标准库转 PNG，原生 `RichTextBox` 以 RTF 图片注入 / 剪贴板粘贴并转回 PNG data URI）；单篇笔记上限提高到 `20 MB`（`app\notes.py`）。导出改为独立 HTML 文档（`app.notes.export_html_note()` 与 `GET /api/notes/export-html`，内嵌 CSS 与图片 data URI，导出文件名扩展名为 `.html`），导出文件中可正常看到粘贴的图片；新增 `windows_native\NotesRich.cs` 负责三端统一富文本 HTML ↔ 原生 RTF 互转与图片往返。
- **客户端运行日志区域空白修复**：Tk 客户端日志卡片 `RoundedBox(..., autoheight=True)` 随 `log_text(height=6)` 内容自适应收缩高度，不再出现卡片约 265px 高、仅 3 行日志、下方大片空白的问题，也不再额外撑高窗口。
- **测试**：新增 `tests\v3040_test.py`（26 项检查：`RICH_PREFIX` / 旧纯文本降级 / 独立 HTML 导出文档 / 20 MB 上限、Tk 富文本 HTML 解析与 `CF_DIB→PNG` 单元测试、`/api/notes/export-html` 成功与 400/404 校验、三端笔记界面与富文本静态锚点、`NotesRich.cs`、客户端日志 `autoheight`、编码与禁用词检查）；`tests\desktop_test.py` 更新为 228 项检查（Tk 内嵌笔记 v3.0.40 流程：无默认根 / 无旧按钮 / 无格式下拉、空白与目录右键新建默认 `.md`、data URI 图片插入保存与导出 HTML 含内嵌图片、加粗 / 文字颜色 / 背景色 / 代码块保存重载往返、切换页签保留实例与内容、打开目录、重命名 / 删除 / 关闭重开；客户端运行日志卡片高度贴合 6 行）；`tests\v3038_test.py` 69 项、`tests\v3039_test.py` 52 项更新为与 v3.0.40 行为兼容；`tests\webview2_test.py` 新增 Web 笔记 v3.0.40 端到端（无默认根 / 右键新建 / 富文本加粗·颜色·背景色·代码块·内嵌图片保存重载）；原生回归 `dialogs` 重写 `VerifyNotesDialog` 验证 v3.0.40 笔记（无默认根 / 新按钮 / 格式下拉、根与目录右键新建、加粗 / 文字颜色 / 背景色 / 代码块保存重开往返、`NotesRich` 图片往返与剪贴板粘贴）；`tests\ssh_terminal_test.py` 148 项、`tests\exe_test.py` 50 项、`tests\tools_test.py` 143 项及原生回归四模式、安装器三场景保持通过。
- 三端版本号同步更新为原生 `v3.0.40`、桌面版 `v1.30`；`dist\data\` 真实数据与历史安装包（含 v3.0.39 安装包、v1.29 zip）保持不动。

### v3.0.39 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.39.exe` 为 v3.0.39 原生管理端历史安装包（保留备查，最新版为 v3.0.42），沿用原安装标识及数据目录。v3.0.38 安装包、v1.28 zip 等历史产物全部保留。本版本完成三项体验优化，原生 / Tk / Web 三端同步（客户端运行日志区域同步优化）：

- **笔记改为内嵌主界面视图（三端同步）**：主界面「导出报告」右侧的「📝 笔记」按钮改为像 SSH 终端一样在当前主界面内嵌打开笔记视图（不再弹出独立窗口，切换页签保留编辑状态）。左侧栏仿 SSH 终端左侧栏展示目录树（根目录「我的笔记」/ 子目录 / 笔记分层展示、可折叠），顶部保留「新建笔记 / 新建目录」与格式下拉；支持右键弹出圆角菜单：空白处「新建笔记 / 新建目录」，目录「在此新建笔记 / 新建目录 / 删除目录」，笔记「打开 / 重命名 / 导出 / 删除笔记」，可在指定目录中新建笔记。右侧为当前笔记标题与「已保存 / ● 未保存」状态、保存 / 导出 / 打开笔记目录 / 复制 / 剪切 / 粘贴 / 全选 / 撤销 / 重做 与白色编辑页（参考有道云笔记风格），去除旧界面提示说明与空状态文字；支持 Ctrl+S 保存；新增「打开笔记目录」按钮（`app.notes.open_directory()` 与 `POST /api/notes/open-dir`，调用系统文件管理器打开 `data\notes`）。
- **SSH 终端清屏改为类似 clear 的样式（三端同步）**：`TerminalScreen` 新增 `clear_keep_prompt()`——在清空可见屏幕、回滚历史与滚动区域的同时，把当前提示符行（或底部最近的非空提示符行，提示符后已输入的命令也保留）复制到首行并恢复光标列；`SshSession.clear_screen()` 改用 `clear_keep_prompt()`（`clear_all()` 与 CSI `3J` 的完整清屏语义不变），`POST /api/ssh/clear` 仍返回 reset 完整快照。原生 / Tk / Web 清屏按钮提示同步更新为「清空屏幕与回滚历史并在顶部保留提示符」，无提示符的普通输出仍完整清空。
- **客户端运行日志区域优化（参考截图样式）**：Tk 客户端日志 `Text` 固定高度 `height=6`、`wrap="none"`、右侧滚动条，约显示 6 条日志、更多可上下滚动查看；日志标题右侧新增「收起日志 / 展开日志」按钮（`toggle_logs`），日志卡片不随窗口拉伸；初始窗口高度约 780，窗口映射后（`after 80ms`）与收起 / 展开日志时按真实内容高度适配（`allow_shrink`），日志追加与连接状态更新不再自动撑高窗口。
- **测试**：新增 `tests\v3039_test.py`（52 项检查：`open_directory()` 与 `/api/notes/open-dir`、`clear_keep_prompt()` 提示符保留各场景与 `clear_all` 回归、`SshSession.clear_screen()` 与旧游标 reset、`/api/ssh/clear` 端到端保留提示符、三端内嵌笔记 / Ctrl+S / 打开笔记目录 / 去提示文字 / 客户端日志 6 行静态检查）；`tests\desktop_test.py` 更新为 222 项检查（Tk 内嵌笔记目录树右键新建目录与在此新建 `.json` 笔记、Ctrl+S 保存、切换页签保留实例与内容、文本操作、导出、打开笔记目录、重命名 / 删除、关闭重开；SSH 清屏保留提示符并继续输入；客户端运行日志固定 6 行 / 滚动查看 / 不自动撑高 / 收起展开）；`tests\v3038_test.py` 69 项更新为与 v3.0.39 行为兼容；原生回归 `dialogs` 重写 `VerifyNotesDialog` 验证主界面内嵌笔记面板（无独立弹窗、目录树右键菜单、Ctrl+S、文本操作与删除）与 SSH 设置「打开日志目录」；`tests\ssh_terminal_test.py` 148 项、`tests\webview2_test.py` 23 项、`tests\exe_test.py` 50 项、`tests\tools_test.py` 143 项及原生回归四模式、安装器三场景保持通过。
- 三端版本号同步更新为原生 `v3.0.39`、桌面版 `v1.29`；`dist\data\` 真实数据与历史安装包（含 v3.0.38 安装包、v1.28 zip）保持不动。

### v3.0.38 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.38.exe` 为 v3.0.38 原生管理端历史安装包（保留备查，最新版为 v3.0.42），沿用原安装标识及数据目录。v3.0.37 安装包、v1.27 zip 等历史产物全部保留。本版本完成三项体验优化，原生 / Tk / Web 三端同步（客户端日志区域同步优化）：

- **主界面「笔记」按钮与笔记弹窗（三端同步）**：主界面「导出报告」右侧新增「📝 笔记」按钮（Web `#btnNotes`、Tk 侧栏同一行并排、原生顶部工具栏 `Btn("笔记", ...)` 紧跟 `Btn("导出报告", ...)`）。点开后在数据目录 `notes\` 下管理目录与笔记：左侧目录 / 笔记列表 + 新建目录 / 删除目录 + 格式下拉（默认 `.md`，共 27 种常见文本格式：`.md / .markdown / .txt / .log / .json / .csv / .tsv / .xml / .yaml / .yml / .ini / .cfg / .conf / .toml / .properties / .html / .htm / .css / .js / .ts / .py / .sql / .sh / .bat / .cmd / .ps1 / .env`）+ 新建笔记 / 重命名 / 删除笔记；右侧标题与「已保存 / ● 未保存」状态、保存 / 导出 / 复制 / 剪切 / 粘贴 / 全选 / 撤销（原生工具栏另有重做，Tk / 原生右键菜单含重做）与右键菜单；未保存时切换笔记 / 关闭窗口前会提示确认。后端新增 `app\notes.py`：UTF-8 存储、LF 换行、单篇上限 2 MB、临时文件 + `os.replace` 原子写入，并拒绝路径穿越、绝对路径、Windows 保留名与非法字符；新增接口 `GET /api/notes`、`GET /api/notes/read`、`GET /api/notes/export`、`POST /api/notes/mkdir|create|save|rename|delete|delete-dir`。
- **SSH 终端清屏彻底化 + 「打开日志目录」按钮（三端同步）**：根因是清屏只清本地回滚历史，未清可见屏幕与服务端回滚记录，且 VT 屏幕未处理 CSI `3J`（shell `clear` 发送的 E3）。现 `TerminalScreen` 新增 `clear_scrollback()` / `clear_all()` 并支持 CSI `3J` 清空回滚历史；输出流触发 `3J` 时由 `hist_epoch` 检测并清理 `scroll_log`、抬高 `scroll_floor_rev` 让旧游标读取强制返回 `reset=True`；`SshSession.clear_screen()` 清空屏幕、历史与滚动日志后返回 reset 快照，新增 `POST /api/ssh/clear`。原生 / Tk / Web 清屏改为调用该接口并应用 reset（丢弃清屏前的旧游标响应、异常时本地空白回退），清屏后会话保持连接可继续输入。SSH 设置「默认日志目录」输入框右侧新增「打开日志目录」按钮（窗口尺寸不变：原生 560×500、Tk 540×470、Web 540px 单列），传入当前目录（留空回退已保存的默认目录或 `data\ssh_logs`），自动创建并调用系统文件管理器打开；新增 `ssh_terminal.open_log_directory()` 与 `POST /api/ssh/open-log-dir`。
- **客户端运行日志区域增高**：Tk 客户端日志区 `Text` 高度由 6 行增至 14 行，初始窗口高度提高到约 820（受屏幕约束）并设置最小 620×560；日志追加与连接状态变为 `connected` 后按内容自动增高窗口（只增不减），管理端连接后日志可完整显示。
- **测试**：新增 `tests\v3038_test.py`（69 项检查：笔记模块 CRUD / 格式白名单 / 路径穿越 · 非法名称 · 2 MB 限制 / BOM 与换行规范、`/api/notes/*` HTTP 接口、CSI `3J` · `clear_scrollback` · `clear_all`、`SshSession.clear_screen` 与旧游标 `reset`、输出流 3J 清理、`/api/ssh/clear` 端到端、`open_log_directory` 与 `/api/ssh/open-log-dir`、三端静态锚点与客户端日志高度）；`tests\desktop_test.py` 更新为 215 项检查（新增 Tk 笔记窗口端到端、SSH 清屏彻底化与清屏后继续输入、「打开日志目录」按钮、客户端日志高度与完整显示断言）；原生回归 `dialogs` 新增 `VerifyNotesDialog`（顶部「笔记」紧邻「导出报告」、新建目录 / `.txt` 笔记、编辑保存、全选 / 复制 / 粘贴、重命名、删除与弹窗底边留白断言）与 SSH 设置「打开日志目录」按钮断言；`tests\ssh_terminal_test.py` 148 项、`tests\webview2_test.py` 23 项、`tests\exe_test.py` 50 项、`tests\tools_test.py` 143 项及原生回归四模式、安装器三场景保持通过。
- 三端版本号同步更新为原生 `v3.0.38`、桌面版 `v1.28`；`dist\data\` 真实数据与历史安装包（含 v3.0.37 安装包、v1.27 zip）保持不动。

### v3.0.37 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.37.exe` 为 v3.0.37 原生管理端历史安装包（保留备查，最新版为 v3.0.42），沿用原安装标识及数据目录。v3.0.36 安装包、v1.26 zip 等历史产物全部保留。本版本修复 SSH「AI执行」输出中残留长命令折行回显与 `echo __EE…__` 内部标记的问题（后端修复，原生 / Tk / Web 三端同步生效）：

- **根因**：`SshSession.run_command` 通过交互式 TTY 执行命令后，长命令回显在终端右边界折行（折行落在空白处时行尾空格被裁剪），旧 `_strip_echo_lines` 只尝试一次且不处理边界空白，导致 `journalctl ... | grep -E "..."` 这类长命令的折行回显残片（如 `System|Graphical Interface|... docker\.serv` / `ice|mariadb)|... | head -30`）留在 AI 步骤输出开头；同时 `echo __EE<token>__` 在命令执行期间提前写入并被 TTY 立即回显、与命令输出交错，旧逻辑只清理输出末尾一行，且主屏内部标记清理只识别整行精确标记，导致 `echo __EE…__` 与回显残片进入 AI 步骤输出与流式增量。
- **修复（`app\ssh_terminal.py`）**：重写 `_strip_echo_lines` 并新增 `_match_echo_head`——按「首行后缀是命令前缀」动态识别任意长度提示符，跨行完整核对折行回显并自动容错折行边界空白（上一行行尾空格被裁剪 / 下一行以空白衔接），支持多行命令与 readline 重复回显，仅完整匹配时删除，不误删恰好等于命令前缀 / 后缀的真实输出。新增 `_marker_echo_regex` / `_is_marker_text` / `_scrub_marker_line` / `_strip_marker_echo_lines`，在最终结果、超时 / 未响应回退与流式 `on_output` 增量中全局清除当前 / 近期 token 的 `__EB…__` / `__EE…__` 与 `echo __EE…__` 回显（含提示符前缀或与输出同行，仅删标记片段）；`TerminalScreen._is_internal_marker_row` 同步识别行内任意位置的内部标记，可见终端画面清理更彻底。
- **测试**：`tests\fake_ssh.py` 新增 `ttyecho-test` 场景模拟长命令折行回显（空白边界裁切）与 `echo __EE…__` 在命令未结束时提前回显插队；`tests\ssh_terminal_test.py` 更新为 148 项检查（新增 `run_command` 长命令折行回显与提前标记回显不进入捕获输出 / 流式增量、长提示符识别与真实输出不误删、任意位置内部标记与可见屏幕清理断言）；`tests\desktop_test.py` 202 项、`tests\webview2_test.py` 23 项、`tests\exe_test.py` 50 项、`tests\tools_test.py` 143 项及原生回归四模式、安装器三场景保持通过。
- 三端版本号同步更新为原生 `v3.0.37`、桌面版 `v1.27`；`dist\data\` 真实数据与历史安装包（含 v3.0.36 安装包、v1.26 zip）保持不动。

### v3.0.36 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.36.exe` 为 v3.0.36 原生管理端历史安装包（保留备查，最新版为 v3.0.42），沿用原安装标识及数据目录。v3.0.35 安装包、v1.25 zip 等历史产物全部保留。本轮完成五项体验优化，三端（原生 / Tk / Web）同步（客户端展示同步优化）：

- **系统对话输出改为类 Codex 的简洁 Markdown 文档排版（三端同步）**：助手最终回答与流式正文直接排在对话背景上（原生去掉逐段 `\highlight8` 白底与标题下边框、`ChatFeed.Extend` 无白底，Tk `MarkdownText` 与流式文本直接使用对话背景色、Web `.msg.assistant > .md` / `.stream-text` 透明无卡片），标题分级加粗、段落与列表间距优化、列表悬挂缩进、引用左绿条、行内代码与代码块浅灰底（原生 `CodeCard` 改浅色主题 `#f6f8f7`、Tk `#eef2f0` / `#eef2f0`、Web `#f6f8f7` / `#f0f4f2`），表格只保留横向分隔线与表头浅灰底，Web `.md` 限宽 920px；用户气泡仍为浅绿，工具步骤 / 思考过程 / 过程说明 / 错误 / 停止提示保持轻量行样式。
- **SSH「AI执行」输入框提示移除 + 输出样式同步重构（三端同步）**：输入框不再显示占位提示文字（原生移除 `SendMessageText(aiBox, 0x1501, ...)` cue banner，Web 移除 `#sshAiInput` 的 `placeholder` 并保留 `aria-label="AI 执行任务输入"`，Tk 本无占位）；AI 执行结果去除整块白色卡片：步骤改为左侧状态色细条 + 头部徽标 + 浅灰命令 / 输出代码块（原生 `SshAiTranscript` 无 `\highlight8`、Tk 左侧细条 `rail` + `#eef2f0` / `#f2f7f4` 代码块、Web `.ai-step` 透明 + `border-left: 2px solid #cfe0d6` + `pre.ai-cmd` / `pre.ai-out` 浅灰底），思考过程为可折叠浅灰文字行，过程说明为浅底小标签块，最终回答直接按 Markdown 排版在结果区背景（Web `.ai-answer` 透明、Tk `MarkdownText(bg="#f8fbf9")`），保留「导出 MD」与导出结构。
- **SSH 终端移除「主机管理」左侧及左侧主机列表上方说明文字（三端同步）**：原生 / Tk 去除工具栏长提示与「主机（点击直接连接 · 右键添加/分组）」标签，Web 删除 `.ssh-head-title` / `.ssh-side-head`；状态初始只显示「未连接」；保留左栏底部「右键空白处：添加主机 / 新建分组」提示。
- **主界面移除「大字」按钮（原生 / Web；Tk 本无）**：原生删除 `largeButton` 字段 / 创建 / `ToggleLarge` / `prefs` 大字项，顶部工具栏为 `Bar(chatTab, 新会话, commandTab, sshTab, 导出报告, fixesButton)`；Web 删除 `#btnLarge`、`toggleLarge` 与 `body.large` 样式；`ChatFeed.SetLarge` 与自绘表格缩放测试保留。
- **客户端展示优化**：连接信息区移除固定高度 `ScrollFrame` 改为普通容器全部显示（无滚动条），启动完成按内容自动适配窗口高度（`_fit_window_height`）；信任管理弹窗底部「全部移除 / 关闭」操作栏先占位、列表高度按内容在 84–290px 间自适应、按内容测量窗口高度并延迟复测，底部按钮不再被裁切。
- **测试**：`tests\ssh_terminal_test.py` 更新为 144 项检查（新增 v3.0.36 五项优化静态检查）；`tests\desktop_test.py` 更新为 202 项检查（Tk AI 结果简洁排版、客户端连接信息全部显示、信任管理弹窗底部按钮完整显示）；原生回归 `dialogs` 更新 `VerifySshDialog` 与顶部按钮断言（无大字按钮、SSH 说明移除、AI 结果简洁 RTF）；`tests\webview2_test.py` 更新为 23 项通过（无大字按钮、AI 输入无 placeholder、AI 结果简洁计算样式、SSH 头部与左栏说明移除）。
- 三端版本号同步更新为原生 `v3.0.36`、桌面版 `v1.26`；`dist\data\` 真实数据与历史安装包（含 v3.0.35 安装包、v1.25 zip）保持不动。

### v3.0.35 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.35.exe` 为 v3.0.35 原生管理端历史安装包（保留备查，最新版为 v3.0.42），沿用原安装标识及数据目录。v3.0.34 安装包、v1.24 zip 等历史产物全部保留。本轮完成三项体验优化，三端（原生 / Tk / Web）同步：

- **移除主界面左下角「远程审计」按钮（三端同步）**：远程审计入口统一收进「模型设置 → 数据维护」弹窗——原生保留维护弹窗内「远程审计…」按钮（`OpenAuditLog(dlg)`），Tk 数据维护弹窗第二行新增「远程审计…」按钮，Web 维护弹窗底部新增 `#btnMaintAudit`「远程审计…」按钮（移除侧栏 `#btnAudit`）；主界面侧栏保留「获取客户端 / 模型设置」「导出报告」「退出程序 / 清理报告记录」。
- **SSH 主机栏切换改为紧凑「☰」图标按钮（三端同步）**：与主界面左右栏收起按钮一致。原生工具栏改用 `Btn("☰")`（列宽 40，主机管理 80、其余 54），通过 `SelectedStyle` 与 `AccessibleName`（收起主机栏 ↔ 展开主机栏）表示状态，默认窗口宽度下状态文字不再被挤压；Tk `side_toggle_btn` 改为 34px「☰」按钮并在收起时切换选中态样式；Web `#btnSshToggleSide` 改为 30×28「☰」按钮（`aria-label` / `aria-expanded` / `.active`，CSS `.ssh-head-tools .ssh-side-toggle`）；同时移除原生终端 `OnPaint` 与 Web `.ssh-empty` 的空状态提示文字（「尚未连接。在左侧主机列表…」「已连接，等待终端输出…」），终端空状态保持纯终端画面。
- **「新会话」按钮移至「对话排查」页签之后（三端同步）**：原生 `Bar(chatTab, Btn("新会话"...), commandTab, sshTab, ...)`，Tk 将 `top_clear_btn` 放入 `tabs_box` 紧跟「对话排查」，Web 将 `#btnClear` 移入 `#mainTabs` 紧跟「对话排查」按钮（`.tabs-action` 样式，不参与页签切换）；清空当前对话 / 保留累计导出报告与修改方案的语义不变。
- **测试**：`tests\ssh_terminal_test.py` 更新为 139 项检查（新增 v3.0.35 三项优化静态检查）；`tests\desktop_test.py` 更新为 200 项检查（侧栏按钮完整性与数据维护远程审计入口、顶栏「新会话」位置、SSH 主机栏图标按钮与状态切换）；原生回归 `dialogs` 更新 `VerifySshDialog`（「新会话」紧跟「对话排查」、主机栏紧凑图标按钮与状态宽度断言、`SelectedStyle` / 无障碍名称切换）与左侧栏底部按钮断言（移除远程审计）；`tests\webview2_test.py` 更新为 23 项通过（「新会话」位置、侧栏移除远程审计、数据维护远程审计入口、SSH 主机栏图标按钮与空终端无提示）。
- 三端版本号同步更新为原生 `v3.0.35`、桌面版 `v1.25`；`dist\data\` 真实数据与历史安装包（含 v3.0.34 安装包、v1.24 zip）保持不动。

### v3.0.34 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.34.exe` 为 v3.0.34 原生管理端历史安装包（保留备查，最新版为 v3.0.42），沿用原安装标识及数据目录。v3.0.33 安装包、v1.23 zip 等历史产物全部保留。本轮完成三项体验优化，三端（原生 / Tk / Web）同步：

- **SSH 终端「AI执行」流式输出（三端同步）**：后端 `SshSession.run_command(..., on_output=...)` 新增实时部分输出回调（约每 0.22 秒回调当前已捕获输出）；`app/ssh_agent.py` 重写为流式事件协议 `iter_task_events(...)`（`reasoning` / `delta` / `answer_reset` / `step_start` / `step_output` / `step` / `done`，消费 `llm.chat_completion_stream` 思考与正文增量；工具命令在工作线程执行并实时推送 `step_output`；`run_task` 保留为非流式兼容封装，结果新增 `reasoning` 字段）；新增 `POST /api/ssh/ai/stream` SSE 端点（`text/event-stream; charset=utf-8`，与旧 `/api/ssh/ai` 共用全局互斥锁与 `/api/ssh/ai/stop`）；原生 `Backend.StreamPost(...)` 通用 SSE 读取，SSH AI 结果面板改用 `ChatFeed`（流式 section 替换：可折叠思考区 `Rtf.ReasoningTitle/ReasoningBody`、执行中步骤卡 `StepRunningBlock` 实时刷新输出、完成后替换为 `StepBlock`、流式正文卡 `Rtf.StreamCardStart()` 在工具调用时转为过程说明卡，最终 `AnswerBlock` Markdown 卡片）；Tk 用 `queue.Queue` + `root.after` 批量合并 reasoning/delta，`ScrollFrame` 卡片式结果区（思考卡可折叠、执行中步骤卡实时输出、回答 `MarkdownText` 渲染）；Web 用 `fetch('/api/ssh/ai/stream')` + `ReadableStream`/`TextDecoder` 解析 SSE 并以 `requestAnimationFrame` 合并增量（`.ai-reason` 可折叠思考卡、`.ai-step-run` 执行中步骤卡、`.ai-preamble` 过程说明卡、`.ai-answer` 回答卡）。
- **SSH 主机栏收起 / 展开（三端同步）**：原生工具栏新增「收起主机」/「展开主机」按钮（`SetSshSideCollapsed` 隐藏 `sshSideCard` 并把 `sshBody.ColumnStyles[0].Width` 在 0 / 288 间切换，终端随 Resize 自动重算列宽）；Tk 头部新增 `side_toggle_btn`（`_set_side_collapsed` / `_toggle_side` 通过 `pack_forget` 与 `pack(before=self.right_pane)` 收起/恢复 `left_card`）；Web 头部新增 `#btnSshToggleSide`（`sshSetSideCollapsed` 切换 `#sshWorkspace.ssh-side-collapsed` 隐藏 `.ssh-side`，同步按钮文字与 `aria-expanded`，并调用 `sshScheduleResize()`）。
- **对话与 SSH AI 结果卡片化（三端同步）**：用户气泡改为浅绿卡片（`#eff6f2` + 边框）；工具步骤统一收进白色圆角卡片（Web `.tool-steps::before` 标题「排查步骤」、Tk `steps_card` 首次出现步骤时显示、原生 `ToolStatus` 白底卡片行）；过程前言/过程说明改为浅色左绿条卡片（原生 `PreambleCard`、Tk `preamble_holder` 卡片、Web `.preamble-text`）；流式正文与最终回答统一为白色圆角卡片（原生 `Rtf.StreamCardStart` / `Rtf.Markdown(..., card=true)`、Tk `_render_md_card` / `_append_stream_delta` 白卡、Web `.msg.assistant > .md` / `.stream-text`）；错误提示红卡（原生 `ErrorCard`、Tk 红色 `RoundedBox`、Web `.error-box`）、停止提示琥珀卡（原生 `CancelledCard`、Web `.stream-cancelled`）；图片与报告卡片段落同步白底；SSH AI 结果面板全面卡片化（任务浅绿卡、思考白卡可折叠、步骤白卡、回答白卡、失败红卡、停止琥珀卡）。
- **测试**：`tests\ssh_terminal_test.py` 更新为 136 项检查（新增 `run_command on_output` 实时回调、`iter_task_events` 事件顺序、`POST /api/ssh/ai/stream` SSE 端到端与 409 互斥 / stop 取消、v3.0.34 三项优化静态检查）；`tests\desktop_test.py` 更新为 200 项检查（Tk 流式事件 + 卡片式 AI 结果区 + 思考卡折叠 + 主机栏收起/展开）；原生回归 `dialogs` 新增 ChatFeed AI 面板、收起主机按钮真实点击（终端列宽变化）与 `StepRunningBlock` / `PreambleBlock` / `ErrorBlock` 卡片 RTF 断言；`tests\webview2_test.py` 更新为 23 项通过（新增主机栏收起/展开、route 拦截 SSE 的流式推理/过程说明/步骤/回答卡片与计算样式断言）。
- 三端版本号同步更新为原生 `v3.0.34`、桌面版 `v1.24`；`dist\data\` 真实数据与历史安装包（含 v3.0.33 安装包、v1.23 zip）保持不动。

### v3.0.33 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.33.exe` 为 v3.0.33 原生管理端历史安装包（保留备查，最新版为 v3.0.42），沿用原安装标识及数据目录。v3.0.32 安装包、v1.22 zip 等历史产物全部保留。本轮完成四项体验优化，三端（原生 / Tk / Web）同步：

- **对话样式改为参考图卡片（三端同步）**：待确认方案改为琥珀浅底圆角卡片（亮黄「待确认」徽标 + 深色标题 + 右侧箭头，点击仍打开方案，原生保留单参 `ProposalLine` 重载）；思考过程改为白色圆角卡片（粉色脑图标 + 灰色「思考过程（N 字）（展开/收起）」）。原生 `Feed.cs` 新增 RTF 颜色表 19–24 与 `ProposalLine(title, widthTwips)` / `ReasoningTitle` / `ReasoningBody`，`Chat.cs` 传入对话框宽度；Tk `_add_proposal_chip` / `_ensure_reason_box` / `_update_reason_header` 使用 `RoundedBox` 并把点击事件绑定到全部子控件；Web `.proposal-chip` / `.reason-box` / `.reason-head` 重做。
- **SSH 终端设置弹窗精简（三端同步）**：删除右侧整栏说明文字（原生 `SettingsHelpFull` / `InfoSummary`、Tk `SSH_SETTINGS_HELP` / `_settings_help_full` / `help_text`、Web `#sshSettingsHelp` / `#sshSettingsLocalInfo` / `sshUpdateSettingsInfo`），改为单列表单并收紧尺寸：原生 `SurfaceDialog("SSH 终端设置", 560, 500, 360)`、Tk `minsize(500, 420)` / `center_window(..., 540, 470, owner.host)`、Web `.ssh-settings-modal` `min(540px, 94vw)` 单列。
- **SSH「AI执行」结果面板新增导出 Markdown（三端同步）**：点击「导出 MD」默认导出 `.md`，文件名 `AI执行结果-<安全主机>-<yyyyMMdd-HHmmss>.md`，UTF-8 BOM + CRLF，结构包含 `# SSH AI 执行结果`、任务 / 主机 / 时间 / 状态 / 耗时、每个步骤的状态与命令 / 输出代码块、最终 AI 回答（或错误 / 已停止说明）；无结果或执行中按钮禁用。原生由 `SshAiTranscript.BuildMarkdown` / `ExportFileName` 与 `SaveFileDialog` 实现，Tk 由 `build_ai_markdown` / `ai_export_filename` 与 `filedialog` 实现，Web 由 `sshAiMarkdown` / `sshAiExport` 通过 Blob 下载实现。
- **SSH 终端内嵌主界面页签（三端同步）**：主界面工具栏在「命令行」之后、「大字」按钮之前新增「SSH 终端」页签（Tk 位于「命令行」之后），SSH 工作区（左侧分组主机列表 + 右侧终端工具栏 / 画布 / AI 栏）嵌入主内容区并自适应宽高；切换页签保留当前 SSH 会话，退出 / 关闭主窗口时断开并清理；移除三端侧栏「SSH 终端」按钮与旧的独立 / 弹窗式 SSH 窗口（Web 移除 `#sshTerminalModal` / `#sshModalCard` / `#btnCloseSsh` 及遮罩 / Esc 关闭逻辑，主机管理 / 设置 / 密码 / 文本 / 确认仍为弹窗）。原生新增 `EnsureSshPanel` / `SwitchTabMode`，Tk 新增 `_ensure_ssh_embedded` 与 `SshTerminalWindow(..., parent=...)` 内嵌模式，Web 新增 `#panelSsh` / `#tabSsh` 与 `enterSshTerminal`。
- **细节**：Tk 顶栏空间更紧凑时系统名省略优先保留末段权限（`… · 标准用户 / 管理员`），避免权限信息被截掉。
- **测试**：原生回归 `dialogs` 重写 `VerifySshDialog`（主界面内嵌页签、位于「命令行」与「大字」之间、侧栏按钮移除、AI 导出按钮与 Markdown 内容）与 `VerifySshSettingsPopup`（无右侧说明、560×500 单列），并更新左侧栏按钮网格断言；`tests\ssh_terminal_test.py` 更新为 125 项检查（新增 v3.0.33 对话卡片 / AI 导出 / 页签嵌入 / 设置精简静态检查）；`tests\desktop_test.py` 更新为 199 项检查（SSH 页签内嵌与切换保留、设置弹窗精简、AI 导出 Markdown 文件、顶栏系统名省略时保留权限后缀）；`tests\webview2_test.py` 更新为 21 项通过（页签位置与切换保留会话、面板内嵌布局、设置精简、AI 导出下载）。
- 三端版本号同步更新为原生 `v3.0.33`、桌面版 `v1.23`；`dist\data\` 真实数据与历史安装包（含 v3.0.32 安装包、v1.22 zip）保持不动。

### v3.0.32 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.32.exe` 为 v3.0.32 原生管理端历史安装包（保留备查，最新版为 v3.0.42），沿用原安装标识及数据目录。v3.0.31 安装包、v1.21 zip 等历史产物全部保留。该版本完成三项界面体验优化，三端（原生 / Tk / Web）同步：

- **SSH 终端主机列表右键菜单美化（三端同步）**：原生新增自绘圆角菜单 `RoundedMenuForm` / `RoundedMenuItem` / `RoundedMenuIcons`（`windows_native\RoundedMenu.cs`）——白色圆角卡片 + 圆角边框 + 轻投影 + 线性图标 + 浅绿悬停高亮 + 危险项红色（删除分组 / 删除主机带分隔线），`SshHostList` 持有并复用同一实例、随控件释放；Tk 新增 `RoundedMenu`（复用 `RoundedCardWindow` 无边框圆角卡片，支持图标 / 悬停 / 危险项 / 分隔线），主机列表与终端右键菜单均改为圆角菜单并保留旧 `tk.Menu` 兼容接口；Web `.ssh-ctx-menu` 重做为 13px 圆角卡片（分层阴影 + 入场动画 + 内联 SVG 线性图标 + 浅绿悬停 + 危险项红色样式，新增 `i-folder-plus` / `i-pencil` / `i-trash` / `i-link` / `i-copy` / `i-clipboard` / `i-eraser` 图标）。
- **SSH「AI执行」结果面板 Markdown 风格展示（三端同步）**：任务显示为角色徽标「你：」+ 任务文本；每个命令步骤显示为带「步骤 N / 成功·失败·已拦截 / 耗时」徽标的卡片，命令（`$ 命令`）与输出分块以代码块样式显示（失败 / 拦截带红色 / 琥珀色底色）；最终回答在「AI 回答：」标题下按 Markdown 渲染（标题 / 段落 / 加粗 / 行内代码 / 列表 / 引用 / 代码块 / 表格）。原生由 `SshAiTranscript` 生成 RTF（复用 `Rtf.Markdown` 与代码块高亮，结果卡片高度 150→190）；Tk 在 `markdown_view.py` 新增 `insert_markdown` / `configure_markdown_tags` 复用于 AI 结果文本框；Web 复用 `mdToHtml` 渲染 `.ai-md`，新增步骤卡片 / 徽标 / 命令与输出代码块样式，结果面板最大高度提升至 280px。
- **主界面「获取客户端」弹窗优化（三端同步）**：原生 `OpenDownloads` 的选项卡片改传 `null` 去除绿色「客」「脚」图标块（`OptionView.HasTile = false`），标题更新为「独立客户端 EXE（推荐）」「PowerShell 协助脚本 ZIP」，精简说明与底部备注并调整弹窗高度；Tk 连接 / 获取客户端弹窗与 Web `#connectModal` 同步改为无图标块的双选项卡片（标题 + 说明 + 「保存客户端 EXE / 保存协助脚本 ZIP」按钮），Web 新增 `.connect-options` / `.connect-option` 卡片样式。
- **测试**：原生回归 `dialogs` 新增获取客户端卡片 `!HasTile` 断言、`hostList.MenuRoundedStyle` / 图标断言与 `SshAiTranscript` RTF Markdown 断言；`tests\ssh_terminal_test.py` 更新为 121 项检查（新增 v3.0.32 三端菜单 / AI Markdown / 获取客户端弹窗静态检查）；`tests\desktop_test.py` 更新为 195 项检查（新增 `RoundedMenu` 真实弹出、获取客户端双选项卡片、AI 结果标签与 Markdown 渲染断言）；`tests\webview2_test.py` 新增右键菜单圆角 / 图标 / 危险项、AI 结果 Markdown DOM 与获取客户端弹窗断言。
- 三端版本号同步更新为原生 `v3.0.32`、桌面版 `v1.22`；`dist\data\` 真实数据与历史安装包（含 v3.0.31 安装包、v1.21 zip）保持不动。

### v3.0.31 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.31.exe` 为 v3.0.31 原生管理端历史安装包（保留备查，最新版为 v3.0.42），沿用原安装标识及数据目录。v3.0.30 安装包、v1.20 zip 等历史产物全部保留。原生管理端崩溃修复（v3.0.31）：修复 v3.0.30 原生管理端运行时的 `ObjectDisposedException`（对象名 `ContextMenuStrip`）未处理异常弹窗：

- **崩溃根因与修复**：v3.0.30 新增的自绘圆角下拉 `RoundedDropDown`（主界面「分组筛选」、SSH「主机管理」认证方式下拉）与 SSH 左侧主机列表右键菜单（`SshHostList`）此前在菜单的 `Closed` 事件中直接调用 `ContextMenuStrip.Dispose()`；WinForms `ToolStripDropDown` 收起过程中仍会访问自身句柄（`SetVisibleCore` → `ReparentToDropDownOwnerWindow` → `get_Handle`），于是抛出 `System.ObjectDisposedException: 无法访问已释放的对象。对象名:“ContextMenuStrip”` 并弹出未处理异常对话框。现改为由控件持有并复用同一个 `ContextMenuStrip`（`EnsureMenu` / `ClearMenuItems` / `CloseMenu`；`Closed` 仅刷新状态，重新展开前清空并重新填充菜单项），随控件 `Dispose` 时统一关闭并释放，`Show` 时对已释放 / 无效状态做防御；主界面分组筛选、SSH 主机管理认证方式下拉、SSH 主机列表空白区 / 分组 / 主机右键菜单反复展开收起均不再报错。
- **测试**：原生回归 `dialogs` 新增「主界面分组筛选圆角下拉：反复展开 / 收起复用菜单，无 ObjectDisposedException」阶段，并扩展 `VerifySshHostsPopup` 对认证方式下拉与主机列表右键菜单（空白区 / 分组 / 主机）真实展开 / 收起校验；`tests\ssh_terminal_test.py` 更新为 118 项检查（新增原生端菜单生命周期静态检查）；`tests\desktop_test.py` 193 项、`tests\webview2_test.py`、`tests\exe_test.py` 50 项与其余后端 / 安装器测试通过。
- 三端版本号同步更新为原生 `v3.0.31`、桌面版 `v1.21`；`dist\data\` 真实数据与历史安装包（含 v3.0.30 安装包、v1.20 zip）保持不动。

### v3.0.30 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.30.exe` 为 v3.0.30 原生管理端历史安装包（保留备查，最新版为 v3.0.42），沿用原安装标识及数据目录。v3.0.29 安装包、v1.19 zip 等历史产物全部保留。本轮聚焦主界面 UI 修复与 SSH 终端左侧栏 / 交互升级，三端（原生 / Tk / Web）同步：

- **主界面 UI 修复（原生为主，三端滚动条同步）**：搜索框占位文字垂直居中（`InputShell` 清除 Dock 并垂直居中）；分组筛选改为自绘圆角下拉 `RoundedDropDown`（ContextMenuStrip 弹出 + 自绘 chevron）；设备列表 / 体检清单滚动条改用自绘 `SlimScrollBar`（6px 胶囊滑块，悬停显示轨道，兼容 VScrollBar 语义），修复设备卡片被按钮硬切 / 遮挡；Tk 与 Web 的 SSH 窗口滚动条同步改为细条圆角。
- **SSH 终端左侧栏重构（三端同步 + 后端）**：左侧栏只保留分组主机列表（已保存主机按分组折叠 / 展开 +「~/.ssh/config（本机）」分组 +「未分组」），点击主机直接连接；右键空白处「添加主机 / 新建分组」，右键分组「在此分组添加主机 / 重命名分组 / 删除分组」，右键主机「连接 / 编辑主机 / 删除主机」；窗口顶部保留「主机管理」「设置」入口，旧连接表单 / 下拉选择器 / 左侧日志输入移除；主机管理弹窗仍维护名称 / 分组 / 备注 / 认证方式 / 私钥路径 / 日志选项。`ssh_settings.json` 新增 `host_groups`（不进 `get_settings()`，`save_settings()` 保留），新增 `list_host_groups()/create_host_group()/rename_host_group()/delete_host_group()`（重命名同步更新连接分组并合并同名分组，删除分组保留主机并清空分组）与 `POST /api/ssh/groups`（`{action:"create"|"rename"|"delete", name, old_name, new_name}` → `{ok, groups, saved}`，校验失败返回 400 与中文错误）；`/api/ssh/status` 返回 `host_groups`。密码认证点击主机时弹窗询问本次密码（不保存，可留空在终端手动输入）；设置弹窗 / 本机信息追加本机 OpenSSH、私钥检测与默认日志目录（`data\ssh_logs`）。
- **AI执行与 AI 标记隐藏**：三端 AI 按钮统一为「**AI执行**」（移除「让模型执行」）；AI 执行期间的内部起止标记（`__EB<tok>__` / `__EE<tok>__`）通过影子屏幕（`SshSession._ai_screen`）与真实屏幕清理逻辑（`_is_internal_marker_row` / `purge_internal_markers`）不再出现在终端画面、快照、导出文本与日志中，日志 / 快照 / 导出均基于真实屏幕。
- **选区复制 / 剪贴板粘贴 / 右键菜单 / 窗口缩放 / 细滚动条（三端同步）**：终端支持鼠标拖动选中并复制（`Ctrl+C` 有选区复制、无选区发送 `^C`；`Ctrl+Shift+C` / `Ctrl+Insert` 复制选中或全部），剪贴板粘贴（`Ctrl+V` / `Shift+Insert`；原生 `SshClipboard.TryGetText` 重试 + `WM_IME_CHAR` 中文输入，Web `paste` 监听 + `navigator.clipboard.readText()` 回退）；终端右键菜单含「复制选中 / 复制全部输出 / 粘贴 / 粘贴并回车 / 导出终端输出… / 清屏」；SSH 窗口可拖动边缘调整大小（原生可缩放 `SurfaceDialog` 最小 560 高、Tk 可缩放、Web `.ssh-modal` `resize: both` + `ResizeObserver` 触发 `sshScheduleResize`）；滚动条统一为细条圆角胶囊（原生 / Tk 自绘 `SlimScrollBar`，Web `scrollbar-width: thin` + `::-webkit-scrollbar` 圆角滑块）。
- **测试**：`tests\ssh_terminal_test.py` 更新为 117 项检查（新增 host_groups、run_command 标记在可见画面 / 历史 / 日志不可见、HTTP `/api/ssh/groups` create/rename/delete/400、三端新 UI 静态断言）；`tests\desktop_test.py` 更新为 193 项检查（8.5 重写为 Tk 新 SSH 界面全流程：主机树分组 / 右键菜单、密码弹窗取消与成功、Ctrl+C 复制、Ctrl+V / 粘贴并回车 / 空剪贴板、AI 真实 `run_command` 隐藏标记、日志、断开 / 重连 / exit / 删除主机）；原生回归 dialogs 重写 `VerifySshDialog` / `VerifySshSettingsPopup` / `VerifySshHostsPopup`（`SshHostList`、`SlimScrollBar`、可缩放窗口、右键菜单、分组 / 主机顺序、截图 `ssh-terminal.png` / `ssh-terminal-hosts.png` / `ssh-hosts.png` / `ssh-settings.png` / `command-tab.png`）；`tests\webview2_test.py` 覆盖主机树右键菜单、分组 API、密码弹窗、粘贴与右键菜单、AI执行隐藏标记、BOM+CRLF 日志与导出。
- 三端版本号同步更新为原生 `v3.0.30`、桌面版 `v1.20`；`dist\data\` 真实数据与历史安装包（含 v3.0.29 安装包、v1.19 zip）保持不动。

### v3.0.29 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.29.exe` 为 v3.0.29 原生管理端历史安装包（保留备查，最新版为 v3.0.42），沿用原安装标识及数据目录。v3.0.28 安装包、v1.18 zip 等历史产物全部保留。本轮聚焦 SSH 终端体验，三端（原生 / Tk / Web）同步升级：

- **输出窗改造（三端同步）**：原「复制输出」按钮改为 **「导出」**，把当前完整终端纯文本输出（含回滚历史）保存为 `.txt`（UTF-8 BOM + CRLF，默认文件名 `ssh-<主机>-YYYYMMDD-HHMMSS.txt`；Web 用 Blob 下载，Tk 用系统保存对话框，原生用 `SaveFileDialog`）；终端输出窗新增**可见滚动条**；支持**鼠标拖动选中文本**并高亮，`Ctrl+C` 复制选中（未选中时仍发送终端中断信号 `^C`），`Ctrl+Shift+C` / 右键菜单可复制选中或全部（Tk/原生右键或菜单操作）；**移除输出窗下方旧的「发送」命令行**（命令改为直接在终端内键盘输入，AI 助手输入栏占用原底部位置）。
- **SSH 终端 AI 助手（三端同步 + 后端）**：SSH 窗口新增「AI 助手」输入栏，输入自然语言任务（如「查看一下是否有 rz 命令，如果没有，就帮我安装一下。」），点击「让模型执行」调用主界面「模型设置」中当前启用的模型；模型通过 `ssh_exec` / `ssh_read_screen` / `ssh_send_input` 在当前 SSH 会话中探测并执行命令（先探测再安装，安装使用 `-y` 等非交互参数），执行期间的命令输出实时显示在终端中；结果面板显示任务、`$ 命令` 步骤（成功 / 失败 / 超时 / 已拦截）、输出摘要与最终中文回答，并支持「停止」。新增 `app\ssh_agent.py` 与 `POST /api/ssh/ai`、`POST /api/ssh/ai/stop`；全局同一时间仅允许 1 个 AI 任务（并发返回 409 `ssh_ai_busy`）；命令长度 ≤8000 字符、超时 5-600 秒、高风险命令（`rm -rf /`、`mkfs`、`dd` 写盘、`shutdown`/`reboot`/`poweroff`/`halt`、`init 0/6`、`format`、`diskpart`、删除系统盘、fork 炸弹）自动拦截；`run_command` 用起止标记定位输出并剥离回显与结束标记，超时发送 Ctrl+C；可在「设置」中关闭「允许模型执行命令」或调整最大工具调用轮数（1-30，默认 12）。
- **主机管理（三端同步）**：SSH 窗口新增「主机管理」弹窗，可预设多台主机（名称、分组、备注、主机、端口、用户名、认证方式、私钥路径、日志目录、信任新主机、自动保存日志；**绝不保存密码**），支持新增 / 编辑 / 保存 / 删除 / 连接所选 / 双击（原生列表双击）或点击「连接」直接连接；快速选择器改为「选择主机（点击直接连接）」，选中主机后自动填入并直接连接（已有会话先静默断开）；`ssh_connections.json` 新增可选 `group`（≤60）与 `note`（≤200）字段。
- **SSH 终端「设置」（三端同步 + 后端）**：新增 `data\ssh_settings.json` 与 `GET/POST /api/ssh/settings`（并随 `/api/ssh/status` 返回），集中管理默认设置：终端字号（10-20，默认 13，立即应用到当前终端；Web 用 `--ssh-font-size` / `--ssh-line-height` 变量，Tk 约 `font_size*0.75` pt，原生 `SetTerminalFontSize` 约 `font_size*0.8` pt）、新建连接默认自动保存终端日志、默认日志目录、首次连接默认信任新主机指纹、允许模型在 SSH 会话中执行命令、模型最大工具调用轮数（1-30）。弹窗同时给出完整说明：**「已保存的连接」= 本机管理端数据目录 `data\ssh_connections.json`（由本程序维护）；`~/.ssh/config` = 本机（运行管理端的这台电脑）当前 Windows 用户的 OpenSSH 客户端配置文件 `C:\Users\<用户名>\.ssh\config`（即 `%USERPROFILE%\.ssh\config`），不是远程主机上的文件**；选择其中 Host 条目只读取 HostName / User / Port / IdentityFile 预填连接信息，不会读取远程主机的 `~/.ssh/config`。另含日志文件命名 / 格式 / 不记录密码、AI 执行规则与安全提示、选区 / 导出 / 滚动条操作说明。
- **测试**：`tests\ssh_terminal_test.py` 新增设置默认值 / 钳制 / 持久化、group/note 往返与截断、`run_command` 起止标记 / 超时 / 中断后复用、危险命令拦截、HTTP `/api/ssh/settings`、`/api/ssh/ai` 端到端（mock 模型调用 `ssh_exec` 执行 `echo ITEXE-AI-OK`）/ 禁用开关 / 409 互斥 / 停止与 v3.0.29 三端静态检查；`tests\desktop_test.py` 更新为 182 项检查（新增设置弹窗、主机管理、鼠标选区复制、导出文本、AI 助手结果面板、快速选择器自动连接）；原生回归 `dialogs` 新增 SSH 设置 / 主机管理弹窗断言（`ssh-terminal.png` / `ssh-settings.png` / `ssh-hosts.png`）；`tests\webview2_test.py` 覆盖设置 / 主机管理 / 键盘输入 / 拖选复制 / 导出 Blob（BOM+CRLF）/ AI 助手 / 日志 / 预设主机与快速选择器直接连接；`tests\mock_llm.py` 新增 `ssh_exec` 模拟分支，`tests\fake_ssh.py` 新增 echo / sleep / command -v rz / install -y rz 模拟。
- 三端版本号同步更新为原生 `v3.0.29`、桌面版 `v1.19`；`dist\data\` 真实数据与历史安装包（含 v3.0.28 安装包、v1.18 zip）保持不动。

### v3.0.28 原生管理端安装版（历史版本，WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.28.exe` 为 v3.0.28 原生管理端历史安装包（保留备查，最新版为 v3.0.42），沿用原安装标识及数据目录。旧 v3.0.27 及更早版本安装包全部保留。该版本优化 SSH 终端左侧栏并新增自动保存终端日志，同时调换主界面左侧栏「退出程序」与「远程审计」按钮位置：

- **SSH 终端左侧栏优化（三端同步）**：原生 SSH 终端左侧栏改为 `FlowLayoutPanel` 自动堆叠 + 纵向滚动布局，字段标题按控件首选高度随 DPI/字体缩放，圆角输入壳保持自身高度，彻底消除固定行高造成的文字裁切、下拉框重叠与「连接」按钮被拉伸为整块高度的问题；左栏加宽至 328px 并收紧字段间距（主机 / 端口·用户名 / 认证方式 / 密码 / 私钥文件 + 浏览 / 信任新主机 / 快速填入 / 保存连接·删除 / 自动保存日志 / 日志目录 + 浏览 / 日志与 OpenSSH 说明 / 紧凑「连接」按钮）；连接按钮收紧为 108×34px 并配「密码不保存 · 连接信息仅存本机」说明；长路径与说明文字自动换行并随滚动条出现重新计算宽度。Web 端 SSH 弹窗左侧栏同步收紧底部栏与紧凑连接按钮、长说明自动换行；Tk 端连接卡片新增日志选项行并同步提示文案。
- **自动保存 SSH 终端日志（三端 + 后端）**：三端 SSH 连接表单新增「自动保存终端日志（.log）」复选框与「日志保存目录」输入框（原生/Web 提供目录选择，Tk 提供「浏览…」及默认禁用状态联动）；默认目录 `data\ssh_logs`，文件名为 `<被连接的IP/主机>-YYYYMMDD-HHMMSS.log`（同一秒重复连接自动追加 `-2` 序号，主机名做文件系统安全化，如 `192.168.1.20-20261225-093000.log`）；日志为终端纯文本快照（UTF-8 BOM + CRLF），连接期间节流写入、退出/关闭时最终写入并做安全兜底不把本次连接密码写入日志；`/api/ssh/open` 接收 `save_log` / `log_dir` 并返回 `log_path`，`/api/ssh/status` 返回默认 `log_dir`，`/api/ssh/connections/save` 持久化 `save_log` / `log_dir`（仍不含密码）；界面显示「正在记录终端日志：…」/「已保存终端日志：…」完整路径。
- **主界面左侧栏按钮调换（三端同步）**：原生 / Web 左侧栏第二行改为「SSH 终端 / 远程审计」，第三行改为「退出程序 / 清理报告记录」；Tk 左侧栏第三行改为「退出程序 / 清理报告记录」，底部整行改为「远程审计」。
- **测试**：`tests\ssh_terminal_test.py` 覆盖 70 项检查（新增默认日志目录、文件名安全化与格式、日志 BOM 与 CRLF、密码不入日志、保存连接日志字段往返、HTTP 会话日志落盘与三端静态检查）；`tests\desktop_test.py` 更新为 167 项检查（新增 SSH 日志选项默认状态/目录启用联动、日志文件创建与路径提示、日志内容与不含密码、保存连接日志字段、断开后已保存提示及按钮调换断言）；原生回归新增 SSH 弹窗左侧栏无重叠/无裁字/输入框不被标题遮挡/连接按钮尺寸断言与左侧按钮调换断言；`tests\webview2_test.py` 新增按钮位置断言与 SSH 自动保存日志端到端检查。
- 三端版本号同步更新为原生 `v3.0.28`、桌面版 `v1.18`；`dist\data\` 真实数据与历史安装包（含 v3.0.27 安装包、v1.17 zip）保持不动。

### v3.0.27 原生管理端安装版（WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.27.exe` 为 v3.0.27 原生管理端历史安装包（保留备查，最新版为 v3.0.42）。该版本移除远程桌面、新增 SSH 终端并优化界面视觉：

- **移除远程桌面**：管理端（原生 / Tk / Web）与客户端全面移除远程桌面功能——删除远程桌面窗口、侧栏入口与客户端授权弹窗，移除 `desktop_stream` / `desktop_capture` / `desktop_input` RPC 与 `POST /api/remote/desktop/*` HTTP 接口，删除 `app\desktop\screen.py`、`app\desktop\remote_desktop.py`、`windows_native\RemoteDesktop.cs`；原「远程桌面」按钮统一改为 **「SSH 终端」**。
- **新增 SSH 终端（三端）**：原生 / Tk / Web 管理端点击侧栏「SSH 终端」打开终端窗口，使用 Windows 自带 OpenSSH（`C:\Windows\System32\OpenSSH\ssh.exe`）连接远程设备；预填当前选中设备的主机地址与名称，支持密码 / 私钥 / SSH Agent 认证、自动读取 `~/.ssh\config` 主机、保存常用连接（`data\ssh_connections.json`，**绝不保存密码**）、信任新主机（`StrictHostKeyChecking=accept-new`，可关闭）；基于 Win32 ConPTY + 自研 VT 终端屏幕模拟（纯标准库、零第三方依赖），支持 ANSI 16/256/真彩色、中文宽字符、回滚历史、键盘输入与粘贴、Ctrl+Shift+C 复制、命令栏输入、清屏、断开与重连；新增 `GET /api/ssh/status`、`POST /api/ssh/open|input|resize|close`、`GET /api/ssh/read` 与 `POST /api/ssh/connections/save|delete`。
- **界面视觉优化（三端同步）**：导出报告弹窗移除绿色「单」「全」图标块，统一为圆角卡片 + 圆角范围下拉 + 底部按钮布局；主界面模型选择弹出项重做为圆角卡片（模型名称 + 接口/模型副标题 + 圆形勾选当前项 + 底部「管理模型」）；左侧「诊断设备」搜索框改为圆角输入框配放大镜图标，分组筛选改用圆角下拉（`RoundedSelect` / 自绘圆角下拉），「管理分组」等按钮高度与圆角统一，模型按钮带下拉箭头。
- **测试**：新增 `tests\ssh_terminal_test.py`（VT 终端屏幕模拟 / 连接配置 / ConPTY 会话与密码自动应答 / HTTP SSH 接口 / 三端静态检查）与 `tests\fake_ssh.py`，移除 `tests\remote_desktop_test.py`；`tests\desktop_test.py` 更新为 163 项检查并新增 SSH 终端窗口端到端验证。
- 三端版本号同步更新为原生 `v3.0.27`、桌面版 `v1.17`；`dist\data\` 真实数据与历史安装包保持不动。

### v3.0.26 原生管理端安装包（历史版本，已由 v3.0.27 取代）

`dist\Windows AI助手-Setup-3.0.26.exe` 为 v3.0.26 原生管理端历史安装包，保留备查。该版本曾把远程桌面升级为持久流式传输（RPC `desktop_stream` 与 HTTP `POST /api/remote/desktop/*`）；**v3.0.27 起远程桌面功能已整体移除**，由「SSH 终端」替代，旧安装包不再作为当前推荐版本。

### v3.0.25 原生管理端安装版（WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.25.exe` 为 v3.0.25 原生管理端安装包，沿用原安装标识及数据目录。旧 v3.0.24 及更早版本安装包全部保留。该版本完成三项体验与远程协助能力升级：

- **远程命令确认按连接限次**：手动命令行在远程设备上执行的「远程命令确认」弹窗新增复选框 **「本次连接不再提示」**（默认不勾选）。不勾选时每次远程命令都会提醒；勾选并确认后，本次连接内不再提示；重连、断开、删除设备或重新连接后重新提示；高风险命令的二次确认保持独立不变。原生管理端、Tk 管理端与 Web 管理端三端同步。
- **原生命令行输出按钮修复**：修复命令输出区域右上角 3 个按钮显示为纯白无字的问题（圆角按钮此前固定白色底而按钮文字为浅色），改为深色按钮样式并补齐可见文字与悬停 / 禁用态：**复制输出 / 保存输出 / 清空输出**（附工具提示）。
- **远程桌面（已在 v3.0.27 移除）**：v3.0.25 曾新增左侧栏「远程桌面」入口与桌面查看 / 控制能力；v3.0.27 起整体移除并由「SSH 终端」替代。
- 三端版本号同步更新为原生 `v3.0.25`、桌面版 `v1.15`；`dist\data\` 真实数据与历史安装包保持不动。

### v3.0.24 原生管理端安装版（WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.24.exe` 为 v3.0.24 原生管理端安装包，沿用原安装标识及数据目录。旧 v3.0.23 及更早版本安装包全部保留。该版本完成多项稳定性、安全与体验优化：

- **客户端认证限流与信任移除**：协助端同一来源（IP）认证失败按来源临时限流 60 秒，仅限制该来源、不自动退出客户端，界面新增「解除认证限制」与 `auth_locked` 状态；管理端三端统一设备状态文案「对方已移除信任」（`pair_denied` 优先判定），提示对方在客户端「信任管理」恢复允许后重连。
- **远程审计日志**：三端支持读取 `.1～.3` 轮转文件、按时间范围 / 设备 / 事件筛选、分页加载更多、导出 CSV / JSON、自动刷新；清空日志同时清理轮转文件，日志轮转说明文案同步修正。
- **执行前快照**：统一「执行前快照」语义（仅包含修改方案、机器信息与设备状态清单，不包含注册表或文件本体）；三端详情展示快照路径与文件清单，并可一键打开快照目录。
- **手动命令行**：高风险命令复用 `fixes.lint_commands`（服务端返回 `requires_confirm`，`force` 二次确认后才执行，文案突出目标设备与权限）；输出支持复制 / 保存 / 清空，输入框上下键翻阅历史命令，执行中按钮切换为「停止」调用 `POST /api/command/stop` 按 `request_id` 取消并展示耗时 / 退出码 / 提权 / 取消状态。
- **恢复上次对话与并发保护**：三端启动时通过 `GET /api/chat/history` 恢复上次对话并提示可用「新会话」清空；同一时间只允许一个 `/api/chat` 请求（重复返回 409 `chat_busy`），排查进行中 `/api/chat/reset` 也返回 409。
- **异常恢复与损坏隔离**：启动调用 `fixes.recover_interrupted()` 将遗留的执行中 / 还原中记录标为失败并写入中断说明；损坏 JSON 隔离为 `.corrupt-时间戳` 并记录 `data_recovery.json`，`state.ensure_schema()` 写入 `data_schema.json`，新增 `GET /api/recovery`、`POST /api/recovery/clear`。
- **报告按设备统计与清理**：报告条目写入 `device_id` 并按设备分组（兼容旧条目），支持 `since` / `until` 时间范围；新增 `GET /api/report/summary`，三端报告弹窗按设备 / 时间显示统计摘要并支持按当前设备或全部范围清理（`POST /api/report/clear` 支持 `device_id` / `device` / `since` / `until`）；Tk 导出后记录最近导出位置并可一键打开。
- **数据维护与缓存优化**：新增 6 项保留策略（旧备份 / 截图 / 主机信息各自天数与至少保留数量）持久化到 `POST /api/maintenance/policy`；维护弹窗按临时文件 / 旧截图 / 主机信息 / 轮转超限日志 / 旧备份分类预览与清理，执行中禁用按钮；启动清理孤立 `history_images`；新增状态 / 设备 / 信任 / 维护统计缓存、紧凑原子写入、未变更跳过写盘与心跳节流。
- **操作记录增强**：三端操作记录支持搜索与状态筛选、复制详情 / 复制指令、打开快照目录、展示耗时 / 提权 / 退出码；清空 / 删除确认说明同步为保留执行前快照。
- 三端版本号同步更新为原生 `v3.0.24`、桌面版 `v1.14`；`dist\data\` 真实数据与历史安装包保持不动。

### v3.0.23 原生管理端安装版（WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.23.exe` 为 v3.0.23 原生管理端安装包，沿用原安装标识及数据目录。旧 v3.0.22 及更早版本安装包全部保留。该版本完成 5 项体验与性能优化：

- **操作记录状态颜色修复**：原生管理端操作记录徽标按状态映射颜色——待确认（琥珀）、执行中 / 还原中（蓝）、已执行成功 / 已还原（绿）、执行失败 / 还原失败（红）、已跳过（灰），与 Tk 版、Web 版一致。
- **新会话语义与报告记录保护**：三端「清屏」改为「新会话」，只清空当前对话与历史并换新会话标识，累计导出报告记录、修改方案与操作记录全部保留；导出报告入口新增「清理累计报告记录」并二次确认（后端拆分 `POST /api/chat/reset` 与 `POST /api/report/clear`）。
- **数据维护统计与清理确认**：三端展示总占用、主体数据（会话 / 报告 / 方案 / 设备等）、备份占用、临时文件、截图目录、主机信息报告与运行日志完整分类及主体数据明细；清理前先调用 `POST /api/maintenance/preview` 统计并列出将清理的内容与保留策略再次确认；原生管理端补齐旧备份保留天数与数量输入（默认 90 天 / 至少保留最近 50 个），业务数据不受清理影响。
- **远程审计与客户端信任管理**：管理端（原生 / Tk / Web）新增远程审计日志查看、按事件类型与设备筛选及清空入口（复用 `GET/DELETE /api/remote/audit`）；客户端新增「信任管理」，展示当前配对码下已信任的管理端，支持移除（拒绝其连接，自动配对不会再次放行）与恢复允许。
- **历史存储优化与隐藏时暂停轮询**：`app\state.py` 增加会话历史内存缓存、文件签名失效检测、紧凑 JSON 原子写入并在内容未变时跳过写盘；`app\agent.py` 改为批量落盘（用户消息后写入一次，结束 / 取消 / 失败 / 异常时统一持久化）；Tk 管理端窗口收纳到托盘或最小化时暂停方案与设备轮询，恢复后立即刷新一次。
- 三端版本号同步更新为原生 `v3.0.23`、桌面版 `v1.13`；`dist\data\` 真实数据与历史安装包保持不动。

### v3.0.22 原生管理端安装版（WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.22.exe` 为 v3.0.22 原生管理端安装包，沿用原安装标识及数据目录。旧 v3.0.21 及更早版本安装包全部保留。该版本统一托盘右键菜单样式：

- **托盘右键菜单改为 Windows 原生系统菜单**：安装版原生管理端与客户端均不再使用自绘白色圆角卡片菜单，改用 `CreatePopupMenu` + `TrackPopupMenuEx` 原生系统菜单（打开主界面 / 分隔 / 帮助 / 关于 / 分隔 / 退出），与 `dist\Windows AI助手-管理端.exe`（Tk 版管理端）的托盘右键菜单完全一致，自动跟随 Windows 主题、系统圆角与 DPI 缩放。
- 客户端（`Windows AI助手-客户端.exe`）移除自绘托盘菜单回调，与 Tk 管理端共用同一套 `TrayIcon` 原生系统菜单路径；托盘菜单项、默认项、帮助/关于/退出行为保持不变。
- 三端版本号同步更新为原生 `v3.0.22`、桌面版 `v1.12`；`dist\data\` 真实数据与历史安装包保持不动。

### v3.0.21 原生管理端安装版（WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.21.exe` 为 v3.0.21 原生管理端安装包，沿用原安装标识及数据目录。旧 v3.0.20 及更早版本安装包全部保留。该版本聚焦数据维护界面优化、默认直连与顶部按钮状态样式：

- **数据维护窗口优化与打开数据目录**：原生管理端、Tk 版与 Web 版统一重做数据维护界面：占用统计改为 2×2 卡片（标题弱化、数值加粗），保留策略放入信息提示卡，操作按钮分组对齐并收紧弹窗高度与留白，修复此前统计区域和底部大片空白问题；新增「打开数据目录」按钮，可一键在资源管理器打开 `data` 目录（后端新增 `POST /api/maintenance/open-data-dir`，固定只打开当前数据目录）。
- **远程协助默认直接连接**：取消首次连接需被协助方在客户端弹窗点击「允许连接」的确认流程。合法配对码通过 HMAC-SHA256 签名与时间戳/nonce 防重放校验后，Python 客户端与 PowerShell 协助脚本会自动把管理端 `client_id` 加入当前配对码的信任列表并直接放行；仍按配对码指纹隔离信任记录，更换配对码后旧信任自动失效，并继续记录自动配对与远程操作审计日志。管理端兼容旧版协助端的确认握手。
- **主界面顶部切换按钮状态样式**：原生管理端顶部的「大字」按钮开启时使用与「对话排查」一致的浅绿选中背景色与绿色文字，关闭大字模式后恢复白底；左右侧栏的收起按钮同步在收起时显示选中背景色、展开时恢复白底，并随界面偏好保存状态。三端版本号同步更新为原生 `v3.0.21`、桌面版 `v1.11`。
- 兼容说明：本轮协议签名格式不变，v3.0.20 管理端与 v1.10 客户端可继续互通；旧版 v1.09 客户端 exe 与旧 PowerShell 协助脚本仍不能连接 v3.0.21 管理端。`dist\data\` 真实数据与历史安装包保持不动。

### v3.0.20 原生管理端安装版（WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.20.exe` 为 v3.0.20 原生管理端安装包，沿用原安装标识及数据目录。旧 v3.0.19 及更早版本安装包全部保留。该版本聚焦安全加固、对话控制、运行数据清理与版本单一来源：

- **远程协助安全加固**：默认配对码保持为本机主网卡 MAC 地址；所有管理端请求升级为 v2 协议，使用基于配对码的 **HMAC-SHA256 请求签名**（覆盖请求 id、方法、时间戳、随机 nonce、稳定管理端 `client_id` 与参数），协助端校验 ±300 秒时间戳并缓存 nonce 拒绝重放；首次连接时被协助方在本机客户端弹窗点击「允许连接」后才会放行，未配对管理端无法调用业务方法，已配对列表按当前配对码持久化（更换配对码后自动失效）；管理端写 `data\remote_audit.log`，客户端与 PowerShell 协助脚本写 `agent_audit.log`，记录配对请求/允许/拒绝、认证失败、锁定与远程操作摘要（幂等心跳不刷屏）。Python 协助端与 PowerShell 协助脚本（`remote_agent\pc_remote_agent.ps1`、脚本包与使用说明）已同步实现。
- **API Key 保护与 Web 本机接口保护**：`data\config.json` 中 `llm.api_key` 与 `models[*].api_key` 使用 **Windows DPAPI** 加密保存（前缀 `dpapi:v1:`，旧明文配置首次读取自动迁移；非 Windows/DPAPI 不可用时回退 `plain:v1:`）；`/api/config`、`/api/desktop/init`、PUT 配置及测试连接响应只返回固定掩码 `********` 并附 `api_key_set`，日志/错误/报告自动脱敏；前端回传掩码保存或测试连接时按模型 id 回填真实密钥。Web 独立模式启动生成随机会话令牌（或读取 `ITEXE_WEB_TOKEN`，至少 16 位），写入 `data\web_token` 并自动打开 `/?token=...`；校验 Host 仅允许 `127.0.0.1:<port>` / `localhost:<port>`、校验 Origin 同源，通过 HttpOnly + SameSite=Strict Cookie 与 `X-ITEXE-Token` 头保护接口，index.html 注入 meta 令牌与 CSP。
- **对话停止生成与失败重试**：Web、Tk、原生管理端在流式生成期间把发送按钮切换为「停止生成」，点击后调用 `/api/chat/stop` 通过取消事件中止上游模型请求（含退避等待中）并保留已输出内容，历史与报告保存部分回答并标记 `cancelled`；`/api/chat` 支持 `request_id` 与 `retry:true`。超时、429、5xx 自动指数退避重试（最多 2 次，0.6s→1.5s，429 尊重不超过 5 秒的 Retry-After），参数降级不占重试次数；错误分类为 `auth` / `not_found` / `rate_limit` / `timeout` / `server` / `network` 等，事件带 `kind/retryable/status_code`；三端失败提示均提供「重试上一条」，重试不重复追加用户消息、不重复写报告。
- **运行数据清理**：`server.log`、远程/协助端审计日志按 2MB × 3 份自动轮转；服务启动时自动清空 `data\tmp` 并按 30 天 / 最近 300 张保留策略清理旧截图；新增 `GET /api/maintenance`、`POST /api/maintenance/cleanup`、`GET/DELETE /api/remote/audit`；三端「模型设置」底部新增「数据维护…」入口，可查看备份、临时文件、截图、日志占用，并一键清理旧备份（默认保留最近 50 个与 90 天内，待确认/执行中/还原中方案的备份始终保留）或清理临时文件/旧截图/日志。
- **版本号单一来源与 dist 后端自动同步**：新增根目录 `version.json`（`{"native":"3.0.20","app":"1.10"}`）作为唯一版本源；`app/__init__.py` 优先读取它并保留同值回退；`tools/build_native.py` 自动生成 `build/NativeVersion.g.cs`（`BuildInfo.Version` / AssemblyVersion / FileVersion）与 `build/native_version.iss`，`packaging/native.iss`、`Program.cs` 不再手写版本；`tools/version_sync.py` 自动生成 PyInstaller 版本资源与模板 User-Agent，并校验版本一致性及 `dist\原生管理端\backend` 与源码（`server.py`、`version.json`、`app`、`web`、`remote_agent`）逐文件同步；`build_native.py` 的 host-only 开发构建也会自动同步 dist 后端，构建结束强制校验。
- 兼容说明：旧版 v1.09 客户端 exe 与旧 PowerShell 协助脚本使用明文 `code` 协议，不能连接 v3.0.20 管理端；请重新导出本轮构建的 `dist\Windows AI助手-客户端.exe`（约 1.10）或新脚本。`dist\data\` 真实数据与历史安装包保持不动。

### v3.0.19 原生管理端安装版（WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.19.exe` 为原生管理端安装包，沿用原安装标识及数据目录。管理端由 x64 WinForms、Direct2D/DirectWrite 绘制的卡片列表和欢迎区、Windows 原生 RichEdit 对话控件、WIC 图片缩放与嵌入式 Python 后端组成，无需 WebView2 运行时。旧 v3.0.18、v3.0.17、v3.0.16、v3.0.15、v3.0.14、v3.0.13、v3.0.12、v3.0.11、v3.0.10、v3.0.9、v3.0.8、v3.0.7、v3.0.6、v3.0.5、v3.0.4、v3.0.3、v3.0.2、v3.0.1、v3.0 和 v2.0.2 安装包可用于回退，客户端仍是 `dist\Windows AI助手-客户端.exe`。

- v3.0.19 修复模型设置新增残留与侧栏按钮对齐：① 模型设置点击「新增」时不再沿用上一个模型的配置：接口地址、API Key、模型名称、User-Agent 全部清空，温度（0.2）、最大输出 tokens（3072）、最大上下文 tokens（128000）、超时（120 秒）、最大分析轮数（0）与推理强度（默认）重置为默认值，光标自动定位到接口地址输入框，底部提示更新为空白配置说明；Tk 版与 Web 版同步修正；② 左侧栏底部「获取客户端 / 模型设置」「导出报告 / 退出程序」与右侧栏底部「批准并执行 / 跳过 / 一键还原」「刷新 / 完整方案 / 清空记录」两行按钮改为等宽等高网格对齐（`EqualBar` 等宽列 + 38px 固定行高），上下两行左右边缘严格对齐，消除原先按内容宽度排布与百分比取整导致的错位；③ 新增 `settings-new-model.png` 预览以及模型新增字段清空、生成参数重置、左右侧栏按钮等宽对齐回归断言。
- v3.0.18 优化确认弹窗底部留白、完整方案导出与多模型配置：① 确认/提示弹窗底部留白收紧：修复 `SurfaceDialog` 固定最小高度 180px 把短提示窗撑高、导致按钮下方出现大片空白的问题；`ShowNotice` 允许按内容实际高度收紧（最小 110px），按钮下方仅保留 8px 留白、说明卡片与按钮间距 8px，「清空操作记录」「删除操作记录」「退出程序」等确认/提示窗口同步更紧凑；② 操作记录「完整方案」窗口新增「导出方案」按钮：可把完整方案导出为 Markdown 文件（包含状态、执行设备、时间、退出码、故障说明、修复思路、修改指令、可自动还原命令、还原说明、修改前备份、安全校验、执行/还原输出），默认文件名 `修改方案_<标题>_<时间>.md`，使用 UTF-8 BOM + CRLF；③ 模型设置支持添加多个自定义模型：新增「已添加模型」下拉框与「新增 / 删除」按钮，每个模型独立保存接口地址、API Key、模型名称、User-Agent、温度、最大输出 tokens、最大上下文 tokens、推理强度、超时与最大分析轮数；`data/config.json` 新增 `models` 列表与 `active_model_id`，`llm` 始终是当前启用模型的生效配置（兼容旧配置和旧接口）；主界面顶部模型按钮改为模型切换菜单，列出全部已添加模型并勾选当前模型，点击即可自由切换，菜单底部「管理模型…」可打开模型设置；Tk 桌面版与 Web 版同步支持多模型设置与顶栏切换；④ 新增/更新回归断言：确认弹窗按钮底部留白、`fix-detail.png` 与导出的 Markdown 文件、`settings.png` 多模型下拉/新增/删除、后端多模型保存/切换/独立参数/持久化与保护逻辑。

### v3.0.18 原生管理端安装版（WinForms + Direct2D / DirectWrite + Python）

`dist\Windows AI助手-Setup-3.0.18.exe` 为原生管理端安装包，沿用原安装标识及数据目录。管理端由 x64 WinForms、Direct2D/DirectWrite 绘制的卡片列表和欢迎区、Windows 原生 RichEdit 对话控件、WIC 图片缩放与嵌入式 Python 后端组成，无需 WebView2 运行时。旧 v3.0.17、v3.0.16、v3.0.15、v3.0.14、v3.0.13、v3.0.12、v3.0.11、v3.0.10、v3.0.9、v3.0.8、v3.0.7、v3.0.6、v3.0.5、v3.0.4、v3.0.3、v3.0.2、v3.0.1、v3.0 和 v2.0.2 安装包可用于回退，客户端仍是 `dist\Windows AI助手-客户端.exe`。

- v3.0.18 优化确认弹窗底部留白、完整方案导出与多模型配置：① 确认/提示弹窗底部留白收紧：修复 `SurfaceDialog` 固定最小高度 180px 把短提示窗撑高、导致按钮下方出现大片空白的问题；`ShowNotice` 允许按内容实际高度收紧（最小 110px），按钮下方仅保留 8px 留白、说明卡片与按钮间距 8px，「清空操作记录」「删除操作记录」「退出程序」等确认/提示窗口同步更紧凑；② 操作记录「完整方案」窗口新增「导出方案」按钮：可把完整方案导出为 Markdown 文件（包含状态、执行设备、时间、退出码、故障说明、修复思路、修改指令、可自动还原命令、还原说明、修改前备份、安全校验、执行/还原输出），默认文件名 `修改方案_<标题>_<时间>.md`，使用 UTF-8 BOM + CRLF；③ 模型设置支持添加多个自定义模型：新增「已添加模型」下拉框与「新增 / 删除」按钮，每个模型独立保存接口地址、API Key、模型名称、User-Agent、温度、最大输出 tokens、最大上下文 tokens、推理强度、超时与最大分析轮数；`data/config.json` 新增 `models` 列表与 `active_model_id`，`llm` 始终是当前启用模型的生效配置（兼容旧配置和旧接口）；主界面顶部模型按钮改为模型切换菜单，列出全部已添加模型并勾选当前模型，点击即可自由切换，菜单底部「管理模型…」可打开模型设置；Tk 桌面版与 Web 版同步支持多模型设置与顶栏切换；④ 新增/更新回归断言：确认弹窗按钮底部留白、`fix-detail.png` 与导出的 Markdown 文件、`settings.png` 多模型下拉/新增/删除、后端多模型保存/切换/独立参数/持久化与保护逻辑。
- v3.0.17 优化确认/提示弹窗（尤其是「清空操作记录」）：① 重写 `ShowNotice` 排版：短消息与两段式确认不再因为包含换行就误判为长文本，改为紧凑的「主提示（墨色）+ 灰色说明」卡片，按实际文字高度自适应窗口高度并去掉大片空白、滚动条与初始全选蓝底高亮；只有真正超长或超过 320 字的文本才使用可滚动文本框，并在弹出时清除初始选区、将焦点移到按钮；② 「清空操作记录」主提示改为「确定清空 N 条已结束的操作记录吗？」，说明行改为「待确认、执行中和还原中的方案及已保存的备份文件会保留。」；多选删除确认同步改为「确定删除选中的 N 条操作记录吗？」等清晰表述；Tk 版清空/删除确认文案同步更新；③ 新增 `notice-clear-history.png`、`notice-delete-ops.png` 预览与窗口高度/卡片高度/无文本框/文案回归断言。
- v3.0.16 优化弹窗风格、模型设置、操作记录多选删除与对话输出排版：① 所有弹窗统一去掉顶部的绿色圆角图标块与重复粗体标题（窗口标题已写明功能名称），只保留紧凑的灰色说明行；模型设置、连接其他电脑、设备分组、分组新建/重命名、获取客户端、导出报告、修改方案详情、图片预览、帮助、关于、确认/提示等窗口同步收紧高度与留白；主界面左栏欢迎区的绿地白字「AI」品牌标识保持不变（Tk 版帮助/关于/确认窗口同步调整）；② 模型设置中的数值项（温度、最大输出 tokens、最大上下文 tokens、超时、最大分析轮数）去除上下调整箭头，改为直接输入并自动校验范围；Web 版同步隐藏数字输入框的浏览器微调箭头；③ 右栏「操作记录」支持多选与右键删除：卡片左侧显示多选框，可点击选择框或 `Ctrl` / `Shift` 点击多选，右键弹出「删除选中的 N 条记录 / 全选 / 取消选择」菜单；后端新增批量删除接口（仅删除选中且已结束的记录，待确认、执行中、还原中记录与备份文件始终保留）；Tk 版操作记录同步支持 `Ctrl` 点击多选与右键删除；④ 对话排查输出排版升级（借鉴 OpenCode / Codex）：Markdown 标题改为中性墨色并带细分隔线、正文柔和墨色与更舒适的行距、引用左侧竖线与弱化文字、有序/无序/嵌套/任务列表采用规范悬挂缩进、支持删除线与行内代码样式；围栏代码块改为原生自绘圆角深色卡片（`CodeCard`），显示语言标签并提供一键「复制」按钮，长行自动换行，随对话滚动同步定位；表格继续保持自然列宽与横向滚动。
- v3.0.15 优化安装信息、设备排序与弹窗留白：① 安装包新增 `AppPublisher=一颗种子`，可执行文件补充 `AssemblyCompany` / `AssemblyCopyright`，Windows 控制面板「程序和功能」中的发布者列不再空白；② 左栏「诊断设备」改为在线优先展示，多台在线按名称字母顺序排列（不区分大小写），离线设备排在后并按名称字母顺序排列，本机自助始终在最前，`list_devices` 探测缓存/并行探测先后不再影响排序；③ 托盘「帮助」改为按内容行数自适应窗口高度、收紧节标题与正文行距并完整显示全部帮助文字；「关于」信息行间距收紧；模型设置、连接其他电脑、设备分组分配、获取客户端、导出报告、新建/重命名分组等弹窗去掉多余底边空白，让说明文字紧贴内容；④ Tk 版托盘「帮助」「关于」同步收紧正文行距与前后留白。
- v3.0.14 修复对话排查与侧栏细节：① 远程/本机截屏新增空白帧检测：目标主机锁屏时 Windows 安全桌面禁止截屏，`CopyFromScreen` 只会得到纯黑/纯色空白位图；现在检测到整幅空白帧会直接返回「目标主机当前处于锁屏状态…请先解锁后再试」等明确错误，不再保存空白 PNG、不再在对话中显示大片空白缩略图，并提示模型如实说明锁屏、不要输出空白的「实测状态」或编造画面；② 右栏「暂无待确认的修改方案」与「暂无操作记录」空状态去掉上方装饰符号（◎ / ◇ 等）并收紧卡片高度；③ 操作记录新增清理机制：自动仅保留最近 200 条且不超过 90 天的历史记录（待确认/执行中/还原中的方案始终保留），右栏与 Tk 界面、Web 端新增「清空记录」按钮可手动清空已完成/已跳过/已还原记录（保留待确认方案与 `data\backups` 备份文件），新增 `DELETE /api/fixes/history` 接口；④ 修复左栏「诊断设备」顺序跳动：`list_devices` 原先会把命中探测缓存的设备排在前面、需要探测（或探测较慢）的设备追加到末尾，导致同一设备一会儿第 4、一会儿最后；现在严格按 `devices.json` 记录顺序返回，更新已有设备记录保持原位，只有新连接设备才追加到末尾；⑤ 退出程序等单行提示弹窗按文字行数动态收紧高度与内容卡片留白（如退出确认从 248px 收紧到约 190px），不再一行文字上下空旷。
- v3.0.13 优化对话 Markdown 表格在窄窗口下的排版（类 Codex）：① 不再把 RichEdit 表格按等宽列硬挤，改为原生自绘表格卡片（`TableCard`），按表头与所有单元格内容测量自然列宽，普通表格不再因窗口变窄而把说明文字挤成多行；② 窗口变窄时先分三档收紧列间距（24 → 13 → 6px），仍放不下时在表格底部显示横向滚动条，可拖动滑块、点击轨道定位，支持 Shift+滚轮与触摸板横向滚动，并在打开的表格上显示「复制表格」右键菜单；③ 仅当单个单元格内容超过列宽上限（420px）时才在该列内优雅换行（按空格/标点/中文边界自动折行），并正确计算多行行高；④ 表格外观对齐 Codex：去掉竖向网格线与外框，仅保留表头分隔线和行间浅色横线，表头加粗、正文常规，支持 Markdown 对齐语法与大字模式缩放；⑤ 表格作为浮层随 RichEdit 占位段落同步定位，滚动、窗口缩放、清屏、重新渲染与流式 Markdown 输出时自动移动/释放。
- v3.0.12 扩展附件格式并新增 OCR：① 扫描版/图片型 PDF 没有文本层（或文本层极少）时，自动调用 Windows 10/11 内置 OCR（`app\ocr.py` + `app\win_ocr.ps1`：`Windows.Data.Pdf` 逐页渲染 + `Windows.Media.Ocr` 识别），完全离线、不下载模型、不依赖 Office 或第三方 Python 库；识别结果在附件说明与提示词中标注「OCR 识别」并注明页数/引擎，文本层已有可靠内容时不会被 OCR 覆盖；② 可提取文本的附件扩充到 70 余种常见文本/源码/脚本/配置格式（`.py` `.js` `.ts` `.java` `.c` `.cpp` `.cs` `.go` `.rs` `.sql` `.ps1` `.bat` `.sh` `.toml` `.properties` `.env` `.xaml` `.rst` `.srt` `.diff` `.patch` 等），管理端、客户端与 Web 版文件选择同步；③ 旧版 `.doc/.xls/.ppt` 二进制格式仍提示另存为 `.docx/.xlsx/.pptx` 或 PDF（旧版 Office 需要专用二进制解析器或已安装 Office，当前保持轻量离线方案）；④ 附件卡片与「使用帮助」文案同步更新。
- v3.0.11 优化已上传附件与输入框底栏：① 上传后的附件改为类 opencode 的紧凑预览卡片（图片显示真实缩略图，Markdown / PDF / Word / Excel / PPT / 文本等文档显示对应类型色块图标、文件名与类型名称，右上角圆形 × 按钮移除；附件区随内容自动增高输入框，超过宽度可横向滚动）；② 「隐藏思考」改为 17px 圆角自绘复选框（选中为墨绿底白色对勾、悬停浅绿、更大字号），与圆形「+」按钮比例协调；③ 移除发送按钮左侧的「Enter 发送」提示文字，「↑ 发送」按钮靠右排布。
- v3.0.10 优化对话输入框与滚动体验：① 对话区向上滚动后，在底部居中显示类 Codex 的圆形向下箭头按钮，点击直接跳到最新消息，回到底部后自动隐藏（滚轮、滚动条、键盘滚动和消息更新都会实时刷新状态）；② 修复输入框圆角描边被白色内容矩形遮住四角导致线条断开的问题（同时修正命令行圆角输入卡）；③ 输入框占位提示改为「问点什么… 支持 Ctrl+V 粘贴图片或文件（Enter 发送，Shift+Enter 换行）」；④ 底栏移除「粘贴附件」按钮，原「＋ 添加文件」改为类 Codex 的圆形浅灰「+」按钮，仍可点击选择图片/文档并支持 Ctrl+V 或拖拽上传。
- v3.0.9 优化管理端「对话排查」的显示与输出格式：① 屏幕截屏、读取图片、图片附件以卡片形式显示，带内嵌缩略图（修正 RichEdit 仅支持 DIB 位图导致缩略图不显示的问题）、彩色类型标签（屏幕截屏/图片附件为浅绿，读取图片为浅蓝）、设备与远程标识、尺寸/大小/文件名、保存路径，以及浅绿芯片样式的「打开图片」「复制路径」可点击操作；② 一键体检「收集主机信息」保存的报告以琥珀色「主机信息报告」卡片显示，附「打开报告」「复制路径」按钮，与截图卡片和普通发现行区分；③ 「查看实测证据（N 项）」改为绿色链接加「展开/收起」芯片，展开后的证据项缩进分级显示；「重新检测」、思考过程「展开/收起」、待确认方案提示改为芯片/按钮风格；④ 移除 RichEdit 字库不支持的三角、刷新、圆点等特殊符号（此前显示为小方块），改为「展开/收起」等文字与芯片；⑤ 工具步骤改为「✓ 绿色标签 + 灰色摘要」层级，Markdown 标题改为主题绿并调整段落间距，鼠标移到可点击卡片/按钮上显示手型光标。
- v3.0.8 管理端托盘右键菜单改为自绘圆角卡片菜单（与客户端菜单一致：白色圆角卡片、柔和阴影、线性图标、36px 行高、分组分隔线、圆角浅绿悬停高亮，「打开主界面」墨绿、「退出」深红）；右侧「修改确认与还原」栏收起/展开改为与左栏一致的顶栏 `☰` 按钮（状态随界面偏好保存，按钮始终可见），移除面板内多余的 `×` 关闭按钮，点击顶栏绿色「修改确认与还原」按钮直接打开右栏并切到待确认列表。
- v3.0.7 精简客户端「使用帮助」：只保留连接与配对、远程协助、关闭与退出、安全提示四节，去掉详细参数与 MAC/VPN 等说明，并删除《使用说明.txt》引用（客户端独立发送时并不附带该文件）；帮助窗口相应收紧高度，一屏即可看完。
- v3.0.6 将管理端命令行页升级为类 Codex 的圆角命令输入卡（`PS>` 提示、无边框输入、管理员开关、`Enter 执行` 提示与「执行」按钮）与圆角深色输出卡片；导出报告弹窗收紧两张选项卡片与底部说明/按钮之间的空白；模型设置右侧说明补充「温度」作用（越低越稳定聚焦、适合排障分析，越高越发散多样、适合创意写作）；管理端与客户端托盘右键菜单升级为类 Codex 圆角卡片菜单（更大的圆角、分组分隔线、圆角浅绿悬停高亮）；客户端托盘「帮助」只保留客户端内容（连接信息、配对码、远程协助、管理员权限、关闭与托盘、安全提示）；客户端主窗口去掉连接信息标题前的绿底「连」图标，右下角按钮简化为「退出」。
- v3.0.5 将客户端（被控端）界面同步为管理端视觉风格：主窗口使用墨绿「AI」品牌区、圆角卡片与浅绿信息面板；帮助、关于、更换配对码/改用 MAC 配对码/重启提权等确认与提示窗口改用统一标题区、圆角卡片与操作栏，移除系统 messagebox；托盘右键菜单改为白底、线性图标、圆角浅绿悬停高亮（打开主界面墨绿、退出深红）的自绘菜单，托盘气泡提示文案与管理端统一。管理端 v3.0.4 的全部弹窗统一与类 Codex 输入框保持不变。
- v3.0.4 把全部弹窗统一为主界面 UI 风格：模型设置、连接其他电脑、设备分组与分配、获取客户端、导出报告、完整方案、图片预览以及提示/确认窗口均采用统一标题区、圆角卡片、字段输入壳与底部操作栏，并移除原生 MessageBox；对话输入框改为类 Codex 的圆角对话框，带占位提示与底部工具栏（添加文件、粘贴附件、隐藏思考、Enter 发送、发送按钮）。收集主机信息仍位于一键体检第二项。
- v3.0.3 统一管理分组、嵌套编辑确认弹窗、托盘菜单、使用帮助、关于与退出窗口的圆角样式、配色和字体。收集主机信息移动至系统健康总览之后。在测试构建中可运行 `python tests\native_regression.py dialogs` 检查模块顺序和弹窗操作，并生成界面预览。

- v3.0.2 保留 Direct2D 自绘控件的双缓冲，主窗口使用稳定的分层窗口表面。启动、最小化恢复和托盘恢复时，等待子控件完成布局与绘制、刷新桌面合成后再整体显示窗口，避免提前呈现尚未绘制的黑色表面。可使用 `python tests\native_restore_frames.py after --cycles 20`、`--maximized` 或 `--tray` 在真实桌面上重复采样恢复画面（需要 Pillow、NumPy 和可交互桌面）。

- 现有配置、设备、分组、历史记录、报告及修改备份保存在 `data`。升级优先保留已安装数据，首次安装可导入原便携数据；卸载默认保留数据。
- 原生列表按视口绘制，Markdown、表格、代码块和图片预览使用系统控件。缩略图按目标尺寸通过 WIC 解码，大图原文件可以查看或保存；WebP 预览依赖 Windows 的 WIC WebP 解码器（已在当前测试系统实测）。
- 本机诊断维持 Windows PowerShell 及原有安全校验。原生模式限制同时运行的本机 PowerShell 工作进程数量，远程探测不受此限制。系统诊断期间的外部工具峰值内存与管理端日常驻留内存均应单独记录。
- 构建 `python tools\build_native.py`；测试用管理端构建 `python tools\build_native.py --test-host --host-only`，并运行 `python tests\native_regression.py functional`、`stress`、`visual` 和 `python tests\native_benchmark.py`。测试程序只在专用测试构建中包含自动化入口，正式安装包不包含该入口。

### v2.0.2 管理端安装版（WinForms + WebView2 + Python）

`dist\Windows AI助手-Setup-2.0.2.exe` 为正式管理端安装包，使用 Inno Setup 用户级安装。它安装原生 WinForms 窗口、WebView2 前端、嵌入式 Python 后端与可独立发送的客户端 EXE。Windows 11 通常已有 WebView2 Runtime；若缺少，安装器使用随包携带的 Microsoft 引导安装器联网补齐。

- v2.0.1 在窗口最小化或托盘空闲 10 秒后启用 WebView2 低内存模式，恢复窗口或运行任务时自动恢复正常模式。延迟加载按需使用的后端模块，图片预览使用可回收的 Blob URL，HTTP 请求处理结束后立即释放附件请求体。
- v2.0.2 根据屏幕 DPI 为大型静态 PNG、JPEG 和 BMP 创建缩略图，串行处理解码并释放像素缓冲。点击图片按窗口尺寸预览，可选择查看完整分辨率的原图，发送模型时保留原始图片。`python tests\webview2_foreground_memory.py v2.0.2` 可复测连续 4K 图片对话的前台内存及原图显示。
- 长 Markdown 回复保留全部内容，只对视口外的段落和表格启用延迟绘制，减少大量回复的布局和渲染占用。使用 `--text` 可复测长回复与历史滚动。

- 管理端安装后默认从本机安装目录的 `data` 读取配置、设备、历史、报告和备份；首次安装时可导入旧版便携 `data` 文件夹，已有安装数据优先保留。卸载默认保留数据。
- `dist\Windows AI助手-客户端.exe` 仍是独立单文件客户端。`dist` 根目录中旧管理端 EXE 及旧免安装包留作 Tkinter 版本备用。
- 开发构建执行 `python tools\build_webview2.py`，需要 `build\webview2-sdk\sdk.nupkg`、`MicrosoftEdgeWebview2Setup.exe`、`build\python-runtime\python-embed.zip` 和 `build\inno\compiler\ISCC.exe`。构建目录不包含在发布包中。
- `python tests\webview2_test.py` 使用本地模拟模型和临时目录，验证实际 WebView2 管理端、独立客户端、审批、还原与窗口恢复。
