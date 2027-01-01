"""桌面端（tkinter）通用主题、字体与自定义扁平控件。"""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from app import design_tokens as _dt

# 统一 Design Tokens（app/design_tokens.json）：三端共享语义命名。
# Tk 调色板用 ui_ 前缀追加语义 key（如 ui_surface_1 / ui_text_primary / ui_focus），
# 旧键保持原值以兼容历史锚点与主题色映射。
def _ui_token_keys(theme_name: str) -> dict:
    pal = {}
    for key, value in _dt.theme_colors(theme_name).items():
        pal["ui_" + str(key).replace("-", "_")] = value
    return pal


UI_RADIUS = _dt.RADIUS
UI_SPACING = _dt.SPACING
UI_FONT_SIZE = _dt.FONT_SIZE
UI_LINE_HEIGHT = _dt.LINE_HEIGHT
UI_MEASURE = _dt.MEASURE
UI_MOTION = _dt.MOTION
UI_ICON = _dt.ICON
UI_FOCUS = _dt.FOCUS
UI_DENSITY = _dt.DENSITY


def ui_token(name: str, palette: dict | None = None) -> str:
    pal = palette if palette is not None else C
    return str(pal.get("ui_" + str(name).replace("-", "_"), ""))


def motion_ms(kind: str = "base") -> int:
    return _dt.motion_ms(kind)


def density_metrics(name: str = "comfortable") -> dict:
    """界面密度尺寸（舒适 / 紧凑），与 Design Tokens foundation.density 对齐。"""
    return _dt.density_metrics(name)


def motion_enabled() -> bool:
    return not _dt.prefers_reduced_motion()


def motion_delay(kind: str = "base") -> int:
    return 0 if _dt.prefers_reduced_motion() else _dt.motion_ms(kind)


# 与原生管理端（windows_native/DirectCards.cs Theme）保持一致的一组语义色：
# 浅灰绿底、墨绿主色、暖白卡片、低饱和描边、深红危险色。
C = {
    "bg": "#f5f8f6",
    "panel": "#ffffff",
    "side": "#fafcfb",
    "border": "#dae4de",
    "border_strong": "#c4d5cb",
    "text": "#192a23",
    "text2": "#33463d",
    "muted": "#64746d",
    "faint": "#7f9088",
    # 主色：管理端 Theme.Green（#087C40），悬停 #0A8B48
    "dark": "#087c40",
    "dark_hover": "#0a8b48",
    "green": "#087c40",
    "green_bg": "#e8f6ed",
    "green_text": "#087c40",
    "green_border": "#cbe5d6",
    "amber": "#a16207",
    "amber_bg": "#fef3c7",
    "amber_text": "#92400e",
    "amber_soft": "#fff9ee",
    "amber_border": "#f0d9ae",
    "red": "#b93333",
    "red_bg": "#fbeaea",
    "red_text": "#b93333",
    "red_border": "#f0c4c4",
    "blue": "#087c40",
    "blue_bg": "#e8f6ed",
    "blue_text": "#087c40",
    "blue_border": "#cbe5d6",
    "select_bg": "#cfe9da",
    "gray_bg": "#f1f5f2",
    "gray_text": "#4b5d55",
    "code_bg": "#f1f5f2",
    "hover": "#f1f6f2",
    "hover_soft": "#f5faf6",
    # 浅绿提示卡 / 信息内框（对应管理端连接弹窗的步骤提示卡与设备信息条）
    "tint": "#f1f8f3",
    "tint_border": "#d6e8dd",
    # v3.0.57：会话 / SSH AI 区域语义色（用户气泡、工具步骤、待确认方案、代码块、过程说明等）
    "bubble_bg": "#eff6f2",
    "bubble_border": "#d7e8de",
    "chip_bg": "#f6f8f7",
    "proposal_bg": "#fff8ec",
    "proposal_border": "#f2d7a7",
    "proposal_tag_bg": "#f7cf5b",
    "proposal_tag_fg": "#5c3d00",
    "preamble_bg": "#f7faf8",
    "preamble_border": "#e6ece9",
    "ai_bg": "#f8fbf9",
    "step_bg": "#edf3ef",
    "inline_code_bg": "#eef2f0",
    "out_bg": "#f4f7f5",
    "note_bg": "#f2f7f4",
    "table_bg": "#f7faf8",
    "table_head_bg": "#f9fafb",
    # 墨绿主按钮上的文字色（不随主题的浅色反白；墨水主题下仍保持清晰对比）
    "on_dark": "#ffffff",
}

# ---------------------------------------------------------------- v3.0.44 四套主题调色板
# 说明：C 始终保持为同一个 dict 对象（其它模块 import 的是同一引用），切换主题时原地更新内容；
# 已存在的控件由 apply_theme(root, name) 按旧调色板 → 新调色板映射重着色。
DEFAULT_PALETTE = dict(C)
THEME_LABELS = {"default": "默认", "night": "黑夜主题", "eye": "护眼", "ink": "墨水"}


def _make_palette(**overrides):
    p = dict(DEFAULT_PALETTE)
    p.update(overrides)
    return p


THEMES = {
    "default": dict(DEFAULT_PALETTE),
    "night": _make_palette(
        bg="#0f1419", panel="#161d24", side="#121920", border="#2a3742", border_strong="#3a4a57",
        text="#e6edf3", text2="#c9d4de", muted="#8fa0ae", faint="#6f8090",
        dark="#2ea043", dark_hover="#3fb950", green="#3fb950", green_bg="#12281a", green_text="#56d364",
        green_border="#1f4a2b", amber="#d29922", amber_bg="#2b2312", amber_text="#e3b341",
        amber_soft="#241d10", amber_border="#4a3a18", red="#f85149", red_bg="#331416", red_text="#ff7b72",
        red_border="#5a2426", blue="#3fb950", blue_bg="#12281a", blue_text="#56d364", blue_border="#1f4a2b",
        select_bg="#1f4a2b", gray_bg="#1e2830", gray_text="#b6c2cc", code_bg="#1b242c", hover="#1c2731",
        hover_soft="#18222b", tint="#14251b", tint_border="#23452f", on_dark="#ffffff",
        bubble_bg="#17331f", bubble_border="#23452f", chip_bg="#1e2830",
        proposal_bg="#241d10", proposal_border="#4a3a18", proposal_tag_bg="#d29922", proposal_tag_fg="#14100a",
        preamble_bg="#141c23", preamble_border="#2a3742", ai_bg="#141b22", step_bg="#1e2830",
        inline_code_bg="#1b242c", out_bg="#141c23", note_bg="#18222b", table_bg="#141c23", table_head_bg="#1e2830",
    ),
    "eye": _make_palette(
        bg="#e9e2cf", panel="#f6f0df", side="#efe7d3", border="#d9cfb4", border_strong="#c9bc99",
        text="#3f3524", text2="#554833", muted="#7d6f56", faint="#988a70",
        dark="#7a5c2e", dark_hover="#8a6a38", green="#6f8f3a", green_bg="#e6ead0", green_text="#5c6c28",
        green_border="#c6cfa3", amber="#b07818", amber_bg="#f3e4bd", amber_text="#7a5312",
        amber_soft="#f7ecd2", amber_border="#ddc691", red="#a8452f", red_bg="#f2dcd2", red_text="#8f3522",
        red_border="#e0b9a9", blue="#6f8f3a", blue_bg="#e6ead0", blue_text="#5c6c28", blue_border="#c6cfa3",
        select_bg="#d8dfbd", gray_bg="#ede5d2", gray_text="#5c503b", code_bg="#eee4cc", hover="#e7dfca",
        hover_soft="#efe8d6", tint="#f0ead8", tint_border="#d9cfb0", on_dark="#ffffff",
        bubble_bg="#e6ead0", bubble_border="#c6cfa3", chip_bg="#ede5d2",
        proposal_bg="#f7ecd2", proposal_border="#ddc691", proposal_tag_bg="#d8b25c", proposal_tag_fg="#3f3524",
        preamble_bg="#efe8d6", preamble_border="#d9cfb4", ai_bg="#f2ebd8", step_bg="#ede5d2",
        inline_code_bg="#eee4cc", out_bg="#ede5d2", note_bg="#efe8d6", table_bg="#efe8d6", table_head_bg="#ede5d2",
    ),
    "ink": _make_palette(
        bg="#f1f1f1", panel="#ffffff", side="#f7f7f7", border="#cfcfcf", border_strong="#a9a9a9",
        text="#101010", text2="#262626", muted="#555555", faint="#777777",
        dark="#1a1a1a", dark_hover="#333333", green="#2b2b2b", green_bg="#ebebeb", green_text="#1a1a1a",
        green_border="#c4c4c4", amber="#4a4a4a", amber_bg="#ececec", amber_text="#262626",
        amber_soft="#f4f4f4", amber_border="#c4c4c4", red="#333333", red_bg="#e6e6e6", red_text="#1a1a1a",
        red_border="#c4c4c4", blue="#2b2b2b", blue_bg="#ebebeb", blue_text="#1a1a1a", blue_border="#c4c4c4",
        select_bg="#dcdcdc", gray_bg="#ececec", gray_text="#333333", code_bg="#f0f0f0", hover="#e9e9e9",
        hover_soft="#f2f2f2", tint="#f2f2f2", tint_border="#d0d0d0", on_dark="#ffffff",
        bubble_bg="#ebebeb", bubble_border="#c4c4c4", chip_bg="#ececec",
        proposal_bg="#f4f4f4", proposal_border="#c4c4c4", proposal_tag_bg="#d0d0d0", proposal_tag_fg="#111111",
        preamble_bg="#f4f4f4", preamble_border="#cfcfcf", ai_bg="#f7f7f7", step_bg="#ececec",
        inline_code_bg="#f0f0f0", out_bg="#f0f0f0", note_bg="#f2f2f2", table_bg="#f4f4f4", table_head_bg="#ececec",
    ),
}
# 合并统一 Design Tokens 的 ui_* 语义色（不覆盖旧键；切主题时随 C 原地更新）
for _theme_name in list(THEMES.keys()):
    THEMES[_theme_name].update(_ui_token_keys(_theme_name))
DEFAULT_PALETTE.update(THEMES["default"])
C.update(THEMES["default"])
_current_theme = "default"


def normalize_theme(name: str) -> str:
    t = str(name or "").strip().lower()
    return t if t in THEMES else "default"


def current_theme() -> str:
    return _current_theme


def palette_for(name: str) -> dict:
    return dict(THEMES.get(normalize_theme(name), THEMES["default"]))


def set_palette(name: str) -> str:
    """原地更新共享调色板 C（New widgets 会直接使用新主题色）。返回规范主题名。"""
    global _current_theme
    t = normalize_theme(name)
    pal = palette_for(t)
    C.clear()
    C.update(pal)
    _current_theme = t
    return t


