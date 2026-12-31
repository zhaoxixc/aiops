"""SSH 终端后端：调用 Windows 自带 OpenSSH（ssh.exe / ConPTY），提供连接配置、
终端屏幕模拟（VT100/xterm 常用序列）、长轮询读取与输入/窗口调整能力。

设计要点（借鉴 OxideTerm 的 SSH 连接管理）：
- 连接配置：自动读取 ~/.ssh/config 中的 Host 条目，并支持保存连接（v3.0.50 起密码认证主机的密码经本机加密后保存，
  点击主机可直接连接；未保存密码时仍在连接前询问本次密码，不落盘）；
- 认证方式：密码 / 私钥文件 / SSH Agent（OpenSSH 默认身份）；密码只通过终端输入自动应答，不写入命令行与日志；
- 主机指纹：默认 Trust On First Use（accept-new），已记录指纹不匹配时由 OpenSSH 拒绝连接；
- 终端模拟：服务端维护 VT 屏幕缓冲与回滚历史，三端（原生 / Tk / Web）只负责按快照绘制，
  因此全屏程序（vim、top 等）与中文宽字符在各端表现一致；
- 传输：/api/ssh/read 长轮询增量返回（光标移动、滚动输出、退出状态），输入与窗口调整走短请求。
"""
from __future__ import annotations

import codecs
import collections
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import uuid
from ctypes import wintypes
from pathlib import Path

from .secret import is_protected, protect_text, unprotect_text
from .util import DATA_DIR, load_json, save_json

IS_WINDOWS = os.name == "nt"

# ---------------------------------------------------------------- 配色与终端属性
DEFAULT_FG = "#dbe7f3"
DEFAULT_BG = "#0b1220"

ANSI_16 = (
    "#1c2430", "#e06c75", "#98c379", "#e5c07b", "#61afef", "#c678dd", "#56b6c2", "#c8d3df",
    "#5c6a7a", "#ff7b86", "#a9e28a", "#f5d38a", "#7cc4ff", "#d99bf0", "#6fd6e2", "#ffffff",
)

FLAG_BOLD = 1
FLAG_DIM = 2
FLAG_ITALIC = 4
FLAG_UNDERLINE = 8
FLAG_INVERSE = 16
FLAG_STRIKE = 32
FLAG_WIDE = 64       # 宽字符（占 2 列）
FLAG_CONT = 128      # 宽字符的后半格（占位，不输出文字）

_MAX_COLS = 240
_MAX_ROWS = 80
_MIN_COLS = 20
_MIN_ROWS = 5


def _color_256(n: int) -> str:
    n = max(0, min(255, int(n)))
    if n < 16:
        return ANSI_16[n]
    if n < 232:
        n -= 16
        r, g, b = n // 36, (n // 6) % 6, n % 6
        levels = (0, 95, 135, 175, 215, 255)
        return "#%02x%02x%02x" % (levels[r], levels[g], levels[b])
    level = 8 + (n - 232) * 10
    return "#%02x%02x%02x" % (level, level, level)


def _is_wide(ch: str) -> bool:
    if not ch:
        return False
    return unicodedata.east_asian_width(ch) in ("W", "F")


def _is_zero_width(ch: str) -> bool:
    if not ch:
        return False
    return unicodedata.category(ch) in ("Mn", "Me", "Cf")


def _marker_echo_regex(tokens):
    """匹配 AI 执行内部起止标记（含 TTY 回显的 echo __EBxxx__ / __EBxxx__ / __EExxx__）。"""
    toks = []
    for t in (tokens or []):
        s = str(t or "").strip()
        if s and s not in toks:
            toks.append(re.escape(s))
    if not toks:
        return None
    return re.compile(r"(?:echo\s+)?__(?:EB|EE)(?:" + "|".join(toks) + r")__")


def _is_marker_text(text: str, tokens) -> bool:
    rx = _marker_echo_regex(tokens)
    return bool(rx and text and "__E" in text and rx.search(text))


_PROMPT_TAIL_CHARS = "$#>%❯➜→»λ)]"
_PROMPT_END_CHARS = "$#%❯➜→»λ>"
_PROMPT_INLINE_RE = re.compile(r"(?:^|[\s\]\)])(?:[^\s]+[$#%❯➜→»λ>])\s+\S")


def _looks_like_prompt(text: str) -> bool:
    s = str(text or "").rstrip()
    return (not s) or s[-1] in _PROMPT_TAIL_CHARS


def _line_looks_like_prompt(text: str, allow_typed: bool = True) -> bool:
    """判断一行是否像 shell 提示符（可带当前已输入的命令）；用于清屏时保留提示符。"""
    s = str(text or "").rstrip()
    if not s:
        return False
    if s[-1] in _PROMPT_END_CHARS:
        return True
    if allow_typed and _PROMPT_INLINE_RE.search(s):
        return True
    return False


def _prompt_prefix_ok(prefix: str) -> bool:
    return _looks_like_prompt(prefix)


def _scrub_marker_line(line: str, tokens) -> str:
    """去掉一行中回显的内部标记片段；整行只剩提示符或标记时返回空字符串（调用方丢弃该行）。"""
    text = str(line or "")
    rx = _marker_echo_regex(tokens)
    if rx is None or "__E" not in text or not rx.search(text):
        return text
    cleaned = re.sub(r"[ \t]+$", "", rx.sub("", text))
    stripped = cleaned.strip()
    if not stripped or _looks_like_prompt(stripped):
        return ""
    return cleaned


class _Cell:
    __slots__ = ("ch", "fg", "bg", "flags")

    def __init__(self, ch: str = " ", fg: str = DEFAULT_FG, bg: str = DEFAULT_BG, flags: int = 0):
        self.ch = ch
        self.fg = fg
        self.bg = bg
        self.flags = flags

    def copy(self) -> "_Cell":
        return _Cell(self.ch, self.fg, self.bg, self.flags)

    def is_blank(self) -> bool:
        return self.ch == " " and self.bg == DEFAULT_BG and not (self.flags & ~FLAG_WIDE)


