# Handoff 文档：Windows AI助手 v3.0.46 / v1.36

- **交接日期**：2026-12-27
- **版本**：原生管理端 `3.0.46`（WinForms + Direct2D/DirectWrite + Python 后端）／桌面版 `1.36`（Tk 管理端 + 独立客户端）
- **本轮主题**：笔记目录重命名 + 常用工具目标行显示修复（原生 / Tk / Web 三端同步）
- **最终验收**：`build\final_verify_v3046.log` → `TOTAL 107 FAILED 0`
- **工作目录**：`E:\ai-faq\opencode\itexe`（非 git 仓库，改动直接落盘）

---

## 1. 交付摘要

两项需求全部完成并发布：

1. **笔记目录重命名（三端同步）**：左侧目录树右键目录菜单新增「重命名目录」（原有的 在此新建笔记 / 新建目录 / 删除目录 保留）；输入新名称后同步重命名磁盘目录、刷新目录树，并更新其中笔记与子目录、当前打开笔记的保存路径、最近打开与标签 / 版本历史索引。根目录不可重命名，同名与非法字符校验与新建目录一致。后端新增 `app.notes.rename_folder()` 与 `POST /api/notes/rename-dir`。
2. **常用工具目标行显示修复（原生）**：修复常用工具页面「目标」输入框与右侧「浏览…」按钮显示异常、不完整的问题。根因是目标行容器 `TableLayoutPanel` 未设置高度时默认 100px，`SshSideField` 按该高度布局字段块并被外层 60px / 68px 行裁切；现将添加表单与「编辑常用工具」弹窗中的目标行容器均显式固定为 34px，输入框与按钮完整对齐显示。

### 当前最新产物（dist）

| 产物 | 大小（字节） | SHA-256 前 16 位 |
|---|---:|---|
| `dist\Windows AI助手-Setup-3.0.46.exe` | 27,687,353 | `3DD9F6A21488E498` |
| `dist\Windows AI助手-v1.36-免安装版.zip` | 29,032,498 | `3EBFFBA0B5F4A596` |
| `dist\Windows AI助手-v1.36-快速启动版.zip` | 43,628,330 | `68E9441C024229A3` |
| `dist\原生管理端\Windows AI助手-管理端.exe` | 591,872 | `C67C78CD4C6318AC` |
| `dist\原生管理端\Windows AI助手-客户端.exe` | 13,923,296 | `E2BCDC2AEE8B4C5F` |
| `dist\Windows AI助手-管理端.exe`（Tk） | 15,422,982 | `4BAC1673C0A3B13D` |
| `dist\Windows AI助手-客户端.exe`（Tk） | 13,923,296 | `E2BCDC2AEE8B4C5F` |

- 历史安装包（`Setup-3.0.45.exe` 及更早、`v1.35` 及更早 zip）全部保留。
- `dist\WebView2管理端\` 已重建并同步到 v3.0.46 源码。
- `dist\data\` 真实数据未改动：冻结哈希 `agent.json` `A07DE38462EFF97D`、`agent_audit.log` `22AE852085F152C3`、`agent_trust.json` `4352B8117B5F7D97`。
- 测试 exe（`dist\原生管理端\管理端回归测试.exe`、`dist\Windows AI助手-Setup-Native-Test.exe`）已清理。

---

## 2. 版本号与文档

- `version.json`：`{"native": "3.0.46", "app": "1.36"}`
- `app/__init__.py`：`_FALLBACK_VERSION = "1.36"`
- `tools/version_sync.py` 文档示例更新为 3.0.46 / 1.36
- `tools/build_native.py`：`GUIDE_RELEASE_NOTES` 顶部新增 v3.0.46 四行（功能 / 后端 / 测试 / 版本）
- `README.md`：顶部简介改 v3.0.46 / v1.36；新增 `### v3.0.46 原生管理端安装版（WinForms + Direct2D / DirectWrite + Python）` 章节；v3.0.45 章节标为历史版本
- `dist\使用说明.txt`：标题改 v1.36；顶部新增「v1.36 更新（原生管理端 v3.0.46：笔记目录重命名 / 常用工具目标行显示修复，原生 / Tk / Web 三端同步）」段落

---

## 3. 代码改动清单

### 3.1 后端（Python，零第三方依赖）

- **`app/notes.py`**：新增 `_migrate_folder_meta(old_dir, new_dir)`，目录重命名后把其下所有笔记的标签 / 最近打开 / 版本历史索引迁移到新目录前缀；新增 `rename_folder(rel_dir, new_name)`：根目录不可重命名，校验目录名称（空 / 非法字符 / 以点开头）、目标不存在、同名目录；支持同父目录内改名、嵌套子目录与幂等同名返回；返回 `{"ok": True, "dir": new_rel, "old_dir": rel, "folders": [...]}`。
- **`server.py`**：`_api_notes_post` 新增 `POST /api/notes/rename-dir`（`dir` + `new_name`），返回结果附带最新 `tree`；400 / 404 语义与 delete-dir / mkdir 一致。

### 3.2 原生管理端（`windows_native/`，C# 5）

