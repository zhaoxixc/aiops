<div align="center">

# Windows AI助手（Windows AI Assistant）

**面向 Windows 的本地 AI 排障与远程协助工作台**

*把「AI 诊断 → 只读取证 → 人工审批 → 修改执行 → 一键还原 → 报告导出」串成完整闭环；原生 Direct2D 管理端、Tk 桌面版与可选 Web 版共用同一套 Python 后端。*

[![Platform: Windows x64](https://img.shields.io/badge/Platform-Windows%20x64-0078D6.svg)](#install)
[![Native: v3.0.58](https://img.shields.io/badge/Native-v3.0.58-07C160.svg)](#install)
[![Desktop: v1.48](https://img.shields.io/badge/Desktop-v1.48-07C160.svg)](#install)
[![Python: 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](#install)

[核心能力](#features) · [快速开始](#install) · [远程协助](#remote) · [安全设计](#security) · [目录结构](#layout) · [自动化测试](#tests) · [常见问题](#faq) · [更新日志](./CHANGELOG.md)

</div>

---

<a id="position"></a>

## 一、项目定位

**Windows AI助手** 不是只会聊天的套壳窗口，而是一套真正落在 Windows 上的**排障与远程协助工作台**：

- **本机排障**：用自然语言描述问题，AI 通过只读工具查文件、进程、网络、硬件、事件日志和截图，先取证再下结论；需要修改系统时只能生成待确认方案，由你批准后才执行；
- **远程协助**：管理端连接对方电脑上的独立客户端，体检、对话排查、修复、命令行全部在对方电脑上执行；配对码、设备分组、在线心跳、断线重连与远程审计一应俱全；
- **开发友好**：后端仅依赖 Python 3.10+ 标准库，OpenAI 兼容接口可接任意网关或本地模型；原生管理端、Tk 桌面版与 Web 版三端同步，源码与数十个回归测试全部公开。

| 形态 | 版本 | 技术栈 | 说明 |
| --- | --- | --- | --- |
| **原生管理端（推荐）** | v3.0.58 | C# 5 · WinForms · Direct2D / DirectWrite · 嵌入式 Python | `windows_native/`，Direct2D 自绘界面与四套主题，低资源占用 |
| **Tk 桌面版（管理端 + 客户端）** | v1.48 | 纯标准库 tkinter · PyInstaller | `app/desktop/`，免安装双 exe，零运行时第三方依赖 |
| **Web 版（可选）** | 随桌面版同步 | Python HTTP + SSE · 原生 HTML / CSS / JS | `server.py` + `web/`，仅监听 `127.0.0.1`，适合开发调试与备用 |
| **WebView2 管理端（历史）** | v2.0.2 | WinForms · WebView2 · 嵌入式 Python | `windows_host/`，保留构建脚本与历史版本说明 |

---

<a id="features"></a>

## 二、核心能力

### 1. AI 对话排查：先取证，再下结论

- **OpenAI 兼容对话**：流式 SSE 输出、function calling、推理模型思考过程（实时展示、结束后可折叠、可一键隐藏）、多模型配置切换、最大上下文自动裁剪、`reasoning_effort` 推理强度与 `max_rounds` 最大分析轮数控制；
- **25 个只读工具**：目录 / 最大文件 / 文件搜索 / 文件夹大小 / 读取日志 / 已安装软件 / 硬件信息（含声卡与音频端点）/ 磁盘与回收站 / 进程 / 网络诊断 / Wi-Fi / 服务状态，以及截屏 `capture_screenshot`、读图 `read_image`、任意只读 PowerShell 查询 `run_readonly_query`；查询类问题直接作答，不产生修改方案；
- **附件与 OCR**：支持添加图片（PNG / JPG / JPEG / BMP / GIF / WEBP，≤8 MB）与常见文档（PDF / DOCX / XLSX / PPTX / RTF / txt / md / csv / json / xml / 日志及常见源码配置，≤20 MB），也支持 Ctrl+V 粘贴截图或资源管理器复制的文件；扫描版 PDF 自动调用 Windows 10/11 内置 OCR（离线，最多前 30 页）；
- **多模态看图**：AI 可截取本机或远程设备的当前屏幕并作为图片消息查看（需模型支持 vision），也可读取指定图片文件或按时间搜索历史截图；
- **会话保持**：同一对话自动携带 `prompt_cache_key`、`user`、`metadata.*` 与 `X-Session-Id` 会话标识，兼容 new-api 等网关的渠道亲和与上游提示词缓存；网关不支持对应字段时自动降级重试；
- **随时可控**：支持停止生成、失败重试、新会话重置；对话中的用户消息、助手回答、工具步骤、证据卡片、截图卡片与待确认方案分区呈现，结果附带工具证据卡片与回答内联操作（打开路径 / 查看原图 / 复制命令 / 重新检测 / 创建快捷工具），每台主机拥有独立的 AI 诊断会话。

### 2. 一键体检（10 个模块，不依赖大模型）

纯规则 + 真实探测：`overview` 系统健康总览、`disk_cleanup` 系统盘与聊天缓存瘦身、`network_proxy` 办公断网与代理排查、`printer` 共享打印机与外设排查、`host_info` 收集主机信息、`bsod_crash` 蓝屏真凶与闪退定位、`power_restart` 自动重启与休眠排查、`network_ports` 网络连接与端口体检、`startup_lag` 电脑卡顿与开机自启、`service_errors` 软件闪退与服务报错。

体检结果为健康度评分 + 发现项（正常 / 提示 / 注意 / 严重）+ 可展开的实测证据表；左侧体检模块可收起为摘要列表（健康度与问题数），体检完成后生成「体检摘要卡」（评分、问题计数、关键发现，完整发现与证据默认折叠）；采集全程只读，不删除任何文件。`host_info` 的报告统一保存到管理端 `data/hostinfo/`，目标电脑不落盘。

### 3. 人类在环的修改闭环

- **待确认方案**：AI 只能通过 `propose_fix` 生成修改方案，由你选择「批准并执行」或「跳过」；远程方案批准前额外确认；
- **高危二次确认**：命中高危规则（格式化、`reg delete`、`bcdedit`、修改执行策略、下载并执行远程脚本等）的方案不会永久禁用，点击批准时列出命中规则并要求**继续批准需二次确认**，确认后才以 `lint_override` 记录并执行；
- **执行前快照与还原**：批准前保存方案、机器信息与设备状态清单到 `data/backups/<方案ID>/`；方案提供 `rollback_commands` 时可在操作记录中一键还原（同样需确认）；
- **操作记录与报告**：记录每次批准 / 执行 / 跳过 / 还原的时间、退出码、输出与还原状态；操作记录支持按标题 / 指令 / 设备搜索与按状态筛选，无匹配时保留筛选栏并提示「没有符合条件的操作记录」；支持导出当前设备、当前会话或全部设备的排障报告（Markdown / HTML / PDF）：报告首页固定为「诊断摘要」（设备信息、主要问题、处理结果、证据索引、时间轴），后接报告概览、按设备分组、排查过程、修改方案与执行记录；PDF 由本机 Edge / Chrome 无头模式生成。

### 4. 远程协助：连接另一台电脑

- **独立客户端**：管理端可另存 `Windows AI助手-客户端.exe` 发给对方，双击即显示连接地址与配对码并自动复制；也保留 PowerShell 版协助脚本作为备用；
- **局域网 TCP 直连**：NDJSON RPC（`ping` / `info` / `run_json` / `run_script`），探测、体检、AI 诊断、修复审批与命令行复用后端同一套实现；
- **配对码**：默认使用本机出站 IP 对应网卡的 MAC 地址生成 12 位码（`XXXX-XXXX-XXXX`），也可一键更换为随机码或切回 MAC 码；配对码固定保存在客户端 `data/agent.json`，重开不变，方便直接重连；
- **设备管理**：设备搜索、分组筛选、5 秒在线心跳、离线 / 已断开 / 配对码已变更 / 执行中状态徽标、断线重连与删除；设备卡片直接显示分组名并按可用宽度紧凑显示加密状态与 MAC（悬停查看完整信息）；每次连接首次在远程执行命令时弹窗确认；
- **远程审计**：远程操作可查询、按设备 / 事件 / 时间筛选并导出 CSV / JSON；
- **说明**：图形化远程桌面远控已在 v3.0.27 移除；需要交互式远程终端时使用内置 SSH 终端，AI 仍可用只读工具截取对方屏幕（锁屏 / 安全桌面下无法看到桌面内容）。

### 5. SSH 终端（三端内嵌）

- 基于 Windows 自带 OpenSSH（`ssh.exe`）+ ConPTY + 自研 VT 屏幕模拟（ANSI 16 / 256 / 真彩色、中文宽字符、回滚历史），纯标准库零第三方依赖；
- 支持密码（经本机 DPAPI 加密保存，不落明文）、私钥、SSH Agent 三种认证，自动读取本机 `~/.ssh/config`，可保存主机、分组与备注；
- 每台主机独立会话，切换主机不中断后台会话；左侧主机列表仅在真正连接时显示「已连接」；
- **AI 执行**：在终端内直接输入任务，模型通过 `ssh_exec` / `ssh_read_screen` / `ssh_send_input` 流式执行，危险命令自动拦截，结果可导出 Markdown；
- **文件传输**：SCP 上传 / 下载、拖拽文件上传、目录打包下载；实时显示进度（百分比 / 已传与总量 / 速度 / 剩余时间 / 文件序号 / 当前文件），失败或取消后支持断点续传（上传跳过已完成文件，下载在新临时目录重新拉取）；
- 终端日志自动保存（UTF-8 BOM + CRLF，不记录密码），支持导出文本、清屏、断开 / 重连、快捷键与右键菜单；终端与 AI 结果区之间可上下拖动分隔条并记忆高度（`ssh_ai_height`）。

### 6. 笔记与常用工具

- **内嵌笔记**：主界面页签内完成目录 / 笔记管理，支持富文本（加粗、字号、文字 / 背景色、代码块、粘贴图片）、自动保存、版本历史、回收站、标签、最近打开、全文搜索、Markdown 导入导出、独立 HTML 导出（内嵌本地图片）与全部笔记 ZIP 备份；编辑中的未保存内容自动保存为草稿，重新打开时提示恢复 / 丢弃；全局搜索 / 命令面板（Ctrl+K）可跨笔记、设备、操作记录与常用工具搜索并回车跳转；
- **常用工具**：把程序、文件、URL 或 CMD 命令固定为卡片，支持拖拽上传与排序、分页、编辑、删除与图标提取，数据保存在 `data/quick_tools.json`。

### 7. 界面、主题与系统集成

- 原生管理端采用三栏布局（诊断设备 + 一键体检 ｜ AI 诊断 / 命令行 / SSH 终端 / 笔记 / 常用工具 ｜ 修改确认与还原 / 操作记录），Direct2D / DirectWrite 自绘；
- **四套主题**：默认、黑夜主题、护眼、墨水，三端同步、弹窗同步换色，选择写入 `ui_state.json` 并在启动时恢复；右侧修改方案详情与「完整方案」弹窗文字跟随主题 token，黑夜主题下保持可读；
- **系统托盘**：点击关闭按钮收纳到托盘继续后台运行，左键单击 / 双击或右键菜单恢复，托盘菜单含打开主界面 / 帮助 / 关于 / 退出；管理端单实例，重复启动会唤起已收纳窗口；修改方案执行完成 / 失败或一键还原完成 / 失败时弹出系统托盘通知（窗口收纳到托盘或最小化时仍轮询状态）；
- **运行数据维护**：清理临时文件、旧截图、旧主机信息、旧日志与旧备份，按保留天数 / 最近数量策略轮转；损坏 JSON 自动隔离并给出恢复提示；客户端支持开机自启（默认启用），双击右上角「管理员 / 标准用户」身份徽标打开客户端设置菜单，可管理「信任管理」与「开机自启」开关。

---

<a id="install"></a>

## 三、快速开始

- **操作系统**：Windows 10 / 11（x64）
- **运行环境**：Python 3.10+（仅源码运行需要）、Windows 自带 PowerShell 5.1；无需 `pip install` 任何运行时依赖
- **仓库说明**：本仓库只包含源码、构建脚本与测试；`data/`、`build/`、`dist/` 已通过 `.gitignore` 排除（运行数据可能含 API Key 与配对码，安装包与构建产物体积较大）。可执行成品请自行构建，或向作者获取。
- **当前本地构建产物**：`dist\` 已生成原生安装器 `Windows AI助手-Setup-3.0.58.exe`、Tk 免安装版 / 快速启动版、独立客户端与 WebView2 安装器，并刷新 `dist\SHA256SUMS.txt`、`dist\release_manifest.json`（当前未做 Authenticode 签名，分发前请核对 SHA256 清单）；`dist\` 属于本地构建输出，不纳入 Git。

### 方式一：原生管理端（推荐，v3.0.58）

```bat
python tools\version_sync.py          :: 校验版本号（native 3.0.58 / app 1.48）
python tools\build_native.py          :: 构建原生管理端与安装包，产物在 dist\
```

原生安装器（`packaging\native.iss`，Inno Setup 用户级安装）默认安装到 `%LOCALAPPDATA%\Programs\Windows AI助手`，安装向导支持自定义目标目录；覆盖升级会保留 `data\notes` 与 `data\quick_tools.json` 等数据。构建需要本机已具备 Inno Setup、python-embed 运行时与 `build\` 下的相关依赖（详见 `tools\build_native.py`）。

### 方式二：Tk 桌面版（v1.48）

```bat
python desktop_controller.py         :: 源码运行管理端
python desktop_agent.py              :: 源码运行客户端（默认端口 28765）
build_exe.bat                        :: 打包两个单文件 exe + 免安装 zip（需要 pyinstaller、pillow）
build_exe.bat --fast                 :: 额外生成「快速启动版」目录模式 zip
```

解压发布 zip 后双击 `安装.cmd` 可安装到 `%LOCALAPPDATA%\Programs\Windows AI助手`（桌面 / 开始菜单快捷方式 + HKCU 卸载项，无需管理员）；`卸载.cmd` 会询问是否保留 `data` 目录。

### 方式三：Web 版（可选，开发调试 / 备用）

```bat
run.bat                              :: 等价于 python server.py，自动打开 http://127.0.0.1:8765/
python server.py --no-browser --port 8800
```

Web 版仅绑定 `127.0.0.1`，不对外监听；桌面端与 Web 版共用同一套 `app/` 后端。

### 配置大模型

在「模型设置」中填写任意 OpenAI 兼容（`/chat/completions`）服务的地址、API Key 与模型名称即可，支持添加多个模型并切换。常用参数：

| 参数 | 说明 |
| --- | --- |
| 接口地址 | 兼容 `/chat/completions` 的 Base URL（vLLM / DeepSeek / OneAPI / new-api 等） |
| API Key | 本地服务可留空；填写后以 `Authorization: Bearer <key>` 发送 |
| 模型名称 | 需支持 function calling（tools）；截图 / 读图需模型支持 vision |
| 最大输出 tokens | 单次回答上限（含思考过程），默认 8192，与上下文窗口无关 |
| 最大上下文 tokens | 上下文窗口（输入 + 输出），超出时自动整轮裁剪最早对话，本地 `history.json` 仍完整保留 |
| 推理强度 | `默认` / `none` / `minimal` / `low` / `medium` / `high` / `xhigh` / `max`，网关不支持时自动去掉重试 |
| 最大分析轮数 | `0` 表示不限制（默认）；填正数时达到上限后自动基于已有证据总结回答 |
| User-Agent | 默认 `Windows-AI-Assistant/版本号`，可自定义，留空恢复默认 |

配置保存在数据目录的 `config.json`：便携版为 exe 同目录 `data\config.json`，安装版默认为安装目录下的 `data\config.json`（`%LOCALAPPDATA%\Programs\Windows AI助手\data`），不可写时回退 `%LOCALAPPDATA%\Windows AI助手\data`；可用环境变量 `ITEXE_DATA_DIR` 重定向。每次调用实时读取，改文件即生效。

也可以复用 OpenCode 已有配置：

```bat
python tools\sync_opencode_config.py --list
python tools\sync_opencode_config.py --provider <provider> --model <model>
```

> 未配置模型时，一键体检、设备连接与只读探测仍可正常使用。

---

<a id="remote"></a>

## 四、远程协助

### 三步走

1. **管理端**：左栏点「连接其他电脑」→「另存客户端程序…」，把客户端 exe 保存出来发给对方（企业微信 / 共享文件夹均可）；
2. **客户端（对方电脑）**：双击运行（按提示允许 UAC 提权，标准权限也可运行但部分修复会失败），窗口显示连接地址与配对码并自动复制到剪贴板；点击关闭按钮会收纳到托盘继续等待连接；
3. **管理端**：点「从剪贴板填入」（或把连接信息整段粘贴）→「连接」。成功后左侧出现设备卡片，后续体检、AI 诊断、修复、命令行均作用于该远程设备，可随时切回本机。

### 工作方式

- 管理端与客户端走局域网 TCP 直连，NDJSON RPC：`ping`（心跳）/ `info`（信息与配对码校验）/ `run_json`（只读探测）/ `run_script`（经批准或手动命令）；默认使用 **v4 加密传输**（Windows CNG / BCrypt AES-256-GCM 加密请求 / 响应正文并用 GMAC 标签认证信封头与密文，配对码经 HKDF-SHA256 派生密钥，`app/remote_crypto.py`，不可用时回退纯 Python 实现），客户端按 v4 → v3 → v2 协商并缓存对方版本，遇到旧协助端时自动回退 v3 / v2（v2 仅 HMAC 签名 + 时间戳 / nonce 防重放）并在审计中记录 `transport_fallback`；设置项「允许回退 v2」（`config.json → remote.allow_legacy_v2` 或 `ITEXE_REMOTE_REQUIRE_V3=1`）可禁止回退旧协议；
- 远程方案的执行前快照保存在**管理端** `data/backups/<方案ID>/`，远程操作另有独立审计日志；
- 每 5 秒心跳探测在线状态；客户端关闭后卡片显示红色「离线」并提供「重连」；主动「断开」后显示橙色「已断开」；配对码变更时提示粘贴新连接信息；
- 配对码连续输错 5 次仅临时限流该来源 60 秒，可在客户端界面点「解除认证限制」；客户端管理员运行时自动添加临时防火墙规则，退出时移除；
- 备用 PowerShell 版协助端位于 `remote_agent/`（`pc_remote_agent.ps1` + `启动协助.cmd`），协议与桌面客户端完全兼容。

---

<a id="security"></a>

## 五、安全设计

- **只读优先**：AI 可自主调用的工具全部为只读（`app/probes.py`），`run_readonly_query` 拦截写入 / 启停 / 删除 / 子进程 / 写文件重定向等修改类命令，仅放行只读 cmdlet 与只读原生命令子命令；
- **人类在环**：一切系统修改必须经 `propose_fix` 生成待确认方案并由你批准；后端批准前再次校验状态，绝不自动执行；
- **高危二次确认**：命中高危规则的方案在批准时需再次确认并记录 `lint_override`，未携带 `force` 的批准请求返回 400 + `requires_confirm`；
- **执行前快照与还原**：批准执行前保存方案、机器信息与设备状态清单；支持 `rollback_commands` 的方案可一键还原（需确认）；
- **提权透明**：本机标准用户执行修复时经 UAC 提示提权；远程修复权限取决于对方客户端的启动权限，并在设备卡片与命令行提示中明确显示；
- **数据仅在本机**：桌面端不监听端口；Web 版仅绑定 `127.0.0.1`；配对码不返回给设备列表接口，仅保存在管理端本机 `data/devices.json`；
- **远程传输加密（v4 AES-256-GCM）**：`app/remote_crypto.py` 优先调用 Windows CNG / BCrypt AES-256-GCM（Python 与 PowerShell 协助端同步支持；纯 Python 实现兜底，`ITEXE_AES_GCM_PURE=1` 可强制），由规范化配对码经 HKDF-SHA256 派生密钥，Encrypt-then-MAC 认证信封头与密文；客户端按 v4 → v3 → v2 协商并缓存对方版本，兼容旧版 v3 / v2，回退由设置项「允许回退 v2」控制（`ITEXE_REMOTE_REQUIRE_V3=1` 同样禁止回退），设备卡片与审计弹窗显示传输加密状态；
- **本地 API 加固**：`server.py` 所有 JSON / 文本 / 文件 / SSE 响应统一附加 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`、`Cross-Origin-Resource-Policy`、`Cross-Origin-Opener-Policy` 与 `Permissions-Policy`，HTML 页面始终应用严格 CSP；拒绝 `Sec-Fetch-Site: cross-site`、非法 Host / Origin 与缺少会话令牌的浏览器请求；桌面模式要求随机 `X-ITEXE-Token` + `127.0.0.1` Host；Web 模式令牌可经一次性链接换取 HttpOnly + SameSite=Strict Cookie；
- **敏感信息脱敏**：`app/secret.py` 的 `redact_text` / `redact_record` / `redact_obj` 覆盖 Bearer、`api_key` / `token` / `password` 键值、URL 查询参数、`X-ITEXE-Token`、`itexe_web_session` 与 `sk-` 密钥，并统一应用于远程审计、协助端审计、操作输出与 HTTP 错误；配置中的 API Key 与 SSH 密码使用 Windows DPAPI 加密落盘；
- **数据可靠性与完整性**：`state.ensure_schema()` 升级到 schema v3（v2 → v3 迁移把操作记录 / 按主机历史 / 审计日志导入 SQLite 索引 `data/itexe.db`，迁移前自动创建数据备份并记录迁移历史）；`app/data_backup.py` 提供数据目录 ZIP 备份 / 列表 / SHA256 校验还原（`GET /api/data/backups`、`POST /api/data/backup`、`POST /api/data/restore`），三端数据维护弹窗可查看备份、立即备份、校验还原并配置自动定期备份；审计日志使用 HMAC-SHA256 哈希链（密钥经 DPAPI 保存于 `data/remote_audit_chain_key.dat`，兼容旧 SHA-256 记录，`verify_chain()` 检测篡改、删除与截断）并支持定期导出锚点（`data/audit_anchors/`、`POST /api/remote/audit/anchor`）；操作记录清理前自动归档到 `data/archive/fixes_archive.jsonl`；
- **提示词约束**：系统提示明确要求「先取证再下结论、禁止声称已执行、一个方案只解决一个独立故障、不重启 / 不删个人文件」。

> 安全边界说明：只读保护是命令模式黑名单 + 只读白名单的**尽力防护**，并不是安全沙箱；局域网远程协助默认使用 v4 AES-256-GCM 加密（兼容 v3 加密与 v2 旧协议；回退 v2 时仅 HMAC 签名、不加密正文，可在设置中禁止回退 v2），定位为内网工具，跨网段或公网使用建议配合 VPN 并设置高强度随机配对码；本地 HTTP 仅监听 `127.0.0.1`，由会话令牌、Host / Origin 校验与安全响应头保护。

---

<a id="layout"></a>

## 六、目录结构

```text
itexe/
├─ app/                     # Python 后端
│  ├─ agent.py / llm.py     # Agent 主循环（流式 function calling）与 OpenAI 兼容客户端
│  ├─ tools.py / probes.py  # 只读工具、系统只读探测、run_readonly_query 保护
│  ├─ checks.py / hostinfo.py / fixes.py / report.py / state.py
│  ├─ remote.py / remote_crypto.py / devices.py / audit.py / agent_bundle.py
│  ├─ data_backup.py        # 数据目录 ZIP 备份 / 校验还原 / 导入导出（含 schema 迁移前自动备份）
│  ├─ storage.py / search.py # SQLite 本地存储索引（data/itexe.db）与全局搜索聚合
│  ├─ ssh_terminal.py / ssh_agent.py / notes.py / quick_tools.py / maintenance.py
│  ├─ attachments.py / ocr.py / win_ocr.ps1 / secret.py / util.py
│  ├─ design_tokens.json / design_tokens.py # 三端统一设计 token（含密度与语义色）
│  ├─ desktop/              # Tk 管理端与客户端界面（controller.py、agent.py、theme.py、tray.py 等）
│  └─ resources/            # host-info.ps1
├─ server.py                # 可选 Web 版服务（HTTP + SSE）
├─ desktop_controller.py    # Tk 管理端入口
├─ desktop_agent.py         # Tk 客户端入口
├─ windows_native/          # 原生管理端（C# 5 / WinForms / Direct2D / DirectWrite）
├─ windows_host/            # WebView2 管理端宿主（历史 v2.0.2）
├─ web/                     # Web 版前端（index.html / styles.css / app.js）
├─ remote_agent/            # PowerShell 版协助端（备用）
├─ packaging/               # Inno Setup 脚本与安装 / 卸载脚本
├─ tools/                   # 构建、打包、版本同步、发布元数据 / SHA256 清单、视觉回归比对（visual_regression.py）、CI 分层入口（ci.py）
├─ tests/                   # 自动化回归测试（含 security / data_reliability / performance；visual_baselines 为视觉回归基线截图）
├─ .github/workflows/ci.yml # GitHub Actions 分层 CI（static / unit+backend / native / gui+versions / webview2）
├─ release_meta.json        # 发布元数据单一数据源（版本、安装包名、WebView2 版本与增补说明）
├─ version.json             # 版本单一来源：native 3.0.58 / app 1.48
├─ CHANGELOG.md             # 版本更新记录
└─ README.md
```

**运行时数据**（默认位于数据目录 `data\`，不纳入版本控制）：`config.json`（模型配置，含 API Key，请勿分发）、`devices.json`（远程设备与配对码，仅保存在本机）、`device_groups.json`、`fixes.json`、`history.json`、`report.json`、`ui_state.json`、`session.json`、`notes\`、`quick_tools.json`、`quick_tools_files\`、`backups\`、`screenshots\`、`hostinfo\`、`ssh_logs\`、`ssh_connections.json`、`ssh_settings.json`、`maintenance_policy.json`、`data_recovery.json`、`remote_audit.log` 等。

---

<a id="tests"></a>

## 七、自动化测试

测试默认使用临时数据目录与本地 Mock 模型；桌面端 / 原生端测试需要 Windows 桌面会话（部分会创建真实窗口）。测试通过 `ITEXE_DATA_DIR` 重定向数据目录、`ITEXE_NO_ELEVATE=1` 跳过 UAC 提权（仅测试使用）。

```bat
:: 当前版本重点回归
python tests\v3058_test.py            :: 主题切换颜色修复、C# 5 / 文档 / 行为探针（14 项）
python tests\v3058_optimize_test.py   :: v3.0.58 增补项（数据备份 / 审计锚点 / SQLite / 视觉回归等，72 项）
python tests\security_test.py         :: v4 / v3 加密、v2 回退、本地 API 加固与脱敏（57 项）
python tests\data_reliability_test.py :: 发布清单、数据备份 / 还原 / schema 迁移、审计 HMAC 链（79 项）
python tests\performance_test.py      :: 操作记录 / 历史 / 审计性能基准

:: 主要端到端 / 模块测试
python tests\desktop_test.py           :: Tk 管理端 + 客户端（创建窗口）
python tests\ssh_terminal_test.py      :: SSH 终端与 ConPTY
python tests\tools_test.py             :: 只读工具、附件、模型设置、体检
python tests\remote_test.py            :: Web + PowerShell 协助端
python tests\smoke_test.py             :: Web 版冒烟
python tests\webview2_test.py          :: WebView2 管理端（需先构建测试宿主）
python tests\round2_test.py            :: 数据恢复、审计、维护
python tests\exe_test.py               :: exe 成品测试（需先打包）

:: 原生管理端回归（需先构建测试宿主）
python tools\build_native.py --test-host --host-only
python tests\native_regression.py dialogs
python tests\native_regression.py functional
python tools\visual_regression.py compare --candidate build\native-dialog-previews --baseline tests\visual_baselines
```

`tests\v3038_test.py` ～ `tests\v3058_test.py` 为各版本特性回归（编码规范、C# 5 语法、禁用词、三端静态锚点与行为探针），`tests\v3058_optimize_test.py` 覆盖 v3.0.58 增补项；`tests\native_benchmark.py` 与 `tests\native_restore_frames.py` 用于原生性能与窗口恢复画面测试；`tests\visual_baselines\` 下有 66 张原生视觉回归基线（含四主题 × 100% / 125% / 150% 矩阵与 175% 缩放）。

**v3.0.58 增补测试与 CI 分层**：`tests\security_test.py`（v4 AES-256-GCM / v3 加密固定向量、篡改与重放拒绝、旧 v2 回退、HTTP 安全响应头与 token 校验、敏感信息脱敏）、`tests\data_reliability_test.py`（发布元数据与 SHA256 清单 / 数据备份还原 / schema v2 → v3 迁移 / 审计 HMAC 链 / 新接口）、`tests\performance_test.py`（操作记录 revision 条件查询与分页 / 历史投影缓存 / 审计大日志与哈希链基准）。统一入口 `python tools\ci.py --layer static|unit|backend|gui|versions|native|webview2|all`（`--list` 查看各层，`--strict` 在缺少 dist 产物时改为失败），GitHub Actions 工作流见 `.github\workflows\ci.yml`（static / unit-backend / native / gui-versions / webview2 五个 job；native job 自动安装 `pillow` / `playwright` / `pyinstaller`，干净检出自动生成测试后端并构建客户端，并在 1024×768 小分辨率 Runner 上通过标准测试窗口与缩放探针适配）；发布元数据单一数据源 `release_meta.json` 由 `python tools\release_meta.py --check|--write` 同步校验 README / CHANGELOG / 构建指南 / 使用说明，`python tools\release_manifest.py` 生成 `dist\SHA256SUMS.txt` 与 `dist\release_manifest.json`（支持 `ITEXE_SIGN_CMD` 可选签名，当前未签名）。

---

<a id="limits"></a>

## 八、已知限制

1. **锁屏 / 安全桌面**：Windows 不允许普通进程截取锁屏或登录界面背后的桌面，`capture_screenshot` 只能得到锁屏画面并提示无法看到桌面内容；无人值守远程排障需要目标已登录且未锁屏。
2. **远程协助仅限局域网 / VPN**：管理端与客户端走直连 TCP，不使用 TLS，而是自研的 v4 AES-256-GCM 加密信封（兼容 v3 加密与 v2 旧协议；回退 v2 时仅 HMAC 签名、不加密正文，可在设置中禁止回退 v2）。没有公网穿透或中继服务，跨网段 / 公网使用请配合 VPN；图形化远程桌面远控已在 v3.0.27 移除，交互终端请使用 SSH 终端。
3. **只读保护并非沙箱**：`run_readonly_query` 采用关键词 / 模式黑名单 + 只读白名单的尽力防护，不能保证拦截所有变形写法；一切修改仍需人工批准。
4. **模型能力依赖**：图片理解依赖模型 vision 能力；工具调用依赖 function calling；流式输出依赖 SSE（不支持时自动降级为整段返回）；上下文裁剪使用字符数估算 token，非精确 tokenizer。
5. **附件格式与大小**：单次最多添加 4 个附件（图片 ≤ 8 MB、文档 ≤ 20 MB），也支持剪贴板粘贴；旧版二进制 Office（.doc / .xls / .ppt）与加密 PDF 不能直接提取文本，请另存为现代格式或 PDF；扫描版 PDF 依赖 Windows 内置 OCR（最多前 30 页）。
6. **自动还原**：依赖模型在方案中给出 `rollback_commands`，未提供时只能按「还原说明」手动处理。
7. **数字签名**：安装包 / 可执行文件未做 Authenticode 签名，首次运行可能触发 SmartScreen 提示；当前 `dist\release_manifest.json` 也标记为未签名（`signed: false`），分发前请用 `dist\SHA256SUMS.txt` / `release_manifest.json` 核验完整性并确认来源后再运行。
8. **WebView2 历史壳**：依赖系统 WebView2 Runtime；新功能以原生管理端与 Tk 桌面版为准，WebView2 版为历史 v2.0.2 保留。
9. **桌面会话依赖**：原生管理端与 WebView2 管理端需要 Windows 桌面会话；无图形会话的服务器环境请使用 Web 版（仅本机访问）。
10. **PDF 报告导出依赖本机浏览器**：PDF 由本机 Edge / Chrome 无头模式生成；未安装可用浏览器时请改用 Markdown / HTML 导出。

---

<a id="faq"></a>

## 九、常见问题

- **为什么点了窗口关闭按钮程序还在运行？** 这是有意设计：关闭按钮（× / Alt+F4）会把管理端 / 客户端收纳到任务栏通知区域（系统托盘），后台继续运行；左键单击或双击托盘图标、或右键「打开主界面」恢复，右键「退出」或窗口内「退出程序」才真正退出。Windows 11 默认把新图标收在任务栏「^」隐藏区。
- **「最大输出 tokens」和「最大上下文 tokens」有什么区别？** 前者是单次回答最多生成的 token 数（含思考过程，例如 8192）；后者是模型一次能接收的输入 + 输出总量（上下文窗口，例如 450000），超出时会自动整轮裁剪最早的对话。
- **点击「批准并执行」后弹出 UAC？** 修复系统设备 / 驱动 / 服务需要管理员权限，请点「是」；点「否」会提示未获得管理员授权。远程修复需要对方客户端以管理员身份运行，可在客户端窗口点「以管理员身份重启」（端口与配对码保持不变）。
- **对方连不上客户端？** 确认双方在同一局域网 / 内网 VPN、客户端窗口保持开启、地址选择的是能互通的网卡 IP（多网卡时有备用地址）、Windows 防火墙允许该端口（管理员运行客户端会自动添加临时规则）。
- **怎么让 AI 截屏 / 看图片？** 直接说「帮我截个图 / 看看对方电脑屏幕」，AI 会调用 `capture_screenshot` 截屏并保存到本机 `data\screenshots\`；也可以说「看一下这张图片」让它用 `read_image` 读取图片或搜索最近的截图。图片会作为图片消息附给模型，需要模型支持 vision；锁屏 / 安全桌面下无法看到桌面内容。
- **如何上传图片或文档？** 输入框左下角「+」按钮可一次选择多张图片和多个文档（合计最多 4 个），也可以直接 Ctrl+V 粘贴：资源管理器复制的文件会作为附件上传，截图工具复制的图片会生成 PNG 附件。扫描版 PDF 会自动调用 Windows 内置 OCR。
- **如何重置全部数据？** 关闭程序后删除数据目录（源码版 `data/`，便携 exe 同目录 `data/`，安装版安装目录 `data/` 或 `%LOCALAPPDATA%\Windows AI助手\data`），下次启动自动重建。
- **首次运行 exe 遇到 SmartScreen 或杀软误报？** exe 未做数字签名：SmartScreen 提示时点「更多信息 → 仍要运行」；个别杀软可能对 PyInstaller 单文件 exe 误报，可添加信任或改用源码方式运行。

---

<a id="changelog"></a>

## 十、更新日志

当前最新版本：**原生管理端 v3.0.58 · 桌面版 v1.48**。

<!-- RELEASE_META:START -->
- **v3.0.58 安全与可靠性增补（未变更版本号，原生 v3.0.58 / 桌面版 v1.48）**：远程协助新增 v3 传输加密（HKDF-SHA256 + HMAC-SHA256-CTR + Encrypt-then-MAC，兼容旧 v2 自动回退）；本地 HTTP 服务统一安全响应头与跨站 / 回源校验，日志 / 审计 / 操作输出统一脱敏；发布元数据单一数据源 `release_meta.json` 并同步校验 README / CHANGELOG / 指南 / 使用说明，生成发布 SHA256 清单；数据 schema 迁移前自动备份 + 数据目录 ZIP 备份 / 恢复 + 审计日志哈希链完整性校验；操作记录 revision 条件轮询与历史投影缓存 / 分页 / 归档，CI 分层（静态 / 单元 / 后端 / GUI / 原生 / WebView2）。
<!-- RELEASE_META:END -->

- **v3.0.58 优化推进增补（第 1、3、4、5、7 项）**：远程传输升级 Windows CNG AES-256-GCM（v4 协议，兼容 v3 / v2，可设置是否允许回退 v2，设备卡片显示加密状态）；原生 / Tk / Web 数据维护弹窗新增数据备份 / 还原界面与自动定期备份，审计弹窗新增导出锚点与允许回退 v2 开关；审计哈希链改为 HMAC-SHA256（DPAPI 密钥保护）并支持定期导出锚点；操作记录 / 按主机历史 / 审计日志迁入 SQLite（`data/itexe.db`，schema v3）；笔记草稿恢复、Ctrl+K 全局搜索 / 命令面板、托盘完成通知、125% / 150% 缩放与多显示器适配及视觉回归基线比对；
- **v3.0.58 / v1.48**：修复主题切换后会话颜色错乱（RichEdit 颜色表去重、`ReplaceThemeColors` 映射、`ChatFeed.contentTheme` 与 `RefreshThemeRtf` 专用换色路径，`ForeColor` setter 不再破坏语义色）；
- **v3.0.58 设计规范增补**：统一 Design Tokens（`app/design_tokens.json` 唯一数据源，三端语义 token 同步）；正文 13.5px / 行高 1.55、Cascadia Mono / Consolas 等宽代码日志与阅读宽度上限；四主题对比度自动回归（正文 ≥ 4.5:1、关键文字 ≥ 7:1）与墨水主题彩色语义 accent；按钮 / 输入框 / 下拉 / 卡片 / 徽标 / 表格 / 弹窗 / 滚动条统一组件规范与线性图标，状态徽标纯文字胶囊（颜色 + 文字双编码，切换主题实时换色）；150~200ms 主题 / 页签 / 弹层动效并尊重系统「减弱动态效果」；流式输出稳定布局与统一滚动跟随（仅位于底部时跟随，上滚后保持阅读位置）；
- **v3.0.58 优化增补（第 1、2、13 项）**：原生弹窗新增 `AutoFitDialog` 行高测量与自适应（`SurfaceDialog` 加载时自动修正过小固定行高 / 收紧多余空白），全部弹窗回归接入统一布局健康断言（控件不越界 / 按钮不重叠 / 底部留白）与淡入完成等待；全量视觉回归覆盖四主题 × 100% / 125% / 150% 缩放与 175% 走查，`tools/visual_regression.py` 支持 `--mask` 与 `masks.json` 动态区域掩码，`tests/visual_baselines/` 收录 66 张稳定弹窗截图；数据备份新增还原前差异预览、导出到指定位置 / 外部 ZIP 校验导入 / Web 上传导入 / 删除旧备份、校验状态与搜索 / 标签筛选、自动备份上次 / 下次时间状态与后台周期维护；视觉精细度统一成功 / 失败 / 信息轻提示（原生 `AppToast`、Tk `show_toast(kind)`、Web `toastOk` / `toastErr`）、语义状态胶囊与空状态插画、舒适 / 紧凑密度切换（Design Tokens `density` + Web 主题菜单切换 + 原生 / Tk 密度辅助）；
- **设备卡片与稳定性修复**：左侧远程设备卡片不再显示「分组：」前缀，直接显示分组名并按可用宽度紧凑展示「分组名 · 加密状态 · MAC」（原生支持悬停查看完整详情，Tk / Web 同步去掉前缀）；同步修复英文系统 Runner 上笔记保存中文乱码（RichTextBox 省略代码页头时按 GBK 解码）、小屏 / 高 DPI 回归适配与 GitHub Actions 稳定性问题，当前 CI 五个 job 全部通过；
- **v3.0.57**：四套主题会话适配（会话文字对比度适配）、SSH 主机「已连接」徽标、SSH 与 AI 结果区高度可拖动（`ssh_ai_height`）、开发者信息显示版本号；
- **v3.0.56**：高危修改方案二次确认批准（不再永久禁用，批准时列出命中规则并要求再次确认，记录 `lint_override`）；
- **v3.0.55 / v3.0.54**：SSH 终端每台主机独立会话；每个主机的 AI 诊断会话独立；
- 更早版本（原生 v3.0.18 ～ v3.0.57 与 WebView2 v2.0.2）的完整更新记录见 **[CHANGELOG.md](./CHANGELOG.md)**。

---

<a id="contact"></a>

## 十一、交流与联系

- **作者**：[zhaoxixc](https://github.com/zhaoxixc)
- **邮箱**：`fudanwuxi@126.com`
- **问题反馈**：欢迎通过 [GitHub Issues](https://github.com/zhaoxixc/aiops/issues) 提交 Bug、功能建议或使用问题（请勿在公开 Issue 中粘贴 API Key、配对码或真实内网日志）。

---

<div align="center">

**Windows AI助手** · 先取证，再下结论；所有修改，由你批准。

</div>
