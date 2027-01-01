"""v3.0.44 回归测试：六项界面与笔记增强（原生 / Tk / Web 三端同步）。

覆盖：
- 版本号同步（native 3.0.44 / app 1.34，保留 v3.0.43 / v1.33 历史记录）与 README / 使用说明 / 指南发布说明；
- app.quick_tools：工具添加（path / command 自动识别与校验）、上传保存与文件复制、启动干跑、删除清理、
  列表 exists、normalize_url 仅允许 http / https；
- app.notes：Markdown 导入导出支持 [文字](网址) 与裸网址链接，独立 HTML 导出保留 <a href>；
- HTTP：GET /api/quick-tools 与 POST /api/quick-tools/{add,upload,delete,launch}、POST /api/open-url、
  PUT/GET /api/ui-state 的 theme（default / night / eye / ink）；
- 三端（Web / Tk / 原生）v3.0.44 静态锚点：主题按钮在模型按钮左侧（四套主题含墨水黑白）、
  笔记单行 7 项工具栏 + 管理菜单、移除大纲栏、侧栏 ☰ 收起、Ctrl+C/V 与网址点击跳转、
  主界面「常用工具」内嵌（笔记右侧）、原生 QuickTools.cs / 主题动态调色板 / VerifyQuickTools；
- C# 5 语法约束、NotesDialog / NotesRich / QuickTools 双引号字面量禁用词、缺字字符与文件编码检查。

用法: python tests/v3044_test.py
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
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_v3044_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"
os.environ["ITEXE_QUICK_TOOLS_DRY_RUN"] = "1"
os.environ["ITEXE_OPEN_URL_DRY_RUN"] = "1"

from app import notes, quick_tools  # noqa: E402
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


class DirectChildCounter(HTMLParser):
    """统计指定 id 元素下的直接子元素开始标签。"""

    def __init__(self, target_id):
        super().__init__(convert_charrefs=True)
        self.target_id = target_id
        self.depth = 0
        self.started = False
        self.done = False
        self.tags = []
        self.ids = []

    def handle_starttag(self, tag, attrs):
        if self.done:
            return
        ad = dict(attrs)
        if not self.started:
            if ad.get("id") == self.target_id:
                self.started = True
                self.depth = 1
            return
        if self.depth == 1:
            self.tags.append(tag)
            if ad.get("id"):
                self.ids.append(ad["id"])
        if tag not in ("input", "img", "br", "hr", "meta", "link"):
            self.depth += 1

    def handle_startendtag(self, tag, attrs):
        if self.done:
            return
        ad = dict(attrs)
        if not self.started:
            if ad.get("id") == self.target_id:
                self.started = True
                self.depth = 1
            return
        if self.depth == 1:
            self.tags.append(tag)
            if ad.get("id"):
                self.ids.append(ad["id"])

    def handle_endtag(self, tag):
        if not self.started or self.done:
            return
        self.depth -= 1
        if self.depth <= 0:
            self.done = True


def main():
    print("== 1. 版本号同步与文档 ==")
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    app_init = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    version_sync = (ROOT / "tools" / "version_sync.py").read_text(encoding="utf-8")
    build_native = (ROOT / "tools" / "build_native.py").read_text(encoding="utf-8-sig")
    readme = ((ROOT / "README.md").read_text(encoding="utf-8") + "\n" + (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    usage_txt = (ROOT / "dist" / "使用说明.txt").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.55 / app 1.45，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync
          and __import__("app").__version__ == "1.48",
          str(version))
    check("文档记录 v3.0.44 / v1.34 六项增强并保留 v3.0.43 / v1.33 历史记录",
          all(k in build_native for k in ("六项界面与笔记增强（v3.0.44", "原生 v3.0.44", "桌面版 v1.34",
                                          "VerifyQuickTools", "v3.0.43", "笔记体验全面优化（v3.0.43"))
          and all(k in readme for k in ("v3.0.44", "Setup-3.0.44.exe", "v1.34", "常用工具", "主题",
                                        "v3.0.43", "Setup-3.0.43.exe", "v1.33", "自动保存", "版本历史", "回收站"))
          and all(k in usage_txt for k in ("v1.34 更新", "v3.0.44", "常用工具", "主题", "v1.33 更新", "v3.0.43")),
          "docs missing")

    print("== 2. 后端：app.quick_tools ==")
    check("quick_tools 常量与干跑：数据文件 quick_tools.json、上传目录 quick_tools_files、上限 60、dry_run 生效",
          quick_tools.TOOLS_PATH.name == "quick_tools.json"
          and quick_tools.FILES_DIR.name == "quick_tools_files"
          and quick_tools.MAX_TOOLS == 60 and quick_tools._dry_run() is True)
    check("normalize_url：允许 http / https / www. / 裸域名并补 http://，拒绝 file / javascript / ftp 与空值",
          quick_tools.normalize_url("https://example.com/a?b=1") == "https://example.com/a?b=1"
          and quick_tools.normalize_url("www.example.com") == "http://www.example.com"
          and quick_tools.normalize_url("example.com/path") == "http://example.com/path"
          and "只支持打开 http / https 网址" in raises(ValueError, quick_tools.normalize_url, "file:///C:/Windows/win.ini")
          and "只支持打开 http / https 网址" in raises(ValueError, quick_tools.normalize_url, "javascript:alert(1)")
          and "只支持打开 http / https 网址" in raises(ValueError, quick_tools.normalize_url, "ftp://a/b")
          and "缺少网址" in raises(ValueError, quick_tools.normalize_url, ""))
    t_cmd = quick_tools.add_tool("控制面板", "control", "auto")
    check("add_tool：CMD 命令自动识别为 kind=command，返回 id / name / target / created_at / exists",
          t_cmd["id"].startswith("qt-") and t_cmd["name"] == "控制面板" and t_cmd["kind"] == "command"
          and t_cmd["target"] == "control" and t_cmd["exists"] is True and bool(t_cmd["created_at"]),
          str(t_cmd))
    t_py = quick_tools.add_tool("Python 解释器", sys.executable, "path")
    check("add_tool：已存在的程序路径识别为 kind=path 并规范化绝对路径",
          t_py["kind"] == "path" and os.path.isabs(t_py["target"]) and t_py["exists"] is True
          and t_py["name"] == "Python 解释器", str(t_py))
    check("add_tool 校验：空目标报「请填写工具路径或 CMD 命令」，path 指向不存在文件报「找不到该文件或目录」",
          "请填写工具路径或 CMD 命令" in raises(ValueError, quick_tools.add_tool, "x", "", "")
          and "找不到该文件或目录" in raises(ValueError, quick_tools.add_tool, "x", "C:\\NoSuchDir\\missing.exe", "path"))
    temp_tool_file = DATA_DIR / "temp-tool.txt"
    temp_tool_file.write_text("temp", encoding="utf-8")
    t_tmp = quick_tools.add_tool("临时工具", str(temp_tool_file), "path")
    temp_tool_file.unlink()
    lst_after_unlink = quick_tools.list_tools()
    found_tmp = next((x for x in lst_after_unlink if x["id"] == t_tmp["id"]), None)
    check("list_tools：返回全部工具并附带 exists（删除磁盘文件后 path 工具 exists=false，command 工具恒为 true）",
          found_tmp is not None and found_tmp["exists"] is False
          and next(x for x in lst_after_unlink if x["id"] == t_cmd["id"])["exists"] is True
          and (DATA_DIR / "quick_tools.json").is_file())
    up = quick_tools.upload_tool("sample-tool.txt", "data:text/plain;base64," + base64.b64encode(b"tool content").decode("ascii"), "")
    up_path = Path(up["target"])
    check("upload_tool：保存上传文件到 quick_tools_files，默认名称取文件名去扩展名，kind=path 且 exists=true",
          up["name"] == "sample-tool" and up["kind"] == "path" and up_path.is_file()
          and up_path.parent.resolve() == quick_tools.FILES_DIR.resolve()
          and up_path.read_bytes() == b"tool content" and up["exists"] is True,
          str(up))
    check("upload_tool / delete_tool 校验：空内容报「文件内容为空」，无效 ID 报「常用工具不存在」/「缺少工具标识」",
          "文件内容为空" in raises(ValueError, quick_tools.upload_tool, "empty.txt", "", "")
          and "常用工具不存在" in raises(FileNotFoundError, quick_tools.delete_tool, "qt-missing")
          and "缺少工具标识" in raises(ValueError, quick_tools.delete_tool, ""))
    lr_cmd = quick_tools.launch_tool(t_cmd["id"])
    lr_up = quick_tools.launch_tool(up["id"])
    check("launch_tool 干跑：CMD 命令与上传文件均返回 ok / dry_run / kind / target，不实际启动",
          lr_cmd.get("ok") is True and lr_cmd.get("dry_run") is True and lr_cmd.get("kind") == "command"
          and lr_cmd.get("target") == "control" and lr_up.get("ok") is True and lr_up.get("dry_run") is True
          and lr_up.get("target") == str(up_path)
          and "常用工具不存在" in raises(FileNotFoundError, quick_tools.launch_tool, "qt-missing"))
    del_up = quick_tools.delete_tool(up["id"])
    check("delete_tool：移除记录并删除 quick_tools_files 内的上传副本，其余工具保留",
          del_up["ok"] is True and del_up["deleted"] == up["id"] and not up_path.exists()
          and all(x["id"] != up["id"] for x in del_up["tools"])
          and any(x["id"] == t_cmd["id"] for x in del_up["tools"]))
    for it in list(quick_tools.list_tools()):
        quick_tools.delete_tool(it["id"])
    check("清理后 list_tools 为空（为 HTTP 路由测试准备干净状态）", quick_tools.list_tools() == [])

    print("== 3. 后端：Markdown 链接导入导出与独立 HTML 导出 ==")
    imp_link = notes.import_markdown_text("", "链接笔记.md", "查看 [示例](https://example.com/a) 与 https://example.org/b 结束")
    check("import_markdown_text：Markdown 链接 [文字](网址) 与裸网址（http / https）转 <a href> 富文本",
          imp_link["ok"] is True
          and '<a href="https://example.com/a">示例</a>' in imp_link["content"]
          and '<a href="https://example.org/b">https://example.org/b</a>' in imp_link["content"],
          imp_link.get("content", "")[:240])
    md_back = notes.export_markdown_note(imp_link["path"])["content"]
    html_doc = notes.export_html_note(imp_link["path"])["content"]
    check("export_markdown_note / export_html_note：导出 Markdown 保留 [文字](网址) 链接，独立 HTML 保留 <a href>",
          "[示例](https://example.com/a)" in md_back and "(https://example.org/b)" in md_back
          and '<a href="https://example.com/a">示例</a>' in html_doc
          and '<a href="https://example.org/b">' in html_doc,
          md_back[:200])

    print("== 4. HTTP：/api/quick-tools* / /api/open-url / /api/ui-state theme ==")
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    req = make_http(base)
    try:
        st, lst = req("GET", "/api/quick-tools")
        check("GET /api/quick-tools 返回 {ok:true, tools:[...]}",
              st == 200 and lst.get("ok") is True and lst.get("tools") == [], str(lst)[:200])

        st, add1 = req("POST", "/api/quick-tools/add", {"name": "控制面板", "target": "control", "kind": "auto"})
        check("POST /api/quick-tools/add 添加 CMD 命令（control）并返回 tool 与最新 tools 列表",
              st == 200 and add1.get("ok") is True and add1["tool"]["kind"] == "command"
              and add1["tool"]["name"] == "控制面板" and len(add1["tools"]) == 1, str(add1)[:240])
        ctrl_id = add1["tool"]["id"]
        st_bad1, bad1 = req("POST", "/api/quick-tools/add", {"name": "", "target": "", "kind": "auto"})
        st_bad2, bad2 = req("POST", "/api/quick-tools/add", {"name": "x", "target": "C:\\NoSuchDir\\nope.exe", "kind": "path"})
        check("POST /api/quick-tools/add 错误处理：空目标 400（请填写）、不存在的路径 400（找不到）",
              st_bad1 == 400 and bad1.get("ok") is False and "请填写工具路径或 CMD 命令" in str(bad1.get("error"))
              and st_bad2 == 400 and "找不到该文件或目录" in str(bad2.get("error")))

        st, lr = req("POST", "/api/quick-tools/launch", {"id": ctrl_id})
        check("POST /api/quick-tools/launch 干跑打开 CMD 命令：ok=true、dry_run=true、target=control",
              st == 200 and lr.get("ok") is True and lr.get("dry_run") is True and lr.get("kind") == "command"
              and lr.get("target") == "control", str(lr)[:200])
        st_l404, l404 = req("POST", "/api/quick-tools/launch", {"id": "qt-missing"})
        check("POST /api/quick-tools/launch 不存在的工具返回 404（常用工具不存在）",
              st_l404 == 404 and l404.get("ok") is False and "常用工具不存在" in str(l404.get("error")))

        st, up1 = req("POST", "/api/quick-tools/upload", {
            "filename": "http-tool.txt", "data": "data:text/plain;base64," + base64.b64encode(b"http tool").decode("ascii"), "name": ""})
        check("POST /api/quick-tools/upload 上传文件创建工具（名称取 http-tool，kind=path，tools 数量变为 2）",
              st == 200 and up1.get("ok") is True and up1["tool"]["name"] == "http-tool"
              and up1["tool"]["kind"] == "path" and len(up1["tools"]) == 2
              and Path(up1["tool"]["target"]).is_file(), str(up1)[:240])
        up_id = up1["tool"]["id"]
        st_ue, ue = req("POST", "/api/quick-tools/upload", {"filename": "empty.txt", "data": "", "name": ""})
        check("POST /api/quick-tools/upload 空文件内容返回 400（文件内容为空）",
              st_ue == 400 and ue.get("ok") is False and "文件内容为空" in str(ue.get("error")))

        st, dl = req("POST", "/api/quick-tools/delete", {"id": up_id})
        check("POST /api/quick-tools/delete 删除上传工具，返回 deleted 与剩余 tools（1 项）",
              st == 200 and dl.get("ok") is True and dl.get("deleted") == up_id
              and len(dl.get("tools") or []) == 1 and not Path(up1["tool"]["target"]).exists(), str(dl)[:200])
        st_de, de = req("POST", "/api/quick-tools/delete", {})
        check("POST /api/quick-tools/delete 缺少 id 返回 400（缺少工具标识）",
              st_de == 400 and de.get("ok") is False and "缺少工具标识" in str(de.get("error")))
        st_un, un = req("POST", "/api/quick-tools/unknown", {})
        check("POST /api/quick-tools/<未知> 返回 404（接口不存在）",
              st_un == 404 and un.get("ok") is False and "接口不存在" in str(un.get("error")))
        st, dl2 = req("POST", "/api/quick-tools/delete", {"id": ctrl_id})
        check("POST /api/quick-tools/delete 删除剩余控制面板工具后列表为空",
              st == 200 and dl2.get("ok") is True and dl2.get("tools") == [] and dl2.get("deleted") == ctrl_id)

        st, ou1 = req("POST", "/api/open-url", {"url": "www.example.com/x"})
        st, ou2 = req("POST", "/api/open-url", {"url": "https://example.com/a?b=1"})
        check("POST /api/open-url 干跑：www. 自动补 http://，https 原样返回，仅允许 http / https",
              st == 200 and ou1.get("ok") is True and ou1.get("url") == "http://www.example.com/x"
              and ou1.get("dry_run") is True and ou2.get("url") == "https://example.com/a?b=1")
        st_ob1, ob1 = req("POST", "/api/open-url", {"url": "file:///C:/Windows/win.ini"})
        st_ob2, ob2 = req("POST", "/api/open-url", {"url": "javascript:alert(1)"})
        st_ob3, ob3 = req("POST", "/api/open-url", {})
        check("POST /api/open-url 错误处理：file / javascript 协议 400（只支持打开 http / https 网址），缺少网址 400",
              st_ob1 == 400 and "只支持打开 http / https 网址" in str(ob1.get("error"))
              and st_ob2 == 400 and "只支持打开 http / https 网址" in str(ob2.get("error"))
              and st_ob3 == 400 and "缺少网址" in str(ob3.get("error")))

        st, s1 = req("PUT", "/api/ui-state", {"theme": "ink"})
        _, g1 = req("GET", "/api/ui-state")
        st, s2 = req("PUT", "/api/ui-state", {"theme": "bogus-theme"})
        _, g2 = req("GET", "/api/ui-state")
        st, s3 = req("PUT", "/api/ui-state", {"theme": "night"})
        _, g3 = req("GET", "/api/ui-state")
        st, s4 = req("PUT", "/api/ui-state", {"theme": "default"})
        _, g4 = req("GET", "/api/ui-state")
        check("PUT/GET /api/ui-state 支持 theme（default / night / eye / ink），非法值忽略并保留上次选择",
              st == 200 and s1.get("ok") is True and s1["state"].get("theme") == "ink" and g1.get("theme") == "ink"
              and s2.get("ok") is True and g2.get("theme") == "ink"
              and s3["state"].get("theme") == "night" and g3.get("theme") == "night"
              and s4["state"].get("theme") == "default" and g4.get("theme") == "default")
    finally:
        httpd.shutdown()

    print("== 5. 三端 v3.0.44 静态锚点 ==")
    web_index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    tk_ctrl = (ROOT / "app" / "desktop" / "controller.py").read_text(encoding="utf-8")
    tk_notes = (ROOT / "app" / "desktop" / "notes_window.py").read_text(encoding="utf-8")
    tk_theme = (ROOT / "app" / "desktop" / "theme.py").read_text(encoding="utf-8")
    tk_tools = (ROOT / "app" / "desktop" / "quick_tools_window.py").read_text(encoding="utf-8")
    nat_program = (ROOT / "windows_native" / "Program.cs").read_text(encoding="utf-8")
    nat_notes = (ROOT / "windows_native" / "NotesDialog.cs").read_text(encoding="utf-8")
    nat_rich = (ROOT / "windows_native" / "NotesRich.cs").read_text(encoding="utf-8")
    nat_cards = (ROOT / "windows_native" / "DirectCards.cs").read_text(encoding="utf-8")
    nat_tools = (ROOT / "windows_native" / "QuickTools.cs").read_text(encoding="utf-8")
    reg_dialogs = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")

    top_start = web_index.find('class="top-actions"')
    top_end = web_index.find("</header>", top_start) if top_start >= 0 else -1
    top_html = web_index[top_start:top_end] if top_start >= 0 and top_end > top_start else ""
    check("Web 顶栏（v3.0.44）：模型按钮左侧为四套主题选择器（默认 / 黑夜主题 / 护眼 / 墨水），「笔记」右侧新增「常用工具」页签",
          top_html != ""
          and 0 <= top_html.find('id="themePicker"') < top_html.find('class="model-picker"')
          and 0 <= top_html.find('id="btnNotes"') < top_html.find('id="btnQuickTools"') < top_html.find('id="btnFixes"')
          and all(k in top_html for k in (
              'id="btnTheme"', 'id="themeLabel"', 'id="themeMenu"', 'data-theme="default"', 'data-theme="night"',
              'data-theme="eye"', 'data-theme="ink"', '默认主题', '黑夜主题', '护眼主题', '墨水主题'))
          and 'id="btnQuickTools"' in web_index and '>常用工具</button>' in top_html,
          top_html[:200])

    p_start = web_index.find('id="panelNotes"')
    p_end = web_index.find('id="panelTools"', p_start) if p_start >= 0 else -1
    panel_html = web_index[p_start:p_end] if p_start >= 0 and p_end > p_start else ""
    manage_html = panel_html[panel_html.find('id="notesManageMenu"'):] if 'id="notesManageMenu"' in panel_html else ""
    tc = DirectChildCounter("notesTools")
    tc.feed(web_index)
    manage_ids = ("btnNotesImport", "btnNotesExportMd", "btnNotesExport", "btnNotesInsertImage", "btnNotesTag",
                  "btnNotesFilterTag", "btnNotesHistory", "btnNotesTrash", "btnNotesBackup", "btnNotesOpenDir")
    check("Web 笔记 DOM（v3.0.44）：#notesTools 为 7 项单行工具栏（保存 / 加粗 / 代码块 / 文字颜色 / 背景色 / 字号 / 管理 ▼）；"
          "管理菜单收纳 10 项；☰ 侧栏收起按钮就绪；大纲栏与第二行快捷操作已移除",
          tc.started and len(tc.tags) == 9
          and tc.ids == ["btnNotesSave", "btnNotesBold", "btnNotesCode", "notesSizeWrap", "notesManageWrap"]
          and 'id="btnNotesManage"' in panel_html and '>管理 ▼</button>' in panel_html
          and 'id="notesManageMenu"' in panel_html
          and all(('id="%s"' % i) in manage_html for i in manage_ids)
          and 'id="btnNotesToggleSide"' in panel_html and '>☰</button>' in panel_html
          and not any(k in panel_html for k in ('id="notesOutline"', 'id="notesOutlineSide"', 'id="notesQuickActions"')),
          f"tags={tc.tags} ids={tc.ids}")

    tools_start = web_index.find('id="panelTools"')
    tools_end = web_index.find("</section>", tools_start) if tools_start >= 0 else -1
    tools_html = web_index[tools_start:tools_end] if tools_start >= 0 and tools_end > tools_start else ""
    check("Web 常用工具 DOM（v3.0.44）：主界面内嵌 #panelTools（位于笔记之后，非独立弹窗），含添加表单（名称 / 目标 / 类型 auto·path·command）、"
          "选择文件 / 添加工具 / 刷新 / 卡片区 / 空状态 / 拖拽区与文件夹输入",
          tools_html != "" and web_index.find('id="panelNotes"') < tools_start
          and all(k in tools_html for k in (
              'id="toolsWorkspace"', 'id="toolsForm"', 'id="toolName"', 'id="toolTarget"', 'id="toolKind"',
              'value="auto"', 'value="path"', 'value="command"', 'id="btnToolsAdd"', 'id="btnToolsCancel"',
              'id="btnToolsPickFile"', 'id="btnToolsToggleForm"', 'id="toolsGrid"', 'id="toolsEmpty"',
              'id="toolsDrop"', 'id="toolsDropMask"', 'id="toolsFileInput"')),
          tools_html[:200])

    js_missing = missing(web_app, (
        "const THEME_LABELS = { default: '默认', night: '黑夜主题', eye: '护眼', ink: '墨水' };",
        "const THEME_NAMES = { default: '默认主题', night: '黑夜主题', eye: '护眼主题', ink: '墨水主题' };",
        "function themeApply(name, persist)", "root.setAttribute('data-theme', t);",
        "saveUi({ theme: t });", "function notesOpenUrl(url)",
        "api('/api/open-url', { method: 'POST', body: { url: raw } })",
        "function notesLinkifyEditor(silent)", "a.className = 'notes-link';", "NOTES_URL_RE",
        "function notesSetSideCollapsed(collapsed)", "ws.classList.toggle('notes-side-collapsed'",
        "function notesToggleSide()", "function notesManageMenuClose()", "function notesManageMenuToggle()",
        "e.target.closest('a.notes-link')", "$('#btnQuickTools').addEventListener('click', () => { switchTab('tools'); });",
        "$('#btnSettings').addEventListener('click', openSettings);", "$('#btnClear').addEventListener('click', clearChat);",
        "$('#btnReport').addEventListener('click', openReportModal);",
        "$('#btnNotesToggleSide').addEventListener('click', notesToggleSide);",
        "$('#btnNotesManage').addEventListener('click'", "$('#btnTheme').addEventListener('click'",
        "function toolsRender()", "async function toolsRefresh()", "api('/api/quick-tools')",
        "async function toolsAdd()", "api('/api/quick-tools/add'", "async function toolsUploadFiles(files)",
        "api('/api/quick-tools/upload'", "async function toolsLaunch(id)", "api('/api/quick-tools/launch'",
        "async function toolsDelete(id)", "api('/api/quick-tools/delete'", "if (tab === 'tools') openToolsView();",
        "$('#toolsDrop')", "toolsDropEl.addEventListener('drop'",
    ))
    check("Web app.js（v3.0.44）：四套主题应用与持久化、网址识别 / 打开 / 链接点击、侧栏收起、管理菜单、常用工具页 CRUD 与拖拽上传，"
          "移除旧大纲函数",
          not js_missing
          and not any(k in web_app for k in ("function notesUpdateOutline()", "function notesJumpToOutline(",
                                              "notes-outline-item", "notesQuickActions")),
          "missing=" + str(js_missing))

    css_missing = missing(web_css, (
        'html[data-theme="night"]', 'html[data-theme="eye"]', 'html[data-theme="ink"]',
        "--bg: #0f1419", "--bg: #e9e2cf", "--bg: #f1f1f1",
        ".notes-workspace.notes-side-collapsed .notes-side { display: none; }",
        ".notes-editor a.notes-link", 'html[data-theme="ink"] .notes-editor *', "color: #111111 !important;",
        'html[data-theme="ink"] img { filter: grayscale(1); }', ".notes-manage-menu", ".theme-menu", ".theme-item",
        ".tools-panel", ".tools-form", ".tools-grid", ".tool-card", ".tools-drop",
    ))
    check("Web styles.css（v3.0.44）：四套主题变量与弹窗 / 面板统一覆盖、墨水主题笔记强制黑白与图片灰度、侧栏收起、"
          "管理菜单与常用工具卡片样式",
          not css_missing and "html[data-theme]:not([data-theme=\"default\"]) :is(" in web_css,
          "missing=" + str(css_missing))

    tk_ctrl_missing = missing(tk_ctrl, (
        "self.model_pill = PillButton(right_box", "self.theme_btn = PillButton(right_box",
        'self.theme_btn.pack(side="right"', '("📝 笔记", self.open_notes, "🧰 常用工具", self.open_tools),',
        "self.side_tools_btn = b2", "self.panel_tools = tk.Frame(self.panel_holder",
        "def _ensure_tools_embedded", "QuickToolsWindow(self, parent=self.panel_tools)", "def open_tools(self)",
        'elif tab == "tools":', "target = self.panel_tools", "def open_theme_menu(self)",
        "def set_theme(self, name: str, persist: bool = False)",
        '"theme": normalize_theme(getattr(self, "theme", "default"))', "def open_url(self, url: str) -> bool",
        "self._last_opened_url = target", "ITEXE_OPEN_URL_DRY_RUN",
    ))
    check("Tk controller（v3.0.44）：顶栏 model_pill 左侧 theme_btn、侧栏「笔记」右侧并排「🧰 常用工具」与内嵌 panel_tools、"
          "四套主题 set_theme 写入 ui_state.json、open_url 干跑",
          not tk_ctrl_missing
          and 0 <= tk_ctrl.find("self.model_pill = PillButton(right_box") < tk_ctrl.find("self.theme_btn = PillButton(right_box"),
          "missing=" + str(tk_ctrl_missing))

    tk_theme_missing = missing(tk_theme, (
        "THEMES = {", '"night": _make_palette(', '"eye": _make_palette(', '"ink": _make_palette(',
        'bg="#0f1419"', 'bg="#e9e2cf"', 'bg="#f1f1f1"', "def normalize_theme(", "def set_palette(",
        "def apply_theme(root: tk.Misc, name: str) -> str:", "def _recolor_widget(w: tk.Misc, cmap: dict) -> None:",
        "isinstance(w, tk.Toplevel)", "isinstance(w, tk.Text)", 'tag.startswith("fg_")', 'tag.startswith("bg_")',
        "def _known_toplevels(", "def out_extra_toplevels(",
    ))
    check("Tk theme.py（v3.0.44）：THEMES 四套主题（黑夜主题 #0f1419 / 护眼 #e9e2cf / 墨水 #f1f1f1）、apply_theme 递归重着色"
          "（含 Toplevel 弹窗、Canvas、Text 的 fg_/bg_ 颜色标签）",
          not tk_theme_missing, "missing=" + str(tk_theme_missing))

    tk_notes_missing = missing(tk_notes, (
        'self.save_btn = tool("保存"', 'self.bold_btn = tool("加粗"', 'self.code_btn = tool("代码块"',
        'self.color_btn = tool("文字颜色"', 'self.bg_btn = tool("背景色"', 'self.size_btn = tool("字号"',
        'self.manage_btn = tool("管理 ▼"', "self.extra_row = extra",
        'self.export_btn = PillButton(extra, "导出"', 'self.open_dir_btn = PillButton(extra, "打开目录"',
        "def _manage_menu_items(self)", "def open_manage_menu(self)", "def toggle_side(self)",
        'self.side_toggle_btn = PillButton(title_row, "☰"', "self._side_collapsed",
        'self.editor.bind("<Control-c>", self._on_ctrl_c)', 'self.editor.bind("<Control-v>", self._on_ctrl_v)',
        'self.editor.bind("<Control-x>", self._on_ctrl_x)', 'self.editor.bind("<Control-Insert>", self._on_ctrl_c)',
        'self.editor.bind("<Shift-Insert>", self._on_ctrl_v)', "def _on_ctrl_c(self", "def _on_ctrl_x(self",
        "def _on_ctrl_v(self", "def _apply_link_tags(self)", "def _link_at_event(self, event) -> str:",
        "def _on_editor_click(self", "def open_link_at_cursor(self)",
        'self.editor_menu.add_command(label="打开网址"', "def _apply_theme_colors(self)", "def refresh_theme(self)",
    ))
    check("Tk notes_window（v3.0.44）：标题下单行 7 项编辑按钮（含「管理 ▼」）+ 隐藏旧 extra 按钮、管理菜单 10 项、☰ 侧栏收起、"
          "Ctrl+C/X/V 与 Insert 绑定、网址识别（link 标签 / 点击打开 / 右键打开网址）、主题标签色强制黑白且保留原色、移除大纲栏",
          not tk_notes_missing
          and "self.outline_list" not in tk_notes
          and "_update_outline" not in tk_notes
          and "_on_outline_select" not in tk_notes,
          "missing=" + str(tk_notes_missing))

    tk_tools_missing = missing(tk_tools, (
        "class QuickToolsWindow", "self.embedded = parent is not None", "self.name_var", "self.target_var",
        "self.kind_select", "def toggle_form(self, show=None)", "def add_from_form(self)", "def _upload_files(self, files)",
        "def open_tool(self, tool_id: str)", "def delete_tool(self, tool_id: str)", "def refresh_theme(self)",
        "def close(self)", "quick_tools.add_tool", "quick_tools.upload_tool", "quick_tools.launch_tool",
        "quick_tools.delete_tool", "tkdnd",
    ))
    check("Tk quick_tools_window.py（v3.0.44）：内嵌常用工具面板（name_var / target_var / kind_select、表单添加、上传文件、"
          "打开、删除、换肤与可选 tkdnd 拖拽）",
          not tk_tools_missing, "missing=" + str(tk_tools_missing))

    nat_prog_missing = missing(nat_program, (
        "private RoundedButton chatTab,commandTab,sshTab,pendingTab,opsTab,themeButton,toolsTabButton;",
        "themeButton = (RoundedButton)Btn(ThemeButtonText(), (s, e) => ShowThemeMenu());",
        "top.Controls.Add(themeButton, 2, 0);", 'toolsTabButton = (RoundedButton)Btn("常用工具", (s, e) => OpenTools());',
        "notesTabButton, toolsTabButton, fixesButton", "if (notes) EnsureNotesPanel();", "if (tools) EnsureToolsPanel();",
        "if (notesTabButton != null) notesTabButton.SelectedStyle = notes;",
        "if (toolsTabButton != null) toolsTabButton.SelectedStyle = tools;",
        'return "主题：" + Theme.LabelOf(Theme.Current);', "private void ShowThemeMenu()", "黑夜主题", "护眼主题",
        "墨水主题", "默认主题", "private void ApplyTheme(string name, bool persist)", "Theme.Apply(this, target);",
        "notesController.RefreshTheme(notesContentBefore);", "toolsController.RefreshTheme();",
        'SavePreference(J.Make("theme", target));', 'ApplyTheme(J.Str(prefs, "theme", "default"), false);',
        "Observe(toolsController.UploadFiles(dropped));",
    ))
    check("原生 Program.cs（v3.0.44）：顶栏模型按钮左侧 themeButton（主题：… 四选菜单）、笔记右侧 toolsTabButton、"
          "SwitchTabMode 支持 tools、ApplyTheme 联动笔记 / 常用工具 / ui_state 持久化与启动恢复、拖拽文件落入常用工具面板上传",
          not nat_prog_missing, "missing=" + str(nat_prog_missing))

    nat_cards_missing = missing(nat_cards, (
        "internal static class Theme", "internal static string Current", "internal static string Normalize(string name)",
        "internal static string LabelOf(string name)", "internal static Color Mix(Color a, Color b, float t)",
        "internal static void Apply(Control root, string name)", 'ApplyTitleBar(root as Form, target == "night")',
        "internal static void ApplyTitleBar(Form form, bool dark)", "DwmSetWindowAttribute",
        "ToolStripManager.Renderer = new ThemeMenuRenderer();", "internal sealed class ThemeMenuRenderer",
        "internal sealed class ThemeColorTable",
        "p.Background = Color.FromArgb(15, 20, 25)", "p.Background = Color.FromArgb(233, 226, 207)",
        "p.Background = Color.FromArgb(241, 241, 241)",
    ))
    check("原生 DirectCards.cs Theme（v3.0.44）：动态调色板四套主题（黑夜 #0f1419 / 护眼 #e9e2cf / 墨水 #f1f1f1）、"
          "Theme.Apply 递归重着色 + 深色标题栏 DwmSetWindowAttribute + ThemeMenuRenderer 圆角菜单跟随",
          not nat_cards_missing, "missing=" + str(nat_cards_missing))

    nat_notes_missing = missing(nat_notes, (
        'manageBtn = (RoundedButton)Btn("管理", delegate { ShowManageMenu(); });', "manageBtn.Chevron = true;",
        "private List<RoundedMenuItem> BuildManageMenu()", "private void ShowManageMenu()",
        "internal string[] ManageMenuTextsForTest()", "internal void ToggleSidebar()", "internal bool SideCollapsed",
        "internal bool CopyFromShortcut()", "internal bool CutFromShortcut()", "internal bool PasteFromShortcut()",
        "keyData == (Keys.Control | Keys.C) && notesController.CopyFromShortcut()",
        "keyData == (Keys.Control | Keys.X) && notesController.CutFromShortcut()",
        "keyData == (Keys.Control | Keys.V) && notesController.PasteFromShortcut()",
        "editor.SelectedText = text;", "DetectUrls = true", "editor.LinkClicked",
        "private void ApplyLinkFormatting()", "internal void HandleLinkClicked(string linkText)",
        "internal async Task OpenUrlViaBackendAsync(string url)", 'backend.Post("api/open-url"',
        "internal string EditorContentForSave()", "internal void RefreshTheme()", "internal void RefreshTheme(string htmlOverride)",
        "BuildEditorRtf(html, ink)",
    ))
    show_btn_absent = [b for b in ("new ComboBox", "editor.Paste(DataFormats.GetFormat(DataFormats.UnicodeText))",
                                   "outlineList", "AccessibleName = \"笔记大纲\"", "UpdateOutline(", "JumpToOutline(")
                       if b in nat_notes]
    check("原生 NotesDialog.cs（v3.0.44）：单行 7 项工具栏 + 管理箭头按钮与菜单项钩子、☰ 侧栏收起、ProcessCmdKey 委托 "
          "Copy/Cut/PasteFromShortcut 与 SelectedText 插入、DetectUrls + LinkClicked + open-url、墨水文 RefreshTheme 与原色保留；"
          "无 ComboBox / 旧大纲 / 旧 Paste(DataFormat)",
          not nat_notes_missing and not show_btn_absent,
          "missing=" + str(nat_notes_missing) + " absent=" + str(show_btn_absent))

    nat_rich_missing = missing(nat_rich, (
        "internal static string BuildEditorRtf(string content)", "internal static string BuildEditorRtf(string content, bool ink)",
        "internal static string BuildRtf(List<RichBlock> sourceBlocks, bool ink)",
        "ink ? Color.FromArgb(17, 17, 17) : Color.FromArgb(InkR, InkG, InkB)", "if (!ink)",
        "private static bool TryMakeDib(string uri, bool gray,", "AppendRtfImage(sb, r.ImageUri, ink)", "if (gray)",
    ))
    check("原生 NotesRich.cs（v3.0.44）：BuildEditorRtf / BuildRtf 增加 ink 参数，墨水主题强制 #111111 文字、忽略原色与背景色、"
          "图片灰度输出并保留默认主题原有配色",
          not nat_rich_missing, "missing=" + str(nat_rich_missing))

    nat_tools_missing = missing(nat_tools, (
        "private void OpenTools()", "private void EnsureToolsPanel()", "private sealed class QuickToolsPanel",
        "private Control toolsPanel;", "private QuickToolsPanel toolsController;",
        'backend.Get("api/quick-tools")', '"api/quick-tools/add"', '"api/quick-tools/upload"',
        '"api/quick-tools/launch"', '"api/quick-tools/delete"', "DataFormats.FileDrop", "DragDrop",
        "internal int ToolCountForTest", "internal bool FormVisibleForTest", "internal Control CardsHostForTest",
        "internal void ToggleFormForTest(bool show)", "internal string[] ToolNamesForTest()",
        "internal async Task<Dictionary<string, object>> AddForTest(string name, string target, int kindIndex)",
        "internal async Task UploadFiles(string[] files)", "internal async Task LaunchAsync(string id, string name)",
        "internal async Task DeleteAsync(string id)", "internal void RefreshTheme()",
    ))
    check("原生 QuickTools.cs（v3.0.44）：主界面内嵌工具面板（列表 / 添加表单 / 上传 / 拖拽 / 打开 / 删除 / 换肤 / 测试钩子），"
          "调用 /api/quick-tools* 路由",
          not nat_tools_missing, "missing=" + str(nat_tools_missing))

    reg_missing = missing(reg_dialogs, (
        "private async Task VerifyNotesDialog(string directory, Action<string> log)",
        "private async Task VerifyQuickTools(string directory, Action<string> log)",
        "PASS 笔记内嵌视图（v3.0.42）", "PASS 笔记体验优化（v3.0.44）", "PASS 常用工具与主题（v3.0.44）",
        "ManageMenuTextsForTest()", "notesController.SideCollapsed", "notesController.HandleLinkClicked(",
        "notesController.CopyFromShortcut()", "notesController.PasteFromShortcut()",
        "await VerifyQuickTools(directory, log);", "await toolsController.AddForTest(",
        "await toolsController.UploadFiles(", "ApplyTheme(\"night\", true)", "toolsController.ToolCountForTest",
    ))
    check("原生 RegressionDialogs.cs（v3.0.44）：VerifyNotesDialog 升级（管理菜单 / 侧栏收起 / Ctrl+C·V / 网址点击 / 墨水文）"
          "并新增 VerifyQuickTools（常用工具添加·打开干跑·上传·删除·四套主题·ui_state 持久化），保留 v3.0.42 PASS",
          not reg_missing, "missing=" + str(reg_missing))

    print("== 6. C# 5 语法约束 / 字面量禁用词 / 缺字字符 / 文件编码 ==")
    cs_tokens = ('$"', "?.", "nameof(", "out var", "out _")
    cs_files = {
        "NotesDialog.cs": nat_notes, "NotesRich.cs": nat_rich, "QuickTools.cs": nat_tools,
        "RegressionDialogs.cs": reg_dialogs, "Program.cs": nat_program, "DirectCards.cs": nat_cards,
    }
    bad_tokens = {name: [t for t in cs_tokens if t in src] for name, src in cs_files.items()}
    bad_tokens = {k: v for k, v in bad_tokens.items() if v}
    check("v3.0.44 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）", not bad_tokens, str(bad_tokens))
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
        "app/quick_tools.py", "app/notes.py", "server.py", "app/__init__.py", "version.json", "tools/version_sync.py",
        "app/desktop/theme.py", "app/desktop/controller.py", "app/desktop/notes_window.py",
        "app/desktop/quick_tools_window.py",
        "windows_native/NotesDialog.cs", "windows_native/NotesRich.cs", "windows_native/QuickTools.cs",
        "windows_native/Program.cs", "windows_native/DirectCards.cs", "windows_native/NativeVisuals.cs",
        "windows_native/RoundedMenu.cs", "windows_native/ThemedDialogs.cs", "windows_native/RegressionDialogs.cs",
        "tools/build_native.py", "tests/v3044_test.py", "tests/v3043_test.py", "tests/v3042_test.py",
        "tests/v3041_test.py", "tests/v3040_test.py", "tests/v3039_test.py", "tests/v3038_test.py",
        "tests/desktop_test.py", "tests/webview2_test.py", "tests/native_regression.py",
        "README.md", "dist/使用说明.txt",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = []
    for rel in changed:
        text = (ROOT / rel).read_text(encoding="utf-8")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("v3.0.44 改动文件无禁用词「\u540c\u4e8b」与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）", not bad, str(bad))

    lf_files = [rel for rel in changed if rel not in ("README.md", "dist/使用说明.txt", "tools/build_native.py")]
    enc_bad = []
    for rel in lf_files:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" in raw:
            enc_bad.append(rel)
    for rel in ("README.md", "dist/使用说明.txt"):
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw or raw.replace(b"\r\n", b"").count(b"\n"):
            enc_bad.append(rel)
    raw_bn = (ROOT / "tools" / "build_native.py").read_bytes()
    if not raw_bn.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw_bn or raw_bn.replace(b"\r\n", b"").count(b"\n"):
        enc_bad.append("tools/build_native.py")
    check("v3.0.44 改动源码 / 测试 UTF-8 无 BOM + LF，README 与使用说明无 BOM + CRLF，build_native.py BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.44 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
