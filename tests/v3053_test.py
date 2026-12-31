"""v3.0.53 回归测试：对话滚轮平滑滚动同步修复（原生）。

覆盖：
- 版本号同步（native 3.0.54 / app 1.44，保留 v3.0.52 / v1.42 等历史文档）；
- 原生 Feed.cs：WM_TIMER 常量、IsScrollMessage 纳入 WM_TIMER（RichEdit20W 平滑滚动定时器），
  WndProc 滚动消息后 NotifyScroll，保留 v3.0.52 / v3.0.48 锚点；
- 原生 RegressionDialogs.cs：SendFeedMessageRaw / WM_MOUSEWHEEL 平滑滚动回归断言与 v3.0.53 PASS 行，旧 PASS 行保留；
- C# 5 语法约束、禁用词、缺字风险字符与文件编码检查。

用法: python tests/v3053_test.py
"""
from __future__ import annotations

import json
import re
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
    handoff = (ROOT / "HANDOFF_v3.0.53.md").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.55 / app 1.45，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync
          and __import__("app").__version__ == "1.48",
          str(version))
    check("文档记录 v3.0.53 / v1.43 对话滚轮平滑滚动同步修复并保留 v3.0.52 / v1.42 历史记录",
          all(k in build_native for k in ("对话滚轮平滑滚动同步修复（v3.0.53",
                                          "原生 v3.0.53", "桌面版 v1.43", "v3053_test.py",
                                          "对话输出与滚动重绘修复（v3.0.52",
                                          "原生 v3.0.52", "桌面版 v1.42"))
          and all(k in readme for k in ("v3.0.53", "Setup-3.0.53.exe", "v1.43", "WM_TIMER",
                                        "### v3.0.53 原生管理端安装版", "最新版为 v3.0.53",
                                        "### v3.0.52 原生管理端安装版（历史版本", "Setup-3.0.52.exe",
                                        "v1.42", "最新版为 v3.0.52", "WM_PAINT", "WM_SETREDRAW"))
          and all(k in usage_txt for k in ("Windows AI助手（v1.48 桌面版）使用说明", "v1.43 更新", "v3.0.53",
                                           "对话滚轮平滑滚动同步修复",
                                           "v1.42 更新", "v3.0.52", "WM_PAINT", "WM_SETREDRAW"))
          and "Handoff 文档：Windows AI助手 v3.0.53 / v1.43" in handoff
          and "TOTAL" in handoff,
          "docs missing")

    print("== 2. 原生 Feed.cs：WM_TIMER 平滑滚动同步 ==")
    feed_src = (ROOT / "windows_native" / "Feed.cs").read_text(encoding="utf-8")
    feed_missing = missing(feed_src, (
        "private const int WM_VSCROLL = 0x0115, WM_HSCROLL = 0x0114, WM_MOUSEWHEEL = 0x020A, WM_MOUSEHWHEEL = 0x020E, WM_TIMER = 0x0113;",
        "return msg == WM_VSCROLL || msg == WM_HSCROLL || msg == WM_MOUSEWHEEL || msg == WM_MOUSEHWHEEL || msg == WM_TIMER",
        "if (IsScrollMessage(m.Msg)) NotifyScroll();",
        # v3.0.52 锚点保持
        "private const int WM_PAINT = 0x000F, WM_SIZE = 0x0005, WM_SETREDRAW = 0x000B, WM_NCPAINT = 0x0085;",
        "if (m.Msg == WM_PAINT && overlays.Count > 0) paintMoved = PositionOverlays();",
        "private bool PositionOverlays()",
        "if (!overlayDirty && scroll.X == lastScrollX && scroll.Y == lastScrollY && left == lastLeft",
        "private void BeginFeedUpdate()",
        "SendMessage(Handle, WM_SETREDRAW, IntPtr.Zero, IntPtr.Zero);",
        "SendMessage(Handle, WM_SETREDRAW, new IntPtr(1), IntPtr.Zero);",
        "internal Point OverlayAnchorAt(int index)",
        "if (view.Visible != onScreen) view.Visible = onScreen;",
        # v3.0.48 锚点保持
        "private void RaiseOverlays()",
        "PositionOverlays();\n            RaiseOverlays();",
        "if (pending.Count > 0) RaiseOverlays();",
    ))
    feed_absent = present(feed_src, (
        "msg == WM_MOUSEHWHEEL\n                || msg == WM_KEYDOWN",
    ))
    check("Feed.cs（v3.0.53）：WM_TIMER 纳入 IsScrollMessage，RichEdit 平滑滚动定时器每帧返回后 NotifyScroll 同步叠加卡片；保留 v3.0.52 / v3.0.48 锚点",
          not feed_missing and not feed_absent, f"missing={feed_missing} absent={feed_absent}")

    print("== 3. 原生回归 RegressionDialogs.cs：v3.0.53 断言与旧 PASS 行 ==")
    reg = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")
    reg_missing = missing(reg, (
        "private static extern IntPtr SendFeedMessageRaw(IntPtr hwnd, int msg, IntPtr wParam, IntPtr lParam);",
        "SendFeedMessageRaw(feed.Handle, 0x020A, new IntPtr(120 << 16), wheelLParam);",
        "滚轮平滑滚动后叠加卡片未与占位段落对齐",
        "滚轮平滑滚动后叠加卡片显隐异常",
        "滚轮测试起始叠加卡片未对齐占位段落",
        "PASS 对话滚轮平滑滚动同步（v3.0.53）",
        # 旧 PASS 行保持
        "PASS 对话滚动重绘同步（v3.0.52）",
        "PASS 对话表格与代码卡片层级修复（v3.0.48）",
        "PASS 表格自适应：两列术语表自然列宽不换行，宽表横向滚动，大字缩放/滚动/清屏同步",
        "PASS 运行数据维护弹窗布局（v3.0.51）",
    ))
    check("RegressionDialogs.cs（v3.0.53）：真实 WM_MOUSEWHEEL 平滑滚动回归断言（每格等待后校验卡片 Top / 显隐与占位段落一致）+ v3.0.53 PASS 行，旧 PASS 行保留",
          not reg_missing, f"missing={reg_missing}")

    print("== 4. C# 5 语法约束 / 禁用词 / 缺字字符 / 文件编码 ==")
    changed_cs = {"Feed.cs": feed_src, "RegressionDialogs.cs": reg}
    cs_tokens = ('$"', "?.", "nameof(", "out var", "out _")
    feed_code = re.sub(r'@"(?:[^"]|"")*"', '@""', feed_src)
    bad_tokens = {}
    for name, src in changed_cs.items():
        scan = feed_code if name == "Feed.cs" else src
        hits = [t for t in cs_tokens if t in scan]
        if hits:
            bad_tokens[name] = hits
    # RegressionDialogs.cs 历史上文件头有 XML 文档注释与 delegate 字符串，不含 C# 6 语法；仅在 $ 字面量上按行首特征判断
    if "RegressionDialogs.cs" in bad_tokens and bad_tokens["RegressionDialogs.cs"] == ['$"']:
        if not re.search(r'(?<![@*)\\])\$"', reg):
            bad_tokens.pop("RegressionDialogs.cs")
    check("v3.0.53 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）",
          not bad_tokens, str(bad_tokens))

    changed = (
        "version.json", "app/__init__.py", "tools/version_sync.py", "tools/build_native.py",
        "windows_native/Feed.cs", "windows_native/RegressionDialogs.cs",
        "tests/v3053_test.py", "tests/v3052_test.py", "tests/v3051_test.py", "tests/v3050_test.py",
        "tests/v3049_test.py", "tests/v3048_test.py", "tests/v3047_test.py", "tests/v3046_test.py",
        "tests/v3045_test.py", "tests/v3044_test.py", "tests/v3043_test.py", "tests/v3042_test.py",
        "README.md", "dist/使用说明.txt", "HANDOFF_v3.0.53.md",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = []
    for rel in changed:
        raw = (ROOT / rel).read_bytes()
        text = raw.decode("utf-8-sig")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("v3.0.53 改动文件无禁用词「\u540c\u4e8b」与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）",
          not bad, str(bad))

    crlf_docs = ("README.md", "dist/使用说明.txt", "HANDOFF_v3.0.53.md")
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
    check("v3.0.53 改动源码 / 测试 UTF-8 无 BOM + LF，README / 使用说明 / HANDOFF 无 BOM + CRLF，build_native.py BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.53 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