class TerminalScreen:
    """精简但完整的 xterm 风格终端屏幕：宽字符、颜色（16/256/真彩色）、回滚历史、备用屏幕。"""

    def __init__(self, cols: int = 100, rows: int = 30, history_limit: int = 1000):
        self.cols = self._clamp_cols(cols)
        self.rows = self._clamp_rows(rows)
        self.history_limit = int(history_limit)
        self.history: collections.deque = collections.deque(maxlen=self.history_limit)
        self._scrolled: list = []
        # 回滚历史被显式清空（CSI 3J / clear_all）时递增，供会话层通知三端强制重置
        self.hist_epoch = 0
        self.reset()

    @staticmethod
    def _clamp_cols(n) -> int:
        try:
            n = int(n)
        except (TypeError, ValueError):
            n = 100
        return max(_MIN_COLS, min(_MAX_COLS, n))

    @staticmethod
    def _clamp_rows(n) -> int:
        try:
            n = int(n)
        except (TypeError, ValueError):
            n = 30
        return max(_MIN_ROWS, min(_MAX_ROWS, n))

    # ---- 初始化 / 重置
    def reset(self):
        self.grid = [self._blank_row(self.cols) for _ in range(self.rows)]
        self.cx = 0
        self.cy = 0
        self.saved = None
        self.fg = DEFAULT_FG
        self.bg = DEFAULT_BG
        self.flags = 0
        self.cursor_visible = True
        self.autowrap = True
        self.wrap_pending = False
        self.scroll_top = 0
        self.scroll_bottom = self.rows - 1
        self.alt = False
        self._main_state = None
        self.title = ""
        self._pending = ""
        self._pending_osc = False
        self._last_char = ""
        self._version = 0
        self._snap_cache = None
        self._snap_cache_key = None
        self._hist_version = 0

    def _blank_row(self, cols: int) -> list:
        return [_Cell() for _ in range(cols)]

    def _touch(self):
        self._version += 1

    # ---- 尺寸
    def resize(self, cols: int, rows: int):
        cols = self._clamp_cols(cols)
        rows = self._clamp_rows(rows)
        if cols == self.cols and rows == self.rows:
            return
        old_rows = self.grid
        if rows < self.rows and not self.alt:
            drop = self.rows - rows
            for row in old_rows[:drop]:
                self._push_history(row)
        new_grid = [self._blank_row(cols) for _ in range(rows)]
        if rows >= self.rows:
            offset = rows - self.rows
            for i, row in enumerate(old_rows):
                new_grid[offset + i] = self._resize_row(row, cols)
            self.cy = min(rows - 1, self.cy + offset)
        else:
            offset = self.rows - rows
            for i in range(rows):
                src = old_rows[offset + i]
                new_grid[i] = self._resize_row(src, cols)
            self.cy = max(0, min(rows - 1, self.cy - offset))
        self.cols, self.rows = cols, rows
        self.grid = new_grid
        self.cx = max(0, min(cols - 1, self.cx))
        self.cy = max(0, min(rows - 1, self.cy))
        self.scroll_top = 0
        self.scroll_bottom = rows - 1
        self.wrap_pending = False
        if self.alt and self._main_state:
            self._main_state["cols"], self._main_state["rows"] = cols, rows
        self._snap_cache = None
        self._touch()

    @staticmethod
    def _resize_row(row: list, cols: int) -> list:
        if len(row) == cols:
            return row
        if len(row) > cols:
            out = row[:cols]
            if out and (out[-1].flags & FLAG_WIDE):
                # 截断宽字符前半格时补一个空格
                out[-1] = _Cell()
            return out
        return row + [_Cell() for _ in range(cols - len(row))]

    # ---- 历史与滚动
    def _push_history(self, row: list):
        runs = self._row_runs(row)
        if runs is None:
            runs = []
        self.history.append(runs)
        self._scrolled.append(runs)
        self._hist_version += 1

    def take_scrolled(self) -> list:
        out = self._scrolled
        self._scrolled = []
        return out

    def _scroll_up_region(self, n: int = 1, top: int | None = None, bottom: int | None = None):
        top = self.scroll_top if top is None else top
        bottom = self.scroll_bottom if bottom is None else bottom
        for _ in range(max(0, n)):
            if top == 0 and bottom == self.rows - 1 and not self.alt:
                self._push_history(self.grid[0])
            self.grid[top:bottom] = self.grid[top + 1:bottom + 1]
            self.grid[bottom] = self._blank_row(self.cols)

    def _scroll_down_region(self, n: int = 1, top: int | None = None, bottom: int | None = None):
        top = self.scroll_top if top is None else top
        bottom = self.scroll_bottom if bottom is None else bottom
        for _ in range(max(0, n)):
            self.grid[top + 1:bottom + 1] = self.grid[top:bottom]
            self.grid[top] = self._blank_row(self.cols)

    def _linefeed(self):
        if self.cy == self.scroll_bottom:
            self._scroll_up_region(1)
        elif self.cy < self.rows - 1:
            self.cy += 1

    def _reverse_index(self):
        if self.cy == self.scroll_top:
            self._scroll_down_region(1)
        elif self.cy > 0:
            self.cy -= 1

    def _newline(self):
        self.cx = 0
        self._linefeed()
        self.wrap_pending = False

    # ---- 打印与解析
    def feed(self, text: str):
        if not text:
            return
        data = self._pending + text
        self._pending = ""
        i = 0
        n = len(data)
        while i < n:
            ch = data[i]
            code = ord(ch)
            if self._pending_osc:
                # 收集 OSC，直到 BEL 或 ST
                end = -1
                idx_bel = data.find("\x07", i)
                idx_st = data.find("\x1b\\", i)
                if idx_bel >= 0 and (idx_st < 0 or idx_bel < idx_st):
                    end = idx_bel
                    body = data[i:end]
                    i = end + 1
                elif idx_st >= 0:
                    end = idx_st
                    body = data[i:end]
                    i = end + 2
                else:
                    self._pending = data[i:]
                    self._pending_osc = True
                    # 防止异常长 OSC 卡死内存
                    if len(self._pending) > 4096:
                        self._pending = ""
                        self._pending_osc = False
                    i = n
                    break
                self._handle_osc(body)
                self._pending_osc = False
                continue
            if code == 0x1B:  # ESC
                if i + 1 >= n:
                    self._pending = data[i:]
                    break
                nxt = data[i + 1]
                if nxt == "[":
                    j = i + 2
                    while j < n and not (0x40 <= ord(data[j]) <= 0x7E):
                        j += 1
                    if j >= n:
                        self._pending = data[i:]
                        break
                    params = data[i + 2:j]
                    final = data[j]
                    self._handle_csi(params, final)
                    i = j + 1
                    continue
                if nxt == "]":
                    self._pending_osc = True
                    i += 2
                    continue
                if nxt in "()*+-./#":
                    i += 3
                    continue
                self._handle_esc(nxt)
                i += 2
                continue
            if code == 0x0D:
                self.cx = 0
                self.wrap_pending = False
                i += 1
                continue
            if code == 0x0A or code == 0x0B or code == 0x0C:
                self._linefeed()
                self.wrap_pending = False
                i += 1
                continue
            if code == 0x08:
                if self.cx > 0:
                    self.cx -= 1
                self.wrap_pending = False
                i += 1
                continue
            if code == 0x09:
                step = 8 - (self.cx % 8)
                self.cx = min(self.cols - 1, self.cx + step)
                self.wrap_pending = False
                i += 1
                continue
            if code == 0x07 or code < 0x20 or code == 0x7F:
                i += 1
                continue
            if _is_zero_width(ch):
                # 组合字符附加到前一个字符
                if self.cx > 0 or self.wrap_pending:
                    col = self.cx if self.wrap_pending else self.cx - 1
                    col = max(0, min(self.cols - 1, col))
                    cell = self.grid[self.cy][col]
                    if cell.flags & FLAG_CONT and col > 0:
                        cell = self.grid[self.cy][col - 1]
                    cell.ch += ch
                i += 1
                continue
            self._put_char(ch)
            i += 1
        if data:
            self._touch()

    def _put_char(self, ch: str, changed: bool = False):
        wide = _is_wide(ch)
        width = 2 if wide else 1
        if self.wrap_pending:
            if self.autowrap:
                self._newline()
            else:
                self.wrap_pending = False
                self.cx = self.cols - 1
        if wide and self.cx >= self.cols - 1:
            if self.autowrap:
                self._newline()
            else:
                self.cx = max(0, self.cols - 2)
        row = self.grid[self.cy]
        cell = row[self.cx]
        if cell.flags & FLAG_CONT and self.cx > 0:
            row[self.cx - 1] = _Cell()
        flags = self.flags | (FLAG_WIDE if wide else 0)
        row[self.cx] = _Cell(ch, self.fg, self.bg, flags)
        if wide and self.cx + 1 < self.cols:
            row[self.cx + 1] = _Cell("", self.fg, self.bg, FLAG_CONT)
        else:
            # 覆盖了某个宽字符的前半格时清理其后半格
            if self.cx + 1 < self.cols and (row[self.cx + 1].flags & FLAG_CONT):
                row[self.cx + 1] = _Cell()
        self._last_char = ch
        self.cx += width
        if self.cx >= self.cols:
            if self.autowrap:
                self.cx = self.cols - 1
                self.wrap_pending = True
            else:
                self.cx = self.cols - 1

    # ---- 转义处理
    def _handle_esc(self, nxt: str):
        if nxt == "7":
            self.saved = (self.cx, self.cy, self.fg, self.bg, self.flags)
        elif nxt == "8":
            self._restore_cursor()
        elif nxt == "D":
            self._linefeed()
        elif nxt == "E":
            self.cx = 0
            self._linefeed()
        elif nxt == "M":
            self._reverse_index()
        elif nxt == "H":
            self.cx = max(0, self.cx - 1)
        elif nxt == "c":
            self.reset()
            self._touch()
        elif nxt == "=" or nxt == ">":
            pass

    def _restore_cursor(self):
        if self.saved is not None:
            self.cx, self.cy, self.fg, self.bg, self.flags = self.saved
            self.cx = max(0, min(self.cols - 1, self.cx))
            self.cy = max(0, min(self.rows - 1, self.cy))

    def _handle_osc(self, body: str):
        try:
            code, _, rest = body.partition(";")
            if code in ("0", "1", "2"):
                self.title = rest[:200]
                self._touch()
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _parse_params(raw: str) -> tuple[str, list[int]]:
        prefix = ""
        if raw and raw[0] in "?>=!<":
            prefix = raw[0]
            raw = raw[1:]
        nums: list[int] = []
        for part in raw.split(";"):
            if part == "":
                nums.append(0)
            else:
                try:
                    nums.append(int(re.split(r"[:]", part)[0] or "0"))
                except ValueError:
                    nums.append(0)
        return prefix, nums

    @staticmethod
    def _p(nums: list[int], idx: int, default: int = 1) -> int:
        if idx < len(nums) and nums[idx] != 0:
            return nums[idx]
        return default

    def _handle_csi(self, raw: str, final: str):
        prefix, nums = self._parse_params(raw)
        if prefix == "?":
            if final in ("h", "l") and nums:
                enable = final == "h"
                for code in nums:
                    if code == 25:
                        self.cursor_visible = enable
                    elif code in (47, 1047, 1049):
                        if enable and not self.alt:
                            self._enter_alt()
                        elif not enable and self.alt:
                            self._leave_alt()
                    elif code == 7:
                        self.autowrap = enable
            return
        if prefix in (">", "=", "<"):
            return
        if final == "m":
            self._handle_sgr(raw)
            return
        if final == "A":
            self.cy = max(self.scroll_top if self.scroll_top <= self.cy else 0, self.cy - self._p(nums, 0))
            self.wrap_pending = False
        elif final == "B":
            self.cy = min(self.scroll_bottom if self.scroll_bottom >= self.cy else self.rows - 1,
                          self.cy + self._p(nums, 0))
            self.wrap_pending = False
        elif final == "C":
            self.cx = min(self.cols - 1, self.cx + self._p(nums, 0))
            self.wrap_pending = False
        elif final == "D":
            self.cx = max(0, self.cx - self._p(nums, 0))
            self.wrap_pending = False
        elif final == "E":
            self.cy = min(self.rows - 1, self.cy + self._p(nums, 0))
            self.cx = 0
            self.wrap_pending = False
        elif final == "F":
            self.cy = max(0, self.cy - self._p(nums, 0))
            self.cx = 0
            self.wrap_pending = False
        elif final == "G" or final == "`":
            self.cx = max(0, min(self.cols - 1, self._p(nums, 0) - 1))
            self.wrap_pending = False
        elif final == "d":
            self.cy = max(0, min(self.rows - 1, self._p(nums, 0) - 1))
            self.wrap_pending = False
        elif final in ("H", "f"):
            row = self._p(nums, 0, 1) - 1
            col = self._p(nums, 1, 1) - 1
            self.cy = max(0, min(self.rows - 1, row))
            self.cx = max(0, min(self.cols - 1, col))
            self.wrap_pending = False
        elif final == "J":
            self._erase_display(nums[0] if nums else 0)
        elif final == "K":
            self._erase_line(nums[0] if nums else 0)
        elif final == "L":
            self._insert_lines(self._p(nums, 0))
        elif final == "M":
            self._delete_lines(self._p(nums, 0))
        elif final == "P":
            self._delete_chars(self._p(nums, 0))
        elif final == "@":
            self._insert_chars(self._p(nums, 0))
        elif final == "X":
            self._erase_chars(self._p(nums, 0))
        elif final == "S":
            self._scroll_logical(self._p(nums, 0))
        elif final == "T":
            self._scroll_down_region(self._p(nums, 0), 0, self.rows - 1)
        elif final == "r" and prefix == "":
            top = self._p(nums, 0, 1) - 1
            bottom = self._p(nums, 1, self.rows) - 1
            if top < bottom:
                self.scroll_top = max(0, top)
                self.scroll_bottom = min(self.rows - 1, bottom)
                self.cy = self.scroll_top
                self.cx = 0
                self.wrap_pending = False
        elif final == "s":
            self.saved = (self.cx, self.cy, self.fg, self.bg, self.flags)
        elif final == "u":
            self._restore_cursor()
        elif final == "b":
            for _ in range(self._p(nums, 0)):
                if self._last_char:
                    self._put_char(self._last_char)
        elif final == "n":
            pass  # 设备状态查询：忽略
        elif final == "t":
            pass  # 窗口操作：忽略
        elif final == "c":
            pass

    def _scroll_logical(self, n: int):
        # SU：整屏向上滚动 n 行
        self._scroll_up_region(n, 0, self.rows - 1)

    def _enter_alt(self):
        self._main_state = {
            "grid": self.grid, "cx": self.cx, "cy": self.cy, "fg": self.fg, "bg": self.bg,
            "flags": self.flags, "scroll_top": self.scroll_top, "scroll_bottom": self.scroll_bottom,
            "cols": self.cols, "rows": self.rows,
        }
        self.alt = True
        self.grid = [self._blank_row(self.cols) for _ in range(self.rows)]
        self.cx = self.cy = 0
        self.scroll_top, self.scroll_bottom = 0, self.rows - 1
        self.wrap_pending = False
        self._snap_cache = None

    def _leave_alt(self):
        state = self._main_state
        self.alt = False
        self._main_state = None
        if state:
            self.grid = state["grid"]
            self.cx, self.cy = state["cx"], state["cy"]
            self.scroll_top, self.scroll_bottom = state["scroll_top"], state["scroll_bottom"]
            self.cols, self.rows = state["cols"], state["rows"]
            self.fg, self.bg, self.flags = state["fg"], state["bg"], state["flags"]
        else:
            self.grid = [self._blank_row(self.cols) for _ in range(self.rows)]
            self.cx = self.cy = 0
        self.wrap_pending = False
        self._snap_cache = None

    def _handle_sgr(self, raw: str):
        if raw == "":
            raw = "0"
        parts = [p for p in raw.split(";")]
        i = 0
        while i < len(parts):
            token = parts[i]
            if token == "":
                code = 0
            else:
                try:
                    code = int(token.split(":")[0] or "0")
                except ValueError:
                    code = 0
            if code == 0:
                self.fg, self.bg, self.flags = DEFAULT_FG, DEFAULT_BG, 0
            elif code == 1:
                self.flags |= FLAG_BOLD
            elif code == 2:
                self.flags |= FLAG_DIM
            elif code == 3:
                self.flags |= FLAG_ITALIC
            elif code == 4:
                self.flags |= FLAG_UNDERLINE
            elif code == 7:
                self.flags |= FLAG_INVERSE
            elif code == 9:
                self.flags |= FLAG_STRIKE
            elif code == 22:
                self.flags &= ~(FLAG_BOLD | FLAG_DIM)
            elif code == 23:
                self.flags &= ~FLAG_ITALIC
            elif code == 24:
                self.flags &= ~FLAG_UNDERLINE
            elif code == 27:
                self.flags &= ~FLAG_INVERSE
            elif code == 29:
                self.flags &= ~FLAG_STRIKE
            elif 30 <= code <= 37:
                self.fg = ANSI_16[code - 30]
            elif code == 39:
                self.fg = DEFAULT_FG
            elif 40 <= code <= 47:
                self.bg = ANSI_16[code - 40]
            elif code == 49:
                self.bg = DEFAULT_BG
            elif 90 <= code <= 97:
                self.fg = ANSI_16[8 + code - 90]
            elif 100 <= code <= 107:
                self.bg = ANSI_16[8 + code - 100]
            elif code in (38, 48):
                # 解析 38;5;n / 38;2;r;g;b（也兼容冒号子参数 38:5:n / 38:2:r:g:b）
                sub = []
                if ":" in token:
                    sub = token.split(":")[1:]
                elif i + 1 < len(parts) and parts[i + 1] == "5" and i + 2 < len(parts):
                    sub = parts[i + 1:i + 3]
                    i += 2
                elif i + 1 < len(parts) and parts[i + 1] == "2" and i + 4 < len(parts):
                    sub = parts[i + 1:i + 5]
                    i += 4
                color = None
                try:
                    if sub and sub[0] == "5" and len(sub) >= 2:
                        color = _color_256(int(sub[1]))
                    elif sub and sub[0] == "2" and len(sub) >= 4:
                        r, g, b = (max(0, min(255, int(x))) for x in sub[1:4])
                        color = "#%02x%02x%02x" % (r, g, b)
                except (ValueError, TypeError):
                    color = None
                if color:
                    if code == 38:
                        self.fg = color
                    else:
                        self.bg = color
            i += 1

    # ---- 擦除与编辑
    def _erase_range(self, row: int, start: int, end: int):
        for col in range(max(0, start), min(self.cols, end)):
            self.grid[row][col] = _Cell(" ", DEFAULT_FG, self.bg, 0) if self.bg != DEFAULT_BG else _Cell()

    def _erase_line(self, mode: int):
        if mode == 0:
            self._erase_range(self.cy, self.cx, self.cols)
        elif mode == 1:
            self._erase_range(self.cy, 0, self.cx + 1)
        else:
            self._erase_range(self.cy, 0, self.cols)
        self.wrap_pending = False

    def _erase_display(self, mode: int):
        if mode == 3:
            # CSI 3J：仅清除回滚历史（xterm 的 Erase Saved Lines），可见屏幕由 CSI 2J/H 处理
            self.clear_scrollback()
            self.wrap_pending = False
            return
        if mode == 0:
            self._erase_range(self.cy, self.cx, self.cols)
            for r in range(self.cy + 1, self.rows):
                self._erase_range(r, 0, self.cols)
        elif mode == 1:
            for r in range(0, self.cy):
                self._erase_range(r, 0, self.cols)
            self._erase_range(self.cy, 0, self.cx + 1)
        else:
            for r in range(self.rows):
                self._erase_range(r, 0, self.cols)
        self.wrap_pending = False

    def clear_scrollback(self):
        """清空回滚历史并递增 hist_epoch（供 CSI 3J 与会话清屏使用）。"""
        self.history.clear()
        self._scrolled = []
        self._hist_version += 1
        self.hist_epoch += 1
        self._snap_cache = None
        self._snap_cache_key = None
        self._touch()

    def clear_all(self):
        """完整清屏：清空可见屏幕、回滚历史、滚动区域与光标/样式状态（不重置标题）。"""
        self.grid = [self._blank_row(self.cols) for _ in range(self.rows)]
        self.cx = 0
        self.cy = 0
        self.saved = None
        self.fg = DEFAULT_FG
        self.bg = DEFAULT_BG
        self.flags = 0
        self.cursor_visible = True
        self.autowrap = True
        self.wrap_pending = False
        self.scroll_top = 0
        self.scroll_bottom = self.rows - 1
        self.alt = False
        self._main_state = None
        self._last_char = ""
        self._pending = ""
        self._pending_osc = False
        self.clear_scrollback()
        self._snap_cache = None
        self._snap_cache_key = None
        self._touch()

    def _row_plain(self, row_idx: int) -> str:
        row = self.grid[row_idx] if 0 <= row_idx < len(self.grid) else []
        return "".join(cell.ch for cell in row if not (cell.flags & FLAG_CONT)).rstrip()

    def clear_keep_prompt(self):
        """类似执行 `clear` 后的清屏：清空屏幕与回滚历史，但把当前 shell 提示符行保留在首行。"""
        prompt_row = -1
        prompt_cx = 0
        # 1) 优先看光标所在行（用户可能已在提示符后输入了命令，Ctrl+L 风格保留该行）
        cur_text = self._row_plain(self.cy)
        if cur_text and _line_looks_like_prompt(cur_text, allow_typed=True):
            prompt_row = self.cy
            prompt_cx = self.cx
        else:
            # 2) 否则从底部向上找最近的非空行，仅当它本身就是提示符行时保留
            for r in range(self.rows - 1, -1, -1):
                line = self._row_plain(r)
                if not line:
                    continue
                if _line_looks_like_prompt(line, allow_typed=False):
                    prompt_row = r
                    last_col = -1
                    for idx, cell in enumerate(self.grid[r]):
                        if not cell.is_blank() and not (cell.flags & FLAG_CONT):
                            last_col = idx
                    prompt_cx = max(0, min(self.cols - 1, last_col + 1))
                break
        saved_row = None
        if prompt_row >= 0:
            saved_row = [cell.copy() for cell in self.grid[prompt_row]]
        self.clear_all()
        if saved_row is not None:
            self.grid[0] = saved_row
            self.cx = max(0, min(self.cols, prompt_cx))
            self.cy = 0
            self._snap_cache = None
            self._snap_cache_key = None
            self._touch()

    def _erase_chars(self, n: int):
        self._erase_range(self.cy, self.cx, self.cx + n)

    def _insert_chars(self, n: int):
        row = self.grid[self.cy]
        n = max(1, min(n, self.cols - self.cx))
        row[self.cx:self.cols] = [_Cell() for _ in range(n)] + row[self.cx:self.cols - n]

    def _delete_chars(self, n: int):
        row = self.grid[self.cy]
        n = max(1, min(n, self.cols - self.cx))
        del row[self.cx:self.cx + n]
        row.extend(_Cell() for _ in range(n))
        if len(row) > self.cols:
            del row[self.cols:]

    def _insert_lines(self, n: int):
        if not (self.scroll_top <= self.cy <= self.scroll_bottom):
            return
        for _ in range(max(1, n)):
            self.grid[self.cy + 1:self.scroll_bottom + 1] = self.grid[self.cy:self.scroll_bottom]
            self.grid[self.cy] = self._blank_row(self.cols)

    def _delete_lines(self, n: int):
        if not (self.scroll_top <= self.cy <= self.scroll_bottom):
            return
        for _ in range(max(1, n)):
            self.grid[self.cy:self.scroll_bottom] = self.grid[self.cy + 1:self.scroll_bottom + 1]
            self.grid[self.scroll_bottom] = self._blank_row(self.cols)
        self.cx = 0

    # ---- 快照（供三端渲染）
    def _resolve_colors(self, fg: str, bg: str, flags: int) -> tuple[str, str, int]:
        out_flags = flags & (FLAG_BOLD | FLAG_DIM | FLAG_ITALIC | FLAG_UNDERLINE | FLAG_STRIKE)
        if flags & FLAG_INVERSE:
            nfg = bg if bg != DEFAULT_BG else DEFAULT_BG
            nbg = fg if fg != DEFAULT_FG else DEFAULT_FG
            if nfg == DEFAULT_BG and nbg == DEFAULT_FG:
                nfg, nbg = DEFAULT_FG, DEFAULT_BG
            return nfg, nbg, out_flags
        return fg, bg, out_flags

    def _row_runs(self, row: list):
        cols = self.cols
        last = -1
        for idx in range(min(cols, len(row)) - 1, -1, -1):
            cell = row[idx]
            if not cell.is_blank() and not (cell.flags & FLAG_CONT):
                last = idx
                break
            if (cell.flags & FLAG_CONT) and idx > 0 and not row[idx - 1].is_blank():
                last = idx
                break
        if last < 0:
            return []
        runs = []
        cur = None  # [start_col, text, fg, bg, flags]
        col = 0
        while col <= last and col < len(row):
            cell = row[col]
            if cell.flags & FLAG_CONT:
                col += 1
                continue
            fg, bg, flags = self._resolve_colors(cell.fg, cell.bg, cell.flags)
            if cur is not None and cur[2] == fg and cur[3] == bg and cur[4] == flags and cur[0] + _runs_cells(cur[1]) == col:
                cur[1] += cell.ch
            else:
                if cur is not None:
                    runs.append(cur)
                cur = [col, cell.ch, fg, bg, flags]
            col += 2 if (cell.flags & FLAG_WIDE) else 1
        if cur is not None:
            runs.append(cur)
        return runs

    def snapshot(self, include_history: bool = False, history_tail: int = 500) -> dict:
        key = (self._version, self._hist_version if include_history else 0, history_tail if include_history else 0)
        if self._snap_cache is not None and self._snap_cache_key == key:
            return self._snap_cache
        lines = [{"runs": self._row_runs(row)} for row in self.grid]
        data = {
            "cols": self.cols,
            "rows": self.rows,
            "cursor": [self.cy, self.cx],
            "cursor_visible": bool(self.cursor_visible),
            "title": self.title,
            "alt": bool(self.alt),
            "lines": lines,
        }
        if include_history:
            hist = list(self.history)
            if history_tail > 0 and len(hist) > history_tail:
                hist = hist[-history_tail:]
            data["history"] = [{"runs": runs} for runs in hist]
            data["history_total"] = len(self.history)
        self._snap_cache = data
        self._snap_cache_key = key
        return data

    def plain_lines(self) -> list[str]:
        def line_text(runs) -> str:
            text = ""
            col = 0
            for run in runs:
                start, chunk = run[0], run[1]
                if start > col:
                    text += " " * (start - col)
                text += chunk
                col = start + _runs_cells(chunk)
            return text.rstrip()

        out = [line_text(r) for r in self.history]
        out.extend(line_text(self._row_runs(row)) for row in self.grid)
        return out

    def plain_text(self) -> str:
        lines = self.plain_lines()
        while lines and not lines[-1]:
            lines.pop()
        return "\n".join(lines)

    # ---- AI 内部标记清理（不把 echo __EBxxxxxx__ / __EExxxxxx__ 暴露给终端画面）
    @staticmethod
    def _is_internal_marker_row(row: list, tokens: list) -> bool:
        try:
            text = "".join(cell.ch for cell in row).strip()
        except Exception:  # noqa: BLE001
            return False
        if not text or "__E" not in text:
            return False
        # 只要行里出现内部起止标记（裸标记、echo 回显、提示符前缀或折行残留）就整行清理
        return _is_marker_text(text, tokens)

    def purge_internal_markers(self, tokens) -> bool:
        """从屏幕与回滚历史中移除 AI 执行命令用的内部起止标记行（仅清理位于光标上方/历史中的已完成行）。"""
        toks = [str(t) for t in (tokens or []) if t]
        if not toks:
            return False
        changed = False
        if self.history:
            tail_n = min(len(self.history), 64)
            hist = list(self.history)
            head, tail = hist[:-tail_n], hist[-tail_n:]
            kept_tail = [row for row in tail if not self._is_internal_marker_row(row, toks)]
            if len(kept_tail) != len(tail):
                self.history = collections.deque(head + kept_tail, maxlen=self.history_limit)
                changed = True
        removed = 0
        kept_rows = []
        for idx, row in enumerate(self.grid):
            if idx < self.cy and self._is_internal_marker_row(row, toks):
                removed += 1
                continue
            kept_rows.append(row)
        if removed:
            while len(kept_rows) < self.rows:
                kept_rows.append(self._blank_row(self.cols))
            self.grid = kept_rows[: self.rows]
            self.cy = max(0, min(self.rows - 1, self.cy - removed))
            changed = True
        if changed:
            self._touch()
            self._snap_cache = None
            self._snap_cache_key = None
        return changed


