"""v3.0.40 回归测试：笔记界面精简、富文本（图片 / 代码块 / 颜色 / 背景色 / 加粗）、导出 HTML、客户端运行日志空白修复。

覆盖：
- app.notes 富文本标记（RICH_PREFIX）、旧纯文本降级、独立 HTML 导出文档、20 MB 上限；
- Tk 笔记富文本 HTML 解析、纯文本转 HTML、CF_DIB → PNG（纯标准库）单元测试；
- GET /api/notes/export-html（成功 / 缺参 400 / 不存在 404 / 非法路径 400）与富文本保存读取；
- 三端（Web / Tk / 原生）v3.0.40 笔记界面与富文本静态锚点：无默认根目录、无新建按钮与格式下拉、标题下仅 保存 / 导出 / 打开目录、格式工具栏、右键菜单；
- 原生 NotesRich.cs（RTF ↔ 富文本 HTML、图片 data URI、C# 5 语法约束）；
- Tk 客户端日志卡片 autoheight=True 修复大片空白；
- 变更文件编码（UTF-8 无 BOM + LF）与禁用词 / 缺字字符检查。

用法: python tests/v3040_test.py
"""
from __future__ import annotations

import base64
import json
import os
import re
import struct
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_v3040_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"

from app import notes  # noqa: E402
from app.desktop import notes_window as nw  # noqa: E402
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


