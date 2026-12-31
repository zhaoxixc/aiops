"""v3.0.48 回归测试：原生管理端对话 Markdown 表格 / 代码卡片层级修复（消除回答中的大片空白）。

覆盖：
- 版本号同步（native 3.0.48 / app 1.38，保留 v3.0.47 / v1.37 与 v3.0.46 / v1.36 历史记录）与 README / 使用说明 / 指南发布说明；
- 原生 Feed.cs：ChatFeed.RaiseOverlays() 对叠加卡片 BringToFront()，AttachOverlayHost 与 ReplaceMarkdown 均调用，
  overlaysChanged 回调保持「回到底部」按钮在最上层；
- 原生 RegressionDialogs.cs：代码卡片 / 表格卡片 z-order 断言（卡片索引小于正文 RichTextBox）、滚动后层级保持、
  回到底部按钮在卡片之上、v3.0.48 PASS 行；
- C# 5 语法约束、禁用词、缺字字符与文件编码检查。

用法: python tests/v3048_test.py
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
    print("== 1. 版本号同步与文档 ==")
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    app_init = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    version_sync = (ROOT / "tools" / "version_sync.py").read_text(encoding="utf-8")
    build_native = (ROOT / "tools" / "build_native.py").read_text(encoding="utf-8-sig")
    readme = ((ROOT / "README.md").read_text(encoding="utf-8") + "\n" + (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    usage_txt = (ROOT / "dist" / "使用说明.txt").read_text(encoding="utf-8")
    handoff = (ROOT / "HANDOFF_v3.0.48.md").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.55 / app 1.45，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync
          and __import__("app").__version__ == "1.48",
          str(version))
    check("文档记录 v3.0.48 / v1.38 对话表格与代码卡片层级修复并保留 v3.0.47 / v1.37、v3.0.46 历史记录",
          all(k in build_native for k in ("对话表格与代码卡片层级修复（v3.0.48", "原生 v3.0.48", "桌面版 v1.38", "RaiseOverlays",
                                          "弹窗比例优化、常用工具文字精简与安装目录自定义（v3.0.47", "原生 v3.0.47", "桌面版 v1.37",
                                          "目录重命名与常用工具目标行修复（v3.0.46"))
          and all(k in readme for k in ("v3.0.48", "Setup-3.0.48.exe", "v1.38", "对话表格与代码卡片层级修复",
                                        "### v3.0.48 原生管理端安装版", "### v3.0.47 原生管理端安装版（历史版本",
                                        "v3.0.47", "Setup-3.0.47.exe", "v1.37", "最新版为 v3.0.48", "v3.0.46"))
          and all(k in usage_txt for k in ("v1.38 更新", "v3.0.48", "大片空白", "Markdown 表格", "代码块",
                                            "v1.37 更新", "v3.0.47", "v1.36 更新", "v3.0.46"))
          and "Handoff 文档：Windows AI助手 v3.0.48 / v1.38" in handoff
          and "TOTAL" in handoff,
          "docs missing")

    print("== 2. 原生 Feed.cs：叠加卡片层级修复 ==")
    feed_src = (ROOT / "windows_native" / "Feed.cs").read_text(encoding="utf-8")
    raise_pos = feed_src.find("private void RaiseOverlays()")
    attach_pos = feed_src.find("internal void AttachOverlayHost(")
    replace_pos = feed_src.find("internal void ReplaceMarkdown(")
    feed_missing = missing(feed_src, (
        "private void RaiseOverlays()",
        "view.BringToFront();",
        "if (overlaysChanged != null) overlaysChanged();",
        "PositionOverlays();\n            RaiseOverlays();",
        "if (pending.Count > 0) RaiseOverlays();",
    ))
    feed_absent = present(feed_src, (
        "if (overlaysChanged != null && pending.Count > 0) overlaysChanged();",
    ))
    check("Feed.cs（v3.0.48）：新增 RaiseOverlays() 对每张叠加卡片 BringToFront() 并回调置顶按钮；AttachOverlayHost / ReplaceMarkdown 均调用",
          0 <= attach_pos < raise_pos < replace_pos and not feed_missing and not feed_absent,
          "missing=" + str(feed_missing) + " absent=" + str(feed_absent) + " pos=" + str((attach_pos, raise_pos, replace_pos)))

    print("== 3. 原生回归：z-order 断言与 v3.0.48 PASS 行 ==")
    reg = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")
    reg_missing = missing(reg, (
        "chatViewport.Controls.GetChildIndex(codeCards[0]) < chatViewport.Controls.GetChildIndex(feed)",
        "chatViewport.Controls.GetChildIndex(tableCards[0]) < chatViewport.Controls.GetChildIndex(feed)",
        "chatViewport.Controls.GetChildIndex(scrollDownButton) < chatViewport.Controls.GetChildIndex(tableCards[0])",
        "滚动后表格卡片层级掉到正文之后",
        "PASS 对话表格与代码卡片层级修复（v3.0.48）",
        "PASS 对话 Markdown 排版：标题/引用/列表/分隔线/代码卡片（语言标签与复制）",
        "PASS 表格自适应：两列术语表自然列宽不换行，宽表横向滚动，大字缩放/滚动/清屏同步",
    ))
    check("RegressionDialogs.cs（v3.0.48）：代码卡片 / 表格卡片位于 RichTextBox 之前、回到底部按钮在卡片之上、滚动后层级保持，新增 v3.0.48 PASS",
          not reg_missing, "missing=" + str(reg_missing))

    print("== 4. C# 5 语法约束 / 禁用词 / 缺字字符 / 文件编码 ==")
    changed_cs = {"Feed.cs": feed_src, "RegressionDialogs.cs": reg}
    cs_tokens = ("?.", "nameof(", "out var", "out _")
    bad_tokens = {name: [t for t in cs_tokens if t in src] for name, src in changed_cs.items()}
    # Feed.cs 的正则字面量以 @"...$" 结尾，不能用简单子串判断插值字符串；仅匹配非 @" 结尾、非正则转义的 $"
    if re.search(r'(?<![@*)\\])\$"', feed_src):
        bad_tokens.setdefault("Feed.cs", []).append('$"')
    bad_tokens = {k: v for k, v in bad_tokens.items() if v}
    check("v3.0.48 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）", not bad_tokens, str(bad_tokens))

    changed = (
        "version.json", "app/__init__.py", "tools/version_sync.py", "tools/build_native.py",
        "windows_native/Feed.cs", "windows_native/RegressionDialogs.cs",
        "tests/v3048_test.py", "tests/v3047_test.py", "tests/v3046_test.py", "tests/v3045_test.py",
        "tests/v3044_test.py", "tests/v3043_test.py", "tests/v3042_test.py",
        "README.md", "dist/使用说明.txt", "HANDOFF_v3.0.48.md",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = []
    for rel in changed:
        text = (ROOT / rel).read_text(encoding="utf-8")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("v3.0.48 改动文件无禁用词「\u540c\u4e8b」与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）", not bad, str(bad))

    crlf_docs = ("README.md", "dist/使用说明.txt", "HANDOFF_v3.0.48.md")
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
    check("v3.0.48 改动源码 / 测试 UTF-8 无 BOM + LF，README / 使用说明 / HANDOFF 无 BOM + CRLF，build_native.py BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.48 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