def _theme_color_map(old_name: str, new_name: str) -> dict:
    old_pal = THEMES.get(old_name, DEFAULT_PALETTE)
    new_pal = THEMES.get(new_name, DEFAULT_PALETTE)
    cmap: dict[str, str] = {}
    for key, val in old_pal.items():
        nv = new_pal.get(key, val)
        if str(val).lower() != str(nv).lower():
            # 语义色可能与基础色共用同一色值（如 ink 的 border / preamble_border 均为 #cfcfcf）：
            # 基础色先定义、优先映射，避免后追加的语义色覆盖基础控件颜色映射。
            cmap.setdefault(str(val).lower(), nv)
    # 组件中常见的硬编码浅色（未走 C 调色板的固定色）
    extras = {
        "#ffffff": new_pal["panel"], "#fff": new_pal["panel"], "#fbfdfc": new_pal["panel"],
        "#f3f7f4": new_pal["hover"], "#f1f6f3": new_pal["hover"], "#f1f2f4": new_pal["hover"],
        "#e8f6ed": new_pal["green_bg"], "#cbe5d6": new_pal["green_border"], "#fdf1f1": new_pal["red_bg"],
        "#f4d6d6": new_pal["red_border"], "#eff7f2": new_pal["green_bg"], "#d6ebde": new_pal["green_border"],
        "#f3f6f4": new_pal["code_bg"], "#fafcfb": new_pal["side"], "#f7f9f8": new_pal["bg"],
        "#f7faf8": new_pal["bg"], "#fafafb": new_pal["side"], "#fff8ec": new_pal["amber_soft"],
        "#fffbeb": new_pal["amber_soft"], "#e5e7eb": new_pal["border"], "#b9c4be": new_pal["faint"],
        "#c65656": new_pal["red"], "#677a71": new_pal["text2"], "#f3f4f6": new_pal["gray_bg"],
        "#f1f8f3": new_pal["tint"], "#f3f6f4": new_pal["code_bg"], "#f9fafb": new_pal["panel"],
        "#f8fbf9": new_pal["panel"], "#fafcfb": new_pal["side"], "#e9efec": new_pal["hover"],
        "#cdd9d3": new_pal["border_strong"], "#96ac9f": new_pal["faint"], "#d5d8de": new_pal["border_strong"],
        "#eff6f2": new_pal["bubble_bg"], "#d7e8de": new_pal["bubble_border"], "#f6f8f7": new_pal["chip_bg"],
        "#f2d7a7": new_pal["proposal_border"], "#f7cf5b": new_pal["proposal_tag_bg"], "#5c3d00": new_pal["proposal_tag_fg"],
        "#e6ece9": new_pal["preamble_border"], "#edf3ef": new_pal["step_bg"], "#eef2f0": new_pal["inline_code_bg"],
        "#f4f7f5": new_pal["out_bg"], "#f2f7f4": new_pal["note_bg"], "#fff8ec": new_pal["proposal_bg"],
        "#f7faf8": new_pal["preamble_bg"], "#fffbeb": new_pal["amber_soft"],
    }
    for k, v in extras.items():
        if k not in cmap and k != str(new_pal.get("panel", "")).lower():
            cmap.setdefault(k, v)
    if new_name == "ink":
        # 墨水主题：除保留纯黑/纯白与中性灰外，所有带彩色的值都收敛成灰度
        def _gray(hexv: str) -> str:
            h = str(hexv or "").lstrip("#")
            if len(h) == 3:
                h = "".join(ch * 2 for ch in h)
            if len(h) != 6:
                return hexv
            try:
                r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
            except ValueError:
                return hexv
            if max(r, g, b) - min(r, g, b) < 10:
                return hexv
            y = int(round(0.299 * r + 0.587 * g + 0.114 * b))
            return "#%02x%02x%02x" % (y, y, y)
        for k in list(cmap.keys()):
            cmap[k] = _gray(cmap[k])
    def _is_gray(hexv: str) -> bool:
        h = str(hexv or "").lstrip("#")
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        if len(h) != 6:
            return True
        try:
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        except ValueError:
            return True
        return max(r, g, b) - min(r, g, b) < 10

    # v3.0.58 设计规范增补：ui_* 语义 token 精确映射。
    # 旧控件颜色（legacy 调色板 / extras 硬编码）与 ui_* 同色冲突时保留旧映射，避免旧主题切换回归；
    # 旧色未被占用时补充 ui_* 映射；切到墨水主题时 ui_* 的彩色语义 token（信息蓝 / 克制红 / 焦点蓝等）
    # 优先于旧灰度收敛映射，避免墨水主题丢失彩色层级。
    for key, val in old_pal.items():
        if not str(key).startswith("ui_"):
            continue
        nv = new_pal.get(key, val)
        ov = str(val).lower()
        if ov == str(nv).lower():
            continue
        if new_name == "ink" and not _is_gray(str(nv)):
            cmap[ov] = nv
        elif ov not in cmap:
            cmap[ov] = nv
    return cmap


def _map_hex(cmap: dict, value):
    if not isinstance(value, str):
        return None
    key = value.strip().lower()
    return cmap.get(key)


def _recolor_widget(w: tk.Misc, cmap: dict) -> None:
    if not cmap:
        return
    try:
        if not w.winfo_exists():
            return
    except Exception:  # noqa: BLE001
        return
    # 自定义控件的内部颜色属性
    for attr, redraw in (("_bg", "_draw"), ("_fg", "_draw"), ("_hover_bg", "_draw"), ("_border", "_draw"),
                         ("_hover_border", "_draw"), ("_disabled_bg", "_draw"), ("_disabled_fg", "_draw"),
                         ("_fill", "_redraw"), ("_outline", "_redraw")):
        if hasattr(w, attr):
            cur = getattr(w, attr, None)
            nv = _map_hex(cmap, cur)
            if nv is not None:
                try:
                    setattr(w, attr, nv)
                except Exception:  # noqa: BLE001
                    pass
    # RoundedCardWindow
    if isinstance(w, tk.Toplevel) and hasattr(w, "_bg") and hasattr(w, "_border") and hasattr(w, "_draw_chrome"):
        nb = _map_hex(cmap, getattr(w, "_bg", ""))
        no = _map_hex(cmap, getattr(w, "_border", ""))
        if nb is not None:
            w._bg = nb
        if no is not None:
            w._border = no
        try:
            if hasattr(w, "body"):
                w.body.configure(bg=w._bg)
        except Exception:  # noqa: BLE001
            pass
        try:
            w._draw_chrome()
        except Exception:  # noqa: BLE001
            pass
    # 标准控件选项（含 Toplevel 弹窗与 Canvas 自身底色）
    if not isinstance(w, tk.Menu):
        for opt in ("background", "foreground", "activebackground", "activeforeground", "highlightbackground",
                    "highlightcolor", "selectbackground", "selectforeground", "insertbackground",
                    "disabledforeground", "troughcolor", "buttonbackground", "fieldbackground"):
            try:
                cur = w.cget(opt)
            except Exception:  # noqa: BLE001
                continue
            nv = _map_hex(cmap, str(cur))
            if nv is not None:
                try:
                    w.configure(**{opt: nv})
                except Exception:  # noqa: BLE001
                    pass
    if isinstance(w, tk.Menu):
        for opt in ("bg", "fg", "activebackground", "activeforeground", "disabledforeground"):
            try:
                cur = w.cget(opt)
            except Exception:  # noqa: BLE001
                continue
            nv = _map_hex(cmap, str(cur))
            if nv is not None:
                try:
                    w.configure(**{opt: nv})
                except Exception:  # noqa: BLE001
                    pass
    if isinstance(w, tk.Canvas):
        # 普通 Canvas 图元：映射 fill / outline；PillButton 等自绘控件随后会 _draw 重画
        try:
            for item in w.find_all():
                itype = w.type(item)
                for opt in ("fill", "outline"):
                    try:
                        cur = w.itemcget(item, opt)
                    except Exception:  # noqa: BLE001
                        continue
                    nv = _map_hex(cmap, str(cur))
                    if nv is not None:
                        try:
                            w.itemconfigure(item, **{opt: nv})
                        except Exception:  # noqa: BLE001
                            pass
                if itype == "text":
                    try:
                        cur = w.itemcget(item, "fill")
                    except Exception:  # noqa: BLE001
                        cur = ""
        except Exception:  # noqa: BLE001
            pass
    if isinstance(w, tk.Text):
        try:
            for tag in w.tag_names():
                if not tag:
                    continue
                for opt in ("foreground", "background", "selectforeground", "selectbackground"):
                    try:
                        cur = w.tag_cget(tag, opt)
                    except Exception:  # noqa: BLE001
                        continue
                    if not cur:
                        continue
                    nv = None
                    low = str(cur).strip().lower()
                    if tag.startswith("fg_") and len(tag) == 9:
                        nv = ("#111111" if _current_theme == "ink" else "#" + tag[3:])
                    elif tag.startswith("bg_") and len(tag) == 9:
                        nv = ("#ffffff" if _current_theme == "ink" else "#" + tag[3:])
                    else:
                        nv = _map_hex(cmap, low)
                    if nv is not None and nv != cur:
                        try:
                            w.tag_configure(tag, **{opt: nv})
                        except Exception:  # noqa: BLE001
                            pass
        except Exception:  # noqa: BLE001
            pass
        try:
            w.configure(bg=w.cget("background"))  # no-op 触发重绘
        except Exception:  # noqa: BLE001
            pass
    # 自绘控件重画（在属性映射之后）
    for meth in ("_draw", "_redraw"):
        if hasattr(w, meth):
            try:
                getattr(w, meth)()
            except Exception:  # noqa: BLE001
                pass
            break
    try:
        children = list(w.winfo_children())
    except Exception:  # noqa: BLE001
        children = []
    for ch in children:
        _recolor_widget(ch, cmap)


def _known_toplevels(root: tk.Misc) -> list:
    out = [root]
    seen = {str(root)}
    try:
        for name in root.tk.splitlist(root.tk.call("winfo", "children", ".")):
            w = root.nametowidget(name)
            if w is not None and str(w) not in seen:
                seen.add(str(w))
                out.append(w)
    except Exception:  # noqa: BLE001
        pass
    return out


def _apply_option_defaults(root: tk.Misc) -> None:
    """统一新控件默认焦点环 / 占位色 / 等宽字体（旧控件由 _recolor_widget 保持兼容）。"""
    try:
        opts = {
            "*Entry.highlightColor": C.get("ui_focus", C["dark"]),
            "*Entry.highlightBackground": C.get("ui_border_default", C["border"]),
            "*Text.highlightColor": C.get("ui_focus", C["dark"]),
            "*Text.highlightBackground": C.get("ui_border_default", C["border"]),
            "*Listbox.highlightColor": C.get("ui_focus", C["dark"]),
            "*Listbox.selectBackground": C.get("ui_selected", C["selected"]),
            "*Listbox.selectForeground": C.get("ui_text_primary", C["text"]),
            "*Menu.selectColor": C.get("ui_brand_primary", C["green"]),
        }
        for pattern, value in opts.items():
            root.option_add(pattern, value)
    except Exception:  # noqa: BLE001
        pass


def configure_ttk_styles(root: tk.Misc) -> None:
    """按统一 token 配置 ttk 树 / 滚动条样式（在 apply_theme 中调用，也可单独用于测试）。"""
    try:
        style = ttk.Style(root)
        surface1 = C.get("ui_surface_1", C["panel"])
        surface2 = C.get("ui_surface_2", C["panel"])
        ink = C.get("ui_text_primary", C["text"])
        muted = C.get("ui_text_muted", C["muted"])
        selected = C.get("ui_selected", C["selected"])
        border = C.get("ui_border_default", C["border"])
        strong = C.get("ui_border_strong", C["border_strong"])
        for name in ("NotesTree.Treeview", "SshTree.Treeview", "SshHosts.Treeview", "Treeview"):
            style.configure(name, background=surface1, fieldbackground=surface1, foreground=ink, bordercolor=border,
                            lightcolor=surface1, darkcolor=surface1, rowheight=28)
            style.map(name, background=[("selected", selected)], foreground=[("selected", ink)])
        for name in ("TScrollbar", "Vertical.TScrollbar", "Thin.Vertical.TScrollbar"):
            style.configure(name, background=strong, troughcolor=surface2, bordercolor=surface2, lightcolor=strong,
                            darkcolor=strong, arrowcolor=muted, gripcount=0, arrowsize=10, width=10)
            style.map(name, background=[("active", C.get("ui_focus", muted)), ("pressed", C.get("ui_focus", muted))])
    except Exception:  # noqa: BLE001
        pass


def apply_theme(root: tk.Misc, name: str) -> str:
    """切换主题：原地更新 C，并把 root 下当前所有控件（含 Toplevel 弹窗/菜单）重新着色。"""
    new_name = normalize_theme(name)
    old_name = _current_theme
    cmap = _theme_color_map(old_name, new_name)
    set_palette(new_name)
    for top in _known_toplevels(root):
        _recolor_widget(top, cmap)
    for top in out_extra_toplevels():
        _recolor_widget(top, cmap)
    # ttk 样式（Treeview / Scrollbar）按新配色重新设置
    configure_ttk_styles(root)
    _apply_option_defaults(root)
    try:
        root.configure(bg=C["bg"])
    except Exception:  # noqa: BLE001
        pass
    return new_name


