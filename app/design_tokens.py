"""统一 Design Tokens 加载、对比度校验与动效偏好（原生 / WebView2 / Tk 三端共享）。

唯一数据源为 app/design_tokens.json：
- foundation：圆角、间距、字号/行高/宽度上限、阴影、动效时长与缓动、图标线宽、焦点环；
- themes：default / night / eye / ink 四套语义色（surface / border / text / brand / status / state）与阴影。
旧版调色板键（C / THEMES / Web 旧 CSS 变量 / 原生 Theme 旧字段）保留用于历史锚点与兼容，
新增或调整的界面统一读取本模块导出的语义 token。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

_TOKEN_FILE = "design_tokens.json"


def _candidate_paths() -> list[Path]:
    here = Path(__file__).resolve().parent
    paths = [here / _TOKEN_FILE]
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        paths.append(Path(meipass) / "app" / _TOKEN_FILE)
        paths.append(Path(meipass) / _TOKEN_FILE)
    try:
        paths.append(Path(sys.executable).resolve().parent / "app" / _TOKEN_FILE)
        paths.append(Path(sys.executable).resolve().parent / _TOKEN_FILE)
    except Exception:  # noqa: BLE001
        pass
    paths.append(here.parent.parent / "app" / _TOKEN_FILE)
    return paths


def _load_document() -> dict:
    for path in _candidate_paths():
        try:
            if path.is_file():
                return json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
    raise RuntimeError("design_tokens.json 未找到：请确保 app/design_tokens.json 随程序分发")


TOKENS: dict = _load_document()
FOUNDATION: dict = TOKENS.get("foundation") or {}
THEME_DATA: dict = TOKENS.get("themes") or {}
THEME_NAMES: tuple[str, ...] = tuple(THEME_DATA.keys()) or ("default", "night", "eye", "ink")
THEME_LABELS = {"default": "默认", "night": "黑夜主题", "eye": "护眼", "ink": "墨水"}
COLOR_TOKENS: tuple[str, ...] = tuple((THEME_DATA.get("default", {}).get("color") or {}).keys())

RADIUS: dict = FOUNDATION.get("radius") or {}
SPACING: dict = FOUNDATION.get("spacing") or {}
TYPOGRAPHY: dict = FOUNDATION.get("typography") or {}
FONT_SIZE: dict = TYPOGRAPHY.get("size") or {}
LINE_HEIGHT: dict = TYPOGRAPHY.get("lineHeight") or {}
MEASURE: dict = TYPOGRAPHY.get("measure") or {}
MOTION: dict = FOUNDATION.get("motion") or {}
ICON: dict = FOUNDATION.get("icon") or {}
FOCUS: dict = FOUNDATION.get("focus") or {}
DENSITY: dict = FOUNDATION.get("density") or {}


def normalize_theme(name: str) -> str:
    t = str(name or "").strip().lower()
    return t if t in THEME_NAMES else "default"


def theme_colors(name: str = "default") -> dict:
    """返回某套主题的语义色 token（深拷贝，键名与 JSON 一致，如 surface-1 / text-primary）。"""
    theme = THEME_DATA.get(normalize_theme(name)) or THEME_DATA.get("default") or {}
    return dict(theme.get("color") or {})


def theme_shadow(name: str = "default") -> dict:
    theme = THEME_DATA.get(normalize_theme(name)) or THEME_DATA.get("default") or {}
    return dict(theme.get("shadow") or {})


def token_hex(name: str, token: str, fallback: str = "#000000") -> str:
    return str(theme_colors(name).get(token) or fallback)


def radius_px(name: str = "control") -> float:
    return float(RADIUS.get(name, RADIUS.get("md", 8)))


def space_px(name: str = "3") -> int:
    return int(SPACING.get(str(name), 12))


def motion_ms(kind: str = "base") -> int:
    return int(MOTION.get(kind, 180))


def normalize_density(name: str = "comfortable") -> str:
    """界面密度名称归一化：comfortable（舒适，默认）/ compact（紧凑）。"""
    d = str(name or "").strip().lower()
    return d if d in ("comfortable", "compact") else "comfortable"


def density_metrics(name: str = "comfortable") -> dict:
    """返回指定密度的基础尺寸（controlHeight / rowHeight / gap / pad / listItem）。"""
    key = normalize_density(name)
    return dict(DENSITY.get(key) or DENSITY.get("comfortable") or {})


# ------------------------------------------------------------------ 对比度 / 可读性
def _parse_color(value: str):
    s = str(value or "").strip().lower()
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        if len(h) == 6:
            return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    if s.startswith("rgb"):
        try:
            body = s[s.find("(") + 1:s.rfind(")")]
            parts = [p.strip() for p in body.split(",")]
            return int(float(parts[0])), int(float(parts[1])), int(float(parts[2]))
        except Exception:  # noqa: BLE001
            return None
    return None


def _channel(v: float) -> float:
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def relative_luminance(color) -> float:
    rgb = _parse_color(color) if isinstance(color, str) else color
    if not rgb:
        return 0.0
    r, g, b = (max(0.0, min(255.0, float(x))) / 255.0 for x in rgb[:3])
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast_ratio(fg, bg) -> float:
    l1, l2 = relative_luminance(fg), relative_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _saturation(value: str) -> float:
    rgb = _parse_color(value)
    if not rgb:
        return 0.0
    r, g, b = (x / 255.0 for x in rgb)
    hi, lo = max(r, g, b), min(r, g, b)
    return 0.0 if hi <= 0 else (hi - lo) / hi


CONTRAST_RULES = (
    # (前景 token, 背景 token 列表, 最低对比度)
    ("text-primary", ("canvas", "surface-1", "surface-2"), 7.0),
    ("text-secondary", ("surface-1", "surface-2"), 7.0),
    ("text-muted", ("canvas", "surface-1", "surface-2"), 4.5),
    ("text-link", ("surface-1",), 4.5),
    ("text-on-primary", ("brand-primary",), 4.5),
    ("success-text", ("success-bg",), 4.5),
    ("warning-text", ("warning-bg",), 4.5),
    ("danger-text", ("danger-bg",), 4.5),
    ("info-text", ("info-bg",), 4.5),
    ("neutral-text", ("neutral-bg",), 4.5),
    ("disabled-text", ("disabled-bg",), 4.5),
    ("focus", ("surface-1",), 3.0),
    ("border-strong", ("surface-1",), 3.0),
)


def validate_tokens(doc: dict | None = None) -> list[dict]:
    """逐主题校验正文 >= 4.5、关键文字 >= 7、状态/禁用/焦点/边框可读；返回明细列表。"""
    data = doc or TOKENS
    themes = (data.get("themes") or {})
    out: list[dict] = []
    for theme_name, theme in themes.items():
        colors = theme.get("color") or {}
        for fg, bgs, minimum in CONTRAST_RULES:
            if fg not in colors:
                out.append({"theme": theme_name, "pair": fg + "/<missing>", "ratio": 0.0,
                            "min": minimum, "ok": False})
                continue
            for bg in bgs:
                ratio = contrast_ratio(colors.get(fg, "#000000"), colors.get(bg, "#ffffff"))
                out.append({"theme": theme_name, "pair": f"{fg}/{bg}", "ratio": round(ratio, 2),
                            "min": minimum, "ok": ratio + 1e-9 >= minimum})
        # 墨水主题必须保留克制的彩色语义 accent，避免“全靠灰阶”导致层级丢失
        if theme_name == "ink":
            for accent in ("focus", "info", "danger", "warning", "success"):
                sat = _saturation(colors.get(accent, "#000000"))
                out.append({"theme": theme_name, "pair": f"{accent}/saturation", "ratio": round(sat, 3),
                            "min": 0.12, "ok": sat >= 0.12})
    # 动效时长 150~200ms
    motion = ((data.get("foundation") or {}).get("motion") or {})
    for key in ("fast", "base", "slow"):
        val = float(motion.get(key, 0) or 0)
        out.append({"theme": "foundation", "pair": f"motion.{key}", "ratio": val,
                    "min": 150.0, "ok": 150.0 <= val <= 200.0})
    return out


def contrast_failures(doc: dict | None = None) -> list[dict]:
    return [row for row in validate_tokens(doc) if not row["ok"]]


# ------------------------------------------------------------------ 减弱动态效果
def prefers_reduced_motion() -> bool:
    """尊重系统“减弱动态效果”：Windows SPI_GETCLIENTAREAANIMATION；可用环境变量覆盖便于测试。"""
    override = str(os.environ.get("ITEXE_REDUCE_MOTION", "")).strip().lower()
    if override in ("1", "true", "yes", "on"):
        return True
    if override in ("0", "false", "no", "off"):
        return False
    if os.name != "nt":
        return False
    try:
        import ctypes
        value = ctypes.c_int(1)
        ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(value), 0)
        if ok:
            return not bool(value.value)
    except Exception:  # noqa: BLE001
        pass
    return False


__all__ = [
    "TOKENS", "FOUNDATION", "THEME_DATA", "THEME_NAMES", "THEME_LABELS", "COLOR_TOKENS",
    "RADIUS", "SPACING", "TYPOGRAPHY", "FONT_SIZE", "LINE_HEIGHT", "MEASURE", "MOTION", "ICON", "FOCUS", "DENSITY",
    "normalize_theme", "theme_colors", "theme_shadow", "token_hex", "radius_px", "space_px", "motion_ms",
    "normalize_density", "density_metrics",
    "relative_luminance", "contrast_ratio", "CONTRAST_RULES", "validate_tokens", "contrast_failures",
    "prefers_reduced_motion",
]