def _runs_cells(text: str) -> int:
    total = 0
    for ch in text:
        if _is_zero_width(ch):
            continue
        total += 2 if _is_wide(ch) else 1
    return total


# ---------------------------------------------------------------- OpenSSH 探测与配置
def find_ssh() -> str:
    """定位 ssh.exe：环境变量 ITEXE_SSH_EXE（测试/自定义）→ 系统 OpenSSH → PATH。"""
    override = str(os.environ.get("ITEXE_SSH_EXE") or "").strip()
    if override and Path(override).exists():
        return override
    candidates = []
    if IS_WINDOWS:
        windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
        candidates.append(Path(windir) / "System32" / "OpenSSH" / "ssh.exe")
        if os.environ.get("ProgramFiles"):
            candidates.append(Path(os.environ["ProgramFiles"]) / "OpenSSH" / "ssh.exe")
        if os.environ.get("ProgramFiles(x86)"):
            candidates.append(Path(os.environ["ProgramFiles(x86)"]) / "OpenSSH" / "ssh.exe")
    for path in candidates:
        if path.is_file():
            return str(path)
    found = shutil.which("ssh") or shutil.which("ssh.exe")
    return found or ""


def _run_version(ssh_path: str) -> str:
    if not ssh_path:
        return ""
    if str(os.environ.get("ITEXE_SSH_EXE") or "").strip().lower().endswith(".py"):
        return "SSH (test wrapper)"
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run([ssh_path, "-V"], capture_output=True, timeout=4, creationflags=flags)
        text = (proc.stderr or proc.stdout or b"").decode("utf-8", "replace").strip()
        return text.splitlines()[0] if text else ""
    except Exception:  # noqa: BLE001
        return ""


def _ssh_dir() -> Path:
    return Path.home() / ".ssh"


def discover_private_keys() -> list[dict]:
    """枚举 ~/.ssh 下可直接用于公钥认证的私钥文件（不读取内容，只做文件头判断）。"""
    out = []
    folder = _ssh_dir()
    try:
        if not folder.is_dir():
            return out
        ignore = {"known_hosts", "known_hosts.old", "authorized_keys", "config", "environment", "rc"}
        for p in sorted(folder.iterdir(), key=lambda x: x.name.lower()):
            if not p.is_file():
                continue
            name = p.name
            lname = name.lower()
            if lname in ignore or lname.startswith("known_hosts") or lname.endswith(".pub"):
                continue
            try:
                if p.stat().st_size > 1024 * 128:
                    continue
                head = p.read_bytes()[:80]
            except OSError:
                continue
            if b"PRIVATE KEY" not in head:
                continue
            kind = "ed25519" if b"OPENSSH" in head and lname.startswith("id_ed25519") else (
                "rsa" if "rsa" in lname else ("ecdsa" if "ecdsa" in lname else "key"))
            out.append({"name": name, "path": str(p), "type": kind})
            if len(out) >= 24:
                break
    except Exception:  # noqa: BLE001
        pass
    return out


def _expand_value(value: str) -> str:
    value = str(value or "").strip().strip('"')
    home = str(Path.home())
    value = value.replace("%d", home).replace("%u", os.environ.get("USERNAME") or "")
    return os.path.expanduser(value)


def parse_ssh_config(path: Path | None = None) -> list[dict]:
    """解析 ~/.ssh/config 的 Host 条目（忽略通配符主机），返回可一键填入的连接列表。"""
    cfg_path = Path(path) if path else _ssh_dir() / "config"
    try:
        text = cfg_path.read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return []
    hosts: list[dict] = []
    current = None
    in_block = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        # 允许行尾注释（简单处理，不在引号内）
        m = re.match(r"^([A-Za-z][A-Za-z0-9]*)\s*(?:=|\s)\s*(.*)$", line)
        if not m:
            continue
        key = m.group(1).lower()
        value = m.group(2).strip()
        if value and value[0] in "\"'" and value[-1] == value[0]:
            value = value[1:-1]
        if key == "host":
            if current is not None:
                hosts.append(current)
            names = [n for n in value.split() if n]
            concrete = [n for n in names if not any(ch in n for ch in "*?!") and not n.startswith("-")]
            if concrete:
                current = {
                    "alias": concrete[0], "name": concrete[0], "host": concrete[0], "port": 22, "user": "",
                    "identity_file": "", "proxy_jump": "", "source": "config", "label": concrete[0],
                }
                in_block = True
            else:
                current = None
                in_block = False
            continue
        if not in_block or current is None:
            continue
        if key == "hostname":
            current["host"] = value
        elif key == "user":
            current["user"] = value
        elif key == "port":
            try:
                port = int(value)
                if 0 < port < 65536:
                    current["port"] = port
            except ValueError:
                pass
        elif key == "identityfile":
            current["identity_file"] = _expand_value(value)
        elif key == "proxyjump":
            current["proxy_jump"] = "" if value.lower() == "none" else value
    if current is not None:
        hosts.append(current)
    for h in hosts:
        label = h.get("alias") or h.get("host") or ""
        user = h.get("user") or ""
        host = h.get("host") or ""
        h["label"] = label
        h["subtitle"] = (user + "@" if user else "") + host + ((":" + str(h.get("port"))) if h.get("port") not in (22, None) else "")
    return hosts[:80]


# ---------------------------------------------------------------- 已保存连接（不保存密码）
def _connections_path() -> Path:
    return DATA_DIR / "ssh_connections.json"


def _settings_path() -> Path:
    return DATA_DIR / "ssh_settings.json"


DEFAULT_SETTINGS = {
    "font_size": 13,
    "default_save_log": False,
    "default_log_dir": "",
    "trust_new": True,
    "ai_exec_enabled": True,
    "ai_max_rounds": 12,
}


def get_settings() -> dict:
    """读取 SSH 终端默认设置（终端字号 / 日志默认项 / 信任新主机 / 模型执行开关）。"""
    raw = load_json(_settings_path(), {})
    data = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULT_SETTINGS)
    try:
        font_size = int(data.get("font_size", out["font_size"]))
    except (TypeError, ValueError):
        font_size = out["font_size"]
    out["font_size"] = max(10, min(20, font_size))
    out["default_save_log"] = bool(data.get("default_save_log", out["default_save_log"]))
    out["default_log_dir"] = str(data.get("default_log_dir") or "").strip()[:500]
    out["trust_new"] = bool(data.get("trust_new", out["trust_new"]))
    out["ai_exec_enabled"] = bool(data.get("ai_exec_enabled", out["ai_exec_enabled"]))
    try:
        rounds = int(data.get("ai_max_rounds", out["ai_max_rounds"]))
    except (TypeError, ValueError):
        rounds = out["ai_max_rounds"]
    out["ai_max_rounds"] = max(1, min(30, rounds))
    return out


def save_settings(payload: dict) -> dict:
    """保存 SSH 终端默认设置（仅非敏感项，写入 data/ssh_settings.json）。"""
    data = payload if isinstance(payload, dict) else {}
    cur = get_settings()
    merged = dict(cur)
    if "font_size" in data:
        try:
            merged["font_size"] = max(10, min(20, int(data.get("font_size"))))
        except (TypeError, ValueError):
            pass
    if "default_save_log" in data:
        merged["default_save_log"] = bool(data.get("default_save_log"))
    if "default_log_dir" in data:
        merged["default_log_dir"] = str(data.get("default_log_dir") or "").strip()[:500]
    if "trust_new" in data:
        merged["trust_new"] = bool(data.get("trust_new"))
    if "ai_exec_enabled" in data:
        merged["ai_exec_enabled"] = bool(data.get("ai_exec_enabled"))
    if "ai_max_rounds" in data:
        try:
            merged["ai_max_rounds"] = max(1, min(30, int(data.get("ai_max_rounds"))))
        except (TypeError, ValueError):
            pass
    raw = load_json(_settings_path(), {})
    if isinstance(raw, dict) and isinstance(raw.get("host_groups"), list):
        merged["host_groups"] = raw.get("host_groups")
    save_json(_settings_path(), merged)
    return get_settings()


def _clean_host_group(value) -> str:
    name = re.sub(r"[\r\n\t]+", " ", str(value or "")).strip()
    return name[:60]


def _stored_host_groups() -> list[str]:
    raw = load_json(_settings_path(), {})
    src = raw.get("host_groups") if isinstance(raw, dict) else []
    out: list[str] = []
    if isinstance(src, list):
        for item in src:
            g = _clean_host_group(item)
            if g and g not in out:
                out.append(g)
    return out


def _write_stored_host_groups(names: list[str]) -> None:
    raw = load_json(_settings_path(), {})
    data = dict(raw) if isinstance(raw, dict) else {}
    data["host_groups"] = list(names)
    save_json(_settings_path(), data)


def list_host_groups() -> list[str]:
    """SSH 主机分组（显式创建的空分组 + 已保存连接中出现的分组，按创建/出现顺序去重）。"""
    out = _stored_host_groups()
    for item in list_connections():
        g = _clean_host_group(item.get("group"))
        if g and g not in out:
            out.append(g)
    return out


def create_host_group(name) -> list[str]:
    """创建 SSH 主机分组（允许空分组；同名忽略）。"""
    g = _clean_host_group(name)
    if not g:
        raise ValueError("请填写分组名称")
    groups = _stored_host_groups()
    if g not in groups:
        groups.append(g)
        _write_stored_host_groups(groups)
    return list_host_groups()


def rename_host_group(old_name, new_name) -> list[str]:
    """重命名 SSH 主机分组，并同步更新已保存连接的分组字段；新名已存在时合并。"""
    old = _clean_host_group(old_name)
    new = _clean_host_group(new_name)
    if not old:
        raise ValueError("请选择要重命名的分组")
    if not new:
        raise ValueError("请填写新的分组名称")
    if old == new:
        return list_host_groups()
    groups = []
    for g in _stored_host_groups():
        target = new if g == old else g
        if target not in groups:
            groups.append(target)
    _write_stored_host_groups(groups)
    items = list_connections()
    changed = False
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    for item in items:
        if _clean_host_group(item.get("group")) == old:
            item["group"] = new
            item["updated_at"] = now
            changed = True
    if changed:
        _write_connections(items)
    return list_host_groups()


def delete_host_group(name) -> list[str]:
    """删除 SSH 主机分组；组内已保存主机保留并改为未分组。"""
    g = _clean_host_group(name)
    if not g:
        raise ValueError("请选择要删除的分组")
    groups = [x for x in _stored_host_groups() if x != g]
    _write_stored_host_groups(groups)
    items = list_connections()
    changed = False
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    for item in items:
        if _clean_host_group(item.get("group")) == g:
            item["group"] = ""
            item["updated_at"] = now
            changed = True
    if changed:
        _write_connections(items)
    return list_host_groups()


def default_log_dir() -> Path:
    """SSH 终端日志默认保存目录（data/ssh_logs）。"""
    return DATA_DIR / "ssh_logs"


def _resolve_log_dir(log_dir) -> Path:
    raw = str(log_dir or "").strip().strip('"')
    if not raw:
        return default_log_dir()
    raw = os.path.expanduser(os.path.expandvars(raw))
    path = Path(raw)
    if not path.is_absolute():
        path = DATA_DIR / path
    return path


def _safe_log_host(host: str) -> str:
    safe = re.sub(r'[<>:"/\\|?*\s]+', "_", str(host or "").strip()).strip(" ._")
    return (safe or "ssh")[:80]


def _new_log_path(folder: Path, host: str) -> Path:
    """日志文件名：<被连接的主机/IP>-<时间戳>.log；同一秒重复连接时追加序号避免覆盖。"""
    base = "%s-%s" % (_safe_log_host(host), time.strftime("%Y%m%d-%H%M%S"))
    candidate = folder / (base + ".log")
    index = 2
    while candidate.exists():
        candidate = folder / ("%s-%d.log" % (base, index))
        index += 1
    return candidate


def _write_connections(items) -> None:
    """写入 ssh_connections.json：密码经本机密钥保护（Windows DPAPI）加密后落盘，空密码不写入磁盘。"""
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        row = dict(item)
        pwd = str(row.get("password") or "")
        if pwd:
            row["password"] = protect_text(pwd) if not is_protected(pwd) else pwd
        else:
            row.pop("password", None)
        out.append(row)
    save_json(_connections_path(), out)


def list_connections() -> list[dict]:
    raw = load_json(_connections_path(), [])
    items = [x for x in raw if isinstance(x, dict)] if isinstance(raw, list) else []
    clean = []
    for item in items:
        if not str(item.get("host") or "").strip():
            continue
        entry = {
            "id": str(item.get("id") or ""),
            "name": str(item.get("name") or ""),
            "host": str(item.get("host") or ""),
            "port": _clamp_port(item.get("port")),
            "user": str(item.get("user") or ""),
            "auth": str(item.get("auth") or "password") if str(item.get("auth") or "") in ("password", "key", "agent") else "password",
            "key_path": str(item.get("key_path") or ""),
            "trust_new": bool(item.get("trust_new", True)),
            "proxy_jump": str(item.get("proxy_jump") or ""),
            "save_log": bool(item.get("save_log", False)),
            "log_dir": str(item.get("log_dir") or ""),
            "group": str(item.get("group") or "")[:60],
            "note": str(item.get("note") or "")[:200],
            "created_at": str(item.get("created_at") or ""),
            "updated_at": str(item.get("updated_at") or ""),
            "last_used_at": str(item.get("last_used_at") or ""),
        }
        # v3.0.50：密码认证主机保存的密码（磁盘为加密存储，这里还原本机明文供三端编辑回填与直连；未保存时不返回该字段）
        if str(item.get("auth") or "password") == "password":
            pwd = unprotect_text(str(item.get("password") or ""))
            if pwd:
                entry["password"] = pwd
        if entry["id"]:
            clean.append(entry)
    clean.sort(key=lambda x: (x.get("last_used_at") or "", x.get("created_at") or ""), reverse=True)
    return clean


def saved_connection_password(conn_id: str) -> str:
    """按连接 id 读取已保存主机的明文密码（仅内存使用，供连接/重连流程兜底解析）。"""
    cid = str(conn_id or "").strip()
    if not cid:
        return ""
    for item in list_connections():
        if item.get("id") == cid:
            return str(item.get("password") or "")
    return ""


def save_connection(payload: dict) -> dict:
    data = payload if isinstance(payload, dict) else {}
    host = _validate_host(data.get("host"))
    port = _clamp_port(data.get("port"), strict=True)
    user = _validate_user(data.get("user"))
    auth = str(data.get("auth") or "password").strip().lower()
    if auth not in ("password", "key", "agent"):
        auth = "password"
    key_path = str(data.get("key_path") or "").strip()[:500]
    name = str(data.get("name") or "").strip()[:80] or ((user + "@") if user else "") + host
    proxy = str(data.get("proxy_jump") or "").strip()[:200]
    if proxy and not re.fullmatch(r"[A-Za-z0-9_.@:\-\[\],]{1,200}", proxy):
        raise ValueError("跳板机（ProxyJump）格式不正确")
    group = str(data.get("group") or "").strip()[:60]
    note = str(data.get("note") or "").strip()[:200]
    items = list_connections()
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    cid = str(data.get("id") or "").strip()
    existing = next((x for x in items if x.get("id") == cid), None) if cid else None
    if existing is None:
        existing = {
            "id": cid if cid and re.fullmatch(r"[a-z0-9\-]{4,40}", cid) else ("ssh-" + uuid.uuid4().hex[:10]),
            "created_at": now, "last_used_at": "",
        }
        items.append(existing)
    existing.update({
        "name": name, "host": host, "port": port, "user": user, "auth": auth,
        "key_path": key_path, "trust_new": bool(data.get("trust_new", True)),
        "proxy_jump": proxy, "save_log": bool(data.get("save_log", False)),
        "log_dir": str(data.get("log_dir") or "").strip()[:500],
        "group": group, "note": note,
        "updated_at": now,
    })
    # 密码认证主机：表单提交 password（空串表示清除已保存密码，未提交该字段则保留原密码）；其它认证方式不保留密码
    if auth != "password":
        existing.pop("password", None)
    elif "password" in data:
        password = str(data.get("password") or "")
        if password:
            existing["password"] = password
        else:
            existing.pop("password", None)
    clean = [x for x in items if isinstance(x, dict)]
    if len(clean) > 120:
        clean = clean[:120]
    _write_connections(clean)
    return dict(existing)


def delete_connection(conn_id: str) -> bool:
    cid = str(conn_id or "").strip()
    items = list_connections()
    kept = [x for x in items if x.get("id") != cid]
    if len(kept) == len(items):
        return False
    _write_connections(kept)
    return True


