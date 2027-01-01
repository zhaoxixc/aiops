"""Windows AI助手-管理端（控制端）原生桌面程序（tkinter，无浏览器）。

界面：左栏「诊断设备 + 一键体检」｜中栏「AI诊断 / 命令行」｜右栏「修改确认与还原 / 操作记录」。
后端直接复用 app 包（不启动 HTTP 服务、不打开浏览器）；本机与远程设备统一通过线程本地设备上下文执行。
"""
from __future__ import annotations

import base64
import json
import os
import platform
import queue
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

from .. import DEFAULT_USER_AGENT, __version__, agent, agent_bundle, attachments, audit, checks, data_backup, devices, fixes, llm, maintenance, notes, quick_tools, remote, report, state
from .. import search as global_search
from ..ps_runner import is_admin, run_script, set_active_device, set_cancel_event
from ..util import (DATA_DIR, clear_recovery_notes, get_recovery_notes, load_json, local_ipv4, new_id,
                    save_json, today_tag)
from . import about_help, clipboard_files, clipboard_image
from .dialogs import show_confirm_option
from .markdown_view import MarkdownText
from .theme import (C, F, FAM, FAM_EMOJI, FAM_MONO, FE, FM, THEME_LABELS, PillButton, RoundedBox, RoundedCardWindow,
                    RoundedSelect, ScrollFrame, apply_theme, apply_window_icon, bind_mousewheel, bind_repaint_on_restore,
                    cancel_window_timers, center_window, current_theme, draw_brand_logo, layout_scale, link_label,
                    normalize_theme, palette_for, repaint_window, resource_path, round_rect, set_palette, show_toast,
                    show_window, widget_bg)
from .tray import TrayIcon, broadcast_show_existing

APP_TITLE = "Windows AI助手-管理端"  # 窗口标题 / 任务栏 / 托盘提示统一名称
UI_STATE_PATH = DATA_DIR / "ui_state.json"
SUGGESTIONS = ["电脑突然没声音了", "触摸板突然用不了", "连不上网 / 打不开网页", "C 盘快满了怎么清理", "电脑最近很卡"]
MODULE_ICONS = {
    "heart": "🩺", "disk": "💾", "wifi": "📶", "printer": "🖨", "bug": "🐞",
    "power": "⏻", "port": "🔌", "gauge": "📈", "service": "🧰", "info": "📋",
}
INPUT_PLACEHOLDER = "描述电脑问题，或添加 / 粘贴（Ctrl+V）图片、文档…（Enter 发送，Shift+Enter 换行）"
ATTACH_LIMIT = attachments.MAX_ATTACHMENTS
_TEXT_FILE_PATTERNS = (
    "*.txt *.text *.md *.markdown *.rst *.adoc *.tex *.nfo *.log *.csv *.tsv *.json *.jsonl *.ndjson "
    "*.xml *.xaml *.html *.htm *.yaml *.yml *.toml *.ini *.cfg *.conf *.properties *.env *.srt *.vtt "
    "*.reg *.inf *.bat *.cmd *.ps1 *.psm1 *.sh *.bash *.zsh *.py *.pyw *.js *.mjs *.cjs *.jsx *.ts *.tsx "
    "*.vue *.css *.scss *.less *.java *.kt *.kts *.c *.h *.cpp *.hpp *.cs *.go *.rs *.php *.rb *.pl *.lua "
    "*.r *.swift *.dart *.sql *.gradle *.groovy *.proto *.graphql *.gql *.diff *.patch"
)
ATTACH_FILE_TYPES = [
    ("支持的文件（图片 / 文档）",
     "*.png *.jpg *.jpeg *.bmp *.gif *.webp *.pdf *.docx *.xlsx *.pptx *.rtf " + _TEXT_FILE_PATTERNS),
    ("图片文件", "*.png *.jpg *.jpeg *.bmp *.gif *.webp"),
    ("PDF 文档", "*.pdf"),
    ("Word 文档", "*.docx"),
    ("Excel 表格", "*.xlsx"),
    ("PPT 演示文稿", "*.pptx"),
    ("RTF 文档", "*.rtf"),
    ("文本 / 代码 / 配置", _TEXT_FILE_PATTERNS),
    ("所有文件", "*.*"),
]
DOC_ICONS = {".pdf": "📕", ".docx": "📘", ".xlsx": "📗", ".pptx": "📙", ".rtf": "📄"}
# 远程设备状态徽标配色：在线（绿）/ 离线·配对码已变更·对方已移除信任（红）/ 已断开（橙）/ 执行中（蓝）
STATE_STYLES = {
    "online": (C["green_bg"], C["green_text"]),
    "offline": (C["red_bg"], C["red_text"]),
    "auth": (C["red_bg"], C["red_text"]),
    "pair_denied": (C["red_bg"], C["red_text"]),
    "disconnected": (C["amber_bg"], C["amber_text"]),
    "busy": (C["blue_bg"], C["blue_text"]),
}


# ================================================================ 小工具
def compact_os(os_str) -> str:
    s = re.sub(r"^Microsoft\s+", "", str(os_str or ""), flags=re.I)
    return re.sub(r"[（(].*$", "", s).strip()


def short_os(os_str) -> str:
    m = re.search(r"Windows-(\d+)", str(os_str or ""))
    if m:
        return "Windows " + m.group(1)
    return compact_os(os_str) or "Windows"


def topbar_os(os_str) -> str:
    """顶栏用精简系统名：去掉「中文版 / 64 位」等修饰，避免长文字挤占顶栏。"""
    s = compact_os(os_str)
    prev = None
    while s and s != prev:
        prev = s
        s = re.sub(r"\s*(?:中文版|英文版|多语言版|64\s*位|32\s*位|64-bit|32-bit)\s*$", "", s, flags=re.I).strip()
    return s or "Windows"


def elide_text(text, font, max_px: int) -> str:
    """把文本按像素宽度截断并追加省略号（font 需提供 measure()）。"""
    text = str(text or "")
    if max_px <= 0:
        return ""
    try:
        if font.measure(text) <= max_px:
            return text
        ell = "…"
        if font.measure(ell) > max_px:
            return ""
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if font.measure(text[:mid] + ell) <= max_px:
                lo = mid
            else:
                hi = mid - 1
        return (text[:lo].rstrip() + ell) if lo > 0 else ell
    except Exception:  # noqa: BLE001
        return text


def fmt_time(s) -> str:
    if not s:
        return "—"
    s = str(s)
    return s[5:16] if len(s) >= 16 else s


def parse_agent_text(text: str) -> dict:
    """从客户端窗口复制的文字里解析连接地址与配对码。"""
    s = str(text or "")
    res = {"addr": "", "code": ""}
    ma = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})\s*[:：]\s*(\d{2,5})", s)
    if ma:
        res["addr"] = ma.group(1) + ":" + ma.group(2)
    else:
        ma2 = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})", s)
        if ma2:
            res["addr"] = ma2.group(1)
    mc = re.search(r"配\s*对\s*码\s*[:：]?\s*([0-9A-Za-z][0-9A-Za-z-]{5,23})", s)
    if mc:
        res["code"] = re.sub(r"[^0-9A-Za-z-]", "", mc.group(1)).upper()
    else:
        mc2 = re.search(r"(?<![0-9A-Fa-f-])([0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4})(?![0-9A-Fa-f-])", s)
        if mc2:
            res["code"] = mc2.group(1).upper()
    return res


def parse_connect_input(raw_host: str, raw_port=None) -> tuple[str, int]:
    """把用户输入的地址解析为 (host, port)；格式不合法抛 ValueError。"""
    host = str(raw_host or "").strip()
    host = re.sub(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", "", host).strip("/")
    if "/" in host:
        host = host.split("/", 1)[0]
    port = 0
    if raw_port not in (None, ""):
        try:
            port = int(raw_port)
        except (TypeError, ValueError):
            port = 0
    if ":" in host and host.count(":") == 1:
        h, p = host.rsplit(":", 1)
        if p.isdigit():
            host, port = h.strip(), int(p)
    if not port:
        port = 28765
    if not host:
        raise ValueError("请填写连接地址（对方客户端窗口里的 IP:端口）")
    if not re.match(r"^[A-Za-z0-9.\-]{1,253}$", host):
        raise ValueError("连接地址格式不正确（应为 IP 或主机名，如 192.168.1.20:28765）")
    if not (0 < port < 65536):
        raise ValueError("端口号无效（应为 1-65535）")
    return host, port


def model_profile_name(profile: dict) -> str:
    p = profile if isinstance(profile, dict) else {}
    return str(p.get("name") or "").strip() or str(p.get("model") or "").strip() or "未命名模型"


def model_profile_label(profile: dict) -> str:
    """模型配置菜单/列表显示名：在显示名后附带接口主机，便于区分同名模型。"""
    p = profile if isinstance(profile, dict) else {}
    label = model_profile_name(p)
    raw = str(p.get("base_url") or "").strip()
    host = ""
    if raw:
        host = re.sub(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", "", raw).strip("/").split("/", 1)[0]
    if host and host.lower() != label.lower() and host.lower() not in label.lower():
        label += f" — {host}"
    return label if len(label) <= 44 else label[:43] + "…"


def local_status(cfg=None) -> dict:
    cfg = state.get_config() if cfg is None else cfg
    llm_cfg = cfg.get("llm") or {}
    return {
        "ok": True,
        "version": __version__,
        "hostname": socket.gethostname(),
        "local_ip": local_ipv4(),
        "user": os.environ.get("USERNAME") or "",
        "os": platform.platform(),
        "is_admin": is_admin(),
        "model": llm_cfg.get("model") or "",
        "base_url_configured": bool((llm_cfg.get("base_url") or "").strip()),
    }


def _bind_recursive(widget: tk.Misc, sequence: str, func, skip: set | None = None):
    """把点击事件绑定到容器及其所有子控件（skip 内的控件除外）。"""
    skip = skip or set()
    if widget in skip:
        return
    widget.bind(sequence, func, add="+")
    for ch in widget.winfo_children():
        _bind_recursive(ch, sequence, func, skip)


# ================================================================ 主应用
class ControllerApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        try:
            root.withdraw()  # 先隐藏，界面全部搭好并定位后再显示，避免启动时先闪出小窗口
        except Exception:  # noqa: BLE001
            pass
        self.q: queue.Queue = queue.Queue()
        self._closing = False
        self.ready = False

        self.status: dict = {}
        self.config: dict = {"llm": {}}
        self.modules: list[dict] = list(checks.CHECK_MODULES)
        self.active_cat = "全部"
        self.devices: list[dict] = []
        self.groups: list[dict] = []
        self.active_device_id = "local"
        self.last_devices_json = ""
        # 设备搜索与分组筛选（"all" 全部 / "" 未分组 / 分组 id）
        self.device_search = ""
        self.device_group_filter = "all"
        self._group_choices: list[tuple[str, str]] = []
        self.fixes: list[dict] = []
        self._ops_selected: set[str] = set()
        self.last_fixes_json = ""
        self.last_fixes_revision = ""
        self.fix_status_map: dict[str, str] = {}
        self.busy = False
        self.check_running: set[str] = set()
        self.check_last: dict[str, dict] = {}
        self.check_collapsed = False
        self.attached: list[dict] = []
        self.right_visible = True
        self.left_visible = True
        self._layout_scale = layout_scale(root)
        self._left_width = round(272 * self._layout_scale)
        self._right_width = round(336 * self._layout_scale)
        self._compact_layout = False
        self._auto_hidden_right = False
        self._auto_hidden_left = False
        self._device_ping_running = False
        self.right_tab = "fixes"
        self._welcome: tk.Widget | None = None
        self._spinning = False
        self._device_visual_sig = ""
        self._reconnecting_id = None
        # 「隐藏思考」开关：只隐藏界面中的思考过程展示，不影响模型实际推理
        self.hide_thinking = False
        # 手动命令行：历史记录（上下键翻阅）与执行中取消
        self.cmd_history: list[str] = []
        self._cmd_hist_pos = 0
        self._cmd_running = False
        self._cmd_cancel = None
        self._remote_cmd_confirmed: set[str] = set()  # 本次连接已勾选「远程命令不再提示」的设备
        self._chat_shells: list[dict] = []
        self._last_shell: dict | None = None
        # 二级窗口引用（同一时间只保留一个；不调用 grab_set，避免主窗口标题栏系统按钮/双击失效）
        self._group_dialog = None
        self._group_popup = None
        self._group_popup_bind = None
        self._settings_dialog = None
        self._connect_dialog = None
        self._scope_dialog = None
        self._ssh_terminal_win = None
        self._model_popup = None
        self._model_popup_bind = None

        ui = load_json(UI_STATE_PATH, {}) or {}
        if isinstance(ui, dict) and isinstance(ui.get("active_device"), str):
            self.active_device_id = ui["active_device"]
        if isinstance(ui, dict) and isinstance(ui.get("hide_thinking"), bool):
            self.hide_thinking = ui["hide_thinking"]
        if isinstance(ui, dict) and isinstance(ui.get("check_collapsed"), bool):
            self.check_collapsed = ui["check_collapsed"]
        if isinstance(ui, dict) and isinstance(ui.get("cmd_history"), list):
            self.cmd_history = [str(x) for x in ui["cmd_history"] if isinstance(x, str) and x.strip()][-50:]
        self._cmd_hist_pos = len(self.cmd_history)
        self.last_report_export = str(ui.get("last_report_export") or "") if isinstance(ui, dict) else ""
        self.theme = normalize_theme(ui.get("theme") if isinstance(ui, dict) else "default")
        self._current_tab = "chat"
        set_palette(self.theme)
        self._refresh_state_styles()

        root.title(APP_TITLE)
        root.configure(bg=C["bg"])
        root._toast_offset = 148  # 轻提示浮在输入框上方，避免遮挡输入区
        apply_window_icon(root)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = min(round(1400 * self._layout_scale), sw - 80), min(round(860 * self._layout_scale), sh - 100)
        center_window(root, w, h)
        root.minsize(min(960, sw - 60), min(620, sh - 80))
        root.grid_rowconfigure(0, weight=1)
        root.grid_columnconfigure(0, weight=0, minsize=self._left_width)
        root.grid_columnconfigure(1, weight=1)
        root.grid_columnconfigure(2, weight=0, minsize=self._right_width)

        # v3.0.39：界面全部构建完成后再显示窗口。此前先 show_window 显示「正在启动…」再同步构建界面，
        # PyInstaller 成品中主窗口映射后仍需数秒构建，期间界面线程不响应窗口消息；改为构建完成后一次显示。
        root.update_idletasks()
        self._build_sidebar()
        self._build_main()
        self._build_right_panel()
        self._add_resize_grip(self.sidebar, "left")
        self._add_resize_grip(self.right_panel, "right")
        root.bind("<Configure>", self._on_layout_resize, add="+")
        self._update_compact_layout(w)
        bind_mousewheel(root)
        # v3.0.58 第 7 项：全局搜索 / 命令面板快捷键 Ctrl+K
        root.bind_all("<Control-k>", self._on_ctrl_k, add="+")
        root.bind_all("<Control-K>", self._on_ctrl_k, add="+")
        # 点击窗口关闭按钮不退出程序，而是收纳到系统托盘（通知区域）；退出请用「退出程序」按钮或托盘右键菜单
        root.protocol("WM_DELETE_WINDOW", self.on_minimize_to_tray)
        self._tray_hint_shown = False
        self.tray: TrayIcon | None = None
        self._poll_queue()
        self._animate_spinner()
        self._init_load()
        self._schedule_polls()
        bind_repaint_on_restore(root)
        if os.environ.get("ITEXE_GUI_TOPMOST") == "1":
            try:
                root.attributes("-topmost", True)
            except Exception:  # noqa: BLE001
                pass
        show_window(root)
        self._init_tray()

    def _add_resize_grip(self, parent, side):
        grip = tk.Frame(parent, bg=C["border"], width=4, cursor="sb_h_double_arrow")
        grip.place(relx=1 if side == "left" else 0, rely=0, relheight=1,
                   anchor="ne" if side == "left" else "nw")
        grip.lift()
        grip.bind("<ButtonPress-1>", lambda e: setattr(grip, "_drag_start", (e.x_root, parent.winfo_width())))

        def drag(e):
            x, width = grip._drag_start
            width += (e.x_root - x) * (1 if side == "left" else -1)
            other = self._right_width if side == "left" and self.right_visible else self._left_width if side == "right" and self.left_visible else 0
            minimum = round((272 if side == "left" else 300) * self._layout_scale)
            maximum = min(round(440 * self._layout_scale), self.root.winfo_width() - other - round(560 * self._layout_scale))
            width = max(minimum, min(maximum, width))
            parent.configure(width=width)
            if side == "left":
                self._left_width = width
                self.root.grid_columnconfigure(0, minsize=width)
            else:
                self._right_width = width
                self.root.grid_columnconfigure(2, minsize=width)

        grip.bind("<B1-Motion>", drag)

    def _on_layout_resize(self, event):
        if event.widget is not self.root or event.width <= 1:
            return
        self._update_compact_layout(event.width)

    def _update_compact_layout(self, width):
        compact = width < self._left_width + self._right_width + round(560 * self._layout_scale)
        if compact != self._compact_layout:
            self._compact_layout = compact
            if compact and self.right_visible and self.left_visible:
                self._auto_hidden_right = True
                self._set_right_visible(False)
            elif not compact:
                if self._auto_hidden_left:
                    self._auto_hidden_left = False
                    self._set_left_visible(True)
                if self._auto_hidden_right:
                    self._auto_hidden_right = False
                    self._set_right_visible(True)

    def toggle_left_panel(self):
        self._auto_hidden_left = False
        if not self.left_visible and self.right_visible and self._compact_layout:
            self._set_right_visible(False)
        self._set_left_visible(not self.left_visible)

    def _set_left_visible(self, visible):
        self.left_visible = visible
        if self.left_visible:
            self.sidebar.grid()
            self.sidebar_border.grid()
            self.show_devices_btn.pack_forget()
        else:
            self.sidebar.grid_remove()
            self.sidebar_border.grid_remove()
            self.show_devices_btn.pack(side="left", padx=(0, 6), before=self.top_dot)
        self.root.grid_columnconfigure(0, minsize=self._left_width if self.left_visible else 0)

    def _confirm(self, title: str, message: str) -> bool:
        """确认对话框（独立成方法，便于自动化测试替换）。"""
        return bool(messagebox.askyesno(title, message, parent=self.root))

    def _confirm_remote_command(self, dev_id: str, title: str, message: str) -> bool:
        """远程命令确认：每次连接首次提示，可勾选「本次连接不再提示」；不勾选则每次提醒。"""
        key = str(dev_id or "")
        if key and key in self._remote_cmd_confirmed:
            return True
        ok, dont_ask = show_confirm_option(
            self.root, title, message, option_text="本次连接不再提示",
            confirm_text="执行", cancel_text="取消", danger=True)
        if ok and dont_ask and key:
            self._remote_cmd_confirmed.add(key)
        return bool(ok)

    def _reset_remote_command_confirm(self, dev_id: str | None = None):
        """重连、断开或删除设备后，下一次远程命令重新要求确认。"""
        try:
            if dev_id is None:
                self._remote_cmd_confirmed.clear()
            else:
                self._remote_cmd_confirmed.discard(str(dev_id))
        except Exception:  # noqa: BLE001
            pass

    def _save_ui_state(self):
        """保存界面偏好（当前设备 + 隐藏思考开关 + 命令行历史 + 最近报告导出位置）到 ui_state.json。"""
        try:
            data = load_json(UI_STATE_PATH, {})
            if not isinstance(data, dict):
                data = {}
            data.update({"active_device": self.active_device_id,
                         "hide_thinking": bool(self.hide_thinking),
                         "check_collapsed": bool(getattr(self, "check_collapsed", False)),
                         "cmd_history": list(getattr(self, "cmd_history", []) or [])[-50:],
                         "theme": normalize_theme(getattr(self, "theme", "default")),
                         "last_report_export": str(getattr(self, "last_report_export", "") or "")})
            save_json(UI_STATE_PATH, data)
        except Exception:  # noqa: BLE001
            pass

    def _open_last_report_location(self):
        """在资源管理器中定位最近一次导出的报告文件。"""
        target = str(getattr(self, "last_report_export", "") or "")
        if not target:
            show_toast(self.root, "还没有导出过报告", 2400)
            return
        if not Path(target).exists():
            show_toast(self.root, f"上次导出的报告已不存在：{target}", 3200)
            return
        try:
            subprocess.Popen(["explorer", "/select,", target])
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"打开导出位置失败：{exc}", 3200)

    # ============================================================ 线程/队列
    def _post(self, fn):
        self.q.put(fn)

    def _run_async(self, fn, on_ok=None, on_err=None):
        def worker():
            try:
                res = fn()
            except Exception as exc:  # noqa: BLE001
                if on_err is not None:
                    self._post(lambda exc=exc: on_err(exc))
                else:
                    self._post(lambda exc=exc: show_toast(self.root, f"操作失败：{exc}", 4200))
                return
            if on_ok is not None:
                self._post(lambda: on_ok(res))

        threading.Thread(target=worker, daemon=True).start()

    def _poll_queue(self):
        if self._closing:
            return
        pending = None

        def flush():
            if pending is not None:
                shell, event, chunks = pending
                event = {**event, "text": "".join(chunks), "chunk_count": len(chunks)}
                self._handle_chat_event(shell, event)

        try:
            deadline = time.monotonic() + 0.012
            while time.monotonic() < deadline:
                item = self.q.get_nowait()
                try:
                    if isinstance(item, tuple):
                        shell, event = item
                        kind = event.get("type")
                        if kind in ("reasoning_delta", "assistant_delta"):
                            if pending is not None and pending[0] is shell and pending[1].get("type") == kind:
                                pending[2].append(event.get("text") or "")
                            else:
                                flush()
                                pending = (shell, event, [event.get("text") or ""])
                            continue
                        flush()
                        pending = None
                        self._handle_chat_event(shell, event)
                    else:
                        flush()
                        pending = None
                        item()
                except Exception:  # noqa: BLE001
                    self._log_exc()
        except queue.Empty:
            pass
        flush()
        try:
            self.root.after(40, self._poll_queue)
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _log_exc():
        try:
            traceback.print_exc()
        except Exception:  # noqa: BLE001
            pass

    def _register_spinner(self, lbl: tk.Label):
        if not hasattr(self, "_spinner_labels"):
            self._spinner_labels = []
        self._spinner_labels.append(lbl)

    def _animate_spinner(self):
        if self._closing:
            return
        if not hasattr(self, "_spinner_labels"):
            self._spinner_labels = []
        if self._spinner_labels:
            self._spinner_phase = (getattr(self, "_spinner_phase", 0) + 1) % 4
            ch = "◐◓◑◒"[self._spinner_phase]
            alive = []
            for lbl in self._spinner_labels:
                try:
                    if lbl.winfo_exists():
                        lbl.configure(text=ch)
                        alive.append(lbl)
                except Exception:  # noqa: BLE001
                    pass
            self._spinner_labels = alive
        try:
            self.root.after(360, self._animate_spinner)
        except Exception:  # noqa: BLE001
            pass

    def _polls_should_pause(self) -> bool:
        """窗口收纳到托盘（withdrawn）或最小化（iconic）时暂停设备/方案轮询。"""
        try:
            return str(self.root.state()) in ("withdrawn", "iconic")
        except Exception:  # noqa: BLE001
            return False

    def _schedule_polls(self):
        self._polls_paused = False

        def poll_fixes():
            if self._closing:
                return
            if self._polls_should_pause():
                self._polls_paused = True
            else:
                try:
                    self.refresh_fixes(force=bool(getattr(self, "_polls_paused", False)))
                except Exception:  # noqa: BLE001
                    pass
                self._polls_paused = False
            self.root.after(2500, poll_fixes)

        def poll_devices():
            if self._closing:
                return
            if self._polls_should_pause():
                self._polls_paused = True
            elif self.devices:
                try:
                    self.refresh_devices(True)
                except Exception:  # noqa: BLE001
                    pass
            self.root.after(5000, poll_devices)

        self.root.after(2500, poll_fixes)
        self.root.after(5000, poll_devices)

    # ============================================================ 初始化数据
    def _init_load(self):
        def work():
            config = state.get_config()
            try:
                # v3.0.54：按上次选中的主机读取该主机独立的 AI 诊断对话历史
                history_view = state.get_display_history(200, device_id=self.active_device_id or "local")
            except Exception:  # noqa: BLE001
                history_view = {}
            try:
                recovery = get_recovery_notes()
            except Exception:  # noqa: BLE001
                recovery = []
            return {"status": local_status(config), "config": config, "modules": list(checks.CHECK_MODULES),
                    "history": history_view, "recovery": recovery}

        def done(data):
            self.status = data["status"]
            self.config = data["config"]
            self.modules = data["modules"]
            self.apply_config()
            self._device_visual_sig = self._device_visual_payload()
            self.update_topbar()
            self.render_devices()
            self.render_check_list()
            self.load_check_summary()
            self._restore_display_history(data.get("history") or {})
            self._show_recovery_notices(data.get("recovery") or [])
            self.refresh_devices(True)
            self.refresh_fixes(force=True)
            self.ready = True

        self._run_async(work, done)

    def _restore_display_history(self, payload: dict):
        """启动时恢复展示上次对话（仅文字），并提示「新会话」可清空。"""
        data = payload if isinstance(payload, dict) else {}
        messages = [m for m in (data.get("messages") or [])
                    if isinstance(m, dict) and str(m.get("text") or "").strip()
                    and m.get("role") in ("user", "assistant")]
        if not messages:
            return
        self._feed_clear()
        try:
            self.feed_scroll.locked = False
        except Exception:  # noqa: BLE001
            pass
        total = int(data.get("total") or len(messages))
        trunc = "，仅展示最近部分" if data.get("truncated") else ""
        banner = tk.Frame(self.feed, bg=C["blue_bg"], highlightbackground=C["blue_border"], highlightthickness=1)
        inner = tk.Frame(banner, bg=C["blue_bg"])
        inner.pack(fill="x", padx=12, pady=8)
        tk.Label(inner, text=f"已恢复上次对话（共 {total} 条消息{trunc}）· 点击顶部「AI诊断」旁的「新会话」可清空当前对话并重新开始",
                 bg=C["blue_bg"], fg=C["blue_text"], font=F(8.8, "bold"), anchor="w", justify="left",
                 wraplength=620).pack(fill="x")
        banner.pack(fill="x", padx=22, pady=(10, 2))
        for msg in messages:
            text = str(msg.get("text") or "").strip()
            if msg.get("role") == "user":
                self._add_user_message(text, [])
            else:
                self._add_history_assistant(text)
        self._restored_history_count = len(messages)
        for delay in (80, 260):
            try:
                self.root.after(delay, self.feed_scroll.scroll_to_bottom)
            except Exception:  # noqa: BLE001
                pass

    def reload_chat_history(self, device_id: str = ""):
        """v3.0.54：加载指定主机独立的 AI 诊断对话历史并刷新消息流（无历史则显示欢迎页）。"""
        did = str(device_id or self.active_device_id or "local")
        self._chat_history_seq = int(getattr(self, "_chat_history_seq", 0)) + 1
        seq = self._chat_history_seq
        # 先清空上一台主机的消息流并显示欢迎页，再异步加载新主机的独立历史，避免短暂残留或误用上一台主机内容
        self.render_welcome()

        def work():
            try:
                return state.get_display_history(200, device_id=did)
            except Exception:  # noqa: BLE001
                return {}

        def done(payload):
            if (seq != getattr(self, "_chat_history_seq", 0)
                    or did != self.active_device_id or self.busy):
                return
            data = payload if isinstance(payload, dict) else {}
            messages = [m for m in (data.get("messages") or [])
                        if isinstance(m, dict) and str(m.get("text") or "").strip()
                        and m.get("role") in ("user", "assistant")]
            if messages:
                self._restore_display_history(data)
            else:
                self.render_welcome()

        self._run_async(work, done)

    def _add_history_assistant(self, text: str):
        outer = tk.Frame(self.feed, bg=C["bg"])
        head = tk.Frame(outer, bg=C["bg"])
        head.pack(fill="x")
        av = tk.Canvas(head, width=26, height=26, bg=C["bg"], highlightthickness=0, bd=0)
        av.pack(side="left")
        draw_brand_logo(av, 1, 1, 24)
        av.bind("<Double-Button-1>", lambda _e: self.show_developer_info())
        tk.Label(head, text=APP_TITLE, bg=C["bg"], fg=C["text"], font=F(9.8, "bold")).pack(side="left", padx=(7, 8))
        # v3.0.34：历史回答与实时最终回答统一为白色圆角卡片
        card = RoundedBox(outer, bg=C["panel"], border=C["border"], radius=12, inset=5)
        card.pack(fill="x", pady=(6, 0))
        md = MarkdownText(card.body, base_size=10, bg=C["panel"])
        md.pack(fill="x", padx=11, pady=8)
        try:
            md.render(text)
        except Exception:  # noqa: BLE001
            tk.Label(card.body, text=text, bg=C["panel"], fg=C["text"], font=F(10), anchor="w", justify="left",
                     wraplength=620).pack(fill="x", padx=11, pady=8)
        self.feed_append(outer)

    def _show_recovery_notices(self, notes):
        if not isinstance(notes, list) or not notes:
            return
        cleaned = [n for n in notes if isinstance(n, dict)]
        if not cleaned:
            return
        lines = []
        for n in cleaned[-5:]:
            kind = str(n.get("kind") or "corrupt")
            fname = str(n.get("file") or "")
            detail = str(n.get("detail") or "")
            stamp = str(n.get("time") or "")
            if kind == "interrupted":
                lines.append(f"· {stamp} 执行中断恢复：{detail or fname}")
            else:
                lines.append(f"· {stamp} 数据文件 {fname} 损坏已隔离：{detail or '已另存为 .corrupt 备份，原记录从空白恢复'}")
        if len(cleaned) > 5:
            lines.insert(0, f"… 另有 {len(cleaned) - 5} 条更早的恢复提示")
        text = "\n".join(lines)
        show_toast(self.root, f"检测到数据恢复提示（{len(cleaned)} 条）：部分数据已隔离或重置，详见 data_recovery.json", 6000)
        try:
            parent = self.feed
            box = tk.Frame(parent, bg=C["amber_bg"], highlightbackground=C["amber_border"], highlightthickness=1)
            inner = tk.Frame(box, bg=C["amber_bg"])
            inner.pack(fill="x", padx=12, pady=8)
            row = tk.Frame(inner, bg=C["amber_bg"])
            row.pack(fill="x")
            tk.Label(row, text=f"⚠ 数据恢复提示（{len(cleaned)} 条）", bg=C["amber_bg"], fg=C["amber_text"],
                     font=F(9, "bold")).pack(side="left")
            PillButton(row, "我知道了", command=lambda b=box: self._dismiss_recovery_notices(b), bg="#ffffff",
                       fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"], font=F(8.2),
                       padx=9, pady=3, radius=8).pack(side="right")
            tk.Label(inner, text=text, bg=C["amber_bg"], fg=C["amber_text"], font=F(8.4), anchor="w",
                     justify="left", wraplength=620).pack(fill="x", pady=(4, 0))
            kids = parent.winfo_children()
            if kids:
                box.pack(fill="x", padx=22, pady=(10, 2), before=kids[0])
            else:
                box.pack(fill="x", padx=22, pady=(10, 2))
            self._recovery_notice_box = box
        except Exception:  # noqa: BLE001
            pass

    def _dismiss_recovery_notices(self, box=None):
        target = box or getattr(self, "_recovery_notice_box", None)
        if target is not None:
            try:
                target.destroy()
            except Exception:  # noqa: BLE001
                pass
        self._recovery_notice_box = None
        try:
            clear_recovery_notes()
        except Exception:  # noqa: BLE001
            pass

    # ============================================================ 左栏：侧边栏
    def _build_sidebar(self):
        root = self.root
        side = tk.Frame(root, bg=C["side"], width=self._left_width)
        side.grid(row=0, column=0, sticky="nsew")
        side.pack_propagate(False)
        self.sidebar = side
        border = tk.Frame(root, bg=C["border"], width=1)
        border.grid(row=0, column=0, sticky="nse")
        self.sidebar_border = border

        # 品牌
        brand = tk.Frame(side, bg=C["side"])
        brand.pack(fill="x", padx=14, pady=(12, 7))
        logo = tk.Canvas(brand, width=40, height=40, bg=C["side"], highlightthickness=0, bd=0)
        logo.pack(side="left")
        draw_brand_logo(logo, 1, 1, 38)
        self.brand_logo = logo
        logo.bind("<Double-Button-1>", lambda _e: self.show_developer_info())
        tb = tk.Frame(brand, bg=C["side"])
        tb.pack(side="left", padx=(9, 0))
        tk.Label(tb, text=APP_TITLE, bg=C["side"], fg=C["text"], font=F(12, "bold")).pack(anchor="w")
        tk.Label(tb, text="AI 故障诊断 · 本机与远程协助", bg=C["side"], fg=C["muted"], font=F(8)).pack(anchor="w")
        link_label(brand, "‹", self.toggle_left_panel, bg=C["side"], font=F(13, "bold")).pack(side="right")

        # 诊断设备
        dev_box = tk.Frame(side, bg=C["side"])
        dev_box.pack(fill="x", padx=14)
        head = tk.Frame(dev_box, bg=C["side"])
        head.pack(fill="x", pady=(2, 5))
        tk.Label(head, text="诊断设备", bg=C["side"], fg=C["text2"], font=F(9.5, "bold")).pack(side="left")
        self.device_count_lbl = tk.Label(head, text="1 台", bg=C["side"], fg=C["faint"], font=F(8.5))
        self.device_count_lbl.pack(side="right")
        # 设备搜索框：圆角输入框 + 线性放大镜图标（按名称 / IP / 主机名 / 备注 / MAC 等关键字过滤）
        self.search_box = RoundedBox(dev_box, bg="#ffffff", border=C["border"], radius=11, inset=4)
        self.search_box.pack(fill="x", pady=(0, 4))
        search_box = self.search_box.body
        search_icon = tk.Canvas(search_box, width=14, height=14, bg="#ffffff", highlightthickness=0, bd=0)
        search_icon.pack(side="left", padx=(6, 0))
        search_icon.create_oval(2, 2, 9.8, 9.8, outline=C["faint"], width=1.5)
        search_icon.create_line(8.8, 8.8, 12.4, 12.4, fill=C["faint"], width=1.6, capstyle="round")
        self.device_search_var = tk.StringVar(master=root, value="")
        self.device_search_var.trace_add("write", lambda *_: self._on_device_search_changed())
        self.device_search_entry = tk.Entry(search_box, textvariable=self.device_search_var, bg="#ffffff",
                                           fg=C["text"], relief="flat", bd=0, highlightthickness=0,
                                           insertbackground=C["text"], font=F(9))
        self.device_search_entry.pack(side="left", fill="x", expand=True, padx=(5, 2), pady=5)
        self.device_search_entry.bind("<FocusIn>", lambda _e: self.search_box.set_border(C["dark"]))
        self.device_search_entry.bind("<FocusOut>", lambda _e: self.search_box.set_border(C["border"]))
        self._search_hint = tk.Label(search_box, text="搜索名称 / IP / 主机名 / MAC", bg="#ffffff",
                                     fg=C["faint"], font=F(8.5), cursor="xterm")
        self._search_hint.place(x=26, rely=0.5, anchor="w")
        self._search_hint.bind("<Button-1>", lambda _e: self.device_search_entry.focus_set())
        link_label(search_box, "✕", self.clear_device_search, bg="#ffffff", fg=C["faint"],
                   font=F(8.3)).pack(side="right", padx=(0, 5))
        # 分组筛选（圆角下拉）+ 分组管理（圆角按钮）
        gf_row = tk.Frame(dev_box, bg=C["side"])
        gf_row.pack(fill="x", pady=(0, 3))
        self._group_filter_combo = RoundedSelect(gf_row, values=["全部分组"], command=self._on_group_filter_selected,
                                                width=150, height=32, radius=11, font=F(8.8))
        self._group_filter_combo.pack(side="left", fill="x", expand=True)
        self._group_filter_combo.current(0)
        PillButton(gf_row, "管理分组", command=self.open_group_dialog, bg="#ffffff", fg=C["text2"],
                   hover_bg=C["hover"], border=C["border"], font=F(8.4), padx=9, pady=4, width=70, height=32,
                   radius=10).pack(side="left", padx=(6, 0))
        self.device_scroll = ScrollFrame(dev_box, bg=C["side"])
        self.device_scroll.canvas.configure(height=110)
        self.device_scroll.pack(fill="x")
        self.device_list = self.device_scroll.body

        def fit_devices(_event=None):
            height = max(85, min(self.root.winfo_height() // 3, self.device_list.winfo_reqheight()))
            if int(self.device_scroll.canvas.cget("height")) != height:
                self.device_scroll.canvas.configure(height=height)

        self.device_list.bind("<Configure>", fit_devices, add="+")
        root.bind("<Configure>", lambda e: fit_devices() if e.widget is root else None, add="+")
        PillButton(dev_box, "＋ 连接其他电脑", command=self.open_connect_dialog, bg="#ffffff", fg=C["text2"],
                   hover_bg=C["hover"], border=C["border_strong"], font=F(9.5, "bold"),
                   padx=10, pady=6, width=242, radius=10).pack(pady=(5, 2))

        # 底部按钮：先以 side="bottom" 占位。pack 按添加顺序分配空间，若体检列表先 expand 占满，
        # 窗口非最大化/较矮时底部按钮会被挤出窗口；先放底部按钮后，一键体检列表会收缩并可用滚轮滚动。
        foot = tk.Frame(side, bg=C["side"])
        foot.pack(side="bottom", fill="x", padx=14, pady=(4, 6))
        # v3.0.33：「SSH 终端」按钮移至主界面「命令行」之后的页签，侧栏不再保留 SSH 终端按钮
        # v3.0.41：「导出报告」移至主界面「AI诊断」右侧，侧栏「笔记」独占一行
        rows = [("🛡 获取客户端", self.open_connect_dialog, "⚙ 模型设置", self.open_settings),
                ("📝 笔记", self.open_notes, "🧰 常用工具", self.open_tools),
                ("⏻ 退出程序", self.on_close, "🧹 清理报告记录", self.clear_report_records)]
        for r in rows:
            row = tk.Frame(foot, bg=C["side"])
            row.pack(fill="x", pady=2)
            b1 = PillButton(row, r[0], command=r[1], bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                            border=C["border_strong"], font=F(8.5, "bold"), padx=8, pady=5,
                            width=242 if r[3] is None else 118, radius=9)
            if r[3] is None:
                b1.pack(fill="x")
                if "笔记" in str(r[0]):
                    self.side_notes_btn = b1
                continue
            b1.pack(side="left")
            b2 = PillButton(row, r[2], command=r[3], bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                            border=C["border_strong"], font=F(8.5, "bold"), padx=8, pady=5, width=118, radius=9)
            b2.pack(side="left", padx=(6, 0))
            if "笔记" in str(r[0]):
                self.side_notes_btn = b1
            if "笔记" in str(r[2]):
                self.side_notes_btn = b2
            if "常用工具" in str(r[2]):
                self.side_tools_btn = b2
        # v3.0.35：远程审计入口统一收进「模型设置 → 数据维护」，主界面左下角不再保留独立按钮
        tk.Label(foot, text="🛡 只读检查 · 执行前保存快照", bg=C["side"], fg=C["faint"],
                 font=F(8)).pack(pady=(2, 0))

        # 一键体检（占满剩余高度；窗口较矮时列表内部滚动，不影响底部按钮）
        chk_box = tk.Frame(side, bg=C["side"])
        chk_box.pack(fill="both", expand=True, padx=14, pady=(5, 0))
        h2 = tk.Frame(chk_box, bg=C["side"])
        h2.pack(fill="x")
        tk.Label(h2, text="一键体检", bg=C["side"], fg=C["text2"], font=F(9.5, "bold")).pack(side="left")
        self.check_overall_lbl = tk.Label(h2, text="只读检查", bg=C["side"], fg=C["faint"], font=F(8.3))
        self.check_overall_lbl.pack(side="right")
        self.check_toggle_btn = PillButton(h2, "收起", command=self.toggle_check_collapsed, bg=C["side"],
                                           fg=C["muted"], hover_bg=C["hover"], border=C["border"],
                                           font=F(8.0), padx=7, pady=2, radius=9)
        self.check_toggle_btn.pack(side="right", padx=(0, 6))
        chips = tk.Frame(chk_box, bg=C["side"])
        chips.pack(fill="x", pady=(4, 5))
        self.cat_buttons: dict[str, PillButton] = {}
        for cat in ("全部", "常用", "系统"):
            b = PillButton(chips, cat, command=lambda c=cat: self._set_category(c),
                           bg="#ffffff" if cat == "全部" else C["side"],
                           fg=C["text"] if cat == "全部" else C["muted"],
                           hover_bg=C["hover"], border=C["border_strong"] if cat == "全部" else "",
                           font=F(8.5, "bold" if cat == "全部" else "normal"), padx=9, pady=3, radius=11)
            b.pack(side="left", padx=(0, 5))
            self.cat_buttons[cat] = b
        self.check_scroll = ScrollFrame(chk_box, bg=C["side"])
        self.check_scroll.pack(fill="both", expand=True)

    # ---- 设备相关
    def local_device(self) -> dict:
        st = self.status or {}
        return {
            "id": "local", "local": True, "hostname": st.get("hostname") or "本机",
            "os": short_os(st.get("os") or ""), "user": st.get("user") or "",
            "elevated": bool(st.get("is_admin")), "online": True, "busy": False,
        }

    def active_device(self) -> dict | None:
        if self.active_device_id == "local":
            return None
        for d in self.devices:
            if d.get("id") == self.active_device_id:
                return d
        return None

    def _active_record(self) -> dict | None:
        """完整设备记录（含配对码），供后台线程调用后端；本机返回 None。"""
        if self.active_device_id == "local":
            return None
        return devices.get_device(self.active_device_id)

    def _device_visual_payload(self) -> str:
        """设备卡片上可见字段的签名（不含 last_online_at 这类每次心跳都会变的时间戳）。

        只有当签名变化时才重建左下角设备卡片，避免在线心跳/状态轮询导致侧栏闪烁。
        """
        st = self.status or {}
        payload = {
            "local": [st.get("hostname"), st.get("os"), st.get("is_admin")],
            "filter": [self.device_search, self.device_group_filter],
            "groups": [[g.get("id"), g.get("name")] for g in self.groups],
            "remotes": [
                [d.get("id"), d.get("name"), d.get("host"), d.get("port"), d.get("os"),
                 d.get("elevated"), d.get("online"), d.get("busy"),
                 d.get("disconnected"), d.get("error_kind"),
                 d.get("group_id"), d.get("group_name"), d.get("code_type"), d.get("code_mac")]
                for d in self.devices
            ],
        }
        return json.dumps(payload, ensure_ascii=False)

    @staticmethod
    def _device_state(d: dict) -> tuple[str, str, str, str]:
        """返回 (状态标识, 状态文字, 圆点颜色, 提示文字)。"""
        if d.get("busy"):
            return "busy", "执行中…", C["blue"], ""
        if d.get("disconnected"):
            return "disconnected", "已断开", C["amber"], "已停止连接 · 点「重连」恢复"
        if d.get("online") is False:
            kind = d.get("error_kind")
            if kind == "auth":
                return "auth", "配对码已变更", C["red"], "点「重连」更新配对信息"
            if kind == "pair_denied":
                return ("pair_denied", "对方已移除信任", C["red"],
                        "对方在客户端「信任管理」中移除了本机信任 · 需对方恢复允许后点「重连」")
            return "offline", "离线", C["red"], "客户端未运行或网络不可达"
        return "online", "在线", C["green"], ""

    def set_active_device(self, device_id: str) -> bool:
        if device_id != "local" and not any(d.get("id") == device_id for d in self.devices):
            device_id = "local"
        changed = device_id != self.active_device_id
        if changed and self.busy:
            show_toast(self.root, "当前正在诊断中，请先停止生成或等待完成后再切换主机", 3200)
            return False
        self.active_device_id = device_id
        self._save_ui_state()
        self.render_devices()
        self.update_topbar()
        if changed:
            # v3.0.54：切换主机时切换为该主机自己的 AI 诊断会话与对话历史
            self._last_chat_device_id = device_id
            self.reload_chat_history(device_id)
            self.load_check_summary()
        return True

    def require_online(self) -> bool:
        dev = self.active_device()
        if not dev:
            return True
        if dev.get("disconnected"):
            show_toast(self.root, f"远程设备「{dev.get('name')}」已断开连接：请点击「重连」恢复连接", 4200)
            return False
        if dev.get("online") is False:
            kind = dev.get("error_kind")
            if kind == "auth":
                show_toast(self.root, f"远程设备「{dev.get('name')}」的配对码已变更：请点击「重连」更新配对信息", 4200)
            elif kind == "pair_denied":
                show_toast(self.root, f"对方已在客户端移除了对本机的信任（{dev.get('name')}）："
                                      "需对方在「信任管理」中恢复允许后点击「重连」", 4600)
            else:
                show_toast(self.root, f"远程设备「{dev.get('name')}」当前离线：请确认对方电脑上的客户端仍在运行，或点击「重连」重试", 4200)
            return False
        return True

    def _device_matches_filters(self, d: dict) -> bool:
        """是否满足当前分组筛选与搜索关键字（远程设备）。"""
        if self.device_group_filter != "all":
            if str((d or {}).get("group_id") or "") != self.device_group_filter:
                return False
        return devices.device_matches(d or {}, self.device_search)

    def _local_matches_filters(self) -> bool:
        """本机卡片只在「全部分组」下显示，并参与关键字搜索。"""
        if self.device_group_filter != "all":
            return False
        local = self.local_device()
        view = {
            "id": "local", "name": "本机自助", "host": local.get("hostname"),
            "hostname": local.get("hostname"), "os": local.get("os"),
            "user": local.get("user"), "port": "",
        }
        return devices.device_matches(view, self.device_search)

    def _on_device_search_changed(self):
        try:
            self.device_search = self.device_search_var.get().strip()
        except Exception:  # noqa: BLE001
            self.device_search = ""
        hint = getattr(self, "_search_hint", None)
        if hint is not None:
            try:
                if self.device_search_var.get():
                    hint.place_forget()
                else:
                    hint.place(x=26, rely=0.5, anchor="w")
            except Exception:  # noqa: BLE001
                pass
        self._device_visual_sig = self._device_visual_payload()
        self.render_devices()

    def clear_device_search(self):
        try:
            self.device_search_var.set("")
        except Exception:  # noqa: BLE001
            pass

    def _sync_group_filter_values(self):
        """同步分组下拉框：全部分组 / 未分组 / 各分组（带设备数量）。"""
        combo = getattr(self, "_group_filter_combo", None)
        choices: list[tuple[str, str]] = [("all", "全部分组")]
        counts: dict[str, int] = {}
        for d in self.devices:
            gid = str(d.get("group_id") or "")
            counts[gid] = counts.get(gid, 0) + 1
        choices.append(("", f"未分组 ({counts.get('', 0)})"))
        for g in self.groups:
            gid = str(g.get("id") or "")
            choices.append((gid, f"{g.get('name')} ({counts.get(gid, 0)})"))
        if self.device_group_filter != "all" and not any(cid == self.device_group_filter for cid, _ in choices):
            self.device_group_filter = "all"
        self._group_choices = choices
        if combo is None:
            return
        try:
            ids = [cid for cid, _ in choices]
            idx = ids.index(self.device_group_filter) if self.device_group_filter in ids else 0
            combo.set_values([label for _, label in choices], idx)
        except Exception:  # noqa: BLE001
            pass

    def _on_group_filter_selected(self, _event=None):
        combo = getattr(self, "_group_filter_combo", None)
        if combo is None:
            return
        try:
            idx = int(combo.current())
        except Exception:  # noqa: BLE001
            idx = 0
        if 0 <= idx < len(self._group_choices):
            self.device_group_filter = self._group_choices[idx][0]
        self._device_visual_sig = self._device_visual_payload()
        self.render_devices()

    def set_device_group_filter(self, group_id: str):
        """切换分组筛选：\"all\" 全部 / \"\" 未分组 / 分组 id。"""
        self.device_group_filter = "all" if group_id is None else str(group_id)
        self._device_visual_sig = self._device_visual_payload()
        self.render_devices()

    def _assign_device_group(self, device_id: str, group_id: str) -> bool:
        """把设备移入指定分组（group_id 为空字符串表示移出到未分组）。"""
        did = str(device_id or "")
        gid = str(group_id or "")
        dev = next((d for d in self.devices if d.get("id") == did), None)
        try:
            entry = devices.set_device_group(did, gid)
        except ValueError as exc:
            show_toast(self.root, str(exc), 3400)
            return False
        if entry is None:
            show_toast(self.root, "设备不存在或已被删除", 3200)
            return False
        self.devices = [entry if d.get("id") == did else d for d in self.devices]
        self.last_devices_json = ""
        self._device_visual_sig = self._device_visual_payload()
        self.render_devices()
        self.refresh_devices(False, force=True)
        name = (dev or {}).get("name") or entry.get("name") or ""
        target = f"「{entry.get('group_name')}」" if entry.get("group_name") else "「未分组」"
        show_toast(self.root, f"已将设备「{name}」移到{target}", 2600)
        return True

    def create_group(self, name: str) -> dict | None:
        try:
            group = devices.create_group(name)
        except ValueError as exc:
            show_toast(self.root, str(exc), 3400)
            return None
        self.groups = devices.list_groups()
        self.last_devices_json = ""
        self.render_devices()
        self.refresh_devices(False, force=True)
        show_toast(self.root, f"已创建分组「{group['name']}」", 2600)
        return group

    def rename_group(self, group_id: str, name: str) -> dict | None:
        try:
            group = devices.rename_group(str(group_id or ""), name)
        except ValueError as exc:
            show_toast(self.root, str(exc), 3400)
            return None
        if group is None:
            show_toast(self.root, "分组不存在或已被删除", 3200)
            return None
        self.groups = devices.list_groups()
        self.last_devices_json = ""
        self.render_devices()
        self.refresh_devices(False, force=True)
        show_toast(self.root, f"已将分组重命名为「{group['name']}」", 2600)
        return group

    def delete_group(self, group_id: str) -> bool:
        gid = str(group_id or "")
        if not devices.delete_group(gid):
            show_toast(self.root, "分组不存在或已被删除", 3200)
            return False
        self.groups = devices.list_groups()
        if self.device_group_filter == gid:
            self.device_group_filter = "all"
        self.last_devices_json = ""
        self.render_devices()
        self.refresh_devices(False, force=True)
        show_toast(self.root, "已删除分组（组内设备已移到「未分组」，设备记录保留）", 3000)
        return True

    def _close_group_popup(self):
        win = getattr(self, "_group_popup", None)
        self._group_popup = None
        bind = getattr(self, "_group_popup_bind", None)
        self._group_popup_bind = None
        if bind:
            try:
                self.root.unbind("<Button-1>", bind)
            except Exception:  # noqa: BLE001
                pass
        if win is not None:
            try:
                win.destroy()
            except Exception:  # noqa: BLE001
                pass

    def _open_device_group_menu(self, dev: dict):
        """设备卡片「分组」：弹出圆角自绘分组菜单，点击即把设备加入对应分组。"""
        did = str(dev.get("id") or "")
        cur = str(dev.get("group_id") or "")
        self._close_group_popup()
        groups = list(self.groups)
        rows_n = 2 + len(groups)
        seps = 2 if groups else 1
        width = 236
        height = 36 + rows_n * 31 + seps * 9
        pop = RoundedCardWindow(self.root, "设备分组", width, height, bg=C["panel"],
                                border=C["border_strong"], radius=14, margin=6)
        body = tk.Frame(pop.body, bg=C["panel"])
        body.pack(fill="both", expand=True, padx=10, pady=8)
        tk.Label(body, text="移动到分组", bg=C["panel"], fg=C["muted"], font=F(8.2, "bold"),
                 anchor="w").pack(fill="x", padx=8, pady=(0, 2))

        def add_row(text: str, *, selected: bool = False, fg=C["text"], bold: bool = False, cmd=None):
            row = tk.Frame(body, bg=C["panel"], cursor="hand2")
            row.pack(fill="x")
            mark = tk.Label(row, text=("✓" if selected else ""), width=2, bg=C["panel"], fg=C["green"],
                            font=F(9, "bold"))
            mark.pack(side="left", padx=(6, 0), pady=6)
            lbl = tk.Label(row, text=text, bg=C["panel"], fg=fg, font=F(9, "bold" if bold else "normal"),
                           anchor="w")
            lbl.pack(side="left", padx=(2, 8), pady=6, fill="x", expand=True)

            def on_enter(_e=None):
                for x in (row, mark, lbl):
                    x.configure(bg=C["hover"])

            def on_leave(_e=None):
                for x in (row, mark, lbl):
                    x.configure(bg=C["panel"])

            def on_click(_e=None):
                self._close_group_popup()
                if cmd is not None:
                    cmd()

            for x in (row, mark, lbl):
                x.bind("<Enter>", on_enter)
                x.bind("<Leave>", on_leave)
                x.bind("<Button-1>", on_click)

        add_row("未分组", selected=(cur == ""), cmd=lambda: self._assign_device_group(did, ""))
        if groups:
            tk.Frame(body, bg=C["border"], height=1).pack(fill="x", pady=4, padx=4)
            for g in groups:
                gid = str(g.get("id") or "")
                name = str(g.get("name") or "")
                disp = name if len(name) <= 14 else name[:13] + "…"
                add_row(disp, selected=(gid == cur), cmd=lambda gid=gid: self._assign_device_group(did, gid))
        tk.Frame(body, bg=C["border"], height=1).pack(fill="x", pady=4, padx=4)
        add_row("＋ 管理分组…", fg=C["green_text"], bold=True, cmd=self.open_group_dialog)

        self._group_popup = pop
        try:
            pop.bind("<Escape>", lambda _e: self._close_group_popup())
        except Exception:  # noqa: BLE001
            pass
        try:
            px, py = self.root.winfo_pointerx(), self.root.winfo_pointery()
        except Exception:  # noqa: BLE001
            px, py = 200, 200
        pop.show_at(px - 16, py + 4)
        try:
            pop.focus_force()
        except Exception:  # noqa: BLE001
            pass

        def outside(_e=None):
            self._close_group_popup()

        try:
            self._group_popup_bind = self.root.bind("<Button-1>", outside, add="+")
        except Exception:  # noqa: BLE001
            pass

    def open_group_dialog(self):
        """设备分组管理窗口：新建 / 重命名 / 删除分组（圆角卡片窗口）。"""
        cur = getattr(self, "_group_dialog", None)
        if cur is not None:
            try:
                if cur.winfo_exists():
                    cur.lift()
                    cur.focus_force()
                    return cur
            except Exception:  # noqa: BLE001
                pass
            self._group_dialog = None
        dlg = RoundedCardWindow(self.root, "设备分组管理", 520, 520, bg=C["panel"],
                                border=C["border"], radius=16, margin=6)
        self._group_dialog = dlg
        try:
            dlg.transient(self.root)
        except Exception:  # noqa: BLE001
            pass
        apply_window_icon(dlg)
        dlg.enable_close_shortcut(lambda: self._close_group_dialog(dlg))
        body = tk.Frame(dlg.body, bg=C["panel"])
        body.pack(fill="both", expand=True, padx=20, pady=16)
        head = tk.Frame(body, bg=C["panel"])
        head.pack(fill="x")
        dlg.enable_drag(head)
        icon = tk.Canvas(head, width=34, height=34, bg=C["panel"], highlightthickness=0, bd=0)
        icon.pack(side="left")
        round_rect(icon, 1, 1, 32, 32, 9, fill=C["green_bg"], outline=C["green_bg"])
        icon.create_text(17, 17, text="🏷", font=FE(12), fill=C["green_text"])
        dlg.enable_drag(icon)
        title_box = tk.Frame(head, bg=C["panel"])
        title_box.pack(side="left", padx=(9, 0))
        dlg.enable_drag(title_box)
        t1 = tk.Label(title_box, text="设备分组管理", bg=C["panel"], fg=C["text"], font=F(12.5, "bold"))
        t1.pack(anchor="w")
        dlg.enable_drag(t1)
        t2 = tk.Label(title_box, text="让设备卡片更整洁，分组会显示在状态前面", bg=C["panel"], fg=C["muted"],
                      font=F(8.2))
        t2.pack(anchor="w")
        dlg.enable_drag(t2)
        PillButton(head, "✕", command=lambda: self._close_group_dialog(dlg), bg=C["panel"], fg=C["muted"],
                   hover_bg=C["hover"], border="", font=F(10), padx=8, pady=4, width=32, height=32,
                   radius=16).pack(side="right")
        tk.Label(body, text="在设备卡片上点「分组」即可把设备加入对应分组；删除分组不会删除设备（组内设备移到「未分组」）。",
                 bg=C["panel"], fg=C["muted"], font=F(8.6), justify="left", wraplength=450).pack(anchor="w", pady=(8, 10))

        new_row = tk.Frame(body, bg=C["panel"])
        new_row.pack(fill="x", pady=(0, 8))
        name_box = RoundedBox(new_row, bg="#fbfcfd", border=C["border"], radius=10, inset=5)
        name_box.pack(side="left", fill="x", expand=True)
        e_name = tk.Entry(name_box.body, bg="#fbfcfd", fg=C["text"], relief="flat", highlightthickness=0,
                          insertbackground=C["text"], font=F(10))
        e_name.pack(fill="x", padx=8, pady=6)
        e_name.bind("<FocusIn>", lambda _e: name_box.set_border(C["dark"]))
        e_name.bind("<FocusOut>", lambda _e: name_box.set_border(C["border"]))
        rename_target = {"id": ""}
        btn_add = PillButton(new_row, "新建分组", command=lambda: do_submit(), bg=C["dark"], fg="#ffffff",
                             hover_bg=C["dark_hover"], font=F(9, "bold"), padx=13, pady=7, radius=11)
        btn_add.pack(side="left", padx=(8, 0))
        cancel_rename = PillButton(new_row, "取消", command=lambda: reset_rename(), bg="#ffffff", fg=C["muted"],
                                   hover_bg=C["hover"], border=C["border"], font=F(8.5), padx=9, pady=7,
                                   radius=11)
        err_lbl = tk.Label(body, text="", bg=C["panel"], fg=C["red_text"], font=F(8.6), anchor="w", justify="left")

        def show_err(msg: str):
            if msg:
                err_lbl.configure(text=msg)
                err_lbl.pack(fill="x", pady=(0, 4), before=list_scroll)
            else:
                err_lbl.pack_forget()

        def reset_rename():
            rename_target["id"] = ""
            try:
                btn_add.set_text("新建分组")
                cancel_rename.pack_forget()
                show_err("")
            except Exception:  # noqa: BLE001
                pass

        def start_rename(gid: str, nm: str):
            rename_target["id"] = gid
            e_name.delete(0, "end")
            e_name.insert(0, nm)
            btn_add.set_text("保存重命名")
            cancel_rename.pack(side="left", padx=(6, 0))
            show_err("")
            e_name.focus_set()
            e_name.icursor("end")

        list_scroll = ScrollFrame(body, bg=C["panel"])
        list_scroll.pack(fill="both", expand=True)
        list_box = list_scroll.body

        def rebuild():
            for w in list_box.winfo_children():
                w.destroy()
            groups = devices.list_groups()
            counts: dict[str, int] = {}
            for d in self.devices:
                gid = str(d.get("group_id") or "")
                counts[gid] = counts.get(gid, 0) + 1
            if not groups:
                empty = tk.Frame(list_box, bg=C["panel"])
                empty.pack(fill="x", pady=14)
                tk.Label(empty, text="还没有分组", bg=C["panel"], fg=C["text2"], font=F(10, "bold")).pack()
                tk.Label(empty, text="在上方输入分组名称，点「新建分组」创建第一个分组。",
                         bg=C["panel"], fg=C["faint"], font=F(8.6)).pack(pady=(4, 0))
                return
            for g in groups:
                gid = str(g.get("id") or "")
                card = RoundedBox(list_box, bg="#fafafb", border=C["border"], radius=10, inset=5)
                card.pack(fill="x", pady=3, padx=2)
                row_in = tk.Frame(card.body, bg="#fafafb")
                row_in.pack(fill="x", padx=10, pady=6)
                del_btn = PillButton(row_in, "删除", command=lambda g=g: do_delete(g), bg="#ffffff",
                                     fg=C["red_text"], hover_bg=C["red_bg"], border=C["border"],
                                     hover_border=C["red_border"], font=F(8.2), padx=8, pady=3, radius=8)
                del_btn.pack(side="right")
                ren_btn = PillButton(row_in, "重命名",
                                     command=lambda g=g: start_rename(str(g.get("id") or ""), str(g.get("name") or "")),
                                     bg="#ffffff", fg=C["text2"], hover_bg=C["hover"], border=C["border"],
                                     hover_border=C["border_strong"], font=F(8.2), padx=8, pady=3, radius=8)
                ren_btn.pack(side="right", padx=(0, 6))
                tk.Label(row_in, text=f"{counts.get(gid, 0)} 台", bg="#fafafb", fg=C["faint"],
                         font=F(8.3)).pack(side="right", padx=(0, 10))
                tk.Label(row_in, text=str(g.get("name") or ""), bg="#fafafb", fg=C["text"],
                         font=F(9.5, "bold")).pack(side="left")

        def do_submit():
            name = e_name.get().strip()
            if rename_target["id"]:
                gid = rename_target["id"]
                try:
                    group = devices.rename_group(gid, name)
                except ValueError as exc:
                    show_err(str(exc))
                    return
                if group is None:
                    show_err("分组不存在或已被删除")
                    reset_rename()
                    rebuild()
                    return
                self.groups = devices.list_groups()
                self.last_devices_json = ""
                reset_rename()
                e_name.delete(0, "end")
                show_err("")
                rebuild()
                self.render_devices()
                self.refresh_devices(False, force=True)
                show_toast(self.root, f"已将分组重命名为「{group['name']}」", 2600)
                return
            try:
                group = devices.create_group(name)
            except ValueError as exc:
                show_err(str(exc))
                return
            e_name.delete(0, "end")
            show_err("")
            self.groups = devices.list_groups()
            self.last_devices_json = ""
            rebuild()
            self.render_devices()
            self.refresh_devices(False, force=True)
            show_toast(self.root, f"已创建分组「{group['name']}」", 2600)

        def do_delete(group: dict):
            nm = str(group.get("name") or "")
            try:
                ok = messagebox.askyesno("删除分组", f"删除分组「{nm}」？\n组内设备会移到「未分组」，不会删除设备记录。",
                                         parent=dlg)
            except Exception:  # noqa: BLE001
                ok = False
            if not ok:
                return
            if not devices.delete_group(str(group.get("id") or "")):
                show_err("分组不存在或已被删除")
                rebuild()
                return
            self.groups = devices.list_groups()
            if self.device_group_filter == str(group.get("id") or ""):
                self.device_group_filter = "all"
            self.last_devices_json = ""
            if rename_target["id"] == str(group.get("id") or ""):
                reset_rename()
            rebuild()
            self.render_devices()
            self.refresh_devices(False, force=True)
            show_toast(self.root, "已删除分组（组内设备已移到「未分组」，设备记录保留）", 3000)

        e_name.bind("<Return>", lambda _e: (do_submit(), "break")[1])
        dlg.protocol("WM_DELETE_WINDOW", lambda: self._close_group_dialog(dlg))
        dlg.bind("<Escape>", lambda _e: self._close_group_dialog(dlg))
        rebuild()
        dlg.show_centered(self.root)
        try:
            e_name.focus_set()
        except Exception:  # noqa: BLE001
            pass
        return dlg

    def _close_group_dialog(self, dlg=None):
        target = dlg or getattr(self, "_group_dialog", None)
        if target is None:
            try:
                target = self.root.grab_current()
            except Exception:  # noqa: BLE001
                target = None
        if target is None:
            return
        if getattr(self, "_group_dialog", None) is target:
            self._group_dialog = None
        try:
            target.destroy()
        except Exception:  # noqa: BLE001
            pass

    def render_devices(self):
        box = self.device_list
        for w in box.winfo_children():
            w.destroy()
        self._sync_group_filter_values()
        show_local = self._local_matches_filters()
        visible = [d for d in self.devices if self._device_matches_filters(d)]
        if show_local:
            local = self.local_device()
            self._make_device_card(
                box, did="local", title="本机自助", tag="当前本机", tag_bg=C["green_bg"], tag_fg=C["green_text"],
                host=local["hostname"], meta=f"{local['os']} · {'管理员' if local['elevated'] else '标准用户'}",
                dot=C["green"], active=self.active_device_id == "local", state="online",
            )
        for d in visible:
            key, state_text, dot, hint = self._device_state(d)
            sbg, sfg = STATE_STYLES.get(key, (C["gray_bg"], C["gray_text"]))
            meta = f"{compact_os(d.get('os') or '')} · {'管理员' if d.get('elevated') else '标准用户'}"
            self._make_device_card(
                box, did=d["id"], title=str(d.get("name") or d.get("host")),
                tag=state_text, tag_bg=sbg, tag_fg=sfg,
                host=f"{d.get('host')}:{d.get('port')}",
                meta=meta, hint=hint, code_hint=devices.code_type_hint(d),
                group_name=str(d.get("group_name") or ""), transport=str(d.get("transport") or ""),
                dot=dot, active=self.active_device_id == d["id"], remote=d, state=key,
            )
        filtering = bool(self.device_search.strip()) or self.device_group_filter != "all"
        if not show_local and not visible:
            msg = "没有匹配的设备" if filtering else "暂无远程设备"
            tk.Label(box, text=msg, bg=C["side"], fg=C["faint"], font=F(8.6)).pack(pady=(10, 6))
        total = len(visible) + (1 if show_local else 0)
        self.device_count_lbl.configure(text=(f"匹配 {total} 台" if filtering else f"{total} 台"))

    def _make_device_card(self, parent, *, did, title, tag, tag_bg, tag_fg, host, meta, dot,
                          active, remote=None, hint="", state="online", code_hint="", group_name="",
                          transport=""):
        active_ok = active and state in ("online", "busy")
        active_bad = active and state in ("offline", "auth", "pair_denied")
        active_warn = active and state == "disconnected"
        bg = "#f6fefb" if active_ok else C["panel"]
        if active_ok:
            border = C["green_border"]
        elif active_bad:
            border = C["red_border"]
        elif active_warn:
            border = C["amber_border"]
        else:
            border = C["border"]
        card = tk.Frame(parent, bg=bg, highlightbackground=border, highlightthickness=1)
        card.pack(fill="x", pady=3)
        inner = tk.Frame(card, bg=bg)
        inner.pack(fill="x", padx=10, pady=8)
        row1 = tk.Frame(inner, bg=bg)
        row1.pack(fill="x")
        # 状态徽标与分组标签先按右侧布局占位：分组紧挨在「在线」等状态前面，始终可见且不被长系统名截断
        tk.Label(row1, text=tag, bg=tag_bg, fg=tag_fg, font=F(8.2, "bold"), padx=7, pady=2).pack(side="right")
        if group_name:
            gname = group_name if len(group_name) <= 12 else group_name[:11] + "…"
            tk.Label(row1, text=f"分组：{gname}", bg=C["green_bg"], fg=C["green_text"],
                     font=F(7.8, "bold"), padx=7, pady=2).pack(side="right", padx=(0, 5))
        transport_text = devices.transport_label(transport)
        if transport_text:
            t_bg = C["amber_bg"] if transport == "v2" else C["green_bg"]
            t_fg = C["amber_text"] if transport == "v2" else C["green_text"]
            tk.Label(row1, text=transport_text, bg=t_bg, fg=t_fg,
                     font=F(7.8, "bold"), padx=7, pady=2).pack(side="right", padx=(0, 5))
        tk.Label(row1, text="●", bg=bg, fg=dot, font=F(9)).pack(side="left")
        tk.Label(row1, text=title, bg=bg, fg=C["text"], font=F(10, "bold"), anchor="w").pack(side="left", padx=(4, 0))
        tk.Label(inner, text=host, bg=bg, fg=C["text2"], font=F(9), anchor="w").pack(fill="x", pady=(2, 0))
        tk.Label(inner, text=meta, bg=bg, fg=C["muted"], font=F(8), anchor="w").pack(fill="x")
        if code_hint:
            tk.Label(inner, text=code_hint, bg=bg, fg=C["blue_text"] if "MAC" in code_hint else C["faint"],
                     font=F(7.8), anchor="w").pack(fill="x", pady=(1, 0))
        if hint:
            tk.Label(inner, text=hint, bg=bg, fg=dot, font=F(7.8), anchor="w").pack(fill="x", pady=(1, 0))
        action_widgets = set()
        if remote is not None:
            acts = tk.Frame(inner, bg=bg)
            acts.pack(fill="x", pady=(4, 0))
            if state in ("offline", "auth", "pair_denied", "disconnected"):
                b0 = link_label(acts, "重连", lambda d=remote: self._reconnect_device(d), bg=bg,
                                fg=C["blue_text"], font=F(8.5, "bold"))
                b0.pack(side="left")
                b2 = link_label(acts, "删除", lambda d=remote: self._remove_device(d), bg=bg,
                                fg=C["red_text"], font=F(8.5))
                b2.pack(side="left", padx=(12, 0))
                action_widgets.update({b0, b2})
            else:
                b1 = link_label(acts, "断开", lambda d=remote: self._disconnect_device(d), bg=bg,
                                fg=C["text2"], font=F(8.5))
                b1.pack(side="left")
                b2 = link_label(acts, "删除", lambda d=remote: self._remove_device(d), bg=bg,
                                fg=C["red_text"], font=F(8.5))
                b2.pack(side="left", padx=(10, 0))
                action_widgets.update({b1, b2})
            b3 = link_label(acts, "分组", lambda d=remote: self._open_device_group_menu(d), bg=bg,
                            fg=C["text2"], font=F(8.5))
            b3.pack(side="left", padx=(10, 0))
            action_widgets.add(b3)
        _bind_recursive(inner, "<Button-1>", lambda _e, d=did: self._on_device_card_click(d), skip=action_widgets)
        return card

    def _on_device_card_click(self, did: str):
        if did == self.active_device_id:
            return
        if did != "local" and not any(d.get("id") == did for d in self.devices):
            return
        if not self.set_active_device(did):
            return
        dev = self.active_device()
        if dev:
            if dev.get("disconnected"):
                show_toast(self.root, f"已选择远程设备「{dev.get('name')}」，但它已断开连接：点击「重连」恢复连接", 4000)
            elif dev.get("online") is False:
                if dev.get("error_kind") == "auth":
                    show_toast(self.root, f"已选择远程设备「{dev.get('name')}」，但配对码已变更：点击「重连」更新配对信息", 4200)
                elif dev.get("error_kind") == "pair_denied":
                    show_toast(self.root, f"已选择远程设备「{dev.get('name')}」，但对方已在客户端移除了本机信任："
                                          "需对方在「信任管理」中恢复允许后点击「重连」", 4600)
                else:
                    show_toast(self.root, f"已选择远程设备「{dev.get('name')}」，但它当前离线：请确认对方客户端仍在运行，或点击「重连」", 4200)
            else:
                show_toast(self.root, f"已切换到远程设备「{dev.get('name')}」：后续体检、AI诊断与修复都将在对方电脑上执行", 3400)
        else:
            show_toast(self.root, f"已切换回本机（{(self.status or {}).get('hostname', '')}）", 2400)

    def open_ssh_terminal(self):
        """在主界面内嵌的「SSH 终端」页签打开（v3.0.33：位于「命令行」之后，不再弹出独立窗口；选中远程设备时预填其地址）。"""
        self.switch_tab("ssh")

    def _disconnect_device(self, dev: dict):
        did = dev.get("id")
        if self.busy and did == self.active_device_id:
            show_toast(self.root, "当前正在诊断中，请先停止生成或等待完成后再操作主机", 3200)
            return
        if dev.get("busy"):
            show_toast(self.root, f"设备「{dev.get('name')}」正在执行操作，请稍后再断开", 3200)
            return
        try:
            entry = devices.set_disconnected(did, True)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"断开失败：{exc}", 3600)
            return
        if entry is None:
            show_toast(self.root, "设备不存在或已被删除", 3200)
            return
        self._reset_remote_command_confirm(did)
        if self.active_device_id == did:
            self.active_device_id = "local"
            self._save_ui_state()
            self._last_chat_device_id = "local"
            self.reload_chat_history("local")
        self.devices = [entry if d.get("id") == did else d for d in self.devices]
        self.last_devices_json = ""
        self._device_visual_sig = self._device_visual_payload()
        self.render_devices()
        self.update_topbar()
        show_toast(self.root, f"已断开与「{dev.get('name')}」的连接（不再自动探测该设备；点「重连」即可恢复）", 3800)

    def _connect_prefill(self, dev: dict) -> dict:
        rec = devices.get_device(dev.get("id") or "") or {}
        return {
            "id": dev.get("id") or rec.get("id") or "",
            "host": dev.get("host") or rec.get("host") or "",
            "port": dev.get("port") or rec.get("port") or 28765,
            "name": dev.get("name") or rec.get("name") or "",
        }

    def _reconnect_device(self, dev: dict):
        """重连远程设备：重新验证已保存的地址与配对码；配对码已变更时打开对话框更新连接信息。"""
        did = dev.get("id")
        if not did:
            return
        if getattr(self, "_reconnecting_id", None) == did:
            return
        if dev.get("error_kind") == "auth":
            show_toast(self.root, f"「{dev.get('name')}」的配对码已变更：请粘贴对方客户端窗口里的新连接信息", 4200)
            self.open_connect_dialog(prefill=self._connect_prefill(dev))
            return
        if dev.get("error_kind") == "pair_denied":
            show_toast(self.root, f"「{dev.get('name')}」对方已移除信任：需对方在客户端「信任管理」中恢复允许后再点「重连」", 4600)
        self._reconnecting_id = did
        show_toast(self.root, f"正在重连「{dev.get('name')}」…", 1800)

        def work():
            return devices.reconnect_device(did)

        def ok(entry):
            self._reconnecting_id = None
            self._reset_remote_command_confirm(did)
            self.last_devices_json = ""
            self.refresh_devices(False, force=True, done=lambda: self.set_active_device(did))
            show_toast(self.root, f"已重新连接「{entry.get('name')}」，后续排查与修复都将在对方电脑上执行", 3800)

        def fail(exc):
            self._reconnecting_id = None
            kind = getattr(exc, "kind", "error")
            self.last_devices_json = ""
            self.refresh_devices(True, force=True)
            if kind == "auth":
                show_toast(self.root, "重连失败：对方客户端的配对码已变更，请重新填写连接信息", 4200)
                self.open_connect_dialog(prefill=self._connect_prefill(dev))
            elif kind == "pair_denied":
                show_toast(self.root, f"重连失败：对方已在客户端移除了对本机的信任（{dev.get('name')}）："
                                      "需对方在「信任管理」中恢复允许后重试", 4600)
            else:
                show_toast(self.root, f"重连失败：{exc}", 4600)

        self._run_async(work, ok, fail)

    def _reconnect_active(self):
        dev = self.active_device()
        if dev:
            self._reconnect_device(dev)

    def _remove_device(self, dev: dict):
        if self.busy and dev.get("id") == self.active_device_id:
            show_toast(self.root, "当前正在诊断中，请先停止生成或等待完成后再操作主机", 3200)
            return
        if not self._confirm("删除设备", f"从设备列表中删除设备「{dev.get('name')}」的记录？\n（仅删除本机保存的连接信息，不会卸载或关闭对方电脑上的客户端）"):
            return
        did = dev.get("id")
        try:
            devices.remove_device(did)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"移除失败：{exc}", 3600)
            return
        self._reset_remote_command_confirm(did)
        if self.active_device_id == did:
            self.set_active_device("local")
        self.last_devices_json = ""
        self.refresh_devices(False, force=True)
        show_toast(self.root, f"已删除设备「{dev.get('name')}」的记录（对方客户端不受影响）")

    def refresh_devices(self, ping=False, done=None, force=False):
        if ping and done is None and not force and self._device_ping_running:
            return
        if ping:
            self._device_ping_running = True

        def work():
            return {"devices": devices.list_devices(ping=ping), "groups": devices.list_groups()}

        def cb(payload):
            if ping:
                self._device_ping_running = False
            if isinstance(payload, list):
                payload = {"devices": payload, "groups": self.groups}
            if not isinstance(payload, dict):
                return
            items = payload.get("devices")
            groups = payload.get("groups")
            if not isinstance(items, list):
                return
            if not isinstance(groups, list):
                groups = devices.list_groups()
            js = json.dumps({"devices": items, "groups": groups}, ensure_ascii=False, sort_keys=True)
            if not force and js == self.last_devices_json:
                if done:
                    done()
                return
            prev = {d.get("id"): d.get("online") for d in self.devices}
            self.devices = items
            self.groups = groups
            live_ids = {str(d.get("id") or "") for d in items}
            self._remote_cmd_confirmed.intersection_update(live_ids)
            self.last_devices_json = js
            if self.active_device_id != "local" and not any(d.get("id") == self.active_device_id for d in items):
                self.active_device_id = "local"
                self._save_ui_state()
                show_toast(self.root, "远程设备已不在列表中，已切回本机")
                self._last_chat_device_id = "local"
                if not self.busy:
                    self.reload_chat_history("local")
            for d in items:
                before = prev.get(d.get("id"))
                if d.get("disconnected"):
                    continue  # 用户主动断开不算「离线」
                if before is False and d.get("online") is True:
                    show_toast(self.root, f"远程设备「{d.get('name')}」已重新上线，可继续使用")
                elif before is True and d.get("online") is False:
                    show_toast(self.root, f"远程设备「{d.get('name')}」已离线，请确认对方客户端仍在运行（可点「重连」重试）", 4200)
            new_sig = self._device_visual_payload()
            if new_sig != self._device_visual_sig:
                self._device_visual_sig = new_sig
                self.render_devices()
                self.update_topbar()
            if done:
                done()

        def failed(exc):
            if ping:
                self._device_ping_running = False
            show_toast(self.root, f"刷新设备失败：{exc}", 4200)

        self._run_async(work, cb, failed)

    # ---- 一键体检列表
    def _set_category(self, cat: str):
        self.active_cat = cat
        for c, b in self.cat_buttons.items():
            active = c == cat
            b.set_style(bg="#ffffff" if active else C["side"], fg=C["text"] if active else C["muted"],
                        border=C["border_strong"] if active else "", hover_border=C["border_strong"] if active else "")
            b.set_font(F(8.5, "bold" if active else "normal"))
        self.render_check_list()

    def _check_overall_text(self) -> str:
        ran = [v for v in (self.check_last or {}).values()
               if isinstance(v, dict) and v.get("score") is not None]
        if not ran:
            return "只读检查"
        avg = round(sum(float(v.get("score") or 0) for v in ran) / len(ran), 1)
        issues = sum(int(v.get("issue_count") or 0) for v in ran)
        total = len(self.modules or [])
        return f"已检 {len(ran)}/{total} · 均分 {avg:g}" + (f" · 关注 {issues}" if issues else "")

    def toggle_check_collapsed(self):
        """收起 / 展开左侧体检模块列表：收起后仅显示名称、健康度与问题数的摘要列表。"""
        self.check_collapsed = not bool(getattr(self, "check_collapsed", False))
        self._save_ui_state()
        self.render_check_list()

    def load_check_summary(self):
        """读取当前设备最近一次体检结果摘要，刷新模块列表的健康度徽标（不阻塞界面）。"""
        did = self.active_device_id or "local"

        def work():
            return checks.summarize_checks(state.get_report_entries(), did)

        def done(summary):
            if did != (self.active_device_id or "local"):
                return
            items = summary.get("items") if isinstance(summary, dict) else None
            if not isinstance(items, list):
                return
            self.check_last = {str(it.get("id")): it for it in items
                               if isinstance(it, dict) and it.get("id") and it.get("ran")}
            self.render_check_list()

        self._run_async(work, done, lambda _exc: None)

    def render_check_list(self):
        body = self.check_scroll.body
        for w in body.winfo_children():
            w.destroy()
        collapsed = bool(getattr(self, "check_collapsed", False))
        toggle = getattr(self, "check_toggle_btn", None)
        if toggle is not None:
            try:
                toggle.set_text("展开" if collapsed else "收起")
            except Exception:  # noqa: BLE001
                pass
        overall = getattr(self, "check_overall_lbl", None)
        if overall is not None:
            try:
                overall.configure(text=self._check_overall_text())
            except Exception:  # noqa: BLE001
                pass
        mods = [m for m in self.modules if self.active_cat == "全部" or m.get("category") == self.active_cat]
        for m in mods:
            running = m["id"] in self.check_running
            last = None if running else (self.check_last or {}).get(m["id"])
            item = tk.Frame(body, bg=C["side"])
            item.pack(fill="x", pady=(0 if collapsed else 1))
            inner = tk.Frame(item, bg=C["side"])
            inner.pack(fill="x", padx=2, pady=(2 if collapsed else 4))
            ico_size = 22 if collapsed else 30
            ico_box = tk.Frame(inner, bg="#ffffff", width=ico_size, height=ico_size,
                               highlightbackground=C["border"], highlightthickness=1)
            ico_box.pack(side="left")
            ico_box.pack_propagate(False)
            ico_lbl = tk.Label(ico_box, text=MODULE_ICONS.get(m.get("icon"), "🩺"), bg="#ffffff", fg=C["text"],
                               font=FE(10 if collapsed else 12))
            ico_lbl.pack(expand=True)
            txt = tk.Frame(inner, bg=C["side"])
            txt.pack(side="left", fill="x", expand=True, padx=(8, 0))
            name_row = tk.Frame(txt, bg=C["side"])
            name_row.pack(fill="x")
            name_lbl = tk.Label(name_row, text=m["name"], bg=C["side"], fg=C["text"],
                                font=F(9.1 if collapsed else 9.3, "bold"), anchor="w")
            name_lbl.pack(side="left")
            run_lbl = None
            if running:
                run_lbl = tk.Label(name_row, text="检测中…", bg=C["side"], fg=C["blue_text"], font=F(8))
                run_lbl.pack(side="right")
            elif last is not None:
                score = int(last.get("score") or 0)
                issues = int(last.get("issue_count") or 0)
                accent = C["green_text"] if score >= 85 else (C["amber_text"] if score >= 65 else C["red_text"])
                run_lbl = tk.Label(name_row, text=f"{score} 分" + (f" · {issues} 项" if issues else ""),
                                   bg=C["side"], fg=accent, font=F(7.8, "bold"))
                run_lbl.pack(side="right")
            desc_lbl = None
            if not collapsed:
                desc_lbl = tk.Label(txt, text=m["desc"], bg=C["side"], fg=C["muted"], font=F(7.8), anchor="w",
                                    justify="left", wraplength=178)
                desc_lbl.pack(fill="x")
            elif last is not None and last.get("summary"):
                desc_lbl = tk.Label(txt, text=str(last.get("summary") or "")[:40], bg=C["side"], fg=C["muted"],
                                    font=F(7.5), anchor="w", justify="left")
                desc_lbl.pack(fill="x")
            tint = [inner, txt, name_row, name_lbl] + ([desc_lbl] if desc_lbl is not None else []) + (
                [run_lbl] if run_lbl is not None else [])

            # 悬停高亮只绑在最外层 item 上，并忽略进入子控件产生的 NotifyInferior 事件，
            # 否则鼠标在文字/图标间移动会反复触发 Enter/Leave，导致整行背景闪烁。
            def hover_on(e, ws=tint):
                if getattr(e, "detail", "") == "NotifyInferior":
                    return
                for w in ws:
                    try:
                        w.configure(bg="#f0f1f3")
                    except Exception:  # noqa: BLE001
                        pass

            def hover_off(e, ws=tint):
                if getattr(e, "detail", "") == "NotifyInferior":
                    return
                for w in ws:
                    try:
                        w.configure(bg=C["side"])
                    except Exception:  # noqa: BLE001
                        pass

            item.bind("<Enter>", hover_on)
            item.bind("<Leave>", hover_off)
            for w in [item, inner, ico_box, ico_lbl, txt, name_row, name_lbl] + (
                    [desc_lbl] if desc_lbl is not None else []) + ([run_lbl] if run_lbl is not None else []):
                try:
                    w.configure(cursor="hand2")
                except Exception:  # noqa: BLE001
                    pass
            _bind_recursive(item, "<Button-1>", lambda _e, mid=m["id"]: self.run_check(mid))

    # ============================================================ 中栏：顶栏 + 对话 / 命令行
    def _build_main(self):
        root = self.root
        main = tk.Frame(root, bg=C["bg"])
        main.grid(row=0, column=1, sticky="nsew")
        self.main_frame = main

        # ---- 顶栏（响应式：右侧操作 / 模型 / 页签固定不压缩，左侧设备信息按可用宽度省略/隐藏系统详情，
        #      长设备名或长系统名不会再挤掉「命令行」页签、模型徽标或「修改确认与还原」按钮）
        top = tk.Frame(main, bg=C["panel"], height=52)
        top.pack(fill="x")
        top.pack_propagate(False)
        tk.Frame(main, bg=C["border"], height=1).pack(fill="x")
        top_in = tk.Frame(top, bg=C["panel"])
        # v3.0.44：顶栏新增主题按钮后整体间距略收紧，保证 1280 宽 + 右侧面板展开时仍不重叠
        top_in.pack(fill="both", expand=True, padx=8)
        top_in.grid_rowconfigure(0, weight=1)
        top_in.grid_columnconfigure(0, weight=1, minsize=0)
        top_in.grid_columnconfigure(1, weight=0)
        top_in.grid_columnconfigure(2, weight=0)
        self.top_inner = top_in

        left_box = tk.Frame(top_in, bg=C["panel"])
        left_box.grid(row=0, column=0, sticky="nsew")
        self.top_left_box = left_box
        self._top_host_font = tkfont.Font(root=root, font=F(10, "bold"))
        self._top_os_font = tkfont.Font(root=root, font=F(8))
        self._top_state_font = tkfont.Font(root=root, font=F(8.2, "bold"))
        self._top_model_font = tkfont.Font(root=root, font=F(8.5))
        self._top_host_text = "本机"
        self._top_os_text = ""
        self._top_state_text = ""
        self._top_state_show = False
        self.top_dot = tk.Label(left_box, text="●", bg=C["panel"], fg=C["green"], font=F(10),
                                bd=0, padx=0, pady=0, highlightthickness=0)
        self.top_dot.pack(side="left", padx=(0, 4))
        self.show_devices_btn = PillButton(left_box, "设备 ›", command=self.toggle_left_panel, bg=C["panel"],
                                          fg=C["text2"], hover_bg=C["hover"], font=F(9), padx=6, pady=3)
        self.top_host = tk.Label(left_box, text="本机", bg=C["panel"], fg=C["text"], font=F(10, "bold"),
                                 bd=0, padx=0, pady=0, highlightthickness=0)
        self.top_host.pack(side="left")
        # 远程设备状态徽标（在线/执行中/离线/已断开/配对码已变更）：异常状态时显示，点击可重连
        self.top_state = tk.Label(left_box, text="", bg=C["green_bg"], fg=C["green_text"],
                                  font=F(8.2, "bold"), padx=8, pady=2, bd=0, highlightthickness=0, cursor="hand2")
        self.top_state.bind("<Button-1>", lambda _e: self._reconnect_active())
        self.top_os = tk.Label(left_box, text="", bg=C["panel"], fg=C["muted"], font=F(8),
                               bd=0, padx=0, pady=0, highlightthickness=0)
        left_box.bind("<Configure>", lambda _e: self._fit_topbar())

        tabs_box = tk.Frame(top_in, bg="#f3f4f6", highlightthickness=0)
        tabs_box.grid(row=0, column=1, padx=(6, 0), sticky="w")
        self.tabs_box = tabs_box
        self.tab_buttons: dict[str, PillButton] = {}
        for key, label in (("chat", "AI诊断"), ("cmd", "命令行"), ("ssh", "SSH 终端")):
            b = PillButton(tabs_box, label, command=lambda k=key: self.switch_tab(k),
                           bg="#ffffff" if key == "chat" else "#f3f4f6",
                           fg=C["text"] if key == "chat" else C["muted"],
                           hover_bg="#ffffff" if key != "chat" else "#ffffff",
                           border=C["border_strong"] if key == "chat" else "",
                           font=F(8.8, "bold" if key == "chat" else "normal"), padx=6, pady=3, radius=12)
            b.pack(side="left", padx=1, pady=2)
            self.tab_buttons[key] = b
            if key == "chat":
                # v3.0.41：「导出报告」紧跟在「AI诊断」右侧；「新会话」紧随其后
                self.top_report_btn = PillButton(tabs_box, "导出报告", command=self.export_report, bg="#ffffff",
                                                 fg=C["text2"], hover_bg=C["hover"], border=C["border"],
                                                 font=F(8.8), padx=6, pady=3, radius=12)
                self.top_report_btn.pack(side="left", padx=1, pady=2)
                self.top_clear_btn = PillButton(tabs_box, "新会话", command=self.clear_chat, bg="#ffffff",
                                                fg=C["text2"], hover_bg=C["hover"], border=C["border"],
                                                font=F(8.8), padx=6, pady=3, radius=12)
                self.top_clear_btn.pack(side="left", padx=1, pady=2)

        right_box = tk.Frame(top_in, bg=C["panel"])
        right_box.grid(row=0, column=2, padx=(6, 0), sticky="e")
        self.top_right_box = right_box
        self.top_fixes_btn = PillButton(right_box, "修改确认与还原 0", command=self.toggle_right_panel,
                                        bg=C["dark"], fg="#ffffff", hover_bg=C["dark_hover"],
                                        font=F(8.8, "bold"), padx=8, pady=5, radius=14)
        self.top_fixes_btn.pack(side="right", pady=11)
        self.model_pill = PillButton(right_box, "未配置模型", command=self.open_model_menu, bg="#ffffff",
                                     fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"],
                                     font=F(8.5), padx=7, pady=4, radius=13, chevron=True)
        self.model_pill.pack(side="right", padx=(0, 4), pady=12)
        # v3.0.44：主题按钮位于模型选择按钮左侧（四套主题：默认 / 黑夜主题 / 护眼 / 墨水）
        self.theme_btn = PillButton(right_box, self._theme_button_text(), command=self.open_theme_menu, bg="#ffffff",
                                    fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"],
                                    font=F(8.5), padx=7, pady=4, radius=13, chevron=True)
        self.theme_btn.pack(side="right", padx=(0, 4), pady=12)

        # ---- 面板容器
        self.panel_holder = tk.Frame(main, bg=C["bg"])
        self.panel_holder.pack(fill="both", expand=True)
        self.panel_chat = tk.Frame(self.panel_holder, bg=C["bg"])
        self.panel_cmd = tk.Frame(self.panel_holder, bg=C["bg"])
        self.panel_ssh = tk.Frame(self.panel_holder, bg=C["bg"])
        self.panel_notes = tk.Frame(self.panel_holder, bg=C["bg"])
        self.panel_tools = tk.Frame(self.panel_holder, bg=C["bg"])
        self.panel_chat.pack(fill="both", expand=True)
        self._build_chat_panel(self.panel_chat)
        self._build_cmd_panel(self.panel_cmd)

    def _ensure_ssh_embedded(self):
        """在主界面「SSH 终端」页签内嵌创建 SSH 终端（v3.0.33；保留会话，切换页签不销毁）。"""
        existing = getattr(self, "_ssh_terminal_win", None)
        if existing is not None:
            try:
                if not existing.closed and existing.win.winfo_exists():
                    return existing
            except Exception:  # noqa: BLE001
                pass
            self._ssh_terminal_win = None
        prefill = {}
        dev = self.active_device()
        if dev:
            prefill = {"host": str(dev.get("host") or ""), "name": str(dev.get("name") or "")}
        try:
            from .ssh_terminal import SshTerminalWindow
            win = SshTerminalWindow(self, prefill=prefill, parent=self.panel_ssh)
            win.win.pack(fill="both", expand=True)
            self._ssh_terminal_win = win
            return win
        except Exception as exc:  # noqa: BLE001
            self._ssh_terminal_win = None
            show_toast(self.root, f"打开 SSH 终端失败：{exc}", 4200)
            return None

    def _ensure_notes_embedded(self):
        """在主界面「笔记」视图内嵌创建笔记面板（v3.0.39；不再弹出独立窗口，切换页签保留编辑状态）。"""
        existing = getattr(self, "_notes_win", None)
        if existing is not None:
            try:
                if not getattr(existing, "closed", False) and existing.win.winfo_exists():
                    return existing
            except Exception:  # noqa: BLE001
                pass
            self._notes_win = None
        try:
            from .notes_window import NotesWindow
            win = NotesWindow(self, parent=self.panel_notes)
            win.win.pack(fill="both", expand=True)
            self._notes_win = win
            return win
        except Exception as exc:  # noqa: BLE001
            self._notes_win = None
            show_toast(self.root, f"打开笔记失败：{exc}", 4200)
            return None

    def _ensure_tools_embedded(self):
        """在主界面「常用工具」视图内嵌创建常用工具面板（v3.0.44；不弹出新窗口，切换页签保留）。"""
        existing = getattr(self, "_tools_win", None)
        if existing is not None:
            try:
                if not getattr(existing, "closed", False) and existing.win.winfo_exists():
                    return existing
            except Exception:  # noqa: BLE001
                pass
            self._tools_win = None
        try:
            from .quick_tools_window import QuickToolsWindow
            win = QuickToolsWindow(self, parent=self.panel_tools)
            win.win.pack(fill="both", expand=True)
            self._tools_win = win
            return win
        except Exception as exc:  # noqa: BLE001
            self._tools_win = None
            show_toast(self.root, f"打开常用工具失败：{exc}", 4200)
            return None

    def open_tools(self):
        """打开内嵌常用工具视图（程序 / 文件 / 文件夹 / CMD 命令快捷方式）。"""
        self.switch_tab("tools")
        return getattr(self, "_tools_win", None)

    def _restyle_tab_buttons(self):
        tab = getattr(self, "_current_tab", "chat")
        for k, b in self.tab_buttons.items():
            active = k == tab
            b.set_style(bg=C["panel"] if active else C["gray_bg"], fg=C["text"] if active else C["muted"],
                        hover_bg=C["panel"], border=C["border_strong"] if active else "",
                        hover_border=C["border_strong"] if active else "")
            b.set_font(F(8.8, "bold" if active else "normal"))
        for key, active in (("side_notes_btn", tab == "notes"), ("side_tools_btn", tab == "tools")):
            btn = getattr(self, key, None)
            if btn is not None:
                try:
                    btn.set_style(bg=C["green_bg"] if active else C["panel"],
                                  fg=C["dark"] if active else C["text2"],
                                  hover_bg=C["tint"] if active else C["hover"],
                                  border=C["dark"] if active else C["border_strong"])
                except Exception:  # noqa: BLE001
                    pass

    def switch_tab(self, tab: str):
        if tab == "ssh":
            self._ensure_ssh_embedded()
        elif tab == "notes":
            self._ensure_notes_embedded()
        elif tab == "tools":
            self._ensure_tools_embedded()
        self._current_tab = tab
        for panel in (getattr(self, "panel_chat", None), getattr(self, "panel_cmd", None),
                      getattr(self, "panel_ssh", None), getattr(self, "panel_notes", None),
                      getattr(self, "panel_tools", None)):
            if panel is not None:
                try:
                    panel.pack_forget()
                except Exception:  # noqa: BLE001
                    pass
        if tab == "cmd":
            target = self.panel_cmd
        elif tab == "ssh":
            target = self.panel_ssh
        elif tab == "notes":
            target = self.panel_notes
        elif tab == "tools":
            target = self.panel_tools
        else:
            target = self.panel_chat
        target.pack(fill="both", expand=True)
        self._restyle_tab_buttons()
        if tab == "cmd":
            self.root.after(50, self.cmd_input.focus_set)
        elif tab == "notes":
            note_win = getattr(self, "_notes_win", None)
            if note_win is not None and note_win.current_path:
                self.root.after(50, note_win.editor.focus_set)

    # ---- 主题（v3.0.44：默认 / 黑夜主题 / 护眼 / 墨水；所有界面与弹窗统一换色）
    def _theme_button_text(self) -> str:
        return "🎨 " + THEME_LABELS.get(getattr(self, "theme", "default"), "默认")

    def _refresh_state_styles(self) -> None:
        """设备状态徽标等模块级配色缓存随主题更新。"""
        STATE_STYLES.update({
            "online": (C["green_bg"], C["green_text"]),
            "offline": (C["red_bg"], C["red_text"]),
            "auth": (C["red_bg"], C["red_text"]),
            "pair_denied": (C["red_bg"], C["red_text"]),
            "disconnected": (C["amber_bg"], C["amber_text"]),
            "busy": (C["blue_bg"], C["blue_text"]),
        })

    def open_theme_menu(self):
        """主题按钮菜单：默认 / 黑夜主题 / 护眼 / 墨水。"""
        try:
            from .theme import popup_rounded_menu
            btn = getattr(self, "theme_btn", None)
            items = [(THEME_LABELS[k] + ("主题" if k != "night" else ""), lambda n=k: self.set_theme(n, True))
                     for k in ("default", "night", "eye", "ink")]
            x = (btn.winfo_rootx() if btn is not None else self.root.winfo_rootx() + 400)
            y = ((btn.winfo_rooty() + btn.winfo_height() + 4) if btn is not None else self.root.winfo_rooty() + 70)
            popup_rounded_menu(self.root, x, y, items, width=190)
        except Exception:  # noqa: BLE001
            pass

    def set_theme(self, name: str, persist: bool = False):
        """切换界面主题并刷新现有全部控件（含已打开的弹窗/笔记/常用工具/SSH 终端）。"""
        target = normalize_theme(name)
        apply_theme(self.root, target)
        self.theme = target
        self._refresh_state_styles()
        try:
            if getattr(self, "theme_btn", None) is not None:
                self.theme_btn.set_text(self._theme_button_text())
        except Exception:  # noqa: BLE001
            pass
        self._restyle_tab_buttons()
        try:
            if getattr(self, "top_fixes_btn", None) is not None:
                self.top_fixes_btn.set_style(bg=C["dark"], fg=C.get("on_dark", "#ffffff"), hover_bg=C["dark_hover"])
        except Exception:  # noqa: BLE001
            pass
        try:
            if getattr(self, "model_pill", None) is not None:
                llm_cfg = (self.config or {}).get("llm") or {}
                if bool((llm_cfg.get("base_url") or "").strip()):
                    self.model_pill.set_style(bg=C["panel"], fg=C["text2"], hover_bg=C["hover"],
                                              border=C["border_strong"], hover_border=C["border_strong"])
                else:
                    self.model_pill.set_style(bg=C["amber_bg"], fg=C["amber_text"], hover_bg=C["amber_bg"],
                                              border=C["amber_border"], hover_border=C["amber_border"])
        except Exception:  # noqa: BLE001
            pass
        for attr in ("_notes_win", "_tools_win", "_ssh_terminal_win"):
            win = getattr(self, attr, None)
            if win is not None and hasattr(win, "refresh_theme"):
                try:
                    win.refresh_theme()
                except Exception:  # noqa: BLE001
                    pass
        if persist:
            self._save_ui_state()
            show_toast(self.root, "已切换主题：" + THEME_LABELS.get(target, target), 2000)
        return target

    def open_url(self, url: str) -> bool:
        """在默认浏览器打开 http/https 网址（笔记链接点击使用；ITEXE_OPEN_URL_DRY_RUN=1 时仅校验）。"""
        try:
            target = quick_tools.normalize_url(url)
        except ValueError as exc:
            show_toast(self.root, f"打开网址失败：{exc}", 3000)
            return False
        if str(os.environ.get("ITEXE_QUICK_TOOLS_DRY_RUN") or "") in ("1", "true", "yes") or str(os.environ.get("ITEXE_OPEN_URL_DRY_RUN") or "") in ("1", "true", "yes"):
            self._last_opened_url = target
            show_toast(self.root, "已打开网址：" + target, 1800)
            return True
        try:
            import webbrowser
            webbrowser.open(target)
            return True
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"打开网址失败：{exc}", 3000)
            return False

    # ---- 对话面板
    def _build_chat_panel(self, panel: tk.Frame):
        # 底部输入区（圆角输入卡片，聚焦时绿色描边）
        comp = tk.Frame(panel, bg=C["bg"])
        comp.pack(side="bottom", fill="x", padx=22, pady=(4, 16))
        box = RoundedBox(comp, bg=C["panel"], border=C["border"], radius=18)
        box.pack(fill="x")
        self.input_box = box
        box_body = box.body
        self.input_text = tk.Text(box_body, height=2, width=1, wrap="word", bd=0, highlightthickness=0, padx=0, pady=0,
                                  bg=C["panel"], fg=C["text"], font=F(10.5), insertbackground=C["text"],
                                  spacing1=0, spacing3=0)
        self.input_text.pack(fill="x", padx=14, pady=(10, 2))
        self.input_text.tag_configure("ph", foreground=C["faint"])
        self._placeholder_on = False
        self._show_placeholder()
        self.input_text.bind("<FocusIn>", self._on_input_focus_in)
        self.input_text.bind("<FocusOut>", self._on_input_focus_out)
        self.input_text.bind("<Return>", self._on_input_return)
        self.input_text.bind("<KP_Enter>", self._on_input_return)
        # 支持直接 Ctrl+V 粘贴文件（资源管理器复制的图片/文档）或剪贴板图片；都没有时回退普通文本粘贴
        self.input_text.bind("<Control-v>", self._on_paste)
        self.input_text.bind("<Control-V>", self._on_paste)
        self.input_text.bind("<<Paste>>", self._on_paste)

        bar = tk.Frame(box_body, bg=C["panel"])
        bar.pack(fill="x", padx=12, pady=(2, 9))
        att_btn = link_label(bar, "📎 添加文件", self.add_files, fg=C["text2"], bg=C["panel"], font=F(9))
        att_btn.pack(side="left")
        tk.Label(bar, text="🛡 只读检查 · 执行前保存快照", bg=C["panel"], fg=C["faint"], font=F(8.2)).pack(side="left", padx=(10, 0))
        self.btn_send = PillButton(bar, "开始排查 →", command=self._send_or_stop, bg=C["dark"], fg="#ffffff",
                                   hover_bg=C["dark_hover"], font=F(9.5, "bold"), padx=16, pady=6, radius=14)
        self.btn_send.pack(side="right")
        # 隐藏思考：勾选后不展示模型思考过程（仍正常推理），并记住到 ui_state.json
        self.hide_think_var = tk.BooleanVar(value=bool(self.hide_thinking))
        self.hide_think_chk = tk.Checkbutton(
            bar, text="隐藏思考", variable=self.hide_think_var, command=self._on_hide_thinking_toggle,
            bg=C["panel"], fg=C["text2"], activebackground=C["panel"], activeforeground=C["text"],
            selectcolor="#ffffff", font=F(8.8), highlightthickness=0, bd=0, cursor="hand2")
        self.hide_think_chk.pack(side="right", padx=(0, 10))
        self.attach_frame = tk.Frame(box_body, bg=C["panel"])
        # attach_frame 在需要时 pack 到 input 上方？简单放在 bar 下方之前：重新定位到 bar 上面
        self.attach_frame.pack_forget()

        # 消息流
        self.feed_scroll = ScrollFrame(panel, bg=C["bg"], follow_bottom=True)
        self.feed_scroll.pack(fill="both", expand=True)
        self.feed = self.feed_scroll.body
        self.render_welcome()

    def _show_placeholder(self):
        if self._placeholder_on:
            return
        self.input_text.delete("1.0", "end")
        self.input_text.insert("1.0", INPUT_PLACEHOLDER)
        self.input_text.tag_add("ph", "1.0", "end")
        self._placeholder_on = True

    def _hide_placeholder(self, _e=None):
        if self._placeholder_on:
            self.input_text.delete("1.0", "end")
            self._placeholder_on = False

    def _on_input_focus_in(self, e=None):
        self._hide_placeholder(e)
        try:
            self.input_box.set_border(C["dark"])
        except Exception:  # noqa: BLE001
            pass

    def _on_input_focus_out(self, _e=None):
        try:
            self.input_box.set_border(C["border"])
        except Exception:  # noqa: BLE001
            pass
        raw = self.input_text.get("1.0", "end-1c").strip()
        if not raw:
            self._placeholder_on = False
            self._show_placeholder()

    def get_input_text(self) -> str:
        if self._placeholder_on:
            return ""
        return self.input_text.get("1.0", "end-1c").strip()

    def set_input_text(self, text: str):
        self._hide_placeholder()
        self.input_text.delete("1.0", "end")
        self.input_text.insert("1.0", text)
        self.input_text.focus_set()

    def clear_input(self):
        self.input_text.delete("1.0", "end")
        self._placeholder_on = False

    def _on_input_return(self, e):
        if e.state & 0x0001:  # Shift+Enter 换行
            return None
        self.send_chat()
        return "break"

    def _on_paste(self, _e=None):
        """Ctrl+V / Shift+Insert：优先附加剪贴板文件（资源管理器复制的图片/文档），再读剪贴板图片，最后普通文本粘贴。"""
        if self._placeholder_on:
            self._hide_placeholder()
        paths = clipboard_files.read_clipboard_files()
        if paths:
            self._attach_paths(paths, source="粘贴")
            return "break"
        res = clipboard_image.read_clipboard_image()
        png = res.get("png")
        if png:
            self._attach_clipboard_png(png, res)
            return "break"
        if res.get("error"):
            show_toast(self.root, f"粘贴图片失败：{res.get('error')}", 3200)
            return "break"
        try:
            txt = self.root.clipboard_get()
        except Exception:  # noqa: BLE001
            return "break"
        if not txt:
            return "break"
        try:
            if self.input_text.tag_ranges("sel"):
                self.input_text.delete("sel.first", "sel.last")
            self.input_text.insert("insert", txt)
            self.input_text.see("insert")
        except Exception:  # noqa: BLE001
            pass
        return "break"

    def _attach_clipboard_png(self, png: bytes, meta: dict | None = None):
        if len(self.attached) >= ATTACH_LIMIT:
            show_toast(self.root, f"最多附加 {ATTACH_LIMIT} 个文件", 2400)
            return
        if len(png) > attachments.MAX_IMAGE_BYTES:
            show_toast(self.root, f"剪贴板图片过大（{len(png) / 1048576:.1f}MB，限 8MB）", 3200)
            return
        used = {a.get("name") for a in self.attached}
        n = 1
        while f"剪贴板截图{n}.png" in used:
            n += 1
        name = f"剪贴板截图{n}.png"
        data_url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        self.attached.append({"kind": "image", "name": name, "size": len(png), "mime": "image/png", "data": data_url})
        self.render_attach_strip()
        meta = meta or {}
        dim = ""
        if meta.get("width") and meta.get("height"):
            dim = f"（{meta.get('width')}×{meta.get('height')}）"
        show_toast(self.root, f"已粘贴剪贴板图片{dim}", 1600)

    # 兼容旧调用名（v1.05 起按钮改为「添加文件」）
    def add_images(self):
        self.add_files()

    def add_files(self):
        paths = filedialog.askopenfilenames(
            parent=self.root,
            title="添加文件（图片或文档，最多 4 个；图片 ≤8MB，文档 ≤20MB）",
            filetypes=ATTACH_FILE_TYPES,
        )
        if paths:
            self._attach_paths(list(paths), source="添加")

    def _attach_paths(self, paths: list[str], source: str = "添加") -> int:
        """依次读取本地图片/文档并加入附件条；返回成功个数。"""
        added = 0
        errors: list[str] = []
        hit_limit = False
        for p in paths:
            if len(self.attached) >= ATTACH_LIMIT:
                hit_limit = True
                break
            try:
                info = attachments.read_attachment(p)
            except attachments.AttachmentError as exc:
                errors.append(str(exc))
                continue
            except Exception as exc:  # noqa: BLE001
                errors.append(f"读取文件失败：{exc}")
                continue
            self.attached.append(info)
            added += 1
        if added:
            self.render_attach_strip()
        if errors:
            show_toast(self.root, errors[0] if len(errors) == 1 else errors[0] + f"（另有 {len(errors) - 1} 个失败）", 4200)
        elif hit_limit:
            show_toast(self.root, f"最多附加 {ATTACH_LIMIT} 个文件（已忽略多余文件）", 2800)
        elif added:
            names = "、".join(str(a.get("name") or "") for a in self.attached[-added:])
            if len(names) > 36:
                names = names[:35] + "…"
            show_toast(self.root, f"已{source} {added} 个文件：{names}", 1800)
        return added

    @staticmethod
    def _attach_label(item: dict) -> str:
        name = str(item.get("name") or "文件")
        if len(name) > 24:
            name = name[:11] + "…" + name[-10:]
        if item.get("kind") == "image":
            ico = "🖼"
        else:
            ext = str(item.get("ext") or Path(name).suffix or "").lower()
            ico = DOC_ICONS.get(ext, "📄")
        return f"{ico} {name}  ×"

    def render_attach_strip(self):
        for w in self.attach_frame.winfo_children():
            w.destroy()
        if not self.attached:
            self.attach_frame.pack_forget()
            return
        self.attach_frame.configure(bg=C["panel"])
        self.attach_frame.pack(fill="x", padx=12, pady=(6, 0), before=self.input_text)
        for idx, item in enumerate(self.attached):
            PillButton(self.attach_frame, self._attach_label(item),
                       command=lambda i=idx: self._remove_attached(i),
                       bg="#f9fafb", fg=C["text2"], hover_bg=C["red_bg"], border=C["border"],
                       font=F(8.2), padx=8, pady=3, radius=9).pack(side="left", padx=(0, 6))

    def _remove_attached(self, idx: int):
        if 0 <= idx < len(self.attached):
            self.attached.pop(idx)
            self.render_attach_strip()

    def _set_busy_ui(self, busy: bool):
        self.btn_send.set_disabled(False)
        self.btn_send.set_text("停止生成" if busy else "开始排查 →")

    def _send_or_stop(self):
        if self.busy:
            self.stop_chat()
        else:
            self.send_chat()

    def stop_chat(self):
        ev = getattr(self, "_chat_cancel", None)
        if self.busy and ev is not None:
            ev.set()
            try:
                self.btn_send.set_text("正在停止…")
            except Exception:  # noqa: BLE001
                pass

    def _retry_chat(self):
        if self.busy:
            return
        self.send_chat(retry=True)

    # ---- 消息流渲染
    def _feed_clear(self):
        for w in self.feed.winfo_children():
            w.destroy()
        self._welcome = None
        self._chat_shells = []
        self._last_shell = None
        try:
            self.feed_scroll.follow = True
        except Exception:  # noqa: BLE001
            pass

    def feed_append(self, widget: tk.Widget, padx=22, pady=(10, 4)):
        if self._welcome is not None:
            try:
                self._welcome.destroy()
            except Exception:  # noqa: BLE001
                pass
            self._welcome = None
        # 进入对话后允许滚轮滚动消息流
        try:
            self.feed_scroll.locked = False
        except Exception:  # noqa: BLE001
            pass
        widget.pack(fill="x", padx=padx, pady=pady)
        self.root.after(30, self.feed_scroll.scroll_to_bottom)

    def render_welcome(self):
        self._feed_clear()
        # 首页欢迎页始终固定在顶部：锁定滚轮，避免启动时误滚移动默认内容
        try:
            self.feed_scroll.locked = True
        except Exception:  # noqa: BLE001
            pass
        wrap = tk.Frame(self.feed, bg=C["bg"])
        wrap.pack(fill="x", padx=18, pady=(32, 16))
        self._welcome = wrap
        logo = tk.Canvas(wrap, width=58, height=58, bg=C["bg"], highlightthickness=0, bd=0)
        logo.pack()
        draw_brand_logo(logo, 1, 1, 56)
        logo.bind("<Double-Button-1>", lambda _e: self.show_developer_info())
        self.welcome_logo = logo
        tk.Label(wrap, text="有什么电脑问题，直接告诉我", bg=C["bg"], fg=C["text"], font=F(18, "bold")).pack(pady=(14, 6))
        description = tk.Label(wrap, text="我会先用只读探测采集目标电脑的真实证据，再给出结论和可审批的修复方案。任何修改都需要你点击「批准并执行」。",
                               bg=C["bg"], fg=C["muted"], font=F(10), justify="center", wraplength=520)
        description.pack()
        sug = tk.Frame(wrap, bg=C["bg"])
        sug.pack(pady=(16, 4))
        buttons = []
        for s in SUGGESTIONS:
            b = PillButton(sug, s, command=lambda s=s: self._send_suggestion(s), bg=C["panel"], fg=C["text2"],
                           hover_bg=C["hover"], border=C["border_strong"], font=F(9), padx=12, pady=6, radius=15)
            buttons.append(b)
        hint = tk.Label(wrap, text="支持截屏、粘贴图片与文档、远程排障。执行前保存快照，可按方案还原。",
                        bg=C["bg"], fg=C["faint"], font=F(9), justify="center", wraplength=520)
        hint.pack(pady=(12, 0))
        cols = 0

        def reflow(event=None):
            nonlocal cols
            width = max(180, (event.width if event else self.main_frame.winfo_width()) - 18)
            description.configure(wraplength=min(560, width))
            hint.configure(wraplength=min(560, width))
            longest = max(b.winfo_reqwidth() + 8 for b in buttons)
            count = max(1, min(3, width // longest))
            if count != cols:
                cols = count
                for i, b in enumerate(buttons):
                    b.grid(row=i // cols, column=i % cols, padx=4, pady=4)

        wrap.bind("<Configure>", reflow)
        reflow()
        try:
            self.root.after(20, self.feed_scroll.scroll_to_top)
        except Exception:  # noqa: BLE001
            pass

    def _send_suggestion(self, text: str):
        self.set_input_text(text)
        self.send_chat()

    def _add_user_message(self, text: str, attachments_list: list):
        outer = tk.Frame(self.feed, bg=C["bg"])
        tk.Label(outer, text="你", bg=C["green_bg"], fg=C["green_text"], font=F(7.8, "bold"),
                 padx=6, pady=1).pack(anchor="e", padx=(0, 4), pady=(0, 2))
        bubble_bg, bubble_border = C["bubble_bg"], C["bubble_border"]
        bubble = tk.Frame(outer, bg=bubble_bg, highlightbackground=bubble_border, highlightthickness=1)
        bubble.pack(anchor="e", padx=(120, 0))
        if text:
            tk.Label(bubble, text=text, bg=bubble_bg, fg=C["text"], font=F(10), wraplength=480,
                     justify="left", padx=12, pady=8).pack(anchor="e")
        if attachments_list:
            parts = []
            for a in attachments_list:
                if not isinstance(a, dict):
                    continue
                ico = "🖼" if a.get("kind") == "image" else "📄"
                nm = str(a.get("name") or "文件")
                if len(nm) > 26:
                    nm = nm[:13] + "…" + nm[-11:]
                parts.append(f"{ico} {nm}")
            if parts:
                tk.Label(bubble, text=f"📎 已附加 {len(parts)} 个文件：" + "、".join(parts),
                         bg=bubble_bg, fg=C["muted"], font=F(8.5), wraplength=460,
                         justify="left", padx=12, pady=4).pack(anchor="e")
        self.feed_append(outer)

    def _add_assistant_shell(self) -> dict:
        outer = tk.Frame(self.feed, bg=C["bg"])
        head = tk.Frame(outer, bg=C["bg"])
        head.pack(fill="x")
        av = tk.Canvas(head, width=26, height=26, bg=C["bg"], highlightthickness=0, bd=0)
        av.pack(side="left")
        draw_brand_logo(av, 1, 1, 24)
        av.bind("<Double-Button-1>", lambda _e: self.show_developer_info())
        tk.Label(head, text=APP_TITLE, bg=C["bg"], fg=C["text"], font=F(9.8, "bold")).pack(side="left", padx=(7, 8))
        tk.Label(head, text=((self.config or {}).get("llm") or {}).get("model") or "", bg=C["bg"],
                 fg=C["faint"], font=F(8.2)).pack(side="left")
        # v3.0.34：工具步骤统一收进白色圆角卡片（首次出现步骤时再显示，空卡片不占位）
        steps_card = RoundedBox(outer, bg=C["panel"], border=C["border"], radius=12, inset=5)
        tk.Label(steps_card.body, text="工具步骤", bg=C["panel"], fg=C["muted"], font=F(7.8, "bold"),
                 anchor="w").pack(fill="x", padx=9, pady=(5, 0))
        steps = tk.Frame(steps_card.body, bg=C["panel"])
        steps.pack(fill="x", padx=9, pady=(2, 7))
        evidence_holder = tk.Frame(outer, bg=C["bg"])
        evidence_holder.pack(fill="x")
        proposals = tk.Frame(outer, bg=C["bg"])
        proposals.pack(fill="x")
        image_holder = tk.Frame(outer, bg=C["bg"])
        image_holder.pack(fill="x")
        reason_holder = tk.Frame(outer, bg=C["bg"])
        reason_holder.pack(fill="x")
        preamble_holder = tk.Frame(outer, bg=C["bg"])
        preamble_holder.pack(fill="x")
        md_holder = tk.Frame(outer, bg=C["bg"])
        md_holder.pack(fill="x")
        actions_holder = tk.Frame(outer, bg=C["bg"])
        actions_holder.pack(fill="x")
        err_holder = tk.Frame(outer, bg=C["bg"])
        err_holder.pack(fill="x")
        thinking = tk.Frame(outer, bg=C["bg"])
        thinking.pack(fill="x", pady=(4, 0))
        sp = tk.Label(thinking, text="◌", bg=C["bg"], fg=C["blue_text"], font=F(10))
        sp.pack(side="left")
        tlabel = tk.Label(thinking, text="正在分析…", bg=C["bg"], fg=C["muted"], font=F(9))
        tlabel.pack(side="left", padx=(5, 0))
        shell = {
            "outer": outer, "steps_card": steps_card, "steps": steps, "proposals": proposals,
            "evidence_holder": evidence_holder, "image_holder": image_holder,
            "reason_holder": reason_holder,
            "preamble_holder": preamble_holder, "md_holder": md_holder, "md_card": None,
            "actions_holder": actions_holder, "answer_tag": None,
            "err_holder": err_holder, "thinking": thinking, "spinner": sp, "thinking_lbl": tlabel,
            "md": None, "got_final": False, "got_error": False, "chips": [], "_reflow_w": 0,
            "stream": None, "got_delta": False, "delta_count": 0,
            "reason": None, "reason_text": "", "reason_count": 0,
            "reason_done": False, "reason_active": False, "images": [],
        }
        steps.bind("<Configure>", lambda e, sh=shell: self._on_steps_configure(sh, e))
        self.feed_append(outer)
        self._register_spinner(sp)
        self._chat_shells.append(shell)
        return shell

    def _on_steps_configure(self, shell: dict, e):
        w = int(getattr(e, "width", 0) or 0)
        if w > 80 and abs(w - shell.get("_reflow_w", 0)) >= 3:
            shell["_reflow_w"] = w
            self._reflow_chips(shell)

    def _reflow_chips(self, shell: dict):
        """工具步骤标签按可用宽度自动换行（grid 排布），避免长文字被右侧截断。"""
        steps = shell.get("steps")
        chips = shell.get("chips") or []
        if steps is None or not chips:
            return
        try:
            steps.update_idletasks()
        except Exception:  # noqa: BLE001
            pass
        avail = steps.winfo_width()
        if avail < 120:
            avail = shell.get("_reflow_w") or 620
        row = col = x = 0
        for c in chips:
            f = c["frame"]
            try:
                if not f.winfo_exists():
                    continue
                w = f.winfo_reqwidth()
                if col > 0 and x + w > avail:
                    row += 1
                    col = 0
                    x = 0
                f.grid(row=row, column=col, sticky="w", padx=(0, 6), pady=2)
            except Exception:  # noqa: BLE001
                pass
            x += w + 6
            col += 1

    def _add_tool_chip(self, shell: dict, label: str):
        card = shell.get("steps_card")
        if card is not None:
            try:
                if not card.winfo_manager():
                    card.pack(fill="x", pady=(6, 0))
            except Exception:  # noqa: BLE001
                pass
        chip_bg = C["chip_bg"]
        chip = tk.Frame(shell["steps"], bg=chip_bg, highlightbackground=C["border"], highlightthickness=1)
        ico = tk.Label(chip, text="◌", bg=chip_bg, fg=C["blue_text"], font=F(8.5))
        ico.pack(side="left", padx=(7, 3), pady=3)
        tk.Label(chip, text=label, bg=chip_bg, fg=C["text2"], font=F(8.3, "bold")).pack(side="left", pady=3)
        summ = tk.Label(chip, text="查询中…", bg=chip_bg, fg=C["text2"], font=F(8.2))
        summ.pack(side="left", padx=(5, 8), pady=3)
        shell["chips"].append({"frame": chip, "ico": ico, "label": label, "sum": summ, "running": True})
        self._reflow_chips(shell)
        self.root.after(30, self.feed_scroll.scroll_to_bottom)

    def _finish_tool_chip(self, shell: dict, label: str, ok: bool, summary: str, blocked: bool = False):
        chip = None
        for c in reversed(shell["chips"]):
            if c["running"] and c["label"] == label:
                chip = c
                break
        if chip is None:
            for c in reversed(shell["chips"]):
                if c["running"]:
                    chip = c
                    break
        if chip is None:
            return
        chip["running"] = False
        if blocked:
            # 只读保护拦截不是工具故障：用琥珀色提示（与红色失败区分）
            bg, border, fg, mark = C["amber_bg"], C["amber_border"], C["amber_text"], "!"
        elif ok:
            bg, border, fg, mark = C["green_bg"], C["green_border"], C["green_text"], "✓"
        else:
            bg, border, fg, mark = C["red_bg"], C["red_border"], C["red_text"], "✕"
        for w in (chip["frame"], chip["ico"], chip["sum"]) + tuple(chip["frame"].winfo_children()):
            try:
                w.configure(bg=bg)
            except Exception:  # noqa: BLE001
                pass
        try:
            chip["frame"].configure(highlightbackground=border)
        except Exception:  # noqa: BLE001
            pass
        chip["ico"].configure(text=mark, fg=fg)
        chip["sum"].configure(text=summary or ("完成" if ok else "失败"), fg=fg)
        self._reflow_chips(shell)
        self.root.after(30, self.feed_scroll.scroll_to_bottom)

    def _add_proposal_chip(self, shell: dict, fix: dict):
        """待确认方案卡片（v3.0.33 参考图样式：琥珀浅底圆角卡片 + 亮黄徽标 + 深色标题 + 右箭头）。"""
        title = str(fix.get("title") or "")
        if len(title) > 42:
            title = title[:42] + "…"
        fid = fix.get("id")
        card = RoundedBox(shell["proposals"], bg=C["proposal_bg"], border=C["proposal_border"], radius=12, inset=5)
        card.pack(fill="x", pady=(5, 3))
        inner = tk.Frame(card.body, bg=C["proposal_bg"])
        inner.pack(fill="x", padx=9, pady=5)
        type_tag = tk.Label(inner, text="方案卡片", bg=C["proposal_bg"], fg=C["amber_text"], font=F(7.4, "bold"))
        type_tag.pack(side="left", padx=(0, 5))
        badge = tk.Label(inner, text="待确认", bg=C["proposal_tag_bg"], fg=C["proposal_tag_fg"], font=F(8.2, "bold"),
                         padx=8, pady=2, bd=0, highlightthickness=0)
        badge.pack(side="left")
        txt = tk.Label(inner, text="已生成修改方案 · " + title, bg=C["proposal_bg"], fg=C["text"],
                       font=F(8.8, "bold"), anchor="w", justify="left")
        txt.pack(side="left", padx=(8, 6), fill="x", expand=True)
        arrow = tk.Label(inner, text="→", bg=C["proposal_bg"], fg=C["amber"], font=F(10, "bold"))
        arrow.pack(side="right")

        def open_fix(_e=None, fix_id=fid):
            self._open_fix_in_panel(fix_id)
            return "break"

        for w in (card, card.body, inner, badge, txt, arrow):
            try:
                w.configure(cursor="hand2")
            except Exception:  # noqa: BLE001
                pass
            w.bind("<Button-1>", open_fix)
        self.root.after(30, self.feed_scroll.scroll_to_bottom)

    def _add_image_card(self, shell: dict, ev: dict):
        """在回答中显示截屏 / 读取到的图片预览卡片（可点击打开图片、复制路径）。"""
        holder = shell.get("image_holder")
        if holder is None:
            return
        data = str(ev.get("data") or "")
        path = str(ev.get("path") or "")
        source_path = str(ev.get("source_path") or "")
        name = str(ev.get("name") or Path(path).name or "图片")
        src = str(ev.get("source") or "image")
        device = str(ev.get("device") or "本机")
        remote = bool(ev.get("remote"))
        try:
            img_w = int(ev.get("width") or 0)
        except Exception:  # noqa: BLE001
            img_w = 0
        try:
            img_h = int(ev.get("height") or 0)
        except Exception:  # noqa: BLE001
            img_h = 0
        title = ("截图 · 📸 屏幕截屏" if src == "screenshot" else "图片 · 🖼 读取图片") + f" · {device}"
        card = tk.Frame(holder, bg=C["panel"], highlightbackground=C["border"], highlightthickness=1)
        card.pack(anchor="w", fill="x", pady=(4, 2))
        tk.Label(card, text=f"{title} · {name}", bg=C["panel"], fg=C["text2"], font=F(8.8, "bold"),
                 anchor="w", justify="left", wraplength=560).pack(fill="x", padx=10, pady=(7, 2))
        b64 = data.split(",", 1)[1] if data.startswith("data:") and "," in data else data
        thumb = None
        preview_ok = False
        try:
            ph = tk.PhotoImage(master=card, data=b64)
            w, h = ph.width(), ph.height()
            if not img_w:
                img_w, img_h = w, h
            factor = max(1, int(max(w / 460.0, h / 300.0) + 0.999))
            thumb = ph.subsample(factor) if factor > 1 else ph
            lbl = tk.Label(card, image=thumb, bg=C["panel"], cursor="hand2", bd=0)
            lbl.image = thumb
            lbl.pack(anchor="w", padx=10, pady=(2, 4))
            lbl.bind("<Button-1>", lambda _e, p=path, sp=source_path, d=device: self._open_image_path(p, sp, d))
            preview_ok = True
        except Exception:  # noqa: BLE001
            tk.Label(card, text="（该图片格式暂不支持内嵌预览，可点「打开图片」或「复制路径」查看）",
                     bg=C["panel"], fg=C["muted"], font=F(8.6), anchor="w").pack(fill="x", padx=10, pady=(2, 4))
        meta_bits = []
        if img_w and img_h:
            meta_bits.append(f"{img_w}×{img_h}")
        if path and os.path.isfile(path):
            try:
                meta_bits.append(f"{os.path.getsize(path) / 1024.0:.0f} KB")
            except Exception:  # noqa: BLE001
                pass
        loc_lines = []
        if src == "screenshot":
            if path:
                loc_lines.append(f"已保存到本机：{path}")
            if remote:
                loc_lines.append(f"来源：{device} 的屏幕（远程截屏）")
        elif remote:
            if path:
                loc_lines.append(f"已保存本机副本：{path}")
            if source_path:
                loc_lines.append(f"对方电脑上的原路径：{source_path}")
        else:
            loc_lines.append(f"图片路径：{path or source_path}")
        meta = " · ".join(meta_bits + loc_lines)
        if meta:
            tk.Label(card, text=meta, bg=C["panel"], fg=C["muted"], font=F(8.3), anchor="w",
                     justify="left", wraplength=560).pack(fill="x", padx=10, pady=(0, 4))
        bar = tk.Frame(card, bg=C["panel"])
        bar.pack(fill="x", padx=8, pady=(0, 7))
        if path and os.path.isfile(path):
            PillButton(bar, "打开图片", command=lambda p=path, sp=source_path, d=device: self._open_image_path(p, sp, d),
                       bg=C["panel"], fg=C["text2"], hover_bg=C["hover"], border=C["border"],
                       font=F(8.2), padx=9, pady=3, radius=9).pack(side="left")
        copy_target = path or source_path
        if copy_target:
            PillButton(bar, "复制路径", command=lambda p=copy_target: self._copy_text(p),
                       bg=C["panel"], fg=C["text2"], hover_bg=C["hover"], border=C["border"],
                       font=F(8.2), padx=9, pady=3, radius=9).pack(side="left", padx=(6, 0))
        info = {"card": card, "path": path, "source_path": source_path, "name": name, "source": src,
                "width": img_w, "height": img_h, "device": device, "remote": remote,
                "preview": preview_ok, "image": thumb}
        shell.setdefault("images", []).append(info)
        self._scroll_feed_soon()

    def _open_image_path(self, path: str, source_path: str = "", device: str = ""):
        """打开截屏/读取到的图片（仅本机存在的路径可直接打开）。"""
        if path and os.path.isfile(path):
            try:
                os.startfile(path)  # type: ignore[attr-defined]
            except Exception as exc:  # noqa: BLE001
                show_toast(self.root, f"打开图片失败：{exc}", 2600)
            return
        if source_path:
            show_toast(self.root, f"图片在{device or '对方电脑'}上：{source_path}", 3200)
        else:
            show_toast(self.root, "图片文件不存在", 2400)

    def _copy_text(self, text: str, ok_msg: str = "已复制路径"):
        try:
            value = str(text or "")
            if not value:
                show_toast(self.root, "没有可复制的内容", 1600)
                return
            self.root.clipboard_clear()
            self.root.clipboard_append(value)
            show_toast(self.root, ok_msg or "已复制", 1400)
        except Exception:  # noqa: BLE001
            pass

    # ---- v3.0.58 增补：证据卡片 / 回答内联操作（打开路径、查看原图、复制命令、重新检测、创建快捷工具）
    def _add_evidence_card(self, shell: dict, ev: dict):
        """工具实测证据卡片：类型标签 + 标题 + 摘要 + 实测条目 + 内联操作按钮。"""
        holder = shell.get("evidence_holder")
        if holder is None or not isinstance(ev, dict):
            return
        ok = bool(ev.get("ok"))
        card = tk.Frame(holder, bg=C["panel"], highlightbackground=C["border"], highlightthickness=1)
        card.pack(fill="x", pady=(4, 2))
        head = tk.Frame(card, bg=C["panel"])
        head.pack(fill="x", padx=10, pady=(7, 2))
        tk.Label(head, text="证据卡片", bg=C["blue_bg"], fg=C["blue_text"], font=F(7.6, "bold"),
                 padx=6, pady=1).pack(side="left")
        tk.Label(head, text=str(ev.get("title") or "工具实测"), bg=C["panel"], fg=C["text"],
                 font=F(8.8, "bold"), anchor="w").pack(side="left", padx=(7, 0))
        tk.Label(head, text="已完成" if ok else "未通过", bg=C["green_bg"] if ok else C["red_bg"],
                 fg=C["green_text"] if ok else C["red_text"], font=F(7.6, "bold"),
                 padx=6, pady=1).pack(side="right")
        if ev.get("summary"):
            tk.Label(card, text=str(ev.get("summary")), bg=C["panel"], fg=C["text2"], font=F(8.8),
                     anchor="w", justify="left", wraplength=580).pack(fill="x", padx=10, pady=(0, 3))
        items = [it for it in (ev.get("items") or []) if isinstance(it, dict)][:6]
        if items:
            box = tk.Frame(card, bg=C["border"])
            box.pack(fill="x", padx=10, pady=(2, 4))
            for ri, row in enumerate(items):
                for ci, key in enumerate(("item", "value")):
                    val = str(row.get(key, ""))
                    lb = tk.Label(box, text=val, bg=C["panel"], fg=C["text"] if ci else C["muted"],
                                  font=F(8.3, "bold" if ci == 0 else "normal"), justify="left", anchor="w",
                                  wraplength=130 if ci == 0 else 390, padx=7, pady=3)
                    lb.grid(row=ri, column=ci, sticky="nsew", padx=(0, 1) if ci == 0 else 0,
                            pady=(0, 1) if ri < len(items) - 1 else 0)
            box.grid_columnconfigure(0, weight=0)
            box.grid_columnconfigure(1, weight=1)
        actions = [a for a in (ev.get("actions") or []) if isinstance(a, dict)]
        if actions:
            bar = tk.Frame(card, bg=C["panel"])
            bar.pack(fill="x", padx=8, pady=(0, 6))
            self._render_answer_actions_into(bar, actions)
        self._scroll_feed_soon()

    def _render_answer_actions_into(self, bar: tk.Frame, actions: list):
        for w in bar.winfo_children():
            w.destroy()
        for act in actions or []:
            if not isinstance(act, dict) or not act.get("type"):
                continue
            label = str(act.get("label") or act.get("type"))
            sub = ""
            if act.get("type") == "copy_command" and act.get("title"):
                sub = str(act.get("title")).replace("\n", " ")[:18]
            elif act.get("type") == "quick_tool" and act.get("name"):
                sub = str(act.get("name"))[:18]
            text = label + (" · " + sub if sub else "")
            btn = PillButton(bar, text, command=lambda a=dict(act): self._handle_answer_action(a),
                             bg=C["panel"], fg=C["text2"], hover_bg=C["hover"], border=C["border"],
                             font=F(8.0), padx=8, pady=3, radius=9)
            btn.pack(side="left", padx=(0, 6), pady=(0, 2))

    def _render_answer_actions(self, shell: dict, actions: list):
        holder = shell.get("actions_holder")
        if holder is None:
            return
        for w in holder.winfo_children():
            w.destroy()
        acts = [a for a in (actions or []) if isinstance(a, dict) and a.get("type")]
        if not acts:
            try:
                holder.pack_forget()
            except Exception:  # noqa: BLE001
                pass
            return
        try:
            if not holder.winfo_manager():
                holder.pack(fill="x")
        except Exception:  # noqa: BLE001
            pass
        tag_row = tk.Frame(holder, bg=C["bg"])
        tag_row.pack(fill="x", padx=(36, 8), pady=(0, 3))
        tk.Label(tag_row, text="可用操作", bg=C["bg"], fg=C["faint"], font=F(7.8, "bold")).pack(side="left")
        bar = tk.Frame(holder, bg=C["bg"])
        bar.pack(fill="x", padx=(36, 8), pady=(0, 6))
        self._render_answer_actions_into(bar, acts)

    def _handle_answer_action(self, act: dict):
        t = str((act or {}).get("type") or "")
        try:
            if t == "copy_command":
                ok_msg = "已复制修改命令" if act.get("label") == "复制修改命令" else "已复制命令"
                self._copy_text(str(act.get("text") or ""), ok_msg)
            elif t == "open_path":
                self._open_local_path(str(act.get("path") or ""))
            elif t == "view_image":
                path = str(act.get("path") or "")
                if path and os.path.isfile(path):
                    self._open_image_path(path)
                else:
                    show_toast(self.root, "图片已在本轮对话中显示，可点击图片预览", 2400)
            elif t == "recheck":
                self.run_check(str(act.get("module") or ""))
            elif t == "quick_tool":
                self._create_quick_tool(str(act.get("name") or ""), str(act.get("target") or ""),
                                        str(act.get("kind") or ""))
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"操作失败：{exc}", 3000)

    def _open_local_path(self, path: str):
        target = str(path or "").strip()
        if not target or not os.path.exists(target):
            show_toast(self.root, "路径不存在：" + target, 2800)
            return
        try:
            os.startfile(target)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"打开路径失败：{exc}", 2800)

    def _create_quick_tool(self, name: str, target: str, kind: str = ""):
        if not target:
            return

        def work():
            return quick_tools.add_tool(name, target, kind)

        def done(tool):
            show_toast(self.root, "已创建快捷工具：" + str((tool or {}).get("name") or name or target), 2800)
            win = getattr(self, "_tools_win", None)
            if win is not None and hasattr(win, "refresh"):
                try:
                    win.refresh()
                except Exception:  # noqa: BLE001
                    pass

        def fail(exc):
            show_toast(self.root, f"创建快捷工具失败：{exc}", 3400)

        self._run_async(work, done, fail)

    def _add_error_box(self, shell: dict, title: str, message: str, retryable: bool = True):
        shell["got_error"] = True
        self._collapse_reason(shell)
        # v3.0.34：错误提示改为圆角红色卡片（与应用整体卡片风格一致）
        card = RoundedBox(shell["err_holder"], bg=C["red_bg"], border=C["red_border"], radius=12, inset=5)
        card.pack(fill="x", pady=(8, 2))
        box = card.body
        tk.Label(box, text=title, bg=C["red_bg"], fg=C["red_text"], font=F(9.3, "bold"),
                 anchor="w").pack(fill="x", padx=10, pady=(7, 0))
        msg_lbl = tk.Label(box, text=message, bg=C["red_bg"], fg=C["red_text"], font=F(9), anchor="w",
                           justify="left", wraplength=580)
        msg_lbl.pack(fill="x", padx=10, pady=(2, 4))
        card.body.bind("<Configure>",
                       lambda e, lb=msg_lbl: lb.configure(wraplength=max(180, int(e.width) - 24)), add="+")
        if retryable:
            retry = tk.Label(box, text="重试上一条", bg=C["red_bg"], fg=C["blue_text"], font=F(9, "bold"),
                             anchor="w", cursor="hand2")
            retry.pack(fill="x", padx=10, pady=(0, 8))
            retry.bind("<Button-1>", lambda _e: self._retry_chat())
        else:
            tk.Frame(box, bg=C["red_bg"], height=4).pack(fill="x")

    def send_chat(self, retry: bool = False):
        if self.busy:
            return
        text = "" if retry else self.get_input_text()
        files = [] if retry else [dict(a) for a in self.attached][:ATTACH_LIMIT]
        images = [a["data"] for a in files
                  if a.get("kind") == "image" and str(a.get("data") or "").startswith("data:image/")]
        documents = [a for a in files if a.get("kind") == "document"]
        if not retry and not text and not files:
            self.input_text.focus_set()
            return
        cfg = self.config or {}
        if not ((cfg.get("llm") or {}).get("base_url") or "").strip():
            show_toast(self.root, "请先在「模型设置」中配置模型接口地址", 3200)
            self.open_settings()
            return
        if not retry and not self.require_online():
            return
        # 丢弃尚未返回的历史加载，避免覆盖正在开始的实时对话
        self._chat_history_seq = int(getattr(self, "_chat_history_seq", 0)) + 1

        try:
            self.feed_scroll.follow = True
        except Exception:  # noqa: BLE001
            pass
        if retry:
            last_id = getattr(self, "_last_chat_device_id", "local") or "local"
            rec = devices.get_device(last_id) if last_id != "local" else None
        else:
            rec = self._active_record()
            self._last_chat_device_id = (rec or {}).get("id") or "local"
            self.clear_input()
            self.attached = []
            self.render_attach_strip()
            self._add_user_message(text, files)

        self.busy = True
        self._chat_cancel = threading.Event()
        cancel_event = self._chat_cancel
        self._set_busy_ui(True)
        shell = self._add_assistant_shell()
        self._last_shell = shell
        self._post(lambda: self._set_thinking(shell, "正在分析…"))

        def worker():
            try:
                for ev in agent.iter_agent_events(text, images, device=rec, documents=documents,
                                                  cancel_check=cancel_event.is_set, retry=retry):
                    self.q.put((shell, ev))
            except Exception as exc:  # noqa: BLE001
                self._post(lambda exc=exc: self._chat_failed(shell, exc))

        threading.Thread(target=worker, daemon=True).start()

    def _set_thinking(self, shell: dict, text: str):
        try:
            if shell.get("thinking_lbl") is not None and shell["thinking_lbl"].winfo_exists():
                shell["thinking_lbl"].configure(text=text)
        except Exception:  # noqa: BLE001
            pass

    def _handle_chat_event(self, shell: dict, ev: dict):
        etype = ev.get("type")
        try:
            if etype == "status":
                self._set_thinking(shell, ev.get("text") or "正在分析…")
            elif etype == "reasoning_delta":
                self._append_reasoning(shell, ev.get("text") or "")
                shell["reason_count"] = shell.get("reason_count", 0) + ev.get("chunk_count", 1) - 1
            elif etype == "assistant_delta":
                self._append_stream_delta(shell, ev.get("text") or "")
                shell["delta_count"] = shell.get("delta_count", 0) + ev.get("chunk_count", 1) - 1
            elif etype == "tool_start":
                label = ev.get("label") or ev.get("name") or "工具"
                self._collapse_reason(shell)
                self._flush_stream_preamble(shell)
                self._set_thinking(shell, f"正在查询：{label}…")
                self._add_tool_chip(shell, label)
            elif etype == "tool_end":
                label = ev.get("label") or ev.get("name") or "工具"
                self._finish_tool_chip(shell, label, bool(ev.get("ok")), ev.get("summary") or "",
                                       blocked=bool(ev.get("blocked")))
                if ev.get("evidence"):
                    self._add_evidence_card(shell, ev.get("evidence") or {})
                self._set_thinking(shell, "正在分析证据…")
            elif etype == "proposal":
                fix = ev.get("fix") or {}
                self._add_proposal_chip(shell, fix)
                self.refresh_fixes(force=True)
            elif etype == "image":
                self._add_image_card(shell, ev)
                self._set_thinking(shell, "已获取图片，正在查看…")
            elif etype == "final":
                content = ev.get("content") or ""
                self._collapse_reason(shell)
                self._discard_stream(shell)
                self._render_md_card(shell, content)
                if ev.get("actions"):
                    self._render_answer_actions(shell, ev.get("actions") or [])
                shell["got_final"] = True
                self._hide_thinking(shell)
                self.root.after(60, self.feed_scroll.scroll_to_bottom)
                self.root.after(260, self.feed_scroll.scroll_to_bottom)
            elif etype == "cancelled":
                shell["got_cancelled"] = True
                shell["got_final"] = True
                self._collapse_reason(shell)
                self._discard_stream(shell)
                content = ev.get("content") or ""
                if content:
                    self._render_md_card(shell, content)
                note_card = RoundedBox(shell["md_holder"], bg=C["amber_soft"], border=C["amber_border"], radius=10, inset=4)
                note_card.pack(fill="x", pady=(6, 0))
                tk.Label(note_card.body, text="已停止生成" + ("（保留以上已输出内容）" if ev.get("partial") else ""),
                         bg=C["amber_soft"], fg=C["amber_text"], font=F(8.8, "bold"), anchor="w").pack(fill="x", padx=10, pady=5)
                self._hide_thinking(shell)
            elif etype == "error":
                self._add_error_box(shell, "排查中断", str(ev.get("message") or "未知错误"), retryable=True)
                self._hide_thinking(shell)
            elif etype == "done":
                self._finish_chat(shell)
        except Exception:  # noqa: BLE001
            self._log_exc()
        if etype not in ("assistant_delta", "reasoning_delta"):
            self.root.after(30, self.feed_scroll.scroll_to_bottom)

    # ---- 流式输出：思考过程折叠框 + 正文逐段渲染
    def _scroll_feed_soon(self, delay: int = 40):
        """流式输出时合并滚动请求，避免每个增量都触发一次滚动。"""
        if getattr(self, "_feed_scroll_job", None):
            return

        def do():
            self._feed_scroll_job = None
            try:
                self.feed_scroll.scroll_to_bottom()
            except Exception:  # noqa: BLE001
                pass

        try:
            self._feed_scroll_job = self.root.after(delay, do)
        except Exception:  # noqa: BLE001
            self._feed_scroll_job = None

    def _ensure_reason_box(self, shell: dict) -> dict:
        """思考过程折叠卡片（v3.0.33 参考图样式：白色圆角卡片 + 脑图标 + 灰色「思考过程（N 字）（展开）」）。"""
        st = shell.get("reason")
        if st is not None:
            return st
        card = RoundedBox(shell["reason_holder"], bg=C["panel"], border=C["border"], radius=12, inset=5)
        card.pack(fill="x", pady=(4, 2))
        box = card.body
        header = tk.Label(box, text="🧠 思考过程（展开）", bg=C["panel"], fg=C["muted"], font=F(8.8),
                          anchor="w", cursor="hand2", padx=10, pady=6)
        header.pack(fill="x")
        body = tk.Text(box, height=2, width=1, wrap="word", bd=0, highlightthickness=0, padx=10, pady=0,
                       bg=C["panel"], fg=C["muted"], font=F(8.8), spacing1=1, spacing3=2, cursor="arrow",
                       selectbackground=C["select_bg"])
        body.configure(state="disabled")
        st = {"box": card, "header": header, "body": body, "open": False, "done": False}

        def toggle(_e=None):
            if st["open"]:
                try:
                    body.pack_forget()
                except Exception:  # noqa: BLE001
                    pass
                st["open"] = False
            else:
                body.pack(fill="x", pady=(0, 8))
                st["open"] = True
                try:
                    body.see("end")
                except Exception:  # noqa: BLE001
                    pass
            self._update_reason_header(shell)

        header.bind("<Button-1>", toggle)
        shell["reason"] = st
        return st

    def _update_reason_header(self, shell: dict):
        st = shell.get("reason")
        if not st:
            return
        n = len(shell.get("reason_text") or "")
        arrow = "（收起）" if st["open"] else "（展开）"
        try:
            if st["done"]:
                st["header"].configure(text=f"🧠 思考过程（{n} 字） {arrow}", fg=C["muted"])
            else:
                st["header"].configure(text=f"🧠 深度思考中…（{n} 字） {arrow}", fg=C["blue_text"])
        except Exception:  # noqa: BLE001
            pass

    def _append_reasoning(self, shell: dict, text: str):
        if not text:
            return
        shell["reason_text"] = (shell.get("reason_text") or "") + text
        first_chunk = shell.get("reason_count", 0) == 0
        shell["reason_count"] = shell.get("reason_count", 0) + 1
        shell["reason_active"] = True
        shell["reason_done"] = False
        if self.hide_thinking:
            # 隐藏思考：不创建/更新思考过程框，只在首次收到思考增量时更新一次状态提示
            if first_chunk:
                self._set_thinking(shell, "深度思考中（思考过程已隐藏）…")
            return
        st = self._ensure_reason_box(shell)
        if not st["open"]:
            st["open"] = True
            st["body"].pack(fill="x", pady=(0, 8))
        try:
            body = st["body"]
            body.configure(state="normal")
            body.insert("end", text)
            body.configure(state="disabled")
        except Exception:  # noqa: BLE001
            pass
        self._update_reason_header(shell)
        self._schedule_stream_autosize(shell, "reason")
        self._set_thinking(shell, f"深度思考中…（已输出 {len(shell['reason_text'])} 字）")
        self._scroll_feed_soon()

    def _collapse_reason(self, shell: dict):
        if not shell.get("reason_text") and shell.get("reason") is None:
            return
        shell["reason_done"] = True
        shell["reason_active"] = False
        st = shell.get("reason")
        if not st:
            return
        st["done"] = True
        if st["open"]:
            try:
                st["body"].pack_forget()
            except Exception:  # noqa: BLE001
                pass
            st["open"] = False
        self._update_reason_header(shell)

    def _on_hide_thinking_toggle(self):
        """「隐藏思考」开关：立即隐藏/恢复已有思考过程框，并记住选择。"""
        self.hide_thinking = bool(self.hide_think_var.get())
        self._save_ui_state()
        for shell in list(self._chat_shells):
            self._apply_reason_visibility(shell)
            if shell.get("reason_active"):
                if self.hide_thinking:
                    self._set_thinking(shell, "深度思考中（思考过程已隐藏）…")
                else:
                    self._set_thinking(shell, f"深度思考中…（已输出 {len(shell.get('reason_text') or '')} 字）")
        if not self.hide_thinking:
            self._scroll_feed_soon()

    def _apply_reason_visibility(self, shell: dict):
        """按「隐藏思考」开关显示或隐藏该回答的思考过程折叠框（已累计的思考文本仍保留在内存）。"""
        try:
            outer = shell.get("outer")
            if outer is None or not outer.winfo_exists():
                return
        except Exception:  # noqa: BLE001
            return
        st = shell.get("reason")
        if self.hide_thinking:
            if st is not None:
                try:
                    st["box"].pack_forget()
                except Exception:  # noqa: BLE001
                    pass
            return
        text = shell.get("reason_text") or ""
        if not text:
            return
        if st is None:
            st = self._ensure_reason_box(shell)
            try:
                body = st["body"]
                body.configure(state="normal")
                body.insert("end", text)
                body.configure(state="disabled")
            except Exception:  # noqa: BLE001
                pass
            st["done"] = bool(shell.get("reason_done"))
            active = bool(shell.get("reason_active")) and not st["done"]
            st["open"] = active
            if active:
                try:
                    st["body"].pack(fill="x", pady=(0, 8))
                except Exception:  # noqa: BLE001
                    pass
            self._schedule_stream_autosize(shell, "reason")
        elif not st["box"].winfo_manager():
            try:
                st["box"].pack(fill="x", pady=(4, 2))
            except Exception:  # noqa: BLE001
                pass
        self._update_reason_header(shell)

    def _append_stream_delta(self, shell: dict, text: str):
        if not text:
            return
        self._collapse_reason(shell)
        if shell.get("md") is not None:
            return  # 已经渲染最终答案，忽略多余增量
        st = shell.get("stream")
        if st is None:
            # v3.0.36：流式正文直接排在对话背景上（与最终 Markdown 排版一致），不再使用白色卡片
            txt = tk.Text(shell["md_holder"], height=1, width=1, wrap="word", bd=0, highlightthickness=0,
                          padx=0, pady=0, bg=C["bg"], fg=C["text"], font=F(10), spacing1=2, spacing3=4,
                          cursor="arrow", selectbackground=C["select_bg"])
            txt.pack(fill="x", padx=(36, 8), pady=(2, 8))
            txt.configure(state="disabled")
            st = {"holder": txt, "text": txt, "raw": "", "card": None}
            shell["stream"] = st
        st["raw"] += text
        try:
            t = st["text"]
            t.configure(state="normal")
            t.insert("end", text)
            t.configure(state="disabled")
        except Exception:  # noqa: BLE001
            pass
        shell["got_delta"] = True
        shell["delta_count"] = shell.get("delta_count", 0) + 1
        self._schedule_stream_autosize(shell, "stream")
        self._set_thinking(shell, "正在生成回答…")
        self._scroll_feed_soon()

    def _schedule_stream_autosize(self, shell: dict, kind: str):
        """合并流式增量触发的尺寸自适应（每 70ms 最多一次），避免每个 token 都重排。"""
        if kind == "reason":
            if shell.get("_reason_size_job"):
                return
        else:
            if shell.get("_stream_size_job"):
                return

        def do():
            if kind == "reason":
                shell["_reason_size_job"] = None
                st = shell.get("reason")
                if not st:
                    return
                widget = st["body"]
                max_h = 10
            else:
                shell["_stream_size_job"] = None
                st = shell.get("stream")
                if not st:
                    return
                widget = st["text"]
                max_h = 32
            try:
                if not widget.winfo_exists():
                    return
                res = widget.count("1.0", "end-1c", "displaylines")
                n = int(res[0] or 0) if isinstance(res, (tuple, list)) else int(res or 0)
                widget.configure(height=max(1, min(max_h, n + 1)))
                widget.see("end")
            except Exception:  # noqa: BLE001
                pass

        try:
            job = self.root.after(70, do)
        except Exception:  # noqa: BLE001
            job = None
        if kind == "reason":
            shell["_reason_size_job"] = job
        else:
            shell["_stream_size_job"] = job

    def _discard_stream(self, shell: dict):
        st = shell.get("stream")
        if st is not None:
            try:
                st["holder"].destroy()
            except Exception:  # noqa: BLE001
                pass
            shell["stream"] = None
        job = shell.get("_stream_size_job")
        if job:
            try:
                self.root.after_cancel(job)
            except Exception:  # noqa: BLE001
                pass
            shell["_stream_size_job"] = None

    def _flush_stream_preamble(self, shell: dict):
        """中间轮次的正文（调用工具前的前言）收进灰色小字，清空流式控件给最终回答让位。"""
        st = shell.get("stream")
        if not st:
            return
        raw = (st.get("raw") or "").strip()
        self._discard_stream(shell)
        if not raw:
            return
        try:
            # v3.0.34：工具调用前的过程正文收进浅色卡片（与卡片式输出统一）
            card = RoundedBox(shell["preamble_holder"], bg=C["preamble_bg"], border=C["preamble_border"], radius=10, inset=4)
            card.pack(fill="x", pady=(5, 0))
            lbl = tk.Label(card.body, text=raw[:2000], bg=C["preamble_bg"], fg=C["text2"], font=F(8.8),
                           anchor="w", justify="left", wraplength=600)
            lbl.pack(fill="x", padx=10, pady=6)
            card.body.bind("<Configure>",
                           lambda e, lb=lbl: lb.configure(wraplength=max(180, int(e.width) - 20)), add="+")
        except Exception:  # noqa: BLE001
            pass

    def _clear_md_card(self, shell: dict):
        """移除当前最终回答卡片（及其 MarkdownText），供 final / cancelled 重绘。"""
        old_card = shell.get("md_card")
        old_md = shell.get("md")
        if old_card is not None:
            try:
                old_card.destroy()
            except Exception:  # noqa: BLE001
                pass
        elif old_md is not None:
            try:
                old_md.destroy()
            except Exception:  # noqa: BLE001
                pass
        old_tag = shell.get("answer_tag")
        if old_tag is not None:
            try:
                old_tag.destroy()
            except Exception:  # noqa: BLE001
                pass
        shell["answer_tag"] = None
        shell["md_card"] = None
        shell["md"] = None

    def _render_md_card(self, shell: dict, content: str):
        """v3.0.36：最终回答直接排版在对话背景上（类 Codex 文档样式，无卡片底纹；MarkdownText 仍存于 shell['md']）。"""
        self._clear_md_card(shell)
        tag = tk.Label(shell["md_holder"], text="助手回答", bg=C["green_bg"], fg=C["green_text"],
                       font=F(7.8, "bold"), padx=6, pady=1)
        tag.pack(anchor="w", padx=(36, 8), pady=(4, 2))
        shell["answer_tag"] = tag
        md = MarkdownText(shell["md_holder"], base_size=10, bg=C["bg"])
        md.pack(fill="x", padx=(36, 8), pady=(0, 10))
        md.render(content)
        shell["md"] = md
        shell["md_card"] = None

    def _hide_thinking(self, shell: dict):
        try:
            sp = shell.get("spinner")
            if sp is not None and sp.winfo_exists() and sp.master.winfo_exists():
                sp.master.destroy()
        except Exception:  # noqa: BLE001
            pass
        shell["thinking"] = None

    def _finish_chat(self, shell: dict):
        self._hide_thinking(shell)
        if not shell.get("got_final") and not shell.get("got_error") and not shell.get("got_cancelled"):
            self._add_error_box(shell, "连接中断", "未能收到完整回复，请重试。")
        self.busy = False
        self._chat_cancel = None
        self._set_busy_ui(False)
        self.refresh_fixes(force=True)
        if getattr(self, "_last_chat_device_id", "local") != self.active_device_id:
            # 诊断过程中当前主机被移除并回退本机：结束后刷新为本机对话历史，避免残留上一台主机的会话
            self.reload_chat_history(self.active_device_id)
        try:
            self.input_text.focus_set()
        except Exception:  # noqa: BLE001
            pass
        self.root.after(120, self.feed_scroll.scroll_to_bottom)
        self.root.after(360, self.feed_scroll.scroll_to_bottom)
        self.root.after(700, self.feed_scroll.scroll_to_bottom)

    def _chat_failed(self, shell: dict, exc: Exception):
        self._add_error_box(shell, "排查请求失败", str(exc))
        self._finish_chat(shell)

    # ---- 体检执行与卡片
    def run_check(self, module_id: str):
        if module_id in self.check_running:
            return
        meta = next((m for m in self.modules if m.get("id") == module_id), None)
        if not meta:
            return
        if not self.require_online():
            return
        dev = self.active_device()
        where = f"远程电脑「{dev.get('name')}」" if dev else "本机"
        # 丢弃尚未返回的历史加载，避免体检卡片被历史恢复覆盖
        self._chat_history_seq = int(getattr(self, "_chat_history_seq", 0)) + 1
        self.switch_tab("chat")
        self.check_running.add(module_id)
        self.render_check_list()

        card = tk.Frame(self.feed, bg=C["panel"], highlightbackground=C["border"], highlightthickness=1)
        inner = tk.Frame(card, bg=C["panel"])
        inner.pack(fill="x", padx=16, pady=12)
        loading = tk.Label(inner, text=f"◌ 正在检测「{meta['name']}」，只读采集{where}数据，请稍候…",
                           bg=C["panel"], fg=C["text2"], font=F(9.5), anchor="w", justify="left", wraplength=600)
        loading.pack(fill="x")
        self.feed_append(card)
        dev_id = dev.get("id") if dev else None

        def work():
            rec = devices.get_device(dev_id) if dev_id else None
            set_active_device(rec)
            try:
                result = checks.run_check(module_id)
            finally:
                set_active_device(None)
            result["device"] = {
                "id": (rec or {}).get("id", "local"),
                "name": (rec or {}).get("name", "本机"),
                "remote": bool(rec),
            }
            state.add_report_entry({"kind": "check", "result": result, "device": result["device"]["name"],
                                    "device_id": result["device"]["id"],
                                    "session_id": state.get_session_id(result["device"]["id"])})
            return result

        def done(result):
            try:
                card = checks.check_summary_card(result)
                card["id"] = module_id
                card["ran"] = True
                self.check_last[module_id] = card
                if not inner.winfo_exists():
                    return
                for w in inner.winfo_children():
                    w.destroy()
                self._render_check_card(inner, result, card)
            finally:
                self.check_running.discard(module_id)
                self.render_check_list()
                self.root.after(60, self.feed_scroll.scroll_to_bottom)

        def fail(exc):
            try:
                if inner.winfo_exists():
                    for w in inner.winfo_children():
                        w.destroy()
                    box = tk.Frame(inner, bg=C["red_bg"])
                    box.pack(fill="x")
                    tk.Label(box, text=f"「{meta['name']}」检测失败：{exc}", bg=C["red_bg"], fg=C["red_text"],
                             font=F(9.3), justify="left", anchor="w", wraplength=580, padx=10, pady=8).pack(fill="x")
            finally:
                self.check_running.discard(module_id)
                self.render_check_list()

        self._run_async(work, done, fail)

    def _render_check_card(self, parent, res: dict, summary_card: dict | None = None):
        """体检摘要卡：评分等级 + 摘要 + 问题计数 + 关键问题（完整发现与证据可展开，不再直接铺开大量日志）。"""
        bg = C["panel"]
        score = int(res.get("score") or 0)
        level = "good" if score >= 85 else ("mid" if score >= 65 else "low")
        score_bg, score_fg = (C["green_bg"], C["green_text"]) if level == "good" else (
            (C["amber_bg"], C["amber_text"]) if level == "mid" else (C["red_bg"], C["red_text"]))
        card = summary_card if isinstance(summary_card, dict) else checks.check_summary_card(res)
        findings = [f for f in (res.get("findings") or []) if isinstance(f, dict)]
        errors = [f for f in findings if f.get("level") == "error"]
        warns = [f for f in findings if f.get("level") == "warn"]
        infos = [f for f in findings if f.get("level") == "info"]
        oks = [f for f in findings if f.get("level") == "ok"]
        head = tk.Frame(parent, bg=bg)
        head.pack(fill="x")
        left = tk.Frame(head, bg=bg)
        left.pack(side="left", fill="x", expand=True)
        meta = next((m for m in self.modules if m.get("id") == res.get("module")), None)
        ico = MODULE_ICONS.get((meta or {}).get("icon", "heart"), "🩺")
        tk.Label(left, text="体检摘要", bg=C["green_bg"], fg=C["green_text"], font=F(7.8, "bold"),
                 padx=6, pady=1).pack(side="left", padx=(0, 6))
        tk.Label(left, text=f"{ico}  {res.get('name') or ''}", bg=bg, fg=C["text"], font=F(10.5, "bold"),
                 anchor="w").pack(side="left")
        dev_info = res.get("device") or {}
        if dev_info.get("remote"):
            tk.Label(left, text=f"远程 · {dev_info.get('name')}", bg=C["amber_soft"], fg=C["amber_text"],
                     font=F(8, "bold"), padx=7, pady=1).pack(side="left", padx=(8, 0))
        right = tk.Frame(head, bg=bg)
        right.pack(side="right")
        tk.Label(right, text=f"健康度 {score}", bg=score_bg, fg=score_fg, font=F(8.8, "bold"),
                 padx=9, pady=2).pack(side="left")
        t = (res.get("generated_at") or "")[11:16]
        if t:
            tk.Label(right, text=t, bg=bg, fg=C["faint"], font=F(8.2)).pack(side="left", padx=(7, 0))
        tk.Label(parent, text=res.get("summary") or "", bg=bg, fg=C["text2"], font=F(9.3), anchor="w",
                 justify="left", wraplength=620).pack(fill="x", pady=(6, 3))
        counts = tk.Frame(parent, bg=bg)
        counts.pack(fill="x", pady=(0, 4))
        for label_text, num, fg, bgc in (
            ("严重", len(errors), C["red_text"], C["red_bg"]),
            ("注意", len(warns), C["amber_text"], C["amber_bg"]),
            ("提示", len(infos), C["blue_text"], C["blue_bg"]),
            ("正常", len(oks), C["green_text"], C["green_bg"]),
        ):
            tk.Label(counts, text=f"{label_text} {num}", bg=bgc if num else bg, fg=fg if num else C["faint"],
                     font=F(8, "bold"), padx=7, pady=1).pack(side="left", padx=(0, 6))
        saved_path = str(res.get("saved_path") or "").strip()
        if saved_path:
            sp_row = tk.Frame(parent, bg=bg)
            sp_row.pack(fill="x", pady=(0, 3))
            tk.Label(sp_row, text="报告已保存：", bg=bg, fg=C["muted"], font=F(8.4)).pack(side="left")
            tk.Label(sp_row, text=saved_path, bg=bg, fg=C["text2"], font=F(8.4), anchor="w",
                     justify="left", wraplength=540).pack(side="left", fill="x", expand=True)

        def finding_row(frame, f):
            lv = f.get("level") or "info"
            color, mark = {
                "ok": (C["green_text"], "✓"), "warn": (C["amber_text"], "!"),
                "error": (C["red_text"], "✕"), "info": (C["blue_text"], "i"),
            }.get(lv, (C["muted"], "•"))
            row = tk.Frame(frame, bg=bg)
            row.pack(fill="x", pady=2)
            tk.Label(row, text=mark, bg=bg, fg=color, font=F(9.3, "bold"), width=2, anchor="n").pack(side="left", anchor="n")
            body = tk.Frame(row, bg=bg)
            body.pack(side="left", fill="x", expand=True)
            tk.Label(body, text=f.get("title") or "", bg=bg, fg=C["text"], font=F(9.2, "bold"),
                     anchor="w", justify="left", wraplength=580).pack(fill="x")
            if f.get("detail"):
                tk.Label(body, text=f.get("detail"), bg=bg, fg=C["muted"], font=F(8.6), anchor="w",
                         justify="left", wraplength=580).pack(fill="x")

        key_findings = card.get("key_findings") if isinstance(card.get("key_findings"), list) else []
        if not key_findings:
            key_findings = (errors + warns)[:3]
        if key_findings:
            key_box = tk.Frame(parent, bg=bg)
            key_box.pack(fill="x")
            for f in key_findings[:3]:
                finding_row(key_box, f)
        ev = res.get("evidence") or []
        detail_holder = tk.Frame(parent, bg=bg)
        detail_holder.pack(fill="x")
        state_box = {"open": False, "frame": None}
        summary_label = f"查看完整结果（发现 {len(findings)} 项 · 实测证据 {len(ev)} 项）"
        detail_btn = tk.Label(parent, text=summary_label, bg=bg, fg=C["blue_text"],
                              font=F(8.8), cursor="hand2", anchor="w")
        detail_btn.pack(anchor="w", pady=(5, 0))

        def build_details(frame):
            all_box = tk.Frame(frame, bg=bg)
            all_box.pack(fill="x")
            for f in findings:
                finding_row(all_box, f)
            if ev:
                box = tk.Frame(frame, bg=C["border"])
                box.pack(fill="x", pady=(4, 2))
                for ri, row in enumerate([{"item": "项目", "value": "实测结果"}] + ev):
                    is_head = ri == 0
                    for ci, key in enumerate(("item", "value")):
                        val = str(row.get(key, ""))
                        lb = tk.Label(box, text=val, bg="#f9fafb" if is_head else bg, fg=C["text"],
                                      font=F(8.5, "bold" if is_head else "normal"), justify="left", anchor="w",
                                      wraplength=120 if ci == 0 else 400, padx=7, pady=3)
                        lb.grid(row=ri, column=ci, sticky="nsew", padx=(0, 1) if ci == 0 else 0,
                                pady=(0, 1) if ri < len(ev) else 0)
                box.grid_columnconfigure(0, weight=0)
                box.grid_columnconfigure(1, weight=1)

        def toggle_details(_e=None):
            if state_box["open"]:
                if state_box["frame"] is not None:
                    state_box["frame"].pack_forget()
                state_box["open"] = False
                detail_btn.configure(text=summary_label)
            else:
                if state_box["frame"] is None:
                    state_box["frame"] = tk.Frame(detail_holder, bg=bg)
                    build_details(state_box["frame"])
                state_box["frame"].pack(fill="x")
                state_box["open"] = True
                detail_btn.configure(text="收起完整结果")
            self.root.after(40, self.feed_scroll.scroll_to_bottom)

        detail_btn.bind("<Button-1>", toggle_details)
        foot = tk.Frame(parent, bg=bg)
        foot.pack(fill="x", pady=(5, 0))
        link_label(foot, "复制摘要", lambda: self._copy_text(
            f"体检摘要 · {res.get('name') or ''} · 健康度 {score}：{res.get('summary') or ''}", "已复制体检摘要"),
            bg=bg, font=F(8.5)).pack(side="left", padx=(0, 10))
        link_label(foot, "重新检测", lambda: self.run_check(res.get("module") or ""), bg=bg, font=F(8.5)).pack(side="left")

    # ---- 命令行面板
    def _build_cmd_panel(self, panel: tk.Frame):
        wrap = tk.Frame(panel, bg=C["bg"])
        wrap.pack(fill="both", expand=True, padx=24, pady=18)
        title_row = tk.Frame(wrap, bg=C["bg"])
        title_row.pack(fill="x")
        tk.Label(title_row, text="手动命令行", bg=C["bg"], fg=C["text"], font=F(11.5, "bold")).pack(side="left")
        tk.Label(title_row, text="PowerShell · 高风险命令需确认 · 手动执行不保存执行前快照 · 执行中可取消",
                 bg=C["bg"], fg=C["muted"], font=F(8.5)).pack(side="left", padx=(10, 0))
        self.cmd_hint = tk.Label(wrap, text="", bg=C["bg"], fg=C["text2"], font=F(8.8), anchor="w", justify="left")
        self.cmd_hint.pack(fill="x", pady=(6, 8))
        row = tk.Frame(wrap, bg=C["panel"], highlightbackground=C["border"], highlightthickness=1)
        row.pack(fill="x")
        tk.Label(row, text="PS>", bg=C["panel"], fg=C["green_text"], font=(FAM_MONO, 10, "bold")).pack(side="left", padx=(12, 6), pady=8)
        self.cmd_input = tk.Entry(row, bd=0, highlightthickness=0, bg=C["panel"], fg=C["text"], font=FM(10),
                                  insertbackground=C["text"])
        self.cmd_input.pack(side="left", fill="x", expand=True, pady=8)
        self.cmd_input.bind("<Return>", lambda _e: (self.run_command(), "break")[1])
        self.cmd_input.bind("<Up>", lambda _e: self._cmd_history_step(-1))
        self.cmd_input.bind("<Down>", lambda _e: self._cmd_history_step(1))
        self.cmd_elev_wrap = tk.Frame(row, bg=C["panel"])
        self.cmd_elev_var = tk.BooleanVar(value=False)
        tk.Checkbutton(self.cmd_elev_wrap, text="管理员", variable=self.cmd_elev_var, bg=C["panel"],
                       fg=C["text2"], activebackground=C["panel"], selectcolor="#ffffff", font=F(8.8),
                       highlightthickness=0, bd=0).pack()
        self.cmd_elev_wrap.pack(side="left", padx=(4, 6))
        self.btn_cmd_run = PillButton(row, "执行", command=self.run_command, bg=C["dark"], fg="#ffffff",
                                      hover_bg=C["dark_hover"], font=F(9.3, "bold"), padx=16, pady=5, radius=13)
        self.btn_cmd_run.pack(side="right", padx=8, pady=4)
        self.btn_cmd_stop = PillButton(row, "停止", command=self.cancel_command, bg="#ffffff", fg=C["red_text"],
                                       hover_bg=C["red_bg"], border=C["border_strong"], font=F(9.3, "bold"),
                                       padx=14, pady=5, radius=13)
        out_tools = tk.Frame(wrap, bg=C["bg"])
        out_tools.pack(fill="x", pady=(10, 0))
        tk.Label(out_tools, text="命令输出（↑/↓ 可翻阅历史命令）", bg=C["bg"], fg=C["muted"],
                 font=F(8.5)).pack(side="left")
        self.btn_cmd_save = PillButton(out_tools, "保存输出", command=self._cmd_save_output, bg="#ffffff",
                                       fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"],
                                       font=F(8.4), padx=10, pady=4, radius=9)
        self.btn_cmd_save.pack(side="right")
        self.btn_cmd_copy = PillButton(out_tools, "复制输出", command=self._cmd_copy_output, bg="#ffffff",
                                       fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"],
                                       font=F(8.4), padx=10, pady=4, radius=9)
        self.btn_cmd_copy.pack(side="right", padx=(0, 5))
        self.btn_cmd_clear = PillButton(out_tools, "清空输出", command=self._cmd_clear_output, bg="#ffffff",
                                        fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"],
                                        font=F(8.4), padx=10, pady=4, radius=9)
        self.btn_cmd_clear.pack(side="right", padx=(0, 5))
        out_box = tk.Frame(wrap, bg=C["panel"], highlightbackground=C["border"], highlightthickness=1)
        out_box.pack(fill="both", expand=True, pady=(6, 0))
        self.cmd_output = tk.Text(out_box, width=1, wrap="word", bd=0, highlightthickness=0, padx=12, pady=10,
                                  bg=C["panel"], fg=C["text2"], font=FM(9.3), state="disabled",
                                  selectbackground=C["select_bg"], spacing1=1, spacing3=2)
        self.cmd_output.pack(side="left", fill="both", expand=True)
        sb = tk.Scrollbar(out_box, orient="vertical", command=self.cmd_output.yview)
        sb.pack(side="right", fill="y")
        self.cmd_output.configure(yscrollcommand=sb.set)
        self._set_cmd_output("（输出将显示在这里）", placeholder=True)

    def _set_cmd_output(self, text: str, placeholder=False):
        try:
            self.cmd_output.configure(state="normal")
            self.cmd_output.delete("1.0", "end")
            self.cmd_output.insert("1.0", text)
            if placeholder:
                self.cmd_output.tag_add("dim", "1.0", "end")
                self.cmd_output.tag_configure("dim", foreground=C["faint"])
            else:
                for t in ("dim",):
                    self.cmd_output.tag_remove(t, "1.0", "end")
            self.cmd_output.configure(state="disabled")
        except Exception:  # noqa: BLE001
            pass

    def _cmd_output_raw(self) -> str:
        try:
            raw = str(self.cmd_output.get("1.0", "end") or "").strip()
        except Exception:  # noqa: BLE001
            return ""
        if raw == "（输出将显示在这里）":
            return ""
        return raw

    def _cmd_history_step(self, delta: int):
        hist = list(getattr(self, "cmd_history", []) or [])
        if not hist:
            return "break"
        pos = int(getattr(self, "_cmd_hist_pos", len(hist)))
        pos = max(0, min(len(hist), pos + int(delta)))
        self._cmd_hist_pos = pos
        try:
            self.cmd_input.delete(0, "end")
            if pos < len(hist):
                self.cmd_input.insert(0, hist[pos])
        except Exception:  # noqa: BLE001
            pass
        return "break"

    def _cmd_copy_output(self):
        text = self._cmd_output_raw()
        if not text:
            show_toast(self.root, "暂无可复制的命令输出", 2200)
            return
        self._copy_text(text)

    def _cmd_save_output(self):
        text = self._cmd_output_raw()
        if not text:
            show_toast(self.root, "暂无可保存的命令输出", 2200)
            return
        tag = datetime.now().strftime("%Y%m%d_%H%M%S")
        target = filedialog.asksaveasfilename(
            parent=self.root, title="保存命令输出", initialfile=f"命令输出_{tag}.txt",
            defaultextension=".txt", filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")])
        if not target:
            return
        try:
            Path(target).write_text(text, encoding="utf-8")
            show_toast(self.root, f"已保存命令输出：{target}", 3400)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"保存命令输出失败：{exc}", 4000)

    def _cmd_clear_output(self):
        if getattr(self, "_cmd_running", False):
            show_toast(self.root, "命令正在执行中，请先停止或等待完成后再清空输出", 2400)
            return
        self._set_cmd_output("（输出将显示在这里）", placeholder=True)

    def cancel_command(self):
        """取消正在执行的手动命令：本机将终止 PowerShell 进程树，远程等待返回。"""
        if not getattr(self, "_cmd_running", False):
            return
        ev = getattr(self, "_cmd_cancel", None)
        if ev is not None:
            ev.set()
        try:
            self.btn_cmd_stop.set_disabled(True)
            self.btn_cmd_stop.set_text("正在停止…")
        except Exception:  # noqa: BLE001
            pass
        show_toast(self.root, "正在取消命令执行（本机会终止 PowerShell 进程树；远程需等待对方返回）…", 3000)

    def run_command(self):
        if getattr(self, "_cmd_running", False):
            show_toast(self.root, "命令正在执行中，请等待或点击「停止」", 2400)
            return
        cmd = self.cmd_input.get().strip()
        if not cmd:
            return
        if not self.require_online():
            return
        dev = self.active_device()
        tag = f"[{dev.get('name')}] " if dev else ""
        elevate = bool(self.cmd_elev_var.get()) and not dev
        risk = []
        try:
            risk = list(fixes.lint_commands(cmd) or [])
        except Exception:  # noqa: BLE001
            risk = []
        hostname = (self.status or {}).get("hostname") or ""
        if dev:
            target_name = f"远程电脑「{dev.get('name')}」（{dev.get('host')}:{dev.get('port')}）"
            priv = "管理员（远程设备当前权限）" if dev.get("elevated") else "标准用户（远程设备当前权限）"
        else:
            target_name = f"本机「{hostname}」"
            priv = "管理员（执行时弹出 UAC 确认）" if elevate else "标准用户"
        target_desc = f"执行目标：{target_name} · 权限：{priv}"
        preview_cmd = cmd if len(cmd) <= 300 else cmd[:300] + "…"
        if risk:
            msg = ("检测到高风险命令，需确认后才会执行：\n\n" + "\n".join(f"· {r}" for r in risk) +
                   f"\n\n{target_desc}\n命令：{preview_cmd}\n\n确定强制继续执行吗？")
            if not self._confirm("高风险命令确认", msg):
                self._set_cmd_output(f"PS> {tag}{cmd}\n\n已取消执行（高风险命令未确认）")
                return
        elif dev:
            msg = (f"即将在远程电脑上执行命令，请确认目标设备与权限：\n\n{target_desc}\n"
                   f"命令：{preview_cmd}\n\n确定执行吗？")
            if not self._confirm_remote_command(str(dev.get("id") or ""), "远程命令确认", msg):
                self._set_cmd_output(f"PS> {tag}{cmd}\n\n已取消执行")
                return
        history = [h for h in (getattr(self, "cmd_history", []) or []) if h != cmd]
        history.append(cmd)
        self.cmd_history = history[-50:]
        self._cmd_hist_pos = len(self.cmd_history)
        self._save_ui_state()
        risk_line = f"\n风险提示：{'；'.join(risk)}" if risk else ""
        header = f"PS> {tag}{cmd}\n{target_desc}{risk_line}"
        self._set_cmd_output(header + "\n\n正在执行…")
        self._cmd_running = True
        self._cmd_cancel = threading.Event()
        cancel_event = self._cmd_cancel
        self.btn_cmd_run.set_disabled(True)
        self.btn_cmd_run.set_text("执行中…")
        self.btn_cmd_stop.set_disabled(False)
        self.btn_cmd_stop.set_text("停止")
        if not self.btn_cmd_stop.winfo_manager():
            self.btn_cmd_stop.pack(side="right", padx=(0, 4), pady=4, before=self.btn_cmd_run)
        dev_id = dev.get("id") if dev else None
        t0 = time.time()

        def reset_buttons():
            self._cmd_running = False
            self._cmd_cancel = None
            try:
                self.btn_cmd_run.set_disabled(False)
                self.btn_cmd_run.set_text("执行")
                self.btn_cmd_stop.set_disabled(False)
                self.btn_cmd_stop.set_text("停止")
                self.btn_cmd_stop.pack_forget()
            except Exception:  # noqa: BLE001
                pass

        def work():
            rec = devices.get_device(dev_id) if dev_id else None
            set_active_device(rec)
            set_cancel_event(cancel_event.is_set)
            try:
                return run_script(cmd, timeout=90, elevate=elevate)
            finally:
                set_cancel_event(None)
                set_active_device(None)

        def done(res):
            reset_buttons()
            out = str(res.get("stdout") or "").rstrip()
            err = str(res.get("stderr") or "").rstrip()
            text = out
            if err:
                text += ("\n\n[stderr]\n" if text else "[stderr]\n") + err
            ms = int((time.time() - t0) * 1000)
            if res.get("cancelled"):
                if not text:
                    text = "（已取消，无输出）"
                self._set_cmd_output(
                    header + f"\n状态：已取消 · 耗时 {ms}ms\n"
                    f"──────────────────────────────\n{text}"
                )
            else:
                if not text:
                    text = "（无输出）"
                flags = []
                if res.get("elevated"):
                    flags.append("管理员权限")
                if res.get("timed_out"):
                    flags.append("已超时")
                extra = (" · " + " · ".join(flags)) if flags else ""
                self._set_cmd_output(
                    header + f"\n退出码：{res.get('exit_code')}{extra} · 耗时 {ms}ms\n"
                    f"──────────────────────────────\n{text}"
                )
            if dev:
                self.refresh_devices(True)

        def fail(exc):
            reset_buttons()
            self._set_cmd_output(header + f"\n\n执行失败：{exc}")

        self._run_async(work, done, fail)

    # ============================================================ 顶栏 / 模型设置
    def _fit_topbar(self, force: bool = False):
        """按顶栏左侧可用宽度自适应：系统详情（OS/权限）空间不足时隐藏，设备名过长时省略，
        保证右侧页签 / 模型徽标 / 新会话 / 修改确认与还原按钮始终完整显示。"""
        if not hasattr(self, "top_left_box"):
            return
        try:
            avail = int(self.top_left_box.winfo_width())
            if avail <= 1:
                return
            dot_w = max(12, int(self.top_dot.winfo_reqwidth()))
            state_on = bool(getattr(self, "_top_state_show", False)) and bool(self._top_state_text)
            state_text = self._top_state_text if state_on else ""
            state_w = (self._top_state_font.measure(state_text) + 16) if state_text else 0
            state_gap = 7 if state_text else 0
            host_full = str(self._top_host_text or "")
            os_full = str(self._top_os_text or "")
            host_full_w = self._top_host_font.measure(host_full)
            base = dot_w + 4 + state_w + state_gap
            if not self.left_visible:
                base += self.show_devices_btn.winfo_reqwidth() + 6
            host_max = max(0, avail - base)
            show_os = False
            os_max = 0
            if os_full:
                room = host_max - host_full_w - 6
                if room >= 56:
                    show_os = True
                    os_max = room
            if show_os:
                host_text = host_full if host_full_w <= host_max else elide_text(host_full, self._top_host_font, host_max)
                os_text = elide_text(os_full, self._top_os_font, os_max)
                # v3.0.33：顶栏新增 SSH 页签后更紧凑；系统名过长被省略时优先保留末段权限（标准用户 / 管理员），避免权限信息被截掉
                if os_text != os_full and " · " in os_full:
                    suffix = os_full.rsplit(" · ", 1)[-1]
                    if self._top_os_font.measure("… · " + suffix) <= os_max:
                        os_text = "… · " + suffix
            else:
                os_text = ""
                host_budget = max(host_max, min(host_full_w, 24))
                host_text = host_full if host_full_w <= host_budget else elide_text(host_full, self._top_host_font, host_budget)
            sig = (avail, host_text, os_text, state_text)
            if not force and getattr(self, "_top_fit_sig", None) == sig:
                return
            self._top_fit_sig = sig
            if str(self.top_host.cget("text")) != host_text:
                self.top_host.configure(text=host_text)
            if state_on:
                if not self.top_state.winfo_manager():
                    self.top_state.pack(side="left", padx=(7, 0), after=self.top_host)
            elif self.top_state.winfo_manager():
                self.top_state.pack_forget()
            if os_text:
                if str(self.top_os.cget("text")) != os_text:
                    self.top_os.configure(text=os_text)
                if not self.top_os.winfo_manager():
                    self.top_os.pack(side="left", padx=(6, 0),
                                      after=(self.top_state if state_on else self.top_host))
            elif self.top_os.winfo_manager():
                self.top_os.pack_forget()
        except Exception:  # noqa: BLE001
            pass

    def update_topbar(self):
        dev = self.active_device()
        st = self.status or {}
        if not dev:
            self._top_host_text = f"{st.get('hostname') or '本机'} · 本机"
            self._top_os_text = f"{short_os(st.get('os'))} · {'管理员' if st.get('is_admin') else '标准用户'}"
            self._top_os_fg = C["muted"]
            self.top_dot.configure(fg=C["green"])
            self._top_state_show = False
            self._top_state_text = ""
        else:
            key, state_text, dot, _hint = self._device_state(dev)
            self._top_host_text = f"{dev.get('name')} · 远程"
            os_fg = C["muted"]
            if key in ("offline", "auth", "pair_denied"):
                os_fg = C["red_text"]
            elif key == "disconnected":
                os_fg = C["amber_text"]
            elif key == "busy":
                os_fg = C["blue_text"]
            self._top_os_text = f"{topbar_os(dev.get('os') or '')} · {'管理员' if dev.get('elevated') else '标准用户'}"
            self._top_os_fg = os_fg
            self.top_dot.configure(fg=dot)
            # 仅异常状态（离线 / 已断开 / 配对码已变更 / 对方已移除信任）显示高亮徽标，点击即可重连；正常在线时不占顶栏空间
            if key in ("offline", "auth", "pair_denied", "disconnected"):
                badge = {"offline": "离线 · 重连", "auth": "配对码已变更", "pair_denied": "对方已移除信任 · 重连",
                         "disconnected": "已断开 · 重连"}[key]
                sbg, sfg = STATE_STYLES[key]
                self._top_state_text = badge
                self._top_state_show = True
                self.top_state.configure(text=badge, bg=sbg, fg=sfg)
            else:
                self._top_state_text = ""
                self._top_state_show = False
        if hasattr(self, "top_os"):
            self.top_os.configure(text=self._top_os_text, fg=self._top_os_fg)
        self._fit_topbar(force=True)
        # 命令面板提示
        if hasattr(self, "cmd_hint"):
            if dev:
                self.cmd_hint.configure(
                    text=f"执行目标：远程电脑 {dev.get('name')}（{dev.get('host')}:{dev.get('port')}）· 权限：{'管理员' if dev.get('elevated') else '标准用户'} · 命令将在对方电脑上执行",
                    fg=C["amber_text"])
                self.cmd_elev_wrap.pack_forget()
                self.cmd_elev_var.set(False)
            else:
                self.cmd_hint.configure(
                    text=f"执行目标：本机 {st.get('hostname') or ''} · 权限：{'管理员' if st.get('is_admin') else '标准用户（勾选管理员将弹出 UAC）'}",
                    fg=C["text2"])
                if not self.cmd_elev_wrap.winfo_ismapped():
                    self.cmd_elev_wrap.pack(side="left", padx=(4, 6), before=self.btn_cmd_run)

    def apply_config(self):
        cfg = self.config or {"llm": {}}
        llm_cfg = cfg.get("llm") or {}
        configured = bool((llm_cfg.get("base_url") or "").strip())
        if configured:
            active_id = str(cfg.get("active_model_id") or "")
            active = next((m for m in (cfg.get("models") or [])
                           if isinstance(m, dict) and str(m.get("id") or "") == active_id), None)
            full_name = model_profile_name(active) if active is not None else str(llm_cfg.get("model") or "未设置模型名")
            self._model_full_text = full_name
            disp = elide_text(full_name, self._top_model_font, 108) if hasattr(self, "_top_model_font") else full_name
            self.model_pill.set_text(disp or full_name)
            self.model_pill.set_style(bg=C["panel"], fg=C["text2"], hover_bg=C["hover"],
                                      border=C["border_strong"], hover_border=C["border_strong"])
        else:
            self._model_full_text = "未配置模型接口"
            self.model_pill.set_text("未配置模型接口")
            self.model_pill.set_style(bg=C["amber_bg"], fg=C["amber_text"], hover_bg=C["amber_bg"],
                                      border=C["amber_border"], hover_border=C["amber_border"])
        if self.status is not None:
            self.status["model"] = llm_cfg.get("model") or ""
            self.status["base_url_configured"] = configured

    def model_menu_entries(self) -> list[dict]:
        """顶栏模型切换菜单的数据：标题、附加信息（模型名 / 接口主机）与是否当前启用。"""
        models = [m for m in ((self.config or {}).get("models") or []) if isinstance(m, dict)]
        active_id = str((self.config or {}).get("active_model_id") or "")
        entries = []
        for profile in models:
            mid = str(profile.get("id") or "")
            title = model_profile_name(profile)
            raw = str(profile.get("base_url") or "").strip()
            host = ""
            if raw:
                host = re.sub(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", "", raw).strip("/").split("/", 1)[0]
            bits = [b for b in (str(profile.get("model") or "").strip(), host) if b and b != title]
            entries.append({
                "id": mid, "title": title, "sub": "  ·  ".join(dict.fromkeys(bits))[:64],
                "active": bool(mid) and mid == active_id,
            })
        return entries

    def _close_model_popup(self):
        win = getattr(self, "_model_popup", None)
        self._model_popup = None
        bind = getattr(self, "_model_popup_bind", None)
        self._model_popup_bind = None
        if bind:
            try:
                self.root.unbind("<Button-1>", bind)
            except Exception:  # noqa: BLE001
                pass
        if win is not None:
            try:
                win.destroy()
            except Exception:  # noqa: BLE001
                pass

    def _on_model_popup_root_click(self, event):
        if self._model_popup is None:
            return
        if event.widget is getattr(self, "model_pill", None):
            return
        try:
            px, py = self._model_popup.winfo_rootx(), self._model_popup.winfo_rooty()
            pw, ph = self._model_popup.winfo_width(), self._model_popup.winfo_height()
            if px <= event.x_root < px + pw and py <= event.y_root < py + ph:
                return
        except Exception:  # noqa: BLE001
            pass
        self._close_model_popup()

    def open_model_menu(self):
        """顶栏模型选择：圆角卡片弹出列表，显示模型名 / 附加信息 / 当前勾选，底部可进入模型管理。"""
        entries = self.model_menu_entries()
        if not entries:
            self.open_settings()
            return
        if getattr(self, "_model_popup", None) is not None:
            self._close_model_popup()
            return
        card_w, row_h, pad, gap = 296, 44, 8, 3
        from .theme import _corner_inset
        ins = _corner_inset(16)
        header_h = 30
        manage_h = 38
        card_h = pad * 2 + 2 * ins + header_h + len(entries) * row_h + max(0, len(entries) - 1) * gap + 9 + manage_h
        pop = RoundedCardWindow(self.root, "切换模型", card_w, card_h, bg=C["panel"], radius=16, margin=6)
        self._model_popup = pop
        pop.bind("<Escape>", lambda _e: self._close_model_popup())
        tk.Label(pop.body, text="切换模型", bg=C["panel"], fg=C["muted"], font=F(8.4, "bold"),
                 anchor="w").pack(fill="x", padx=11, pady=(2, 5))
        title_font = F(9.6, "bold")
        sub_font = F(8.0)

        def make_row(parent, height, draw_fn, click_fn):
            canvas = tk.Canvas(parent, bg=C["panel"], highlightthickness=0, bd=0, height=height, cursor="hand2")
            canvas.pack(fill="x", padx=pad, pady=(0, 0))
            state = {"hover": False}

            def redraw(_e=None):
                cw, ch = canvas.winfo_width(), canvas.winfo_height()
                if cw <= 2 or ch <= 2:
                    return
                canvas.delete("all")
                draw_fn(canvas, cw, ch, state["hover"])
                if _e is not None and _e.type == "Leave":
                    # 鼠标离开时同步悬停态后重绘
                    pass

            canvas.bind("<Configure>", lambda _e: redraw())
            canvas.bind("<Enter>", lambda _e: (state.__setitem__("hover", True), redraw()))
            canvas.bind("<Leave>", lambda _e: (state.__setitem__("hover", False), redraw()))
            canvas.bind("<Button-1>", lambda _e: click_fn())
            canvas._redraw = redraw
            return canvas, redraw

        for idx, entry in enumerate(entries):
            active = bool(entry.get("active"))
            title = str(entry.get("title") or "")
            sub = str(entry.get("sub") or "")

            def draw(canvas, cw, ch, hover, title=title, sub=sub, active=active):
                if active or hover:
                    round_rect(canvas, 1, 1, cw - 1, ch - 1, 11,
                               fill="#e8f6ed" if active else "#f3f7f4",
                               outline="#cbe5d6" if active else "#f3f7f4")
                # 左侧状态圆点：当前模型为墨绿实心圆，其余为空心描边圆
                cx, cy = 17, ch / 2
                if active:
                    canvas.create_oval(cx - 5, cy - 5, cx + 5, cy + 5, fill=C["dark"], outline=C["dark"])
                    canvas.create_line(cx - 2.4, cy + 0.2, cx - 0.6, cy + 2.0, cx + 2.8, cy - 1.8,
                                       fill="#ffffff", width=1.5, capstyle="round", joinstyle="round")
                else:
                    canvas.create_oval(cx - 4.5, cy - 4.5, cx + 4.5, cy + 4.5, fill="", outline="#c3d4ca", width=1.4)
                text_x = 30
                avail = max(30, cw - text_x - 10)
                t = title
                while len(t) > 1 and tkfont.Font(root=canvas, font=title_font).measure(t) > avail:
                    t = t[:-1]
                if t != title:
                    t += "…"
                if sub:
                    canvas.create_text(text_x, ch / 2 - 8, text=t, anchor="w",
                                       fill=C["dark"] if active else C["text"], font=title_font)
                    s = sub
                    while len(s) > 1 and tkfont.Font(root=canvas, font=sub_font).measure(s) > avail:
                        s = s[:-1]
                    if s != sub:
                        s += "…"
                    canvas.create_text(text_x, ch / 2 + 10, text=s, anchor="w", fill=C["muted"], font=sub_font)
                else:
                    canvas.create_text(text_x, ch / 2, text=t, anchor="w",
                                       fill=C["dark"] if active else C["text"], font=title_font)

            row, redraw = make_row(pop.body, row_h, draw, lambda mid=str(entry.get("id") or ""): (
                self._close_model_popup(), self.activate_model(mid)))
            if idx < len(entries) - 1:
                row.pack_configure(pady=(0, gap))
        sep = tk.Frame(pop.body, bg=C["border"], height=1)
        sep.pack(fill="x", padx=10, pady=(7, 5))

        def draw_manage(canvas, cw, ch, hover):
            if hover:
                round_rect(canvas, 1, 1, cw - 1, ch - 1, 11, fill="#f3f7f4", outline="#f3f7f4")
            canvas.create_text(18, ch / 2, text="管理模型…", anchor="w", fill=C["text2"], font=F(9))
            canvas.create_text(cw - 16, ch / 2, text="›", anchor="e", fill=C["faint"], font=F(11, "bold"))

        manage_row, manage_redraw = make_row(pop.body, manage_h, draw_manage,
                                             lambda: (self._close_model_popup(), self.open_settings()))
        manage_row.pack_configure(pady=(0, 0))
        x = self.model_pill.winfo_rootx() + self.model_pill.winfo_width() - card_w
        y = self.model_pill.winfo_rooty() + self.model_pill.winfo_height() + 4
        try:
            pop.show_at(x, y)
            pop.update_idletasks()
            for child in pop.body.winfo_children():
                fn = getattr(child, "_redraw", None)
                if fn:
                    fn()
        except Exception:  # noqa: BLE001
            pass
        self._model_popup_bind = self.root.bind("<Button-1>", self._on_model_popup_root_click, add="+")
        try:
            pop._bring_above()
        except Exception:  # noqa: BLE001
            pass

    def activate_model(self, model_id: str):
        """切换当前启用的模型配置（不改动各模型自身参数）。"""
        model_id = str(model_id or "")
        if not model_id or model_id == str((self.config or {}).get("active_model_id") or ""):
            return
        try:
            cfg = state.update_config({"active_model_id": model_id})
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"切换模型失败：{exc}", 3600)
            return
        self.config = cfg
        self.status = local_status()
        self.apply_config()
        self.update_topbar()
        active = next((m for m in (cfg.get("models") or [])
                       if isinstance(m, dict) and str(m.get("id") or "") == model_id), None)
        show_toast(self.root, f"已切换模型：{model_profile_name(active or {})}", 2400)

    @staticmethod
    def _fmt_bytes(n) -> str:
        try:
            v = float(n or 0)
        except Exception:  # noqa: BLE001
            v = 0.0
        if v < 1024:
            return f"{int(v)} B"
        if v < 1024 * 1024:
            return f"{v / 1024:.1f} KB"
        if v < 1024 * 1024 * 1024:
            return f"{v / 1024 / 1024:.1f} MB"
        return f"{v / 1024 / 1024 / 1024:.2f} GB"

    def open_maintenance(self):
        cur = getattr(self, "_maintenance_dialog", None)
        if cur is not None:
            try:
                if cur.winfo_exists():
                    cur.lift()
                    cur.focus_force()
                    return cur
            except Exception:  # noqa: BLE001
                pass
            self._maintenance_dialog = None
        dlg = tk.Toplevel(self.root)
        self._maintenance_dialog = dlg
        dlg.title("运行数据维护")
        dlg.configure(bg=C["panel"])
        dlg.transient(self.root)
        dlg.resizable(False, False)
        center_window(dlg, 700, 600, self.root)
        body = tk.Frame(dlg, bg=C["panel"])
        body.pack(fill="both", expand=True, padx=18, pady=14)
        tk.Label(body, text="运行数据维护", bg=C["panel"], fg=C["text"], font=F(12.5, "bold")).pack(anchor="w")
        tk.Label(body, text="查看运行数据占用并按类别清理运行缓存；待确认、执行中、还原中方案的执行前快照始终保留。\n"
                            "每个类别都会先列出将清理/轮转的内容并再次确认；会话、导出报告、修改方案等业务数据不会被清理。",
                 bg=C["panel"], fg=C["muted"], font=F(8.5), justify="left", wraplength=650).pack(anchor="w", pady=(3, 9))

        stats_grid = tk.Frame(body, bg=C["panel"])
        stats_grid.pack(fill="x")
        stat_vars = {}
        specs = (("total", "总占用"), ("records", "主体数据（会话/报告/方案/设备等）"),
                 ("backups", "备份占用"), ("tmp", "临时文件 data/tmp"),
                 ("screenshots", "截图目录"), ("hostinfo", "主机信息报告"),
                 ("logs", "运行日志"))
        for idx, (key, title) in enumerate(specs):
            cell = tk.Frame(stats_grid, bg="#ffffff", highlightbackground=C["border"], highlightthickness=1)
            if idx == len(specs) - 1:
                # v3.0.51：最后一项（运行日志）通栏显示，不再留下右下角空白
                cell.grid(row=idx // 2, column=0, columnspan=2, sticky="nsew", padx=0, pady=(0, 5))
            else:
                cell.grid(row=idx // 2, column=idx % 2, sticky="nsew",
                          padx=(0 if idx % 2 == 0 else 5, 5 if idx % 2 == 0 else 0), pady=(0, 5))
            stats_grid.grid_columnconfigure(idx % 2, weight=1, uniform="maint")
            tk.Label(cell, text=title, bg="#ffffff", fg=C["muted"], font=F(8.5, "bold"), anchor="w").pack(
                fill="x", padx=11, pady=(7, 1))
            val = tk.StringVar(value="读取中…")
            stat_vars[key] = val
            tk.Label(cell, textvariable=val, bg="#ffffff", fg=C["text"], font=F(9.1, "bold"), anchor="w",
                     justify="left", wraplength=310).pack(fill="x", padx=11, pady=(0, 8))
        detail_var = tk.StringVar(value="")
        stat_vars["records_detail"] = detail_var
        tk.Label(body, textvariable=detail_var, bg=C["panel"], fg=C["muted"], font=F(8.4), anchor="w",
                 justify="left", wraplength=650).pack(fill="x", pady=(2, 0))

        policy = {}
        try:
            policy = maintenance.get_policy()
        except Exception:  # noqa: BLE001
            policy = dict(maintenance.POLICY_DEFAULTS)

        opt_box = tk.Frame(body, bg="#f9fafb", highlightbackground=C["border"], highlightthickness=1)
        opt_box.pack(fill="x", pady=(4, 0))
        opt_title = tk.Frame(opt_box, bg="#f9fafb")
        opt_title.pack(fill="x", padx=11, pady=(8, 0))
        tk.Label(opt_title, text="保留策略（保存后用于预览、清理与下次启动自动清理）", bg="#f9fafb",
                 fg=C["text2"], font=F(8.8, "bold")).pack(side="left")
        policy_entries = {}

        def add_policy_row(parent, label, key):
            tk.Label(parent, text=label, bg="#f9fafb", fg=C["text2"], font=F(8.5)).pack(side="left")
            ent = tk.Entry(parent, bg="#ffffff", fg=C["text"], relief="flat", highlightthickness=1,
                           highlightbackground=C["border"], highlightcolor=C["blue"], font=F(9.3), width=6)
            ent.pack(side="left", ipady=2, padx=(4, 14))
            ent.insert(0, str(policy.get(key, maintenance.POLICY_DEFAULTS[key])))
            policy_entries[key] = ent
            return ent

        row1 = tk.Frame(opt_box, bg="#f9fafb")
        row1.pack(fill="x", padx=11, pady=(5, 0))
        add_policy_row(row1, "旧备份保留天数", "backup_keep_days")
        add_policy_row(row1, "至少保留备份数", "backup_keep_latest")
        row2 = tk.Frame(opt_box, bg="#f9fafb")
        row2.pack(fill="x", padx=11, pady=(4, 0))
        add_policy_row(row2, "截图保留天数", "screenshot_keep_days")
        add_policy_row(row2, "至少保留截图数", "screenshot_keep_latest")
        row3 = tk.Frame(opt_box, bg="#f9fafb")
        row3.pack(fill="x", padx=11, pady=(4, 8))
        add_policy_row(row3, "主机信息保留天数", "hostinfo_keep_days")
        add_policy_row(row3, "至少保留主机信息数", "hostinfo_keep_latest")

        result_lbl = tk.Label(body, text="", bg=C["panel"], fg=C["muted"], font=F(8.6), anchor="w",
                              justify="left", wraplength=620)

        def render_stats(s):
            s = s or {}
            b = s.get("backups") or {}
            t = s.get("tmp") or {}
            sh = s.get("screenshots") or {}
            hi = s.get("hostinfo") or {}
            lg = s.get("logs") or {}
            rc = s.get("records") or {}
            total = s.get("total") or {}
            db = s.get("data_backups") or {}
            protected = f" · 保护 {b.get('protected', 0)} 个" if b.get("protected") else ""
            dbackup_text = f" · 数据备份 {db.get('count', 0)} 份 / {self._fmt_bytes(db.get('bytes'))}" if db else ""
            stat_vars["total"].set(f"{self._fmt_bytes(total.get('bytes'))} · {total.get('files', 0)} 个文件")
            stat_vars["records"].set(f"{self._fmt_bytes(rc.get('bytes'))} · {rc.get('files', 0)} 个文件")
            stat_vars["backups"].set(f"{self._fmt_bytes(b.get('bytes'))} · {b.get('count', 0)} 个目录 / {b.get('files', 0)} 个文件{protected}{dbackup_text}")
            stat_vars["tmp"].set(f"{self._fmt_bytes(t.get('bytes'))} · {t.get('files', 0)} 个文件")
            stat_vars["screenshots"].set(f"{self._fmt_bytes(sh.get('bytes'))} · {sh.get('files', 0)} 个文件")
            stat_vars["hostinfo"].set(f"{self._fmt_bytes(hi.get('bytes'))} · {hi.get('files', 0)} 个文件")
            stat_vars["logs"].set(f"{self._fmt_bytes(lg.get('bytes'))} · {len(lg.get('files') or [])} 个文件")
            hist = rc.get("history") or {}
            rep = rc.get("report") or {}
            fxs = rc.get("fixes") or {}
            if rc:
                detail_var.set(
                    f"主体数据明细：会话历史 {self._fmt_bytes(hist.get('bytes'))}（{hist.get('messages', 0)} 条消息）"
                    f" · 导出报告 {self._fmt_bytes(rep.get('bytes'))}（{rep.get('entries', 0)} 条记录）"
                    f" · 修改方案 {self._fmt_bytes(fxs.get('bytes'))}（{fxs.get('count', 0)} 个）")
            else:
                detail_var.set("")

        def refresh_stats(fresh: bool = False):
            if not dlg.winfo_exists():
                return
            self._run_async(lambda: maintenance.stats(fresh=fresh), render_stats,
                            lambda exc: result_lbl.configure(text=f"读取运行数据失败：{exc}", fg=C["red_text"]))

        def open_data_dir():
            try:
                maintenance.open_data_dir()
                result_lbl.configure(text="已打开数据目录（资源管理器）", fg=C["green_text"])
            except Exception as exc:  # noqa: BLE001
                result_lbl.configure(text=f"打开数据目录失败：{exc}", fg=C["red_text"])

        def read_policy() -> dict:
            patch = {}
            for key, default in maintenance.POLICY_DEFAULTS.items():
                ent = policy_entries.get(key)
                if ent is None:
                    # 自动数据备份 / 审计锚点间隔等新增策略不在此弹窗的六项输入框内，保留当前已保存值
                    continue
                try:
                    value = max(0, int(str(ent.get()).strip()))
                except Exception:  # noqa: BLE001
                    value = int(default)
                patch[key] = value
            return patch

        action_buttons = []

        def set_busy(busy: bool):
            for btn in action_buttons:
                try:
                    btn.set_disabled(bool(busy))
                except Exception:  # noqa: BLE001
                    pass

        def save_policy_clicked():
            try:
                saved = maintenance.save_policy(read_policy())
            except Exception as exc:  # noqa: BLE001
                result_lbl.configure(text=f"保存保留策略失败：{exc}", fg=C["red_text"])
                return
            policy.update(saved)
            for key, ent in policy_entries.items():
                ent.delete(0, "end")
                ent.insert(0, str(saved.get(key, maintenance.POLICY_DEFAULTS[key])))
            result_lbl.configure(text="保留策略已保存：后续预览、清理与下次启动自动清理均按此策略执行。", fg=C["green_text"])
            refresh_stats(fresh=True)

        def do_cleanup(targets):
            if not dlg.winfo_exists():
                return
            pol = read_policy()
            result_lbl.configure(text="正在统计将清理的内容…", fg=C["muted"])
            set_busy(True)

            def with_policy(extra: dict) -> dict:
                kwargs = {"targets": list(targets), **extra}
                if "backups" in targets:
                    kwargs["keep_days"] = pol["backup_keep_days"]
                    kwargs["keep_latest"] = pol["backup_keep_latest"]
                if "screenshots" in targets:
                    kwargs["screenshots_days"] = pol["screenshot_keep_days"]
                    kwargs["screenshots_latest"] = pol["screenshot_keep_latest"]
                if "hostinfo" in targets:
                    kwargs["hostinfo_days"] = pol["hostinfo_keep_days"]
                    kwargs["hostinfo_latest"] = pol["hostinfo_keep_latest"]
                return kwargs

            def preview_work():
                return maintenance.preview_all(**with_policy({}))

            def preview_done(pv):
                if not dlg.winfo_exists():
                    return
                acts = (pv or {}).get("actions") or {}
                lines = []
                if "backups" in acts:
                    b = acts.get("backups") or {}
                    lines.append(f"旧备份：清理 {b.get('removed', 0)} 个（释放 {self._fmt_bytes(b.get('freed'))}）；"
                                 f"保留最近 {pol['backup_keep_days']} 天且至少最近 {pol['backup_keep_latest']} 个，"
                                 "待确认/执行中/还原中方案的快照始终保留")
                if "tmp" in acts:
                    t = acts.get("tmp") or {}
                    lines.append(f"临时文件 data/tmp：清理 {t.get('removed', 0)} 个（释放 {self._fmt_bytes(t.get('freed'))}）")
                if "screenshots" in acts:
                    sh = acts.get("screenshots") or {}
                    lines.append(f"旧截图：清理 {sh.get('removed', 0)} 张（释放 {self._fmt_bytes(sh.get('freed'))}）；"
                                 f"保留最近 {pol['screenshot_keep_days']} 天且至少最近 {pol['screenshot_keep_latest']} 张")
                if "hostinfo" in acts:
                    hi = acts.get("hostinfo") or {}
                    lines.append(f"主机信息报告：清理 {hi.get('removed', 0)} 个（释放 {self._fmt_bytes(hi.get('freed'))}）；"
                                 f"保留最近 {pol['hostinfo_keep_days']} 天且至少最近 {pol['hostinfo_keep_latest']} 个")
                if "logs" in acts:
                    lg = acts.get("logs") or {}
                    if lg.get("rotated"):
                        names = "、".join(str(n) for n in (lg.get("files") or [])) or "超限日志"
                        lines.append(f"运行日志：轮转 {lg.get('rotated', 0)} 个超过 2 MB 的日志（{names}；"
                                     "重命名为 .1～.3 历史文件，保留最近 3 个历史文件，不删除日志内容）")
                    else:
                        lines.append("运行日志：当前没有超过 2 MB 的日志，无需轮转（不会删除日志内容）")
                msg = ("将对以下运行数据执行清理：\n" + "\n".join("· " + line for line in lines) +
                       "\n\n清理只影响上述运行数据，不会改动会话历史、导出报告、修改方案和操作记录。\n是否继续？")
                if not self._confirm("清理确认", msg):
                    set_busy(False)
                    result_lbl.configure(text="已取消清理", fg=C["muted"])
                    return
                result_lbl.configure(text="正在清理…", fg=C["muted"])

                def work():
                    return maintenance.cleanup_all(**with_policy({}))

                def done(res):
                    if not dlg.winfo_exists():
                        return
                    set_busy(False)
                    acts2 = (res or {}).get("actions") or {}
                    parts = []
                    if "backups" in acts2:
                        b = acts2.get("backups") or {}
                        parts.append(f"清理旧备份 {b.get('removed', 0)} 个（释放 {self._fmt_bytes(b.get('freed'))}）")
                    if "tmp" in acts2:
                        parts.append(f"临时文件 {(acts2.get('tmp') or {}).get('removed', 0)} 个")
                    if "screenshots" in acts2:
                        parts.append(f"旧截图 {(acts2.get('screenshots') or {}).get('removed', 0)} 张")
                    if "hostinfo" in acts2:
                        parts.append(f"主机信息 {(acts2.get('hostinfo') or {}).get('removed', 0)} 个")
                    if "logs" in acts2:
                        parts.append(f"日志轮转 {(acts2.get('logs') or {}).get('rotated', 0)} 个")
                    result_lbl.configure(text="清理完成：" + ("；".join(parts) or "无需清理"), fg=C["green_text"])
                    if res.get("stats"):
                        render_stats(res["stats"])
                    else:
                        refresh_stats(fresh=True)

                def err(exc):
                    if dlg.winfo_exists():
                        set_busy(False)
                        result_lbl.configure(text=f"清理失败：{exc}", fg=C["red_text"])

                self._run_async(work, done, err)

            def preview_err(exc):
                if dlg.winfo_exists():
                    set_busy(False)
                    result_lbl.configure(text=f"生成清理预览失败：{exc}", fg=C["red_text"])

            self._run_async(preview_work, preview_done, preview_err)

        def close_dlg():
            if getattr(self, "_maintenance_dialog", None) is dlg:
                self._maintenance_dialog = None
            try:
                dlg.destroy()
            except Exception:  # noqa: BLE001
                pass

        # v3.0.51：分类清理按钮单列一行、5 个按钮等宽对齐；底部左侧辅助入口、右侧保存与关闭
        clean_row1 = tk.Frame(body, bg=C["panel"])
        clean_row1.pack(fill="x", pady=(8, 0))
        _clean_labels = ("清理临时文件", "清理旧截图", "清理主机信息", "轮转超限日志", "一键清理旧备份")
        try:
            _clean_font = tkfont.Font(root=body, font=F(8.8, "bold"))
            _clean_text_w = max(_clean_font.measure(t) for t in _clean_labels)
        except Exception:  # noqa: BLE001
            _clean_text_w = 92
        _clean_btn_w = (664 - 4 * 8) // 5
        if _clean_text_w + 16 > _clean_btn_w:
            _clean_btn_w = _clean_text_w + 16
        b_tmp = PillButton(clean_row1, "清理临时文件", command=lambda: do_cleanup(["tmp"]),
                           bg="#ffffff", fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"],
                           font=F(8.8), padx=10, pady=5, radius=9, width=_clean_btn_w)
        b_tmp.pack(side="left", padx=(0, 8))
        b_shot = PillButton(clean_row1, "清理旧截图", command=lambda: do_cleanup(["screenshots"]),
                            bg="#ffffff", fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"],
                            font=F(8.8), padx=10, pady=5, radius=9, width=_clean_btn_w)
        b_shot.pack(side="left", padx=(0, 8))
        b_host = PillButton(clean_row1, "清理主机信息", command=lambda: do_cleanup(["hostinfo"]),
                            bg="#ffffff", fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"],
                            font=F(8.8), padx=10, pady=5, radius=9, width=_clean_btn_w)
        b_host.pack(side="left", padx=(0, 8))
        b_log = PillButton(clean_row1, "轮转超限日志", command=lambda: do_cleanup(["logs"]),
                           bg="#ffffff", fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"],
                           font=F(8.8), padx=10, pady=5, radius=9, width=_clean_btn_w)
        b_log.pack(side="left", padx=(0, 8))
        b_backup = PillButton(clean_row1, "一键清理旧备份", command=lambda: do_cleanup(["backups"]),
                              bg=C["dark"], fg="#ffffff", hover_bg=C["dark_hover"], font=F(8.8, "bold"),
                              padx=11, pady=5, radius=9, width=_clean_btn_w)
        b_backup.pack(side="left")
        self._maint_clean_buttons = [b_tmp, b_shot, b_host, b_log, b_backup]
        result_lbl.pack(fill="x", pady=(6, 0))
        clean_row2 = tk.Frame(body, bg=C["panel"])
        clean_row2.pack(fill="x", pady=(6, 0))
        b_data = PillButton(clean_row2, "打开数据目录", command=open_data_dir, bg="#ffffff", fg=C["text2"],
                            hover_bg=C["hover"], border=C["border_strong"], font=F(8.8), padx=11, pady=5,
                            radius=9)
        b_data.pack(side="left")
        # v3.0.35：远程审计入口统一收进数据维护弹窗
        b_audit = PillButton(clean_row2, "远程审计…", command=self.open_audit_dialog, bg="#ffffff", fg=C["text2"],
                             hover_bg=C["hover"], border=C["border_strong"], font=F(8.8), padx=11, pady=5,
                             radius=9)
        b_audit.pack(side="left", padx=(6, 0))
        # v3.0.58 第 3 项：数据备份与还原入口
        b_backups_dlg = PillButton(clean_row2, "数据备份…", command=self.open_data_backups_dialog, bg="#ffffff",
                                   fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"], font=F(8.8),
                                   padx=11, pady=5, radius=9)
        b_backups_dlg.pack(side="left", padx=(6, 0))
        b_close = PillButton(clean_row2, "关闭", command=close_dlg, bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                             border=C["border_strong"], font=F(8.8), padx=16, pady=5, radius=9)
        b_close.pack(side="right")
        b_save = PillButton(clean_row2, "保存保留策略", command=save_policy_clicked, bg="#ffffff", fg=C["text2"],
                            hover_bg=C["hover"], border=C["border_strong"], font=F(8.8), padx=11, pady=5,
                            radius=9)
        b_save.pack(side="right", padx=(0, 6))
        self._maint_footer_left = [b_data, b_audit, b_backups_dlg]
        self._maint_footer_right = [b_save, b_close]
        action_buttons.extend([b_tmp, b_shot, b_host, b_log, b_backup, b_data, b_save])

        dlg.protocol("WM_DELETE_WINDOW", close_dlg)
        dlg.bind("<Escape>", lambda _e: close_dlg())
        try:
            dlg.update_idletasks()
            h = min(max(420, dlg.winfo_reqheight() + 4), self.root.winfo_screenheight() - 80)
            center_window(dlg, 700, h, self.root)
        except Exception:  # noqa: BLE001
            pass
        refresh_stats()
        return dlg

    # ============================================================ 数据备份与还原（v3.0.58 第 3 项 / 增强）
    def open_data_backups_dialog(self):
        """数据备份与还原弹窗：搜索筛选 / 差异预览还原 / 导出 / 导入 / 删除 / 自动备份状态与设置。"""
        cur = getattr(self, "_backup_dialog", None)
        if cur is not None:
            try:
                if cur.winfo_exists():
                    cur.lift()
                    cur.focus_force()
                    return cur
            except Exception:  # noqa: BLE001
                pass
            self._backup_dialog = None
        dlg = tk.Toplevel(self.root)
        self._backup_dialog = dlg
        dlg.title("数据备份与还原")
        dlg.configure(bg=C["panel"])
        dlg.transient(self.root)
        dlg.resizable(False, False)
        center_window(dlg, 760, 640, self.root)
        body = tk.Frame(dlg, bg=C["panel"])
        body.pack(fill="both", expand=True, padx=18, pady=14)
        tk.Label(body, text="数据备份与还原", bg=C["panel"], fg=C["text"], font=F(12.5, "bold")).pack(anchor="w")
        tk.Label(body, text="对 data 目录做 ZIP 备份（清单 + 逐文件 SHA256）；备份含配置文件、操作记录、对话历史、笔记、"
                            "设备历史、审计锚点、数据库索引与审计链密钥，不含日志 / 截图 / 缓存。\n"
                            "还原前先预览差异并自动创建 pre-restore 安全备份，还原后重建数据库索引并校验审计链。",
                 bg=C["panel"], fg=C["muted"], font=F(8.5), justify="left", wraplength=700).pack(anchor="w", pady=(3, 8))

        policy = {}
        try:
            policy = maintenance.get_policy()
        except Exception:  # noqa: BLE001
            policy = dict(maintenance.POLICY_DEFAULTS)
        opt_row = tk.Frame(body, bg=C["panel"])
        opt_row.pack(fill="x", pady=(0, 2))
        auto_var = tk.BooleanVar(value=int(policy.get("data_backup_enabled", 1) or 0) == 1)
        tk.Checkbutton(opt_row, text="启用自动备份（后台按间隔执行）", variable=auto_var, bg=C["panel"],
                       fg=C["text2"], activebackground=C["panel"], selectcolor="#ffffff", font=F(8.6),
                       highlightthickness=0, bd=0).pack(side="left")
        tk.Label(opt_row, text="间隔（小时）", bg=C["panel"], fg=C["text2"], font=F(8.6)).pack(side="left", padx=(14, 4))
        interval_ent = tk.Entry(opt_row, bg="#ffffff", fg=C["text"], relief="flat", highlightthickness=1,
                                highlightbackground=C["border"], highlightcolor=C["blue"], font=F(9.3), width=6)
        interval_ent.pack(side="left", ipady=2)
        interval_ent.insert(0, str(policy.get("data_backup_interval_hours", 24)))
        PillButton(opt_row, "保存自动备份设置", command=lambda: save_auto(), bg="#ffffff", fg=C["text2"],
                   hover_bg=C["hover"], border=C["border_strong"], font=F(8.8), padx=10, pady=4,
                   radius=8).pack(side="right")

        auto_lbl = tk.Label(body, text="", bg=C["panel"], fg=C["muted"], font=F(8.5), anchor="w", justify="left")
        auto_lbl.pack(fill="x", pady=(2, 6))

        search_row = tk.Frame(body, bg=C["panel"])
        search_row.pack(fill="x", pady=(0, 6))
        search_var = tk.StringVar(value="")
        search_ent = tk.Entry(search_row, textvariable=search_var, bg="#ffffff", fg=C["text"], relief="flat",
                              highlightthickness=1, highlightbackground=C["border"], highlightcolor=C["blue"],
                              font=F(9.2))
        search_ent.pack(side="left", fill="x", expand=True, ipady=3)
        tk.Label(search_row, text="筛选", bg=C["panel"], fg=C["text2"], font=F(8.6)).pack(side="left", padx=(10, 4))
        filter_var = tk.StringVar(value="全部备份")
        filter_box = ttk.Combobox(search_row, textvariable=filter_var, state="readonly", width=11, font=F(9.0),
                                  values=("全部备份", "手动备份", "自动备份", "导入备份", "还原前备份", "校验失败"))
        filter_box.pack(side="left")

        result_lbl = tk.Label(body, text="", bg=C["panel"], fg=C["muted"], font=F(8.6), anchor="w",
                              justify="left", wraplength=700)
        list_box = tk.Frame(body, bg="#ffffff", highlightbackground=C["border"], highlightthickness=1)
        list_box.pack(fill="both", expand=True, pady=(2, 8))
        list_wrap = tk.Frame(list_box, bg="#ffffff")
        list_wrap.pack(fill="both", expand=True, padx=6, pady=6)
        listbox = tk.Listbox(list_wrap, bg="#ffffff", fg=C["text"], font=F(9.0), relief="flat", bd=0,
                             selectbackground=C["blue_bg"], selectforeground=C["text"], activestyle="none",
                             highlightthickness=0, exportselection=False)
        ysb = ttk.Scrollbar(list_wrap, orient="vertical", command=listbox.yview)
        listbox.configure(yscrollcommand=ysb.set)
        listbox.pack(side="left", fill="both", expand=True)
        ysb.pack(side="right", fill="y")
        state_data = {"items": [], "visible": [], "busy": False, "keep": int(data_backup.BACKUP_KEEP), "auto": {}}

        def set_result(text: str, color: str = None):
            result_lbl.configure(text=text, fg=color or C["muted"])

        def label_chip(label: str) -> str:
            raw = str(label or "").strip().lower()
            if raw == "manual":
                return "手动"
            if raw == "auto":
                return "自动"
            if raw == "import":
                return "导入"
            if raw == "pre-restore":
                return "还原前"
            return raw[:12]

        def auto_status_text(auto) -> str:
            auto = auto if isinstance(auto, dict) else {}
            if not auto:
                return ""
            try:
                hours = float(auto.get("interval_hours", 24) or 0)
            except (TypeError, ValueError):
                hours = 24.0
            if hours <= 0:
                return "自动备份：已关闭（间隔为 0）"
            if not auto.get("enabled", True):
                return "自动备份：已关闭"
            hours_text = str(int(hours)) if abs(hours - int(hours)) < 0.001 else f"{hours:g}"
            remain = int(auto.get("hours_remaining", 0) or 0)
            when = "即将执行" if remain <= 0 else f"下次约 {remain} 小时后"
            last = str(auto.get("last_backup_at") or "")
            return f"自动备份：已开启 · 每 {hours_text} 小时（{when}" + (f" · 上次 {last}" if last else "") + "）"

        def update_auto_label():
            text_auto = auto_status_text(state_data.get("auto"))
            auto_lbl.configure(text=text_auto or "自动备份：读取中…")

        def render_list(select_name: str = ""):
            items = state_data["items"]
            keyword = str(search_var.get() or "").strip().lower()
            kind = str(filter_var.get() or "全部备份")
            visible = []
            for b in items:
                label = str(b.get("label") or "").lower()
                if kind == "手动备份" and label != "manual":
                    continue
                if kind == "自动备份" and label != "auto":
                    continue
                if kind == "导入备份" and label != "import":
                    continue
                if kind == "还原前备份" and label != "pre-restore":
                    continue
                if kind == "校验失败" and b.get("valid") is not False:
                    continue
                if keyword:
                    hay = " ".join(str(b.get(k) or "") for k in ("name", "label", "created_at", "modified_at")).lower()
                    if keyword not in hay:
                        continue
                visible.append(b)
            state_data["visible"] = visible
            listbox.delete(0, "end")
            for b in visible:
                parts = [str(b.get("name") or "")]
                if b.get("created_at"):
                    parts.append(f"创建 {b.get('created_at')}")
                parts.append(f"{b.get('files', 0)} 个文件")
                parts.append(self._fmt_bytes(b.get("bytes")))
                chip = label_chip(b.get("label"))
                if chip:
                    parts.append(f"标签 {chip}")
                if b.get("valid") is False:
                    parts.append("清单校验失败")
                listbox.insert("end", "  ·  ".join(parts))
            if visible:
                idx = 0
                if select_name:
                    for i, b in enumerate(visible):
                        if str(b.get("name") or "") == select_name:
                            idx = i
                            break
                listbox.selection_set(idx)
                listbox.see(idx)
            shown = f"（当前显示 {len(visible)} 份）" if len(visible) != len(items) else ""
            set_result(f"共 {len(items)} 份数据备份{shown}（保留最近 {state_data['keep']} 份，目录：data/data_backups）")
            update_auto_label()

        def selected_item():
            sel = listbox.curselection()
            if not sel:
                return None
            idx = int(sel[0])
            visible = state_data["visible"]
            return visible[idx] if 0 <= idx < len(visible) else None

        def refresh_list(select_name: str = "", announce: bool = False):
            def work():
                return data_backup.list_backups()
            def done(data):
                if not dlg.winfo_exists():
                    return
                data = data if isinstance(data, dict) else {}
                state_data["items"] = list(data.get("backups") or [])
                state_data["keep"] = int(data.get("keep") or data_backup.BACKUP_KEEP)
                state_data["auto"] = dict(data.get("auto") or {})
                render_list(select_name)
                if announce:
                    set_result(f"已刷新数据备份列表：共 {len(state_data['items'])} 份", C["muted"])
            def err(exc):
                if dlg.winfo_exists():
                    set_result(f"读取数据备份列表失败：{exc}", C["red_text"])
            self._run_async(work, done, err)

        def create_backup():
            if state_data["busy"]:
                return
            state_data["busy"] = True
            set_result("正在创建数据备份…", C["muted"])
            def work():
                return data_backup.create_backup("manual")
            def done(info):
                if not dlg.winfo_exists():
                    return
                state_data["busy"] = False
                info = info if isinstance(info, dict) else {}
                set_result(f"已创建数据备份：{info.get('name', '')}（{info.get('files', 0)} 个文件，"
                           f"{self._fmt_bytes(info.get('bytes'))}）", C["green_text"])
                refresh_list(str(info.get("name") or ""))
            def err(exc):
                if dlg.winfo_exists():
                    state_data["busy"] = False
                    set_result(f"创建数据备份失败：{exc}", C["red_text"])
            self._run_async(work, done, err)

        def do_restore(name: str):
            state_data["busy"] = True
            set_result("正在校验并还原数据备份…", C["muted"])
            def work():
                return data_backup.restore_backup(name, safety_backup=True)
            def done(res):
                if not dlg.winfo_exists():
                    return
                state_data["busy"] = False
                res = res if isinstance(res, dict) else {}
                integ = res.get("audit_integrity") or {}
                ok_text = "通过" if integ.get("ok") else "需检查"
                set_result(f"还原完成：{res.get('restored', 0)} 个文件；安全备份 {res.get('safety_backup') or '无'}；"
                           f"审计链校验 {ok_text}（{integ.get('checked', 0)} 条）", C["green_text"])
                refresh_list()
                try:
                    self.config = state.get_config()
                    self.refresh_fixes(force=True)
                    self.refresh_devices(False)
                except Exception:  # noqa: BLE001
                    pass
            def err(exc):
                if dlg.winfo_exists():
                    state_data["busy"] = False
                    set_result(f"还原数据备份失败：{exc}", C["red_text"])
            self._run_async(work, done, err)

        def restore_backup():
            if state_data["busy"]:
                return
            item = selected_item()
            if not item:
                set_result("请先在列表中选择要还原的数据备份", C["red_text"])
                return
            if item.get("valid") is False:
                set_result("所选备份清单校验失败，无法还原", C["red_text"])
                return
            name = str(item.get("name") or "")
            state_data["busy"] = True
            set_result("正在分析还原差异…", C["muted"])
            def preview_work():
                return data_backup.preview_restore(name)
            def preview_done(pv):
                if not dlg.winfo_exists():
                    return
                state_data["busy"] = False
                pv = pv if isinstance(pv, dict) else {}
                lines = [f"  · 更新 {x.get('path')}" for x in (pv.get("modified") or [])[:5] if isinstance(x, dict)]
                lines += [f"  · 新增 {x.get('path')}" for x in (pv.get("added") or [])[:5] if isinstance(x, dict)]
                msg = (f"将使用数据备份「{name}」（创建时间 {item.get('created_at') or '-'}，{item.get('files', 0)} 个文件）"
                       f"还原当前数据目录。\n\n差异预览：将更新 {pv.get('modified_count', 0)} 个文件、新增 {pv.get('added_count', 0)} 个文件、"
                       f"保持不变 {pv.get('unchanged', 0)} 个；当前另有 {pv.get('untouched_count', 0)} 个不在备份中的文件不会被删除。\n")
                if lines:
                    msg += "\n" + "\n".join(lines) + "\n"
                msg += "\n还原前会自动创建一份 pre-restore 安全备份；是否确认还原？"
                if not self._confirm("还原数据备份", msg):
                    set_result("已取消还原", C["muted"])
                    return
                do_restore(name)
            def preview_err(exc):
                if dlg.winfo_exists():
                    state_data["busy"] = False
                    set_result(f"读取还原差异失败：{exc}", C["red_text"])
            self._run_async(preview_work, preview_done, preview_err)

        def export_backup():
            if state_data["busy"]:
                return
            item = selected_item()
            if not item:
                set_result("请先在列表中选择要导出的数据备份", C["red_text"])
                return
            name = str(item.get("name") or "")
            target = filedialog.asksaveasfilename(parent=dlg, title="导出数据备份", initialfile=name,
                                                   defaultextension=".zip",
                                                   filetypes=[("数据备份 ZIP", "*.zip"), ("所有文件", "*.*")])
            if not target:
                return
            state_data["busy"] = True
            set_result("正在导出数据备份…", C["muted"])
            def work():
                return data_backup.export_backup(name, target)
            def done(info):
                if not dlg.winfo_exists():
                    return
                state_data["busy"] = False
                info = info if isinstance(info, dict) else {}
                set_result(f"已导出数据备份到：{info.get('target') or target}（{self._fmt_bytes(info.get('bytes'))}）",
                           C["green_text"])
            def err(exc):
                if dlg.winfo_exists():
                    state_data["busy"] = False
                    set_result(f"导出数据备份失败：{exc}", C["red_text"])
            self._run_async(work, done, err)

        def import_backup():
            if state_data["busy"]:
                return
            source = filedialog.askopenfilename(parent=dlg, title="导入数据备份",
                                                filetypes=[("数据备份 ZIP", "*.zip"), ("所有文件", "*.*")])
            if not source:
                return
            state_data["busy"] = True
            set_result("正在校验并导入数据备份…", C["muted"])
            def work():
                return data_backup.import_backup(source, label="import")
            def done(info):
                if not dlg.winfo_exists():
                    return
                state_data["busy"] = False
                info = info if isinstance(info, dict) else {}
                set_result(f"已导入数据备份：{info.get('name', '')}（{info.get('files', 0)} 个文件，"
                           f"{self._fmt_bytes(info.get('bytes'))}）", C["green_text"])
                refresh_list(str(info.get("name") or ""))
            def err(exc):
                if dlg.winfo_exists():
                    state_data["busy"] = False
                    set_result(f"导入数据备份失败：{exc}", C["red_text"])
            self._run_async(work, done, err)

        def delete_backup():
            if state_data["busy"]:
                return
            item = selected_item()
            if not item:
                set_result("请先在列表中选择要删除的数据备份", C["red_text"])
                return
            name = str(item.get("name") or "")
            msg = (f"将永久删除数据备份「{name}」（{item.get('files', 0)} 个文件，{self._fmt_bytes(item.get('bytes'))}）。\n\n"
                   "删除后无法恢复；如需保留请先使用「导出所选…」保存到其他位置。\n是否确认删除？")
            if not self._confirm("删除数据备份", msg):
                set_result("已取消删除", C["muted"])
                return
            state_data["busy"] = True
            set_result("正在删除数据备份…", C["muted"])
            def work():
                return data_backup.delete_backup(name)
            def done(_info):
                if not dlg.winfo_exists():
                    return
                state_data["busy"] = False
                set_result(f"已删除数据备份：{name}", C["green_text"])
                refresh_list()
            def err(exc):
                if dlg.winfo_exists():
                    state_data["busy"] = False
                    set_result(f"删除数据备份失败：{exc}", C["red_text"])
            self._run_async(work, done, err)

        def save_auto():
            try:
                hours = max(0, min(720, int(str(interval_ent.get()).strip())))
            except Exception:  # noqa: BLE001
                set_result("自动备份间隔（小时）必须是 0–720 的整数", C["red_text"])
                return
            try:
                saved = maintenance.save_policy({"data_backup_enabled": 1 if auto_var.get() else 0,
                                                 "data_backup_interval_hours": hours})
            except Exception as exc:  # noqa: BLE001
                set_result(f"保存自动备份设置失败：{exc}", C["red_text"])
                return
            saved = saved if isinstance(saved, dict) else {}
            auto_var.set(int(saved.get("data_backup_enabled", 1 if auto_var.get() else 0) or 0) == 1)
            interval_ent.delete(0, "end")
            interval_ent.insert(0, str(saved.get("data_backup_interval_hours", hours)))
            set_result("自动备份设置已保存：" + (f"每 {saved.get('data_backup_interval_hours', hours)} 小时自动备份一次"
                                             if auto_var.get() else "已关闭自动备份"), C["green_text"])
            refresh_list()

        def close_dlg():
            if getattr(self, "_backup_dialog", None) is dlg:
                self._backup_dialog = None
            try:
                dlg.destroy()
            except Exception:  # noqa: BLE001
                pass

        search_var.trace_add("write", lambda *_args: render_list())
        filter_box.bind("<<ComboboxSelected>>", lambda _e: render_list())
        result_lbl.pack(fill="x", pady=(0, 4))
        foot = tk.Frame(body, bg=C["panel"])
        foot.pack(fill="x", pady=(4, 0))
        PillButton(foot, "立即备份", command=create_backup, bg=C["dark"], fg="#ffffff", hover_bg=C["dark_hover"],
                   font=F(9.0, "bold"), padx=12, pady=6, radius=10).pack(side="left")
        PillButton(foot, "还原所选", command=restore_backup, bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                   border=C["border_strong"], font=F(9.0), padx=10, pady=6, radius=10).pack(side="left", padx=(6, 0))
        PillButton(foot, "导出所选…", command=export_backup, bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                   border=C["border_strong"], font=F(9.0), padx=10, pady=6, radius=10).pack(side="left", padx=(6, 0))
        PillButton(foot, "导入备份…", command=import_backup, bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                   border=C["border_strong"], font=F(9.0), padx=10, pady=6, radius=10).pack(side="left", padx=(6, 0))
        PillButton(foot, "删除所选", command=delete_backup, bg="#ffffff", fg=C["red_text"], hover_bg=C["hover"],
                   border=C["border_strong"], font=F(9.0), padx=10, pady=6, radius=10).pack(side="left", padx=(6, 0))
        PillButton(foot, "关闭", command=close_dlg, bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                   border=C["border_strong"], font=F(9.0), padx=14, pady=6, radius=10).pack(side="right")
        PillButton(foot, "刷新", command=lambda: refresh_list("", announce=True), bg="#ffffff", fg=C["text2"],
                   hover_bg=C["hover"], border=C["border_strong"], font=F(9.0), padx=10, pady=6,
                   radius=10).pack(side="right", padx=(0, 6))
        dlg.protocol("WM_DELETE_WINDOW", close_dlg)
        dlg.bind("<Escape>", lambda _e: close_dlg())
        refresh_list()
        return dlg

    def open_settings(self):
        cur = getattr(self, "_settings_dialog", None)
        if cur is not None:
            try:
                if cur.winfo_exists():
                    cur.lift()
                    cur.focus_force()
                    return cur
            except Exception:  # noqa: BLE001
                pass
            self._settings_dialog = None
        raw_cfg = self.config if isinstance(self.config, dict) else {}
        profiles = [state.normalize_profile(m) for m in (raw_cfg.get("models") or []) if isinstance(m, dict)]
        if not profiles:
            profiles = [state.normalize_profile({"id": "default", **(raw_cfg.get("llm") or {})})]
        editing_id = str(raw_cfg.get("active_model_id") or "")
        if not any(str(p.get("id")) == editing_id for p in profiles):
            editing_id = str(profiles[0].get("id"))
        llm_cfg = next(p for p in profiles if str(p.get("id")) == editing_id)
        dlg = tk.Toplevel(self.root)
        self._settings_dialog = dlg
        dlg.title("模型设置")
        dlg.configure(bg=C["panel"])
        dlg.transient(self.root)
        dlg.resizable(False, False)
        center_window(dlg, 520, 520, self.root)
        # 不调用 grab_set：模态抓取会让主窗口标题栏的最小化/最大化/关闭与双击失效

        body = tk.Frame(dlg, bg=C["panel"])
        body.pack(fill="both", expand=True, padx=20, pady=16)
        tk.Label(body, text="模型设置", bg=C["panel"], fg=C["text"], font=F(12.5, "bold")).pack(anchor="w")
        tk.Label(body, text="配置多个 OpenAI 兼容模型（vLLM / DeepSeek 等），保存后点击顶栏模型名称即可自由切换。配置仅保存在本机 data/config.json。",
                 bg=C["panel"], fg=C["muted"], font=F(8.5), justify="left", wraplength=470).pack(anchor="w", pady=(4, 8))

        pick_row = tk.Frame(body, bg=C["panel"])
        pick_row.pack(fill="x", pady=(0, 4))
        tk.Label(pick_row, text="已添加模型（可添加多个，保存后在顶栏切换）", bg=C["panel"], fg=C["text2"],
                 font=F(8.8, "bold")).pack(anchor="w", pady=(0, 2))
        pick_line = tk.Frame(pick_row, bg=C["panel"])
        pick_line.pack(fill="x")
        e_profile = ttk.Combobox(pick_line, state="readonly", font=F(9.2))
        e_profile.pack(side="left", fill="x", expand=True)
        PillButton(pick_line, "新增", command=lambda: add_profile(), bg="#ffffff", fg=C["text2"],
                   hover_bg=C["hover"], border=C["border_strong"], font=F(8.8), padx=11, pady=4,
                   radius=8).pack(side="left", padx=(8, 0))
        PillButton(pick_line, "删除", command=lambda: delete_profile(), bg="#ffffff", fg=C["red_text"],
                   hover_bg=C["red_bg"], border=C["border_strong"], font=F(8.8), padx=11, pady=4,
                   radius=8).pack(side="left", padx=(6, 0))

        def field(label, value, *, secret=False, hint=""):
            tk.Label(body, text=label, bg=C["panel"], fg=C["text2"], font=F(8.8, "bold")).pack(anchor="w", pady=(6, 2))
            ent = tk.Entry(body, bg="#f9fafb", fg=C["text"], relief="flat", highlightthickness=1,
                           highlightbackground=C["border"], highlightcolor=C["blue"], insertbackground=C["text"],
                           font=F(9.5), show="•" if secret else "")
            ent.pack(fill="x", ipady=5)
            if value is not None:
                ent.insert(0, str(value))
            if hint:
                tk.Label(body, text=hint, bg=C["panel"], fg=C["faint"], font=F(8)).pack(anchor="w")
            return ent

        e_url = field("接口地址 (Base URL)", llm_cfg.get("base_url") or "", hint="例如 http://10.0.0.8:8000/v1")
        e_key = field("API Key（可选）", llm_cfg.get("api_key") or "", secret=True, hint="本地 vLLM 通常可留空")

        def inline_field(parent, label, value, padx=(0, 8)):
            cell = tk.Frame(parent, bg=C["panel"])
            cell.pack(side="left", fill="x", expand=True, padx=padx)
            tk.Label(cell, text=label, bg=C["panel"], fg=C["text2"], font=F(8.6, "bold")).pack(anchor="w")
            ent = tk.Entry(cell, bg="#f9fafb", fg=C["text"], relief="flat", highlightthickness=1,
                           highlightbackground=C["border"], highlightcolor=C["blue"], insertbackground=C["text"],
                           font=F(9.5), width=6)
            ent.pack(fill="x", ipady=4)
            ent.insert(0, str(value))
            return ent

        row0 = tk.Frame(body, bg=C["panel"])
        row0.pack(fill="x", pady=(8, 0))
        e_model = inline_field(row0, "模型名称", llm_cfg.get("model") or "deepseek-v4.1-flash-1214", padx=(0, 8))
        e_ua = inline_field(row0, "User-Agent（可自定义，留空用默认）",
                            llm_cfg.get("user_agent") or DEFAULT_USER_AGENT, padx=0)
        EFFORT_OPTIONS = (
            ("默认（不指定，模型自动）", ""),
            ("none · 关闭思考（最快）", "none"),
            ("minimal · 极简思考", "minimal"),
            ("low · 低", "low"),
            ("medium · 中", "medium"),
            ("high · 高", "high"),
            ("xhigh · 很高", "xhigh"),
            ("max · 最高（最慢、最耗 token）", "max"),
        )
        cur_effort = str(llm_cfg.get("reasoning_effort") or "").strip().lower()
        effort_labels = [lbl for lbl, _ in EFFORT_OPTIONS]

        def num_field(parent, label, value, padx=(0, 8)):
            cell = tk.Frame(parent, bg=C["panel"])
            cell.pack(side="left", fill="x", expand=True, padx=padx)
            tk.Label(cell, text=label, bg=C["panel"], fg=C["text2"], font=F(8.6, "bold")).pack(anchor="w")
            ent = tk.Entry(cell, bg="#f9fafb", fg=C["text"], relief="flat", highlightthickness=1,
                           highlightbackground=C["border"], highlightcolor=C["blue"], font=F(9.5), width=6)
            ent.pack(fill="x", ipady=4)
            ent.insert(0, str(value))
            return ent

        row = tk.Frame(body, bg=C["panel"])
        row.pack(fill="x", pady=(8, 0))
        e_temp = num_field(row, "温度", llm_cfg.get("temperature", 0.2))
        e_max = num_field(row, "最大输出 tokens", llm_cfg.get("max_tokens", 3072))
        e_ctx = num_field(row, "最大上下文 tokens", llm_cfg.get("context_window", 128000), padx=0)

        row2 = tk.Frame(body, bg=C["panel"])
        row2.pack(fill="x", pady=(8, 0))
        cell_eff = tk.Frame(row2, bg=C["panel"])
        cell_eff.pack(side="left", fill="x", expand=True, padx=(0, 8))
        tk.Label(cell_eff, text="推理强度", bg=C["panel"], fg=C["text2"], font=F(8.6, "bold")).pack(anchor="w")
        e_effort = ttk.Combobox(cell_eff, state="readonly", values=effort_labels, font=F(9.2), width=8)
        e_effort.pack(fill="x", ipady=2)
        e_effort.set(next((lbl for lbl, v in EFFORT_OPTIONS if v == cur_effort), effort_labels[0]))
        e_rounds = num_field(row2, "最大分析轮数（0=不限）", llm_cfg.get("max_rounds", 0), padx=(0, 8))
        e_time = num_field(row2, "超时（秒）", llm_cfg.get("timeout", 120), padx=0)

        tk.Label(body, text="最大上下文：输入+输出 token 总量（如 450000），超出时自动裁掉最早对话。\n"
                            "推理强度：默认不传；none 最快，high/max 更深入但更慢、更耗输出 tokens。\n"
                            "最大分析轮数：0 = 不限制（默认）；填正数则到上限后自动总结。\n"
                            "User-Agent：请求模型接口时的程序标识，留空恢复默认值。",
                 bg=C["panel"], fg=C["faint"], font=F(8), justify="left", wraplength=470).pack(anchor="w", pady=(6, 0))

        # v3.0.58 第 1 项：远程传输安全设置（允许回退 v2 开关，保存配置后生效）
        sec_row = tk.Frame(body, bg=C["panel"])
        sec_row.pack(fill="x", pady=(10, 0))
        allow_v2_var = tk.BooleanVar(
            value=bool(((raw_cfg.get("remote") or {}).get("allow_legacy_v2", True))))
        try:
            _sec_info = remote.security_status()
        except Exception:  # noqa: BLE001
            _sec_info = {}
        tk.Checkbutton(sec_row, text="允许回退 v2（旧协议，签名 + 防重放，无传输加密）", variable=allow_v2_var,
                       bg=C["panel"], fg=C["text2"], activebackground=C["panel"], selectcolor="#ffffff",
                       font=F(8.5), highlightthickness=0, bd=0).pack(side="left")
        tk.Label(sec_row, text=f"AES-256-GCM：{_sec_info.get('aes_gcm_backend', '-')}", bg=C["panel"],
                 fg=C["muted"], font=F(8.2)).pack(side="right")

        test_row = tk.Frame(body, bg=C["panel"])
        test_row.pack(fill="x", pady=(12, 0))
        test_btn = PillButton(test_row, "测试连接", command=lambda: do_test(), bg="#ffffff", fg=C["text2"],
                              hover_bg=C["hover"], border=C["border_strong"], font=F(9), padx=12, pady=5, radius=9)
        test_btn.pack(side="left")
        test_lbl = tk.Label(test_row, text="", bg=C["panel"], fg=C["muted"], font=F(8.5), anchor="w",
                            justify="left", wraplength=360)
        test_lbl.pack(side="left", padx=(10, 0))

        def _num_or(s, default, cast=float):
            try:
                return cast(float(str(s).strip()))
            except Exception:  # noqa: BLE001
                return default

        def profile_index() -> int:
            return next((i for i, p in enumerate(profiles) if str(p.get("id")) == editing_id), 0)

        def profile_form() -> dict:
            effort = next((v for lbl, v in EFFORT_OPTIONS if lbl == str(e_effort.get() or "").strip()), "")
            return {
                "base_url": e_url.get().strip(), "api_key": e_key.get().strip(), "model": e_model.get().strip(),
                "temperature": _num_or(e_temp.get(), 0.2), "max_tokens": _num_or(e_max.get(), 3072, int),
                "context_window": _num_or(e_ctx.get(), 128000, int),
                "reasoning_effort": effort,
                "max_rounds": _num_or(e_rounds.get(), 0, int),
                "user_agent": e_ua.get().strip(),
                "timeout": _num_or(e_time.get(), 120, int),
            }

        def form() -> dict:
            return {"llm": profile_form()}

        def capture_profile():
            p = profiles[profile_index()]
            p.update(profile_form())

        def load_profile_fields():
            p = profiles[profile_index()]
            for ent, key, default in ((e_url, "base_url", ""), (e_key, "api_key", ""), (e_model, "model", ""),
                                      (e_ua, "user_agent", DEFAULT_USER_AGENT),
                                      (e_temp, "temperature", 0.2), (e_max, "max_tokens", 3072),
                                      (e_ctx, "context_window", 128000), (e_rounds, "max_rounds", 0),
                                      (e_time, "timeout", 120)):
                ent.delete(0, "end")
                value = p.get(key)
                ent.insert(0, str(default if value is None else value))
            cur_eff = str(p.get("reasoning_effort") or "").strip().lower()
            e_effort.set(next((lbl for lbl, v in EFFORT_OPTIONS if v == cur_eff), effort_labels[0]))

        def refresh_profile_choices(select_id):
            nonlocal editing_id
            editing_id = str(select_id)
            labels = []
            sel = 0
            for i, p in enumerate(profiles):
                labels.append(model_profile_label(p))
                if str(p.get("id")) == editing_id:
                    sel = i
            e_profile.configure(values=labels)
            e_profile.current(sel)

        def on_profile_selected(_e=None):
            idx = e_profile.current()
            if idx < 0 or idx >= len(profiles):
                return
            capture_profile()
            refresh_profile_choices(str(profiles[idx].get("id")))
            load_profile_fields()
            test_lbl.configure(text=f"已切换到模型配置：{model_profile_label(profiles[idx])}；点击「保存配置」后生效",
                               fg=C["muted"])

        def add_profile():
            nonlocal editing_id
            capture_profile()
            p = {
                "id": new_id("mdl"), "name": "", "base_url": "", "api_key": "", "model": "",
                "user_agent": "", "temperature": 0.2, "max_tokens": 3072, "context_window": 128000,
                "reasoning_effort": "", "max_rounds": 0, "timeout": 120,
            }
            profiles.append(p)
            refresh_profile_choices(p["id"])
            load_profile_fields()
            e_url.focus_set()
            e_url.select_range(0, "end")
            test_lbl.configure(text="已新增空白模型配置：请填写接口地址、API Key、模型名称与 User-Agent（生成参数已重置为默认值）", fg=C["muted"])

        def delete_profile():
            nonlocal editing_id
            if len(profiles) <= 1:
                show_toast(self.root, "至少保留一个模型配置", 2400)
                return
            capture_profile()
            idx = profile_index()
            removed = model_profile_label(profiles[idx])
            profiles.pop(idx)
            nxt = min(idx, len(profiles) - 1)
            refresh_profile_choices(str(profiles[nxt].get("id")))
            load_profile_fields()
            test_lbl.configure(text=f"已移除模型配置：{removed}；点击「保存配置」后生效", fg=C["muted"])

        e_profile.bind("<<ComboboxSelected>>", on_profile_selected)
        refresh_profile_choices(editing_id)
        load_profile_fields()

        def do_test():
            test_btn.set_disabled(True)
            test_lbl.configure(text="正在连接当前模型接口…", fg=C["muted"])
            capture_profile()
            cfg_now = state.get_config()
            cfg_now["llm"] = state._merge_llm(cfg_now["llm"], form()["llm"])  # noqa: SLF001

            def work():
                return llm.test_connection(cfg_now)

            def ok(reply):
                if not dlg.winfo_exists():
                    return
                test_btn.set_disabled(False)
                test_lbl.configure(text=f"连接成功，模型回复：{reply or 'OK'}", fg=C["green_text"])

            def err(exc):
                if not dlg.winfo_exists():
                    return
                test_btn.set_disabled(False)
                test_lbl.configure(text=str(exc), fg=C["red_text"])

            self._run_async(work, ok, err)

        def save():
            capture_profile()
            current = profiles[profile_index()]
            models_clean = [state.normalize_profile(p) for p in profiles]
            try:
                cfg = state.update_config({"models": models_clean, "active_model_id": current.get("id"),
                                           "llm": form()["llm"],
                                           "remote": {"allow_legacy_v2": bool(allow_v2_var.get())}})
                try:
                    remote.clear_transport_cache()
                except Exception:  # noqa: BLE001
                    pass
            except Exception as exc:  # noqa: BLE001
                show_toast(self.root, f"保存失败：{exc}", 3600)
                return
            self.config = cfg
            self.status = local_status()
            self.apply_config()
            self.update_topbar()
            close_dlg()
            show_toast(self.root, f"模型配置已保存，当前使用：{model_profile_name(current)}", 2600)
            self.refresh_fixes(force=True)

        def close_dlg():
            if getattr(self, "_settings_dialog", None) is dlg:
                self._settings_dialog = None
            try:
                dlg.destroy()
            except Exception:  # noqa: BLE001
                pass

        foot = tk.Frame(body, bg=C["panel"])
        foot.pack(fill="x", pady=(16, 0))
        PillButton(foot, "数据维护…", command=lambda: self.open_maintenance(), bg="#ffffff", fg=C["text2"],
                   hover_bg=C["hover"], border=C["border_strong"], font=F(9.3), padx=14, pady=6,
                   radius=10).pack(side="left")
        PillButton(foot, "保存配置", command=save, bg=C["dark"], fg="#ffffff", hover_bg=C["dark_hover"],
                   font=F(9.3, "bold"), padx=16, pady=6, radius=10).pack(side="right")
        PillButton(foot, "取消", command=close_dlg, bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                   border=C["border_strong"], font=F(9.3), padx=14, pady=6, radius=10).pack(side="right", padx=(0, 8))
        dlg.protocol("WM_DELETE_WINDOW", close_dlg)
        dlg.bind("<Escape>", lambda _e: close_dlg())
        try:
            dlg.update_idletasks()
            h = min(max(480, dlg.winfo_reqheight() + 4), self.root.winfo_screenheight() - 100)
            center_window(dlg, 520, h, self.root)
        except Exception:  # noqa: BLE001
            pass
        e_url.focus_set()
        try:
            dlg.wait_visibility()
        except Exception:  # noqa: BLE001
            pass

    # ============================================================ 连接其他电脑弹窗
    AGENT_EXE_NAME = "Windows AI助手-客户端.exe"

    def _agent_exe_source(self) -> Path | None:
        if getattr(sys, "frozen", False):
            p = Path(sys.executable).resolve().parent / self.AGENT_EXE_NAME
            if not p.is_file() and (p.parent.parent / ".itexe-fast").is_file():
                p = p.parent.parent / self.AGENT_EXE_NAME
        else:
            p = Path(__file__).resolve().parent.parent.parent / "dist" / self.AGENT_EXE_NAME
        return p if p.is_file() else None

    def open_connect_dialog(self, prefill=None):
        cur = getattr(self, "_connect_dialog", None)
        if cur is not None:
            try:
                if cur.winfo_exists():
                    cur.lift()
                    cur.focus_force()
                    return cur
            except Exception:  # noqa: BLE001
                pass
            self._connect_dialog = None
        prefill = prefill if isinstance(prefill, dict) else None
        prefill_id = str(prefill.get("id") or "") if prefill else ""
        rec = devices.get_device(prefill_id) if prefill_id else None
        p_host = str(prefill.get("host") or (rec or {}).get("host") or "") if prefill else ""
        p_port = (prefill.get("port") or (rec or {}).get("port") or 28765) if prefill else 28765
        p_code = str((rec or {}).get("code") or prefill.get("code") or "") if prefill else ""
        p_name = str(prefill.get("name") or (rec or {}).get("name") or "") if prefill else ""
        dlg = tk.Toplevel(self.root)
        self._connect_dialog = dlg
        dlg.title("重连 / 更新连接信息" if prefill else "连接其他电脑（远程协助）")
        dlg.configure(bg=C["panel"])
        dlg.transient(self.root)
        dlg.resizable(False, False)
        center_window(dlg, 600, 660, self.root)
        body = tk.Frame(dlg, bg=C["panel"])
        body.pack(fill="both", expand=True, padx=20, pady=16)
        head = tk.Frame(body, bg=C["panel"])
        head.pack(fill="x")
        tk.Label(head, text="重连 / 更新连接信息" if prefill else "连接其他电脑（远程协助）",
                 bg=C["panel"], fg=C["text"], font=F(12.5, "bold")).pack(side="left")
        close_x = link_label(head, "✕", lambda: close_dlg(), fg=C["faint"], bg=C["panel"], font=F(11))
        close_x.pack(side="right")

        if prefill:
            tk.Label(body, text=f"正在更新设备「{p_name or p_host}」的连接信息：确认或粘贴对方客户端窗口里的连接地址与配对码"
                                "（客户端重新打开后配对码保持不变，可直接点「重连」；如对方更换过配对码，请粘贴新的连接信息）。",
                     bg=C["amber_soft"], fg=C["amber_text"], font=F(8.6), justify="left", wraplength=520,
                     padx=10, pady=7).pack(fill="x", pady=(10, 8))
        else:
            tk.Label(body, text="1、让对方运行客户端：用下方「独立客户端 EXE」保存后发给对方；"
                                "对方双击运行（弹出「用户账户控制」请点「是」），窗口会显示连接地址和配对码。",
                     bg=C["panel"], fg=C["text2"], font=F(9), justify="left", wraplength=540).pack(anchor="w", pady=(10, 4))
            tk.Label(body, text="2、填写连接信息：把对方窗口里的几行文字整段复制，粘贴到下面「连接地址」框（会自动识别地址和配对码）。",
                     bg=C["panel"], fg=C["text2"], font=F(9), justify="left", wraplength=540).pack(anchor="w", pady=(0, 8))

        opts = tk.Frame(body, bg=C["panel"])
        opts.pack(fill="x", pady=(0, 10))

        def _option_card(title, detail, btn_text, command, primary):
            box = RoundedBox(opts, bg="#ffffff", border=C["border"], radius=12, inset=5)
            box.pack(fill="x", pady=(0, 8))
            row = tk.Frame(box.body, bg="#ffffff")
            row.pack(fill="x", padx=12, pady=9)
            left = tk.Frame(row, bg="#ffffff")
            left.pack(side="left", fill="x", expand=True)
            tk.Label(left, text=title, bg="#ffffff", fg=C["text"], font=F(9.4, "bold")).pack(anchor="w")
            tk.Label(left, text=detail, bg="#ffffff", fg=C["muted"], font=F(8.2), justify="left",
                     wraplength=340).pack(anchor="w", pady=(1, 0))
            if primary:
                btn = PillButton(row, btn_text, command=command, bg=C["dark"], fg="#ffffff",
                                 hover_bg=C["dark_hover"], font=F(8.8, "bold"), padx=12, pady=6, radius=10)
            else:
                btn = PillButton(row, btn_text, command=command, bg="#ffffff", fg=C["text2"],
                                 hover_bg=C["hover"], border=C["border_strong"], font=F(8.8),
                                 padx=12, pady=6, radius=10)
            btn.pack(side="right", padx=(10, 0))
            return box

        _option_card("独立客户端 EXE（推荐）", "对方双击运行后显示连接地址与配对码，适合大多数场景",
                     "保存客户端 EXE", lambda: self._save_agent_exe(dlg), True)
        _option_card("PowerShell 协助脚本 ZIP", "备用方案 · 解压后双击「启动协助.cmd」运行",
                     "保存协助脚本 ZIP", lambda: self._save_agent_zip(dlg), False)

        def field(parent, label, hint=""):
            tk.Label(parent, text=label, bg=C["panel"], fg=C["text2"], font=F(9, "bold")).pack(anchor="w", pady=(6, 2))
            ent = tk.Entry(parent, bg="#f9fafb", fg=C["text"], relief="flat", highlightthickness=1,
                           highlightbackground=C["border"], highlightcolor=C["blue"], insertbackground=C["text"],
                           font=F(10))
            ent.pack(fill="x", ipady=6)
            if hint:
                tk.Label(parent, text=hint, bg=C["panel"], fg=C["faint"], font=F(8)).pack(anchor="w")
            return ent

        row1 = tk.Frame(body, bg=C["panel"])
        row1.pack(fill="x")
        tk.Label(row1, text="连接地址（IP:端口）", bg=C["panel"], fg=C["text2"], font=F(9, "bold")).pack(side="left", pady=(6, 2))
        paste_link = link_label(row1, "从剪贴板填入", command=lambda: paste_clip(), bg=C["panel"], font=F(8.3))
        paste_link.pack(side="right")
        e_addr = tk.Entry(body, bg="#f9fafb", fg=C["text"], relief="flat", highlightthickness=1,
                          highlightbackground=C["border"], highlightcolor=C["blue"], insertbackground=C["text"], font=F(10))
        e_addr.pack(fill="x", ipady=6)
        if prefill and p_host:
            e_addr.insert(0, f"{p_host}:{p_port}")
        tk.Label(body, text="例如 192.168.1.20:28765（只填 IP 默认端口 28765）", bg=C["panel"], fg=C["faint"], font=F(8)).pack(anchor="w")
        row2 = tk.Frame(body, bg=C["panel"])
        row2.pack(fill="x")
        tk.Label(row2, text="配对码", bg=C["panel"], fg=C["text2"], font=F(9, "bold")).pack(side="left", pady=(8, 2))
        e_code = tk.Entry(body, bg="#f9fafb", fg=C["text"], relief="flat", highlightthickness=1,
                          highlightbackground=C["border"], highlightcolor=C["blue"], insertbackground=C["text"],
                          font=(FAM_MONO, 11, "bold"))
        e_code.pack(fill="x", ipady=6)
        if prefill and p_code:
            e_code.insert(0, p_code)
        rec_code_type = str((rec or {}).get("code_type") or "") if prefill else ""
        if rec_code_type == "mac":
            code_example = devices.code_type_hint({"code_type": "mac"})
            if (rec or {}).get("code_mac"):
                code_example += f"（{(rec or {}).get('code_mac')}）"
        elif rec_code_type == "random":
            code_example = devices.code_type_hint({"code_type": "random"})
        else:
            code_example = "例如 7F3A-9C2E-51B8；客户端默认使用对方网卡 MAC 地址作为配对码（如 B047-E94B-2661）"
        tk.Label(body, text=code_example, bg=C["panel"], fg=C["faint"], font=F(8)).pack(anchor="w")
        e_name = field(body, "备注名称（可选）", "留空则使用对方计算机名")
        if prefill and p_name:
            e_name.insert(0, p_name)

        err_lbl = tk.Label(body, text="", bg=C["panel"], fg=C["red_text"], font=F(8.8), anchor="w",
                           justify="left", wraplength=520)

        def show_err(msg: str):
            if msg:
                err_lbl.configure(text=msg)
                err_lbl.pack(fill="x", pady=(8, 0))
            else:
                err_lbl.pack_forget()

        def close_dlg():
            if getattr(self, "_connect_dialog", None) is dlg:
                self._connect_dialog = None
            try:
                dlg.destroy()
            except Exception:  # noqa: BLE001
                pass

        def fill_from_text(text: str, target=None):
            parsed = parse_agent_text(text)
            if parsed["addr"] and parsed["code"]:
                e_addr.delete(0, "end")
                e_addr.insert(0, parsed["addr"])
                e_code.delete(0, "end")
                e_code.insert(0, parsed["code"])
                show_err("")
                return True
            if target is e_addr and parsed["addr"]:
                e_addr.delete(0, "end")
                e_addr.insert(0, parsed["addr"])
                return True
            if target is e_code and parsed["code"]:
                e_code.delete(0, "end")
                e_code.insert(0, parsed["code"])
                return True
            return False

        def paste_clip():
            try:
                txt = self.root.clipboard_get()
            except Exception:  # noqa: BLE001
                txt = ""
            if not txt.strip():
                show_err("剪贴板是空的：请先复制客户端窗口里的连接信息")
                return
            if not fill_from_text(txt):
                show_err("剪贴板内容里没有识别到连接地址 / 配对码，请手动填写或直接粘贴到「连接地址」框")
            else:
                show_err("")

        def on_paste(event, target):
            try:
                txt = self.root.clipboard_get()
            except Exception:  # noqa: BLE001
                return None
            if fill_from_text(txt, target):
                return "break"
            return None

        for ent in (e_addr, e_code):
            for seq in ("<Control-v>", "<Control-V>", "<Shift-Insert>"):
                ent.bind(seq, lambda e, tgt=ent: on_paste(e, tgt))

        foot = tk.Frame(body, bg=C["panel"])
        foot.pack(fill="x", pady=(14, 0))
        btn_label = "保存并重连" if prefill else "连接"
        btn_conn = PillButton(foot, btn_label, command=lambda: do_connect(), bg=C["dark"], fg="#ffffff",
                              hover_bg=C["dark_hover"], font=F(9.5, "bold"), padx=20, pady=6, radius=10)

        def reset_btn():
            btn_conn.set_disabled(False)
            btn_conn.set_text(btn_label)

        def do_connect():
            show_err("")
            addr = e_addr.get().strip()
            code = e_code.get().strip()
            name = e_name.get().strip()
            if not addr:
                show_err("请填写对方客户端窗口里的连接地址（IP:端口）")
                e_addr.focus_set()
                return
            if not code:
                show_err("请填写对方客户端窗口里的配对码")
                e_code.focus_set()
                return
            try:
                host, port = parse_connect_input(addr)
            except ValueError as exc:
                show_err(str(exc))
                return
            btn_conn.set_disabled(True)
            btn_conn.set_text("重连中…" if prefill else "连接中…")

            def work():
                return devices.add_device(host, port, code, name, device_id=prefill_id if prefill else "")

            def ok(dev):
                try:
                    if dlg.winfo_exists():
                        close_dlg()
                except Exception:  # noqa: BLE001
                    pass
                self._reset_remote_command_confirm(str(dev.get("id") or ""))
                self.last_devices_json = ""
                self.refresh_devices(False, force=True, done=lambda: self.set_active_device(dev["id"]))
                prefix = "已重新连接" if prefill else "已连接"
                show_toast(self.root, f"{prefix}远程设备「{dev.get('name')}」，后续排查与修复都将在对方电脑上执行", 3800)

            def fail(exc):
                try:
                    if dlg.winfo_exists():
                        reset_btn()
                except Exception:  # noqa: BLE001
                    pass
                show_err(str(exc) or "连接失败")

            self._run_async(work, ok, fail)

        for ent in (e_addr, e_code, e_name):
            ent.bind("<Return>", lambda _e: (do_connect(), "break")[1])

        btn_conn.pack(side="right")
        PillButton(foot, "取消", command=close_dlg, bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                   border=C["border_strong"], font=F(9.5), padx=16, pady=6, radius=10).pack(side="right", padx=(0, 8))
        dlg.protocol("WM_DELETE_WINDOW", close_dlg)
        dlg.bind("<Escape>", lambda _e: close_dlg())
        try:
            dlg.update_idletasks()
            h = max(540, dlg.winfo_reqheight() + 4)
            center_window(dlg, 600, min(h, self.root.winfo_screenheight() - 100), self.root)
        except Exception:  # noqa: BLE001
            pass
        e_addr.focus_set()
        try:
            dlg.wait_visibility()
        except Exception:  # noqa: BLE001
            pass

    def _save_agent_exe(self, parent):
        src = self._agent_exe_source()
        if src is None:
            messagebox.showinfo(
                "另存客户端程序",
                f"未找到「{self.AGENT_EXE_NAME}」。\n\n请确认它与本程序在同一目录（发行包解压后即在同一目录）；"
                "源码环境下请先运行 build_exe.bat 构建，或改用下方的 PowerShell 版协助脚本。",
                parent=parent,
            )
            return
        target = filedialog.asksaveasfilename(
            parent=parent, title="另存客户端程序", initialfile=self.AGENT_EXE_NAME,
            defaultextension=".exe", filetypes=[("Windows 应用程序", "*.exe")],
        )
        if not target:
            return
        try:
            if Path(target).resolve() != src.resolve():
                shutil.copy2(src, target)
            show_toast(self.root, f"客户端程序已保存到：{target}（发给对方双击运行即可）", 4200)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("另存失败", f"保存客户端程序失败：{exc}", parent=parent)

    def _save_agent_zip(self, parent):
        target = filedialog.asksaveasfilename(
            parent=parent, title="下载 PowerShell 版协助脚本", initialfile="Windows AI助手-协助脚本.zip",
            defaultextension=".zip", filetypes=[("ZIP 压缩包", "*.zip")],
        )
        if not target:
            return
        try:
            Path(target).write_bytes(agent_bundle.build_agent_zip())
            show_toast(self.root, f"协助脚本包已保存到：{target}", 3600)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("保存失败", f"生成协助脚本包失败：{exc}", parent=parent)

    # ============================================================ 右栏：修改确认与还原 / 操作记录
    def _build_right_panel(self):
        root = self.root
        rp = tk.Frame(root, bg=C["panel"], width=self._right_width, highlightbackground=C["border"], highlightthickness=1)
        rp.grid(row=0, column=2, sticky="nsew")
        rp.pack_propagate(False)
        self.right_panel = rp

        head = tk.Frame(rp, bg=C["panel"])
        head.pack(fill="x", padx=10, pady=(10, 6))
        self.rp_tab_fixes = PillButton(head, "修改确认与还原 0", command=lambda: self.switch_right_tab("fixes"),
                                        bg=C["dark"], fg="#ffffff", hover_bg=C["dark_hover"], font=F(8.8, "bold"),
                                        padx=10, pady=5, radius=12)
        self.rp_tab_fixes.pack(side="left")
        self.rp_tab_ops = PillButton(head, "操作记录", command=lambda: self.switch_right_tab("ops"),
                                      bg=C["panel"], fg=C["muted"], hover_bg=C["hover"], font=F(8.8),
                                      padx=9, pady=5, radius=12)
        self.rp_tab_ops.pack(side="left", padx=(4, 0))
        link_label(head, "×", self.toggle_right_panel, fg=C["muted"], bg=C["panel"], font=F(12)).pack(side="right", padx=(2, 0))
        link_label(head, "刷新", lambda: self.refresh_fixes(force=True), fg=C["muted"], bg=C["panel"], font=F(8.6)).pack(side="right", padx=(0, 4))
        tk.Frame(rp, bg=C["border"], height=1).pack(fill="x")

        self.rp_fixes_scroll = ScrollFrame(rp, bg=C["panel"])
        self.rp_ops_scroll = ScrollFrame(rp, bg=C["panel"])
        self.rp_fixes_scroll.pack(fill="both", expand=True)
        self.switch_right_tab("fixes", render=False)

    def switch_right_tab(self, tab: str, render=True):
        self.right_tab = tab
        if tab == "fixes":
            self.rp_ops_scroll.pack_forget()
            self.rp_fixes_scroll.pack(fill="both", expand=True)
        else:
            self.rp_fixes_scroll.pack_forget()
            self.rp_ops_scroll.pack(fill="both", expand=True)
        active_fix = tab == "fixes"
        self.rp_tab_fixes.set_style(bg=C["dark"] if active_fix else C["panel"],
                                    fg="#ffffff" if active_fix else C["muted"],
                                    hover_bg=C["dark_hover"] if active_fix else C["hover"])
        self.rp_tab_ops.set_style(bg=C["panel"] if active_fix else C["dark"],
                                  fg=C["muted"] if active_fix else "#ffffff",
                                  hover_bg=C["hover"] if active_fix else C["dark_hover"])
        if render:
            self._render_fixes_panel()
            self._render_ops_panel()

    def toggle_right_panel(self):
        self._auto_hidden_right = False
        if not self.right_visible and self.left_visible and self._compact_layout:
            self._auto_hidden_left = True
            self._set_left_visible(False)
        self._set_right_visible(not self.right_visible)
        if self.right_visible:
            self.refresh_fixes(force=True)
        elif self._auto_hidden_left:
            self._auto_hidden_left = False
            self._set_left_visible(True)

    def _set_right_visible(self, visible):
        if not visible:
            self.right_panel.grid_remove()
            self.right_visible = False
        else:
            self.right_panel.grid()
            self.right_visible = True
        self.root.grid_columnconfigure(2, minsize=self._right_width if visible else 0)

    def _open_fix_in_panel(self, fix_id):
        if not self.right_visible:
            self.toggle_right_panel()
        self.switch_right_tab("fixes")
        self.refresh_fixes(force=True)
        self.root.after(80, lambda: self._scroll_to_fix(fix_id))

    def _scroll_to_fix(self, fix_id: str):
        w = getattr(self, "_fix_cards", {}).get(fix_id)
        if w is None:
            return
        try:
            self.rp_fixes_scroll.update_idletasks()
            total = max(1, self.rp_fixes_scroll.body.winfo_height())
            y = w.winfo_y()
            self.rp_fixes_scroll.canvas.yview_moveto(max(0.0, min(1.0, (y - 40) / total)))
        except Exception:  # noqa: BLE001
            pass

    # ---- 轮询与渲染
    def refresh_fixes(self, force=False):
        try:
            rev = state.fixes_revision()
            if not force and rev and rev == getattr(self, "last_fixes_revision", ""):
                return
            items = fixes.list_fixes()
        except Exception:  # noqa: BLE001
            return
        js = json.dumps(items, ensure_ascii=False, sort_keys=True)
        if not force and js == self.last_fixes_json:
            return
        prev = self.fix_status_map or {}
        smap = {f.get("id"): f"{f.get('status')}|{f.get('rollback_status') or ''}" for f in items}
        if self.last_fixes_json:
            for f in items:
                before = prev.get(f.get("id"))
                now = smap[f.get("id")]
                if not before or before == now:
                    continue
                if f.get("status") == "done":
                    show_toast(self.root, f"「{f.get('title')}」执行完成")
                    self._tray_notify("修改方案已执行完成", f"「{f.get('title')}」执行完成")
                elif f.get("status") == "failed":
                    show_toast(self.root, f"「{f.get('title')}」执行失败，详情见操作记录", 4200)
                    self._tray_notify("修改方案执行失败", f"「{f.get('title')}」执行失败，详情见操作记录")
                elif f.get("rollback_status") == "done":
                    show_toast(self.root, f"「{f.get('title')}」已还原")
                    self._tray_notify("一键还原已完成", f"「{f.get('title')}」已还原")
                elif f.get("rollback_status") == "failed":
                    show_toast(self.root, f"「{f.get('title')}」还原失败，详情见操作记录", 4200)
                    self._tray_notify("一键还原失败", f"「{f.get('title')}」还原失败，详情见操作记录")
        self.fixes = items
        self.last_fixes_json = js
        try:
            self.last_fixes_revision = state.fixes_revision() or rev
        except Exception:  # noqa: BLE001
            self.last_fixes_revision = rev
        self.fix_status_map = smap
        self._update_fix_badges()
        self._render_fixes_panel()
        self._render_ops_panel()
        # 方案状态变化后同步刷新远程设备「执行中」标记（仅当可见状态变化时才重绘设备卡片）
        if self.devices:
            self.refresh_devices(False)

    def _update_fix_badges(self):
        pending = sum(1 for f in self.fixes if f.get("status") == "pending")
        try:
            self.top_fixes_btn.set_text(f"修改确认与还原 {pending}")
            self.rp_tab_fixes.set_text(f"修改确认与还原 {pending}")
            self.root.title(f"({pending}) {APP_TITLE}" if pending else APP_TITLE)
        except Exception:  # noqa: BLE001
            pass

    def _clear_scroll(self, sf: ScrollFrame):
        for w in sf.body.winfo_children():
            w.destroy()

    def _render_fixes_panel(self):
        sf = self.rp_fixes_scroll
        self._clear_scroll(sf)
        self._fix_cards = {}
        visible = [f for f in self.fixes
                   if f.get("status") == "pending" or f.get("status") == "running"
                   or f.get("rollback_status") == "running"]
        if not visible:
            empty = tk.Frame(sf.body, bg=C["panel"], highlightbackground=C["border"], highlightthickness=1)
            empty.pack(fill="x", padx=12, pady=12)
            inner = tk.Frame(empty, bg=C["panel"])
            inner.pack(fill="x", padx=10, pady=(12, 12))
            tk.Label(inner, text="暂无待确认的修改方案", bg=C["panel"], fg=C["text2"], font=F(9.8, "bold")).pack()
            tk.Label(inner, text="当 AI 判断需要改动系统时，会在这里生成方案，\n由你决定「批准并执行」或「跳过」。",
                     bg=C["panel"], fg=C["muted"], font=F(8.6), justify="center").pack(pady=(4, 0))
            return
        for f in visible:
            card = self._fix_card(f)
            self._fix_cards[f.get("id")] = card

    def _fix_card(self, f: dict) -> tk.Frame:
        bg = C["panel"]
        card = tk.Frame(self.rp_fixes_scroll.body, bg=bg, highlightbackground=C["border"], highlightthickness=1)
        card.pack(fill="x", padx=12, pady=6)
        inner = tk.Frame(card, bg=bg)
        inner.pack(fill="x", padx=12, pady=10)
        running = f.get("status") == "running"
        head = tk.Frame(inner, bg=bg)
        head.pack(fill="x")
        tk.Label(head, text=f.get("title") or "未命名方案", bg=bg, fg=C["text"], font=F(9.6, "bold"),
                 anchor="w", justify="left", wraplength=210).pack(side="left", fill="x", expand=True)
        badge_txt = "执行中" if running else "待确认"
        badge_bg = C["blue_bg"] if running else C["amber_bg"]
        badge_fg = C["blue_text"] if running else C["amber_text"]
        tk.Label(head, text=badge_txt, bg=badge_bg, fg=badge_fg, font=F(8.2, "bold"), padx=9, pady=2).pack(side="right", padx=(6, 0))
        remote_fix = f.get("device_id") not in (None, "", "local")
        if remote_fix:
            tk.Label(inner, text=f"执行目标：远程电脑 · {f.get('device_name') or f.get('device_id')}",
                     bg=C["amber_soft"], fg=C["amber_text"], font=F(8.3, "bold"), anchor="w",
                     padx=8, pady=3).pack(fill="x", pady=(6, 0))
        if f.get("problem"):
            tk.Label(inner, text=f.get("problem"), bg=bg, fg=C["muted"], font=F(8.8), anchor="w",
                     justify="left", wraplength=272).pack(fill="x", pady=(6, 0))
        if f.get("solution"):
            tk.Label(inner, text=f.get("solution"), bg=bg, fg=C["muted"], font=F(8.8), anchor="w",
                     justify="left", wraplength=272).pack(fill="x", pady=(3, 0))
        lint = f.get("lint_violations") or []
        if lint:
            lb = tk.Frame(inner, bg=C["red_bg"], highlightbackground=C["red_border"], highlightthickness=1)
            lb.pack(fill="x", pady=(6, 0))
            tk.Label(lb, text="高风险操作提醒（继续批准需二次确认）：" + "；".join(lint), bg=C["red_bg"], fg=C["red_text"],
                     font=F(8.3, "bold"), anchor="w", justify="left", wraplength=256, padx=8, pady=5).pack(fill="x")

        # 可折叠：查看修改指令
        detail_holder = tk.Frame(inner, bg=bg)
        toggle_btn = tk.Label(inner, text="查看修改指令", bg=bg, fg=C["blue_text"], font=F(8.5),
                              cursor="hand2", anchor="w")
        toggle_btn.pack(anchor="w", pady=(7, 0))
        detail_state = {"open": False, "frame": None}

        def build_detail(frame):
            tk.Label(frame, text="修改指令", bg=bg, fg=C["text2"], font=F(8.2, "bold"), anchor="w").pack(fill="x", pady=(5, 2))
            tk.Label(frame, text=f.get("commands") or "", bg=C["code_bg"], fg=C["text"], font=FM(8.3),
                     anchor="w", justify="left", wraplength=252, padx=8, pady=6).pack(fill="x")
            if (f.get("rollback_commands") or "").strip():
                tk.Label(frame, text="可自动还原命令", bg=bg, fg=C["text2"], font=F(8.2, "bold"), anchor="w").pack(fill="x", pady=(5, 2))
                tk.Label(frame, text=f.get("rollback_commands"), bg=C["code_bg"], fg=C["text"], font=FM(8.3),
                         anchor="w", justify="left", wraplength=252, padx=8, pady=6).pack(fill="x")

        def toggle_detail(_e=None):
            if detail_state["open"]:
                if detail_state["frame"] is not None:
                    detail_state["frame"].pack_forget()
                detail_state["open"] = False
                toggle_btn.configure(text="查看修改指令")
            else:
                if detail_state["frame"] is None:
                    detail_state["frame"] = tk.Frame(detail_holder, bg=bg)
                    build_detail(detail_state["frame"])
                detail_state["frame"].pack(fill="x")
                detail_state["open"] = True
                toggle_btn.configure(text="收起修改指令")

        toggle_btn.bind("<Button-1>", toggle_detail)
        detail_holder.pack(fill="x")

        rb = tk.Frame(inner, bg=bg)
        rb.pack(fill="x", pady=(7, 0))
        tk.Label(rb, text="还原说明：", bg=bg, fg=C["text2"], font=F(8.3, "bold"), anchor="nw").pack(side="left", anchor="n")
        tk.Label(rb, text=f.get("rollback_instructions") or "—", bg=bg, fg=C["muted"], font=F(8.3), anchor="w",
                 justify="left", wraplength=218).pack(side="left", fill="x", expand=True)

        if running:
            rtext = (f"正在远程电脑「{f.get('device_name') or ''}」上执行修改，请保持对方客户端在线；完成后自动刷新结果…"
                     if remote_fix else "正在执行修改，如弹出「用户账户控制」请点击「是」；完成后自动刷新结果…")
            row = tk.Frame(inner, bg=bg)
            row.pack(fill="x", pady=(8, 0))
            tk.Label(row, text="◌", bg=bg, fg=C["blue_text"], font=F(9.5)).pack(side="left")
            tk.Label(row, text=rtext, bg=bg, fg=C["blue_text"], font=F(8.5), anchor="w", justify="left",
                     wraplength=250).pack(side="left", padx=(5, 0), fill="x", expand=True)
        else:
            actions = tk.Frame(inner, bg=bg)
            actions.pack(fill="x", pady=(9, 0))
            fid = f.get("id")
            PillButton(actions, "批准并执行", command=lambda: self.approve_fix(fid), bg=C["dark"], fg="#ffffff",
                       hover_bg=C["dark_hover"], font=F(9, "bold"), padx=14, pady=6, radius=10).pack(side="left")
            PillButton(actions, "跳过", command=lambda: self.skip_fix(fid), bg="#ffffff", fg=C["text2"],
                       hover_bg=C["hover"], border=C["border_strong"], font=F(9), padx=12, pady=6, radius=10).pack(side="left", padx=(6, 0))
            tip = ("批准前将在本管理端保存执行前快照（方案、机器信息与设备状态清单，不含注册表/文件本体），并在对方电脑上执行"
                   if remote_fix else "批准前将保存执行前快照（方案、机器信息与设备状态清单，不含注册表/文件本体）")
            tk.Label(inner, text=tip, bg=bg, fg=C["faint"], font=F(7.8), anchor="w", justify="left",
                     wraplength=272).pack(fill="x", pady=(6, 0))
        return card

    @staticmethod
    def _badge(f: dict) -> tuple[str, str, str]:
        status = f.get("status")
        if status == "pending":
            return "待确认", C["amber_bg"], C["amber_text"]
        if status == "running":
            return "执行中", C["blue_bg"], C["blue_text"]
        if f.get("rollback_status") == "running":
            return "还原中", C["blue_bg"], C["blue_text"]
        if f.get("rollback_status") == "done":
            return "已还原", C["green_bg"], C["green_text"]
        if f.get("rollback_status") == "failed":
            return "还原失败", C["red_bg"], C["red_text"]
        return {
            "done": ("已执行成功", C["green_bg"], C["green_text"]),
            "failed": ("执行失败", C["red_bg"], C["red_text"]),
            "skipped": ("已跳过", C["gray_bg"], C["gray_text"]),
        }.get(status, (status or "未知", C["gray_bg"], C["gray_text"]))

    def _render_ops_panel(self):
        sf = self.rp_ops_scroll
        self._clear_scroll(sf)
        self._op_cards = {}
        if not hasattr(self, "_ops_query_var"):
            self._ops_query_var = tk.StringVar(value="")
        if not hasattr(self, "_ops_status_var"):
            self._ops_status_var = tk.StringVar(value="全部")
        all_ops = [f for f in self.fixes if f.get("status") != "pending"]
        all_ops.sort(key=lambda a: (a.get("finished_at") or a.get("approved_at") or a.get("created_at") or ""), reverse=True)
        query = str(self._ops_query_var.get() or "").strip().lower()
        status_filter = str(self._ops_status_var.get() or "全部")
        ops = []
        for f in all_ops:
            if status_filter != "全部" and self._badge(f)[0] != status_filter:
                continue
            if query:
                hay = " ".join(str(f.get(k) or "") for k in (
                    "title", "problem", "solution", "commands", "device_name", "device_id", "id",
                    "rollback_instructions", "rollback_commands")).lower()
                if not all(tok in hay for tok in query.split()):
                    continue
            ops.append(f)
        valid_ids = {str(f.get("id")) for f in all_ops if f.get("id")}
        self._ops_selected = {str(fid) for fid in getattr(self, "_ops_selected", set()) if str(fid) in valid_ids}
        if not all_ops:
            empty = tk.Frame(sf.body, bg=C["panel"], highlightbackground=C["border"], highlightthickness=1)
            empty.pack(fill="x", padx=12, pady=12)
            inner = tk.Frame(empty, bg=C["panel"])
            inner.pack(fill="x", padx=10, pady=(12, 12))
            tk.Label(inner, text="暂无操作记录", bg=C["panel"], fg=C["text2"], font=F(9.8, "bold")).pack()
            tk.Label(inner, text="批准执行、跳过或还原的记录会显示在这里。", bg=C["panel"],
                     fg=C["muted"], font=F(8.6)).pack(pady=(4, 0))
            return
        # 搜索 + 状态筛选
        filter_row = tk.Frame(sf.body, bg=C["panel"])
        filter_row.pack(fill="x", padx=12, pady=(8, 2))
        ent = tk.Entry(filter_row, textvariable=self._ops_query_var, bg="#ffffff", fg=C["text"],
                       relief="flat", highlightthickness=1, highlightbackground=C["border"],
                       highlightcolor=C["blue"], font=F(8.5), width=12)
        ent.pack(side="left", fill="x", expand=True, ipady=3)
        ent.bind("<Return>", lambda _e: self._render_ops_panel())
        combo = ttk.Combobox(filter_row, textvariable=self._ops_status_var, state="readonly", width=10,
                             font=F(8.3), values=("全部", "已执行成功", "执行失败", "已跳过", "已还原", "还原失败"))
        combo.pack(side="left", padx=(5, 0))
        combo.bind("<<ComboboxSelected>>", lambda _e: self._render_ops_panel())
        PillButton(filter_row, "筛选", command=self._render_ops_panel, bg="#ffffff", fg=C["text2"],
                   hover_bg=C["hover"], border=C["border_strong"], font=F(8.2), padx=8, pady=3,
                   radius=8).pack(side="left", padx=(5, 0))
        ops_head = tk.Frame(sf.body, bg=C["panel"])
        ops_head.pack(fill="x", padx=12, pady=(4, 2))
        tk.Label(ops_head, text=f"显示 {len(ops)} / {len(all_ops)} 条 · 自动保留最近 200 条 / 90 天", bg=C["panel"],
                 fg=C["muted"], font=F(8.2)).pack(side="left")
        PillButton(ops_head, "导出", command=lambda items=list(ops): self._export_ops_records(items),
                   bg="#ffffff", fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"],
                   font=F(8.2), padx=8, pady=4, radius=9).pack(side="right")
        PillButton(ops_head, "清空", command=self.clear_fix_history, bg="#ffffff", fg=C["red_text"],
                   hover_bg=C["red_bg"], border=C["border_strong"], font=F(8.2), padx=8, pady=4,
                   radius=9).pack(side="right", padx=(0, 5))
        tk.Label(sf.body, text="Ctrl 点击多选 · 右键删除选中记录", bg=C["panel"], fg=C["faint"],
                 font=F(8)).pack(anchor="w", padx=12, pady=(0, 2))
        if not ops:
            tk.Label(sf.body, text="没有符合条件的操作记录", bg=C["panel"], fg=C["muted"],
                     font=F(8.8)).pack(anchor="w", padx=12, pady=12)
        for f in ops:
            self._op_card(sf.body, f)

    def _export_ops_records(self, ops: list):
        if not ops:
            show_toast(self.root, "当前没有可导出的操作记录", 2400)
            return
        tag = datetime.now().strftime("%Y%m%d_%H%M")
        target = filedialog.asksaveasfilename(
            parent=self.root, title="导出操作记录", initialfile=f"操作记录_{tag}.md",
            defaultextension=".md", filetypes=[("Markdown 文件", "*.md")])
        if not target:
            return
        lines = [f"# 操作记录导出（{len(ops)} 条）", "", f"- 导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", ""]
        for i, f in enumerate(ops, 1):
            badge = self._badge(f)[0]
            lines += [f"## {i}. [{badge}] {f.get('title') or '未命名方案'}", ""]
            lines.append(f"- 设备：{('远程 · ' + str(f.get('device_name') or f.get('device_id'))) if f.get('device_id') not in (None, '', 'local') else '本机'}")
            lines.append(f"- 生成时间：{f.get('created_at') or '-'}")
            if f.get("finished_at"):
                lines.append(f"- 结束时间：{f.get('finished_at')}")
            if f.get("exit_code") is not None:
                lines.append(f"- 退出码：{f.get('exit_code')}" + ("（已提权）" if f.get("elevated") else ""))
            if f.get("problem"):
                lines += ["", "**故障说明：** " + str(f.get("problem"))]
            if f.get("solution"):
                lines += ["", "**修复思路：** " + str(f.get("solution"))]
            lines += ["", "**修改指令：**", "", "```powershell", str(f.get("commands") or ""), "```", ""]
            if str(f.get("stdout") or "").strip():
                lines += ["**执行输出：**", "", "```text", str(f.get("stdout")), "```", ""]
            if str(f.get("stderr") or "").strip():
                lines += ["**错误输出：**", "", "```text", str(f.get("stderr")), "```", ""]
            if f.get("backup_path"):
                lines.append(f"- 执行前快照：`{f.get('backup_path')}`（方案、机器信息与设备状态清单，不含注册表/文件本体）")
            if f.get("rollback_instructions"):
                lines.append(f"- 还原说明：{f.get('rollback_instructions')}")
            lines += ["", "---", ""]
        try:
            Path(target).write_text("\n".join(lines), encoding="utf-8")
            show_toast(self.root, f"已导出 {len(ops)} 条操作记录：{target}", 3400)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"导出操作记录失败：{exc}", 4200)

    def _open_fix_backup(self, fix_id: str):
        try:
            if not state.get_fix(str(fix_id or "")):
                show_toast(self.root, "找不到对应的修改方案", 2600)
                return
            maintenance.open_backup_dir(str(fix_id))
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"打开快照文件夹失败：{exc}", 3200)

    def _op_card(self, parent, f: dict):
        fid = str(f.get("id") or "")
        selected = bool(fid) and fid in getattr(self, "_ops_selected", set())
        bg = C["tint"] if selected else C["panel"]
        card = tk.Frame(parent, bg=bg, highlightbackground=C["green_text"] if selected else C["border"],
                        highlightthickness=2 if selected else 1)
        card.pack(fill="x", padx=12, pady=6)
        if fid:
            cards = getattr(self, "_op_cards", None)
            if cards is None:
                cards = {}
                self._op_cards = cards
            cards[fid] = card
        inner = tk.Frame(card, bg=bg)
        inner.pack(fill="x", padx=12, pady=10)
        badge, bbg, bfg = self._badge(f)
        head = tk.Frame(inner, bg=bg)
        head.pack(fill="x")
        t = f.get("finished_at") or f.get("approved_at") or f.get("created_at") or ""
        tk.Label(head, text=("✓ 已选 · " if selected else "") + fmt_time(t), bg=bg,
                 fg=C["green_text"] if selected else C["muted"], font=F(8.5)).pack(side="left")
        tk.Label(head, text=badge, bg=bbg, fg=bfg, font=F(8.2, "bold"), padx=9, pady=2).pack(side="right")
        tk.Label(inner, text=f.get("title") or "", bg=bg, fg=C["text"], font=F(9.8, "bold"), anchor="w",
                 justify="left", wraplength=272).pack(fill="x", pady=(4, 0))
        remote_fix = f.get("device_id") not in (None, "", "local")
        tk.Label(inner, text="执行设备：" + (f"远程 · {f.get('device_name') or f.get('device_id')}" if remote_fix else "本机"),
                 bg=bg, fg=C["amber_text"] if remote_fix else C["muted"], font=F(8.3, "bold" if remote_fix else "normal"),
                 anchor="w").pack(fill="x", pady=(2, 0))

        holder = tk.Frame(inner, bg=bg)
        btn = tk.Label(inner, text="查看详情（指令、输出、还原说明）", bg=bg, fg=C["blue_text"],
                       font=F(8.5), cursor="hand2", anchor="w")
        btn.pack(anchor="w", pady=(7, 0))
        st = {"open": False, "frame": None}

        def build(frame):
            def section(title):
                tk.Label(frame, text=title, bg=bg, fg=C["text2"], font=F(8.2, "bold"), anchor="w").pack(fill="x", pady=(7, 2))

            if f.get("problem"):
                section("故障说明")
                tk.Label(frame, text=f.get("problem"), bg=bg, fg=C["muted"], font=F(8.6), anchor="w",
                         justify="left", wraplength=256).pack(fill="x")
            if f.get("solution"):
                section("修复思路")
                tk.Label(frame, text=f.get("solution"), bg=bg, fg=C["muted"], font=F(8.6), anchor="w",
                         justify="left", wraplength=256).pack(fill="x")
            section("修改指令")
            tk.Label(frame, text=f.get("commands") or "", bg=C["code_bg"], fg=C["text"], font=FM(8.2),
                     anchor="w", justify="left", wraplength=252, padx=8, pady=6).pack(fill="x")
            copy_row = tk.Frame(frame, bg=bg)
            copy_row.pack(fill="x", pady=(4, 0))
            PillButton(copy_row, "复制指令", command=lambda c=str(f.get("commands") or ""): self._copy_text(c),
                       bg="#ffffff", fg=C["text2"], hover_bg=C["hover"], border=C["border"], font=F(8), padx=8, pady=3,
                       radius=8).pack(side="left")
            if (f.get("stdout") or "").strip():
                PillButton(copy_row, "复制输出", command=lambda c=str(f.get("stdout") or ""): self._copy_text(c),
                           bg="#ffffff", fg=C["text2"], hover_bg=C["hover"], border=C["border"], font=F(8), padx=8, pady=3,
                           radius=8).pack(side="left", padx=(5, 0))
            if f.get("status") in ("done", "failed", "running"):
                code = "—" if f.get("exit_code") is None else str(f.get("exit_code"))
                section(f"执行结果 · 退出码 {code}" + (" · 已提权" if f.get("elevated") else ""))
                if (f.get("stdout") or "").strip():
                    tk.Label(frame, text=f.get("stdout"), bg=C["code_bg"], fg=C["text"], font=FM(8.2),
                             anchor="w", justify="left", wraplength=252, padx=8, pady=6).pack(fill="x")
                else:
                    tk.Label(frame, text="（无输出）", bg=bg, fg=C["faint"], font=F(8.4), anchor="w").pack(fill="x")
                if (f.get("stderr") or "").strip():
                    tk.Label(frame, text=f.get("stderr"), bg=C["red_bg"], fg=C["red_text"], font=FM(8.2),
                             anchor="w", justify="left", wraplength=252, padx=8, pady=6).pack(fill="x", pady=(3, 0))
            if f.get("backup_path"):
                section("执行前快照")
                tk.Label(frame, text=f"{f.get('backup_path')}（方案、机器信息与设备状态清单；不含注册表/文件本体）",
                         bg=bg, fg=C["muted"], font=F(8.2), anchor="w", justify="left",
                         wraplength=256).pack(fill="x")
                PillButton(frame, "打开快照文件夹", command=lambda fid2=str(f.get("id") or ""): self._open_fix_backup(fid2),
                           bg="#ffffff", fg=C["text2"], hover_bg=C["hover"], border=C["border"], font=F(8), padx=8, pady=3,
                           radius=8).pack(anchor="w", pady=(4, 0))
            if f.get("rollback_instructions"):
                section("还原说明")
                tk.Label(frame, text=f.get("rollback_instructions"), bg=bg, fg=C["muted"], font=F(8.6),
                         anchor="w", justify="left", wraplength=256).pack(fill="x")
            if f.get("rollback_status"):
                rs = {"done": "已还原", "failed": "还原失败"}.get(f.get("rollback_status"), "还原中")
                rc = "" if f.get("rollback_exit_code") is None else f" · 退出码 {f.get('rollback_exit_code')}"
                section(f"还原结果 · {rs}{rc}")
                if (f.get("rollback_stdout") or "").strip():
                    tk.Label(frame, text=f.get("rollback_stdout"), bg=C["code_bg"], fg=C["text"], font=FM(8.2),
                             anchor="w", justify="left", wraplength=252, padx=8, pady=6).pack(fill="x")
                if (f.get("rollback_stderr") or "").strip():
                    tk.Label(frame, text=f.get("rollback_stderr"), bg=C["red_bg"], fg=C["red_text"], font=FM(8.2),
                             anchor="w", justify="left", wraplength=252, padx=8, pady=6).pack(fill="x", pady=(3, 0))

        def toggle(_e=None):
            if st["open"]:
                if st["frame"] is not None:
                    st["frame"].pack_forget()
                st["open"] = False
                btn.configure(text="查看详情（指令、输出、还原说明）")
            else:
                if st["frame"] is None:
                    st["frame"] = tk.Frame(holder, bg=bg)
                    build(st["frame"])
                st["frame"].pack(fill="x")
                st["open"] = True
                btn.configure(text="收起详情")

        btn.bind("<Button-1>", toggle)
        holder.pack(fill="x")

        can_rollback = (f.get("status") in ("done", "failed")
                        and bool((f.get("rollback_commands") or "").strip())
                        and f.get("rollback_status") not in ("done", "running"))
        if can_rollback:
            fid_rb = f.get("id")
            PillButton(inner, "一键还原", command=lambda: self.rollback_fix(fid_rb), bg="#ffffff", fg=C["text2"],
                       hover_bg=C["hover"], border=C["border_strong"], font=F(8.8, "bold"),
                       padx=12, pady=5, radius=9).pack(anchor="w", pady=(8, 0))

        def toggle_select(_e=None):
            if not fid:
                return "break"
            if fid in self._ops_selected:
                self._ops_selected.discard(fid)
            else:
                self._ops_selected.add(fid)
            self._render_ops_panel()
            return "break"

        def popup_menu(event):
            if not fid:
                return "break"
            if fid not in self._ops_selected:
                self._ops_selected = {fid}
                self._render_ops_panel()
            ids = [fid2 for fid2 in (str(x.get("id")) for x in self.fixes if x.get("status") != "pending")
                   if fid2 in self._ops_selected]
            menu = tk.Menu(self.root, tearoff=0)
            label = f"删除选中的 {len(ids)} 条记录" if len(ids) > 1 else "删除记录"
            menu.add_command(label=label, command=lambda captured=list(ids): self.delete_ops_history(captured))
            menu.add_separator()
            menu.add_command(label="全选", command=self.select_all_ops)
            menu.add_command(label="取消选择", command=self.clear_ops_selection)
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                try:
                    menu.grab_release()
                except Exception:  # noqa: BLE001
                    pass
            return "break"

        def bind_ops_events(widget):
            try:
                widget.bind("<Control-Button-1>", toggle_select)
                widget.bind("<Button-3>", popup_menu)
            except Exception:  # noqa: BLE001
                pass
            for child in widget.winfo_children():
                bind_ops_events(child)

        bind_ops_events(card)

    def select_all_ops(self):
        self._ops_selected = {str(f.get("id")) for f in self.fixes
                              if f.get("status") != "pending" and f.get("id")}
        self._render_ops_panel()

    def clear_ops_selection(self):
        if not getattr(self, "_ops_selected", None):
            return
        self._ops_selected = set()
        self._render_ops_panel()

    def delete_ops_history(self, ids):
        ids = [str(i) for i in (ids or []) if str(i).strip()]
        if not ids:
            return
        if not self._confirm("删除操作记录", f"确定删除选中的 {len(ids)} 条操作记录吗？\n待确认、执行中和还原中的记录及已保存的执行前快照会保留。"):
            return
        try:
            result = fixes.delete_history(ids)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"删除失败：{exc}", 4200)
            return
        removed = int((result or {}).get("removed") or 0)
        skipped = int((result or {}).get("skipped") or 0)
        self._ops_selected.clear()
        self.refresh_fixes(force=True)
        if skipped > 0:
            show_toast(self.root, f"已删除 {removed} 条操作记录，{skipped} 条执行中记录已保留", 2800)
        elif removed > 0:
            show_toast(self.root, f"已删除 {removed} 条操作记录", 2600)
        else:
            show_toast(self.root, "选中的记录正在执行或已不存在，未删除", 2600)

    # ---- 方案操作
    def approve_fix(self, fix_id: str):
        fix = next((x for x in self.fixes if x.get("id") == fix_id), None)
        if not fix:
            return
        lint = fix.get("lint_violations") or []
        remote_fix = fix.get("device_id") not in (None, "", "local")
        if lint:
            msg = "检测到高风险操作，继续批准需要二次确认：\n\n" + "\n".join(f"· {r}" for r in lint)
            if remote_fix:
                msg += (f"\n\n该方案将在远程电脑「{fix.get('device_name') or fix.get('device_id')}」上执行修改"
                        "（对方客户端需保持在线）。")
            msg += "\n\n批准前会保存执行前快照（方案、机器信息与设备状态清单，不含注册表或文件本体），确认批准并执行？"
            if not self._confirm("批准高风险修改", msg):
                return
        elif remote_fix:
            ok = self._confirm(
                "批准远程修改",
                f"该方案将在远程电脑「{fix.get('device_name') or fix.get('device_id')}」上执行修改（对方客户端需保持在线），确认批准并执行？",
            )
            if not ok:
                return
        try:
            ok, payload = fixes.approve_fix(fix_id, force=bool(lint))
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"操作失败：{exc}", 4200)
            return
        if ok:
            show_toast(self.root, "已批准，正在远程电脑上执行（请保持对方客户端在线）" if remote_fix
                       else "已批准执行；如弹出「用户账户控制」请点击「是」", 4200)
            self.refresh_fixes(force=True)
        else:
            message = payload.get("error") if isinstance(payload, dict) else payload
            show_toast(self.root, f"操作失败：{message}", 4200)

    def skip_fix(self, fix_id: str):
        try:
            ok, payload = fixes.skip_fix(fix_id)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"操作失败：{exc}", 4200)
            return
        if ok:
            show_toast(self.root, "已跳过该方案")
            self.refresh_fixes(force=True)
        else:
            show_toast(self.root, f"操作失败：{payload}", 4200)

    def clear_fix_history(self):
        count = sum(1 for f in self.fixes
                    if not (f.get("status") in ("pending", "running")
                            or f.get("rollback_status") == "running"))
        if count <= 0:
            show_toast(self.root, "暂无操作记录", 2400)
            return
        if not self._confirm("清空操作记录", f"确定清空 {count} 条已结束的操作记录吗？\n待确认、执行中和还原中的方案及已保存的执行前快照会保留。"):
            return
        try:
            removed = fixes.clear_history()
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"清空失败：{exc}", 4200)
            return
        self._ops_selected.clear()
        self.refresh_fixes(force=True)
        show_toast(self.root, f"已清空 {removed} 条操作记录" if removed else "暂无操作记录", 2600)

    def rollback_fix(self, fix_id: str):
        fix = next((x for x in self.fixes if x.get("id") == fix_id), None)
        if fix and not self._confirm("一键还原", f"确定对「{fix.get('title')}」执行还原命令吗？"):
            return
        try:
            ok, payload = fixes.rollback_fix(fix_id)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"操作失败：{exc}", 4200)
            return
        if ok:
            show_toast(self.root, "已开始还原，请稍候…")
            self.refresh_fixes(force=True)
        else:
            show_toast(self.root, f"操作失败：{payload}", 4200)

    # ============================================================ 报告 / 清屏 / 退出
    def _report_range_since(self, label: str) -> str:
        days = {"最近 7 天": 7, "最近 30 天": 30, "最近 90 天": 90}.get(str(label or ""), 0)
        if not days:
            return ""
        return datetime.fromtimestamp(time.time() - days * 86400).strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _report_record_count(device_id: str = "", device_label: str = "",
                             since: str = "", until: str = "") -> int:
        since_s = report._norm_range(since)
        until_s = report._norm_range(until, end=True)
        count = 0
        for e in state.get_report_entries():
            if not isinstance(e, dict):
                continue
            key, label = report._entry_device_info(e)
            if device_id:
                if not (key == device_id or (device_id == "local" and label == "本机")):
                    continue
            elif device_label:
                if label != device_label:
                    continue
            if not report._in_range(report._entry_time(e), since_s, until_s):
                continue
            count += 1
        return count

    def _choose_report_scope(self):
        """导出前选择范围与时间范围，并展示按设备汇总的记录数量。返回 dict / None。"""
        cur = getattr(self, "_scope_dialog", None)
        if cur is not None:
            try:
                if cur.winfo_exists():
                    cur.lift()
                    cur.focus_force()
                    return None
            except Exception:  # noqa: BLE001
                pass
            self._scope_dialog = None
        dev = self.active_device()
        local_host = (self.status or {}).get("hostname") or "本机"
        if dev:
            cur_dev_id = str(dev.get("id") or "")
            cur_label = str(dev.get("name") or dev.get("host") or "远程设备")
            cur_title = f"当前设备「{cur_label}」（远程）"
        else:
            cur_dev_id = "local"
            cur_label = "本机"
            cur_title = f"本机「{local_host}」"
        result: dict = {"scope": None}
        dlg = tk.Toplevel(self.root)
        self._scope_dialog = dlg
        dlg.withdraw()
        dlg.title("导出排障报告")
        dlg.configure(bg=C["panel"])
        dlg.resizable(False, False)
        try:
            dlg.transient(self.root)
        except Exception:  # noqa: BLE001
            pass
        apply_window_icon(dlg)
        outer = tk.Frame(dlg, bg=C["panel"])
        outer.pack(fill="both", expand=True, padx=22, pady=18)
        tk.Label(outer, text="导出排障报告", bg=C["panel"], fg=C["text"],
                 font=F(12, "bold")).pack(anchor="w")
        tk.Label(outer, text="「当前会话」只包含本次诊断（自上次「新会话」以来）的排查记录与修改方案；\n"
                             "「当前设备」只包含该设备的排查对话、一键体检与修改方案；\n"
                             "「全部设备」包含本机与所有远程设备的累计记录（最近有记录的设备排在最前）。\n"
                             "可按时间范围筛选；累计报告记录也可在这里按当前设备或全部范围清理。",
                 bg=C["panel"], fg=C["muted"], font=F(9), justify="left",
                 wraplength=500).pack(anchor="w", pady=(6, 10))
        range_row = tk.Frame(outer, bg=C["panel"])
        range_row.pack(fill="x", pady=(0, 8))
        tk.Label(range_row, text="时间范围", bg=C["panel"], fg=C["text2"], font=F(8.8, "bold")).pack(side="left")
        range_var = tk.StringVar(value="全部时间")
        combo = ttk.Combobox(range_row, textvariable=range_var, state="readonly", width=12, font=F(8.8),
                             values=("全部时间", "最近 7 天", "最近 30 天", "最近 90 天"))
        combo.pack(side="left", padx=(8, 0))
        summary_var = tk.StringVar(value="正在统计累计记录…")
        tk.Label(outer, textvariable=summary_var, bg="#f9fafb", fg=C["text2"], font=F(8.5), justify="left",
                 anchor="w", wraplength=500, padx=10, pady=8).pack(fill="x", pady=(0, 10))

        def current_since() -> str:
            return self._report_range_since(range_var.get())

        def session_summary(since: str):
            # v3.0.54：按当前主机取独立会话标识统计「当前会话」；本机沿用原有调用
            if cur_dev_id and cur_dev_id != "local":
                return report.report_summary(since, "", scope="session", device_id=cur_dev_id)
            return report.report_summary(since, "", scope="session")

        def refresh_summary(*_a):
            since = current_since()
            try:
                data = report.report_summary(since, "")
                session_data = session_summary(since)
            except Exception as exc:  # noqa: BLE001
                summary_var.set(f"读取报告统计失败：{exc}")
                return
            devices = data.get("devices") or []
            summary_who = "本机" if cur_dev_id == "local" else f"「{cur_label}」"
            lines = [f"当前主机会话{summary_who}（本次诊断）：{session_data.get('entries_total', 0)} 条排查/体检记录、"
                     f"{session_data.get('fixes_total', 0)} 个修改方案",
                     f"所选范围：{data.get('entries_total', 0)} 条排查/体检记录、{data.get('fixes_total', 0)} 个修改方案、"
                     f"{len(devices)} 台设备"]
            for d in devices[:8]:
                bits = []
                if d.get("user") or d.get("assistant"):
                    bits.append(f"问答 {int(d.get('user') or 0)}/{int(d.get('assistant') or 0)}")
                if d.get("check"):
                    bits.append(f"体检 {int(d.get('check') or 0)}")
                if d.get("fix"):
                    bits.append(f"方案 {int(d.get('fix') or 0)}")
                lines.append(f"· {d.get('label') or '未命名'}：{'、'.join(bits) or '暂无明细'} · 最近 {d.get('last') or '-'}")
            if len(devices) > 8:
                lines.append(f"… 另有 {len(devices) - 8} 台设备")
            summary_var.set("\n".join(lines))

        combo.bind("<<ComboboxSelected>>", refresh_summary)

        def finish(payload=None):
            result.update(payload or {"scope": None})
            if getattr(self, "_scope_dialog", None) is dlg:
                self._scope_dialog = None
            try:
                dlg.destroy()
            except Exception:  # noqa: BLE001
                pass

        def choose(scope):
            payload = {"scope": scope, "since": current_since(), "until": "",
                       "device_id": cur_dev_id if scope in ("current", "session") else "",
                       "device_label": cur_label if scope == "current" else ""}
            finish(payload)

        def cleanup(scope):
            since = current_since()
            finish(None)
            if scope == "current":
                self.clear_report_records(device_id=cur_dev_id, device_label=cur_label, since=since)
            else:
                self.clear_report_records(since=since)

        PillButton(outer, "导出当前会话（本次诊断）", command=lambda: choose("session"),
                   bg=C["dark"], fg="#ffffff", hover_bg=C["dark_hover"], font=F(9.5, "bold"),
                   padx=14, pady=8, width=500, radius=10).pack(anchor="w", pady=(0, 8))
        PillButton(outer, f"导出当前设备：{cur_title}", command=lambda: choose("current"),
                   bg="#ffffff", fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"], font=F(9.5, "bold"),
                   padx=14, pady=8, width=500, radius=10).pack(anchor="w", pady=(0, 8))
        PillButton(outer, "导出全部设备（累计记录）", command=lambda: choose("all"),
                   bg="#ffffff", fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"],
                   font=F(9.5, "bold"), padx=14, pady=8, width=500, radius=10).pack(anchor="w", pady=(0, 8))
        clean_row = tk.Frame(outer, bg=C["panel"])
        clean_row.pack(fill="x", pady=(0, 6))
        PillButton(clean_row, "清理当前设备报告记录", command=lambda: cleanup("current"),
                   bg="#ffffff", fg=C["red_text"], hover_bg=C["red_bg"], border=C["border_strong"],
                   font=F(8.4), padx=10, pady=5, radius=9).pack(side="left")
        PillButton(clean_row, "清理全部报告记录", command=lambda: cleanup("all"),
                   bg="#ffffff", fg=C["red_text"], hover_bg=C["red_bg"], border=C["border_strong"],
                   font=F(8.4), padx=10, pady=5, radius=9).pack(side="left", padx=(6, 0))
        last_path = str(getattr(self, "last_report_export", "") or "")
        if last_path:
            last_row = tk.Frame(outer, bg=C["panel"])
            last_row.pack(fill="x", pady=(0, 6))
            tk.Label(last_row, text=f"上次导出：{last_path}", bg=C["panel"], fg=C["faint"], font=F(7.8),
                     anchor="w", justify="left", wraplength=370).pack(side="left", fill="x", expand=True)
            PillButton(last_row, "打开上次导出位置", command=self._open_last_report_location,
                       bg="#ffffff", fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"],
                       font=F(8.4), padx=10, pady=5, radius=9).pack(side="right")
        bottom = tk.Frame(outer, bg=C["panel"])
        bottom.pack(fill="x")
        tk.Label(bottom, text="清理只影响累计报告记录，不影响当前对话、方案与操作记录；已导出文件不受影响。",
                 bg=C["panel"], fg=C["faint"], font=F(7.8), justify="left").pack(side="left")
        PillButton(bottom, "取消", command=lambda: finish(None),
                   bg="#ffffff", fg=C["muted"], hover_bg=C["hover"], border=C["border"],
                   font=F(9), padx=14, pady=6, width=90, radius=10).pack(side="right")
        dlg.protocol("WM_DELETE_WINDOW", lambda: finish(None))
        dlg.bind("<Escape>", lambda _e: finish(None))
        refresh_summary()
        dlg.update_idletasks()
        h = max(330, dlg.winfo_reqheight() + 4)
        center_window(dlg, 560, h, self.root)
        show_window(dlg)
        try:
            dlg.focus_force()
        except Exception:  # noqa: BLE001
            pass
        self.root.wait_window(dlg)
        return result if result.get("scope") else None

    def open_notes(self):
        """打开内嵌笔记视图（data/notes）：树状目录右键新建、编辑保存、导出与常用文本操作。"""
        self.switch_tab("notes")
        return getattr(self, "_notes_win", None)

    def export_report(self, scope=None, since: str = "", until: str = ""):
        """导出 Markdown 排障报告；scope 为 None 时先弹窗选择范围与时间。"""
        dev_id = ""
        dev_label = ""
        payload_dev_id = ""
        if isinstance(scope, dict):
            payload = scope
            scope = payload.get("scope")
            since = str(payload.get("since") or "")
            until = str(payload.get("until") or "")
            dev_id = str(payload.get("device_id") or "")
            payload_dev_id = dev_id
            dev_label = str(payload.get("device_label") or "")
        if scope not in ("current", "all", "session"):
            payload = self._choose_report_scope()
            if not payload:
                return
            if isinstance(payload, dict):
                return self.export_report(payload)
            scope = payload
        dev = self.active_device()
        local_host = (self.status or {}).get("hostname") or "本机"
        if dev:
            label = str(dev.get("name") or dev.get("host") or "远程设备")
            dev_id = str(dev.get("id") or "")
        else:
            label = "本机"
            dev_id = "local"
        want_id = None
        if scope == "current":
            dev_label = label
            want_id = dev_id
        elif scope == "session":
            # v3.0.54：弹窗选择「当前会话」时 payload 带当前主机 device_id（按该主机独立会话导出）；
            # 直接调用或旧测试 payload 的 device_id 为空时保持默认本机会话
            dev_label = ""
            want_id = payload_dev_id or None
        else:
            dev_label = ""
            dev_id = ""
        if scope == "session":
            # v3.0.55：导出当前会话文件名格式 AI诊断_主机名_IP地址_年月日时分秒.md
            sess_dev_id = want_id or "local"
            if sess_dev_id != "local":
                dev_rec = next((d for d in (self.devices or []) if str(d.get("id") or "") == str(sess_dev_id)), None)
                if not isinstance(dev_rec, dict):
                    dev_rec = devices.get_device(str(sess_dev_id)) or {}
                _dev_info = dev_rec.get("info") if isinstance(dev_rec.get("info"), dict) else {}
                host_name = (dev_rec.get("hostname") or _dev_info.get("hostname")
                             or dev_rec.get("name") or dev_rec.get("host") or "远程主机")
                ip_addr = dev_rec.get("host") or ""
            else:
                host_name = (self.status or {}).get("hostname") or "本机"
                ip_addr = (self.status or {}).get("local_ip") or "127.0.0.1"
            initial_file = report.session_export_filename(host_name, ip_addr)
        else:
            scope_name = label if scope == "current" else "全部设备"
            scope_tag = re.sub(r'[\\/:*?"<>|\s]+', "_", scope_name).strip("_") or "全部设备"
            tag = datetime.now().strftime("%Y%m%d_%H%M")
            initial_file = f"排障报告_{scope_tag}_{tag}.md"
        target = filedialog.asksaveasfilename(
            parent=self.root, title="导出排障报告（可选择 .md / .html / .pdf）", initialfile=initial_file,
            defaultextension=".md",
            filetypes=[("Markdown 文件", "*.md"), ("HTML 网页（含诊断摘要首页）", "*.html"),
                       ("PDF 文档（含诊断摘要首页）", "*.pdf")],
        )
        if not target:
            return
        ext = Path(str(target)).suffix.lower()
        out_fmt = "html" if ext == ".html" else ("pdf" if ext == ".pdf" else "md")
        show_toast(self.root, "正在生成排障报告…", 1600)
        want_label = dev_label if scope == "current" else None

        def work():
            md = report.build_report(scope=scope, device=want_label, device_id=want_id,
                                     since=since, until=until)
            if out_fmt == "html":
                return report.report_to_html(markdown=md)
            if out_fmt == "pdf":
                return report.report_pdf_bytes(report.report_to_html(markdown=md))
            return md

        def done(payload):
            try:
                if out_fmt == "pdf":
                    Path(target).write_bytes(payload)
                else:
                    Path(target).write_text(payload, encoding="utf-8")
                self.last_report_export = str(target)
                self._save_ui_state()
                scope_desc = f"当前设备「{label}」" if scope == "current" else ("当前会话（本次诊断）" if scope == "session" else "全部设备")
                range_desc = f"（{since[:10]} 起）" if since else ""
                fmt_desc = {"html": "HTML 网页", "pdf": "PDF 文档"}.get(out_fmt, "Markdown")
                show_toast(self.root, f"报告已导出（{fmt_desc} · {scope_desc}{range_desc}）：{target}", 3800)
            except Exception as exc:  # noqa: BLE001
                show_toast(self.root, f"写入报告失败：{exc}", 4200)

        self._run_async(work, done)

    def clear_chat(self):
        """清屏 = 开启新会话：只清空当前主机的对话与附件，累计导出报告、修改方案与操作记录全部保留。"""
        if self.busy:
            show_toast(self.root, "当前正在排查中，请稍候再开启新会话")
            return
        dev = self.active_device()
        who = f"远程电脑「{dev.get('name')}」" if dev else "本机"
        if not self._confirm("新会话", f"确定开启新会话并清空 {who} 当前的 AI 诊断对话吗？\n（累计的导出报告记录、修改方案和操作记录都会保留）"):
            return
        target_id = self.active_device_id or "local"
        self._chat_history_seq = int(getattr(self, "_chat_history_seq", 0)) + 1
        try:
            state.reset_history(target_id)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"开启新会话失败：{exc}")
            return
        self._last_chat_device_id = target_id
        self.attached = []
        self.render_attach_strip()
        self.render_welcome()
        show_toast(self.root, "已开启新会话（累计报告记录已保留）")

    def clear_report_records(self, device_id: str = "", device_label: str = "",
                             since: str = "", until: str = ""):
        """按设备/时间清理累计的导出报告记录：保留当前对话、修改方案与操作记录。"""
        try:
            count = self._report_record_count(device_id, device_label, since, until)
        except Exception:  # noqa: BLE001
            count = 0
        if count <= 0:
            show_toast(self.root, "所选范围暂无可清理的报告记录")
            return
        scope_bits = []
        if device_id or device_label:
            scope_bits.append(f"设备「{device_label or '本机'}」")
        if since:
            scope_bits.append(f"{since[:10]} 起")
        scope_desc = "、".join(scope_bits) or "全部累计"
        if not self._confirm("清理报告记录",
                             f"确定清空{scope_desc}的 {count} 条导出报告记录吗？\n"
                             "（当前对话、修改方案和操作记录都会保留；已导出到文件的报告不受影响）"):
            return
        try:
            removed = state.clear_report_entries(device_id, device_label, since, until)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.root, f"清理报告记录失败：{exc}")
            return
        show_toast(self.root, f"已清空 {removed} 条导出报告记录")

    # ============================================================ 远程审计日志
    AUDIT_EVENT_FILTERS = (
        ("", "全部事件"),
        ("remote_call", "远程调用（remote_call）"),
        ("pair_request", "配对请求（pair_request）"),
        ("pair_result", "配对结果（pair_result）"),
    )
    AUDIT_EVENT_NAMES = {
        "remote_call": "远程调用",
        "pair_request": "配对请求",
        "pair_result": "配对结果",
        "pair_allow": "配对允许",
        "pair_deny": "配对拒绝",
        "pair_required": "未配对访问",
        "auth_fail": "认证失败",
        "auth_lock": "认证锁定",
        "connected": "客户端连接",
        "trust_revoke": "移除信任",
        "trust_restore": "恢复信任",
        "trust_revoke_all": "全部移除信任",
    }

    @staticmethod
    def _format_audit_entry(item: dict) -> str:
        if not isinstance(item, dict):
            return ""
        event = str(item.get("event") or "")
        label = ControllerApp.AUDIT_EVENT_NAMES.get(event, event or "未知事件")
        head = f"{item.get('time') or '-'}  [{label}]"
        parts = []
        device_id = str(item.get("device_id") or "")
        device_name = str(item.get("device_name") or "")
        if device_name or device_id:
            if device_name and device_id and device_id != device_name:
                parts.append(f"设备：{device_name}（{device_id}）")
            else:
                parts.append("设备：" + (device_name or device_id))
        if item.get("host"):
            host = str(item.get("host") or "")
            port = item.get("port")
            parts.append("地址：" + host + (f":{port}" if port not in (None, "", 0) else ""))
        for key, title in (("method", "方法"), ("kind", "类型"), ("ok", "结果"), ("result", "结果"),
                           ("count", "次数"), ("error", "错误"), ("summary", "摘要"), ("duration_ms", "耗时(ms)")):
            value = item.get(key)
            if value is None or value == "":
                continue
            if key == "ok":
                value = "成功" if value else "失败"
            if key == "duration_ms":
                value = f"{value} ms"
            parts.append(f"{title}：{value}")
        body = " · ".join(parts)
        return head + ("  " + body if body else "")

    def open_audit_dialog(self):
        """远程审计日志：查看（含轮转历史）、按事件/设备/时间筛选、分页加载、导出 CSV 并清空。"""
        cur = getattr(self, "_audit_dialog", None)
        if cur is not None:
            try:
                if cur.winfo_exists():
                    cur.lift()
                    cur.focus_force()
                    return cur
            except Exception:  # noqa: BLE001
                pass
            self._audit_dialog = None
        dlg = tk.Toplevel(self.root)
        self._audit_dialog = dlg
        dlg.title("远程审计日志")
        dlg.configure(bg=C["panel"])
        dlg.transient(self.root)
        dlg.resizable(False, False)
        center_window(dlg, 800, 580, self.root)
        body = tk.Frame(dlg, bg=C["panel"])
        body.pack(fill="both", expand=True, padx=18, pady=14)
        tk.Label(body, text="远程审计日志", bg=C["panel"], fg=C["text"], font=F(12.5, "bold")).pack(anchor="w")
        tk.Label(body, text="记录所有远程探测、远程执行与配对事件（data/remote_audit.log 及 .1～.3 轮转文件），最新记录在最前；\n"
                            "支持按事件类型、设备和时间筛选、分页加载与导出 CSV；「清空日志」会同时清空轮转历史文件。",
                 bg=C["panel"], fg=C["muted"], font=F(8.5), justify="left", wraplength=760).pack(anchor="w", pady=(3, 8))

        filter_row = tk.Frame(body, bg=C["panel"])
        filter_row.pack(fill="x", pady=(0, 4))
        tk.Label(filter_row, text="事件", bg=C["panel"], fg=C["text2"], font=F(8.8, "bold")).pack(side="left")
        event_map = {label: key for key, label in self.AUDIT_EVENT_FILTERS}
        event_var = tk.StringVar(value=self.AUDIT_EVENT_FILTERS[0][1])
        event_box = ttk.Combobox(filter_row, textvariable=event_var, state="readonly", width=21,
                                 values=[label for _key, label in self.AUDIT_EVENT_FILTERS])
        event_box.pack(side="left", padx=(5, 10))
        tk.Label(filter_row, text="设备", bg=C["panel"], fg=C["text2"], font=F(8.8, "bold")).pack(side="left")
        device_map = {"全部设备": ""}
        dev_values = ["全部设备"]
        for dev in self.devices or []:
            did = str(dev.get("id") or "")
            if not did or did == "local":
                continue
            label = str(dev.get("name") or dev.get("host") or did)
            text = f"{label}（{did}）"
            device_map[text] = did
            dev_values.append(text)
        device_var = tk.StringVar(value="全部设备")
        device_box = ttk.Combobox(filter_row, textvariable=device_var, state="readonly", width=23, values=dev_values)
        device_box.pack(side="left", padx=(5, 10))
        tk.Label(filter_row, text="时间", bg=C["panel"], fg=C["text2"], font=F(8.8, "bold")).pack(side="left")
        range_var = tk.StringVar(value="全部时间")
        range_box = ttk.Combobox(filter_row, textvariable=range_var, state="readonly", width=11,
                                 values=("全部时间", "最近 24 小时", "最近 7 天", "最近 30 天"))
        range_box.pack(side="left", padx=(5, 10))
        auto_var = tk.BooleanVar(value=False)
        tk.Checkbutton(filter_row, text="自动刷新", variable=auto_var, bg=C["panel"], fg=C["text2"],
                       activebackground=C["panel"], selectcolor="#ffffff", font=F(8.5),
                       highlightthickness=0, bd=0).pack(side="left")
        PillButton(filter_row, "刷新", command=lambda: refresh(), bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                   border=C["border_strong"], font=F(8.8), padx=10, pady=4, radius=8).pack(side="right")

        # v3.0.58 第 1/4 项：允许回退 v2 开关 + AES-GCM 实现状态 + 审计链（HMAC）
        sec_row = tk.Frame(body, bg=C["panel"])
        sec_row.pack(fill="x", pady=(0, 2))
        allow_v2_var = tk.BooleanVar(value=True)
        try:
            _sec = remote.security_status()
        except Exception:  # noqa: BLE001
            _sec = {}
        allow_v2_var.set(bool(_sec.get("allow_legacy_v2", True)))
        sec_lbl = tk.Label(sec_row, text=f"传输加密：AES-256-GCM（{_sec.get('aes_gcm_backend', '-')}）"
                                         + (" · 允许回退 v2（无传输加密）" if allow_v2_var.get() else " · 已禁用回退 v2"),
                           bg=C["panel"], fg=C["muted"], font=F(8.2))

        def on_toggle_allow_v2():
            try:
                state.update_config({"remote": {"allow_legacy_v2": bool(allow_v2_var.get())}})
                try:
                    remote.clear_transport_cache()
                except Exception:  # noqa: BLE001
                    pass
                sec = remote.security_status()
            except Exception as exc:  # noqa: BLE001
                count_lbl.configure(text=f"保存远程传输设置失败：{exc}", fg=C["red_text"])
                return
            sec_lbl.configure(text=f"传输加密：AES-256-GCM（{sec.get('aes_gcm_backend', '-')}）"
                                   + (" · 允许回退 v2（无传输加密）" if sec.get("allow_legacy_v2") else " · 已禁用回退 v2"))
            count_lbl.configure(text="远程传输设置已保存：" + ("允许回退 v2（签名 + 防重放，无传输加密）"
                                                          if sec.get("allow_legacy_v2") else "已禁用回退 v2（最低仅接受 v3/v4 加密传输）"),
                                fg=C["green_text"])

        tk.Checkbutton(sec_row, text="允许回退 v2（无传输加密）", variable=allow_v2_var, command=on_toggle_allow_v2,
                       bg=C["panel"], fg=C["text2"], activebackground=C["panel"], selectcolor="#ffffff",
                       font=F(8.5), highlightthickness=0, bd=0).pack(side="left")
        sec_lbl.pack(side="left", padx=(12, 0))

        count_lbl = tk.Label(body, text="", bg=C["panel"], fg=C["muted"], font=F(8.5), anchor="w")
        count_lbl.pack(fill="x", pady=(2, 0))
        list_box = tk.Frame(body, bg="#ffffff", highlightbackground=C["border"], highlightthickness=1)
        list_box.pack(fill="both", expand=True, pady=(4, 8))
        text_wrap = tk.Frame(list_box, bg="#ffffff")
        text_wrap.pack(fill="both", expand=True, padx=6, pady=6)
        log_text = tk.Text(text_wrap, bg="#ffffff", fg=C["text"], font=F(8.8), relief="flat", bd=0,
                           wrap="word", state="disabled", height=15, spacing1=3, spacing3=3)
        ysb = ttk.Scrollbar(text_wrap, orient="vertical", command=log_text.yview)
        log_text.configure(yscrollcommand=ysb.set)
        log_text.pack(side="left", fill="both", expand=True)
        ysb.pack(side="right", fill="y")
        log_text.tag_configure("ok", foreground=C["green_text"])
        log_text.tag_configure("fail", foreground=C["red_text"])
        log_text.tag_configure("warn", foreground=C["amber_text"])

        PAGE = 200
        shown = {"entries": [], "total": 0, "has_more": False, "querying": False, "auto_job": None, "integrity": {}}
        load_more_btn = PillButton(body, "加载更多", command=lambda: load_more(), bg="#ffffff", fg=C["text2"],
                                   hover_bg=C["hover"], border=C["border_strong"], font=F(8.8), padx=12, pady=4,
                                   radius=8)

        def range_since() -> str:
            label = range_var.get()
            seconds = {"最近 24 小时": 86400, "最近 7 天": 7 * 86400, "最近 30 天": 30 * 86400}.get(label, 0)
            if not seconds:
                return ""
            return datetime.fromtimestamp(time.time() - seconds).strftime("%Y-%m-%d %H:%M:%S")

        def current_filters() -> tuple[str, str, str]:
            return (device_map.get(device_var.get(), ""), event_map.get(event_var.get(), ""), range_since())

        def entry_tag(item: dict) -> str:
            if item.get("ok") is False or str(item.get("result") or "") in ("error", "denied", "timeout"):
                return "fail"
            if str(item.get("event") or "") in ("auth_fail", "auth_lock", "pair_required"):
                return "warn"
            if item.get("ok") is True or str(item.get("result") or "") == "allowed":
                return "ok"
            return ""

        def render_entries():
            log_text.configure(state="normal")
            log_text.delete("1.0", "end")
            if not shown["entries"]:
                log_text.insert("end", "暂无符合条件的审计记录。")
            else:
                for index, item in enumerate(shown["entries"]):
                    if index:
                        log_text.insert("end", "\n\n")
                    log_text.insert("end", self._format_audit_entry(item), (entry_tag(item),) if entry_tag(item) else ())
            log_text.configure(state="disabled")
            total = shown["total"]
            more = f"，已加载 {len(shown['entries'])} 条" if len(shown["entries"]) < total else ""
            integ = shown.get("integrity") or {}
            chain = ""
            if integ:
                chain = f" · 审计链{'校验通过' if integ.get('ok') else '发现异常'}（HMAC {integ.get('checked', 0)} 条"
                if integ.get("unverified"):
                    chain += f"，待验证 {integ['unverified']} 条"
                chain += "）"
            count_lbl.configure(text=f"共 {total} 条记录{more}" + ("（每次加载 200 条）" if shown["has_more"] else "") + chain,
                                fg=C["muted"])
            if shown["has_more"]:
                load_more_btn.pack(side="left", pady=(0, 6))
            else:
                load_more_btn.pack_forget()

        def query(append: bool = False):
            if not dlg.winfo_exists() or shown["querying"]:
                return
            dev_id, event_key, since = current_filters()
            offset = len(shown["entries"]) if append else 0

            def work():
                return audit.query_events(PAGE, dev_id, event_key, since, "", offset)

            def done(page):
                if not dlg.winfo_exists():
                    return
                shown["querying"] = False
                page = page if isinstance(page, dict) else {}
                entries = page.get("entries") if isinstance(page.get("entries"), list) else []
                shown["entries"] = (shown["entries"] + entries) if append else entries
                shown["total"] = int(page.get("total") or len(shown["entries"]))
                shown["has_more"] = bool(page.get("has_more"))
                shown["integrity"] = page.get("integrity") if isinstance(page.get("integrity"), dict) else {}
                render_entries()

            def err(exc):
                if dlg.winfo_exists():
                    shown["querying"] = False
                    count_lbl.configure(text=f"读取审计日志失败：{exc}", fg=C["red_text"])

            shown["querying"] = True
            count_lbl.configure(text="正在读取审计日志…", fg=C["muted"])
            self._run_async(work, done, err)

        def refresh():
            shown["entries"] = []
            query(False)

        def load_more():
            if shown["has_more"]:
                query(True)

        def export_csv():
            dev_id, event_key, since = current_filters()
            tag = datetime.now().strftime("%Y%m%d_%H%M")
            target = filedialog.asksaveasfilename(
                parent=dlg, title="导出审计日志 CSV", initialfile=f"远程审计日志_{tag}.csv",
                defaultextension=".csv", filetypes=[("CSV 文件", "*.csv"), ("JSON 文件", "*.json")])
            if not target:
                return
            fmt = "json" if target.lower().endswith(".json") else "csv"
            try:
                content, _ctype, _ext = audit.export_events(fmt, dev_id, event_key, since, "")
                Path(target).write_text(content, encoding="utf-8-sig")
            except Exception as exc:  # noqa: BLE001
                show_toast(self.root, f"导出审计日志失败：{exc}", 3600)
                return
            show_toast(self.root, f"已导出审计日志：{target}", 3400)

        def export_anchor():
            def work():
                return audit.create_anchor("manual")
            def done(anchor):
                if not dlg.winfo_exists():
                    return
                anchor = anchor if isinstance(anchor, dict) else {}
                head = str(anchor.get("head") or "")
                count_lbl.configure(text=f"已导出审计锚点：{anchor.get('name', '')}（链头 {head[:16]}"
                                         f"{'…' if len(head) > 16 else ''}，共 {anchor.get('checked', 0)} 条记录）",
                                    fg=C["green_text"])
                show_toast(self.root, f"已导出审计锚点：{anchor.get('name', '')}", 2800)
            def err(exc):
                if dlg.winfo_exists():
                    count_lbl.configure(text=f"导出审计锚点失败：{exc}", fg=C["red_text"])
            self._run_async(work, done, err)

        def clear_log():
            visible_count = len(shown["entries"])
            total_count = shown["total"]
            if not self._confirm("清空远程审计日志",
                                 f"确定清空全部远程审计记录吗？\n（当前筛选共 {total_count} 条、已显示 {visible_count} 条；"
                                 "包括自动轮转出的历史文件，清空后无法恢复，不影响修改方案、操作记录和已导出的报告）"):
                return
            try:
                removed = audit.clear_events()
            except Exception as exc:  # noqa: BLE001
                count_lbl.configure(text=f"清空失败：{exc}", fg=C["red_text"])
                return
            shown["entries"] = []
            shown["total"] = 0
            shown["has_more"] = False
            render_entries()
            count_lbl.configure(text=f"已清空 {removed} 条审计记录（含轮转文件）", fg=C["green_text"])
            show_toast(self.root, f"已清空 {removed} 条远程审计记录")

        def auto_tick():
            try:
                if not dlg.winfo_exists():
                    return
            except Exception:  # noqa: BLE001
                return
            if auto_var.get() and not shown["querying"]:
                refresh()
            try:
                shown["auto_job"] = dlg.after(5000, auto_tick)
            except Exception:  # noqa: BLE001
                pass

        def close_dlg():
            if getattr(self, "_audit_dialog", None) is dlg:
                self._audit_dialog = None
            try:
                if shown.get("auto_job"):
                    dlg.after_cancel(shown["auto_job"])
            except Exception:  # noqa: BLE001
                pass
            try:
                dlg.destroy()
            except Exception:  # noqa: BLE001
                pass

        foot = tk.Frame(body, bg=C["panel"])
        foot.pack(fill="x")
        PillButton(foot, "清空日志", command=clear_log, bg="#ffffff", fg=C["red_text"], hover_bg=C["red_bg"],
                   border=C["border_strong"], font=F(9.0), padx=12, pady=6, radius=10).pack(side="left")
        PillButton(foot, "导出 CSV", command=export_csv, bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                   border=C["border_strong"], font=F(9.0), padx=12, pady=6, radius=10).pack(side="left", padx=(6, 0))
        PillButton(foot, "导出锚点", command=export_anchor, bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                   border=C["border_strong"], font=F(9.0), padx=12, pady=6, radius=10).pack(side="left", padx=(6, 0))
        PillButton(foot, "关闭", command=close_dlg, bg=C["dark"], fg="#ffffff", hover_bg=C["dark_hover"],
                   font=F(9.0, "bold"), padx=16, pady=6, radius=10).pack(side="right")
        event_box.bind("<<ComboboxSelected>>", lambda _e: refresh())
        device_box.bind("<<ComboboxSelected>>", lambda _e: refresh())
        range_box.bind("<<ComboboxSelected>>", lambda _e: refresh())
        dlg.protocol("WM_DELETE_WINDOW", close_dlg)
        dlg.bind("<Escape>", lambda _e: close_dlg())
        try:
            dlg.update_idletasks()
            h = min(max(460, dlg.winfo_reqheight() + 4), self.root.winfo_screenheight() - 100)
            center_window(dlg, 800, h, self.root)
        except Exception:  # noqa: BLE001
            pass
        refresh()
        try:
            shown["auto_job"] = dlg.after(5000, auto_tick)
        except Exception:  # noqa: BLE001
            pass
        return dlg

    # ---- 系统托盘（关闭按钮收纳到通知区域；右键菜单：打开主界面 / 帮助 / 关于 / 退出）
    def _tray_notify(self, title: str, message: str) -> None:
        """系统托盘通知（v3.0.58 第 7 项）：批准执行完成/失败、一键还原完成/失败时提示。"""
        tray = getattr(self, "tray", None)
        if tray is None:
            return
        try:
            tray.notify(str(title or APP_TITLE), str(message or "")[:250])
        except Exception:  # noqa: BLE001
            pass

    # ============================================================ 全局搜索 / 命令面板（Ctrl+K，v3.0.58 第 7 项）
    def _on_ctrl_k(self, event=None):
        try:
            focus = self.root.focus_get()
        except Exception:  # noqa: BLE001
            focus = None
        cur = getattr(self, "_palette_dialog", None)
        open_now = False
        if cur is not None:
            try:
                open_now = bool(cur.winfo_exists())
            except Exception:  # noqa: BLE001
                open_now = False
        if open_now:
            try:
                cur.destroy()
            except Exception:  # noqa: BLE001
                pass
            self._palette_dialog = None
            return "break"
        if isinstance(focus, (tk.Entry, tk.Text, ttk.Entry, ttk.Combobox)):
            return None  # 编辑文本时不抢占 Ctrl+K
        self.open_palette()
        return "break"

    def open_palette(self):
        """全局搜索 / 命令面板：搜索笔记 / 设备 / 操作记录 / 常用工具并跳转。"""
        cur = getattr(self, "_palette_dialog", None)
        if cur is not None:
            try:
                if cur.winfo_exists():
                    cur.lift()
                    cur.focus_force()
                    return cur
            except Exception:  # noqa: BLE001
                pass
            self._palette_dialog = None
        dlg = tk.Toplevel(self.root)
        self._palette_dialog = dlg
        dlg.title("全局搜索（Ctrl+K）")
        dlg.configure(bg=C["panel"])
        dlg.transient(self.root)
        dlg.resizable(False, False)
        center_window(dlg, 660, 480, self.root)
        body = tk.Frame(dlg, bg=C["panel"])
        body.pack(fill="both", expand=True, padx=16, pady=14)
        head = tk.Frame(body, bg=C["panel"])
        head.pack(fill="x")
        tk.Label(head, text="全局搜索", bg=C["panel"], fg=C["text"], font=F(12, "bold")).pack(side="left")
        tk.Label(head, text="Ctrl+K 打开 / 关闭 · ↑↓ 选择 · Enter 打开 · Esc 关闭", bg=C["panel"],
                 fg=C["muted"], font=F(8.2)).pack(side="right")
        entry = tk.Entry(body, bg="#ffffff", fg=C["text"], relief="flat", highlightthickness=1,
                         highlightbackground=C["border"], highlightcolor=C["blue"], font=F(10.5),
                         insertbackground=C["text"])
        entry.pack(fill="x", ipady=6, pady=(8, 8))
        list_box = tk.Frame(body, bg="#ffffff", highlightbackground=C["border"], highlightthickness=1)
        list_box.pack(fill="both", expand=True)
        list_wrap = tk.Frame(list_box, bg="#ffffff")
        list_wrap.pack(fill="both", expand=True, padx=6, pady=6)
        listbox = tk.Listbox(list_wrap, bg="#ffffff", fg=C["text"], font=F(9.0), relief="flat", bd=0,
                             selectbackground=C["blue_bg"], selectforeground=C["text"], activestyle="none",
                             highlightthickness=0, exportselection=False)
        ysb = ttk.Scrollbar(list_wrap, orient="vertical", command=listbox.yview)
        listbox.configure(yscrollcommand=ysb.set)
        listbox.pack(side="left", fill="both", expand=True)
        ysb.pack(side="right", fill="y")
        hint_lbl = tk.Label(body, text="", bg=C["panel"], fg=C["muted"], font=F(8.2), anchor="w")
        hint_lbl.pack(fill="x", pady=(6, 0))
        pstate = {"items": [], "seq": 0, "job": None}

        def close_dlg():
            if getattr(self, "_palette_dialog", None) is dlg:
                self._palette_dialog = None
            try:
                if pstate.get("job"):
                    dlg.after_cancel(pstate["job"])
            except Exception:  # noqa: BLE001
                pass
            try:
                dlg.destroy()
            except Exception:  # noqa: BLE001
                pass

        def activate(idx: int = -1):
            if idx < 0:
                sel = listbox.curselection()
                idx = int(sel[0]) if sel else -1
            items = pstate["items"]
            if idx < 0 or idx >= len(items):
                return
            item = items[idx]
            kind = str(item.get("kind") or "")
            close_dlg()
            try:
                if kind == "note":
                    win = self.open_notes()
                    if win is not None:
                        try:
                            win.refresh_tree()
                            win._open_note(str(item.get("path") or item.get("id") or ""))  # noqa: SLF001
                        except Exception as exc:  # noqa: BLE001
                            show_toast(self.root, f"打开笔记失败：{exc}", 3200)
                elif kind == "device":
                    did = str(item.get("id") or "local")
                    if did != self.active_device_id:
                        self.set_active_device(did)
                        self._on_device_card_click(did)
                elif kind == "fix":
                    self.switch_tab("chat")
                    if not self.right_visible:
                        self.toggle_right_panel()
                    self.switch_right_tab("ops")
                    self.root.after(120, lambda fid=str(item.get("id") or ""): self._scroll_to_op(fid))
                elif kind == "tool":
                    quick_tools.launch_tool(str(item.get("id") or ""))
                    show_toast(self.root, f"已打开：{item.get('title') or ''}", 2200)
            except Exception as exc:  # noqa: BLE001
                show_toast(self.root, f"打开失败：{exc}", 3400)

        def render_groups(groups, query: str):
            pstate["items"] = []
            listbox.delete(0, "end")
            total_shown = 0
            for g in groups or []:
                items = list(g.get("items") or []) if isinstance(g, dict) else []
                if not items:
                    continue
                label = str(g.get("label") or g.get("kind") or "")
                listbox.insert("end", f"── {label} ──")
                listbox.itemconfigure("end", foreground=C["muted"])
                for it in items:
                    pstate["items"].append(it)
                    sub = str(it.get("subtitle") or "")
                    detail = str(it.get("detail") or "")
                    line = f"  {it.get('title') or ''}"
                    if sub:
                        line += f"  ·  {sub}"
                    if detail:
                        line += f"  ·  {detail}"
                    listbox.insert("end", line[:160])
                    total_shown += 1
            if total_shown == 0:
                listbox.insert("end", f"没有找到与「{query}」匹配的笔记、设备、操作记录或常用工具。")
                hint_lbl.configure(text="")
                return
            # 选中第一项结果（跳过分组标题行）
            for i in range(listbox.size()):
                if not str(listbox.get(i)).startswith("── "):
                    listbox.selection_set(i)
                    listbox.activate(i)
                    break
            hint_lbl.configure(text=f"共显示 {total_shown} 条结果（↑↓ 选择 · Enter 打开）")

        def do_search():
            q = str(entry.get() or "").strip()
            pstate["seq"] += 1
            seq = pstate["seq"]
            if not q:
                pstate["items"] = []
                listbox.delete(0, "end")
                hint_lbl.configure(text="输入关键词，同时搜索笔记 / 设备 / 操作记录 / 常用工具")
                return
            def work():
                return global_search.search_all(q, 8)
            def done(res):
                if not dlg.winfo_exists() or seq != pstate["seq"]:
                    return
                res = res if isinstance(res, dict) else {}
                render_groups(res.get("groups") or [], q)
            def err(exc):
                if dlg.winfo_exists() and seq == pstate["seq"]:
                    hint_lbl.configure(text=f"搜索失败：{exc}")
            self._run_async(work, done, err)

        def schedule_search(_e=None):
            if pstate.get("job"):
                try:
                    dlg.after_cancel(pstate["job"])
                except Exception:  # noqa: BLE001
                    pass
            pstate["job"] = dlg.after(160, do_search)

        def move(delta: int):
            n = listbox.size()
            if n <= 0 or not pstate["items"]:
                return "break"
            cur_sel = listbox.curselection()
            idx = int(cur_sel[0]) if cur_sel else 0
            steps = 0
            while steps < n:
                idx = (idx + delta) % n
                if not str(listbox.get(idx)).startswith("── "):
                    break
                steps += 1
            listbox.selection_clear(0, "end")
            listbox.selection_set(idx)
            listbox.activate(idx)
            listbox.see(idx)
            return "break"

        def on_return(_e=None):
            sel = listbox.curselection()
            if not sel:
                return "break"
            row = int(sel[0])
            if str(listbox.get(row)).startswith("── "):
                # 分组标题行：找下一个结果项
                for j in range(row + 1, listbox.size()):
                    if not str(listbox.get(j)).startswith("── "):
                        row = j
                        break
                else:
                    return "break"
            # 行号 → 结果索引
            idx = 0
            for j in range(row):
                if not str(listbox.get(j)).startswith("── "):
                    idx += 1
            activate(idx)
            return "break"

        entry.bind("<KeyRelease>", lambda e: schedule_search() if e.keysym not in ("Up", "Down", "Return", "Escape") else None)
        entry.bind("<Down>", lambda _e: move(1))
        entry.bind("<Up>", lambda _e: move(-1))
        entry.bind("<Return>", on_return)
        entry.bind("<Escape>", lambda _e: close_dlg())
        listbox.bind("<Double-Button-1>", lambda _e: on_return())
        dlg.protocol("WM_DELETE_WINDOW", close_dlg)
        dlg.bind("<Escape>", lambda _e: close_dlg())
        hint_lbl.configure(text="输入关键词，同时搜索笔记 / 设备 / 操作记录 / 常用工具")
        entry.focus_set()
        return dlg

    def _scroll_to_op(self, fix_id: str):
        w = getattr(self, "_op_cards", {}).get(fix_id)
        if w is None:
            try:
                self._render_ops_panel()
                w = getattr(self, "_op_cards", {}).get(fix_id)
            except Exception:  # noqa: BLE001
                w = None
        if w is None:
            return
        try:
            self.rp_ops_scroll.update_idletasks()
            total = max(1, self.rp_ops_scroll.body.winfo_height())
            y = w.winfo_y()
            self.rp_ops_scroll.canvas.yview_moveto(max(0.0, min(1.0, (y - 40) / total)))
        except Exception:  # noqa: BLE001
            pass

    def _init_tray(self):
        try:
            icon = resource_path("build", "app.ico") or resource_path("app.ico")
            tray = TrayIcon(
                tooltip=APP_TITLE,
                icon_path=icon,
                open_text="打开主界面",
                help_text="帮助",
                about_text="关于",
                exit_text="退出",
                on_open=lambda: self._post(self.restore_from_tray),
                on_help=lambda: self._post(self.show_help_dialog),
                on_about=lambda: self._post(self.show_about_dialog),
                on_exit=lambda: self._post(self._tray_exit),
            )
            if tray.start():
                self.tray = tray
            else:
                try:
                    tray.destroy()
                except Exception:  # noqa: BLE001
                    pass
                self.tray = None
        except Exception:  # noqa: BLE001
            self._log_exc()
            self.tray = None
        try:
            self.root.bind("<Destroy>", self._on_root_destroy, add="+")
        except Exception:  # noqa: BLE001
            pass

    def _on_root_destroy(self, event=None):
        try:
            if event is not None and event.widget is not self.root:
                return
        except Exception:  # noqa: BLE001
            pass
        self._closing = True
        cancel_window_timers(self.root)
        self._destroy_tray()

    def _destroy_tray(self):
        t = getattr(self, "tray", None)
        if t is not None:
            self.tray = None
            try:
                t.destroy()
            except Exception:  # noqa: BLE001
                pass

    def on_minimize_to_tray(self):
        """点击窗口关闭按钮：不关闭程序，收纳到系统托盘（任务栏隐藏图标区域）。"""
        if getattr(self, "_closing", False):
            return
        if self.tray is None or not self.tray.is_visible:
            # 托盘图标创建失败（例如资源管理器尚未就绪）时退化为原有退出流程，避免窗口隐藏后无法恢复
            self.on_close()
            return
        try:
            if str(self.root.state()) == "withdrawn":
                return
        except Exception:  # noqa: BLE001
            pass
        try:
            prev = getattr(self.root, "_itexe_toast", None)
            if prev is not None:
                prev.destroy()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.root.withdraw()
        except Exception:  # noqa: BLE001
            try:
                self.root.iconify()
            except Exception:  # noqa: BLE001
                pass
        if not getattr(self, "_tray_hint_shown", False):
            self._tray_hint_shown = True
            try:
                if self.tray is not None:
                    self.tray.notify(APP_TITLE, "已收纳到通知区域，双击托盘图标可重新打开（右键可退出）。")
            except Exception:  # noqa: BLE001
                pass

    def restore_from_tray(self):
        """从系统托盘恢复并激活主窗口。"""
        if getattr(self, "_closing", False):
            return
        try:
            show_window(self.root)
            self.root.focus_force()
        except Exception:  # noqa: BLE001
            try:
                self.root.deiconify()
            except Exception:  # noqa: BLE001
                pass
        # 隐藏期间轮询已暂停：恢复后主动刷新一次设备与修改方案
        self._polls_paused = False
        try:
            self.refresh_fixes(force=True)
        except Exception:  # noqa: BLE001
            pass
        if getattr(self, "devices", None):
            try:
                self.refresh_devices(True)
            except Exception:  # noqa: BLE001
                pass

    def show_about_dialog(self):
        """托盘菜单「关于」：显示版本信息、开发者、联系方式。"""
        return about_help.show_about_dialog(self.root, app_name=APP_TITLE)

    def show_developer_info(self):
        """双击绿底 AI 图标：弹出开发者信息（开发者 / 联系方式两行）。"""
        return about_help.show_developer_info(self.root)

    def show_help_dialog(self):
        """托盘菜单「帮助」：显示常规使用指引。"""
        return about_help.show_help_dialog(self.root, role="controller", app_name=APP_TITLE)

    def _tray_exit(self):
        """托盘菜单「退出」：先恢复窗口（让确认框可见），再走原有退出确认流程。"""
        if getattr(self, "_closing", False):
            return
        self.restore_from_tray()
        # 稍等主窗口重新绘制出来再弹确认框，避免对话框出现在已隐藏的窗口前面
        try:
            self.root.after(120, self.on_close)
        except Exception:  # noqa: BLE001
            self.on_close()

    def on_close(self):
        running = sum(1 for f in self.fixes if f.get("status") == "running" or f.get("rollback_status") == "running")
        if self.busy or running:
            msg = f"当前有正在进行的排查 / 修改 / 还原，退出会中断它们，确定退出「{APP_TITLE}」吗？"
        else:
            msg = f"确定退出「{APP_TITLE}」吗？"
        if not self._confirm("退出", msg):
            return
        self._closing = True
        self._destroy_tray()
        cancel_window_timers(self.root)
        try:
            ssh_win = getattr(self, "_ssh_terminal_win", None)
            if ssh_win is not None:
                ssh_win.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.root.destroy()
        except Exception:  # noqa: BLE001
            pass


def _flat(widgets):
    out = []
    for w in widgets:
        out.append(w)
        try:
            out.extend(w.winfo_children())
        except Exception:  # noqa: BLE001
            pass
    return out


def _ensure_stdio():
    """--windowed 打包后 stdout/stderr 为 None：重定向到 data/desktop.log，便于排查异常。"""
    if sys.stdout is not None and sys.stderr is not None:
        return None
    try:
        stream = open(DATA_DIR / "desktop.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream
        return stream
    except Exception:  # noqa: BLE001
        return None


def main(argv: list[str] | None = None) -> int:
    import argparse
    import ctypes

    _ensure_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=f"{APP_TITLE}（控制端）")
    parser.add_argument("--allow-multi", action="store_true", help="允许同时运行多个实例（测试用）")
    args, _unknown = parser.parse_known_args(argv)

    # 单实例：避免两个窗口同时写同一份 data/ 数据
    if os.environ.get("ITEXE_ALLOW_MULTI") != "1" and not args.allow_multi:
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            ctypes.set_last_error(0)
            handle = kernel32.CreateMutexW(None, 0, "Local\\WindowsAIAssistant_Controller_v1")
            if handle and ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
                root = tk.Tk()
                root.withdraw()
                # 已有实例可能被收纳在系统托盘里：广播唤起它的主窗口（收到消息的托盘窗口会恢复界面）
                broadcast_show_existing()
                messagebox.showinfo(APP_TITLE, f"「{APP_TITLE}」已经在运行中，已为你唤起已打开的窗口。\n如果窗口收纳在任务栏通知区域，也可双击托盘图标恢复。")
                root.destroy()
                return 0
            globals()["_instance_mutex"] = handle
        except Exception:  # noqa: BLE001
            pass

    root = tk.Tk()
    root.withdraw()
    try:
        ControllerApp(root)
    except Exception as exc:  # noqa: BLE001
        try:
            root.withdraw()
            messagebox.showerror(APP_TITLE, f"启动失败：{exc}")
        except Exception:  # noqa: BLE001
            pass
        try:
            root.destroy()
        except Exception:  # noqa: BLE001
            pass
        return 1
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