def make_http(base):
    def req(method, path, body=None, timeout=30):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        r = urllib.request.Request(base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json"} if data is not None else {})
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                content = resp.read().decode("utf-8", "replace")
                try:
                    return resp.status, json.loads(content)
                except Exception:  # noqa: BLE001
                    return resp.status, content
        except urllib.error.HTTPError as exc:
            content = exc.read().decode("utf-8", "replace")
            try:
                return exc.code, json.loads(content)
            except Exception:  # noqa: BLE001
                return exc.code, content
    return req


def quoted_strings(src):
    return re.findall(r'"([^"\n]*)"', src)


def main():
    notes_root = DATA_DIR / "notes"
    png_bytes = nw.encode_png(2, 1, b"\x00\xff\x00\x00\x00\x00\xff\x00")
    png_uri = "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")
    rich_body = (
        "<p><b><span style=\"color:#c0392b;background-color:#fff3a3;\">第一行</span></b></p>"
        "<p><img src=\"" + png_uri + "\"></p>"
        "<pre><code>第二行 代码\nline2</code></pre>"
    )
    rich_content = notes.RICH_PREFIX + "\n" + rich_body

    print("== 1. 笔记后端：富文本标记 / 旧纯文本降级 / HTML 导出文档 / 20 MB 上限 ==")
    check("app.notes 富文本常量与 20 MB 上限：RICH_PREFIX、MAX_NOTE_BYTES=20MB，格式列表仍为 27 种",
          notes.RICH_PREFIX == "<!-- itexe-notes-rich:v1 -->"
          and notes.MAX_NOTE_BYTES == 20 * 1024 * 1024
          and len(notes.NOTE_FORMATS) == 27 and notes.NOTE_FORMATS[0][0] == ".md",
          f"{notes.MAX_NOTE_BYTES} {len(notes.NOTE_FORMATS)}")

    big = notes._normalize_content("a" * (3 * 1024 * 1024))
    over_msg = ""
    try:
        notes._normalize_content("a" * (notes.MAX_NOTE_BYTES + 1))
    except ValueError as exc:
        over_msg = str(exc)
    check("_normalize_content：3 MB 文本可通过（旧 2 MB 上限已放宽），超过 20 MB 抛出中文错误",
          len(big) == 3 * 1024 * 1024 and "单篇最多 20 MB" in over_msg, over_msg)

    check("is_rich_content / rich_fragment：识别带标记富文本（容忍开头空白/BOM），旧纯文本转义并包为 pre.plain",
          notes.is_rich_content(rich_content) and notes.is_rich_content("\ufeff \n" + rich_content)
          and not notes.is_rich_content("普通 <b>文本</b>")
          and notes.rich_fragment(rich_content) == rich_body
          and notes.rich_fragment("旧版 <b>文本</b>") == '<pre class="plain">旧版 &lt;b&gt;文本&lt;/b&gt;</pre>',
          notes.rich_fragment("旧版 <b>文本</b>"))

    doc = notes.export_html_document("富文本 <测试>.md", rich_content)
    plain_doc = notes.export_html_document("旧版.txt", "旧版 <script>alert(1)</script>\n第二行")
    check("export_html_document：包装独立 HTML 文档（DOCTYPE / UTF-8 / 标题转义 / 内嵌 CSS / article.note-doc）并保留富文本图片与格式",
          doc.startswith("<!DOCTYPE html>") and '<html lang="zh-CN">' in doc and '<meta charset="utf-8">' in doc
          and "<title>富文本 &lt;测试&gt;.md</title>" in doc
          and ".note-doc {" in doc and ".note-doc pre {" in doc and ".note-doc img {" in doc
          and '<article class="note-doc">\n' + rich_body + "\n</article>" in doc
          and '<img src="data:image/png;base64,' in doc and "<pre><code>第二行 代码" in doc
          and "background-color:#fff3a3;" in doc and "color:#c0392b;" in doc,
          doc[:240])
    check("export_html_document：旧纯文本导出为转义后的 pre.plain，注入标签不会生效",
          '<pre class="plain">旧版 &lt;script&gt;alert(1)&lt;/script&gt;\n第二行</pre>' in plain_doc
          and "<script>" not in plain_doc and "<title>旧版.txt</title>" in plain_doc,
          plain_doc[plain_doc.find("<article"):][:220])

    notes.create_folder("", "目录")
    notes.create_note("目录", "富文本", ".md")
    notes.create_note("", "大笔记", ".txt")
    saved = notes.save_note("目录/富文本.md", rich_content)
    read_back = notes.read_note("目录/富文本.md")
    big3 = notes.save_note("大笔记.txt", "b" * (3 * 1024 * 1024))
    listing = notes.list_notes()
    big_item = next((n for n in listing["notes"] if n["path"] == "大笔记.txt"), {})
    check("save_note / read_note / list_notes：富文本按 UTF-8 原样往返，3 MB 笔记可保存并列入列表（上限 20 MB）",
          saved.get("ok") is True and read_back.get("content") == rich_content
          and read_back.get("size") == len(rich_content.encode("utf-8"))
          and big3.get("size") == 3 * 1024 * 1024 and big_item.get("size") == 3 * 1024 * 1024,
          f"{saved} {big3} {big_item}")

    export_rich = notes.export_html_note("目录/富文本.md")
    export_plain = notes.export_html_note("大笔记.txt")
    missing_err = ""
    invalid_err = ""
    try:
        notes.export_html_note("不存在.md")
    except FileNotFoundError as exc:
        missing_err = str(exc)
    try:
        notes.export_html_note("../outside.md")
    except ValueError as exc:
        invalid_err = str(exc)
    check("export_html_note：导出名扩展名改为 .html，富文本导出含内嵌图片，旧纯文本导出为 pre.plain，缺失 / 越界抛出对应异常",
          export_rich.get("ok") is True and export_rich.get("name") == "富文本.html"
          and export_rich.get("content_type") == "text/html; charset=utf-8"
          and export_rich["content"].startswith("<!DOCTYPE html>")
          and '<img src="data:image/png;base64,' in export_rich["content"]
          and export_plain.get("name") == "大笔记.html" and '<pre class="plain">' in export_plain["content"]
          and "笔记不存在" in missing_err and bool(invalid_err),
          f"{export_rich.get('name')} {missing_err} {invalid_err}")

    print("== 2. Tk 笔记富文本基础函数（无需创建窗口）：HTML 解析 / 纯文本转 HTML / CF_DIB → PNG ==")
    parsed = nw.parse_rich_html(rich_body)
    check("Tk parse_rich_html：解析 p（加粗 / 颜色 / 背景色）、img data URI、pre>code 换行",
          len(parsed) == 3
          and parsed[0][0] == "p" and parsed[0][1] == [("text", "第一行", {"bold": True, "color": "#c0392b", "bg": "#fff3a3", "size": ""})]
          and parsed[1][0] == "p" and parsed[1][1] == [("img", png_uri)]
          and parsed[2] == ("pre", "第二行 代码\nline2"),
          f"{parsed[:2]} {parsed[2:]}")

    parsed_mixed = nw.parse_rich_html("<p>前<img src=\"" + png_uri + "\">后<br>换行</p><p><br></p>")
    check("Tk parse_rich_html：图文混排 / br / 空段落解析正确；plain_to_html 转义并生成空段落 <br>",
          parsed_mixed[0][1] == [("text", "前", {"bold": False, "color": "", "bg": "", "size": ""}), ("img", png_uri),
                                 ("text", "后\n换行", {"bold": False, "color": "", "bg": "", "size": ""})]
          and parsed_mixed[1] == ("p", [("text", "\n", {"bold": False, "color": "", "bg": "", "size": ""})])
          and nw.plain_to_html("a < b\n\nc") == "<p>a &lt; b</p><p><br></p><p>c</p>"
          and nw.plain_to_html("") == "",
          f"{parsed_mixed}")

    hdr = struct.pack("<IiiHHIIiiII", 40, 2, 1, 1, 24, 0, 0, 0, 0, 0, 0)
    dib24 = hdr + bytes([0, 0, 255, 0, 255, 0, 0, 0])
    png24 = nw.dib_to_png(dib24)
    hdr32 = struct.pack("<IiiHHIIiiII", 40, 1, 2, 1, 32, 0, 0, 0, 0, 0, 0)
    dib32 = hdr32 + bytes([0, 0, 255, 0, 0, 255, 0, 0])
    png32 = nw.dib_to_png(dib32)
    check("Tk CF_DIB → PNG（纯标准库）：24 位 / 32 位未压缩 DIB 转出有效 PNG 尺寸，空 / 不支持格式返回 None",
          png24 is not None and png24[:8] == b"\x89PNG\r\n\x1a\n" and nw.png_size(png24) == (2, 1)
          and png32 is not None and nw.png_size(png32) == (1, 2)
          and nw.dib_to_png(b"") is None and nw.dib_to_png(b"short") is None
          and nw.dib_to_png(struct.pack("<IiiHHIIiiII", 40, 2, 1, 1, 8, 0, 0, 0, 0, 0, 0) + b"\x00" * 16) is None,
          f"{png24 is not None} {png32 is not None}")

    print("== 3. HTTP：/api/notes/export-html 与富文本保存读取 ==")
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    req = make_http(base)
    try:
        q = urllib.parse.quote("目录/富文本.md")
        status, r = req("GET", "/api/notes/export-html?path=" + q)
        check("GET /api/notes/export-html 返回 JSON（name/content/content_type），导出 HTML 含加粗 / 颜色 / 背景色 / 代码块 / 内嵌图片",
              status == 200 and r.get("ok") is True and r.get("name") == "富文本.html"
              and r.get("content_type") == "text/html; charset=utf-8"
              and r["content"].startswith("<!DOCTYPE html>") and '<article class="note-doc">' in r["content"]
              and "<b><span style=\"color:#c0392b;background-color:#fff3a3;\">第一行</span></b>" in r["content"]
              and "<pre><code>第二行 代码\nline2</code></pre>" in r["content"]
              and '<img src="data:image/png;base64,' in r["content"],
              f"status={status} keys={list(r) if isinstance(r, dict) else r}")

        s_missing, r_missing = req("GET", "/api/notes/export-html")
        s_404, r_404 = req("GET", "/api/notes/export-html?path=" + urllib.parse.quote("不存在.md"))
        s_bad, r_bad = req("GET", "/api/notes/export-html?path=" + urllib.parse.quote("../outside.md"))
        check("GET /api/notes/export-html 错误处理：缺少 path 返回 400 中文错误、笔记不存在 404、越界路径 400",
              s_missing == 400 and r_missing.get("ok") is False and "缺少笔记路径" in str(r_missing.get("error"))
              and s_404 == 404 and r_404.get("ok") is False and "笔记不存在" in str(r_404.get("error"))
              and s_bad == 400 and r_bad.get("ok") is False,
              f"{s_missing} {r_missing} | {s_404} {r_404} | {s_bad} {r_bad}")

        http_rich = notes.RICH_PREFIX + "\n<p><b>HTTP 富文本</b></p><pre><code>echo hi</code></pre>"
        s_create, r_create = req("POST", "/api/notes/create", {"dir": "目录", "name": "HTTP富文本", "ext": ".md"})
        s_save, r_save = req("POST", "/api/notes/save", {"path": "目录/HTTP富文本.md", "content": http_rich})
        s_read, r_read = req("GET", "/api/notes/read?path=" + urllib.parse.quote("目录/HTTP富文本.md"))
        s_exp, r_exp = req("GET", "/api/notes/export-html?path=" + urllib.parse.quote("目录/HTTP富文本.md"))
        check("POST /api/notes/save 保存富文本后：GET /api/notes/read 原样返回，/api/notes/export-html 导出含加粗与代码块",
              s_create == 200 and r_create.get("ok") is True
              and s_save == 200 and r_save.get("ok") is True and s_read == 200 and r_read.get("content") == http_rich
              and s_exp == 200 and r_exp.get("name") == "HTTP富文本.html"
              and "<p><b>HTTP 富文本</b></p><pre><code>echo hi</code></pre>" in r_exp.get("content", ""),
              f"save={r_save} read={r_read}")
    finally:
        httpd.shutdown()
        httpd.server_close()

    print("== 4. 三端 v3.0.40 笔记界面与富文本静态检查 ==")
    web_index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    tk_notes = (ROOT / "app" / "desktop" / "notes_window.py").read_text(encoding="utf-8")
    tk_agent = (ROOT / "app" / "desktop" / "agent.py").read_text(encoding="utf-8")
    nat_notes = (ROOT / "windows_native" / "NotesDialog.cs").read_text(encoding="utf-8")
    nat_rich = (ROOT / "windows_native" / "NotesRich.cs").read_text(encoding="utf-8")
    reg_dialogs = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")

    p_start = web_index.find('id="panelNotes"')
    p_end = web_index.find('id="panelTools"', p_start) if p_start >= 0 else -1
    panel_html = web_index[p_start:p_end] if p_start >= 0 and p_end > p_start else ""
    check("Web 笔记 DOM（v3.0.40 兼容 v3.0.44）：无默认根 / 新建按钮 / 格式下拉 / 旧文本操作按钮；标题下仅 保存/加粗/代码块/颜色/背景色/字号/管理 + 管理菜单收纳导出与打开笔记目录 + 右键菜单",
          panel_html != ""
          and all(f'id="{i}"' in panel_html for i in ("notesTree", "notesTitle", "notesDirty", "notesEditor",
                                                     "btnNotesSave", "btnNotesExport", "btnNotesOpenDir", "notesMenu",
                                                     "notesTools", "btnNotesBold", "btnNotesCode", "notesColor", "notesBg",
                                                     "btnNotesSize", "notesSizeMenu", "btnNotesManage", "notesManageMenu"))
          and 'class="notes-workspace"' in panel_html and 'contenteditable="true"' in panel_html
          and ">打开笔记目录</button>" in panel_html and ">打开目录</button>" not in panel_html
          and not any(k in panel_html for k in ('id="btnNotesNewFile"', 'id="btnNotesNewFolder"', 'id="notesExt"',
                                                'id="btnNotesCopy"', 'id="btnNotesCut"', 'id="btnNotesPaste"',
                                                'id="btnNotesSelectAll"', 'notes-side-top', 'notes-side-foot',
                                                ">新建笔记<", ">新建目录<"))
          and 'id="notesInputModal"' in web_index,
          f"len={len(panel_html)}")

    check("Web 笔记 JS（v3.0.40）：富文本序列化/加载、加粗/代码块/文字颜色/背景色（hiliteColor→backColor）、粘贴图片转 PNG data URI、导出 HTML 接口",
          all(k in web_app for k in ("const NOTES_RICH_PREFIX = '<!-- itexe-notes-rich:v1 -->';",
                                     "function notesSerializeEditor()", "function notesHtmlFromContent(content)",
                                     "function notesBold()", "function notesCodeBlock()", "function notesApplyColor(hex)",
                                     "function notesApplyBg(hex)", "hiliteColor", "backColor",
                                     "function notesInsertImageDataUrl(dataUrl)",
                                     "function notesImageFileToPngDataUrl(file, done)",
                                     "function notesHandlePaste(e)", "notesEditorEl.addEventListener('paste', notesHandlePaste);",
                                     "notesCaptureRange", "notesRestoreRange",
                                     "api('/api/notes/export-html?path='", "async function notesExport(path)",
                                     "// 粘贴上传：剪贴板图片、复制的文件（图片/文档）"))
          and "function notesCopy" not in web_app and "function notesCut" not in web_app
          and "function notesPaste(" not in web_app and "function notesSelectAll" not in web_app
          and not any(k in web_app for k in ("btnNotesNewFile", "btnNotesNewFolder", "notesExt",
                                              "btnNotesCopy", "btnNotesCut", "btnNotesPaste", "btnNotesSelectAll"))
          and "addDir('', '我的笔记', 0)" not in web_app and "'我的笔记'" not in web_app,
          "missing: " + str([k for k in ("function notesSerializeEditor()", "function notesExport(path)",
                                          "notesEditorEl.addEventListener('paste', notesHandlePaste);")
                             if k not in web_app]))

    check("Web 笔记 CSS（v3.0.40）：格式工具栏 / 颜色选择器 / 富文本编辑页 p / pre / code / img 样式，旧侧栏顶部/底部样式已移除",
          all(k in web_css for k in (".notes-tools {", ".notes-fmt-btn", ".notes-color-wrap", ".notes-size-wrap", ".notes-editor {",
                                     ".notes-editor p", ".notes-editor pre {", ".notes-editor pre code {",
                                     ".notes-editor img {", ".notes-prompt-modal", ".notes-input {"))
          and ".notes-side-top" not in web_css and ".notes-side-foot" not in web_css
          and ".notes-modal" not in web_css,
          "css missing")

    check("Tk 笔记（v3.0.40）：无默认根/新建按钮/格式下拉；标题下仅 保存/导出/打开目录 + 格式工具栏；富文本解析、CF_DIB→PNG、序列化/加载、导出 HTML",
          all(k in tk_notes for k in ("class _RichHtmlParser(HTMLParser)", "def parse_rich_html(fragment: str)",
                                      "def plain_to_html(text: str)", "def encode_png(", "def dib_to_png(",
                                      "def clipboard_image_png()", "class NotesWindow", "parent=None",
                                      "self.embedded = parent is not None", "NotesTree.Treeview",
                                      "def _tree_menu_items", "def new_folder(self, parent_dir",
                                      "def new_note(self, directory", "def rename_note(self, path",
                                      "def delete_note(self, path", "def delete_folder(self, target_dir",
                                      "def save(self)", "def export_note(self, path", "notes.export_html_note",
                                      "def open_notes_directory(self)", "def _serialize_rich(self)",
                                      "def _load_rich(self, fragment: str)", "def insert_image_data_url(",
                                      "def toggle_bold(self)", "def toggle_code_block(self)",
                                      "def apply_font_size(self", "def insert_code_block_area(self)",
                                      "def apply_text_color(", "def apply_bg_color(",
                                      "def copy_selection(self)", "def cut_selection(self)",
                                      "def paste_clipboard(self)", "def select_all(self)",
                                      "def undo_edit(self)", "def redo_edit(self)",
                                      'self.save_btn = tool("保存"', 'self.export_btn = PillButton(extra, "导出"',
                                      'self.open_dir_btn = PillButton(extra, "打开目录"', 'self.bold_btn = tool("加粗"',
                                      'self.code_btn = tool("代码块"', 'self.color_btn = tool("文字颜色"',
                                      'self.bg_btn = tool("背景色"', 'self.size_btn = tool("字号"', "self.editor_menu",
                                      'self.editor.bind("<Control-s>", self._on_ctrl_s)',
                                      'self.tree.bind("<Button-3>", self._on_tree_menu)',
                                      'self.tree.bind("<Button-1>", self._on_tree_click)',
                                      '"在此新建笔记"', '"新建目录"', '"删除目录"', '"重命名"', '"导出"',
                                      '"删除笔记"', '"打开"'))
          and not any(k in tk_notes for k in ('add_folder("", "", "我的笔记")', '"我的笔记"', "ext_combo", "ext_var",
                                              "new_note_btn", "new_folder_btn", 'PillButton(head, "打开笔记目录"',
                                              'tool("新建笔记"', 'tool("新建目录"', 'tool("复制"',
                                              'tool("剪切"', 'tool("粘贴"', 'tool("全选"', 'tool("撤销"', 'tool("重做"')),
          "tk anchors")

    tk_lits = quoted_strings(tk_notes)
    check("Tk 笔记界面不含提示说明文字，且仍保留右键菜单 / 快捷键文本操作（剪贴板图片优先，失败回退文本）",
          not any(any(w in lit for w in ("支持 Ctrl", "本地保存", "从左侧选择", "点击", "双击", "提示", "说明"))
                  for lit in tk_lits)
          and "info = clipboard_image_info()" in tk_notes
          and "self._rich_image_uris" in tk_notes and "self._rich_photos" in tk_notes,
          str([lit for lit in tk_lits if any(w in lit for w in ("支持", "说明", "提示", "点击"))])[:200])

    check("原生 NotesRich.cs：富文本 HTML ↔ RTF 转换、dibitmap0 注入图片、wmetafile 转 PNG data URI、代码块 Consolas 行识别",
          all(k in nat_rich for k in ("internal static class NotesRich", "internal sealed class RichRun",
                                      "internal sealed class RichBlock", "BlocksFromContent(string content)",
                                      "BuildEditorRtf(string content)", "SerializeRtf(string rtf)",
                                      "BlocksToHtml(List<RichBlock> blocks)", "AppendRtfImage(",
                                      "PictToDataUri(", "\\\\dibitmap0", "\\\\wmetafile", "data:image/png;base64,",
                                      "Consolas", "background-color:", "<pre><code>", "<img src=",
                                      "DecodeDataUri", "itexe-notes-rich:v1", "new Metafile(ms)")),
          "NotesRich anchors")

    check("原生 NotesDialog（v3.0.40）：无默认根/新建按钮/格式下拉；标题下仅 保存/导出/打开目录 + 格式工具栏；RichTextBox 富文本与右键菜单",
          all(k in nat_notes for k in ("sealed class NotesPanel", "internal sealed class NotesTree : Control",
                                       "private Control BuildLeft()", "private Control BuildRight()",
                                       'saveBtn = Btn("保存", null, true);', 'exportBtn = Btn("导出", null);',
                                       'openDirBtn = Btn("打开目录", null);', 'boldBtn = Btn("加粗", null);',
                                       'codeBtn = Btn("代码块", null);', 'colorBtn = Btn("文字颜色", null);',
                                       'bgColorBtn = Btn("背景色", null);',
                                       "new RichTextBox", "ShortcutsEnabled = true", "ContextMenuStrip",
                                       "NotesRich.SerializeRtf", "NotesRich.BuildEditorRtf",
                                       "ToggleBold()", "ToggleCodeBlock()", "PickTextColor()", "PickBackgroundColor()",
                                       "void PasteClipboard()", "void CopySelection()", "void CutSelection()",
                                       "void SelectAllText()", "void UndoEdit()", "void RedoEdit()",
                                       "api/notes/export-html", "api/notes/open-dir",
                                       '"在此新建笔记"', '"新建目录"', '"删除目录"', '"重命名"', '"导出"',
                                       '"删除笔记"', '"打开"', '"● 未保存"', '"已保存"',
                                       "protected override bool ProcessCmdKey(ref Message msg, Keys keyData)",
                                       "keyData == (Keys.Control | Keys.S) && SaveNotesFromShortcut()"))
          and "extCombo" not in nat_notes and "新建笔记格式" not in nat_notes
          and 'dir.Length == 0 ? "我的笔记"' not in nat_notes and 'Btn("打开笔记目录"' not in nat_notes
          and not any(k in nat_notes for k in ('Btn("新建笔记"', 'Btn("新建目录"', 'Btn("复制"', 'Btn("剪切"',
                                               'Btn("粘贴"', 'Btn("全选"', 'Btn("撤销"', 'Btn("重做"')),
          "native dialog anchors")

    nat_lits = quoted_strings(nat_notes)
    check("原生 NotesDialog / NotesRich 界面无提示说明文字，符合 C# 5 语法约束（无 $\"、?.、nameof、out var、out _）",
          not any(any(w in lit for w in ("支持 Ctrl", "本地保存", "从左侧选择", "点击", "双击", "提示", "说明"))
                  for lit in nat_lits)
          and not any(tok in nat_notes for tok in ('$"', "?.", "nameof(", "out var", "out _"))
          and not any(tok in nat_rich for tok in ('$"', "?.", "nameof(", "out var", "out _")),
          str([lit for lit in nat_lits if any(w in lit for w in ("支持", "说明", "提示", "点击"))])[:200])

    check("原生回归 dialogs：VerifyNotesDialog 升级为 v3.0.40 流程（无根/无旧按钮，加粗/颜色/背景色/代码块保存重开，NotesRich 图片往返与剪贴板）",
          all(k in reg_dialogs for k in ("private async Task VerifyNotesDialog", "笔记未在主界面内嵌显示",
                                         "笔记仍以独立弹窗打开", "笔记目录树空白右键菜单", "在此新建笔记",
                                         "SaveNotesFromShortcut()", "笔记视图 Ctrl+S 快捷保存未触发",
                                         "NotesRich", "data:image/png;base64",
                                         "FindButton(notesPanel, \"加粗\").PerformClick();",
                                         "FindButton(notesPanel, \"代码块\").PerformClick();",
                                         "ApplyTextColor", "ApplyBackgroundColor", "PasteClipboard",
                                         '<b><span style=\\"color:#c0392b;background-color:#fff3a3;font-size:18px;\\">第一行</span></b>',
                                         "<pre><code>第二行 笔记</code></pre>",
                                         '"加粗"', '"代码块"', '"文字颜色"', '"背景色"', "PASS 笔记内嵌视图"))
          and 'WaitDialog("笔记")' not in reg_dialogs and "PASS 笔记弹窗" not in reg_dialogs,
          "regression anchors")

    check("三端笔记操作一致（v3.0.40）：标题下 保存/导出/打开目录 + 加粗/代码块/文字颜色/背景色；无默认根、无新建按钮与格式下拉、无旧文本操作按钮",
          all(k in web_app for k in ("notesNewFolder", "notesNewFile", "notesSave", "notesExport", "notesRename",
                                     "notesDeleteFile", "notesDeleteFolder", "notesOpenDir", "'在此新建笔记'",
                                     "'新建目录'", "'删除目录'", "'删除笔记'", "'重命名'", "'导出'"))
          and all(k in tk_notes for k in ("def new_folder(", "def new_note(", "def save(self)", "def export_note(",
                                          "def open_notes_directory(", "def rename_note(", "def delete_note(",
                                          "def delete_folder(", '"在此新建笔记"'))
          and all(k in nat_notes for k in ("api/notes/mkdir", "api/notes/create", "api/notes/save",
                                           "api/notes/rename", "api/notes/delete-dir", "api/notes/delete",
                                           "api/notes/export-html", "api/notes/open-dir", '"在此新建笔记"'))
          and all(k in panel_html for k in ("保存", "导出", "打开笔记目录", "加粗", "代码块", "文字颜色", "背景色", "字号"))
          and all(k in tk_notes for k in ('"保存"', '"导出"', '"打开目录"', '"加粗"', '"代码块"', '"文字颜色"', '"背景色"', '"字号"'))
          and all(k in nat_notes for k in ('"保存"', '"导出"', '"打开目录"', '"加粗"', '"代码块"', '"文字颜色"', '"背景色"', '"字号"')),
          "three-end consistency")

    check("Tk 客户端运行日志（v3.0.40 修复空白）：日志 Text 固定 6 行 + 滚动条，日志卡片 RoundedBox(autoheight=True) 随内容自适应高度",
          'log_card = RoundedBox(body, bg=C["panel"], border=C["border"], radius=12, autoheight=True)' in tk_agent
          and 'log_card = RoundedBox(body, bg=C["panel"], border=C["border"], radius=12, autoheight=False)' not in tk_agent
          and 'tk.Text(log_in, height=6, wrap="none"' in tk_agent
          and 'self.log_scroll = tk.Scrollbar(log_in, orient="vertical", command=self.log_text.yview' in tk_agent
          and "tk.Text(log_in, height=14" not in tk_agent,
          "agent log anchors")

    print("== 5. 禁用词 / 缺字字符 / 文件编码检查 ==")
    bad_files = []
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    for rel in ("web/index.html", "web/app.js", "web/styles.css", "app/notes.py",
                "app/desktop/notes_window.py", "app/desktop/agent.py", "server.py",
                "windows_native/NotesDialog.cs", "windows_native/NotesRich.cs",
                "windows_native/RegressionDialogs.cs"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad_files.append(rel)
    check("v3.0.40 三端改动文件无禁用词「\u540c\u4e8b」，无缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）", not bad_files, str(bad_files))

    enc_bad = []
    for rel in ("web/index.html", "web/app.js", "web/styles.css", "app/notes.py", "app/desktop/notes_window.py",
                "app/desktop/agent.py", "server.py", "windows_native/NotesDialog.cs", "windows_native/NotesRich.cs",
                "windows_native/RegressionDialogs.cs"):
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" in raw:
            enc_bad.append(rel)
    check("v3.0.40 三端改动文件编码规范：UTF-8 无 BOM + LF（Web / Python / 原生 C#）", not enc_bad, str(enc_bad))

    print(f"\nv3.0.40 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