_EXTRA_TOPLEVELS: list = []


def register_toplevel(win: tk.Misc) -> None:
    """登记独立创建的 Toplevel（如 RoundedCardWindow/Toast/菜单），切主题时一并重着色。"""
    try:
        if win is not None and win not in _EXTRA_TOPLEVELS:
            _EXTRA_TOPLEVELS.append(win)
    except Exception:  # noqa: BLE001
        pass


def out_extra_toplevels() -> list:
    alive = []
    for w in list(_EXTRA_TOPLEVELS):
        try:
            if w.winfo_exists():
                alive.append(w)
        except Exception:  # noqa: BLE001
            pass
    _EXTRA_TOPLEVELS[:] = alive
    return alive


FAM = "Microsoft YaHei UI"
FAM_EMOJI = "Segoe UI Emoji"
FAM_MONO = "Cascadia Mono"


def _sz(size) -> int:
    """Tk 字体大小必须是整数（点）；这里统一把 8.5 这类小数四舍五入。"""
    return max(6, int(float(size) + 0.5))


def F(size=10, weight="normal"):
    return (FAM, _sz(size), weight)


def FM(size=10, weight="normal"):
    return (FAM_MONO, _sz(size), weight)


def FE(size=12):
    return (FAM_EMOJI, _sz(size))


def layout_scale(win: tk.Misc) -> float:
    """Scale fixed pixel containers with Tk's current DPI (96 DPI = 1)."""
    return max(1.0, min(1.6, float(win.tk.call("tk", "scaling")) * 0.75))


def widget_bg(w) -> str:
    try:
        return str(w.cget("bg"))
    except Exception:  # noqa: BLE001
        try:
            m = w.master
            return widget_bg(m) if m is not None else C["panel"]
        except Exception:  # noqa: BLE001
            return C["panel"]


_TRANSPARENT_KEY = "#010203"


def _corner_inset(radius: float) -> int:
    """内嵌内容需要退让的像素数，保证方角控件落在圆角曲线内部。"""
    return max(4, int(math.ceil(float(radius) * 0.30)) + 1)


class RoundedBox(tk.Canvas):
    """圆角容器：Canvas 绘制圆角底板 + 内嵌 self.body（内容放进 body）。

    默认自动按内容高度收缩（autoheight=True）；用于铺满剩余区域的容器时传 autoheight=False。
    """

    def __init__(self, parent, *, bg=None, border=None, radius=14,
                 inset=None, autoheight=True, **kw):
        if bg is None:
            bg = C["panel"]
        if border is None:
            border = C["border"]
        super().__init__(parent, bg=widget_bg(parent), highlightthickness=0, bd=0, **kw)
        self._radius = float(radius)
        self._fill = bg
        self._outline = border or ""
        self._inset = int(inset) if inset is not None else _corner_inset(self._radius)
        self._autoheight = bool(autoheight)
        self._req_h = 0
        self._last_size = (0, 0)
        self.body = tk.Frame(self, bg=bg)
        self._win = self.create_window(self._inset, self._inset, anchor="nw", window=self.body)
        self.bind("<Configure>", self._on_configure)
        self.body.bind("<Configure>", self._on_body_configure)
        self.after_idle(self._sync_height)

    def _on_body_configure(self, _e=None):
        self._sync_height()

    def _sync_height(self):
        if not self._autoheight:
            return
        try:
            if not self.winfo_exists():
                return
            req_h = int(self.body.winfo_reqheight())
        except Exception:  # noqa: BLE001
            return
        if req_h <= 0:
            return
        want = req_h + self._inset * 2
        if want != self._req_h:
            self._req_h = want
            try:
                self.configure(height=want)
            except Exception:  # noqa: BLE001
                pass

    def _on_configure(self, e):
        self._layout(e.width, e.height)
        if self._autoheight:
            self._sync_height()

    def _layout(self, w, h):
        if w <= 1 or h <= 1:
            return
        if self._last_size == (w, h):
            return
        self._last_size = (w, h)
        inset = self._inset
        try:
            self.coords(self._win, inset, inset)
            if self._autoheight:
                # 自适应高度：不锁死内嵌 body 的高度，让 body 随内容自动改变尺寸并触发
                # <Configure> -> _sync_height；嵌套圆角卡片/动态增删内容时也能自动撑开。
                self.itemconfigure(self._win, width=max(1, w - inset * 2))
            else:
                self.itemconfigure(self._win, width=max(1, w - inset * 2), height=max(1, h - inset * 2))
        except Exception:  # noqa: BLE001
            pass
        self._redraw(w, h)

    def _redraw(self, w=None, h=None):
        if w is None or h is None:
            w, h = self.winfo_width(), self.winfo_height()
        if w <= 2 or h <= 2:
            return
        try:
            self.delete("box")
            if self._fill:
                # 坐标内缩 1px：Tk 画布会裁剪到图元边界，若贴着 w-0.5/h-0.5 绘制，
                # 右侧与底部 1px 描边会被裁掉（圆角输入框/列表卡片看起来缺右边和底边）。
                round_rect(self, 1, 1, w - 1, h - 1, self._radius,
                           fill=self._fill, outline=self._outline or self._fill,
                           width=1 if self._outline else 0, tags="box")
                self.tag_lower("box")
        except Exception:  # noqa: BLE001
            pass

    def set_colors(self, fill=None, border=None):
        if fill is not None:
            self._fill = fill
            try:
                self.body.configure(bg=fill)
                for ch in self.body.winfo_children():
                    try:
                        if isinstance(ch, (tk.Frame, tk.Label)):
                            ch.configure(bg=fill)
                    except Exception:  # noqa: BLE001
                        pass
            except Exception:  # noqa: BLE001
                pass
        if border is not None:
            self._outline = border
        self._redraw()

    def set_border(self, border):
        self._outline = border or ""
        self._redraw()

    def sync_height(self):
        """内容变化后重新按 body 请求高度调整（用于动态内容）。"""
        self._sync_height()


