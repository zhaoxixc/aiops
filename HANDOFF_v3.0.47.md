# Handoff 文档：Windows AI助手 v3.0.47 / v1.37

- **交接日期**：2026-12-27
- **版本**：原生管理端 `3.0.47`（WinForms + Direct2D/DirectWrite + Python 后端）／桌面版 `1.37`（Tk 管理端 + 独立客户端）
- **本轮主题**：笔记右键弹窗比例优化 + 常用工具说明文字精简 + 安装目录可选（原生 / Tk / Web 三端同步）
- **最终验收**：`build\final_verify_v3047.log` → `TOTAL 115 FAILED 0`
- **工作目录**：`E:\ai-faq\opencode\itexe`（非 git 仓库，改动直接落盘）

---

## 1. 交付摘要

三项需求全部完成并发布：

1. **笔记右键弹窗比例优化（原生 / Web）**：新建目录 / 新建笔记 / 重命名等输入弹窗在无说明文字时移除空白说明行，原生 `Prompt` 收紧为 400×152 紧凑排布（圆角卡片 82px 紧贴顶部内边距、输入框 40px、底部按钮 36px），有说明文字时也同步收紧卡片间距；Web `notes-prompt-modal` 收紧为 400px 宽并压缩标题 / 输入 / 按钮间距。Tk 端继续使用系统紧凑输入弹窗。
2. **常用工具说明文字精简（三端同步）**：移除页面顶部说明段、空状态说明、目标字段长示例与表单底部 CMD 示例等说明性文字；添加与编辑表单标签统一为简洁的 名称（可选）/ 类型 / 目标；原生编辑弹窗去除重复说明头并收紧间距。常用工具标题、按钮、卡片与表单功能保持不变。
3. **安装目录可选（原生安装器）**：`packaging\native.iss` 显式设置 `DisableDirPage=no`，安装向导显示「选择目标位置」页面，可自定义选择安装目录（默认仍为当前用户 `LocalAppData\Programs\Windows AI助手`，保持无需管理员权限）；`packaging\webview2.iss` 同步补充该设置。

### 当前最新产物（dist）

| 产物 | 大小（字节） | SHA-256 前 16 位 |
|---|---:|---|
| `dist\Windows AI助手-Setup-3.0.47.exe` | 27,687,114 | `3F573A77953852BC` |
| `dist\Windows AI助手-v1.37-免安装版.zip` | 29,033,862 | `2E4958C91AC43DC6` |
| `dist\Windows AI助手-v1.37-快速启动版.zip` | 43,628,665 | `4BB796CB68405DEC` |
| `dist\原生管理端\Windows AI助手-管理端.exe` | 590,848 | `62D80C5E1ACEC9EC` |
| `dist\原生管理端\Windows AI助手-客户端.exe` | 13,923,600 | `6B965046384E5B8B` |
| `dist\Windows AI助手-管理端.exe`（Tk） | 15,423,371 | `5CD335B1CA9D7CAE` |
| `dist\Windows AI助手-客户端.exe`（Tk） | 13,923,600 | `6B965046384E5B8B` |

- 历史安装包（`Setup-3.0.46.exe` 及更早、`v1.36` 及更早 zip）全部保留。
- `dist\WebView2管理端\` 已重建并同步到 v3.0.47 源码。
- `dist\data\` 真实数据保持冻结：冻结哈希 `agent.json` `A07DE38462EFF97D`、`agent_audit.log` `22AE852085F152C3`、`agent_trust.json` `4352B8117B5F7D97`。
- 测试 exe（`dist\原生管理端\管理端回归测试.exe`、`dist\Windows AI助手-Setup-Native-Test.exe`）已清理。

---

## 2. 版本号与文档

- `version.json`：`{"native": "3.0.47", "app": "1.37"}`
- `app/__init__.py`：`_FALLBACK_VERSION = "1.37"`
- `tools/version_sync.py` 文档示例更新为 3.0.47 / 1.37
- `tools/build_native.py`：`GUIDE_RELEASE_NOTES` 顶部新增 v3.0.47 三行（功能 / 测试 / 版本）
- `README.md`：顶部简介改 v3.0.47 / v1.37；新增 `### v3.0.47 原生管理端安装版（WinForms + Direct2D / DirectWrite + Python）` 章节；v3.0.46 章节标为历史版本并指向 v3.0.47
- `dist\使用说明.txt`：标题改 v1.37；顶部新增「v1.37 更新（原生管理端 v3.0.47：弹窗比例优化 / 常用工具文字精简 / 安装目录可选，原生 / Tk / Web 三端同步）」段落

