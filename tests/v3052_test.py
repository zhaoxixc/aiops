"""v3.0.52 回归测试：对话输出与滚动重绘修复（原生 / Tk / Web 三端同步）。

覆盖：
- 版本号同步（native 3.0.52 / app 1.42，保留 v3.0.51 / v1.41 等历史文档）；
- 原生 Feed.cs：WM_PAINT 前同步叠加卡片、非客户区滚动条拖动 / 滚轮 / 键盘 / EM_SCROLL 等滚动消息、
  滚动位置 / 宽高 / 缩放缓存、WM_SETREDRAW 合并绘制、RegressionDialogs v3.0.52 滚动重绘同步断言与 PASS 行；
  代码卡片大字模式占位段落高度按缩放还原；
- Web / WebView2：移除 content-visibility / contain-intrinsic-size 离屏优化与 smooth 滚动，增加底部跟随状态、
  用户上滚 / 拖动滚动条后暂停自动回底、发送消息 / 恢复历史恢复跟随；
- Tk：ScrollFrame 跟随状态与像素级滚动位置保持、MarkdownText 表格行高差量公式（并实际创建 Tk 控件验证
  表格下方不再大块空白、内容完整可见、滚动跟随探针行为）；
- C# 5 语法约束、禁用词、缺字风险字符与文件编码检查。

用法: python tests/v3052_test.py
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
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


def missing(src, keys):
    return [k for k in keys if k not in src]


def present(src, keys):
    return [k for k in keys if k in src]


def main():
    print("== 1. 版本号与文档记录 ==")
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    app_init = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    version_sync = (ROOT / "tools" / "version_sync.py").read_text(encoding="utf-8")
    build_native = (ROOT / "tools" / "build_native.py").read_text(encoding="utf-8-sig")
    readme = ((ROOT / "README.md").read_text(encoding="utf-8") + "\n" + (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    usage_txt = (ROOT / "dist" / "使用说明.txt").read_text(encoding="utf-8")
    handoff = (ROOT / "HANDOFF_v3.0.52.md").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.55 / app 1.45，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync
          and __import__("app").__version__ == "1.48",
          str(version))
    check("文档记录 v3.0.52 / v1.42 对话输出与滚动重绘修复并保留 v3.0.51 / v1.41 历史记录",
          all(k in build_native for k in ("对话输出与滚动重绘修复（v3.0.52",
                                          "原生 v3.0.52", "桌面版 v1.42",
                                          "运行数据维护弹窗布局整理与按钮功能校验、客户端开机自启（v3.0.51",
                                          "原生 v3.0.51", "桌面版 v1.41"))
          and all(k in readme for k in ("v3.0.52", "Setup-3.0.52.exe", "v1.42", "content-visibility",
                                        "WM_PAINT", "WM_SETREDRAW", "### v3.0.52 原生管理端安装版",
                                        "### v3.0.51 原生管理端安装版", "最新版为 v3.0.52",
                                        "Setup-3.0.51.exe", "v1.41"))
          and all(k in usage_txt for k in ("v1.42 更新", "v3.0.52", "content-visibility", "WM_PAINT",
                                           "v1.41 更新", "v3.0.51"))
          and "Handoff 文档：Windows AI助手 v3.0.52 / v1.42" in handoff
          and "TOTAL" in handoff,
          "docs missing")

    print("== 2. 原生 Feed.cs / TableCard.cs：滚动重绘同步与合并绘制 ==")
    feed_src = (ROOT / "windows_native" / "Feed.cs").read_text(encoding="utf-8")
    card_src = (ROOT / "windows_native" / "TableCard.cs").read_text(encoding="utf-8")
    feed_missing = missing(feed_src, (
        "private const int WM_PAINT = 0x000F, WM_SIZE = 0x0005, WM_SETREDRAW = 0x000B, WM_NCPAINT = 0x0085;",
        "private const int WM_NCMOUSEMOVE = 0x00A0, WM_NCLBUTTONDOWN = 0x00A1, WM_NCLBUTTONUP = 0x00A2, WM_NCLBUTTONDBLCLK = 0x00A3, WM_NCMOUSELEAVE = 0x02A2;",
        "private const int EM_SCROLL = 0x00B5, EM_LINESCROLL = 0x00B6, EM_SCROLLCARET = 0x00B7;",
        "if (m.Msg == WM_PAINT && overlays.Count > 0) paintMoved = PositionOverlays();",
        "protected override void OnHandleCreated(EventArgs e) { base.OnHandleCreated(e); overlayDirty = true; PositionOverlays(); }",
        "private bool PositionOverlays()",
        "if (!overlayDirty && scroll.X == lastScrollX && scroll.Y == lastScrollY && left == lastLeft",
        "private void BeginFeedUpdate()",
        "SendMessage(Handle, WM_SETREDRAW, IntPtr.Zero, IntPtr.Zero);",
        "SendMessage(Handle, WM_SETREDRAW, new IntPtr(1), IntPtr.Zero);",
        "internal int OverlayViewCount { get { return overlays.Count; } }",
        "internal Point OverlayAnchorAt(int index)",
        "if (view.Visible != onScreen) view.Visible = onScreen;",
        # v3.0.48 锚点保持
        "private void RaiseOverlays()",
        "PositionOverlays();\n            RaiseOverlays();",
        "if (pending.Count > 0) RaiseOverlays();",
    ))
    feed_absent = present(feed_src, (
        "if (m.Msg == 0x115 || m.Msg == 0x20A || m.Msg == 0x100 || m.Msg == 0x101 || m.Msg == 0x5 || m.Msg == 0xB6 || m.Msg == 0xB7) NotifyScroll();",
    ))
    check("Feed.cs（v3.0.52）：绘制前同步叠加卡片、覆盖滚动条拖动 / EM_SCROLL / 滚轮 / 键盘 / 重绘路径、滚动缓存与 WM_SETREDRAW 合并绘制，保留 v3.0.48 锚点",
          not feed_missing and not feed_absent, f"missing={feed_missing} absent={feed_absent}")
    check("TableCard.cs（v3.0.52）：代码卡片占位段落高度按大字缩放还原，避免占位被重复放大",
          "float baseHeight = zoom > 0.001f ? Height / zoom : Height;" in card_src
          and "return (int)Math.Round(baseHeight * 1440.0 / (dpiValue <= 0 ? 96f : dpiValue));" in card_src,
          "CodeCard.PlaceholderTwips missing")

    print("== 3. 原生回归 RegressionDialogs.cs：v3.0.52 断言与旧 PASS 行 ==")
    reg = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")
    reg_missing = missing(reg, (
        "private struct FeedScrollPoint { internal int X, Y; }",
        "private static extern IntPtr SendFeedMessage(IntPtr hwnd, int msg, IntPtr wParam, ref FeedScrollPoint point);",
        "SendFeedMessage(feed.Handle, 0x04dd, IntPtr.Zero, ref topPos);",
        "SendFeedMessage(feed.Handle, 0x04de, IntPtr.Zero, ref targetPos);",
        "feed.Refresh();",
        "Control view = feed.OverlayViewAt(i);",
        "Point anchor = feed.OverlayAnchorAt(i);",
        "view.Top == expectedTop",
        "zoomProbe.PlaceholderTwips(96f)",
        "PASS 对话滚动重绘同步（v3.0.52）",
        "PASS 对话表格与代码卡片层级修复（v3.0.48）",
        "PASS 表格自适应：两列术语表自然列宽不换行，宽表横向滚动，大字缩放/滚动/清屏同步",
        "PASS 对话 Markdown 排版：标题/引用/列表/分隔线/代码卡片（语言标签与复制）",
        "PASS 运行数据维护弹窗布局（v3.0.51）",
    ))
    check("RegressionDialogs.cs（v3.0.52）：模拟未挂钩滚动 + 重绘后校验所有叠加卡片对齐占位段落、代码卡片大字占位换算与 PASS 行，旧 PASS 行保留",
          not reg_missing, f"missing={reg_missing}")

    print("== 4. Web / WebView2：移除离屏占位渲染并增加底部跟随保护 ==")
    web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    web_missing = missing(web_app, (
        "let feedPinned = true;",
        "let feedUserScrolling = false;",
        "function feedAtBottom() {",
        "return !feed || (feed.scrollHeight - feed.scrollTop - feed.clientHeight) <= 72;",
        "function scrollFeed(force) {",
        "if (force === true) feedPinned = true;",
        "if (!feedPinned) return;",
        "if (!feed || !feedPinned) return;",
        "function initFeedScrollFollow() {",
        "feed.addEventListener('scroll', () => {",
        "if (feedUserScrolling && !atBottom) { feedPinned = false; return; }",
        "if (atBottom) feedPinned = true;",
        "feed.addEventListener('wheel', (e) => {",
        "if (e.deltaY < 0) {",
        "if (e.pointerType === 'touch' || e.target === feed) feedUserScrolling = true;",
        "feed.addEventListener('keydown', (e) => {",
        "scrollFeed(true);",
        "initFeedScrollFollow();",
    ))
    web_absent = present(web_app + web_css, (
        "prepareLongMarkdown", "md-offscreen", "containIntrinsicBlockSize", "content-visibility",
        "contain-intrinsic-size", "scroll-behavior: smooth", "feedPinned = feedAtBottom();",
    ))
    css_missing = missing(web_css, (
        ".feed { flex: 1; overflow-y: auto; padding: 22px 28px 10px; scroll-behavior: auto; }",
        ".md-table-wrap { overflow-x: auto; margin: 10px 0; border: 1px solid var(--border); border-radius: 10px; }",
    ))
    node = shutil.which("node")
    js_ok = True
    js_note = "node unavailable"
    if node:
        rr = subprocess.run([node, "--check", str(ROOT / "web" / "app.js")], cwd=ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        js_ok = rr.returncode == 0
        js_note = rr.stdout.decode("utf-8", "replace")[-400:]
    check("Web / WebView2（v3.0.52）：移除 content-visibility / contain-intrinsic-size / smooth 滚动与 prepareLongMarkdown，"
          "stream/历史渲染不再写入离屏占位；自动滚动仅在底部跟随，用户上滚后暂停",
          not web_missing and not web_absent and not css_missing and js_ok,
          f"missing={web_missing} absent={web_absent} css={css_missing} js={js_note}")

    print("== 5. Tk：ScrollFrame 跟随 / 像素保持与 MarkdownText 表格高度 ==")
    tk_theme = (ROOT / "app" / "desktop" / "theme.py").read_text(encoding="utf-8")
    tk_md = (ROOT / "app" / "desktop" / "markdown_view.py").read_text(encoding="utf-8")
    tk_ctrl = (ROOT / "app" / "desktop" / "controller.py").read_text(encoding="utf-8")
    tk_missing = missing(tk_theme + tk_md + tk_ctrl, (
        "self.follow = True",
        "def _at_bottom(self) -> bool:",
        "def _on_vbar(self, *args):",
        "self.follow = self._at_bottom()",
        "def scroll_to_bottom(self, force: bool = False):",
        "if self.follow_bottom and not force and not self.follow:",
        "if self.follow_bottom and bounds and self.follow:",
        "self.feed_scroll = ScrollFrame(panel, bg=C[\"bg\"], follow_bottom=True)",
        "self.canvas.yview_moveto(1.0)",
        "offset = max(0.0, min(float(total), old_top - bounds[1]))",
        "w._scroll_owner.follow = w._scroll_owner._at_bottom()",
        "self.feed_scroll.follow = True",
        "_TABLE_PADY = 4",
        "spacing1 = int(float(self.cget(\"spacing1\") or 0))",
        "extra_px += max(0, int(wh) + self._TABLE_PADY * 2 + spacing1 + spacing3 - line_h)",
        "self.configure(height=max(1, text_lines + extra + 1))",
    ))
    check("Tk（v3.0.52）：ScrollFrame 跟随状态 / 滚动条与滚轮上滚暂停回底 / 上翻时按像素保持位置；MarkdownText 表格高度公式与发送消息重置跟随",
          not tk_missing, f"missing={tk_missing}")

    import tkinter as tk
    root = tk.Tk()
    root.geometry("760x950+40+40")
    try:
        from app.desktop.markdown_view import MarkdownText
        from app.desktop.theme import ScrollFrame

        md_text = ("上面一行\n\n| 检查项 | 结果 |\n| --- | --- |\n| 内存 | 16 GB / 使用 42% |\n"
                   "| 磁盘 | C: 可用 28 GB |\n| 网络 | 连通 正常 |\n\n表格下方说明段落。\n\n第二张表：\n\n"
                   "| 项目 | 状态 | 备注 |\n| --- | --- | --- |\n| 服务 | 正常 | 运行中 |\n"
                   "| 磁盘 | 警告 | 剩余空间偏低 |\n\n结尾段落。")
        holder = tk.Frame(root, bg="#f7f9f8")
        holder.pack(fill="x")
        md = MarkdownText(holder, base_size=10, bg="#f7f9f8")
        md.pack(fill="x", padx=(36, 8), pady=2)
        md.render(md_text)
        for _ in range(8):
            root.update_idletasks()
            root.update()
        line_h = max(12, __import__("tkinter.font", fromlist=["font"]).Font(root=root, font=md.cget("font")).metrics("linespace") + 6)
        last = md.dlineinfo("end-2c")
        yview = md.yview()
        gap = md.winfo_reqheight() - (last[1] + last[3]) if last else 9999
        check("Tk MarkdownText（v3.0.52）：含两张 Markdown 表格时可完整显示（yview 到底），表格下方不再多预留超过 2 行的大块空白",
              bool(last) and float(yview[1]) >= 0.999 and 0 <= gap <= line_h * 2 and len(md._windows) == 2,
              f"yview={yview} last={last} gap={gap} line_h={line_h} height={md.winfo_reqheight()} windows={len(md._windows)}")
        md.destroy()
        holder.destroy()

        sf = ScrollFrame(root, bg="white", follow_bottom=True)
        sf.pack(fill="both", expand=True)
        for i in range(60):
            tk.Label(sf.body, text="line %d" % i, bg="white").pack(fill="x")
        root.update_idletasks()
        root.update()
        initial_bottom = float(sf.canvas.yview()[1]) >= 0.999 and sf.follow
        sf._on_vbar("moveto", 0.2)
        root.update_idletasks()
        root.update()
        user_unpinned = (not sf.follow) and sf.canvas.canvasy(0) > 0
        top_before = sf.canvas.canvasy(0)
        for i in range(20):
            tk.Label(sf.body, text="extra %d" % i, bg="white").pack(fill="x")
        root.update_idletasks()
        root.update()
        top_after = sf.canvas.canvasy(0)
        sf.scroll_to_bottom()
        root.update_idletasks()
        root.update()
        skipped = abs(sf.canvas.canvasy(0) - top_before) <= 1.0 and not sf.follow
        sf.scroll_to_bottom(force=True)
        root.update_idletasks()
        root.update()
        forced = float(sf.canvas.yview()[1]) >= 0.999 and sf.follow
        check("Tk ScrollFrame（v3.0.52）：初始跟随到底；滚动条上拖后暂停跟随，内容增长按像素保持阅读位置；scroll_to_bottom 尊重跟随状态，force 可强制回底",
              initial_bottom and user_unpinned and abs(top_after - top_before) <= 1.0 and skipped and forced,
              f"init={initial_bottom} unpin={user_unpinned} before={top_before} after={top_after} skipped={skipped} forced={forced}")
    finally:
        try:
            root.destroy()
        except Exception:  # noqa: BLE001
            pass

    print("== 6. C# 5 语法约束 / 禁用词 / 缺字字符 / 文件编码 ==")
    changed_cs = {"Feed.cs": feed_src, "TableCard.cs": card_src, "RegressionDialogs.cs": reg}
    cs_tokens = ("?.", "nameof(", "out var", "out _")
    bad_tokens = {name: [t for t in cs_tokens if t in src] for name, src in changed_cs.items()}
    if re.search(r'(?<![@*)\\])\$"', feed_src):
        bad_tokens.setdefault("Feed.cs", []).append('$"')
    bad_tokens = {k: v for k, v in bad_tokens.items() if v}
    check("v3.0.52 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）",
          not bad_tokens, str(bad_tokens))

    changed = (
        "version.json", "app/__init__.py", "tools/version_sync.py", "tools/build_native.py",
        "windows_native/Feed.cs", "windows_native/TableCard.cs", "windows_native/RegressionDialogs.cs",
        "web/app.js", "web/styles.css",
        "app/desktop/theme.py", "app/desktop/markdown_view.py", "app/desktop/controller.py",
        "tests/v3052_test.py", "tests/v3051_test.py", "tests/v3050_test.py", "tests/v3049_test.py",
        "tests/v3048_test.py", "tests/v3047_test.py", "tests/v3046_test.py", "tests/v3045_test.py",
        "tests/v3044_test.py", "tests/v3043_test.py", "tests/v3042_test.py",
        "README.md", "dist/使用说明.txt", "HANDOFF_v3.0.52.md",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = []
    for rel in changed:
        raw = (ROOT / rel).read_bytes()
        text = raw.decode("utf-8-sig")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("v3.0.52 改动文件无禁用词「\u540c\u4e8b」与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）",
          not bad, str(bad))

    crlf_docs = ("README.md", "dist/使用说明.txt", "HANDOFF_v3.0.52.md")
    lf_files = [rel for rel in changed if rel not in crlf_docs + ("tools/build_native.py",)]
    enc_bad = []
    for rel in lf_files:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" in raw:
            enc_bad.append(rel)
    for rel in crlf_docs:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw or raw.replace(b"\r\n", b"").count(b"\n"):
            enc_bad.append(rel)
    raw_bn = (ROOT / "tools" / "build_native.py").read_bytes()
    if not raw_bn.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw_bn or raw_bn.replace(b"\r\n", b"").count(b"\n"):
        enc_bad.append("tools/build_native.py")
    check("v3.0.52 改动源码 / 测试 UTF-8 无 BOM + LF，README / 使用说明 / HANDOFF 无 BOM + CRLF，build_native.py BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.52 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
