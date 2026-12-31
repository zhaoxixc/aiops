"""Tk 管理端 SSH 终端窗口。

- 左侧主机列表：按分组显示已保存主机（右键可添加主机 / 新建分组 / 重命名 / 删除 / 编辑 / 删除主机）与本机
  ~/.ssh/config 主机，点击主机直接连接（密码认证弹窗询问本次密码，不保存）。
- 右侧终端画布：按服务端 VT 屏幕快照绘制（颜色 / 加粗 / 下划线 / 反显 / 宽字符 / 光标 / 回滚历史），
  支持直接键盘输入、鼠标拖选复制（Ctrl+C / Ctrl+Shift+C）、右键菜单复制/粘贴/粘贴并回车/导出/清屏、
  自绘细滚动条查看历史；拖动窗口边缘可调整终端大小。
- 底部 AI 助手（「AI执行」）：使用主界面当前配置的模型在当前 SSH 会话中执行任务（查看 / 安装软件等）。
- 右上角「设置」「主机管理」：终端字号、默认日志选项、AI 执行开关与说明；认证 / 私钥 / 日志选项在主机管理中维护。
"""
from __future__ import annotations

import queue
import re
import shutil
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog
from tkinter import font as tkfont
from tkinter import ttk

from .. import ssh_agent
from .. import ssh_terminal as ssh
from .markdown_view import MarkdownText, insert_markdown
from .theme import (C, F, FM, PillButton, RoundedBox, RoundedMenu, RoundedSelect, ScrollFrame,
                    apply_window_icon, center_window, popup_rounded_menu, round_rect, show_toast, show_window)

def _tk_font_pt(font_size) -> float:
    try:
        size = int(font_size)
    except (TypeError, ValueError):
        size = 13
    size = max(10, min(20, size))
    return round(max(8.0, min(18.0, size * 0.75)), 1)


AUTH_LABELS = ["密码", "私钥", "SSH Agent"]
AUTH_IDS = {"密码": "password", "私钥": "key", "SSH Agent": "agent"}
AUTH_TO_LABEL = {"password": "密码", "key": "私钥", "agent": "SSH Agent"}


def _md_fence(text, lang: str) -> str:
    value = str(text or "")
    fence = "````" if "```" in value else "```"
    return fence + lang + "\r\n" + value + "\r\n" + fence


def build_ai_markdown(task, steps, answer, error, cancelled, duration_ms: int = 0,
                      host: str = "", finished_at: str = "") -> str:
    """把一次 SSH「AI执行」结果整理为 Markdown（导出 .md 使用，三端结构一致）。"""
    lines = ["# SSH AI 执行结果", ""]
    lines.append("- 任务：" + " ".join(str(task or "").splitlines()).strip())
    if host:
        lines.append("- 主机：" + str(host))
    if finished_at:
        lines.append("- 时间：" + str(finished_at))
    status = "已停止" if cancelled else ("失败" if error else "完成")
    lines.append("- 状态：" + status)
    try:
        ms_total = int(duration_ms or 0)
    except (TypeError, ValueError):
        ms_total = 0
    if ms_total > 0:
        lines.append("- 耗时：%.2fs" % (ms_total / 1000.0))
    chunks = ["\r\n".join(lines)]
    for idx, raw in enumerate(steps or [], 1):
        st = raw if isinstance(raw, dict) else {}
        cmd = str(st.get("command") or st.get("tool") or "")
        try:
            ms = int(float(st.get("duration_ms") or 0))
        except (TypeError, ValueError):
            ms = 0
        ok = bool(st.get("ok"))
        blocked = bool(st.get("blocked"))
        timed_out = bool(st.get("timed_out"))
        st_text = "已拦截" if blocked else ("成功" if ok else ("失败" + ("·超时" if timed_out else "")))
        head = "## 步骤 %d · %s%s" % (idx, st_text, ("（%.2fs）" % (ms / 1000.0)) if ms > 0 else "")
        out = str(st.get("output") or st.get("error") or "")
        part = "\r\n\r\n" + head + "\r\n\r\n命令：\r\n\r\n" + _md_fence("$ " + cmd, "powershell") + "\r\n"
        if out:
            part += "\r\n输出：\r\n\r\n" + _md_fence(out, "text") + "\r\n"
        chunks.append(part)
    if cancelled:
        chunks.append("\r\n\r\n## 状态\r\n\r\n已停止：任务已取消\r\n")
    elif error:
        chunks.append("\r\n\r\n## 错误\r\n\r\n" + str(error) + "\r\n")
    else:
        ans = str(answer or "")
        chunks.append("\r\n\r\n## AI 回答\r\n\r\n" +
                      (ans if ans.strip() else "（模型未返回文字回答，请查看上方命令输出）") + "\r\n")
    return "".join(chunks).replace("\r\n", "\n").replace("\n", "\r\n")


def ai_export_filename(host: str) -> str:
    safe = re.sub(r"[^0-9A-Za-z._-]+", "_", str(host or "").strip()).strip("_.")
    safe = safe[:24] or "ssh"
    return "AI执行结果-%s-%s.md" % (safe, time.strftime("%Y%m%d-%H%M%S"))

# 终端默认配色（与服务端 ANSI 调色板一致）
TERM_BG = "#0b1220"
TERM_FG = "#dbe7f3"
TERM_PAD_X = 12
TERM_PAD_Y = 8

_KEY_SEQ = {
    "Return": "\r", "KP_Enter": "\r", "BackSpace": "\x7f", "Tab": "\t", "Escape": "\x1b",
    "Up": "\x1b[A", "Down": "\x1b[B", "Right": "\x1b[C", "Left": "\x1b[D",
    "Home": "\x1b[H", "End": "\x1b[F", "Prior": "\x1b[5~", "Next": "\x1b[6~",
    "Delete": "\x1b[3~", "Insert": "\x1b[2~",
    "F1": "\x1bOP", "F2": "\x1bOQ", "F3": "\x1bOR", "F4": "\x1bOS", "F5": "\x1b[15~",
    "F6": "\x1b[17~", "F7": "\x1b[18~", "F8": "\x1b[19~", "F9": "\x1b[20~", "F10": "\x1b[21~",
    "F11": "\x1b[23~", "F12": "\x1b[24~", "KP_Add": "+", "KP_Subtract": "-", "KP_Multiply": "*",
    "KP_Divide": "/", "KP_Decimal": ".", "space": " ",
}

_CTRL_SEQ = {
    "space": "\x00", "at": "\x00", "bracketleft": "\x1b", "backslash": "\x1c", "bracketright": "\x1d",
    "asciicircum": "\x1e", "underscore": "\x1f", "slash": "\x1f", "question": "\x7f", "minus": "\x1f",
    "2": "\x00", "3": "\x1b", "4": "\x1c", "5": "\x1d", "6": "\x1e", "7": "\x1f", "8": "\x7f",
}


def _ask_text(parent, title: str, prompt: str, initial: str = ""):
    """弹窗询问分组名称（独立封装便于自动化测试替换）。"""
    try:
        return simpledialog.askstring(title, prompt, initialvalue=str(initial or ""), parent=parent)
    except Exception:  # noqa: BLE001
        return None


def _ask_confirm(parent, title: str, message: str) -> bool:
    try:
        return bool(messagebox.askyesno(title, message, parent=parent))
    except Exception:  # noqa: BLE001
        return False


class SlimScrollBar(tk.Canvas):
    """自绘细条圆角滚动条（浅色列表 / 深色终端共用；轨道悬停时显现，滑块为胶囊形）。"""

    def __init__(self, parent, command, *, dark: bool = False, bg: str = "#ffffff",
                 thumb: str = "#cdd9d3", thumb_hover: str = "#96ac9f",
                 track: str = "#e9efec", dark_track: str = "#17273a", width: int = 12, **kw):
        super().__init__(parent, width=width, bg=bg, highlightthickness=0, bd=0, **kw)
        self.command = command
        self.dark = bool(dark)
        self._bg = bg
        self._thumb = thumb
        self._thumb_hover = thumb_hover
        self._track = track
        self._dark_track = dark_track
        self._first = 0.0
        self._last = 1.0
        self._hover = False
        self._drag = None
        self._thumb_box = (0.0, 0.0)
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<MouseWheel>", self._on_wheel)

    def set(self, first, last):
        try:
            f, l = float(first), float(last)
        except (TypeError, ValueError):
            f, l = 0.0, 1.0
        f = max(0.0, min(1.0, f))
        l = max(f, min(1.0, l))
        if abs(f - self._first) < 1e-6 and abs(l - self._last) < 1e-6:
            return
        self._first, self._last = f, l
        self._redraw()

    def _on_enter(self, _event=None):
        self._hover = True
        self._redraw()

    def _on_leave(self, _event=None):
        self._hover = False
        if self._drag is None:
            self._redraw()

    def _thumb_geometry(self):
        h = max(8, int(self.winfo_height() or 40))
        top = 3.0
        bottom = max(top + 8.0, h - 4.0)
        track_h = max(8.0, bottom - top)
        span = max(0.0, min(1.0, self._last - self._first))
        ratio = 1.0 if span >= 0.9999 else max(0.04, min(1.0, span))
        th = max(28.0, min(track_h, track_h * ratio))
        denom = max(1e-6, 1.0 - span)
        y = top + (0.0 if span >= 0.9999 else max(0.0, min(1.0, self._first / denom)) * (track_h - th))
        return top, bottom, y, y + th, th

    def _redraw(self):
        try:
            self.delete("all")
        except Exception:  # noqa: BLE001
            return
        w = max(4, int(self.winfo_width() or 12))
        if self._last - self._first >= 0.9999:
            self._thumb_box = (0.0, 0.0)
            return
        top, bottom, y1, y2, th = self._thumb_geometry()
        tw = 6.0
        x1 = max(1.0, w - tw - 3.0)
        x2 = x1 + tw
        active = self._hover or self._drag is not None
        if active:
            tcol = self._dark_track if self.dark else self._track
            round_rect(self, x1, top, x2, bottom, tw / 2.0, fill=tcol, outline=tcol)
        col = self._thumb_hover if active else self._thumb
        round_rect(self, x1, y1, x2, y2, tw / 2.0, fill=col, outline=col)
        self._thumb_box = (y1, y2)

    def _on_press(self, event):
        if self._last - self._first >= 0.9999:
            return "break"
        y1, y2 = self._thumb_box
        if y1 <= event.y <= y2:
            self._drag = (event.y, self._first)
        else:
            page = max(0.05, (self._last - self._first) * 0.9)
            frac = max(0.0, min(1.0, self._first + (-page if event.y < y1 else page)))
            self._call("moveto", frac)
        return "break"

    def _on_drag(self, event):
        if self._drag is None:
            return "break"
        top, bottom, _y1, _y2, th = self._thumb_geometry()
        track = max(1.0, (bottom - top) - th)
        span = max(1e-6, self._last - self._first)
        start_y, start_first = self._drag
        frac = start_first + (event.y - start_y) / track * (1.0 - span)
        self._call("moveto", max(0.0, min(1.0 - span, frac)))
        return "break"

    def _on_release(self, _event=None):
        if self._drag is not None:
            self._drag = None
            self._redraw()
        return "break"

    def _on_wheel(self, event):
        delta = int(getattr(event, "delta", 0) or 0)
        if not delta:
            return "break"
        self._call("scroll", -1 if delta > 0 else 1, "units")
        return "break"

    def _call(self, *args):
        try:
            self.command(*args)
        except Exception:  # noqa: BLE001
            pass


def _runs_cells(text: str) -> int:
    total = 0
    for ch in text:
        if ch == "":
            continue
        import unicodedata
        if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
            continue
        total += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return total


