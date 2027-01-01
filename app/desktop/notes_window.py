"""Tk 管理端内嵌笔记：类似 SSH 终端的左侧目录树 + 右侧富文本编辑器（有道云笔记风格）。

- 内嵌在主界面「笔记」视图（不再是独立弹窗）；切换页签保留当前笔记与编辑状态；
- 左侧树状目录：不显示默认「我的笔记」根节点，顶层直接展示目录与笔记；全部通过右键菜单新建
  （空白处：新建笔记 / 新建目录；目录：在此新建笔记 / 新建目录 / 删除目录；笔记：打开 / 重命名 / 导出 / 删除笔记）；
- 标题下按钮同处一行：保存 / 加粗 / 代码块 / 文字颜色 / 背景色 / 字号 / 管理（导入导出、标签、历史、回收站、备份、插图与目录收进「管理」菜单）；
  左侧目录栏可点击标题行 ☰ 收起 / 展开；已移除大纲栏；支持 Ctrl+C / Ctrl+X / Ctrl+V 与识别网址（点击直接打开）；
  可 Ctrl+S 保存、粘贴图片（剪贴板注册 PNG / CF_DIBV5 / CF_DIB / CF_BITMAP → PNG 内嵌）并使用右键菜单（剪切 / 复制 / 粘贴 / 全选 / 撤销 / 重做）；
- 点击「代码块」在光标处插入可填写的代码块区域（选中已有代码行时取消代码块）；
- 富文本正文以三端统一的 HTML 片段保存（首行带 notes.RICH_PREFIX 标记），图片以 data URI 内嵌；
  导出为独立 HTML 文档（含图片与格式，图片为 data URI，不受移动影响）。
"""
from __future__ import annotations

import base64
import html
import os
import re
import struct
import sys
import time
import tkinter as tk
import zlib
from html.parser import HTMLParser
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk

from .. import notes
from .theme import (C, F, PillButton, RoundedBox,
                    apply_window_icon, center_window, current_theme, popup_rounded_menu, show_toast, show_window)

RICH_PREFIX = notes.RICH_PREFIX
CODE_FONT = ("Consolas", 10)
DEFAULT_FONT_SIZE = 14
FONT_SIZES = (12, 14, 16, 18, 20, 24, 28)
CODE_PLACEHOLDER = "        "  # 空代码块中的占位空格（序列化时忽略，输入首个字符后自动移除）


def normalize_font_size(value) -> str:
    """把 font-size（如 18px / 13.5pt / 18）规范为 8~72 的整数像素字符串；非法返回空串。"""
    s = str(value or "").strip().lower()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(px|pt)?", s)
    if not m:
        return ""
    try:
        num = float(m.group(1))
    except ValueError:
        return ""
    if (m.group(2) or "px") == "pt":
        num = num * 4.0 / 3.0
    px = int(round(num))
    if px < 8 or px > 72:
        return ""
    return str(px)


def font_size_to_tk_pt(size) -> float:
    """把像素字号换算为 Tk 点字号（96 DPI：1px = 0.75pt）。"""
    px = int(normalize_font_size(size) or DEFAULT_FONT_SIZE)
    return max(6.0, px * 0.75)


