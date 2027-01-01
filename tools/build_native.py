"""Build the native WinForms controller and its per-user installer."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from build_webview2 import ROOT, BUILD, DIST, CSC, ISCC, CLIENT, CONTROLLER, build_backend
import release_meta
import version_sync

OUTPUT = DIST / "原生管理端"
TEST_HOST = "管理端回归测试.exe"
GUIDE_RELEASE_NOTES = (
    '四项界面与客户端体验修复（v3.0.58，原生 / Tk / Web 三端同步）：① 主题名「黑夜主机」统一更正为「黑夜主题」（三端主题菜单 / 按钮文案 / 文档 / 测试）。② 原生管理端右侧修改方案详情 RichTextBox 初始化与 RenderFixDetail() 统一使用当前主题 token（Theme.Surface1 背景 / Theme.TextPrimary 前景），完整方案弹窗正文同步使用主题 token，修复黑夜主题下黑字暗底不可读。③ 原生管理端操作记录筛选栏改用圆角输入壳搜索框与圆角自绘 RoundedDropDown 状态下拉（搜索框 64% / 状态 36%，单行提示垂直居中省略溢出），筛选无匹配时保留搜索框、下拉与列表空态提示「没有符合条件的操作记录」，不再被 EmptyFixView 覆盖筛选行。④ Tk 客户端将「信任管理」与「开机自启」从主界面底部迁入客户端设置菜单，双击右上角「管理员 / 标准用户」身份徽标打开，菜单显示已信任数量与开机自启状态并支持切换（保持默认启用），同步更新安全提示与使用帮助。\n'
    '主题切换后 AI 诊断与 SSH AI 执行输出颜色错乱根因修复（v3.0.58，原生）：修复原生管理端在四套主题间切换后，AI 诊断会话与 SSH 终端 AI 执行输出中行内代码 / 用户气泡 / 高亮等区域颜色错乱的问题。根因有二：① RichEdit 加载 RTF 后会按首次用色顺序重排并去重 colortbl，v3.0.57 以固定 24 色顺序的新主题颜色表整体覆盖，导致正文中的 \\cfN / \\highlightN 索引错位（切主机时按当前主题重新生成 RTF 所以暂时正常，再切主题又出错）；② WinForms RichTextBox.ForeColor 赋值会把整篇文本重设为单一颜色，主题切换时通用 Recolor 在刷新 RTF 前修改 ForeColor，破坏了行内代码 / 标题 / 错误提示等语义色。现四套主题 24 个语义色槽去重；Rtf.ReplaceThemeColors(rtf, oldTheme, newTheme) 逐项解析现有 colortbl 并按旧主题槽位 -> 新主题槽位映射颜色值（保持条目顺序与正文引用不变，并同步映射控件默认前景色条目）；ChatFeed 记录内容实际主题 contentTheme，RefreshThemeRtf(backColor, foreColor) 先读取旧 RTF 再更新底色 / 前景色并回写映射后的 RTF，Recolor 对 ChatFeed 走专用路径；真实会话连续切换四套主题及两轮循环后行内代码与用户气泡颜色均保持正确。\n'
    '测试（v3.0.58）：新增 tests/v3058_test.py（四套主题 24 色唯一性、ReplaceThemeColors / ChatFeed contentTheme / RefreshThemeRtf / Recolor 专用路径 / RegressionDialogs 探针静态锚点、RichEdit 重排去重与 ForeColor 单色化根因探针、四套主题两轮切换颜色行为探针、文档与版本校验、C# 5 语法 / 禁用词 / 编码检查）；tests/v3042_test.py ~ v3057_test.py 适配版本号 3.0.58 / 1.48 与主题适配锚点；windows_native/RegressionDialogs.cs 新增真实 ChatFeed 连续切换四套主题两轮的行内代码 / 用户气泡颜色回归；完整回归、原生回归四模式与安装器迁移 / 升级 / 正式包验证全部通过。\n'
    '版本号同步更新为原生 v3.0.58、桌面版 v1.48；dist/data 真实数据与历史安装包（含 v3.0.57 安装包与 v1.47 免安装版 / 快速启动版 zip）保持不动。\n'
    '四套主题会话适配、开发者信息版本号与 SSH 终端体验优化（v3.0.57，原生 / Tk / Web 三端同步）：① 修复切换黑夜 / 护眼 / 墨水主题后会话中用户气泡、待确认方案卡片、Markdown 正文 / 行内代码 / 代码块 / 引用 / 表格表头、工具步骤标签、过程说明、附件与文档标签等出现浅底浅字或硬编码浅底导致文字看不清的问题：Web 补齐主题语义变量并在非默认主题统一覆盖，Tk 新增会话语义色并统一聊天与 SSH AI 区域渲染，原生按当前主题动态生成会话 RTF 颜色表并在切换主题时替换已有会话 colortbl（保留内容、格式与叠加卡片），表格 / 代码叠加卡片同步跟随主题。② 双击 AI 图标（品牌图标 / 欢迎页图标）的「开发者信息」弹窗新增「版本信息」行（桌面版 v1.47 / 原生 v3.0.57）。③ SSH 终端左侧主机卡片仅在会话存活时显示「已连接」徽标，未连接不显示任何状态（Web / Tk / 原生同步）。④ SSH 终端与下方 AI 执行窗口之间新增可上下拖动分隔条：拖动调整 AI 执行结果区高度、双击恢复默认，高度分别记忆到 localStorage / ui_state.json 的 ssh_ai_height（Web / Tk / 原生同步）。\n'
    '测试（v3.0.57）：新增 tests/v3057_test.py（四套主题语义色与对比度探针、开发者信息版本号、SSH 左侧主机连接徽标与未连接无状态、SSH AI 执行窗口上下拖动高度与持久化、三端静态锚点、Tk 行为探针、Web 真实页面 Playwright 探针、文档与版本校验、C# 5 语法 / 禁用词 / 编码检查）；tests/v3042_test.py ~ v3056_test.py 适配版本号 3.0.57 / 1.47；windows_native/RegressionDialogs.cs 新增主题 RTF 颜色表切换 / 开发者信息版本行 / SSH 主机连接徽标 / AI 窗口拖动分隔条回归；完整回归、原生回归四模式与安装器迁移 / 升级 / 正式包验证全部通过。\n'
    '版本号同步更新为原生 v3.0.57、桌面版 v1.47；dist/data 真实数据与历史安装包（含 v3.0.56 安装包与 v1.46 免安装版 / 快速启动版 zip）保持不动。\n'
    '高危修改方案二次确认批准（v3.0.56，原生 / Tk / Web 三端同步）：修复远程 AI 诊断生成的待确认方案命中高危命令黑名单（如 reg delete 清理卡巴斯基残留安装记录）时「批准并执行」按钮置灰无法点击的问题。三端待确认方案按钮不再因 lint_violations 禁用：卡片与详情显示高风险操作提醒及命中规则，点击批准先弹出包含命中规则的二次确认（远程方案同时说明目标设备与对方客户端在线要求），确认后以 force=true 调用 POST /api/fixes/<id>/approve；后端 fixes.approve_fix(fix_id, force=False) 未带 force 时返回 400 + requires_confirm + risk 且不启动执行，force=true 才批准并写入 lint_override / lint_override_at；Web / Tk / 原生三端同步，手动命令原有 force 二次确认行为不变。\n'
    '测试（v3.0.56）：新增 tests/v3056_test.py（后端二次确认 / force 执行 / lint_override、三端锚点、Tk approve_fix 行为探针、Web 真实页面 Playwright 探针、文档与版本校验、C# 5 语法 / 禁用词 / 编码检查）；tests/v3042_test.py ~ v3055_test.py 适配版本号 3.0.56 / 1.46；windows_native/RegressionDialogs.cs 新增原生高风险方案按钮可点击 + 二次确认后 force 执行回归；完整回归、原生回归四模式与安装器迁移 / 升级 / 正式包验证全部通过。\n'
    '版本号同步更新为原生 v3.0.56、桌面版 v1.46；dist/data 真实数据与历史安装包（含 v3.0.55 安装包与 v1.45 免安装版 / 快速启动版 zip）保持不动。\n'
    'SSH 终端多主机会话保持、去底部提示、AI 输出样式与当前会话导出文件名优化（v3.0.55，原生 / Tk / Web 三端同步）：① SSH 终端每台主机独立会话：点击左侧主机只切换视图，不调用 /api/ssh/close 关闭其他主机的会话，每台主机独立保存 SSH 会话、终端画面与回滚历史、AI 执行状态与输出，切回时恢复；仅应用退出、删除主机或显式断开时关闭对应会话；后端 /api/ssh/ai 互斥由全局改为按 SSH 会话（_SSH_AI_BY_SESSION），不同主机可并发执行 AI，同一会话并发仍返回 409 ssh_ai_busy。② 去除 SSH 底部提示：Web 移除 .ssh-side-tip，原生 / Tk 移除底部整行「提示：点击左侧主机直接连接…」，并同步移除原生 / Tk 左侧「右键空白处：添加主机 / 新建分组」提示。③ SSH AI 执行输出样式参考 AI 诊断（三端同步）：用户任务改为右对齐浅绿气泡，新增助手头部（Windows AI助手 · 模型），去掉「AI 回答：」标签，保留可折叠思考、过程说明、步骤标签 + 命令/输出代码块与最终 Markdown 回答。④ 导出「当前会话」文件名改为 AI诊断_主机名_IP地址_年月日时分秒.md：仅 scope=session 生效（scope=current/all 保持 排障报告_当前设备_… / 排障报告_… 原名），本机取主机名 + 本机出网 IP（/api/status 新增 local_ip），远程取设备主机名/名称 + 主机地址；后端新增 GET /api/report/filename?scope=session&device_id=，下载响应 Content-Disposition 与 X-Export-Filename 同步，Web / Tk / 原生 / WebView2 宿主均使用新文件名。\n'
    '测试（v3.0.55）：新增 tests/v3055_test.py（SSH 多主机会话保持与切换、去除底部/左侧提示、AI 输出样式三端锚点、会话导出文件名 / 本机出网 IP / HTTP 接口 / 宿主透传、后端按会话 AI 互斥、文档与版本校验、C# 5 语法 / 禁用词 / 编码检查）；tests/v3042_test.py ~ v3054_test.py 适配版本号 3.0.55 / 1.45；tests/ssh_terminal_test.py、tests/desktop_test.py、tests/webview2_test.py 与 windows_native/RegressionDialogs.cs 适配新样式与去除提示断言，并新增多主机切换回归；其余回归与安装器场景保持通过。\n'
    '版本号同步更新为原生 v3.0.55、桌面版 v1.45；dist/data 真实数据与历史安装包（含 v3.0.54 安装包与 v1.44 免安装版 / 快速启动版 zip）保持不动。\n'
    '每个主机的 AI 诊断会话独立（v3.0.54，原生 / Tk / Web 三端同步）：修复在左侧切换不同主机（本机 / 远程设备）后 AI 诊断会话仍沿用上一台主机的对话历史与上下文的问题。① 后端 app/state.py 按主机保存独立的 AI 对话历史（本机沿用 data/history.json，每台远程主机为 data/device_history/<hash>.json）与独立会话标识（本机 data/session.json，远程 data/device_sessions.json），AI 对话读写、报告「当前会话」筛选与修改方案 session_id 均按主机隔离；「新会话」只清空当前主机对话并更换该主机会话标识，其他主机记录保留；删除设备时同步清理该主机历史；历史图片清理按全部主机引用判定，避免误删其他主机仍在引用的图片。② 原生管理端、Tk 管理端与 Web / WebView2 切换主机时重新加载该主机自己的对话历史（无历史显示欢迎页）；诊断 / 体检进行中阻止切换主机或操作设备，避免流式输出混入另一台主机的会话；启动恢复与当前主机失效回退本机时同步加载对应主机对话。③ 报告「当前会话（本次诊断）」统计、导出与三端导出入口均按当前主机 device_id 取该主机独立的 session_id 过滤，不混入其他主机的记录。\n'
    '测试（v3.0.54）：新增 tests/v3054_test.py（按主机独立历史 / 会话标识 / 报告会话过滤 / 方案 session_id / 图片隔离 / 删除设备清理、HTTP 接口 /api/chat/history、/api/chat/reset、/api/desktop/init、/api/report 与 /api/report/summary、三端切换与「新会话」锚点、文档与版本校验、C# 5 语法 / 禁用词 / 编码检查）；tests/v3042_test.py ~ v3053_test.py 适配版本号 3.0.54 / 1.44；其余回归保持通过。\n'
    '版本号同步更新为原生 v3.0.54、桌面版 v1.44；dist/data 真实数据与历史安装包（含 v3.0.53 安装包与 v1.43 免安装版 / 快速启动版 zip）保持不动。\n'
    '对话滚轮平滑滚动同步修复（v3.0.53，原生）：修复原生管理端对话中 Markdown 表格 / 代码块叠加卡片在鼠标滚轮平滑滚动后偶发错位、压住正文或表格占位区短暂空白的问题。根因是 RichEdit20W 的滚轮（及键盘）平滑滚动由内部定时器（WM_TIMER）逐帧推进，最后一帧只移动滚动位置、不再触发 WM_PAINT，而 ChatFeed 未把 WM_TIMER 纳入滚动消息，叠加卡片停留在上一帧位置，直到下一次重绘或滚动才恢复；现将 WM_TIMER 纳入 IsScrollMessage，定时器每次滚动后同步叠加卡片位置并刷新「回到底部」按钮状态，滚轮跨过表格占位段落的每一帧及最后一帧卡片均与正文占位段落对齐。新增原生回归断言：按真实会话布局（长表格占位 + 表格后正文）直接发送 WM_MOUSEWHEEL 并等待平滑滚动结束，逐步校验叠加卡片 Top / 显隐与占位段落一致。\n'
    '测试（v3.0.53）：新增 tests/v3053_test.py（Feed.cs / RegressionDialogs.cs 的 WM_TIMER 滚动同步锚点与回归断言、文档与版本校验、C# 5 语法 / 禁用词 / 编码检查）；tests/v3042_test.py ~ v3052_test.py 适配版本号 3.0.53 / 1.43；原生回归 dialogs 新增 v3.0.53 对话滚轮平滑滚动同步断言与 PASS 行；其余回归与安装器场景保持通过。\n'
    '版本号同步更新为原生 v3.0.53、桌面版 v1.43；dist/data 真实数据与历史安装包（含 v3.0.52 安装包与 v1.42 免安装版 / 快速启动版 zip）保持不动。\n'
    '对话输出与滚动重绘修复（v3.0.52，原生 / Tk / Web 三端同步）：① 原生管理端：ChatFeed 在 RichEdit 每次绘制前先同步 Markdown 表格 / 代码块叠加卡片位置，补齐非客户区滚动条拖动、EM_SCROLL、鼠标 / 键盘滚动与 WM_PAINT / WM_NCPAINT 重绘路径，并按滚动位置 / 宽高 / 缩放缓存跳过无变化的重复重排；替换 Markdown、追加流式文本、清屏与大字号缩放统一使用 WM_SETREDRAW 合并到同一帧绘制，修复流式输出、最终 Markdown 切换及拖动滚动条时卡片与正文错位重叠、表格占位区短暂空白（停下后有时恢复）的问题；同时修正大字模式下代码卡片占位段落高度被重复缩放的问题。② Web / WebView2：移除 .msg 与长回答的 content-visibility: auto / contain-intrinsic-size 离屏优化，避免滚动时出现空白块与高度跳动；自动跟随滚动改为仅在位于底部时生效，用户上滚或拖动滚动条查看历史时暂停跟随，发送新消息 / 恢复历史时恢复跟随并回到底部。③ Tk：ScrollFrame 记录跟随状态，用户上滚 / 拖动滚动条后自动回底不再把视图拉回，上翻查看时内容增长按像素保持当前阅读位置；MarkdownText 重新计算高度时按表格窗口实际撑高的行高公式补足差量，消除表格下方多预留的大块空白。\n'
    '测试（v3.0.52）：新增 tests/v3052_test.py（原生 Feed.cs / RegressionDialogs.cs 锚点与滚动重绘断言、Web 去除 content-visibility / 跟随滚动锚点、Tk MarkdownText 表格高度与 ScrollFrame 跟随行为探针、C# 5 语法 / 禁用词 / 编码检查）；tests/v3042_test.py ~ v3051_test.py 适配版本号 3.0.52 / 1.42；原生回归 dialogs 新增 v3.0.52 滚动重绘同步断言与 PASS 行；其余回归与安装器场景保持通过。\n'
    '版本号同步更新为原生 v3.0.52、桌面版 v1.42；dist/data 真实数据与历史安装包（含 v3.0.51 安装包与 v1.41 免安装版 / 快速启动版 zip）保持不动。\n'
    '运行数据维护弹窗布局整理与按钮功能校验、客户端开机自启（v3.0.51，原生 / Tk / Web 同步）：① 数据维护弹窗按钮布局整理（三端同步）：占用统计卡片最后一项（运行日志）通栏显示；分类清理的 5 个按钮单独成行、等宽对齐（清理临时文件 / 清理旧截图 / 清理主机信息 / 轮转超限日志 / 一键清理旧备份）；底部操作栏按左侧辅助入口（打开数据目录 / 远程审计…）与右侧保存 / 关闭（保存保留策略 / 关闭）分组对齐，不再散乱换行。原生新增 DialogActionBar（等宽按钮行）与 DialogFooter（左右分组底栏）并由 RegressionDialogs 断言对齐 / 等宽 / 铺满内容宽度；Tk 按文字实测宽度统一 5 个清理按钮宽度并左对齐辅助入口、右对齐保存与关闭；Web 维护弹窗加宽到 740px、新增 5 列等宽 .maint-clean-row、底栏左侧数据目录 / 远程审计与右侧保存策略 / 关闭，并修复 Esc 按弹窗叠加顺序关闭（远程审计 → 数据维护 → 模型设置）。② 数据维护按钮功能校验：原生回归端到端验证「保存保留策略 → 已保存」「远程审计… → 审计日志弹窗」「清理临时文件 → 预览确认 → 清理完成并删除探针文件」，后端 /api/maintenance 系列接口覆盖六项保留策略保存与截断、五类清理预览（不删除）与执行（临时文件 / 旧截图 / 主机信息 / 日志轮转 / 旧备份并跳过受保护方案）、打开数据目录与远程审计接口。③ 客户端开机自启（默认启用）：客户端主窗口右下角新增「开机自启」复选框并默认勾选；开关持久化到 agent.json（与配对码字段合并保存互不覆盖），启用时写入 HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run 的「Windows AI助手-客户端」值（客户端 exe 或 desktop_agent.py + --autostart），关闭时删除；启动时自动校正启动项；--autostart 登录自启时静默在系统托盘后台运行等待连接（不弹 UAC / 不打断登录），托盘不可用时正常显示窗口；客户端帮助补充开机自启说明；卸载脚本与原生安装器卸载时清理该启动项。\n'
    '测试（v3.0.51）：新增 tests/v3051_test.py（数据维护接口与五类清理功能、开机自启默认启用 / 持久化 / 注册表读写（独立测试子键）/ 启动同步 / 测试开关、三端布局与客户端静态锚点、C# 5 语法 / 禁用词 / 编码检查）；tests/v3042_test.py ~ v3050_test.py 适配版本号 3.0.51 / 1.41；tests/desktop_test.py 新增 Tk 数据维护布局与按钮功能、客户端开机自启复选框与注册表开关断言；tests/webview2_test.py 新增 Web 数据维护布局与按钮端到端断言；原生回归 dialogs 新增数据维护布局与按钮功能断言及 v3.0.51 PASS 行；tests/exe_test.py / desktop_test.py / webview2_test.py / native_regression.py 启动协助端时设置 ITEXE_AUTOSTART_DISABLE=1 避免测试写入真实启动项；functional / visual / stress 与安装器三场景保持通过。\n'
    '版本号同步更新为原生 v3.0.51、桌面版 v1.41；dist/data 真实数据与历史安装包（含 v3.0.50 安装包与 v1.40 免安装版 / 快速启动版 zip）保持不动。\n'
    'SSH 终端工具栏精简、拖拽上传、主机密码保存与常用快捷键（v3.0.50，原生 / Tk / Web 三端同步）：① SSH 终端工具栏移除「清屏」「重连」「断开」按钮（清屏保留在终端右键菜单并延续类似 clear 保留提示符的行为；切换主机或在终端输入 exit 即可断开；再次点击主机即可重连），并修复按钮文字被截断成「...」的问题：原生工具栏列宽按实测文字宽度调整为 ☰ 40 / 主机管理 88 / 设置·导出·上传·下载各 56，Tk 胶囊按钮按文字宽度自适应，Web 保持紧凑按钮。② SSH 终端支持把本地文件 / 文件夹直接拖入终端上传到主机家目录：原生 SshTerminalView 开启 AllowDrop 并在 DragEnter / DragOver / DragDrop 接收 FileDrop 触发 FilesDropped → StartUploadAsync(paths, \".\")；Tk 终端画布在运行环境带 tkdnd 时注册放置目标并绑定 <<Drop>> 解析 Tcl 文件列表（缺失时静默降级）；Web #sshScreen 监听 dragenter / dragover / drop 调用 sshUploadFiles（沿用 20MB 上限与 base64 上传）；未连接时提示「SSH 未连接，无法上传文件」。③ 密码弹窗收紧底部空白（原生 540×168，原 248；Tk 540×150，原 236；Web 收紧 .ssh-pwd-card 内边距与间距），主机管理新增「密码（密码认证）」掩码输入框（仅密码认证显示，编辑回填、保存提交）：后端 app/ssh_terminal.py 对密码认证主机的 password 经 secret.protect_text（Windows DPAPI）加密后写入 ssh_connections.json（磁盘无明文；分组重命名 / 删除 / touch 写回统一经 _write_connections 保护），list_connections 解密还原（空密码不返回字段），save_connection 按 password 字段更新 / 清除（非密码认证清除），新增 saved_connection_password 且 /api/ssh/open 在 auth=password 未传密码时可按 connection_id 取回本机保存的密码；三端点击已保存密码的主机直接连接不再弹窗询问，连接成功后清空内存 / 输入框中的明文密码，未保存密码仍弹窗询问本次密码。④ SSH 终端支持常用快捷键组合（三端一致）：Ctrl+A 行首、Ctrl+E 行尾、Ctrl+U 删至行首、Ctrl+K 删至行尾、Ctrl+W 删除前一词、Ctrl+L 清屏、Ctrl+R 反向搜索、Ctrl+Z 挂起、Ctrl+D EOF、Ctrl+[ ESC、Ctrl+2..8 控制字符与 Alt+字母 ESC 前缀（Alt+B / Alt+F / Alt+D 按词操作），保留 Ctrl+C 复制选区、Ctrl+V 粘贴、Ctrl+Insert / Shift+Insert 与 Ctrl+Shift+C / V；原生抽取 ControlSequence / AltSequence / ShortcutForTest，Tk 扩充 _CTRL_SEQ 并支持 Alt 分支，Web 扩充 SSH_CTRL 并新增 document 级 sshDocKeyDown（拖选文本后焦点离开输入框同样生效并阻止 Ctrl+U 查看源代码等浏览器默认行为）。\n'
    '测试（v3.0.50）：新增 tests/v3050_test.py（密码 DPAPI 加密落盘 / 解密还原 / 清除与保留 / connection_id 兜底 / 分组写回无明文、三端静态锚点与快捷键映射、C# 5 语法 / 禁用词 / 编码检查）；tests/v3042_test.py ~ v3049_test.py 适配版本号 3.0.50 / 1.40；tests/ssh_terminal_test.py 更新为密码加密保存断言（148 项）；tests/desktop_test.py 新增 Tk 工具栏精简与按钮宽度、密码弹窗高度、拖拽上传（未连接提示 / 路径解析）、快捷键、主机密码保存与直连（255 项）；tests/webview2_test.py 新增 Web 工具栏按钮移除、主机密码保存 / 回填 / 直接连接不再弹窗、密码弹窗流程与快捷键断言；原生回归 dialogs 新增工具栏按钮完整显示（☰ 不被截断）、拖拽上传接线、快捷键映射、主机密码加密保存与回填断言及 v3.0.50 PASS 行；functional / visual / stress 与安装器三场景保持通过。\n'
    '版本号同步更新为原生 v3.0.50、桌面版 v1.40；dist/data 真实数据与历史安装包（含 v3.0.49 安装包与 v1.39 免安装版 / 快速启动版 zip）保持不动。\n'
    '常用工具命令修复、拖拽排序与分页、导出当前会话与 SSH 文件传输（v3.0.49，原生 / Tk / Web 三端同步）：① 修复常用工具里 CMD 命令（例如 netsh wlan show interfaces）点击运行弹出「Windows 找不到文件」的问题：新增 quick_tools.command_launch_plan()，普通命令不再把整条命令作为 start 的可执行文件名，而是用 cmd.exe /d /s /k "<命令>" 在独立新控制台执行并保留输出，控制面板 / ms-settings: 等 GUI 命令用隐藏的 cmd.exe /d /s /c "<命令>" 启动，网址继续由默认浏览器打开。② 常用工具卡片支持拖拽排序并持久化（quick_tools.reorder_tools 与 POST /api/quick-tools/reorder），卡片区按可用宽高动态分页（列 × 行），底部翻页栏提供上一页 / 下一页、当前页码与页码输入跳转，窗口缩放保持所在页、添加 / 上传后跳末页。③ 导出报告新增「仅导出当前会话（本次诊断）」：报告记录与修改方案登记 session_id，report.report_summary / build_report 与 GET /api/report 支持 scope=session，原生 / Tk / Web 三端均新增当前会话导出入口，文件名带「当前会话」标记。④ SSH 终端支持上传本机文件 / 目录到主机与从主机下载文件 / 目录到本地（复用系统 OpenSSH scp.exe 与 ConPTY，密码只在提示中自动应答不写入命令行与日志，支持密钥 / Agent / 代理跳转 / 主机指纹确认 / 取消 / 临时文件清理），新增 /api/ssh/upload、/api/ssh/download 与 transfer/status|file|archive|cancel|release 接口。\n'
    '测试（v3.0.49）：新增 tests/v3049_test.py（CMD 启动计划与干跑、排序与分页、当前会话报告、SSH 文件传输端到端与三端静态锚点、C# 5 语法 / 禁用词 / 编码检查）与 tests/fake_scp.py；tests/v3042_test.py ~ v3048_test.py 适配版本号 3.0.49 / 1.39；tests/desktop_test.py 新增 Tk 分页 / 排序与当前会话导出；tests/webview2_test.py 更新 SSH 菜单与文件传输入口断言；原生回归 dialogs 新增分页 / 排序、当前会话导出、SSH 上传 / 下载按钮与菜单断言；functional / visual / stress 与安装器三场景保持通过。\n'
    '版本号同步更新为原生 v3.0.49、桌面版 v1.39；dist/data 真实数据与历史安装包（含 v3.0.48 安装包与 v1.38 免安装版 / 快速启动版 zip）保持不动。\n'
    '对话表格与代码卡片层级修复（v3.0.48，原生）：修复原生管理端对话最终回答中的 Markdown 表格 / 代码块卡片被 RichTextBox 正文遮挡、只显示占位空白的问题。根因是 WinForms Controls.Add 将叠加卡片放到 z-order 末尾（正文控件之后），正文背景不透明遮住卡片；新增 ChatFeed.RaiseOverlays() 在挂载或新增卡片后对卡片调用 BringToFront() 提到正文之上，再通过 overlaysChanged 回调保持「回到底部」按钮在最上层，滚动 / 缩放 / 清屏后层级保持正确，排障数据表格与只读命令代码块恢复完整显示。\n'
    '测试（v3.0.48）：新增 tests/v3048_test.py（Feed.cs 层级修复锚点、RegressionDialogs.cs 代码卡片 / 表格卡片 z-order 断言、C# 5 语法 / 禁用词 / 编码检查）；tests/v3042_test.py / v3043_test.py / v3044_test.py / v3045_test.py / v3046_test.py / v3047_test.py 适配版本号 3.0.48 / 1.38；原生回归 dialogs 新增 v3.0.48 PASS 行（确认卡片位于 RichTextBox 之前、回到底部按钮位于最上层），functional / visual / stress 与安装器三场景保持通过。\n'
    '版本号同步更新为原生 v3.0.48、桌面版 v1.38；dist/data 真实数据与历史安装包（含 v3.0.47 安装包与 v1.37 免安装版 / 快速启动版 zip）保持不动。\n'
    '弹窗比例优化、常用工具文字精简与安装目录自定义（v3.0.47，原生 / Tk / Web 三端同步）：① 笔记右键弹窗（新建目录 / 新建笔记 / 重命名等）：无说明文字时移除空白说明行，原生弹窗收紧为 400×152 紧凑排布（圆角卡片 82px 紧贴顶部内边距、输入框 40px、底部按钮 36px），Web 弹窗同步收紧为 400px 宽并压缩间距，消除多余留白。② 常用工具文字精简：三端移除页面顶部说明段、空状态说明、目标字段长示例与表单底部 CMD 示例等说明性文字，表单标签统一为简洁的 名称（可选）/ 类型 / 目标，原生编辑弹窗去除重复说明头并收紧间距。③ 安装器：packaging/native.iss 显式设置 DisableDirPage=no，安装向导显示选择目标位置页面，可自定义安装目录（默认仍为当前用户 LocalAppData 下的 Windows AI助手，保持无需管理员权限）。\n'
    '测试（v3.0.47）：新增 tests/v3047_test.py（三端静态锚点、弹窗尺寸与说明文字移除断言、安装器 DisableDirPage=no 断言、C# 5 语法 / 禁用词 / 编码检查）；tests/v3042_test.py / v3043_test.py / v3044_test.py / v3045_test.py / v3046_test.py 适配版本号 3.0.47 / 1.37 与常用工具简洁标签；tests/webview2_test.py 新增 Web 弹窗比例与常用工具文字精简端到端断言；原生回归 dialogs 新增输入弹窗紧凑尺寸与说明文字移除断言，functional / visual / stress 与安装器三场景保持通过。\n'
    '版本号同步更新为原生 v3.0.47、桌面版 v1.37；dist/data 真实数据与历史安装包（含 v3.0.46 安装包与 v1.36 免安装版 / 快速启动版 zip）保持不动。\n'
    '目录重命名与常用工具目标行修复（v3.0.46，原生 / Tk / Web 三端同步）：① 笔记目录右键菜单新增「重命名目录」（空白 / 目录 / 笔记原有菜单项保留）：重命名后同步更新磁盘目录、目录树、其中笔记路径、当前打开笔记的保存路径、最近打开与标签 / 版本历史索引；根目录不可重命名，同名校验与非空 / 非法字符校验与新建目录一致。② 修复原生管理端常用工具页面「目标」输入框与右侧「浏览…」按钮显示异常、不完整的问题：目标行容器原默认高度过高导致外层字段被裁切，现显式固定 34px（添加表单与「编辑常用工具」弹窗一致），输入框与「浏览…」按钮完整对齐显示。\n'
    '后端新增（v3.0.46）：app/notes.py 新增 rename_folder(rel_dir, new_name) 与 _migrate_folder_meta，重命名目录时迁移其下笔记的标签 / 最近打开 / 版本历史索引；server.py 新增 POST /api/notes/rename-dir（返回 dir / old_dir / tree）。\n'
    '测试（v3.0.46）：新增 tests/v3046_test.py（rename_folder 单测与元数据迁移、/api/notes/rename-dir 成功与错误处理、三端静态锚点、常用工具目标行高度锚点、C# 5 语法 / 禁用词 / 编码检查）；tests/desktop_test.py 新增 Tk 目录右键重命名端到端；tests/webview2_test.py 新增 Web 目录右键重命名端到端；tests/v3042_test.py / v3043_test.py / v3044_test.py / v3045_test.py 适配版本号 3.0.46 / 1.36；原生回归 dialogs 新增目录重命名及常用工具目标行 / 编辑弹窗布局断言，functional / visual / stress 与安装器三场景保持通过。\n'
    '版本号同步更新为原生 v3.0.46、桌面版 v1.36；dist/data 真实数据与历史安装包（含 v3.0.45 安装包与 v1.35 免安装版 / 快速启动版 zip）保持不动。\n'
    '按钮与快捷键优化（v3.0.45，原生 / Tk / Web 三端同步）：① 笔记页面：左侧栏收起 / 展开按钮（☰）统一为与 SSH 终端主机栏同款紧凑图标按钮（标准字号、34px 宽、边框色一致，不再被截断成「...」）；标题下「管理」下拉按钮为右侧箭头预留足够宽度，完整显示「管理」（不再显示「管...」）。② 笔记编辑区全面支持 Ctrl 快捷键组合：Ctrl+A 全选正文、Ctrl+B 加粗、Ctrl+Z 撤销、Ctrl+Y / Ctrl+Shift+Z 重做、Ctrl+方向键按词移动、Ctrl+Shift+方向键按词选择、Ctrl+Backspace / Ctrl+Delete 删除整词，并保留 Ctrl+C / Ctrl+X / Ctrl+V / Ctrl+Shift+V（纯文本）/ Ctrl+S 等组合（原生编辑区开启 ShortcutsEnabled 原生快捷键并在 ProcessCmdKey 统一分发，Web 端 Ctrl+A 仅选中笔记正文不选中页面其余界面，Tk 端补齐全部绑定）。③ 常用工具页面：优化添加表单布局（名称 + 类型同一行、目标整行并带「浏览…」、动作行提示与取消 / 添加按钮对齐；类型下拉改用圆角自绘控件，原生不再使用带生硬边框的原生 ComboBox）；空状态卡片自适应铺满整个展示区域（不再因固定宽度显示不全）；工具卡片改为圆角正方形（约 124px，仅展示图标与名称，超长名称省略号显示），左键单击（或 Enter / Space）直接打开；打开 / 编辑… / 删除收进右键菜单；新增编辑弹窗可修改名称、类型（自动识别 / 程序或文件路径 / CMD 命令）与目标路径，后端新增 app/quick_tools.update_tool 与 POST /api/quick-tools/update（校验目标、按需重提图标、清理不再被引用的旧上传副本）。\n'
    '后端新增（v3.0.45）：app/quick_tools.py 抽出 _prepare_target 并新增 update_tool(tool_id, name, target, kind)；server.py 新增 POST /api/quick-tools/update（返回 {ok, tool, tools}）。\n'
    '测试（v3.0.45）：新增 tests/v3045_test.py（update_tool 单测含图标按需重提与旧上传副本清理、/api/quick-tools/update 成功与错误处理、三端 v3.0.45 静态锚点、C# 5 语法约束、禁用词 / 缺字字符与编码检查）；tests/desktop_test.py 新增 Tk ☰ 样式一致 / Ctrl+A·B·Z·Y / 按词移动删除 / 常用工具方卡与编辑校验；tests/webview2_test.py 新增 Web 编辑区 Ctrl+A 全选 / Ctrl+B 加粗与常用工具方卡、右键菜单、编辑弹窗端到端；tests/v3040_test.py / v3042_test.py / v3043_test.py / v3044_test.py 适配版本号 3.0.45 / 1.35 与 ShortcutsEnabled=true 锚点；原生回归 dialogs 的 VerifyNotesDialog 新增 管理按钮宽度 / ☰ 宽度 / Ctrl+A·B·Z·Y 断言，VerifyQuickTools 改为 空状态铺满 / 圆角下拉 / 方卡 / 右键菜单 / 编辑更新 断言；原生 functional / visual / stress 与安装器三场景保持通过。\n'
    '版本号同步更新为原生 v3.0.45、桌面版 v1.35；dist/data 真实数据与历史安装包（含 v3.0.44 安装包与 v1.34 免安装版 / 快速启动版 zip）保持不动。\n'
    '六项界面与笔记增强（v3.0.44，原生 / Tk / Web 三端同步）：① 笔记工具栏精简：标题下仅保留常用文本编辑类按钮（保存 / 加粗 / 代码块 / 文字颜色 / 背景色 / 字号 / 管理），保持单行不换行；导入 Markdown / 导出 Markdown / 导出 HTML / 插入图片 / 编辑标签 / 按标签筛选 / 版本历史 / 回收站 / 备份全部笔记 / 打开笔记目录统一收进「管理 ▼ / 管理」圆角下拉菜单（原生按钮带下拉箭头）。② 笔记页面移除右侧大纲栏，编辑区占满整个右侧。③ 笔记左侧目录栏可收起 / 展开：标题行最左新增 ☰ 按钮（与 SSH 终端主机栏收起按钮一致），收起后隐藏目录栏、再次点击恢复，Web 端记住收起状态。④ 笔记支持 Ctrl+C 复制、Ctrl+X 剪切、Ctrl+V 粘贴（原生在窗体级 ProcessCmdKey 统一分发并改用 SelectedText 插入纯文本）；输入或粘贴网址（http / https / www.）自动识别为可点击链接，点击直接调用 POST /api/open-url 在默认浏览器打开（校验仅允许 http / https，支持干跑开关），右键菜单新增「打开网址」。⑤ 主界面新增「常用工具」内嵌页签（位于「笔记」右侧；Tk 在左侧栏「笔记」右侧并排）：无需新窗口即可添加 / 拖拽程序、文件、文件夹或 CMD 命令（例如 control 打开控制面板）；支持手动输入路径、选择文件上传（复制到数据目录并提取原图标，失败时显示内置图标）；卡片显示图标 / 名称 / 目标 / 类型，单击打开、可删除。后端新增 app/quick_tools.py 与 GET /api/quick-tools、POST /api/quick-tools/add|upload|delete|launch。⑥ 顶栏模型选择按钮左侧新增「主题」按钮：默认主题 / 黑夜主题 / 护眼主题 / 墨水主题四套配色实时切换全部界面与弹窗（Tk 递归重着色含 Toplevel 弹窗，原生动态调色板 + 深色标题栏 + 圆角菜单同步，Web html[data-theme] 与 CSS 变量），选择结果写入 ui_state.json 的 theme 字段并在启动时恢复；墨水主题下笔记文字与背景强制黑白（#111111 / #ffffff，代码块浅灰）、图片转灰度，原有文字颜色 / 背景色保存数据不丢失（未编辑时保存仍保留原色）。\n'
    '后端新增（v3.0.44）：app/quick_tools.py（快捷工具列表 / 添加 / 上传保存与图标提取 / 删除 / 启动、normalize_url 校验 http/https、ITEXE_QUICK_TOOLS_DRY_RUN 干跑）；server.py 新增 GET /api/quick-tools、POST /api/quick-tools/add|upload|delete|launch、POST /api/open-url，PUT /api/ui-state 新增 theme（default / night / eye / ink）并在 GET 返回；app/notes.py Markdown 导入导出支持链接（[文字](网址) 与裸网址转 <a href>）。\n'
    '测试（v3.0.44）：新增 tests/v3044_test.py（quick_tools 后端单测、/api/open-url 与 /api/ui-state theme、三端 v3.0.44 静态锚点、C# 5 语法约束、禁用词 / 缺字字符与编码检查）；tests/v3041_test.py / v3042_test.py / v3043_test.py 等历史测试适配版本号 3.0.44 / 1.34 与新工具栏 / 管理菜单 / 移除大纲锚点；tests/desktop_test.py 新增 Tk 七按钮单行 + 管理菜单 + 侧栏收起 + Ctrl+C/V 与网址点击干跑 + 墨水主题黑白与原色保留 + 常用工具内嵌 + 四套主题与弹窗换色；tests/webview2_test.py 新增 Web 管理菜单 / 侧栏收起 / 网址识别点击 / 四套主题含墨水黑白与弹窗配色 / 常用工具添加打开上传删除端到端；原生回归 dialogs 更新 VerifyNotesDialog（7 项单行工具栏、管理菜单、侧栏收起、Ctrl+C/V、网址点击、墨水文黑白与原色保留）并新增 VerifyQuickTools（常用工具页签、CMD 命令添加与打开干跑、上传 / 删除、四套主题换色与 ui_state 持久化）；原生 functional / visual / stress 与安装器三场景保持通过。\n'
    '版本号同步更新为原生 v3.0.44、桌面版 v1.34；dist/data 真实数据与历史安装包（含 v3.0.43 安装包与 v1.33 免安装版 / 快速启动版 zip）保持不动。\n'
    '笔记体验全面优化（v3.0.43，原生 / Tk / Web 三端同步）：① 自动保存：编辑停止后自动写入（Web / Tk 4 秒、原生 3 秒），标题状态显示「已保存 · 自动保存 HH:MM:SS」，手动保存仍显示「已保存」。② 版本历史：保存修改前后自动保留旧内容快照（30 秒内合并、每篇最多 30 个），历史弹窗可预览并一键恢复，恢复前先保存当前内容为新快照。③ 回收站：删除笔记改为移入回收站（可恢复 / 彻底删除 / 清空回收站，重名恢复自动追加「(已恢复)」）。④ 标签与最近打开：每篇最多 12 个标签（每个不超过 20 字），标题行显示标签，支持按标签筛选；侧栏显示最近打开的笔记。⑤ 全文搜索：标题 / 目录 / 正文不区分大小写，空格分隔多关键词 AND 匹配，可与标签筛选组合，结果带目录 / 标签 / 正文片段。⑥ Markdown 导入导出与备份：导出标准 Markdown（大字号段落转 #/##/### 标题、**加粗**、代码围栏、内嵌图片），支持选择多个 .md / .markdown / .txt 文件导入并解析为统一富文本；新增全部笔记 ZIP 备份（包含标签、历史版本与回收站）。⑦ 图片管理：原生与 Tk 新增「插图」按钮选择本地图片（原生支持拖拽图片文件到编辑区），最长边自动限制 1600px；Web 选中图片弹出图片条，可调 25% / 50% / 75% / 100% 宽度与左 / 中 / 右对齐或删除图片。⑧ 大纲导航：右侧「大纲」列表按 18px 以上大字号、整段加粗短段落或 `# 标题` 生成，原生 / Tk 点击跳转、Web 点击滚动定位。⑨ 快捷键与右键增强：Ctrl+Shift+V 粘贴为纯文本、代码块内 Tab / Shift+Tab 缩进、Web 工具栏加粗/代码块激活态、右键菜单增加「粘贴为纯文本」「粘贴图片」「插入图片…」。⑩ 界面保持兼容：新增「导入 / 导出MD / 标签 / 筛标签 / 历史 / 回收站 / 备份 / 插图」独立成第二行快捷操作，原有标题下 8 项主工具栏、目录树右键菜单项与三端数据格式保持兼容。\n'
    '后端新增（v3.0.43）：app/notes.py 新增版本历史 history_list / history_read / history_restore、回收站 list_trash / restore_trash / purge_trash / empty_trash、标签 set_tags、搜索 search_notes、Markdown import_markdown_text / export_markdown_note 与全部笔记备份 backup_zip；server.py 新增 GET /api/notes/search、/api/notes/history、/api/notes/history/read、/api/notes/trash、/api/notes/backup、/api/notes/export-markdown 与 POST /api/notes/tags、/api/notes/history/restore、/api/notes/trash/restore、/api/notes/trash/purge、/api/notes/trash/empty、/api/notes/import。\n'
    '测试（v3.0.43）：新增 tests/v3043_test.py（后端版本历史 / 回收站 / 标签 / 搜索 / Markdown 往返 / ZIP 备份、全部新增 HTTP 路由、三端笔记优化静态锚点、C# 5 语法与编码规范、禁用词与缺字字符检查）；原生回归 dialogs 的 VerifyNotesDialog 补充搜索框、最近按钮、第二行 8 项快捷操作、标签显示、大纲列表与右键粘贴为纯文本 / 插入图片校验；Web 端到端验证自动保存、历史恢复、标签与筛选、搜索、图片条、大纲、Markdown 导入导出、ZIP 备份、回收站恢复。\n'
    '版本号同步更新为原生 v3.0.43、桌面版 v1.33；dist/data 真实数据与历史安装包（含 v3.0.42 安装包与 v1.32 免安装版 / 快速启动版 zip）保持不动。\n'
    '笔记粘贴图片修复（v3.0.42，原生管理端）：修复 Windows 原生管理端笔记中粘贴图片仍失败或粘贴后显示空白的问题——截图工具与聊天软件写入的 32 位剪贴板位图（CF_DIB / CF_DIBV5）常把 alpha 字节写成 0 或保留未定义值，v3.0.41 直接按 alpha 解码，插入 RichTextBox 并扁平化到白底后变成全白图片；v3.0.42 在 DibToPng 中对未定义 alpha（BI_RGB / bV5AlphaMask=0）一律补 0xFF，标准 alpha 掩码下全 0 也补不透明，真实带透明通道的图片保持原样。剪贴板图片读取遇到剪贴板被占用（ExternalException）自动重试 5 次；NotesRich.PictToDataUri 修复 RichTextBox 把粘贴图片转存为 EMF 时右/下各 1 像素白边（按 (w+1)×(h+1) 渲染再裁回 w×h）；补充 CF_ENHMETAFILE / CF_METAFILEPICT 图元文件渲染与 HTML data:image base64 / file:/// 图片兜底。笔记视图 Ctrl+V 提升到主窗体 ProcessCmdKey 优先粘贴剪贴板图片（任意焦点均可，无图片时继续普通文本粘贴），先校验图片片段再替换选区，失败给出明确提示。新增 tests/v3042_test.py（19 项检查：版本同步、主窗体 Ctrl+V 图片快捷路径、DIBV5 / 32bpp alpha 处理、NotesRich EMF 1px 白边修复、剪贴板重试与图元文件 / HTML 兜底、原生回归锚点、Tk dib_to_rgba 的 DIBV5 alpha 一致性、C# 5 语法与编码检查）；原生回归 dialogs 的 VerifyNotesDialog 新增 CF_DIBV5 全 0 alpha 不透明、PasteClipboardImageOnly 快捷粘贴并保存、HTML data URI 兜底校验。版本号同步更新为原生 v3.0.42、桌面版 v1.32；dist/data 真实数据与历史安装包（含 v3.0.41 安装包、v1.31 zip）保持不动。\n'
    '四项界面与笔记增强（v3.0.41）：① 主界面「对话排查」页签更名为「AI诊断」，「导出报告」按钮从左侧栏移至「AI诊断」右侧（原生 / Tk / Web 三端同步）；顶栏顺序为「AI诊断 ｜ 导出报告 ｜ 新会话 ｜ 命令行 ｜ SSH 终端」，Tk 左侧栏改为 获取客户端·模型设置 / 📝 笔记（独占一行）/ 退出程序·清理报告记录。② 笔记标题下所有按钮合并为同一行 8 项——保存 / 导出 / 打开目录 / 加粗 / 代码块 / 文字颜色 / 背景色 / 字号；新增「字号」菜单（12 / 14 / 16 / 18 / 20 / 24 / 28 px，作用于选中文字并保留加粗 / 颜色 / 背景色，默认 14 px 不写入 HTML，三端统一 `<span style="color:…;background-color:…;font-size:18px;">`，兼容 px 与 pt 解析）；无选区点击「代码块」在光标处插入可填写的代码块区域（占位空格默认选中、直接输入覆盖、回车续行，光标在代码块内再次点击恢复普通段落）。③ 修复笔记粘贴图片无反应：Web 支持剪贴板图片文件与 text/html data-URI 图片回退，Tk 优先读取注册 PNG / CF_DIBV5 / CF_DIB / CF_BITMAP 多格式剪贴板图片并提示失败，原生多格式剪贴板转 PNG 后以 RTF 图片注入并校验；导出独立 HTML 文档时自动把笔记内相对路径的本地图片（仅限 notes 目录内，含 file://）嵌入为 data URI，导出文件移动到任意位置仍可显示。④ 双击管理端和客户端的绿底 AI 图标（品牌图标、欢迎页图标，Tk 另含助手头像；Web 管理端双击左上角 / 欢迎页绿底 AI 图标）弹出开发者信息两行文案「开发者：一颗种子」「联系方式：fudanwuxi@126.com」。\n'
    '测试（v3.0.41）：新增 tests/v3041_test.py（21 项检查：导出内嵌本地图片（相对 / ../ / file:// 限 notes 目录内）、Tk 字号规范化与 font-size 解析、/api/notes/export-html、三端 v3.0.41 静态锚点、原生 C# 5 语法约束、编码与禁用词检查）；tests/desktop_test.py 更新为 233 项检查（顶栏「AI诊断 → 导出报告 → 新会话」顺序与侧栏笔记独占一行、8 按钮同一行、字号 18px 与加粗 / 颜色 / 背景色保存重载往返、无选区代码块区域输入、多格式剪贴板图片粘贴、导出内嵌相对本地图片、开发者信息弹窗与双击绑定）；tests/webview2_test.py 新增 Web 端到端（顶栏顺序、开发者信息双击弹窗、8 按钮同一行与字号菜单、代码块区域、粘贴图片、导出内嵌本地图片）；原生回归 dialogs 更新 VerifyNotesDialog（单行 8 按钮、18px 加粗 / 颜色 / 背景色往返、无选区代码块区域）与 VerifySshDialog（AI诊断 / 导出报告 / 新会话顺序），并新增品牌图标 / 欢迎页绿底 AI 图标双击开发者信息校验；tests/v3038_test.py 69 项、tests/v3039_test.py 52 项、tests/v3040_test.py 26 项、tests/ssh_terminal_test.py 148 项、tests/exe_test.py 50 项、tests/tools_test.py 143 项及原生回归四模式、安装器三场景保持通过。\n'
    '版本号同步更新为原生 v3.0.41、桌面版 v1.31；dist/data 真实数据与历史安装包（含 v3.0.40 安装包与 v1.30 免安装版 / 快速启动版 zip）保持不动。\n'
    '五项界面与笔记增强（v3.0.40）：① 笔记界面精简（原生 / Tk / Web 三端同步）：去掉默认「我的笔记」根目录，目录树顶层直接显示目录与笔记；移除「新建笔记 / 新建目录」按钮与左侧格式下拉，全部改为右键圆角菜单操作（空白处新建笔记 / 新建目录固定创建到根目录，目录右键在此新建笔记 / 新建目录 / 删除目录，笔记右键打开 / 重命名 / 导出 / 删除笔记）；新建笔记默认 .md，名称显式带扩展名时按该扩展名创建。② 笔记标题下按钮仅保留「保存 / 导出 / 打开目录」（原「打开笔记目录」更名为「打开目录」并与保存 / 导出同排），复制 / 剪切 / 粘贴 / 全选 / 撤销 / 重做仅保留在右键菜单与快捷键中。③ 笔记富文本（三端同步）：新增格式工具栏「加粗 / 代码块 / 文字颜色 / 背景色」；笔记正文保存为带 `<!-- itexe-notes-rich:v1 -->` 标记的富文本 HTML 片段（p / b / span style=color+background-color / pre>code / img src=data:image/...;base64），旧纯文本笔记自动兼容降级；粘贴图片三端均内嵌为 data URI（Web 非 PNG 经 canvas 转 PNG，Tk 读取剪贴板 CF_DIB 并纯标准库转 PNG，原生 RichTextBox 以 RTF 图片注入 / 剪贴板粘贴并转回 PNG data URI）；单篇笔记上限提高到 20 MB。④ 导出改为独立 HTML 文档（app.notes.export_html_note 与 GET /api/notes/export-html，内嵌 CSS 与图片 data URI，导出文件名扩展名为 .html），导出文件中可正常看到粘贴的图片。⑤ Tk 客户端运行日志卡片改为 RoundedBox(autoheight=True)，高度随 6 行日志内容自适应收缩，消除下方约 265px 大片空白。\n'
    '测试（v3.0.40）：新增 tests/v3040_test.py（26 项检查：RICH_PREFIX / 旧纯文本降级 / 独立 HTML 导出文档 / 20 MB 上限、Tk 富文本 HTML 解析与 CF_DIB→PNG 单元测试、/api/notes/export-html 成功与 400/404 校验、三端笔记界面与富文本静态锚点、NotesRich.cs、客户端日志 autoheight、编码与禁用词检查）；tests/desktop_test.py 更新为 228 项检查（Tk 内嵌笔记 v3.0.40 流程：无默认根 / 无旧按钮 / 无格式下拉、空白与目录右键新建默认 .md、data URI 图片插入保存与导出 HTML 含内嵌图片、加粗 / 文字颜色 / 背景色 / 代码块保存重载往返、切换页签保留实例与内容、打开目录、重命名 / 删除 / 关闭重开；客户端运行日志卡片高度贴合 6 行）；tests/v3038_test.py 69 项、tests/v3039_test.py 52 项更新为与 v3.0.40 行为兼容；tests/webview2_test.py 新增 Web 笔记 v3.0.40 端到端（无默认根 / 右键新建 / 富文本加粗·颜色·背景色·代码块·内嵌图片保存重载）；原生回归 dialogs 重写 VerifyNotesDialog 验证 v3.0.40 笔记（无默认根 / 新按钮 / 格式下拉、根与目录右键新建、加粗 / 文字颜色 / 背景色 / 代码块保存重开往返、NotesRich 图片往返与剪贴板粘贴）；tests/ssh_terminal_test.py 148 项、tests/exe_test.py 50 项、tests/tools_test.py 143 项及原生回归四模式、安装器三场景保持通过。\n'
    '版本号同步更新为原生 v3.0.40、桌面版 v1.30；dist/data 真实数据与历史安装包（含 v3.0.39 安装包与 v1.29 免安装版 / 快速启动版 zip）保持不动。\n'
    '三项体验优化（v3.0.39）：① 笔记改为内嵌主界面视图（原生 / Tk / Web 三端同步，不再弹出独立窗口）：点击「笔记」按钮在当前主界面切换到笔记视图，切换页签保留编辑状态；左侧栏仿 SSH 终端左侧栏（目录树分层显示根目录 / 子目录 / 笔记，可折叠），支持右键弹出圆角菜单（空白处：新建笔记 / 新建目录；目录：在此新建笔记 / 新建目录 / 删除目录；笔记：打开 / 重命名 / 导出 / 删除笔记），可在指定目录中新建笔记；右侧为当前笔记标题 + 「已保存 / ● 未保存」状态 + 工具栏（保存 / 导出 / 打开笔记目录 / 复制 / 剪切 / 粘贴 / 全选 / 撤销 / 重做）+ 白色编辑页（参考有道云笔记风格），去除笔记界面的提示说明与空状态文字；支持 Ctrl+S 保存；新增「打开笔记目录」按钮（app.notes.open_directory() 与 POST /api/notes/open-dir，调用系统文件管理器打开 data/notes）。② SSH 终端清屏改为类似执行 clear 的样式（三端同步）：TerminalScreen.clear_keep_prompt() 清空可见屏幕 / 回滚历史 / 滚动区域，并把当前提示符行（或底部最近的非空提示符行，提示符后已输入的命令一并保留）复制到首行并恢复光标列；SshSession.clear_screen() 改用 clear_keep_prompt()（clear_all 与 CSI 3J 的完整清屏语义不变），POST /api/ssh/clear 仍返回 reset 完整快照；三端清屏按钮提示同步更新为「清空屏幕与回滚历史并在顶部保留提示符」。③ 客户端运行日志区域优化（Tk 客户端）：日志 Text 固定 height=6、wrap="none"、右侧滚动条，约显示 6 条日志、更多可上下滚动查看；新增「收起日志 / 展开日志」按钮（toggle_logs），日志卡片不随窗口拉伸；初始窗口高度约 780，窗口映射后（after 80ms）与收起 / 展开日志时按真实内容高度适配（allow_shrink），日志追加与连接状态更新不再自动撑高窗口。\n'
    '测试（v3.0.39）：新增 tests/v3039_test.py（52 项检查：open_directory() 与 /api/notes/open-dir、clear_keep_prompt() 提示符保留（当前提示符行 / 带已输入命令 / 着色样式 / 底部提示符行 / 非提示符完整清空）与 clear_all 回归、SshSession.clear_screen() 与旧游标 reset、/api/ssh/clear 端到端保留提示符、三端内嵌笔记 / Ctrl+S / 打开笔记目录 / 去提示文字 / 客户端日志 6 行静态检查）；tests/desktop_test.py 更新为 222 项检查（Tk 内嵌笔记目录树右键新建目录与在此新建 .json 笔记、Ctrl+S 保存、切换页签保留实例与内容、文本操作、导出、打开笔记目录、重命名 / 删除、关闭重开；SSH 清屏保留提示符并继续输入；客户端运行日志固定 6 行 / 滚动查看 / 不自动撑高 / 收起展开）；tests/v3038_test.py 69 项更新为与 v3.0.39 行为兼容；原生回归 dialogs 重写 VerifyNotesDialog 验证主界面内嵌笔记面板（无独立弹窗、目录树右键菜单、Ctrl+S、文本操作与删除）与 SSH 设置「打开日志目录」；tests/ssh_terminal_test.py 148 项、tests/webview2_test.py 23 项、tests/exe_test.py 50 项、tests/tools_test.py 143 项及原生回归四模式、安装器三场景保持通过。\n'
    '版本号同步更新为原生 v3.0.39、桌面版 v1.29；dist/data 真实数据与历史安装包（含 v3.0.38 安装包与 v1.28 免安装版 / 快速启动版 zip）保持不动。\n'
    '三项体验优化（v3.0.38）：① 主界面「导出报告」右侧新增「笔记」按钮（原生 / Tk / Web 三端同步）：点开笔记弹窗可在数据目录 notes/ 下新建目录与笔记、编辑保存、重命名、删除与导出；支持 Markdown 与 27 种常见文本格式（.md/.markdown/.txt/.log/.json/.csv/.tsv/.xml/.yaml/.yml/.ini/.cfg/.conf/.toml/.properties/.html/.htm/.css/.js/.ts/.py/.sql/.sh/.bat/.cmd/.ps1/.env），单篇上限 2 MB、UTF-8 存储、LF 换行、原子写入，并拒绝路径穿越 / 绝对路径 / Windows 保留名与非法字符；弹窗内置保存 / 导出 / 复制 / 剪切 / 粘贴 / 全选 / 撤销与右键菜单（Tk 与原生支持重做），未保存切换和关闭前会提示确认；后端新增 app/notes.py 与 GET /api/notes、/api/notes/read、/api/notes/export、POST /api/notes/{mkdir,create,save,rename,delete,delete-dir}。② SSH 终端清屏彻底化（三端同步）：TerminalScreen 新增 clear_scrollback / clear_all 并支持 CSI 3J（shell clear 的 E3）清空回滚历史，hist_epoch 变化时自动清理服务端滚动日志并抬高 scroll_floor_rev 强制旧游标返回 reset；SshSession 新增 clear_screen()，清空当前屏幕、历史与滚动日志并返回 reset 快照，新增 POST /api/ssh/clear；原生 / Tk / Web 清屏改为调用该接口应用 reset（忽略清屏前的旧游标轮询、异常时本地空白回退），清屏不再只是清本地 history，且会话保持连接可继续输入。③ SSH 设置新增「打开日志目录」按钮（三端同步）：在「默认日志目录」输入框右侧新增按钮，传入当前输入目录（留空时回退已保存默认目录或 data/ssh_logs），自动创建目录并调用系统文件管理器打开；后端新增 ssh_terminal.open_log_directory() 与 POST /api/ssh/open-log-dir；原有 SSH 设置布局与窗口尺寸（原生 560×500、Tk 540×470）保持不变。④ 客户端运行日志区域增高：Tk 客户端日志 Text 高度由 6 行增至 14 行，初始窗口高度提高到约 820（受屏幕约束）并设置最小 620×560；日志追加与连接状态更新后按内容自动增高窗口（只增不减），管理端连接后日志可完整显示。\n'
    '测试（v3.0.38）：新增 tests/v3038_test.py（69 项检查：笔记模块 CRUD / 格式白名单 / 路径穿越·非法名称·2 MB 限制 / BOM 与换行规范、/api/notes/* HTTP 接口、TerminalScreen CSI 3J·clear_scrollback·clear_all、SshSession.clear_screen 与旧游标 reset、输出流 3J 清理、/api/ssh/clear 端到端、open_log_directory 与 /api/ssh/open-log-dir、三端静态锚点与客户端日志高度）；tests/desktop_test.py 更新为 215 项检查（新增 Tk 笔记窗口端到端、SSH 清屏彻底化与清屏后继续输入、打开日志目录按钮、客户端日志区域高度与完整显示断言）；原生回归 dialogs 新增 VerifyNotesDialog（顶部「笔记」紧邻「导出报告」、新建目录 / .txt 笔记、编辑保存、全选 / 复制 / 粘贴、重命名、删除与留白断言）与 SSH 设置「打开日志目录」按钮断言；tests/ssh_terminal_test.py 148 项、tests/webview2_test.py 23 项、tests/exe_test.py 50 项、tests/tools_test.py 143 项及原生回归四模式、安装器三场景保持通过。\n'
    '版本号同步更新为原生 v3.0.38、桌面版 v1.28；dist/data 真实数据与历史安装包（含 v3.0.37 安装包与 v1.27 免安装版 / 快速启动版 zip）保持不动。\n'
    '修复 SSH「AI执行」输出残留命令回显与内部标记（v3.0.37）：长命令在终端右边界折行（折行落在空白处时行尾空格被裁剪）后，旧清洗逻辑只尝试一次且不处理边界空白，导致 grep 等长命令的折行回显片段残留在 AI 步骤输出开头；同时命令执行期间提前键入的 echo __EE<token>__ 会被 TTY 立即回显并与命令输出交错，而旧逻辑只清理输出末尾一行，导致 echo __EE…__ 与回显残片进入 AI 步骤输出与流式增量。现重写 app/ssh_terminal.py 的 _strip_echo_lines / 新增 _match_echo_head（动态识别任意长度提示符，跨行完整核对折行回显并容错折行边界空白，支持多行命令与 readline 重复回显，仅完整匹配时删除，不误删真实输出）；新增 _marker_echo_regex / _is_marker_text / _scrub_marker_line / _strip_marker_echo_lines，在最终输出、超时/未响应回退与流式 on_output 增量中全局清除当前/近期 token 的 __EB…__ / __EE…__ 及 echo __EE…__ 回显（含提示符前缀或与输出同行，仅删标记片段）；TerminalScreen._is_internal_marker_row 同步识别行内任意位置的内部标记。三端（原生 / Tk / Web）共用后端修复，客户端无需单独改动。\n'
    '测试（v3.0.37）：tests/fake_ssh.py 新增 ttyecho-test 场景模拟长命令折行回显（空白边界裁切）与 echo __EE…__ 在命令未结束时提前回显插队；tests/ssh_terminal_test.py 更新为 148 项检查（新增 run_command 长命令折行回显与提前标记回显不进入捕获输出/流式增量、长提示符识别与真实输出不误删、任意位置内部标记与可见屏幕清理断言）；tests/desktop_test.py 202 项、tests/webview2_test.py 23 项、tests/exe_test.py 50 项、原生回归四模式与安装器三场景保持通过。\n'
    '版本号同步更新为原生 v3.0.37、桌面版 v1.27；dist/data 真实数据与历史安装包（含 v3.0.36 安装包与 v1.26 免安装版 / 快速启动版 zip）保持不动。\n'
    '五项体验优化（v3.0.36）：① 系统对话输出重排为类 Codex 简洁 Markdown 文档（原生 / Tk / Web 三端同步）：去除逐段白色底纹与白色圆角卡片，助手最终回答与流式正文直接排在对话背景上；标题分级加粗无下边框，段落与列表间距优化、列表悬挂缩进、引用左绿条、行内代码与代码块浅灰底（原生 Rtf.Markdown 不再使用 highlight8、CodeCard 改浅色主题 #f6f8f7、表格仅横向分隔线，Tk MarkdownText 与流式正文直接使用对话背景，Web .md/.stream-text/.msg.assistant>.md 透明无卡片、.md 限宽 920px）。② SSH「AI执行」输入框移除提示占位文字（原生去掉 cue banner，Web 去掉 #sshAiInput placeholder 改 aria-label，Tk 本无占位）；AI 执行结果输出同步重构：无整块白色卡片，步骤改为左侧状态色细条 + 头部徽标 + 浅灰命令/输出代码块，思考过程为可折叠浅灰文字行，过程说明为浅底小标签块，最终回答直接按 Markdown 排版在结果区背景；「导出 MD」能力不变。③ SSH 终端移除「主机管理」左侧说明文字与左侧主机列表上方说明文字（三端同步），状态初始仅显示「未连接」；保留底部右键操作提示。④ 主界面移除「大字」按钮（原生删除 largeButton / ToggleLarge，Web 删除 #btnLarge / toggleLarge / body.large，Tk 本无该按钮），ChatFeed.SetLarge 与表格缩放保留。⑤ 客户端展示优化：连接信息区移除固定高度 ScrollFrame 改为普通容器全部显示（无滚动条）并按内容适配窗口高度；信任管理弹窗底部操作栏先占位、列表高度 84–290 自适应、按内容测量高度并延迟复测，底部「全部移除 / 关闭」不再被裁切。\n'
    '测试（v3.0.36）：tests/ssh_terminal_test.py 更新为 144 项检查（新增 v3.0.36 五项优化静态检查）；tests/desktop_test.py 更新为 202 项检查（Tk AI 结果简洁排版断言、客户端连接信息全部显示、信任管理弹窗底部按钮完整显示在弹窗内）；原生回归 dialogs 更新 VerifySshDialog 与顶部按钮断言（SSH 页签紧跟命令行、无大字按钮、SSH 说明文字移除、AI 结果简洁 RTF 不再含逐段白色底纹）；tests/webview2_test.py 更新为 23 项通过（移除大字按钮、AI 输入无 placeholder、AI 结果简洁计算样式、SSH 头部与左栏说明移除）。\n'
    '版本号同步更新为原生 v3.0.36、桌面版 v1.26；dist/data 真实数据与历史安装包（含 v3.0.35 安装包与 v1.25 免安装版 / 快速启动版 zip）保持不动。\n'
    '三项体验优化（v3.0.35）：① 移除主界面左下角「远程审计」按钮（原生 / Tk / Web 三端同步）：远程审计入口统一保留在「模型设置 → 数据维护」弹窗（原生保留维护弹窗内「远程审计…」按钮 OpenAuditLog(dlg)，Tk 数据维护弹窗新增「远程审计…」按钮，Web 维护弹窗底部新增 #btnMaintAudit「远程审计…」并移除侧栏 #btnAudit）；侧栏保留获取客户端 / 模型设置、导出报告与退出程序 / 清理报告记录。② SSH 主机栏切换按钮改为紧凑「☰」图标（三端同步）：与主界面左右栏收起按钮一致；原生工具栏改用 Btn("☰")（列宽 40、主机管理 80、其余 54），SelectedStyle 与 AccessibleName（收起主机栏 ↔ 展开主机栏）表示状态，默认窗口下状态文字不再被挤压；Tk side_toggle_btn 改为 34px「☰」按钮并在收起时切换选中态样式；Web #btnSshToggleSide 改为 30×28「☰」按钮（aria-label / aria-expanded / .active，新增 .ssh-head-tools .ssh-side-toggle 样式）；同时移除原生终端 OnPaint 与 Web .ssh-empty 的空状态提示文字（尚未连接… / 已连接，等待终端输出…），终端保持纯终端画面。③ 「新会话」按钮移至「对话排查」页签之后（三端同步）：原生 Bar(chatTab, 新会话, commandTab, sshTab, ...)，Tk 将 top_clear_btn 放入 tabs_box 紧跟对话排查页签，Web 将 #btnClear 移入 #mainTabs 紧跟「对话排查」按钮（.tabs-action 样式）；清空当前对话 / 保留累计报告与修改方案语义不变。\n'
    '测试（v3.0.35）：tests/ssh_terminal_test.py 更新为 139 项检查（新增 v3.0.35 三项优化静态检查）；tests/desktop_test.py 更新为 200 项检查（更新侧栏按钮完整性、数据维护远程审计入口、顶栏「新会话」位置与 SSH 主机栏图标按钮 / 状态切换断言）；原生回归 dialogs 更新 VerifySshDialog（「新会话」紧跟「对话排查」、主机栏紧凑图标按钮 / 状态宽度 / SelectedStyle / 无障碍名称切换、终端无空状态提示）与左侧栏底部按钮断言（移除远程审计）；tests/webview2_test.py 更新为 23 项通过（「新会话」位置、侧栏移除远程审计、数据维护远程审计入口、SSH 主机栏图标按钮与空终端无提示）。\n'
    '版本号同步更新为原生 v3.0.35、桌面版 v1.25；dist/data 真实数据与历史安装包（含 v3.0.34 安装包与 v1.24 免安装版 / 快速启动版 zip）保持不动。\n'
    '三项体验优化（v3.0.34）：① SSH 终端「AI执行」流式输出（原生 / Tk / Web 三端同步）：后端 SshSession.run_command(..., on_output=...) 约每 0.22 秒回调当前已捕获部分输出；app/ssh_agent.py 重写为流式事件协议 iter_task_events（reasoning / delta / answer_reset / step_start / step_output / step / done，消费 llm.chat_completion_stream 的思考与正文增量；_exec_tool_events 在工作线程执行工具并实时推送 step_output；run_task 保留为非流式兼容封装，result 新增 reasoning 字段）；新增 POST /api/ssh/ai/stream SSE 端点（text/event-stream; charset=utf-8、Cache-Control: no-cache, no-transform、X-Accel-Buffering: no），与旧 /api/ssh/ai 共用 _SSH_AI_ACTIVE 全局互斥锁与 /api/ssh/ai/stop；原生 Backend.StreamPost 通用 SSE 读取，SSH AI 结果面板改用 ChatFeed（可折叠思考区 ReasoningTitle / ReasoningBody、执行中步骤卡 StepRunningBlock 实时刷新、完成后替换为 StepBlock、流式正文 StreamCardStart 在工具调用时转 PreambleCard、最终 AnswerBlock Markdown 卡片）；Tk 用 queue.Queue + root.after(35) 批量合并 reasoning / delta，AI 面板改为 ScrollFrame 卡片式结果区（思考卡可折叠、执行中步骤卡实时输出、回答 MarkdownText）；Web 用 fetch(/api/ssh/ai/stream) + ReadableStream / TextDecoder 增量解析并以 requestAnimationFrame 合并，新增可折叠 .ai-reason、.ai-step-run、.ai-preamble、.ai-answer 卡片。② SSH 主机栏收起 / 展开（三端同步）：原生工具栏新增「收起主机」/「展开主机」按钮（SetSshSideCollapsed 隐藏 sshSideCard 并把 sshBody.ColumnStyles[0].Width 在 0 / 288 间切换，终端随 Resize 重算列宽）；Tk 头部新增 side_toggle_btn（_set_side_collapsed / _toggle_side 用 pack_forget 与 pack(before=self.right_pane) 收起 / 恢复 left_card）；Web 头部新增 #btnSshToggleSide（sshSetSideCollapsed 切换 #sshWorkspace.ssh-side-collapsed 隐藏 .ssh-side，同步按钮文字与 aria-expanded 并调用 sshScheduleResize()）。③ 对话与 SSH AI 结果卡片化（三端同步）：用户气泡浅绿卡片（#eff6f2 + 边框）；工具步骤收进白色圆角卡片（Web .tool-steps::before「排查步骤」、Tk steps_card 首次出现步骤时显示、原生 ToolStatus 白底卡片行）；过程前言 / 过程说明浅色左绿条卡片（PreambleCard / preamble_holder 卡片 / .preamble-text）；流式正文与最终回答白色圆角卡片（Rtf.StreamCardStart / Rtf.Markdown(..., card=true) / StreamCard / _render_md_card / _append_stream_delta 白卡 / .msg.assistant > .md / .stream-text）；错误提示红卡（ErrorCard / 红色 RoundedBox / .error-box）、停止提示琥珀卡（CancelledCard / .stream-cancelled）；图片与报告卡片段落白底；SSH AI 结果面板全面卡片化（任务浅绿卡、思考白卡、步骤白卡、回答白卡、失败红卡、停止琥珀卡）。\n'
    '测试（v3.0.34）：tests/ssh_terminal_test.py 更新为 136 项检查（新增 run_command on_output 实时回调 slowprint、iter_task_events 事件顺序、POST /api/ssh/ai/stream SSE 端到端与 409 ssh_ai_busy 互斥 / stop 取消、v3.0.34 三项优化静态检查）；tests/desktop_test.py 更新为 200 项检查（Tk iter_task_events 流式 + 卡片式 AI 结果区 + 思考卡折叠 + 主机栏收起 / 展开）；原生回归 dialogs 新增 ChatFeed AI 面板、收起主机按钮真实点击（终端列宽变化）与 StepRunningBlock / PreambleBlock / ErrorBlock 卡片 RTF 断言；tests/webview2_test.py 更新为 23 项通过（新增主机栏收起 / 展开、route 拦截 SSE 的流式推理 / 过程说明 / 步骤 / 回答卡片与计算样式断言）。\n'
    '版本号同步更新为原生 v3.0.34、桌面版 v1.24；dist/data 真实数据与历史安装包（含 v3.0.33 安装包与 v1.23 免安装版 / 快速启动版 zip）保持不动。\n'
    '四项体验优化（v3.0.33）：① 主界面对话样式改为参考图卡片（三端同步）：待确认方案改为琥珀浅底圆角卡片（亮黄「待确认」徽标 + 深色标题 + 右侧箭头，点击仍打开方案）；思考过程改为白色圆角卡片（粉色脑图标 + 灰色「思考过程（N 字）（展开/收起）」）；原生 Rtf 新增 colortbl 19-24 与 ProposalLine(title, widthTwips) / ReasoningTitle / ReasoningBody，Tk _add_proposal_chip / _ensure_reason_box / _update_reason_header 改用 RoundedBox 并把点击绑定到全部子控件，Web .proposal-chip / .reason-box / .reason-head 重做。② SSH 终端设置弹窗精简（三端同步）：删除右侧整栏说明文字与相关函数（原生 SettingsHelpFull / InfoSummary、Tk SSH_SETTINGS_HELP / _settings_help_full / help_text、Web #sshSettingsHelp / #sshSettingsLocalInfo / sshUpdateSettingsInfo），收紧为单列表单（原生 SurfaceDialog 560×500、Tk minsize 500×420 / 540×470、Web min(540px, 94vw) 单列）。③ SSH「AI执行」结果面板新增「导出 MD」按钮（三端同步）：默认导出 Markdown（.md），文件名 AI执行结果-<安全主机>-<yyyyMMdd-HHmmss>.md，UTF-8 BOM + CRLF，包含任务 / 主机 / 时间 / 状态 / 耗时、每个步骤的状态与命令 / 输出代码块、最终 AI 回答或错误 / 已停止说明；原生 SshAiTranscript.BuildMarkdown / ExportFileName + SaveFileDialog，Tk build_ai_markdown / ai_export_filename + filedialog，Web sshAiMarkdown / sshAiExport Blob 下载（无结果或执行中禁用）。④ SSH 终端改为内嵌主界面页签（三端同步）：主界面工具栏在「命令行」之后、「大字」按钮之前新增「SSH 终端」页签（Tk 位于「命令行」之后），SSH 工作区（左侧分组主机列表 + 右侧终端工具栏 / 画布 / AI 栏）嵌入主内容区并自适应宽高，切换页签保留当前 SSH 会话、退出 / 关闭主窗口时断开清理；移除三端侧栏「SSH 终端」按钮与旧独立 / 弹窗式 SSH 窗口（Web 移除 #sshTerminalModal / #sshModalCard / #btnCloseSsh 及遮罩 / Esc 关闭逻辑，主机管理 / 设置 / 密码 / 文本 / 确认仍为弹窗）；原生新增 EnsureSshPanel / SwitchTabMode，Tk 新增 _ensure_ssh_embedded 与 SshTerminalWindow(..., parent=...) 内嵌模式，Web 新增 #panelSsh / #tabSsh 与 enterSshTerminal；Tk 顶栏更紧凑时系统名省略优先保留末段权限。\n'
    '测试（v3.0.33）：原生回归 dialogs 重写 VerifySshDialog（主界面内嵌页签、命令行与大字之间顺序、侧栏按钮移除、AI 导出按钮与 Markdown 内容）与 VerifySshSettingsPopup（无右侧说明、560×500 单列），并更新左侧栏按钮网格断言；tests/ssh_terminal_test.py 更新为 125 项检查（新增 v3.0.33 对话卡片 / AI 导出 / 页签嵌入 / 设置精简静态检查）；tests/desktop_test.py 更新为 199 项检查（SSH 页签内嵌与切换保留、设置弹窗精简、AI 导出 Markdown 文件、顶栏系统名省略时保留权限后缀）；tests/webview2_test.py 更新为 21 项通过（页签位置与切换保留会话、面板内嵌布局、设置精简、AI 导出下载）。\n'
    '版本号同步更新为原生 v3.0.33、桌面版 v1.23；dist/data 真实数据与历史安装包（含 v3.0.32 安装包与 v1.22 免安装版/快速启动版 zip）保持不动。\n'
    '三项体验优化（v3.0.32）：① SSH 终端左侧主机列表右键菜单美化（三端同步）：原生新增自绘圆角右键菜单 RoundedMenuForm / RoundedMenuItem / RoundedMenuIcons（windows_native/RoundedMenu.cs，白色圆角卡片 + 圆角边框 + 轻投影 + 线性图标 + 浅绿悬停高亮 + 危险项红色，删除分组/删除主机带分隔线；SshHostList 持有并复用同一实例，随控件释放）；Tk 新增 RoundedMenu（复用 RoundedCardWindow 无边框圆角卡片，支持线性图标/悬停/危险项/分隔线），主机列表与终端右键菜单改用圆角菜单并保留旧 tk.Menu 兼容接口；Web .ssh-ctx-menu 重做为 13px 圆角卡片（分层阴影 + 入场动画 + 内联 SVG 线性图标 + 浅绿悬停 + 危险项红色，新增 i-folder-plus / i-pencil / i-trash / i-link / i-copy / i-clipboard / i-eraser 图标）。② SSH「AI执行」结果面板改为 Markdown 风格展示（三端同步）：任务角色徽标「你：」+ 任务文本；每个步骤为带「步骤 N / 成功·失败·已拦截 / 耗时」徽标的卡片，命令（$ 命令）与输出分块以代码块样式展示（失败/拦截分别红色/琥珀色底色）；最终回答在「AI 回答：」标题下按 Markdown 渲染（标题/段落/加粗/行内代码/列表/引用/代码块/表格）；原生 SshAiTranscript 生成 RTF（Rtf.Markdown + 代码块高亮，结果卡片高度 150→190）；Tk markdown_view.py 新增 insert_markdown / configure_markdown_tags 复用于 AI 结果文本框；Web 复用 mdToHtml 渲染 .ai-md 并新增步骤徽标/代码块 CSS，结果面板最大高度 280px。③ 主界面「获取客户端」弹窗优化（三端同步）：原生 OpenDownloads 选项卡片改传 null 去除绿色「客」「脚」图标块（OptionView.HasTile = false），更新为「独立客户端 EXE（推荐）」「PowerShell 协助脚本 ZIP」并精简说明文案；Tk 连接/获取客户端弹窗与 Web #connectModal 同步改为无图标块的双选项卡片（标题 + 说明 + 保存客户端 EXE / 保存协助脚本 ZIP 按钮，Web 新增 .connect-options / .connect-option 卡片样式）。\n'
    '测试（v3.0.32）：原生回归 dialogs 新增获取客户端 OptionView 全部 !HasTile 断言、hostList.MenuRoundedStyle / 图标断言与 SshAiTranscript RTF Markdown 断言；tests/ssh_terminal_test.py 更新为 121 项检查（新增 v3.0.32 三端右键菜单 / AI Markdown / 获取客户端弹窗静态检查）；tests/desktop_test.py 更新为 195 项检查（新增 RoundedMenu 真实弹出、获取客户端双选项卡片、AI 结果标签与 Markdown 渲染断言）；tests/webview2_test.py 新增右键菜单圆角/图标/危险项、AI 结果 Markdown DOM 与获取客户端双选项卡片断言。\n'
    '版本号同步更新为原生 v3.0.32、桌面版 v1.22；dist/data 真实数据与历史安装包（含 v3.0.31 安装包与 v1.21 免安装版/快速启动版 zip）保持不动。\n'
    '原生管理端崩溃修复（v3.0.31）：修复 v3.0.30 新增的圆角下拉菜单（RoundedDropDown，主界面「分组筛选」与 SSH「主机管理」认证方式下拉）及 SSH 主机列表右键菜单（SshHostList）在菜单关闭时触发 ObjectDisposedException（无法访问已释放的对象。对象名:"ContextMenuStrip"）导致管理端弹出未处理异常的问题；根因是菜单在自身 Closed 事件里调用 ContextMenuStrip.Dispose()，而 ToolStripDropDown 收起过程中仍会访问自身句柄；现改为由控件持有并复用同一个 ContextMenuStrip（EnsureMenu / ClearMenuItems / CloseMenu，Closed 仅刷新状态，重新展开前清空并重新填充菜单项），随控件 Dispose 时统一关闭并释放，Show 时对已释放/无效状态做防御；新增真实展开/收起回归测试：主界面分组筛选下拉、SSH 主机管理认证方式下拉、SSH 左侧主机列表空白区/分组/主机右键菜单（原生回归 dialogs 新增阶段「主界面分组筛选圆角下拉：反复展开/收起复用菜单，无 ObjectDisposedException」）。\n'
    '测试（v3.0.31）：tests/ssh_terminal_test.py 更新为 118 项检查（新增原生端菜单生命周期静态检查）；原生回归 dialogs 扩展 VerifySshHostsPopup 对认证方式下拉与主机列表右键菜单真实展开/收起校验；tests/desktop_test.py 193 项、tests/webview2_test.py、tests/exe_test.py 50 项与其余后端/安装器测试保持通过。\n'
    '版本号同步更新为原生 v3.0.31、桌面版 v1.21；dist/data 真实数据与历史安装包（含 v3.0.30 安装包与 v1.20 免安装版/快速启动版 zip）保持不动。\n'
    '主界面 UI 修复与 SSH 终端 v3.0.30 改造（v3.0.30）：原生管理端主界面修复搜索框占位文字垂直居中（InputShell 清 Dock 并垂直居中）、分组筛选改为自绘圆角下拉 RoundedDropDown（ContextMenuStrip 弹出 + 自绘 chevron）、设备列表/体检清单滚动条改为自绘 SlimScrollBar 6px 胶囊细条（悬停显示轨道），修复设备卡片被按钮硬切/遮挡；Tk / Web 的 SSH 窗口滚动条同步改为细条圆角。SSH 终端三端（原生 / Tk / Web）左侧栏只保留分组主机列表（已保存主机按分组折叠/展开 + 「~/.ssh/config（本机）」分组 + 未分组，点击主机直接连接；右键空白处「添加主机 / 新建分组」，右键分组「在此分组添加主机 / 重命名分组 / 删除分组」，右键主机「连接 / 编辑主机 / 删除主机」），主机管理/设置入口保留在窗口顶部，旧连接表单、下拉选择器与左侧日志输入移除；后端 ssh_settings.json 新增 host_groups 与 list_host_groups/create_host_group/rename_host_group/delete_host_group（重命名同步更新已保存主机分组并合并同名分组，删除分组保留主机并清空分组），新增 POST /api/ssh/groups，/api/ssh/status 返回 host_groups；密码认证点击主机时弹窗询问本次密码（不保存，可留空在终端手动输入），设置弹窗/本机信息追加本机 OpenSSH、私钥检测与默认日志目录（data\\ssh_logs）。AI 按钮统一为「AI执行」（移除「让模型执行」）；AI 内部起止标记（__EB…__ / __EE…__）通过影子屏（SshSession._ai_screen）与清理逻辑（_is_internal_marker_row / purge_internal_markers）不再出现在终端画面、快照、导出与日志中，日志/导出/选区均基于真实屏幕；终端支持鼠标选区复制（Ctrl+C 有选区复制、无选区发送 ^C；Ctrl+Shift+C / Ctrl+Insert 复制选中或全部）、剪贴板粘贴（Ctrl+V / Shift+Insert；原生 SshClipboard.TrySetText/TryGetText 重试 + WM_IME_CHAR 中文输入，Web paste 监听 + navigator.clipboard.readText() 回退）与右键菜单（复制选中 / 复制全部输出 / 粘贴 / 粘贴并回车 / 导出终端输出… / 清屏）；SSH 窗口可拖动边缘调整大小（原生可缩放 SurfaceDialog 最小 560 高、Tk 可缩放、Web .ssh-modal resize:both + ResizeObserver 触发 sshScheduleResize），滚动条三端统一细条圆角。\n'
    '测试（v3.0.30）：tests/ssh_terminal_test.py 更新为 117 项检查（新增 host_groups 写入/保留/合并/重命名/删除、run_command 标记在可见画面/历史/日志中不可见、HTTP /api/ssh/groups create/rename/delete/400、三端新 UI 静态断言）；tests/desktop_test.py 更新为 193 项检查（8.5 重写为 Tk 新 SSH 界面全流程：主机树分组与右键菜单、密码弹窗取消/成功、Ctrl+C 复制、Ctrl+V/粘贴并回车/空剪贴板、AI 真实 run_command 隐藏标记、日志、断开/重连/exit/删除主机）；原生回归 dialogs 重写 VerifySshDialog / VerifySshSettingsPopup / VerifySshHostsPopup（SshHostList、SlimScrollBar、可缩放窗口、右键菜单、分组/主机顺序、截图 ssh-terminal.png / ssh-terminal-hosts.png / ssh-hosts.png / ssh-settings.png）；tests/webview2_test.py 覆盖主机树右键菜单、分组 API、密码弹窗、粘贴与右键菜单、AI执行隐藏标记、BOM+CRLF 日志与导出。\n'
    '版本号同步更新为原生 v3.0.30、桌面版 v1.20；dist/data 真实数据与历史安装包（含 v3.0.29 安装包与 v1.19 zip）保持不动。\n'
    'SSH 终端增强（v3.0.29）：三端（原生 / Tk / Web）输出窗「复制输出」改为「导出」（全部纯文本输出含回滚历史保存为 .txt，UTF-8 BOM + CRLF，默认 ssh-<主机>-YYYYMMDD-HHMMSS.txt）；输出窗新增可见滚动条；支持鼠标拖动选中文本并高亮、Ctrl+C 复制选中（未选中时发送终端中断 ^C）、Ctrl+Shift+C 复制选中或全部；移除输出窗下方旧的「发送」命令行。新增 AI 助手输入栏：调用主界面当前配置的模型，通过 ssh_exec / ssh_read_screen / ssh_send_input 在当前 SSH 会话中探测并执行任务（如检查 rz 命令并在缺失时安装），执行输出实时显示在终端，结果面板展示步骤/输出摘要/最终回答并可停止；新增 app/ssh_agent.py 与 POST /api/ssh/ai、/api/ssh/ai/stop，全局仅 1 个任务（并发 409 ssh_ai_busy），命令长度 ≤8000 字符、超时 5-600 秒、破坏性命令正则拦截，可在设置中关闭「允许模型执行命令」或调整最大轮数（1-30）。新增「主机管理」弹窗：预设主机（名称/分组/备注/认证方式/私钥路径/日志选项，不保存密码）与「选择主机（点击直接连接）」快速选择器，点击主机自动填入并直接连接（已有会话先静默断开）；ssh_connections.json 支持 group(≤60)/note(≤200)。新增「设置」弹窗与 data/ssh_settings.json、GET/POST /api/ssh/settings：终端字号(10-20，默认 13，立即应用)、默认自动保存日志、默认日志目录、首次信任指纹、允许模型执行命令、最大轮数，并说明「已保存的连接」在本机 data/ssh_connections.json、「~/.ssh/config」是本机 %USERPROFILE%\\.ssh\\config（不是远程主机上的文件）。\n'
    '测试（v3.0.29）：tests/ssh_terminal_test.py 新增 SSH 设置/group·note/run_command 起止标记与超时/危险命令拦截/HTTP /api/ssh/settings 与 /api/ssh/ai 端到端·禁用开关·409 互斥·停止/三端静态检查；tests/desktop_test.py 更新为 182 项检查（设置弹窗、主机管理、选区复制、导出文本、AI 面板、快速选择器自动连接）；原生回归 dialogs 新增 SSH 设置与主机管理弹窗断言（ssh-terminal.png / ssh-settings.png / ssh-hosts.png）；tests/webview2_test.py 覆盖设置 / 主机管理 / 键盘输入 / 拖选复制 / 导出 Blob / AI 助手 / 预设主机与快速选择器直接连接；tests/mock_llm.py 新增 ssh_exec 模拟分支，tests/fake_ssh.py 新增 echo / sleep / command -v rz / install -y rz 模拟。\n'
    '版本号同步更新为原生 v3.0.29、桌面版 v1.19；dist/data 真实数据与历史安装包（含 v3.0.28 安装包与 v1.18 zip）保持不动。\n'
    'SSH 终端左侧栏优化 + 自动保存终端日志 + 左侧栏按钮调换（v3.0.28）：原生 SSH 终端左侧栏改为 FlowLayoutPanel 自动堆叠 + 纵向滚动布局，字段标题按首选高度随 DPI/字体缩放，圆角输入壳保持自身高度，消除固定行高导致的文字裁切、下拉框重叠与「连接」按钮被拉伸为整块高度的问题；左栏加宽至 328px，连接按钮收紧为 108×34px 紧凑按钮并配「密码不保存 · 连接信息仅存本机」说明，长路径与说明自动换行；Web / Tk 左侧栏同步收紧间距与提示。三端 SSH 窗口新增「自动保存终端日志（.log）」与日志目录（默认 data/ssh_logs，可留空使用默认）；日志文件名为「被连接IP-时间戳.log」（如 192.168.1.20-20261225-093000.log，同秒重复追加序号），UTF-8 BOM + CRLF 纯文本快照，连接期间节流写盘、退出/关闭最终写盘，密码不写入日志；/api/ssh/open 接收 save_log/log_dir 并返回 log_path，/api/ssh/status 返回 log_dir，/api/ssh/connections/save 持久化 save_log/log_dir。主界面左侧栏「退出程序」与「远程审计」调换位置：原生/Web 第二行 SSH 终端/远程审计、第三行 退出程序/清理报告记录；Tk 第三行 退出程序/清理报告记录、底部整行 远程审计。\n'
    '测试（v3.0.28）：tests/ssh_terminal_test.py 覆盖 70 项检查（新增日志目录/文件名/内容/BOM+CRLF/密码不入日志/HTTP 会话日志/三端静态检查）；tests/desktop_test.py 更新为 167 项检查并新增 SSH 自动保存日志与按钮调换断言；原生回归新增 SSH 弹窗左侧栏无重叠/无裁字/无遮挡/连接按钮尺寸断言；tests/webview2_test.py 新增按钮位置与 SSH 日志端到端检查。\n'
    '版本号同步更新为原生 v3.0.28、桌面版 v1.18；dist/data 真实数据与历史安装包（含 v3.0.27 与 v1.17 zip）保持不动。\n'
    '移除远程桌面并新增 SSH 终端（v3.0.27）：管理端三端（原生 / Tk / Web）与客户端全面移除远程桌面功能——删除远程桌面窗口、侧栏入口与授权弹窗，移除 RPC desktop_stream / desktop_capture / desktop_input 与 HTTP POST /api/remote/desktop/* 接口，删除 app/desktop/screen.py、app/desktop/remote_desktop.py 与 windows_native/RemoteDesktop.cs；原「远程桌面」按钮统一改为「SSH 终端」。SSH 终端基于系统自带 OpenSSH（ssh.exe）与 Win32 ConPTY + 自研 VT 终端屏幕模拟（零第三方依赖）：支持密码 / 私钥 / SSH Agent 认证、自动读取 ~/.ssh/config、保存常用连接（不保存密码）、信任新主机（accept-new）、命令栏输入与键盘输入、复制 / 清屏 / 断开 / 重连；新增 HTTP 接口 /api/ssh/status、/api/ssh/open、/api/ssh/read、/api/ssh/input、/api/ssh/resize、/api/ssh/close、/api/ssh/connections/save、/api/ssh/connections/delete。\n'
    '界面视觉优化（v3.0.27）：三端导出报告弹窗去掉绿色「单」「全」图标块并统一圆角卡片、范围下拉与底栏留白；主界面模型选择弹出项改为圆角卡片（模型名称 + 接口/模型副标题 + 圆形勾选当前项 + 底部「管理模型」）；左侧「诊断设备」搜索框改为圆角输入框配放大镜图标，分组筛选改用圆角下拉（RoundedSelect / 自绘圆角下拉），管理分组等按钮高度与圆角统一，模型按钮带下拉箭头。\n'
    '版本号同步更新为原生 v3.0.27、桌面版 v1.17；dist/data 真实数据与历史安装包保持不动。\n'
    '远程桌面升级为流式传输（v3.0.26，历史版本）：该版本曾新增持久远程桌面流（RPC desktop_stream 与 HTTP /api/remote/desktop/*）；v3.0.27 起远程桌面功能已整体移除并由「SSH 终端」替代。\n'
    '远程命令确认改为按连接限次：手动命令行在远程设备上执行命令时的「远程命令确认」弹窗新增复选框「本次连接不再提示」（默认不勾选）；不勾选则每次执行都提醒，勾选并确认后本次连接内不再提示；重连、断开、删除设备或重新连接后重新提示；高风险命令的二次确认保持独立不变。原生管理端、Tk 管理端与 Web 管理端三端同步。\n'
    '原生命令行输出按钮修复：输出区域右上角 3 个按钮（复制输出 / 保存输出 / 清空输出）此前因圆角按钮固定白色底、文字为浅色而显示成白色无字；现改为深色按钮样式（深色底 + 浅色可见文字 + 悬停/禁用态 + 工具提示）。\n'
    '左侧栏入口调整（v3.0.25，已被 v3.0.27 取代）：该版本曾把原生与 Web 侧栏重复的「导出报告」改为「远程桌面」入口，Tk 侧栏也新增「远程桌面」；v3.0.27 起远程桌面已移除，原位置统一改为「SSH 终端」，顶栏「导出报告」保留。\n'
    '客户端认证限流与信任移除：协助端同一来源（IP）认证失败按来源限流 60 秒，仅限制该来源、不自动退出客户端，界面新增「解除认证限制」与 auth_locked 状态；管理端三端统一设备状态文案「对方已移除信任」，提示对方在客户端「信任管理」恢复允许后重连，pair_denied 优先判定。\n'
    '远程审计日志增强：三端支持读取 .1～.3 轮转文件、按时间范围/设备/事件筛选、分页加载更多、导出 CSV / JSON、自动刷新；清空日志同时清理轮转文件，并修正日志轮转说明文案。\n'
    '执行前快照语义统一：批准前保存的备份统一改称「执行前快照」——仅包含修改方案、机器信息与设备状态清单，不包含注册表或文件本体；三端详情展示快照路径与文件清单，可一键打开快照目录，还原仍依赖方案中的还原命令。\n'
    '手动命令安全与体验：手动命令行复用 fixes.lint_commands 高风险规则，服务端返回 requires_confirm 后由三端二次确认（force 才执行），确认文案突出目标设备与权限；输出支持复制/保存/清空，输入框上下键翻阅历史命令，执行中按钮切换为「停止」调用 /api/command/stop 按 request_id 取消任务并展示耗时/退出码/提权/取消状态。\n'
    '恢复上次对话与单任务并发保护：三端启动时通过 GET /api/chat/history 恢复上次用户/助手对话并提示可用「新会话」清空；同一时间只允许一个 /api/chat 任务，重复请求返回 409 chat_busy，排查进行中 /api/chat/reset 也返回 409。\n'
    '异常退出恢复与损坏数据隔离：启动时调用 fixes.recover_interrupted 将遗留的执行中/还原中记录标为失败并写入中断说明，记录 data_recovery.json 并通过 /api/recovery 提示；损坏的 JSON 文件隔离为 .corrupt-时间戳 保留，state.ensure_schema 写入 data_schema.json，界面提供 /api/recovery/clear 清除恢复提示。\n'
    '报告统计与按范围清理：报告条目写入 device_id 并按设备分组、兼容旧条目，支持 since/until 时间范围；新增 GET /api/report/summary 与三端报告弹窗按设备/时间统计摘要、按当前设备或全部范围清理（POST /api/report/clear 支持 device_id/device/since/until）；Tk 报告导出后记录最近导出位置并可一键在资源管理器定位。\n'
    '数据维护增强：新增 6 项保留策略（旧备份/截图/主机信息各自天数与至少保留数量）持久化到 /api/maintenance/policy；维护弹窗按临时文件/旧截图/主机信息/轮转超限日志/旧备份分类预览与清理并禁用执行中按钮；启动时清理孤立 history_images，加状态/设备/信任/维护统计缓存与紧凑写入、未变更跳过写盘与心跳节流。\n'
    '操作记录增强：三端操作记录支持搜索与状态筛选、复制详情/复制指令、打开快照目录、展示耗时/提权与退出码；清空/删除确认说明同步为保留执行前快照。\n'
    '操作记录状态颜色修复：原生管理端操作记录徽标按待确认（琥珀）/ 执行中·还原中（蓝）/ 成功·已还原（绿）/ 失败·还原失败（红）/ 已跳过（灰）统一映射，与 Tk 版、Web 版语义一致。\n'
    '新会话与报告记录保护：清屏改为「新会话」语义，只清空当前对话与历史并换新会话标识，累计导出报告记录、修改方案与操作记录全部保留；导出报告入口新增「清理累计报告记录」，确认后单独清空报告记录（后端拆分 /api/chat/reset 与 /api/report/clear）。\n'
    '数据维护升级：三端同步展示总占用、主体数据（会话/报告/方案/设备等）、备份、临时文件、截图、主机信息报告与运行日志完整分类；清理前先统计预览并列出将清理的内容与保留策略再次确认；原生管理端补齐旧备份保留天数与数量输入（默认 90 天 / 保留最近 50 个），业务数据不受清理影响。\n'
    '远程审计与信任管理：管理端三端新增远程审计日志查看、按事件类型与设备筛选、清空入口（复用 GET/DELETE /api/remote/audit，原生与 Tk 侧栏及 Web 侧栏均可进入）；客户端新增「信任管理」，可查看当前配对码下已信任的管理端并移除（拒绝其连接）或恢复允许，移除后自动配对不会再次放行。\n'
    '历史存储优化与隐藏时暂停轮询：会话历史改为内存缓存 + 文件签名失效检测 + 紧凑 JSON 原子写入，内容未变化时跳过写盘；对话主循环改为批量落盘（用户消息后写入一次，结束/取消/失败/异常时统一持久化）；Tk 管理端窗口收纳到托盘或最小化时暂停方案与设备轮询，恢复后立即刷新一次。\n'
    '托盘右键菜单统一为 Windows 原生系统样式：安装版原生管理端与客户端均不再使用自绘圆角卡片菜单，改用 CreatePopupMenu + TrackPopupMenuEx 原生系统菜单（打开主界面 / 分隔 / 帮助 / 关于 / 分隔 / 退出），与 Tk 版管理端托盘菜单完全一致，自动跟随 Windows 主题、圆角与 DPI 缩放。\n'
    '数据维护窗口重做与优化：重排为 2×2 占用统计卡片、保留策略提示面板与紧凑操作栏，压缩弹窗高度并消除大片空白，统一文字层级与按钮样式；新增「打开数据目录」按钮（原生管理端、Tk 版与 Web 版同步支持），可一键在资源管理器打开 data 目录。\n'
    '远程协助默认直接连接：取消首次连接需被协助方确认的弹窗；合法配对码签名校验通过后，协助端自动把管理端加入当前配对码的已信任列表并直接连接，同时保留请求签名、时间戳/nonce 防重放与自动配对审计日志。\n'
    '主界面顶部切换按钮状态样式：大字按钮开启时使用与「对话排查」一致的浅绿选中背景色，关闭后恢复白色底色；左右侧栏收起按钮同步显示选中/恢复白色底色，并保留上次界面状态。\n'
    '远程协助安全升级：默认配对码保持为本机主网卡 MAC 地址；所有管理端请求改为 HMAC-SHA256 签名（覆盖请求 id、方法、时间戳、随机 nonce、管理端 client_id 与参数），协助端校验 ±300 秒时间戳并拒绝重放；首次连接自动配对并持久化保存信任列表，更换配对码后旧信任自动失效；管理端与协助端（exe 与 PowerShell 脚本）分别记录远程操作审计日志（data/remote_audit.log、agent_audit.log）。\n'
    '密钥与本机接口保护：config.json 中的 API Key 使用 Windows DPAPI 加密保存，旧配置首次读取自动加密迁移；/api/config 等 HTTP 接口只返回固定掩码，日志、错误、报告与审计中的密钥自动脱敏；Web 浏览器模式启动时生成随机会话令牌，校验 Host/Origin 并通过 HttpOnly Cookie + X-ITEXE-Token 保护所有接口，自动打开的地址带 token 参数。\n'
    '对话停止生成与失败重试：流式生成期间发送按钮切换为「停止生成」，点击后停止上游模型请求并保留已输出内容（标记为已停止生成）；超时、429、5xx 等临时错误自动退避重试 1–2 次，鉴权失败/模型不存在/限流/服务不可用/超时等错误分类提示，失败后消息始终提供「重试上一条」且不重复追加用户消息。\n'
    '运行数据维护：server.log / 远程审计日志 / 协助端审计日志按 2MB 自动轮转；服务启动时自动清理 data/tmp 并按 30 天 / 最近 300 个保留策略清理旧截图；模型设置底部新增「数据维护…」入口，可查看备份/临时/截图/日志占用并一键清理旧备份或清理临时/截图/日志（支持保留天数与数量，始终保留待确认/执行中/还原中方案的备份）。\n'
    '版本与后端同步单一来源：根目录 version.json 统一提供 native（原生管理端）与 app（Python/客户端）版本号，构建时自动生成 C# 版本信息、Inno Setup 版本定义与 PyInstaller 版本资源；host-only 构建也会自动把 app/web/remote_agent/server.py/version.json 同步到 dist 后端目录，并在构建结束时校验版本与 dist 后端一致性。'
)
GUIDE_RELEASE_NOTES = GUIDE_RELEASE_NOTES + release_meta.guide_release_notes()

GUIDE_EXISTING_NOTES = (
    '模型设置新增空白配置：点击「新增」时接口地址、API Key、模型名称、User-Agent 全部清空，温度（0.2）、最大输出 tokens（3072）、最大上下文 tokens（128000）、超时（120 秒）、最大分析轮数（0）与推理强度（默认）重置为默认值，不再沿用上一个模型的配置信息，光标自动定位到接口地址输入框；Tk 版与 Web 版同步修正。\n'
    '左侧栏与右侧栏底部按钮网格对齐：每行按钮改为等宽等高的网格列，上下两行左右边缘严格对齐；左侧栏两列按钮（获取客户端 / 模型设置、SSH 终端 / 远程审计、退出程序 / 清理报告记录；v3.0.28 起为当前顺序）与底部整行「远程审计」按钮、右侧栏三列按钮（批准并执行 / 跳过 / 一键还原、刷新 / 完整方案 / 清空记录）行高统一为 38px，消除按文字宽度排布与百分比取整造成的错位。\n'
    '提示/确认弹窗底部留白收紧：修复提示类窗口被最小高度撑高导致按钮下方出现大片空白的问题，按内容实际高度自适应并只在按钮底部保留 8px 留白，按钮与说明卡片间距 8px；「清空操作记录」「退出程序」等单行/两段式确认更紧凑。\n'
    '完整方案支持导出：右栏「操作记录」选中记录后点击「完整方案」，弹窗新增「导出方案」按钮，可将状态、故障说明、修复思路、修改指令、可自动还原命令、还原说明、执行前快照、执行/还原输出等完整内容导出为 Markdown 文件（默认文件名 修改方案_<标题>_<时间>.md，UTF-8 BOM + CRLF）。\n'
    '模型设置支持添加多个自定义模型：模型设置中新增「已添加模型」下拉与「新增 / 删除」按钮，每个模型独立保存接口地址、API Key、模型名称、User-Agent、温度、最大输出、最大上下文、推理强度、超时与最大分析轮数；保存后点击主界面顶部模型按钮即可在已添加模型间自由切换（菜单勾选当前模型，底部可进入管理模型）。后端 config.json 增加 models 列表与 active_model_id，llm 始终为当前启用模型的生效配置并兼容旧配置；Tk 版与 Web 版同步支持多模型设置与顶栏切换。\n'
    '确认/提示弹窗排版优化：短消息与两段式确认改为紧凑的「主提示 + 灰色说明」卡片，按文字实际高度自适应窗口并去掉大片空白、滚动条和初始全选高亮；「清空操作记录」「删除选中的操作记录」等文案改写为更清晰的主提示与保留说明，只有超长消息才启用滚动文本框。\n'
    '全部弹窗统一为主界面圆角卡片风格：窗口标题已写明功能名称，弹窗顶部不再重复显示绿色圆角图标块与粗体标题，仅保留紧凑的说明行（主界面的绿地白字 AI 品牌标识保持不变）。\n'
    '模型设置数值项（温度、最大输出 tokens、最大上下文 tokens、超时、最大分析轮数）去掉上下调整箭头，直接输入即可并自动校验范围；Web 版同步隐藏浏览器自带的数字微调箭头。\n'
    '操作记录支持多选与右键删除：操作记录卡片显示选择框，可点击选择框或 Ctrl/Shift 点击多选，右键弹出「删除选中的 N 条记录 / 全选 / 取消选择」菜单；后端按 ID 仅删除选中的已结束记录，待确认、执行中、还原中记录与备份文件始终保留。\n'
    '对话排查输出排版升级（借鉴 OpenCode / Codex）：Markdown 标题中性墨色与细分隔线、正文柔和墨色、引用左侧竖线与弱化文字、无序/有序列表使用规范悬挂缩进、任务项与删除线/行内代码支持；围栏代码块改为原生自绘圆角深色卡片，显示语言标签并提供一键「复制」按钮，长行自动换行；表格保持自适应列宽与横向滚动。\n'
    '安装信息与发布者：安装包补充发布者（AppPublisher=一颗种子）及可执行文件公司/版权信息，Windows 控制面板「程序和功能」中的发布者列不再空白。\n'
    '诊断设备排序：左栏「诊断设备」改为在线设备优先靠前展示，多台在线按名称字母顺序排列（不区分大小写）；离线设备排在后并按名称字母顺序排列；本机自助始终在最前。\n'
    '弹窗排版优化：托盘「帮助」按内容实际行数自适应窗口高度并收紧各节标题/正文行距，完整显示帮助内容；「关于」信息行由 36px 收紧为 26px 并压缩底部提示留白；模型设置、连接其他电脑、设备分组分配、获取客户端、导出报告、新建/重命名分组等弹窗的卡片底部空白和说明文字行距同步收紧。\n'
    '截屏与锁屏保护：截屏后检测整幅空白/纯色画面（目标主机锁屏、息屏或远程会话未连接时 Windows 安全桌面禁止截屏，只能拿到纯黑空白位图），直接返回明确的锁屏/空白提示，不再保存空白图片或在对话中显示大片空白缩略图；同时提示模型如实说明需要先解锁后再截屏，不要编造屏幕画面或输出空白的实测状态。\n'
    '操作记录清理：自动保留最近 200 条且不超过 90 天的历史记录（待确认/执行中/还原中的方案始终保留）；右栏「操作记录」新增「清空记录」按钮，可手动清空已完成/已跳过/已还原记录（保留待确认方案与 data\\backups 备份文件）。待确认与操作记录的空状态移除上方装饰符号并收紧卡片高度。\n'
    '左侧诊断设备列表顺序固定：修复在线探测时部分设备命中缓存、部分设备需要探测导致列表项在「刚才是第 4 个，过一会儿跑到最后一个」之间跳动的问题；更新已有设备记录也保持原位置，新连接设备才追加到末尾。\n'
    '退出确认等单行提示弹窗按文字行数收紧高度与内容卡片留白，一行文字的上下不再空旷。\n'
    '对话表格改为类 Codex 自适应布局：按内容测量自然列宽，不再把每列等分导致窄窗口下文字被挤成多行；窗口变窄时先逐步收紧列间距，仍放不下才在表格底部显示横向滚动条（可拖动滑块、点击轨道、Shift+滚轮或触摸板横向滑动查看）；仅单个单元格内容超长（超过 420px）时才在该列内优雅换行；表格支持右键「复制表格」、大字模式缩放、随对话滚动同步定位，并移除了旧表格的竖向网格线，改为简洁横向分隔线。\n'
    '附件支持扩展与 OCR：扫描版/图片型 PDF 在没有文本层时自动调用 Windows 10/11 内置 OCR（Windows.Data.Pdf 逐页渲染 + Windows.Media.Ocr 识别，离线、不联网、不下载模型、不依赖 Office 或第三方 Python 库），识别结果标注「OCR 识别」并随文档一起交给模型；文本附件扩充支持常见源码、脚本、配置、日志、字幕、补丁等格式（.py/.js/.ts/.java/.c/.cpp/.cs/.go/.rs/.sql/.ps1/.bat/.sh/.toml/.properties/.env/.xaml/.rst/.srt/.diff 等 70 余种）；旧版 .doc/.xls/.ppt 仍需另存为 .docx/.xlsx/.pptx 或 PDF。\n'
    '对话输入框升级为类 Codex 圆角对话框：底栏左侧为圆形「+」按钮（添加文件），移除「粘贴附件」按钮与发送按钮左侧的「Enter 发送」提示，提示文字说明可直接用 Ctrl+V 粘贴图片或文件（Enter 发送，Shift+Enter 换行）；修复圆角描边被白色内容区遮挡导致的断线问题。已上传附件显示为类 opencode 的预览卡片：图片显示缩略图，文档显示文件类型图标、文件名与类型（如 MD / Markdown、PDF / PDF 文档），卡片右上角有圆形 × 移除按钮，附件较多时横向滚动并自动增高输入框；「隐藏思考」改为 17px 圆角自绘复选框和更大字号，与底栏协调。对话区向上滚动后底部居中显示圆形向下箭头按钮，点击直接跳到最新消息并隐藏。\n'
    '命令行页升级为类 Codex 圆角 PS> 命令输入卡，含管理员开关、执行按钮与深色圆角输出卡片。\n'
    '导出报告弹窗收紧卡片与底部按钮间距；模型设置补充温度参数作用说明。\n'
    '管理端托盘右键菜单改为与客户端一致的自绘圆角卡片：白色卡片、柔和阴影、线性图标、圆角浅绿悬停高亮；客户端托盘菜单样式保持一致。\n'
    '修改确认与还原栏改为与左栏一致的顶栏按钮收起/展开（右侧新增 ☰ 按钮，状态会保存），并移除面板内的 × 关闭按钮；点击「修改确认与还原」按钮可随时打开并显示待确认方案。\n'
    '对话排查显示优化：屏幕截屏、读取图片与图片附件显示内嵌缩略图卡片（墨绿/蓝色标签、尺寸与文件大小、路径和可点击的「打开图片」「复制路径」按钮）；收集主机信息显示琥珀色「主机信息报告」卡片与「打开报告」「复制路径」按钮；工具步骤、体检发现、实测证据折叠与重新检测、思考过程改为芯片/链接样式，移除不受字库支持的方块字符；Markdown 标题使用主题绿并改进段落间距。\n'
    '客户端主窗口采用墨绿 AI 品牌区与圆角卡片，去掉连接信息标题前的图标，右下角按钮为「退出」；客户端帮助精简为连接与配对、远程协助、关闭与退出、安全提示，不再引用《使用说明.txt》；帮助/关于窗口、确认/提示窗口与管理端风格一致。\n'
    '收集主机信息位于一键体检第二项。\n'
    '任务栏及托盘恢复时先完成窗口绘制和桌面合成，再整体显示。\n'
    '双击管理端运行，客户端 EXE 可独立发送。\n'
    '数据保存在 data 目录，安装可导入旧 data。\n'
    '关闭主窗口收纳至托盘，退出请使用菜单。'
)
VERSION_FILE = version_sync.VERSION_FILE


def version_info() -> dict:
    """版本号唯一来源：仓库根目录 version.json。"""
    return version_sync.load_versions()


def native_version() -> str:
    return version_sync.native_version()


def write_version_sources():
    """根据 version.json 生成 C# 版本文件与 Inno Setup 版本定义，避免多处手改版本号。"""
    version = native_version()
    parts = (version.split(".") + ["0", "0", "0", "0"])[:4]
    assembly = ".".join(parts)
    cs = (
        "using System.Reflection;\n"
        f'[assembly: AssemblyVersion("{assembly}")]\n'
        f'[assembly: AssemblyFileVersion("{assembly}")]\n'
        "namespace WindowsAIAssistant.Native { internal static class BuildInfo { "
        f'internal const string Version = "{version}"; }} }}\n'
    )
    (BUILD / "NativeVersion.g.cs").write_text(cs, encoding="utf-8")
    (BUILD / "native_version.iss").write_text(f'#define AppVersion "{version}"\n', encoding="utf-8")
    return BUILD / "NativeVersion.g.cs"