- **`NotesDialog.cs`**：`NotesTree.BuildMenuItems` 目录分支新增「重命名目录」菜单项（图标 `rename`，`rename-folder` 动作）；`HandleTreeActionAsync` 分发到 `RenameFolderAsync`；新增 `ReplaceDirPrefix` 与 `RenameFolderAsync(string dir)`（`owner.Prompt` 输入新名称 → `POST api/notes/rename-dir` → 同步 `currentDir` / `currentPath` / `recentPaths` 前缀 → `ApplyTree` + 树选中 + 状态栏显示）。
- **`QuickTools.cs`**：`targetRow` 与 `editTargetRow` 创建时显式 `Height = 34`；把编辑弹窗构建抽取为 `BuildEditDialog(...)`（C# 5 兼容，不使用 out 参数捕获 lambda），为编辑「浏览…」按钮补 `AccessibleName = "编辑浏览选择程序或文件"`，新增 `BuildEditDialogForTest(...)` 测试钩子。
- **`RegressionDialogs.cs`**：`VerifyNotesDialog` 更新目录右键菜单断言为 `在此新建笔记 / 新建目录 / 重命名目录 / 删除目录`，新增目录重命名端到端（输入新名称 → 磁盘目录、笔记文件、目录树同步 → 当前笔记 Ctrl+S 保存到新路径 → 删除笔记与改名后目录）；`VerifyQuickTools` 新增添加表单与编辑弹窗目标行 /「浏览…」按钮高度 34px 与宽度断言；日志新增 v3.0.46 PASS 行。

### 3.3 Tk 桌面端（`app/desktop/`）

- **`notes_window.py`**：目录右键菜单新增「重命名目录」；新增 `rename_folder(target_dir)`（`simpledialog.askstring` 输入新名称 → `notes.rename_folder` → 同步当前目录 / 当前笔记路径 / 折叠状态前缀 → `refresh_tree` + 标题刷新 + 提示）；根目录不可重命名，空名称与同名提前处理。

### 3.4 Web 管理端（`web/`）

- **`app.js`**：新增 `notesReplaceDirPrefix(value, oldDir, newDir)`；新增 `notesRenameFolder(dir)`（`notesOpenInput('重命名目录', '', oldName)` → `POST /api/notes/rename-dir` → 同步 `notesState.dir` / `notesState.path` / `notesState.collapsed` 前缀 → `notesAfterTreeChange` + 标题刷新 + toast）；`notesTreeMenuAt` 目录分支新增「重命名目录」菜单项。

---

## 4. 测试

- 新增 `tests/v3046_test.py`：版本 / 文档、`rename_folder` 单测（目录 / 子目录 / 标签 / 最近打开 / 版本历史迁移与全部校验）、`/api/notes/rename-dir` 成功与错误处理、三端静态锚点、QuickTools 目标行 34px 锚点、C# 5 语法约束、字面量禁用词、禁用词 / 缺字字符与编码检查。
- 适配：`tests/v3042_test.py`、`tests/v3043_test.py`、`tests/v3044_test.py`、`tests/v3045_test.py` 版本断言升级为 3.0.46 / 1.36。
- 扩展：`tests/desktop_test.py`（Tk 目录右键重命名，目录 / 笔记 / 当前路径 / 树节点同步）；`tests/webview2_test.py`（Web 目录右键重命名端到端，输入弹窗默认值 / 新名称 / 目录树与磁盘 / 当前笔记标题）。
- 原生回归 `dialogs`：目录重命名与常用工具目标行 / 编辑弹窗布局断言。

---

## 5. 构建与验收结果

- 构建：`build_exes_v3046.py`（PyInstaller 管理端 / 客户端 v1.36）→ `tools/build_native.py`（原生宿主 + 安装器，生成 `Setup-3.0.46.exe`）→ `tools/pack_release.py`（`v1.36-免安装版.zip`）→ `tools/build_fast.py`（`v1.36-快速启动版.zip`）→ `tools/build_webview2.py --skip-installer`（WebView2 宿主 + 后端同步），全部成功（`build\build_exes_v3046.log`、`build\build_native_v3046.log`、`build\pack_release_v3046.log`、`build\build_fast_v3046.log`、`build\build_webview2_v3046.log`）。
- 后端 / 静态测试（`build\*_v3046.log`）：`v3046_test` 23 项、`v3045_test` 28 项、`v3044_test` 48 项、`v3043_test` 64 项、`v3042_test` 19 项、`v3041_test` 21 项、`v3040_test` 26 项、`v3039_test` 52 项、`v3038_test` 69 项、`ssh_terminal_test` 148 项、`exe_test` 50 项、`tools_test` 143 项、`smoke_test` 33 项、`remote_test` 64 项、`round2_test` 48 项、`optimization_test` 全部通过。
- Tk 桌面端：`tests/desktop_test.py` 全部通过 244 项（含 v3.0.46 目录右键重命名端到端：目录 / 笔记路径 / 树节点 / 当前编辑路径同步）。
- Web 端：`tests/webview2_test.py` 全部通过（含 v3.0.46 目录右键重命名端到端：输入弹窗默认旧名称、新名称生效、目录树与磁盘目录 / 当前笔记标题同步）。
- 原生回归：`dialogs`（含 v3.0.46 PASS：目录右键重命名全流程与保存路径同步、常用工具添加表单与编辑弹窗目标行 /「浏览…」按钮 34px 完整显示；v3.0.42 / v3.0.44 / v3.0.45 PASS 行保留）、`functional`、`visual`、`stress` 四模式全部 `result {'ok': True}`（`build\native_*_v3046.log`）。
- 安装器三场景：`default` / `upgrade` / `from-native` 全部通过（`build\install_*_v3046.log`），测试用 `Windows AI助手-Setup-Native-Test.exe` 与 `原生管理端\管理端回归测试.exe` 已删除。
- 最终验收：`build\final_verify_v3046.log` → `TOTAL 107 FAILED 0`。
- `dist\data\` 真实数据已核对：`agent.json` `A07DE38462EFF97D`、`agent_audit.log` `22AE852085F152C3`、`agent_trust.json` `4352B8117B5F7D97`，均早于本轮（2026-12-27 00:00）。
