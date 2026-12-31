"""v3.0.45 回归测试：笔记按钮 / Ctrl 快捷键与常用工具方卡优化（原生 / Tk / Web 三端同步）。

覆盖：
- 版本号同步（native 3.0.45 / app 1.35，保留 v3.0.44 / v1.34 历史记录）与 README / 使用说明 / 指南发布说明；
- app.quick_tools.update_tool：编辑名称 / 目标 / 类型、自动识别与校验、图标按需重提、旧上传副本清理；
- HTTP：POST /api/quick-tools/update（成功 / 缺少 id / 不存在 / 空目标 / 不存在路径）；
- 三端（Web / Tk / 原生）v3.0.45 静态锚点：笔记 ☰ 按钮与 SSH 主机栏同款、「管理」按钮为箭头预留宽度、
  Ctrl+A / Ctrl+B / Ctrl+Z / Ctrl+Y 等快捷键、常用工具圆角正方形卡片（仅图标 + 名称）、右键菜单 打开 / 编辑… / 删除、
  编辑弹窗与 /api/quick-tools/update；
- C# 5 语法约束、NotesDialog / NotesRich / QuickTools 双引号字面量禁用词、缺字字符与文件编码检查。

用法: python tests/v3045_test.py
"""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_v3045_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"
os.environ["ITEXE_QUICK_TOOLS_DRY_RUN"] = "1"
os.environ["ITEXE_OPEN_URL_DRY_RUN"] = "1"

