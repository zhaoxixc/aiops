"""v3.0.43 回归测试：笔记体验全面优化（自动保存 / 版本历史 / 回收站 / 标签 / 搜索 / Markdown / 备份 / 图片 / 大纲 / 快捷键）。

覆盖：
- 版本号同步（当前 native 3.0.44 / app 1.34，保留 v3.0.43 / v1.33 历史记录）与 README / 使用说明 / 指南发布说明；
- app.notes：版本历史（30 秒合并、每篇最多 30 个、预览与恢复）、回收站（软删除、重名恢复、彻底删除、清空）、
  标签（规范化、数量 / 长度上限、重命名迁移）、最近打开、全文搜索（标题 / 目录 / 正文、多关键词 AND、标签过滤）、
  标准 Markdown 导入导出（标题 / 加粗 / 代码围栏 / 内嵌图片）、全部笔记 ZIP 备份；
- server.py：GET /api/notes/search|history|history/read|trash|backup|export-markdown 与
  POST /api/notes/tags|history/restore|trash/restore|trash/purge|trash/empty|import；
- 三端（Web / Tk / 原生）v3.0.43 静态锚点（兼容 v3.0.44 精简：快捷操作收纳进「管理」菜单、移除大纲栏）：
  搜索 / 最近 / 标签 / 历史 / 回收站 / 备份 / 插图 / 图片条 / Ctrl+Shift+V / 代码块 Tab 缩进 / 右键粘贴选项，
  以及原有工具栏与目录树右键菜单兼容；
- C# 5 语法约束、禁用词与缺字字符、源码编码规范。

用法: python tests/v3043_test.py
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_v3043_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"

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


def make_http(base):
    def req(method, path, body=None, timeout=30):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        r = urllib.request.Request(base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json"} if data is not None else {})
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                raw = resp.read()
                headers = {k.lower(): v for k, v in resp.headers.items()}
                ctype = headers.get("content-type", "")
                if "json" in ctype:
                    return resp.status, headers, json.loads(raw.decode("utf-8", "replace"))
                return resp.status, headers, raw
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            headers = {k.lower(): v for k, v in exc.headers.items()}
            try:
                return exc.code, headers, json.loads(raw.decode("utf-8", "replace"))
            except Exception:  # noqa: BLE001
                return exc.code, headers, raw
    return req


class DirectChildCounter(HTMLParser):
    """统计指定 id 元素下的直接子元素开始标签（用于校验 #notesTools 仍为 9 项 / #notesQuickActions 为 8 项）。"""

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
    check("文档保留 v3.0.43 / v1.33 记录并更新到 v3.0.44 / v1.34：README、dist/使用说明.txt、build_native 指南发布说明",
          all(k in build_native for k in ("v3.0.43", "笔记体验全面优化", "原生 v3.0.43", "桌面版 v1.33", "笔记粘贴图片修复（v3.0.42"))
          and all(k in readme for k in ("v3.0.43", "Setup-3.0.43.exe", "v1.33", "自动保存", "版本历史", "回收站",
                                        "3.0.44", "常用工具", "主题"))
          and all(k in usage_txt for k in ("v1.33 更新", "v3.0.43", "自动保存", "回收站", "大纲", "v1.34 更新", "常用工具"))
          and "v1.32 更新" in usage_txt,
          "docs missing")

    print("== 2. 后端：标签 / 最近打开 / 历史版本 / 搜索 / 回收站 / Markdown / 备份 ==")
    check("app.notes 优化常量：HISTORY_MIN_INTERVAL=30.0、MAX_HISTORY_PER_NOTE=30、MAX_RECENT=12、标签上限 12/20、SEARCH_LIMIT=100",
          notes.HISTORY_MIN_INTERVAL == 30.0 and notes.MAX_HISTORY_PER_NOTE == 30
          and notes.MAX_RECENT == 12 and notes.MAX_TAGS_PER_NOTE == 12 and notes.MAX_TAG_LEN == 20
          and notes.SEARCH_LIMIT == 100)
    check("normalize_tags：支持 # 前缀 / 逗号 / 顿号 / 分号，去重、截断 20 字、最多 12 个",
          notes.normalize_tags("#重要，排障、笔记；重要") == ["重要", "排障", "笔记"]
          and notes.normalize_tags("  #标签A, 标签A , 标签B ") == ["标签A", "标签B"]
          and notes.normalize_tags(",".join("t%d" % i for i in range(20))) == ["t%d" % i for i in range(12)]
          and len(notes.normalize_tags("标" * 40)[0]) == 20
          and notes.normalize_tags(None) == [] and notes.normalize_tags("") == [])

    png_uri = "data:image/png;base64,iVBORw0KGgo="
    rich_plan = notes.RICH_PREFIX + "\n" + (
        "<p><b><span style=\"font-size:24px;\">项目计划</span></b></p>"
        "<p>正文第一段，包含关键字 苹果 和 香蕉，以及 <b>加粗文本</b> 与 <span style=\"color:#c0392b;\">红色文字</span>。</p>"
        "<p><b><span style=\"font-size:22px;\">二级标题</span></b></p>"
        "<p><b><span style=\"font-size:18px;\">小节标题</span></b></p>"
        "<p>第二段 Hello World。</p>"
        "<pre><code>echo hi\nline2</code></pre>"
        "<p><img src=\"" + png_uri + "\"></p>"
    )
    notes.create_folder("", "工作")
    notes.create_note("工作", "计划", ".md", rich_plan)
    notes.create_note("", "随手记", ".md", "旧纯文本 第一行\n第二行 苹果")
    notes.create_note("工作", "项目计划表", ".md", "季度内容 无标签")
    plan_path, memo_path, table_path = "工作/计划.md", "随手记.md", "工作/项目计划表.md"

    res_tags = notes.set_tags(plan_path, "重要, 排障、笔记")
    check("set_tags 返回清洗后标签，read_note / list_notes 附带 tags 与 all_tags，read_note 更新 recent 首位",
          res_tags["ok"] is True and res_tags["tags"] == ["重要", "排障", "笔记"]
          and notes.read_note(plan_path)["tags"] == ["重要", "排障", "笔记"]
          and notes.list_notes()["notes"][0]["path"] == plan_path
          and notes.list_notes()["recent"][0] == plan_path
          and set(notes.list_notes()["all_tags"]) >= {"重要", "排障", "笔记"})
    notes.set_tags(memo_path, "生活")
    long_tags = ["长标签" + str(i) + "号" * 30 for i in range(16)]
    res_long = notes.set_tags(table_path, long_tags)
    check("set_tags 长标签截断 20 字、最多 12 个；清空标签后 all_tags 移除",
          len(res_long["tags"]) == 12 and all(len(t) <= 20 for t in res_long["tags"])
          and "临时标签" not in notes.list_notes()["all_tags"])
    notes.set_tags(table_path, "临时标签")
    res_clear = notes.set_tags(table_path, "")
    check("清空标签生效", res_clear["tags"] == [] and "临时标签" not in notes.list_notes()["all_tags"])

    # 历史版本
    notes.HISTORY_MIN_INTERVAL = 30.0
    base_content = notes.read_note(memo_path, touch_recent=False)["content"]
    notes.save_note(memo_path, base_content + "\n修改一")
    notes.save_note(memo_path, base_content + "\n修改二")
    h1 = notes.history_list(memo_path)
    check("历史版本：30 秒内连续保存合并为 1 个快照，旧内容非空才记录",
          h1["ok"] is True and h1["max"] == 30 and len(h1["versions"]) == 1
          and h1["versions"][0]["size"] > 0 and bool(h1["versions"][0]["time"]),
          str(h1)[:200])
    notes.HISTORY_MIN_INTERVAL = 0.0
    notes.save_note(memo_path, base_content + "\n修改三")
    h2 = notes.history_list(memo_path)
    check("历史版本：超过合并间隔（或在间隔设为 0 时）新增快照，最新版本排在最前",
          len(h2["versions"]) == 2 and h2["versions"][0]["id"] != h2["versions"][1]["id"],
          str(len(h2["versions"])))
    first_version = h2["versions"][-1]
    hr = notes.history_read(memo_path, first_version["id"])
    check("history_read 返回旧版本内容与时间", hr["ok"] is True and "修改一" not in hr["content"]
          and "苹果" in hr["content"] and bool(hr["time"]))
    notes.set_tags(memo_path, "生活, 历史标签")
    before_restore_ids = [v["id"] for v in notes.history_list(memo_path)["versions"]]
    rr = notes.history_restore(memo_path, first_version["id"])
    after_ids = [v["id"] for v in notes.history_list(memo_path)["versions"]]
    check("history_restore：恢复前先把当前内容保存为新快照，恢复后内容回到旧版本且保留标签",
          rr["ok"] is True and rr["content"] == hr["content"] and rr["restored"] == first_version["id"]
          and rr["tags"] == ["生活", "历史标签"] and "修改三" not in notes.read_note(memo_path, touch_recent=False)["content"]
          and len(after_ids) == len(before_restore_ids) + 1 and after_ids[0] not in before_restore_ids)
    check("history_restore / history_read 异常：不存在的版本抛 FileNotFoundError，空版本标识抛 ValueError",
          "历史版本不存在" in raises(FileNotFoundError, notes.history_restore, memo_path, "no-such-id")
          and raises(ValueError, notes.history_read, memo_path, "") != "")
    # 每篇最多 30 个快照
    for i in range(34):
        notes.save_note(table_path, "历史容量测试 %d" % i)
    h_cap = notes.history_list(table_path)
    check("历史版本容量上限：连续保存 34 次后最多保留 30 个快照",
          len(h_cap["versions"]) == 30 and h_cap["max"] == 30, str(len(h_cap["versions"])))

    # 搜索
    s_and = notes.search_notes("苹果 香蕉")
    s_case = notes.search_notes("HELLO")
    s_title = notes.search_notes("项目计划表")
    s_dir = notes.search_notes("工作")
    s_tag = notes.search_notes("", "#重要")
    s_tag_q = notes.search_notes("苹果", "重要")
    s_miss = notes.search_notes("苹果", "不存在")
    s_img = notes.search_notes("iVBORw0KGgo")
    s_limit = notes.search_notes("", "", limit=1)
    check("search_notes：多关键词 AND（苹果 香蕉 只命中 计划），不区分大小写，正文片段与标签返回",
          s_and["ok"] is True and [x["path"] for x in s_and["results"]] == [plan_path]
          and "苹果" in s_and["results"][0]["snippet"] and "重要" in s_and["results"][0]["tags"]
          and [x["path"] for x in s_case["results"]] == [plan_path]
          and s_case["results"][0]["dir"] == "工作",
          str([x["path"] for x in s_and["results"]]))
    check("search_notes：标题命中（项目计划表）、目录命中（工作 2 篇）、标签过滤（#重要）、关键词与标签组合、缺失标签不命中",
          [x["path"] for x in s_title["results"]] == [table_path]
          and set(x["path"] for x in s_dir["results"]) == {plan_path, table_path}
          and [x["path"] for x in s_tag["results"]] == [plan_path]
          and [x["path"] for x in s_tag_q["results"]] == [plan_path]
          and s_miss["results"] == [] and s_miss["total"] == 0)
    check("search_notes：不搜索图片 data URI 内容，limit 限制结果数量且 total 保持真实总数",
          s_img["results"] == [] and len(s_limit["results"]) == 1 and s_limit["total"] >= 3)
    check("plain_text 公开纯文本提取：剔除 data URI 图片并保留段落 / 代码文本",
          "苹果" in notes.plain_text(rich_plan) and "echo hi" in notes.plain_text(rich_plan)
          and "iVBORw0KGgo" not in notes.plain_text(rich_plan))

    # 回收站
    notes.set_tags(table_path, "待删标签")
    del1 = notes.delete_note(table_path)
    tr1 = notes.list_trash()
    check("delete_note 改为移入回收站：原路径消失，回收站记录路径 / 名称 / 标签 / 预览 / 删除时间",
          del1["ok"] is True and bool(del1.get("trash_id")) and not (DATA_DIR / "notes" / "工作" / "项目计划表.md").exists()
          and len(tr1["items"]) == 1 and tr1["items"][0]["path"] == table_path
          and tr1["items"][0]["tags"] == ["待删标签"] and "历史容量测试" in tr1["items"][0]["preview"]
          and bool(tr1["items"][0]["deleted"]))
    r1 = notes.restore_trash(del1["trash_id"])
    check("restore_trash：原位置无冲突时恢复原路径并恢复标签，回收站清空",
          r1["ok"] is True and r1["path"] == table_path and r1["tags"] == ["待删标签"]
          and notes.read_note(table_path, touch_recent=False)["tags"] == ["待删标签"]
          and notes.list_trash()["items"] == [])
    del2 = notes.delete_note(table_path)
    notes.create_note("工作", "项目计划表", ".md", "同名新笔记")
    r2 = notes.restore_trash(del2["trash_id"])
    check("restore_trash：原位置重名时追加「(已恢复)」并保留旧标签，新笔记不受影响",
          r2["path"] == "工作/项目计划表 (已恢复).md" and r2["tags"] == ["待删标签"]
          and (DATA_DIR / "notes" / "工作" / "项目计划表.md").read_text(encoding="utf-8") == "同名新笔记"
          and (DATA_DIR / "notes" / "工作" / "项目计划表 (已恢复).md").is_file())
    del3 = notes.delete_note("工作/项目计划表 (已恢复).md")
    purged = notes.purge_trash(del3["trash_id"])
    check("purge_trash：彻底删除指定回收站条目", purged["ok"] is True and notes.list_trash()["items"] == [])
    notes.create_note("", "待清空一", ".md", "一")
    notes.create_note("", "待清空二", ".md", "二")
    d_a = notes.delete_note("待清空一.md")
    d_b = notes.delete_note("待清空二.md")
    emptied = notes.empty_trash()
    check("empty_trash：清空回收站并返回删除条目数",
          len(notes.list_trash()["items"]) == 0 and emptied["removed"] == 2
          and notes.empty_trash()["removed"] == 0)
    check("回收站异常：删除不存在笔记 / 无效回收站 ID / 恢复不存在条目均抛出明确异常",
          "笔记不存在" in raises(FileNotFoundError, notes.delete_note, "不存在.md")
          and "回收站条目无效" in raises(ValueError, notes.restore_trash, "../bad")
          and "回收站条目不存在" in raises(FileNotFoundError, notes.restore_trash, "missing_entry"))

    # Markdown 导出 / 导入
    md_data = notes.export_markdown_note(plan_path)
    md_text = md_data["content"]
    check("export_markdown_note：大字号段落转 # / ## / ### 标题、加粗 **、代码围栏、内嵌图片，文件名 .md",
          md_data["ok"] is True and md_data["name"] == "计划.md"
          and md_data["content_type"] == "text/markdown; charset=utf-8"
          and md_text.startswith("# 项目计划\n") and "## 二级标题" in md_text and "### 小节标题" in md_text
          and "**加粗文本**" in md_text and "```" in md_text and "echo hi" in md_text
          and "![图片](" + png_uri + ")" in md_text,
          md_text[:240])
    check("export_markdown_note：旧纯文本笔记原样导出", notes.export_markdown_note(memo_path)["content"].startswith("旧纯文本 第一行"))
    md_src = (
        "# 导入标题\n\n## 二级标题\n\n正文 **加粗** 内容。\n\n"
        "```\necho hi\nline2\n```\n\n"
        "![图](" + png_uri + ")\n\n原样 <tag> & 符号\n"
    )
    imp1 = notes.import_markdown_text("", "导入测试.md", md_src)
    check("import_markdown_text：标题转 24px / 22px 加粗段落、** 转 <b>、代码围栏转 <pre><code>、图片 / HTML 转义保留",
          imp1["ok"] is True and imp1["path"] == "导入测试.md" and imp1["imported"] is True
          and imp1["content"].startswith(notes.RICH_PREFIX + "\n")
          and '<p><b><span style="font-size:24px;">导入标题</span></b></p>' in imp1["content"]
          and '<p><b><span style="font-size:22px;">二级标题</span></b></p>' in imp1["content"]
          and "<b>加粗</b>" in imp1["content"] and "<pre><code>echo hi\nline2</code></pre>" in imp1["content"]
          and '<img src="' + png_uri + '">' in imp1["content"]
          and "&lt;tag&gt;" in imp1["content"] and "&amp;" in imp1["content"],
          imp1["content"][:260])
    imp2 = notes.import_markdown_text("", "导入测试.md", "# 另一个标题\n")
    check("import_markdown_text：同名导入自动生成新文件名，不覆盖已有笔记",
          imp2["path"] != imp1["path"] and imp2["path"].endswith(".md") and (DATA_DIR / "notes" / imp1["path"]).is_file())
    imp3 = notes.import_markdown_text("工作", "../不安全/名字.txt", "普通文本")
    check("import_markdown_text：目录 / 名称清洗后保存到指定目录", imp3["path"].startswith("工作/") and imp3["path"].endswith(".md")
          and "/" not in imp3["path"][len("工作/"):])
    back_md = notes.export_markdown_note(imp1["path"])["content"]
    check("Markdown 导入后再导出保持标题 / 代码 / 图片结构（往返）",
          "# 导入标题" in back_md and "## 二级标题" in back_md and "echo hi" in back_md and png_uri in back_md,
          back_md[:200])

    # 备份
    notes.create_note("", "备份保留", ".md", "备份内容")
    notes.set_tags("备份保留.md", "备份标签")
    notes.create_note("", "备份回收", ".md", "回收内容")
    notes.delete_note("备份回收.md")
    zip_bytes, zip_name = notes.backup_zip()
    zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    names = zf.namelist()
    check("backup_zip：返回 ZIP 字节与带时间戳文件名，包含全部笔记 / 标签 / 历史版本与回收站，不含 .tmp",
          zip_bytes[:2] == b"PK" and zip_name.startswith("notes-backup-") and zip_name.endswith(".zip")
          and plan_path in names and memo_path in names and "备份保留.md" in names
          and any(n.startswith(".meta/") for n in names)
          and any(n.startswith(".history/") for n in names)
          and any(n.startswith(".trash/") for n in names)
          and not any(n.endswith(".tmp") for n in names),
          str(names[:12]))
    check("backup_zip：压缩包内笔记内容与磁盘一致", zf.read(plan_path).decode("utf-8") == notes.read_note(plan_path, touch_recent=False)["content"])

    print("== 3. HTTP：新增 /api/notes/* 路由 ==")
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    req = make_http(base)
    try:
        st, _h, lst = req("GET", "/api/notes")
        check("GET /api/notes 返回 all_tags 与 recent，笔记项附带 tags",
              st == 200 and isinstance(lst.get("all_tags"), list) and "备份标签" in lst["all_tags"]
              and isinstance(lst.get("recent"), list) and any("tags" in n for n in lst["notes"]))

        q = urllib.parse.quote("苹果 香蕉")
        st, _h, sr = req("GET", "/api/notes/search?q=" + q)
        check("GET /api/notes/search?q= 多关键词搜索返回 results / total / snippet",
              st == 200 and sr["ok"] is True and sr["total"] == 1 and sr["results"][0]["path"] == plan_path
              and "苹果" in sr["results"][0]["snippet"])
        st2, _h, sr2 = req("GET", "/api/notes/search?q=&tag=" + urllib.parse.quote("#重要"))
        st3, _h, sr3 = req("GET", "/api/notes/search?q=&limit=1")
        st4, _h, sr4 = req("GET", "/api/notes/search?q=&limit=abc")
        check("GET /api/notes/search：tag 过滤、limit 截断保留 total、非法 limit 返回 400",
              st2 == 200 and [x["path"] for x in sr2["results"]] == [plan_path]
              and st3 == 200 and len(sr3["results"]) == 1 and sr3["total"] >= 3
              and st4 == 400 and sr4.get("ok") is False)

        # 为计划笔记新增一次保存以生成 HTTP 历史版本
        notes.save_note(plan_path, notes.read_note(plan_path, touch_recent=False)["content"] + "<p>HTTP 前修改</p>")
        qp = urllib.parse.quote(plan_path)
        st, _h, hr = req("GET", "/api/notes/history?path=" + qp)
        check("GET /api/notes/history 返回 versions（倒序）与 max=30",
              st == 200 and hr["ok"] is True and hr["max"] == 30 and len(hr["versions"]) >= 1)
        vid = hr["versions"][0]["id"]
        st, _h, hread = req("GET", "/api/notes/history/read?path=" + qp + "&id=" + urllib.parse.quote(vid))
        check("GET /api/notes/history/read 返回历史版本 content 与 time",
              st == 200 and hread["ok"] is True and hread["id"] == vid and bool(hread["content"]) and bool(hread["time"]))
        st_m, _h, r_m = req("GET", "/api/notes/history?path=")
        st_404, _h, r_404 = req("GET", "/api/notes/history?path=" + urllib.parse.quote("不存在.md"))
        st_v, _h, r_v = req("GET", "/api/notes/history/read?path=" + qp)
        check("GET /api/notes/history 错误处理：缺 path 返回 400、笔记不存在 404；history/read 缺 id 返回 400",
              st_m == 400 and "缺少笔记路径" in str(r_m.get("error"))
              and st_404 == 404 and "笔记不存在" in str(r_404.get("error"))
              and st_v == 400 and "缺少笔记路径或版本标识" in str(r_v.get("error")))

        st, _h, tr = req("GET", "/api/notes/trash")
        check("GET /api/notes/trash 返回 items 列表（含回收站测试条目）", st == 200 and tr["ok"] is True and len(tr["items"]) >= 1)
        st, hdr, raw = req("GET", "/api/notes/backup")
        with zipfile.ZipFile(io.BytesIO(raw)) as hz:
            hnames = hz.namelist()
        check("GET /api/notes/backup 返回 application/zip 附件（filename* 带 .zip）且可解压包含笔记",
              st == 200 and hdr.get("content-type") == "application/zip"
              and "filename*=UTF-8''" in hdr.get("content-disposition", "")
              and urllib.parse.quote("notes-backup-", safe="") in hdr.get("content-disposition", "")
              and plan_path in hnames and raw[:2] == b"PK")
        st, _h, md = req("GET", "/api/notes/export-markdown?path=" + qp)
        check("GET /api/notes/export-markdown 返回 Markdown 内容与 .md 文件名",
              st == 200 and md["ok"] is True and md["name"] == "计划.md" and md["content"].startswith("# 项目计划\n"))
        st_e, _h, er_e = req("GET", "/api/notes/export-markdown?path=")
        st_e2, _h, er_e2 = req("GET", "/api/notes/export-markdown?path=" + urllib.parse.quote("不存在.md"))
        check("GET /api/notes/export-markdown 错误处理：缺 path 400、笔记不存在 404",
              st_e == 400 and "缺少笔记路径" in str(er_e.get("error"))
              and st_e2 == 404 and "笔记不存在" in str(er_e2.get("error")))

        # POST /tags
        st, _h, tg = req("POST", "/api/notes/tags", {"path": plan_path, "tags": "重要, 新增标签"})
        check("POST /api/notes/tags 保存标签并返回 tags 与 tree.all_tags",
              st == 200 and tg["ok"] is True and tg["tags"] == ["重要", "新增标签"]
              and "新增标签" in tg["tree"]["all_tags"])
        st_404, _h, tg_404 = req("POST", "/api/notes/tags", {"path": "不存在.md", "tags": "x"})
        check("POST /api/notes/tags 笔记不存在返回 404", st_404 == 404 and "笔记不存在" in str(tg_404.get("error")))

        # POST history/restore
        old_vid = hr["versions"][-1]["id"]
        st, _h, rs = req("POST", "/api/notes/history/restore", {"path": plan_path, "id": old_vid})
        check("POST /api/notes/history/restore 恢复历史版本并返回 content / restored / restored_time / tags / tree",
              st == 200 and rs["ok"] is True and rs["restored"] == old_vid and bool(rs["restored_time"])
              and "项目计划" in rs["content"] and "tags" in rs and "tree" in rs)
        check("历史恢复后当前内容又生成新快照（版本数增加）", len(notes.history_list(plan_path)["versions"]) >= len(hr["versions"]) + 1)

        # POST import
        st, _h, im = req("POST", "/api/notes/import", {"dir": "", "name": "HTTP导入.md", "content": "# HTTP 标题\n\n内容 **加粗**\n"})
        check("POST /api/notes/import 导入 Markdown 返回 path / content / tree，并生成富文本 HTML",
              st == 200 and im["ok"] is True and im["path"] == "HTTP导入.md" and im["imported"] is True
              and '<span style="font-size:24px;">HTTP 标题</span>' in im["content"]
              and any(n["path"] == "HTTP导入.md" for n in im["tree"]["notes"]))
        st_bad, _h, im_bad = req("POST", "/api/notes/import", {"dir": "../越界", "name": "x.md", "content": "x"})
        check("POST /api/notes/import 非法目录返回 400", st_bad == 400 and im_bad.get("ok") is False)

        # POST trash flow
        st, _h, created = req("POST", "/api/notes/create", {"dir": "", "name": "HTTP回收站", "ext": ".md"})
        st, _h, saved = req("POST", "/api/notes/save", {"path": "HTTP回收站.md", "content": notes.RICH_PREFIX + "\n<p>HTTP 回收内容</p>"})
        st, _h, tgs = req("POST", "/api/notes/tags", {"path": "HTTP回收站.md", "tags": "回收标签"})
        st, _h, dl = req("POST", "/api/notes/delete", {"path": "HTTP回收站.md"})
        check("POST /api/notes/delete 返回 trash_id，列表接口立即出现回收站条目并保留标签 / 预览",
              st == 200 and dl["ok"] is True and bool(dl.get("trash_id"))
              and any(it["id"] == dl["trash_id"] and it["tags"] == ["回收标签"] and "HTTP 回收内容" in it["preview"]
                      for it in notes.list_trash()["items"]))
        st, _h, rs_t = req("POST", "/api/notes/trash/restore", {"id": dl["trash_id"]})
        check("POST /api/notes/trash/restore 恢复笔记并返回 path / tags / tree",
              st == 200 and rs_t["ok"] is True and rs_t["path"] == "HTTP回收站.md" and rs_t["tags"] == ["回收标签"]
              and any(n["path"] == "HTTP回收站.md" for n in rs_t["tree"]["notes"]))
        st, _h, dl2 = req("POST", "/api/notes/delete", {"path": "HTTP回收站.md"})
        st, _h, pg = req("POST", "/api/notes/trash/purge", {"id": dl2["trash_id"]})
        check("POST /api/notes/trash/purge 彻底删除条目", st == 200 and pg["ok"] is True and pg["purged"] == dl2["trash_id"]
              and all(it["id"] != dl2["trash_id"] for it in notes.list_trash()["items"]))
        st, _h, dl3 = req("POST", "/api/notes/create", {"dir": "", "name": "HTTP清空", "ext": ".md"})
        st, _h, d3 = req("POST", "/api/notes/delete", {"path": "HTTP清空.md"})
        st, _h, emp = req("POST", "/api/notes/trash/empty", {})
        check("POST /api/notes/trash/empty 清空回收站并返回 removed",
              st == 200 and emp["ok"] is True and emp["removed"] >= 1 and notes.list_trash()["items"] == [])
        st_bad_t, _h, bad_t = req("POST", "/api/notes/trash/restore", {"id": "../bad"})
        st_miss_t, _h, miss_t = req("POST", "/api/notes/trash/purge", {"id": "missing_entry"})
        check("POST /api/notes/trash/restore|purge 错误处理：无效 ID 400、不存在条目 404",
              st_bad_t == 400 and "回收站条目无效" in str(bad_t.get("error"))
              and st_miss_t == 404 and "回收站条目不存在" in str(miss_t.get("error")))
        st_hr, _h, hr_bad = req("POST", "/api/notes/history/restore", {"path": plan_path, "id": "no-such-id"})
        check("POST /api/notes/history/restore 版本不存在返回 404", st_hr == 404 and "历史版本不存在" in str(hr_bad.get("error")))
    finally:
        httpd.shutdown()

    print("== 4. 三端 v3.0.43 笔记体验优化静态锚点 ==")
    web_index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    tk_notes = (ROOT / "app" / "desktop" / "notes_window.py").read_text(encoding="utf-8")
    nat_notes = (ROOT / "windows_native" / "NotesDialog.cs").read_text(encoding="utf-8")
    nat_rich = (ROOT / "windows_native" / "NotesRich.cs").read_text(encoding="utf-8")
    reg_dialogs = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")

    p_start = web_index.find('id="panelNotes"')
    p_end = web_index.find('id="panelTools"', p_start) if p_start >= 0 else -1
    panel_html = web_index[p_start:p_end] if p_start >= 0 and p_end > p_start else ""
    tools_html = ""
    if 'id="notesTools"' in panel_html and 'id="notesImgBar"' in panel_html:
        tools_html = panel_html[panel_html.find('id="notesTools"'):panel_html.find('id="notesImgBar"')]
    tc = DirectChildCounter("notesTools")
    tc.feed(web_index)
    qc = DirectChildCounter("notesQuickActions")
    qc.feed(web_index)
    check("Web 笔记 DOM（v3.0.43 兼容 v3.0.44）：#notesTools 仍为 9 项直接子元素（7 按钮 + 2 分隔）不含旧快捷操作按钮；快捷操作已收纳进「管理」菜单，大纲栏已移除；搜索 / 筛选 / 最近 / 标签 / 图片条 / 文件输入 / 历史与回收站弹窗齐全",
          tc.started and len(tc.tags) == 9 and all(i not in tc.ids for i in (
              "btnNotesImport", "btnNotesExportMd", "btnNotesTag", "btnNotesFilterTag", "btnNotesHistory",
              "btnNotesTrash", "btnNotesBackup", "btnNotesInsertImage"))
          and not qc.started
          and all(k in panel_html for k in (
              'id="notesSearch"', 'id="notesFilterBar"', 'id="notesRecent"', 'id="notesTags"', 'id="notesImgBar"',
              'id="notesManageMenu"', 'id="btnNotesManage"', 'id="btnNotesToggleSide"',
              'id="notesImportFileInput"', 'id="notesImageFileInput"', 'id="btnNotesImgDelete"',
              'data-img-width="25"', 'data-img-width="50"', 'data-img-width="75"', 'data-img-width="100"',
              'data-img-align="left"', 'data-img-align="center"', 'data-img-align="right"'))
          and all(('id="%s"' % i) in panel_html for i in (
              "btnNotesImport", "btnNotesExportMd", "btnNotesTag", "btnNotesFilterTag", "btnNotesHistory",
              "btnNotesTrash", "btnNotesBackup", "btnNotesInsertImage"))
          and all(k in web_index for k in ('id="notesHistoryModal"', 'id="notesHistoryList"', 'id="notesHistoryPreview"',
                                           'id="btnNotesHistoryClose"', 'id="notesTrashModal"', 'id="notesTrashList"',
                                           'id="btnNotesTrashEmpty"', 'id="btnNotesTrashClose"'))
          and not any(k in panel_html for k in ('id="btnNotesNewFile"', 'id="btnNotesNewFolder"', 'id="notesExt"',
                                                'id="btnNotesCopy"', 'id="btnNotesCut"', 'id="btnNotesPaste"',
                                                'id="btnNotesSelectAll"', 'notes-side-top', 'notes-side-foot',
                                                'id="notesOutline"', 'id="notesOutlineSide"', 'id="notesQuickActions"')),
          f"tools={tc.tags} quick={qc.tags}")
    check("Web 笔记 JS（v3.0.43 兼容 v3.0.44）：自动保存 4000ms、防并发覆盖、搜索防抖、标签 / 历史 / 回收站 / Markdown / 备份 / 图片条 / 快捷键 / 右键粘贴（大纲函数已随大纲栏移除，管理菜单与链接识别接管）",
          all(k in web_app for k in (
              "const NOTES_AUTO_SAVE_MS = 4000;", "const NOTES_MAX_IMAGE_SIDE = 1600;",
              "function notesScheduleAutoSave(delay)", "async function notesSave(silent, auto)",
              "function notesMarkDirty()", "autoSavedAt", "' · 自动保存 '", "notesScheduleAutoSave();",
              "function notesRunSearch(", "function notesScheduleSearch()", "api('/api/notes/search?q='",
              "function notesEditTags()", "api('/api/notes/tags'", "function notesOpenTagFilterMenu()",
              "function notesOpenHistory(", "api('/api/notes/history?path='", "api('/api/notes/history/read?path='",
              "api('/api/notes/history/restore'", "function notesOpenTrash(", "api('/api/notes/trash/restore'",
              "api('/api/notes/trash/purge'", "api('/api/notes/trash/empty'", "function notesExportMarkdown(",
              "api('/api/notes/export-markdown?path='", "function notesImportMarkdownFiles(", "api('/api/notes/import'",
              "async function notesBackup()", "fetch('/api/notes/backup'", "function notesDownloadBlob(",
              "function notesApplyImageAttr(", "function notesShowImageBar(", "data-width", "data-align",
              "function notesPastePlainText()", "function notesPasteImageFromClipboard()", "function notesPasteFromMenu()",
              "function notesCodeTab(shift)", "'粘贴为纯文本'", "'粘贴图片'", "'插入图片…'",
              "function notesUpdateToolbarState()", "notesOnSelectionChange", "notesEditorContextMenuAt("))
          and all(k in web_app for k in (
              "range.insertNode(img)", "htmlData = cd.getData ? cd.getData('text/html') : '';",
              "const NOTES_FONT_SIZES = [12, 14, 16, 18, 20, 24, 28];", "function notesApplyFontSize(size)",
              "function notesToggleSizeMenu()", "function notesInPre(node)", "function notesMakePreBlock(text)",
              "function notesExitPreBlock(pre)", "function notesSetCaretInPre(pre)", "function notesNormalizeEditorDom()",
              "async function notesExport(path)", "function notesHandlePaste(e)",
              "function notesLinkifyEditor(")),
          "web app anchors missing")
    check("Web 笔记 CSS（v3.0.43 兼容 v3.0.44）：搜索 / 快捷按钮 / 筛选条 / 最近 / 标签 / 图片条与缩放对齐 / 大纲 / 历史与回收站弹窗样式，移动端隐藏大纲",
          all(k in web_css for k in (
              ".notes-search", ".notes-quick-btn", ".notes-filter-bar", ".notes-filter-chip", ".notes-recent-item",
              ".notes-tags", ".notes-tag-chip", ".notes-img-bar", ".notes-img-btn", ".notes-outline-side",
              ".notes-outline-item", ".notes-history-modal", ".notes-history-list", ".notes-history-preview",
              ".notes-trash-modal", ".notes-trash-item"))
          and "data-width" in web_css and "data-align" in web_css
          and ".notes-tools {" in web_css and ".notes-editor pre {" in web_css and ".notes-prompt-modal" in web_css
          and ".notes-manage-menu" in web_css and ".notes-link" in web_css,
          "web css missing")

    check("Tk 笔记（v3.0.43 兼容 v3.0.44）：自动保存、搜索 / 最近 / 标签筛选、6 个新弹窗与快捷按钮、Markdown / 备份 / 插图、纯文本粘贴与代码块 Tab 缩进（大纲栏与第二行快捷按钮已收纳 / 移除）",
          all(k in tk_notes for k in (
              "self._schedule_auto_save", "after(4000, self._auto_save_tick)", "def _save_core(self, silent: bool = False, auto: bool = False)",
              "def save(self) -> bool:", "自动保存", "self.search_var", "self.search_entry", "def _schedule_search(",
              "def _apply_search_filter(", "notes.search_notes(", "self.recent_btn", "def open_recent_menu(",
              "def filter_by_tag(", "def _set_tag_filter(", "self.tags_lbl",
              "self.import_btn = extra_tool(\"导入\"", "self.export_md_btn = extra_tool(\"导出MD\"",
              "self.tag_btn = extra_tool(\"标签\"", "self.filter_tag_btn = extra_tool(\"筛标签\"",
              "self.history_btn = extra_tool(\"历史\"", "self.trash_btn = extra_tool(\"回收站\"",
              "self.backup_btn = extra_tool(\"备份\"", "self.insert_image_btn = extra_tool(\"插图\"",
              "def edit_tags(", "notes.set_tags(", "def export_markdown(", "notes.export_markdown_note(",
              "def import_markdown(", "notes.import_markdown_text(", "def backup_notes(self)", "notes.backup_zip()",
              "def insert_image_file(", "def insert_image_dialog(", "def open_history(", "notes.history_list(",
              "notes.history_read(", "notes.history_restore(", "def open_trash(self)", "notes.list_trash()",
              "notes.restore_trash(", "notes.purge_trash(", "notes.empty_trash(", "def paste_plain_text(",
              "def _on_ctrl_shift_v(", "def _on_editor_tab(", "\"<Control-Shift-V>\"", "\"<Tab>\"", "\"<Shift-Tab>\"",
              "\"粘贴为纯文本\"", "\"插入图片…\"", "def _update_toolbar_state("))
          and all(k in tk_notes for k in (
              "class _RichHtmlParser(HTMLParser)", "def parse_rich_html(fragment: str)", "def save(self)",
              "def export_note(self, path", "notes.export_html_note", "self.save_btn = tool(\"保存\"",
              "self.export_btn = PillButton(extra, \"导出\"", "self.open_dir_btn = PillButton(extra, \"打开目录\"",
              "self.bold_btn = tool(\"加粗\"", "self.code_btn = tool(\"代码块\"",
              "self.color_btn = tool(\"文字颜色\"", "self.bg_btn = tool(\"背景色\"",
              "self.size_btn = tool(\"字号\"", "self.manage_btn = tool(\"管理 ▼\"",
              "\"在此新建笔记\"", "\"删除笔记\"", "self.editor_menu",
              "def _manage_menu_items(", "def toggle_side(", "def _apply_link_tags(", "def _on_ctrl_c("))
          and not any(k in tk_notes for k in ("self.outline_list", "text=\"大纲\"", "def _update_outline(",
                                               "def _on_outline_select(", "def _schedule_outline_update(")),
          "tk anchors missing")
    tk_lits = re.findall(r'"([^"\n]*)"', tk_notes)
    check("Tk 笔记界面标签不含旧提示说明文字（支持 Ctrl / 本地保存 / 从左侧选择 / 点击 / 双击 / 提示 / 说明）",
          not any(any(w in lit for w in ("支持 Ctrl", "本地保存", "从左侧选择", "点击", "双击", "提示", "说明"))
                  for lit in tk_lits),
          str([lit for lit in tk_lits if any(w in lit for w in ("支持", "说明", "提示", "点击"))])[:200])

    check("原生 NotesDialog（v3.0.43 兼容 v3.0.44）：自动保存 Timer、左侧搜索框 + 最近、8 项快捷操作（已收纳进管理菜单）、标签、历史 / 回收站弹窗、Markdown / 备份 / 插图拖拽、纯文本粘贴与代码块 Tab、右键粘贴选项",
          all(k in nat_notes for k in (
              "private const int AutoSaveMs = 3000;", "autoSaveTimer = new System.Windows.Forms.Timer",
              "internal Task<bool> SaveAsync(bool silent)", "internal async Task<bool> SaveAsync(bool silent, bool auto)",
              "autoSavedAt", "\" · 自动保存 \"", "var left = Stack(34, -100);", "searchBox = new TextBox",
              "AccessibleName = \"笔记搜索框\"", "recentBtn = Btn(\"最近\", null);", "var right = Stack(38, 34, -100);",
              "importBtn = Btn(\"导入\", null)", "exportMdBtn = Btn(\"导出MD\", null)", "tagBtn = Btn(\"标签\", null)",
              "filterTagBtn = Btn(\"筛标签\", null)", "historyBtn = Btn(\"历史\", null)", "trashBtn = Btn(\"回收站\", null)",
              "backupBtn = Btn(\"备份\", null)", "insertImageBtn = Btn(\"插图\", null)", "tagsLabel = new Label",
              "AccessibleName = \"当前笔记标签\"", "AllowDrop = true",
              "editor.DragDrop += delegate", "internal async Task EditTagsAsync()", "api/notes/tags",
              "api/notes/search?q=", "api/notes/history?path=", "api/notes/history/read?path=",
              "api/notes/history/restore", "internal async Task OpenHistoryAsync(string path)",
              "internal async Task OpenTrashAsync()", "api/notes/trash/restore", "api/notes/trash/purge",
              "api/notes/trash/empty", "internal async Task ExportMarkdownAsync(string path)",
              "api/notes/export-markdown?path=", "internal async Task ImportMarkdownAsync()", "api/notes/import",
              "internal async Task BackupAsync()", "api/notes/backup", "private bool InsertImageFile(string file)",
              "internal void PastePlainText()", "private bool HandleCodeTab(bool shift)",
              "editorMenu.Items.Add(\"粘贴为纯文本\"", "editorMenu.Items.Add(\"粘贴图片\"", "editorMenu.Items.Add(\"插入图片…\""))
          and all(k in nat_notes for k in (
              "sealed class NotesPanel", "private Control BuildLeft()", "private Control BuildRight()",
              "saveBtn = Btn(\"保存\", null, true);", "boldBtn = Btn(\"加粗\", null);", "codeBtn = Btn(\"代码块\", null);",
              "colorBtn = Btn(\"文字颜色\", null);", "bgColorBtn = Btn(\"背景色\", null);", "sizeBtn = Btn(\"字号\", null);",
              "new RichTextBox", "ShortcutsEnabled = true", "NotesRich.SerializeRtf", "NotesRich.BuildEditorRtf",
              "ToggleBold()", "ToggleCodeBlock()", "PickTextColor()", "PickBackgroundColor()", "api/notes/export-html",
              "api/notes/open-dir", "\"在此新建笔记\"", "\"删除笔记\"", "\"● 未保存\"", "\"已保存\"",
              "protected override bool ProcessCmdKey(ref Message msg, Keys keyData)",
              "keyData == (Keys.Control | Keys.S) && SaveNotesFromShortcut()",
              "keyData == (Keys.Control | Keys.C) && notesController.CopyFromShortcut()",
              "keyData == (Keys.Control | Keys.V) && notesController.PasteFromShortcut()",
              "editor.SelectedText = text;", "editor.SelectedRtf = frag",
              "internal void ToggleSidebar()", "internal void RefreshTheme()", "BuildManageMenu()",
              "editor.LinkClicked", "ApplyLinkFormatting()", "NotesRich.BuildEditorRtf(html, ink)"))
          and not any(k in nat_notes for k in ("outlineList", "AccessibleName = \"笔记大纲\"", "UpdateOutline(", "JumpToOutline(",
                                               "editor.Paste(DataFormats.GetFormat(DataFormats.UnicodeText))")),
          "native anchors missing")
    nat_lits = re.findall(r'"([^"\n]*)"', nat_notes)
    check("原生 NotesDialog / NotesRich：notesPanel 无 ComboBox、无旧新建按钮、无提示说明文字、保持 C# 5 语法约束",
          "new ComboBox" not in nat_notes
          and not any(k in nat_notes for k in ("Btn(\"新建笔记\"", "Btn(\"新建目录\"", "Btn(\"打开笔记目录\"",
                                                "Btn(\"复制\"", "Btn(\"剪切\"", "Btn(\"粘贴\"", "Btn(\"全选\"",
                                                "Btn(\"撤销\"", "Btn(\"重做\"", "extCombo", "新建笔记格式"))
          and not any(any(w in lit for w in ("支持 Ctrl", "本地保存", "从左侧选择", "点击", "双击", "提示", "说明"))
                      for lit in nat_lits)
          and not any(tok in nat_notes for tok in ('$"', "?.", "nameof(", "out var", "out _"))
          and not any(tok in nat_rich for tok in ('$"', "?.", "nameof(", "out var", "out _")),
          str([lit for lit in nat_lits if any(w in lit for w in ("支持", "说明", "提示", "点击"))])[:200])
    check("原生 RegressionDialogs：VerifyNotesDialog 保留 v3.0.42 PASS 并更新为 v3.0.44 单行 7 项工具栏 / 管理菜单 / 侧栏收起 / 链接 / 墨水文校验，新增 VerifyQuickTools 常用工具与主题校验",
          all(k in reg_dialogs for k in (
              "PASS 笔记内嵌视图（v3.0.42）", "PASS 笔记体验优化（v3.0.44）", "PASS 常用工具与主题（v3.0.44）",
              "笔记搜索框", "当前笔记标签", "ManageMenuTextsForTest()",
              "it.Text == \"粘贴为纯文本\"", "it.Text == \"插入图片…\""))
          and not any(tok in reg_dialogs for tok in ('$"', "?.", "nameof(", "out var", "out _")),
          "regression anchors missing")
    check("原生 NotesRich 保持 v3.0.42 粘贴图片修复锚点（CF_DIBV5 全 0 alpha / EMF 1px 白边）",
          "AllAlphaZero" in nat_notes and "alphaUndefined = compression == 0 || alphaMask == 0;" in nat_notes
          and "using (var bmp = new Bitmap(w + 1, h + 1, PixelFormat.Format24bppRgb))" in nat_rich)

    print("== 5. 禁用词 / 缺字字符 / 文件编码检查 ==")
    changed = (
        "web/index.html", "web/styles.css", "web/app.js", "app/notes.py", "server.py",
        "app/desktop/notes_window.py", "windows_native/NotesDialog.cs", "windows_native/NotesRich.cs",
        "windows_native/RegressionDialogs.cs", "tools/build_native.py", "tools/version_sync.py",
        "app/__init__.py", "version.json", "tests/v3042_test.py", "tests/v3043_test.py",
        "README.md", "dist/使用说明.txt",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = [rel for rel in changed
           if "\u540c\u4e8b" in (ROOT / rel).read_text(encoding="utf-8")
           or any(g in (ROOT / rel).read_text(encoding="utf-8") for g in banned_glyphs)]
    check("v3.0.43 改动文件无禁用词「\u540c\u4e8b」与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）", not bad, str(bad))
    lf_files = ("web/index.html", "web/styles.css", "web/app.js", "app/notes.py", "server.py",
                "app/desktop/notes_window.py", "windows_native/NotesDialog.cs", "windows_native/NotesRich.cs",
                "windows_native/RegressionDialogs.cs", "tools/version_sync.py", "app/__init__.py", "version.json",
                "tests/v3042_test.py", "tests/v3043_test.py")
    enc_bad = []
    for rel in lf_files:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" in raw:
            enc_bad.append(rel)
    for rel in ("README.md", "dist/使用说明.txt"):
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw:
            enc_bad.append(rel)
    raw_bn = (ROOT / "tools" / "build_native.py").read_bytes()
    if not raw_bn.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw_bn:
        enc_bad.append("tools/build_native.py")
    check("v3.0.43 改动源码 / 文档编码规范：源码 UTF-8 无 BOM + LF，README 与使用说明无 BOM + CRLF，build_native.py BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.43 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