def touch_connection(conn_id: str) -> None:
    cid = str(conn_id or "").strip()
    if not cid:
        return
    items = list_connections()
    changed = False
    for item in items:
        if item.get("id") == cid:
            item["last_used_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            changed = True
            break
    if changed:
        try:
            _write_connections(items)
        except Exception:  # noqa: BLE001
            pass


def _clamp_port(value, strict: bool = False) -> int:
    try:
        port = int(value) if value not in (None, "") else 22
    except (TypeError, ValueError):
        if strict:
            raise ValueError("端口号无效（应为 1-65535）")
        return 22
    if not (0 < port < 65536):
        if strict:
            raise ValueError("端口号无效（应为 1-65535）")
        return 22
    return port


def _validate_host(value) -> str:
    host = str(value or "").strip()
    if not host:
        raise ValueError("请填写主机地址（IP 或域名）")
    if len(host) > 253 or host.startswith("-") or not re.fullmatch(r"[A-Za-z0-9._:\-\[\]%]{1,253}", host):
        raise ValueError("主机地址格式不正确（应为 IP 或域名，不含空格与特殊符号）")
    return host


def _validate_user(value) -> str:
    user = str(value or "").strip()
    if not user:
        return ""
    if len(user) > 64 or user.startswith("-") or not re.fullmatch(r"[A-Za-z0-9._\\\-@$]{1,64}", user):
        raise ValueError("用户名格式不正确")
    return user


def _validate_proxy(value) -> str:
    proxy = str(value or "").strip()
    if not proxy:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9_.@:\-\[\],]{1,200}", proxy):
        raise ValueError("跳板机（ProxyJump）格式不正确")
    return proxy


def build_ssh_argv(
    host: str,
    port: int = 22,
    user: str = "",
    auth: str = "password",
    key_path: str = "",
    password: str = "",
    trust_new: bool = True,
    proxy_jump: str = "",
    cols: int = 100,
    rows: int = 30,
    ssh_exe: str | None = None,
) -> list[str]:
    """构造 ssh.exe 参数列表（不把密码放进命令行，密码在连接时由终端应答）。"""
    host = _validate_host(host)
    port = _clamp_port(port, strict=True)
    user = _validate_user(user)
    proxy = _validate_proxy(proxy_jump)
    exe = ssh_exe or find_ssh()
    if not exe:
        raise RuntimeError("未检测到 OpenSSH 客户端（ssh.exe），请确认 Windows 已安装 OpenSSH 客户端")
    args: list[str] = [exe]
    args += ["-tt"]
    if port != 22:
        args += ["-p", str(port)]
    if user:
        args += ["-l", user]
    args += [
        "-o", "ConnectTimeout=12",
        "-o", "ServerAliveInterval=30",
        "-o", "ServerAliveCountMax=3",
        "-o", "StrictHostKeyChecking=accept-new" if trust_new else "StrictHostKeyChecking=ask",
    ]
    if proxy:
        args += ["-J", proxy]
    auth = str(auth or "password").strip().lower()
    if auth == "password":
        args += ["-o", "PubkeyAuthentication=no", "-o", "PreferredAuthentications=password,keyboard-interactive"]
    elif auth == "key":
        kp = _expand_value(key_path)
        if not kp:
            raise ValueError("私钥认证需要选择或填写私钥文件路径")
        if not Path(kp).is_file():
            raise FileNotFoundError("私钥文件不存在：" + kp)
        args += ["-i", kp, "-o", "IdentitiesOnly=yes",
                 "-o", "PreferredAuthentications=publickey,keyboard-interactive,password"]
    # agent / auto：使用 ssh-agent 与默认身份，保持 OpenSSH 默认认证顺序
    args += [host]
    return args


# ---------------------------------------------------------------- Windows ConPTY 进程封装
if IS_WINDOWS:
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _COORD(ctypes.Structure):
        _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]

    class _STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.POINTER(ctypes.c_ubyte)), ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
        ]

    class _STARTUPINFOEXW(ctypes.Structure):
        _fields_ = [("StartupInfo", _STARTUPINFOW), ("lpAttributeList", ctypes.c_void_p)]

    class _PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                    ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]

    _k32.CreatePipe.argtypes = [ctypes.POINTER(wintypes.HANDLE), ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p, wintypes.DWORD]
    _k32.CreatePipe.restype = wintypes.BOOL
    _k32.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
    _k32.SetHandleInformation.restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.CloseHandle.restype = wintypes.BOOL
    _k32.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    _k32.ReadFile.restype = wintypes.BOOL
    _k32.PeekNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                   ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD)]
    _k32.PeekNamedPipe.restype = wintypes.BOOL
    _k32.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    _k32.WriteFile.restype = wintypes.BOOL
    _k32.CreatePseudoConsole.argtypes = [_COORD, wintypes.HANDLE, wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    _k32.CreatePseudoConsole.restype = ctypes.c_long
    _k32.ResizePseudoConsole.argtypes = [wintypes.HANDLE, _COORD]
    _k32.ResizePseudoConsole.restype = ctypes.c_long
    _k32.ClosePseudoConsole.argtypes = [wintypes.HANDLE]
    _k32.ClosePseudoConsole.restype = None
    _k32.InitializeProcThreadAttributeList.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t)]
    _k32.InitializeProcThreadAttributeList.restype = wintypes.BOOL
    _k32.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p]
    _k32.UpdateProcThreadAttribute.restype = wintypes.BOOL
    _k32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    _k32.DeleteProcThreadAttributeList.restype = None
    _k32.CreateProcessW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL,
                                   wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(_PROCESS_INFORMATION)]
    _k32.CreateProcessW.restype = wintypes.BOOL
    _k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.TerminateProcess.restype = wintypes.BOOL
    _k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _k32.WaitForSingleObject.restype = wintypes.DWORD
    _k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _k32.GetExitCodeProcess.restype = wintypes.BOOL
    _k32.GetCurrentProcess.argtypes = []
    _k32.GetCurrentProcess.restype = wintypes.HANDLE
    _k32.GetStdHandle.argtypes = [wintypes.DWORD]
    _k32.GetStdHandle.restype = wintypes.HANDLE
    _k32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _k32.GetConsoleMode.restype = wintypes.BOOL
    _k32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _k32.SetConsoleMode.restype = wintypes.BOOL
    _k32.DuplicateHandle.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.HANDLE),
                                    wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.DuplicateHandle.restype = wintypes.BOOL

    _PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
    _EXTENDED_STARTUPINFO_PRESENT = 0x00080000
    _CREATE_UNICODE_ENVIRONMENT = 0x00000400
    _STARTF_USESTDHANDLES = 0x00000100
    _INFINITE = 0xFFFFFFFF
    _HANDLE_FLAG_INHERIT = 0x00000001
    _STD_OUTPUT_HANDLE = -11
    _STD_ERROR_HANDLE = -12


def _resolve_command(argv: list[str]) -> list[str]:
    """支持测试包装脚本（.py / .cmd）：普通情况直接调用 ssh.exe。"""
    if not argv:
        return argv
    exe = argv[0]
    low = exe.lower()
    if low.endswith(".py"):
        interp = sys.executable or "python"
        try:
            p = Path(interp)
            # 窗口化后端（native / WebView2 的 pythonw.exe）没有标准输出，包装脚本改用同目录 python.exe
            if p.name.lower() == "pythonw.exe":
                candidate = p.with_name("python.exe")
                if candidate.is_file():
                    interp = str(candidate)
        except Exception:  # noqa: BLE001
            pass
        return [interp, "-u", exe] + argv[1:]
    if low.endswith((".cmd", ".bat")):
        comspec = os.environ.get("COMSPEC") or "cmd.exe"
        return [comspec, "/d", "/c", exe] + argv[1:]
    return argv


def _make_env_block(extra: dict | None = None) -> ctypes.Array | None:
    if not IS_WINDOWS:
        return None
    env = dict(os.environ)
    if extra:
        env.update({str(k): str(v) for k, v in extra.items()})
    items = sorted(env.items(), key=lambda kv: kv[0].upper())
    text = "\x00".join(f"{k}={v}" for k, v in items) + "\x00\x00"
    return ctypes.create_unicode_buffer(text, len(text))


class _ConPtyProcess:
    """Windows 伪控制台（ConPTY）承载 ssh.exe；失败时回退到管道方式。"""

    def __init__(self, argv: list[str], cols: int, rows: int, cwd: str | None = None, env: dict | None = None):
        self.argv = _resolve_command(argv)
        self.cols = max(_MIN_COLS, min(_MAX_COLS, int(cols or 100)))
        self.rows = max(_MIN_ROWS, min(_MAX_ROWS, int(rows or 30)))
        self.cwd = cwd or str(Path.home())
        self.env = env or None
        self.mode = "pipe"
        self.h_pc = None
        self.h_in_write = None
        self.h_out_read = None
        self.h_process = None
        self.proc = None
        self._closed = False
        self._write_lock = threading.Lock()
        if IS_WINDOWS:
            try:
                self._spawn_conpty()
                self.mode = "conpty"
                return
            except Exception:  # noqa: BLE001
                self._cleanup_handles()
                self._spawn_pipe()

    # ---- ConPTY
    def _spawn_conpty(self):
        k32 = _k32
        in_read = wintypes.HANDLE()
        in_write = wintypes.HANDLE()
        out_read = wintypes.HANDLE()
        out_write = wintypes.HANDLE()
        if not k32.CreatePipe(ctypes.byref(in_read), ctypes.byref(in_write), None, 0):
            raise OSError("CreatePipe(in) 失败：%d" % ctypes.get_last_error())
        if not k32.CreatePipe(ctypes.byref(out_read), ctypes.byref(out_write), None, 0):
            k32.CloseHandle(in_read)
            k32.CloseHandle(in_write)
            raise OSError("CreatePipe(out) 失败：%d" % ctypes.get_last_error())
        h_pc = wintypes.HANDLE()
        hr = k32.CreatePseudoConsole(_COORD(self.cols, self.rows), in_read, out_write, 0, ctypes.byref(h_pc))
        # CreatePseudoConsole 文档：调用成功后调用方可关闭传入的管道端
        try:
            k32.CloseHandle(in_read)
        except Exception:  # noqa: BLE001
            pass
        try:
            k32.CloseHandle(out_write)
        except Exception:  # noqa: BLE001
            pass
        if hr != 0:
            k32.CloseHandle(in_write)
            k32.CloseHandle(out_read)
            raise OSError("CreatePseudoConsole 失败：0x%08X" % (hr & 0xFFFFFFFF))
        self.h_pc = h_pc.value
        # 启动进程：STARTUPINFOEX + PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE
        attr_size = ctypes.c_size_t(0)
        k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(attr_size))
        attr_buf = ctypes.create_string_buffer(attr_size.value)
        if not k32.InitializeProcThreadAttributeList(attr_buf, 1, 0, ctypes.byref(attr_size)):
            k32.ClosePseudoConsole(h_pc.value)
            self.h_pc = None
            k32.CloseHandle(in_write)
            k32.CloseHandle(out_read)
            raise OSError("InitializeProcThreadAttributeList 失败")
        # UpdateProcThreadAttribute 的 PSEUDOCONSOLE 属性：lpValue 直接传 HPCON 句柄值（不是指向句柄的指针）
        hpc_value = ctypes.c_void_p(h_pc.value)
        if not k32.UpdateProcThreadAttribute(attr_buf, 0, _PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE,
                                             hpc_value, ctypes.sizeof(ctypes.c_void_p), None, None):
            k32.DeleteProcThreadAttributeList(attr_buf)
            k32.ClosePseudoConsole(h_pc.value)
            self.h_pc = None
            k32.CloseHandle(in_write)
            k32.CloseHandle(out_read)
            raise OSError("UpdateProcThreadAttribute 失败")
        si = _STARTUPINFOEXW()
        si.StartupInfo.cb = ctypes.sizeof(_STARTUPINFOEXW)
        # 关键：声明 STARTF_USESTDHANDLES 但不指定句柄，阻止子进程复用宿主进程被重定向的标准句柄，
        # 从而确保子进程真正挂在伪控制台上（否则在无控制台/重定向环境里子进程会写回宿主）。
        si.StartupInfo.dwFlags = _STARTF_USESTDHANDLES
        si.lpAttributeList = ctypes.cast(attr_buf, ctypes.c_void_p)
        pi = _PROCESS_INFORMATION()
        cmdline = subprocess.list2cmdline(self.argv)
        cmd_buf = ctypes.create_unicode_buffer(cmdline)
        env = dict(os.environ)
        if self.env:
            env.update({str(k): str(v) for k, v in self.env.items()})
        block = "".join(f"{k}={v}\0" for k, v in sorted(env.items(), key=lambda kv: kv[0].upper()))
        env_bytes = ctypes.create_string_buffer((block + "\0").encode("utf-16-le"))
        flags = _EXTENDED_STARTUPINFO_PRESENT | _CREATE_UNICODE_ENVIRONMENT
        app = self.argv[0]
        ok = k32.CreateProcessW(app, cmd_buf, None, None, False, flags,
                                ctypes.cast(env_bytes, ctypes.c_void_p),
                                self.cwd if os.path.isdir(self.cwd) else None,
                                ctypes.cast(ctypes.byref(si), ctypes.c_void_p), ctypes.byref(pi))
        err = ctypes.get_last_error()
        k32.DeleteProcThreadAttributeList(attr_buf)
        if not ok:
            k32.ClosePseudoConsole(h_pc.value)
            self.h_pc = None
            k32.CloseHandle(in_write)
            k32.CloseHandle(out_read)
            raise OSError("CreateProcessW 失败：%d" % err)
        k32.CloseHandle(pi.hThread)
        self.h_process = pi.hProcess
        self.h_in_write = in_write.value
        self.h_out_read = out_read.value
        self.pid = pi.dwProcessId

    # ---- 管道回退（旧版 Windows）
    def _spawn_pipe(self):
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen(
            self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            cwd=self.cwd if os.path.isdir(self.cwd) else None,
            env={**os.environ, **(self.env or {})}, bufsize=0, creationflags=flags,
        )
        self.pid = self.proc.pid
        self.mode = "pipe"

    # ---- 读写
    def _output_handle(self) -> int:
        if self.mode == "conpty" and self.h_out_read:
            return int(self.h_out_read)
        if self.proc is not None and self.proc.stdout is not None:
            try:
                import msvcrt
                return int(msvcrt.get_osfhandle(self.proc.stdout.fileno()))
            except Exception:  # noqa: BLE001
                return 0
        return 0

    def read(self, size: int = 4096) -> bytes:
        """读取输出；子进程退出并排空剩余输出后返回 b""（不会因 Wait 阻塞）。"""
        if self._closed:
            return b""
        handle = self._output_handle()
        if not handle:
            return b""
        exited_since = None
        while not self._closed:
            avail = wintypes.DWORD(0)
            ok = _k32.PeekNamedPipe(wintypes.HANDLE(handle), None, 0, None, ctypes.byref(avail), None)
            if not ok:
                return b""
            if avail.value > 0:
                buf = ctypes.create_string_buffer(size)
                got = wintypes.DWORD(0)
                want = min(size, int(avail.value))
                if not _k32.ReadFile(wintypes.HANDLE(handle), buf, want, ctypes.byref(got), None):
                    return b""
                if got.value == 0:
                    return b""
                return buf.raw[:got.value]
            if self.poll() is not None:
                if exited_since is None:
                    exited_since = time.monotonic()
                elif time.monotonic() - exited_since > 0.45:
                    return b""
            else:
                exited_since = None
            time.sleep(0.015)
        return b""

    def write(self, data: bytes) -> bool:
        if not data:
            return True
        with self._write_lock:
            if self._closed:
                return False
            try:
                if self.mode == "conpty" and self.h_in_write:
                    written = wintypes.DWORD(0)
                    ok = _k32.WriteFile(self.h_in_write, data, len(data), ctypes.byref(written), None)
                    return bool(ok) and written.value > 0
                if self.proc is not None and self.proc.stdin is not None:
                    self.proc.stdin.write(data)
                    try:
                        self.proc.stdin.flush()
                    except Exception:  # noqa: BLE001
                        pass
                    return True
            except Exception:  # noqa: BLE001
                return False
        return False

    def resize(self, cols: int, rows: int):
        cols = max(_MIN_COLS, min(_MAX_COLS, int(cols)))
        rows = max(_MIN_ROWS, min(_MAX_ROWS, int(rows)))
        self.cols, self.rows = cols, rows
        if self.mode == "conpty" and self.h_pc and not self._closed:
            try:
                _k32.ResizePseudoConsole(wintypes.HANDLE(self.h_pc), _COORD(cols, rows))
            except Exception:  # noqa: BLE001
                pass

    def wait(self, timeout_ms: int = 3000) -> int | None:
        if self.mode == "conpty" and self.h_process:
            rc = _k32.WaitForSingleObject(self.h_process, timeout_ms)
            if rc == 0:
                code = wintypes.DWORD(0)
                _k32.GetExitCodeProcess(self.h_process, ctypes.byref(code))
                return int(code.value)
            return None
        if self.proc is not None:
            try:
                return self.proc.wait(timeout=max(0.05, timeout_ms / 1000.0))
            except subprocess.TimeoutExpired:
                return None
        return None

    def poll(self) -> int | None:
        if self.mode == "conpty" and self.h_process:
            rc = _k32.WaitForSingleObject(self.h_process, 0)
            if rc == 0:
                code = wintypes.DWORD(0)
                _k32.GetExitCodeProcess(self.h_process, ctypes.byref(code))
                return int(code.value)
            return None
        if self.proc is not None:
            return self.proc.poll()
        return None

    def terminate(self):
        if self.mode == "conpty" and self.h_process:
            try:
                _k32.TerminateProcess(self.h_process, 1)
            except Exception:  # noqa: BLE001
                pass
        elif self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except Exception:  # noqa: BLE001
                pass

    def _cleanup_handles(self):
        for name in ("h_pc", "h_in_write", "h_out_read", "h_process"):
            value = getattr(self, name, None)
            if value and IS_WINDOWS:
                try:
                    if name == "h_pc":
                        _k32.ClosePseudoConsole(value)
                    else:
                        _k32.CloseHandle(value)
                except Exception:  # noqa: BLE001
                    pass
                setattr(self, name, None)

    def close(self):
        if self._closed:
            return
        self._closed = True
        # 先关闭伪控制台（ssh 会收到断开并退出），再终止仍未退出的进程
        if self.mode == "conpty":
            if self.h_pc:
                try:
                    _k32.ClosePseudoConsole(self.h_pc)
                except Exception:  # noqa: BLE001
                    pass
                self.h_pc = None
            try:
                if self.h_process:
                    _k32.TerminateProcess(self.h_process, 1)
            except Exception:  # noqa: BLE001
                pass
            for name in ("h_in_write", "h_out_read", "h_process"):
                value = getattr(self, name, None)
                if value:
                    try:
                        _k32.CloseHandle(value)
                    except Exception:  # noqa: BLE001
                        pass
                    setattr(self, name, None)
        if self.proc is not None:
            try:
                if self.proc.poll() is None:
                    self.proc.terminate()
            except Exception:  # noqa: BLE001
                pass
            for stream in (self.proc.stdin, self.proc.stdout):
                try:
                    if stream is not None:
                        stream.close()
                except Exception:  # noqa: BLE001
                    pass


