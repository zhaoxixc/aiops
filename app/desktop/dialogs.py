"""统一风格弹窗组件（Tkinter）：与管理端原生弹窗保持同一套视觉语言。

- DialogHero：紧凑说明文字（标题已由窗口标题写明，不再显示绿色图标块和粗体标题；主界面的 AI 品牌标识保持不变）
- 白色圆角卡片（RoundedBox，radius 14，浅灰绿描边）
- 主按钮（墨绿底白字）/ 次按钮（白底描边，圆角 8）与右对齐操作栏
- show_confirm / show_notice：替代系统 messagebox 的确认/提示窗口
"""
from __future__ import annotations

import tkinter as tk

from .theme import (C, FAM, F, PillButton, RoundedBox, apply_window_icon, center_window, draw_brand_logo,
                    round_rect, show_window, widget_bg)


def primary_button(parent, text, command, *, danger=False, radius=8, padx=18, pady=7, font=None):
    """主按钮：管理端 RoundedButton 主色（墨绿；危险操作深红）。"""
    bg = C["red"] if danger else C["dark"]
    hover = "#c73d3d" if danger else C["dark_hover"]
    return PillButton(parent, text, command, bg=bg, fg="#ffffff", hover_bg=hover,
                      font=font or F(9, "bold"), padx=padx, pady=pady, radius=radius)


def secondary_button(parent, text, command, *, danger=False, radius=8, padx=16, pady=7, font=None):
    """次按钮：白底描边圆角按钮（对应管理端默认 RoundedButton）。"""
    if danger:
        return PillButton(parent, text, command, bg="#ffffff", fg=C["red_text"], hover_bg=C["red_bg"],
                          border=C["red_border"], hover_border=C["red_border"],
                          font=font or F(9), padx=padx, pady=pady, radius=radius)
    return PillButton(parent, text, command, bg="#ffffff", fg=C["text"], hover_bg=C["hover_soft"],
                      border=C["border"], hover_border=C["border_strong"],
                      font=font or F(9), padx=padx, pady=pady, radius=radius)


class DialogHero(tk.Frame):
    """弹窗说明区：只显示简短灰色说明文字。

    弹窗标题已经写明功能名称，因此不再重复显示绿色图标块和粗体标题（与原生管理端一致）；
    主界面里的 AI 品牌标识仍由 draw_brand_logo 绘制。
    """

    def __init__(self, parent, glyph="", title="", detail="", *, bg=None, tile=0):
        bg = bg or widget_bg(parent)
        super().__init__(parent, bg=bg)
        self._bg = bg
        self.title_lbl = None
        self.detail_lbl = tk.Label(self, text=str(detail or ""), bg=bg, fg=C["muted"], font=F(9),
                                   anchor="w", justify="left")
        if detail:
            self.detail_lbl.pack(fill="x")
        self.bind("<Configure>", self._on_configure, add="+")

    def _on_configure(self, event):
        try:
            if int(event.width) > 8:
                self.detail_lbl.configure(wraplength=max(120, int(event.width) - 4))
        except Exception:  # noqa: BLE001
            pass


def dialog_card(parent, *, fill=None, border=None, radius=14, autoheight=True):
    """统一圆角卡片（白底 + 浅描边）。"""
    return RoundedBox(parent, bg=fill or C["panel"], border=border or C["border"], radius=radius,
                      autoheight=autoheight)


def _dialog_shell(root, title: str, width: int):
    dlg = tk.Toplevel(root)
    dlg.withdraw()
    try:
        dlg.title(title)
    except Exception:  # noqa: BLE001
        pass
    dlg.configure(bg=C["bg"])
    dlg.resizable(False, False)
    apply_window_icon(dlg)
    outer = tk.Frame(dlg, bg=C["bg"])
    outer.pack(fill="both", expand=True, padx=20, pady=(14, 16))
    return dlg, outer