---

## 3. 代码改动清单

### 3.1 原生管理端（`windows_native/`，C# 5）

- **`Dialogs.cs`**：`Prompt` 根据 `detail` 是否为空动态排布：无说明文字时 `SurfaceDialog(title, 400, 152, 140)` + `Stack(82, 40)`，不再添加空白 `DialogHeroView`，`FieldBlock` 取消底部外边距并由 `DialogCard(field, 12)` 包裹，输入框与按钮紧凑对齐；有说明文字时使用 `420×174` + `Stack(22, 82, 40)`，保留说明行同时收紧卡片间距。
- **`QuickTools.cs`**：移除 `hintLbl`、`emptyHint`、`formHint`；头部高度 58 → 46 且标题垂直居中；空状态仅保留「还没有常用工具」并居中；添加 / 编辑表单目标标签与名称标签统一为「目标」「名称（可选）」；编辑弹窗移除 `DialogHero` 说明头，尺寸 580×362 → 560×312，卡片与动作行间距收紧；保留目标行 `Height = 34` 与全部既有功能。
- **`RegressionDialogs.cs`**：`FillGroupPrompt` 增加可选 `inspect` 回调；`VerifyNotesDialog` 校验新建目录弹窗 `ClientSize ≤ 410×156`、无 `DialogHeroView`、卡片高度 82 且行高 122，并输出 v3.0.47 PASS；`VerifyQuickTools` 校验三处说明性文字移除、添加 / 编辑标签简洁、编辑弹窗无重复说明头，并输出 v3.0.47 PASS。

### 3.2 Tk 桌面端（`app/desktop/`）

- **`quick_tools_window.py`**：移除常用工具头部说明段、空状态说明、名称说明文字与底部 CMD 示例；空状态只剩「还没有常用工具」居中显示；表单与卡片功能不变。

### 3.3 Web 管理端（`web/`）

- **`index.html`**：移除 `.tools-sub` 顶部说明段、`.tools-form-hint` 底部 CMD 示例与 `#toolsEmpty` 内的说明文字；添加表单与编辑弹窗目标标签改为「目标」，输入框占位文案精简为「程序路径或 CMD 命令」；表单动作行使用 `foot-spacer` 将取消 / 添加按钮右对齐。
- **`styles.css`**：移除 `.tools-sub` 与 `.tools-form-hint` 规则，新增 `.tools-form-actions .foot-spacer { flex: 1; }`；`.notes-prompt-modal` 宽度 460px → 400px，标题 / 内容 / 底部内边距分别收紧为 12/16、12/16/4、8/16/12；主题选择器移除 `.tools-sub` 引用。
- **`app.js`**：无需改动（`notesOpenInput` 继续按是否有副标题显示 / 隐藏 `notesInputSub`，弹窗尺寸由样式收紧）。

### 3.4 安装器（`packaging/`）

- **`native.iss`**：`[Setup]` 显式增加 `DisableDirPage=no`，安装向导显示「选择目标位置」页面，允许自定义安装目录；保持 `PrivilegesRequired=lowest` 与默认 `{localappdata}\Programs\Windows AI助手`。
- **`webview2.iss`**：同步增加 `DisableDirPage=no`（历史 WebView2 安装脚本保持一致）。

---

## 4. 测试

- 新增 `tests/v3047_test.py`：版本 / 文档、原生 `Prompt` 紧凑布局与 `QuickTools` 说明文字移除静态锚点、Web HTML/CSS 说明文字与弹窗尺寸锚点、Tk 常用工具说明文字移除锚点、安装器 `DisableDirPage=no` 断言、C# 5 语法约束、字面量禁用词、禁用词 / 缺字字符与文件编码检查。
- 适配：`tests/v3042_test.py`、`tests/v3043_test.py`、`tests/v3044_test.py`、`tests/v3045_test.py`、`tests/v3046_test.py` 版本断言升级为 3.0.47 / 1.37；`tests/v3046_test.py` 常用工具目标字段锚点同步为简洁标签「目标」。
- 扩展：`tests/webview2_test.py` 新增 v3.0.47 断言（笔记输入弹窗 400px 宽 / 隐藏说明行、常用工具说明文字移除 / 标签简洁）；原生回归 `dialogs` 新增输入弹窗紧凑尺寸与说明文字移除断言。
- 结果：`tests/v3047_test.py` 15 项通过；`tests/v3046_test.py` 23 项、`v3045_test.py` 28 项、`v3044_test.py` 48 项、`v3043_test.py` 64 项、`v3042_test.py` 19 项及历史测试全部通过；Tk `desktop_test.py` 当前锁屏会话跳过 3 组 8 项剪贴板 / 截屏检查、236 项通过（未锁屏环境完整 244 项）；Web `webview2_test.py` 全部通过并含 v3.0.47 新断言；原生回归 `dialogs / functional / visual / stress` 四模式与安装器三场景全部通过。