def normalize_hex_color(value) -> str:
    """把 #rgb / #rrggbb / rgb(r,g,b) 规范为小写 #rrggbb；非法返回空串。"""
    s = str(value or "").strip().lower()
    if re.fullmatch(r"#[0-9a-f]{6}", s):
        return s
    if re.fullmatch(r"#[0-9a-f]{3}", s):
        return "#" + s[1] + s[1] + s[2] + s[2] + s[3] + s[3]
    m = re.match(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", s)
    if m:
        return "#%02x%02x%02x" % tuple(max(0, min(255, int(x))) for x in m.groups())
    return ""


class _RichHtmlParser(HTMLParser):
    """解析三端统一富文本 HTML 子集：p / pre>code / b / span(style) / br / img(data URI)。

    输出 blocks：("p", runs) 或 ("pre", text)；
    run：("text", text, {"bold": bool, "color": str, "bg": str, "size": str}) 或 ("img", data_uri)。
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list = []
        self.cur_runs: list = []
        self.cur_text: list = []
        self.bold = 0
        self.colors: list[str] = []
        self.bgs: list[str] = []
        self.sizes: list[str] = []
        self.stack: list = []
        self.in_pre = False
        self.pre_buf: list[str] = []
        self.para_open = False

    def _flush_text(self):
        if not self.cur_text:
            return
        text = "".join(self.cur_text)
        self.cur_text = []
        if text:
            self.cur_runs.append(("text", text, {
                "bold": self.bold > 0,
                "color": self.colors[-1] if self.colors else "",
                "bg": self.bgs[-1] if self.bgs else "",
                "size": self.sizes[-1] if self.sizes else "",
            }))

    def _flush_para(self):
        self._flush_text()
        if self.cur_runs or self.para_open:
            self.blocks.append(("p", self.cur_runs))
        self.cur_runs = []
        self.para_open = False

    def handle_starttag(self, tag, attrs):
        tag = str(tag or "").lower()
        a = {str(k).lower(): (v or "") for k, v in attrs}
        if tag == "pre":
            self._flush_para()
            self.in_pre = True
            self.pre_buf = []
        elif tag in ("p", "div", "li", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"):
            if self.in_pre:
                self.pre_buf.append("\n")
            else:
                self._flush_para()
                self.para_open = True
        elif tag in ("b", "strong"):
            self._flush_text()
            self.bold += 1
            self.stack.append(("bold",))
        elif tag in ("span", "font"):
            self._flush_text()
            color = a.get("color", "")
            bg = ""
            size = ""
            bold_added = False
            style = a.get("style", "")
            m = re.search(r"(?:^|;)\s*color\s*:\s*([^;]+)", style, re.I)
            if m:
                color = m.group(1).strip()
            m = re.search(r"(?:^|;)\s*background(?:-color)?\s*:\s*([^;]+)", style, re.I)
            if m:
                bg = m.group(1).strip()
            m = re.search(r"(?:^|;)\s*font-size\s*:\s*([^;]+)", style, re.I)
            if m:
                size = m.group(1).strip()
            m = re.search(r"(?:^|;)\s*font-weight\s*:\s*([^;]+)", style, re.I)
            if m and (m.group(1).strip().lower() == "bold" or (m.group(1).strip().isdigit() and int(m.group(1).strip()) >= 600)):
                self.bold += 1
                bold_added = True
            self.colors.append(normalize_hex_color(color) or (self.colors[-1] if self.colors else ""))
            self.bgs.append(normalize_hex_color(bg) or (self.bgs[-1] if self.bgs else ""))
            self.sizes.append(normalize_font_size(size) or (self.sizes[-1] if self.sizes else ""))
            self.stack.append(("span", bold_added))
        elif tag == "br":
            if self.in_pre:
                self.pre_buf.append("\n")
            else:
                self.cur_text.append("\n")
        elif tag == "img":
            if not self.in_pre:
                src = a.get("src", "")
                if re.match(r"^data:image/[a-z0-9.+-]+;base64,", src, re.I):
                    self._flush_text()
                    self.cur_runs.append(("img", src))

    def handle_endtag(self, tag):
        tag = str(tag or "").lower()
        if tag == "pre":
            text = "".join(self.pre_buf).replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
            self.blocks.append(("pre", text))
            self.in_pre = False
            self.pre_buf = []
        elif tag in ("p", "div", "li", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"):
            if not self.in_pre:
                self._flush_para()
        elif tag in ("b", "strong"):
            self._flush_text()
            if self.stack and self.stack[-1][0] == "bold":
                self.stack.pop()
                self.bold = max(0, self.bold - 1)
        elif tag in ("span", "font"):
            self._flush_text()
            if self.stack and self.stack[-1][0] == "span":
                _k, bold_added = self.stack.pop()
                if bold_added:
                    self.bold = max(0, self.bold - 1)
                if self.colors:
                    self.colors.pop()
                if self.bgs:
                    self.bgs.pop()
                if self.sizes:
                    self.sizes.pop()

    def handle_data(self, data):
        if not data:
            return
        if self.in_pre:
            self.pre_buf.append(data)
        else:
            self.cur_text.append(data)

    def finish(self):
        self._flush_para()
        if self.in_pre and self.pre_buf:
            self.blocks.append(("pre", "".join(self.pre_buf).rstrip("\n")))
            self.pre_buf = []
        return self.blocks


def parse_rich_html(fragment: str) -> list:
    parser = _RichHtmlParser()
    try:
        parser.feed(str(fragment or ""))
        parser.close()
    except Exception:  # noqa: BLE001
        pass
    return parser.finish()


def plain_to_html(text: str) -> str:
    s = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    if not s:
        return ""
    return "".join("<p>" + (html.escape(ln, quote=False) if ln else "<br>") + "</p>" for ln in s.split("\n"))


# ---------------------------------------------------------------- 剪贴板图片（CF_DIB → PNG，纯标准库）
def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def encode_png(width: int, height: int, rgb_rows: bytes) -> bytes:
    return (b"\x89PNG\r\n\x1a\n"
            + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + _png_chunk(b"IDAT", zlib.compress(rgb_rows, 6))
            + _png_chunk(b"IEND", b""))


def dib_to_png(dib: bytes):
    """把 Windows 剪贴板 CF_DIB（24/32 位未压缩位图）转为 PNG 字节；不支持返回 None。"""
    if not dib or len(dib) < 40:
        return None
    try:
        hdr_size, w, h, _planes, bpp, comp = struct.unpack_from("<IiiHHI", dib, 0)
    except struct.error:
        return None
    if w <= 0 or h == 0 or bpp not in (24, 32) or comp != 0:
        return None
    top_down = h < 0
    h = abs(h)
    if w > 8000 or h > 8000 or w * h > 40_000_000:
        return None
    stride = ((w * bpp + 31) // 32) * 4
    body = dib[hdr_size:]
    if len(body) < stride * h:
        return None
    rows = []
    for y in range(h):
        sy = y if top_down else h - 1 - y
        row = body[sy * stride: sy * stride + w * (bpp // 8)]
        px = bytearray(w * 3)
        if bpp == 24:
            px[0::3] = row[2::3]
            px[1::3] = row[1::3]
            px[2::3] = row[0::3]
        else:
            px[0::3] = row[2::4]
            px[1::3] = row[1::4]
            px[2::3] = row[0::4]
        rows.append(b"\x00" + bytes(px))
    return encode_png(w, h, b"".join(rows))


def png_size(png: bytes):
    if not png or len(png) < 24 or png[:8] != b"\x89PNG\r\n\x1a\n":
        return 0, 0
    try:
        w, h = struct.unpack_from(">II", png, 16)
        return int(w), int(h)
    except struct.error:
        return 0, 0


def _clipboard_image_png_legacy():
    """旧版兜底：仅读取 CF_DIB(24/32 位未压缩) 位图并转 PNG。"""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes as wt

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32.IsClipboardFormatAvailable.argtypes = [wt.UINT]
        user32.IsClipboardFormatAvailable.restype = wt.BOOL
        user32.OpenClipboard.argtypes = [wt.HWND]
        user32.OpenClipboard.restype = wt.BOOL
        user32.GetClipboardData.argtypes = [wt.UINT]
        user32.GetClipboardData.restype = ctypes.c_void_p
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = wt.BOOL
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = wt.BOOL
        kernel32.GlobalSize.argtypes = [ctypes.c_void_p]
        kernel32.GlobalSize.restype = ctypes.c_size_t
        cf_dib = 8
        if not user32.IsClipboardFormatAvailable(cf_dib):
            return None
        opened = False
        for _ in range(5):
            if user32.OpenClipboard(None):
                opened = True
                break
            time.sleep(0.03)
        if not opened:
            return None
        try:
            handle = user32.GetClipboardData(cf_dib)
            if not handle:
                return None
            size = int(kernel32.GlobalSize(handle))
            ptr = kernel32.GlobalLock(handle)
            if not ptr or size < 40:
                return None
            try:
                raw = ctypes.string_at(ptr, size)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()
        return dib_to_png(raw)
    except Exception:  # noqa: BLE001
        return None


def clipboard_image_info() -> dict:
    """读取剪贴板图片（优先复用桌面端 clipboard_image：PNG / DIBV5 / DIB / CF_BITMAP 全格式）。"""
    if sys.platform != "win32":
        return {"png": None, "error": ""}
    try:
        from .clipboard_image import read_clipboard_image
        info = read_clipboard_image() or {}
        png = info.get("png")
        if png:
            return {"png": png, "error": ""}
        err = str(info.get("error") or "")
        if err:
            return {"png": None, "error": err}
    except Exception:  # noqa: BLE001
        pass
    legacy = _clipboard_image_png_legacy()
    return {"png": legacy, "error": ""}


def clipboard_image_png():
    """读取 Windows 剪贴板中的图片并转成 PNG 字节；无图片或失败返回 None。"""
    return clipboard_image_info().get("png")


class NotesWindow:
    """本地笔记面板（data/notes）：目录树右键新建、富文本编辑保存、导出 HTML 与格式工具栏。"""

    def __init__(self, controller, parent=None):
        self.controller = controller
        self.root = controller.root
        self.folders: list[str] = []
        self.notes: list[dict] = []
        self.formats: list[dict] = []
        self.current_dir = ""
        self.current_path = ""
        self.dirty = False
        self.closed = False
        self._loading_editor = False
        self._syncing_tree = False
        self._collapsed: set[str] = set()
        self._nodes: dict[str, dict] = {}
        self._menu_popup = None
        self._color_tags: set[str] = set()
        self._size_tags: set[str] = set()
        self._code_typing_line: int | None = None
        self._rich_photos: list = []
        self._rich_image_uris: dict[str, str] = {}
        self.current_tags: list[str] = []
        self.all_tags: list[str] = []
        self.recent: list[str] = []
        self.search_query = ""
        self.tag_filter = ""
        self._search_job = None
        self._suppress_search = False
        self._auto_job = None
        self._link_job = None
        self._draft_job = None
        self._auto_saved_at = ""
        self._side_collapsed = False

        self.embedded = parent is not None
        if self.embedded:
            self.win = tk.Frame(parent, bg=C["bg"])
            self.host = self.win.winfo_toplevel()
        else:
            self.win = tk.Toplevel(self.root)
            self.win.withdraw()
            self.win.title("笔记")
            self.win.configure(bg=C["bg"])
            self.win.minsize(820, 540)
            apply_window_icon(self.win)
            try:
                self.win.transient(self.root)
            except Exception:  # noqa: BLE001
                pass
            self.host = self.win
        self._build()
        if not self.embedded:
            self.win.protocol("WM_DELETE_WINDOW", self.close)
            center_window(self.win, 1040, 680, self.root)
            show_window(self.win)
            try:
                self.win.lift()
                self.win.focus_force()
            except Exception:  # noqa: BLE001
                pass
        self.win.bind("<Destroy>", self._on_destroy, add="+")
        self.refresh_tree()
        self._update_header()
        self._update_controls()

    # ------------------------------------------------------------------ UI
    def _build(self):
        bg = C["bg"]
        outer = tk.Frame(self.win, bg=bg)
        outer.pack(fill="both", expand=True, padx=14, pady=(10, 12))

        body = tk.Frame(outer, bg=bg)
        body.pack(fill="both", expand=True)
        self._body_frame = body

        # ---- 左侧栏：类似 SSH 终端左侧栏的目录树（无默认「我的笔记」根节点，全部右键新建；可点击 ☰ 收起/展开）
        left_box = RoundedBox(body, bg=C["panel"], border=C["border"], radius=14, inset=6)
        left_box.configure(width=240)
        left_box.pack_propagate(False)
        left_box.pack(side="left", fill="y")
        self.left_card = left_box
        left = left_box.body

        search_wrap = tk.Frame(left, bg=C["panel"])
        search_wrap.pack(fill="x", padx=8, pady=(8, 0))
        self.search_var = tk.StringVar(value="")
        self.search_entry = tk.Entry(search_wrap, textvariable=self.search_var, relief="flat", bd=0,
                                     highlightthickness=1, highlightbackground=C["border"],
                                     highlightcolor=C["green"], bg="#ffffff", fg=C["text"],
                                     insertbackground=C["text"], font=F(8.8))
        self.search_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.recent_btn = tk.Button(search_wrap, text="最近", command=self.open_recent_menu,
                                    relief="flat", bd=0, bg="#ffffff", fg=C["text2"],
                                    activebackground=C["hover"], activeforeground=C["text"],
                                    highlightthickness=1, highlightbackground=C["border"],
                                    font=F(8.2), padx=6, pady=3, cursor="hand2")
        self.recent_btn.pack(side="left", padx=(5, 0))
        self.search_var.trace_add("write", lambda *_a: self._schedule_search())
        self.search_entry.bind("<Escape>", lambda _e: (self.clear_search(), "break")[1])
        self.search_entry.bind("<Return>", lambda _e: (self._apply_search_filter(), "break")[1])

        tree_wrap = tk.Frame(left, bg="#ffffff")
        tree_wrap.pack(fill="both", expand=True, padx=8, pady=8)
        try:
            style = ttk.Style(self.win)
            style.configure("NotesTree.Treeview", rowheight=28, font=F(8.9), background="#ffffff",
                            fieldbackground="#ffffff", foreground=C["text"], borderwidth=0)
            style.map("NotesTree.Treeview", background=[("selected", C["selected"])],
                      foreground=[("selected", C["text"])])
        except Exception:  # noqa: BLE001
            pass
        self.tree = ttk.Treeview(tree_wrap, show="tree", selectmode="browse", style="NotesTree.Treeview")
        self.tree.column("#0", width=188, minwidth=120, stretch=True)
        try:
            self.tree.tag_configure("folder", foreground=C["text2"], font=F(8.9, "bold"))
            self.tree.tag_configure("note", foreground=C["text"], font=F(8.9))
        except Exception:  # noqa: BLE001
            pass
        try:
            from .ssh_terminal import SlimScrollBar
            tree_scroll = SlimScrollBar(tree_wrap, command=self.tree.yview, bg="#ffffff",
                                        thumb="#cdd9d3", thumb_hover="#96ac9f", track="#e9efec")
        except Exception:  # noqa: BLE001
            tree_scroll = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        tree_scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Button-1>", self._on_tree_click)
        self.tree.bind("<Button-3>", self._on_tree_menu)
        self.tree.bind("<Control-s>", self._on_ctrl_s)
        self.tree.bind("<Control-S>", self._on_ctrl_s)

        # ---- 右侧：标题 + 标题下同一行按钮（保存/导出/打开目录/加粗/代码块/文字颜色/背景色/字号）+ 白色编辑页面
        right_box = RoundedBox(body, bg=C["panel"], border=C["border"], radius=14, inset=6)
        right_box.pack(side="left", fill="both", expand=True, padx=(10, 0))
        self.right_card = right_box
        right = right_box.body
        right_in = tk.Frame(right, bg=C["panel"])
        right_in.pack(fill="both", expand=True, padx=10, pady=8)

        # v3.0.45：侧栏收起 / 展开按钮与 SSH 终端主机栏同款（34px 紧凑「☰」按钮，不再出现过窄样式）
        title_row = tk.Frame(right_in, bg=C["panel"])
        title_row.pack(fill="x", pady=(2, 6))
        self.side_toggle_btn = PillButton(title_row, "☰", command=self.toggle_side, bg="#ffffff", fg=C["text2"],
                                          hover_bg=C["hover"], border=C["border"], font=F(10, "bold"),
                                          padx=4, pady=3, width=34, radius=10)
        self.side_toggle_btn.pack(side="left", padx=(0, 6))
        self.title_lbl = tk.Label(title_row, text="", bg=C["panel"], fg=C["text"], font=F(13.0, "bold"),
                                  anchor="w")
        self.title_lbl.pack(side="left", fill="x", expand=True)
        self.dirty_lbl = tk.Label(title_row, text="", bg=C["panel"], fg=C["muted"], font=F(8.4, "bold"))
        self.dirty_lbl.pack(side="right")
        self.tags_lbl = tk.Label(title_row, text="", bg=C["panel"], fg=C["green_text"], font=F(8.2))
        self.tags_lbl.pack(side="right", padx=(0, 8))

        tools = tk.Frame(right_in, bg=C["panel"])
        tools.pack(fill="x", pady=(0, 6))
        self.tools_row = tools
        self.fmt_bar = tools

        def tool(text, cmd, primary=False, width=None, parent=None):
            parent = parent or tools
            if primary:
                b = PillButton(parent, text, command=cmd, bg=C["dark"], fg="#ffffff",
                               hover_bg=C["dark_hover"], font=F(8.0, "bold"), padx=5, pady=3,
                               width=width, radius=9)
            else:
                b = PillButton(parent, text, command=cmd, bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                               border=C["border"], font=F(8.0), padx=5, pady=3, width=width, radius=9)
            b.pack(side="left", padx=(0, 4))
            return b

        # v3.0.44：标题下仅保留文本编辑类按钮（同一行）+「管理」菜单；导入导出/标签/历史/回收站/备份/插图/目录收进管理菜单
        self.save_btn = tool("保存", self.save, primary=True)
        self.bold_btn = tool("加粗", self.toggle_bold)
        self.code_btn = tool("代码块", self.toggle_code_block)
        self.color_btn = tool("文字颜色", self.apply_text_color)
        self.bg_btn = tool("背景色", self.apply_bg_color)
        self.size_btn = tool("字号", self.open_font_size_menu)
        self.manage_btn = tool("管理 ▼", self.open_manage_menu)

        # 兼容旧属性（不在主工具栏显示；通过「管理」菜单调用）
        extra = tk.Frame(right_in, bg=C["panel"])
        self.extra_row = extra
        self.export_btn = PillButton(extra, "导出", command=self.export_note, bg="#ffffff", fg=C["text2"],
                                     hover_bg=C["hover"], border=C["border"], font=F(8.0), padx=5, pady=3, radius=9)
        self.open_dir_btn = PillButton(extra, "打开目录", command=self.open_notes_directory, bg="#ffffff",
                                       fg=C["text2"], hover_bg=C["hover"], border=C["border"], font=F(8.0),
                                       padx=5, pady=3, radius=9)

        def extra_tool(text, cmd):
            b = PillButton(extra, text, command=cmd, bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                           border=C["border"], font=F(7.6), padx=5, pady=2, radius=8)
            b.pack(side="left", padx=(0, 4))
            return b

        self.import_btn = extra_tool("导入", self.import_markdown)
        self.export_md_btn = extra_tool("导出MD", self.export_markdown)
        self.tag_btn = extra_tool("标签", self.edit_tags)
        self.filter_tag_btn = extra_tool("筛标签", self.filter_by_tag)
        self.history_btn = extra_tool("历史", self.open_history)
        self.trash_btn = extra_tool("回收站", self.open_trash)
        self.backup_btn = extra_tool("备份", self.backup_notes)
        self.insert_image_btn = extra_tool("插图", self.insert_image_dialog)

        editor_box = RoundedBox(right_in, bg="#ffffff", border=C["border"], radius=12, inset=6, autoheight=False)
        editor_box.pack(fill="both", expand=True)
        editor_area = tk.Frame(editor_box.body, bg="#ffffff")
        editor_area.pack(fill="both", expand=True)
        editor_in = tk.Frame(editor_area, bg="#ffffff")
        editor_in.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        # v3.0.44：移除笔记大纲栏，编辑区占满右侧
        self.editor = tk.Text(
            editor_in, wrap="word", undo=True, maxundo=200, autoseparators=True, bd=0, highlightthickness=0,
            padx=16, pady=14, bg="#ffffff", fg=C["text"], insertbackground=C["text"],
            selectbackground=C["select_bg"], selectforeground=C["text"], font=F(10.2),
            spacing1=2, spacing3=3, state="disabled")
        try:
            self.editor.tag_configure("b", font=F(10.2, "bold"))
            self.editor.tag_configure("code", font=CODE_FONT, background=C["code_bg"],
                                      lmargin1=10, lmargin2=10, rmargin=8, spacing1=2, spacing3=2)
            self.editor.tag_configure("code_ph", background=C["code_bg"])
            self.editor.tag_configure("link", foreground=C["blue_text"], underline=True)
        except Exception:  # noqa: BLE001
            pass
        try:
            from .ssh_terminal import SlimScrollBar
            editor_sb = SlimScrollBar(editor_in, command=self.editor.yview, bg="#ffffff",
                                      thumb="#cdd9d3", thumb_hover="#96ac9f", track="#e9efec")
        except Exception:  # noqa: BLE001
            editor_sb = ttk.Scrollbar(editor_in, orient="vertical", command=self.editor.yview)
        self.editor.configure(yscrollcommand=editor_sb.set)
        editor_sb.pack(side="right", fill="y")
        self.editor.pack(side="left", fill="both", expand=True)
        self.editor.bind("<<Modified>>", self._on_editor_modified)
        self.editor.bind("<Control-a>", self._on_ctrl_a)
        self.editor.bind("<Control-A>", self._on_ctrl_a)
        self.editor.bind("<Control-s>", self._on_ctrl_s)
        self.editor.bind("<Control-S>", self._on_ctrl_s)
        self.editor.bind("<Control-v>", self._on_ctrl_v)
        self.editor.bind("<Control-V>", self._on_ctrl_v)
        self.editor.bind("<Control-c>", self._on_ctrl_c)
        self.editor.bind("<Control-C>", self._on_ctrl_c)
        self.editor.bind("<Control-x>", self._on_ctrl_x)
        self.editor.bind("<Control-X>", self._on_ctrl_x)
        self.editor.bind("<Control-Insert>", self._on_ctrl_c)
        self.editor.bind("<Shift-Insert>", self._on_ctrl_v)
        self.editor.bind("<Control-Shift-V>", self._on_ctrl_shift_v)
        self.editor.bind("<Control-Shift-v>", self._on_ctrl_shift_v)
        # v3.0.45：补齐常用 Ctrl 组合（加粗 / 撤销 / 重做 / 按词移动与选择 / 按词删除）
        self.editor.bind("<Control-b>", self._on_ctrl_b)
        self.editor.bind("<Control-B>", self._on_ctrl_b)
        self.editor.bind("<Control-z>", self._on_ctrl_z)
        self.editor.bind("<Control-Z>", self._on_ctrl_z)
        self.editor.bind("<Control-y>", self._on_ctrl_y)
        self.editor.bind("<Control-Y>", self._on_ctrl_y)
        self.editor.bind("<Control-Shift-Z>", self._on_ctrl_y)
        self.editor.bind("<Control-Shift-z>", self._on_ctrl_y)
        self.editor.bind("<Control-Left>", self._on_ctrl_left)
        self.editor.bind("<Control-Right>", self._on_ctrl_right)
        self.editor.bind("<Control-Shift-Left>", self._on_ctrl_shift_left)
        self.editor.bind("<Control-Shift-Right>", self._on_ctrl_shift_right)
        self.editor.bind("<Control-BackSpace>", self._on_ctrl_backspace)
        self.editor.bind("<Control-Delete>", self._on_ctrl_delete)
        self.editor.bind("<Tab>", self._on_editor_tab)
        self.editor.bind("<Shift-Tab>", self._on_editor_tab)
        try:
            self.editor.bind("<ISO_Left_Tab>", self._on_editor_tab)
        except Exception:  # noqa: BLE001
            pass
        self.editor.bind("<<Selection>>", lambda _e: self._update_toolbar_state(), add="+")
        self.editor.bind("<KeyRelease>", self._on_editor_key_release, add="+")
        self.editor.bind("<Button-1>", self._on_editor_click, add="+")
        self.editor.bind("<Return>", self._on_editor_return)
        self.editor.bind("<KP_Enter>", self._on_editor_return)
        self.editor.bind("<Button-3>", self._show_editor_menu)
        self._build_editor_menu()

    def _build_editor_menu(self):
        self.editor_menu = tk.Menu(self.host, tearoff=0, bg="#ffffff", fg=C["text"],
                                   activebackground=C["select_bg"], activeforeground=C["text"],
                                   bd=1, relief="solid")
        self.editor_menu.add_command(label="加粗", command=self.toggle_bold)
        self.editor_menu.add_command(label="代码块", command=self.toggle_code_block)
        self.editor_menu.add_command(label="文字颜色…", command=self.apply_text_color)
        self.editor_menu.add_command(label="背景色…", command=self.apply_bg_color)
        self.editor_menu.add_command(label="字号", command=self.open_font_size_menu)
        self.editor_menu.add_separator()
        self.editor_menu.add_command(label="撤销", command=self.undo_edit)
        self.editor_menu.add_command(label="重做", command=self.redo_edit)
        self.editor_menu.add_separator()
        self.editor_menu.add_command(label="剪切", command=self.cut_selection)
        self.editor_menu.add_command(label="复制", command=self.copy_selection)
        self.editor_menu.add_command(label="粘贴", command=self.paste_clipboard)
        self.editor_menu.add_command(label="粘贴为纯文本", command=self.paste_plain_text)
        self.editor_menu.add_command(label="打开网址", command=self.open_link_at_cursor)
        self.editor_menu.add_command(label="粘贴图片", command=self.paste_clipboard)
        self.editor_menu.add_command(label="插入图片…", command=self.insert_image_dialog)
        self.editor_menu.add_separator()
        self.editor_menu.add_command(label="全选", command=self.select_all)

    def _show_editor_menu(self, event):
        try:
            self.editor.focus_set()
            self.editor_menu.tk_popup(event.x_root, event.y_root)
        except Exception:  # noqa: BLE001
            pass
        finally:
            try:
                self.editor_menu.grab_release()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ 数据刷新 / 目录树
    def _note_items_by_dir(self, items: list[dict] | None = None) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for n in (self.notes if items is None else items):
            out.setdefault(str(n.get("dir") or ""), []).append(n)
        for lst in out.values():
            lst.sort(key=lambda n: str(n.get("name") or "").lower())
        return out

    def _search_active(self) -> bool:
        return bool(str(self.search_query or "").strip() or str(self.tag_filter or "").strip())

    def _filtered_notes(self) -> list[dict]:
        if not self._search_active():
            return list(self.notes)
        try:
            data = notes.search_notes(self.search_query, self.tag_filter)
        except Exception:  # noqa: BLE001
            return []
        return list(data.get("results") or [])

    def _subfolders_map(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for f in sorted(self.folders, key=lambda x: x.lower()):
            parent = f.rsplit("/", 1)[0] if "/" in f else ""
            out.setdefault(parent, []).append(f)
        return out

    def _node_iid_for_path(self, path: str) -> str:
        for iid, node in self._nodes.items():
            if node.get("kind") == "note" and node.get("path") == path:
                return iid
        return ""

    def _node_iid_for_dir(self, dir_name: str) -> str:
        d = str(dir_name or "")
        return ("dir:" + d) if d else ""

    def _rebuild_tree(self, select_path: str | None = None, select_dir: str | None = None):
        tree = self.tree
        self._syncing_tree = True
        try:
            tree.delete(*tree.get_children())
            self._nodes = {}
            search_active = self._search_active()
            visible_notes = self._filtered_notes()
            notes_by_dir = self._note_items_by_dir(visible_notes)
            subfolders = self._subfolders_map()

            def add_note(parent_iid: str, n: dict, dir_name: str, search_hit: bool = False):
                path = str(n.get("path") or "")
                if not path:
                    return
                niid = "note:" + path
                label = "📄 " + str(n.get("name") or path)
                if search_hit:
                    tag_txt = " ".join("#" + str(t) for t in (n.get("tags") or []))
                    if tag_txt:
                        label += "  " + tag_txt
                tree.insert(parent_iid, "end", iid=niid, text=label, tags=("note",))
                self._nodes[niid] = {"kind": "note", "path": path, "dir": dir_name}

            if search_active:
                for n in visible_notes:
                    add_note("", n, str(n.get("dir") or ""), search_hit=True)
                target = self._node_iid_for_path(select_path or self.current_path) if (select_path or self.current_path) else ""
                if target and tree.exists(target):
                    tree.selection_set(target)
                    tree.focus(target)
                    tree.see(target)
                return

            def add_folder(parent_iid: str, dir_name: str, label: str):
                iid = "dir:" + dir_name
                opened = dir_name not in self._collapsed
                tree.insert(parent_iid, "end", iid=iid, text="📁 " + label, open=opened, tags=("folder",))
                self._nodes[iid] = {"kind": "folder", "dir": dir_name}
                if not opened:
                    return
                for sub in subfolders.get(dir_name, []):
                    add_folder(iid, sub, sub.rsplit("/", 1)[-1])
                for n in notes_by_dir.get(dir_name, []):
                    add_note(iid, n, dir_name)

            # v3.0.40：不显示默认「我的笔记」根节点，顶层直接展示目录与笔记
            for sub in subfolders.get("", []):
                add_folder("", sub, sub.rsplit("/", 1)[-1])
            for n in notes_by_dir.get("", []):
                add_note("", n, "")
            target = ""
            if select_path:
                target = self._node_iid_for_path(select_path)
            elif select_dir:
                target = self._node_iid_for_dir(select_dir)
            if not target and self.current_path:
                target = self._node_iid_for_path(self.current_path)
            if target and tree.exists(target):
                tree.selection_set(target)
                tree.focus(target)
                tree.see(target)
        except Exception:  # noqa: BLE001
            pass
        finally:
            self._syncing_tree = False

    def refresh_tree(self, dir_to_select: str | None = None, path_to_select: str | None = None):
        try:
            data = notes.list_notes()
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"读取笔记列表失败：{exc}", 3600)
            return
        self.folders = list(data.get("folders") or [])
        self.notes = list(data.get("notes") or [])
        self.formats = list(data.get("formats") or [])
        self.all_tags = list(data.get("all_tags") or [])
        self.recent = list(data.get("recent") or [])
        if dir_to_select is not None:
            self.current_dir = str(dir_to_select or "")
        if self.current_dir and self.current_dir not in self.folders:
            self.current_dir = ""
        self._rebuild_tree(select_path=path_to_select, select_dir=None if path_to_select else dir_to_select)
        self._update_header()
        self._update_controls()

    def _schedule_search(self):
        if self._suppress_search:
            return
        if self._search_job is not None:
            try:
                self.root.after_cancel(self._search_job)
            except Exception:  # noqa: BLE001
                pass
        self._search_job = self.root.after(220, self._apply_search_filter)

    def _apply_search_filter(self):
        self._search_job = None
        self.search_query = str(self.search_var.get() or "").strip() if hasattr(self, "search_var") else ""
        self._rebuild_tree(select_path=self.current_path or None,
                           select_dir=None if self._search_active() else self.current_dir)
        self._update_header()

    def clear_search(self):
        self._suppress_search = True
        try:
            if hasattr(self, "search_var"):
                self.search_var.set("")
        finally:
            self._suppress_search = False
        self.search_query = ""
        self.tag_filter = ""
        self._apply_search_filter()
        return True

    def open_recent_menu(self):
        paths = [p for p in (self.recent or []) if p]
        if not paths:
            show_toast(self.host, "暂无最近打开的笔记", 2200)
            return False
        menu = tk.Menu(self.host, tearoff=0, bg="#ffffff", fg=C["text"],
                       activebackground=C["select_bg"], activeforeground=C["text"], bd=1, relief="solid")
        names = {str(n.get("path") or ""): str(n.get("name") or "") for n in self.notes}
        for p in paths[:12]:
            label = names.get(p) or p.rsplit("/", 1)[-1]
            menu.add_command(label="📄 " + label, command=lambda q=p: self._menu_open_note(q))
        try:
            x = self.recent_btn.winfo_rootx()
            y = self.recent_btn.winfo_rooty() + self.recent_btn.winfo_height()
            menu.tk_popup(x, y)
        finally:
            try:
                menu.grab_release()
            except Exception:  # noqa: BLE001
                pass
        return True

    def _set_tag_filter(self, tag: str, toggle: bool = False):
        new = str(tag or "").strip()
        if toggle and new and str(self.tag_filter or "").lower() == new.lower():
            new = ""
        self.tag_filter = new
        self._apply_search_filter()

    def filter_by_tag(self):
        tags = list(self.all_tags or [])
        if not tags and not self.tag_filter:
            show_toast(self.host, "暂无标签：打开一篇笔记后使用「标签」按钮添加", 2600)
            return False
        menu = tk.Menu(self.host, tearoff=0, bg="#ffffff", fg=C["text"],
                       activebackground=C["select_bg"], activeforeground=C["text"], bd=1, relief="solid")
        menu.add_command(label="全部标签", command=lambda: self._set_tag_filter(""))
        for tag in tags:
            checked = bool(self.tag_filter) and str(self.tag_filter).lower() == str(tag).lower()
            menu.add_command(label=("✓ #" if checked else "#") + str(tag),
                             command=lambda t=tag: self._set_tag_filter(t, toggle=True))
        try:
            x = self.filter_tag_btn.winfo_rootx()
            y = self.filter_tag_btn.winfo_rooty() + self.filter_tag_btn.winfo_height()
            menu.tk_popup(x, y)
        finally:
            try:
                menu.grab_release()
            except Exception:  # noqa: BLE001
                pass
        return True

    # ------------------------------------------------------------------ 目录树交互 / 右键菜单
    def _on_tree_click(self, event):
        tree = self.tree
        try:
            iid = tree.identify_row(event.y)
        except Exception:  # noqa: BLE001
            iid = ""
        node = self._nodes.get(iid) if iid else None
        if node is None:
            try:
                self.current_dir = ""
                tree.selection_remove(tree.selection())
            except Exception:  # noqa: BLE001
                pass
            self._update_controls()
            return "break"
        if node.get("kind") == "folder":
            d = str(node.get("dir") or "")
            try:
                region = tree.identify_region(event.x, event.y)
            except Exception:  # noqa: BLE001
                region = ""
            if region != "indicator":
                if d in self._collapsed:
                    self._collapsed.discard(d)
                else:
                    self._collapsed.add(d)
                self._rebuild_tree(select_dir=d)
            self.current_dir = d
            self._update_controls()
            return "break"
        if node.get("kind") == "note":
            path = str(node.get("path") or "")
            if not path:
                return "break"
            if path != self.current_path and not self._confirm_save_changes():
                return "break"
            self._open_note(path)
            return "break"
        return "break"

    def _tree_menu_items(self, iid: str) -> list:
        node = self._nodes.get(iid) if iid else None
        items: list = []
        if node is None:
            # 空白区域：在根目录（data/notes）新建
            items.append({"label": "新建笔记", "icon": "add",
                          "command": lambda: self.new_note("")})
            items.append({"label": "新建目录", "icon": "folder-plus",
                          "command": lambda: self.new_folder("")})
            return items
        kind = str(node.get("kind") or "")
        if kind == "folder":
            d = str(node.get("dir") or "")
            items.append({"label": "在此新建笔记", "icon": "add",
                          "command": lambda x=d: self.new_note(x)})
            items.append({"label": "新建目录", "icon": "folder-plus",
                          "command": lambda x=d: self.new_folder(x)})
            items.append({"label": "重命名目录", "icon": "rename",
                          "command": lambda x=d: self.rename_folder(x)})
            items.append("sep")
            items.append({"label": "删除目录", "icon": "delete", "danger": True,
                          "command": lambda x=d: self.delete_folder(x)})
            return items
        if kind == "note":
            path = str(node.get("path") or "")
            items.append({"label": "打开", "icon": "edit",
                          "command": lambda p=path: self._menu_open_note(p)})
            items.append({"label": "重命名", "icon": "rename",
                          "command": lambda p=path: self.rename_note(p)})
            items.append({"label": "导出", "icon": "export",
                          "command": lambda p=path: self.export_note(p)})
            items.append("sep")
            items.append({"label": "删除笔记", "icon": "delete", "danger": True,
                          "command": lambda p=path: self.delete_note(p)})
        return items

    def _tree_menu_labels(self, iid: str) -> list[str]:
        return [str(it["label"]) for it in self._tree_menu_items(iid) if isinstance(it, dict)]

    def _popup_tree_menu(self, iid: str, x_root: int, y_root: int):
        items = self._tree_menu_items(iid)
        menu = popup_rounded_menu(self.host, int(x_root), int(y_root), items, width=210,
                                  on_close=lambda: setattr(self, "_menu_popup", None))
        self._menu_popup = menu
        return menu

    def _on_tree_menu(self, event):
        tree = self.tree
        try:
            iid = tree.identify_row(event.y)
        except Exception:  # noqa: BLE001
            iid = ""
        if iid and iid in self._nodes:
            try:
                tree.selection_set(iid)
                tree.focus(iid)
            except Exception:  # noqa: BLE001
                pass
            node = self._nodes.get(iid) or {}
            if node.get("kind") == "folder":
                self.current_dir = str(node.get("dir") or "")
        else:
            iid = ""
        self._popup_tree_menu(iid, event.x_root, event.y_root)
        return "break"

    def _menu_open_note(self, path: str):
        if not path:
            return False
        if path != self.current_path and not self._confirm_save_changes():
            return False
        return self._open_note(path)

    # ------------------------------------------------------------------ 编辑器 / 标题
    def _update_header(self):
        text = self.current_path.rsplit("/", 1)[-1] if self.current_path else ""
        try:
            self.title_lbl.configure(text=text, fg=C["text"] if text else C["muted"])
            if self.dirty:
                self.dirty_lbl.configure(text="● 未保存", fg=C["amber_text"])
            elif self.current_path:
                saved = "已保存" + (" · 自动保存 " + self._auto_saved_at if self._auto_saved_at else "")
                self.dirty_lbl.configure(text=saved, fg=C["faint"])
            else:
                self.dirty_lbl.configure(text="", fg=C["faint"])
            tags = self.current_tags if self.current_path else []
            self.tags_lbl.configure(text=(" ".join("#" + str(t) for t in tags) if tags else ""))
        except Exception:  # noqa: BLE001
            pass

    def _update_controls(self):
        has_note = bool(self.current_path)
        for btn in (getattr(self, "save_btn", None), getattr(self, "export_btn", None),
                    getattr(self, "bold_btn", None), getattr(self, "code_btn", None),
                    getattr(self, "color_btn", None), getattr(self, "bg_btn", None),
                    getattr(self, "size_btn", None), getattr(self, "export_md_btn", None),
                    getattr(self, "tag_btn", None)):
            if btn is not None:
                try:
                    btn.set_disabled(not has_note)
                except Exception:  # noqa: BLE001
                    pass

    def _cancel_auto_save(self):
        if self._auto_job is not None:
            try:
                self.root.after_cancel(self._auto_job)
            except Exception:  # noqa: BLE001
                pass
            self._auto_job = None

    def _schedule_auto_save(self):
        self._cancel_auto_save()
        if self.closed or not self.current_path or not self.dirty:
            return
        self._auto_job = self.root.after(4000, self._auto_save_tick)

    def _auto_save_tick(self):
        self._auto_job = None
        if self.closed or not self.current_path or not self.dirty:
            return
        self._save_core(silent=True, auto=True)

    # v3.0.58 第 7 项：未保存草稿（data/notes/.meta/drafts）—— 自动保存到笔记前先落草稿，异常关闭后可恢复
    def _cancel_draft_save(self):
        if self._draft_job is not None:
            try:
                self.root.after_cancel(self._draft_job)
            except Exception:  # noqa: BLE001
                pass
            self._draft_job = None

    def _schedule_draft_save(self):
        self._cancel_draft_save()
        if self.closed or not self.current_path or not self.dirty:
            return
        self._draft_job = self.root.after(1500, self._draft_tick)

    def _draft_tick(self):
        self._draft_job = None
        if self.closed or not self.current_path or not self.dirty:
            return
        try:
            notes.save_draft(self.current_path, self._serialize_rich())
        except Exception:  # noqa: BLE001
            pass

    def _mark_dirty(self):
        if self._loading_editor or not self.current_path:
            return
        if not self.dirty:
            self.dirty = True
            self._auto_saved_at = ""
            self._update_header()
        self._schedule_auto_save()
        self._schedule_draft_save()
        self._schedule_link_tags()

    # ------------------------------------------------------------------ 富文本：加载 / 序列化
    def _color_tag(self, kind: str, hex_color: str) -> str:
        name = kind + "_" + hex_color.lstrip("#")
        if name not in self._color_tags:
            try:
                # 标签名保留原始颜色（序列化时按标签名还原，保存数据不丢）；墨水主题下显示为黑白
                if current_theme() == "ink":
                    disp = "#111111" if kind == "fg" else "#ffffff"
                else:
                    disp = hex_color
                if kind == "fg":
                    self.editor.tag_configure(name, foreground=disp)
                else:
                    self.editor.tag_configure(name, background=disp)
                self._color_tags.add(name)
            except Exception:  # noqa: BLE001
                pass
        return name

    def _size_tag(self, size: str, bold: bool = False) -> str:
        """返回字号标签名：sz_<px>（常规）/ szb_<px>（加粗）；Tk 同一组标签只生效最高优先级字体。"""
        sz = normalize_font_size(size)
        if not sz or sz == str(DEFAULT_FONT_SIZE):
            return ""
        name = ("szb_" if bold else "sz_") + sz
        if name not in self._size_tags:
            try:
                self.editor.tag_configure(name, font=F(font_size_to_tk_pt(sz), "bold" if bold else "normal"))
                self._size_tags.add(name)
            except Exception:  # noqa: BLE001
                pass
        return name

    def _font_tag(self, bold: bool, size: str) -> str:
        sz = normalize_font_size(size)
        if sz and sz != str(DEFAULT_FONT_SIZE):
            return self._size_tag(sz, bold)
        return "b" if bold else ""

    @staticmethod
    def _run_state(tags) -> tuple[bool, str]:
        tset = set(tags)
        bold = "b" in tset or any(t.startswith("szb_") for t in tset)
        size = ""
        for t in tset:
            m = re.fullmatch(r"(?:szb|sz)_(\d+)", str(t))
            if m:
                size = m.group(1)
                break
        return bold, size

    def _make_photo(self, data_uri: str):
        m = re.match(r"^data:image/[a-z0-9.+-]+;base64,(.+)$", str(data_uri or ""), re.I | re.S)
        if not m:
            return None
        try:
            raw = base64.b64decode(m.group(1))
            photo = tk.PhotoImage(data=base64.b64encode(raw).decode("ascii"))
        except Exception:  # noqa: BLE001
            return None
        try:
            w = int(photo.width())
            if w > 720:
                factor = max(1, (w + 719) // 720)
                photo = photo.subsample(factor, factor)
        except Exception:  # noqa: BLE001
            pass
        self._rich_image_uris[str(photo)] = data_uri
        self._rich_photos.append(photo)
        return photo

    def _append_plain_run(self, text: str, tags=()):
        parts = str(text).replace("\r\n", "\n").replace("\r", "\n").split("\n")
        for i, part in enumerate(parts):
            if i > 0:
                self.editor.insert("end-1c", "\n", tags)
            if part:
                self.editor.insert("end-1c", part, tags)

    def _load_rich(self, fragment: str):
        ed = self.editor
        ed.delete("1.0", "end")
        self._rich_photos = []
        self._rich_image_uris = {}
        first = True

        def sep():
            nonlocal first
            if not first:
                ed.insert("end-1c", "\n")
            first = False

        for kind, payload in parse_rich_html(fragment):
            if kind == "pre":
                lines = str(payload or "").split("\n")
                for ln in lines:
                    sep()
                    if ln:
                        ed.insert("end-1c", ln, ("code",))
                    else:
                        # 空代码行：插入占位空格以便点击后直接输入（序列化时忽略占位）
                        ed.insert("end-1c", CODE_PLACEHOLDER, ("code", "code_ph"))
                continue
            runs = payload or []
            sep()
            if not runs or (len(runs) == 1 and runs[0][0] == "text" and not str(runs[0][1]).strip("\n")):
                # 空行（<p><br></p>）：只保留段落分隔，不重复插入换行
                continue
            for run in runs:
                if run[0] == "img":
                    photo = self._make_photo(run[1])
                    if photo is not None:
                        try:
                            ed.image_create("end-1c", image=photo)
                        except Exception:  # noqa: BLE001
                            pass
                    continue
                _kind, text, st = run
                tags = []
                bold = bool(st.get("bold"))
                size = str(st.get("size") or "")
                ftag = self._font_tag(bold, size)
                if ftag:
                    tags.append(ftag)
                if st.get("color"):
                    tags.append(self._color_tag("fg", st["color"]))
                if st.get("bg"):
                    tags.append(self._color_tag("bg", st["bg"]))
                self._append_plain_run(text, tuple(tags))

    def _serialize_rich(self) -> str:
        ed = self.editor
        try:
            dump = ed.dump("1.0", "end-1c", text=True, tag=True, image=True)
        except Exception:  # noqa: BLE001
            dump = []
        segments = []
        tags: set[str] = set()
        for key, value, _index in dump:
            if key == "tagon":
                tags.add(str(value))
            elif key == "tagoff":
                tags.discard(str(value))
            elif key == "text":
                segments.append(("text", str(value), frozenset(tags)))
            elif key == "image":
                segments.append(("img", str(value), frozenset()))
        lines: list[list] = []
        cur: list = []
        for kind, value, tset in segments:
            if kind == "text":
                parts = value.replace("\r\n", "\n").split("\n")
                for i, part in enumerate(parts):
                    if i > 0:
                        lines.append(cur)
                        cur = []
                    if part:
                        cur.append(("text", part, tset))
            else:
                uri = self._rich_image_uris.get(value, "")
                if uri:
                    cur.append(("img", uri, tset))
        lines.append(cur)
        if lines and not lines[-1]:
            lines.pop()

        def is_code_line(runs) -> bool:
            return bool(runs) and any(r[0] == "text" for r in runs) and all(
                ("code" in r[2]) if r[0] == "text" else True for r in runs)

        out = []
        i = 0
        while i < len(lines):
            runs = lines[i]
            if is_code_line(runs):
                code_lines = []
                while i < len(lines) and is_code_line(lines[i]):
                    parts = []
                    for r in lines[i]:
                        if r[0] == "text" and "code_ph" not in r[2]:
                            parts.append(r[1])
                    line_text = "".join(parts)
                    code_lines.append(line_text if line_text.strip() else "")
                    i += 1
                out.append("<pre><code>" + html.escape("\n".join(code_lines), quote=False) + "</code></pre>")
                continue
            parts = []
            for r in runs:
                if r[0] == "img":
                    parts.append('<img src="' + str(r[1]).replace('"', "&quot;") + '">')
                    continue
                txt, tset = r[1], r[2]
                color = ""
                bg = ""
                size = ""
                for t in tset:
                    if t.startswith("fg_"):
                        color = "#" + t[3:]
                    elif t.startswith("bg_"):
                        bg = "#" + t[3:]
                    else:
                        m = re.fullmatch(r"(?:szb|sz)_(\d+)", str(t))
                        if m:
                            size = m.group(1)
                bold = "b" in tset or any(str(t).startswith("szb_") for t in tset)
                inner = html.escape(txt, quote=False).replace("\n", "<br>")
                style = ""
                if color:
                    style += "color:%s;" % color
                if bg:
                    style += "background-color:%s;" % bg
                if size and size != str(DEFAULT_FONT_SIZE):
                    style += "font-size:%spx;" % size
                if style:
                    inner = '<span style="' + style + '">' + inner + "</span>"
                if bold:
                    inner = "<b>" + inner + "</b>"
                parts.append(inner)
            out.append("<p>" + ("".join(parts) or "<br>") + "</p>")
            i += 1
        return RICH_PREFIX + "\n" + "".join(out)

    def _set_editor_text(self, content: str):
        self._loading_editor = True
        self._cancel_auto_save()
        self._cancel_draft_save()
        self._auto_saved_at = ""
        self._code_typing_line = None
        try:
            ed = self.editor
            ed.configure(state="normal")
            text = str(content or "")
            stripped = text.lstrip("\ufeff \t\r\n")
            if stripped.startswith(RICH_PREFIX):
                self._load_rich(stripped[len(RICH_PREFIX):].lstrip("\r\n"))
            else:
                ed.delete("1.0", "end")
                ed.insert("1.0", text)
            ed.edit_modified(False)
            ed.edit_reset()
            ed.mark_set("insert", "1.0")
            ed.see("1.0")
            ed.configure(state="normal" if self.current_path else "disabled")
        finally:
            self._loading_editor = False
        self.dirty = False
        self._update_toolbar_state()
        self._apply_link_tags()
        self._update_controls()

    def _clear_editor(self):
        self.current_path = ""
        self.current_tags = []
        self._set_editor_text("")
        self._update_header()
        self._update_controls()

    def _on_editor_modified(self, _event=None):
        if self._loading_editor:
            return
        try:
            if self.editor.edit_modified():
                self.editor.edit_modified(False)
                self._mark_dirty()
        except Exception:  # noqa: BLE001
            pass

    def _confirm_save_changes(self) -> bool:
        if not self.dirty or not self.current_path:
            return True
        ans = messagebox.askyesnocancel("未保存的修改", "当前笔记有未保存的修改，是否先保存？", parent=self.host)
        if ans is None:
            return False
        if ans:
            return self.save()
        self.dirty = False
        self._cancel_auto_save()
        self._cancel_draft_save()
        try:
            if self.current_path:
                notes.discard_draft(self.current_path)
        except Exception:  # noqa: BLE001
            pass
        self._update_header()
        return True

    def _load_note_data(self, data: dict):
        self.current_path = str(data.get("path") or "")
        self.current_dir = str(data.get("dir") or "")
        self.current_tags = list(data.get("tags") or [])
        self._set_editor_text(str(data.get("content") or ""))
        self._update_header()
        self._update_controls()

    def _open_note(self, path: str) -> bool:
        try:
            data = notes.read_note(path)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"打开笔记失败：{exc}", 3600)
            return False
        self._load_note_data(data)
        # v3.0.58 第 7 项：检测未保存草稿并询问是否恢复
        try:
            _draft_info = notes.get_draft(self.current_path)
            draft = (_draft_info or {}).get("draft") if isinstance(_draft_info, dict) else None
        except Exception:  # noqa: BLE001
            draft = None
        if isinstance(draft, dict) and str(draft.get("content") or "") != str(data.get("content") or ""):
            restore = False
            try:
                restore = bool(messagebox.askyesno(
                    "恢复未保存草稿",
                    f"检测到这篇笔记有未保存的草稿（{draft.get('updated_at') or '未知时间'}），是否恢复草稿内容？\n\n"
                    "选择「是」恢复草稿；选择「否」丢弃草稿并使用笔记文件。", parent=self.host))
            except Exception:  # noqa: BLE001
                restore = False
            if restore:
                self._set_editor_text(str(draft.get("content") or ""))
                self.dirty = True
                self._update_header()
                show_toast(self.host, "已恢复未保存草稿", 2600)
            else:
                try:
                    notes.discard_draft(self.current_path)
                except Exception:  # noqa: BLE001
                    pass
        self.recent = [self.current_path] + [p for p in self.recent if p != self.current_path]
        self._rebuild_tree(select_path=self.current_path)
        return True

    # ------------------------------------------------------------------ 侧栏收起 / 管理菜单 / 网址链接（v3.0.44 移除大纲）
    def toggle_side(self):
        """收起 / 展开左侧目录栏（与 SSH 终端主机栏的 ☰ 收起按钮一致）。"""
        body = getattr(self, "_body_frame", None)
        left = getattr(self, "left_card", None)
        right = getattr(self, "right_card", None)
        if body is None or left is None or right is None:
            return
        self._side_collapsed = not bool(getattr(self, "_side_collapsed", False))
        try:
            if self._side_collapsed:
                left.pack_forget()
                right.pack_configure(padx=(0, 0))
            else:
                left.pack(side="left", fill="y", before=right)
                right.pack_configure(padx=(10, 0))
            if getattr(self, "side_toggle_btn", None) is not None:
                # 与 SSH 终端主机栏的 ☰ 按钮选中态 / 普通态保持一致
                if self._side_collapsed:
                    self.side_toggle_btn.set_style(bg=C["green_bg"], fg=C["dark"], hover_bg=C["tint"],
                                                   border=C["dark"])
                else:
                    self.side_toggle_btn.set_style(bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                                                   border=C["border"])
        except Exception:  # noqa: BLE001
            pass

    def _manage_menu_items(self):
        """「管理」菜单项：导入导出、插图、标签、历史、回收站、备份与笔记目录。"""
        return [
            ("导入 Markdown…", self.import_markdown),
            ("导出 Markdown", self.export_markdown),
            ("导出 HTML", self.export_note),
            "sep",
            ("插入图片…", self.insert_image_dialog),
            ("编辑标签…", self.edit_tags),
            ("按标签筛选", self.filter_by_tag),
            "sep",
            ("版本历史…", self.open_history),
            ("回收站…", self.open_trash),
            ("备份全部笔记", self.backup_notes),
            "sep",
            ("打开笔记目录", self.open_notes_directory),
        ]

    def open_manage_menu(self):
        """「管理」菜单：导入导出、标签、历史、回收站、备份、插图与目录（统一收进一个管理按钮）。"""
        try:
            from .theme import popup_rounded_menu
            btn = getattr(self, "manage_btn", None)
            items = self._manage_menu_items()
            x = (btn.winfo_rootx() if btn is not None else self.win.winfo_rootx() + 260)
            y = ((btn.winfo_rooty() + btn.winfo_height() + 4) if btn is not None else self.win.winfo_rooty() + 90)
            popup_rounded_menu(self.host, x, y, items, width=200)
        except Exception:  # noqa: BLE001
            pass

    _LINK_URL_RE = re.compile(r"(https?://[^\s<>\u4e00-\u9fff]+|www\.[^\s<>\u4e00-\u9fff]+)", re.I)

    def _apply_theme_colors(self):
        """主题切换后同步编辑器内部标签颜色；墨水主题强制文字/背景黑白（原标签名保留，保存数据不丢）。"""
        ed = getattr(self, "editor", None)
        if ed is None:
            return
        try:
            ed.tag_configure("code", background=C["code_bg"])
            ed.tag_configure("code_ph", background=C["code_bg"])
            ink = current_theme() == "ink"
            link_color = "#111111" if ink else C["blue_text"]
            ed.tag_configure("link", foreground=link_color, underline=True)
            for tag in list(getattr(self, "_color_tags", ())):
                if tag.startswith("fg_"):
                    ed.tag_configure(tag, foreground=("#111111" if ink else "#" + tag[3:]))
                elif tag.startswith("bg_"):
                    ed.tag_configure(tag, background=("#ffffff" if ink else "#" + tag[3:]))
        except Exception:  # noqa: BLE001
            pass
        self._apply_link_tags()

    def refresh_theme(self):
        """主题切换回调：更新编辑器标签配色并刷新链接标记。"""
        self._apply_theme_colors()

    def _schedule_link_tags(self):
        if self._link_job is not None:
            try:
                self.root.after_cancel(self._link_job)
            except Exception:  # noqa: BLE001
                pass
        try:
            self._link_job = self.root.after(320, self._apply_link_tags)
        except Exception:  # noqa: BLE001
            self._link_job = None

    def _apply_link_tags(self):
        self._link_job = None
        if self.closed:
            return
        ed = getattr(self, "editor", None)
        if ed is None:
            return
        try:
            ed.tag_remove("link", "1.0", "end")
            if not self.current_path:
                return
            text = str(ed.get("1.0", "end-1c"))
            if not text or ("http" not in text.lower() and "www." not in text.lower()):
                return
            for m in self._LINK_URL_RE.finditer(text):
                raw = m.group(0).rstrip(".,;:!?，。；：！？）)]")
                if not raw:
                    continue
                start = m.start()
                end = start + len(raw)
                try:
                    ed.tag_add("link", f"1.0+{start}c", f"1.0+{end}c")
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001
            pass

    def _link_at_event(self, event) -> str:
        ed = getattr(self, "editor", None)
        if ed is None:
            return ""
        try:
            idx = ed.index("@%d,%d" % (event.x, event.y))
        except Exception:  # noqa: BLE001
            return ""
        try:
            ranges = ed.tag_ranges("link")
        except Exception:  # noqa: BLE001
            return ""
        for i in range(0, len(ranges), 2):
            try:
                if ed.compare(ranges[i], "<=", idx) and ed.compare(idx, "<", ranges[i + 1]):
                    return str(ed.get(ranges[i], ranges[i + 1])).strip()
            except Exception:  # noqa: BLE001
                continue
        return ""

    def open_link_at_cursor(self):
        ed = getattr(self, "editor", None)
        if ed is None or not self.current_path:
            return False
        try:
            idx = ed.index("insert")
            ranges = ed.tag_ranges("link")
            for i in range(0, len(ranges), 2):
                if ed.compare(ranges[i], "<=", idx) and ed.compare(idx, "<", ranges[i + 1]):
                    return self.open_url(str(ed.get(ranges[i], ranges[i + 1])).strip())
        except Exception:  # noqa: BLE001
            pass
        return False

    def open_url(self, url: str) -> bool:
        target = str(url or "").strip().rstrip(".,;:!?，。；：！？）)]")
        if not target:
            return False
        fn = getattr(self.controller, "open_url", None)
        if callable(fn):
            return bool(fn(target))
        try:
            import webbrowser
            if str(os.environ.get("ITEXE_OPEN_URL_DRY_RUN") or "") in ("1", "true", "yes"):
                return True
            webbrowser.open(target if target.lower().startswith(("http://", "https://")) else "http://" + target)
            return True
        except Exception:  # noqa: BLE001
            return False

    def _set_fmt_active(self, btn, active: bool):
        if btn is None:
            return
        active = bool(active)
        if getattr(btn, "_fmt_active", None) == active:
            return
        try:
            btn._fmt_active = active
            if active:
                btn.set_style(bg=C["green_bg"], fg=C["green_text"], hover_bg=C["green_bg"],
                              border=C["green_border"], hover_border=C["green_border"])
            else:
                btn.set_style(bg="#ffffff", fg=C["text2"], hover_bg=C["hover"],
                              border=C["border"], hover_border=C["border"])
        except Exception:  # noqa: BLE001
            pass

    def _update_toolbar_state(self):
        try:
            active_bold = False
            active_code = False
            if self.current_path and not self._loading_editor:
                rng = self._selection_range()
                if rng and rng[0] != rng[1]:
                    chars = self._selection_font_chars(rng[0], rng[1])
                    active_bold = bool(chars) and all(c[1] for c in chars)
                else:
                    tags = set(self.editor.tag_names("insert"))
                    active_bold = "b" in tags or any(str(t).startswith("szb_") for t in tags)
                try:
                    line_no = int(str(self.editor.index("insert")).split(".")[0])
                    active_code = self._line_is_code(line_no) or self._code_typing_line == line_no
                except Exception:  # noqa: BLE001
                    active_code = False
            self._set_fmt_active(self.bold_btn, active_bold)
            self._set_fmt_active(self.code_btn, active_code)
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ 目录/笔记操作
    def new_folder(self, parent_dir: str | None = None):
        if not self._confirm_save_changes():
            return None
        target_parent = "" if parent_dir is None else str(parent_dir or "")
        name = simpledialog.askstring("新建目录", "目录名称：", parent=self.host)
        if name is None:
            return None
        name = str(name).strip()
        if not name:
            show_toast(self.host, "目录名称不能为空", 2400)
            return None
        try:
            res = notes.create_folder(target_parent, name)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"新建目录失败：{exc}", 3600)
            return None
        new_dir = str(res.get("dir") or name)
        self.current_dir = new_dir
        self._collapsed.discard(target_parent)
        self.refresh_tree(dir_to_select=new_dir)
        show_toast(self.host, f"已新建目录：{new_dir}", 2400)
        return new_dir

    def delete_folder(self, target_dir: str | None = None):
        target = self.current_dir if target_dir is None else str(target_dir or "")
        if not target:
            show_toast(self.host, "根目录不能删除", 2600)
            return False
        if not messagebox.askyesno("删除目录", f"确定删除目录「{target}」吗？\n仅空目录可删除。", parent=self.host):
            return False
        try:
            notes.delete_folder(target)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"删除目录失败：{exc}", 3600)
            return False
        parent = target.rsplit("/", 1)[0] if "/" in target else ""
        if self.current_dir == target or self.current_dir.startswith(target + "/"):
            self.current_dir = parent
        if self.current_path and (self.current_path == target or self.current_path.startswith(target + "/")):
            self._clear_editor()
        self.refresh_tree(dir_to_select=parent if self.current_dir == parent else self.current_dir)
        show_toast(self.host, f"已删除目录：{target}", 2400)
        return True

    def rename_folder(self, target_dir: str | None = None):
        target = self.current_dir if target_dir is None else str(target_dir or "")
        if not target:
            show_toast(self.host, "根目录不能重命名", 2600)
            return None
        old_name = target.rsplit("/", 1)[-1]
        new_name = simpledialog.askstring("重命名目录", "新的目录名称：", initialvalue=old_name, parent=self.host)
        if new_name is None:
            return None
        new_name = str(new_name).strip()
        if not new_name:
            show_toast(self.host, "目录名称不能为空", 2400)
            return None
        if new_name == old_name:
            return target
        try:
            res = notes.rename_folder(target, new_name)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"重命名目录失败：{exc}", 3600)
            return None
        new_dir = str(res.get("dir") or target)

        def _reprefix(value: str) -> str:
            if not value:
                return value
            if value == target:
                return new_dir
            if value.startswith(target + "/"):
                return new_dir + value[len(target):]
            return value

        self.current_dir = _reprefix(self.current_dir)
        if self.current_path:
            self.current_path = _reprefix(self.current_path)
        moved_collapsed = []
        for key in list(self._collapsed):
            nk = _reprefix(key)
            if nk != key:
                self._collapsed.discard(key)
                moved_collapsed.append(nk)
        for key in moved_collapsed:
            self._collapsed.add(key)
        self._collapsed.discard(self.current_dir)
        self.refresh_tree(dir_to_select=self.current_dir,
                          path_to_select=self.current_path or None)
        self._update_header()
        show_toast(self.host, f"已重命名目录：{new_dir.rsplit('/', 1)[-1]}", 2400)
        return new_dir

    def new_note(self, directory: str | None = None):
        if not self._confirm_save_changes():
            return None
        target_dir = "" if directory is None else str(directory or "")
        name = simpledialog.askstring("新建笔记", "笔记名称：", initialvalue="新建笔记", parent=self.host)
        if name is None:
            return None
        name = str(name).strip()
        if not name:
            show_toast(self.host, "笔记名称不能为空", 2400)
            return None
        try:
            res = notes.create_note(target_dir, name, ".md")
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"新建笔记失败：{exc}", 3600)
            return None
        self._collapsed.discard(target_dir)
        self._load_note_data(res)
        self.refresh_tree(dir_to_select=self.current_dir, path_to_select=self.current_path)
        show_toast(self.host, f"已新建笔记：{self.current_path}", 2400)
        try:
            self.editor.focus_set()
        except Exception:  # noqa: BLE001
            pass
        return self.current_path

    def rename_note(self, path: str | None = None):
        target = self.current_path if path is None else str(path or "")
        if not target:
            show_toast(self.host, "请先在左侧选择要重命名的笔记", 2600)
            return None
        old_name = target.rsplit("/", 1)[-1]
        new_name = simpledialog.askstring("重命名笔记", "新的笔记名称：", initialvalue=old_name, parent=self.host)
        if new_name is None or not str(new_name).strip():
            return None
        try:
            res = notes.rename_note(target, str(new_name).strip())
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"重命名失败：{exc}", 3600)
            return None
        new_path = str(res.get("path") or target)
        if target == self.current_path:
            self.current_path = new_path
            self.current_dir = str(res.get("dir") or self.current_dir)
        elif self.current_dir == target:
            self.current_dir = new_path
        self.refresh_tree(dir_to_select=self.current_dir,
                          path_to_select=self.current_path if self.current_path else new_path)
        self._update_header()
        show_toast(self.host, f"已重命名为：{new_path.rsplit('/', 1)[-1]}", 2400)
        return new_path

    def delete_note(self, path: str | None = None):
        target = self.current_path if path is None else str(path or "")
        if not target:
            show_toast(self.host, "请先在左侧选择要删除的笔记", 2600)
            return False
        name = target.rsplit("/", 1)[-1]
        if not messagebox.askyesno("删除笔记", f"确定删除笔记「{name}」吗？\n删除后会移入回收站，可在「回收站」中恢复。", parent=self.host):
            return False
        try:
            notes.delete_note(target)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"删除笔记失败：{exc}", 3600)
            return False
        if target == self.current_path:
            self._clear_editor()
        self.refresh_tree(dir_to_select=self.current_dir, path_to_select=self.current_path or None)
        show_toast(self.host, f"已移入回收站：{name}", 2600)
        return True

    def save(self) -> bool:
        return self._save_core(silent=False, auto=False)

    def _save_core(self, silent: bool = False, auto: bool = False) -> bool:
        if not self.current_path:
            if not silent:
                show_toast(self.host, "请先新建或打开一篇笔记", 2600)
            return False
        self._cancel_auto_save()
        self._cancel_draft_save()
        content = self._serialize_rich()
        try:
            notes.save_note(self.current_path, content)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"保存笔记失败：{exc}", 3600)
            if auto and self.dirty:
                self._auto_job = self.root.after(6000, self._auto_save_tick)
            if self.dirty:
                self._schedule_draft_save()
            return False
        self.dirty = False
        self._auto_saved_at = time.strftime("%H:%M:%S") if auto else ""
        self._update_header()
        self.refresh_tree(dir_to_select=self.current_dir, path_to_select=self.current_path)
        if not silent:
            show_toast(self.host, f"笔记已保存：{self.current_path.rsplit('/', 1)[-1]}", 2200)
        return True

    def export_note(self, path: str | None = None):
        target = self.current_path if path is None else str(path or "")
        if not target:
            show_toast(self.host, "请先新建或打开要导出的笔记", 2600)
            return ""
        if target == self.current_path and self.dirty and not self.save():
            return ""
        try:
            data = notes.export_html_note(target)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"导出失败：{exc}", 3600)
            return ""
        export_name = str(data.get("name") or "笔记.html")
        path_out = filedialog.asksaveasfilename(
            parent=self.host, title="导出笔记", initialfile=export_name, defaultextension=".html",
            filetypes=[("HTML 文档 (*.html)", "*.html"), ("所有文件", "*.*")])
        if not path_out:
            return ""
        try:
            with open(path_out, "w", encoding="utf-8", newline="") as fh:
                fh.write(str(data.get("content") or ""))
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"写入导出文件失败：{exc}", 3600)
            return ""
        show_toast(self.host, f"笔记已导出：{path_out}", 3000)
        return path_out

    # ------------------------------------------------------------------ 标签 / Markdown / 备份
    def edit_tags(self):
        if not self.current_path:
            show_toast(self.host, "请先新建或打开一篇笔记", 2600)
            return False
        initial = ", ".join(self.current_tags or [])
        value = simpledialog.askstring("编辑标签", "多个标签用逗号或顿号分隔（最多 12 个，每个不超过 20 字）：",
                                       initialvalue=initial, parent=self.host)
        if value is None:
            return False
        try:
            res = notes.set_tags(self.current_path, value)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"保存标签失败：{exc}", 3600)
            return False
        self.current_tags = list(res.get("tags") or [])
        self.refresh_tree(dir_to_select=self.current_dir, path_to_select=self.current_path)
        self._update_header()
        show_toast(self.host, ("标签已保存：" + " ".join("#" + t for t in self.current_tags)) if self.current_tags else "已清空标签", 2400)
        return True

    def export_markdown(self, path: str | None = None):
        target = self.current_path if path is None else str(path or "")
        if not target:
            show_toast(self.host, "请先新建或打开要导出的笔记", 2600)
            return ""
        if target == self.current_path and self.dirty and not self.save():
            return ""
        try:
            data = notes.export_markdown_note(target)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"导出 Markdown 失败：{exc}", 3600)
            return ""
        export_name = str(data.get("name") or "笔记.md")
        path_out = filedialog.asksaveasfilename(
            parent=self.host, title="导出 Markdown", initialfile=export_name, defaultextension=".md",
            filetypes=[("Markdown 文档 (*.md)", "*.md"), ("所有文件", "*.*")])
        if not path_out:
            return ""
        try:
            with open(path_out, "w", encoding="utf-8", newline="") as fh:
                fh.write(str(data.get("content") or ""))
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"写入 Markdown 文件失败：{exc}", 3600)
            return ""
        show_toast(self.host, f"Markdown 已导出：{path_out}", 3000)
        return path_out

    def import_markdown(self, path: str | None = None):
        if not self._confirm_save_changes():
            return None
        src = str(path or "")
        if not src:
            src = filedialog.askopenfilename(
                parent=self.host, title="导入 Markdown", multiple=False,
                filetypes=[("Markdown / 文本文件", "*.md *.markdown *.txt"), ("所有文件", "*.*")])
        if not src:
            return None
        try:
            raw = Path(src).read_bytes()
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("utf-8", errors="replace")
            res = notes.import_markdown_text(self.current_dir or "", Path(src).name, text)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"导入 Markdown 失败：{exc}", 3600)
            return None
        self._collapsed.discard(self.current_dir)
        self._load_note_data(res)
        self.refresh_tree(dir_to_select=self.current_dir, path_to_select=self.current_path)
        show_toast(self.host, f"已导入 Markdown：{self.current_path.rsplit('/', 1)[-1]}", 2600)
        try:
            self.editor.focus_set()
        except Exception:  # noqa: BLE001
            pass
        return self.current_path

    def backup_notes(self):
        try:
            payload, default_name = notes.backup_zip()
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"备份笔记失败：{exc}", 3600)
            return ""
        path_out = filedialog.asksaveasfilename(
            parent=self.host, title="备份全部笔记", initialfile=default_name, defaultextension=".zip",
            filetypes=[("ZIP 压缩包 (*.zip)", "*.zip"), ("所有文件", "*.*")])
        if not path_out:
            return ""
        try:
            with open(path_out, "wb") as fh:
                fh.write(payload)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"写入备份文件失败：{exc}", 3600)
            return ""
        show_toast(self.host, f"全部笔记已备份：{path_out}", 3000)
        return path_out

    # ------------------------------------------------------------------ 插入本地图片
    def insert_image_file(self, path: str):
        if not self.current_path:
            show_toast(self.host, "请先新建或打开一篇笔记", 2600)
            return False
        src = str(path or "")
        if not src:
            return False
        mime = {".png": "image/png", ".gif": "image/gif", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                ".bmp": "image/bmp", ".webp": "image/webp"}.get(Path(src).suffix.lower(), "")
        if not mime:
            show_toast(self.host, "插入图片失败：仅支持 PNG / JPG / GIF / BMP / WebP 图片", 2800)
            return False
        try:
            raw = Path(src).read_bytes()
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"读取图片失败：{exc}", 3000)
            return False
        if not raw:
            show_toast(self.host, "插入图片失败：图片文件为空", 2600)
            return False
        if len(raw) > notes.MAX_NOTE_BYTES:
            show_toast(self.host, "插入图片失败：图片超过 20 MB", 2800)
            return False
        uri = "data:" + mime + ";base64," + base64.b64encode(raw).decode("ascii")
        if not self.insert_image_data_url(uri):
            show_toast(self.host, "插入图片失败：当前 Tk 版本无法解码该图片，可先复制图片到剪贴板后粘贴", 3400)
            return False
        show_toast(self.host, "图片已插入", 2000)
        return True

    def insert_image_dialog(self):
        if not self.current_path:
            show_toast(self.host, "请先新建或打开一篇笔记", 2600)
            return False
        src = filedialog.askopenfilename(
            parent=self.host, title="插入图片", multiple=False,
            filetypes=[("图片文件", "*.png *.gif *.jpg *.jpeg *.bmp *.webp"), ("所有文件", "*.*")])
        if not src:
            return False
        return self.insert_image_file(src)

    # ------------------------------------------------------------------ 版本历史弹窗
    def open_history(self, path: str | None = None):
        target = self.current_path if path is None else str(path or "")
        if not target:
            show_toast(self.host, "请先新建或打开一篇笔记", 2600)
            return None
        if target == self.current_path and self.dirty and not self.save():
            return None
        try:
            data = notes.history_list(target)
            versions = list(data.get("versions") or [])
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"读取版本历史失败：{exc}", 3600)
            return None
        dlg = tk.Toplevel(self.host)
        dlg.title(f"版本历史 - {target.rsplit('/', 1)[-1]}")
        dlg.configure(bg=C["bg"])
        dlg.geometry("860x520")
        try:
            dlg.transient(self.host)
        except Exception:  # noqa: BLE001
            pass
        body = tk.Frame(dlg, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=12, pady=12)
        left = tk.Listbox(body, width=28, bd=1, relief="solid", bg="#ffffff", fg=C["text"],
                          selectbackground=C["select_bg"], selectforeground=C["text"], font=F(9.0),
                          exportselection=False)
        left.pack(side="left", fill="y", padx=(0, 10))
        right = tk.Text(body, wrap="word", bd=1, relief="solid", bg="#ffffff", fg=C["text"],
                        padx=10, pady=8, font=F(9.4), state="disabled")
        right.pack(side="left", fill="both", expand=True)
        for v in versions:
            size_txt = f"{int(v.get('size') or 0)} 字节"
            left.insert("end", f"{v.get('time') or ''} · {size_txt}")

        def set_preview(text: str):
            right.configure(state="normal")
            right.delete("1.0", "end")
            right.insert("1.0", text)
            right.configure(state="disabled")

        if not versions:
            set_preview("暂无历史版本。保存修改后，旧内容会自动保留在这里，可随时恢复。")
        else:
            left.selection_set(0)
            left.activate(0)

        def show_preview(_event=None):
            sel = left.curselection()
            if not sel:
                return
            v = versions[int(sel[0])]
            try:
                hr = notes.history_read(target, v.get("id"))
                txt = notes.plain_text(hr.get("content") or "")
            except Exception as exc:  # noqa: BLE001
                txt = f"读取历史版本失败：{exc}"
            set_preview(txt or "（该版本没有可显示的文本内容）")

        left.bind("<<ListboxSelect>>", show_preview)
        if versions:
            show_preview()

        actions = tk.Frame(dlg, bg=C["bg"])
        actions.pack(fill="x", padx=12, pady=(0, 12))

        def restore_selected(_event=None):
            sel = left.curselection()
            if not sel:
                show_toast(self.host, "请先选择一个历史版本", 2400)
                return "break"
            v = versions[int(sel[0])]
            if not messagebox.askyesno("恢复版本", f"确定恢复到 {v.get('time') or ''} 的版本吗？\n当前内容会先保存为新的历史版本，可随时再次恢复。", parent=dlg):
                return "break"
            try:
                res = notes.history_restore(target, v.get("id"))
            except Exception as exc:  # noqa: BLE001
                show_toast(self.host, f"恢复版本失败：{exc}", 3600)
                return "break"
            try:
                dlg.destroy()
            except Exception:  # noqa: BLE001
                pass
            if target == self.current_path:
                self._load_note_data(res)
                self.dirty = False
                self._update_header()
            self.refresh_tree(dir_to_select=self.current_dir, path_to_select=self.current_path or None)
            show_toast(self.host, f"已恢复历史版本（{res.get('restored_time') or v.get('time') or ''}）", 2800)
            if target == self.current_path:
                try:
                    self.editor.focus_set()
                except Exception:  # noqa: BLE001
                    pass
            return "break"

        tk.Button(actions, text="关闭", command=dlg.destroy, relief="flat", bd=0, bg="#ffffff",
                  fg=C["text2"], activebackground=C["hover"], highlightthickness=1,
                  highlightbackground=C["border"], font=F(8.8), padx=14, pady=5,
                  cursor="hand2").pack(side="right")
        tk.Button(actions, text="恢复此版本", command=restore_selected, relief="flat", bd=0,
                  bg=C["dark"], fg="#ffffff", activebackground=C["dark_hover"], activeforeground="#ffffff",
                  font=F(8.8, "bold"), padx=14, pady=5, cursor="hand2").pack(side="right", padx=(0, 8))
        body.bind("<Double-Button-1>", lambda _e: restore_selected() if left.curselection() else None)
        left.bind("<Double-Button-1>", restore_selected)
        try:
            dlg.lift()
            dlg.focus_force()
        except Exception:  # noqa: BLE001
            pass
        return dlg

    # ------------------------------------------------------------------ 回收站弹窗
    def open_trash(self):
        dlg = tk.Toplevel(self.host)
        dlg.title("回收站")
        dlg.configure(bg=C["bg"])
        dlg.geometry("780x500")
        try:
            dlg.transient(self.host)
        except Exception:  # noqa: BLE001
            pass
        body = tk.Frame(dlg, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=12, pady=12)
        left = tk.Listbox(body, width=30, bd=1, relief="solid", bg="#ffffff", fg=C["text"],
                          selectbackground=C["select_bg"], selectforeground=C["text"], font=F(9.0),
                          exportselection=False)
        left.pack(side="left", fill="y", padx=(0, 10))
        right = tk.Text(body, wrap="word", bd=1, relief="solid", bg="#ffffff", fg=C["text"],
                        padx=10, pady=8, font=F(9.4), state="disabled")
        right.pack(side="left", fill="both", expand=True)
        items: list[dict] = []

        def set_preview(text: str):
            right.configure(state="normal")
            right.delete("1.0", "end")
            right.insert("1.0", text)
            right.configure(state="disabled")

        def reload_items(select_id: str = ""):
            nonlocal items
            try:
                items = list(notes.list_trash().get("items") or [])
            except Exception as exc:  # noqa: BLE001
                items = []
                set_preview(f"读取回收站失败：{exc}")
            left.delete(0, "end")
            for it in items:
                left.insert("end", f"{it.get('deleted') or ''}  {it.get('name') or it.get('path') or ''}")
            if items:
                idx = 0
                if select_id:
                    for i, it in enumerate(items):
                        if str(it.get("id")) == str(select_id):
                            idx = i
                            break
                left.selection_set(idx)
                left.activate(idx)
                show_selected()
            else:
                set_preview("回收站是空的。删除的笔记会先保存在这里，可随时恢复。")

        def show_selected(_event=None):
            sel = left.curselection()
            if not sel:
                return
            it = items[int(sel[0])]
            bits = [str(it.get("path") or ""), "删除时间：" + str(it.get("deleted") or ""),
                    "大小：" + f"{int(it.get('size') or 0)} 字节"]
            tags = it.get("tags") or []
            if tags:
                bits.append("标签：" + " ".join("#" + str(t) for t in tags))
            preview = str(it.get("preview") or "").strip()
            set_preview("\n".join(bits) + ("\n\n" + preview if preview else ""))

        left.bind("<<ListboxSelect>>", show_selected)

        def restore_selected(_event=None):
            sel = left.curselection()
            if not sel:
                show_toast(self.host, "请先选择要恢复的笔记", 2400)
                return "break"
            it = items[int(sel[0])]
            try:
                res = notes.restore_trash(it.get("id"))
            except Exception as exc:  # noqa: BLE001
                show_toast(self.host, f"恢复失败：{exc}", 3600)
                return "break"
            self.refresh_tree(dir_to_select=self.current_dir, path_to_select=self.current_path or None)
            show_toast(self.host, f"已恢复笔记：{res.get('path') or ''}", 2800)
            reload_items()
            return "break"

        def purge_selected(_event=None):
            sel = left.curselection()
            if not sel:
                show_toast(self.host, "请先选择要彻底删除的笔记", 2400)
                return "break"
            it = items[int(sel[0])]
            if not messagebox.askyesno("彻底删除", f"彻底删除后无法恢复，确定删除「{it.get('name') or it.get('path') or ''}」吗？", parent=dlg):
                return "break"
            try:
                notes.purge_trash(it.get("id"))
            except Exception as exc:  # noqa: BLE001
                show_toast(self.host, f"彻底删除失败：{exc}", 3600)
                return "break"
            show_toast(self.host, "已彻底删除", 2200)
            reload_items()
            return "break"

        def empty_all():
            if not items:
                return
            if not messagebox.askyesno("清空回收站", "确定清空回收站吗？\n回收站中的全部笔记将被彻底删除，无法恢复。", parent=dlg):
                return
            try:
                res = notes.empty_trash()
            except Exception as exc:  # noqa: BLE001
                show_toast(self.host, f"清空回收站失败：{exc}", 3600)
                return
            show_toast(self.host, f"回收站已清空（{int(res.get('removed') or 0)} 项）", 2400)
            reload_items()

        actions = tk.Frame(dlg, bg=C["bg"])
        actions.pack(fill="x", padx=12, pady=(0, 12))
        for text, cmd, primary, danger in (("关闭", dlg.destroy, False, False),
                                           ("恢复", restore_selected, True, False),
                                           ("彻底删除", purge_selected, False, True),
                                           ("清空回收站", empty_all, False, True)):
            tk.Button(actions, text=text, command=cmd, relief="flat", bd=0,
                      bg=(C["dark"] if primary else "#ffffff"), fg=("#ffffff" if primary else (C["red_text"] if danger else C["text2"])),
                      activebackground=(C["dark_hover"] if primary else C["hover"]),
                      activeforeground=("#ffffff" if primary else C["text"]),
                      highlightthickness=(0 if primary else 1), highlightbackground=C["border"],
                      font=F(8.8, "bold" if primary else "normal"), padx=12, pady=5, cursor="hand2").pack(side="right", padx=(6, 0))
        reload_items()
        try:
            dlg.lift()
            dlg.focus_force()
        except Exception:  # noqa: BLE001
            pass
        return dlg

    def open_notes_directory(self):
        try:
            info = notes.open_directory()
            path = str(info.get("path") or "")
            show_toast(self.host, f"已打开目录：{path}", 2600)
            return path
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"打开目录失败：{exc}", 3200)
            return ""

    # ------------------------------------------------------------------ 富文本格式操作
    def _selection_range(self):
        try:
            rng = self.editor.tag_ranges("sel")
            if len(rng) >= 2:
                return str(rng[0]), str(rng[1])
        except Exception:  # noqa: BLE001
            pass
        return None

    def _selection_font_chars(self, start: str, end: str) -> list:
        """返回选区每个字符的 (索引, 是否加粗, 字号字符串)。"""
        ed = self.editor
        s_idx = ed.index(start)
        e_idx = ed.index(end)
        l1, c1 = (int(x) for x in s_idx.split("."))
        l2, c2 = (int(x) for x in e_idx.split("."))
        chars = []
        for ln in range(l1, l2 + 1):
            line_txt = ed.get(f"{ln}.0", f"{ln}.end")
            col_start = c1 if ln == l1 else 0
            col_end = c2 if ln == l2 else len(line_txt)
            for col in range(col_start, col_end):
                idx = f"{ln}.{col}"
                bold, size = self._run_state(ed.tag_names(idx))
                chars.append((idx, bold, size))
        return chars

    def _apply_font_state(self, start: str, end: str, transform):
        ed = self.editor
        chars = self._selection_font_chars(start, end)
        if not chars:
            return False
        for tag in ["b"] + [t for t in self._size_tags if t in ed.tag_names()]:
            try:
                ed.tag_remove(tag, start, end)
            except Exception:  # noqa: BLE001
                pass
        i = 0
        while i < len(chars):
            _idx, bold, size = chars[i]
            nb, ns = transform(bold, size)
            j = i
            while j + 1 < len(chars) and transform(chars[j + 1][1], chars[j + 1][2]) == (nb, ns):
                j += 1
            tag = self._font_tag(nb, ns)
            if tag:
                try:
                    end_idx = ed.index(f"{chars[j][0]}+1c")
                    ed.tag_add(tag, chars[i][0], end_idx)
                except Exception:  # noqa: BLE001
                    pass
            i = j + 1
        return True

    def toggle_bold(self):
        if not self.current_path:
            return False
        rng = self._selection_range()
        if not rng:
            show_toast(self.host, "请先选中要加粗的文字", 2200)
            return False
        ed = self.editor
        try:
            chars = self._selection_font_chars(rng[0], rng[1])
            if not chars:
                return False
            all_bold = all(c[1] for c in chars)
            new_bold = not all_bold
            self._apply_font_state(rng[0], rng[1], lambda _b, size: (new_bold, size))
            self._mark_dirty()
            ed.focus_set()
            return True
        except Exception:  # noqa: BLE001
            return False

    def _font_size_menu(self) -> tk.Menu:
        menu = tk.Menu(self.host, tearoff=0, bg="#ffffff", fg=C["text"],
                       activebackground=C["select_bg"], activeforeground=C["text"],
                       bd=1, relief="solid")
        for px in FONT_SIZES:
            menu.add_command(label=f"{px} px", command=lambda v=px: self.apply_font_size(v))
        return menu

    def open_font_size_menu(self):
        if not self.current_path:
            return False
        try:
            self._size_menu = self._font_size_menu()
            x = self.size_btn.winfo_rootx()
            y = self.size_btn.winfo_rooty() + self.size_btn.winfo_height()
            self._size_menu.tk_popup(x, y)
            return True
        except Exception:  # noqa: BLE001
            return False
        finally:
            try:
                if getattr(self, "_size_menu", None) is not None:
                    self._size_menu.grab_release()
            except Exception:  # noqa: BLE001
                pass

    def apply_font_size(self, size=None):
        if not self.current_path:
            return False
        px = normalize_font_size(size if size is not None else DEFAULT_FONT_SIZE)
        if not px:
            return False
        rng = self._selection_range()
        if not rng:
            show_toast(self.host, "请先选中要调整字号的文字", 2200)
            return False
        target = "" if px == str(DEFAULT_FONT_SIZE) else px
        try:
            self._apply_font_state(rng[0], rng[1], lambda bold, _size: (bold, target))
            self._mark_dirty()
            self.editor.focus_set()
            return True
        except Exception:  # noqa: BLE001
            return False

    def apply_text_color(self, hex_color=None):
        return self._apply_color(hex_color, "fg", "文字颜色", "请先选中要设置颜色的文字")

    def apply_bg_color(self, hex_color=None):
        return self._apply_color(hex_color, "bg", "背景色", "请先选中要设置背景色的文字")

    def _apply_color(self, hex_color, kind: str, title: str, empty_tip: str):
        if not self.current_path:
            return False
        if not hex_color:
            try:
                _rgb, picked = colorchooser.askcolor(parent=self.host, title=title,
                                                     initialcolor="#c0392b" if kind == "fg" else "#fff3a3")
            except Exception:  # noqa: BLE001
                picked = None
            if not picked:
                return False
            hex_color = picked
        color = normalize_hex_color(hex_color)
        if not color:
            return False
        rng = self._selection_range()
        if not rng:
            show_toast(self.host, empty_tip, 2200)
            return False
        try:
            tag = self._color_tag(kind, color)
            prefix = "fg_" if kind == "fg" else "bg_"
            for old in list(self._color_tags):
                if old.startswith(prefix) and old != tag:
                    self.editor.tag_remove(old, rng[0], rng[1])
            self.editor.tag_add(tag, rng[0], rng[1])
            self._mark_dirty()
            self.editor.focus_set()
            return True
        except Exception:  # noqa: BLE001
            return False

    def _line_text(self, line_no: int) -> str:
        return self.editor.get(f"{line_no}.0", f"{line_no}.end")

    def _line_is_code(self, line_no: int) -> bool:
        txt = self._line_text(line_no)
        if not txt:
            return False
        try:
            col = len(txt) - len(txt.lstrip(" "))
            col = min(col, max(0, len(txt) - 1))
            if "code" in self.editor.tag_names(f"{line_no}.{col}"):
                return True
            ranges = self.editor.tag_ranges("code")
            ls = f"{line_no}.0"
            le = f"{line_no}.end"
            for i in range(0, len(ranges), 2):
                if self.editor.compare(ranges[i + 1], ">", ls) and self.editor.compare(ranges[i], "<", le):
                    return True
            return False
        except Exception:  # noqa: BLE001
            return False

    def _code_ph_ranges_in_line(self, line_no: int) -> list:
        ed = self.editor
        out = []
        try:
            ranges = ed.tag_ranges("code_ph")
        except Exception:  # noqa: BLE001
            return out
        ls = f"{line_no}.0"
        le = f"{line_no}.end"
        for i in range(0, len(ranges), 2):
            r0, r1 = str(ranges[i]), str(ranges[i + 1])
            if ed.compare(r1, ">", ls) and ed.compare(r0, "<", le):
                s = r0 if ed.compare(r0, ">=", ls) else ls
                e = r1 if ed.compare(r1, "<=", le) else le
                if ed.compare(s, "<", e):
                    out.append((s, e))
        return out

    def _remove_code_placeholder(self, line_no: int):
        spans = self._code_ph_ranges_in_line(line_no)
        for s, e in reversed(spans):
            try:
                self.editor.delete(s, e)
            except Exception:  # noqa: BLE001
                pass

    def insert_code_block_area(self) -> bool:
        """在光标处添加一个可填写的代码块区域（占位空格默认选中，直接输入即可覆盖）。"""
        if not self.current_path:
            return False
        ed = self.editor
        try:
            ed.configure(state="normal")
            insert = ed.index("insert")
            line_no = int(insert.split(".")[0])
            line_txt = self._line_text(line_no)
            if line_txt.strip():
                # 当前行已有正文：在其下方新起一行作为代码块区域
                ed.insert(f"{line_no}.end", "\n")
                line_no += 1
            else:
                ed.delete(f"{line_no}.0", f"{line_no}.end")
            start = f"{line_no}.0"
            ed.insert(start, CODE_PLACEHOLDER, ("code", "code_ph"))
            # 代码块后保留一个普通空行，方便继续填写正文
            ed.insert(f"{line_no}.end", "\n")
            ed.tag_add("sel", f"{line_no}.0", f"{line_no}.end")
            ed.mark_set("insert", f"{line_no}.end")
            self._code_typing_line = line_no
            ed.see("insert")
            self._mark_dirty()
            ed.focus_set()
            return True
        except Exception:  # noqa: BLE001
            return False

    def toggle_code_block(self):
        if not self.current_path:
            return False
        ed = self.editor
        try:
            rng = self._selection_range()
            if not rng:
                return self.insert_code_block_area()
            sel_txt = ed.get(rng[0], rng[1])
            if sel_txt == CODE_PLACEHOLDER or (self._code_typing_line is not None and not sel_txt.strip()):
                ed.delete(rng[0], rng[1])
                self._code_typing_line = None
                self._mark_dirty()
                ed.focus_set()
                return True
            l1 = int(ed.index(rng[0]).split(".")[0])
            end_idx = ed.index(rng[1])
            l2 = int(end_idx.split(".")[0])
            if end_idx.endswith(".0") and l2 > l1:
                l2 -= 1
            start = f"{l1}.0"
            end = f"{l2}.end"
            if ed.compare(start, ">=", end):
                self._mark_dirty()
                return True
            code_lines = [ln for ln in range(l1, l2 + 1) if self._line_text(ln)]
            all_code = bool(code_lines) and all(self._line_is_code(ln) for ln in code_lines)
            if all_code:
                for ln in range(l1, l2 + 1):
                    ed.tag_remove("code", f"{ln}.0", f"{ln}.end")
                    self._remove_code_placeholder(ln)
                self._code_typing_line = None
            else:
                ed.tag_add("code", start, end)
            self._mark_dirty()
            ed.focus_set()
            return True
        except Exception:  # noqa: BLE001
            return False

    def _on_editor_click(self, _event=None):
        if _event is not None:
            try:
                url = self._link_at_event(_event)
                if url:
                    self.editor.tag_remove("sel", "1.0", "end")
                    self.open_url(url)
                    return "break"
            except Exception:  # noqa: BLE001
                pass
        try:
            self.root.after_idle(self._sync_code_typing_line)
        except Exception:  # noqa: BLE001
            pass

    def _sync_code_typing_line(self):
        if self._code_typing_line is None:
            return
        try:
            line_no = int(self.editor.index("insert").split(".")[0])
            if line_no != self._code_typing_line and not self._line_is_code(line_no):
                self._code_typing_line = None
        except Exception:  # noqa: BLE001
            pass

    def _on_editor_key_release(self, _event=None):
        if self._loading_editor or not self.current_path:
            return
        try:
            ed = self.editor
            line_no = int(ed.index("insert").split(".")[0])
            if self._code_typing_line is not None and line_no != self._code_typing_line:
                self._code_typing_line = None
            txt = self._line_text(line_no)
            line_is_code = self._line_is_code(line_no)
            pending = self._code_typing_line == line_no
            if (pending or line_is_code) and txt:
                if txt.strip() and txt != CODE_PLACEHOLDER and self._code_ph_ranges_in_line(line_no):
                    self._remove_code_placeholder(line_no)
                    txt = self._line_text(line_no)
                if txt:
                    ed.tag_add("code", f"{line_no}.0", f"{line_no}.end")
                self._code_typing_line = line_no
            elif pending and not txt:
                # 主动删空待输入代码行：恢复占位空格，保持该行属于代码块
                ed.insert(f"{line_no}.0", CODE_PLACEHOLDER, ("code", "code_ph"))
                ed.tag_add("code", f"{line_no}.0", f"{line_no}.end")
                ed.tag_add("sel", f"{line_no}.0", f"{line_no}.end")
                ed.mark_set("insert", f"{line_no}.end")
                self._code_typing_line = line_no
        except Exception:  # noqa: BLE001
            pass
        self._schedule_link_tags()

    def _on_editor_return(self, _event=None):
        if not self.current_path:
            return None
        try:
            ed = self.editor
            line_no = int(ed.index("insert").split(".")[0])
            pending = self._code_typing_line == line_no
            if not pending and not self._line_is_code(line_no):
                return None
            rng = self._selection_range()
            if rng:
                sel_txt = ed.get(rng[0], rng[1])
                if sel_txt == CODE_PLACEHOLDER:
                    ed.tag_remove("sel", "1.0", "end")
                else:
                    ed.delete(rng[0], rng[1])
                    ed.mark_set("insert", rng[0])
            if not self._line_text(line_no):
                # 当前代码行已被删空：保留占位空格，避免空行把代码块拆成普通段落
                ed.insert(f"{line_no}.0", CODE_PLACEHOLDER, ("code", "code_ph"))
                ed.mark_set("insert", f"{line_no}.end")
            # 代码块内换行：上一行保留（占位空格在序列化时按空代码行处理），
            # 新行继续放入占位空格并默认选中，直接输入即可覆盖。
            ed.insert("insert", "\n")
            new_line = int(ed.index("insert").split(".")[0])
            ed.insert("insert", CODE_PLACEHOLDER, ("code", "code_ph"))
            ed.tag_add("code", f"{new_line}.0", f"{new_line}.end")
            ed.tag_add("sel", f"{new_line}.0", f"{new_line}.end")
            ed.mark_set("insert", f"{new_line}.end")
            self._code_typing_line = new_line
            self._mark_dirty()
            ed.see("insert")
            return "break"
        except Exception:  # noqa: BLE001
            return None

    def insert_image_data_url(self, data_uri: str) -> bool:
        if not self.current_path:
            return False
        uri = str(data_uri or "")
        if not re.match(r"^data:image/[a-z0-9.+-]+;base64,", uri, re.I):
            return False
        try:
            ed = self.editor
            try:
                if ed.tag_ranges("sel") and self._selection_range():
                    rng = self._selection_range()
                    ed.delete(rng[0], rng[1])
            except Exception:  # noqa: BLE001
                pass
            photo = self._make_photo(uri)
            if photo is None:
                show_toast(self.host, "插入图片失败：无法解析该图片格式", 2600)
                return False
            ed.image_create("insert", image=photo)
            self._mark_dirty()
            ed.focus_set()
            return True
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"插入图片失败：{exc}", 2600)
            return False

    # ------------------------------------------------------------------ 常用文本操作（右键菜单 / 快捷键）
    def _has_selection(self) -> bool:
        try:
            return bool(self.editor.tag_ranges("sel"))
        except Exception:  # noqa: BLE001
            return False

    def copy_selection(self):
        if not self._has_selection():
            show_toast(self.host, "请先选中要复制的文本", 2200)
            return False
        try:
            self.editor.focus_set()
            self.editor.event_generate("<<Copy>>")
            show_toast(self.host, "已复制选中文本", 1800)
            return True
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"复制失败：{exc}", 2600)
            return False

    def cut_selection(self):
        if not self._has_selection():
            show_toast(self.host, "请先选中要剪切的文本", 2200)
            return False
        try:
            self.editor.focus_set()
            self.editor.event_generate("<<Cut>>")
            self._mark_dirty()
            return True
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"剪切失败：{exc}", 2600)
            return False

    def paste_clipboard(self):
        """粘贴：优先读取剪贴板图片（PNG / DIBV5 / DIB / BITMAP → PNG 内嵌），否则粘贴文本。"""
        if not self.current_path:
            show_toast(self.host, "请先新建或打开一篇笔记", 2400)
            return False
        info = {}
        try:
            info = clipboard_image_info() or {}
        except Exception:  # noqa: BLE001
            info = {}
        png = info.get("png")
        if png:
            ok = self.insert_image_data_url("data:image/png;base64," + base64.b64encode(png).decode("ascii"))
            if not ok:
                show_toast(self.host, "粘贴图片失败：无法在编辑器中显示该图片", 2600)
            return ok
        try:
            text = self.host.clipboard_get()
        except Exception:  # noqa: BLE001
            text = ""
        if not text:
            err = str(info.get("error") or "")
            if err:
                show_toast(self.host, f"粘贴图片失败：{err}", 2800)
            else:
                show_toast(self.host, "剪贴板中没有可粘贴的图片或文字", 2400)
            return False
        try:
            ed = self.editor
            rng = self._selection_range()
            if rng:
                ed.delete(rng[0], rng[1])
            ed.insert("insert", text)
            self._mark_dirty()
            self._schedule_link_tags()
            ed.see("insert")
            ed.focus_set()
            return True
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"粘贴失败：{exc}", 2600)
            return False

    def _on_ctrl_v(self, _event=None):
        self.paste_clipboard()
        return "break"

    def _on_ctrl_c(self, _event=None):
        if self._has_selection():
            try:
                self.editor.focus_set()
                self.editor.event_generate("<<Copy>>")
            except Exception:  # noqa: BLE001
                pass
        return "break"

    def _on_ctrl_x(self, _event=None):
        if self._has_selection():
            self.cut_selection()
        return "break"

    def paste_plain_text(self):
        """仅粘贴剪贴板纯文本（Ctrl+Shift+V / 右键菜单），不插入图片。"""
        if not self.current_path:
            show_toast(self.host, "请先新建或打开一篇笔记", 2400)
            return False
        try:
            text = self.host.clipboard_get()
        except Exception:  # noqa: BLE001
            text = ""
        if not text:
            show_toast(self.host, "剪贴板中没有可粘贴的文字", 2400)
            return False
        try:
            ed = self.editor
            rng = self._selection_range()
            if rng:
                ed.delete(rng[0], rng[1])
            ed.insert("insert", str(text))
            self._mark_dirty()
            self._schedule_link_tags()
            ed.see("insert")
            ed.focus_set()
            return True
        except Exception as exc:  # noqa: BLE001
            show_toast(self.host, f"粘贴为纯文本失败：{exc}", 2800)
            return False

    def _on_ctrl_shift_v(self, _event=None):
        self.paste_plain_text()
        return "break"

    def _on_editor_tab(self, event=None):
        """代码块内 Tab / Shift+Tab 缩进（4 个空格）；非代码块保留默认行为。"""
        if self._loading_editor or not self.current_path:
            return None
        shift = False
        try:
            shift = bool(event and (int(getattr(event, "state", 0) or 0) & 0x0001))
        except Exception:  # noqa: BLE001
            shift = False
        try:
            ed = self.editor
            insert_line = int(str(ed.index("insert")).split(".")[0])
            rng = self._selection_range()
            if rng:
                l1 = int(str(ed.index(rng[0])).split(".")[0])
                l2 = int(str(ed.index(rng[1])).split(".")[0])
                end_idx = str(ed.index(rng[1]))
                if end_idx.endswith(".0") and l2 > l1:
                    l2 -= 1
            else:
                l1 = l2 = insert_line
            code = (self._line_is_code(insert_line) or self._code_typing_line == insert_line)
            if rng and not code:
                code = all(self._line_is_code(ln) or not self._line_text(ln).strip() for ln in range(l1, l2 + 1))
            if not code:
                return None
            if shift:
                for ln in range(l1, l2 + 1):
                    txt = self._line_text(ln)
                    if txt.startswith("    "):
                        ed.delete(f"{ln}.0", f"{ln}.4")
                    elif txt.startswith("  "):
                        ed.delete(f"{ln}.0", f"{ln}.2")
            elif rng:
                for ln in range(l1, l2 + 1):
                    if self._line_text(ln) or ln <= l2:
                        ed.insert(f"{ln}.0", "    ", ("code",))
            else:
                ed.insert("insert", "    ", ("code",))
            self._mark_dirty()
            ed.see("insert")
            return "break"
        except Exception:  # noqa: BLE001
            return None

    def select_all(self):
        try:
            self.editor.focus_set()
            self.editor.tag_add("sel", "1.0", "end-1c")
            self.editor.mark_set("insert", "end-1c")
            self.editor.see("insert")
            return True
        except Exception:  # noqa: BLE001
            return False

    def _on_ctrl_a(self, _event=None):
        self.select_all()
        return "break"

    def _on_ctrl_s(self, _event=None):
        if not self.closed:
            self.save()
        return "break"

    # ---- v3.0.45：其他常用 Ctrl 组合（Ctrl+B / Ctrl+Z / Ctrl+Y / Ctrl+方向键 / Ctrl+Backspace / Ctrl+Delete）
    def _on_ctrl_b(self, _event=None):
        self.toggle_bold()
        return "break"

    def _on_ctrl_z(self, _event=None):
        self.undo_edit()
        return "break"

    def _on_ctrl_y(self, _event=None):
        self.redo_edit()
        return "break"

    @staticmethod
    def _word_span_left(line: str, col: int) -> int:
        i = min(max(0, int(col)), len(line))
        while i > 0 and line[i - 1].isspace():
            i -= 1
        while i > 0 and not line[i - 1].isspace():
            i -= 1
        return i

    @staticmethod
    def _word_span_right(line: str, col: int) -> int:
        i = min(max(0, int(col)), len(line))
        n = len(line)
        while i < n and line[i].isspace():
            i += 1
        while i < n and not line[i].isspace():
            i += 1
        return i

    def _ctrl_word_pos(self, direction: int) -> str:
        """返回从当前光标按词左 / 右移动后的文本索引。"""
        ed = self.editor
        insert = str(ed.index("insert"))
        ln_s, col_s = insert.split(".")
        ln, col = int(ln_s), int(col_s)
        line = ed.get(f"{ln}.0", f"{ln}.end")
        if direction < 0:
            if col <= 0:
                return f"{max(1, ln - 1)}.end"
            return f"{ln}.{self._word_span_left(line, col)}"
        if col >= len(line):
            return f"{ln + 1}.0" if ed.compare(f"{ln}.end", "<", "end-1c") else insert
        return f"{ln}.{self._word_span_right(line, col)}"

    def _ctrl_move_word(self, direction: int, extend: bool):
        if not self.current_path or self._loading_editor:
            return None
        try:
            ed = self.editor
            target = self._ctrl_word_pos(direction)
            if not extend:
                ed.tag_remove("sel", "1.0", "end")
                ed.mark_set("insert", target)
                ed.see("insert")
                return "break"
            rng = self._selection_range()
            cur = str(ed.index("insert"))
            anchor = None
            if rng:
                if cur == rng[0]:
                    anchor = rng[1]
                elif cur == rng[1]:
                    anchor = rng[0]
                else:
                    anchor = rng[1] if direction < 0 else rng[0]
            if anchor is None:
                anchor = cur
            ed.tag_remove("sel", "1.0", "end")
            if ed.compare(anchor, "<", target):
                ed.tag_add("sel", anchor, target)
            elif ed.compare(target, "<", anchor):
                ed.tag_add("sel", target, anchor)
            ed.mark_set("insert", target)
            ed.see("insert")
            return "break"
        except Exception:  # noqa: BLE001
            return None

    def _on_ctrl_left(self, event=None):
        return self._ctrl_move_word(-1, False)

    def _on_ctrl_right(self, event=None):
        return self._ctrl_move_word(1, False)

    def _on_ctrl_shift_left(self, event=None):
        return self._ctrl_move_word(-1, True)

    def _on_ctrl_shift_right(self, event=None):
        return self._ctrl_move_word(1, True)

    def _ctrl_delete_word(self, direction: int):
        if not self.current_path or self._loading_editor:
            return None
        try:
            ed = self.editor
            rng = self._selection_range()
            if rng:
                ed.delete(rng[0], rng[1])
                self._mark_dirty()
                return "break"
            insert = str(ed.index("insert"))
            target = self._ctrl_word_pos(direction)
            if ed.compare(target, "!=", insert):
                a, b = (target, insert) if ed.compare(target, "<", insert) else (insert, target)
                ed.delete(a, b)
                self._mark_dirty()
            return "break"
        except Exception:  # noqa: BLE001
            return None

    def _on_ctrl_backspace(self, _event=None):
        return self._ctrl_delete_word(-1)

    def _on_ctrl_delete(self, _event=None):
        return self._ctrl_delete_word(1)

    def undo_edit(self):
        try:
            self.editor.focus_set()
            self.editor.edit_undo()
        except Exception:  # noqa: BLE001
            pass

    def redo_edit(self):
        try:
            self.editor.focus_set()
            self.editor.edit_redo()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ 生命周期
    def _on_destroy(self, event):
        if event.widget is not self.win:
            return
        self.closed = True
        self._cancel_auto_save()
        self._cancel_draft_save()
        for attr in ("_search_job", "_link_job"):
            job = getattr(self, attr, None)
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except Exception:  # noqa: BLE001
                    pass
                setattr(self, attr, None)
        try:
            if getattr(self.controller, "_notes_win", None) is self:
                self.controller._notes_win = None
        except Exception:  # noqa: BLE001
            pass
        try:
            self.editor_menu.destroy()
        except Exception:  # noqa: BLE001
            pass

    def close(self):
        if self.closed:
            return True
        if not self._confirm_save_changes():
            return False
        try:
            self.win.destroy()
        except Exception:  # noqa: BLE001
            pass
        return True
