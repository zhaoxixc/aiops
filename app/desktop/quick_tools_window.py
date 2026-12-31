"""Tk 管理端内嵌常用工具面板（v3.0.45）。

- 在主界面「常用工具」视图内嵌展示（不弹出新窗口）；
- 支持手动输入程序 / 文件 / 文件夹路径、手动输入 CMD 命令（例如 control 打开控制面板）；
- 支持「选择文件…」上传（复制到数据目录并默认用系统原图标显示）与「浏览…」填入本地路径；
- 若运行环境提供 tkdnd，则同时支持把文件直接拖入窗口添加（零第三方依赖，不强制）；
- 卡片为圆角正方形（仅展示图标与名称），左键打开；右键菜单支持打开 / 编辑（名称、目标、类型）/ 删除；
- 数据存储复用 app.quick_tools（与 Web / 原生管理端完全一致）。
"""
from __future__ import annotations

import base64
import os
import tkinter as tk
from tkinter import filedialog, messagebox

from .. import quick_tools
from .theme import C, F, FM, PillButton, RoundedBox, RoundedSelect, ScrollFrame, popup_rounded_menu, show_toast

_KIND_LABELS = ["自动识别", "程序 / 文件路径", "CMD 命令"]
_KIND_VALUES = ["auto", "path", "command"]
_CARD_SIZE = 126
_CARD_GAP = 10