# ---------------------------------------------------------------- SSH 会话
_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]")
_PASSWORD_PROMPT_RE = re.compile(r"(?i)(password|passphrase|密码)[^\r\n]{0,60}[:：]\s*$")
_HOSTKEY_PROMPT_RE = re.compile(r"(?i)\(yes/no(?:/\[fingerprint\])?\)\s*\??\s*$")
_PASSCODE_PROMPT_RE = re.compile(r"(?i)(verification code|passcode|one-time|otp)[^\r\n]{0,40}[:：]\s*$")


def _strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


class SshSession:
    """一条 SSH 会话：OpenSSH 子进程 + 终端屏幕 + 长轮询读取/输入/调整大小。"""

    MAX_SCROLL_LOG = 4000
    HISTORY_TAIL = 500

    def __init__(self, *, host: str, port: int = 22, user: str = "", auth: str = "password",
                 key_path: str = "", password: str = "", trust_new: bool = True, proxy_jump: str = "",
                 cols: int = 100, rows: int = 30, name: str = "", connection_id: str = "",
                 argv: list[str] | None = None, ssh_exe: str | None = None,
                 cwd: str | None = None, env: dict | None = None,
                 save_log: bool = False, log_dir: str = ""):
        self.id = "ssh-" + uuid.uuid4().hex[:12]
        self.host = str(host or "").strip()
        self.port = _clamp_port(port)
        self.user = str(user or "").strip()
        self.auth = str(auth or "password").strip().lower()
        self.key_path = str(key_path or "").strip()
        self.trust_new = bool(trust_new)
        self.proxy_jump = str(proxy_jump or "").strip()
        self.name = str(name or "").strip() or ((self.user + "@") if self.user else "") + self.host
        self.connection_id = str(connection_id or "").strip()
        self.cols = TerminalScreen._clamp_cols(cols)
        self.rows = TerminalScreen._clamp_rows(rows)
        self.argv = argv if argv is not None else build_ssh_argv(
            self.host, self.port, self.user, self.auth, self.key_path, password,
            self.trust_new, self.proxy_jump, self.cols, self.rows, ssh_exe)
        self.cwd = cwd
        self.extra_env = env
        self.screen = TerminalScreen(self.cols, self.rows)
        # 影子屏幕：保留完整原始输出（含 AI 内部起止标记）供 run_command 解析，真实 screen 则实时清理标记行
        self._ai_screen = TerminalScreen(self.cols, self.rows)
        self._marker_tokens: list[str] = []
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)
        self.status = "starting"        # starting | running | exited | closed | error
        self.exit_code = None
        self.error = ""
        self.rev = 0
        self.scroll_log: collections.deque = collections.deque()
        self.scroll_floor_rev = 0
        self.created_at = time.time()
        self.last_io = self.created_at
        self._password = str(password or "")
        self._password_sent = False
        self._hostkey_sent = False
        self._recent_plain = ""
        self._proc: _ConPtyProcess | None = None
        self._reader_thread: threading.Thread | None = None
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._closed = False
        self._closing = False
        # 自动保存终端日志（可选）：文件名为 <主机/IP>-<时间戳>.log，内容为纯文本终端输出
        self.save_log = bool(save_log)
        self.log_dir = ""
        self.log_path = ""
        self._log_ready = False
        self._log_dirty = False
        self._last_log_write = 0.0
        if self.save_log:
            self._setup_log_file(log_dir)

    def _setup_log_file(self, log_dir: str):
        try:
            folder = _resolve_log_dir(log_dir)
            folder.mkdir(parents=True, exist_ok=True)
            path = _new_log_path(folder, self.host)
            with open(path, "a", encoding="utf-8-sig", newline=""):
                pass
        except Exception as exc:  # noqa: BLE001
            raise ValueError("无法创建 SSH 日志文件：%s" % exc)
        self.log_dir = str(folder)
        self.log_path = str(path)
        self._log_ready = True

    def _write_log_locked(self, force: bool = False):
        """把当前终端屏幕（回滚历史 + 可见屏幕）写入日志文件（需持有 self.cond）。"""
        if not self._log_ready or not self.log_path:
            return
        now = time.monotonic()
        if not force:
            if not self._log_dirty or now - self._last_log_write < 0.6:
                return
        self._last_log_write = now
        self._log_dirty = False
        try:
            text = self.screen.plain_text()
        except Exception:  # noqa: BLE001
            return
        data = text.replace("\r\n", "\n").replace("\r", "\n")
        # 安全兜底：即使被连接端异常回显输入内容，也不把本次连接密码写入日志文件
        if self._password and len(self._password) >= 4 and self._password in data:
            data = data.replace(self._password, "******")
        if data:
            data = data.replace("\n", "\r\n") + "\r\n"
        try:
            with open(self.log_path, "w", encoding="utf-8-sig", newline="") as fh:
                fh.write(data)
        except Exception:  # noqa: BLE001
            pass

    # ---- 生命周期
    def start(self):
        try:
            self._proc = _ConPtyProcess(self.argv, self.cols, self.rows, self.cwd, self.extra_env)
        except Exception as exc:  # noqa: BLE001
            with self.cond:
                self.status = "error"
                self.error = "启动 SSH 客户端失败：" + str(exc)
                self.screen.feed("\r\n\x1b[31m" + self.error + "\x1b[0m\r\n")
                self._log_dirty = True
                self._write_log_locked(True)
                self.rev += 1
                self.cond.notify_all()
            return self
        with self.cond:
            self.status = "running"
            self.rev += 1
            self.cond.notify_all()
        self._reader_thread = threading.Thread(target=self._reader_loop, name="ssh-reader-" + self.id[-4:], daemon=True)
        self._reader_thread.start()
        if self.connection_id:
            touch_connection(self.connection_id)
        return self

    def _reader_loop(self):
        proc = self._proc
        if proc is None:
            return
        while True:
            try:
                data = proc.read(8192)
            except Exception:  # noqa: BLE001
                data = b""
            if data:
                try:
                    text = self._decoder.decode(data)
                except Exception:  # noqa: BLE001
                    text = data.decode("utf-8", "replace")
                if text:
                    self._on_output(text)
                continue
            if self._closing:
                break
            # 读端结束：等进程退出码
            code = None
            try:
                code = proc.wait(1500)
                if code is None and self._closing:
                    break
                if code is None and proc.poll() is None:
                    # 管道被关闭但进程仍在（极少见）：短暂等待后再判定
                    code = proc.wait(500)
            except Exception:  # noqa: BLE001
                code = None
            with self.cond:
                if self._closing:
                    break
                try:
                    tail = self._decoder.decode(b"", final=True)
                except Exception:  # noqa: BLE001
                    tail = ""
                if tail:
                    self._feed_locked(tail)
                self.exit_code = code
                self.status = "exited"
                if code not in (0, None) and not self.screen.plain_text().strip():
                    self.error = "SSH 连接失败（退出码 %s）" % code
                self._write_log_locked(True)
                self.rev += 1
                self.cond.notify_all()
            break

    def _on_output(self, text: str):
        replies: list[str] = []
        with self.cond:
            if self._closed:
                return
            self.last_io = time.time()
            self._feed_locked(text)
            replies = self._auto_replies_locked(text)
            self.cond.notify_all()
        for reply in replies:
            self.write(reply, raw=True)

    def _feed_locked(self, text: str):
        hist_before = self.screen.hist_epoch
        self.screen.feed(text)
        self._ai_screen.feed(text)
        try:
            self._ai_screen.take_scrolled()
        except Exception:  # noqa: BLE001
            pass
        if self._marker_tokens:
            self.screen.purge_internal_markers(self._marker_tokens)
        self._log_dirty = True
        scrolled = self.screen.take_scrolled()
        self.rev += 1
        if self.screen.hist_epoch != hist_before:
            # 输出中的 CSI 3J（如 shell clear）清空了回滚历史：丢弃旧滚动增量并让三端下一次读取触发完整重置
            self.scroll_log.clear()
            self.scroll_floor_rev = self.rev
            scrolled = []
        if scrolled:
            if self.scroll_log and self.scroll_log[-1][0] == self.rev:
                self.scroll_log[-1][1].extend(scrolled)
            else:
                self.scroll_log.append((self.rev, list(scrolled)))
            while len(self.scroll_log) > self.MAX_SCROLL_LOG:
                rev, _lines = self.scroll_log.popleft()
                self.scroll_floor_rev = max(self.scroll_floor_rev, rev)

    def _auto_replies_locked(self, text: str) -> list[str]:
        plain = _strip_ansi(text)
        tail = (self._recent_plain + plain)[-400:]
        self._recent_plain = tail[-240:]
        replies: list[str] = []
        if self._password and not self._password_sent:
            if _PASSWORD_PROMPT_RE.search(tail) and not _PASSCODE_PROMPT_RE.search(tail):
                self._password_sent = True
                replies.append(self._password + "\r")
                self._recent_plain = ""
                return replies
        if self.trust_new and not self._hostkey_sent and _HOSTKEY_PROMPT_RE.search(tail):
            self._hostkey_sent = True
            replies.append("yes\r")
            self._recent_plain = ""
        return replies

    # ---- 对外操作
    @property
    def alive(self) -> bool:
        with self.cond:
            return self.status == "running" and not self._closed

    def write(self, data: str, raw: bool = False) -> bool:
        if not data:
            return True
        if not raw:
            data = data.replace("\r\n", "\r").replace("\n", "\r")
        proc = self._proc
        if proc is None:
            return False
        ok = proc.write(data.encode("utf-8", "replace"))
        if ok:
            self.last_io = time.time()
        return bool(ok)

    @staticmethod
    def _find_exact_line(lines: list, marker: str, start: int = 0) -> int:
        m = marker.strip()
        for i in range(max(0, int(start)), len(lines)):
            if lines[i].strip() == m:
                return i
        return -1

    @staticmethod
    def _match_echo_head(out: list, cl: str, allow_any_prefix: bool = True) -> int:
        """判断 out 开头是否完整回显了命令行 cl（可带提示符与终端折行），返回占用的行数；不匹配返回 0。"""
        if not out or not cl:
            return 0
        first = out[0].strip()
        if not first:
            return 0
        # 找 first 的后缀使其成为 cl 的前缀（之前的部分即提示符）；取最长后缀，不依赖提示符长度/内容
        start = -1
        for k in range(len(first)):
            frag = first[k:]
            if cl.startswith(frag):
                start = k
                break
        if start < 0:
            return 0
        if start > 0 and not allow_any_prefix and not _prompt_prefix_ok(first[:start]):
            return 0
        rest = cl[len(first[start:]):]
        used = 1
        while rest.strip():
            if used >= len(out):
                return 0  # 命令回显不完整（快照尚在滚动中），不按回显删除
            nxt = out[used].strip()
            if not nxt:
                return 0
            # 折行边界落在空白上时行尾空白会被 plain_lines rstrip，比较前去掉边界空白
            rest_l = rest.lstrip()
            if rest_l == nxt:
                used += 1
                rest = ""
                break
            if rest_l.startswith(nxt):
                rest = rest_l[len(nxt):]
                used += 1
                continue
            return 0
        return used

    @classmethod
    def _strip_echo_lines(cls, body: list, command: str) -> list:
        """去掉终端回显的命令行（可带提示符前缀、按终端宽度折行，或被 readline 重绘/重复回显）。"""
        out = list(body or [])
        cmd_lines = [ln.strip() for ln in str(command or "").splitlines() if ln.strip()]
        if not cmd_lines:
            return out
        first_sweep = True
        changed = True
        while changed and out:
            changed = False
            for cl in cmd_lines:
                while out and not out[0].strip():
                    out.pop(0)
                if not out:
                    break
                used = cls._match_echo_head(out, cl, allow_any_prefix=first_sweep)
                if used > 0:
                    del out[:used]
                    changed = True
            first_sweep = False
        return out

    @staticmethod
    def _strip_marker_echo_lines(body: list, tokens: list) -> list:
        """移除命令输出区间里回显的内部起止标记行（可能带提示符、折行或与输出同行）。"""
        rx = _marker_echo_regex(tokens)
        if rx is None:
            return list(body or [])
        out = []
        for ln in (body or []):
            text = str(ln)
            if "__E" in text and rx.search(text):
                cleaned = _scrub_marker_line(text, tokens)
                if cleaned.strip():
                    out.append(cleaned)
                continue
            out.append(text)
        return out

    def _plain_lines_locked(self) -> list:
        try:
            return self.screen.plain_lines()
        except Exception:  # noqa: BLE001
            return []

    def _ai_plain_lines_locked(self) -> list:
        try:
            return self._ai_screen.plain_lines()
        except Exception:  # noqa: BLE001
            return []

    def run_command(self, command: str, timeout: float = 60.0, cancel_check=None, on_output=None) -> dict:
        """在交互式 SSH 会话中执行一条命令并等待结束，返回捕获的纯文本输出。

        通过与 shell 无关的 echo 首尾标记界定命令输出范围（适用于 sh/bash/PowerShell/cmd）。
        on_output 可选：命令执行期间约每 0.2 秒回调一次当前已捕获的增量输出文本（用于流式展示）。
        """
        cmd = str(command or "").replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        result = {
            "ok": False, "command": cmd, "output": "", "timed_out": False, "cancelled": False,
            "truncated": False, "alive": False, "error": "",
        }
        if not cmd.strip():
            result["error"] = "命令为空"
            return result
        if len(cmd) > 8000:
            result["error"] = "命令过长（最多 8000 字符）"
            return result
        try:
            timeout = float(timeout)
        except (TypeError, ValueError):
            timeout = 60.0
        timeout = max(3.0, min(600.0, timeout))
        if not self.alive:
            result["error"] = "SSH 会话已断开，无法执行命令"
            return result

        def is_cancelled() -> bool:
            try:
                return bool(cancel_check and cancel_check())
            except Exception:  # noqa: BLE001
                return False

        token = uuid.uuid4().hex[:6]
        begin = "__EB%s__" % token
        end = "__EE%s__" % token
        deadline = time.monotonic() + timeout
        with self.cond:
            self._marker_tokens.append(token)
            if len(self._marker_tokens) > 16:
                del self._marker_tokens[:-16]
            start_mark = len(self._ai_plain_lines_locked())
        self.write("echo " + begin + "\r")
        begin_idx = -1
        begin_deadline = min(deadline, time.monotonic() + 10.0)
        while time.monotonic() < begin_deadline:
            if is_cancelled():
                self.write("\x03", raw=True)
                result["cancelled"] = True
                result["error"] = "已停止"
                return result
            with self.cond:
                lines = self._ai_plain_lines_locked()
                alive = self.status == "running" and not self._closed
            j = self._find_exact_line(lines, begin)
            if j >= 0:
                begin_idx = j
                break
            if not alive:
                break
            time.sleep(0.06)
        if begin_idx < 0:
            with self.cond:
                lines = self._ai_plain_lines_locked()
                alive = self.status == "running" and not self._closed
            result["alive"] = bool(alive)
            tail_lines = self._strip_marker_echo_lines(lines[-12:], list(self._marker_tokens))
            result["output"] = "\n".join(tail_lines)[-2000:]
            result["error"] = "终端未及时响应" + ("（会话已断开）" if not alive else "（可能正在运行交互程序）")
            return result

        payload = cmd.replace("\n", "\r") + "\r"
        self.write(payload)
        time.sleep(0.05)
        self.write("echo " + end + "\r")

        end_idx = -1
        last_report = 0.0
        last_partial = ""
        while True:
            if is_cancelled():
                self.write("\x03", raw=True)
                result["cancelled"] = True
                result["error"] = "已停止"
                return result
            with self.cond:
                lines = self._ai_plain_lines_locked()
                alive = self.status == "running" and not self._closed
            j = self._find_exact_line(lines, end, begin_idx + 1)
            if j >= 0:
                end_idx = j
                break
            if not alive:
                break
            now = time.monotonic()
            if on_output is not None and now - last_report >= 0.22:
                last_report = now
                try:
                    with self.cond:
                        cur_lines = self._ai_plain_lines_locked()
                    b_cur = self._find_exact_line(cur_lines, begin)
                    start_cur = (b_cur + 1) if b_cur >= 0 else min(start_mark, len(cur_lines))
                    e_cur = self._find_exact_line(cur_lines, end, start_cur)
                    part_lines = cur_lines[start_cur:e_cur] if e_cur >= 0 else cur_lines[start_cur:]
                    part_lines = self._strip_echo_lines(part_lines, cmd)
                    part_lines = self._strip_marker_echo_lines(part_lines, list(self._marker_tokens))
                    while part_lines and not part_lines[-1].strip():
                        part_lines.pop()
                    partial = "\n".join(part_lines)
                    if partial != last_partial:
                        last_partial = partial
                        if len(partial) > 4000:
                            partial = partial[-4000:]
                        try:
                            on_output(partial)
                        except Exception:  # noqa: BLE001
                            pass
                except Exception:  # noqa: BLE001
                    pass
            if time.monotonic() >= deadline:
                result["timed_out"] = True
                try:
                    self.write("\x03", raw=True)
                except Exception:  # noqa: BLE001
                    pass
                break
            time.sleep(0.08)

        with self.cond:
            lines = self._ai_plain_lines_locked()
            alive = self.status == "running" and not self._closed
        result["alive"] = bool(alive)
        b_idx = self._find_exact_line(lines, begin)
        e_idx = self._find_exact_line(lines, end, (b_idx if b_idx >= 0 else 0) + 1) if end_idx >= 0 else -1
        if e_idx >= 0:
            if b_idx >= 0 and b_idx < e_idx:
                body = lines[b_idx + 1:e_idx]
            else:
                body = lines[max(0, min(start_mark, len(lines))):e_idx]
        else:
            if b_idx >= 0:
                body = lines[b_idx + 1:]
            else:
                body = lines[max(0, min(start_mark, len(lines))):]
            if result["timed_out"]:
                result["error"] = "命令执行超时（%d 秒），已尝试发送 Ctrl+C 中断" % int(timeout)
            elif not alive:
                result["error"] = "SSH 会话已断开"
            else:
                result["error"] = "未捕获到命令结束标记"
        body = self._strip_echo_lines(body, cmd)
        body = self._strip_marker_echo_lines(body, list(self._marker_tokens))
        tail_echo = "echo " + end
        if body and tail_echo in body[-1]:
            prefix = body[-1].split(tail_echo, 1)[0]
            prefix = re.sub(r"(?:^|\s)[^\s]*[$#>]\s*$", "", prefix).rstrip()
            if prefix.strip():
                body[-1] = prefix
            else:
                body.pop()
        while body and not body[0].strip():
            body.pop(0)
        while body and not body[-1].strip():
            body.pop()
        text = "\n".join(body)
        max_chars = 12000
        if len(text) > max_chars:
            head, tail = text[:6000], text[-5500:]
            omitted = len(text) - len(head) - len(tail)
            text = head + "\n…（输出过长，已省略中间 %d 字符）…\n" % omitted + tail
            result["truncated"] = True
        result["output"] = text
        result["ok"] = bool(e_idx >= 0)
        return result

    def clear_screen(self) -> dict:
        """类似 clear 的清屏：清空屏幕/回滚历史/滚动日志，并在首行保留当前提示符（不结束会话）。"""
        with self.cond:
            self.screen.clear_keep_prompt()
            self.last_io = time.time()
            self.rev += 1
            self.scroll_log.clear()
            self.scroll_floor_rev = self.rev
            self._write_log_locked(True)
            self.cond.notify_all()
        return self.read(cursor=0, wait=0)

    def resize(self, cols: int, rows: int) -> dict:
        cols = TerminalScreen._clamp_cols(cols)
        rows = TerminalScreen._clamp_rows(rows)
        with self.cond:
            if cols == self.cols and rows == self.rows:
                return {"cols": self.cols, "rows": self.rows}
            self.cols, self.rows = cols, rows
            self.screen.resize(cols, rows)
            self._ai_screen.resize(cols, rows)
            self.last_io = time.time()
            self._take_scroll_locked()
            self.rev += 1
            self.cond.notify_all()
        try:
            if self._proc is not None:
                self._proc.resize(cols, rows)
        except Exception:  # noqa: BLE001
            pass
        return {"cols": cols, "rows": rows}

    def _take_scroll_locked(self):
        scrolled = self.screen.take_scrolled()
        if scrolled:
            self.scroll_log.append((self.rev, list(scrolled)))
            while len(self.scroll_log) > self.MAX_SCROLL_LOG:
                rev, _lines = self.scroll_log.popleft()
                self.scroll_floor_rev = max(self.scroll_floor_rev, rev)

    def read(self, cursor: int = 0, wait: float = 1.0) -> dict:
        """长轮询读取：cursor=0 返回完整快照与历史；否则返回自 cursor 以来的变化。"""
        try:
            cursor = int(cursor or 0)
        except (TypeError, ValueError):
            cursor = 0
        try:
            wait = max(0.0, min(3.0, float(wait)))
        except (TypeError, ValueError):
            wait = 1.0
        with self.cond:
            self.last_io = time.time()
            if cursor > 0:
                deadline = time.monotonic() + wait
                while self.rev == cursor and self.status == "running" and not self._closed:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    self.cond.wait(min(remaining, 0.4))
            self._write_log_locked(False)
            base = {
                "ok": True, "id": self.id, "alive": self.status == "running" and not self._closed,
                "status": self.status, "exit_code": self.exit_code, "error": self.error,
                "cols": self.cols, "rows": self.rows, "rev": self.rev, "log_path": self.log_path,
            }
            if cursor <= 0 or cursor < self.scroll_floor_rev or cursor > self.rev:
                payload = dict(base)
                payload["cursor"] = self.rev
                payload["reset"] = True
                payload["changed"] = True
                payload["screen"] = self.screen.snapshot(include_history=True, history_tail=self.HISTORY_TAIL)
                return payload
            if self.rev == cursor:
                payload = dict(base)
                payload["cursor"] = cursor
                payload["reset"] = False
                payload["changed"] = False
                return payload
            scrolled: list = []
            for rev, lines in self.scroll_log:
                if rev > cursor:
                    scrolled.extend(lines)
            payload = dict(base)
            payload["cursor"] = self.rev
            payload["reset"] = False
            payload["changed"] = True
            payload["screen"] = self.screen.snapshot(include_history=False)
            if scrolled:
                payload["scroll"] = scrolled[-400:]
            return payload

    def info(self) -> dict:
        with self.cond:
            return {
                "id": self.id, "host": self.host, "port": self.port, "user": self.user,
                "auth": self.auth, "name": self.name, "cols": self.cols, "rows": self.rows,
                "status": self.status, "alive": self.status == "running" and not self._closed,
                "exit_code": self.exit_code, "error": self.error, "connection_id": self.connection_id,
                "transport": (self._proc.mode if self._proc is not None else ""),
                "save_log": self.save_log, "log_dir": self.log_dir, "log_path": self.log_path,
            }

    def plain_text(self) -> str:
        with self.cond:
            return self.screen.plain_text()

    def search(self, query: str, max_hits: int = 200) -> list[dict]:
        """在当前回滚历史 + 屏幕中查找文本（不区分大小写），返回行号（0 起）与预览。"""
        q = str(query or "")
        if not q:
            return []
        ql = q.lower()
        out = []
        with self.cond:
            for idx, line in enumerate(self.screen.plain_lines()):
                pos = line.lower().find(ql)
                if pos >= 0:
                    out.append({"line": idx, "col": pos + 1, "text": line[:200]})
                    if len(out) >= max_hits:
                        break
        return out

    def close(self, reason: str = ""):
        with self.cond:
            if self._closing:
                return
            self._closing = True
            self._closed = True
            self.status = "closed"
            if reason:
                self.error = reason
            self.rev += 1
            self.cond.notify_all()
        proc = self._proc
        if proc is not None:
            try:
                proc.close()
            except Exception:  # noqa: BLE001
                pass
        thread = self._reader_thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            try:
                thread.join(timeout=1.2)
            except Exception:  # noqa: BLE001
                pass
        with self.cond:
            self._write_log_locked(True)
            self.rev += 1
            self.cond.notify_all()