class SshTerminalWindow:
    def __init__(self, controller, prefill: dict | None = None, parent: tk.Misc | None = None):
        self.controller = controller
        self.root = controller.root
        self.closed = False
        self.session = None
        self._cursor = 0
        self._screen = None
        self._history: list = []
        self._view_token = 0
        self._render_after = None
        self._resize_after = None
        self._input_lock = threading.Lock()
        self._input_queue: list[str] = []
        self._input_running = False
        self._last_status = ""
        self._conn_choices: list[dict] = []
        self._saved_list: list[dict] = []
        self._config_hosts: list[dict] = []
        self._host_groups: list[str] = []
        self._host_nodes: dict[str, dict] = {}
        self._host_tree_built = False
        self._ssh_available = True
        self._ssh_version = ""
        self._settings = ssh.get_settings()
        self._cell_w = 8
        self._line_h = 16
        self._font_pt = _tk_font_pt(self._settings.get("font_size", 13))
        self._font = tkfont.Font(root=self.root, font=FM(self._font_pt))
        self._font_bold = tkfont.Font(root=self.root, font=FM(self._font_pt, "bold"))
        self._visible_rows = 24
        self._update_metrics()

        # 连接参数（由左侧主机列表点击主机后填入；认证 / 私钥 / 日志等输入控件统一在「主机管理」中）
        prefill = prefill if isinstance(prefill, dict) else {}
        self.host_var = tk.StringVar(master=self.root, value=str(prefill.get("host") or ""))
        self.port_var = tk.StringVar(master=self.root, value="22")
        self.user_var = tk.StringVar(master=self.root, value="")
        self.auth_var = tk.StringVar(master=self.root, value="密码")
        self.password_var = tk.StringVar(master=self.root, value="")
        self.key_var = tk.StringVar(master=self.root, value="")
        self.trust_var = tk.BooleanVar(master=self.root, value=bool(self._settings.get("trust_new", True)))
        self.save_log_var = tk.BooleanVar(master=self.root, value=bool(self._settings.get("default_save_log", False)))
        _default_dir = str(self._settings.get("default_log_dir") or "").strip() or str(ssh.default_log_dir())
        self.log_dir_var = tk.StringVar(master=self.root, value=_default_dir)
        self._log_path = ""
        self._log_hint_default = (f"默认目录：{ssh.default_log_dir()} · 文件名：主机IP-时间戳.log"
                                  f"（如 192.168.1.20-20261225-093000.log）")
        self._log_hint_text = self._log_hint_default
        self.ai_var = tk.StringVar(master=self.root, value="")
        self.ai_status_var = tk.StringVar(master=self.root, value="")
        self._ai_cancel = None
        self._ai_running = False
        self._ai_shown = 0
        self._ai_steps = []
        self._ai_task_text = ""
        self._ai_answer = ""
        self._ai_error = ""
        self._ai_cancelled = False
        self._ai_duration_ms = 0
        self._ai_finished_at = ""
        self._ai_host = ""
        self._ai_has_result = False
        self._ai_started = 0.0
        # v3.0.34：SSH AI 流式执行与卡片式结果区状态
        self._ai_reason_text = ""
        self._ai_reason_widgets = None
        self._ai_answer_widgets = None
        self._ai_step_widgets = []
        self._ai_running_widgets = {}
        self._ai_events = queue.Queue()
        self._ai_poll_after = None
        self._ai_done_finalized = False
        self._ai_panel_shown = False
        # v3.0.55：按主机保存独立 SSH 会话、终端缓存与 AI 执行结果；切换主机只切换活动视图，不关闭其他主机会话
        self._host_states: dict[str, dict] = {}
        self._active_key = ""
        self._ai_ctx_key = None
        self._side_collapsed = False
        self._menu_popup = None
        self._settings_win = None
        self._hosts_win = None
        self._pwd_win = None
        self._sel_anchor = None
        self._sel_focus = None
        self._selecting = False
        self.status_var = tk.StringVar(master=self.root, value="未连接")
        self._initial_name = str(prefill.get("name") or "")

        # v3.0.33：SSH 终端内嵌到主界面（「命令行」之后的「SSH 终端」页签）；parent 不为空时用 Frame，不再单独弹窗。
        self.embedded = parent is not None
        if self.embedded:
            self.win = tk.Frame(parent, bg=C["bg"])
            self.host = self.win.winfo_toplevel()
            self._build_ui()
            self._set_connected_ui(False)
            self._load_choices()
            self.win.bind("<Destroy>", self._on_destroy, add="+")
        else:
            self.win = tk.Toplevel(self.root)
            self.win.withdraw()
            self.win.title("SSH 终端")
            self.win.configure(bg=C["bg"])
            self.win.minsize(920, 600)
            apply_window_icon(self.win)
            try:
                self.win.transient(self.root)
            except Exception:  # noqa: BLE001
                pass
            self.host = self.win
            sw, sh = self.win.winfo_screenwidth(), self.win.winfo_screenheight()
            w = min(1220, max(980, sw - 120))
            h = min(800, max(640, sh - 120))
            center_window(self.win, w, h, self.root)
            self._build_ui()
            self._set_connected_ui(False)
            self._load_choices()
            self.win.protocol("WM_DELETE_WINDOW", self.close)
            self.win.bind("<Destroy>", self._on_destroy, add="+")
            show_window(self.win)
            try:
                self.win.lift()
                self.win.focus_force()
            except Exception:  # noqa: BLE001
                pass

    # ============================================================ 界面
    def _build_ui(self):
        bg = C["bg"]
        outer = tk.Frame(self.win, bg=bg)
        outer.pack(fill="both", expand=True, padx=14, pady=(12, 12))

        # ---- 顶部：设置 / 主机管理（v3.0.36：移除「主机管理」左侧的说明文字，内嵌模式页签已标明「SSH 终端」）
        head = tk.Frame(outer, bg=bg)
        head.pack(fill="x", pady=(0, 4))
        if not self.embedded:
            tk.Label(head, text="SSH 终端", bg=bg, fg=C["text"], font=F(13, "bold")).pack(side="left")
        self.settings_btn = PillButton(head, "设置", command=self._open_settings, bg=C["panel"], fg=C["text2"],
                                       hover_bg=C["hover"], border=C["border"], font=F(8.4), padx=9, pady=4, radius=10)
        self.settings_btn.pack(side="right", padx=(0, 8))
        self.hosts_btn = PillButton(head, "主机管理", command=self._open_host_manager, bg=C["panel"], fg=C["text2"],
                                    hover_bg=C["hover"], border=C["border"], font=F(8.4), padx=9, pady=4, radius=10)
        self.hosts_btn.pack(side="right", padx=(0, 5))
        # v3.0.35：左侧主机栏收起 / 展开改为与主界面侧栏一致的紧凑「☰」图标按钮（收起后终端与 AI 结果区占满宽度）
        self.side_toggle_btn = PillButton(head, "☰", command=self._toggle_side, bg=C["panel"], fg=C["text2"],
                                          hover_bg=C["hover"], border=C["border"], font=F(10, "bold"),
                                          padx=4, pady=3, radius=10, width=34)
        self.side_toggle_btn.pack(side="right", padx=(0, 5))

        # ---- 状态行
        status_row = tk.Frame(outer, bg=bg)
        status_row.pack(fill="x", pady=(0, 8))
        self.status_dot = tk.Label(status_row, text="●", bg=bg, fg=C["faint"], font=F(9.5))
        self.status_dot.pack(side="left", padx=(0, 4))
        self.status_lbl = tk.Label(status_row, textvariable=self.status_var, bg=bg, fg=C["muted"],
                                   font=F(8.6, "bold"), anchor="w", justify="left")
        self.status_lbl.pack(side="left", fill="x", expand=True)

        # ---- 主体：左侧主机列表 + 右侧终端区
        body = tk.Frame(outer, bg=bg)
        body.pack(fill="both", expand=True)

        # 左侧主机列表卡片（只保留主机列表，右键可添加主机 / 新建分组 / 编辑 / 删除）
        left_card = RoundedBox(body, bg=C["panel"], border=C["border"], radius=14, inset=6)
        left_card.configure(width=324)
        left_card.pack_propagate(False)
        left_card.pack(side="left", fill="y", padx=(0, 10))
        self.left_card = left_card
        left = left_card.body
        # v3.0.36：移除左侧主机列表上方的说明文字，列表直接展示主机分组
        host_wrap = tk.Frame(left, bg=C["panel"])
        host_wrap.pack(fill="both", expand=True, padx=8, pady=(8, 0))
        style = ttk.Style(self.win)
        try:
            style.configure("SshTree.Treeview", rowheight=28, font=F(8.8), background=C["panel"],
                            fieldbackground=C["panel"], foreground=C["text"], borderwidth=0)
            style.map("SshTree.Treeview", background=[("selected", C["selected"])],
                      foreground=[("selected", C["text"])])
        except Exception:  # noqa: BLE001
            pass
        self.host_tree = ttk.Treeview(host_wrap, show="tree", selectmode="browse", style="SshTree.Treeview")
        self.host_tree.column("#0", width=266, minwidth=180, stretch=True)
        try:
            self.host_tree.tag_configure("group", foreground=C["muted"], font=F(8.2, "bold"))
            self.host_tree.tag_configure("group_cfg", foreground=C["green_text"], font=F(8.2, "bold"))
            self.host_tree.tag_configure("host", foreground=C["text"], font=F(8.8))
            self.host_tree.tag_configure("host_conn", foreground=C["green_text"], font=F(8.8, "bold"))
        except Exception:  # noqa: BLE001
            pass
        self.host_scroll = SlimScrollBar(host_wrap, command=self.host_tree.yview, bg=C["panel"],
                                         thumb=C["border_strong"], thumb_hover=C["faint"], track=C["hover"])
        self.host_tree.configure(yscrollcommand=self.host_scroll.set)
        self.host_scroll.pack(side="right", fill="y")
        self.host_tree.pack(side="left", fill="both", expand=True)
        self.host_tree.bind("<Button-1>", self._on_host_click)
        self.host_tree.bind("<Button-3>", self._on_host_menu)

        # 右侧：终端工具栏 + 终端画布 + 底部 AI 区
        right = tk.Frame(body, bg=bg)
        right.pack(side="left", fill="both", expand=True)
        self.right_pane = right
        bar = tk.Frame(right, bg=bg)
        bar.pack(fill="x", pady=(0, 5))
        tk.Label(bar, text="终端", bg=bg, fg=C["text2"], font=F(9, "bold")).pack(side="left")
        tk.Label(bar, text="  点击终端后可直接键盘输入；拖动选中后 Ctrl+C 复制、Ctrl+V 粘贴；支持 Ctrl+A / Ctrl+E / Ctrl+U / Ctrl+K / Ctrl+W 等常用快捷键；右键可复制/粘贴/导出/清屏；可把文件拖入终端直接上传；滚轮查看历史输出",
                 bg=bg, fg=C["faint"], font=F(8.2)).pack(side="left")
        # v3.0.50：工具栏移除「清屏」「重连」「断开」按钮（清屏保留在终端右键菜单；切换主机或在终端输入 exit 即可断开）
        # 原清屏按钮提示（保留作右键「清屏」行为说明）：清屏（类似执行 clear 命令：清空屏幕与回滚历史并在顶部保留提示符），不结束会话
        for text, cmd, tip in (
            ("导出", self._export_output, "导出全部终端输出为文本文件（UTF-8 BOM + CRLF）"),
            ("下载", self._download_file, "从 SSH 主机下载文件或目录到本地"),
            ("上传", self._upload_files, "上传本地文件到 SSH 主机"),
        ):
            b = PillButton(bar, text, command=cmd, bg=C["panel"], fg=C["text2"], hover_bg=C["hover"],
                           border=C["border"], font=F(8.4), padx=9, pady=4, radius=10)
            b.pack(side="right", padx=(6, 0))
            if text == "上传":
                self.upload_btn = b
            elif text == "下载":
                self.download_btn = b
        # v3.0.58 增补：断点续传入口保留在终端右键菜单「续传上次传输」（不改变工具栏 3 按钮布局）
        self._last_resumable_tid = ""
        self._terminal_tip = tk.Label(bar, text="", bg=bg, fg=C["faint"], font=F(8))

        # ---- 底部区域（先占位，终端画布再填满剩余高度）：AI 状态 / AI 输入栏 / AI 结果面板（v3.0.55 移除底部提示行）
        self.ai_status_lbl = tk.Label(right, textvariable=self.ai_status_var, bg=bg, fg=C["muted"],
                                      font=F(8.2), anchor="w")
        self.ai_status_lbl.pack(side="bottom", fill="x", pady=(3, 0))

        self.ai_bar = tk.Frame(right, bg=bg)
        self.ai_bar.pack(side="bottom", fill="x", pady=(8, 0))
        tk.Label(self.ai_bar, text="AI 助手", bg=bg, fg=C["text2"], font=F(9, "bold")).pack(side="left", padx=(0, 8))
        self.ai_box = RoundedBox(self.ai_bar, bg=C["panel"], border=C["border"], radius=12, inset=4)
        self.ai_box.pack(side="left", fill="x", expand=True)
        self.ai_entry = tk.Entry(self.ai_box.body, textvariable=self.ai_var, bg=C["panel"], fg=C["text"],
                                 relief="flat", bd=0, highlightthickness=0, insertbackground=C["text"], font=F(9.2))
        self.ai_entry.pack(fill="x", expand=True, padx=(9, 6), pady=6)
        self.ai_entry.bind("<Return>", lambda _e: (self._ai_run(), "break")[1])
        self.ai_entry.bind("<FocusIn>", lambda _e: self.ai_box.set_border(C["dark"]))
        self.ai_entry.bind("<FocusOut>", lambda _e: self.ai_box.set_border(C["border"]))
        self.ai_stop_btn = PillButton(self.ai_bar, "停止", command=self._ai_stop, bg=C["panel"], fg=C["text2"],
                                      hover_bg=C["hover"], border=C["border"], font=F(8.6), padx=10, pady=5,
                                      radius=10, disabled=True)
        self.ai_stop_btn.pack(side="right", padx=(6, 0))
        self.ai_run_btn = PillButton(self.ai_bar, "AI执行", command=self._ai_run, bg=C["dark"], fg=C["on_dark"],
                                     hover_bg=C["dark_hover"], font=F(8.6, "bold"), padx=12, pady=5, radius=10)
        self.ai_run_btn.pack(side="right", padx=(6, 0))

        # v3.0.57：终端与下方 AI 执行窗口之间的上下拖动分隔条（AI 结果面板显示时显示）
        self._ai_panel_h = 232
        self._ai_splitter_drag = None
        self.ai_splitter = tk.Frame(right, bg=bg, height=9, cursor="sb_v_double_arrow")
        self.ai_splitter_grip = tk.Frame(self.ai_splitter, bg=C["border_strong"], height=3, width=72)
        self.ai_splitter_grip.pack(expand=True)
        for _w in (self.ai_splitter, self.ai_splitter_grip):
            _w.bind("<ButtonPress-1>", self._ai_splitter_start)
            _w.bind("<B1-Motion>", self._ai_splitter_drag_move)
            _w.bind("<ButtonRelease-1>", self._ai_splitter_end)
            _w.bind("<Double-Button-1>", self._ai_splitter_reset)

        # AI 结果面板（初始隐藏，首次 AI执行 时显示在输入栏上方；v3.0.34 卡片式流式结果区）
        self.ai_panel = RoundedBox(right, bg=C["ai_bg"], border=C["border"], radius=12, inset=5)
        ai_outer = tk.Frame(self.ai_panel.body, bg=C["ai_bg"])
        ai_outer.pack(fill="both", expand=True)
        ai_head = tk.Frame(ai_outer, bg=C["ai_bg"])
        ai_head.pack(fill="x", padx=8, pady=(4, 0))
        tk.Label(ai_head, text="AI 执行结果", bg=C["ai_bg"], fg=C["muted"], font=F(8.0, "bold")).pack(side="left")
        self.ai_export_btn = PillButton(ai_head, "导出 MD", command=self._ai_export, bg=C["panel"], fg=C["text2"],
                                        hover_bg=C["hover"], border=C["border"], font=F(8.0), padx=8, pady=3,
                                        radius=9, disabled=True)
        self.ai_export_btn.pack(side="right")
        self.ai_scroll_wrap = tk.Frame(ai_outer, bg=C["ai_bg"], height=232)
        self.ai_scroll_wrap.pack(fill="x", padx=2, pady=(2, 2))
        self.ai_scroll_wrap.pack_propagate(False)
        self.ai_scroll = ScrollFrame(self.ai_scroll_wrap, bg=C["ai_bg"])
        self.ai_scroll.pack(fill="both", expand=True)
        self.ai_log_body = self.ai_scroll.body
        self._ai_root_body = self.ai_log_body

        # ---- 终端区域（深色圆角卡片 + 右侧自绘细条圆角滚动条）
        term_wrap = tk.Frame(right, bg="#16212b", highlightbackground="#1f2d3a", highlightthickness=1)
        term_wrap.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(term_wrap, bg=TERM_BG, highlightthickness=0, bd=0, takefocus=1,
                                cursor="xterm")
        self.scroll = SlimScrollBar(term_wrap, command=self._on_scrollbar, dark=True, bg=TERM_BG,
                                    thumb="#354965", thumb_hover="#567398", dark_track="#17273a")
        self.canvas.configure(yscrollcommand=self._on_scrollset)
        self.scroll.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<ButtonPress-1>", self._on_mouse_down)
        self.canvas.bind("<B1-Motion>", self._on_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_mouse_up)
        self.canvas.bind("<Key>", self._on_key)
        self.canvas.bind("<Control-v>", self._on_paste)
        self.canvas.bind("<Control-V>", self._on_paste)
        self.canvas.bind("<Button-3>", self._on_terminal_menu)
        self.canvas.bind("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind("<FocusIn>", lambda _e: self._schedule_render())
        self.canvas.bind("<FocusOut>", lambda _e: self._schedule_render())
        self._follow = True
        self._try_enable_dnd()

        self._render_terminal()

    # ============================================================ 拖拽上传（v3.0.50）
    def _try_enable_dnd(self):
        """运行环境带 tkdnd 时支持把本地文件/文件夹直接拖入终端上传到主机家目录（缺失时静默跳过）。"""
        try:
            self.win.tk.call("package", "require", "tkdnd")
            self.win.tk.call("tkdnd::drop_target", "register", self.canvas._w, "DND_Files")
            self.canvas.bind("<<Drop>>", self._on_drop_files, add="+")
        except Exception:  # noqa: BLE001
            pass

    def _on_drop_files(self, event):
        """终端拖拽落点：把拖入的本地文件/文件夹直接上传到主机家目录（未连接时给出提示）。"""
        try:
            raw = str(getattr(event, "data", "") or "")
            try:
                paths = [str(p) for p in self.win.tk.splitlist(raw) if str(p or "").strip()]
            except Exception:  # noqa: BLE001
                paths = [ln.strip().strip("{}") for ln in raw.splitlines() if ln.strip()]
            if not paths:
                return getattr(event, "action", "copy")
            sess = self.session
            if sess is None or not getattr(sess, "alive", False):
                self._set_status("SSH 未连接，无法上传文件", level="warn")
                show_toast(self.win, "请先连接 SSH 主机后再上传文件", 2800)
                return getattr(event, "action", "copy")
            self._start_upload_paths(paths, ".")
        except Exception:  # noqa: BLE001
            pass
        return getattr(event, "action", "copy")

    # ============================================================ 主机栏收起 / 展开
    def _set_side_collapsed(self, collapsed: bool):
        target = bool(collapsed)
        self._side_collapsed = target
        try:
            if target:
                self.left_card.pack_forget()
            else:
                if not self.left_card.winfo_manager():
                    self.left_card.pack(side="left", fill="y", padx=(0, 10), before=self.right_pane)
            if getattr(self, "side_toggle_btn", None) is not None:
                self.side_toggle_btn.set_style(bg=C["green_bg"] if target else C["panel"],
                                               fg=C["dark"] if target else C["text2"],
                                               border=C["dark"] if target else C["border"])
            self._schedule_render()
        except Exception:  # noqa: BLE001
            pass

    def _toggle_side(self):
        self._set_side_collapsed(not getattr(self, "_side_collapsed", False))

    def refresh_theme(self):
        """主题切换后刷新 ttk 主机树标签颜色并重建主机列表（ttk 标签不参与通用控件重着色）。"""
        try:
            tree = getattr(self, "host_tree", None)
            if tree is not None:
                tree.tag_configure("group", foreground=C["muted"], font=F(8.2, "bold"))
                tree.tag_configure("group_cfg", foreground=C["green_text"], font=F(8.2, "bold"))
                tree.tag_configure("host", foreground=C["text"], font=F(8.8))
                tree.tag_configure("host_conn", foreground=C["green_text"], font=F(8.8, "bold"))
            self._refresh_host_tree()
            self._schedule_render()
        except Exception:  # noqa: BLE001
            pass

    # ============================================================ 连接配置
    def _update_metrics(self):
        self._cell_w = max(6, self._font.measure("M"))
        self._line_h = max(12, self._font.metrics("linespace") + 2)

    def _apply_font_size(self, font_size):
        pt = _tk_font_pt(font_size)
        if abs(pt - getattr(self, "_font_pt", 0)) < 0.05:
            return
        self._font_pt = pt
        try:
            self._font.configure(size=pt)
            self._font_bold.configure(size=pt)
            self._update_metrics()
            self._visible_rows = self._term_size()[1]
            if hasattr(self, "canvas"):
                self._schedule_render()
        except Exception:  # noqa: BLE001
            pass

    def _on_auth_changed(self, _event=None):
        self._toggle_auth_fields()

    def _toggle_auth_fields(self):
        """认证方式在「主机管理」中维护；私钥认证未填路径时自动带出检测到的第一把私钥。"""
        auth = AUTH_IDS.get(str(self.auth_var.get() or "密码"), "password")
        try:
            if auth == "key" and not self.key_var.get().strip():
                keys = ssh.discover_private_keys()
                if keys:
                    self.key_var.set(keys[0]["path"])
        except Exception:  # noqa: BLE001
            pass

    def _update_log_hint(self, text: str | None = None, color: str | None = None):
        """兼容旧接口：记录日志提示文本；界面统一在状态栏显示日志路径。"""
        self._log_hint_text = str(text or self._log_hint_default)
        if text and color == C["green_text"]:
            self._set_status(str(text), level="ok")

    def _toggle_log_fields(self):
        """日志选项统一在「主机管理」中维护，主窗口不再有日志输入框。"""

    def _load_choices(self):
        try:
            info = ssh.status_info()
            self._saved_list = list(info.get("saved") or [])
            self._config_hosts = list(info.get("config_hosts") or [])
            self._host_groups = [str(g) for g in (info.get("host_groups") or []) if str(g).strip()]
            self._ssh_available = bool(info.get("available"))
            self._ssh_version = str(info.get("ssh_version") or "")
            settings = info.get("settings")
            if isinstance(settings, dict):
                self._settings = dict(self._settings, **settings)
                self._apply_font_size(self._settings.get("font_size"))
        except Exception:  # noqa: BLE001
            self._saved_list, self._config_hosts, self._host_groups = [], [], []
            self._ssh_available, self._ssh_version = False, ""
        choices: list[dict] = []
        for item in self._saved_list:
            choices.append({"kind": "saved", **item})
        for item in self._config_hosts:
            choices.append({"kind": "config", **item})
        self._conn_choices = choices
        self._refresh_host_tree()
        if not getattr(self, "_ssh_available", True) and not self.session:
            self._set_status("未检测到 OpenSSH 客户端（ssh.exe），请确认系统已安装 OpenSSH 客户端", False, level="error")

    @staticmethod
    def _host_target(item: dict) -> str:
        user = str(item.get("user") or "")
        host = str(item.get("host") or item.get("alias") or "")
        try:
            port = int(item.get("port") or 22)
        except (TypeError, ValueError):
            port = 22
        return (user + "@" if user else "") + host + ((":" + str(port)) if port and port != 22 else "")

    def _refresh_host_tree(self):
        """按分组重建左侧主机列表（分组可折叠；保留刷新前的展开/折叠状态）。"""
        tree = getattr(self, "host_tree", None)
        if tree is None:
            return
        prev: dict[str, bool] = {}
        try:
            for iid, node in self._host_nodes.items():
                if str(node.get("kind") or "").startswith("group") and tree.exists(iid):
                    prev[iid] = bool(tree.item(iid, "open"))
            tree.delete(*tree.get_children())
        except Exception:  # noqa: BLE001
            try:
                tree.delete(*tree.get_children())
            except Exception:  # noqa: BLE001
                pass
        self._host_nodes = {}
        groups: list[str] = []
        for g in list(self._host_groups) + [str(c.get("group") or "").strip() for c in self._saved_list]:
            g = str(g or "").strip()
            if g and g not in groups:
                groups.append(g)
        has_ungrouped = any(not str(c.get("group") or "").strip() for c in self._saved_list)

        def group_node(iid, text, kind, name=""):
            tree.insert("", "end", iid=iid, text=text,
                        tags=("group_cfg" if kind == "group_cfg" else "group",), open=True)
            self._host_nodes[iid] = {"kind": kind, "name": name}
            if iid in prev:
                try:
                    tree.item(iid, open=prev[iid])
                except Exception:  # noqa: BLE001
                    pass

        def add_saved(parent, item):
            iid = "saved:" + str(item.get("id") or "")
            target = self._host_target(item)
            title = str(item.get("name") or target)
            connected = self._host_is_connected(self._host_key_of("saved", item))
            text = "%s  ·  %s" % (title, target)
            if connected:
                text += "  ·  已连接"
            tree.insert(parent, "end", iid=iid, text=text, tags=("host_conn" if connected else "host",))
            self._host_nodes[iid] = {"kind": "saved", "item": dict(item)}

        saved_in: dict[str, list] = {}
        for item in self._saved_list:
            saved_in.setdefault(str(item.get("group") or "").strip(), []).append(item)

        if not groups and has_ungrouped:
            for item in self._saved_list:
                add_saved("", item)
        else:
            for g in groups:
                hosts = saved_in.get(g, [])
                gid = "grp:" + g
                group_node(gid, "%s  (%d)" % (g, len(hosts)), "group", g)
                for item in hosts:
                    add_saved(gid, item)
            if has_ungrouped:
                hosts = saved_in.get("", [])
                gid = "grp:\x01none"
                group_node(gid, "未分组  (%d)" % len(hosts), "group_none", "")
                for item in hosts:
                    add_saved(gid, item)
        if self._config_hosts:
            cid = "grp:\x01config"
            group_node(cid, "~/.ssh/config（本机）  (%d)" % len(self._config_hosts), "group_cfg")
            for idx, item in enumerate(self._config_hosts):
                iid = "config:%d" % idx
                label = str(item.get("label") or item.get("alias") or item.get("host") or "")
                sub = str(item.get("subtitle") or self._host_target(item) or "")
                connected = self._host_is_connected(self._host_key_of("config", item))
                text = "%s  ·  %s" % (label, sub)
                if connected:
                    text += "  ·  已连接"
                tree.insert(cid, "end", iid=iid, text=text, tags=("host_conn" if connected else "host",))
                self._host_nodes[iid] = {"kind": "config", "item": dict(item)}
        self._host_tree_built = True

    def _host_is_connected(self, key: str) -> bool:
        """左侧主机是否处于已连接状态（仅存活会话返回 True；未连接不显示任何状态）。"""
        if not key:
            return False
        hs = self._host_states.get(key)
        if hs is None:
            return False
        if key == self._active_key and self.session is not None:
            return bool(getattr(self.session, "alive", False))
        sess = hs.get("session")
        return bool(hs.get("alive")) and sess is not None and bool(getattr(sess, "alive", False))

    def _fill_from_item(self, item: dict):
        """把已保存连接 / ~/.ssh/config 主机 / 主机管理记录填入当前连接参数（左侧列表点击或主机管理连接）。"""
        kind = str(item.get("kind") or "saved")
        self.host_var.set(str(item.get("host") or item.get("alias") or ""))
        self.port_var.set(str(item.get("port") or 22))
        self.user_var.set(str(item.get("user") or ""))
        auth = str(item.get("auth") or "")
        if not auth and kind == "config":
            key = str(item.get("identity_file") or "")
            auth = "key" if key and __import__("pathlib").Path(key).is_file() else "agent"
        if auth not in ("password", "key", "agent"):
            auth = "password"
        self.auth_var.set(AUTH_TO_LABEL.get(auth, "密码"))
        self._toggle_auth_fields()
        self.key_var.set(str(item.get("key_path") or item.get("identity_file") or "") if auth == "key" else "")
        if kind == "saved":
            self.trust_var.set(bool(item.get("trust_new", True)))
            self.save_log_var.set(bool(item.get("save_log", False)))
            saved_dir = str(item.get("log_dir") or "").strip()
            self.log_dir_var.set(saved_dir or str(ssh.default_log_dir()))
        elif kind == "config":
            self.trust_var.set(bool(self._settings.get("trust_new", True)))
            self.save_log_var.set(bool(self._settings.get("default_save_log", False)))
            self.log_dir_var.set(str(self._settings.get("default_log_dir") or "").strip() or str(ssh.default_log_dir()))
        # v3.0.50：已保存密码的主机回填密码（点击主机直接连接，不再弹窗询问）；未保存密码时保持为空
        self.password_var.set(str(item.get("password") or "") if auth == "password" else "")
        self._initial_name = str(item.get("name") or item.get("label") or item.get("alias") or "")

    def _current_auth(self) -> str:
        return AUTH_IDS.get(str(self.auth_var.get() or "密码"), "password")

    def _prompt_password(self, name: str, target: str):
        """弹窗询问本次连接密码（不保存；留空可在终端中手动输入）；取消返回 None。"""
        dlg = SshPasswordDialog(self, name, target)
        try:
            self.win.wait_window(dlg.win)
        except Exception:  # noqa: BLE001
            pass
        return dlg.result

    # ---------- v3.0.55：每主机独立 SSH 会话 / AI 结果状态 ----------
    _AI_STATE_ATTRS = (
        "_ai_cancel", "_ai_running", "_ai_shown", "_ai_steps", "_ai_task_text", "_ai_answer", "_ai_error",
        "_ai_cancelled", "_ai_duration_ms", "_ai_finished_at", "_ai_host", "_ai_has_result", "_ai_started",
        "_ai_reason_text", "_ai_reason_widgets", "_ai_answer_widgets", "_ai_step_widgets",
        "_ai_running_widgets", "_ai_events", "_ai_done_finalized",
    )

    @staticmethod
    def _target_text_of(fields: dict) -> str:
        f = fields if isinstance(fields, dict) else {}
        user = str(f.get("user") or "").strip()
        host = str(f.get("host") or "").strip()
        port = str(f.get("port") or "22").strip()
        return (user + "@" if user else "") + host + ((":" + port) if port and port != "22" else "")

    @staticmethod
    def _host_key_of(kind: str, item: dict) -> str:
        it = item if isinstance(item, dict) else {}
        if str(kind or "") == "config":
            return "config:%s:%s:%s" % (
                str(it.get("alias") or it.get("label") or it.get("host") or ""),
                str(it.get("user") or ""), str(it.get("port") or 22))
        return "saved:" + str(it.get("id") or "%s:%s:%s" % (
            str(it.get("host") or ""), str(it.get("port") or 22), str(it.get("user") or "")))

    def _fields_from_vars(self) -> dict:
        payload = self._current_payload()
        payload["name"] = str(self._initial_name or "")
        return payload

    def _apply_fields_to_vars(self, fields: dict):
        f = fields if isinstance(fields, dict) else {}
        self.host_var.set(str(f.get("host") or ""))
        self.port_var.set(str(f.get("port") or 22))
        self.user_var.set(str(f.get("user") or ""))
        auth = str(f.get("auth") or "password")
        if auth not in ("password", "key", "agent"):
            auth = "password"
        self.auth_var.set(AUTH_TO_LABEL.get(auth, "密码"))
        self.key_var.set(str(f.get("key_path") or "") if auth == "key" else "")
        self.password_var.set(str(f.get("password") or "") if auth == "password" else "")
        self.trust_var.set(bool(f.get("trust_new", self._settings.get("trust_new", True))))
        self.save_log_var.set(bool(f.get("save_log", self._settings.get("default_save_log", False))))
        log_dir = str(f.get("log_dir") or "").strip()
        self.log_dir_var.set(log_dir or str(ssh.default_log_dir()))
        self._initial_name = str(f.get("name") or "")

    def _ai_default_state(self, frame, status_var) -> dict:
        return {
            "_ai_cancel": None, "_ai_running": False, "_ai_shown": 0, "_ai_steps": [],
            "_ai_task_text": "", "_ai_answer": "", "_ai_error": "", "_ai_cancelled": False,
            "_ai_duration_ms": 0, "_ai_finished_at": "", "_ai_host": "", "_ai_has_result": False,
            "_ai_started": 0.0, "_ai_reason_text": "", "_ai_reason_widgets": None,
            "_ai_answer_widgets": None, "_ai_step_widgets": [], "_ai_running_widgets": {},
            "_ai_events": queue.Queue(), "_ai_done_finalized": False,
            "_ai_log_body": frame, "_ai_status_var": status_var, "panel_shown": False,
        }

    def _new_host_state(self, key: str, kind: str, item: dict, label: str) -> dict:
        frame = tk.Frame(self._ai_root_body, bg=C["ai_bg"])
        status_var = tk.StringVar(master=self.root, value="")
        return {
            "key": key, "kind": "config" if kind == "config" else "saved", "item": dict(item or {}),
            "label": str(label or ""), "fields": {}, "session": None, "token": 0,
            "cursor": 0, "screen": None, "history": [], "log_path": "", "alive": False, "end_status": "",
            "ai": self._ai_default_state(frame, status_var),
            "input_lock": threading.Lock(), "input_queue": [], "input_running": False,
        }

    def _sync_ai_state_to_host(self, key=None):
        k = key or self._ai_ctx_key
        hs = self._host_states.get(k) if k else None
        if not hs:
            return
        st = hs["ai"]
        for attr in self._AI_STATE_ATTRS:
            st[attr] = getattr(self, attr)
        st["_ai_log_body"] = self.ai_log_body
        st["_ai_status_var"] = self.ai_status_var
        st["panel_shown"] = bool(getattr(self, "_ai_panel_shown", False))

    def _restore_ai_state_from_host(self, key, bind_label: bool = True):
        hs = self._host_states.get(key)
        if not hs:
            return
        st = hs["ai"]
        for attr in self._AI_STATE_ATTRS:
            setattr(self, attr, st.get(attr))
        self.ai_log_body = st.get("_ai_log_body") or self._ai_root_body
        self._ai_events = st.get("_ai_events") or queue.Queue()
        st["_ai_events"] = self._ai_events
        self.ai_status_var = st.get("_ai_status_var") or tk.StringVar(master=self.root, value="")
        st["_ai_status_var"] = self.ai_status_var
        if bind_label:
            try:
                self.ai_status_lbl.configure(textvariable=self.ai_status_var)
            except Exception:  # noqa: BLE001
                pass
        self._ai_panel_shown = bool(st.get("panel_shown"))
        self._ai_ctx_key = key

    def _clear_active_ai_attrs(self):
        st = self._ai_default_state(self._ai_root_body, self.ai_status_var)
        for attr in self._AI_STATE_ATTRS:
            setattr(self, attr, st.get(attr))
        self._ai_panel_shown = False
        self._ai_ctx_key = None
        self.ai_log_body = self._ai_root_body

    def _hide_ai_panel(self):
        self._ai_panel_shown = False
        try:
            self.ai_panel.pack_forget()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.ai_splitter.pack_forget()
        except Exception:  # noqa: BLE001
            pass

    def _activate_host(self, key: str):
        hs = self._host_states.get(key)
        if hs is None:
            return
        old = self._active_key
        if old == key:
            self._set_connected_ui(bool(self.session is not None and getattr(self.session, "alive", False)))
            self._ai_sync_buttons()
            return
        if old and old in self._host_states:
            old_hs = self._host_states[old]
            old_hs["session"] = self.session
            old_hs["alive"] = bool(self.session is not None and getattr(self.session, "alive", False))
            old_hs["cursor"] = int(self._cursor or 0)
            old_hs["screen"] = self._screen
            old_hs["history"] = self._history
            old_hs["log_path"] = self._log_path
            self._sync_ai_state_to_host(old)
            try:
                old_hs["ai"].get("_ai_log_body").pack_forget()
            except Exception:  # noqa: BLE001
                pass
        self._active_key = key
        self.session = hs.get("session")
        self._cursor = int(hs.get("cursor") or 0)
        self._screen = hs.get("screen")
        self._history = hs.get("history") if isinstance(hs.get("history"), list) else []
        hs["history"] = self._history
        self._log_path = str(hs.get("log_path") or "")
        self._apply_fields_to_vars(hs.get("fields") or {})
        self._restore_ai_state_from_host(key)
        try:
            self.ai_log_body.pack(fill="both", expand=True)
        except Exception:  # noqa: BLE001
            pass
        if self._ai_panel_shown:
            self._ai_show_panel()
        else:
            self._hide_ai_panel()
        live = bool(self.session is not None and getattr(self.session, "alive", False))
        if live:
            self._set_status("已恢复 SSH 会话 %s%s" % (
                self._target_text(), (" · 正在记录日志：" + self._log_path) if self._log_path else ""), level="ok")
        else:
            end_text = str(hs.get("end_status") or "")
            self._set_status(end_text or "未连接", level=("warn" if end_text else ""))
        self._set_connected_ui(live)
        self._ai_sync_buttons()
        self._schedule_render()

    def _ensure_active_host(self):
        hs = self._host_states.get(self._active_key) if self._active_key else None
        if hs is not None:
            return hs
        fields = self._fields_from_vars()
        kind = "saved" if self._saved_id_for_current() else "config"
        item = {"id": self._saved_id_for_current(), "host": fields.get("host"), "port": fields.get("port"),
                "user": fields.get("user")} if kind == "saved" else {
                "host": fields.get("host"), "port": fields.get("port"), "user": fields.get("user")}
        key = self._host_key_of(kind, item)
        hs = self._new_host_state(key, kind, item, self._initial_name or self._target_text() or "SSH")
        hs["fields"] = fields
        self._host_states[key] = hs
        self._activate_host(key)
        return hs

    def _drop_host_state(self, key: str):
        hs = self._host_states.pop(key, None)
        if not hs:
            return
        try:
            cancel = hs["ai"].get("_ai_cancel")
            if cancel is not None:
                cancel.set()
        except Exception:  # noqa: BLE001
            pass
        sess = hs.get("session")
        if sess is not None:
            hs["session"] = None
            hs["alive"] = False
            try:
                threading.Thread(target=sess.close, name="tk-ssh-close", daemon=True).start()
            except Exception:  # noqa: BLE001
                pass
        try:
            frame = hs["ai"].get("_ai_log_body")
            if frame is not None and frame is not self._ai_root_body:
                frame.destroy()
        except Exception:  # noqa: BLE001
            pass
        if self._active_key == key:
            self._active_key = ""
            self._view_token += 1
            self.session = None
            self._screen = None
            self._history = []
            self._cursor = 0
            self._log_path = ""
            self._clear_active_ai_attrs()
            self._hide_ai_panel()
            self.ai_status_var.set("")
            self._set_connected_ui(False)
            self._ai_sync_buttons()
            self._set_status("未连接", level="")
            self._schedule_render()

    def _connect_host_item(self, node):
        """点击左侧主机 / 右键「连接」：已有存活会话只切换视图不重连；未连接时才询问密码并建立连接。"""
        if not isinstance(node, dict) or not isinstance(node.get("item"), dict):
            return
        kind = "config" if str(node.get("kind") or "") == "config" else "saved"
        item = dict(node["item"])
        label = str(item.get("name") or item.get("label") or item.get("alias") or item.get("host") or "")
        key = self._host_key_of(kind, item)
        hs = self._host_states.get(key)
        if hs is not None and hs.get("session") is not None and getattr(hs["session"], "alive", False):
            if self._active_key != key:
                self._activate_host(key)
            return
        if hs is None:
            hs = self._new_host_state(key, kind, item, label)
            self._host_states[key] = hs
            self._fill_from_item(dict(item, kind=kind))
            hs["label"] = label
            hs["fields"] = self._fields_from_vars()
            self._activate_host(key)
        else:
            if self._active_key != key:
                self._activate_host(key)
            # 未连接主机按最新主机记录刷新连接参数（已保存密码自动回填）
            self._fill_from_item(dict(item, kind=kind))
            hs["label"] = label
            hs["fields"] = self._fields_from_vars()
        if self._current_auth() == "password" and not str(self.password_var.get() or ""):
            pw = self._prompt_password(label, self._target_text())
            if pw is None:
                self._set_status("已取消连接「%s」" % label, level="warn")
                return
            self.password_var.set(str(pw))
        hs["fields"] = self._fields_from_vars()
        self._start_connect(label)

    def _start_connect(self, label: str = ""):
        self._initial_name = str(label or "")
        self._set_status("正在连接「%s」…" % (label or self._target_text()), level="warn")
        self.connect()

    def _connect_saved_item(self, item: dict):
        """主机管理中点击「连接」：填入连接参数并直接连接（需要密码时弹窗询问）。"""
        self._connect_host_item({"kind": "saved", "item": dict(item)})

    def _open_host_manager(self, new_host: bool = False, preset_group: str = "", select_id: str = ""):
        win = getattr(self, "_hosts_win", None)
        if win is not None and not new_host and not select_id:
            try:
                if win.win.winfo_exists():
                    win.refresh()
                    win.win.lift()
                    win.win.focus_force()
                    return
            except Exception:  # noqa: BLE001
                pass
        if win is not None:
            try:
                win.close()
            except Exception:  # noqa: BLE001
                pass
        self._hosts_win = SshHostManagerWindow(self, new_host=new_host, preset_group=preset_group, select_id=select_id)

    def _current_payload(self) -> dict:
        auth = self._current_auth()
        port_raw = str(self.port_var.get() or "22").strip()
        return {
            "host": str(self.host_var.get() or "").strip(),
            "port": port_raw,
            "user": str(self.user_var.get() or "").strip(),
            "auth": auth,
            "key_path": str(self.key_var.get() or "").strip() if auth == "key" else "",
            "password": str(self.password_var.get() or "") if auth == "password" else "",
            "trust_new": bool(self.trust_var.get()),
            "proxy_jump": "",
            "save_log": bool(self.save_log_var.get()),
            "log_dir": str(self.log_dir_var.get() or "").strip(),
        }

    def _saved_id_for_current(self) -> str:
        payload = self._current_payload()
        port = ssh._clamp_port(payload.get("port"))
        for item in self._saved_list:
            if (str(item.get("host") or "") == payload["host"] and int(item.get("port") or 22) == port
                    and str(item.get("user") or "") == payload["user"]):
                return str(item.get("id") or "")
        return ""

    def _saved_password_for_current(self) -> str:
        """v3.0.50：按当前连接参数查找已保存主机的密码（用于重连时免弹窗）。"""
        payload = self._current_payload()
        port = ssh._clamp_port(payload.get("port"))
        for item in self._saved_list:
            if (str(item.get("host") or "") == payload["host"] and int(item.get("port") or 22) == port
                    and str(item.get("user") or "") == payload["user"]
                    and str(item.get("auth") or "password") == "password"):
                return str(item.get("password") or "")
        return ""

    # ---------- 左侧主机列表：圆角右键菜单 / 分组操作 / 删除主机 ----------
    def _host_menu_items(self, iid):
        node = self._host_nodes.get(iid) if iid else None
        items = []
        if node is None:
            items.append({"label": "添加主机", "icon": "add",
                          "command": lambda: self._open_host_manager(new_host=True)})
            items.append({"label": "新建分组", "icon": "folder-plus",
                          "command": lambda: self._host_group_action("create")})
        elif node["kind"] == "group":
            gname = str(node.get("name") or "")
            items.append({"label": "在此分组添加主机", "icon": "folder-plus",
                          "command": lambda g=gname: self._open_host_manager(new_host=True, preset_group=g)})
            items.append({"label": "重命名分组", "icon": "rename",
                          "command": lambda g=gname: self._host_group_action("rename", old=g)})
            items.append("sep")
            items.append({"label": "删除分组", "icon": "delete", "danger": True,
                          "command": lambda g=gname: self._host_group_action("delete", old=g)})
        elif node["kind"] == "group_none":
            items.append({"label": "添加主机", "icon": "add",
                          "command": lambda: self._open_host_manager(new_host=True)})
            items.append({"label": "新建分组", "icon": "folder-plus",
                          "command": lambda: self._host_group_action("create")})
        elif node["kind"] == "group_cfg":
            items.append({"label": "添加主机", "icon": "add",
                          "command": lambda: self._open_host_manager(new_host=True)})
        elif node["kind"] == "saved":
            item = node.get("item") or {}
            cid = str(item.get("id") or "")
            items.append({"label": "连接", "icon": "connect",
                          "command": lambda n=node: self._connect_host_item(n)})
            items.append({"label": "编辑主机", "icon": "edit",
                          "command": lambda c=cid: self._open_host_manager(select_id=c)})
            items.append("sep")
            items.append({"label": "删除主机", "icon": "delete", "danger": True,
                          "command": lambda c=cid: self._delete_host_by_id(c)})
        else:
            items.append({"label": "连接", "icon": "connect",
                          "command": lambda n=node: self._connect_host_item(n)})
        return items

    def _host_menu_for(self, iid):
        """兼容旧接口：按主机菜单项生成 tk.Menu（实际右键弹出使用圆角菜单）。"""
        menu = tk.Menu(self.win, tearoff=0)
        for it in self._host_menu_items(iid):
            if it == "sep":
                menu.add_separator()
            else:
                menu.add_command(label=it["label"], command=it.get("command"))
        return menu

    def _host_menu_labels(self, iid) -> list[str]:
        return [str(it["label"]) for it in self._host_menu_items(iid) if isinstance(it, dict)]

    def _popup_host_menu(self, iid, x_root, y_root):
        items = self._host_menu_items(iid)
        menu = popup_rounded_menu(self.win, int(x_root), int(y_root), items, width=216,
                                  on_close=lambda: setattr(self, "_menu_popup", None))
        self._menu_popup = menu
        return menu

    def _on_host_click(self, event):
        tree = self.host_tree
        try:
            iid = tree.identify_row(event.y)
        except Exception:  # noqa: BLE001
            iid = ""
        node = self._host_nodes.get(iid) if iid else None
        if node is None:
            return "break"
        if str(node.get("kind") or "").startswith("group"):
            try:
                region = tree.identify_region(event.x, event.y)
            except Exception:  # noqa: BLE001
                region = ""
            if region == "indicator":
                return None
            try:
                opened = bool(tree.item(iid, "open"))
                tree.item(iid, open=not opened)
            except Exception:  # noqa: BLE001
                pass
            return "break"
        try:
            tree.selection_set(iid)
            tree.focus(iid)
        except Exception:  # noqa: BLE001
            pass
        self._connect_host_item(node)
        return "break"

    def _on_host_menu(self, event):
        tree = self.host_tree
        try:
            iid = tree.identify_row(event.y)
        except Exception:  # noqa: BLE001
            iid = ""
        if iid:
            try:
                tree.selection_set(iid)
                tree.focus(iid)
            except Exception:  # noqa: BLE001
                pass
        self._popup_host_menu(iid, event.x_root, event.y_root)
        return "break"

    def _host_group_action(self, action: str, old: str = ""):
        new = ""
        if action == "create":
            entered = _ask_text(self.win, "新建 SSH 主机分组", "分组名称（将在左侧主机列表中归类显示）：", "")
            if entered is None or not str(entered).strip():
                return
            new = str(entered).strip()
        elif action == "rename":
            entered = _ask_text(self.win, "重命名 SSH 主机分组", "输入新的分组名称（组内已保存主机会同步更新分组）：", old)
            if entered is None or not str(entered).strip():
                return
            new = str(entered).strip()
        elif action == "delete":
            if not _ask_confirm(self.win, "删除 SSH 主机分组",
                                "确定删除分组「%s」？\n组内已保存的主机会保留并改为未分组，不会删除主机记录。" % old):
                return
        try:
            if action == "create":
                ssh.create_host_group(new)
            elif action == "rename":
                ssh.rename_host_group(old, new)
            else:
                ssh.delete_host_group(old)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.win, "分组操作失败：%s" % exc, 3200)
            self._set_status("分组操作失败：%s" % exc, level="error")
            return
        self._load_choices()
        msg = (("已新建分组「%s」" % new) if action == "create" else
               (("已将分组重命名为「%s」" % new) if action == "rename" else ("已删除分组「%s」" % old)))
        self._set_status(msg, level="ok")
        show_toast(self.win, msg, 2400)

    def _delete_host_by_id(self, cid: str):
        if not cid:
            return
        item = next((c for c in self._saved_list if str(c.get("id") or "") == cid), None)
        name = str((item or {}).get("name") or (item or {}).get("host") or cid)
        if not _ask_confirm(self.win, "删除主机", "确定删除预设主机「%s」？\n不会删除远程主机上的任何数据或文件。" % name):
            return
        try:
            ssh.delete_connection(cid)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.win, "删除主机失败：%s" % exc, 3200)
            self._set_status("删除主机失败：%s" % exc, level="error")
            return
        self._drop_host_state("saved:" + cid)
        self._load_choices()
        self._set_status("已删除主机「%s」" % name, level="ok")
        show_toast(self.win, "已删除主机「%s」" % name, 2400)

    # ============================================================ 会话控制
    def _set_status(self, text: str, ok: bool | None = None, *, level: str = ""):
        self._last_status = text
        try:
            self.status_var.set(text)
            if level == "error":
                self.status_dot.configure(fg=C["red"])
                self.status_lbl.configure(fg=C["red_text"])
            elif level == "ok":
                self.status_dot.configure(fg=C["green"])
                self.status_lbl.configure(fg=C["green_text"])
            elif level == "warn":
                self.status_dot.configure(fg=C["amber"])
                self.status_lbl.configure(fg=C["amber_text"])
            else:
                self.status_dot.configure(fg=C["faint"] if ok is False else C["green"])
                self.status_lbl.configure(fg=C["muted"])
        except Exception:  # noqa: BLE001
            pass

    def _set_connected_ui(self, connected: bool):
        try:
            self._refresh_host_tree()
        except Exception:  # noqa: BLE001
            pass
        try:
            if hasattr(self, "ai_run_btn"):
                self._ai_sync_buttons()
        except Exception:  # noqa: BLE001
            pass

    def _ai_sync_buttons(self):
        try:
            hs = self._host_states.get(self._active_key) if self._active_key else None
            st = hs["ai"] if hs is not None else None
            running = bool(st.get("_ai_running")) if st is not None else bool(self._ai_running)
            has_result = bool(st.get("_ai_has_result")) if st is not None else bool(self._ai_has_result)
            live = bool(self.session is not None and getattr(self.session, "alive", False))
            if hasattr(self, "ai_run_btn"):
                self.ai_run_btn.set_disabled((not live) or running)
            if hasattr(self, "ai_stop_btn"):
                self.ai_stop_btn.set_disabled(not running)
            if getattr(self, "ai_export_btn", None) is not None:
                self.ai_export_btn.set_disabled(running or not has_result)
        except Exception:  # noqa: BLE001
            pass

    def connect(self):
        if self.session is not None and self.session.alive:
            return
        hs = self._ensure_active_host()
        key = self._active_key
        payload = self._current_payload()
        if not payload["host"]:
            show_toast(self.win, "请先在左侧主机列表点击主机，或右键 /「主机管理」添加主机", 3200)
            self._set_status("请先在左侧主机列表点击主机，或右键 /「主机管理」添加主机", level="warn")
            return
        if not getattr(self, "_ssh_available", True):
            self._load_choices()
            if not self._ssh_available:
                self._set_status("未检测到 OpenSSH 客户端（ssh.exe），无法连接", level="error")
                return
        # 仅清理当前主机可能残留的旧会话，不影响其他主机仍存活的 SSH 会话
        self._close_session(silent=True)
        self._log_path = ""
        try:
            cols, rows = self._term_size()
        except Exception:  # noqa: BLE001
            cols, rows = 100, 30
        params = dict(payload)
        params["cols"] = cols
        params["rows"] = rows
        params["name"] = self._initial_name or ""
        cid = self._saved_id_for_current()
        if cid:
            params["connection_id"] = cid
        fields_snapshot = self._fields_from_vars()
        try:
            sess = ssh.open_session(params)
        except Exception as exc:  # noqa: BLE001
            self.password_var.set("")
            fields_snapshot["password"] = ""
            hs["fields"] = fields_snapshot
            hs["end_status"] = f"连接失败：{exc}"
            self._set_status(f"连接失败：{exc}", level="error")
            show_toast(self.win, f"连接失败：{exc}", 3800)
            self._ai_sync_buttons()
            return
        self.password_var.set("")
        fields_snapshot["password"] = ""
        hs["fields"] = fields_snapshot
        self.session = sess
        self._cursor = 0
        self._screen = None
        self._history = []
        self._follow = True
        log_path = str(sess.info().get("log_path") or "")
        self._log_path = log_path
        if log_path:
            self._log_hint_text = f"正在记录日志：{log_path}"
            show_toast(self.win, f"终端日志将保存到：{log_path}", 3200)
        host = str(payload.get("host") or "")
        user = str(payload.get("user") or "")
        target = (user + "@" if user else "") + host + (":" + str(payload.get("port") or 22) if str(payload.get("port") or "22") != "22" else "")
        self._view_token += 1
        token = self._view_token
        hs["session"] = sess
        hs["alive"] = bool(getattr(sess, "alive", False))
        hs["token"] = token
        hs["cursor"] = 0
        hs["screen"] = None
        hs["history"] = self._history
        hs["log_path"] = log_path
        hs["end_status"] = ""
        self._set_status(f"正在连接 {target}…", level="warn")
        self._set_connected_ui(True)
        self._render_terminal()
        threading.Thread(target=self._read_loop, args=(sess, token, key), name="tk-ssh-read", daemon=True).start()
        try:
            self.canvas.focus_set()
        except Exception:  # noqa: BLE001
            pass

    def _read_loop(self, sess, token, host_key=None):
        key = host_key or self._active_key
        cursor = 0
        while True:
            try:
                data = sess.read(cursor=cursor, wait=0.9)
            except Exception as exc:  # noqa: BLE001
                data = {"ok": False, "error": str(exc), "closed": True}
            hs = self._host_states.get(key)
            if self.closed or hs is None or token != hs.get("token") or sess is not hs.get("session"):
                return
            if not data.get("ok"):
                self.controller._post(lambda msg=str(data.get("error") or "SSH 会话已关闭"), t=token, k=key:
                                      self._on_session_end(msg, t, k))
                return
            cursor = int(data.get("cursor") or cursor)
            self.controller._post(lambda d=data, s=sess, t=token, k=key: self._apply_data(s, t, d, k))
            status = str(data.get("status") or "")
            if status != "running" and not data.get("alive"):
                return

    def _apply_data(self, sess, token, data: dict, host_key=None):
        if self.closed:
            return
        key = host_key or self._active_key
        hs = self._host_states.get(key)
        if hs is not None:
            if token != hs.get("token") or sess is not hs.get("session"):
                return
        elif token != self._view_token or sess is not self.session:
            return
        history = hs.get("history") if (hs is not None and isinstance(hs.get("history"), list)) else self._history
        screen = hs.get("screen") if hs is not None else self._screen
        if data.get("reset") and isinstance(data.get("screen"), dict):
            scr = data["screen"]
            history = list(scr.get("history") or [])
            scr = dict(scr)
            scr.pop("history", None)
            scrub = dict(scr)
            scrub.pop("history_total", None)
            screen = scrub
        else:
            if data.get("scroll"):
                history = list(history) + list(data.get("scroll") or [])
                if len(history) > 600:
                    history = history[-600:]
            if isinstance(data.get("screen"), dict):
                screen = data["screen"]
        status = str(data.get("status") or "")
        code = data.get("exit_code")
        err = str(data.get("error") or "")
        log_path = str((hs.get("log_path") if hs is not None else self._log_path) or "")
        if data.get("log_path"):
            log_path = str(data.get("log_path") or "")
        is_active = (key == self._active_key)
        alive_before = bool(hs.get("alive")) if hs is not None else False
        target = self._target_text() if is_active else self._target_text_of((hs or {}).get("fields") or {})
        log_suffix = (f" · 正在记录日志：{log_path}" if log_path else "")
        saved_suffix = (f" · 日志已保存：{log_path}" if log_path else "")
        end_text = ""
        if status == "running":
            alive_now = bool(data.get("alive"))
            if hs is not None:
                hs["alive"] = alive_now
                hs["end_status"] = ""
                hs["log_path"] = log_path
            if alive_now and is_active:
                self._set_status(f"已连接 {target}{log_suffix}", level="ok")
        elif status == "exited":
            suffix = f"（退出码 {code}）" if code is not None else ""
            end_text = f"连接已断开 {target}{suffix}" + (f" · {err}" if err else "") + saved_suffix
            if hs is not None:
                hs["alive"] = False
                hs["end_status"] = end_text
                hs["log_path"] = log_path
            if is_active:
                self._set_status(end_text, level="warn")
                self._set_connected_ui(False)
                self._set_btn_disconnect(True)
        elif status == "closed":
            end_text = "SSH 会话已关闭" + (f" · {err}" if err else "") + saved_suffix
            if hs is not None:
                hs["alive"] = False
                hs["end_status"] = end_text
                hs["log_path"] = log_path
            if is_active:
                self._set_status(end_text, level="")
                self._set_connected_ui(False)
                self._set_btn_disconnect(True)
        else:
            if err and is_active:
                self._set_status(err, level="error")
            if not data.get("alive"):
                if hs is not None:
                    hs["alive"] = False
                if is_active:
                    self._set_connected_ui(False)
        if hs is not None:
            cursor = int(data.get("cursor") or hs.get("cursor") or 0)
            hs["cursor"] = cursor
            hs["screen"] = screen
            hs["history"] = history
            hs["log_path"] = log_path
            if bool(hs.get("alive")) != alive_before:
                try:
                    self._refresh_host_tree()
                except Exception:  # noqa: BLE001
                    pass
        if is_active:
            self._screen = screen
            self._history = history
            self._cursor = int(data.get("cursor") or self._cursor or 0)
            if hs is not None:
                self._log_path = hs.get("log_path") or ""
            else:
                self._log_path = log_path
            self._schedule_render()

    def _set_btn_disconnect(self, disabled: bool):
        """v3.0.50：工具栏已移除「断开」按钮，保留兼容空实现（连接状态由状态栏与 AI执行按钮体现）。"""
        return

    def _on_session_end(self, msg: str, token: int, host_key=None):
        key = host_key or self._active_key
        hs = self._host_states.get(key)
        if self.closed:
            return
        if hs is not None:
            if token != hs.get("token") or hs.get("session") is None:
                return
        elif token != self._view_token:
            return
        log_path = str((hs.get("log_path") if hs is not None else self._log_path) or "")
        saved = (f" · 日志已保存：{log_path}" if log_path else "")
        end_text = (msg or "SSH 会话已关闭") + saved
        if hs is not None:
            hs["alive"] = False
            hs["end_status"] = end_text
        if key == self._active_key:
            self._set_status(end_text, level="warn")
            self._set_connected_ui(False)
            self._set_btn_disconnect(True)
        else:
            try:
                self._refresh_host_tree()
            except Exception:  # noqa: BLE001
                pass

    def _target_text(self) -> str:
        user = str(self.user_var.get() or "").strip()
        host = str(self.host_var.get() or "").strip()
        port = str(self.port_var.get() or "22").strip()
        return (user + "@" if user else "") + host + ((":" + port) if port and port != "22" else "")

    def _close_session(self, silent: bool = False):
        self._view_token += 1
        key = self._active_key
        hs = self._host_states.get(key) if key else None
        sess = self.session
        self.session = None
        if hs is not None:
            hs["token"] = self._view_token
            hs["session"] = None
            hs["alive"] = False
            hs["end_status"] = ""
        try:
            if self._ai_cancel is not None:
                self._ai_cancel.set()
        except Exception:  # noqa: BLE001
            pass
        self._set_btn_disconnect(True)
        saved_log = self._log_path
        if sess is not None:
            try:
                threading.Thread(target=sess.close, name="tk-ssh-close", daemon=True).start()
            except Exception:  # noqa: BLE001
                pass
            if self._log_path:
                self._log_hint_text = f"已保存日志：{self._log_path}"
                self._log_path = ""
        end_text = "已断开 SSH 会话" + (f" · 日志已保存：{saved_log}" if saved_log else "")
        if hs is not None:
            hs["log_path"] = ""
            if not silent:
                hs["end_status"] = end_text
        if not silent:
            self._set_connected_ui(False)
            self._set_status(end_text, level="")

    def _close_all_host_sessions(self):
        """关闭全部主机的 SSH 会话（应用退出 / 页面销毁时调用）。"""
        try:
            self._view_token += 1
        except Exception:  # noqa: BLE001
            pass
        for key, hs in list(self._host_states.items()):
            try:
                cancel = hs["ai"].get("_ai_cancel")
                if cancel is not None:
                    cancel.set()
            except Exception:  # noqa: BLE001
                pass
            sess = hs.get("session")
            hs["session"] = None
            hs["alive"] = False
            hs["token"] = self._view_token
            if sess is not None:
                try:
                    threading.Thread(target=sess.close, name="tk-ssh-close", daemon=True).start()
                except Exception:  # noqa: BLE001
                    pass
        self.session = None

    def disconnect(self):
        if self.session is None:
            return
        self._close_session(silent=False)

    def _reconnect(self):
        if not str(self.host_var.get() or "").strip():
            show_toast(self.win, "请先在左侧主机列表点击主机再重连", 2800)
            return
        if self._current_auth() == "password" and not str(self.password_var.get() or ""):
            saved_pw = self._saved_password_for_current()
            if saved_pw:
                self.password_var.set(saved_pw)
            else:
                pw = self._prompt_password(self._initial_name or self._target_text(), self._target_text())
                if pw is None:
                    self._set_status("已取消重连", level="warn")
                    return
                self.password_var.set(str(pw))
        self._close_session(silent=True)
        self.connect()

    # ============================================================ 输入
    def _queue_input(self, text: str):
        if not text:
            return
        sess = self.session
        if sess is None or not sess.alive:
            self._set_status("SSH 会话未连接，输入未发送", level="warn")
            return
        hs = self._host_states.get(self._active_key)
        if hs is None:
            with self._input_lock:
                self._input_queue.append(text)
                if self._input_running:
                    return
                self._input_running = True
            threading.Thread(target=self._input_loop, args=(sess, None), name="tk-ssh-write", daemon=True).start()
            return
        with hs["input_lock"]:
            hs["input_queue"].append(text)
            if hs["input_running"]:
                return
            hs["input_running"] = True
        threading.Thread(target=self._input_loop, args=(sess, hs), name="tk-ssh-write", daemon=True).start()

    def _input_loop(self, sess, hs=None):
        while True:
            if hs is None:
                with self._input_lock:
                    if not self._input_queue:
                        self._input_running = False
                        return
                    chunks = self._input_queue[:]
                    self._input_queue.clear()
            else:
                with hs["input_lock"]:
                    if not hs["input_queue"]:
                        hs["input_running"] = False
                        return
                    chunks = hs["input_queue"][:]
                    hs["input_queue"].clear()
            try:
                sess.write("".join(chunks))
            except Exception:  # noqa: BLE001
                if hs is None:
                    with self._input_lock:
                        self._input_running = False
                else:
                    with hs["input_lock"]:
                        hs["input_running"] = False
                return

    # ============================================================ AI 助手（v3.0.34：流式 + 卡片式结果区）
    def _ai_show_panel(self):
        hs = self._host_states.get(self._active_key) if self._active_key else None
        if hs is not None:
            hs["ai"]["panel_shown"] = True
        self._ai_panel_shown = True
        try:
            # side="bottom" 按打包顺序从下往上排列：状态栏 -> 输入栏 -> 结果面板 -> 分隔条 -> 终端
            if not self.ai_panel.winfo_ismapped():
                self.ai_panel.pack(side="bottom", fill="x", pady=(0, 0), after=self.ai_bar)
            if not self.ai_splitter.winfo_ismapped():
                self.ai_splitter.pack(side="bottom", fill="x", pady=(6, 0), after=self.ai_panel)
            self._apply_ai_panel_height()
            self._ai_scroll_bottom()
        except Exception:  # noqa: BLE001
            pass

    def _ai_splitter_bounds(self):
        min_h = 90
        max_h = 520
        try:
            right_h = int(self.right_pane.winfo_height() or 0)
            used = 0
            for w in (self.ai_bar, self.ai_status_lbl, getattr(self, "ai_splitter", None)):
                if w is not None and w.winfo_ismapped():
                    used += int(w.winfo_height() or 0)
            if right_h > 1:
                max_h = max(min_h, right_h - used - 140)
        except Exception:  # noqa: BLE001
            pass
        return min_h, max_h

    def _apply_ai_panel_height(self):
        try:
            h = int(getattr(self, "_ai_panel_h", 232) or 232)
            min_h, max_h = self._ai_splitter_bounds()
            h = max(min_h, min(max_h, h))
            self._ai_panel_h = h
            self.ai_scroll_wrap.configure(height=h)
        except Exception:  # noqa: BLE001
            pass

    def _set_ai_panel_height(self, height):
        self._ai_panel_h = int(height or 232)
        self._apply_ai_panel_height()
        return self._ai_panel_h

    def _ai_splitter_start(self, event):
        self._ai_splitter_drag = (int(getattr(event, "y_root", 0) or 0), int(getattr(self, "_ai_panel_h", 232) or 232))

    def _ai_splitter_drag_move(self, event):
        if not self._ai_splitter_drag:
            return "break"
        start_y, start_h = self._ai_splitter_drag
        cur_y = int(getattr(event, "y_root", 0) or 0)
        self._set_ai_panel_height(start_h + (start_y - cur_y))
        return "break"

    def _ai_splitter_end(self, _event):
        self._ai_splitter_drag = None
        return "break"

    def _ai_splitter_reset(self, _event):
        self._ai_splitter_drag = None
        self._set_ai_panel_height(232)
        return "break"

    def _ai_scroll_bottom(self):
        def do():
            if self.closed:
                return
            try:
                self.ai_scroll.update_idletasks()
                self.ai_scroll.canvas.yview_moveto(1.0)
            except Exception:  # noqa: BLE001
                pass

        try:
            self.root.after(20, do)
        except Exception:  # noqa: BLE001
            pass

    def _ai_card(self, bg=C["panel"], border=None, radius=12, pady=(0, 7)):
        card = RoundedBox(self.ai_log_body, bg=bg, border=border or C["border"], radius=radius, inset=5)
        card.pack(fill="x", pady=pady)
        return card, card.body

    def _ai_reset(self):
        try:
            for w in list(self.ai_log_body.winfo_children()):
                w.destroy()
        except Exception:  # noqa: BLE001
            pass
        self._ai_reason_text = ""
        self._ai_reason_widgets = None
        self._ai_answer_widgets = None
        self._ai_step_widgets = []
        self._ai_running_widgets = {}

    def _ai_insert_user(self, text: str):
        """任务气泡（v3.0.55 参考 AI 诊断：右对齐浅绿圆角气泡）。"""
        outer = tk.Frame(self.ai_log_body, bg=C["ai_bg"])
        outer.pack(fill="x", pady=(0, 5))
        bubble = tk.Frame(outer, bg=C["bubble_bg"], highlightbackground=C["bubble_border"], highlightthickness=1)
        bubble.pack(anchor="e", padx=(90, 6))
        lbl = tk.Label(bubble, text=str(text or ""), bg=C["bubble_bg"], fg=C["text"], font=F(9.0, "bold"),
                       anchor="w", justify="left", wraplength=560, padx=10, pady=6)
        lbl.pack(anchor="e")
        outer.bind("<Configure>", lambda e, lb=lbl: lb.configure(wraplength=max(160, int(e.width) - 110)), add="+")
        self._ai_scroll_bottom()
        return outer

    def _ai_insert_assistant_head(self):
        """助手头部（参考 AI 诊断：AI 头像徽标 + Windows AI助手 + 当前模型）。"""
        head = tk.Frame(self.ai_log_body, bg=C["ai_bg"])
        head.pack(fill="x", pady=(2, 3))
        tk.Label(head, text="AI", bg=C["green_bg"], fg=C["green_text"], font=F(8.2, "bold"),
                 padx=6, pady=2).pack(side="left")
        tk.Label(head, text="Windows AI助手", bg=C["ai_bg"], fg=C["text"], font=F(9.2, "bold")).pack(
            side="left", padx=(7, 6))
        try:
            model = str(((getattr(self.controller, "config", {}) or {}).get("llm") or {}).get("model") or "")
        except Exception:  # noqa: BLE001
            model = ""
        if model:
            tk.Label(head, text=model, bg=C["ai_bg"], fg=C["muted"], font=F(8.2)).pack(side="left")
        self._ai_scroll_bottom()
        return head

    def _ai_insert_step(self, index: int, step: dict, running: bool = False):
        """步骤块（v3.0.36 类 Codex 简洁样式：左侧状态细条 + 头部徽标 + 命令/输出浅灰代码块，无整块白卡）。"""
        s = step or {}
        is_running = bool(running) or bool(s.get("running"))
        blocked = bool(s.get("blocked"))
        ok = bool(s.get("ok"))
        ai_bg = C["ai_bg"]
        if is_running:
            rail_color = C["blue_text"]
            status, badge_bg, badge_fg = "执行中", C["blue_bg"], C["blue_text"]
        elif blocked:
            rail_color = C["amber"]
            status, badge_bg, badge_fg = "已拦截", C["amber_bg"], C["amber_text"]
        elif ok:
            rail_color = C["green"]
            status, badge_bg, badge_fg = "成功", C["green_bg"], C["green_text"]
        else:
            rail_color = C["red"]
            status = "失败" + ("·超时" if s.get("timed_out") else "")
            badge_bg, badge_fg = C["red_bg"], C["red_text"]
        wrap = tk.Frame(self.ai_log_body, bg=ai_bg)
        wrap.pack(fill="x", pady=(2, 7))
        rail = tk.Frame(wrap, bg=rail_color, width=2)
        rail.pack(side="left", fill="y", padx=(1, 8))
        inner = tk.Frame(wrap, bg=ai_bg)
        inner.pack(side="left", fill="x", expand=True)
        head = tk.Frame(inner, bg=ai_bg)
        head.pack(fill="x")
        tk.Label(head, text="步骤 %d" % index, bg=C["step_bg"], fg=C["text2"], font=F(8.0, "bold"),
                 padx=6, pady=1).pack(side="left")
        if is_running:
            tk.Label(head, text="◌", bg=ai_bg, fg=C["blue_text"], font=F(8.6, "bold")).pack(side="left", padx=(6, 2))
        tk.Label(head, text=status, bg=badge_bg, fg=badge_fg, font=F(8.0, "bold"),
                 padx=6, pady=1).pack(side="left", padx=(6, 0))
        ms = 0
        try:
            ms = int(float(s.get("duration_ms") or 0))
        except (TypeError, ValueError):
            ms = 0
        if not is_running and ms > 0:
            tk.Label(head, text="%.2fs" % (ms / 1000.0), bg=ai_bg, fg=C["muted"], font=F(8.0)).pack(side="left", padx=(6, 0))
        cmd = str(s.get("command") or s.get("tool") or "")
        cmd_lbl = tk.Label(inner, text="$ " + cmd, bg=C["inline_code_bg"], fg=C["text"], font=FM(8.2),
                           anchor="w", justify="left", padx=8, pady=5, wraplength=600)
        cmd_lbl.pack(fill="x", pady=(5, 0))
        out = str(s.get("output") or s.get("error") or "")
        if not is_running and len(out) > 900:
            out = out[:900] + "…"
        out_bg, out_fg = C["out_bg"], C["text2"]
        if not is_running and not ok and not blocked:
            out_bg, out_fg = C["red_bg"], C["red_text"]
        out_lbl = tk.Label(inner, text=out, bg=out_bg, fg=out_fg, font=FM(8.0),
                           anchor="w", justify="left", padx=8, pady=5, wraplength=600)
        if out:
            out_lbl.pack(fill="x", pady=(4, 0))
        inner.bind("<Configure>", lambda e, c=cmd_lbl, o=out_lbl: (
            c.configure(wraplength=max(160, int(e.width) - 8)),
            o.configure(wraplength=max(160, int(e.width) - 8)),
        ), add="+")
        widget = {"index": index, "card": wrap, "inner": inner, "head": head, "cmd": cmd_lbl,
                  "out": out_lbl, "out_text": out, "bg": ai_bg, "rail": rail}
        self._ai_scroll_bottom()
        return widget

    def _ai_running_step(self, index: int, tool: str, command: str):
        widget = self._ai_insert_step(index, {"tool": tool, "command": command, "running": True, "ok": False}, running=True)
        self._ai_running_widgets[index] = widget
        return widget

    def _ai_running_output(self, index: int, output: str):
        widget = self._ai_running_widgets.get(index)
        if not widget:
            return
        text = str(output or "")
        if len(text) > 1200:
            text = "…" + text[-1200:]
        widget["out_text"] = text
        try:
            lbl = widget["out"]
            lbl.configure(text=text)
            if text and not lbl.winfo_manager():
                lbl.pack(fill="x", pady=(4, 0))
            elif not text and lbl.winfo_manager():
                lbl.pack_forget()
            self._ai_scroll_bottom()
        except Exception:  # noqa: BLE001
            pass

    def _ai_finish_step(self, index: int, step: dict):
        old = self._ai_running_widgets.pop(index, None)
        if old is not None:
            try:
                old["card"].destroy()
            except Exception:  # noqa: BLE001
                pass
        widget = self._ai_insert_step(index, step, running=False)
        self._ai_step_widgets.append(widget)
        self._ai_scroll_bottom()
        return widget

    # ---------- 思考过程卡片（白色圆角卡片 + 脑图标 + 展开/收起） ----------
    def _ai_update_reason_header(self):
        st = self._ai_reason_widgets
        if not st:
            return
        n = len(self._ai_reason_text or "")
        arrow = "（收起）" if st.get("open") else "（展开）"
        try:
            if st.get("done"):
                st["header"].configure(text="🧠 思考过程（%d 字） %s" % (n, arrow), fg=C["muted"])
            else:
                st["header"].configure(text="🧠 深度思考中…（%d 字） %s" % (n, arrow), fg=C["blue_text"])
        except Exception:  # noqa: BLE001
            pass

    def _ai_ensure_reason(self):
        st = self._ai_reason_widgets
        if st is not None:
            return st
        # v3.0.36：思考过程改为可折叠的浅灰文字行（无白色卡片）
        wrap = tk.Frame(self.ai_log_body, bg=C["ai_bg"])
        wrap.pack(fill="x", pady=(0, 6))
        header = tk.Label(wrap, text="🧠 深度思考中…（0 字） （收起）", bg=C["ai_bg"], fg=C["blue_text"],
                          font=F(8.8), anchor="w", cursor="hand2", padx=2, pady=4)
        header.pack(fill="x")
        txt = tk.Text(wrap, height=2, width=1, wrap="word", bd=0, highlightthickness=0, padx=14, pady=0,
                      bg=C["ai_bg"], fg=C["text2"], font=F(8.8), spacing1=2, spacing3=2, cursor="arrow",
                      selectbackground=C["select_bg"])
        txt.configure(state="disabled")
        txt.pack(fill="x", pady=(0, 4))
        st = {"card": wrap, "header": header, "body": txt, "open": True, "done": False}

        def toggle(_e=None):
            if st["open"]:
                try:
                    txt.pack_forget()
                except Exception:  # noqa: BLE001
                    pass
                st["open"] = False
            else:
                txt.pack(fill="x", pady=(0, 4))
                st["open"] = True
                try:
                    txt.see("end")
                except Exception:  # noqa: BLE001
                    pass
            self._ai_update_reason_header()

        header.bind("<Button-1>", toggle)
        self._ai_reason_widgets = st
        return st

    def _ai_append_reason(self, text: str):
        if not text:
            return
        self._ai_reason_text = (self._ai_reason_text or "") + text
        st = self._ai_ensure_reason()
        if not st["open"]:
            st["open"] = True
            try:
                st["body"].pack(fill="x", pady=(0, 4))
            except Exception:  # noqa: BLE001
                pass
        try:
            body = st["body"]
            body.configure(state="normal")
            body.insert("end", text)
            line_count = int(str(body.index("end-1c")).split(".")[0] or 1)
            body.configure(state="disabled", height=max(2, min(8, line_count + 1)))
            body.see("end")
        except Exception:  # noqa: BLE001
            pass
        self._ai_update_reason_header()
        self._ai_scroll_bottom()

    def _ai_finish_reason(self, collapse: bool = True):
        st = self._ai_reason_widgets
        if st is None:
            return
        st["done"] = True
        if collapse and st["open"]:
            try:
                st["body"].pack_forget()
            except Exception:  # noqa: BLE001
                pass
            st["open"] = False
        self._ai_update_reason_header()

    # ---------- 最终回答（v3.0.55 参考 AI 诊断：直接排版在结果区背景上，Markdown 渲染，无额外标签） ----------
    def _ai_ensure_answer(self):
        st = self._ai_answer_widgets
        if st is not None:
            return st
        ai_bg = C["ai_bg"]
        wrap = tk.Frame(self.ai_log_body, bg=ai_bg)
        wrap.pack(fill="x", pady=(4, 6))
        holder = tk.Frame(wrap, bg=ai_bg)
        holder.pack(fill="x", padx=(4, 2))
        st = {"card": wrap, "body": wrap, "holder": holder,
              "text": None, "md": None, "raw": "", "streaming": False, "placeholder": None}
        self._ai_answer_widgets = st
        return st

    def _ai_answer_append(self, text: str):
        if not text:
            return
        st = self._ai_ensure_answer()
        if st["text"] is None:
            txt = tk.Text(st["holder"], height=1, width=1, wrap="word", bd=0, highlightthickness=0,
                          padx=0, pady=0, bg=C["ai_bg"], fg=C["text"], font=F(9.2), spacing1=2, spacing3=3,
                          cursor="arrow", selectbackground=C["select_bg"])
            txt.pack(fill="x")
            txt.configure(state="disabled")
            st["text"] = txt
            st["streaming"] = True
        st["raw"] = str(st.get("raw") or "") + text
        try:
            t = st["text"]
            t.configure(state="normal")
            t.insert("end", text)
            line_count = int(str(t.index("end-1c")).split(".")[0] or 1)
            t.configure(state="disabled", height=max(1, min(10, line_count + 1)))
            t.see("end")
        except Exception:  # noqa: BLE001
            pass
        self._ai_scroll_bottom()

    def _ai_answer_reset(self):
        st = self._ai_answer_widgets
        if st is None:
            return
        raw = str(st.get("raw") or "").strip()
        try:
            st["card"].destroy()
        except Exception:  # noqa: BLE001
            pass
        self._ai_answer_widgets = None
        if raw:
            self._ai_insert_preamble(raw)

    def _ai_answer_final(self, answer: str):
        st = self._ai_ensure_answer()
        value = str(answer if answer is not None else (st.get("raw") or ""))
        st["raw"] = value
        st["streaming"] = False
        try:
            if st["text"] is not None:
                st["text"].destroy()
                st["text"] = None
        except Exception:  # noqa: BLE001
            pass
        if st["md"] is not None:
            try:
                st["md"].destroy()
            except Exception:  # noqa: BLE001
                pass
            st["md"] = None
        if value.strip():
            md = MarkdownText(st["holder"], base_size=9.2, bg=C["ai_bg"])
            md.pack(fill="x")
            md.render(value)
            st["md"] = md
        else:
            if st.get("placeholder") is not None:
                try:
                    st["placeholder"].destroy()
                except Exception:  # noqa: BLE001
                    pass
            lbl = tk.Label(st["holder"], text="（模型未返回文字回答，请查看上方命令输出）",
                           bg=C["ai_bg"], fg=C["text2"], font=F(9.0), anchor="w", justify="left")
            lbl.pack(fill="x")
            st["placeholder"] = lbl
        self._ai_scroll_bottom()

    def _ai_insert_answer(self, answer: str):
        """兼容旧调用名：将最终回答渲染为 Markdown 卡片。"""
        self._ai_answer_final(answer)

    def _ai_insert_preamble(self, text: str):
        """工具调用前的过程正文（v3.0.36：浅灰绿底 + 小标签，无圆角外框）。"""
        card = tk.Frame(self.ai_log_body, bg=C["note_bg"])
        card.pack(fill="x", pady=(2, 6))
        inner = tk.Frame(card, bg=C["note_bg"])
        inner.pack(fill="x", padx=10, pady=6)
        tk.Label(inner, text="过程说明", bg=C["note_bg"], fg=C["muted"], font=F(7.8, "bold"),
                 anchor="w").pack(fill="x")
        lbl = tk.Label(inner, text=str(text or "")[:2000], bg=C["note_bg"], fg=C["text2"], font=F(8.6),
                       anchor="w", justify="left", wraplength=600)
        lbl.pack(fill="x", pady=(2, 0))
        inner.bind("<Configure>", lambda e, lb=lbl: lb.configure(wraplength=max(160, int(e.width) - 4)), add="+")
        self._ai_scroll_bottom()
        return card

    def _ai_insert_notice(self, text: str, kind: str = "error"):
        if kind == "stopped":
            bg, border, fg = C["amber_bg"], C["amber_border"], C["amber_text"]
        else:
            bg, border, fg = C["red_bg"], C["red_border"], C["red_text"]
        card, body = self._ai_card(bg=bg, border=border, radius=10)
        lbl = tk.Label(body, text=str(text or ""), bg=bg, fg=fg, font=F(8.6, "bold"),
                       anchor="w", justify="left", wraplength=600)
        lbl.pack(fill="x", padx=10, pady=6)
        body.bind("<Configure>", lambda e, lb=lbl: lb.configure(wraplength=max(160, int(e.width) - 24)), add="+")
        self._ai_scroll_bottom()
        return card

    def _ai_set_running(self, running: bool):
        self._ai_running = bool(running)
        self._sync_ai_state_to_host(self._ai_ctx_key)
        self._ai_sync_buttons()

    def _ai_schedule_poll(self):
        if self.closed or self._ai_poll_after is not None:
            return
        try:
            self._ai_poll_after = self.root.after(35, self._ai_poll)
        except Exception:  # noqa: BLE001
            self._ai_poll_after = None

    def _run_in_ai_host(self, key, fn):
        """在指定主机的 AI 状态/结果控件上下文执行 fn；非活动主机执行完恢复当前活动主机界面。"""
        active_key = self._active_key
        if key == active_key:
            try:
                return fn()
            finally:
                self._sync_ai_state_to_host(key)
        self._sync_ai_state_to_host(active_key)
        self._restore_ai_state_from_host(key, bind_label=False)
        try:
            return fn()
        finally:
            self._sync_ai_state_to_host(key)
            self._restore_ai_state_from_host(active_key, bind_label=True)

    def _ai_poll(self):
        self._ai_poll_after = None
        if self.closed:
            return
        for key, hs in list(self._host_states.items()):
            if self.closed:
                break
            q = hs["ai"].get("_ai_events")
            if q is None:
                continue
            batch = []
            try:
                while True:
                    batch.append(q.get_nowait())
            except queue.Empty:
                pass
            if not batch:
                continue
            merged = []
            for ev in batch:
                if not isinstance(ev, dict):
                    continue
                et = ev.get("type")
                if merged and et in ("reasoning", "delta") and merged[-1].get("type") == et:
                    merged[-1]["text"] = str(merged[-1].get("text") or "") + str(ev.get("text") or "")
                else:
                    merged.append(dict(ev))

            def process(events=merged):
                for ev in events:
                    if self.closed:
                        break
                    try:
                        self._ai_handle_event(ev)
                    except Exception:  # noqa: BLE001
                        try:
                            self.controller._log_exc()
                        except Exception:  # noqa: BLE001
                            pass

            try:
                self._run_in_ai_host(key, process)
            except Exception:  # noqa: BLE001
                try:
                    self.controller._log_exc()
                except Exception:  # noqa: BLE001
                    pass
        need_more = False
        for hs in list(self._host_states.values()):
            q = hs["ai"].get("_ai_events")
            if hs["ai"].get("_ai_running") or (q is not None and not q.empty()):
                need_more = True
                break
        if not self.closed and need_more:
            self._ai_schedule_poll()

    def _ai_handle_event(self, ev: dict):
        etype = ev.get("type")
        if etype == "reasoning":
            self._ai_append_reason(str(ev.get("text") or ""))
            self.ai_status_var.set("AI执行中：模型思考中…（已输出 %d 字）" % len(self._ai_reason_text or ""))
        elif etype == "delta":
            if self._ai_reason_widgets is not None and not self._ai_reason_widgets.get("done"):
                self._ai_finish_reason(True)
            self._ai_answer_append(str(ev.get("text") or ""))
            self.ai_status_var.set("AI执行中：正在生成回答…")
        elif etype == "answer_reset":
            self._ai_answer_reset()
        elif etype == "step_start":
            self._ai_finish_reason(True)
            idx = int(ev.get("index") or (len(self._ai_steps) + 1))
            self._ai_running_step(idx, str(ev.get("tool") or ""), str(ev.get("command") or ""))
            self.ai_status_var.set("AI执行中：正在执行步骤 %d…" % idx)
        elif etype == "step_output":
            idx = int(ev.get("index") or 0)
            self._ai_running_output(idx, str(ev.get("output") or ""))
        elif etype == "step":
            idx = int(ev.get("index") or (len(self._ai_steps) + 1))
            st = ev.get("step") if isinstance(ev.get("step"), dict) else {}
            self._ai_steps.append(st)
            self._ai_shown = len(self._ai_steps)
            self._ai_finish_step(idx, st)
            self.ai_status_var.set("AI执行中：已完成 %d 步，模型继续处理…" % self._ai_shown)
        elif etype == "error":
            self._ai_error = str(ev.get("error") or "模型执行失败")
            self.ai_status_var.set("AI执行中：遇到错误…")
        elif etype == "done":
            self._ai_done(ev.get("result") if isinstance(ev.get("result"), dict) else {})

    def _ai_run(self):
        text = str(self.ai_var.get() or "").strip()
        if self._ai_running:
            return
        sess = self.session
        if sess is None or not sess.alive:
            self._set_status("SSH 会话未连接：请先在左侧主机列表点击主机连接，再点击「AI执行」", level="warn")
            show_toast(self.win, "请先在左侧主机列表点击主机连接", 2600)
            return
        if not self._host_states.get(self._active_key):
            self._ensure_active_host()
        if not text:
            show_toast(self.win, "请输入要交给模型的任务", 2600)
            return
        if not bool(self._settings.get("ai_exec_enabled", True)):
            show_toast(self.win, "已在「设置」中关闭「允许模型在 SSH 会话中执行命令」，请先开启", 3400)
            return
        host_key = self._active_key
        self._ai_ctx_key = host_key
        self.ai_var.set("")
        self._ai_show_panel()
        self._ai_steps = []
        self._ai_shown = 0
        self._ai_task_text = text
        self._ai_answer = ""
        self._ai_error = ""
        self._ai_cancelled = False
        self._ai_duration_ms = 0
        self._ai_finished_at = ""
        self._ai_host = self._target_text()
        self._ai_has_result = False
        self._ai_started = time.time()
        self._ai_done_finalized = False
        self._ai_events = queue.Queue()
        self._ai_reset()
        self._ai_insert_user(text)
        self._ai_insert_assistant_head()
        self.ai_status_var.set("模型正在处理…（会在当前终端会话中执行命令）")
        cancel_event = threading.Event()
        self._ai_cancel = cancel_event
        self._ai_set_running(True)
        req_id = "tk-ssh-ai-" + time.strftime("%H%M%S") + ("%03d" % int((time.time() % 1) * 1000))
        sid = sess.id
        events_q = self._ai_events

        def work():
            saw_done = False
            try:
                for ev in ssh_agent.iter_task_events(sid, text, cancel_check=cancel_event.is_set, request_id=req_id):
                    if self.closed:
                        break
                    if isinstance(ev, dict) and ev.get("type") == "done":
                        saw_done = True
                    events_q.put(ev)
                if not saw_done and not self.closed:
                    events_q.put({"type": "done", "result": {
                        "ok": False, "answer": "", "steps": [], "rounds": 0, "cancelled": False,
                        "error": "模型未返回完整结果", "session_id": sid, "request_id": req_id,
                    }})
            except Exception as exc:  # noqa: BLE001
                events_q.put({"type": "done", "result": {
                    "ok": False, "answer": "", "steps": [], "rounds": 0, "cancelled": False,
                    "error": str(exc), "session_id": sid, "request_id": req_id,
                }})

        threading.Thread(target=work, name="tk-ssh-ai", daemon=True).start()
        self._ai_schedule_poll()

    def _ai_stop(self):
        hs = self._host_states.get(self._ai_ctx_key or self._active_key)
        cancel = hs["ai"].get("_ai_cancel") if hs is not None else self._ai_cancel
        if cancel is not None:
            try:
                cancel.set()
            except Exception:  # noqa: BLE001
                pass
            self.ai_status_var.set("正在停止…")
            self._sync_ai_state_to_host(self._ai_ctx_key)

    def _ai_done(self, result: dict):
        if self.closed or self._ai_done_finalized:
            return
        self._ai_done_finalized = True
        r = result if isinstance(result, dict) else {}
        steps = r.get("steps") if isinstance(r.get("steps"), list) else []
        # 若回调事件尚未刷新（极少见），补齐剩余步骤
        if steps and len(steps) > len(self._ai_steps):
            for st in steps[len(self._ai_steps):]:
                self._ai_steps.append(st)
                self._ai_finish_step(len(self._ai_steps), st)
        for _idx, w in list(self._ai_running_widgets.items()):
            try:
                w["card"].destroy()
            except Exception:  # noqa: BLE001
                pass
        self._ai_running_widgets.clear()
        self._ai_shown = len(self._ai_steps)
        self._ai_finish_reason(True)
        if r.get("cancelled"):
            self._ai_cancelled = True
            self._ai_insert_notice("已停止：任务已取消", "stopped")
            self.ai_status_var.set("已停止")
        elif r.get("ok"):
            final_answer = str(r.get("answer") or "")
            if not final_answer and self._ai_answer_widgets is not None:
                final_answer = str(self._ai_answer_widgets.get("raw") or "")
            self._ai_answer = final_answer
            self._ai_answer_final(self._ai_answer)
            self.ai_status_var.set("完成" + (("（%d 步）" % len(self._ai_steps)) if self._ai_steps else ""))
        else:
            err_text = str(r.get("error") or self._ai_error or "模型未返回结果")
            self._ai_error = err_text
            self._ai_insert_notice("失败：" + err_text, "error")
            self.ai_status_var.set("失败")
        self._ai_duration_ms = int(max(0.0, time.time() - float(self._ai_started or time.time())) * 1000)
        self._ai_finished_at = time.strftime("%Y-%m-%d %H:%M:%S")
        self._ai_has_result = True
        self._ai_cancel = None
        self._ai_set_running(False)
        self._ai_scroll_bottom()

    def _ai_export(self, path=None):
        """导出本次 AI 执行结果为 Markdown（.md 默认格式；path 用于测试/自动化直接指定保存路径）。"""
        if not getattr(self, "_ai_has_result", False):
            show_toast(self.host, "暂无 AI 执行结果可导出", 2600)
            return None
        text = build_ai_markdown(self._ai_task_text, self._ai_steps, self._ai_answer, self._ai_error,
                                 self._ai_cancelled, self._ai_duration_ms, self._ai_host, self._ai_finished_at)
        target = path
        if not target:
            target = filedialog.asksaveasfilename(
                parent=self.host, title="导出 AI 执行结果（Markdown）", defaultextension=".md",
                initialfile=ai_export_filename(self._ai_host),
                filetypes=[("Markdown 文档", "*.md"), ("所有文件", "*.*")])
        if not target:
            return None
        try:
            Path(str(target)).write_text(text, encoding="utf-8-sig", newline="")
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, "导出 AI 执行结果失败：%s" % exc, 3600)
            return None
        self._set_status("已导出 AI 执行结果：" + str(target), level="ok")
        show_toast(self.host, "已导出 AI 执行结果（Markdown）", 2600)
        return str(target)

    # ============================================================ 设置 / 主机管理
    def _open_settings(self):
        win = getattr(self, "_settings_win", None)
        if win is not None:
            try:
                if win.win.winfo_exists():
                    win.win.lift()
                    win.win.focus_force()
                    return
            except Exception:  # noqa: BLE001
                pass
        SshSettingsDialog(self)

    def _apply_settings(self, settings: dict, initial: bool = False):
        self._settings = dict(ssh.DEFAULT_SETTINGS, **(settings or {}))
        self._apply_font_size(self._settings.get("font_size"))
        if initial:
            try:
                self.trust_var.set(bool(self._settings.get("trust_new", True)))
                self.save_log_var.set(bool(self._settings.get("default_save_log", False)))
                default_dir = str(self._settings.get("default_log_dir") or "").strip()
                if default_dir:
                    self.log_dir_var.set(default_dir)
            except Exception:  # noqa: BLE001
                pass

    # ============================================================ 键盘 / 粘贴 / 菜单
    def _on_key(self, event):
        if self.session is None or not self.session.alive:
            return "break"
        keysym = str(event.keysym or "")
        state = int(getattr(event, "state", 0) or 0)
        ctrl = bool(state & 0x4)
        shift = bool(state & 0x1)
        alt = bool(state & 0x20000)
        if ctrl and keysym.lower() == "v":
            self._paste()
            return "break"
        if shift and not ctrl and keysym == "Insert":
            self._paste()
            return "break"
        if ctrl and keysym == "Insert":
            if not self._copy_selection():
                self._copy_output()
            return "break"
        if ctrl and keysym.lower() == "c" and shift:
            if not self._copy_selection():
                self._copy_output()
            return "break"
        if ctrl and keysym.lower() == "c" and self._has_selection():
            self._copy_selection()
            return "break"
        if alt:
            # v3.0.50：Alt+字母 发送 ESC 前缀（readline 的 Alt+B / Alt+F / Alt+D 按词操作等），Alt+方向键等发送 ESC+序列
            if len(keysym) == 1 and keysym.isalpha():
                self._queue_input("\x1b" + keysym.lower())
            elif keysym in _KEY_SEQ and keysym not in ("Return", "KP_Enter", "BackSpace", "Tab", "Escape"):
                seq = _KEY_SEQ.get(keysym, "")
                if seq:
                    self._queue_input("\x1b" + seq)
            return "break"
        if ctrl:
            key = keysym.lower()
            if key in _CTRL_SEQ:
                self._queue_input(_CTRL_SEQ[key])
            elif len(key) == 1 and "a" <= key <= "z":
                self._queue_input(chr(ord(key) - 96))
            elif keysym in _KEY_SEQ:
                # Ctrl+方向键等：按终端常见序列发送
                seq = _KEY_SEQ.get(keysym, "")
                if seq:
                    self._queue_input({"\x1b[A": "\x1b[1;5A", "\x1b[B": "\x1b[1;5B",
                                       "\x1b[C": "\x1b[1;5C", "\x1b[D": "\x1b[1;5D"}.get(seq, seq))
            else:
                # 兜底：部分输入法/键盘布局下 keysym 不是字母但 char 已是控制字符（如 Ctrl+U → \x15）
                ch = str(getattr(event, "char", "") or "")
                if len(ch) == 1 and ord(ch) < 32:
                    self._queue_input(ch)
            return "break"
        if keysym in _KEY_SEQ:
            self._queue_input(_KEY_SEQ[keysym])
            return "break"
        ch = str(getattr(event, "char", "") or "")
        if ch and len(ch) == 1 and ord(ch) >= 32 and ch != "\x7f":
            self._queue_input(ch)
        return "break"

    def _on_paste(self, _event=None):
        self._paste()
        return "break"

    def _paste(self, enter: bool = False):
        try:
            data = self.win.clipboard_get()
        except Exception:  # noqa: BLE001
            data = None
        if data is None:
            show_toast(self.win, "剪贴板中没有可粘贴的文本", 2400)
            self._set_status("剪贴板中没有可粘贴的文本", level="warn")
            return "break"
        if not str(data):
            self._set_status("剪贴板文本为空，未粘贴", level="warn")
            return "break"
        if self.session is None or not self.session.alive:
            self._set_status("SSH 会话未连接，无法粘贴", level="warn")
            return "break"
        text = str(data).replace("\r\n", "\r").replace("\n", "\r")
        self._queue_input(text + ("\r" if enter else ""))
        self._set_status("已粘贴剪贴板内容并回车" if enter else "已粘贴剪贴板内容到终端", level="ok")
        try:
            self.canvas.focus_set()
        except Exception:  # noqa: BLE001
            pass
        return "break"

    def _terminal_menu_items(self):
        items = []
        if self._has_selection():
            items.append({"label": "复制选中", "icon": "copy", "command": self._copy_from_menu})
        items.append({"label": "复制全部输出", "icon": "copy", "command": self._copy_output})
        alive = self.session is not None and bool(getattr(self.session, "alive", False))
        items.append({"label": "粘贴", "icon": "paste", "command": self._paste, "disabled": not alive})
        items.append({"label": "粘贴并回车", "icon": "paste", "command": lambda: self._paste(enter=True),
                      "disabled": not alive})
        items.append("sep")
        items.append({"label": "上传文件到主机…", "icon": "upload", "command": self._upload_files,
                      "disabled": not alive})
        items.append({"label": "从主机下载文件…", "icon": "download", "command": self._download_file,
                      "disabled": not alive})
        items.append({"label": "续传上次传输", "icon": "download", "command": self._resume_transfer,
                      "disabled": not bool(getattr(self, "_last_resumable_tid", ""))})
        items.append("sep")
        items.append({"label": "导出终端输出…", "icon": "export", "command": self._export_output})
        items.append({"label": "清屏", "icon": "clear", "command": self._clear_view})
        return items

    def _on_terminal_menu(self, event):
        menu = popup_rounded_menu(self.win, int(event.x_root), int(event.y_root), self._terminal_menu_items(),
                                  width=212, on_close=lambda: setattr(self, "_menu_popup", None))
        self._menu_popup = menu
        return "break"

    def _copy_from_menu(self):
        if not self._copy_selection():
            self._copy_output()

    # ============================================================ 渲染
    def _term_size(self) -> tuple[int, int]:
        w = max(200, int(self.canvas.winfo_width() or 800))
        h = max(120, int(self.canvas.winfo_height() or 420))
        cols = max(20, min(240, int((w - TERM_PAD_X * 2) // max(1, self._cell_w))))
        rows = max(5, min(80, int((h - TERM_PAD_Y * 2) // max(1, self._line_h))))
        return cols, rows

    def _all_lines(self) -> list:
        lines = []
        hist = self._history
        if self._screen is not None and self._screen.get("history"):
            # reset 快照的 history 已存入 _history；此处不会重复
            pass
        lines.extend(hist)
        if self._screen is not None:
            lines.extend(self._screen.get("lines") or [])
        return lines

    def _on_canvas_configure(self, _event=None):
        self._update_metrics()
        rows_before = self._visible_rows
        try:
            _, rows = self._term_size()
        except Exception:  # noqa: BLE001
            rows = rows_before
        if rows != self._visible_rows:
            self._visible_rows = rows
            if self.session is not None and self.session.alive:
                if self._resize_after is not None:
                    try:
                        self.win.after_cancel(self._resize_after)
                    except Exception:  # noqa: BLE001
                        pass
                self._resize_after = self.win.after(180, self._push_resize)
        self._render_terminal()

    def _push_resize(self):
        self._resize_after = None
        sess = self.session
        if sess is None or self.closed:
            return
        try:
            cols, rows = self._term_size()
            threading.Thread(target=lambda: self._safe_resize(sess, cols, rows), daemon=True).start()
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _safe_resize(sess, cols, rows):
        try:
            sess.resize(cols, rows)
        except Exception:  # noqa: BLE001
            pass

    def _schedule_render(self):
        if self.closed:
            return
        if self._render_after is not None:
            return
        try:
            self._render_after = self.win.after(16, self._do_render)
        except Exception:  # noqa: BLE001
            self._render_after = None
            self._do_render()

    def _do_render(self):
        self._render_after = None
        self._render_terminal()

    def _on_scrollbar(self, *args):
        try:
            self.canvas.yview(*args)
        except Exception:  # noqa: BLE001
            pass
        try:
            self._follow = self.canvas.yview()[1] >= 0.999
        except Exception:  # noqa: BLE001
            pass
        self._schedule_render()

    def _on_scrollset(self, first, last):
        self.scroll.set(first, last)
        try:
            self._follow = float(last) >= 0.999
        except Exception:  # noqa: BLE001
            pass

    def _on_mousewheel(self, event):
        delta = int(getattr(event, "delta", 0) or 0)
        if not delta:
            return "break"
        steps = -int(delta / 120 * 3) if abs(delta) >= 120 else (-1 if delta > 0 else 1)
        if steps == 0:
            steps = -1 if delta > 0 else 1
        try:
            self.canvas.yview_scroll(steps, "units")
        except Exception:  # noqa: BLE001
            pass
        try:
            self._follow = self.canvas.yview()[1] >= 0.999
        except Exception:  # noqa: BLE001
            pass
        self._schedule_render()
        return "break"

    # ---------- 鼠标选择 / 复制 / 导出 ----------
    def _event_cell(self, event):
        lines = self._all_lines()
        if not lines:
            return None
        lh = max(1, int(self._line_h))
        cw = max(1, int(self._cell_w))
        try:
            cy = float(self.canvas.canvasy(event.y))
        except Exception:  # noqa: BLE001
            cy = float(event.y)
        line = int((cy - TERM_PAD_Y) // lh)
        col = int(round((float(event.x) - TERM_PAD_X) / cw))
        return max(0, min(len(lines) - 1, line)), max(0, col)

    def _on_mouse_down(self, event):
        cell = self._event_cell(event)
        self._selecting = True
        if cell is None:
            self._sel_anchor = None
            self._sel_focus = None
        else:
            self._sel_anchor = cell
            self._sel_focus = cell
        try:
            self.canvas.focus_set()
        except Exception:  # noqa: BLE001
            pass
        self._schedule_render()
        return "break"

    def _on_mouse_drag(self, event):
        if not self._selecting or self._sel_anchor is None:
            return "break"
        cell = self._event_cell(event)
        if cell is not None and cell != self._sel_focus:
            self._sel_focus = cell
            self._schedule_render()
        return "break"

    def _on_mouse_up(self, _event=None):
        if self._selecting:
            self._selecting = False
            if self._sel_anchor is not None and self._sel_focus is not None and self._sel_anchor == self._sel_focus:
                self._sel_anchor = None
                self._sel_focus = None
            self._schedule_render()
        try:
            self.canvas.focus_set()
        except Exception:  # noqa: BLE001
            pass
        return "break"

    def _sel_range(self):
        if self._sel_anchor is None or self._sel_focus is None:
            return None
        a, b = self._sel_anchor, self._sel_focus
        if a > b:
            a, b = b, a
        if a == b:
            return None
        return a, b

    def _has_selection(self) -> bool:
        return self._sel_range() is not None

    def _clear_selection(self):
        self._sel_anchor = None
        self._sel_focus = None
        self._selecting = False

    @staticmethod
    def _line_cells(runs) -> list:
        cells: list = []
        for run in runs or []:
            try:
                start, chunk = int(run[0]), str(run[1])
            except Exception:  # noqa: BLE001
                continue
            if start > len(cells):
                cells.extend([" "] * (start - len(cells)))
            for ch in chunk:
                w = _runs_cells(ch)
                cells.append(ch)
                if w == 2:
                    cells.append("")
        return cells

    def _line_width(self, line_idx: int) -> int:
        lines = self._all_lines()
        if not (0 <= line_idx < len(lines)):
            return 0
        ln = lines[line_idx]
        runs = ln.get("runs") if isinstance(ln, dict) else ln
        return len(self._line_cells(runs))

    def _selected_text(self) -> str:
        rng = self._sel_range()
        if rng is None:
            return ""
        (l1, c1), (l2, c2) = rng
        lines = self._all_lines()
        l1 = max(0, min(len(lines) - 1, l1))
        l2 = max(0, min(len(lines) - 1, l2))
        out = []
        for idx in range(l1, l2 + 1):
            ln = lines[idx]
            runs = ln.get("runs") if isinstance(ln, dict) else ln
            cells = self._line_cells(runs)
            start = c1 if idx == l1 else 0
            end = (c2 + 1) if idx == l2 else len(cells)
            end = min(end, len(cells))
            out.append("".join(cells[start:end]).rstrip() if start < end else "")
        return "\n".join(out)

    def _copy_selection(self) -> bool:
        text = self._selected_text()
        if not text:
            return False
        ok = False
        for _ in range(3):
            try:
                self.win.clipboard_clear()
                self.win.clipboard_append(text)
                self.win.update_idletasks()
                ok = True
                break
            except Exception:  # noqa: BLE001
                ok = False
                try:
                    self.win.update_idletasks()
                except Exception:  # noqa: BLE001
                    pass
        if ok:
            self._set_status("已复制选中内容到剪贴板", level="ok")
            show_toast(self.win, "已复制选中内容到剪贴板", 2200)
        else:
            self._set_status("复制失败：剪贴板被其他程序占用，请稍后重试", level="error")
            show_toast(self.win, "复制失败：剪贴板被其他程序占用，请稍后重试", 2800)
        return ok

    def _selection_span(self, line_idx: int):
        rng = self._sel_range()
        if rng is None:
            return None
        (l1, c1), (l2, c2) = rng
        if line_idx < l1 or line_idx > l2:
            return None
        if line_idx == l1:
            start = c1
        else:
            start = 0
        if line_idx == l2:
            end = c2 + 1
        else:
            end = self._line_width(line_idx)
        return max(0, start), max(0, end)

    def _blank_screen_state(self) -> dict:
        scr = self._screen or {}
        cols = int(scr.get("cols") or 100)
        rows = int(scr.get("rows") or 30)
        return {
            "cols": cols, "rows": rows, "cursor": [0, 0], "cursor_visible": True,
            "title": str(scr.get("title") or ""), "alt": False,
            "lines": [{"runs": []} for _ in range(max(1, rows))],
        }

    def _clear_view(self):
        """类似 clear 的清屏：清空服务端屏幕/回滚历史并保留顶部提示符（会话保持连接）。"""
        sess = self.session
        cleared = False
        if sess is not None and sess.alive:
            try:
                snap = sess.clear_screen()
                if isinstance(snap, dict) and snap.get("ok"):
                    self._apply_data(sess, self._view_token, snap)
                    cleared = True
            except Exception as exc:  # noqa: BLE001
                show_toast(self.win, f"清屏失败：{exc}", 3000)
        self._history = []
        self._clear_selection()
        if not cleared and self._screen is not None:
            self._screen = self._blank_screen_state()
        hs = self._host_states.get(self._active_key) if self._active_key else None
        if hs is not None:
            hs["screen"] = self._screen
            hs["history"] = self._history
            hs["cursor"] = int(self._cursor or 0)
        self._follow = True
        self._schedule_render()

    def _copy_output(self):
        lines = self._plain_lines()
        text = "\n".join(lines)
        if not text:
            self._set_status("终端没有可复制的文本", level="warn")
            show_toast(self.win, "终端没有可复制的文本", 2200)
            return
        ok = False
        for _ in range(3):
            try:
                self.win.clipboard_clear()
                self.win.clipboard_append(text)
                self.win.update_idletasks()
                ok = True
                break
            except Exception:  # noqa: BLE001
                ok = False
        if ok:
            self._set_status("已复制终端输出到剪贴板", level="ok")
            show_toast(self.win, "已复制终端输出到剪贴板", 2200)
        else:
            self._set_status("复制失败：剪贴板被其他程序占用，请稍后重试", level="error")
            show_toast(self.win, "复制失败：剪贴板被其他程序占用，请稍后重试", 2800)

    def _export_output(self, path=None):
        """导出全部终端输出为文本文件（UTF-8 BOM + CRLF）。path 为空时弹出保存对话框。"""
        lines = self._plain_lines()
        if path is None:
            from tkinter import filedialog
            host = str(self.host_var.get() or "terminal").strip()
            safe = "".join(ch if (ch.isalnum() or ch in "._-") else "_" for ch in host)[:60] or "terminal"
            default_name = "ssh-%s-%s.txt" % (safe, time.strftime("%Y%m%d-%H%M%S"))
            path = filedialog.asksaveasfilename(parent=self.win, title="导出终端输出", defaultextension=".txt",
                                                initialfile=default_name,
                                                filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")])
            if not path:
                return ""
        data = "\r\n".join(lines) + ("\r\n" if lines else "")
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as fh:
                fh.write(data)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.win, "导出失败：%s" % exc, 3200)
            return ""
        show_toast(self.win, "已导出终端输出：%s" % path, 3200)
        return str(path)

    # ============================================================ 文件传输（上传 / 下载）
    def _start_upload_paths(self, paths, remote_dir: str = "."):
        """启动上传并返回传输记录（供按钮与自动化测试调用）；失败返回 None。"""
        sess = self.session
        if sess is None or not getattr(sess, "alive", False):
            self._set_status("SSH 未连接，无法上传文件", level="warn")
            show_toast(self.win, "请先连接 SSH 主机后再上传文件", 2800)
            return None
        paths = [str(p) for p in (paths or []) if str(p or "").strip()]
        if not paths:
            return None
        rdir = str(remote_dir or "").strip() or "."
        try:
            info = ssh.start_upload(sess.id, paths, rdir)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"上传失败：{exc}", level="error")
            show_toast(self.win, f"上传失败：{exc}", 3600)
            return None
        self._clear_resumable_transfer()
        self._set_status(f"正在上传 {len(paths)} 个文件到 {rdir}…", level="warn")
        threading.Thread(target=self._watch_transfer, args=(str(info.get("id") or ""),),
                         name="tk-ssh-upload", daemon=True).start()
        return info

    def _upload_files(self):
        sess = self.session
        if sess is None or not getattr(sess, "alive", False):
            self._set_status("SSH 未连接，无法上传文件", level="warn")
            show_toast(self.win, "请先连接 SSH 主机后再上传文件", 2800)
            return None
        paths = filedialog.askopenfilenames(parent=self.win, title="选择要上传到主机的文件")
        if not paths:
            return None
        remote_dir = _ask_text(self.win, "上传文件到主机",
                               "目标主机目录（留空上传到家目录，可填 /tmp 等绝对路径）", ".")
        if remote_dir is None:
            return None
        return self._start_upload_paths(list(paths), str(remote_dir).strip() or ".")

    def _start_download_path(self, remote_path: str):
        sess = self.session
        if sess is None or not getattr(sess, "alive", False):
            self._set_status("SSH 未连接，无法下载文件", level="warn")
            show_toast(self.win, "请先连接 SSH 主机后再下载文件", 2800)
            return None
        rpath = str(remote_path or "").strip()
        if not rpath:
            show_toast(self.win, "请填写远端文件或目录路径", 2600)
            return None
        try:
            info = ssh.start_download(sess.id, rpath)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"下载失败：{exc}", level="error")
            show_toast(self.win, f"下载失败：{exc}", 3600)
            return None
        self._clear_resumable_transfer()
        self._set_status(f"正在从主机下载 {rpath}…", level="warn")
        threading.Thread(target=self._watch_transfer, args=(str(info.get("id") or ""),),
                         name="tk-ssh-download", daemon=True).start()
        return info

    def _download_file(self):
        sess = self.session
        if sess is None or not getattr(sess, "alive", False):
            self._set_status("SSH 未连接，无法下载文件", level="warn")
            show_toast(self.win, "请先连接 SSH 主机后再下载文件", 2800)
            return None
        remote_path = _ask_text(self.win, "从主机下载文件",
                                "远端文件或目录路径（例如 /etc/hosts 或 /var/log）", "")
        if remote_path is None:
            return None
        return self._start_download_path(str(remote_path).strip())

    @staticmethod
    def _transfer_progress_text(info: dict) -> str:
        """格式化传输进度行：百分比 / 已传÷总量 / 速度 / 剩余时间 / 文件序号 / 当前文件。"""
        p = (info or {}).get("progress") or {}
        verb = "下载" if str((info or {}).get("direction") or "") == "download" else "上传"
        try:
            pct = max(0, min(100, int(round(float(p.get("percent") or 0)))))
        except Exception:  # noqa: BLE001
            pct = 0
        bits = [f"正在{verb} {pct}%"]
        total = int(p.get("total") or 0)
        if total > 0:
            bits.append(f"{ssh._fmt_transfer_bytes(p.get('transferred'))} / {ssh._fmt_transfer_bytes(total)}")
        speed = int(p.get("speed") or 0)
        if speed > 0:
            bits.append(f"{ssh._fmt_transfer_bytes(speed)}/s")
        if p.get("eta") is not None:
            bits.append("剩余 " + ssh._fmt_transfer_eta(p.get("eta")))
        if p.get("files_total"):
            bits.append(f"文件 {int(p.get('files_done') or 0)}/{int(p.get('files_total') or 0)}")
        if p.get("current"):
            bits.append(str(p.get("current"))[:28])
        if p.get("resumed_files") or p.get("resumed_from"):
            bits.append("续传自 " + (f"{int(p.get('resumed_files') or 0)} 个已完成文件"
                                     if p.get("resumed_files") else ssh._fmt_transfer_bytes(p.get("resumed_from"))))
        return " · ".join(bits)

    def _clear_resumable_transfer(self):
        self._last_resumable_tid = ""

    def _set_resumable_transfer(self, tid: str):
        self._last_resumable_tid = str(tid or "")

    def _resume_transfer(self):
        """续传上次中断的文件传输（已完成的文件不重复传输）。"""
        tid = str(getattr(self, "_last_resumable_tid", "") or "")
        if not tid:
            self._set_status("没有可续传的文件传输任务", level="warn")
            show_toast(self.win, "没有可续传的文件传输任务", 2400)
            return None
        try:
            info = ssh.resume_transfer(tid)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"续传失败：{exc}", level="error")
            show_toast(self.win, f"续传失败：{exc}", 3600)
            return None
        self._clear_resumable_transfer()
        try:
            ssh.release_transfer(tid)
        except Exception:  # noqa: BLE001
            pass
        new_tid = str(info.get("id") or "")
        self._set_status("正在续传上次中断的传输…", level="warn")
        threading.Thread(target=self._watch_transfer, args=(new_tid,),
                         name="tk-ssh-resume", daemon=True).start()
        return info

    def _watch_transfer(self, tid: str):
        if not tid:
            return
        deadline = time.time() + 30 * 60
        last_ui = 0.0
        while not self.closed and time.time() < deadline:
            try:
                info = ssh.transfer_info(tid)
            except Exception:  # noqa: BLE001
                return
            if str(info.get("state") or "") != "running":
                if not self.closed:
                    try:
                        self.controller._post(lambda d=info: self._on_transfer_done(tid, d))
                    except Exception:  # noqa: BLE001
                        pass
                return
            now = time.time()
            if now - last_ui >= 0.25:
                last_ui = now
                line = self._transfer_progress_text(info)
                try:
                    self.controller._post(lambda text=line: self._set_status(text, level="warn"))
                except Exception:  # noqa: BLE001
                    pass
            time.sleep(0.15)

    def download_files_to(self, tid: str, folder: str):
        """把下载任务的全部文件复制到指定文件夹（保留相对目录），随后释放服务端临时目录。"""
        saved: list[str] = []
        dest_root = Path(folder)
        try:
            info = ssh.transfer_info(tid)
            files = info.get("files") or []
            if not files:
                _p, name = ssh.resolve_transfer_file(tid)
                files = [{"name": name}]
            dest_root.mkdir(parents=True, exist_ok=True)
            for ent in files:
                rel = str((ent or {}).get("name") or "").replace("\\", "/").lstrip("/")
                if not rel or ".." in Path(rel).parts:
                    continue
                src, _name = ssh.resolve_transfer_file(tid, rel)
                dest = dest_root / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(src), str(dest))
                saved.append(str(dest))
        finally:
            try:
                ssh.release_transfer(tid)
            except Exception:  # noqa: BLE001
                pass
        return saved

    def _on_transfer_done(self, tid: str, info: dict):
        if self.closed:
            return
        direction = str(info.get("direction") or "")
        state = str(info.get("state") or "")
        msg = str(info.get("message") or "")
        err = str(info.get("error") or msg or "传输失败")
        verb = "上传" if direction == "upload" else "下载"
        if state != "done":
            can_resume = bool(info.get("resumable") or (info.get("progress") or {}).get("resumable"))
            resume_tip = "（可右键终端选择「续传上次传输」继续）" if can_resume else ""
            if state == "cancelled":
                self._set_status("已取消文件传输" + resume_tip, level="warn")
            else:
                self._set_status(f"文件{verb}失败：{err}" + resume_tip, level="error")
                show_toast(self.win, f"文件{verb}失败：{err}" + resume_tip, 3800)
            if can_resume:
                self._set_resumable_transfer(tid)
            else:
                self._clear_resumable_transfer()
                try:
                    ssh.release_transfer(tid)
                except Exception:  # noqa: BLE001
                    pass
            return
        self._clear_resumable_transfer()
        if direction == "upload":
            text = msg or "文件已上传"
            self._set_status(text, level="ok")
            show_toast(self.win, text, 2800)
            try:
                ssh.release_transfer(tid)
            except Exception:  # noqa: BLE001
                pass
            return
        folder = filedialog.askdirectory(parent=self.win, title="选择下载文件的保存位置")
        if not folder:
            try:
                ssh.release_transfer(tid)
            except Exception:  # noqa: BLE001
                pass
            self._set_status("已取消保存下载的文件", level="warn")
            return
        try:
            saved = self.download_files_to(tid, folder)
        except Exception as exc:  # noqa: BLE001
            self._set_status(f"保存下载文件失败：{exc}", level="error")
            show_toast(self.win, f"保存下载文件失败：{exc}", 3800)
            return
        text = f"已下载 {len(saved)} 个文件到：{folder}"
        self._set_status(text, level="ok")
        show_toast(self.win, text, 3200)

    def _plain_lines(self) -> list[str]:
        def text_of(runs):
            text = ""
            col = 0
            for run in runs or []:
                try:
                    start, chunk = int(run[0]), str(run[1])
                except Exception:  # noqa: BLE001
                    continue
                if start > col:
                    text += " " * (start - col)
                text += chunk
                col = start + _runs_cells(chunk)
            return text.rstrip()

        out = []
        for ln in self._all_lines():
            out.append(text_of(ln.get("runs") if isinstance(ln, dict) else ln))
        while out and not out[-1]:
            out.pop()
        return out

    def _render_terminal(self):
        if self.closed:
            return
        canvas = getattr(self, "canvas", None)
        if canvas is None:
            return
        try:
            canvas.delete("all")
        except Exception:  # noqa: BLE001
            return
        w = max(100, int(canvas.winfo_width()))
        h = max(60, int(canvas.winfo_height()))
        cw, lh, padx, pady = self._cell_w, self._line_h, TERM_PAD_X, TERM_PAD_Y
        lines = self._all_lines()
        total = max(len(lines), 1)
        total_h = pady * 2 + total * lh
        canvas.configure(scrollregion=(0, 0, max(w - 2, 100), max(total_h, h)))
        # 跟随输出时先滚动到底部，再按新的可见范围绘制（否则首次一次渲染会只画顶部、底部留白）
        if self._follow:
            try:
                canvas.yview_moveto(1.0)
            except Exception:  # noqa: BLE001
                pass
        # 当前可见范围（考虑滚动偏移）
        try:
            top_frac, _bot = canvas.yview()
        except Exception:  # noqa: BLE001
            top_frac = 0.0
        offset_y = int(max(0.0, top_frac) * total_h)
        first = max(0, int((offset_y - pady) // lh) - 1)
        last = min(total, first + int((h + pady * 2) // lh) + 3)
        base_y = pady
        for i in range(first, last):
            line = lines[i] if i < len(lines) else {"runs": []}
            runs = line.get("runs") if isinstance(line, dict) else line
            y = base_y + i * lh
            if y + lh < offset_y - lh or y > offset_y + h + lh:
                continue
            span = self._selection_span(i)
            if span and span[1] > span[0]:
                canvas.create_rectangle(padx + span[0] * cw, y, padx + span[1] * cw, y + lh,
                                        fill="#26456b", outline="")
            for run in runs or []:
                try:
                    start = int(run[0]); text = str(run[1]); fg = str(run[2]); bg = str(run[3]); flags = int(run[4] or 0)
                except Exception:  # noqa: BLE001
                    continue
                cells = _runs_cells(text)
                x = padx + start * cw
                if bg and bg.lower() != TERM_BG:
                    canvas.create_rectangle(x, y, x + cells * cw, y + lh, fill=bg, outline="")
                font = self._font_bold if (flags & 1) else self._font
                canvas.create_text(x, y + (lh - self._font.metrics("linespace")) / 2, text=text, anchor="nw",
                                   fill=fg or TERM_FG, font=font)
                if flags & 8:  # underline
                    canvas.create_line(x, y + lh - 3, x + max(2, cells * cw), y + lh - 3, fill=fg or TERM_FG)
                if flags & 32:  # strike
                    canvas.create_line(x, y + lh / 2, x + max(2, cells * cw), y + lh / 2, fill=fg or TERM_FG)
        # 光标
        scr = self._screen
        if scr and scr.get("cursor_visible", True):
            try:
                cr, cc = int(scr["cursor"][0]), int(scr["cursor"][1])
                cursor_idx = len(self._history) + cr
                y = base_y + cursor_idx * lh
                if offset_y - lh <= y <= offset_y + h + lh and cursor_idx < len(lines):
                    runs = (lines[cursor_idx].get("runs") if isinstance(lines[cursor_idx], dict) else []) or []
                    prefix = ""
                    for run in runs:
                        start = int(run[0]); chunk = str(run[1])
                        if start >= cc:
                            break
                        if start + _runs_cells(chunk) <= cc:
                            prefix += chunk
                        else:
                            need = cc - start
                            for ch in chunk:
                                if need <= 0:
                                    break
                                prefix += ch
                                need -= 2 if _runs_cells(ch) == 2 else 1
                            break
                    x = padx + _runs_cells(prefix) * cw
                    focused = self.win.focus_get() is self.canvas
                    if focused:
                        canvas.create_rectangle(x, y + 1, x + cw, y + lh - 1, fill="#dbe7f3", outline="")
                    else:
                        canvas.create_rectangle(x, y + 1, x + cw, y + lh - 1, outline="#7f9088", width=1)
            except Exception:  # noqa: BLE001
                pass

    # ============================================================ 关闭
    def _cancel_ai_and_children(self):
        cancels = [self._ai_cancel]
        for hs in list(self._host_states.values()):
            try:
                cancels.append(hs["ai"].get("_ai_cancel"))
            except Exception:  # noqa: BLE001
                pass
        for cancel in cancels:
            try:
                if cancel is not None:
                    cancel.set()
            except Exception:  # noqa: BLE001
                pass
        self._ai_cancel = None
        try:
            if self._ai_poll_after is not None:
                self.root.after_cancel(self._ai_poll_after)
                self._ai_poll_after = None
        except Exception:  # noqa: BLE001
            pass
        for attr in ("_settings_win", "_hosts_win", "_pwd_win"):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    w.close()
                except Exception:  # noqa: BLE001
                    pass
                setattr(self, attr, None)
        menu = getattr(self, "_menu_popup", None)
        if menu is not None:
            try:
                menu.close_menu()
            except Exception:  # noqa: BLE001
                pass
            self._menu_popup = None

    def _on_destroy(self, event):
        if event.widget is self.win:
            self.closed = True
            self._cancel_ai_and_children()
            try:
                self._close_all_host_sessions()
            except Exception:  # noqa: BLE001
                pass
            try:
                if getattr(self.controller, "_ssh_terminal_win", None) is self:
                    self.controller._ssh_terminal_win = None
            except Exception:  # noqa: BLE001
                pass

    def close(self):
        if self.closed:
            return
        self.closed = True
        self._cancel_ai_and_children()
        try:
            self._close_all_host_sessions()
        except Exception:  # noqa: BLE001
            pass
        try:
            if getattr(self.controller, "_ssh_terminal_win", None) is self:
                self.controller._ssh_terminal_win = None
        except Exception:  # noqa: BLE001
            pass
        try:
            self.win.destroy()
        except Exception:  # noqa: BLE001
            pass


class SshPasswordDialog:
    """连接前询问本次 SSH 密码（不保存；留空可在终端中手动输入；取消返回 None）。"""

    def __init__(self, owner: SshTerminalWindow, name: str, target: str):
        self.owner = owner
        self.root = owner.root
        self.result = None
        self.win = tk.Toplevel(self.root)
        self.win.withdraw()
        self.win.title("连接 · 输入 SSH 密码")
        self.win.configure(bg=C["bg"])
        self.win.resizable(False, False)
        apply_window_icon(self.win)
        try:
            self.win.transient(owner.host)
        except Exception:  # noqa: BLE001
            pass
        outer = tk.Frame(self.win, bg=C["bg"])
        outer.pack(fill="both", expand=True, padx=16, pady=12)
        tk.Label(outer, text="连接 %s" % (name or target), bg=C["bg"], fg=C["text"], font=F(10.5, "bold"),
                 anchor="w").pack(fill="x")
        tk.Label(outer, text="目标：%s · 密码仅本次连接使用，不保存；留空可在终端中手动输入" % target,
                 bg=C["bg"], fg=C["muted"], font=F(8.4), anchor="w", justify="left", wraplength=470).pack(
            fill="x", pady=(3, 8))
        box = RoundedBox(outer, bg=C["panel"], border=C["border"], radius=11, inset=4)
        box.pack(fill="x")
        self.var = tk.StringVar(master=self.root, value="")
        self.entry = tk.Entry(box.body, textvariable=self.var, show="●", bg=C["panel"], fg=C["text"], relief="flat",
                              bd=0, highlightthickness=0, insertbackground=C["text"], font=F(9.6))
        self.entry.pack(fill="x", expand=True, padx=(9, 7), pady=6)
        self.entry.bind("<FocusIn>", lambda _e: box.set_border(C["dark"]))
        self.entry.bind("<FocusOut>", lambda _e: box.set_border(C["border"]))
        self.entry.bind("<Return>", lambda _e: self._ok())
        self.win.bind("<Escape>", lambda _e: self._cancel())
        foot = tk.Frame(outer, bg=C["bg"])
        foot.pack(fill="x", pady=(10, 0))
        PillButton(foot, "连接", command=self._ok, bg=C["dark"], fg=C["on_dark"], hover_bg=C["dark_hover"],
                   font=F(9, "bold"), padx=16, pady=5, radius=10).pack(side="right")
        PillButton(foot, "取消", command=self._cancel, bg=C["panel"], fg=C["text2"], hover_bg=C["hover"],
                   border=C["border"], font=F(9), padx=14, pady=5, radius=10).pack(side="right", padx=(0, 7))
        # v3.0.50：按内容收紧弹窗高度（内容约 128px，原 236 底部留白过大）
        center_window(self.win, 540, 150, owner.host)
        self.win.protocol("WM_DELETE_WINDOW", self._cancel)
        show_window(self.win)
        try:
            self.win.grab_set()
            self.win.lift()
            self.win.focus_force()
            self.entry.focus_set()
        except Exception:  # noqa: BLE001
            pass
        owner._pwd_win = self

    def _ok(self):
        self.result = str(self.var.get() or "")
        self.close()

    def _cancel(self):
        self.result = None
        self.close()

    def close(self):
        try:
            self.win.grab_release()
        except Exception:  # noqa: BLE001
            pass
        try:
            if getattr(self.owner, "_pwd_win", None) is self:
                self.owner._pwd_win = None
        except Exception:  # noqa: BLE001
            pass
        try:
            self.win.destroy()
        except Exception:  # noqa: BLE001
            pass


class SshSettingsDialog:
    """SSH 终端设置弹窗：默认选项、终端字号、AI执行开关（v3.0.33 精简为单列表单，无说明文字）。"""

    def __init__(self, owner: SshTerminalWindow):
        self.owner = owner
        self.root = owner.root
        s = owner._settings or {}
        self.win = tk.Toplevel(self.root)
        self.win.withdraw()
        self.win.title("SSH 终端设置")
        self.win.configure(bg=C["bg"])
        self.win.minsize(500, 420)
        apply_window_icon(self.win)
        try:
            self.win.transient(owner.host)
        except Exception:  # noqa: BLE001
            pass
        self.font_var = tk.StringVar(master=self.root, value=str(s.get("font_size", 13)))
        self.save_log_var = tk.BooleanVar(master=self.root, value=bool(s.get("default_save_log", False)))
        self.log_dir_var = tk.StringVar(master=self.root, value=str(s.get("default_log_dir") or ""))
        self.trust_var = tk.BooleanVar(master=self.root, value=bool(s.get("trust_new", True)))
        self.ai_var = tk.BooleanVar(master=self.root, value=bool(s.get("ai_exec_enabled", True)))
        self.rounds_var = tk.StringVar(master=self.root, value=str(s.get("ai_max_rounds", 12)))
        self._build()
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.win.bind("<Destroy>", self._on_destroy, add="+")
        center_window(self.win, 540, 470, owner.host)
        show_window(self.win)
        try:
            self.win.lift()
            self.win.focus_force()
        except Exception:  # noqa: BLE001
            pass
        owner._settings_win = self

    def _build(self):
        bg = C["bg"]
        outer = tk.Frame(self.win, bg=bg)
        outer.pack(fill="both", expand=True, padx=14, pady=12)
        head = tk.Frame(outer, bg=bg)
        head.pack(fill="x", pady=(0, 8))
        tk.Label(head, text="SSH 终端设置", bg=bg, fg=C["text"], font=F(13, "bold")).pack(side="left")

        foot = tk.Frame(outer, bg=bg)
        foot.pack(side="bottom", fill="x", pady=(8, 0))
        PillButton(foot, "保存设置", command=self._save, bg=C["dark"], fg=C["on_dark"], hover_bg=C["dark_hover"],
                   font=F(9, "bold"), padx=16, pady=6, radius=11).pack(side="right")
        PillButton(foot, "取消", command=self.close, bg=C["panel"], fg=C["text2"], hover_bg=C["hover"],
                   border=C["border"], font=F(9), padx=14, pady=6, radius=11).pack(side="right", padx=(0, 8))
        self.tip_lbl = tk.Label(foot, text="", bg=bg, fg=C["faint"], font=F(8.0), anchor="w")
        self.tip_lbl.pack(side="left", fill="x", expand=True)

        body = tk.Frame(outer, bg=bg)
        body.pack(fill="both", expand=True)

        # 单列表单（v3.0.33：删除右侧所有说明文字，窗口收紧）
        left_box = RoundedBox(body, bg=C["panel"], border=C["border"], radius=14, inset=6)
        left_box.pack(fill="both", expand=True)
        left = left_box.body
        pad = tk.Frame(left, bg=C["panel"])
        pad.pack(fill="both", expand=True, padx=10, pady=6)

        def field(label, widget):
            tk.Label(pad, text=label, bg=C["panel"], fg=C["muted"], font=F(8.0, "bold"), anchor="w").pack(
                fill="x", pady=(6, 3))
            widget.pack(fill="x")

        def check(label, var):
            cb = tk.Checkbutton(pad, text=label, variable=var, bg=C["panel"], fg=C["text2"],
                                activebackground=C["panel"], activeforeground=C["text"], selectcolor=C["panel"],
                                highlightthickness=0, bd=0, font=F(8.6), cursor="hand2", anchor="w", justify="left",
                                wraplength=440)
            cb.pack(fill="x", pady=(7, 0))
            return cb

        spin_font = tk.Spinbox(pad, from_=10, to=20, textvariable=self.font_var, width=8, relief="flat",
                               bd=0, highlightthickness=1, highlightbackground=C["border"], bg=C["panel"],
                               font=F(9.2))
        field("终端字号（10-20）", spin_font)
        check("新建连接时默认勾选「自动保存终端日志（.log）」", self.save_log_var)
        tk.Label(pad, text="默认日志目录（留空使用 data\\ssh_logs）", bg=C["panel"], fg=C["muted"],
                 font=F(8.0, "bold"), anchor="w").pack(fill="x", pady=(6, 3))
        dir_row = tk.Frame(pad, bg=C["panel"])
        dir_row.pack(fill="x")
        dbox, dentry = self._entry(dir_row, self.log_dir_var)
        dbox.pack(side="left", fill="x", expand=True)
        PillButton(dir_row, "浏览…", command=self._browse_log_dir, bg=C["panel"], fg=C["text2"], hover_bg=C["hover"],
                   border=C["border"], font=F(8.4), padx=8, pady=5, width=54, height=30,
                   radius=11).pack(side="left", padx=(6, 0))
        self.open_log_dir_btn = PillButton(dir_row, "打开日志目录", command=self._open_log_dir, bg=C["panel"],
                                           fg=C["green_text"], hover_bg=C["tint"], border=C["border"],
                                           font=F(8.4, "bold"), padx=7, pady=5, width=88, height=30, radius=11)
        self.open_log_dir_btn.pack(side="left", padx=(6, 0))
        check("首次连接默认自动信任主机指纹（TOFU）", self.trust_var)
        check("允许模型在 SSH 会话中执行命令（关闭后「AI执行」不可用）", self.ai_var)
        spin_rounds = tk.Spinbox(pad, from_=1, to=30, textvariable=self.rounds_var, width=8, relief="flat",
                                 bd=0, highlightthickness=1, highlightbackground=C["border"], bg=C["panel"],
                                 font=F(9.2))
        field("模型最大工具调用轮数（1-30）", spin_rounds)
        tk.Label(pad, text="", bg=C["panel"]).pack(fill="both", expand=True)
        self.tip_lbl.configure(text="默认日志目录：%s（留空则使用该目录）" % str(ssh.default_log_dir()))

    def _entry(self, parent, var):
        box = RoundedBox(parent, bg=C["panel"], border=C["border"], radius=10, inset=4)
        ent = tk.Entry(box.body, textvariable=var, bg=C["panel"], fg=C["text"], relief="flat", bd=0,
                       highlightthickness=0, insertbackground=C["text"], font=F(8.8))
        ent.pack(fill="x", expand=True, padx=(8, 6), pady=5)
        return box, ent

    def _browse_log_dir(self):
        from pathlib import Path
        from tkinter import filedialog
        cur = str(self.log_dir_var.get() or "").strip()
        initial = cur if cur and Path(cur).is_dir() else str(Path.home())
        path = filedialog.askdirectory(parent=self.win, title="选择 SSH 默认日志保存目录", initialdir=initial)
        if path:
            self.log_dir_var.set(path)

    def _open_log_dir(self):
        """打开当前填写的 SSH 日志目录（留空使用默认 data/ssh_logs；不存在时自动创建）。"""
        raw = str(self.log_dir_var.get() or "").strip()
        try:
            info = ssh.open_log_directory(raw)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.win, f"打开日志目录失败：{exc}", 3600)
            return ""
        path = str((info or {}).get("path") or raw)
        show_toast(self.win, f"已打开日志目录：{path}", 2600)
        return path

    def _save(self):
        def _int(val, lo, hi, default):
            try:
                n = int(float(str(val).strip()))
            except (TypeError, ValueError):
                n = default
            return max(lo, min(hi, n))

        payload = {
            "font_size": _int(self.font_var.get(), 10, 20, 13),
            "default_save_log": bool(self.save_log_var.get()),
            "default_log_dir": str(self.log_dir_var.get() or "").strip(),
            "trust_new": bool(self.trust_var.get()),
            "ai_exec_enabled": bool(self.ai_var.get()),
            "ai_max_rounds": _int(self.rounds_var.get(), 1, 30, 12),
        }
        try:
            new_settings = ssh.save_settings(payload)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.win, "保存 SSH 设置失败：%s" % exc, 3600)
            return
        try:
            self.owner._apply_settings(new_settings)
            self.owner._set_status("SSH 终端设置已保存", level="ok")
        except Exception:  # noqa: BLE001
            pass
        show_toast(self.owner.win, "SSH 终端设置已保存", 2600)
        self.close()

    def _on_destroy(self, event):
        if event.widget is self.win:
            try:
                if getattr(self.owner, "_settings_win", None) is self:
                    self.owner._settings_win = None
            except Exception:  # noqa: BLE001
                pass

    def close(self):
        try:
            self.win.destroy()
        except Exception:  # noqa: BLE001
            pass


class SshHostManagerWindow:
    """主机管理：预设多台主机（名称 / 分组 / 备注 / 认证 / 日志选项），点击「连接所选」直接连接。"""

    COLUMNS = (("name", "名称", 110), ("target", "主机", 150), ("group", "分组", 70), ("note", "备注", 120))

    def __init__(self, owner: SshTerminalWindow, new_host: bool = False, preset_group: str = "",
                 select_id: str = ""):
        self.owner = owner
        self.root = owner.root
        self.items: list[dict] = []
        self._start_new = bool(new_host)
        self._preset_group = str(preset_group or "")
        self._select_id = str(select_id or "")
        self.name_entry = None
        self.win = tk.Toplevel(self.root)
        self.win.withdraw()
        self.win.title("主机管理 · SSH")
        self.win.configure(bg=C["bg"])
        self.win.minsize(820, 540)
        apply_window_icon(self.win)
        try:
            self.win.transient(owner.host)
        except Exception:  # noqa: BLE001
            pass
        self.name_var = tk.StringVar(master=self.root, value="")
        self.group_var = tk.StringVar(master=self.root, value="")
        self.port_var = tk.StringVar(master=self.root, value="22")
        self.host_var = tk.StringVar(master=self.root, value="")
        self.user_var = tk.StringVar(master=self.root, value="")
        self.auth_var = tk.StringVar(master=self.root, value=AUTH_LABELS[0])
        self.key_var = tk.StringVar(master=self.root, value="")
        self.pw_var = tk.StringVar(master=self.root, value="")
        self.note_var = tk.StringVar(master=self.root, value="")
        self.log_dir_var = tk.StringVar(master=self.root, value="")
        self.trust_var = tk.BooleanVar(master=self.root, value=True)
        self.save_log_var = tk.BooleanVar(master=self.root, value=False)
        self._editing_id = ""
        self._build()
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.win.bind("<Destroy>", self._on_destroy, add="+")
        center_window(self.win, 880, 620, owner.host)
        self.refresh(self._select_id if self._select_id else None)
        if self._start_new:
            self._new()
            if self._preset_group:
                self.group_var.set(self._preset_group)
            if self.name_entry is not None:
                try:
                    self.name_entry.focus_set()
                except Exception:  # noqa: BLE001
                    pass
        show_window(self.win)
        try:
            self.win.lift()
            self.win.focus_force()
        except Exception:  # noqa: BLE001
            pass
        owner._hosts_win = self

    def _build(self):
        bg = C["bg"]
        outer = tk.Frame(self.win, bg=bg)
        outer.pack(fill="both", expand=True, padx=14, pady=12)
        head = tk.Frame(outer, bg=bg)
        head.pack(fill="x", pady=(0, 8))
        tk.Label(head, text="主机管理", bg=bg, fg=C["text"], font=F(13, "bold")).pack(side="left")
        tk.Label(head, text="  预设常用主机：名称 / 分组 / 认证方式 / 私钥 / 密码 / 日志选项在这里维护；选择后点击「连接所选」或双击即可直接连接；密码经本机加密保存",
                 bg=bg, fg=C["muted"], font=F(8.6)).pack(side="left")

        body = tk.Frame(outer, bg=bg)
        body.pack(fill="both", expand=True)

        # 左侧：主机列表
        left_box = RoundedBox(body, bg=C["panel"], border=C["border"], radius=14, inset=6)
        left_box.pack(side="left", fill="both", expand=True, padx=(0, 10))
        lwrap = tk.Frame(left_box.body, bg=C["panel"])
        lwrap.pack(fill="both", expand=True, padx=6, pady=6)
        style = ttk.Style(self.win)
        try:
            style.configure("SshHosts.Treeview", rowheight=26, font=F(8.8))
            style.configure("SshHosts.Treeview.Heading", font=F(8.4, "bold"))
        except Exception:  # noqa: BLE001
            pass
        cols = [c[0] for c in self.COLUMNS]
        self.tree = ttk.Treeview(lwrap, columns=cols, show="headings", selectmode="browse",
                                 style="SshHosts.Treeview", height=14)
        for key, title, width in self.COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, minwidth=50, anchor="w", stretch=(key in ("host", "name")))
        tscroll = SlimScrollBar(lwrap, command=self.tree.yview, bg=C["panel"])
        self.tree.configure(yscrollcommand=tscroll.set)
        tscroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", self._on_double)
        btn_row = tk.Frame(left_box.body, bg=C["panel"])
        btn_row.pack(fill="x", padx=6, pady=(0, 6))
        PillButton(btn_row, "连接所选", command=self._connect_selected, bg=C["dark"], fg=C["on_dark"],
                   hover_bg=C["dark_hover"], font=F(8.8, "bold"), padx=12, pady=5, radius=10).pack(side="left")
        PillButton(btn_row, "新增主机", command=self._new, bg=C["panel"], fg=C["text2"], hover_bg=C["hover"],
                   border=C["border"], font=F(8.6), padx=10, pady=5, radius=10).pack(side="left", padx=(6, 0))
        PillButton(btn_row, "删除", command=self._delete, bg=C["panel"], fg=C["red_text"], hover_bg=C["red_bg"],
                   border=C["border"], font=F(8.6), padx=10, pady=5, radius=10).pack(side="left", padx=(6, 0))

        # 右侧：编辑表单
        right_box = RoundedBox(body, bg=C["panel"], border=C["border"], radius=14, inset=6)
        right_box.pack(side="left", fill="y")
        form = right_box.body
        form.configure(width=318)
        form.pack_propagate(False)
        pad = tk.Frame(form, bg=C["panel"])
        pad.pack(fill="both", expand=True, padx=8, pady=6)

        def entry_field(label, var, row, col=0, span=2, font=None, width=None, show=None):
            box = RoundedBox(pad, bg=C["panel"], border=C["border"], radius=10, inset=4)
            ent = tk.Entry(box.body, textvariable=var, bg=C["panel"], fg=C["text"], relief="flat", bd=0,
                           highlightthickness=0, insertbackground=C["text"], font=font or F(8.8),
                           show=("●" if show else ""))
            ent.pack(fill="x", expand=True, padx=(8, 6), pady=5)
            box.grid(row=row * 2 + 1, column=col, columnspan=span, sticky="ew", padx=(0 if col == 0 else 5, 0), pady=(0, 4))
            tk.Label(pad, text=label, bg=C["panel"], fg=C["muted"], font=F(8.0, "bold"), anchor="w").grid(
                row=row * 2, column=col, columnspan=span, sticky="w", padx=(0 if col == 0 else 5, 0), pady=(4, 2))
            return box, ent

        pad.columnconfigure(0, weight=1)
        pad.columnconfigure(1, weight=1)
        _, self.name_entry = entry_field("名称（显示名）", self.name_var, 0)
        entry_field("分组（可选）", self.group_var, 1, col=0, span=1)
        entry_field("端口", self.port_var, 1, col=1, span=1)
        entry_field("主机（IP / 域名）", self.host_var, 2)
        entry_field("用户名（可选）", self.user_var, 3, col=0, span=1)
        tk.Label(pad, text="认证方式", bg=C["panel"], fg=C["muted"], font=F(8.0, "bold"), anchor="w").grid(
            row=6, column=1, sticky="w", padx=(5, 0), pady=(4, 2))
        self.auth_select = RoundedSelect(pad, values=AUTH_LABELS, width=136, height=30, radius=10,
                                         font=F(8.6), command=self._on_auth)
        self.auth_select.grid(row=7, column=1, sticky="w", padx=(5, 0), pady=(0, 4))
        entry_field("私钥文件路径（私钥认证）", self.key_var, 4, font=FM(8.4))
        self.key_browse = PillButton(pad, "浏览…", command=self._browse_key, bg=C["panel"], fg=C["text2"],
                                     hover_bg=C["hover"], border=C["border"], font=F(8.2), padx=8, pady=4,
                                     width=54, height=28, radius=9)
        self.key_browse.grid(row=9, column=1, sticky="e", padx=(5, 0), pady=(0, 4))
        # v3.0.50：密码认证主机可保存密码（本机加密），编辑回填，点击主机直接连接不再询问
        _, self.pw_entry = entry_field("密码（密码认证）", self.pw_var, 5, show=True)
        entry_field("备注", self.note_var, 6)
        entry_field("日志目录（留空使用默认）", self.log_dir_var, 7)

        checks = tk.Frame(pad, bg=C["panel"])
        checks.grid(row=16, column=0, columnspan=2, sticky="w", pady=(4, 0))
        tk.Checkbutton(checks, text="信任新主机指纹", variable=self.trust_var, bg=C["panel"], fg=C["text2"],
                       activebackground=C["panel"], selectcolor=C["panel"], highlightthickness=0, bd=0,
                       font=F(8.4)).pack(side="left")
        tk.Checkbutton(checks, text="自动保存终端日志", variable=self.save_log_var, bg=C["panel"], fg=C["text2"],
                       activebackground=C["panel"], selectcolor=C["panel"], highlightthickness=0, bd=0,
                       font=F(8.4)).pack(side="left", padx=(8, 0))
        save_row = tk.Frame(pad, bg=C["panel"])
        save_row.grid(row=17, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        PillButton(save_row, "保存主机", command=self._save, bg=C["dark"], fg=C["on_dark"], hover_bg=C["dark_hover"],
                   font=F(8.8, "bold"), padx=14, pady=5, radius=10).pack(side="right")
        tk.Label(save_row, text="密码经本机加密保存", bg=C["panel"], fg=C["faint"], font=F(8.0)).pack(side="left")

    def _on_auth(self, _event=None):
        is_key = AUTH_IDS.get(self.auth_select.get(), "password") == "key"
        try:
            self.key_var.set(self.key_var.get() if is_key else "")
        except Exception:  # noqa: BLE001
            pass

    def _browse_key(self):
        from tkinter import filedialog
        initial = str(ssh._ssh_dir()) if ssh._ssh_dir().is_dir() else ""
        path = filedialog.askopenfilename(parent=self.win, title="选择 SSH 私钥文件", initialdir=initial)
        if path:
            self.key_var.set(path)
            self.auth_select.current(1)

    def refresh(self, select_id: str | None = None):
        self.items = ssh.list_connections()
        try:
            self.tree.delete(*self.tree.get_children())
        except Exception:  # noqa: BLE001
            pass
        for item in self.items:
            user = (item.get("user") + "@") if item.get("user") else ""
            port = item.get("port") or 22
            target = user + str(item.get("host") or "") + ("" if port == 22 else (":" + str(port)))
            self.tree.insert("", "end", iid=str(item.get("id") or ""),
                             values=(item.get("name") or target, target, item.get("group") or "", item.get("note") or ""))
        wanted = select_id if select_id is not None else self._editing_id
        ids = [str(c.get("id") or "") for c in self.items]
        if wanted and wanted in ids:
            try:
                self.tree.selection_set(wanted)
                self.tree.see(wanted)
            except Exception:  # noqa: BLE001
                pass
        elif ids:
            try:
                self.tree.selection_set(ids[0])
            except Exception:  # noqa: BLE001
                pass
        else:
            self._fill(None)

    def _selected_item(self):
        try:
            sel = self.tree.selection()
        except Exception:  # noqa: BLE001
            sel = ()
        if not sel:
            return None
        sid = str(sel[0])
        return next((c for c in self.items if str(c.get("id") or "") == sid), None)

    def _fill(self, item):
        self._editing_id = str((item or {}).get("id") or "")
        self.name_var.set(str((item or {}).get("name") or ""))
        self.group_var.set(str((item or {}).get("group") or ""))
        self.port_var.set(str((item or {}).get("port") or 22))
        self.host_var.set(str((item or {}).get("host") or ""))
        self.user_var.set(str((item or {}).get("user") or ""))
        auth = str((item or {}).get("auth") or "password")
        self.auth_select.current(AUTH_LABELS.index(AUTH_TO_LABEL.get(auth, "密码")))
        self.key_var.set(str((item or {}).get("key_path") or "") if auth == "key" else "")
        self.pw_var.set(str((item or {}).get("password") or "") if auth == "password" else "")
        self.note_var.set(str((item or {}).get("note") or ""))
        self.log_dir_var.set(str((item or {}).get("log_dir") or ""))
        self.trust_var.set(bool((item or {}).get("trust_new", True)))
        self.save_log_var.set(bool((item or {}).get("save_log", False)))

    def _on_select(self, _event=None):
        item = self._selected_item()
        if item is not None:
            self._fill(item)

    def _on_double(self, _event=None):
        item = self._selected_item()
        if item is not None:
            self._connect_item(item)

    def _new(self):
        try:
            self.tree.selection_remove(self.tree.selection())
        except Exception:  # noqa: BLE001
            pass
        self._fill(None)
        try:
            self.win.focus_force()
        except Exception:  # noqa: BLE001
            pass

    def _collect(self) -> dict:
        auth = AUTH_IDS.get(self.auth_select.get(), "password")
        host = str(self.host_var.get() or "").strip()
        user = str(self.user_var.get() or "").strip()
        return {
            "id": self._editing_id,
            "name": str(self.name_var.get() or "").strip() or ((user + "@") if user else "") + host,
            "group": str(self.group_var.get() or "").strip(),
            "note": str(self.note_var.get() or "").strip(),
            "host": host,
            "port": str(self.port_var.get() or "22").strip(),
            "user": user,
            "auth": auth,
            "key_path": str(self.key_var.get() or "").strip() if auth == "key" else "",
            "password": str(self.pw_var.get() or "") if auth == "password" else "",
            "trust_new": bool(self.trust_var.get()),
            "save_log": bool(self.save_log_var.get()),
            "log_dir": str(self.log_dir_var.get() or "").strip(),
        }

    def _save(self):
        payload = self._collect()
        if not payload["host"]:
            show_toast(self.win, "请填写主机地址（IP 或域名）", 2800)
            return
        try:
            entry = ssh.save_connection(payload)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.win, "保存主机失败：%s" % exc, 3400)
            return
        self._editing_id = str(entry.get("id") or "")
        self.owner._load_choices()
        self.refresh(self._editing_id)
        show_toast(self.win, "主机已保存（密码已加密保存）" if payload.get("password") else "主机已保存", 2400)

    def _delete(self):
        item = self._selected_item()
        cid = str((item or {}).get("id") or self._editing_id or "")
        if not cid:
            show_toast(self.win, "请先选择要删除的主机", 2400)
            return
        try:
            ssh.delete_connection(cid)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.win, "删除失败：%s" % exc, 3000)
            return
        try:
            self.owner._drop_host_state("saved:" + cid)
        except Exception:  # noqa: BLE001
            pass
        self._editing_id = ""
        self.owner._load_choices()
        self.refresh()
        show_toast(self.win, "已删除主机", 2200)

    def _connect_selected(self):
        item = self._selected_item()
        if item is None:
            show_toast(self.win, "请先选择要连接的主机", 2400)
            return
        self._connect_item(item)

    def _connect_item(self, item):
        try:
            self.owner._connect_saved_item(item)
        finally:
            self.close()

    def _on_destroy(self, event):
        if event.widget is self.win:
            try:
                if getattr(self.owner, "_hosts_win", None) is self:
                    self.owner._hosts_win = None
            except Exception:  # noqa: BLE001
                pass

    def close(self):
        try:
            self.win.destroy()
        except Exception:  # noqa: BLE001
            pass
