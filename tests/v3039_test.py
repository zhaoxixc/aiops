"""v3.0.39 回归测试：内嵌笔记（三端）、SSH 清屏保留提示符、客户端运行日志 6 行可滚动与收起/展开。

覆盖：
- app.notes.open_directory() 与 POST /api/notes/open-dir（打开笔记根目录，失败 400 中文错误）；
- TerminalScreen.clear_keep_prompt() / SshSession.clear_screen() 与 POST /api/ssh/clear 清屏后首行保留提示符；
- 三端（Web / Tk / 原生）内嵌笔记（主界面视图、左侧目录树右键新建、Ctrl+S、打开笔记目录、去提示文字）静态检查；
- Tk 客户端运行日志固定 6 行 + 滚动条 + 收起/展开，不再随日志追加自动撑高窗口；
- 原生回归 dialogs 内嵌笔记断言检查。

用法: python tests/v3039_test.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_v3039_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"
os.environ["ITEXE_SSH_TEST_ALLOW_ARGV"] = "1"
os.environ.pop("ITEXE_SSH_EXE", None)

from app import notes  # noqa: E402
from app import ssh_terminal as st  # noqa: E402
import server  # noqa: E402

FAKE = ROOT / "tests" / "fake_ssh.py"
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
    def req(method, path, body=None, timeout=30, raw=False):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        r = urllib.request.Request(base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json"} if data is not None else {})
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                content = resp.read().decode("utf-8", "replace")
                if raw:
                    return resp.status, content, dict(resp.headers)
                try:
                    return resp.status, json.loads(content)
                except Exception:  # noqa: BLE001
                    return resp.status, content
        except urllib.error.HTTPError as e:
            content = e.read().decode("utf-8", "replace")
            if raw:
                return e.code, content, dict(e.headers)
            try:
                return e.code, json.loads(content)
            except Exception:  # noqa: BLE001
                return e.code, content
    return req


def wait_plain(sess, needle, timeout=15.0):
    end = time.time() + timeout
    text = ""
    while time.time() < end:
        text = sess.plain_text()
        if needle in text:
            return text
        time.sleep(0.08)
    return text


def wait_for(pred, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.08)
    return False


def snap_line_text(line):
    runs = (line or {}).get("runs") or []
    parts = []
    col = 0
    for run in runs:
        try:
            start, chunk = int(run[0]), str(run[1])
        except Exception:  # noqa: BLE001
            continue
        if start > col:
            parts.append(" " * (start - col))
        parts.append(chunk)
        col = start + len(chunk)
    return "".join(parts).rstrip()


def quoted_strings(src):
    return re.findall(r'"([^"\n]*)"', src)


def main():
    notes_root = DATA_DIR / "notes"

    print("== 1. 笔记后端：open_directory() 与 /api/notes/open-dir ==")
    opened = []
    with patch.object(notes.os, "startfile", side_effect=lambda p: opened.append(str(p)), create=True):
        info = notes.open_directory()
    check("notes.open_directory() 定位/创建 data/notes 并调用系统文件管理器打开，返回 ok 与路径",
          info.get("ok") is True and Path(info.get("path") or "") == notes_root
          and notes_root.is_dir() and opened == [str(notes_root)], f"{info} {opened}")

    # Windows 无 os.startfile 时回退 explorer.exe；Linux / macOS 调用 xdg-open / open
    fallback_calls = []
    with patch.object(notes.sys, "platform", "win32"), \
            patch.object(notes.os, "startfile", None, create=True), \
            patch.object(notes.subprocess, "Popen", side_effect=lambda cmd, *a, **k: fallback_calls.append(list(cmd))):
        notes.open_directory()
    with patch.object(notes.sys, "platform", "linux"), \
            patch.object(notes.subprocess, "Popen", side_effect=lambda cmd, *a, **k: fallback_calls.append(list(cmd))):
        notes.open_directory()
    with patch.object(notes.sys, "platform", "darwin"), \
            patch.object(notes.subprocess, "Popen", side_effect=lambda cmd, *a, **k: fallback_calls.append(list(cmd))):
        notes.open_directory()
    check("open_directory 回退分支：Windows 无 startfile 用 explorer.exe，Linux 用 xdg-open，macOS 用 open",
          fallback_calls == [["explorer.exe", str(notes_root)], ["xdg-open", str(notes_root)], ["open", str(notes_root)]],
          str(fallback_calls))

    err_msg = ""
    with patch.object(notes.os, "startfile", side_effect=OSError("模拟失败"), create=True):
        try:
            notes.open_directory()
        except RuntimeError as exc:
            err_msg = str(exc)
    check("open_directory 调用系统打开失败时抛出中文 RuntimeError",
          "无法打开笔记目录" in err_msg and "模拟失败" in err_msg, err_msg)

    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    http_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    http_thread.start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    req = make_http(base)
    sid = ""
    try:
        opened.clear()
        with patch.object(notes.os, "startfile", side_effect=lambda p: opened.append(str(p)), create=True):
            status, r = req("POST", "/api/notes/open-dir", {})
        check("POST /api/notes/open-dir 返回 ok 与笔记根目录路径并调用系统打开",
              status == 200 and r.get("ok") is True and Path(r.get("path") or "") == notes_root
              and opened == [str(notes_root)], f"status={status} r={r} opened={opened}")
        with patch.object(notes, "open_directory", side_effect=RuntimeError("模拟失败")):
            status, r = req("POST", "/api/notes/open-dir", {})
        check("POST /api/notes/open-dir 打开失败返回 400 中文错误",
              status == 400 and r.get("ok") is False and "打开笔记目录失败：模拟失败" in str(r.get("error")), f"{status} {r}")

        # 回归：既有 /api/notes 接口保持兼容
        status, r = req("GET", "/api/notes")
        check("GET /api/notes 仍返回目录/笔记/格式列表与笔记根目录",
              status == 200 and r.get("ok") and Path(r.get("root") or "") == notes_root
              and isinstance(r.get("folders"), list) and isinstance(r.get("notes"), list)
              and any(f.get("ext") == ".md" for f in r.get("formats", [])))
        status, r = req("POST", "/api/notes/mkdir", {"dir": "", "name": "内嵌目录"})
        status2, r2 = req("POST", "/api/notes/create", {"dir": "内嵌目录", "name": "回归笔记", "ext": ".md", "content": ""})
        note_path = "内嵌目录/回归笔记.md"
        status3, r3 = req("POST", "/api/notes/save", {"path": note_path, "content": "第一行\r\n第二行"})
        status4, r4 = req("GET", "/api/notes/read?path=" + urllib.parse.quote(note_path))
        check("笔记接口回归：mkdir / create / save / read 往返一致（CRLF 规范为 LF）",
              status == 200 and r.get("dir") == "内嵌目录" and status2 == 200 and r2.get("path") == note_path
              and status3 == 200 and r3.get("ok") and status4 == 200 and r4.get("content") == "第一行\n第二行",
              f"{status} {r} / {status2} {r2} / {r4}")
        status, raw, headers = req("GET", "/api/notes/export?path=" + urllib.parse.quote(note_path), raw=True)
        cd = headers.get("Content-Disposition") or headers.get("content-disposition") or ""
        check("笔记接口回归：export 以附件导出原文并带 UTF-8 文件名",
              status == 200 and raw == "第一行\n第二行" and "attachment" in cd
              and "filename*=UTF-8''" in cd and urllib.parse.quote("回归笔记.md") in cd, cd)
        status, r = req("POST", "/api/notes/rename", {"path": note_path, "new_name": "回归改名.txt"})
        renamed_path = "内嵌目录/回归改名.txt"
        check("笔记接口回归：rename 重命名笔记并返回最新树",
              status == 200 and r.get("ok") and r.get("path") == renamed_path
              and any(n.get("path") == renamed_path for n in (r.get("tree") or {}).get("notes", [])))
        status, r = req("POST", "/api/notes/delete-dir", {"dir": "内嵌目录"})
        check("笔记接口回归：非空目录删除返回 400，删除笔记后可删除空目录",
              status == 400 and r.get("ok") is False
              and req("POST", "/api/notes/delete", {"path": renamed_path})[0] == 200
              and req("POST", "/api/notes/delete-dir", {"dir": "内嵌目录"})[0] == 200)

        print("== 2. SSH 清屏保留提示符：VT 屏幕 / SshSession / HTTP /api/ssh/clear ==")
        check("_line_looks_like_prompt 识别常见提示符与提示符后已输入命令，不把普通输出当提示符",
              st._line_looks_like_prompt("user@host:~$ ")
              and st._line_looks_like_prompt("root@host:/etc# ")
              and st._line_looks_like_prompt("PS C:\\Users\\me> ")
              and st._line_looks_like_prompt("user@host:~❯ ")
              and st._line_looks_like_prompt("user@host:~$ ls -la")
              and not st._line_looks_like_prompt("user@host:~$ ls -la", allow_typed=False)
              and not st._line_looks_like_prompt("total 12")
              and not st._line_looks_like_prompt("GOT:hello")
              and not st._line_looks_like_prompt(""))

        scr = st.TerminalScreen(50, 8)
        scr.feed("Welcome banner\r\noutput line\r\nuser@host:~$ ")
        epoch0 = scr.hist_epoch
        scr.clear_keep_prompt()
        snap = scr.snapshot(include_history=True)
        check("TerminalScreen.clear_keep_prompt 清空屏幕与回滚历史，并把当前提示符行保留到首行（光标列正确、hist_epoch 递增）",
              snap_line_text(snap["lines"][0]) == "user@host:~$" and snap["cursor"] == [0, 13]
              and all(not ln["runs"] for ln in snap["lines"][1:]) and snap["history"] == []
              and scr.hist_epoch > epoch0 and scr.plain_text() == "user@host:~$",
              f"top={snap_line_text(snap['lines'][0])!r} cursor={snap['cursor']} epoch={scr.hist_epoch}")

        scr2 = st.TerminalScreen(50, 6)
        scr2.feed("banner\r\nroot@box:/# ls -la")
        scr2.clear_keep_prompt()
        snap2 = scr2.snapshot(include_history=True)
        check("clear_keep_prompt 保留提示符后已输入的命令与光标位置（类似 Ctrl+L）",
              snap_line_text(snap2["lines"][0]) == "root@box:/# ls -la" and snap2["cursor"] == [0, 18]
              and all(not ln["runs"] for ln in snap2["lines"][1:]) and snap2["history"] == [],
              f"top={snap_line_text(snap2['lines'][0])!r} cursor={snap2['cursor']}")

        scr3 = st.TerminalScreen(50, 6)
        scr3.feed("head\r\n\x1b[32mgreen@host\x1b[0m:~$ ")
        before_runs = [list(x) for x in scr3.snapshot()["lines"][1]["runs"]]
        scr3.clear_keep_prompt()
        after_runs = scr3.snapshot()["lines"][0]["runs"]
        check("clear_keep_prompt 保留提示符的着色样式（runs 与清屏前一致）",
              len(before_runs) >= 2 and after_runs == before_runs and snap_line_text({"runs": after_runs}) == "green@host:~$",
              f"before={before_runs} after={after_runs}")

        scr4 = st.TerminalScreen(50, 6)
        scr4.feed("output line\r\nadmin@box:~$ \r\n")
        scr4.clear_keep_prompt()
        snap4 = scr4.snapshot(include_history=True)
        check("clear_keep_prompt 在光标位于提示符下方空行时，从底部向上找到最近提示符行保留",
              snap_line_text(snap4["lines"][0]) == "admin@box:~$" and snap4["cursor"] == [0, 12]
              and all(not ln["runs"] for ln in snap4["lines"][1:]), f"cursor={snap4['cursor']}")

        scr5 = st.TerminalScreen(50, 6)
        scr5.feed("total 12\r\ndrwxr-xr-x 2 root root 4096\r\nlast output line\r\n")
        scr5.clear_keep_prompt()
        snap5 = scr5.snapshot(include_history=True)
        check("clear_keep_prompt 对无提示符的普通输出执行完整清空（不误保留输出行）",
              scr5.plain_text() == "" and snap5["history"] == [] and snap5["cursor"] == [0, 0]
              and all(not ln["runs"] for ln in snap5["lines"]), f"plain={scr5.plain_text()!r}")

        scr6 = st.TerminalScreen(50, 6)
        scr6.feed("user@host:~$ ")
        scr6.clear_all()
        snap6 = scr6.snapshot(include_history=True)
        check("TerminalScreen.clear_all 仍为完整清空（即使有提示符也不保留）",
              scr6.plain_text() == "" and snap6["history"] == [] and snap6["cursor"] == [0, 0]
              and all(not ln["runs"] for ln in snap6["lines"]))

        sess = st.SshSession(host="127.0.0.1", argv=[sys.executable, "-c", "pass"], cols=50, rows=8)
        for i in range(1, 14):
            sess._on_output("输出内容%d\r\n" % i)
        sess._on_output("user@host:~$ ")
        old_cursor = max(1, sess.rev - 1)
        had_scroll = bool(sess.scroll_log)
        cleared = sess.clear_screen()
        lines = (cleared.get("screen") or {}).get("lines") or []
        check("SshSession.clear_screen 先把提示符保留到首行，清空屏幕/历史/滚动日志并返回 reset 快照",
              had_scroll and cleared.get("ok") and cleared.get("reset") is True and cleared.get("changed") is True
              and cleared.get("cursor") == sess.rev and (cleared.get("screen") or {}).get("history") == []
              and snap_line_text(lines[0]) == "user@host:~$" and cleared["screen"].get("cursor") == [0, 13]
              and all(not ln.get("runs") for ln in lines[1:])
              and sess.plain_text() == "user@host:~$" and not sess.scroll_log
              and sess.scroll_floor_rev == sess.rev,
              f"top={snap_line_text(lines[0]) if lines else ''!r} plain={sess.plain_text()!r}")
        old_read = sess.read(cursor=old_cursor, wait=0)
        check("清屏后旧游标读取收到 reset=True 快照（强制三端重置为仅含提示符的首屏）",
              old_read.get("reset") is True and old_read.get("cursor") == sess.rev
              and old_read.get("screen", {}).get("history") == []
              and snap_line_text(old_read["screen"]["lines"][0]) == "user@host:~$")
        sess._on_output("ls\r\nfile1\r\n")
        check("清屏后新输出从保留的提示符行继续（提示符 + 已输入命令仍在首行）",
              sess.plain_text().splitlines()[0] == "user@host:~$ ls"
              and "file1" in sess.plain_text(), repr(sess.plain_text()[:120]))
        sess.close()

        sess_b = st.SshSession(host="127.0.0.1", argv=[sys.executable, "-c", "pass"], cols=50, rows=8)
        for i in range(1, 12):
            sess_b._on_output("会话输出%d\r\n" % i)
        cleared_b = sess_b.clear_screen()
        lines_b = (cleared_b.get("screen") or {}).get("lines") or []
        check("SshSession.clear_screen 对无提示符输出仍完整清空（v3.0.38 回归）",
              cleared_b.get("reset") is True and sess_b.plain_text() == ""
              and (cleared_b.get("screen") or {}).get("history") == []
              and all(not ln.get("runs") for ln in lines_b), repr(sess_b.plain_text()[:120]))
        sess_b.close()
        check("clear_session 不存在的会话返回 closed 错误", st.clear_session("ssh-missing").get("closed") is True)

        # 真实假 SSH 会话 + HTTP /api/ssh/clear
        argv = [sys.executable, "-u", str(FAKE), "-p", "2222", "-l", "demo", "127.0.0.1"]
        status, opened_s = req("POST", "/api/ssh/open", {"host": "127.0.0.1", "port": 2222, "user": "demo",
                                                         "auth": "password", "cols": 86, "rows": 20,
                                                         "name": "清屏保留提示符", "_argv": argv})
        sid = str((opened_s.get("session") or {}).get("id") or "")
        check("POST /api/ssh/open 打开假 SSH 会话", status == 200 and opened_s.get("ok") and bool(sid), str(opened_s)[:200])
        sess2 = st.get_session(sid) if sid else None
        if sess2:
            wait_plain(sess2, "fake$", timeout=15)
            for cmd in ("alpha", "beta", "gamma"):
                req("POST", "/api/ssh/input", {"id": sid, "data": cmd + "\r"})
            wait_plain(sess2, "GOT:gamma", timeout=15)
            wait_for(lambda: sess2.plain_text().rstrip().endswith("fake$"), timeout=8)
            status, clr = req("POST", "/api/ssh/clear", {"id": sid})
            clr_lines = (clr.get("screen") or {}).get("lines") or []
            top = snap_line_text(clr_lines[0]) if clr_lines else ""
            check("POST /api/ssh/clear 清屏后首行保留提示符 fake$，其余行与回滚历史清空，会话保持运行",
                  status == 200 and clr.get("ok") and clr.get("reset") is True and clr.get("alive") is True
                  and clr.get("status") == "running" and clr.get("screen", {}).get("history") == []
                  and top == "fake$" and clr["screen"].get("cursor") == [0, 6]
                  and all(not ln.get("runs") for ln in clr_lines[1:])
                  and "GOT:gamma" not in sess2.plain_text() and sess2.plain_text() == "fake$",
                  f"status={status} top={top!r} cursor={(clr.get('screen') or {}).get('cursor')} "
                  f"plain={sess2.plain_text()[-160:]!r}")
            req("POST", "/api/ssh/input", {"id": sid, "data": "after-clear\r"})
            after_text = wait_plain(sess2, "GOT:after-clear", timeout=15)
            check("清屏后同一 SSH 会话可继续输入并输出，随后重新出现提示符",
                  "GOT:after-clear" in after_text and wait_for(lambda: sess2.plain_text().rstrip().endswith("fake$"), timeout=8),
                  repr(after_text[-160:]))
        else:
            check("假 SSH 会话创建后仍可读取", False, "session missing")
        status, bad = req("POST", "/api/ssh/clear", {})
        check("POST /api/ssh/clear 缺少会话标识仍返回 400", status == 400 and bad.get("ok") is False)
        status, gone = req("POST", "/api/ssh/clear", {"id": "ssh-not-exist"})
        check("POST /api/ssh/clear 不存在的会话仍返回 404", status == 404 and gone.get("closed") is True)
        if sid:
            req("POST", "/api/ssh/close", {"id": sid})
            sid = ""
    finally:
        try:
            if sid:
                req("POST", "/api/ssh/close", {"id": sid})
        except Exception:  # noqa: BLE001
            pass
        try:
            httpd.shutdown()
            httpd.server_close()
        except Exception:  # noqa: BLE001
            pass
        st.close_all_sessions()

    print("== 3. 三端静态/结构检查：内嵌笔记（v3.0.40 改造）、提示符清屏、客户端日志 6 行 ==")
    web_index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    tk_ctrl = (ROOT / "app" / "desktop" / "controller.py").read_text(encoding="utf-8-sig")
    tk_notes = (ROOT / "app" / "desktop" / "notes_window.py").read_text(encoding="utf-8-sig")
    tk_ssh = (ROOT / "app" / "desktop" / "ssh_terminal.py").read_text(encoding="utf-8-sig")
    tk_agent = (ROOT / "app" / "desktop" / "agent.py").read_text(encoding="utf-8-sig")
    nat_program = (ROOT / "windows_native" / "Program.cs").read_text(encoding="utf-8-sig")
    nat_notes = (ROOT / "windows_native" / "NotesDialog.cs").read_text(encoding="utf-8-sig")
    nat_rich = (ROOT / "windows_native" / "NotesRich.cs").read_text(encoding="utf-8-sig")
    nat_ssh = (ROOT / "windows_native" / "SshTerminal.cs").read_text(encoding="utf-8-sig")
    reg_dialogs = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8-sig")

    # ---- Web
    idx_report = web_index.find('id="btnReport"')
    idx_notes = web_index.find('id="btnNotes"')
    idx_fixes = web_index.find('id="btnFixes"')
    check("Web 主界面：「笔记」按钮仍紧跟「导出报告」右侧，点击打开主界面内嵌 #panelNotes（旧 #notesModal 弹窗已移除）",
          idx_report >= 0 and idx_notes > idx_report and idx_notes < idx_fixes
          and 'id="panelNotes"' in web_index and 'id="notesModal"' not in web_index
          and 'id="btnCloseNotes"' not in web_index and "openNotesModal" not in web_app
          and "$('#btnNotes').addEventListener('click', openNotesView)" in web_app
          and "function openNotesView" in web_app and "switchTab('notes')" in web_app
          and "function enterNotes" not in web_app,
          f"report={idx_report} notes={idx_notes} fixes={idx_fixes}")

    p_start = web_index.find('id="panelNotes"')
    p_end = web_index.find('id="panelTools"', p_start) if p_start >= 0 else -1
    panel_html = web_index[p_start:p_end] if p_start >= 0 and p_end > p_start else ""
    check("Web 内嵌笔记 DOM（v3.0.40）：无默认根/新建按钮/格式下拉；标题下 保存/导出/打开目录 + 富文本编辑器/格式工具栏/右键菜单",
          'class="notes-workspace"' in panel_html and 'class="notes-tree" id="notesTree"' in panel_html
          and all(f'id="{i}"' in panel_html for i in ("notesTitle", "notesDirty", "notesEditor", "btnNotesSave",
                                                     "btnNotesExport", "btnNotesOpenDir", "notesMenu", "notesTools",
                                                     "btnNotesSize", "notesSizeMenu",
                                                     "btnNotesBold", "btnNotesCode", "notesColor", "notesBg"))
          and 'class="ssh-ctx-menu hidden" id="notesMenu"' in panel_html
          and 'contenteditable="true"' in panel_html and '>打开笔记目录</button>' in panel_html
          and "笔记目录树" in panel_html and "笔记编辑区" in panel_html
          and not any(k in panel_html for k in ('id="btnNotesNewFile"', 'id="btnNotesNewFolder"', 'id="notesExt"',
                                                'id="btnNotesCopy"', 'id="btnNotesCut"', 'id="btnNotesPaste"',
                                                'id="btnNotesSelectAll"', 'notes-side-top', 'notes-side-foot'))
          and 'id="notesInputModal"' in web_index and 'id="btnNotesInputOk"' in web_index
          and 'id="btnNotesInputCancel"' in web_index)
    hint_words = ("支持 Ctrl", "本地保存", "从左侧选择", "双击", "点击左侧", "提示：", "说明：", "未保存切换")
    check("Web 内嵌笔记界面已去掉提示说明文字（无旧版提示/空状态/存储位置说明）",
          panel_html != "" and not any(w in panel_html for w in hint_words)
          and "notes-empty" not in web_index and "notes-root-hint" not in web_index
          and "本地保存于数据目录" not in web_index and "notes-head-sub" not in web_index)

    check("Web 笔记 JS：目录树顶层直接渲染目录/笔记（无「我的笔记」根）、空白/目录/笔记右键菜单（在此新建笔记/新建目录/删除目录/重命名/导出/删除笔记）",
          all(k in web_app for k in ("function notesRenderTree", "function notesTreeMenuAt", "'在此新建笔记'",
                                     "'新建笔记'", "'新建目录'", "'删除目录'", "'重命名'", "'导出'", "'删除笔记'",
                                     "notes-tree-group", "notes-tree-note", "notes-grp-caret", "notesState.collapsed"))
          and "addDir('', '我的笔记', 0)" not in web_app and "'我的笔记'" not in web_app
          and "notesTreeEl.addEventListener('contextmenu'" in web_app
          and "notesTreeEl.addEventListener('click'" in web_app and "notesOpenFile(" in web_app)
    check("Web 笔记 JS：右键新建/保存/导出 HTML/重命名/删除接口 + Ctrl+S 捕获 + 富文本（加粗/代码块/文字颜色/背景色/粘贴图片）",
          all(k in web_app for k in ("function notesNewFolder", "function notesNewFile", "function notesSave",
                                     "function notesExport", "function notesRename", "function notesDeleteFile",
                                     "function notesDeleteFolder", "function notesOpenDir", "function notesBold",
                                     "function notesCodeBlock", "function notesApplyColor", "function notesApplyBg", "function notesApplyFontSize", "function notesInPre",
                                     "function notesInsertImageDataUrl", "function notesHandlePaste",
                                     "function notesImageFileToPngDataUrl", "function notesSerializeEditor",
                                     "function notesHtmlFromContent", "RICH_PREFIX", "itexe-notes-rich:v1",
                                     "/api/notes/mkdir", "/api/notes/create", "/api/notes/save", "/api/notes/rename",
                                     "/api/notes/delete", "/api/notes/delete-dir", "/api/notes/export-html",
                                     "/api/notes/open-dir", "btnNotesOpenDir", "btnNotesBold", "btnNotesCode",
                                     "notesColor", "notesBg", "btnNotesSize", "notesSizeMenu"))
          and "'paste', notesHandlePaste" in web_app
          and "function notesCopy" not in web_app and "function notesCut" not in web_app
          and "function notesPaste(" not in web_app and "function notesSelectAll" not in web_app
          and "btnNotesCopy" not in web_app and "btnNotesCut" not in web_app
          and "btnNotesPaste" not in web_app and "btnNotesSelectAll" not in web_app
          and "notesExt" not in web_app and "btnNotesNewFile" not in web_app and "btnNotesNewFolder" not in web_app
          and "(e.ctrlKey || e.metaKey) && !e.altKey && (e.key === 's' || e.key === 'S')" in web_app
          and "const panel = $('#panelNotes');" in web_app
          and "notesSave(false);" in web_app)
    check("Web 旧笔记弹窗逻辑已清除，菜单互斥：sshHideMenus 同步隐藏 #notesMenu，Escape 先关闭笔记右键菜单",
          "function openNotesModal" not in web_app and "function closeNotesModal" not in web_app
          and "notesFolders" not in web_app and "notesFiles" not in web_app
          and "['#sshTermMenu', '#sshHostMenu', '#notesMenu'].forEach" in web_app
          and "const notesMenu = $('#notesMenu');" in web_app
          and "sshHideMenus(); return;" in web_app)
    check("Web 笔记 CSS：工作区/目录树/富文本编辑页/格式工具栏/命名输入弹窗/顶部按钮高亮，旧布局与旧 .notes-modal 样式已移除",
          all(k in web_css for k in (".notes-panel {", ".notes-workspace {", ".notes-side {", ".notes-tree {",
                                     ".notes-tree-group", ".notes-tree-note", ".notes-main {", ".notes-tools {",
                                     ".notes-tools {", ".notes-fmt-btn", ".notes-color-wrap", ".notes-size-wrap", ".notes-editor {",
                                     ".notes-editor pre {", ".notes-editor img {", ".notes-prompt-modal",
                                     ".notes-input {", ".top-notes.active"))
          and ".notes-modal" not in web_css and ".notes-item.active" not in web_css
          and ".notes-side-top" not in web_css and ".notes-side-foot" not in web_css)
    check("Web SSH 清屏：清屏按钮 title 说明类似执行 clear 并在顶部保留提示符；清屏仍调用 /api/ssh/clear 应用 reset",
          # v3.0.50：工具栏移除清屏按钮，清屏说明保留在终端 title 与右键菜单「清屏」中，/api/ssh/clear 逻辑不变
          'id="btnSshClear"' not in web_index and "清屏（类似执行 clear 命令：清空屏幕与回滚历史并在顶部保留提示符" in web_index
          and "{ label: '清屏', icon: 'i-eraser', action: sshClearView }" in web_app
          and "类似执行 clear 的清屏" in web_app and "async function sshClearView()" in web_app
          and "/api/ssh/clear" in web_app and "function sshClearViewLocal" in web_app)

    # ---- Tk
    check("Tk 主界面：笔记内嵌在 panel_notes，#panel_notes 由 switch_tab('notes') 管理显隐并高亮侧栏「笔记」按钮（v3.0.44 与「常用工具」并排）",
          "self.panel_notes = tk.Frame(self.panel_holder" in tk_ctrl
          and "def _ensure_notes_embedded" in tk_ctrl
          and "win = NotesWindow(self, parent=self.panel_notes)" in tk_ctrl
          and 'elif tab == "notes":' in tk_ctrl and "target = self.panel_notes" in tk_ctrl
          and "self.side_notes_btn = b1" in tk_ctrl and "self.side_tools_btn = b2" in tk_ctrl
          and 'for key, active in (("side_notes_btn", tab == "notes"), ("side_tools_btn", tab == "tools")):' in tk_ctrl
          and "self.switch_tab(\"notes\")" in tk_ctrl and "return getattr(self, \"_notes_win\", None)" in tk_ctrl
          and "NotesWindow(self)" not in tk_ctrl)
    check("Tk 内嵌笔记（v3.0.40）：Treeview 目录树顶层无默认根/格式下拉与新建按钮已移除 + 圆角右键菜单（空白/目录/笔记）",
          all(k in tk_notes for k in ("class NotesWindow", "parent=None", "self.embedded = parent is not None",
                                      "NotesTree.Treeview", "tree.insert(parent_iid, \"end\", iid=iid",
                                      "tree.insert(parent_iid, \"end\", iid=niid",
                                      "def _tree_menu_items", "def _tree_menu_labels", "def _popup_tree_menu",
                                      "def _on_tree_menu", "popup_rounded_menu", '"在此新建笔记"', '"新建目录"',
                                      '"删除目录"', '"重命名"', '"导出"', '"删除笔记"', '"打开"'))
          and 'add_folder("", "", "我的笔记")' not in tk_notes and '"我的笔记"' not in tk_notes
          and "ext_combo" not in tk_notes and "ext_var" not in tk_notes
          and "new_note_btn" not in tk_notes and "new_folder_btn" not in tk_notes
          and 'PillButton(head, "打开笔记目录"' not in tk_notes
          and "self.tree.bind(\"<Button-3>\", self._on_tree_menu)" in tk_notes
          and "self.tree.bind(\"<Button-1>\", self._on_tree_click)" in tk_notes)
    check("Tk 内嵌笔记：右键新建/重命名/删除、保存/导出 HTML/打开目录按钮、Ctrl+S、富文本（加粗/代码块/颜色/背景色/粘贴图片）与右键菜单",
          all(k in tk_notes for k in ("def new_folder(self, parent_dir", "def new_note(self, directory",
                                      "def rename_note(self, path", "def delete_note(self, path",
                                      "def delete_folder(self, target_dir", "def save(self)",
                                      "def export_note(self, path", "notes.export_html_note", "def open_notes_directory(self)",
                                      "notes.open_directory()", "def _on_ctrl_s", "def _on_ctrl_a",
                                      'self.editor.bind("<Control-s>", self._on_ctrl_s)',
                                      'self.tree.bind("<Control-s>", self._on_ctrl_s)',
                                      'self.open_dir_btn = PillButton(extra, "打开目录"',
                                      'self.save_btn = tool("保存"', 'self.export_btn = PillButton(extra, "导出"',
                                      'self.bold_btn = tool("加粗"', 'self.code_btn = tool("代码块"',
                                      'self.color_btn = tool("文字颜色"', 'self.bg_btn = tool("背景色"',
                                      "def toggle_bold", "def toggle_code_block", "def apply_text_color",
                                      "def apply_bg_color", "def insert_image_data_url", "def clipboard_image_png",
                                      "def _serialize_rich", "def _load_rich", "RICH_PREFIX",
                                      "def copy_selection", "def cut_selection", "def paste_clipboard",
                                      "def select_all", "def undo_edit", "def redo_edit",
                                      "filedialog.asksaveasfilename", "editor_menu"))
          and 'self.title_lbl = tk.Label(title_row, text=""' in tk_notes
          and 'self.dirty_lbl = tk.Label(title_row, text=""' in tk_notes
          and '"● 未保存"' in tk_notes and '"已保存"' in tk_notes
          and 'tool("新建笔记"' not in tk_notes and 'tool("新建目录"' not in tk_notes
          and 'tool("复制"' not in tk_notes and 'tool("剪切"' not in tk_notes
          and 'tool("粘贴"' not in tk_notes and 'tool("全选"' not in tk_notes
          and 'tool("撤销"' not in tk_notes and 'tool("重做"' not in tk_notes)
    tk_lits = quoted_strings(tk_notes)
    check("Tk 内嵌笔记不含说明提示文字与旧独立弹窗痕迹（无提示标签、无 Toplevel 标题「笔记」说明文案）",
          not any(any(w in lit for w in ("支持 Ctrl", "本地保存", "从左侧选择", "点击", "双击", "提示", "说明"))
                  for lit in tk_lits)
          and not any(k in tk_notes for k in ("count_lbl", "dir_lbl", "format_lbl", "hint_lbl", "hint_text", "sub_lbl")),
          str([lit for lit in tk_lits if any(w in lit for w in ("支持", "说明", "提示", "点击"))])[:200])
    check("Tk SSH 清屏：按钮提示与实现改为类似 clear 并在顶部保留提示符（仍调用 sess.clear_screen() 应用 reset 快照）",
          "清屏（类似执行 clear 命令：清空屏幕与回滚历史并在顶部保留提示符），不结束会话" in tk_ssh
          and "def _clear_view(self):" in tk_ssh and "sess.clear_screen()" in tk_ssh
          and "self._history = []" in tk_ssh and "self._screen = self._blank_screen_state()" in tk_ssh
          and "保留顶部提示符" in tk_ssh and "清空当前屏幕与回滚历史" not in tk_ssh)

    # ---- Tk 客户端运行日志
    check("Tk 客户端运行日志：Text 固定 6 行、wrap=none、右侧滚动条与「收起日志/展开日志」切换按钮，日志卡片自适应高度（v3.0.40 修复空白）",
          "tk.Text(log_in, height=6, wrap=\"none\"" in tk_agent
          and "self.log_scroll = tk.Scrollbar(log_in, orient=\"vertical\", command=self.log_text.yview" in tk_agent
          and "self.log_text.configure(yscrollcommand=self.log_scroll.set, state=\"disabled\")" in tk_agent
          and 'self.log_toggle = PillButton(log_head, "收起日志", command=self.toggle_logs' in tk_agent
          and "def toggle_logs(self):" in tk_agent
          and "self.log_card.pack_forget()" in tk_agent
          and 'self.log_toggle.set_text("展开日志")' in tk_agent
          and 'self.log_toggle.set_text("收起日志")' in tk_agent
          and "self.log_card.pack(fill=\"x\", after=self.log_head)" in tk_agent
          and "log_card = RoundedBox(body, bg=C[\"panel\"], border=C[\"border\"], radius=12, autoheight=True)" in tk_agent
          and "log_card = RoundedBox(body, bg=C[\"panel\"], border=C[\"border\"], radius=12, autoheight=False)" not in tk_agent
          and "tk.Text(log_in, height=14" not in tk_agent)
    check("Tk 客户端窗口：初始高度约 780，仅在窗口映射后启动适配与收起/展开日志时按内容调整（allow_shrink），日志追加不再自动撑高窗口",
          "round(780 * self._layout_scale)" in tk_agent
          and "def _fit_window_height(self, allow_shrink: bool = False)" in tk_agent
          and "def _fit_after_startup(self):" in tk_agent
          and "self.root.after(80, self._fit_after_startup)" in tk_agent
          and "show_window(self.root)" in tk_agent and "self._init_tray()" in tk_agent
          and "self._fit_window_height(allow_shrink=True)" in tk_agent
          and "def _schedule_fit_window" not in tk_agent and "def _run_fit_window" not in tk_agent
          and "_schedule_fit_window" not in tk_agent
          and "self.log_text.see(\"end\")" in tk_agent
          and "self.log_text.delete(\"1.0\"" in tk_agent)
    check("Tk 客户端日志追加与连接状态更新不触发窗口自适应（_append_log / connected 分支不再调用 _fit_window_height）",
          "def _append_log(self, line: str):" in tk_agent
          and "_fit_window_height" not in tk_agent.split("def _append_log(self, line: str):", 1)[1].split("def _set_state(", 1)[0]
          and "_fit_window_height" not in tk_agent.split("def _set_state(self, kind: str, detail=None):", 1)[1].split("def ", 1)[0])

    # ---- 原生
    check("原生主界面：顶部「笔记」按钮位于 SSH 终端后（v3.0.44 右侧紧跟「常用工具」），SwitchTabMode 支持 notes（切换面板、按钮选中态、聚焦编辑器）",
          'notesTabButton = (RoundedButton)Btn("笔记", (s, e) => OpenNotes());' in nat_program
          and "notesTabButton, toolsTabButton, fixesButton));" in nat_program
          and 'bool notes = mode == "notes";' in nat_program and "if (notes) EnsureNotesPanel();" in nat_program
          and "if (notesTabButton != null) notesTabButton.SelectedStyle = notes;" in nat_program
          and "if (notesPanel != null) notesPanel.Visible = notes;" in nat_program
          and "notesPanel.BringToFront(); if (notesController != null) notesController.FocusEditor();" in nat_program)
    check("原生内嵌笔记（v3.0.40）：NotesPanel 左右两栏无默认根/新建按钮/格式下拉，NotesTree 顶层直接显示目录与笔记/圆角右键菜单",
          all(k in nat_notes for k in ("internal sealed class NotesTree : Control", "sealed class NotesPanel",
                                       "SlimScrollBar", "RoundedMenuForm", "private void EnsureNotesPanel()",
                                       "private Control BuildLeft()", "private Control BuildRight()",
                                       "mainBody.Controls.Add(panel)", "panel.Visible = false;",
                                       '"在此新建笔记"', '"新建目录"', '"删除目录"', '"重命名"', '"导出"', '"删除笔记"',
                                       '"打开"', "protected override void OnMouseDown", "MouseButtons.Right"))
          and "internal void SetData(" in nat_notes and "BuildRows()" in nat_notes
          and "extCombo" not in nat_notes and "新建笔记格式" not in nat_notes
          and 'dir.Length == 0 ? "我的笔记"' not in nat_notes)
    check("原生内嵌笔记：Ctrl+S（ProcessCmdKey + SaveNotesFromShortcut）、打开目录 POST /api/notes/open-dir、导出 HTML、富文本格式工具栏与 NotesRich 互转",
          "protected override bool ProcessCmdKey(ref Message msg, Keys keyData)" in nat_notes
          and "keyData == (Keys.Control | Keys.S) && SaveNotesFromShortcut()" in nat_notes
          and "internal bool SaveNotesFromShortcut()" in nat_notes
          and 'openDirBtn = Btn("打开目录", null);' in nat_notes
          and 'Btn("打开笔记目录"' not in nat_notes
          and 'owner.backend.Post("api/notes/open-dir"' in nat_notes
          and all(k in nat_notes for k in ("api/notes/mkdir", "api/notes/create", "api/notes/save", "api/notes/rename",
                                            "api/notes/delete", "api/notes/delete-dir", "api/notes/read",
                                            "api/notes/export-html", "RichTextBox", "ContextMenuStrip", "SaveFileDialog",
                                            "UndoEdit", "RedoEdit", "NotesRich.SerializeRtf", "NotesRich.BuildEditorRtf",
                                            "ToggleBold", "ToggleCodeBlock", "ApplyTextColor", "ApplyBackgroundColor",
                                            '"加粗"', '"代码块"', '"文字颜色"', '"背景色"'))
          and '"● 未保存"' in nat_notes and '"已保存"' in nat_notes
          and all(k in nat_rich for k in ("itexe-notes-rich:v1", "BlocksFromContent", "BlocksToHtml", "SerializeRtf",
                                          "BuildEditorRtf", "Consolas", "background-color:", "<pre><code>", "<img src=",
                                          "\\\\dibitmap0", "\\\\wmetafile", "data:image/png;base64,")))
    nat_lits = quoted_strings(nat_notes)
    check("原生内嵌笔记不再使用 SurfaceDialog(\"笔记\") 独立弹窗，界面字符串无提示说明文字，符合 C#5 语法约束",
          'SurfaceDialog("笔记"' not in nat_notes and "WaitDialog(\"笔记\")" not in nat_notes
          and not any(any(w in lit for w in ("支持 Ctrl", "本地保存", "从左侧选择", "点击", "双击", "提示", "说明"))
                      for lit in nat_lits)
          and not any(tok in nat_notes for tok in ('$"', "?.", "nameof(", "out var", "out _"))
          and not any(tok in nat_rich for tok in ('$"', "?.", "nameof(", "out var", "out _"))
          and "private void OpenNotes()" in nat_notes and 'SwitchTabMode("notes");' in nat_notes)
    check("原生 SSH 清屏：清屏按钮 tooltip 说明类似 clear 并在顶部保留提示符；仍 POST /api/ssh/clear 应用 reset 快照",
          'tips.SetToolTip(clearBtn, "清屏（类似执行 clear 命令：清空屏幕与回滚历史并在顶部保留提示符），不结束会话");' in nat_ssh
          and "类似执行 clear 的清屏" in nat_ssh and "api/ssh/clear" in nat_ssh
          and "ClearViewAsync" in nat_ssh and "view.ResetView();" in nat_ssh)
    check("原生回归 dialogs：VerifyNotesDialog 验证 v3.0.40 内嵌笔记面板（无默认根/新建按钮/格式下拉、加粗/颜色/背景色/代码块/图片、Ctrl+S、删除）",
          all(k in reg_dialogs for k in ("private async Task VerifyNotesDialog", "notesPanel != null && notesPanel.Visible",
                                         "笔记未在主界面内嵌显示", "笔记仍以独立弹窗打开", "OfType<NotesTree>()",
                                         "笔记编辑区", "笔记保存状态", "当前笔记标题", "var notesTop",
                                         "笔记目录树空白右键菜单", "在此新建笔记", "SaveNotesFromShortcut()",
                                         "笔记视图 Ctrl+S 快捷保存未触发", "PASS 笔记内嵌视图",
                                         "切回对话后笔记面板未隐藏", "打开目录", "我的笔记", "NotesRich",
                                         "data:image/png;base64", "加粗", "代码块", "文字颜色", "背景色"))
          and 'WaitDialog("笔记")' not in reg_dialogs and "PASS 笔记弹窗" not in reg_dialogs)
    check("原生回归 dialogs：SSH 设置「打开日志目录」断言保留，未因笔记改造被移除",
          'FindDialogButton(dlg, "打开日志目录")' in reg_dialogs
          and "PASS SSH 终端设置弹窗" in reg_dialogs and "VerifySshDialog(" in reg_dialogs)

    # ---- 三端一致性与禁用项
    check("三端笔记操作一致（v3.0.40）：右键新建/删除/重命名/导出；标题下仅 保存/导出/打开目录 + 加粗/代码块/文字颜色/背景色，无旧按钮",
          all(k in web_app for k in ("'在此新建笔记'", "'新建目录'", "'删除目录'", "'删除笔记'", "'重命名'", "'导出'"))
          and all(k in tk_notes for k in ('"在此新建笔记"', '"新建目录"', '"删除目录"', '"删除笔记"', '"重命名"', '"导出"'))
          and all(k in nat_notes for k in ('"在此新建笔记"', '"新建目录"', '"删除目录"', '"删除笔记"', '"重命名"', '"导出"'))
          and all(k in panel_html for k in ("保存", "导出", "打开笔记目录", "加粗", "代码块", "文字颜色", "背景色", "字号"))
          and ">打开笔记目录</button>" in panel_html and ">打开目录</button>" not in panel_html
          and not any(k in panel_html for k in ("新建笔记", "新建目录", "复制", "剪切", "粘贴", "全选", "撤销", "重做"))
          and all(k in tk_notes for k in ('"保存"', '"导出"', '"打开目录"', '"加粗"', '"代码块"', '"文字颜色"', '"背景色"', '"字号"'))
          and all(k in nat_notes for k in ('"保存"', '"导出"', '"打开目录"', '"加粗"', '"代码块"', '"文字颜色"', '"背景色"', '"字号"')))
    bad_files = []
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    for rel in ("web/index.html", "web/app.js", "web/styles.css", "app/notes.py", "app/ssh_terminal.py",
                "app/desktop/notes_window.py", "app/desktop/agent.py", "app/desktop/controller.py",
                "app/desktop/ssh_terminal.py", "server.py", "windows_native/NotesDialog.cs",
                "windows_native/NotesRich.cs", "windows_native/Program.cs", "windows_native/SshTerminal.cs",
                "windows_native/RegressionDialogs.cs"):
        text = (ROOT / rel).read_text(encoding="utf-8-sig")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad_files.append(rel)
    check("v3.0.40 三端改动文件无禁用词「\u540c\u4e8b」，无缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）", not bad_files, str(bad_files))

    print(f"\nv3.0.39 测试全部通过：{passed} 项检查")
    print(f"TOTAL {passed}")
    shutil.rmtree(DATA_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