class RoundedCardWindow(tk.Toplevel):
    """真正的无系统标题栏圆角卡片窗口（单层窗口 + 透明圆角/柔和投影 + 可拖动）。

    - 使用 overrideredirect 去掉系统标题栏/边框，避免出现「外层系统窗口 + 内层圆角卡片」
      的双重窗口、双重关闭按钮和窗口内部透出桌面背景的问题；
    - 内容放进 self.body；窗口只比卡片多一圈很窄的透明投影边距（margin）；
    - 标题栏、拖动（enable_drag）、关闭按钮由调用方在 body 内绘制，只保留一套。
    """

    def __init__(self, parent, title: str, width: int, height: int, *,
                 bg=None, border=None, radius=16, margin=6):
        if bg is None:
            bg = C["panel"]
        if border is None:
            border = C["border"]
        super().__init__(parent)
        register_toplevel(self)
        self.withdraw()
        self._owner = parent
        try:
            self.title(title)
        except Exception:  # noqa: BLE001
            pass
        # 先设为无边框窗口（无系统标题栏/最小化最大化/系统关闭按钮），内容区完全由圆角卡片构成
        try:
            self.overrideredirect(True)
        except Exception:  # noqa: BLE001
            pass
        try:
            if parent is not None:
                self.transient(parent)
        except Exception:  # noqa: BLE001
            pass
        self.configure(bg=_TRANSPARENT_KEY)
        try:
            self.attributes("-transparentcolor", _TRANSPARENT_KEY)
        except Exception:  # noqa: BLE001
            pass
        self._card_w = int(width)
        self._card_h = int(height)
        self._margin = int(margin)
        self._radius = float(radius)
        self._bg = bg
        self._border = border
        self._drag = None
        outer_w = self._card_w + self._margin * 2
        outer_h = self._card_h + self._margin * 2
        self._outer_w, self._outer_h = outer_w, outer_h
        self.canvas = tk.Canvas(self, width=outer_w, height=outer_h, bg=_TRANSPARENT_KEY,
                                highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self._inset = _corner_inset(self._radius)
        self.body = tk.Frame(self.canvas, bg=bg)
        self.canvas.create_window(self._margin + self._inset, self._margin + self._inset,
                                  anchor="nw", window=self.body,
                                  width=self._card_w - self._inset * 2,
                                  height=self._card_h - self._inset * 2)
        self._draw_chrome()
        try:
            self.geometry(f"{outer_w}x{outer_h}")
        except Exception:  # noqa: BLE001
            pass

    def _draw_chrome(self):
        c = self.canvas
        c.delete("chrome")
        m, w, h, r = self._margin, self._card_w, self._card_h, self._radius
        # 紧凑投影：只占 2~4 像素，窗口四周几乎看不到透明带（圆角外只露出窄窄的投影/圆角），
        # 不再出现「窗口里透出背后界面内容」的大片透明区域
        for grow, dy, col in ((2, 3, C["tint_border"]), (1, 2, C["border"])):
            round_rect(c, m - grow, m - grow + dy, m + w + grow, m + h + grow + dy,
                       r + grow, fill=col, outline=col, tags="chrome")
        round_rect(c, m, m, m + w, m + h, r, fill=self._bg,
                   outline=self._border or self._bg, width=1, tags="chrome")
        c.tag_raise("chrome")

    def enable_drag(self, widget):
        def press(e):
            self._drag = (e.x_root - self.winfo_x(), e.y_root - self.winfo_y())

        def move(e):
            if self._drag is not None:
                x = e.x_root - self._drag[0]
                y = e.y_root - self._drag[1]
                self.geometry(f"+{x}+{y}")

        def release(_e):
            self._drag = None

        widget.bind("<Button-1>", press, add="+")
        widget.bind("<B1-Motion>", move, add="+")
        widget.bind("<ButtonRelease-1>", release, add="+")

    def enable_close_shortcut(self, func):
        """绑定 Alt+F4（无系统标题栏后由调用方提供关闭回调）。"""
        try:
            self.bind("<Alt-F4>", lambda _e: func())
        except Exception:  # noqa: BLE001
            pass

    def _bring_above(self):
        """把卡片窗口抬到父窗口之上：父窗口置顶时保持置顶，否则短暂置顶后恢复。"""
        try:
            owner_top = False
            if self._owner is not None:
                owner_top = str(self._owner.attributes("-topmost")).lower() in ("1", "true")
        except Exception:  # noqa: BLE001
            owner_top = False
        try:
            self.lift()
            if owner_top:
                self.attributes("-topmost", True)
            else:
                self.attributes("-topmost", True)
                self.after(140, self._drop_topmost)
        except Exception:  # noqa: BLE001
            pass

    def _drop_topmost(self):
        try:
            if self.winfo_exists():
                self.attributes("-topmost", False)
        except Exception:  # noqa: BLE001
            pass

    def show_centered(self, parent=None):
        """居中显示为父窗口之上的圆角卡片窗口。

        注意：这里不调用 grab_set()。Tk 的本地抓取会让主窗口系统标题栏的最小化/最大化/关闭按钮
        以及双击标题栏（Windows 通过非客户区消息处理）全部失效，表现为「系统按钮点不动」。
        圆角窗口本身是父窗口的 transient（始终位于父窗口之上），打开期间主窗口标题栏仍可正常操作。
        """
        if parent is None:
            parent = self._owner
        try:
            self.update_idletasks()
        except Exception:  # noqa: BLE001
            pass
        center_window(self, self._outer_w, self._outer_h, parent)
        show_window(self)
        # 无边框窗口映射后再次确认 overrideredirect，避免个别 Tk 版本 deiconify 后恢复系统边框
        try:
            self.overrideredirect(True)
        except Exception:  # noqa: BLE001
            pass
        self._bring_above()
        fade_in_window(self, motion_delay("base"))
        try:
            self.focus_force()
        except Exception:  # noqa: BLE001
            pass

    def show_at(self, x: int, y: int):
        """把卡片左上角放到屏幕坐标 (x, y)（自动夹在屏幕范围内）。"""
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        m = self._margin
        cx = max(4, min(int(x), sw - self._card_w - 8))
        cy = max(4, min(int(y), sh - self._card_h - 8))
        try:
            self.geometry(f"{self._outer_w}x{self._outer_h}+{cx - m}+{cy - m}")
        except Exception:  # noqa: BLE001
            pass
        show_window(self)
        self._bring_above()
        fade_in_window(self, motion_delay("fast"))


def round_rect(cnv: tk.Canvas, x1: float, y1: float, x2: float, y2: float, r: float, **kw):
    """在 Canvas 上画圆角矩形（平滑多边形实现）。"""
    r = max(0.0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [
        x1 + r, y1, x1 + r, y1, x2 - r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y1 + r, x2, y2 - r, x2, y2 - r, x2, y2, x2 - r, y2, x2 - r, y2,
        x1 + r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y2 - r, x1, y1 + r,
        x1, y1 + r, x1, y1,
    ]
    return cnv.create_polygon(pts, smooth=True, splinesteps=24, **kw)


def draw_brand_logo(cnv: tk.Canvas, x: float, y: float, size: float):
    """在 Canvas 上绘制程序 Logo：管理端同款墨绿圆角方块 + 居中白色「AI」。

    用于侧栏/标题区品牌、欢迎页、对话头像以及帮助、关于窗口的标题区。
    """
    s = float(size)
    round_rect(cnv, x, y, x + s - 1, y + s - 1, s * 0.26, fill=C["green"], outline=C["green"])
    cnv.create_text(x + s / 2, y + s / 2 + 1, text="AI", fill="#ffffff",
                    font=(FAM, max(7, int(round(s * 0.39))), "bold"))


# 统一线性图标：保留旧按钮 _text 中的 emoji 字符串作兼容锚点，绘制时替换为与 Web 1.75px 线宽一致的矢量图标。
_GLYPH_ICONS = {
    "🎨": "palette", "🛡": "shield", "⚙": "gear", "📝": "note", "🧰": "tools", "⏻": "power",
    "🧹": "clear", "📎": "attach", "📄": "file", "📘": "file", "📕": "file", "📗": "file",
    "📙": "file", "🖼": "image", "📁": "folder", "🔌": "plug", "📈": "chart", "💾": "disk",
    "📶": "wifi", "🖨": "printer", "🐞": "bug", "🩺": "health", "📋": "list", "🔍": "search",
    "✏": "edit", "🗑": "trash", "💻": "terminal",
}


def _split_glyph_icon(text: str):
    s = str(text or "")
    for ch, kind in _GLYPH_ICONS.items():
        if s.startswith(ch):
            rest = s[len(ch):].lstrip()
            return ch, rest, kind
    return "", s, ""


def draw_line_icon(cnv: tk.Canvas, kind: str, cx: float, cy: float, color: str, size: float = 12.0,
                   width: float = 1.6) -> None:
    """在 Canvas 上绘制统一线性图标（圆头圆角，默认 1.6~1.75px 线宽）。"""
    if not kind:
        return
    r = float(size) / 2.0
    ln = lambda *pts: cnv.create_line(*pts, fill=color, width=width, capstyle="round", joinstyle="round")
    rect = lambda l, t, rr, b, rad=2.0: round_rect(cnv, l, t, rr, b, rad, fill="", outline=color, width=width)
    if kind == "palette":
        cnv.create_oval(cx - r, cy - r, cx + r, cy + r, outline=color, width=width)
        for dx, dy in ((-0.36, -0.10), (0.0, -0.42), (0.38, 0.02)):
            cnv.create_oval(cx + dx * size - 1.1, cy + dy * size - 1.1, cx + dx * size + 1.1,
                            cy + dy * size + 1.1, fill=color, outline=color)
        ln(cx + 0.12 * size, cy + 0.02 * size, cx + 0.12 * size, cy + 0.34 * size)
    elif kind == "shield":
        cnv.create_polygon(cx, cy - r, cx + r * 0.82, cy - r * 0.55, cx + r * 0.74, cy + r * 0.16,
                           cx, cy + r, cx - r * 0.74, cy + r * 0.16, cx - r * 0.82, cy - r * 0.55,
                           fill="", outline=color, width=width, joinstyle="round")
        ln(cx - r * 0.32, cy + 0.02 * size, cx - r * 0.06, cy + r * 0.28, cx + r * 0.38, cy - r * 0.24)
    elif kind == "gear":
        for yy, kx in ((-0.44, -0.18), (0.0, 0.26), (0.44, -0.05)):
            ln(cx - r, cy + yy * size, cx + r, cy + yy * size)
            kn = cx + kx * size
            cnv.create_oval(kn - 1.9, cy + yy * size - 1.9, kn + 1.9, cy + yy * size + 1.9,
                            fill=C.get("panel", "#ffffff"), outline=color, width=width)
    elif kind in ("note", "file", "list"):
        rect(cx - r * 0.72, cy - r, cx + r * 0.72, cy + r, 2.0)
        for yy, x2 in ((-0.30, 0.32), (0.02, 0.32), (0.34, 0.14)):
            ln(cx - r * 0.34, cy + yy * size, cx + x2 * size, cy + yy * size)
    elif kind == "tools":
        rect(cx - r, cy - r * 0.42, cx + r, cy + r * 0.84, 2.0)
        ln(cx - r * 0.42, cy - r * 0.42, cx - r * 0.42, cy - r * 0.78, cx + r * 0.42, cy - r * 0.78,
           cx + r * 0.42, cy - r * 0.42)
        ln(cx, cy + 0.06 * size, cx, cy + 0.36 * size)
    elif kind == "power":
        cnv.create_arc(cx - r, cy - r, cx + r, cy + r, start=120, extent=300, style="arc", outline=color, width=width)
        ln(cx, cy - r, cx, cy - r * 0.08)
    elif kind == "clear":
        for yy, x2 in ((-0.46, 0.22), (-0.12, 0.08), (0.22, 0.0)):
            ln(cx - r, cy + yy * size, cx + r * 0.6, cy + yy * size)
        ln(cx + r * 0.28, cy + 0.28 * size, cx + r, cy + r)
        ln(cx + r, cy + 0.28 * size, cx + r * 0.28, cy + r)
    elif kind == "attach":
        cnv.create_arc(cx - r * 0.66, cy - r, cx + r * 0.42, cy + r * 0.5, start=35, extent=250,
                       style="arc", outline=color, width=width)
        ln(cx - r * 0.24, cy - r * 0.42, cx - r * 0.24, cy + r * 0.22)
        ln(cx - r * 0.24, cy - r * 0.42, cx + r * 0.14, cy - r * 0.42)
    elif kind == "image":
        rect(cx - r, cy - r * 0.8, cx + r, cy + r * 0.8, 2.0)
        cnv.create_oval(cx - r * 0.58, cy - r * 0.48, cx - r * 0.24, cy - r * 0.14, outline=color, width=width)
        ln(cx - r * 0.7, cy + r * 0.46, cx - r * 0.1, cy - r * 0.08, cx + r * 0.22, cy + r * 0.22,
           cx + r * 0.48, cy + r * 0.02, cx + r * 0.82, cy + r * 0.42)
    elif kind == "folder":
        cnv.create_polygon(cx - r, cy + r * 0.78, cx - r, cy - r * 0.52, cx - r * 0.24, cy - r * 0.52,
                           cx + r * 0.02, cy - r * 0.26, cx + r, cy - r * 0.26, cx + r, cy + r * 0.78,
                           fill="", outline=color, width=width, joinstyle="round")
    elif kind == "plug":
        ln(cx - r * 0.32, cy - r, cx - r * 0.32, cy - r * 0.36)
        ln(cx + r * 0.32, cy - r, cx + r * 0.32, cy - r * 0.36)
        rect(cx - r * 0.64, cy - r * 0.36, cx + r * 0.64, cy + r * 0.28, 2.0)
        ln(cx, cy + r * 0.28, cx, cy + r)
    elif kind == "chart":
        ln(cx - r, cy + r * 0.78, cx - r, cy - r * 0.78)
        ln(cx - r, cy + r * 0.78, cx + r, cy + r * 0.78)
        ln(cx - r * 0.62, cy + r * 0.34, cx - r * 0.12, cy - r * 0.18, cx + r * 0.26, cy + r * 0.12,
           cx + r * 0.86, cy - r * 0.62)
    elif kind == "disk":
        rect(cx - r, cy - r * 0.24, cx + r, cy + r * 0.82, 2.0)
        ln(cx + r * 0.42, cy + r * 0.34, cx + r * 0.42, cy + r * 0.52)
        ln(cx - r, cy - r * 0.24, cx - r * 0.44, cy - r * 0.78, cx + r, cy - r * 0.78, cx + r, cy - r * 0.24)
    elif kind == "wifi":
        for rr, start, ext in ((r, 220, 100), (r * 0.64, 220, 100), (r * 0.3, 220, 100)):
            cnv.create_arc(cx - rr, cy + r * 0.15 - rr, cx + rr, cy + r * 0.15 + rr, start=start, extent=ext,
                           style="arc", outline=color, width=width)
        cnv.create_oval(cx - 1.4, cy + r * 0.42, cx + 1.4, cy + r * 0.42 + 2.8, fill=color, outline=color)
    elif kind == "printer":
        rect(cx - r * 0.68, cy - r, cx + r * 0.68, cy - r * 0.34, 1.8)
        rect(cx - r, cy - r * 0.28, cx + r, cy + r * 0.48, 2.0)
        rect(cx - r * 0.62, cy + r * 0.16, cx + r * 0.62, cy + r, 1.8)
    elif kind == "bug":
        cnv.create_oval(cx - r * 0.58, cy - r * 0.42, cx + r * 0.58, cy + r, outline=color, width=width)
        for yy in (-0.24, 0.16, 0.56):
            ln(cx - r * 0.9, cy + yy * size, cx - r * 0.5, cy + yy * size)
            ln(cx + r * 0.5, cy + yy * size, cx + r * 0.9, cy + yy * size)
        ln(cx, cy - r * 0.42, cx, cy + r)
    elif kind == "health":
        cnv.create_oval(cx - r, cy - r, cx + r, cy + r, outline=color, width=width)
        ln(cx - r * 0.46, cy, cx + r * 0.46, cy)
        ln(cx, cy - r * 0.46, cx, cy + r * 0.46)
    elif kind == "search":
        cnv.create_oval(cx - r, cy - r, cx + r * 0.38, cy + r * 0.38, outline=color, width=width)
        ln(cx + r * 0.22, cy + r * 0.22, cx + r, cy + r)
    elif kind == "edit":
        ln(cx - r * 0.74, cy + r * 0.74, cx + r * 0.5, cy - r * 0.5)
        ln(cx - r * 0.74, cy + r * 0.74, cx - r * 0.36, cy + r * 0.66)
        ln(cx + r * 0.34, cy - r * 0.7, cx + r * 0.72, cy - r * 0.32)
    elif kind == "trash":
        ln(cx - r * 0.72, cy - r * 0.56, cx + r * 0.72, cy - r * 0.56)
        ln(cx - r * 0.28, cy - r * 0.56, cx - r * 0.28, cy - r * 0.86, cx + r * 0.28, cy - r * 0.86,
           cx + r * 0.28, cy - r * 0.56)
        ln(cx - r * 0.5, cy - r * 0.56, cx - r * 0.36, cy + r * 0.82, cx + r * 0.36, cy + r * 0.82,
           cx + r * 0.5, cy - r * 0.56)
    elif kind == "terminal":
        rect(cx - r, cy - r * 0.78, cx + r, cy + r * 0.78, 2.2)
        ln(cx - r * 0.56, cy - r * 0.22, cx - r * 0.1, cy + r * 0.1, cx - r * 0.56, cy + r * 0.42)
    else:
        ln(cx - r * 0.6, cy, cx + r * 0.6, cy)
        ln(cx, cy - r * 0.6, cx, cy + r * 0.6)


class PillButton(tk.Canvas):
    """圆角扁平按钮（支持主按钮/次按钮/幽灵按钮、悬停、禁用）。"""

    def __init__(self, parent, text="", command=None, *, bg=None, fg=None,
                 hover_bg=None, border="", hover_border=None, font=None, padx=14, pady=6,
                 radius=None, disabled=False, cursor="hand2", width=None, height=None,
                 disabled_bg=None, disabled_fg=None, chevron=False):
        if bg is None:
            bg = C.get("ui_brand_primary", C["dark"])
        if fg is None:
            fg = C.get("ui_text_on_primary", C.get("on_dark", "#ffffff"))
        if disabled_bg is None:
            disabled_bg = C.get("ui_disabled_bg", C["border"])
        if disabled_fg is None:
            disabled_fg = C.get("ui_disabled_text", C["faint"])
        super().__init__(parent, bg=widget_bg(parent), highlightthickness=0, bd=0, takefocus=1)
        self._command = command
        self._chevron = bool(chevron)
        self._bg = bg
        self._fg = fg
        self._hover_bg = hover_bg if hover_bg is not None else bg
        self._border = border
        self._hover_border = hover_border if hover_border is not None else border
        self._font_spec = font or F(10, "bold")
        self._tf = tkfont.Font(root=self, font=self._font_spec)
        self._text = str(text)
        self._padx = padx
        self._pady = pady
        self._radius = radius
        self._disabled = bool(disabled)
        self._cursor = cursor
        self._fixed_w = width
        self._fixed_h = height
        self._disabled_bg = disabled_bg
        self._disabled_fg = disabled_fg
        self._hover = False
        self._focused = False
        self._measured_size = None
        self._draw()
        self.bind("<Button-1>", self._on_click)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        self.bind("<Return>", self._on_click)
        self.bind("<space>", self._on_click)

    # ---- 尺寸与绘制
    def _size(self):
        if self._measured_size is None:
            w = self._fixed_w if self._fixed_w is not None else self._tf.measure(self._text) + self._padx * 2
            h = self._fixed_h if self._fixed_h is not None else self._tf.metrics("linespace") + self._pady * 2
            if self._chevron and self._fixed_w is None:
                w += 13
            self._measured_size = (int(w), int(h))
        return self._measured_size

    def _draw(self):
        w, h = self._size()
        self.configure(width=w, height=h, cursor="arrow" if self._disabled else self._cursor)
        self.delete("all")
        r = self._radius if self._radius is not None else h / 2
        if self._disabled:
            fill, outline, fg = self._disabled_bg, "", self._disabled_fg
        else:
            fill = self._hover_bg if self._hover else self._bg
            outline = (self._hover_border if self._hover else self._border) or ""
            fg = self._fg
        if fill:
            round_rect(self, 1, 1, w - 1, h - 1, r, fill=fill, outline=outline or fill,
                       width=1 if outline else 0)
        draw_text = self._text
        icon_kind = ""
        if not self._chevron:
            _ch, _label, icon_kind = _split_glyph_icon(self._text)
            if icon_kind:
                draw_text = _label
        if self._chevron:
            self.create_text(w / 2 - 5, h / 2, text=self._text, fill=fg, font=self._font_spec)
            cx, cy = w - 13, h / 2 + 0.5
            self.create_line(cx - 3.2, cy - 2, cx, cy + 1.6, cx + 3.2, cy - 2,
                             fill=fg, width=1.5, capstyle="round", joinstyle="round")
        elif icon_kind:
            tw = self._tf.measure(draw_text) if draw_text else 0
            total = 14.0 + ((6.0 + tw) if draw_text else 0.0)
            x0 = (w - total) / 2.0
            draw_line_icon(self, icon_kind, x0 + 7.0, h / 2.0, fg, 12.0, 1.6)
            if draw_text:
                self.create_text(x0 + 20.0, h / 2, text=draw_text, anchor="w", fill=fg, font=self._font_spec)
        else:
            self.create_text(w / 2, h / 2, text=self._text, fill=fg, font=self._font_spec)
        if self._focused and not self._disabled:
            focus_col = C.get("ui_focus", C["dark"])
            round_rect(self, 2, 2, w - 2, h - 2, max(2, r - 1), fill="", outline=focus_col, width=2)
            try:
                outer = C.get("ui_focus_ring", "")
                if outer and outer.startswith("#"):
                    round_rect(self, 1, 1, w - 1, h - 1, r, fill="", outline=outer, width=1)
            except Exception:  # noqa: BLE001
                pass

    def _set_focus(self, value):
        self._focused = value
        self._draw()

    # ---- 事件
    def _on_click(self, _e=None):
        if not self._disabled and self._command:
            self._command()

    def _on_enter(self, _e=None):
        if self._disabled:
            return
        self._hover = True
        self._draw()

    def _on_leave(self, _e=None):
        if self._hover:
            self._hover = False
            self._draw()

    def _on_release(self, _e=None):
        pass

    # ---- 对外
    def set_text(self, text):
        text = str(text)
        if text != self._text:
            self._text = text
            self._measured_size = None
            self._draw()

    def set_disabled(self, flag: bool):
        flag = bool(flag)
        if flag != self._disabled:
            self._disabled = flag
            self._draw()

    def set_font(self, font_spec):
        if font_spec == self._font_spec:
            return
        self._font_spec = font_spec
        self._tf = tkfont.Font(root=self, font=font_spec)
        self._measured_size = None
        self._draw()

    def set_style(self, *, bg=None, fg=None, hover_bg=None, border=None, hover_border=None):
        if bg is not None:
            self._bg = bg
        if fg is not None:
            self._fg = fg
        if hover_bg is not None:
            self._hover_bg = hover_bg
        if border is not None:
            self._border = border
            self._hover_border = hover_border if hover_border is not None else border
        if hover_border is not None:
            self._hover_border = hover_border
        self._draw()


class RoundedSelect(tk.Canvas):
    """圆角下拉选择框：外观与整体墨绿圆角风格统一，点击弹出圆角卡片列表。

    兼容 ttk.Combobox 的常用方法（current / get / set_values），供分组筛选等场景使用。
    """

    def __init__(self, parent, values=None, command=None, *, bg=None, border=None,
                 fg=None, font=None, radius=12, height=34, width=120, placeholder="请选择"):
        if bg is None:
            bg = C["panel"]
        if border is None:
            border = C["border"]
        if fg is None:
            fg = C["text"]
        super().__init__(parent, bg=widget_bg(parent), highlightthickness=0, bd=0, takefocus=1,
                         height=int(height), width=int(width), cursor="hand2")
        self._values = [str(v) for v in (values or [])]
        self._index = 0 if self._values else -1
        self._command = command
        self._bg = bg
        self._border = border
        self._fg = fg
        self._font_spec = font or F(8.8)
        self._tf = tkfont.Font(root=self, font=self._font_spec)
        self._radius = float(radius)
        self._placeholder = str(placeholder or "")
        self._hover = False
        self._focused = False
        self._popup = None
        self._popup_bind = None
        self._popup_bind_widget = None
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Button-1>", lambda _e: self._toggle())
        self.bind("<Return>", lambda _e: self._toggle())
        self.bind("<space>", lambda _e: self._toggle())
        self.bind("<Escape>", lambda _e: self._close_popup())
        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))

    # ---- 兼容接口
    def set_values(self, values, index=None):
        self._values = [str(v) for v in (values or [])]
        if index is None:
            index = self._index
        try:
            index = int(index)
        except Exception:  # noqa: BLE001
            index = 0
        if not self._values:
            self._index = -1
        else:
            self._index = max(0, min(len(self._values) - 1, index))
        self._draw()

    def configure(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            kw = {**cnf, **kw}
            cnf = None
        values = kw.pop("values", None)
        kw.pop("state", None)
        if values is not None:
            self.set_values(values)
        return super().configure(cnf, **kw) if cnf is not None or kw else None

    config = configure

    def current(self, index=None):
        if index is None:
            return self._index
        try:
            idx = int(index)
        except Exception:  # noqa: BLE001
            return self._index
        if 0 <= idx < len(self._values):
            self._index = idx
            self._draw()
        return self._index

    def get(self):
        if 0 <= self._index < len(self._values):
            return self._values[self._index]
        return ""

    # ---- 外观
    def _display_text(self, width):
        text = self.get() or self._placeholder
        avail = max(20, int(width) - 38)
        if self._tf.measure(text) <= avail:
            return text
        out = text
        while len(out) > 1 and self._tf.measure(out + "…") > avail:
            out = out[:-1]
        return out + "…"

    def _draw(self):
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 2:
            try:
                w = int(self.cget("width"))
            except Exception:  # noqa: BLE001
                w = 120
        if h <= 2:
            try:
                h = int(self.cget("height"))
            except Exception:  # noqa: BLE001
                h = 34
        self.delete("all")
        active = self._hover or self._focused or self._popup is not None
        focus = self._focused or self._popup is not None
        focus_col = C.get("ui_focus", C["dark"])
        border = focus_col if focus else (C.get("ui_border_strong", C["border_strong"]) if self._hover else self._border)
        fill = self._bg if not active else C.get("ui_surface_1", C["panel"])
        round_rect(self, 1, 1, w - 1, h - 1, self._radius, fill=fill, outline=border, width=2 if focus else 1)
        self.create_text(12, h / 2, text=self._display_text(w), anchor="w", fill=self._fg, font=self._font_spec)
        cx, cy = w - 15, h / 2 + 0.5
        self.create_line(cx - 3.4, cy - 2, cx, cy + 1.7, cx + 3.4, cy - 2,
                         fill=C.get("ui_text_muted", C["muted"]) if not focus else focus_col, width=1.6,
                         capstyle="round", joinstyle="round")

    def _set_hover(self, value):
        if self._hover != value:
            self._hover = value
            self._draw()

    def _set_focus(self, value):
        if self._focused != value:
            self._focused = value
            self._draw()

    # ---- 弹出列表
    def _toggle(self):
        if self._popup is not None:
            self._close_popup()
            return
        self._open_popup()

    def _open_popup(self):
        if not self._values:
            return
        self._close_popup()
        try:
            self.update_idletasks()
        except Exception:  # noqa: BLE001
            pass
        row_h, pad, gap = 30, 6, 2
        ins = _corner_inset(14)
        card_w = max(int(self.winfo_width()), 180)
        card_h = pad * 2 + 2 * ins + len(self._values) * row_h + max(0, len(self._values) - 1) * gap + 2
        pop = RoundedCardWindow(self, "选择", card_w, card_h, bg=C["panel"], radius=14, margin=6)
        self._popup = pop
        pop.bind("<Escape>", lambda _e: self._close_popup())
        rows = []
        for i, label in enumerate(self._values):
            row = tk.Canvas(pop.body, bg=C["panel"], highlightthickness=0, bd=0, height=row_h, cursor="hand2")
            row.pack(fill="x", padx=pad, pady=(gap if i else 0, 0))
            rows.append(row)

            def draw(_e=None, canvas=row, idx=i):
                cw, ch = canvas.winfo_width(), canvas.winfo_height()
                if cw <= 2 or ch <= 2:
                    return
                canvas.delete("all")
                selected = idx == self._index
                hovered = _e is not None and _e.type == "Enter"
                if selected or hovered:
                    round_rect(canvas, 1, 1, cw - 1, ch - 1, 8,
                               fill=C.get("ui_selected", C["green_bg"]) if selected else C.get("ui_hover", C["hover"]),
                               outline=C.get("ui_border_subtle", C["green_border"]) if selected else C.get("ui_hover", C["hover"]))
                title = self._values[idx]
                avail = cw - (38 if selected else 20)
                while len(title) > 1 and self._tf.measure(title) > avail:
                    title = title[:-1]
                if title != self._values[idx]:
                    title += "…"
                accent = C.get("ui_brand_primary", C["dark"])
                canvas.create_text(11, ch / 2, text=title, anchor="w",
                                   fill=accent if selected else C.get("ui_text_primary", C["text"]),
                                   font=(self._font_spec[0], self._font_spec[1], "bold" if selected else "normal"))
                if selected:
                    cx, cy = cw - 15, ch / 2
                    canvas.create_line(cx - 4, cy, cx - 1, cy + 3, cx + 4.5, cy - 3.2, fill=accent, width=1.8,
                                       capstyle="round", joinstyle="round")

            row.bind("<Configure>", draw)
            row.bind("<Enter>", draw)
            row.bind("<Leave>", draw)
            row.bind("<Button-1>", lambda _e, idx=i: self._select(idx))
            row._draw = draw
        # 初次绘制（窗口尚未映射时尺寸可能为 1，映射后 <Configure> 会重绘）
        try:
            pop.show_at(self.winfo_rootx(), self.winfo_rooty() + self.winfo_height() + 4)
        except Exception:  # noqa: BLE001
            pass
        pop.update_idletasks()
        for row in rows:
            try:
                row._draw()
            except Exception:  # noqa: BLE001
                pass
        try:
            pop._bring_above()
        except Exception:  # noqa: BLE001
            pass
        root = self.winfo_toplevel()
        outside = root.bind("<Button-1>", self._on_root_click, add="+")
        self._popup_bind = outside
        self._popup_bind_widget = root
        self._draw()

    def _on_root_click(self, event):
        if self._popup is None:
            return
        try:
            if event.widget is self:
                return
            px, py = self._popup.winfo_rootx(), self._popup.winfo_rooty()
            pw, ph = self._popup.winfo_width(), self._popup.winfo_height()
            if px <= event.x_root < px + pw and py <= event.y_root < py + ph:
                return
        except Exception:  # noqa: BLE001
            pass
        self._close_popup()

    def _select(self, index):
        self._close_popup()
        if 0 <= index < len(self._values) and index != self._index:
            self._index = index
            self._draw()
            if self._command:
                try:
                    self._command()
                except TypeError:
                    self._command(None)
        else:
            self._draw()

    def _close_popup(self):
        win = getattr(self, "_popup", None)
        self._popup = None
        bind = getattr(self, "_popup_bind", None)
        widget = getattr(self, "_popup_bind_widget", None)
        self._popup_bind = None
        self._popup_bind_widget = None
        if bind and widget is not None:
            try:
                widget.unbind("<Button-1>", bind)
            except Exception:  # noqa: BLE001
                pass
        if win is not None:
            try:
                win.destroy()
            except Exception:  # noqa: BLE001
                pass
        self._draw()


class TagChip(tk.Canvas):
    """圆角状态标签（如「管理员 / 标准用户」），与管理端卡片上的圆角徽标一致。"""

    def __init__(self, parent, text="", *, bg=None, fg=None, border="",
                 font=None, radius=10, padx=9, pady=2, dot=False):
        if bg is None:
            bg = C.get("ui_success_bg", C["green_bg"])
        if fg is None:
            fg = C.get("ui_success_text", C["green_text"])
        super().__init__(parent, bg=widget_bg(parent), highlightthickness=0, bd=0, takefocus=0)
        self._bg = bg
        self._fg = fg
        self._border = border or ""
        self._font_spec = font or F(8.5, "bold")
        self._radius = float(radius)
        self._padx = int(padx)
        self._pady = int(pady)
        # v3.0.58 修订：状态徽标不再绘制文字前置圆点（颜色 + 文字双编码保留）
        self._dot = False
        self._text = str(text)
        self._draw()

    def _draw(self):
        tf = tkfont.Font(root=self, font=self._font_spec)
        w = max(8, tf.measure(self._text) + self._padx * 2)
        h = max(8, tf.metrics("linespace") + self._pady * 2)
        self.configure(width=w, height=h)
        self.delete("all")
        round_rect(self, 1, 1, w - 1, h - 1, self._radius, fill=self._bg,
                   outline=self._border or self._bg, width=1 if self._border else 0)
        self.create_text(w / 2, h / 2 + 1, text=self._text, fill=self._fg, font=self._font_spec)

    def set_state(self, text=None, *, bg=None, fg=None, border=None):
        if text is not None:
            self._text = str(text)
        if bg is not None:
            self._bg = bg
        if fg is not None:
            self._fg = fg
        if border is not None:
            self._border = border
        self._draw()


def link_label(parent, text, command, *, fg=None, bg=None, font=None, cursor="hand2"):
    """可点击的文字链接（悬停变深）。"""
    if fg is None:
        fg = C["blue_text"]
    lbl = tk.Label(parent, text=text, fg=fg, bg=bg or widget_bg(parent), font=font or F(9),
                   cursor=cursor, padx=2, pady=1)
    lbl.bind("<Button-1>", lambda _e: command())
    return lbl


def fade_in_window(win: tk.Misc, ms: int | None = None) -> None:
    """弹层 / 提示出现时 150~200ms 缓动淡入；系统开启“减弱动态效果”时立即完全显示。"""
    if win is None:
        return
    try:
        if _dt.prefers_reduced_motion():
            try:
                win.attributes("-alpha", 1.0)
            except Exception:  # noqa: BLE001
                pass
            return
        duration = int(ms if ms is not None else motion_ms("base"))
        steps = max(1, int(round(duration / 16.0)))
        try:
            win.attributes("-alpha", 0.01)
        except Exception:  # noqa: BLE001
            return
        state = {"i": 0}

        def _tick():
            try:
                if not win.winfo_exists():
                    return
            except Exception:  # noqa: BLE001
                return
            state["i"] += 1
            i = state["i"]
            alpha = min(1.0, 0.01 + 0.99 * (float(i) / steps))
            try:
                win.attributes("-alpha", alpha)
            except Exception:  # noqa: BLE001
                return
            if i < steps:
                try:
                    win.after(16, _tick)
                except Exception:  # noqa: BLE001
                    pass
            else:
                try:
                    win.attributes("-alpha", 1.0)
                except Exception:  # noqa: BLE001
                    pass

        try:
            win.after(16, _tick)
        except Exception:  # noqa: BLE001
            pass
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- 滚动区域
_scroll_areas: list[tk.Canvas] = []


class ThinScrollBar(tk.Canvas):
    """统一细条圆角滚动条（浅色列表 / 弹窗通用，颜色读取 ui_* 语义 token）。"""

    def __init__(self, parent, command, *, bg: str | None = None, width: int = 10, **kw):
        if bg is None:
            bg = C.get("ui_surface_1", C["panel"])
        super().__init__(parent, width=width, bg=bg, highlightthickness=0, bd=0, **kw)
        self.command = command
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
        top, bottom = 3.0, max(11.0, h - 4.0)
        track_h = max(8.0, bottom - top)
        span = max(0.0, min(1.0, self._last - self._first))
        ratio = 1.0 if span >= 0.9999 else max(0.04, min(1.0, span))
        th = max(28.0, min(track_h, track_h * ratio))
        denom = max(1e-6, 1.0 - span)
        y = top + (0.0 if span >= 0.9999 else max(0.0, min(1.0, self._first / denom)) * (track_h - th))
        return top, bottom, y, y + th

    def _redraw(self):
        try:
            self.delete("all")
        except Exception:  # noqa: BLE001
            return
        w = max(4, int(self.winfo_width() or 10))
        if self._last - self._first >= 0.9999:
            self._thumb_box = (0.0, 0.0)
            return
        top, bottom, y1, y2 = self._thumb_geometry()
        tw = 6.0
        x1 = max(1.0, w - tw - 2.0)
        x2 = x1 + tw
        active = self._hover or self._drag is not None
        if active:
            track = C.get("ui_border_default", C["border"])
            round_rect(self, x1, top, x2, bottom, tw / 2.0, fill=track, outline=track)
        col = C.get("ui_focus", C["dark"]) if active else C.get("ui_border_strong", C["border_strong"])
        round_rect(self, x1, y1, x2, y2, tw / 2.0, fill=col, outline=col)
        self._thumb_box = (y1, y2)

    def _call(self, *args):
        try:
            self.command(*args)
        except Exception:  # noqa: BLE001
            pass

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
        self._redraw()
        return "break"

    def _on_drag(self, event):
        if self._drag is None:
            return "break"
        top, bottom, _y1, _y2 = self._thumb_geometry()
        span = max(1e-6, self._last - self._first)
        th = max(28.0, (bottom - top) * span)
        track = max(1.0, (bottom - top) - th)
        start_y, start_first = self._drag
        frac = start_first + (event.y - start_y) / track * (1.0 - span)
        self._call("moveto", max(0.0, min(1.0 - span, frac)))
        self._redraw()
        return "break"

    def _on_release(self, _event=None):
        if self._drag is not None:
            self._drag = None
            self._redraw()
        return "break"

    def _on_wheel(self, event):
        if not getattr(event, "delta", 0):
            return "break"
        steps = int(-event.delta / 120) or (-1 if event.delta > 0 else 1)
        self._call("scroll", steps * 3, "units")
        return "break"


class ScrollFrame(tk.Frame):
    """Canvas + 内部 Frame 的可滚动容器（内容用 self.body 作为父容器）。"""

    def __init__(self, parent, bg=None, *, autohide=True, follow_bottom=False, **kw):
        if bg is None:
            bg = C.get("ui_surface_1", C["panel"])
        super().__init__(parent, bg=bg, **kw)
        self._bg = bg
        # v3.0.52：follow_bottom 用于对话消息流（默认关闭以保持设备列表 / 体检列表等原有行为）；
        # follow 表示自动跟随到底部，用户上滚 / 拖动滚动条后暂停自动回底，避免输出中反复被拉回造成跳动。
        self.follow_bottom = bool(follow_bottom)
        self.follow = True
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.vbar = ThinScrollBar(self, command=self._on_vbar, bg=bg, width=10, height=40)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        # v3.0.58 设计规范增补：滚动条固定保留 10px 稳定槽位（与 Web scrollbar-gutter: stable 一致），
        # 不再随内容多少 grid/grid_remove——否则出现/隐藏滚动条会改变画布宽度，触发换行高度变化与自动隐藏相互拉扯的布局死循环。
        # 内容不足一屏时 ThinScrollBar 自身不绘制滑块，视觉上仍是自动隐藏。
        self.vbar.grid(row=0, column=1, sticky="ns")
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, minsize=10, weight=0)
        self.body = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._on_body)
        self.canvas.bind("<Configure>", self._on_canvas)
        self._autohide = autohide
        self.locked = False  # 锁定后滚轮不滚动（如对话首页欢迎页始终固定在顶部）
        self.canvas._scroll_owner = self
        _scroll_areas.append(self.canvas)

    def _at_bottom(self) -> bool:
        try:
            bounds = self.canvas.bbox("all")
            height = self.canvas.winfo_height()
            if not bounds or height < 2 or (bounds[3] - bounds[1]) <= height + 1:
                return True
            first, last = self.canvas.yview()
            return float(last) >= 0.999
        except Exception:  # noqa: BLE001
            return True

    def _on_vbar(self, *args):
        try:
            self.canvas.yview(*args)
            self.follow = self._at_bottom()
        except Exception:  # noqa: BLE001
            pass

    def _on_body(self, _e=None):
        try:
            old_top = self.canvas.canvasy(0)
            bounds = self.canvas.bbox("all")
            self.canvas.configure(scrollregion=bounds)
            if self.follow_bottom and bounds and self.follow:
                # v3.0.52：处于跟随状态时内容一增长就同步贴底，不等待延迟回调，流式输出时页面不再上下跳动。
                self.canvas.yview_moveto(1.0)
            elif self.follow_bottom and bounds:
                # v3.0.52：用户正在上翻查看时，内容增长按像素保持当前阅读位置（Canvas 默认按比例保持会导致内容跳动）。
                total = max(1, bounds[3] - bounds[1])
                offset = max(0.0, min(float(total), old_top - bounds[1]))
                self.canvas.yview_moveto(offset / total)
            # v3.0.58：滚动条槽位常驻（见 __init__），内容不足一屏时由 ThinScrollBar.set 自动隐藏滑块，
            # 不再在这里 grid/grid_remove 切换宽度，避免画布宽度与换行高度相互触发的布局振荡。
        except Exception:  # noqa: BLE001
            pass

    def _on_canvas(self, e):
        try:
            self.canvas.itemconfigure(self._win, width=e.width)
            self._on_body()
        except Exception:  # noqa: BLE001
            pass

    def scroll_to_top(self):
        try:
            self.update_idletasks()
            self.canvas.yview_moveto(0.0)
            self.follow = False
        except Exception:  # noqa: BLE001
            pass

    def scroll_to_bottom(self, force: bool = False):
        try:
            if self.follow_bottom and not force and not self.follow:
                return
            self.update_idletasks()
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
            self.canvas.yview_moveto(1.0)
            self.follow = True
        except Exception:  # noqa: BLE001
            pass

    def clear(self):
        for w in self.body.winfo_children():
            w.destroy()