# ---------------------------------------------------------------- 会话管理器
class SshManager:
    MAX_SESSIONS = 12
    IDLE_SECONDS = 30 * 60

    def __init__(self):
        self._lock = threading.Lock()
        self._sessions: "collections.OrderedDict[str, SshSession]" = collections.OrderedDict()

    def _cleanup_locked(self):
        now = time.time()
        for sid in list(self._sessions.keys()):
            sess = self._sessions[sid]
            if sess.status == "running" and not sess._closed and now - sess.last_io > self.IDLE_SECONDS:
                self._sessions.pop(sid, None)
                try:
                    sess.close("空闲超时已自动断开")
                except Exception:  # noqa: BLE001
                    pass
            elif sess.status in ("closed", "error") and now - sess.last_io > 120:
                self._sessions.pop(sid, None)

    def open(self, params: dict) -> SshSession:
        data = params if isinstance(params, dict) else {}
        host = data.get("host")
        port = _clamp_port(data.get("port"), strict=True)
        user = _validate_user(data.get("user"))
        auth = str(data.get("auth") or "password").strip().lower()
        if auth not in ("password", "key", "agent"):
            auth = "password"
        key_path = str(data.get("key_path") or "").strip()
        password = str(data.get("password") or "")
        connection_id = str(data.get("connection_id") or "").strip()
        # v3.0.50：点击已保存密码认证主机时，若请求未携带密码则按 connection_id 取回本机保存的密码
        if auth == "password" and not password and connection_id:
            password = saved_connection_password(connection_id)
        if host is not None:
            host = str(host).strip()
        trust_new = bool(data.get("trust_new", True))
        proxy = _validate_proxy(data.get("proxy_jump"))
        cols = TerminalScreen._clamp_cols(data.get("cols") or 100)
        rows = TerminalScreen._clamp_rows(data.get("rows") or 30)
        argv_override = data.get("_argv") if isinstance(data.get("_argv"), list) and os.environ.get("ITEXE_SSH_TEST_ALLOW_ARGV") == "1" else None
        if argv_override:
            host = _validate_host(host or data.get("name") or "test-host")
        argv = argv_override or build_ssh_argv(host, port, user, auth, key_path, password, trust_new, proxy, cols, rows)
        sess = SshSession(
            host=host, port=port, user=user, auth=auth, key_path=key_path, password=password,
            trust_new=trust_new, proxy_jump=proxy, cols=cols, rows=rows,
            name=str(data.get("name") or ""), connection_id=connection_id,
            argv=argv, cwd=str(data.get("cwd") or "") or None,
            save_log=bool(data.get("save_log", False)), log_dir=str(data.get("log_dir") or "").strip(),
        )
        with self._lock:
            self._cleanup_locked()
            while len(self._sessions) >= self.MAX_SESSIONS:
                sid, old = self._sessions.popitem(last=False)
                try:
                    old.close("超出最大会话数，已关闭最早会话")
                except Exception:  # noqa: BLE001
                    pass
            self._sessions[sess.id] = sess
        sess.start()
        return sess

    def get(self, sid: str) -> SshSession | None:
        with self._lock:
            return self._sessions.get(str(sid or ""))

    def close(self, sid: str) -> bool:
        with self._lock:
            sess = self._sessions.pop(str(sid or ""), None)
        if sess is None:
            return False
        try:
            sess.close()
        except Exception:  # noqa: BLE001
            pass
        return True

    def close_all(self):
        with self._lock:
            items = list(self._sessions.values())
            self._sessions.clear()
        for sess in items:
            try:
                sess.close()
            except Exception:  # noqa: BLE001
                pass

    def list_sessions(self) -> list[dict]:
        with self._lock:
            self._cleanup_locked()
            return [s.info() for s in self._sessions.values()]

    def count(self) -> int:
        with self._lock:
            return len(self._sessions)


_MANAGER = SshManager()


def manager() -> SshManager:
    return _MANAGER


# 供 server.py / Tk 桌面端调用的便捷函数
def open_session(params: dict) -> SshSession:
    return _MANAGER.open(params)


def get_session(sid: str) -> SshSession | None:
    return _MANAGER.get(sid)


def read_session(sid: str, cursor: int = 0, wait: float = 1.0) -> dict:
    sess = _MANAGER.get(sid)
    if sess is None:
        return {"ok": False, "error": "SSH 会话不存在或已关闭", "closed": True}
    return sess.read(cursor=cursor, wait=wait)


def send_input(sid: str, data: str) -> dict:
    sess = _MANAGER.get(sid)
    if sess is None:
        return {"ok": False, "error": "SSH 会话不存在或已关闭", "closed": True}
    ok = sess.write(str(data or ""))
    return {"ok": bool(ok), "error": "" if ok else "SSH 会话已结束，输入未发送"}


def resize_session(sid: str, cols: int, rows: int) -> dict:
    sess = _MANAGER.get(sid)
    if sess is None:
        return {"ok": False, "error": "SSH 会话不存在或已关闭", "closed": True}
    info = sess.resize(cols, rows)
    return {"ok": True, **info}


def close_session(sid: str) -> dict:
    ok = _MANAGER.close(sid)
    return {"ok": True, "closed": ok}


def clear_session(sid: str) -> dict:
    sess = _MANAGER.get(sid)
    if sess is None:
        return {"ok": False, "error": "SSH 会话不存在或已关闭", "closed": True}
    return sess.clear_screen()


def open_log_directory(log_dir: str = "") -> dict:
    """创建并在系统文件管理器中打开 SSH 日志目录（留空使用默认 data/ssh_logs）。"""
    folder = _resolve_log_dir(log_dir)
    folder.mkdir(parents=True, exist_ok=True)
    if not folder.is_dir():
        raise ValueError("日志目录不可用：%s" % folder)
    path = str(folder)
    try:
        if sys.platform == "win32":
            starter = getattr(os, "startfile", None)
            if starter is not None:
                starter(path)
            else:
                subprocess.Popen(["explorer.exe", path])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("无法打开日志目录：%s" % exc)
    return {"ok": True, "path": path}


def close_all_sessions():
    _MANAGER.close_all()


def status_info() -> dict:
    ssh_path = find_ssh()
    ssh_version = _run_version(ssh_path) if ssh_path else ""
    keys = discover_private_keys()
    saved = list_connections()
    config_hosts = parse_ssh_config()
    return {
        "ok": True,
        "available": bool(ssh_path),
        "ssh_path": ssh_path,
        "ssh_version": ssh_version,
        "home": str(Path.home()),
        "ssh_dir": str(_ssh_dir()),
        "config_path": str(_ssh_dir() / "config"),
        "config_hosts": config_hosts,
        "saved": saved,
        "host_groups": list_host_groups(),
        "keys": keys,
        "known_hosts": (_ssh_dir() / "known_hosts").exists(),
        "log_dir": str(default_log_dir()),
        "settings": get_settings(),
        "sessions": _MANAGER.list_sessions(),
        "scp_available": bool(find_scp()),
        "scp_path": find_scp(),
    }


# ---------------------------------------------------------------- 文件传输（scp）
def find_scp() -> str:
    """定位 scp.exe：环境变量 ITEXE_SCP_EXE（测试/自定义）→ ssh.exe 同目录 → 系统 OpenSSH → PATH。"""
    override = str(os.environ.get("ITEXE_SCP_EXE") or "").strip()
    if override and Path(override).exists():
        return override
    ssh = find_ssh()
    if ssh:
        try:
            cand = Path(ssh).with_name("scp.exe" if IS_WINDOWS else "scp")
            if cand.is_file():
                return str(cand)
        except Exception:  # noqa: BLE001
            pass
    candidates = []
    if IS_WINDOWS:
        windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
        candidates.append(Path(windir) / "System32" / "OpenSSH" / "scp.exe")
        if os.environ.get("ProgramFiles"):
            candidates.append(Path(os.environ["ProgramFiles"]) / "OpenSSH" / "scp.exe")
        if os.environ.get("ProgramFiles(x86)"):
            candidates.append(Path(os.environ["ProgramFiles(x86)"]) / "OpenSSH" / "scp.exe")
    for path in candidates:
        if path.is_file():
            return str(path)
    found = shutil.which("scp") or shutil.which("scp.exe")
    return found or ""