def _present(root, dlg: tk.Toplevel, width: int, height: int | None = None, card: RoundedBox | None = None):
    try:
        if card is not None:
            card.sync_height()
        dlg.update_idletasks()
        dlg.update()
        if card is not None:
            card.sync_height()
        dlg.update_idletasks()
    except Exception:  # noqa: BLE001
        pass
    if height is None:
        try:
            height = max(160, int(dlg.winfo_reqheight()))
        except Exception:  # noqa: BLE001
            height = 240
    parent = None
    try:
        if root is not None and str(root.state()) not in ("withdrawn", "iconic") and root.winfo_viewable():
            parent = root
    except Exception:  # noqa: BLE001
        parent = None
    if parent is not None:
        try:
            dlg.transient(root)
        except Exception:  # noqa: BLE001
            pass
    center_window(dlg, int(width), int(height), parent)
    show_window(dlg)
    try:
        dlg.lift()
        dlg.focus_force()
    except Exception:  # noqa: BLE001
        pass
    return parent


def _message_dialog(root, title: str, message: str, *, confirm_text: str, cancel_text: str | None = None,
                    danger: bool = False, detail: str = "", option_text: str = "") -> tuple[bool, bool]:
    width = 500
    dlg, outer = _dialog_shell(root, title, width)
    if detail:
        hero = DialogHero(outer, "", title, detail)
        hero.pack(fill="x", pady=(0, 6))

    card = dialog_card(outer)
    card.pack(fill="x")
    body = tk.Frame(card.body, bg=C["panel"])
    body.pack(fill="x", padx=10, pady=8)
    tk.Label(body, text=str(message), bg=C["panel"], fg=C["text"], font=F(9), justify="left",
             anchor="w", wraplength=width - 88).pack(fill="x")
    option_var = tk.BooleanVar(master=dlg, value=False)
    if option_text:
        tk.Checkbutton(body, text=str(option_text), variable=option_var, bg=C["panel"], fg=C["text"],
                       activebackground=C["panel"], activeforeground=C["text"], selectcolor="#ffffff",
                       font=F(9), highlightthickness=0, bd=0, anchor="w", cursor="hand2").pack(
            fill="x", pady=(8, 0))

    actions = tk.Frame(outer, bg=C["bg"])
    actions.pack(fill="x", pady=(10, 0))
    result = {"ok": False, "checked": False}

    def done(ok: bool):
        result["ok"] = bool(ok)
        try:
            result["checked"] = bool(option_var.get())
        except Exception:  # noqa: BLE001
            result["checked"] = False
        try:
            dlg.destroy()
        except Exception:  # noqa: BLE001
            pass

    ok_btn = primary_button(actions, confirm_text, lambda: done(True), danger=danger)
    ok_btn.pack(side="right")
    if cancel_text is not None:
        cancel_btn = secondary_button(actions, cancel_text, lambda: done(False))
        cancel_btn.pack(side="right", padx=(0, 8))
    dlg.protocol("WM_DELETE_WINDOW", lambda: done(False))
    dlg.bind("<Escape>", lambda _e: done(False))
    dlg.bind("<Return>", lambda _e: done(True))

    _present(root, dlg, width, card=card)
    try:
        dlg.grab_set()
        ok_btn.focus_set()
    except Exception:  # noqa: BLE001
        pass
    try:
        dlg.wait_window()
    except Exception:  # noqa: BLE001
        pass
    return bool(result["ok"]), bool(result["checked"])


def show_confirm(root, title: str, message: str, *, confirm_text: str = "确定", cancel_text: str = "取消",
                 danger: bool = False, detail: str = "") -> bool:
    """主题化确认窗口（返回 True 表示用户确认）。"""
    ok, _checked = _message_dialog(root, title, message, confirm_text=confirm_text, cancel_text=cancel_text,
                                   danger=danger, detail=detail)
    return ok


def show_confirm_option(root, title: str, message: str, *, option_text: str, confirm_text: str = "确定",
                        cancel_text: str = "取消", danger: bool = False, detail: str = "") -> tuple[bool, bool]:
    """带底部复选框确认窗口：返回 (是否确认, 是否勾选复选框)。"""
    return _message_dialog(root, title, message, confirm_text=confirm_text, cancel_text=cancel_text,
                           danger=danger, detail=detail, option_text=option_text)


def show_notice(root, title: str, message: str, *, action: str = "确定", danger: bool = False,
                detail: str = "") -> None:
    """主题化提示窗口（单按钮）。"""
    _message_dialog(root, title, message, confirm_text=action, cancel_text=None, danger=danger, detail=detail)