---

## 5. 构建与验收结果

- 构建：`build_exes_v3047.py`（PyInstaller 管理端 / 客户端 v1.37）→ `tools/build_native.py`（原生宿主 + 安装器，生成 `Setup-3.0.47.exe`）→ `tools/pack_release.py`（`v1.37-免安装版.zip`）→ `tools/build_fast.py`（`v1.37-快速启动版.zip`）→ `tools/build_webview2.py --skip-installer`（WebView2 宿主 + 后端同步），全部成功（`build\build_exes_v3047.log`、`build\build_native_v3047.log`、`build\pack_release_v3047.log`、`build\build_fast_v3047.log`、`build\build_webview2_v3047.log`）。
- 后端 / 静态测试（`build\*_v3047.log`）：`v3047_test` 15 项、`v3046_test` 23 项、`v3045_test` 28 项、`v3044_test` 48 项、`v3043_test` 64 项、`v3042_test` 19 项、`v3041_test` 21 项、`v3040_test` 26 项、`v3039_test` 52 项、`v3038_test` 69 项、`ssh_terminal_test` 148 项、`exe_test` 50 项、`tools_test` 143 项、`smoke_test` 33 项、`remote_test` 64 项、`round2_test` 48 项、`optimization_test` 全部通过。
- Tk 桌面端：`tests/desktop_test.py` 全部通过 236 项（当前锁屏会话下剪贴板 / 截屏相关的 3 组 8 项按测试内置逻辑跳过；未锁屏环境完整为 244 项），含 v3.0.46 目录右键重命名端到端与 v3.0.45 常用工具卡片 / 编辑断言。
- Web 端：`tests/webview2_test.py` 全部通过，含 v3.0.47 PASS（笔记输入弹窗 400px 宽 / 无说明文字时隐藏说明行；常用工具说明文字移除 / 简洁标签）与 v3.0.46 / v3.0.45 端到端断言。
- 原生回归：`dialogs`（含 v3.0.47 PASS：新建目录输入弹窗 400×152 紧凑排布、无空白说明行；常用工具说明文字移除、标签简洁、编辑弹窗 560×312 无重复说明头；保留 v3.0.42 / v3.0.44 / v3.0.45 / v3.0.46 PASS 行）、`functional`、`visual`、`stress` 四模式全部 `result {'ok': True}`（`build\native_*_v3047.log`）。
- 安装器三场景：`default` / `upgrade` / `from-native` 全部通过（`build\install_*_v3047.log`）；`packaging\native.iss` 的 `DisableDirPage=no` 已随安装器编译，静默安装仍通过 `/DIR=` 安装到自定义目标目录并验证升级保留数据；测试用 `Windows AI助手-Setup-Native-Test.exe` 与 `原生管理端\管理端回归测试.exe` 已删除。
- 最终验收：`build\final_verify_v3047.log` → `TOTAL 115 FAILED 0`。
- `dist\data\` 真实数据保持冻结：`agent.json` `A07DE38462EFF97D`、`agent_audit.log` `22AE852085F152C3`、`agent_trust.json` `4352B8117B5F7D97`，修改时间均早于 2026-12-27 00:00。

---

## 6. 注意事项与后续

- 常用工具说明文字已按需求移除；若后续需要帮助内容，建议放到独立「帮助」入口，不在页面内堆叠说明段。
- 安装向导选择自定义目录后，卸载与覆盖升级沿用 Inno Setup 记录的安装目录；便携版数据导入页保持不变。
- `dist\data\` 真实数据继续保持冻结，不要被测试改写。