def prepare_test_backend():
    """干净检出（无 build/python-runtime 与 dist 后端）时，为 host-only 原生回归准备可运行后端。"""
    backend = OUTPUT / "backend"
    if (backend / "pythonw.exe").exists() and (backend / "server.py").exists():
        return
    runtime = BUILD / "python-runtime/python-embed.zip"
    if runtime.exists():
        build_backend(OUTPUT)
        return
    pyroot = Path(sys.executable).resolve().parent
    backend.mkdir(parents=True, exist_ok=True)
    names = ["pythonw.exe", "python.exe", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"]
    for pattern in ("python3*.dll", "vcruntime140*.dll"):
        for candidate in sorted(pyroot.glob(pattern)):
            if candidate.is_file() and candidate.name not in names:
                names.append(candidate.name)
    for name in names:
        source = pyroot / name
        if source.is_file():
            shutil.copy2(source, backend / name)
    if not (backend / "pythonw.exe").exists() and (backend / "python.exe").exists():
        shutil.copy2(backend / "python.exe", backend / "pythonw.exe")
    dll = next((p for p in backend.glob("python3*.dll") if p.stem != "python3"), None)
    if dll is None:
        raise RuntimeError("未找到当前 Python 解释器 DLL，无法为原生回归准备后端")
    lines = [str(pyroot / "Lib")]
    if (pyroot / "DLLs").is_dir():
        lines.append(str(pyroot / "DLLs"))
    lines.append(str(backend.resolve()))
    (backend / (dll.stem + "._pth")).write_text("\n".join(lines) + "\n", encoding="utf-8")


def sync_backend_sources():
    """把最新 Python 后端/脚本同步到已有 dist 后端目录（host-only 开发测试也自动保持一致）。"""
    backend = OUTPUT / "backend"
    if not backend.exists():
        return
    shutil.copy2(ROOT / "server.py", backend / "server.py")
    shutil.copy2(VERSION_FILE, backend / "version.json")
    for directory in ("app", "web", "remote_agent"):
        target = backend / directory
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(ROOT / directory, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def build_host(test=False):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    sources = sorted((ROOT / "windows_native").glob("*.cs"))
    sources.append(write_version_sources())
    subprocess.run([str(CSC), "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/codepage:65001",
                    *(["/define:ITEXE_TEST"] if test else []),
                    f"/out:{OUTPUT / (TEST_HOST if test else CONTROLLER)}", f"/win32icon:{BUILD / 'app.ico'}",
                    f"/win32manifest:{ROOT / 'windows_host/app.manifest'}",
                    "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", "/r:System.Web.Extensions.dll",
                    *map(str, sources)], cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host-only", action="store_true")
    parser.add_argument("--skip-backend", action="store_true")
    parser.add_argument("--skip-installer", action="store_true")
    parser.add_argument("--test-host", action="store_true")
    parser.add_argument("--test-installer", action="store_true")
    args = parser.parse_args()
    if args.host_only:
        prepare_test_backend()
    sync_backend_sources()
    build_host(args.test_host)
    if args.host_only:
        errors = version_sync.verify_all(require_dist=False)
        if errors:
            raise SystemExit("构建校验失败：\n" + "\n".join(errors))
        return
    if not args.skip_backend:
        build_backend(OUTPUT)
    sync_backend_sources()
    shutil.copy2(DIST / CLIENT, OUTPUT / CLIENT)
    template = json.loads((BUILD / "config_template.json").read_text(encoding="utf-8"))
    if str(template.get("llm", {}).get("api_key") or "").strip():
        raise SystemExit("发布配置模板不能包含实际 API Key")
    (OUTPUT / "data").mkdir(exist_ok=True)
    if not (OUTPUT / "data/config.json").exists():
        (OUTPUT / "data/config.json").write_text(json.dumps(template, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUTPUT / "使用说明.txt").write_text(
        "Windows AI助手管理端 v" + native_version() + "\n"
        "纯原生 WinForms + Direct2D / DirectWrite + Python。\n"
        + GUIDE_RELEASE_NOTES + GUIDE_EXISTING_NOTES,
        encoding="utf-8-sig",
    )
    if not args.skip_installer and not args.test_host:
        subprocess.run([str(ISCC), *(["/DTestBuild=1"] if args.test_installer else []), str(ROOT / "packaging/native.iss")], cwd=ROOT, check=True)
    errors = version_sync.verify_all(require_dist=True)
    if errors:
        raise SystemExit("构建校验失败（版本/后端同步）：\n" + "\n".join(errors))


if __name__ == "__main__":
    main()
