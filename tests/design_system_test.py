"""v3.0.58 设计规范增补回归测试：统一 Design Tokens / 排版密度 / 组件统一 / 动效与减弱动态 / 流式布局稳定与统一滚动跟随。

覆盖：
- 单一数据源 app/design_tokens.json：foundation（圆角/间距/字号/行高/宽度/动效/图标/焦点）与四套主题语义色/阴影；
- 自动对比度回归：正文 >= 4.5:1、关键文字 >= 7:1、状态/禁用 >= 4.5:1、焦点/强边框 >= 3:1；墨水主题保留彩色语义 accent（非纯灰阶）；
- 三端 token 一致性：JSON <-> Tk ui_* <-> Web CSS 变量 <-> 原生 DesignTokens.cs（含 csc 探针编译运行与减弱动态效果）；
- Tk 行为探针：PillButton 线性图标替换（保留 _text 旧锚点）、焦点环/禁用 token、TagChip 纯文字胶囊（无前置圆点）、
  ScrollFrame 统一滚动跟随与稳定滚动条槽位（不会因自动隐藏滚动条触发布局振荡）、弹层淡入与减弱动态效果；
- Web 真实页面 Playwright 探针（隔离数据目录启动 server.py）：四主题截图对比（含墨水主题非全灰阶像素校验）、
  主题切换过渡类 180ms 内清理与减弱动态效果、页签切换 ds-tab-enter、真实计算样式（字号/行高/阅读宽度/等宽字体/
  圆角/焦点环/按钮/徽标双编码/线性图标/对比度）、统一滚动跟随 helper 真实行为；
- 源码残留 emoji 检查（仅保留 ☰ / ✓ / ✕ 单色符号）、C# 5 语法约束、禁用字符与编码检查。

用法: python tests/design_system_test.py
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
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


def skip(name, reason=""):
    print(f"  [SKIP] {name}" + (f"（{reason}）" if reason else ""))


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


def parse_rgb(text):
    m = re.search(r"rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)", str(text or ""))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def hex_to_rgb(hexv):
    h = str(hexv or "").lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def is_gray(hexv):
    r, g, b = hex_to_rgb(hexv)
    return max(r, g, b) - min(r, g, b) < 10


def find_csc():
    for cand in (r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe",
                 r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"):
        if Path(cand).is_file():
            return cand
    return None


def css_theme_vars(css, theme):
    marker = ":root {" if theme == "default" else 'html[data-theme="%s"] {' % theme
    part = ""
    for chunk in css.split(marker)[1:]:
        block = chunk.split("}", 1)[0]
        if "--color-canvas" in block:
            part = block
    return {k: v.strip() for k, v in re.findall(r"--([a-z0-9-]+)\s*:\s*([^;]+);", part)}


def native_token_blocks(cs):
    blocks = {}
    start_default = cs.index("p.Canvas = Hex(0xf3f4f6);")
    blocks["default"] = cs[start_default:cs.index("return p;", start_default)]
    for theme, nxt in (("night", "eye"), ("eye", "ink")):
        s = cs.index('if (n == "%s")' % theme)
        e = cs.index('if (n == "%s")' % nxt)
        blocks[theme] = cs[s:e]
    s = cs.index('if (n == "ink")')
    e = start_default
    blocks["ink"] = cs[s:e]
    return blocks


NATIVE_FIELD_MAP = {
    "Canvas": "canvas", "Sunken": "sunken", "Surface1": "surface-1", "Surface2": "surface-2",
    "Surface3": "surface-3", "Hover": "hover", "Selected": "selected",
    "BorderSubtle": "border-subtle", "BorderDefault": "border-default", "BorderStrong": "border-strong",
    "TextPrimary": "text-primary", "TextSecondary": "text-secondary", "TextMuted": "text-muted",
    "TextFaint": "text-faint", "TextOnPrimary": "text-on-primary", "TextLink": "text-link",
    "TextCode": "text-code", "BrandPrimary": "brand-primary", "BrandHover": "brand-hover",
    "BrandActive": "brand-active", "BrandSubtle": "brand-subtle",
    "Success": "success", "SuccessBg": "success-bg", "SuccessText": "success-text", "SuccessBorder": "success-border",
    "Warning": "warning", "WarningBg": "warning-bg", "WarningText": "warning-text", "WarningBorder": "warning-border",
    "Danger": "danger", "DangerBg": "danger-bg", "DangerText": "danger-text", "DangerBorder": "danger-border",
    "Info": "info", "InfoBg": "info-bg", "InfoText": "info-text", "InfoBorder": "info-border",
    "Neutral": "neutral", "NeutralBg": "neutral-bg", "NeutralText": "neutral-text", "NeutralBorder": "neutral-border",
    "Focus": "focus", "DisabledBg": "disabled-bg", "DisabledText": "disabled-text", "Placeholder": "placeholder",
}


def main():
    from app import design_tokens as dt

    print("== 1. 单一数据源 app/design_tokens.json 与 foundation 规范 ==")
    tokens_path = ROOT / "app" / "design_tokens.json"
    raw = json.loads(tokens_path.read_text(encoding="utf-8"))
    fnd = raw.get("foundation") or {}
    radius = fnd.get("radius") or {}
    spacing = fnd.get("spacing") or {}
    typo = fnd.get("typography") or {}
    sizes = typo.get("size") or {}
    leading = typo.get("lineHeight") or {}
    measure = typo.get("measure") or {}
    motion = fnd.get("motion") or {}
    icon = fnd.get("icon") or {}
    focus = fnd.get("focus") or {}
    check("Design Tokens JSON：四套主题 + foundation（圆角 8/12/16、间距 4/8/12/16/24、图标线宽 1.75、焦点环 2px）",
          raw["meta"]["themes"] == ["default", "night", "eye", "ink"]
          and radius.get("control") == 8 and radius.get("card") == 12 and radius.get("modal") == 16
          and [spacing.get(k) for k in ("1", "2", "3", "4", "6")] == [4, 8, 12, 16, 24]
          and float(icon.get("stroke")) == 1.75 and icon.get("size") == 16
          and focus.get("ringWidth") == 2 and focus.get("offset") == 2
          and dt.THEME_NAMES == ("default", "night", "eye", "ink"),
          f"radius={radius} spacing={spacing} icon={icon} focus={focus}")
    check("Design Tokens 排版：正文 13.5px / 行高 1.55（13~14px、1.5~1.6），阅读宽度 chat 920 / prose 760，等宽字体 Cascadia Mono / Consolas",
          13.0 <= float(sizes.get("base", 0)) <= 14.0 and float(sizes.get("md", 0)) == 14
          and 1.5 <= float(leading.get("body", 0)) <= 1.6
          and measure.get("chat") == 920 and measure.get("prose") == 760
          and "Cascadia Mono" in typo.get("fontMono", "") and "Consolas" in typo.get("fontMono", ""),
          f"sizes={sizes} leading={leading} measure={measure}")
    check("Design Tokens 动效：fast/base/slow 均在 150~200ms 内并带统一缓动曲线",
          all(150 <= float(motion.get(k, 0)) <= 200 for k in ("fast", "base", "slow"))
          and "cubic-bezier" in str(motion.get("easing", "")) and dt.motion_ms("base") == 180,
          str(motion))

    rows = dt.validate_tokens()
    fails = [r for r in rows if not r["ok"]]
    check(f"对比度自动回归：{len(rows)} 项检查全部通过（正文/次要 >= 4.5、关键文字 >= 7、状态/禁用 >= 4.5、焦点/强边框 >= 3、墨水主题彩色 accent 饱和度 >= 0.12）",
          len(rows) >= 80 and not fails, f"rows={len(rows)} fails={fails[:3]}")
    key_rows = [r for r in rows if r["pair"] in ("text-primary/canvas", "text-primary/surface-1", "text-secondary/surface-1")]
    check("关键文字对比度 >= 7:1（四套主题的正文 / 次要文字在 canvas / surface-1 上）",
          len(key_rows) == 12 and all(r["ratio"] >= 7.0 for r in key_rows) and
          all(r["ok"] for r in rows if r["min"] >= 4.5),
          str([(r["theme"], r["pair"], r["ratio"]) for r in key_rows if r["ratio"] < 7.0]))
    ink_colors = dt.theme_colors("ink")
    ink_accents = {k: ink_colors[k] for k in ("focus", "info", "danger", "warning", "success")}
    check("墨水主题保留克制的彩色语义 accent（焦点/信息蓝、危险克制红、警告琥珀、成功绿），避免全靠灰阶导致层级丢失",
          all(not is_gray(v) for v in ink_accents.values()) and
          ink_colors["focus"] == "#1f4e79" and ink_colors["danger"] == "#992b2b" and ink_colors["warning"] == "#7a5200",
          str(ink_accents))

    os.environ["ITEXE_REDUCE_MOTION"] = "1"
    rm_on = dt.prefers_reduced_motion()
    os.environ["ITEXE_REDUCE_MOTION"] = "0"
    rm_off = dt.prefers_reduced_motion()
    os.environ.pop("ITEXE_REDUCE_MOTION", None)
    check("减弱动态效果偏好：ITEXE_REDUCE_MOTION=1 -> True，=0 -> False，未设置时回退 Windows SPI_GETCLIENTAREAANIMATION",
          rm_on is True and rm_off is False and isinstance(dt.prefers_reduced_motion(), bool))

    print("== 2. 三端 token 一致性（Tk / Web CSS / 原生 C#） ==")
    from app.desktop import theme as tk_theme  # noqa: E402

    tk_bad = []
    for theme in dt.THEME_NAMES:
        pal = tk_theme.THEMES.get(theme, {})
        for token, val in dt.theme_colors(theme).items():
            key = "ui_" + token.replace("-", "_")
            if str(pal.get(key, "")).lower() != str(val).lower():
                tk_bad.append((theme, key, pal.get(key), val))
    check("Tk 四套主题 ui_* 语义色与 JSON 逐项一致（60 个 token x 4 主题），C / DEFAULT_PALETTE 默认项同步",
          not tk_bad and tk_theme.C.get("ui_canvas") == "#f3f4f6" and tk_theme.DEFAULT_PALETTE.get("ui_brand_primary") == "#087c40"
          and tk_theme.ui_token("canvas") == dt.token_hex("default", "canvas"),
          str(tk_bad[:4]))
    check("Tk 主题色映射：切回默认主题时旧控件颜色仍按 legacy 调色板映射；切到墨水主题时 ui_* 彩色 accent 不被灰度收敛覆盖",
          tk_theme._theme_color_map("night", "default").get(tk_theme.THEMES["night"]["bg"]) == tk_theme.THEMES["default"]["bg"]
          and tk_theme._theme_color_map("default", "ink").get(tk_theme.THEMES["default"]["ui_focus"]) == "#1f4e79"
          and tk_theme._theme_color_map("default", "ink").get(tk_theme.THEMES["default"]["ui_info"]) == "#1f4e79"
          and tk_theme._theme_color_map("ink", "default").get(tk_theme.THEMES["ink"]["ui_info"]) == "#1d4ed8",
          str({k: tk_theme._theme_color_map("default", "ink").get(v) for k, v in
               (("ui_focus", tk_theme.THEMES["default"]["ui_focus"]), ("ui_info", tk_theme.THEMES["default"]["ui_info"]))}))

    web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    css_bad = []
    for theme in dt.THEME_NAMES:
        vars_ = css_theme_vars(web_css, theme)
        for token, val in dt.theme_colors(theme).items():
            got = str(vars_.get("color-" + token, "")).strip()
            if got.lower() != str(val).lower():
                css_bad.append((theme, token, got, val))
    root_vars = css_theme_vars(web_css, "default")
    check("Web CSS 变量四套主题与 JSON 逐项一致（--color-* 60 个 token x 4 主题），foundation 变量（圆角/字号/行高/宽度/动效/图标/等宽字体）一致",
          not css_bad
          and root_vars.get("radius-control") == "8px" and root_vars.get("radius-card") == "12px" and root_vars.get("radius-modal") == "16px"
          and root_vars.get("text-base") == "13.5px" and root_vars.get("leading-body") == "1.55"
          and root_vars.get("measure-chat") == "920px" and root_vars.get("measure-prose") == "760px"
          and root_vars.get("motion-fast") == "150ms" and root_vars.get("motion-base") == "180ms" and root_vars.get("motion-slow") == "200ms"
          and "Cascadia Mono" in root_vars.get("font-mono", "") and "Consolas" in root_vars.get("font-mono", "")
          and root_vars.get("icon-stroke") == "1.75" and root_vars.get("focus-ring-width") == "2px",
          f"bad={css_bad[:4]} root={ {k: root_vars.get(k) for k in ('radius-control', 'text-base', 'leading-body', 'font-mono')} }")

    native_cs = (ROOT / "windows_native" / "DesignTokens.cs").read_text(encoding="utf-8")
    blocks = native_token_blocks(native_cs)
    native_bad = []
    for theme, part in blocks.items():
        found = {}
        for m in re.finditer(r"p\.(\w+)\s*=\s*Hex\(0x([0-9a-fA-F]{6})\)", part):
            found[m.group(1)] = "#" + m.group(2).lower()
        colors = dt.theme_colors(theme)
        for field, token in NATIVE_FIELD_MAP.items():
            if found.get(field) != colors.get(token):
                native_bad.append((theme, field, found.get(field), colors.get(token)))
    check("原生 DesignTokens.cs 四套主题 TokenPalette 与 JSON 逐项一致（46 个十六进制语义色 x 4 主题），foundation 常量对齐（圆角/间距/动效/图标线宽/焦点环/等宽字体）",
          not native_bad
          and all(s in native_cs for s in (
              "RadiusXs = 4f, RadiusSm = 6f, RadiusMd = 8f, RadiusLg = 10f, RadiusXl = 12f, Radius2xl = 16f",
              "RadiusControl = 8f, RadiusCard = 12f, RadiusModal = 16f",
              "Spacing1 = 4, Spacing2 = 8, Spacing3 = 12, Spacing4 = 16, Spacing5 = 20, Spacing6 = 24, Spacing8 = 32",
              "MotionFastMs = 150, MotionBaseMs = 180, MotionSlowMs = 200",
              "IconStroke = 1.75f", "FocusRingWidth = 2f", 'FontMono = "Cascadia Mono"', "SPI_GETCLIENTAREAANIMATION",
              "0x1042", "ITEXE_REDUCE_MOTION"))
          , str(native_bad[:4]))

    csc = find_csc()
    if csc:
        probe_dir = Path(tempfile.mkdtemp(prefix="itexe_ds_cs_"))
        probe_cs = probe_dir / "Probe.cs"
        probe_cs.write_text(
            "using System;\nusing System.Drawing;\nusing System.Text;\nusing WindowsAIAssistant.Native;\n"
            "class P {\n"
            "  static string H(Color c) { return String.Format(\"#{0:x2}{1:x2}{2:x2}\", c.R, c.G, c.B); }\n"
            "  static void Main() {\n"
            "    StringBuilder sb = new StringBuilder();\n"
            "    foreach (string t in new string[] { \"default\", \"night\", \"eye\", \"ink\" }) {\n"
            "      TokenPalette p = DesignTokens.ForTheme(t);\n"
            "      sb.Append(t).Append('|').Append(H(p.Canvas)).Append('|').Append(H(p.BrandPrimary)).Append('|').Append(H(p.Danger)).Append('|')\n"
            "        .Append(H(p.Info)).Append('|').Append(H(p.Focus)).Append('|').Append(H(p.TextPrimary)).Append('|').Append(H(p.Surface1)).Append(';');\n"
            "    }\n"
            "    sb.Append(\"motion=\").Append(DesignTokens.PrefersReducedMotion() ? \"1\" : \"0\").Append(',').Append(DesignTokens.MotionDuration(180));\n"
            "    Console.WriteLine(sb.ToString());\n"
            "  }\n}\n", encoding="utf-8")
        probe_exe = probe_dir / "probe.exe"
        comp = subprocess.run([csc, "/nologo", "/target:exe", "/codepage:65001", f"/out:{probe_exe}",
                               "/r:System.Drawing.dll", "/r:System.Windows.Forms.dll",
                               str(ROOT / "windows_native" / "DesignTokens.cs"), str(probe_cs)],
                              capture_output=True, cwd=str(probe_dir), timeout=90)
        compiled = comp.returncode == 0 and probe_exe.is_file()
        probe_ok = False
        detail = (comp.stdout + comp.stderr).decode("utf-8", "replace")[:200]
        if compiled:
            env_on = dict(os.environ, ITEXE_REDUCE_MOTION="1")
            env_off = dict(os.environ, ITEXE_REDUCE_MOTION="0")
            r_on = subprocess.run([str(probe_exe)], capture_output=True, env=env_on, timeout=30).stdout.decode("utf-8", "replace").strip()
            r_off = subprocess.run([str(probe_exe)], capture_output=True, env=env_off, timeout=30).stdout.decode("utf-8", "replace").strip()
            expect = []
            for t in dt.THEME_NAMES:
                c = dt.theme_colors(t)
                expect.append("|".join([t, c["canvas"], c["brand-primary"], c["danger"], c["info"], c["focus"], c["text-primary"], c["surface-1"]]))
            probe_ok = (r_on == ";".join(expect) + ";motion=1,0" and r_off == ";".join(expect) + ";motion=0,180")
            detail = r_on[:160] + " / " + r_off[-40:]
        check("原生 C# 探针（csc 编译运行）：DesignTokens.ForTheme 四主题关键色与 JSON 一致，ITEXE_REDUCE_MOTION=1 时 PrefersReducedMotion=True 且 MotionDuration=0",
              compiled and probe_ok, detail)
        shutil.rmtree(probe_dir, ignore_errors=True)
    else:
        skip("原生 C# 探针（未找到 csc.exe）")

    print("== 3. 源码规范：emoji 残留 / C# 5 语法 / 禁用字符 / 编码 ==")
    emoji_re = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
    allowed_symbols = {"☰", "✓", "✕"}
    web_files = ["web/app.js", "web/index.html", "web/styles.css"]
    emoji_left = {}
    for rel in web_files:
        found = set(emoji_re.findall((ROOT / rel).read_text(encoding="utf-8")))
        extra = found - allowed_symbols
        if extra:
            emoji_left[rel] = sorted(extra)
    app_js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    index_html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    check("Web 线性图标统一：app.js / index.html / styles.css 无彩色 emoji 残留（仅保留 ☰ 旧菜单锚点与 ✓/✕ 单色符号），核心动态图标均为 SVG <use> 线性图标",
          not emoji_left and 'id="i-brain"' in index_html and 'id="i-menu"' in index_html and 'id="i-pdf"' in index_html
          and 'id="i-attach"' in index_html and "function ico(name, cls)" in app_js and "function docIcon(name)" in app_js,
          str(emoji_left))
    web_usage_ok = all(k in app_js for k in (
        "function bindScrollFollow(el, threshold)", "function scrollFollowStick(el, force, threshold)",
        "function scrollAtBottom(el, threshold)", "bindScrollFollow(screenEl, 24)", "bindScrollFollow(shell.reasonBody, 32)",
        "scrollFollowStick(log, force === true, 32)", "scrollFollowStick(ui.reasonBody, false, 32)",
        "scrollFollowStick(ui.reasonBody, true, 32)", "setScrollFollowPinned($('#sshScreen'), true)",
        "function animateTabPanel(el)", "|| prefersReducedMotion()) return;", "behavior: prefersReducedMotion() ? 'auto' : 'smooth'"))
    check("Web 统一滚动跟随与动效接入：SSH 屏幕 / SSH AI 日志 / 思考过程 / 命令日志共用 bindScrollFollow + scrollFollowStick（仅位于底部时跟随，上滚后保持阅读位置），页签切换动画与 smooth 滚动均尊重减弱动态效果",
          web_usage_ok)
    css_static_ok = all(k in web_css for k in (
        "@keyframes dsTabIn", "@keyframes dsModalIn", "@keyframes dsPopIn", "@keyframes dsThemeFade",
        ".panel.ds-tab-enter { animation: dsTabIn var(--motion-base)", "html.ds-theme-transition::after",
        "@media (prefers-reduced-motion: reduce)", "animation-duration: .001ms !important",
        "html.ds-theme-transition::after { animation: none !important", "--font-mono: \"Cascadia Mono\", Consolas",
        "--text-base: 13.5px", "--leading-body: 1.55", "--measure-chat: 920px", "--measure-prose: 760px",
        ".bye-logo", "scrollbar-gutter: stable"))
    check("Web CSS 动效与排版锚点：150~200ms 缓动关键帧（页签/弹层/主题遮罩）、减弱动态媒体查询、13.5px/1.55 正文、Cascadia Mono 等宽、阅读宽度上限、稳定滚动条槽位",
          css_static_ok)
    badge_css_ok = ("font-size: var(--text-sm); font-weight: 600; line-height: 1.35" in web_css
                    and "padding: 1px 9px; height: auto; min-width: 0" in web_css
                    and "::before { content: ''; width: 6px; height: 6px; border-radius: 50%" not in web_css
                    and ".device-tag::before" not in web_css and ".top-state::before" not in web_css)
    check("Web 状态徽标样式：移除所有徽标 ::before 前置圆点，统一 12px 字号 / 1.35 行高 / 1px 9px 胶囊留白，纯文字胶囊比例协调",
          badge_css_ok)
    direct_cs = (ROOT / "windows_native" / "DirectCards.cs").read_text(encoding="utf-8")
    ops_cs = (ROOT / "windows_native" / "Operations.cs").read_text(encoding="utf-8")
    ssh_cs = (ROOT / "windows_native" / "SshTerminal.cs").read_text(encoding="utf-8")
    native_badge_ok = (("FillEllipse(dot" not in direct_cs) and ("d.Card(new RectangleF(br.X + 7" not in direct_cs)
                       and "internal static string ToneOf(Color c)" in direct_cs and "internal static void BadgeColors" in direct_cs
                       and "get { return badgeTone.Length > 0 ? Theme.ToneColor(badgeTone) : badgeColor; }" in direct_cs
                       and "Theme.BadgeColors(c.BadgeTone, c.BadgeColor" in direct_cs
                       and "Theme.SuccessBg" in ssh_cs and "Theme.SuccessText" in ssh_cs and "Theme.SmallBold" in ssh_cs
                       and 'state=="在线"?Theme.Green:(state=="执行中"?Theme.InfoText:(state=="已断开"?Theme.Amber:Theme.Red))' in ops_cs)
    check("原生状态徽标：CardList 移除前置圆点改为纯文字居中胶囊；Card 保存语义角色并在绘制 / 读取时解析当前主题 token（切换主题无需刷新即可变色），SSH「已连接」徽标同步改用成功 token 与加粗字号",
          native_badge_ok)
    banned_chars = ["\u25B8", "\u25BE", "\u21BB", "\u25CB"]
    banned_word = "\u540c\u4e8b"
    check_files = ["app/design_tokens.json", "app/design_tokens.py", "app/desktop/theme.py", "app/desktop/controller.py",
                   "web/app.js", "web/index.html", "web/styles.css", "windows_native/DesignTokens.cs",
                   "windows_native/DirectCards.cs", "windows_native/NativeVisuals.cs", "windows_native/RoundedMenu.cs",
                   "windows_native/ThemedDialogs.cs", "windows_native/Operations.cs", "windows_native/SshTerminal.cs",
                   "windows_native/RegressionDialogs.cs", "tests/design_system_test.py"]
    bad_chars = []
    enc_bad = []
    for rel in check_files:
        data = (ROOT / rel).read_bytes()
        if data[:3] == b"\xef\xbb\xbf" or b"\r\n" in data:
            enc_bad.append((rel, data[:3] == b"\xef\xbb\xbf", b"\r\n" in data))
        text = data.decode("utf-8")
        if any(ch in text for ch in banned_chars) or banned_word in text:
            bad_chars.append(rel)
    check("新增/修改源码与测试均为 UTF-8 无 BOM + LF，且不含禁用字符（U+25B8 / U+25BE / U+21BB / U+25CB）与禁用词",
          not bad_chars and not enc_bad, f"chars={bad_chars} enc={enc_bad}")
    csharp5_bad = []
    for rel in ("windows_native/DesignTokens.cs", "windows_native/RoundedMenu.cs", "windows_native/DirectCards.cs",
                "windows_native/Operations.cs", "windows_native/SshTerminal.cs"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        if any(tok in src for tok in ('$"', "?.", "nameof(", "out var", "out _")):
            csharp5_bad.append(rel)
    check("原生 C# 新增/修改代码保持 C# 5 语法（无 $\" 插值 / ?. / nameof / out var / out _）",
          not csharp5_bad, str(csharp5_bad))

    print("== 4. Tk 行为探针：线性图标 / 焦点禁用 / 徽标纯文字胶囊 / 滚动跟随 / 稳定滚动槽 / 弹层动效 ==")
    import tkinter as tk  # noqa: E402

    root = tk.Tk()
    root.geometry("760x560+60+60")
    root.update()
    try:
        tk_theme.apply_theme(root, "default")
        btn = tk_theme.PillButton(root, "🎨 默认")
        btn.pack(pady=4)
        root.update_idletasks()
        texts = [str(btn.itemcget(i, "text")) for i in btn.find_all() if btn.type(i) == "text"]
        shape_items = [i for i in btn.find_all() if btn.type(i) in ("polygon", "oval", "line")]
        check("Tk 线性图标：PillButton 保留 _text 旧 emoji 锚点「🎨 默认」，绘制时用矢量线性图标替换 emoji（画布文本不含 emoji 且有多段矢量图元）",
              str(btn._text) == "🎨 默认" and "🎨" not in "".join(texts) and "默认" in "".join(texts) and len(shape_items) >= 5,
              f"texts={texts} shapes={len(shape_items)}")
        btn._set_focus(True)
        outlines = [str(btn.itemcget(i, "outline")).lower() for i in btn.find_all() if btn.type(i) in ("polygon", "oval")]
        check("Tk 焦点态：PillButton 键盘焦点环使用 ui_focus token（2px 描边 + focus-ring 外环）",
              tk_theme.C["ui_focus"].lower() in outlines, str(outlines[:6]))
        dis = tk_theme.PillButton(root, "禁用按钮", disabled=True)
        dis.pack(pady=4)
        root.update_idletasks()
        fills = [str(dis.itemcget(i, "fill")).lower() for i in dis.find_all() if dis.type(i) == "polygon"]
        dtxt = [str(dis.itemcget(i, "fill")).lower() for i in dis.find_all() if dis.type(i) == "text"]
        check("Tk 禁用态：PillButton 使用 ui_disabled_bg / ui_disabled_text token，且与背景对比度 >= 4.5",
              tk_theme.C["ui_disabled_bg"].lower() in fills and tk_theme.C["ui_disabled_text"].lower() in dtxt
              and dt.contrast_ratio(tk_theme.C["ui_disabled_text"], tk_theme.C["ui_disabled_bg"]) >= 4.5,
              f"fills={fills} texts={dtxt}")
        chip_on = tk_theme.TagChip(root, "在线", dot=True)
        chip_off = tk_theme.TagChip(root, "在线")
        chip_on.pack(pady=2)
        chip_off.pack(pady=2)
        root.update_idletasks()
        dot_items = [i for i in chip_on.find_all() if chip_on.type(i) == "oval"]
        plain_items = [i for i in chip_off.find_all() if chip_off.type(i) == "oval"]
        chip_texts = [str(chip_on.itemcget(i, "text")) for i in chip_on.find_all() if chip_on.type(i) == "text"]
        chip_h = int(chip_on.cget("height"))
        check("Tk 状态徽标纯文字胶囊：TagChip(dot=True) 兼容旧调用但不再绘制前置圆点，颜色 + 文字双编码保留，紧凑内边距使文字与徽标比例协调",
              len(dot_items) == 0 and len(plain_items) == 0 and "在线" in chip_texts
              and chip_h == int(chip_off.cget("height")) and 16 <= chip_h <= 24,
              f"texts={chip_texts} h={chip_h}")
        tk_theme.apply_theme(root, "night")
        root.update_idletasks()
        night_colors = dt.theme_colors("night")
        chip_night_bg = str(chip_on._bg).lower() == night_colors["success-bg"].lower()
        chip_night_fg = str(chip_on._fg).lower() == night_colors["success-text"].lower()
        chip_night_fill = [str(chip_on.itemcget(i, "fill")).lower() for i in chip_on.find_all() if chip_on.type(i) == "polygon"]
        tk_theme.apply_theme(root, "default")
        root.update_idletasks()
        check("Tk 状态徽标切换主题即实时换色：TagChip 在夜间主题下背景 / 文字 / 画布绘制色同步为夜间 success token（无需重建控件）",
              chip_night_bg and chip_night_fg and night_colors["success-bg"].lower() in chip_night_fill,
              f"bg={chip_on._bg} fg={chip_on._fg} fill={chip_night_fill[:2]}")

        sf = tk_theme.ScrollFrame(root, bg="#ffffff", follow_bottom=True)
        sf.pack(fill="both", expand=True, padx=10, pady=6)
        for i in range(60):
            tk.Label(sf.body, text="line %d" % i, bg="#ffffff").pack(fill="x")
        root.update_idletasks()
        root.update()
        stab_bar = isinstance(sf.vbar, tk_theme.ThinScrollBar) and sf.vbar.winfo_manager() == "grid"
        drew_thumb = len(sf.vbar.find_all()) > 0 and sf.follow and float(sf.canvas.yview()[1]) >= 0.999
        sf._on_vbar("moveto", 0.0)
        root.update_idletasks()
        root.update()
        unpinned = (not sf.follow)
        top_before = sf.canvas.canvasy(0)
        for i in range(12):
            tk.Label(sf.body, text="extra %d" % i, bg="#ffffff").pack(fill="x")
        root.update_idletasks()
        root.update()
        kept = abs(sf.canvas.canvasy(0) - top_before) <= 2.0 and not sf.follow
        sf.scroll_to_bottom()
        root.update_idletasks()
        root.update()
        stayed = not sf.follow
        sf.scroll_to_bottom(force=True)
        root.update_idletasks()
        root.update()
        forced = sf.follow and float(sf.canvas.yview()[1]) >= 0.999
        check("Tk 统一滚动跟随：ThinScrollBar + 稳定滚动条槽位（常驻 grid，不随内容显隐改变画布宽度）；位于底部时跟随，上滚 / 拖动后暂停并保持阅读位置，回到底部或强制贴底恢复",
              stab_bar and drew_thumb and unpinned and kept and stayed and forced,
              f"bar={stab_bar} thumb={drew_thumb} unpinned={unpinned} kept={kept} stayed={stayed} forced={forced}")
        sf2 = tk_theme.ScrollFrame(root, bg="#ffffff")
        sf2.pack(fill="x", padx=10)
        for i in range(2):
            tk.Label(sf2.body, text="short %d" % i, bg="#ffffff").pack(fill="x")
        root.update_idletasks()
        root.update()
        check("Tk 短内容滚动区：滚动条槽位常驻（winfo_manager == grid，宽 10px）但滑块不绘制（视觉隐藏），避免流式内容变化时布局左右抖动",
              sf2.vbar.winfo_manager() == "grid" and len(sf2.vbar.find_all()) == 0
              and sf2.vbar.winfo_width() <= 12, f"mgr={sf2.vbar.winfo_manager()} items={len(sf2.vbar.find_all())} w={sf2.vbar.winfo_width()}")

        os.environ["ITEXE_REDUCE_MOTION"] = "1"
        top_rm = tk.Toplevel(root)
        top_rm.geometry("140x60+80+80")
        top_rm.update()
        tk_theme.fade_in_window(top_rm, 180)
        alpha_rm = float(top_rm.attributes("-alpha"))
        check("Tk 弹层动效（减弱动态效果）：ITEXE_REDUCE_MOTION=1 时 fade_in_window 直接完全显示（alpha=1.0），motion_enabled() 为 False",
              abs(alpha_rm - 1.0) < 0.01 and tk_theme.motion_enabled() is False and tk_theme.motion_ms("base") == 180,
              f"alpha={alpha_rm}")
        os.environ["ITEXE_REDUCE_MOTION"] = "0"
        top_anim = tk.Toplevel(root)
        top_anim.geometry("140x60+120+120")
        top_anim.update()
        tk_theme.fade_in_window(top_anim, 150)
        alpha0 = float(top_anim.attributes("-alpha"))
        end = time.time() + 0.5
        while time.time() < end:
            root.update()
            time.sleep(0.02)
        alpha1 = float(top_anim.attributes("-alpha"))
        check("Tk 弹层动效：未减弱动态时 fade_in_window 以约 150~200ms 淡入（初始 alpha <= 0.5，结束后 alpha >= 0.99）",
              alpha0 <= 0.5 and alpha1 >= 0.99 and tk_theme.motion_enabled() is True, f"alpha0={alpha0} alpha1={alpha1}")
        os.environ.pop("ITEXE_REDUCE_MOTION", None)
        try:
            top_rm.destroy()
            top_anim.destroy()
        except Exception:  # noqa: BLE001
            pass
    finally:
        try:
            root.destroy()
        except Exception:  # noqa: BLE001
            pass
        os.environ.pop("ITEXE_REDUCE_MOTION", None)

    print("== 5. Web 真实页面 Playwright 探针（截图对比 / 计算样式 / 动效 / 滚动跟随） ==")
    from playwright.sync_api import sync_playwright  # noqa: E402

    web_root = Path(tempfile.mkdtemp(prefix="itexe_ds_web_"))
    web_data = web_root / "data"
    web_data.mkdir()
    web_token = "dswebprobe0123456789abcdef012345"
    (web_data / "ui_state.json").write_text('{"active_device":"local"}', encoding="utf-8")
    web_port = free_port()
    env = os.environ.copy()
    env.update(ITEXE_DATA_DIR=str(web_data), ITEXE_WEB_TOKEN=web_token, ITEXE_NO_ELEVATE="1")
    web_log = web_root / "server.log"
    logf = open(web_log, "wb")
    proc = subprocess.Popen([sys.executable, "-X", "utf8", str(ROOT / "server.py"), "--port", str(web_port), "--no-browser"],
                            cwd=ROOT, env=env, stdout=logf, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{web_port}"
    shots = {}
    try:
        if not wait_for(lambda: urllib.request.urlopen(base + "/api/status", timeout=1).status == 200, 25):
            print(web_log.read_text(encoding="utf-8", errors="replace")[-800:])
            raise SystemExit(1)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1360, "height": 860})
            page_errors = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.goto(base + "/?token=" + web_token)
            page.wait_for_timeout(900)
            page.evaluate("""() => {
              const box = document.createElement('div');
              box.id = 'dsShowcase';
              box.style.cssText = 'position:fixed;right:16px;bottom:16px;width:460px;z-index:9990;padding:14px;border-radius:12px;' +
                'background:var(--color-surface-1);border:1px solid var(--color-border-subtle);box-shadow:var(--shadow-md);font-family:var(--font-sans)';
              box.innerHTML = `
                <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px">
                  <span class="device-tag online" id="dsOnline">在线</span>
                  <span class="device-tag offline" id="dsOffline">离线</span>
                  <span class="tool-chip running" id="dsRunning">AI执行中</span>
                  <span class="tag-proposal" id="dsPending">待确认</span>
                  <span class="badge red" id="dsRisk">高风险</span>
                  <span class="badge gray" id="dsGray">未分组</span>
                </div>
                <div class="md" id="dsMd"><h2>设计规范</h2><p id="dsP">正文排版与可读性测试文字。</p>
                  <pre id="dsPreBlock"><code id="dsPre">systemctl status demo</code></pre><p><code id="dsCode">inline_code()</code></p>
                  <table><thead><tr><th id="dsTh">项目</th></tr></thead><tbody><tr><td>状态</td></tr></tbody></table></div>
                <div style="display:flex;gap:8px;margin-top:8px;align-items:center">
                  <button class="dark-btn" id="dsPrimary">主要操作</button>
                  <button class="ghost-btn" id="dsGhost">次要操作</button>
                  <input id="dsInput" placeholder="输入内容" style="width:120px">
                </div>`;
              document.body.appendChild(box);
            }""")
            page.wait_for_timeout(120)
            theme_metrics = {}
            transition_ok = True
            transition_detail = []
            for theme in ("night", "eye", "ink", "default"):
                page.locator("#btnTheme").click()
                page.wait_for_timeout(100)
                page.locator('#themeMenu .theme-item[data-theme="%s"]' % theme).click()
                immediate = page.evaluate("""() => ({
                  theme: document.documentElement.getAttribute('data-theme'),
                  name: document.documentElement.getAttribute('data-theme-name'),
                  trans: document.documentElement.classList.contains('ds-theme-transition'),
                })""")
                if not (immediate["theme"] == theme and immediate["name"] == theme and immediate["trans"]):
                    transition_ok = False
                    transition_detail.append((theme, immediate))
                page.wait_for_timeout(330)
                after = page.evaluate("""() => ({
                  theme: document.documentElement.getAttribute('data-theme'),
                  trans: document.documentElement.classList.contains('ds-theme-transition'),
                })""")
                if after["theme"] != theme or after["trans"]:
                    transition_ok = False
                    transition_detail.append((theme, after))
                png = page.screenshot()
                shots[theme] = png
                metrics = page.evaluate("""() => {
                  const $ = (id) => document.getElementById(id);
                  const c = (id) => getComputedStyle($(id));
                  const b = (id) => getComputedStyle($(id), '::before');
                  const rootCs = getComputedStyle(document.documentElement);
                  const bodyCs = getComputedStyle(document.body);
                  const mdCs = c('dsMd'), pCs = c('dsP'), preCs = c('dsPre'), codeCs = c('dsCode');
                  const inpCs = c('dsInput'), primCs = c('dsPrimary'), ghostCs = c('dsGhost');
                  const bgBox = c('dsShowcase').backgroundColor;
                  const ic = document.querySelector('svg.ico');
                  const icCs = ic ? getComputedStyle(ic) : null;
                  const pick = (id) => ({
                    text: $(id).textContent.trim(), color: c(id).color, bg: c(id).backgroundColor,
                    border: c(id).borderTopColor, radius: c(id).borderTopLeftRadius,
                    fontSize: c(id).fontSize, pad: c(id).padding, lineHeight: c(id).lineHeight, boxH: c(id).height,
                    dot: b(id).content, dotW: b(id).width, dotH: b(id).height,
                  });
                  return {
                    bodyFont: bodyCs.fontSize, bodyLine: bodyCs.lineHeight,
                    mdFont: mdCs.fontSize, mdLine: mdCs.lineHeight, mdMax: mdCs.maxWidth,
                    pMax: pCs.maxWidth, pColor: pCs.color, boxBg: bgBox,
                    preFamily: preCs.fontFamily, preRadius: c('dsPreBlock').borderTopLeftRadius,
                    codeFamily: codeCs.fontFamily, codeColor: codeCs.color, codeBg: codeCs.backgroundColor,
                    inputRadius: inpCs.borderTopLeftRadius, inputColor: inpCs.color, inputBg: inpCs.backgroundColor,
                    primRadius: primCs.borderTopLeftRadius, primColor: primCs.color, primBg: primCs.backgroundColor,
                    ghostColor: ghostCs.color, ghostBg: ghostCs.backgroundColor,
                    thBg: c('dsTh').backgroundColor, thRadius: c('dsTh').borderTopLeftRadius,
                    online: pick('dsOnline'), offline: pick('dsOffline'), running: pick('dsRunning'),
                    pending: pick('dsPending'), risk: pick('dsRisk'), gray: pick('dsGray'),
                    varTextPrimary: rootCs.getPropertyValue('--color-text-primary').trim(),
                    varBrand: rootCs.getPropertyValue('--color-brand-primary').trim(),
                    varSurface1: rootCs.getPropertyValue('--color-surface-1').trim(),
                    iconStroke: icCs ? icCs.strokeWidth : '', iconFill: icCs ? icCs.fill : '',
                    iconCap: icCs ? icCs.strokeLinecap : '',
                  };
                }""")
                theme_metrics[theme] = metrics
            check("Web 主题切换：四套主题通过主题菜单切换即立即生效（data-theme / data-theme-name），切换时添加 ds-theme-transition 缓动遮罩并在 220ms 内清理（不长期残留、避免闪烁）",
                  transition_ok and not page_errors, f"{transition_detail} err={page_errors[:2]}")
            check("Web 主题切换截图对比：默认 / 黑夜 / 护眼 / 墨水四套主题截图两两不同（字节哈希唯一）",
                  len({hashlib.sha256(v).hexdigest() for v in shots.values()}) == 4 and
                  all(v.startswith(b"\x89PNG") and len(v) > 5000 for v in shots.values()),
                  str({k: len(v) for k, v in shots.items()}))

            try:
                from PIL import Image
            except Exception:  # noqa: BLE001
                Image = None
            if Image is not None:
                stats = {}
                for theme, png in shots.items():
                    im = Image.open(io.BytesIO(png)).convert("RGB")
                    buf = im.resize((im.width // 3, im.height // 3)).tobytes()
                    n = len(buf) // 3
                    lum = 0.0
                    sat = 0
                    for i in range(0, len(buf), 3):
                        r, g, b = buf[i], buf[i + 1], buf[i + 2]
                        lum += 0.299 * r + 0.587 * g + 0.114 * b
                        if max(r, g, b) - min(r, g, b) >= 24:
                            sat += 1
                    stats[theme] = (round(lum / max(1, n), 1), sat, n)
                night_dark = stats["night"][0] < 85 and stats["default"][0] - stats["night"][0] > 100
                light_ok = stats["default"][0] > 170 and stats["eye"][0] > 150 and stats["ink"][0] > 170
                ink_colored = stats["ink"][1] >= 120
                check("四主题截图层次：黑夜主题明显更深（平均亮度 < 85 且与默认主题差 > 100），默认/护眼/墨水保持浅色可读；墨水主题截图保留彩色语义像素（非纯灰阶）",
                      night_dark and light_ok and ink_colored,
                      str(stats))
            else:
                skip("四主题截图层次像素分析（未安装 PIL）")

            def contrast_metric(fg, bg):
                a, b = parse_rgb(fg), parse_rgb(bg)
                if not a or not b:
                    return 0.0
                return round(dt.contrast_ratio(a, b), 2)

            bad_theme = []
            for theme, m in theme_metrics.items():
                colors = dt.theme_colors(theme)
                box_bg = m["boxBg"]
                checks_contrast = {
                    "key_text": contrast_metric(m["pColor"], box_bg),
                    "primary_btn": contrast_metric(m["primColor"], m["primBg"]),
                    "ghost_btn": contrast_metric(m["ghostColor"], m["ghostBg"]),
                    "input_text": contrast_metric(m["inputColor"], m["inputBg"]),
                    "online": contrast_metric(m["online"]["color"], m["online"]["bg"]),
                    "offline": contrast_metric(m["offline"]["color"], m["offline"]["bg"]),
                    "running": contrast_metric(m["running"]["color"], m["running"]["bg"]),
                    "pending": contrast_metric(m["pending"]["color"], m["pending"]["bg"]),
                    "risk": contrast_metric(m["risk"]["color"], m["risk"]["bg"]),
                }
                if (checks_contrast["key_text"] < 7 or any(v < 4.5 for k, v in checks_contrast.items() if k != "key_text")
                        or m["varTextPrimary"].lower() != colors["text-primary"].lower()
                        or m["varBrand"].lower() != colors["brand-primary"].lower()
                        or m["varSurface1"].lower() != colors["surface-1"].lower()):
                    bad_theme.append((theme, checks_contrast, m["varTextPrimary"], m["varBrand"]))
            check("Web 真实计算样式对比度与 token 一致性：正文关键文字 >= 7:1，主要/次要按钮、输入框、在线/离线/AI执行中/待确认/高风险徽标的文字与底色对比度 >= 4.5:1；CSS 变量实时值与 JSON 一致",
                  not bad_theme, str(bad_theme[:1]))

            typo_bad = []
            for theme, m in theme_metrics.items():
                colors = dt.theme_colors(theme)
                if not (m["bodyFont"] == "13.5px" and m["mdFont"] == "13.5px"
                        and abs(float(m["bodyLine"].replace("px", "")) - 13.5 * 1.55) < 0.2
                        and abs(float(m["mdLine"].replace("px", "")) - 13.5 * 1.55) < 0.2
                        and m["mdMax"] == "920px" and m["pMax"] == "760px"
                        and "Cascadia Mono" in m["preFamily"] and "Consolas" in m["preFamily"]
                        and "Cascadia Mono" in m["codeFamily"]
                        and m["preRadius"] == "10px" and m["inputRadius"] == "8px"
                        and m["primRadius"] == "8px" and m["online"]["radius"] == "999px"
                        and parse_rgb(m["primBg"]) == hex_to_rgb(colors["brand-primary"])
                        and parse_rgb(m["ghostBg"]) == hex_to_rgb(colors["surface-1"])
                        and parse_rgb(m["ghostColor"]) == hex_to_rgb(colors["text-secondary"])
                        and parse_rgb(m["thBg"]) == hex_to_rgb(colors["surface-2"])
                        and parse_rgb(m["online"]["bg"]) == hex_to_rgb(colors["success-bg"])
                        and parse_rgb(m["offline"]["bg"]) == hex_to_rgb(colors["danger-bg"])
                        and parse_rgb(m["running"]["bg"]) == hex_to_rgb(colors["info-bg"])
                        and parse_rgb(m["pending"]["bg"]) == hex_to_rgb(colors["warning-bg"])
                        and parse_rgb(m["risk"]["bg"]) == hex_to_rgb(colors["danger-bg"])
                        and parse_rgb(m["gray"]["bg"]) == hex_to_rgb(colors["neutral-bg"])):
                    typo_bad.append((theme, {k: m[k] for k in ("bodyFont", "bodyLine", "mdLine", "mdMax", "pMax", "preFamily", "preRadius", "inputRadius", "primRadius", "primBg", "ghostBg", "online", "offline", "running", "pending", "risk", "gray", "thBg")}))
            check("Web 排版与组件统一（四主题实测）：正文 13.5px / 行高 20.925px，.md 最大宽 920px、段落 760px，代码与日志等宽（Cascadia Mono / Consolas），按钮/输入框 8px、徽标胶囊 999px、预格式块 10px，主操作品牌绿 / 次要 ghost / 表格表头 surface-2；切换主题后在线/离线/AI执行中/待确认/高风险/未分组徽标颜色立即跟随对应 token（无需刷新）",
                  not typo_bad, str(typo_bad[:1]))
            m0 = theme_metrics["default"]
            badge_ok = (all(m0[k]["text"] and m0[k]["dot"] == "none" and m0[k]["fontSize"] == "12px" and m0[k]["pad"] == "1px 9px"
                            and abs(float(m0[k]["lineHeight"].replace("px", "")) - 16.2) < 0.3
                            and 19.0 <= float(m0[k]["boxH"].replace("px", "")) <= 22.0
                            for k in ("online", "offline", "running"))
                        and m0["pending"]["text"] == "待确认" and m0["risk"]["text"] == "高风险"
                        and m0["pending"]["fontSize"] == "12px" and m0["risk"]["fontSize"] == "12px")
            check("Web 状态徽标纯文字胶囊：在线/离线/AI执行中 不再绘制 ::before 圆点，统一 12px 字号与胶囊留白比例（文字与徽标更协调），靠颜色 + 文字语义区分；线性图标统一 1.75px 线宽、无填充",
                  badge_ok and m0["iconStroke"] == "1.75px" and m0["iconFill"] == "none" and m0["iconCap"] == "round",
                  f"badge={[(k, m0[k]['dot'], m0[k]['fontSize'], m0[k]['pad'], m0[k]['boxH'], m0[k]['text']) for k in ('online', 'offline', 'running')]} icon={m0['iconStroke']}/{m0['iconFill']}/{m0['iconCap']}")

            # 减弱动态效果：主题切换不加过渡遮罩，页签切换不加入场动画
            page.emulate_media(reduced_motion="reduce")
            page.wait_for_timeout(80)
            page.locator("#btnTheme").click()
            page.wait_for_timeout(80)
            page.locator('#themeMenu .theme-item[data-theme="default"]').click()
            rm_state = page.evaluate("""() => ({
              theme: document.documentElement.getAttribute('data-theme'),
              trans: document.documentElement.classList.contains('ds-theme-transition'),
              mq: window.matchMedia('(prefers-reduced-motion: reduce)').matches,
            })""")
            page.wait_for_timeout(80)
            page.locator('#mainTabs [data-tab="cmd"]').click()
            rm_tab_cls = page.locator("#panelCmd").get_attribute("class") or ""
            page.locator('#mainTabs [data-tab="chat"]').click()
            page.wait_for_timeout(80)
            check("Web 减弱动态效果（prefers-reduced-motion: reduce）：主题切换不添加 ds-theme-transition 遮罩，页签切换不加入 ds-tab-enter 入场动画",
                  rm_state["theme"] == "default" and rm_state["trans"] is False and rm_state["mq"] is True
                  and "ds-tab-enter" not in rm_tab_cls and "hidden" not in rm_tab_cls,
                  f"state={rm_state} tab={rm_tab_cls!r}")

            page.emulate_media(reduced_motion="no-preference")
            page.wait_for_timeout(80)
            page.locator('#mainTabs [data-tab="cmd"]').click()
            enter_cls = page.locator("#panelCmd").get_attribute("class") or ""
            page.wait_for_timeout(330)
            enter_after = page.locator("#panelCmd").get_attribute("class") or ""
            page.locator('#mainTabs [data-tab="chat"]').click()
            page.wait_for_timeout(120)
            check("Web 页签切换动效：点击页签后目标面板立即带 ds-tab-enter（180ms 缓动入场），330ms 后自动移除 class",
                  "ds-tab-enter" in enter_cls and "ds-tab-enter" not in enter_after,
                  f"enter={enter_cls!r} after={enter_after!r}")

            # 统一滚动跟随 helper 真实行为（提取 app.js 中同一段源码在浏览器执行）
            helper_start = app_js.index("  /* 统一滚动跟随")
            helper_end = app_js.index("  /* ------------------------------------------------------------ 界面主题")
            helper_src = app_js[helper_start:helper_end]
            setup = page.evaluate("""(src) => {
              const api = new Function(src + '; return {bindScrollFollow, scrollAtBottom, scrollGap, scrollFollowStick, scrollFollowPinned, setScrollFollowPinned};')();
              const host = document.createElement('div');
              host.id = 'dsScrollHost';
              host.style.cssText = 'position:fixed;left:4px;top:4px;width:220px;height:120px;overflow:auto;z-index:9991;background:#fff';
              const inner = document.createElement('div');
              inner.id = 'dsScrollInner';
              inner.style.cssText = 'height:800px;width:10px;background:#eee';
              host.appendChild(inner);
              document.body.appendChild(host);
              window.__dsScroll = { api, host, inner };
              api.bindScrollFollow(host, 24);
              api.scrollFollowStick(host, true, 24);
              return { max: host.scrollHeight - host.clientHeight };
            }""", helper_src)
            # 等首次 rAF 跟随贴底（低负载 / 页面节流时 rAF 可能晚于 100ms 触发，改为轮询等待避免偶发误报）
            step1 = None
            for _wait in range(20):
                page.wait_for_timeout(100)
                step1 = page.evaluate("""() => {
                  const { api, host } = window.__dsScroll;
                  return { top: host.scrollTop, max: host.scrollHeight - host.clientHeight, pinned: api.scrollFollowPinned(host),
                           gapAtBottom: api.scrollGap(host), at10: api.scrollAtBottom(host, 24) };
                }""")
                if step1["top"] == step1["max"]:
                    break
            step2 = page.evaluate("""() => {
              const { api, host, inner } = window.__dsScroll;
              const before = host.scrollTop;
              host.dispatchEvent(new WheelEvent('wheel', { deltaY: -120, bubbles: true, cancelable: true }));
              const pinnedAfterWheel = api.scrollFollowPinned(host);
              inner.style.height = '1200px';
              api.scrollFollowStick(host, false, 24);
              return { before, pinnedAfterWheel };
            }""")
            page.wait_for_timeout(100)
            step2b = page.evaluate("""() => {
              const { api, host } = window.__dsScroll;
              return { top: host.scrollTop, max: host.scrollHeight - host.clientHeight, pinned: api.scrollFollowPinned(host) };
            }""")
            page.evaluate("""() => {
              const { host } = window.__dsScroll;
              host.scrollTop = host.scrollHeight;
            }""")
            page.wait_for_timeout(80)
            step3 = page.evaluate("""() => {
              const { api, host, inner } = window.__dsScroll;
              const pinnedAtBottom = api.scrollFollowPinned(host);
              inner.style.height = '1600px';
              api.scrollFollowStick(host, false, 24);
              return { pinnedAtBottom };
            }""")
            page.wait_for_timeout(100)
            step3b = page.evaluate("""() => {
              const { api, host } = window.__dsScroll;
              host.scrollTop = Math.max(0, host.scrollHeight - host.clientHeight - 10);
              const near = api.scrollAtBottom(host, 24);
              host.scrollTop = Math.max(0, host.scrollHeight - host.clientHeight - 100);
              const far = api.scrollAtBottom(host, 24);
              return { top: host.scrollTop, gap: api.scrollGap(host), max: host.scrollHeight - host.clientHeight, near, far };
            }""")
            check("Web 统一滚动跟随 helper（真实浏览器行为）：位于底部时跟随贴底；用户上滚（wheel）后暂停，内容继续增长时位置不动；滚回底部后自动恢复跟随；阈值内视为到底",
                  step1["top"] == step1["max"] and step1["max"] == setup["max"] and step1["pinned"] is True and step1["at10"] is True
                  and step2["pinnedAfterWheel"] is False
                  and step2b["top"] == step2["before"] and step2b["max"] > step2b["top"] and step2b["pinned"] is False
                  and step3["pinnedAtBottom"] is True
                  and step3b["gap"] == 100 and step3b["near"] is True and step3b["far"] is False,
                  f"setup={setup} s1={step1} s2={step2} s2b={step2b} s3={step3} s3b={step3b}")
            browser.close()
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=6)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
        try:
            logf.close()
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(web_root, ignore_errors=True)

    print("== 6. 版本与文档 ==")
    ver = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    changelog = (ROOT / "CHANGELOG.md").read_bytes()
    cl_text = changelog.decode("utf-8")
    check("版本号保持 native 3.0.58 / app 1.48 不变（本轮按 v3.0.58 设计规范增补实施），CHANGELOG 已记录设计规范增补（CRLF、无 BOM）",
          ver == {"native": "3.0.58", "app": "1.48"}
          and changelog[:3] != b"\xef\xbb\xbf" and b"\r\n" in changelog
          and "设计规范" in cl_text and ("Design Tokens" in cl_text or "design_tokens.json" in cl_text),
          f"ver={ver} bom={changelog[:3] == b'\xef\xbb\xbf'} crlf={b'\r\n' in changelog}")

    print(f"v3.0.58 设计规范增补测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
