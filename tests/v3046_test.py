"""v3.0.46 回归测试：笔记目录重命名 + 常用工具目标行显示修复（原生 / Tk / Web 三端同步）。

覆盖：
- 版本号同步（native 3.0.46 / app 1.36，保留 v3.0.45 / v1.35 历史记录）与 README / 使用说明 / 指南发布说明；
- app.notes.rename_folder：重命名目录、同步迁移标签 / 最近打开 / 版本历史、子目录与多层路径、重名 / 非法名称 / 根目录 / 不存在校验；
- HTTP：POST /api/notes/rename-dir（成功返回 dir / old_dir / tree，400 / 404 错误语义）；
- 三端（Web / Tk / 原生）v3.0.46 静态锚点：目录右键菜单新增「重命名目录」并同步更新当前笔记路径；
- 原生常用工具添加表单与编辑弹窗目标行高度固定 34px 的静态锚点；
- C# 5 语法约束、NotesDialog / NotesRich / QuickTools 双引号字面量禁用词、缺字字符与文件编码检查。

用法: python tests/v3046_test.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_v3046_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"
os.environ["ITEXE_QUICK_TOOLS_DRY_RUN"] = "1"
os.environ["ITEXE_OPEN_URL_DRY_RUN"] = "1"

from app import notes  # noqa: E402
import server  # noqa: E402

passed = 0


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        print(f"  [FAIL] {name} {extra}")
        raise SystemExit(1)


def raises(exc_type, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc_type as exc:
        return str(exc)
    except Exception as exc:  # noqa: BLE001
        return "__WRONG__" + type(exc).__name__ + ":" + str(exc)
    return ""


def missing(src, keys):
    return [k for k in keys if k not in src]


def make_http(base):
    def req(method, path, body=None, timeout=30):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        r = urllib.request.Request(base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json"} if data is not None else {})
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                raw = resp.read()
                ctype = resp.headers.get("content-type", "")
                if "json" in ctype:
                    return resp.status, json.loads(raw.decode("utf-8", "replace"))
                return resp.status, raw
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                return exc.code, json.loads(raw.decode("utf-8", "replace"))
            except Exception:  # noqa: BLE001
                return exc.code, raw
    return req


def main():
    print("== 1. 版本号同步与文档 ==")
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    app_init = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    version_sync = (ROOT / "tools" / "version_sync.py").read_text(encoding="utf-8")
    build_native = (ROOT / "tools" / "build_native.py").read_text(encoding="utf-8-sig")
    readme = ((ROOT / "README.md").read_text(encoding="utf-8") + "\n" + (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    usage_txt = (ROOT / "dist" / "使用说明.txt").read_text(encoding="utf-8")
    handoff = (ROOT / "HANDOFF_v3.0.46.md").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.55 / app 1.45，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync
          and __import__("app").__version__ == "1.48",
          str(version))
    check("文档记录 v3.0.46 / v1.36 两项修复并保留 v3.0.45 / v1.35 历史记录",
          all(k in build_native for k in ("目录重命名与常用工具目标行修复（v3.0.46", "原生 v3.0.46", "桌面版 v1.36",
                                          "按钮与快捷键优化（v3.0.45", "六项界面与笔记增强（v3.0.44", "v3.0.43"))
          and all(k in readme for k in ("v3.0.46", "Setup-3.0.46.exe", "v1.36", "重命名目录", "34px",
                                        "v3.0.45", "Setup-3.0.45.exe", "v1.35", "v3.0.44", "v1.34"))
          and all(k in usage_txt for k in ("v1.36 更新", "v3.0.46", "重命名目录", "v1.35 更新", "v3.0.45",
                                           "v1.34 更新", "v3.0.44"))
          and "Handoff 文档：Windows AI助手 v3.0.46 / v1.36" in handoff
          and "TOTAL" in handoff,
          "docs missing")

    print("== 2. 后端：app.notes.rename_folder ==")
    f_parent = notes.create_folder("", "资料")
    notes.create_folder("资料", "子目录")
    a = notes.create_note("资料", "a", ".md", "hello-a")
    b = notes.create_note("资料/子目录", "b", ".txt", "hello-b")
    other = notes.create_note("", "外部", ".md", "outside")
    notes.set_tags("资料/a.md", ["标签一", "标签二"])
    notes.set_tags("资料/子目录/b.txt", ["子标签"])
    notes.set_tags("外部.md", ["外部标签"])
    notes.read_note("资料/a.md")
    notes.read_note("资料/子目录/b.txt")
    notes.read_note("外部.md")
    # 生成版本历史快照：save_note 在旧内容非空时记录旧版本
    notes.save_note("资料/a.md", "hello-a-2")
    notes.save_note("资料/子目录/b.txt", "hello-b-2")
    notes.save_note("外部.md", "outside-2")
    hist_a_before = notes.history_list("资料/a.md")
    hist_b_before = notes.history_list("资料/子目录/b.txt")
    check("准备目录 / 子目录 / 笔记与标签 / 最近打开 / 版本历史快照",
          bool(f_parent.get("ok")) and a["path"] == "资料/a.md" and b["path"] == "资料/子目录/b.txt"
          and bool(hist_a_before["versions"]) and bool(hist_b_before["versions"])
          and notes._recent_paths()[0] == "外部.md",
          "hist_a=%s hist_b=%s" % (hist_a_before, hist_b_before))

    res = notes.rename_folder("资料", "资料改名")
    tree = notes.list_notes()
    disk = DATA_DIR / "notes"
    tag_by_path = {n["path"]: n["tags"] for n in tree["notes"]}
    check("rename_folder：返回 {ok:true, dir, old_dir}，磁盘目录同步改名且目录树刷新",
          res.get("ok") is True and res.get("dir") == "资料改名" and res.get("old_dir") == "资料"
          and (disk / "资料改名").is_dir() and (disk / "资料改名" / "子目录").is_dir()
          and not (disk / "资料").exists()
          and "资料改名" in tree["folders"] and "资料改名/子目录" in tree["folders"]
          and "资料" not in tree["folders"],
          str(res))
    check("rename_folder：目录下全部笔记（含子目录）路径更新，内容与旧路径失效",
          (disk / "资料改名" / "a.md").is_file() and (disk / "资料改名" / "子目录" / "b.txt").is_file()
          and {n["path"] for n in tree["notes"]} == {"资料改名/a.md", "资料改名/子目录/b.txt", "外部.md"}
          and notes.read_note("资料改名/a.md")["content"] == "hello-a-2"
          and notes.read_note("资料改名/子目录/b.txt")["content"] == "hello-b-2"
          and "不存在" in raises(FileNotFoundError, notes.read_note, "资料/a.md"),
          str(sorted(tag_by_path)))
    check("rename_folder：标签随目录迁移（含子目录），外部笔记标签不受影响",
          tag_by_path.get("资料改名/a.md") == ["标签一", "标签二"]
          and tag_by_path.get("资料改名/子目录/b.txt") == ["子标签"]
          and tag_by_path.get("外部.md") == ["外部标签"]
          and notes.set_tags("资料改名/a.md", ["标签一", "标签二"])["tags"] == ["标签一", "标签二"],
          str(tag_by_path))
    recent_after = notes.list_notes()["recent"]
    check("rename_folder：最近打开路径同步迁移且不出现旧路径",
          "资料改名/a.md" in recent_after and "资料改名/子目录/b.txt" in recent_after
          and "外部.md" in recent_after
          and not any(p.startswith("资料/") for p in recent_after),
          str(recent_after))
    hist_a_after = notes.history_list("资料改名/a.md")
    hist_b_after = notes.history_list("资料改名/子目录/b.txt")
    hist_keys = set((notes._history_index().get("notes") or {}).keys())
    hist_a_read = notes.history_read("资料改名/a.md", hist_a_after["versions"][0]["id"]) if hist_a_after["versions"] else {}
    check("rename_folder：版本历史索引与快照随目录迁移，可按新路径读取旧内容",
          len(hist_a_after["versions"]) == len(hist_a_before["versions"])
          and len(hist_b_after["versions"]) == len(hist_b_before["versions"])
          and hist_a_read.get("content") == "hello-a"
          and not any(k.startswith("资料/") for k in hist_keys)
          and "资料改名/a.md" in hist_keys and "资料改名/子目录/b.txt" in hist_keys,
          "a=%s b=%s keys=%s" % (hist_a_after, hist_b_after, sorted(hist_keys)))

    res_sub = notes.rename_folder("资料改名/子目录", "子目录二")
    tree2 = notes.list_notes()
    check("rename_folder：支持重命名嵌套子目录（同父目录内改名）",
          res_sub.get("dir") == "资料改名/子目录二"
          and (disk / "资料改名" / "子目录二" / "b.txt").is_file()
          and not (disk / "资料改名" / "子目录").exists()
          and "资料改名/子目录二" in tree2["folders"]
          and notes.read_note("资料改名/子目录二/b.txt")["content"] == "hello-b-2",
          str(res_sub))
    res_same = notes.rename_folder("资料改名", "资料改名")
    check("rename_folder：新名称与原名称一致时幂等返回且不改动目录",
          res_same.get("ok") is True and res_same.get("dir") == "资料改名"
          and (disk / "资料改名").is_dir(),
          str(res_same))

    notes.create_folder("", "已有目录")
    err_root = raises(ValueError, notes.rename_folder, "", "x")
    err_root2 = raises(ValueError, notes.rename_folder, ".", "x")
    err_empty = raises(ValueError, notes.rename_folder, "资料改名", "   ")
    err_bad = raises(ValueError, notes.rename_folder, "资料改名", "bad/name")
    err_dup = raises(ValueError, notes.rename_folder, "资料改名", "已有目录")
    err_missing = raises(FileNotFoundError, notes.rename_folder, "不存在的目录", "x")
    err_dot = raises(ValueError, notes.rename_folder, "资料改名", ".hidden")
    check("rename_folder 校验：根目录不可重命名、空名称、非法字符、重名、不存在、以点开头",
          "不能重命名笔记根目录" in err_root and "不能重命名笔记根目录" in err_root2
          and "目录名称不能为空" in err_empty and "包含非法字符" in err_bad
          and "同名目录已存在" in err_dup and "目录不存在" in err_missing
          and "不能以点开头" in err_dot,
          " / ".join((err_root, err_root2, err_empty, err_bad, err_dup, err_missing, err_dot)))

    print("== 3. HTTP：POST /api/notes/rename-dir ==")
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    req = make_http(base)
    try:
        notes.create_folder("", "HTTP目录")
        notes.create_note("HTTP目录", "h", ".md", "http-note")
        notes.set_tags("HTTP目录/h.md", ["HTTP标签"])
        notes.read_note("HTTP目录/h.md")
        st, r1 = req("POST", "/api/notes/rename-dir", {"dir": "HTTP目录", "new_name": "HTTP目录改"})
        tree_h = (r1 or {}).get("tree") or {}
        h_tags = {n["path"]: n["tags"] for n in tree_h.get("notes") or []}.get("HTTP目录改/h.md")
        check("POST /api/notes/rename-dir 成功：返回 {ok:true, dir, old_dir, tree}，树中目录与笔记路径 / 标签同步",
              st == 200 and r1.get("ok") is True and r1.get("dir") == "HTTP目录改"
              and r1.get("old_dir") == "HTTP目录"
              and "HTTP目录改" in (tree_h.get("folders") or [])
              and h_tags == ["HTTP标签"],
              str(r1)[:300])
        st2, e1 = req("POST", "/api/notes/rename-dir", {"dir": "HTTP目录改", "new_name": ""})
        st3, e2 = req("POST", "/api/notes/rename-dir", {"dir": "HTTP目录改", "new_name": "已有目录"})
        st4, e3 = req("POST", "/api/notes/rename-dir", {"dir": "不存在的目录", "new_name": "x"})
        st5, e4 = req("POST", "/api/notes/rename-dir", {"dir": "", "new_name": "x"})
        check("POST /api/notes/rename-dir 错误处理：空名称 400、重名 400、目录不存在 404、根目录 400",
              st2 == 400 and e1.get("ok") is False and "目录名称不能为空" in str(e1.get("error"))
              and st3 == 400 and "同名目录已存在" in str(e2.get("error"))
              and st4 == 404 and "目录不存在" in str(e3.get("error"))
              and st5 == 400 and "不能重命名笔记根目录" in str(e4.get("error")),
              f"{st2}/{st3}/{st4}/{st5}")
    finally:
        httpd.shutdown()

    print("== 4. 三端 v3.0.46 静态锚点 ==")
    web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    tk_notes = (ROOT / "app" / "desktop" / "notes_window.py").read_text(encoding="utf-8")
    nat_notes = (ROOT / "windows_native" / "NotesDialog.cs").read_text(encoding="utf-8")
    nat_rich = (ROOT / "windows_native" / "NotesRich.cs").read_text(encoding="utf-8")
    nat_tools = (ROOT / "windows_native" / "QuickTools.cs").read_text(encoding="utf-8")
    reg_dialogs = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")
    api_notes = (ROOT / "app" / "notes.py").read_text(encoding="utf-8")
    srv = (ROOT / "server.py").read_text(encoding="utf-8")

    check("后端 anchors（v3.0.46）：notes.py 新增 rename_folder / _migrate_folder_meta 与校验文案，server.py 新增 /api/notes/rename-dir",
          not missing(api_notes, ("def rename_folder(rel_dir, new_name)", "def _migrate_folder_meta(old_dir: str, new_dir: str)",
                                  "不能重命名笔记根目录", "同名目录已存在", "_migrate_folder_meta(rel, new_rel)"))
          and not missing(srv, ('"/api/notes/rename-dir"', "notes.rename_folder(body.get(\"dir\"), body.get(\"new_name\"))")),
          "backend missing")

    web_missing = missing(web_app, (
        "function notesReplaceDirPrefix(value, oldDir, newDir)",
        "async function notesRenameFolder(dir)",
        "await notesOpenInput('重命名目录', '', oldName)",
        "api('/api/notes/rename-dir'",
        "notesState.dir = notesReplaceDirPrefix(notesState.dir, target, newDir)",
        "notesState.path = notesReplaceDirPrefix(notesState.path, target, newDir)",
        "toast('已重命名目录：' + notesBaseName(newDir), 2400)",
        "{ label: '重命名目录', icon: 'i-pencil', action: () => notesRenameFolder(d) }",
        "'在此新建笔记'", "'新建目录'", "'删除目录'",
    ))
    check("Web app.js（v3.0.46）：目录右键菜单新增「重命名目录」，调用 /api/notes/rename-dir 并同步更新目录、当前笔记路径与折叠状态",
          not web_missing, "missing=" + str(web_missing))

    tk_missing = missing(tk_notes, (
        'items.append({"label": "重命名目录", "icon": "rename",',
        '"command": lambda x=d: self.rename_folder(x)})',
        "def rename_folder(self, target_dir: str | None = None):",
        'simpledialog.askstring("重命名目录", "新的目录名称："',
        "res = notes.rename_folder(target, new_name)",
        "self.current_dir = _reprefix(self.current_dir)",
        "self.current_path = _reprefix(self.current_path)",
        "self.refresh_tree(dir_to_select=self.current_dir,",
    ))
    check("Tk notes_window（v3.0.46）：目录右键菜单新增「重命名目录」，调用 notes.rename_folder 并同步当前目录 / 当前笔记路径 / 树选择",
          not tk_missing, "missing=" + str(tk_missing))

    nat_notes_missing = missing(nat_notes, (
        'new RoundedMenuItem("重命名目录", "rename", delegate { if (ActionRequested != null) ActionRequested("rename-folder", dir); }, false, false)',
        'if (action == "rename-folder") { await RenameFolderAsync(target); return; }',
        "private static string ReplaceDirPrefix(string value, string oldDir, string newDir)",
        "internal async Task RenameFolderAsync(string dir)",
        'owner.Prompt(owner, "重命名目录", "新的目录名称", oldName, "")',
        '"api/notes/rename-dir"',
        "currentDir = ReplaceDirPrefix(currentDir, target, newDir);",
        "currentPath = ReplaceDirPrefix(currentPath, target, newDir);",
        "recentPaths[i] = ReplaceDirPrefix(recentPaths[i], target, newDir);",
        '"在此新建笔记"', '"新建目录"', '"删除目录"',
    ))
    check("原生 NotesDialog.cs（v3.0.46）：目录右键菜单新增「重命名目录」，RenameFolderAsync 调用 /api/notes/rename-dir 并同步当前目录 / 当前笔记 / 最近打开",
          not nat_notes_missing, "missing=" + str(nat_notes_missing))

    nat_tools_missing = missing(nat_tools, (
        "var targetRow = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, BackColor = Theme.White, Margin = new Padding(0), Padding = new Padding(0), Height = 34 };",
        "var editTargetRow = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 2, RowCount = 1, BackColor = Theme.White, Margin = new Padding(0), Padding = new Padding(0), Height = 34 };",
        'Control rowTarget = owner.SshSideField("目标", targetRow, 34, 0);',
        'Control fTarget = owner.SshSideField("目标", editTargetRow, 34, 0);',
        "private Form BuildEditDialog(string oldName, string oldTarget, string oldKind, out TextBox nameInput, out TextBox targetInput, out RoundedDropDown editKind)",
        "editBrowse.AccessibleName = \"编辑浏览选择程序或文件\";",
        "internal Form BuildEditDialogForTest(string oldName, string oldTarget, string oldKind)",
    ))
    check("原生 QuickTools.cs（v3.0.46）：添加表单与编辑弹窗目标行容器均显式 Height = 34，SshSideField 主体高度 34，不再被默认 100 高度裁切",
          not nat_tools_missing, "missing=" + str(nat_tools_missing))

    reg_missing = missing(reg_dialogs, (
        "PASS 笔记目录重命名与常用工具目标行布局（v3.0.46）",
        'tree.MenuTexts(dirIdx).SequenceEqual(new[] { "在此新建笔记", "新建目录", "重命名目录", "删除目录" })',
        'FillGroupPrompt("重命名目录", "回归目录改名")',
        "tree.TriggerMenuForTest(dirIdx, \"重命名目录\")",
        "File.ReadAllText(movedNote, Encoding.UTF8).Contains(\"dir-rename\")",
        't.AccessibleName == "常用工具目标"',
        'b.AccessibleName == "浏览选择程序或文件"',
        "toolsController.BuildEditDialogForTest(",
        't.AccessibleName == "编辑工具目标"',
        'b.AccessibleName == "编辑浏览选择程序或文件"',
        "PASS 笔记快捷操作与按钮布局（v3.0.45）", "PASS 常用工具卡片与表单优化（v3.0.45）",
    ))
    check("原生 RegressionDialogs.cs（v3.0.46）：目录重命名端到端断言（菜单 / 重命名 / 保存路径同步 / 删除）与常用工具目标行 / 编辑弹窗 34px 布局断言",
          not reg_missing, "missing=" + str(reg_missing))

    print("== 5. C# 5 语法约束 / 字面量禁用词 / 缺字字符 / 文件编码 ==")
    cs_tokens = ('$"', "?.", "nameof(", "out var", "out _")
    cs_files = {
        "NotesDialog.cs": nat_notes, "NotesRich.cs": nat_rich, "QuickTools.cs": nat_tools,
        "RegressionDialogs.cs": reg_dialogs,
    }
    bad_tokens = {name: [t for t in cs_tokens if t in src] for name, src in cs_files.items()}
    bad_tokens = {k: v for k, v in bad_tokens.items() if v}
    check("v3.0.46 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）", not bad_tokens, str(bad_tokens))
    words = ("支持 Ctrl", "本地保存", "从左侧选择", "点击", "双击", "提示", "说明")
    lit_hits = {}
    for name, src in (("NotesDialog.cs", nat_notes), ("NotesRich.cs", nat_rich), ("QuickTools.cs", nat_tools)):
        lits = re.findall(r'"([^"\n]*)"', src)
        hits = [lit for lit in lits if any(w in lit for w in words)]
        if hits:
            lit_hits[name] = hits[:5]
    check("NotesDialog / NotesRich / QuickTools 双引号字面量不含旧提示说明文字（支持 Ctrl / 本地保存 / 从左侧选择 / 点击 / 双击 / 提示 / 说明）",
          not lit_hits, str(lit_hits))

    changed = (
        "web/app.js", "app/notes.py", "server.py", "app/__init__.py", "version.json", "tools/version_sync.py",
        "app/desktop/notes_window.py",
        "windows_native/NotesDialog.cs", "windows_native/QuickTools.cs", "windows_native/RegressionDialogs.cs",
        "tools/build_native.py", "tests/v3046_test.py", "tests/v3045_test.py", "tests/v3044_test.py",
        "tests/v3043_test.py", "tests/v3042_test.py", "tests/desktop_test.py", "tests/webview2_test.py",
        "README.md", "dist/使用说明.txt", "HANDOFF_v3.0.46.md",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = []
    for rel in changed:
        text = (ROOT / rel).read_text(encoding="utf-8")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("v3.0.46 改动文件无禁用词「\u540c\u4e8b」与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）", not bad, str(bad))

    lf_files = [rel for rel in changed if rel not in ("README.md", "dist/使用说明.txt", "tools/build_native.py", "HANDOFF_v3.0.46.md")]
    enc_bad = []
    for rel in lf_files:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" in raw:
            enc_bad.append(rel)
    for rel in ("README.md", "dist/使用说明.txt", "HANDOFF_v3.0.46.md"):
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw or raw.replace(b"\r\n", b"").count(b"\n"):
            enc_bad.append(rel)
    raw_bn = (ROOT / "tools" / "build_native.py").read_bytes()
    if not raw_bn.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw_bn or raw_bn.replace(b"\r\n", b"").count(b"\n"):
        enc_bad.append("tools/build_native.py")
    check("v3.0.46 改动源码 / 测试 UTF-8 无 BOM + LF，README / 使用说明 / HANDOFF 无 BOM + CRLF，build_native.py BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.46 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