from app import quick_tools  # noqa: E402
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
    handoff = (ROOT / "HANDOFF_v3.0.45.md").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.55 / app 1.45，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync
          and __import__("app").__version__ == "1.48",
          str(version))
    check("文档记录 v3.0.45 / v1.35 三类优化并保留 v3.0.44 / v1.34 历史记录",
          all(k in build_native for k in ("按钮与快捷键优化（v3.0.45", "原生 v3.0.45", "桌面版 v1.35",
                                          "六项界面与笔记增强（v3.0.44", "v3.0.43"))
          and all(k in readme for k in ("v3.0.45", "Setup-3.0.45.exe", "v1.35", "常用工具", "编辑常用工具",
                                        "v3.0.44", "Setup-3.0.44.exe", "v1.34"))
          and all(k in usage_txt for k in ("v1.35 更新", "v3.0.45", "Ctrl+A", "编辑常用工具", "v1.34 更新", "v3.0.44"))
          and "Handoff 文档：Windows AI助手 v3.0.45 / v1.35" in handoff,
          "docs missing")

    print("== 2. 后端：app.quick_tools.update_tool ==")
    calls = []
    orig_extract = quick_tools.extract_icon

    def fake_extract(path):
        calls.append(str(path))
        return "data:image/png;base64,AAAA"

    quick_tools.extract_icon = fake_extract
    try:
        t_cmd = quick_tools.add_tool("控制面板", "control", "auto")
        check("add_tool（供编辑用）：CMD 命令 control → kind=command，提取图标不触发",
              t_cmd["kind"] == "command" and t_cmd["icon"] == "" and calls == [], str(t_cmd))
        alt_file = DATA_DIR / "alt-tool.txt"
        alt_file.write_text("alt tool", encoding="utf-8")
        up_named = quick_tools.update_tool(t_cmd["id"], "系统设置", "ms-settings:", "command")
        check("update_tool：修改名称 / 命令目标 / 类型，保持 id 与 created_at，command 类型图标为空",
              up_named["id"] == t_cmd["id"] and up_named["name"] == "系统设置" and up_named["target"] == "ms-settings:"
              and up_named["kind"] == "command" and up_named["icon"] == "" and up_named["exists"] is True
              and up_named["created_at"] == t_cmd["created_at"] and calls == [], str(up_named))
        up_path = quick_tools.update_tool(t_cmd["id"], "Python 解释器", sys.executable, "path")
        check("update_tool：command → path 时规范化绝对路径、按需提取图标且 exists=true，工具总数不变",
              up_path["kind"] == "path" and os.path.isabs(up_path["target"])
              and up_path["target"] == str(Path(sys.executable).resolve())
              and up_path["icon"] == "data:image/png;base64,AAAA" and calls == [up_path["target"]]
              and len(quick_tools.list_tools()) == 1, str(up_path))
        calls.clear()
        up_same = quick_tools.update_tool(t_cmd["id"], "Python（改名）", up_path["target"], "path")
        check("update_tool：仅改名称 / 目标与类型未变时复用原图标，不重复提取",
              up_same["name"] == "Python（改名）" and up_same["icon"] == "data:image/png;base64,AAAA"
              and calls == [], str(up_same) + " calls=" + str(calls))
        up_alt = quick_tools.update_tool(t_cmd["id"], "", str(alt_file), "path")
        check("update_tool：名称为空自动用文件名，目标变化后重新提取图标",
              up_alt["name"] == "alt-tool" and up_alt["target"] == str(alt_file.resolve())
              and calls == [str(alt_file.resolve())], str(up_alt) + " calls=" + str(calls))
        calls.clear()
        up_back = quick_tools.update_tool(t_cmd["id"], "控制面板", "control", "auto")
        check("update_tool：path → command 清空图标与 source_path，kind 自动识别为 command",
              up_back["kind"] == "command" and up_back["icon"] == "" and up_back["source_path"] == ""
              and up_back["target"] == "control" and up_back["exists"] is True, str(up_back))
        err_empty = raises(ValueError, quick_tools.update_tool, t_cmd["id"], "x", "", "")
        err_missing = raises(ValueError, quick_tools.update_tool, "", "x", "control", "")
        err_notfound = raises(FileNotFoundError, quick_tools.update_tool, "qt-missing", "x", "control", "")
        err_path = raises(ValueError, quick_tools.update_tool, t_cmd["id"], "x", "C:\\NoSuchDir\\missing.exe", "path")
        check("update_tool 校验：空目标「请填写工具路径或 CMD 命令」、缺 id「缺少工具标识」、不存在「常用工具不存在」、坏路径「找不到该文件或目录」",
              "请填写工具路径或 CMD 命令" in err_empty and "缺少工具标识" in err_missing
              and "常用工具不存在" in err_notfound and "找不到该文件或目录" in err_path,
              " / ".join((err_empty, err_missing, err_notfound, err_path)))
        # 旧上传副本清理：仍被其他工具引用时保留；不再被引用时删除
        up_file = quick_tools.upload_tool("dup.txt", "data:text/plain;base64," + base64.b64encode(b"dup").decode("ascii"), "")
        up_file_path = Path(up_file["target"])
        other = quick_tools.add_tool("引用副本", up_file["target"], "path")
        quick_tools.update_tool(up_file["id"], "改名副本", str(alt_file), "path")
        kept_while_used = up_file_path.is_file()
        quick_tools.update_tool(other["id"], "改命令", "control", "command")
        removed_after_unused = not up_file_path.exists()
        check("update_tool：旧上传副本仍被其他工具引用时保留，不再被引用后自动清理",
              kept_while_used and removed_after_unused,
              f"kept={kept_while_used} removed={removed_after_unused}")
    finally:
        quick_tools.extract_icon = orig_extract
    for it in list(quick_tools.list_tools()):
        quick_tools.delete_tool(it["id"])
    check("清理后 list_tools 为空（为 HTTP 路由测试准备干净状态）", quick_tools.list_tools() == [])

    print("== 3. HTTP：POST /api/quick-tools/update ==")
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    req = make_http(base)
    try:
        st, add1 = req("POST", "/api/quick-tools/add", {"name": "控制面板", "target": "control", "kind": "auto"})
        tid = add1["tool"]["id"] if isinstance(add1, dict) and add1.get("tool") else ""
        check("POST /api/quick-tools/add 准备一个 CMD 工具",
              st == 200 and add1.get("ok") is True and len(add1.get("tools") or []) == 1 and bool(tid), str(add1)[:200])
        st_u1, u1 = req("POST", "/api/quick-tools/update", {"id": tid, "name": "系统设置", "target": "ms-settings:", "kind": "command"})
        check("POST /api/quick-tools/update 返回 {ok:true, tool, tools}：修改名称 / 目标 / 类型且不新增工具",
              st_u1 == 200 and u1.get("ok") is True and u1["tool"]["id"] == tid and u1["tool"]["name"] == "系统设置"
              and u1["tool"]["target"] == "ms-settings:" and u1["tool"]["kind"] == "command"
              and len(u1["tools"]) == 1, str(u1)[:240])
        st_u2, u2 = req("POST", "/api/quick-tools/update", {"id": tid, "name": "Python", "target": sys.executable, "kind": "path"})
        check("POST /api/quick-tools/update：类型改为 path，目标规范化为绝对路径且 exists=true",
              st_u2 == 200 and u2.get("ok") is True and u2["tool"]["kind"] == "path"
              and os.path.isabs(u2["tool"]["target"]) and u2["tool"]["exists"] is True
              and len(u2["tools"]) == 1, str(u2)[:240])
        st_e1, e1 = req("POST", "/api/quick-tools/update", {"id": tid, "name": "x", "target": "", "kind": ""})
        st_e2, e2 = req("POST", "/api/quick-tools/update", {"name": "x", "target": "control", "kind": ""})
        st_e3, e3 = req("POST", "/api/quick-tools/update", {"id": "qt-missing", "name": "x", "target": "control", "kind": ""})
        st_e4, e4 = req("POST", "/api/quick-tools/update", {"id": tid, "name": "x", "target": "C:\\NoSuchDir\\missing.exe", "kind": "path"})
        check("POST /api/quick-tools/update 错误处理：空目标 400、缺 id 400（缺少工具标识）、不存在 404（常用工具不存在）、坏路径 400（找不到）",
              st_e1 == 400 and e1.get("ok") is False and "请填写工具路径或 CMD 命令" in str(e1.get("error"))
              and st_e2 == 400 and "缺少工具标识" in str(e2.get("error"))
              and st_e3 == 404 and "常用工具不存在" in str(e3.get("error"))
              and st_e4 == 400 and "找不到该文件或目录" in str(e4.get("error")),
              f"{st_e1}/{st_e2}/{st_e3}/{st_e4}")
        st, dl = req("POST", "/api/quick-tools/delete", {"id": tid})
        check("POST /api/quick-tools/delete 清理编辑测试工具后列表为空",
              st == 200 and dl.get("ok") is True and dl.get("tools") == [], str(dl)[:200])
    finally:
        httpd.shutdown()

    print("== 4. 三端 v3.0.45 静态锚点 ==")
    web_index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    tk_notes = (ROOT / "app" / "desktop" / "notes_window.py").read_text(encoding="utf-8")
    tk_tools = (ROOT / "app" / "desktop" / "quick_tools_window.py").read_text(encoding="utf-8")
    nat_notes = (ROOT / "windows_native" / "NotesDialog.cs").read_text(encoding="utf-8")
    nat_rich = (ROOT / "windows_native" / "NotesRich.cs").read_text(encoding="utf-8")
    nat_tools = (ROOT / "windows_native" / "QuickTools.cs").read_text(encoding="utf-8")
    reg_dialogs = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")

    # ---- Web DOM
    edit_start = web_index.find('id="toolEditModal"')
    edit_html = web_index[edit_start:web_index.find("</main>", edit_start)] if edit_start >= 0 else ""
    tools_start = web_index.find('id="panelTools"')
    tools_end = web_index.find("</section>", tools_start) if tools_start >= 0 else -1
    tools_html = web_index[tools_start:tools_end] if tools_start >= 0 and tools_end > tools_start else ""
    check("Web 常用工具 DOM（v3.0.45）：添加表单为 名称 + 类型 一行、目标整行（按钮区跟进），新增 #toolsMenu 右键菜单与 #toolEditModal 编辑弹窗",
          tools_html != "" and edit_html != ""
          and all(k in tools_html for k in ('id="toolsForm"', 'id="toolName"', 'id="toolKind"', 'id="toolTarget"',
                                            'class="tools-form-target"', 'id="btnToolsAdd"', 'id="btnToolsCancel"', 'id="toolsMenu"'))
          and 0 <= tools_html.find('id="toolName"') < tools_html.find('id="toolKind"') < tools_html.find('id="toolTarget"')
          and all(k in edit_html for k in ('id="toolEditName"', 'id="toolEditKind"', 'id="toolEditTarget"',
                                           'id="btnToolEditSave"', 'id="btnToolEditCancel"', 'id="btnToolEditClose"',
                                           'value="auto"', 'value="path"', 'value="command"')),
          tools_html[:240])

    js_missing = missing(web_app, (
        "const toolsEditState = { id: '' };",
        "function toolsCardMenu(id, x, y)",
        "sshShowMenu('#toolsMenu', x, y, items);",
        "{ label: '打开', icon: 'i-port', action: () => toolsLaunch(id) },",
        "{ label: '编辑…', icon: 'i-pencil', action: () => toolsEditOpen(id) },",
        "{ label: '删除', icon: 'i-trash', danger: true, action: () => toolsDelete(id) },",
        "function toolsEditOpen(id)", "function toolsEditClose()", "async function toolsEditSave()",
        "api('/api/quick-tools/update'", "toolsEditClose();", "toast('已更新常用工具：'",
        "'<strong class=\"tool-name\">' + esc(name) + '</strong>'",
        "$('#toolsGrid').addEventListener('contextmenu'", "e.preventDefault();\n      e.stopPropagation();\n      toolsCardMenu(",
        "$('#btnToolEditSave').addEventListener('click', toolsEditSave);",
        "$('#btnToolEditCancel').addEventListener('click', toolsEditClose);",
        "const toolEditModal = $('#toolEditModal');",
        "const toolsMenuEl = $('#toolsMenu');",
        "function notesEditorSelectAll()", "notesEditorSelectAll();",
        "!e.shiftKey && (e.key === 'a' || e.key === 'A')",
    ))
    js_absent = [k for k in ("class=\"tool-del\"", "data-tool-del", "tool-target", "tool-kind", "toolsKindLabel") if k in web_app]
    check("Web app.js（v3.0.45）：常用工具卡片仅渲染图标 + 名称（无卡片内删除按钮 / 路径 / 类型），右键菜单与编辑弹窗调用 /api/quick-tools/update；"
          "笔记编辑区 Ctrl+A 全选正文、Ctrl+B 加粗",
          not js_missing and not js_absent, "missing=" + str(js_missing) + " absent=" + str(js_absent))

    css_missing = missing(web_css, (
        ".tools-form-grid { display: grid; grid-template-columns: minmax(0, 1fr) 160px;",
        ".tools-form-grid .tools-form-target { grid-column: 1 / -1; }",
        ".tools-form-actions .dark-btn { height: 34px; padding: 0 18px; border-radius: 10px; }",
        ".tools-grid { display: grid; grid-template-columns: repeat(auto-fill, 124px); gap: 14px; align-content: start; justify-content: start; }",
        ".tools-grid.empty { display: none; }",
        "width: 124px; height: 124px;", "border-radius: 18px;",
        ".tool-name { width: 100%; text-align: center;",
        ".tools-empty { flex: 1; min-height: 220px;",
        ".tools-edit-modal { width: 460px; }",
    ))
    check("Web styles.css（v3.0.45）：表单两列（名称 + 类型 / 目标整行）+ 动作行，工具卡 124px 圆角正方形仅图标 + 名称，"
          "空状态铺满区域，编辑弹窗样式就绪，移除旧 .tool-del / .tool-copy 样式",
          not css_missing and ".tool-del" not in web_css and ".tool-copy" not in web_css and ".tool-target" not in web_css,
          "missing=" + str(css_missing))

    # ---- Tk
    tk_notes_missing = missing(tk_notes, (
        "# v3.0.45：侧栏收起 / 展开按钮与 SSH 终端主机栏同款",
        'self.side_toggle_btn = PillButton(title_row, "☰", command=self.toggle_side, bg="#ffffff", fg=C["text2"],',
        'hover_bg=C["hover"], border=C["border"], font=F(10, "bold"),',
        "padx=4, pady=3, width=34, radius=10)",
        'self.editor.bind("<Control-b>", self._on_ctrl_b)',
        'self.editor.bind("<Control-z>", self._on_ctrl_z)',
        'self.editor.bind("<Control-y>", self._on_ctrl_y)',
        'self.editor.bind("<Control-Shift-Z>", self._on_ctrl_y)',
        'self.editor.bind("<Control-Left>", self._on_ctrl_left)',
        'self.editor.bind("<Control-Right>", self._on_ctrl_right)',
        'self.editor.bind("<Control-Shift-Left>", self._on_ctrl_shift_left)',
        'self.editor.bind("<Control-Shift-Right>", self._on_ctrl_shift_right)',
        'self.editor.bind("<Control-BackSpace>", self._on_ctrl_backspace)',
        'self.editor.bind("<Control-Delete>", self._on_ctrl_delete)',
        "def _on_ctrl_b(self", "def _on_ctrl_z(self", "def _on_ctrl_y(self",
        "def _ctrl_move_word(self, direction: int, extend: bool):",
        "def _ctrl_delete_word(self, direction: int):",
        "def _on_ctrl_backspace(self", "def _on_ctrl_delete(self",
    ))
    check("Tk notes_window（v3.0.45）：☰ 按钮与 SSH 主机栏同款（10 号加粗 / 34px / border 色 / padx=4 / radius=10），"
          "补齐 Ctrl+B / Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z / Ctrl+方向键 / Ctrl+Shift+方向键 / Ctrl+Backspace / Ctrl+Delete 绑定与处理",
          not tk_notes_missing and 'border=C["border_strong"], font=F(9.2, "bold"),' not in tk_notes,
          "missing=" + str(tk_notes_missing))

    tk_tools_missing = missing(tk_tools, (
        "_CARD_SIZE = 126", "class QuickToolsWindow", "self.embedded = parent is not None",
        "def _build(self):", "self.head_frame = head", "self.kind_select = RoundedSelect(form_in",
        "def toggle_form(self, show=None):", "def add_from_form(self):", "def _upload_files(self, files):",
        "def open_tool(self, tool_id: str):", "def delete_tool(self, tool_id: str):",
        "def update_tool(self, tool_id: str, name: str, target: str, kind: str):",
        "item = quick_tools.update_tool(tool_id, name, target, kind)",
        "def edit_tool(self, tool_id: str):", 'dlg.title("编辑常用工具")', "def do_save(_event=None):",
        "def _card_menu_labels(self):", 'return ["打开", "编辑…", "删除"]',
        "def _card_menu_items(self, tool_id: str):", '"打开", lambda i=tool_id: self.open_tool(i)',
        '"编辑…", lambda i=tool_id: self.edit_tool(i)', '"删除", lambda i=tool_id: self.delete_tool(i)',
        "def _show_card_menu(self, tool_id: str, event):", "popup_rounded_menu(self.win, int(event.x_root)",
        'w.bind("<Button-3>", menu, add="+")',
        "radius=18, inset=6, autoheight=False, width=_CARD_SIZE, height=_CARD_SIZE",
        'icon_holder = tk.Frame(body, bg=C["panel"], width=52, height=52, cursor="hand2")',
        "def refresh_theme(self):", "def close(self):", "tkdnd", "quick_tools.add_tool", "quick_tools.upload_tool",
        "quick_tools.launch_tool", "quick_tools.delete_tool",
    ))
    check("Tk quick_tools_window（v3.0.45）：卡片 126px 圆角正方形（仅图标 + 名称，无路径文字），类型下拉 RoundedSelect，"
          "右键菜单 打开 / 编辑… / 删除，编辑弹窗可改名称 / 类型 / 目标并调用 quick_tools.update_tool",
          not tk_tools_missing and "tool-target" not in tk_tools and "tool-copy" not in tk_tools,
          "missing=" + str(tk_tools_missing))

    # ---- 原生 NotesDialog.cs
    nat_notes_missing = missing(nat_notes, (
        # v3.0.45：管理按钮预留箭头宽度、☰ 与 SSH 主机栏同款
        "int extra = rb != null && rb.Chevron ? 28 : 15;",
        "titleRow.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 40));",
        'sideToggleBtn = (RoundedButton)Btn("☰", delegate { ToggleSidebar(); });',
        "sideToggleBtn.Margin = new Padding(4, 3, 0, 3);",
        # v3.0.45：编辑器开启原生快捷键 + ProcessCmdKey 分发常用 Ctrl 组合
        "ShortcutsEnabled = true",
        "keyData == (Keys.Control | Keys.A) && notesController.SelectAllFromShortcut()",
        "keyData == (Keys.Control | Keys.Z) && notesController.UndoFromShortcut()",
        "(keyData == (Keys.Control | Keys.Y) || keyData == (Keys.Control | Keys.Shift | Keys.Z)) && notesController.RedoFromShortcut()",
        "keyData == (Keys.Control | Keys.B) && notesController.ToggleBoldFromShortcut()",
        "keyData == (Keys.Control | Keys.Shift | Keys.V) && notesController.PastePlainTextFromShortcut()",
        "internal bool SelectAllFromShortcut()",
        "internal bool UndoFromShortcut()",
        "internal bool RedoFromShortcut()",
        "internal bool ToggleBoldFromShortcut()",
        "internal bool PastePlainTextFromShortcut()",
    ))
    check("原生 NotesDialog.cs（v3.0.45）：「管理」按钮为箭头预留 28px、☰ 列宽 40 且 Margin 与 SSH 一致、编辑区 ShortcutsEnabled=true，"
          "ProcessCmdKey 分发 Ctrl+A / Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z / Ctrl+B / Ctrl+Shift+V 并委托笔记控制器方法",
          not nat_notes_missing, "missing=" + str(nat_notes_missing))

    nat_tools_missing = missing(nat_tools, (
        "internal sealed class QuickToolTile : Control", "Size = new Size(124, 124);",
        "internal Image Icon;", "internal string Title = \"\";", "Shapes.Round(",
        "TextRenderer.DrawText(g, Title ?? \"\"", "// v3.0.45：主界面「常用工具」页签",
        "kindDrop = new RoundedDropDown",
        "kindDrop.SetItems(new object[] { \"自动识别\", \"程序 / 文件路径\", \"CMD 命令\" }, 0);",
        "emptyCard = new RoundedFrame { Dock = DockStyle.Fill", "cardsHost.Controls.Add(emptyCard);",
        "EnableFileDrop(cardsHost);", "EnableFileDrop(emptyCard);",
        "internal async Task UpdateAsync(string id, string name, string target, string kind)",
        "\"api/quick-tools/update\"", "private void EditTool(string id)", "owner.SurfaceDialog(\"编辑常用工具\"",
        "menu.Items.Add(\"打开\"", "menu.Items.Add(\"编辑…\"", "menu.Items.Add(new ToolStripSeparator());",
        "menu.Items.Add(\"删除\"", "tile.ContextMenuStrip = menu;",
        "internal int ToolCountForTest", "internal bool FormVisibleForTest", "internal Control CardsHostForTest",
        "internal Control EmptyCardForTest", "internal bool KindIsRoundedDropDownForTest",
        "internal void ToggleFormForTest(bool show)", "internal string[] ToolNamesForTest()",
        "internal string[] TileMenuTextsForTest(int index)", "internal QuickToolTile[] TilesForTest()",
        "internal async Task<Dictionary<string, object>> UpdateForTest(string id, string name, string target, int kindIndex)",
        "internal async Task<Dictionary<string, object>> AddForTest(string name, string target, int kindIndex)",
        "internal async Task UploadFiles(string[] files)", "internal async Task LaunchAsync(string id, string name)",
        "internal async Task DeleteAsync(string id)", "internal void RefreshTheme()", "DataFormats.FileDrop",
        "backend.Get(\"api/quick-tools\")", "\"api/quick-tools/add\"", "\"api/quick-tools/upload\"",
        "\"api/quick-tools/launch\"", "\"api/quick-tools/delete\"",
    ))
    check("原生 QuickTools.cs（v3.0.45）：空状态卡片 Dock=Fill 铺满卡片区、类型下拉为 RoundedDropDown（无原生 ComboBox）、"
          "新增 QuickToolTile 圆角正方形卡片（仅图标 + 名称）、右键菜单 打开 / 编辑… / 删除、编辑弹窗调用 /api/quick-tools/update",
          not nat_tools_missing and "new ComboBox" not in nat_tools and "RoundedFrame { Dock = DockStyle.Fill, FillColor = Theme.White, BorderColor = Theme.Border, BackColor = Theme.Background" in nat_tools,
          "missing=" + str(nat_tools_missing))

    reg_missing = missing(reg_dialogs, (
        "PASS 笔记快捷操作与按钮布局（v3.0.45）", "PASS 常用工具卡片与表单优化（v3.0.45）",
        "PASS 笔记体验优化（v3.0.44）", "PASS 常用工具与主题（v3.0.44）",
        "notesController.SelectAllFromShortcut()", "notesController.UndoFromShortcut()",
        "notesController.RedoFromShortcut()", "notesController.ToggleBoldFromShortcut()",
        "editor.ShortcutsEnabled", "manageToolBtn.Width - 24 >= manageTextSize.Width",
        "sideToggle.Width - 12 >= toggleGlyphSize.Width", "toolsController.EmptyCardForTest",
        "toolsController.KindIsRoundedDropDownForTest", "toolsController.TilesForTest()",
        "toolsController.TileMenuTextsForTest(0)", "toolsController.UpdateForTest(",
        "toolsController.EmptyVisibleForTest", "QuickToolTile", "nightTile.BackColor",
    ))
    check("原生 RegressionDialogs.cs（v3.0.45）：VerifyNotesDialog 新增 管理按钮宽度 / ☰ 宽度 / Ctrl+A·B·Z·Y 断言，"
          "VerifyQuickTools 改为 空状态铺满 / 圆角下拉 / 方卡 / 右键菜单 / 编辑更新 断言，并保留 v3.0.44 PASS 行",
          not reg_missing, "missing=" + str(reg_missing))

    print("== 5. C# 5 语法约束 / 字面量禁用词 / 缺字字符 / 文件编码 ==")
    cs_tokens = ('$"', "?.", "nameof(", "out var", "out _")
    cs_files = {
        "NotesDialog.cs": nat_notes, "NotesRich.cs": nat_rich, "QuickTools.cs": nat_tools,
        "RegressionDialogs.cs": reg_dialogs,
    }
    bad_tokens = {name: [t for t in cs_tokens if t in src] for name, src in cs_files.items()}
    bad_tokens = {k: v for k, v in bad_tokens.items() if v}
    check("v3.0.45 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）", not bad_tokens, str(bad_tokens))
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
        "web/index.html", "web/app.js", "web/styles.css",
        "app/quick_tools.py", "server.py", "app/__init__.py", "version.json", "tools/version_sync.py",
        "app/desktop/notes_window.py", "app/desktop/quick_tools_window.py",
        "windows_native/NotesDialog.cs", "windows_native/QuickTools.cs", "windows_native/RegressionDialogs.cs",
        "tools/build_native.py", "tests/v3045_test.py", "tests/v3044_test.py", "tests/v3043_test.py",
        "tests/v3042_test.py", "tests/v3040_test.py", "tests/desktop_test.py", "tests/webview2_test.py",
        "README.md", "dist/使用说明.txt", "HANDOFF_v3.0.45.md",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = []
    for rel in changed:
        text = (ROOT / rel).read_text(encoding="utf-8")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("v3.0.45 改动文件无禁用词「\u540c\u4e8b」与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）", not bad, str(bad))

    lf_files = [rel for rel in changed if rel not in ("README.md", "dist/使用说明.txt", "tools/build_native.py", "HANDOFF_v3.0.45.md")]
    enc_bad = []
    for rel in lf_files:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" in raw:
            enc_bad.append(rel)
    for rel in ("README.md", "dist/使用说明.txt", "HANDOFF_v3.0.45.md"):
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw or raw.replace(b"\r\n", b"").count(b"\n"):
            enc_bad.append(rel)
    raw_bn = (ROOT / "tools" / "build_native.py").read_bytes()
    if not raw_bn.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw_bn or raw_bn.replace(b"\r\n", b"").count(b"\n"):
        enc_bad.append("tools/build_native.py")
    check("v3.0.45 改动源码 / 测试 UTF-8 无 BOM + LF，README / 使用说明 / HANDOFF 无 BOM + CRLF，build_native.py BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.45 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
