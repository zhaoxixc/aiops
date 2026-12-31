"""把大模型输出的 Markdown 渲染为 tkinter Text 控件内容（标题/段落/列表/代码块/表格/引用）。

表格用内嵌 Frame 网格真实渲染（单元格自动换行），其余块用 Text 标签排版；
控件高度会根据换行后的显示行数 + 内嵌表格高度自动调整，配合外层滚动容器使用。
"""
from __future__ import annotations

import re
import tkinter as tk
from tkinter import font as tkfont

from .theme import C, F, FM, FAM, FAM_MONO

_INLINE_RE = re.compile(r"(\*\*.+?\*\*|`[^`\n]+`|\[[^\]]+\]\(https?://[^\s)]+\))")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")


def _is_table_sep(ln: str) -> bool:
    return bool(_TABLE_SEP_RE.match(ln))


def _split_row(ln: str) -> list[str]:
    t = ln.strip()
    if t.startswith("|"):
        t = t[1:]
    if t.endswith("|"):
        t = t[:-1]
    return [c.strip() for c in t.split("|")]


def _is_block_start(lines: list[str], i: int) -> bool:
    ln = lines[i]
    if re.match(r"^\s*```", ln):
        return True
    if re.match(r"^#{1,6}\s+", ln):
        return True
    if re.match(r"^\s*>\s?", ln):
        return True
    if re.match(r"^\s*([-*+]|\d+[.)])\s+", ln):
        return True
    if re.match(r"^\s*([-*_])(\s*\1){2,}\s*$", ln):
        return True
    if "|" in ln and i + 1 < len(lines) and _is_table_sep(lines[i + 1]):
        return True
    return False


def parse_blocks(md: str) -> list[tuple]:
    """把 Markdown 拆成块：code / table / h / hr / quote / ul / ol / p。"""
    lines = str(md or "").replace("\r\n", "\n").split("\n")
    blocks: list[tuple] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        # 代码块
        if re.match(r"^\s*```", line):
            buf = []
            i += 1
            while i < n and not re.match(r"^\s*```", lines[i]):
                buf.append(lines[i])
                i += 1
            i += 1
            blocks.append(("code", "\n".join(buf)))
            continue
        # 表格
        if "|" in line and i + 1 < n and _is_table_sep(lines[i + 1]):
            headers = _split_row(line)
            i += 2
            rows = []
            while i < n and lines[i].strip() != "" and "|" in lines[i]:
                rows.append(_split_row(lines[i]))
                i += 1
            blocks.append(("table", headers, rows))
            continue
        # 标题
        hm = re.match(r"^(#{1,6})\s+(.*)$", line)
        if hm:
            blocks.append(("h", len(hm.group(1)), hm.group(2).strip()))
            i += 1
            continue
        # 分隔线
        if re.match(r"^\s*([-*_])(\s*\1){2,}\s*$", line):
            blocks.append(("hr",))
            i += 1
            continue
        # 引用
        if re.match(r"^\s*>\s?", line):
            buf = []
            while i < n and re.match(r"^\s*>\s?", lines[i]):
                buf.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            blocks.append(("quote", buf))
            continue
        # 列表
        if re.match(r"^\s*([-*+]|\d+[.)])\s+", line):
            ordered = bool(re.match(r"^\s*\d+[.)]\s+", line))
            items = []
            while i < n:
                mm = re.match(r"^\s*([-*+]|\d+[.)])\s+(.*)$", lines[i])
                if not mm:
                    break
                items.append(mm.group(2))
                i += 1
            blocks.append(("ol" if ordered else "ul", items))
            continue
        # 空行
        if not line.strip():
            i += 1
            continue
        # 段落
        buf = [line]
        i += 1
        while i < n and lines[i].strip() != "" and not _is_block_start(lines, i):
            buf.append(lines[i])
            i += 1
        blocks.append(("p", buf))
    return blocks


def _plain(text: str) -> str:
    """去掉行内 Markdown 标记的纯文本（用于单元格内容）。"""
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", r"\1 (\2)", s)
    return s