def build_scp_argv(*, host: str, port: int = 22, user: str = "", auth: str = "password",
                   key_path: str = "", trust_new: bool = True, proxy_jump: str = "",
                   sources: list[str], target: str, recursive: bool = False,
                   scp_exe: str = "", batch: bool | None = None) -> list[str]:
    """构造 scp.exe 参数列表（端口参数为 -P；密码只通过交互提示应答，绝不进入命令行）。"""
    host = _validate_host(host)
    port = _clamp_port(port, strict=True)
    user = _validate_user(user)
    proxy = _validate_proxy(proxy_jump)
    exe = scp_exe or find_scp()
    if not exe:
        raise RuntimeError("未检测到 OpenSSH 文件传输客户端（scp.exe），请确认 Windows 已安装 OpenSSH 客户端")
    args: list[str] = [exe]
    if recursive:
        args.append("-r")
    if port != 22:
        args += ["-P", str(port)]
    args += [
        "-o", "ConnectTimeout=12",
        "-o", "ServerAliveInterval=30",
        "-o", "ServerAliveCountMax=3",
        "-o", "StrictHostKeyChecking=accept-new" if trust_new else "StrictHostKeyChecking=ask",
    ]
    if proxy:
        args += ["-o", "ProxyJump=" + proxy]
    auth = str(auth or "password").strip().lower()
    if auth == "password":
        args += ["-o", "PubkeyAuthentication=no", "-o", "PreferredAuthentications=password,keyboard-interactive"]
    elif auth == "key":
        kp = _expand_value(key_path)
        if not kp:
            raise ValueError("私钥认证需要选择或填写私钥文件路径")
        if not Path(kp).is_file():
            raise FileNotFoundError("私钥文件不存在：" + kp)
        args += ["-i", kp, "-o", "IdentitiesOnly=yes",
                 "-o", "PreferredAuthentications=publickey,keyboard-interactive,password"]
    if batch is True or (batch is None and auth in ("key", "agent")):
        args += ["-o", "BatchMode=yes"]
    args += [str(s) for s in sources]
    args += [str(target)]
    return args


def _remote_spec(user: str, host: str, path: str) -> str:
    return (user + "@" if user else "") + host + ":" + path


def _validate_remote_path(value, label: str = "远端路径", allow_empty: bool = False) -> str:
    text = str(value or "").strip()
    if not text:
        if allow_empty:
            return ""
        raise ValueError("请填写" + label)
    if "\x00" in text or "\r" in text or "\n" in text:
        raise ValueError(label + "不能包含换行或空字符")
    if len(text) > 1024:
        raise ValueError(label + "过长")
    return text


def _validate_local_upload_path(value) -> str:
    raw = str(value or "").strip().strip('"')
    if not raw:
        raise ValueError("请选择要上传的本地文件")
    p = Path(_expand_value(raw)).expanduser()
    try:
        p = p.resolve()
    except Exception:  # noqa: BLE001
        pass
    if not p.exists():
        raise FileNotFoundError("本地文件不存在：" + raw)
    return str(p)


def _transfers_root() -> Path:
    base = Path(DATA_DIR) / "ssh_transfers"
    try:
        base.mkdir(parents=True, exist_ok=True)
    except Exception:  # noqa: BLE001
        pass
    return base