class QuickToolsWindow:
    """内嵌常用工具面板：头部操作 + 添加表单 + 圆角正方形工具卡片网格。"""

    def __init__(self, controller, parent=None):
        self.controller = controller
        self.root = controller.root
        self.win = tk.Frame(parent, bg=C["bg"]) if parent is not None else tk.Frame(self.root, bg=C["bg"])
        self.embedded = parent is not None
        self.closed = False
        self.tools: list[dict] = []
        self._photos: list = []
        self._card_widgets: list = []
        self._form_visible = False
        self._page = 0
        self._page_size = 0
        self._test_page_size = 0
        self._drag = None
        self._in_render = False
        self._build()
        self.refresh()

    # ------------------------------------------------------------------ UI
    def _build(self):
        bg = C["bg"]
        outer = tk.Frame(self.win, bg=bg)
        outer.pack(fill="both", expand=True, padx=14, pady=(10, 12))

        head = tk.Frame(outer, bg=bg)
        head.pack(fill="x", pady=(0, 8))
        self.head_frame = head
        left = tk.Frame(head, bg=bg)
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text="常用工具", bg=bg, fg=C["text"], font=F(13.0, "bold"), anchor="w").pack(anchor="w")
        actions = tk.Frame(head, bg=bg)
        actions.pack(side="right")
        self.refresh_btn = PillButton(actions, "刷新", command=self.refresh, bg="#ffffff", fg=C["text2"],
                                      hover_bg=C["hover"], border=C["border_strong"], font=F(8.2), padx=8, pady=4,
                                      radius=10)
        self.refresh_btn.pack(side="left", padx=(0, 5))
        self.pick_btn = PillButton(actions, "选择文件…", command=self.pick_files, bg="#ffffff", fg=C["text2"],
                                   hover_bg=C["hover"], border=C["border_strong"], font=F(8.2), padx=8, pady=4,
                                   radius=10)
        self.pick_btn.pack(side="left", padx=(0, 5))
        self.add_btn = PillButton(actions, "＋ 添加工具", command=self.toggle_form, bg=C["dark"],
                                  fg=C.get("on_dark", "#ffffff"), hover_bg=C["dark_hover"], font=F(8.2, "bold"),
                                  padx=10, pady=4, radius=10)
        self.add_btn.pack(side="left")

        # 添加表单（初始隐藏，点击「＋ 添加工具」展开）
        self.form_box = RoundedBox(outer, bg=C["panel"], border=C["border"], radius=14, inset=5)
        form = self.form_box.body
        form_in = tk.Frame(form, bg=C["panel"])
        form_in.pack(fill="x", padx=10, pady=10)
        form_in.grid_columnconfigure(1, weight=1)

        def field_label(row, text):
            lbl = tk.Label(form_in, text=text, bg=C["panel"], fg=C["text2"], font=F(8.6, "bold"), anchor="w", width=12)
            lbl.grid(row=row, column=0, sticky="w", padx=(0, 8), pady=(0, 7))
            return lbl

        field_label(0, "名称（可选）")
        self.name_var = tk.StringVar(value="")
        self.name_entry = tk.Entry(form_in, textvariable=self.name_var, relief="flat", bd=0, highlightthickness=1,
                                   highlightbackground=C["border_strong"], highlightcolor=C["green"], bg="#ffffff",
                                   fg=C["text"], insertbackground=C["text"], font=F(9.2))
        self.name_entry.grid(row=0, column=1, columnspan=2, sticky="ew", ipady=5, pady=(0, 7))

        field_label(1, "类型")
        self.kind_select = RoundedSelect(form_in, values=_KIND_LABELS, bg=C["panel"], border=C["border_strong"],
                                         fg=C["text"], font=F(8.8), radius=9, height=32, width=180)
        self.kind_select.grid(row=1, column=1, sticky="w", pady=(0, 7))

        field_label(2, "目标")
        target_wrap = tk.Frame(form_in, bg=C["panel"])
        target_wrap.grid(row=2, column=1, columnspan=2, sticky="ew", pady=(0, 9))
        self.target_var = tk.StringVar(value="")
        self.target_entry = tk.Entry(target_wrap, textvariable=self.target_var, relief="flat", bd=0,
                                     highlightthickness=1, highlightbackground=C["border_strong"],
                                     highlightcolor=C["green"], bg="#ffffff", fg=C["text"],
                                     insertbackground=C["text"], font=F(9.2))
        self.target_entry.pack(side="left", fill="x", expand=True, ipady=5)
        self.browse_btn = PillButton(target_wrap, "浏览…", command=self.browse_target, bg="#ffffff", fg=C["text2"],
                                     hover_bg=C["hover"], border=C["border_strong"], font=F(8.2), padx=9, pady=4,
                                     radius=9)
        self.browse_btn.pack(side="left", padx=(6, 0))

        action_row = tk.Frame(form_in, bg=C["panel"])
        action_row.grid(row=3, column=0, columnspan=3, sticky="ew")
        self.confirm_btn = PillButton(action_row, "添加", command=self.add_from_form, bg=C["dark"],
                                      fg=C.get("on_dark", "#ffffff"), hover_bg=C["dark_hover"],
                                      font=F(8.4, "bold"), padx=14, pady=4, radius=9)
        self.confirm_btn.pack(side="right")
        self.cancel_btn = PillButton(action_row, "取消", command=self.toggle_form, bg="#ffffff", fg=C["text2"],
                                     hover_bg=C["hover"], border=C["border_strong"], font=F(8.4), padx=12, pady=4,
                                     radius=9)
        self.cancel_btn.pack(side="right", padx=(0, 6))

        self.scroll = ScrollFrame(outer, bg=bg)
        self.scroll.pack(fill="both", expand=True)
        self.list_body = self.scroll.body
        self.list_body.bind("<Configure>", self._on_list_configure, add="+")
        self.pager = tk.Frame(outer, bg=bg)
        self.pager.pack(fill="x", pady=(6, 0))
        self.prev_btn = PillButton(self.pager, "上一页", command=lambda: self.page_step(-1), bg="#ffffff",
                                   fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"],
                                   font=F(8.4), padx=9, pady=4, radius=9)
        self.prev_btn.pack(side="left")
        self.next_btn = PillButton(self.pager, "下一页", command=lambda: self.page_step(1), bg="#ffffff",
                                   fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"],
                                   font=F(8.4), padx=9, pady=4, radius=9)
        self.next_btn.pack(side="right")
        jump_wrap = tk.Frame(self.pager, bg=bg)
        jump_wrap.pack(side="right", padx=(0, 6))
        self.jump_btn = PillButton(jump_wrap, "跳转", command=self.jump_page, bg="#ffffff",
                                   fg=C["text2"], hover_bg=C["hover"], border=C["border_strong"],
                                   font=F(8.2), padx=8, pady=4, radius=9)
        self.jump_btn.pack(side="right")
        self.page_var = tk.StringVar(value="1")
        self.page_entry = tk.Entry(jump_wrap, textvariable=self.page_var, relief="flat", bd=0, width=4,
                                   justify="center", highlightthickness=1, highlightbackground=C["border_strong"],
                                   highlightcolor=C["green"], bg="#ffffff", fg=C["text"],
                                   insertbackground=C["text"], font=F(8.8))
        self.page_entry.pack(side="right", padx=(0, 4), ipady=3)
        self.page_entry.bind("<Return>", lambda _e: (self.jump_page(), "break")[1])
        self.page_lbl = tk.Label(self.pager, text="第 1 / 1 页", bg=bg, fg=C["text2"], font=F(8.8, "bold"))
        self.page_lbl.pack(side="left", expand=True)
        self.pager.pack_forget()
        try:
            self.scroll.canvas.bind("<Configure>", self._on_view_resize, add="+")
        except Exception:  # noqa: BLE001
            pass
        self._try_enable_dnd()

    def _try_enable_dnd(self):
        """可选：运行环境带 tkdnd 时支持拖拽文件到面板直接添加（缺失时静默跳过）。"""
        try:
            self.win.tk.call("package", "require", "tkdnd")
            self.win.tk.call("tkdnd::drop_target", "register", self.list_body._w, "DND_Files")
            self.list_body.bind("<<Drop>>", self._on_drop_files, add="+")
            self.win.tk.call("tkdnd::drop_target", "register", self.form_box._w, "DND_Files")
            self.form_box.bind("<<Drop>>", self._on_drop_files, add="+")
        except Exception:  # noqa: BLE001
            pass

    def _on_drop_files(self, event):
        try:
            raw = str(getattr(event, "data", "") or "")
            files = list(self.win.tk.splitlist(raw))
            self._upload_files(files)
        except Exception:  # noqa: BLE001
            pass
        return getattr(event, "action", "copy")

    # ------------------------------------------------------------------ 动作
    def toggle_form(self, show=None):
        visible = (not self._form_visible) if show is None else bool(show)
        self._form_visible = visible
        try:
            if visible:
                self.form_box.pack(fill="x", pady=(0, 8), after=self.head_frame)
                self.root.after(40, lambda: self._safe_focus(self.target_entry))
            else:
                self.form_box.pack_forget()
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _safe_focus(widget):
        try:
            widget.focus_set()
        except Exception:  # noqa: BLE001
            pass

    def browse_target(self):
        try:
            path = filedialog.askopenfilename(parent=self.win, title="选择程序或文件")
        except Exception:  # noqa: BLE001
            path = ""
        if path:
            self.target_var.set(str(path))
            if not self.name_var.get().strip():
                self.name_var.set(os.path.splitext(os.path.basename(path))[0])

    def add_from_form(self):
        target = str(self.target_var.get() or "").strip()
        name = str(self.name_var.get() or "").strip()
        try:
            idx = int(self.kind_select.current())
        except Exception:  # noqa: BLE001
            idx = 0
        kind = _KIND_VALUES[idx] if 0 <= idx < len(_KIND_VALUES) else "auto"
        if not target:
            show_toast(self.win, "请填写工具路径或 CMD 命令", 2400)
            return None
        try:
            item = quick_tools.add_tool(name, target, kind)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.win, f"添加失败：{exc}", 3600)
            return None
        self.name_var.set("")
        self.target_var.set("")
        try:
            self.kind_select.current(0)
        except Exception:  # noqa: BLE001
            pass
        self.toggle_form(False)
        self.refresh(go_last=True)
        show_toast(self.win, f"已添加常用工具：{item.get('name') or target}", 2400)
        return item

    def pick_files(self):
        try:
            files = filedialog.askopenfilenames(parent=self.win, title="选择要添加的程序 / 文件")
        except Exception:  # noqa: BLE001
            files = ()
        return self._upload_files(list(files or []))

    def _upload_files(self, files):
        added = 0
        for path in files or []:
            try:
                p = str(path or "").strip()
                if not p or not os.path.isfile(p):
                    continue
                with open(p, "rb") as fh:
                    raw = fh.read()
                if not raw:
                    continue
                item = quick_tools.upload_tool(os.path.basename(p), base64.b64encode(raw).decode("ascii"), "")
                if item:
                    added += 1
            except Exception as exc:  # noqa: BLE001
                show_toast(self.win, f"添加文件失败（{os.path.basename(str(path))}）：{exc}", 3600)
        if added:
            self.refresh(go_last=True)
            show_toast(self.win, f"已添加 {added} 个常用工具", 2400)
        return added

    def open_tool(self, tool_id: str):
        try:
            res = quick_tools.launch_tool(tool_id)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.win, f"打开失败：{exc}", 3600)
            return False
        item = next((t for t in self.tools if t.get("id") == tool_id), None)
        show_toast(self.win, "已打开：" + str((item or {}).get("name") or (res or {}).get("target") or "工具"), 2000)
        return True

    def delete_tool(self, tool_id: str):
        item = next((t for t in self.tools if t.get("id") == tool_id), None)
        label = str((item or {}).get("name") or tool_id)
        try:
            ok = messagebox.askyesno("删除常用工具", f"确定删除常用工具「{label}」吗？", parent=self.win)
        except Exception:  # noqa: BLE001
            ok = False
        if not ok:
            return False
        try:
            quick_tools.delete_tool(tool_id)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.win, f"删除失败：{exc}", 3200)
            return False
        self.refresh()
        show_toast(self.win, "已删除常用工具", 2000)
        return True

    def update_tool(self, tool_id: str, name: str, target: str, kind: str):
        """编辑已有工具的名称 / 目标 / 类型并刷新卡片（供编辑弹窗与测试调用）。"""
        try:
            item = quick_tools.update_tool(tool_id, name, target, kind)
        except Exception as exc:  # noqa: BLE001
            show_toast(self.win, f"保存失败：{exc}", 3600)
            return None
        self.refresh()
        show_toast(self.win, f"已更新常用工具：{item.get('name') or target}", 2400)
        return item

    def edit_tool(self, tool_id: str):
        """编辑常用工具弹窗：修改名称、类型与目标路径（支持浏览选择文件）。"""
        item = next((t for t in self.tools if t.get("id") == tool_id), None)
        if not item:
            return None
        dlg = tk.Toplevel(self.win)
        dlg.title("编辑常用工具")
        dlg.configure(bg=C["bg"])
        dlg.resizable(False, False)
        try:
            dlg.transient(self.win.winfo_toplevel())
            dlg.grab_set()
        except Exception:  # noqa: BLE001
            pass
        body = tk.Frame(dlg, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=16, pady=14)
        card = RoundedBox(body, bg=C["panel"], border=C["border"], radius=14, inset=5)
        card.pack(fill="x")
        inner = tk.Frame(card.body, bg=C["panel"])
        inner.pack(fill="x", padx=10, pady=10)
        inner.grid_columnconfigure(1, weight=1)
        name_var = tk.StringVar(value=str(item.get("name") or ""))
        target_var = tk.StringVar(value=str(item.get("target") or ""))

        tk.Label(inner, text="名称（可选）", bg=C["panel"], fg=C["text2"], font=F(8.6, "bold"), width=12,
                 anchor="w").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=(0, 7))
        name_entry = tk.Entry(inner, textvariable=name_var, relief="flat", bd=0, highlightthickness=1,
                              highlightbackground=C["border_strong"], highlightcolor=C["green"], bg="#ffffff",
                              fg=C["text"], insertbackground=C["text"], font=F(9.2))
        name_entry.grid(row=0, column=1, columnspan=2, sticky="ew", ipady=5, pady=(0, 7))

        tk.Label(inner, text="类型", bg=C["panel"], fg=C["text2"], font=F(8.6, "bold"), width=12,
                 anchor="w").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=(0, 7))
        kind_select = RoundedSelect(inner, values=_KIND_LABELS, bg=C["panel"], border=C["border_strong"],
                                    fg=C["text"], font=F(8.8), radius=9, height=32, width=180)
        kind_select.grid(row=1, column=1, sticky="w", pady=(0, 7))
        try:
            kind_select.current(1 if str(item.get("kind")) == "path" else 2)
        except Exception:  # noqa: BLE001
            pass

        tk.Label(inner, text="目标", bg=C["panel"], fg=C["text2"], font=F(8.6, "bold"), width=12,
                 anchor="w").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=(0, 2))
        target_wrap = tk.Frame(inner, bg=C["panel"])
        target_wrap.grid(row=2, column=1, columnspan=2, sticky="ew", pady=(0, 2))
        target_entry = tk.Entry(target_wrap, textvariable=target_var, relief="flat", bd=0, highlightthickness=1,
                                highlightbackground=C["border_strong"], highlightcolor=C["green"], bg="#ffffff",
                                fg=C["text"], insertbackground=C["text"], font=F(9.2))
        target_entry.pack(side="left", fill="x", expand=True, ipady=5)

        def browse_edit():
            try:
                path = filedialog.askopenfilename(parent=dlg, title="选择程序或文件")
            except Exception:  # noqa: BLE001
                path = ""
            if path:
                target_var.set(str(path))
                if not name_var.get().strip():
                    name_var.set(os.path.splitext(os.path.basename(path))[0])

        edit_browse = PillButton(target_wrap, "浏览…", command=browse_edit, bg="#ffffff", fg=C["text2"],
                                 hover_bg=C["hover"], border=C["border_strong"], font=F(8.2), padx=9, pady=4, radius=9)
        edit_browse.pack(side="left", padx=(6, 0))

        def close_dialog():
            try:
                dlg.grab_release()
            except Exception:  # noqa: BLE001
                pass
            try:
                dlg.destroy()
            except Exception:  # noqa: BLE001
                pass

        def do_save(_event=None):
            target = str(target_var.get() or "").strip()
            name = str(name_var.get() or "").strip()
            if not target:
                show_toast(self.win, "请填写工具路径或 CMD 命令", 2400)
                target_entry.focus_set()
                return "break"
            try:
                idx = int(kind_select.current())
            except Exception:  # noqa: BLE001
                idx = 0
            kind = _KIND_VALUES[idx] if 0 <= idx < len(_KIND_VALUES) else "auto"
            try:
                quick_tools.update_tool(tool_id, name, target, kind)
            except Exception as exc:  # noqa: BLE001
                show_toast(self.win, f"保存失败：{exc}", 3600)
                return "break"
            close_dialog()
            self.refresh()
            show_toast(self.win, f"已更新常用工具：{name or target}", 2400)
            return "break"

        footer = tk.Frame(body, bg=C["bg"])
        footer.pack(fill="x", pady=(12, 0))
        save_btn = PillButton(footer, "保存", command=do_save, bg=C["dark"], fg=C.get("on_dark", "#ffffff"),
                              hover_bg=C["dark_hover"], font=F(8.6, "bold"), padx=16, pady=5, radius=9)
        save_btn.pack(side="right")
        cancel_btn = PillButton(footer, "取消", command=close_dialog, bg="#ffffff", fg=C["text2"],
                                hover_bg=C["hover"], border=C["border_strong"], font=F(8.6), padx=14, pady=5, radius=9)
        cancel_btn.pack(side="right", padx=(0, 8))
        dlg.bind("<Return>", do_save)
        dlg.bind("<Escape>", lambda _e: (close_dialog(), "break")[1])
        dlg.protocol("WM_DELETE_WINDOW", close_dialog)
        try:
            dlg.update_idletasks()
            w, h = max(480, int(dlg.winfo_reqwidth())), max(250, int(dlg.winfo_reqheight()))
            px = self.win.winfo_rootx() + max(0, (self.win.winfo_width() - w) // 2)
            py = self.win.winfo_rooty() + max(0, (self.win.winfo_height() - h) // 2)
            dlg.geometry(f"{w}x{h}+{px}+{py}")
            dlg.lift()
            dlg.focus_force()
            name_entry.focus_set()
            name_entry.selection_range(0, "end")
        except Exception:  # noqa: BLE001
            pass
        return dlg

    def _card_menu_labels(self):
        return ["打开", "编辑…", "删除"]

    def _card_menu_items(self, tool_id: str):
        return [
            ("打开", lambda i=tool_id: self.open_tool(i), {"icon": "connect"}),
            ("编辑…", lambda i=tool_id: self.edit_tool(i), {"icon": "edit"}),
            "sep",
            ("删除", lambda i=tool_id: self.delete_tool(i), {"icon": "delete", "danger": True}),
        ]

    def _show_card_menu(self, tool_id: str, event):
        try:
            popup_rounded_menu(self.win, int(event.x_root), int(event.y_root), self._card_menu_items(tool_id),
                               width=150, font_size=9.2)
        except Exception:  # noqa: BLE001
            pass
        return "break"

    # ------------------------------------------------------------------ 刷新与渲染
    def _photo_for(self, icon_uri: str, max_side: int = 44):
        raw = str(icon_uri or "")
        if not raw.startswith("data:image/"):
            return None
        try:
            b64 = raw.split(",", 1)[1]
            photo = tk.PhotoImage(data=b64)
            mx = max(int(photo.width()), int(photo.height()))
            if max_side > 0 and mx > max_side:
                factor = int((mx + max_side - 1) // max_side)
                photo = photo.subsample(factor, factor)
            self._photos.append(photo)
            return photo
        except Exception:  # noqa: BLE001
            return None

    def refresh(self, go_last: bool = False):
        try:
            self.tools = quick_tools.list_tools()
        except Exception as exc:  # noqa: BLE001
            self.tools = []
            show_toast(self.win, f"读取常用工具失败：{exc}", 3200)
        if go_last:
            self._page = 10 ** 6
        self._render()

    def _measure_page_size(self) -> int:
        """按卡片区实际宽高计算每页可完整容纳的卡片数（列 × 行）。"""
        if int(getattr(self, "_test_page_size", 0) or 0) > 0:
            return int(self._test_page_size)
        try:
            width = int(self.list_body.winfo_width())
        except Exception:  # noqa: BLE001
            width = 0
        if width <= 1:
            width = 6 * (_CARD_SIZE + _CARD_GAP)
        cols = max(1, (width + _CARD_GAP) // (_CARD_SIZE + _CARD_GAP))
        try:
            height = int(self.scroll.canvas.winfo_height())
        except Exception:  # noqa: BLE001
            height = 0
        if height <= _CARD_SIZE:
            rows = 4
        else:
            rows = max(1, (height + _CARD_GAP) // (_CARD_SIZE + _CARD_GAP))
        return max(1, cols * rows)

    def _on_list_configure(self, _event=None):
        self._regrid_cards()
        self._on_view_resize()

    def _on_view_resize(self, _event=None):
        if self._in_render or not self.tools:
            return
        old = max(1, int(self._page_size or 0))
        new = self._measure_page_size()
        if old != new:
            first = max(0, int(self._page)) * old
            self._page = first // new
            self._render()

    def page_count(self) -> int:
        size = max(1, int(self._page_size or self._measure_page_size()))
        return max(1, (len(self.tools) + size - 1) // size)

    def page_step(self, delta: int):
        total = self.page_count()
        nxt = max(0, min(total - 1, int(self._page) + int(delta)))
        if nxt != self._page:
            self._page = nxt
            self._render()
        return self._page

    def jump_page(self, value=None):
        total = self.page_count()
        raw = self.page_var.get() if value is None else value
        try:
            n = int(str(raw).strip())
        except Exception:  # noqa: BLE001
            show_toast(self.win, f"请输入 1 - {total} 之间的页码", 2200)
            return False
        if n < 1 or n > total:
            show_toast(self.win, f"请输入 1 - {total} 之间的页码", 2200)
            return False
        self._page = n - 1
        self._render()
        return True

    def _update_pager(self, total: int):
        pager = getattr(self, "pager", None)
        if pager is None:
            return
        if not self.tools:
            try:
                pager.pack_forget()
            except Exception:  # noqa: BLE001
                pass
            return
        try:
            pager.pack(fill="x", pady=(6, 0))
            self.page_lbl.configure(text=f"第 {self._page + 1} / {total} 页")
            if self.win.focus_get() is not self.page_entry:
                self.page_var.set(str(self._page + 1))
        except Exception:  # noqa: BLE001
            pass

    def _render(self):
        self._in_render = True
        try:
            for ch in list(self.list_body.winfo_children()):
                try:
                    ch.destroy()
                except Exception:  # noqa: BLE001
                    pass
            self._photos = []
            self._card_widgets = []
            if not self.tools:
                self._page = 0
                self._page_size = self._measure_page_size()
                self._update_pager(1)
                empty = RoundedBox(self.list_body, bg=C["panel"], border=C["border"], radius=14, inset=6)
                empty.pack(fill="x", pady=(4, 10))
                tk.Label(empty.body, text="还没有常用工具", bg=C["panel"], fg=C["text"],
                     font=F(11.0, "bold")).pack(pady=28)
                return
            size = self._measure_page_size()
            self._page_size = size
            total = max(1, (len(self.tools) + size - 1) // size)
            self._page = max(0, min(total - 1, int(self._page)))
            start = self._page * size
            for it in self.tools[start:start + size]:
                self._render_card(it)
            self._regrid_cards()
            self._update_pager(total)
        finally:
            self._in_render = False

    def _regrid_cards(self, _event=None):
        cards = list(getattr(self, "_card_widgets", None) or [])
        if not cards:
            return
        try:
            width = int(self.list_body.winfo_width())
        except Exception:  # noqa: BLE001
            width = 0
        if width <= 1:
            width = 6 * (_CARD_SIZE + _CARD_GAP)
        cols = max(1, (width + _CARD_GAP) // (_CARD_SIZE + _CARD_GAP))
        for idx, card in enumerate(cards):
            try:
                card.grid(row=idx // cols, column=idx % cols, padx=(0, _CARD_GAP), pady=(0, _CARD_GAP),
                          sticky="nw")
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ 拖拽排序
    def _card_under_pointer(self, x_root: int, y_root: int):
        best = None
        best_dist = None
        for idx, card in enumerate(list(self._card_widgets or [])):
            try:
                x, y = card.winfo_rootx(), card.winfo_rooty()
                w, h = max(1, card.winfo_width()), max(1, card.winfo_height())
            except Exception:  # noqa: BLE001
                continue
            dx = x_root - (x + w / 2.0)
            dy = y_root - (y + h / 2.0)
            dist = dx * dx + dy * dy
            if best_dist is None or dist < best_dist:
                best_dist = dist
                after = (x_root >= x + w / 2.0) if abs(dy) <= h / 2.0 else (y_root >= y + h / 2.0)
                best = (idx, bool(after), card)
        return best

    def _drag_press(self, tool_id: str, card, event):
        try:
            self._drag = {"id": tool_id, "x": int(event.x_root), "y": int(event.y_root), "moved": False}
        except Exception:  # noqa: BLE001
            self._drag = None

    def _drag_motion(self, event):
        drag = self._drag
        if not drag:
            return
        try:
            dx = abs(int(event.x_root) - drag["x"])
            dy = abs(int(event.y_root) - drag["y"])
        except Exception:  # noqa: BLE001
            return
        if not drag["moved"] and dx + dy < 7:
            return
        drag["moved"] = True
        hit = self._card_under_pointer(int(event.x_root), int(event.y_root))
        target = hit[2] if hit else None
        for card in list(self._card_widgets or []):
            try:
                missing = bool(getattr(card, "_tool_missing", False))
                card.set_border(C["green"] if card is target else (C["red_text"] if missing else C["border"]))
            except Exception:  # noqa: BLE001
                pass

    def _drag_release(self, event):
        drag = self._drag
        self._drag = None
        if not drag:
            return
        if not drag.get("moved"):
            self.open_tool(drag.get("id") or "")
            return
        hit = self._card_under_pointer(int(event.x_root), int(event.y_root))
        if hit is not None:
            local_idx, after, _card = hit
            global_idx = int(self._page) * max(1, int(self._page_size)) + local_idx + (1 if after else 0)
            self.reorder_tool(drag.get("id") or "", global_idx)
        else:
            for card in list(self._card_widgets or []):
                self._card_hover(card, False)

    def reorder_tool(self, tool_id: str, to_index: int):
        """把工具拖到 to_index（原始列表插入位）并持久化新顺序；供拖拽与测试调用。"""
        items = [dict(t) for t in self.tools]
        old = next((i for i, t in enumerate(items) if t.get("id") == tool_id), -1)
        if old < 0:
            return False
        target = max(0, min(len(items), int(to_index)))
        moved = items.pop(old)
        if old < target:
            target -= 1
        target = max(0, min(len(items), target))
        if target == old:
            return False
        items.insert(target, moved)
        try:
            self.tools = quick_tools.reorder_tools([str(t.get("id") or "") for t in items])
        except Exception as exc:  # noqa: BLE001
            show_toast(self.win, f"调整顺序失败：{exc}", 3200)
            self.refresh()
            return False
        self._page = target // max(1, int(self._page_size or self._measure_page_size()))
        self._render()
        show_toast(self.win, "已调整常用工具顺序", 1800)
        return True

    def _card_hover(self, card, on: bool):
        missing = bool(getattr(card, "_tool_missing", False))
        try:
            card.set_border(C["green"] if on else (C["red_text"] if missing else C["border"]))
        except Exception:  # noqa: BLE001
            pass

    def _render_card(self, it: dict):
        tid = str(it.get("id") or "")
        name = str(it.get("name") or "未命名工具")
        missing = it.get("exists") is False
        card = RoundedBox(self.list_body, bg=C["panel"], border=C["red_text"] if missing else C["border"],
                          radius=18, inset=6, autoheight=False, width=_CARD_SIZE, height=_CARD_SIZE)
        card._tool_missing = missing
        card._tool_id = tid
        card._tool_name = name
        card.configure(cursor="hand2")
        body = card.body
        body.configure(cursor="hand2")
        icon_holder = tk.Frame(body, bg=C["panel"], width=52, height=52, cursor="hand2")
        icon_holder.pack(pady=(13, 6))
        icon_holder.pack_propagate(False)
        photo = self._photo_for(it.get("icon") or "", 44)
        icon_widgets = []
        if photo is not None:
            icon_lbl = tk.Label(icon_holder, image=photo, bg=C["panel"], cursor="hand2")
            icon_lbl.image = photo
            icon_lbl.place(relx=0.5, rely=0.5, anchor="center")
            icon_widgets.append(icon_lbl)
        else:
            glyph = name.strip()[:1] or "工"
            tile = tk.Label(icon_holder, text=glyph, bg=C["green_bg"], fg=C["green_text"], font=F(16.0, "bold"),
                            cursor="hand2")
            tile.place(relx=0.5, rely=0.5, anchor="center", width=46, height=46)
            icon_widgets.append(tile)
        shown = name if len(name) <= 9 else name[:8] + "…"
        name_lbl = tk.Label(body, text=shown, bg=C["panel"], fg=C["red_text"] if missing else C["text"],
                            font=F(9.4, "bold"), anchor="center", justify="center", cursor="hand2")
        name_lbl.pack(fill="x", padx=4)
        menu = lambda e, i=tid: self._show_card_menu(i, e)
        for w in [card, body, icon_holder, name_lbl] + icon_widgets:
            try:
                w.bind("<ButtonPress-1>", lambda e, i=tid, c=card: self._drag_press(i, c, e), add="+")
                w.bind("<B1-Motion>", self._drag_motion, add="+")
                w.bind("<ButtonRelease-1>", self._drag_release, add="+")
                w.bind("<Button-3>", menu, add="+")
                w.bind("<Enter>", lambda _e, c=card: self._card_hover(c, True), add="+")
                w.bind("<Leave>", lambda _e, c=card: self._card_hover(c, False), add="+")
            except Exception:  # noqa: BLE001
                pass
        self._card_widgets.append(card)

    def refresh_theme(self):
        """主题切换后重建卡片（apply_theme 已先给现有控件换色，这里确保图标/按钮颜色与新主题一致）。"""
        old_page = int(self._page)
        old_size = max(1, int(self._page_size or 0))
        self._photos = []
        self._card_widgets = []
        self._drag = None
        for ch in list(self.win.winfo_children()):
            try:
                ch.destroy()
            except Exception:  # noqa: BLE001
                pass
        self._form_visible = False
        self._page_size = 0
        self._build()
        self._page = (old_page * old_size) // max(1, self._measure_page_size())
        self._render()

    def close(self):
        self.closed = True