def bind_mousewheel(root: tk.Misc):
    """全局滚轮：把滚轮事件派发给鼠标所在的 ScrollFrame（只绑定一次/根窗口）。"""

    def on_wheel(e):
        try:
            x, y = root.winfo_pointerxy()
            w = root.winfo_containing(x, y)
        except Exception:  # noqa: BLE001
            return None
        # 文本类控件自己处理滚动时让路（避免与内部滚动冲突）
        orig = w
        while w is not None:
            if isinstance(w, tk.Text):
                try:
                    if w.cget("state") == "normal" and w.yview() != (0.0, 1.0):
                        return None
                except Exception:  # noqa: BLE001
                    pass
            if w in _scroll_areas:
                try:
                    if getattr(w, "_scroll_owner", None) is not None:
                        owner = w._scroll_owner
                        if getattr(owner, "locked", False):
                            return "break"
                    if not e.delta:
                        return "break"
                    # 内容不足一屏（或当前在顶部/底部之外）时不滚动，避免把静止内容推离原位
                    bbox = w.bbox("all")
                    if not bbox or (bbox[3] - bbox[1]) <= max(1, w.winfo_height()) + 1:
                        return "break"
                    delta = int(-e.delta / 120) or (-1 if e.delta > 0 else 1)
                    w.yview_scroll(delta * 3, "units")
                    if getattr(w, "_scroll_owner", None) is not None:
                        w._scroll_owner.follow = w._scroll_owner._at_bottom()
                except Exception:  # noqa: BLE001
                    pass
                return "break"
            w = getattr(w, "master", None)
        return None

    root.bind_all("<MouseWheel>", on_wheel, add="+")