class MarkdownText(tk.Text):
    """只读 Markdown 展示控件：渲染后自动调整高度，宽度随父容器拉伸。"""

    _TABLE_PADY = 4

    def __init__(self, parent, base_size: float = 10, bg: str | None = None, fg: str | None = None):
        bg = bg or parent.cget("bg")
        fg = fg or C["text"]
        super().__init__(
            parent, wrap="word", bd=0, highlightthickness=0, padx=0, pady=0,
            bg=bg, fg=fg, font=F(base_size), cursor="arrow", insertwidth=0,
            selectbackground=C["select_bg"], spacing1=2, spacing3=4, width=1, height=1,
        )
        self._base = base_size
        self._bg = bg
        self._windows: list[tk.Widget] = []
        self._resize_after = None
        # v3.0.36 类 Codex 文档排版：标题分级加粗、列表悬挂缩进、行内代码/代码块浅灰底、引用左侧灰绿文字
        self.tag_configure("bold", font=F(base_size, "bold"))
        self.tag_configure("h1", font=F(base_size + 5, "bold"), spacing1=18, spacing3=6)
        self.tag_configure("h2", font=F(base_size + 3, "bold"), spacing1=14, spacing3=5)
        self.tag_configure("h3", font=F(base_size + 1, "bold"), spacing1=10, spacing3=3)
        self.tag_configure("code_inline", font=FM(max(6, base_size - 0.5)), background=C["inline_code_bg"],
                           foreground=C["green_text"])
        self.configure(font=F(base_size))
        self.tag_configure("codeblock", font=FM(max(6, base_size - 1)), background=C["inline_code_bg"],
                           foreground=C["text"], lmargin1=14, lmargin2=14, rmargin=12, spacing1=2, spacing3=2)
        self.tag_configure("quote", foreground=C["muted"], lmargin1=16, lmargin2=16, spacing1=2, spacing3=2)
        self.tag_configure("list", lmargin1=10, lmargin2=28, spacing3=3)
        self.tag_configure("list_marker", foreground=C["muted"])
        self.tag_configure("hr", foreground=C["border_strong"])
        self.tag_configure("link", foreground=C["blue_text"])
        self.bind("<Configure>", self._on_configure)

    # ------------------------------------------------------------ 尺寸自适应
    def _on_configure(self, _e=None):
        try:
            if self._resize_after:
                self.after_cancel(self._resize_after)
            self._resize_after = self.after(60, self.autosize)
        except Exception:  # noqa: BLE001
            pass

    def autosize(self):
        self._resize_after = None
        try:
            self.update_idletasks()
            spacing1 = int(float(self.cget("spacing1") or 0))
            spacing3 = int(float(self.cget("spacing3") or 0))
            line_h = max(12, tkfont.Font(root=self, font=F(self._base)).metrics("linespace") + spacing1 + spacing3)
            res = self.count("1.0", "end-1c", "displaylines")
            if isinstance(res, (tuple, list)):
                text_lines = int(res[0] or 0)
            else:
                text_lines = int(res or 0)
            # v3.0.52：Tk Text 的行含内嵌表格窗口时会自动撑高（约窗口高度 + 上下 pady），
            # 之前按字体行高再额外估算并 +1/+2 会重复预留，导致表格下方出现大块空白；
            # 这里只补足超出普通行高的像素并换算为行数，保留 1 行安全余量。
            extra_px = 0
            for w in self._windows:
                try:
                    if not w.winfo_exists():
                        continue
                    wh = w.winfo_reqheight()
                    # Tk 内嵌窗口所在行高 = 窗口高 + 上下 pady + spacing1 + spacing3，超出普通行的像素就是需要补的行数。
                    extra_px += max(0, int(wh) + self._TABLE_PADY * 2 + spacing1 + spacing3 - line_h)
                except Exception:  # noqa: BLE001
                    pass
            extra = (extra_px + line_h - 1) // line_h if extra_px > 0 else 0
            # +1 行：覆盖末尾换行后的空行，保证最后一段与表格下方不被裁切。
            self.configure(height=max(1, text_lines + extra + 1))
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------ 渲染
    def render(self, md: str):
        self.configure(state="normal")
        self.delete("1.0", "end")
        self._windows = []
        blocks = parse_blocks(md)
        first = True
        for blk in blocks:
            kind = blk[0]
            if not first:
                self.insert("end", "\n")
            first = False
            if kind == "code":
                self.insert("end", blk[1] + "\n", "codeblock")
            elif kind == "table":
                frame = self._make_table(blk[1], blk[2])
                self._windows.append(frame)
                self.insert("end", "\n")
                self.window_create("end", window=frame, pady=self._TABLE_PADY, padx=1)
                self.insert("end", "\n")
            elif kind == "h":
                lvl = min(3, max(1, int(blk[1])))
                self._insert_inline(blk[2], base_tag=f"h{lvl}", bold_tag=f"h{lvl}")
                self.insert("end", "\n")
            elif kind == "hr":
                self.insert("end", "─" * 46 + "\n", "hr")
            elif kind == "quote":
                for line in blk[1]:
                    self._insert_inline(line, base_tag="quote")
                    self.insert("end", "\n", "quote")
            elif kind in ("ul", "ol"):
                for idx, item in enumerate(blk[1]):
                    prefix = ("•  " if kind == "ul" else f"{idx + 1}.  ")
                    self.insert("end", prefix, ("list", "list_marker"))
                    self._insert_inline(item, base_tag="list")
                    self.insert("end", "\n", "list")
            elif kind == "p":
                for j, line in enumerate(blk[1]):
                    if j:
                        self.insert("end", "\n")
                    self._insert_inline(line)
                self.insert("end", "\n")
        self.configure(state="disabled")
        self.autosize()
        try:
            self.after_idle(self.autosize)
        except Exception:  # noqa: BLE001
            pass

    def _insert_inline(self, text: str, base_tag: str | None = None, bold_tag: str = "bold"):
        tags_common = (base_tag,) if base_tag else ()
        pos = 0
        for m in _INLINE_RE.finditer(text):
            if m.start() > pos:
                self.insert("end", text[pos:m.start()], tags_common)
            tok = m.group(0)
            if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
                inner = tok[2:-2]
                tags = (bold_tag,) if bold_tag else ("bold",)
                self.insert("end", inner, tags_common + tags)
            elif tok.startswith("`") and tok.endswith("`"):
                self.insert("end", tok[1:-1], tags_common + ("code_inline",))
            else:
                mm = re.match(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", tok)
                if mm:
                    self.insert("end", mm.group(1), tags_common + ("link",))
                    self.insert("end", " (" + mm.group(2) + ")", tags_common + ("link",))
                else:
                    self.insert("end", tok, tags_common)
            pos = m.end()
        if pos < len(text):
            self.insert("end", text[pos:], tags_common)

    def _col_widths(self) -> tuple[int, int]:
        try:
            avail = self.winfo_width()
            if avail < 120:
                avail = int(self.master.winfo_width()) if self.master is not None else 620
            if avail < 120:
                avail = 620
        except Exception:  # noqa: BLE001
            avail = 620
        avail = max(300, avail - 6)
        w0 = int(max(84, min(150, avail * 0.27)))
        w1 = int(max(160, avail - w0 - 46))
        return w0, w1

    def _make_table(self, headers: list[str], rows: list[list[str]]) -> tk.Frame:
        wrap0, wrap1 = self._col_widths()
        all_rows = [headers] + rows
        ncols = max(1, max(len(r) for r in all_rows))
        frame = tk.Frame(self, bg=C["border"])
        for ri, row in enumerate(all_rows):
            for ci in range(ncols):
                raw = row[ci] if ci < len(row) else ""
                lbl = tk.Label(
                    frame, text=_plain(raw), bg=C["table_head_bg"] if ri == 0 else self._bg,
                    fg=C["text"], font=F(self._base - 1.5, "bold" if ri == 0 else "normal"),
                    justify="left", anchor="w",
                    wraplength=(wrap0 if ci == 0 else max(120, int(wrap1 / max(1, ncols - 1)))),
                    padx=8, pady=4,
                )
                lbl.grid(row=ri, column=ci, sticky="nsew",
                         padx=(0, 1) if ci < ncols - 1 else 0,
                         pady=(0, 1) if ri < len(all_rows) - 1 else 0)
        if ncols >= 2:
            frame.grid_columnconfigure(0, weight=0)
            frame.grid_columnconfigure(1, weight=1)
            for c in range(2, ncols):
                frame.grid_columnconfigure(c, weight=1)
        return frame


def render_markdown(parent, md: str, base_size: float = 10, bg: str | None = None) -> MarkdownText:
    w = MarkdownText(parent, base_size=base_size, bg=bg)
    w.render(md)
    return w


def configure_markdown_tags(widget: tk.Text, base_size: float = 8.8, prefix: str = "md_") -> None:
    """为任意 tk.Text 配置 Markdown 展示标签（SSH AI 结果面板等追加式场景复用）。"""
    p = prefix
    widget.tag_configure(p + "bold", font=F(base_size, "bold"))
    widget.tag_configure(p + "h1", font=F(base_size + 5, "bold"), spacing1=14, spacing3=5)
    widget.tag_configure(p + "h2", font=F(base_size + 2.5, "bold"), spacing1=12, spacing3=4)
    widget.tag_configure(p + "h3", font=F(base_size + 1, "bold"), spacing1=8, spacing3=3)
    widget.tag_configure(p + "code_inline", font=FM(max(6, base_size - 0.6)), background=C["inline_code_bg"],
                         foreground=C["green_text"])
    widget.tag_configure(p + "codeblock", font=FM(max(6, base_size - 0.6)), background=C["inline_code_bg"],
                         foreground=C["text"], lmargin1=14, lmargin2=14, rmargin=10, spacing1=2, spacing3=2)
    widget.tag_configure(p + "quote", foreground=C["muted"], lmargin1=16, lmargin2=16)
    widget.tag_configure(p + "list", lmargin1=10, lmargin2=26, spacing3=3)
    widget.tag_configure(p + "hr", foreground=C["border_strong"])
    widget.tag_configure(p + "link", foreground=C["green_text"])
    widget.tag_configure(p + "table", font=FM(max(6, base_size - 1.0)), foreground=C["text2"],
                         background=C["table_bg"], lmargin1=10, lmargin2=10, rmargin=8)


def _insert_inline_into(widget: tk.Text, text: str, tags_common: tuple, prefix: str,
                        bold_tag: str | None = None) -> None:
    bold_actual = bold_tag or (prefix + "bold")
    value = str(text or "")
    pos = 0
    for m in _INLINE_RE.finditer(value):
        if m.start() > pos:
            widget.insert("end", value[pos:m.start()], tags_common)
        tok = m.group(0)
        if tok.startswith("**") and tok.endswith("**") and len(tok) > 4:
            widget.insert("end", tok[2:-2], tags_common + (bold_actual,))
        elif tok.startswith("`") and tok.endswith("`"):
            widget.insert("end", tok[1:-1], tags_common + (prefix + "code_inline",))
        else:
            mm = re.match(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", tok)
            if mm:
                widget.insert("end", mm.group(1) + " (" + mm.group(2) + ")", tags_common + (prefix + "link",))
            else:
                widget.insert("end", tok, tags_common)
        pos = m.end()
    if pos < len(value):
        widget.insert("end", value[pos:], tags_common)


def insert_markdown(widget: tk.Text, md: str, base_size: float = 8.8, prefix: str = "md_") -> None:
    """把 Markdown 直接写入现有 tk.Text（调用方负责 state=normal / disabled 与滚动）。"""
    configure_markdown_tags(widget, base_size, prefix)
    blocks = parse_blocks(md or "")
    first = True
    for blk in blocks:
        kind = blk[0]
        if not first:
            widget.insert("end", "\n")
        first = False
        if kind == "code":
            widget.insert("end", str(blk[1]) + "\n", (prefix + "codeblock",))
        elif kind == "table":
            headers = blk[1]
            rows = blk[2]
            widget.insert("end", "  " + "  |  ".join(_plain(str(h)) for h in headers) + "\n",
                          (prefix + "table", prefix + "bold"))
            for row in rows:
                widget.insert("end", "  " + "  |  ".join(_plain(str(c)) for c in row) + "\n", (prefix + "table",))
        elif kind == "h":
            lvl = min(3, max(1, int(blk[1])))
            tag = prefix + "h%d" % lvl
            _insert_inline_into(widget, blk[2], (tag,), prefix, bold_tag=tag)
            widget.insert("end", "\n")
        elif kind == "hr":
            widget.insert("end", "─" * 40 + "\n", (prefix + "hr",))
        elif kind == "quote":
            for line in blk[1]:
                _insert_inline_into(widget, line, (prefix + "quote",), prefix)
                widget.insert("end", "\n", (prefix + "quote",))
        elif kind in ("ul", "ol"):
            for idx, item in enumerate(blk[1]):
                marker = "•  " if kind == "ul" else ("%d.  " % (idx + 1))
                widget.insert("end", marker, (prefix + "list",))
                _insert_inline_into(widget, item, (prefix + "list",), prefix)
                widget.insert("end", "\n", (prefix + "list",))
        elif kind == "p":
            for j, line in enumerate(blk[1]):
                if j:
                    widget.insert("end", "\n")
                _insert_inline_into(widget, line, (), prefix)
            widget.insert("end", "\n")
