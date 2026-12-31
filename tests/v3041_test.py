"""v3.0.41 回归测试：顶栏 AI诊断/导出报告、笔记同排按钮与字号、代码块区域、粘贴图片与导出内嵌、双击开发者信息。

覆盖：
- app.notes 导出时相对路径本地图片嵌入 data URI（限制在 notes 目录内，越界/远程/data URI 不变）；
- Tk notes_window 字号规范化、HTML font-size 解析（px / pt / 继承 / 合并加粗）；
- HTTP GET /api/notes/export-html 自动嵌入笔记目录内相对路径图片；
- Web / Tk / 原生三端 v3.0.41 静态锚点（顶栏顺序、笔记单行 8 按钮 + 字号菜单、代码块区域、图片粘贴、双击绿底 AI 图标开发者信息）；
- 原生 C# 5 语法约束、禁用词 / 缺字字符与文件编码检查。

用法: python tests/v3041_test.py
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
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_v3041_"))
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


def make_png(w=4, h=3, rgb=(20, 120, 200)):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def quoted_strings(src):
    return re.findall(r'"([^"\n]*)"', src)


def main():
    notes_root = DATA_DIR / "notes"
    data_dir = DATA_DIR
    png = make_png()

    print("== 1. app.notes 导出内嵌本地图片（relative / ../ / file:// 限制在 notes 目录内）==")
    notes_root.mkdir(parents=True, exist_ok=True)
    (notes_root / "目录").mkdir(exist_ok=True)
    (notes_root / "pic.png").write_bytes(png)
    (notes_root / "目录" / "shot.png").write_bytes(png)
    (data_dir / "outside.png").write_bytes(png)
    notes.create_note("目录", "图片笔记", ".md")
    rel_content = (notes.RICH_PREFIX + "\n<p>相对</p><p><img src=\"../pic.png\"></p>"
                   "<p><img src=\"shot.png\"></p><p><img src=\"data:image/png;base64,AAAA\"></p>"
                   "<p><img src=\"https://example.com/a.png\"></p>")
    notes.save_note("目录/图片笔记.md", rel_content)
    exp = notes.export_html_note("目录/图片笔记.md")
    html = exp["content"]
    check("export_html_note 把相对笔记目录的 <img src> 嵌入为 data URI，并保持 data URI / http 链接不变",
          exp.get("ok") is True and exp.get("name") == "图片笔记.html"
          and html.count('src="data:image/png;base64,') >= 3
          and "../pic.png" not in html and "shot.png" not in html
          and 'src="data:image/png;base64,AAAA"' in html and 'src="https://example.com/a.png"' in html,
          html[:300])

    escaped = (notes.RICH_PREFIX + "\n<p>越界</p><p><img src=\"../outside.png\"></p>"
               "<p><img src=\"file:///" + str(data_dir / "outside.png").replace("\\", "/") + "\"></p>"
               "<p><img src=\"file:///" + str(notes_root / "pic.png").replace("\\", "/") + "\"></p>")
    escaped_doc = notes.export_html_document("越界.md", escaped, notes_root / "目录" / "x.md")
    check("导出内嵌仅允许 notes 目录内文件：越界相对路径/外部 file:// 保持原样，notes 目录内 file:// 仍嵌入",
          "outside.png" in escaped_doc
          and escaped_doc.count('src="data:image/png;base64,') == 1,
          escaped_doc[escaped_doc.find("<article"):][:360])

    plain_doc = notes.export_html_document("普通.md", notes.RICH_PREFIX + "\n<p>无图</p>")
    check("export_html_document 保持兼容（note_path 可选）并加入 pre 最小高度样式",
          "min-height: 18px;" in plain_doc and "<p>无图</p>" in plain_doc and "data:image" not in plain_doc)

    print("== 2. Tk notes_window 字号规范化与富文本 font-size 解析 ==")
    check("normalize_font_size：px / pt 换算与 8~72 范围限制，font_size_to_tk_pt 像素→磅",
          nw.normalize_font_size("18px") == "18" and nw.normalize_font_size("18") == "18"
          and nw.normalize_font_size("13.5pt") == "18" and nw.normalize_font_size("10.5pt") == "14"
          and nw.normalize_font_size("7px") == "" and nw.normalize_font_size("100px") == ""
          and nw.normalize_font_size("abc") == "" and nw.normalize_font_size("") == ""
          and abs(nw.font_size_to_tk_pt(18) - 13.5) < 0.01 and abs(nw.font_size_to_tk_pt("14") - 10.5) < 0.01
          and tuple(nw.FONT_SIZES) == (12, 14, 16, 18, 20, 24, 28),
          f"{nw.FONT_SIZES}")

    parsed = nw.parse_rich_html(
        '<p><b><span style="color:#c0392b;background-color:#fff3a3;font-size:18px;">大字</span></b>'
        '<span style="font-size:13.5pt;">磅值</span><span style="font-size:14px;">默认</span></p>'
        '<p><span style="font-size:20px;"><b>粗体继承字号</b></span></p>')
    p0 = parsed[0][1]
    p1 = parsed[1][1]
    check("Tk _RichHtmlParser：解析 font-size（px、pt 换算、14px 保留原值、嵌套 span 继承、与加粗组合）",
          p0[0][2] == {"bold": True, "color": "#c0392b", "bg": "#fff3a3", "size": "18"}
          and p0[1][2] == {"bold": False, "color": "", "bg": "", "size": "18"}
          and p0[2][2] == {"bold": False, "color": "", "bg": "", "size": "14"}
          and p1[0][2] == {"bold": True, "color": "", "bg": "", "size": "20"},
          f"{parsed}")

    print("== 3. HTTP GET /api/notes/export-html 导出内嵌本地图片 ==")
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    req = make_http(base)
    try:
        q = urllib.parse.quote("目录/图片笔记.md")
        status, r = req("GET", "/api/notes/export-html?path=" + q)
        check("GET /api/notes/export-html 对相对本地图片同样嵌入 data URI（HTML 可独立移动）",
              status == 200 and r.get("ok") is True
              and r["content"].count('src="data:image/png;base64,') >= 3
              and "../pic.png" not in r["content"] and "shot.png" not in r["content"],
              f"status={status} keys={list(r) if isinstance(r, dict) else r}")
    finally:
        httpd.shutdown()
        httpd.server_close()

    print("== 4. Web 静态锚点 ==")
    web_index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    tabs_start = web_index.find('id="mainTabs"')
    tabs_end = web_index.find("</div>", web_index.find('id="tabSsh"', tabs_start))
    tabs_html = web_index[tabs_start:tabs_end] if tabs_start >= 0 and tabs_end > tabs_start else ""
    chat_pos = tabs_html.find('data-tab="chat">AI诊断</button>')
    report_pos = tabs_html.find('id="btnReport"')
    clear_pos = tabs_html.find('id="btnClear"')
    cmd_pos = tabs_html.find('data-tab="cmd"')
    check("Web 顶栏：「对话排查」改名「AI诊断」，「导出报告」移入 #mainTabs 紧跟 AI诊断 右侧，「新会话」紧随其后，后接 命令行 / SSH 终端",
          tabs_html != "" and "对话排查" not in tabs_html
          and 0 <= chat_pos < report_pos < clear_pos < cmd_pos
          and 'id="btnReport"' not in web_index[:tabs_start] + web_index[tabs_end:]
          and 'id="btnClear"' in tabs_html)
    p_start = web_index.find('id="panelNotes"')
    p_end = web_index.find('id="panelTools"', p_start) if p_start >= 0 else -1
    panel_html = web_index[p_start:p_end] if p_start >= 0 and p_end > p_start else ""
    tools_start = panel_html.find('id="notesTools"')
    tools_end = panel_html.find('id="notesEditor"', tools_start)
    tools_html = panel_html[tools_start:tools_end] if tools_start >= 0 and tools_end > tools_start else ""
    check("Web 笔记（v3.0.44 兼容）：标题下按钮合并到单个 #notesTools（移除 #notesFmt），保留字号菜单与 7 项字号，导出 / 打开目录等收纳进管理菜单",
          tools_html != "" and 'id="notesFmt"' not in panel_html
          and all(f'id="{i}"' in tools_html for i in ("btnNotesSave", "btnNotesExport", "btnNotesOpenDir",
                                                      "btnNotesBold", "btnNotesCode", "notesColor", "notesBg",
                                                      "btnNotesSize", "notesSizeMenu"))
          and all(f'data-size="{n}"' in tools_html for n in (12, 14, 16, 18, 20, 24, 28))
          and tools_html.count("notes-size-item") == 7 and ">字号</button>" in tools_html,
          tools_html[:260])
    dev_start = web_index.find('id="devInfoModal"')
    dev_html = web_index[dev_start:web_index.find("</div>\n\n<div id=\"toast\"", dev_start) if dev_start >= 0 else -1]
    check("Web 开发者信息弹窗 #devInfoModal：两行文案「开发者：一颗种子」「联系方式：fudanwuxi@126.com」与关闭/确定按钮",
          dev_start >= 0 and "开发者：一颗种子" in web_index[dev_start:dev_start + 3000]
          and "联系方式：fudanwuxi@126.com" in web_index[dev_start:dev_start + 3000]
          and 'id="btnDevInfoClose"' in web_index and 'id="btnDevInfoOk"' in web_index)
    check("Web app.js：字号规范化/选择应用、代码块插入可填写区域（notesInPre / notesExitPreBlock / notesMakePreBlock）、DOM Range 插入图片与 text/html data URI 回退、开发者信息双击委托",
          all(k in web_app for k in (
              "const NOTES_FONT_SIZES = [12, 14, 16, 18, 20, 24, 28];", "const NOTES_DEFAULT_SIZE = 14;",
              "function notesNormalizeFontSize(value)", "function notesApplyFontSize(size)", "function notesToggleSizeMenu()",
              "function notesInPre(node)", "function notesMakePreBlock(text)", "function notesExitPreBlock(pre)",
              "function notesSetCaretInPre(pre)", "function notesNormalizeEditorDom()", "range.insertNode(img)",
              "htmlData = cd.getData ? cd.getData('text/html') : ''", "function showDeveloperInfo()",
              "e.target.closest('.brand-logo, .welcome-logo')", "e.target.closest('.notes-size-item')", "'#notesSizeMenu'",
              "notesSizeWrap", "font-size:' + size + 'px;'")))
    check("Web 模板/样式：欢迎页绿底 AI 图标、品牌图标手型光标、.notes-tools 单行不换行、字号菜单与开发者弹窗样式",
          'class="brand-logo"' in web_index and 'class="welcome-logo"' in web_app
          and ".notes-tools { display: flex;" in web_css and "flex-wrap: nowrap;" in web_css
          and ".notes-size-wrap" in web_css and ".notes-size-menu" in web_css
          and ".dev-info-modal" in web_css and ".dev-info-line" in web_css
          and ".welcome-logo, .brand-logo { cursor: pointer; }" in web_css)

    print("== 5. Tk 静态锚点 ==")
    tk_ctrl = (ROOT / "app" / "desktop" / "controller.py").read_text(encoding="utf-8")
    tk_notes = (ROOT / "app" / "desktop" / "notes_window.py").read_text(encoding="utf-8")
    tk_agent = (ROOT / "app" / "desktop" / "agent.py").read_text(encoding="utf-8")
    tk_about = (ROOT / "app" / "desktop" / "about_help.py").read_text(encoding="utf-8")
    check("Tk 顶栏：「AI诊断」页签后紧跟「导出报告」(self.top_report_btn) 与「新会话」；侧栏 5 按钮（获取客户端/模型设置、笔记独占一行、退出程序/清理报告记录），不再保留导出报告",
          'for key, label in (("chat", "AI诊断"), ("cmd", "命令行"), ("ssh", "SSH 终端")):' in tk_ctrl
          and 'self.top_report_btn = PillButton(tabs_box, "导出报告"' in tk_ctrl
          and 'self.top_clear_btn = PillButton(tabs_box, "新会话"' in tk_ctrl
          and tk_ctrl.find('self.top_report_btn = PillButton(tabs_box, "导出报告"')
          < tk_ctrl.find('self.top_clear_btn = PillButton(tabs_box, "新会话"')
          and '("📝 笔记", self.open_notes, "🧰 常用工具", self.open_tools),' in tk_ctrl
          and '("⬇ 导出报告"' not in tk_ctrl
          and '顶部「AI诊断」右侧的「导出报告」' in tk_about)
    check("Tk 开发者信息：管理端品牌/欢迎页/助手头像与客户端头部 logo 均绑定 <Double-Button-1>，about_help.show_developer_info 显示两行文案",
          tk_ctrl.count('bind("<Double-Button-1>", lambda _e: self.show_developer_info())') >= 3
          and 'def show_developer_info(self):' in tk_ctrl
          and 'logo.bind("<Double-Button-1>", lambda _e: self.show_developer_info())' in tk_agent
          and 'def show_developer_info(self):' in tk_agent
          and 'DEVELOPER_NAME = "一颗种子"' in tk_about and 'CONTACT_EMAIL = "fudanwuxi@126.com"' in tk_about
          and 'def show_developer_info(root):' in tk_about
          and 'f"开发者：{DEVELOPER_NAME}"' in tk_about and 'f"联系方式：{CONTACT_EMAIL}"' in tk_about
          and 'title="开发者信息"' not in tk_about and '_new_dialog(root, "开发者信息")' in tk_about)
    check("Tk notes_window：单行工具栏 8 按钮（含 size_btn 字号）、字号标签 sz_/szb_、菜单 12~28 px、代码块占位输入与回车续行、clipboard_image_info 多格式读取",
          'self.size_btn = tool("字号", self.open_font_size_menu)' in tk_notes
          and "FONT_SIZES = (12, 14, 16, 18, 20, 24, 28)" in tk_notes
          and "def normalize_font_size(value) -> str:" in tk_notes and "def _size_tag(self, size: str, bold: bool = False)" in tk_notes
          and "def _font_tag(self, bold: bool, size: str)" in tk_notes and "def apply_font_size(self, size=None)" in tk_notes
          and "def open_font_size_menu(self)" in tk_notes and "请先选中要调整字号的文字" in tk_notes
          and 'CODE_PLACEHOLDER = "        "' in tk_notes and "def insert_code_block_area(self) -> bool:" in tk_notes
          and "def _on_editor_key_release(self, _event=None):" in tk_notes and "def _on_editor_return(self, _event=None):" in tk_notes
          and 'self.editor.tag_configure("code_ph"' in tk_notes and '"code_ph" not in r[2]' in tk_notes
          and "def clipboard_image_info() -> dict:" in tk_notes and "from .clipboard_image import read_clipboard_image" in tk_notes
          and "def _clipboard_image_png_legacy():" in tk_notes and "info = clipboard_image_info() or {}" in tk_notes
          and 'self.tools_row = tools' in tk_notes and 'self.fmt_bar = tools' in tk_notes
          and 'def export_note(self, path' in tk_notes and "notes.export_html_note(target)" in tk_notes)

    print("== 6. 原生静态锚点（C# 5 语法约束）==")
    nat_program = (ROOT / "windows_native" / "Program.cs").read_text(encoding="utf-8")
    nat_vis = (ROOT / "windows_native" / "NativeVisuals.cs").read_text(encoding="utf-8")
    nat_notes = (ROOT / "windows_native" / "NotesDialog.cs").read_text(encoding="utf-8")
    nat_rich = (ROOT / "windows_native" / "NotesRich.cs").read_text(encoding="utf-8")
    reg_dialogs = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")
    check("原生顶栏：chatTab 文案「AI诊断」，Bar(chatTab, reportTabButton, 新会话, commandTab, sshTab, notesTabButton, fixesButton)",
          'chatTab=(RoundedButton)Btn("AI诊断",(s,e)=>SwitchTabMode("chat"));chatTab.SelectedStyle=true;' in nat_program
          and 'var reportTabButton = Btn("导出报告", (s, e) => OpenReport());' in nat_program
          and 'Bar(chatTab, reportTabButton, Btn("新会话", (s,e) => Observe(ClearConversation(true))), commandTab,sshTab, notesTabButton, toolsTabButton, fixesButton)' in nat_program
          and "对话排查" not in nat_program.split("private Control BuildMiddle()", 1)[1].split("private Control BuildChat()", 1)[0])
    check("原生开发者信息：BrandView.LogoDoubleClick + WelcomeView.DeveloperInfoRequested 事件，双击绿底 AI 图标弹出两行文案",
          "brandView.LogoDoubleClick += delegate { ShowDeveloperInfo(); };" in nat_program
          and "welcomeView.DeveloperInfoRequested += delegate { ShowDeveloperInfo(); };" in nat_program
          and 'ShowNotice(this, "开发者信息", "开发者：一颗种子\\n联系方式：fudanwuxi@126.com\\n版本信息：v" + Program.Version);' in nat_program
          and "internal event Action LogoDoubleClick;" in nat_vis and "internal event Action DeveloperInfoRequested;" in nat_vis
          and "protected override void OnMouseDoubleClick(MouseEventArgs e)" in nat_vis
          and "Logo.Contains(e.Location)&&LogoDoubleClick!=null" in nat_vis
          and "LogoRect.Contains(e.Location)&&DeveloperInfoRequested!=null" in nat_vis
          and "TriggerLogoDoubleClickForTest" in nat_vis and "TriggerDeveloperInfoForTest" in nat_vis)
    check("原生 NotesRich：font-size 全链路（DefaultFontSize=14 / NormalizeFontSize / RichRun.Size / RtfState.FontSize / font-size 输出）、空代码行补占位、BuildImageRtfFragment",
          "internal const int DefaultFontSize = 14;" in nat_rich
          and "internal static int NormalizeFontSize(string raw)" in nat_rich
          and "internal int Size;" in nat_rich and "internal int FontSize = 21;" in nat_rich
          and 'style.Append("font-size:").Append(r.Size.ToString(CultureInfo.InvariantCulture)).Append("px;");' in nat_rich
          and 'case "fs":' in nat_rich and 'sb.Append("\\\\fs").Append(halfPoints.ToString(CultureInfo.InvariantCulture));' in nat_rich
          and "internal static string BuildImageRtfFragment(string dataUri)" in nat_rich
          and "lines.Add(lineText.Trim().Length == 0 ? \"\" : lineText);" in nat_rich
          and "if (code || IsCodeBgColor(emptyBg))" in nat_rich
          and not any(tok in nat_rich for tok in ('$"', "?.", "nameof(", "out var", "out _")))
    check("原生 NotesDialog：标题下单行工具栏含「字号」、字号/字体缓存保留字号与加粗、代码块占位插入与续行输入、多格式剪贴板图片转 PNG + SelectedRtf 插入",
          'sizeBtn = Btn("字号", null);' in nat_notes
          and "private Button saveBtn, exportBtn, openDirBtn, boldBtn, codeBtn, colorBtn, bgColorBtn, sizeBtn;" in nat_notes
          and "WrapContents = false" in nat_notes and "AccessibleName = \"笔记工具栏\"" in nat_notes
          and "new ColumnStyle(SizeType.Absolute, 240)" in nat_notes
          and "private static int ToolButtonWidth(Button b)" in nat_notes
          and "internal bool ApplyFontSize(int px)" in nat_notes and "ShowFontSizeMenu" in nat_notes
          and "FontSizeMenuTexts" in nat_notes and "new[] { 12, 14, 16, 18, 20, 24, 28 }" in nat_notes
          and "请先在编辑区选中要调整字号的文字" in nat_notes
          and 'private const string CodePlaceholder = "        ";' in nat_notes
          and "internal void InsertCodeBlockArea()" in nat_notes
          and "HandleEditorKeyPress" in nat_notes and "NotesRich.BuildImageRtfFragment" in nat_notes
          and "internal static byte[] ClipboardImagePng()" in nat_notes and "DibToPng" in nat_notes
          and "internal static string ClipboardImageDataUri()" in nat_notes
          and "editor.SelectedRtf = frag" in nat_notes
          and "editor.SelectedText = text;" in nat_notes
          and not any(tok in nat_notes for tok in ('$"', "?.", "nameof(", "out var", "out _")))
    check("原生 RegressionDialogs：VerifyNotesDialog 覆盖单行工具栏/字号/18px 样式/代码块区域，VerifySshDialog 覆盖 AI诊断/导出报告/新会话顺序，并校验品牌与欢迎页开发者弹窗",
          all(k in reg_dialogs for k in (
              'var noteToolButtons = new[] { "保存", "加粗", "代码块", "文字颜色", "背景色", "字号", "管理" };',
              "var toolPanel = firstToolBtn.Parent as FlowLayoutPanel;",
              "笔记标题下按钮未合并为不换行的单行工具栏",
              "FontSizeMenuTexts().SequenceEqual", "notesController.ApplyFontSize(18)",
              "font-size:18px;", "无选区点击「代码块」未在光标处插入可填写的代码块区域",
              "「导出报告」按钮未紧跟在「AI诊断」页签之后", "「新会话」按钮未紧跟在「导出报告」按钮之后",
              "TriggerLogoDoubleClickForTest", "TriggerDeveloperInfoForTest",
              "开发者：一颗种子", "联系方式：fudanwuxi@126.com", "PASS 笔记内嵌视图", "PASS 开发者信息")))

    print("== 7. 禁用词 / 缺字字符 / 文件编码检查 ==")
    bad_files = []
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    changed = ("web/index.html", "web/app.js", "web/styles.css", "app/notes.py",
               "app/desktop/notes_window.py", "app/desktop/controller.py", "app/desktop/agent.py",
               "app/desktop/about_help.py", "server.py", "windows_native/Program.cs",
               "windows_native/NativeVisuals.cs", "windows_native/NotesDialog.cs",
               "windows_native/NotesRich.cs", "windows_native/RegressionDialogs.cs",
               "tests/v3041_test.py")
    for rel in changed:
        text = (ROOT / rel).read_text(encoding="utf-8")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad_files.append(rel)
    check("v3.0.41 改动文件无禁用词、无缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）", not bad_files, str(bad_files))
    enc_bad = []
    for rel in changed:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" in raw:
            enc_bad.append(rel)
    check("v3.0.41 改动源码编码规范：UTF-8 无 BOM + LF", not enc_bad, str(enc_bad))

    print(f"\nv3.0.41 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
