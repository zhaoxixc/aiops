"""v3.0.47 回归测试：笔记弹窗比例优化 + 常用工具说明文字精简 + 安装目录可选（原生 / Tk / Web 三端同步）。

覆盖：
- 版本号同步（native 3.0.47 / app 1.37，保留 v3.0.46 / v1.36 历史记录）与 README / 使用说明 / 指南发布说明；
- 原生管理端 Prompt 紧凑弹窗：无说明文字时不保留空白说明行，400×152 排布，卡片 82px / 输入框 40 / 按钮 36；有说明文字时 420×174；
- 原生 QuickTools / Web / Tk 常用工具页说明性文字移除、标签统一为简洁的 名称（可选）/ 类型 / 目标、编辑弹窗收紧；
- 安装器 native.iss / webview2.iss 显式 DisableDirPage=no，安装向导可自定义安装目录；
- 原生回归与 WebView2 端到端断言锚点、C# 5 语法约束、禁用词、缺字字符与文件编码检查。

用法: python tests/v3047_test.py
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
    handoff = (ROOT / "HANDOFF_v3.0.47.md").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.55 / app 1.45，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync
          and __import__("app").__version__ == "1.48",
          str(version))
    check("文档记录 v3.0.47 / v1.37 三项修复并保留 v3.0.46 / v1.36 历史记录",
          all(k in build_native for k in ("弹窗比例优化、常用工具文字精简与安装目录自定义（v3.0.47", "原生 v3.0.47", "桌面版 v1.37",
                                          "目录重命名与常用工具目标行修复（v3.0.46", "原生 v3.0.46", "桌面版 v1.36",
                                          "按钮与快捷键优化（v3.0.45"))
          and all(k in readme for k in ("v3.0.47", "Setup-3.0.47.exe", "v1.37", "弹窗比例优化", "说明文字精简",
                                        "DisableDirPage=no", "### v3.0.47 原生管理端安装版", "### v3.0.46 原生管理端安装版（历史版本",
                                        "v3.0.46", "Setup-3.0.46.exe", "v1.36", "v3.0.45", "最新版为 v3.0.47"))
          and all(k in usage_txt for k in ("v1.37 更新", "v3.0.47", "400×152", "说明文字", "安装目录", "v1.36 更新", "v3.0.46",
                                            "v1.35 更新", "v3.0.45"))
          and "Handoff 文档：Windows AI助手 v3.0.47 / v1.37" in handoff
          and "TOTAL" in handoff,
          "docs missing")

    print("== 2. 安装器：自定义安装目录 ==")
    native_iss = (ROOT / "packaging" / "native.iss").read_text(encoding="utf-8")
    webview2_iss = (ROOT / "packaging" / "webview2.iss").read_text(encoding="utf-8")
    check("native.iss：显式 DisableDirPage=no（显示选择目标位置页面），保留默认 LocalAppData 安装目录与最低权限",
          "DefaultDirName={localappdata}\\Programs\\Windows AI助手\nDisableDirPage=no\nPrivilegesRequired=lowest" in native_iss
          and "DisableDirPage=yes" not in native_iss
          and "DefaultDirName={localappdata}\\Programs\\Windows AI助手" in native_iss
          and "PrivilegesRequired=lowest" in native_iss
          and "ImportPage := CreateInputQueryPage(wpSelectDir" in native_iss,
          "native.iss dir page missing")
    check("webview2.iss：同步显式 DisableDirPage=no，保持与原生安装脚本一致",
          "DefaultDirName={localappdata}\\Programs\\Windows AI助手\nDisableDirPage=no\nPrivilegesRequired=lowest" in webview2_iss
          and "DisableDirPage=yes" not in webview2_iss,
          "webview2.iss dir page missing")
    check("tools/build_native.py 直接编译 packaging/native.iss，未写入 DisableDirPage=yes 禁用目录页",
          'ROOT / "packaging/native.iss"' in build_native and "DisableDirPage=yes" not in build_native,
          "build_native iss wiring")

    print("== 3. 原生管理端：Prompt 紧凑弹窗 ==")
    nat_dialogs = (ROOT / "windows_native" / "Dialogs.cs").read_text(encoding="utf-8")
    prompt_start = nat_dialogs.find("private string Prompt(IWin32Window owner")
    prompt_end = nat_dialogs.find("private void OpenGroups()", prompt_start)
    prompt_src = nat_dialogs[prompt_start:prompt_end] if prompt_start >= 0 and prompt_end > prompt_start else ""
    prompt_missing = missing(prompt_src, (
        "bool hasDetail = !String.IsNullOrWhiteSpace(detail);",
        "SurfaceDialog(title, hasDetail ? 420 : 400, hasDetail ? 174 : 152, 140)",
        "hasDetail ? Stack(22, 82, 40) : Stack(82, 40)",
        "if (hasDetail) Place(layout, row++, DialogHero(\"组\", title, detail));",
        "field.Margin = new Padding(0);",
        "DialogCard(field, 12)",
        "Place(layout, row++, DialogActions(cancel, ok));",
    ))
    prompt_absent = present(prompt_src, ("Stack(24, 88, 44)", "DialogCard(FieldBlock(question, InputShell(input, 40)))"))
    check("原生 Dialogs.cs Prompt：无说明文字时移除空白说明行，400×152 紧凑排布（卡片 82 / 按钮行动作 40）；有说明文字时 420×174",
          prompt_src != "" and not prompt_missing and not prompt_absent,
          "missing=" + str(prompt_missing) + " absent=" + str(prompt_absent))

    print("== 4. 常用工具说明文字精简 ==")
    nat_tools = (ROOT / "windows_native" / "QuickTools.cs").read_text(encoding="utf-8")
    old_tool_texts = ("添加程序、文件、文件夹路径", "CMD 示例", "选择右上角", "名称（留空自动使用文件名 / 命令名）",
                      "目标（程序 / 文件 / 文件夹路径", "修改常用工具的名称", "hintLbl", "emptyHint", "formHint")
    tool_missing = missing(nat_tools, (
        "layout = Stack(46, 0, -100);",
        "var titles = Stack(-100);",
        "var emptyInner = Stack(-100, 26, -100);",
        "Control rowTarget = owner.SshSideField(\"目标\", targetRow, 34, 0);",
        "Control fName = owner.SshSideField(\"名称（可选）\", owner.InputShell(editNameInput, 34), 34, 0);",
        "Control fTarget = owner.SshSideField(\"目标\", editTargetRow, 34, 0);",
        "Form dialog = owner.SurfaceDialog(\"编辑常用工具\", 560, 312, 290);",
        "var layout = Stack(228, 10, 44);",
    ))
    tool_absent = present(nat_tools, old_tool_texts)
    edit_src = nat_tools[nat_tools.find("private Form BuildEditDialog("):nat_tools.find("// ------------------------------------------------------------ 渲染")]
    check("原生 QuickTools：移除顶部 / 空状态 / 目标示例 / 底部 CMD 示例说明文字，标签简洁，编辑弹窗去说明头并收紧为 560×312",
          nat_tools.count('Height = 34') >= 2 and "DialogHero" not in edit_src and not tool_missing and not tool_absent,
          "missing=" + str(tool_missing) + " absent=" + str(tool_absent))

    web_index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    tools_start = web_index.find('id="panelTools"')
    tools_end = web_index.find("</section>", tools_start) if tools_start >= 0 else -1
    tools_html = web_index[tools_start:tools_end] if tools_start >= 0 and tools_end > tools_start else ""
    edit_start = web_index.find('id="toolEditModal"')
    edit_html = web_index[edit_start:web_index.find("</main>", edit_start)] if edit_start >= 0 else ""
    old_web_texts = ("tools-sub", "tools-form-hint", "添加程序、文件、文件夹或 CMD 命令", "CMD 示例", "选择右上角",
                     "目标路径或 CMD 命令", "例如 C:\\Windows\\System32\\notepad.exe 或 control")
    web_tools_absent = present(tools_html + edit_html, old_web_texts)
    web_tools_missing = missing(tools_html + edit_html, (
        '<div class="tools-empty" id="toolsEmpty"><strong>还没有常用工具</strong></div>',
        '<label class="tools-form-target">目标',
        '<input id="toolTarget" type="text" placeholder="程序路径或 CMD 命令"',
        '<span class="foot-spacer"></span>',
        '<label>目标\n            <input id="toolEditTarget" type="text" placeholder="程序路径或 CMD 命令"',
    ))
    css_missing = missing(web_css, (
        ".tools-head-copy { flex: 1; min-width: 0; display: flex; align-items: center; }",
        ".tools-form-actions .foot-spacer { flex: 1; }",
        ".notes-prompt-modal { width: min(400px, 92vw); overflow: hidden; border-radius: 16px; background: #fff; }",
        ".notes-prompt-modal .modal-head { padding: 12px 16px; }",
        ".notes-prompt-modal .modal-body { padding: 12px 16px 4px; }",
        ".notes-prompt-modal .modal-foot { padding: 8px 16px 12px; }",
    ))
    css_absent = present(web_css, (".tools-sub", ".tools-form-hint"))
    check("Web 常用工具与笔记弹窗：移除顶部 / 空状态 / 表单底部说明文字与长占位示例，目标标签简洁，笔记输入弹窗收紧为 400px 宽",
          tools_html != "" and edit_html != "" and not web_tools_missing and not web_tools_absent and not css_missing and not css_absent
          and "subEl.classList.toggle('hidden', !sub);" in web_app,
          "missing=" + str(web_tools_missing + css_missing) + " absent=" + str(web_tools_absent + css_absent))

    tk_tools = (ROOT / "app" / "desktop" / "quick_tools_window.py").read_text(encoding="utf-8")
    old_tk_texts = ("添加程序、文件、文件夹或 CMD 命令", "名称留空时自动使用文件名 / 命令名", "CMD 示例", "点击右上角")
    tk_missing = missing(tk_tools, (
        'tk.Label(left, text="常用工具", bg=bg, fg=C["text"], font=F(13.0, "bold"), anchor="w").pack(anchor="w")',
        'tk.Label(empty.body, text="还没有常用工具", bg=C["panel"], fg=C["text"],\n                     font=F(11.0, "bold")).pack(pady=28)',
        'field_label(2, "目标")',
    ))
    tk_absent = present(tk_tools, old_tk_texts)
    check("Tk 常用工具：移除头部说明 / 名称说明 / CMD 示例 / 空状态说明文字，空状态只保留居中「还没有常用工具」",
          not tk_missing and not tk_absent, "missing=" + str(tk_missing) + " absent=" + str(tk_absent))

    print("== 5. 原生回归与 WebView2 锚点 ==")
    reg_dialogs = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")
    reg_missing = missing(reg_dialogs, (
        "Action<Form> verifyCompactPrompt = delegate(Form f)",
        "Require(f.ClientSize.Width <= 410 && f.ClientSize.Height <= 156,",
        "Require(!Descendants(f).OfType<DialogHeroView>().Any(), \"笔记输入弹窗不应保留空白说明行\");",
        "card.Height == 82 && card.Parent != null && card.Parent.Height == 122 && card.Parent.Top <= 16",
        "PASS 笔记输入弹窗紧凑布局（v3.0.47）",
        "PASS 常用工具说明文字精简（v3.0.47）",
        "text.Contains(\"添加程序、文件\") || text.Contains(\"选择右上角\") || text.Contains(\"CMD 示例\")",
        "formLabels.Any(l => (l.Text ?? \"\") == \"目标\")",
        "PASS 笔记目录重命名与常用工具目标行布局（v3.0.46）",
        "PASS 常用工具卡片与表单优化（v3.0.45）",
    ))
    check("原生 RegressionDialogs（v3.0.47）：笔记输入弹窗紧凑尺寸 / 无空白说明行断言与常用工具说明文字移除 / 简洁标签断言，保留历史 PASS 行",
          not reg_missing, "missing=" + str(reg_missing))

    webview2_test = (ROOT / "tests" / "webview2_test.py").read_text(encoding="utf-8")
    wv_missing = missing(webview2_test, (
        "PASS Web 笔记输入弹窗比例（v3.0.47）",
        "PASS Web 常用工具说明文字精简（v3.0.47）",
        'assert page.locator("#notesInputSub").is_hidden()',
        "396 <= prompt_box[\"width\"] <= 404 and prompt_box[\"height\"] <= 175",
        'assert page.locator("#panelTools .tools-sub, #panelTools .tools-form-hint").count() == 0',
        'assert page.locator("#toolsEmpty").inner_text().strip() == "还没有常用工具"',
        'assert page.locator("#toolsForm .tools-form-target").inner_text().strip() == "目标"',
    ))
    check("tests/webview2_test.py（v3.0.47）：新增 Web 笔记弹窗 400px 紧凑比例与常用工具说明文字移除 / 简洁标签端到端断言",
          not wv_missing, "missing=" + str(wv_missing))

    print("== 6. C# 5 语法约束 / 字面量禁用词 / 缺字字符 / 文件编码 ==")
    changed_cs = {
        "Dialogs.cs": nat_dialogs, "QuickTools.cs": nat_tools, "RegressionDialogs.cs": reg_dialogs,
    }
    cs_tokens = ('$"', "?.", "nameof(", "out var", "out _")
    bad_tokens = {name: [t for t in cs_tokens if t in src] for name, src in changed_cs.items()}
    bad_tokens = {k: v for k, v in bad_tokens.items() if v}
    check("v3.0.47 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）", not bad_tokens, str(bad_tokens))

    words = ("支持 Ctrl", "本地保存", "从左侧选择", "点击", "双击", "提示", "说明")
    lits = re.findall(r'"([^"\n]*)"', nat_tools)
    lit_hits = [lit for lit in lits if any(w in lit for w in words)]
    check("QuickTools.cs 双引号字面量不含旧提示说明文字（支持 Ctrl / 本地保存 / 从左侧选择 / 点击 / 双击 / 提示 / 说明）",
          not lit_hits, str(lit_hits[:5]))

    changed = (
        "version.json", "app/__init__.py", "tools/version_sync.py", "tools/build_native.py",
        "windows_native/Dialogs.cs", "windows_native/QuickTools.cs", "windows_native/RegressionDialogs.cs",
        "app/desktop/quick_tools_window.py", "web/index.html", "web/styles.css",
        "packaging/native.iss", "packaging/webview2.iss",
        "tests/v3047_test.py", "tests/v3046_test.py", "tests/v3045_test.py", "tests/v3044_test.py",
        "tests/v3043_test.py", "tests/v3042_test.py", "tests/webview2_test.py",
        "README.md", "dist/使用说明.txt", "HANDOFF_v3.0.47.md",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = []
    for rel in changed:
        text = (ROOT / rel).read_text(encoding="utf-8")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("v3.0.47 改动文件无禁用词「\u540c\u4e8b」与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）", not bad, str(bad))

    crlf_docs = ("README.md", "dist/使用说明.txt", "HANDOFF_v3.0.47.md")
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
    check("v3.0.47 改动源码 / 测试 UTF-8 无 BOM + LF，README / 使用说明 / HANDOFF 无 BOM + CRLF，build_native.py BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.47 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
