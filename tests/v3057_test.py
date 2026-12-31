"""v3.0.57 回归测试：四套主题会话文字对比度适配、开发者信息版本号、SSH 主机连接状态与 AI 窗口上下拖动（原生 / Tk / Web 三端同步）。

覆盖：
- 版本号同步（native 3.0.57 / app 1.47，保留 v3.0.56 / v1.46 等历史文档）；
- 三端静态锚点：Web 主题变量与覆盖块 / 开发者信息版本 / SSH 主机徽标 / 分隔条拖动；
  Tk 语义色与聊天 / Markdown / SSH AI 渲染 / 开发者信息版本行 / 主机连接状态 / 分隔条；
  原生 RTF 动态颜色表与已有会话刷新 / 表格代码卡片主题色 / 开发者信息版本行 / 主机徽标 / 分隔条；
- Tk 行为探针：四套主题语义色对比度、默认色不变、主题色映射、开发者信息弹窗版本行、
  SSH 主机已连接判定、AI 面板高度上下拖动与夹紧；
- Web 真实页面 Playwright 探针（隔离数据目录启动 server.py）：四套主题会话区域真实计算样式对比度、
  开发者信息弹窗版本号 v1.47、未连接主机不显示徽标、SSH 分隔条拖动改高度并持久化 / 双击重置；
- C# 5 语法约束、禁用词、缺字风险字符与文件编码检查。

用法: python tests/v3057_test.py
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

passed = 0


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        print(f"  [FAIL] {name} {extra}")
        raise SystemExit(1)


def missing(src, keys):
    return [k for k in keys if k not in src]


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(predicate, timeout=25):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            if predicate():
                return True
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.1)
    return False


def _lum(hexv):
    h = str(hexv or "").lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))

    def f(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contrast(a, b):
    l1, l2 = _lum(a), _lum(b)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def main():
    print("== 1. 版本号与文档记录 ==")
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    app_init = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    version_sync = (ROOT / "tools" / "version_sync.py").read_text(encoding="utf-8")
    build_native = (ROOT / "tools" / "build_native.py").read_text(encoding="utf-8-sig")
    readme = ((ROOT / "README.md").read_text(encoding="utf-8") + "\n" + (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    usage_txt = (ROOT / "dist" / "使用说明.txt").read_text(encoding="utf-8")
    handoff = (ROOT / "HANDOFF_v3.0.57.md").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.58 / app 1.48，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync
          and __import__("app").__version__ == "1.48",
          str(version))
    check("文档记录 v3.0.57 / v1.47 主题适配 / 开发者信息版本号 / SSH 连接状态与 AI 窗口拖动，并保留 v3.0.56 / v1.46 历史记录",
          all(k in build_native for k in ("四套主题会话适配、开发者信息版本号与 SSH 终端体验优化（v3.0.57",
                                          "原生 v3.0.57", "桌面版 v1.47", "v3057_test.py",
                                          "高危修改方案二次确认批准（v3.0.56",
                                          "原生 v3.0.56", "桌面版 v1.46"))
          and all(k in readme for k in ("v3.0.57", "Setup-3.0.57.exe", "v1.47", "四套主题会话适配",
                                        "### v3.0.57 原生管理端安装版", "最新版为 v3.0.57",
                                        "### v3.0.56 原生管理端安装版（历史版本", "Setup-3.0.56.exe", "v1.46",
                                        "ssh_ai_height"))
          and all(k in usage_txt for k in ("Windows AI助手（v1.48 桌面版）使用说明", "v1.47 更新", "v3.0.57",
                                           "开发者信息", "已连接", "上下拖动",
                                           "v1.46 更新", "v3.0.56"))
          and "Handoff 文档：Windows AI助手 v3.0.57 / v1.47" in handoff
          and "TOTAL" in handoff
          and "v3.0.57" in handoff,
          "docs missing")

    print("== 2. 三端静态锚点 ==")
    web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    web_index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    check("Web styles.css：四套主题会话语义变量 + 非默认主题覆盖用户气泡 / 待确认方案 / Markdown / 工具步骤，SSH 徽标与分隔条样式",
          all(k in web_css for k in (
              "--bubble-bg: #eff6f2;", "--pre-bg: #f6f8f7;", "--table-head-bg: #f7f9f8;", "--md-text: #1f2937;",
              "--bubble-bg: #17331f;", "--bubble-bg: #e6ead0;", "--bubble-bg: #ebebeb;",
              "v3.0.57：会话 / 体检 / 修改方案 / SSH AI 输出主题适配",
              'html[data-theme]:not([data-theme="default"]) :is(.user-bubble, .ssh-ai-log .ai-user-text)',
              'html[data-theme]:not([data-theme="default"]) .proposal-chip',
              'html[data-theme]:not([data-theme="default"]) .proposal-chip .pc-text',
              'html[data-theme]:not([data-theme="default"]) .proposal-chip .pc-tag',
              'html[data-theme]:not([data-theme="default"]) .md code',
              'html[data-theme]:not([data-theme="default"]) .md pre',
              'html[data-theme]:not([data-theme="default"]) .md blockquote',
              'html[data-theme]:not([data-theme="default"]) .md th',
              'html[data-theme]:not([data-theme="default"]) .tool-chip',
              'html[data-theme]:not([data-theme="default"]) .preamble-text',
              ".ssh-tree-badge.connected {", ".ssh-tree-badge.ai-busy {",
              ".ssh-splitter {", ".ssh-splitter:hover::after, .ssh-splitter.dragging::after",
              ".ssh-ai-panel.ssh-ai-resized .ssh-ai-log",
          )) and ".ssh-tree-host strong::after" not in web_css,
          str(missing(web_css, ("--bubble-bg: #17331f;", ".ssh-splitter {"))))
    check("Web index.html：SSH 终端与 AI 面板之间分隔条 + 开发者信息版本行",
          all(k in web_index for k in (
              'id="sshAiSplitter"', 'role="separator"', 'aria-orientation="horizontal"',
              'aria-label="调整终端与 AI 执行窗口高度"', 'id="sshAiPanel"', 'id="sshAiLog"',
              'id="devInfoVersion"', 'class="dev-info-line dev-info-version"', "版本信息：",
          )))
    check("Web app.js：开发者版本号接口与回退、SSH 主机仅连接时输出已连接徽标、分隔条拖动与 localStorage 持久化",
          all(k in web_app for k in (
              "function devInfoSetVersion(ver)",
              "const cur = state.status && state.status.version;",
              "api('/api/meta').then((r) => { if (r && r.version) devInfoSetVersion(r.version); })",
              "if (st && st.version) devInfoSetVersion(st.version);",
              "const connected = !!(hs && hs.alive && hs.id);",
              '<span class="ssh-tree-badge connected">已连接</span>',
              "const SSH_AI_HEIGHT_STORE = 'itexe_ssh_ai_height';",
              "function sshAiHeightBounds()", "function sshAiApplyHeight()", "function sshAiSyncLayout()",
              "function sshAiBindSplitter()", "splitter.addEventListener('mousedown'",
              "document.addEventListener('mousemove'", "document.addEventListener('mouseup'",
              "localStorage.setItem(SSH_AI_HEIGHT_STORE, String(cur))",
              "splitter.addEventListener('dblclick'", "localStorage.removeItem(SSH_AI_HEIGHT_STORE)",
              "sshAiSyncLayout();", "sshAiBindSplitter();",
          )),
          str(missing(web_app, ("const connected = !!(hs && hs.alive && hs.id);", "function sshAiBindSplitter()"))))

    theme_src = (ROOT / "app" / "desktop" / "theme.py").read_text(encoding="utf-8")
    tk_ctrl = (ROOT / "app" / "desktop" / "controller.py").read_text(encoding="utf-8")
    tk_md = (ROOT / "app" / "desktop" / "markdown_view.py").read_text(encoding="utf-8")
    tk_ssh = (ROOT / "app" / "desktop" / "ssh_terminal.py").read_text(encoding="utf-8")
    tk_about = (ROOT / "app" / "desktop" / "about_help.py").read_text(encoding="utf-8")
    check("Tk theme/controller/markdown_view/ssh_terminal/about_help：四套主题语义色、聊天与 SSH AI 渲染改用 C[...]、版本行、主机连接状态与分隔条",
          all(k in theme_src for k in (
              '"bubble_bg": "#eff6f2"', '"bubble_border": "#d7e8de"', '"chip_bg": "#f6f8f7"',
              '"proposal_bg": "#fff8ec"', '"proposal_border": "#f2d7a7"',
              '"proposal_tag_bg": "#f7cf5b"', '"proposal_tag_fg": "#5c3d00"',
              '"preamble_bg": "#f7faf8"', '"ai_bg": "#f8fbf9"', '"step_bg": "#edf3ef"',
              '"inline_code_bg": "#eef2f0"', '"out_bg": "#f4f7f5"', '"note_bg": "#f2f7f4"',
              '"table_bg": "#f7faf8"', '"table_head_bg": "#f9fafb"',
              'bubble_bg="#17331f"', 'bubble_bg="#e6ead0"', 'bubble_bg="#ebebeb"',
              'proposal_bg="#241d10"', 'proposal_bg="#f7ecd2"', 'proposal_bg="#f4f4f4"',
              'ai_bg="#141b22"', 'ai_bg="#f2ebd8"', 'ai_bg="#f7f7f7"',
              '"#eff6f2": new_pal["bubble_bg"]', '"#fff8ec": new_pal["proposal_bg"]',
          ))
          and all(k in tk_ctrl for k in (
              'bubble_bg, bubble_border = C["bubble_bg"], C["bubble_border"]',
              'chip_bg = C["chip_bg"]', 'bg=C["proposal_bg"], border=C["proposal_border"]',
              'bg=C["proposal_tag_bg"], fg=C["proposal_tag_fg"]',
              'bg=C["preamble_bg"], border=C["preamble_border"]', 'fg=C["text2"], font=F(8.8)',
          ))
          and all(k in tk_md for k in (
              'background=C["inline_code_bg"]', 'bg=C["table_head_bg"]', 'background=C["table_bg"]',
          ))
          and all(k in tk_ssh for k in (
              'bg=C["bubble_bg"], highlightbackground=C["bubble_border"]',
              'bg=C["step_bg"]', 'bg=C["inline_code_bg"]', 'out_bg, out_fg = C["out_bg"], C["text2"]',
              'bg=C["note_bg"]', 'bg=ai_bg', 'MarkdownText(st["holder"], base_size=9.2, bg=C["ai_bg"])',
              'tree.tag_configure("host_conn", foreground=C["green_text"], font=F(8.8, "bold"))',
              'def _host_is_connected(self, key: str) -> bool:',
              'text += "  ·  已连接"', 'def refresh_theme(self):',
              'self.ai_splitter = tk.Frame(right, bg=bg, height=9, cursor="sb_v_double_arrow")',
              'self.ai_panel.pack(side="bottom", fill="x", pady=(0, 0), after=self.ai_bar)',
              'self.ai_splitter.pack(side="bottom", fill="x", pady=(6, 0), after=self.ai_panel)',
              'def _ai_splitter_start(self, event):', 'def _ai_splitter_drag_move(self, event):',
              'def _ai_splitter_end(self, _event):', 'def _ai_splitter_reset(self, _event):',
              'def _apply_ai_panel_height(self):', 'def _set_ai_panel_height(self, height):',
              'self._set_ai_panel_height(start_h + (start_y - cur_y))',
          )),
          str(missing(tk_ssh, ("def _host_is_connected(self, key: str) -> bool:", "def _ai_splitter_reset(self, _event):"))))
    check("Tk about_help：开发者信息弹窗新增「版本信息：{display_version()}」行",
          all(k in tk_about for k in (
              'def show_developer_info(root):',
              'text=f"版本信息：{display_version()}"',
              'text=f"开发者：{DEVELOPER_NAME}"',
              'text=f"联系方式：{CONTACT_EMAIL}"',
          )))

    nat_feed = (ROOT / "windows_native" / "Feed.cs").read_text(encoding="utf-8")
    nat_direct = (ROOT / "windows_native" / "DirectCards.cs").read_text(encoding="utf-8")
    nat_table = (ROOT / "windows_native" / "TableCard.cs").read_text(encoding="utf-8")
    nat_program = (ROOT / "windows_native" / "Program.cs").read_text(encoding="utf-8")
    nat_ssh = (ROOT / "windows_native" / "SshTerminal.cs").read_text(encoding="utf-8")
    nat_reg = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")
    check("原生 Feed.cs：四套主题 RTF 颜色表（默认 24 色不变）+ ColorTableFragment / ReplaceColorTable / RefreshThemeRtf，DirectCards 主题切换时刷新已有会话",
          all(k in nat_feed for k in (
              "private static readonly string[] DefaultColors",
              '"23302b","6d7a75","087c40","e8f6ed","dee6e1","f3f6f5","a16207","ffffff"',
              '"ccd9d3","405049","fff8ec","f7cf5b","e85d9e","f7f9f8","5c3d00","f2d7a7"',
              "private static readonly string[] NightColors", "private static readonly string[] EyeColors",
              "private static readonly string[] InkColors",
              '"e6edf3","8fa0ae","3fb950","17331f"', '"3f3524","7d6f56","7a5c2e","e6ead0"',
              '"101010","555555","1c1c1c","ebebeb"',
              "internal static string ColorTableFragment()",
              "internal static string ReplaceThemeColors(string rtf, string oldTheme, string newTheme)",
              "internal static string Wrap(string content) { return Header()",
              "internal void RefreshThemeRtf(Color backColor, Color foreColor)",
          ))
          and "ChatFeed feed = c as ChatFeed;" in nat_direct and "feed.RefreshThemeRtf(MapColor(map, feed.BackColor), MapColor(map, feed.ForeColor));" in nat_direct,
          str(missing(nat_feed, ("internal void RefreshThemeRtf(Color backColor, Color foreColor)", "internal static string ReplaceThemeColors(string rtf, string oldTheme, string newTheme)"))))
    check("原生 TableCard.cs / Program.cs / SshTerminal.cs：表格与代码卡片跟随主题，开发者信息版本行，SSH 主机已连接徽标与 AI 窗口分隔条",
          all(k in nat_table for k in (
              "private static Color HeaderLineColor { get { return Theme.Border; } }",
              "private static Color BodyTextColor { get { return Theme.Ink; } }",
              "private static Color CardBg { get { return Theme.CodeBg; } }",
              "private static Color BodyText { get { return Theme.Ink; } }",
              "copied ? Theme.Selected : (active ? ButtonHover : ButtonBg)",
          ))
          and 'ShowNotice(this, "开发者信息", "开发者：一颗种子\\n联系方式：fudanwuxi@126.com\\n版本信息：v" + Program.Version);' in nat_program
          and all(k in nat_ssh for k in (
              'internal void SetStates(Dictionary<string, bool> connected, Dictionary<string, bool> aiBusy)',
              'string badge = "已连接";',
              "private void SyncHostListStates()",
              "class SshAiSplitter : Control",
              'AccessibleName = "调整终端与 AI 执行窗口高度"',
              "var right = Stack(36, -100, 7, 20, 42, 150);",
              "private void ShowAiLog(bool show)",
              "RowStyle sp = rightStack.RowStyles[2];",
              "RowStyle cur = rightStack.RowStyles[5];",
              "private void SetAiLogHeight(int height)",
              'window.SavePreference(J.Make("ssh_ai_height", aiLogHeight))',
              "internal void BindAiSplitter(SshAiSplitter splitter)",
              "session.BindAiSplitter(aiSplitter);",
              "internal void ShowAiLogForTest(bool show)",
              "internal void SimulateDragForTest(int dy)",
          )),
          str(missing(nat_ssh, ("class SshAiSplitter : Control", 'string badge = "已连接";'))))
    check("原生 RegressionDialogs.cs：包含主题 RTF / 开发者信息版本行 / SSH 主机连接徽标 / AI 分隔条拖动断言",
          all(k in nat_reg for k in (
              "string dayRtf = Rtf.Wrap(Rtf.UserMessage(\"主题适配测试\"));",
              "string swappedRtf = Rtf.ReplaceThemeColors(dayRtf, \"default\", \"night\");",
              "版本信息：v\" + Program.Version",
              "hostList.SetStates(new Dictionary<string, bool> { { connKey, true } }, new Dictionary<string, bool>());",
              "sshSplitter.SimulateDragForTest(-40);",
              "sshSession.ShowAiLogForTest(true);",
          )))

    print("== 3. Tk 行为探针（四套主题对比度 / 开发者弹窗 / SSH 连接判定 / 分隔条拖动与夹紧） ==")
    from app.desktop import theme as theme_mod  # noqa: E402
    pairs_main = (
        ("text", "bubble_bg"), ("text", "proposal_bg"), ("text", "ai_bg"), ("text", "chip_bg"),
        ("text", "inline_code_bg"), ("text", "table_bg"), ("text", "step_bg"),
        ("text", "preamble_bg"), ("text", "note_bg"), ("text", "out_bg"),
    )
    pairs_secondary = (
        ("text2", "table_head_bg"), ("text2", "preamble_bg"), ("text2", "note_bg"),
        ("text2", "ai_bg"), ("proposal_tag_fg", "proposal_tag_bg"),
    )
    ratios = {}
    worst = 99.0
    for name in ("default", "night", "eye", "ink"):
        pal = theme_mod.THEMES[name]
        for fg, bg in pairs_main:
            c = contrast(pal[fg], pal[bg])
            ratios[f"{name}:{fg}/{bg}"] = round(c, 2)
            worst = min(worst, c)
        for fg, bg in pairs_secondary:
            c = contrast(pal[fg], pal[bg])
            ratios[f"{name}:{fg}/{bg}"] = round(c, 2)
            if c < 4.5:
                worst = min(worst, c)
    check("Tk 四套主题语义色对比度：正文 / 气泡 / 方案卡片 / 代码块 / 过程说明 / 表格 / 标签全部 >= 4.5，主文字 >= 7",
          worst >= 4.5 and all(v >= 7.0 for k, v in ratios.items() if k.split(":")[1].startswith("text/")),
          str({k: v for k, v in ratios.items() if v < 7.0}))
    check("Tk 默认主题语义色与历史硬编码完全一致（默认外观不变）",
          theme_mod.THEMES["default"]["bubble_bg"] == "#eff6f2"
          and theme_mod.THEMES["default"]["bubble_border"] == "#d7e8de"
          and theme_mod.THEMES["default"]["proposal_bg"] == "#fff8ec"
          and theme_mod.THEMES["default"]["proposal_border"] == "#f2d7a7"
          and theme_mod.THEMES["default"]["proposal_tag_bg"] == "#f7cf5b"
          and theme_mod.THEMES["default"]["proposal_tag_fg"] == "#5c3d00"
          and theme_mod.THEMES["default"]["ai_bg"] == "#f8fbf9"
          and theme_mod.THEMES["default"]["step_bg"] == "#edf3ef"
          and theme_mod.THEMES["default"]["inline_code_bg"] == "#eef2f0"
          and theme_mod.THEMES["default"]["out_bg"] == "#f4f7f5"
          and theme_mod.THEMES["default"]["note_bg"] == "#f2f7f4"
          and theme_mod.THEMES["default"]["table_bg"] == "#f7faf8"
          and theme_mod.THEMES["default"]["table_head_bg"] == "#f9fafb")
    cmap = theme_mod._theme_color_map("default", "night")
    check("Tk 主题映射：旧硬编码浅色同步映射到对应主题语义色",
          cmap.get("#eff6f2") == theme_mod.THEMES["night"]["bubble_bg"]
          and cmap.get("#d7e8de") == theme_mod.THEMES["night"]["bubble_border"]
          and cmap.get("#fff8ec") == theme_mod.THEMES["night"]["proposal_bg"]
          and cmap.get("#f7cf5b") == theme_mod.THEMES["night"]["proposal_tag_bg"]
          and cmap.get("#5c3d00") == theme_mod.THEMES["night"]["proposal_tag_fg"]
          and cmap.get("#f8fbf9") == theme_mod.THEMES["night"]["ai_bg"]
          and cmap.get("#eef2f0") == theme_mod.THEMES["night"]["inline_code_bg"]
          and cmap.get("#f2f7f4") == theme_mod.THEMES["night"]["note_bg"],
          str({k: cmap.get(k) for k in ("#eff6f2", "#fff8ec", "#f8fbf9", "#eef2f0", "#f2f7f4")}))

    import tkinter as tk  # noqa: E402
    from app.desktop import about_help  # noqa: E402
    root = tk.Tk()
    root.withdraw()
    try:
        dlg = about_help.show_developer_info(root)
        labels = []

        def walk(w):
            for ch in w.winfo_children():
                yield ch
                yield from walk(ch)

        for w in [dlg] + list(walk(dlg)):
            if isinstance(w, tk.Label):
                labels.append(str(w.cget("text")))
        check("Tk 开发者信息弹窗：显示「版本信息：v1.48」「开发者：一颗种子」「联系方式：fudanwuxi@126.com」",
              "版本信息：v1.48" in labels and "开发者：一颗种子" in labels
              and "联系方式：fudanwuxi@126.com" in labels,
              str(labels))
        dlg.destroy()
    finally:
        root.destroy()

    from app.desktop import ssh_terminal as ssh_mod  # noqa: E402

    class FakeSess:
        def __init__(self, alive):
            self.alive = alive

    w = object.__new__(ssh_mod.SshTerminalWindow)
    w._host_states = {
        "saved:a": {"alive": True, "session": FakeSess(True)},
        "saved:b": {"alive": False, "session": FakeSess(True)},
        "saved:c": {"alive": True, "session": FakeSess(False)},
    }
    w._active_key = "saved:b"
    w.session = None
    probe_states = [w._host_is_connected(k) for k in ("saved:a", "saved:b", "saved:c", "")]
    w._active_key = "saved:a"
    w.session = FakeSess(True)
    probe_active_alive = w._host_is_connected("saved:a")
    w.session = FakeSess(False)
    probe_active_dead = w._host_is_connected("saved:a")
    check("Tk SSH 主机连接状态判定：仅存活会话返回 True（未连接 / 已结束不显示状态）",
          probe_states == [True, False, False, False] and probe_active_alive and not probe_active_dead,
          f"states={probe_states} active={probe_active_alive}/{probe_active_dead}")

    w2 = object.__new__(ssh_mod.SshTerminalWindow)
    calls = []
    w2._ai_panel_h = 232
    w2._set_ai_panel_height = lambda h: calls.append(int(h)) or setattr(w2, "_ai_panel_h", int(h))
    w2._ai_splitter_start(type("Ev", (), {"y_root": 100})())
    w2._ai_splitter_drag_move(type("Ev", (), {"y_root": 40})())
    w2._ai_splitter_drag_move(type("Ev", (), {"y_root": 130})())
    w2._ai_splitter_end(None)
    w2._ai_splitter_drag_move(type("Ev", (), {"y_root": 10})())
    w2._ai_splitter_reset(None)
    check("Tk SSH 分隔条拖动公式：向上拖动增大 AI 面板、向下拖动减小、松手停止响应、双击恢复 232",
          calls == [292, 202, 232] and w2._ai_panel_h == 232 and w2._ai_splitter_drag is None,
          f"calls={calls} h={w2._ai_panel_h}")

    class StubW:
        def __init__(self, h, mapped=True):
            self.h = h
            self.mapped = mapped
            self.kw = {}

        def winfo_height(self):
            return self.h

        def winfo_ismapped(self):
            return self.mapped

        def configure(self, **kw):
            self.kw.update(kw)

    w3 = object.__new__(ssh_mod.SshTerminalWindow)
    w3.right_pane = StubW(600)
    w3.ai_bar = StubW(40)
    w3.ai_status_lbl = StubW(18)
    w3.ai_splitter = StubW(9)
    w3.ai_scroll_wrap = StubW(232)
    w3._ai_panel_h = 232
    w3._apply_ai_panel_height()
    h_default = w3.ai_scroll_wrap.kw.get("height")
    w3._set_ai_panel_height(1000)
    h_max = w3.ai_scroll_wrap.kw.get("height")
    w3._set_ai_panel_height(10)
    h_min = w3.ai_scroll_wrap.kw.get("height")
    w3.right_pane = StubW(1)
    w3._ai_panel_h = 232
    w3._apply_ai_panel_height()
    h_unmapped = w3.ai_scroll_wrap.kw.get("height")
    check("Tk SSH AI 面板高度夹紧：默认 232 保留、最大按右侧高度扣除固定区与终端最小高度、最小 90、未布局时不误缩",
          h_default == 232 and h_max == 393 and h_min == 90 and h_unmapped == 232,
          f"default={h_default} max={h_max} min={h_min} unmapped={h_unmapped}")

    print("== 4. Web 真实页面行为探针（Playwright + 隔离数据目录启动 server.py） ==")
    from playwright.sync_api import sync_playwright  # noqa: E402
    web_root = Path(tempfile.mkdtemp(prefix="itexe_v3057_web_"))
    web_data = web_root / "data"
    web_data.mkdir()
    web_token = "v3057webtesttoken0123456789abcdef"
    (web_data / "ssh_connections.json").write_text(json.dumps([
        {"id": "h-probe-1", "name": "探测主机", "host": "10.0.0.9", "port": 22, "user": "demo",
         "auth": "key", "key_path": "C:\\nonexistent", "group": ""},
    ], ensure_ascii=False), encoding="utf-8")
    (web_data / "ui_state.json").write_text('{"active_device":"local"}', encoding="utf-8")
    web_port = free_port()
    env = os.environ.copy()
    env.update(ITEXE_DATA_DIR=str(web_data), ITEXE_WEB_TOKEN=web_token, ITEXE_NO_ELEVATE="1")
    web_log = web_root / "server.log"
    logf = open(web_log, "wb")
    proc = subprocess.Popen([sys.executable, "-X", "utf8", str(ROOT / "server.py"), "--port", str(web_port), "--no-browser"],
                            cwd=ROOT, env=env, stdout=logf, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{web_port}"
    try:
        assert wait_for(lambda: urllib.request.urlopen(base + "/api/status", timeout=1).status == 200, 25), \
            web_log.read_text(encoding="utf-8", errors="replace")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1360, "height": 860})
            page_errors = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.goto(base + "/?token=" + web_token)
            page.wait_for_timeout(800)

            page.locator(".brand-logo").dblclick()
            check("Web 页面：双击 AI 品牌图标弹出开发者信息并显示版本号 v1.48（平台状态同步）",
                  wait_for(lambda: page.locator("#devInfoModal").is_visible()
                           and page.locator("#devInfoVersion").inner_text() == "v1.48", 8)
                  and page.locator("#devInfoModal .dev-info-line").all_inner_texts()
                  == ["开发者：一颗种子", "联系方式：fudanwuxi@126.com", "版本信息：v1.48"]
                  and not page_errors,
                  f"lines={page.locator('#devInfoModal .dev-info-line').all_inner_texts()} err={page_errors[:2]}")
            page.locator("#btnDevInfoOk").click()
            page.wait_for_timeout(150)
            check("Web 页面：开发者信息弹窗点击确定关闭", page.locator("#devInfoModal").is_hidden())

            page.evaluate("""() => {
              const box = document.createElement('div');
              box.id = 'themeProbe';
              box.style.cssText = 'position:fixed;left:10px;top:300px;z-index:99999;width:520px;background:transparent';
              box.innerHTML = `
                <div class="msg user"><div class="user-bubble" id="tpBubble">用户气泡测试文字</div></div>
                <div class="msg assistant"><div class="md" id="tpMd"><p id="tpP">正文段落测试</p><p><code id="tpCode">inline_code()</code></p><pre id="tpPre"><code>block_code()</code></pre><blockquote id="tpQuote">引用文字测试</blockquote><table><thead><tr><th id="tpTh">表头</th></tr></thead><tbody><tr><td>单元格</td></tr></tbody></table></div>
                <div class="proposal-chip" id="tpChip"><span class="pc-tag" id="tpTag">待确认</span><span class="pc-text" id="tpText">已生成修改方案</span></div>
                <div class="tool-chip" id="tpTool"><span class="tc-sum" id="tpToolSum">步骤说明</span></div>
                <div class="preamble-text" id="tpPreTxt">过程说明文字</div>
                <div class="user-doc-chip" id="tpDoc">附件.txt</div>`;
              document.body.appendChild(box);
            }""")
            measure_js = """() => {
              const q = id => document.getElementById(id);
              const rgb = s => { const m = s.match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)/); return m ? [+m[1],+m[2],+m[3]] : null; };
              const lum = c => { const f = v => { v/=255; return v<=0.03928? v/12.92 : Math.pow((v+0.055)/1.055,2.4); }; return 0.2126*f(c[0])+0.7152*f(c[1])+0.0722*f(c[2]); };
              const cr = (a,b) => { const l1=lum(a), l2=lum(b); const hi=Math.max(l1,l2), lo=Math.min(l1,l2); return (hi+0.05)/(lo+0.05); };
              const pairs = [
                ['bubble', q('tpBubble'), q('tpBubble')],
                ['proposalText', q('tpText'), q('tpChip')],
                ['proposalTag', q('tpTag'), q('tpTag')],
                ['md', q('tpMd'), document.body],
                ['mdCode', q('tpCode'), q('tpCode')],
                ['mdPre', q('tpPre'), q('tpPre')],
                ['mdQuote', q('tpQuote'), q('tpQuote')],
                ['mdTh', q('tpTh'), q('tpTh')],
                ['toolChip', q('tpToolSum'), q('tpTool')],
                ['preamble', q('tpPreTxt'), q('tpPreTxt')],
                ['docChip', q('tpDoc'), q('tpDoc')],
              ];
              const out = {};
              for (const [name, fgEl, bgEl] of pairs) {
                const fs = getComputedStyle(fgEl), bs = getComputedStyle(bgEl);
                const fg = rgb(fs.color), bg = rgb(bs.backgroundColor);
                out[name] = { fg: fs.color, bg: bs.backgroundColor, ratio: fg && bg ? +cr(fg, bg).toFixed(2) : null };
              }
              return out;
            }"""
            theme_results = {}
            for theme in ("default", "night", "eye", "ink"):
                page.evaluate("t => { document.documentElement.setAttribute('data-theme', t); }", theme)
                page.wait_for_timeout(260)
                theme_results[theme] = page.evaluate(measure_js)
            check("Web 页面四套主题会话区域真实计算样式对比度：用户气泡 / 方案卡片 / 标签 / Markdown 正文 / 行内代码 / 代码块 / 引用 / 表头 / 工具步骤 / 过程说明 / 附件标签均 >= 4.5",
                  all(item["ratio"] is not None and item["ratio"] >= 4.5
                      for theme in theme_results for item in theme_results[theme].values()),
                  str({t: {k: v["ratio"] for k, v in r.items() if v["ratio"] is None or v["ratio"] < 4.5}
                       for t, r in theme_results.items()}))
            n = theme_results["night"]
            d = theme_results["default"]
            check("Web 页面黑夜主题修复截图问题：用户气泡为深绿底浅字、待确认方案卡片为深琥珀底浅字，默认主题保持原浅底配色",
                  n["bubble"]["bg"] == "rgb(23, 51, 31)" and n["proposalText"]["bg"] == "rgb(36, 29, 16)"
                  and n["bubble"]["ratio"] >= 7 and n["proposalText"]["ratio"] >= 7
                  and d["bubble"]["bg"] == "rgb(239, 246, 242)" and d["proposalText"]["bg"] == "rgb(255, 248, 236)",
                  f"night={n['bubble']}/{n['proposalText']} default={d['bubble']}/{d['proposalText']}")
            eye = theme_results["eye"]
            ink = theme_results["ink"]
            check("Web 页面护眼 / 墨水主题同步适配：会话区域对比度正常且非默认浅绿底",
                  eye["bubble"]["bg"] != d["bubble"]["bg"] and ink["bubble"]["bg"] != d["bubble"]["bg"]
                  and eye["mdCode"]["ratio"] >= 4.5 and ink["mdCode"]["ratio"] >= 4.5,
                  f"eyeBubble={eye['bubble']} inkBubble={ink['bubble']} eyeCode={eye['mdCode']['ratio']} inkCode={ink['mdCode']['ratio']}")
            page.evaluate("() => { const b = document.getElementById('themeProbe'); if (b) b.remove(); document.documentElement.setAttribute('data-theme', 'night'); }")

            page.locator("#tabSsh").click()
            check("Web 页面 SSH 终端：已保存主机显示但未连接时不显示任何状态徽标",
                  wait_for(lambda: "探测主机" in page.locator("#sshHostTree").inner_text(), 10)
                  and page.locator("#sshHostTree .ssh-tree-badge").count() == 0
                  and page.locator("#sshHostTree .ssh-tree-badge.connected").count() == 0,
                  page.locator("#sshHostTree").inner_text()[:160])
            check("Web 页面 SSH 终端：AI 结果面板与上下拖动分隔条初始隐藏",
                  page.locator("#sshAiPanel").is_hidden() and page.locator("#sshAiSplitter").is_hidden())
            page.evaluate("""() => {
              document.querySelector('#sshAiPanel').classList.remove('hidden');
              document.querySelector('#sshAiSplitter').classList.remove('hidden');
            }""")
            page.wait_for_timeout(150)
            sb = page.locator("#sshAiSplitter").bounding_box()
            page.mouse.move(sb["x"] + sb["width"] / 2, sb["y"] + sb["height"] / 2)
            page.mouse.down()
            page.mouse.move(sb["x"] + sb["width"] / 2, sb["y"] + sb["height"] / 2 - 80, steps=6)
            page.mouse.up()
            page.wait_for_timeout(150)
            drag_h = page.evaluate("() => parseInt(document.querySelector('#sshAiPanel').style.height || '0', 10)")
            drag_ls = page.evaluate("() => localStorage.getItem('itexe_ssh_ai_height')")
            drag_cls = page.locator("#sshAiPanel").get_attribute("class") or ""
            check("Web 页面 SSH 分隔条向上拖动：AI 结果窗口高度增大到 170px 并写入 localStorage（itexe_ssh_ai_height）",
                  drag_h == 170 and drag_ls == "170" and "ssh-ai-resized" in drag_cls,
                  f"h={drag_h} ls={drag_ls} cls={drag_cls} box={sb}")
            page.locator("#sshAiSplitter").dblclick()
            page.wait_for_timeout(150)
            check("Web 页面 SSH 分隔条双击：恢复默认高度、移除行内高度与 localStorage 记忆",
                  page.evaluate("() => document.querySelector('#sshAiPanel').style.height") == ""
                  and page.evaluate("() => localStorage.getItem('itexe_ssh_ai_height')") is None
                  and "ssh-ai-resized" not in (page.locator("#sshAiPanel").get_attribute("class") or ""))
            check("Web 页面全程无脚本错误", not page_errors, str(page_errors[:3]))
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            proc.kill()
        logf.close()
        shutil.rmtree(web_root, ignore_errors=True)

    print("== 5. C# 5 语法约束 / 禁用词 / 缺字字符 / 文件编码 ==")
    changed_cs = {
        "Feed.cs": nat_feed, "DirectCards.cs": nat_direct, "TableCard.cs": nat_table,
        "Program.cs": nat_program, "SshTerminal.cs": nat_ssh, "RegressionDialogs.cs": nat_reg,
    }
    cs_tokens = ('$"', "?.", "nameof(", "out var", "out _")
    bad_tokens = {}
    for name, src in changed_cs.items():
        hits = []
        for t in cs_tokens:
            if t == '$"':
                # 忽略 C# 逐字字符串中的正则末尾锚点（如 @"...$")），仅检查插值字符串
                if any(('$"' in ln and '@"' not in ln) for ln in src.splitlines()):
                    hits.append(t)
            elif t in src:
                hits.append(t)
        if hits:
            bad_tokens[name] = hits
    check("v3.0.57 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）",
          not bad_tokens, str(bad_tokens))

    changed = (
        "version.json", "app/__init__.py", "tools/version_sync.py", "tools/build_native.py",
        "web/styles.css", "web/index.html", "web/app.js",
        "app/desktop/theme.py", "app/desktop/controller.py", "app/desktop/markdown_view.py",
        "app/desktop/ssh_terminal.py", "app/desktop/about_help.py",
        "windows_native/Feed.cs", "windows_native/DirectCards.cs", "windows_native/TableCard.cs",
        "windows_native/Program.cs", "windows_native/SshTerminal.cs", "windows_native/RegressionDialogs.cs",
        "tests/v3057_test.py", "tests/v3041_test.py", "tests/ssh_terminal_test.py", "tests/webview2_test.py",
        "tests/v3042_test.py", "tests/v3043_test.py", "tests/v3044_test.py", "tests/v3045_test.py",
        "tests/v3046_test.py", "tests/v3047_test.py", "tests/v3048_test.py", "tests/v3049_test.py",
        "tests/v3050_test.py", "tests/v3051_test.py", "tests/v3052_test.py", "tests/v3053_test.py",
        "tests/v3054_test.py", "tests/v3055_test.py", "tests/v3056_test.py",
        "README.md", "dist/使用说明.txt", "HANDOFF_v3.0.57.md",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = []
    for rel in changed:
        raw = (ROOT / rel).read_bytes()
        text = raw.decode("utf-8-sig")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("v3.0.57 改动文件无禁用词与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）",
          not bad, str(bad))

    crlf_docs = ("README.md", "dist/使用说明.txt", "HANDOFF_v3.0.57.md")
    lf_files = [rel for rel in changed if rel not in crlf_docs + ("tools/build_native.py",)]
    enc_bad = []
    for rel in lf_files:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" in raw:
            enc_bad.append(rel)
    for rel in crlf_docs:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw or raw.replace(b"\r\n", b"").count(b"\n"):
            enc_bad.append(rel)
    raw_bn = (ROOT / "tools" / "build_native.py").read_bytes()
    if not raw_bn.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw_bn or raw_bn.replace(b"\r\n", b"").count(b"\n"):
        enc_bad.append("tools/build_native.py")
    check("v3.0.57 改动源码 / 测试 UTF-8 无 BOM + LF，README / 使用说明 / HANDOFF 无 BOM + CRLF，build_native.py BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.57 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