# ---- 传输进度解析（scp 每条进度形如：name   45%  1.2MB  1.0MB/s  00:12）
_SIZE_UNITS = {"": 1, "B": 1, "KB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3, "TB": 1024 ** 4}
_SCP_PROGRESS_RE = re.compile(
    r"^(.*?)\s+(\d{1,3})%\s+([\d.]+)\s*([KMGTP]?B)?\s+([\d.]+)\s*([KMGTP]?B)?/s\s+(\d+):(\d+)(?::(\d+))?"
)


def _parse_scp_size(value, unit: str = "") -> int:
    try:
        num = float(str(value or "0"))
    except (TypeError, ValueError):
        num = 0.0
    return int(max(0.0, num) * _SIZE_UNITS.get(str(unit or "").strip().upper(), 1))


def parse_scp_progress_line(line: str) -> dict | None:
    """解析一行 scp 进度输出；不匹配（登录提示、错误行等）返回 None。"""
    text = str(line or "").strip()
    if "%" not in text or "/s" not in text:
        return None
    m = _SCP_PROGRESS_RE.match(text)
    if not m:
        return None
    name = m.group(1).strip()
    if not name or len(name) > 512:
        return None
    pct = max(0, min(100, int(m.group(2))))
    bytes_done = _parse_scp_size(m.group(3), m.group(4) or "")
    speed = _parse_scp_size(m.group(5), m.group(6) or "")
    if m.group(9) is not None:
        eta = int(m.group(7)) * 3600 + int(m.group(8)) * 60 + int(m.group(9))
    else:
        eta = int(m.group(7)) * 60 + int(m.group(8))
    return {"name": name, "percent": pct, "bytes": bytes_done, "speed": speed, "eta": eta}


def _fmt_transfer_bytes(value) -> str:
    try:
        num = float(value or 0)
    except (TypeError, ValueError):
        num = 0.0
    if num < 1024:
        return "%d B" % int(num)
    for unit in ("KB", "MB", "GB", "TB"):
        num /= 1024.0
        if num < 1024 or unit == "TB":
            return "%.1f %s" % (num, unit)
    return "%.1f TB" % num


def _fmt_transfer_eta(seconds) -> str:
    if seconds is None:
        return ""
    try:
        sec = max(0, int(seconds))
    except (TypeError, ValueError):
        return ""
    if sec >= 3600:
        return "%d:%02d:%02d" % (sec // 3600, (sec % 3600) // 60, sec % 60)
    return "%02d:%02d" % (sec // 60, sec % 60)


def _dir_total_size(path: Path) -> int:
    total = 0
    try:
        for p in path.rglob("*"):
            try:
                if p.is_file():
                    total += int(p.stat().st_size)
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass
    return total


class SshTransfer:
    """一次 scp 文件传输任务（上传或下载）：独立线程运行，可查询状态/进度/取消/续传/取件。"""

    TIMEOUT_SECONDS = 30 * 60

    def __init__(self, direction: str, session_id: str, *, items: list[str], remote: str,
                 argv: list[str], password: str = "", trust_new: bool = True,
                 local_dir: str = "", staged_cleanup: list[str] | None = None,
                 sources: list[str] | None = None, resume_of: str = "",
                 resumed_from_bytes: int = 0, resumed_files: int = 0):
        self.id = "xfer-" + uuid.uuid4().hex[:10]
        self.direction = str(direction or "upload")
        self.session_id = str(session_id or "")
        self.items = list(items or [])
        self.remote = str(remote or "")
        self.argv = list(argv or [])
        self.created_at = time.time()
        self.updated_at = self.created_at
        self.state = "running"
        self.error = ""
        self.message = "正在传输…" if self.direction == "upload" else "正在下载…"
        self.exit_code = None
        self.files: list[dict] = []
        self.local_dir = str(local_dir or "")
        self._staged_cleanup = [str(p) for p in (staged_cleanup or []) if str(p or "").strip()]
        self._password = str(password or "")
        self._trust_new = bool(trust_new)
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self._proc: _ConPtyProcess | None = None
        self._thread: threading.Thread | None = None
        self._recent_plain = ""
        self._password_sent = False
        self._hostkey_sent = False
        self._fatal = ""
        self._output_tail = ""
        # ---- 进度 / 断点续传状态
        self.sources = [str(s) for s in (sources or [])]
        self.resume_of = str(resume_of or "")
        self.superseded_by = ""
        self.resumed_from_bytes = int(resumed_from_bytes or 0)
        self.resumed_files = int(resumed_files or 0)
        self.files_state: list[dict] = []
        self.total_bytes = 0
        self.transferred_bytes = 0
        self.percent = 0.0
        self.speed = 0
        self.eta = None
        self.current_file = ""
        self.files_done = 0
        self.files_total = 0
        self._progress_buf = ""
        self._progress_bytes: dict = {}
        self._progress_pct: dict = {}
        self._init_progress_state()

    def _init_progress_state(self):
        if self.direction == "upload":
            for src in self.sources:
                p = Path(src)
                try:
                    size = _dir_total_size(p) if p.is_dir() else int(p.stat().st_size)
                except Exception:  # noqa: BLE001
                    size = 0
                self.files_state.append({
                    "name": p.name, "source": src, "is_dir": bool(p.is_dir()),
                    "size": int(size), "percent": 0, "done": False, "transferred": 0,
                })
                self.total_bytes += int(size)
            self.files_total = len(self.files_state)
        else:
            for item in self.items:
                base = Path(str(item).replace("\\", "/")).name or str(item)
                self.files_state.append({
                    "name": base, "source": "", "is_dir": False,
                    "size": 0, "percent": 0, "done": False, "transferred": 0,
                })
            self.files_total = len(self.files_state)

    def _resumable(self) -> bool:
        if self.state not in ("error", "cancelled") or self._fatal or self.superseded_by:
            return False
        if self.direction == "upload":
            if not self.sources:
                return False
            return any(not st.get("done") for st in self.files_state)
        return bool(self.items)

    def _progress_dict(self) -> dict:
        return {
            "percent": round(float(self.percent or 0.0), 1),
            "transferred": int(self.transferred_bytes or 0),
            "total": int(self.total_bytes or 0),
            "speed": int(self.speed or 0),
            "eta": self.eta,
            "current": self.current_file,
            "files_done": int(self.files_done or 0),
            "files_total": int(self.files_total or 0),
            "resumable": self._resumable(),
            "resumed_from": int(self.resumed_from_bytes or 0),
            "resumed_files": int(self.resumed_files or 0),
        }

    # ---- 状态
    def info(self) -> dict:
        with self._lock:
            return {
                "id": self.id,
                "session_id": self.session_id,
                "direction": self.direction,
                "state": self.state,
                "error": self.error,
                "message": self.message,
                "items": list(self.items),
                "remote": self.remote,
                "exit_code": self.exit_code,
                "files": [dict(f) for f in self.files],
                "files_state": [dict(f) for f in self.files_state],
                "progress": self._progress_dict(),
                "resume_of": self.resume_of,
                "resumable": self._resumable(),
                "created_at": self.created_at,
                "updated_at": self.updated_at,
            }

    def start(self) -> "SshTransfer":
        self._thread = threading.Thread(target=self._run, name="ssh-xfer-" + self.id[-4:], daemon=True)
        self._thread.start()
        return self

    def cancel(self) -> dict:
        self._cancel.set()
        proc = self._proc
        if proc is not None:
            try:
                proc.close()
            except Exception:  # noqa: BLE001
                pass
        with self._lock:
            if self.state == "running":
                self.state = "cancelled"
                self.message = "已取消传输（可点击续传继续）"
                self.updated_at = time.time()
        return self.info()

    def _finish(self, state: str, message: str):
        with self._lock:
            if self.state != "running":
                return
            self.state = state
            self.message = str(message or "")
            if state == "error":
                self.error = self.message
            self.updated_at = time.time()

    def _progress_message_locked(self) -> str:
        verb = "上传" if self.direction == "upload" else "下载"
        pct = int(round(float(self.percent or 0.0)))
        bits = ["正在%s %d%%" % (verb, pct)]
        if self.total_bytes:
            bits.append("%s / %s" % (_fmt_transfer_bytes(self.transferred_bytes),
                                     _fmt_transfer_bytes(self.total_bytes)))
        if self.speed:
            bits.append(_fmt_transfer_bytes(self.speed) + "/s")
        if self.eta is not None:
            bits.append("剩余 " + _fmt_transfer_eta(self.eta))
        if self.current_file:
            name = self.current_file
            if len(name) > 26:
                name = name[:12] + "…" + name[-12:]
            bits.append(name)
        return " · ".join(bits)

    def _apply_progress(self, plain: str):
        """从 scp 输出中解析进度行并更新 percent / transferred / speed / eta。"""
        if not plain:
            return
        with self._lock:
            if self.state != "running":
                return
            buf = self._progress_buf + plain
            parts = re.split(r"[\r\n]+", buf)
            if parts and not re.search(r"[\r\n]$", buf):
                self._progress_buf = parts[-1][-600:]
                parts = parts[:-1]
            else:
                self._progress_buf = ""
            events = []
            for seg in parts:
                ev = parse_scp_progress_line(seg)
                if ev:
                    events.append(ev)
            if not events:
                return
            for ev in events:
                base = Path(str(ev["name"]).replace("\\", "/")).name or str(ev["name"])
                pct = int(ev["percent"])
                bytes_now = int(ev["bytes"])
                state = None
                for st in self.files_state:
                    if st.get("done"):
                        continue
                    if st.get("name") == base:
                        state = st
                        break
                if self.direction == "upload" and state is not None:
                    if state.get("is_dir"):
                        # 目录上传：scp 逐文件输出，用文件字节累计；无法精确对应时按百分比估算
                        if pct >= 100 and bytes_now <= 0:
                            bytes_now = 0
                    else:
                        size = int(state.get("size") or 0)
                        if pct >= 100 and size > 0:
                            bytes_now = size
                        elif bytes_now <= 0 and size > 0:
                            bytes_now = int(size * pct / 100.0)
                    state["percent"] = max(int(state.get("percent") or 0), pct)
                    state["transferred"] = max(int(state.get("transferred") or 0), bytes_now)
                    if pct >= 100:
                        state["done"] = True
                        if bytes_now <= 0:
                            state["transferred"] = int(state.get("size") or 0)
                elif self.direction == "download":
                    if state is None:
                        state = {"name": base, "source": "", "is_dir": False, "size": 0,
                                 "percent": 0, "done": False, "transferred": 0}
                        self.files_state.append(state)
                    state["percent"] = max(int(state.get("percent") or 0), pct)
                    prev = int(state.get("transferred") or 0)
                    if bytes_now > prev:
                        state["transferred"] = bytes_now
                    if pct >= 100:
                        state["done"] = True
                key = (base or str(ev["name"]))[:200]
                prev_bytes = int(self._progress_bytes.get(key) or 0)
                if bytes_now > prev_bytes:
                    self._progress_bytes[key] = bytes_now
                self._progress_pct[key] = max(int(self._progress_pct.get(key) or 0), pct)
                self.files_done = sum(1 for st in self.files_state if st.get("done"))
                self.current_file = base
                if ev["speed"] > 0:
                    self.speed = int(ev["speed"])
                self.eta = int(ev["eta"])
                transferred = sum(int(st.get("transferred") or 0) for st in self.files_state)
                self.transferred_bytes = transferred
                if self.direction == "upload":
                    total = int(self.total_bytes or 0)
                    if total > 0:
                        self.percent = max(float(self.percent or 0.0),
                                           min(100.0, transferred * 100.0 / total))
                        if transferred >= total:
                            self.percent = 100.0
                    else:
                        self.percent = max(float(self.percent or 0.0), float(pct))
                else:
                    # 下载：单文件按 scp 百分比；目录 / 多文件按已上报字节估算总大小
                    self.percent = max(float(self.percent or 0.0), float(pct))
                    est_total = int(transferred * 100.0 / pct) if pct > 0 and transferred > 0 else 0
                    if est_total > self.total_bytes:
                        self.total_bytes = est_total
                    if self.total_bytes > 0:
                        self.percent = max(self.percent, min(99.0, transferred * 100.0 / self.total_bytes))
                    self.files_total = max(self.files_total, len([st for st in self.files_state if st.get("name")]))
                self.updated_at = time.time()
                self.message = self._progress_message_locked()

    # ---- 运行
    def _append_output(self, plain: str):
        text = plain.replace("\x00", "")
        if not text:
            return
        tail = self._output_tail + text
        if len(tail) > 2000:
            tail = tail[-2000:]
        if self._password and len(self._password) >= 3 and self._password in tail:
            tail = tail.replace(self._password, "******")
        self._output_tail = tail

    def _error_line(self) -> str:
        raw = self._output_tail.replace("\r", "\n")
        lines = [ln.strip() for ln in raw.split("\n") if ln.strip()]
        if not lines:
            return ""
        keys = ("permission denied", "no such file", "not found", "refused", "timed out", "timeout",
                "failed", "failure", "error", "unable", "denied", "not a regular file", "lost connection",
                "认证失败", "密码", "不存在", "拒绝", "超时", "失败", "错误")
        for ln in reversed(lines):
            low = ln.lower()
            if any(k in low for k in keys):
                return ln[:200]
        return lines[-1][:200]

    def _maybe_reply(self, plain: str):
        tail = (self._recent_plain + plain)[-400:]
        self._recent_plain = tail[-240:]
        proc = self._proc
        if proc is None or self._fatal:
            return
        if _PASSWORD_PROMPT_RE.search(tail) and not _PASSCODE_PROMPT_RE.search(tail):
            if not self._password_sent and self._password:
                self._password_sent = True
                try:
                    proc.write((self._password + "\r").encode("utf-8"))
                except Exception:  # noqa: BLE001
                    pass
                self._recent_plain = ""
            elif not self._password:
                self._fatal = "需要密码或私钥口令：请先用密码连接该主机后再重试文件传输"
            else:
                self._fatal = "密码认证失败，请检查密码是否正确"
            return
        if _HOSTKEY_PROMPT_RE.search(tail) and not self._hostkey_sent:
            if self._trust_new:
                self._hostkey_sent = True
                try:
                    proc.write(b"yes\r")
                except Exception:  # noqa: BLE001
                    pass
                self._recent_plain = ""
            else:
                self._fatal = "主机指纹尚未确认，请先在 SSH 终端中连接并确认该主机指纹后再重试文件传输"

    def _cleanup_staged(self):
        base = _transfers_root().resolve()
        for raw in self._staged_cleanup:
            try:
                p = Path(raw).resolve()
                p.relative_to(base)
                if p.is_dir():
                    shutil.rmtree(p, ignore_errors=True)
                elif p.exists():
                    try:
                        p.unlink()
                    except Exception:  # noqa: BLE001
                        pass
            except Exception:  # noqa: BLE001
                pass
        self._staged_cleanup = []

    def cleanup_files(self):
        """删除下载临时目录（仅允许清理 ssh_transfers 下的目录）。"""
        if self.local_dir:
            try:
                base = _transfers_root().resolve()
                target = Path(self.local_dir).resolve()
                target.relative_to(base)
                shutil.rmtree(target, ignore_errors=True)
            except Exception:  # noqa: BLE001
                pass
        self._cleanup_staged()

    def _on_success(self):
        if self.direction == "upload":
            with self._lock:
                for st in self.files_state:
                    st["percent"] = 100
                    st["done"] = True
                    st["transferred"] = int(st.get("size") or st.get("transferred") or 0)
                self.files_done = len(self.files_state)
                self.transferred_bytes = int(self.total_bytes or self.transferred_bytes or 0)
                self.total_bytes = max(int(self.total_bytes or 0), int(self.transferred_bytes or 0))
                self.percent = 100.0
                self.eta = 0
                self.current_file = ""
            self._cleanup_staged()
            self._finish("done", "已上传 %d 个项目到 %s" % (len(self.items), self.remote or "."))
            return
        root = Path(self.local_dir) if self.local_dir else None
        files: list[dict] = []
        if root is not None and root.is_dir():
            try:
                for p in sorted(root.rglob("*")):
                    if p.is_file():
                        rel = p.relative_to(root).as_posix()
                        try:
                            size = p.stat().st_size
                        except Exception:  # noqa: BLE001
                            size = 0
                        files.append({"name": rel, "size": int(size)})
            except Exception:  # noqa: BLE001
                files = []
        if not files:
            self._finish("error", "未下载到文件，请检查远端路径是否正确")
            return
        total = sum(int(f.get("size") or 0) for f in files)
        with self._lock:
            self.files = files
            self.files_state = [{"name": f["name"], "source": "", "is_dir": False, "size": int(f.get("size") or 0),
                                 "percent": 100, "done": True, "transferred": int(f.get("size") or 0)}
                                for f in files]
            self.files_done = len(files)
            self.files_total = len(files)
            self.total_bytes = total
            self.transferred_bytes = total
            self.percent = 100.0
            self.eta = 0
            self.current_file = ""
        self._cleanup_staged()
        self._finish("done", "已下载 %s" % files[0]["name"] if len(files) == 1 else "已下载 %d 个文件" % len(files))

    def _run(self):
        proc = None
        try:
            proc = _ConPtyProcess(self.argv, 120, 30, None, None)
            with self._lock:
                self._proc = proc
            if self._cancel.is_set():
                return
            decoder = codecs.getincrementaldecoder("utf-8")("replace")
            deadline = time.monotonic() + self.TIMEOUT_SECONDS
            code = None
            while True:
                if self._cancel.is_set():
                    return
                data = proc.read(4096)
                if data:
                    try:
                        text = decoder.decode(data)
                    except Exception:  # noqa: BLE001
                        text = data.decode("utf-8", "replace")
                    if text:
                        plain = _strip_ansi(text)
                        self._append_output(plain)
                        self._apply_progress(plain)
                        self._maybe_reply(plain)
                        with self._lock:
                            self.updated_at = time.time()
                    if self._fatal:
                        try:
                            proc.close()
                        except Exception:  # noqa: BLE001
                            pass
                        self._finish("error", self._fatal)
                        return
                    continue
                if self._cancel.is_set():
                    return
                code = proc.wait(150)
                if code is not None:
                    for _ in range(30):
                        data = proc.read(4096)
                        if not data:
                            break
                        try:
                            text = decoder.decode(data)
                        except Exception:  # noqa: BLE001
                            text = data.decode("utf-8", "replace")
                        if text:
                            plain_tail = _strip_ansi(text)
                            self._append_output(plain_tail)
                            self._apply_progress(plain_tail)
                    break
                if self._fatal:
                    try:
                        proc.close()
                    except Exception:  # noqa: BLE001
                        pass
                    self._finish("error", self._fatal)
                    return
                if time.monotonic() > deadline:
                    try:
                        proc.close()
                    except Exception:  # noqa: BLE001
                        pass
                    self._finish("error", "文件传输超时（已取消）")
                    return
            self.exit_code = code
            if self._cancel.is_set():
                return
            if code == 0:
                self._on_success()
            else:
                detail = self._error_line()
                self._finish("error", "文件传输失败：" + (detail or ("退出码 %s" % code)))
        except Exception as exc:  # noqa: BLE001
            if not self._cancel.is_set():
                self._finish("error", "文件传输失败：%s" % exc)
        finally:
            with self._lock:
                self._proc = None
            if proc is not None:
                try:
                    proc.close()
                except Exception:  # noqa: BLE001
                    pass
            # 失败 / 取消时保留暂存文件，供「续传」继续上传；完成时已在 _on_success 清理，释放/过期时 cleanup_files 兜底
            if self.state == "done":
                self._cleanup_staged()

    def resume(self) -> dict:
        """基于当前任务发起续传（断点续传）：已完成的文件不重复传输，返回新任务信息。"""
        with self._lock:
            if self.state == "running":
                raise ValueError("传输仍在进行中，请等待完成或先取消")
            if self.state == "done":
                raise ValueError("传输已完成，无需续传")
            if self.superseded_by:
                raise ValueError("该传输已续传，请使用新的传输任务")
            if not self._resumable():
                raise ValueError(self.error or "该传输任务无法续传，请重新发起传输")
            direction = self.direction
            session_id = self.session_id
            remote = self.remote
            items = list(self.items)
            sources = list(self.sources)
            staged = list(self._staged_cleanup)
            password = self._password
            trust_new = self._trust_new
            resumed_bytes = int(self.transferred_bytes or 0)
            resumed_files = int(self.files_done or 0)
            done_sources = {str(st.get("source") or "") for st in self.files_state if st.get("done")}
        sess = _MANAGER.get(session_id)
        if sess is None:
            raise ValueError("SSH 会话已断开，无法续传，请重新连接后再试")
        if direction == "upload":
            remaining = [s for s in sources if s and Path(s).exists() and s not in done_sources]
            if not remaining:
                with self._lock:
                    for st in self.files_state:
                        st["done"] = True
                        st["percent"] = 100
                        st["transferred"] = int(st.get("size") or st.get("transferred") or 0)
                    self.files_done = len(self.files_state)
                    self.percent = 100.0
                    self.transferred_bytes = int(self.total_bytes or self.transferred_bytes or 0)
                    self.state = "done"
                    self.message = "已上传 %d 个项目到 %s" % (len(items), remote or ".")
                    self.updated_at = time.time()
                self._cleanup_staged()
                out = self.info()
                out["resumed_from"] = self.id
                return out
            argv = build_scp_argv(
                host=sess.host, port=sess.port, user=sess.user, auth=sess.auth, key_path=sess.key_path,
                trust_new=trust_new, proxy_jump=sess.proxy_jump, sources=remaining,
                target=_remote_spec(sess.user, sess.host, remote or "."),
                recursive=any(Path(p).is_dir() for p in remaining),
            )
            rec = SshTransfer("upload", sess.id, items=[Path(p).name for p in remaining],
                              remote=remote or ".", argv=argv, password=password, trust_new=trust_new,
                              sources=remaining, staged_cleanup=staged, resume_of=self.id,
                              resumed_from_bytes=resumed_bytes, resumed_files=resumed_files)
        else:
            base = _transfers_root()
            local = base / ("dl-" + uuid.uuid4().hex[:10])
            local.mkdir(parents=True, exist_ok=True)
            rpath = items[0] if items else remote
            try:
                argv = build_scp_argv(
                    host=sess.host, port=sess.port, user=sess.user, auth=sess.auth, key_path=sess.key_path,
                    trust_new=trust_new, proxy_jump=sess.proxy_jump,
                    sources=[_remote_spec(sess.user, sess.host, rpath)], target=str(local), recursive=True,
                )
            except Exception:
                shutil.rmtree(local, ignore_errors=True)
                raise
            rec = SshTransfer("download", sess.id, items=[rpath], remote=rpath, argv=argv,
                              password=password, trust_new=trust_new, local_dir=str(local),
                              staged_cleanup=staged, resume_of=self.id,
                              resumed_from_bytes=resumed_bytes, resumed_files=resumed_files)
        # 暂存目录所有权移交给新任务，避免旧记录释放/清理时误删续传所需文件
        with self._lock:
            self._staged_cleanup = []
        info = _register_transfer(rec)
        with self._lock:
            self.superseded_by = rec.id
        info["resumed_from"] = self.id
        return info


_TRANSFERS: "collections.OrderedDict[str, SshTransfer]" = collections.OrderedDict()
_TRANSFERS_LOCK = threading.Lock()
MAX_TRANSFERS = 24
TRANSFER_KEEP_SECONDS = 1800


def _cleanup_transfers_locked():
    now = time.time()
    for tid in list(_TRANSFERS.keys()):
        rec = _TRANSFERS[tid]
        if rec.state != "running" and now - rec.updated_at > TRANSFER_KEEP_SECONDS:
            _TRANSFERS.pop(tid, None)
            rec.cleanup_files()


def _get_transfer(tid: str) -> SshTransfer | None:
    with _TRANSFERS_LOCK:
        _cleanup_transfers_locked()
        return _TRANSFERS.get(str(tid or ""))


def _register_transfer(rec: SshTransfer) -> dict:
    with _TRANSFERS_LOCK:
        _cleanup_transfers_locked()
        _TRANSFERS[rec.id] = rec
        while len(_TRANSFERS) > MAX_TRANSFERS:
            _tid, old = _TRANSFERS.popitem(last=False)
            try:
                if old.state == "running":
                    old.cancel()
                old.cleanup_files()
            except Exception:  # noqa: BLE001
                pass
    rec.start()
    return rec.info()


def start_upload(session_id: str, local_paths, remote_dir: str = "",
                 staged_cleanup: list[str] | None = None) -> dict:
    """把本机文件/目录上传到 SSH 主机的 remote_dir（默认家目录 .）。"""
    sess = _MANAGER.get(str(session_id or ""))
    if sess is None:
        raise ValueError("SSH 会话不存在或已关闭，请先连接 SSH 主机")
    if isinstance(local_paths, str):
        local_paths = [local_paths]
    if not isinstance(local_paths, (list, tuple)) or not local_paths:
        raise ValueError("请选择要上传的本地文件")
    paths: list[str] = []
    seen: set[str] = set()
    for raw in local_paths:
        p = _validate_local_upload_path(raw)
        if p not in seen:
            seen.add(p)
            paths.append(p)
    rdir = _validate_remote_path(remote_dir, "远端目录", allow_empty=True) or "."
    argv = build_scp_argv(
        host=sess.host, port=sess.port, user=sess.user, auth=sess.auth, key_path=sess.key_path,
        trust_new=sess.trust_new, proxy_jump=sess.proxy_jump, sources=paths,
        target=_remote_spec(sess.user, sess.host, rdir),
        recursive=any(Path(p).is_dir() for p in paths),
    )
    rec = SshTransfer("upload", sess.id, items=[Path(p).name for p in paths], remote=rdir, argv=argv,
                      password=sess._password, trust_new=sess.trust_new, staged_cleanup=staged_cleanup,
                      sources=paths)
    return _register_transfer(rec)


def start_download(session_id: str, remote_path: str, *, staged_cleanup: list[str] | None = None) -> dict:
    """把 SSH 主机上的文件/目录下载到临时目录，完成后通过 transfer/file 或 transfer/archive 取件。"""
    sess = _MANAGER.get(str(session_id or ""))
    if sess is None:
        raise ValueError("SSH 会话不存在或已关闭，请先连接 SSH 主机")
    rpath = _validate_remote_path(remote_path, "远端路径")
    base = _transfers_root()
    local = base / ("dl-" + uuid.uuid4().hex[:10])
    local.mkdir(parents=True, exist_ok=True)
    try:
        argv = build_scp_argv(
            host=sess.host, port=sess.port, user=sess.user, auth=sess.auth, key_path=sess.key_path,
            trust_new=sess.trust_new, proxy_jump=sess.proxy_jump,
            sources=[_remote_spec(sess.user, sess.host, rpath)], target=str(local), recursive=True,
        )
    except Exception:
        shutil.rmtree(local, ignore_errors=True)
        raise
    rec = SshTransfer("download", sess.id, items=[rpath], remote=rpath, argv=argv,
                      password=sess._password, trust_new=sess.trust_new, local_dir=str(local),
                      staged_cleanup=staged_cleanup)
    return _register_transfer(rec)


def transfer_info(tid: str) -> dict:
    rec = _get_transfer(tid)
    if rec is None:
        raise ValueError("文件传输任务不存在或已结束")
    return rec.info()


def cancel_transfer(tid: str) -> dict:
    rec = _get_transfer(tid)
    if rec is None:
        raise ValueError("文件传输任务不存在或已结束")
    return rec.cancel()


def resume_transfer(tid: str) -> dict:
    """续传（断点续传）：上传跳过已完成文件，下载在新临时目录重新拉取；返回新任务信息。"""
    rec = _get_transfer(tid)
    if rec is None:
        raise ValueError("文件传输任务不存在或已结束")
    return rec.resume()


def _download_root(rec: SshTransfer) -> Path:
    if rec.direction != "download":
        raise ValueError("该任务不是下载任务")
    if rec.state != "done":
        if rec.state == "error":
            raise RuntimeError(rec.error or "文件下载失败")
        if rec.state == "cancelled":
            raise RuntimeError("文件下载已取消")
        raise RuntimeError("文件下载尚未完成，请稍候")
    if not rec.local_dir:
        raise FileNotFoundError("下载目录不存在")
    root = Path(rec.local_dir).resolve()
    try:
        root.relative_to(_transfers_root().resolve())
    except ValueError:
        raise ValueError("下载目录无效")
    if not root.is_dir():
        raise FileNotFoundError("下载目录已失效或被清理")
    return root


def resolve_transfer_file(tid: str, name: str = "") -> tuple[Path, str]:
    """解析下载任务中的单个文件（name 为空时仅在恰好一个文件时可用）。"""
    rec = _get_transfer(tid)
    if rec is None:
        raise ValueError("文件传输任务不存在或已结束")
    root = _download_root(rec)
    try:
        files = sorted(p for p in root.rglob("*") if p.is_file())
    except Exception:  # noqa: BLE001
        files = []
    if not files:
        raise FileNotFoundError("下载目录中没有可下载的文件")
    want = str(name or "").strip().replace("\\", "/")
    if not want:
        if len(files) != 1:
            raise ValueError("下载包含多个文件，请使用压缩包下载")
        target = files[0]
    else:
        cand = (root / want).resolve()
        try:
            cand.relative_to(root)
        except ValueError:
            raise ValueError("下载文件名无效")
        if not cand.is_file():
            raise FileNotFoundError("下载文件不存在")
        target = cand
    return target, target.name


def transfer_archive(tid: str) -> tuple[bytes, str]:
    """把下载任务的全部文件打包为 zip（保留相对目录结构），用于目录或多个文件的下载。"""
    import io
    import zipfile
    rec = _get_transfer(tid)
    if rec is None:
        raise ValueError("文件传输任务不存在或已结束")
    root = _download_root(rec)
    files = sorted(p for p in root.rglob("*") if p.is_file())
    if not files:
        raise FileNotFoundError("下载目录中没有可下载的文件")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in files:
            zf.write(p, p.relative_to(root).as_posix())
    first_rel = files[0].relative_to(root)
    top = first_rel.parts[0] if len(first_rel.parts) > 1 else files[0].stem
    base = re.sub(r'[\\/:*?"<>|]+', "_", str(top)).strip("._ ") or "ssh-download"
    name = base if base.lower().endswith(".zip") else base + ".zip"
    return buf.getvalue(), name


def release_transfer(tid: str) -> dict:
    """释放传输任务记录并清理下载临时目录（Tk 端取件后也用于清理）。"""
    with _TRANSFERS_LOCK:
        rec = _TRANSFERS.pop(str(tid or ""), None)
    if rec is None:
        return {"ok": True, "released": False}
    try:
        if rec.state == "running":
            rec.cancel()
        rec.cleanup_files()
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "released": True}