# ---------------------------------------------------------------- 轻提示
def show_toast(root: tk.Misc, msg: str, ms: int = 2800, kind: str = "info"):
    """在窗口底部居中显示一条自动消失的轻提示（v3.0.58 第 13 项：kind=info/success/error 统一语义边框色）。"""
    try:
        prev = getattr(root, "_itexe_toast", None)
        if prev is not None:
            try:
                prev.destroy()
            except Exception:  # noqa: BLE001
                pass
        win = tk.Toplevel(root)
        win.overrideredirect(True)
        try:
            win.attributes("-topmost", True)
        except Exception:  # noqa: BLE001
            pass
        accent = C["dark"]
        if kind == "success":
            accent = C.get("green_text") or C["dark"]
        elif kind == "error":
            accent = C.get("red_text") or C["dark"]
        outer = tk.Frame(win, bg=accent, padx=2, pady=2)
        outer.pack()
        lbl = tk.Label(outer, text=str(msg), bg=C["dark"], fg="#ffffff", font=F(9),
                       padx=18, pady=10, wraplength=600, justify="left")
        lbl.pack()
        win._itexe_toast_kind = kind
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        try:
            root.update_idletasks()
            rx, ry = root.winfo_rootx(), root.winfo_rooty()
            rw, rh = root.winfo_width(), root.winfo_height()
            x = rx + max(0, (rw - w) // 2)
            y = ry + max(10, rh - h - int(getattr(root, "_toast_offset", 28)))
            win.geometry(f"+{x}+{y}")
        except Exception:  # noqa: BLE001
            pass
        root._itexe_toast = win
        fade_in_window(win, motion_delay("fast"))

        def hide():
            try:
                win.destroy()
            except Exception:  # noqa: BLE001
                pass
            if getattr(root, "_itexe_toast", None) is win:
                root._itexe_toast = None

        win.after(int(ms), hide)
        return win
    except Exception:  # noqa: BLE001
        return None


def center_window(win: tk.Misc, w: int, h: int, parent: tk.Misc | None = None):
    """把窗口居中（相对 parent 或屏幕）。

    注意：这里故意不先调用 win.update_idletasks()，避免窗口在主窗口/弹窗设置好尺寸前
    就被映射显示出来（否则启动时会先闪出一个默认大小的小窗口）。
    """
    try:
        if parent is not None:
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            pw, ph = parent.winfo_width(), parent.winfo_height()
            x = px + max(0, (pw - w) // 2)
            y = py + max(0, (ph - h) // 2)
        else:
            sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
            x = (sw - w) // 2
            y = max(0, (sh - h) // 2 - 20)
        win.geometry(f"{w}x{h}+{x}+{y}")
    except Exception:  # noqa: BLE001
        pass


_CLASS_BRUSH = None  # 经 CreateSolidBrush 创建的画刷句柄，需保持存活直到进程结束


def _colorref(hex_color: str) -> int:
    s = str(hex_color or "").lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        s = "f3f4f6"
    r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    return r | (g << 8) | (b << 16)  # COLORREF = 0x00BBGGRR


def _top_hwnd(win: tk.Misc) -> int:
    """取 Tk 顶层窗口的 Win32 HWND（winfo_id() 返回的是内部 TkChild 子窗口）。"""
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetParent.argtypes = [wintypes.HWND]
        user32.GetParent.restype = wintypes.HWND
        inner = int(win.winfo_id() or 0)
        if not inner:
            return 0
        parent = user32.GetParent(wintypes.HWND(inner))
        return int(parent or inner)
    except Exception:  # noqa: BLE001
        return 0


def install_window_class_background(win: tk.Misc, hex_color: str = "") -> bool:
    """根治任务栏恢复时的短暂黑块：给 Tk 窗口类安装与界面底色一致的背景画刷。

    原因：Windows 版 Tk 会为每个控件创建独立的 Win32 子窗口（TkChild / TkTopLevel / Static 等类），
    但这些窗口类注册时背景画刷为 NULL。窗口从任务栏恢复时，系统先把各个子窗口显示出来，Tk 随后才
    逐个重绘；在重绘完成前的区域会露出黑色（表现为左栏、聊天区、按钮等处大面积黑块）。
    这里把窗口类的背景画刷设为浅底色（默认 #f3f4f6）：系统在显示/擦除时立即用浅色填充，Tk 再画上
    真实内容，因此即使重绘需要几十到几百毫秒，也只会看到与界面协调的浅色，而不会出现黑块。
    """
    global _CLASS_BRUSH
    try:
        import ctypes
        from ctypes import wintypes
        if not hasattr(ctypes, "WinDLL"):
            return False
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        gdi32.CreateSolidBrush.argtypes = [wintypes.COLORREF]
        gdi32.CreateSolidBrush.restype = ctypes.c_void_p
        if _CLASS_BRUSH is None:
            brush = gdi32.CreateSolidBrush(_colorref(hex_color or C["bg"]))
            if not brush:
                return False
            _CLASS_BRUSH = brush
        set_cls = getattr(user32, "SetClassLongPtrW", None) or getattr(user32, "SetClassLongW", None)
        if set_cls is None:
            return False
        set_cls.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        set_cls.restype = ctypes.c_void_p
        user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetClassNameW.restype = ctypes.c_int
        user32.EnumChildWindows.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.LPARAM]
        user32.EnumChildWindows.restype = wintypes.BOOL

        top = _top_hwnd(win)
        targets: dict[str, int] = {}
        if top:
            targets["__top__"] = top

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def _collect(hwnd, _lparam):
            buf = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, buf, 64)
            name = buf.value or "?"
            targets.setdefault(name, int(hwnd))
            return True

        if top:
            user32.EnumChildWindows(wintypes.HWND(top), ctypes.cast(_collect, ctypes.c_void_p), 0)
        # 顶层窗口自身的类名（一般为 TkTopLevel）
        top_name = ""
        if top:
            buf = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(wintypes.HWND(top), buf, 64)
            top_name = buf.value or ""
        GCLP_HBRBACKGROUND = -10
        applied = 0
        for name, hwnd in targets.items():
            if name == "__top__":
                if not top_name:
                    continue
                key = top_name
            else:
                key = name
            # 只改 Tk 自绘控件用到的窗口类（TkTopLevel / TkChild / Static 等）
            if not (key.startswith("Tk") or key == "Static"):
                continue
            set_cls(wintypes.HWND(hwnd), GCLP_HBRBACKGROUND, _CLASS_BRUSH)
            applied += 1
        return applied > 0
    except Exception:  # noqa: BLE001
        return False


def show_window(win: tk.Misc):
    """布局完成后显示窗口，首次显示时初始化 Win32 背景画刷。"""
    try:
        win.update_idletasks()  # 创建顶层包装窗口（TkTopLevel），使背景画刷能覆盖到它
    except Exception:  # noqa: BLE001
        pass
    first_show = not getattr(win, "_background_initialized", False)
    if first_show:
        install_window_class_background(win)
    try:
        win.deiconify()
        win.lift()
    except Exception:  # noqa: BLE001
        pass
    if first_show:
        # 部分子窗口类只在首次映射后出现。
        win._background_initialized = True
        try:
            win.after_idle(lambda: install_window_class_background(win))
        except Exception:  # noqa: BLE001
            pass


def cancel_window_timers(win: tk.Misc):
    """Cancel pending Tcl callbacks before destroying the application root."""
    try:
        for timer in win.tk.splitlist(win.tk.call("after", "info")):
            win.tk.call("after", "cancel", timer)
    except tk.TclError:
        pass


def repaint_window(win: tk.Misc):
    """Flush pending Tk drawing and invalidate native surfaces without rebuilding Canvas contents."""
    try:
        if not win.winfo_ismapped() or str(win.state()) in ("iconic", "withdrawn"):
            return
        win.update_idletasks()
        # Keep existing Canvas items and Text widgets. WM_PAINT can redraw them
        # without another background-erase cycle or a nested Tk event loop.
        import ctypes
        from ctypes import wintypes

        if hasattr(ctypes, "WinDLL"):
            hwnd = _top_hwnd(win)
            if hwnd:
                redraw = ctypes.WinDLL("user32", use_last_error=True).RedrawWindow
                redraw.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.HANDLE, wintypes.UINT]
                redraw.restype = wintypes.BOOL
                flags = 0x0001 | 0x0020 | 0x0080 | 0x0100  # INVALIDATE | NOERASE | ALLCHILDREN | UPDATENOW
                redraw(wintypes.HWND(hwnd), None, None, flags)
                win.update_idletasks()
    except (tk.TclError, OSError, AttributeError):
        return


def bind_repaint_on_restore(root: tk.Misc):
    """Refresh once when the root returns from a real hide/minimize event."""
    needs_repaint = False
    pending = None

    def on_unmap(event):
        nonlocal needs_repaint, pending
        if event.widget is not root:
            return
        needs_repaint = True
        if pending is not None:
            root.after_cancel(pending)
            pending = None

    def on_map(event):
        nonlocal needs_repaint, pending
        if event.widget is not root or not needs_repaint:
            return
        needs_repaint = False

        def refresh():
            nonlocal pending
            pending = None
            repaint_window(root)

        if pending is None:
            pending = root.after_idle(refresh)

    root.bind("<Unmap>", on_unmap, add="+")
    root.bind("<Map>", on_map, add="+")


def resource_path(*parts) -> str | None:
    """在源码/打包环境中查找资源文件（如 build/app.ico）；不触发数据目录创建。"""
    try:
        import sys
        from pathlib import Path

        if getattr(sys, "frozen", False):
            base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        else:
            base = Path(__file__).resolve().parent.parent.parent
        p = base.joinpath(*parts)
        if p.exists():
            return str(p)
    except Exception:  # noqa: BLE001
        pass
    return None


def apply_window_icon(win: tk.Misc, ico_name: str = "app.ico"):
    try:
        p = resource_path("build", ico_name) or resource_path(ico_name)
        if p:
            win.iconbitmap(default=p)
    except Exception:  # noqa: BLE001
        pass


class RoundedMenu(RoundedCardWindow):
    """圆角卡片式右键菜单（白色圆角卡片 + 轻投影 + 悬停浅绿高亮 + 可选线性图标/分隔线/危险项）。"""

    ROW_H = 34
    SEP_H = 9
    PAD = 6

    def __init__(self, parent, items, *, width=208, font_size=9.4, on_close=None):
        norm = []
        for it in items or []:
            if it is None or it == "sep" or it == "-":
                norm.append({"sep": True})
            elif isinstance(it, dict):
                norm.append(dict(it))
            else:
                seq = list(it)
                d = {"label": str(seq[0]) if len(seq) > 0 else "",
                     "command": seq[1] if len(seq) > 1 else None}
                if len(seq) > 2 and isinstance(seq[2], dict):
                    d.update(seq[2])
                norm.append(d)
        self.items = norm
        self._labels = [str(it.get("label") or "") for it in norm if not it.get("sep")]
        self._has_icons = any(bool(it.get("icon")) for it in norm if not it.get("sep"))
        self._on_close = on_close
        self._closed = False
        n_items = sum(1 for it in norm if not it.get("sep"))
        n_seps = len(norm) - n_items
        ins = _corner_inset(12)
        card_h = self.PAD * 2 + ins * 2 + n_items * self.ROW_H + n_seps * self.SEP_H
        self._font_spec = F(font_size)
        super().__init__(parent, "菜单", int(width), card_h, bg=C["panel"],
                         border=C["border_strong"], radius=12, margin=6)
        self._tf = tkfont.Font(root=self, font=self._font_spec)
        self._hover = -1
        self._row_widgets = []
        self._build_rows()
        self.bind("<Escape>", self._on_escape)
        self.bind("<Button-1>", self._on_global_click, add="+")

    def labels(self) -> list:
        return list(self._labels)

    def _build_rows(self):
        box = tk.Frame(self.body, bg=C["panel"])
        box.pack(fill="both", expand=True, padx=self.PAD, pady=self.PAD)
        for idx, it in enumerate(self.items):
            if it.get("sep"):
                sp = tk.Canvas(box, bg=C["panel"], highlightthickness=0, bd=0, height=self.SEP_H)
                sp.pack(fill="x")
                sp.bind("<Configure>", lambda _e, c=sp: self._draw_sep(c))
                continue
            row = tk.Canvas(box, bg=C["panel"], highlightthickness=0, bd=0, height=self.ROW_H,
                            cursor="arrow" if it.get("disabled") else "hand2")
            row.pack(fill="x")
            row._idx = idx
            self._row_widgets.append(row)
            row.bind("<Configure>", lambda _e, r=row: self._draw_row(r))
            row.bind("<Enter>", lambda _e, i=idx: self._set_hover(i))
            row.bind("<Leave>", lambda _e, i=idx: self._set_hover(-1, only=i))
            row.bind("<Button-1>", lambda _e, i=idx: self._activate(i))
            row.bind("<Escape>", self._on_escape)

    def _draw_sep(self, canvas):
        try:
            cw, ch = canvas.winfo_width(), canvas.winfo_height()
            if cw <= 12:
                return
            canvas.delete("all")
            canvas.create_line(8, ch / 2.0, cw - 8, ch / 2.0, fill=C["border"])
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _icon_line(canvas, pts, color):
        canvas.create_line(*pts, fill=color, width=1.6, capstyle="round", joinstyle="round")

    def _draw_icon(self, canvas, kind, cx, cy, color):
        if not kind:
            return
        half = 6.5
        l, t, w, h = cx - half, cy - half, half * 2, half * 2
        xf = lambda f: l + f * w
        yf = lambda f: t + f * h
        ln = lambda *pts: self._icon_line(canvas, [v for p in pts for v in p], color)
        if kind == "add":
            ln((cx, yf(0.20)), (cx, yf(0.80)))
            ln((xf(0.20), cy), (xf(0.80), cy))
        elif kind in ("folder", "folder-plus"):
            canvas.create_polygon(
                xf(0.12), yf(0.78), xf(0.12), yf(0.28), xf(0.42), yf(0.28),
                xf(0.52), yf(0.40), xf(0.88), yf(0.40), xf(0.88), yf(0.78),
                fill="", outline=color, width=1.6, joinstyle="round")
            if kind == "folder-plus":
                ln((cx, yf(0.50)), (cx, yf(0.70)))
                ln((xf(0.39), yf(0.60)), (xf(0.61), yf(0.60)))
        elif kind == "connect":
            canvas.create_polygon(xf(0.30), yf(0.22), xf(0.78), yf(0.50), xf(0.30), yf(0.78),
                                  fill="", outline=color, width=1.6, joinstyle="round")
        elif kind in ("edit", "rename"):
            ln((xf(0.24), yf(0.76)), (xf(0.72), yf(0.28)))
            ln((xf(0.60), yf(0.20)), (xf(0.80), yf(0.40)))
            ln((xf(0.20), yf(0.82)), (xf(0.36), yf(0.78)))
        elif kind == "delete":
            ln((xf(0.20), yf(0.30)), (xf(0.80), yf(0.30)))
            ln((xf(0.40), yf(0.20)), (xf(0.60), yf(0.20)))
            ln((xf(0.28), yf(0.30)), (xf(0.33), yf(0.80)))
            ln((xf(0.72), yf(0.30)), (xf(0.67), yf(0.80)))
            ln((xf(0.33), yf(0.80)), (xf(0.67), yf(0.80)))
        elif kind == "copy":
            canvas.create_rectangle(xf(0.20), yf(0.34), xf(0.66), yf(0.80), fill="", outline=color, width=1.6)
            ln((xf(0.34), yf(0.34)), (xf(0.34), yf(0.20)), (xf(0.80), yf(0.20)),
               (xf(0.80), yf(0.66)), (xf(0.66), yf(0.66)))
        elif kind == "paste":
            canvas.create_rectangle(xf(0.22), yf(0.28), xf(0.78), yf(0.86), fill="", outline=color, width=1.6)
            ln((xf(0.36), yf(0.28)), (xf(0.36), yf(0.18)), (xf(0.64), yf(0.18)), (xf(0.64), yf(0.28)))
            ln((xf(0.36), yf(0.56)), (xf(0.64), yf(0.56)))
        elif kind == "export":
            ln((cx, yf(0.18)), (cx, yf(0.64)))
            ln((xf(0.32), yf(0.46)), (cx, yf(0.66)), (xf(0.68), yf(0.46)))
            ln((xf(0.20), yf(0.64)), (xf(0.20), yf(0.80)), (xf(0.80), yf(0.80)), (xf(0.80), yf(0.64)))
        elif kind == "upload":
            ln((cx, yf(0.82)), (cx, yf(0.36)))
            ln((xf(0.32), yf(0.54)), (cx, yf(0.34)), (xf(0.68), yf(0.54)))
            ln((xf(0.20), yf(0.80)), (xf(0.80), yf(0.80)))
        elif kind == "download":
            ln((cx, yf(0.18)), (cx, yf(0.64)))
            ln((xf(0.32), yf(0.46)), (cx, yf(0.66)), (xf(0.68), yf(0.46)))
            ln((xf(0.20), yf(0.80)), (xf(0.80), yf(0.80)))
        elif kind == "clear":
            ln((xf(0.20), yf(0.28)), (xf(0.66), yf(0.28)))
            ln((xf(0.20), yf(0.50)), (xf(0.58), yf(0.50)))
            ln((xf(0.20), yf(0.72)), (xf(0.50), yf(0.72)))
            ln((xf(0.68), yf(0.62)), (xf(0.86), yf(0.84)))
            ln((xf(0.86), yf(0.62)), (xf(0.68), yf(0.84)))

    def _draw_row(self, row):
        try:
            cw, ch = row.winfo_width(), row.winfo_height()
            if cw <= 2 or ch <= 2:
                return
            row.delete("all")
            idx = int(getattr(row, "_idx", -1))
            if idx < 0 or idx >= len(self.items):
                return
            it = self.items[idx]
            disabled = bool(it.get("disabled"))
            danger = bool(it.get("danger"))
            hovered = (idx == self._hover) and not disabled
            if hovered:
                fill = C["red_bg"] if danger else C["green_bg"]
                outline = C["red_border"] if danger else C["green_border"]
                round_rect(row, 1, 1, cw - 1, ch - 1, 8, fill=fill, outline=outline, width=1)
            if disabled:
                fg, ic = C["faint"], C["faint"]
            elif danger:
                fg, ic = C["red_text"], C["red_text"]
            elif hovered:
                fg, ic = C["dark"], C["dark"]
            else:
                fg, ic = C["text"], C["text2"]
            x = 12
            if self._has_icons:
                self._draw_icon(row, str(it.get("icon") or ""), 19, ch / 2.0, ic)
                x = 36
            label = str(it.get("label") or "")
            avail = max(20, cw - x - 12)
            if self._tf.measure(label) > avail:
                t = label
                while len(t) > 1 and self._tf.measure(t + "…") > avail:
                    t = t[:-1]
                label = t + "…"
            row.create_text(x, ch / 2.0, text=label, anchor="w", fill=fg, font=self._font_spec)
        except Exception:  # noqa: BLE001
            pass

    def _set_hover(self, idx, only=None):
        if only is not None and self._hover != only:
            return
        if self._hover == idx:
            return
        had = self._hover
        self._hover = idx
        for row in self._row_widgets:
            try:
                if getattr(row, "_idx", None) in (had, idx):
                    self._draw_row(row)
            except Exception:  # noqa: BLE001
                pass

    def _on_global_click(self, event):
        try:
            x = event.x_root - (self.winfo_rootx() + self._margin)
            y = event.y_root - (self.winfo_rooty() + self._margin)
            if not (0 <= x < self._card_w and 0 <= y < self._card_h):
                self.close_menu()
        except Exception:  # noqa: BLE001
            self.close_menu()

    def _on_escape(self, _event=None):
        self.close_menu()
        return "break"

    def _activate(self, idx):
        if idx < 0 or idx >= len(self.items):
            return "break"
        it = self.items[idx]
        if it.get("sep") or it.get("disabled"):
            return "break"
        cb = it.get("command")
        self.close_menu()
        if cb is not None:
            try:
                cb()
            except Exception:  # noqa: BLE001
                pass
        return "break"

    def _drop_topmost(self):
        # 菜单显示期间保持置顶；关闭时窗口销毁即释放，不再延迟取消置顶。
        pass

    def show_at(self, x, y):
        super().show_at(x, y)
        try:
            self.update_idletasks()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.attributes("-topmost", True)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.grab_set()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.focus_force()
        except Exception:  # noqa: BLE001
            pass
        for row in self._row_widgets:
            try:
                self._draw_row(row)
            except Exception:  # noqa: BLE001
                pass
        return self

    def close_menu(self):
        if self._closed:
            return
        self._closed = True
        try:
            self.grab_release()
        except Exception:  # noqa: BLE001
            pass
        cb = self._on_close
        self._on_close = None
        try:
            self.destroy()
        except Exception:  # noqa: BLE001
            pass
        if cb is not None:
            try:
                cb()
            except Exception:  # noqa: BLE001
                pass


def popup_rounded_menu(parent, x, y, items, *, width=208, font_size=9.4, on_close=None) -> RoundedMenu:
    menu = RoundedMenu(parent, items, width=width, font_size=font_size, on_close=on_close)
    menu.show_at(x, y)
    return menu
