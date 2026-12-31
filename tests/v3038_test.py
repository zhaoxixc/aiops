"""v3.0.38 回归测试：笔记（新建目录/笔记/编辑/导出/文本操作）、SSH 清屏彻底化与打开日志目录、客户端日志区域优化。

覆盖：
- app.notes 目录/笔记 CRUD、格式白名单、路径穿越/非法名称/大小限制、UTF-8/BOM 与换行规范化；
- /api/notes/*、/api/ssh/clear、/api/ssh/open-log-dir HTTP 接口；
- TerminalScreen CSI 3J / clear_all 与 SshSession.clear_screen / 输出内 3J 强制重置；
- 三端（Web / Tk / 原生）笔记、清屏、打开日志目录与客户端日志高度的静态/结构检查。

用法: python tests/v3038_test.py
"""
from __future__ import annotations

import json
import os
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

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_v3038_"))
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


def main():
    print("== 1. 笔记模块：目录/笔记 CRUD、格式、校验与安全边界 ==")
    info = notes.list_notes()
    formats = {f["ext"] for f in info["formats"]}
    check("笔记根目录位于数据目录 notes；默认格式 .md，并支持常见文本格式",
          Path(info["root"]) == DATA_DIR / "notes" and Path(info["root"]).is_dir()
          and {".md", ".txt", ".log", ".json", ".csv", ".ini", ".yaml", ".xml", ".py", ".js", ".ps1", ".bat"} <= formats
          and notes.formats()[0]["ext"] == ".md", str(info.get("formats"))[:160])

    notes.create_folder("", "工作")
    notes.create_folder("工作", "排查")
    nested = notes.list_notes()
    check("新建目录（支持多级）并列入目录列表",
          nested["folders"] == ["工作", "工作/排查"] and nested["notes"] == [], str(nested)[:200])

    n_md = notes.create_note("", "默认笔记")
    check("新建笔记不写扩展名时默认 .md，空内容可读",
          n_md["path"] == "默认笔记.md" and n_md["ext"] == ".md" and n_md["content"] == "")
    n_txt = notes.create_note("工作/排查", "步骤", ".txt", "第一行\r\n第二行\r\n")
    check("新建笔记按所选常见文本格式补全扩展名，存入对应目录并统一为 LF 换行",
          n_txt["path"] == "工作/排查/步骤.txt" and n_txt["ext"] == ".txt"
          and n_txt["content"] == "第一行\n第二行\n" and (DATA_DIR / "notes" / "工作" / "排查" / "步骤.txt").is_file())
    n_named = notes.create_note("", "配置.json", ".md", "{\r\n  \"a\": 1\r\n}\r\n")
    check("新建笔记名称中已写合法扩展名时优先保留该格式（不被下拉格式覆盖）",
          n_named["path"] == "配置.json" and n_named["ext"] == ".json"
          and (DATA_DIR / "notes" / "配置.json").read_text(encoding="utf-8") == "{\n  \"a\": 1\n}\n")
    n_env = notes.create_note("", ".env", ".md", "KEY=值\n")
    check("支持 .env 常见配置文件格式", n_env["path"] == ".env" and n_env["ext"] == ".env")

    listed = notes.list_notes()
    paths = [x["path"] for x in listed["notes"]]
    check("列表返回目录与笔记元信息（路径/目录/扩展名/大小/修改时间）",
          set(paths) >= {"默认笔记.md", "工作/排查/步骤.txt", "配置.json", ".env"}
          and all({"path", "name", "dir", "ext", "size", "modified"} <= set(x.keys()) for x in listed["notes"]), str(paths))

    saved = notes.save_note("工作/排查/步骤.txt", "修改后\r\n内容")
    rd = notes.read_note("工作/排查/步骤.txt")
    check("保存与读取笔记往返一致（UTF-8 文本，CRLF 规范为 LF）",
          rd["content"] == "修改后\n内容" and saved["size"] == len("修改后\n内容".encode("utf-8")))
    leftover = list((DATA_DIR / "notes").rglob("*.tmp"))
    check("保存采用原子写入，不残留临时文件", not leftover, str(leftover))

    renamed = notes.rename_note("工作/排查/步骤.txt", "流程记录")
    check("重命名笔记不写扩展名时保留原格式；写其他合法扩展名时允许更改格式",
          renamed["path"] == "工作/排查/流程记录.txt" and renamed["ext"] == ".txt"
          and not (DATA_DIR / "notes" / "工作" / "排查" / "步骤.txt").exists())
    renamed2 = notes.rename_note("工作/排查/流程记录.txt", "流程记录.md")
    check("重命名可切换为 Markdown 格式", renamed2["path"] == "工作/排查/流程记录.md" and renamed2["ext"] == ".md")

    exported = notes.export_note("配置.json")
    check("导出内容读取与保存一致，并按格式返回 Content-Type",
          exported["content"] == "{\n  \"a\": 1\n}\n" and exported["content_type"].startswith("application/json")
          and notes.export_note("工作/排查/流程记录.md")["content_type"].startswith("text/markdown"))

    # 非法与越界场景
    bad_cases = [
        ("路径穿越读取", lambda: notes.read_note("../secret.md"), "路径穿越"),
        ("绝对路径读取", lambda: notes.read_note(str(Path(tempfile.gettempdir()) / "x.md")), "绝对路径"),
        ("不支持格式", lambda: notes.create_note("", "恶意", ".exe"), "非白名单扩展名"),
        ("名称非法字符", lambda: notes.create_note("", "a:b", ".md"), "非法字符"),
        ("Windows 保留名", lambda: notes.create_note("", "CON", ".txt"), "保留设备名"),
        ("同名笔记", lambda: notes.create_note("", "配置.json", ".json"), "重名"),
        ("同名目录", lambda: notes.create_folder("", "工作"), "重名目录"),
        ("删除非空目录", lambda: notes.delete_folder("工作"), "非空目录"),
        ("删除根目录", lambda: notes.delete_folder(""), "根目录保护"),
        ("目录穿越", lambda: notes.create_folder("../outside", "x"), "目录路径校验"),
    ]
    for label, fn, _why in bad_cases:
        ok = False
        try:
            fn()
        except ValueError:
            ok = True
        except FileNotFoundError:
            ok = True
        check(f"拒绝非法操作：{label}", ok)

    big_ok = False
    try:
        notes.save_note("默认笔记.md", "x" * (notes.MAX_NOTE_BYTES + 1))
    except ValueError:
        big_ok = True
    check("单篇笔记超过上限（v3.0.40 起 20 MB）时拒绝写入", big_ok and notes.MAX_NOTE_BYTES == 20 * 1024 * 1024)

    bom_path = DATA_DIR / "notes" / "带BOM.txt"
    bom_path.write_bytes(b"\xef\xbb\xbf" + "BOM 中文\r\n第二行\r\n".encode("utf-8"))
    bom_read = notes.read_note("带BOM.txt")
    check("读取外部 UTF-8 BOM 文本时去掉 BOM 并规范换行", bom_read["content"] == "BOM 中文\n第二行\n", repr(bom_read["content"]))
    bom_path.unlink()

    check("删除笔记与空目录成功，非空目录需先清空",
          notes.delete_note("工作/排查/流程记录.md")["deleted"] == "工作/排查/流程记录.md"
          and notes.delete_folder("工作/排查")["deleted"] == "工作/排查"
          and notes.delete_folder("工作")["deleted"] == "工作"
          and not (DATA_DIR / "notes" / "工作").exists())

    print("== 2. HTTP 接口：/api/notes/* ==")
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    http_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    http_thread.start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    req = make_http(base)
    try:
        status, r = req("GET", "/api/notes")
        check("GET /api/notes 返回目录/笔记/格式列表",
              status == 200 and r.get("ok") and isinstance(r.get("folders"), list) and isinstance(r.get("notes"), list)
              and any(f.get("ext") == ".md" for f in r.get("formats", [])))
        status, r = req("POST", "/api/notes/mkdir", {"dir": "", "name": "HTTP目录"})
        check("POST /api/notes/mkdir 新建目录并返回最新树",
              status == 200 and r.get("ok") and r.get("dir") == "HTTP目录"
              and "HTTP目录" in (r.get("tree") or {}).get("folders", []))
        status, r = req("POST", "/api/notes/create", {"dir": "HTTP目录", "name": "接口笔记", "ext": ".md", "content": ""})
        note_path = "HTTP目录/接口笔记.md"
        check("POST /api/notes/create 新建 Markdown 笔记并返回内容与树",
              status == 200 and r.get("ok") and r.get("path") == note_path and r.get("content") == ""
              and any(n.get("path") == note_path for n in (r.get("tree") or {}).get("notes", [])))
        qpath = urllib.parse.quote(note_path)
        status, r = req("GET", f"/api/notes/read?path={qpath}")
        check("GET /api/notes/read 读取笔记", status == 200 and r.get("ok") and r.get("path") == note_path and r.get("content") == "")
        status, r = req("POST", "/api/notes/save", {"path": note_path, "content": "# 标题\r\n内容"})
        check("POST /api/notes/save 保存笔记并规范化换行",
              status == 200 and r.get("ok") and (DATA_DIR / "notes" / "HTTP目录" / "接口笔记.md").read_text(encoding="utf-8") == "# 标题\n内容")
        status, raw, headers = req("GET", f"/api/notes/export?path={qpath}", raw=True)
        cd = headers.get("Content-Disposition") or headers.get("content-disposition") or ""
        check("GET /api/notes/export 以附件形式导出原文（含 UTF-8 文件名与 Markdown Content-Type）",
              status == 200 and raw == "# 标题\n内容" and "attachment" in cd
              and "filename*=UTF-8''" in cd and urllib.parse.quote("接口笔记.md") in cd
              and "text/markdown" in (headers.get("Content-Type") or headers.get("content-type") or ""), cd)
        status, r = req("POST", "/api/notes/rename", {"path": note_path, "new_name": "接口改名.txt"})
        renamed_path = "HTTP目录/接口改名.txt"
        check("POST /api/notes/rename 重命名并返回树",
              status == 200 and r.get("ok") and r.get("path") == renamed_path
              and any(n.get("path") == renamed_path for n in (r.get("tree") or {}).get("notes", [])))
        status, r = req("GET", "/api/notes/read?path=" + urllib.parse.quote("../secret.md"))
        check("GET /api/notes/read 路径穿越返回 400", status == 400 and r.get("ok") is False and r.get("error"))
        status, r = req("POST", "/api/notes/create", {"dir": "", "name": "bad", "ext": ".exe"})
        check("POST /api/notes/create 非白名单格式返回 400", status == 400 and r.get("ok") is False)
        status, r = req("GET", "/api/notes/read?path=" + urllib.parse.quote("不存在.md"))
        check("GET /api/notes/read 不存在返回 404", status == 404 and r.get("ok") is False)
        status, r = req("POST", "/api/notes/delete-dir", {"dir": "HTTP目录"})
        check("POST /api/notes/delete-dir 非空目录返回 400", status == 400 and r.get("ok") is False)
        status, r = req("POST", "/api/notes/delete", {"path": renamed_path})
        check("POST /api/notes/delete 删除笔记", status == 200 and r.get("ok") and r.get("deleted") == renamed_path)
        status, r = req("POST", "/api/notes/delete-dir", {"dir": "HTTP目录"})
        check("POST /api/notes/delete-dir 删除空目录", status == 200 and r.get("ok") and r.get("deleted") == "HTTP目录")

        print("== 3. SSH 清屏彻底化：VT 3J / clear_all / clear_screen / HTTP /api/ssh/clear ==")
        scr = st.TerminalScreen(40, 5)
        for i in range(1, 10):
            scr.feed("历史行%d\r\n" % i)
        check("VT 屏幕滚动产生回滚历史", len(scr.history) > 0 and "历史行1" in "\n".join(scr.plain_lines()))
        epoch0 = scr.hist_epoch
        scr.feed("\x1b[3J\x1b[H\x1b[2J")
        snap3j = scr.snapshot(include_history=True)
        check("CSI 3J 生效：回滚历史为空、可见行全空、光标归零、hist_epoch 递增（shell clear 彻底）",
              len(scr.history) == 0 and all(not ln["runs"] for ln in snap3j["lines"])
              and snap3j["cursor"] == [0, 0] and scr.hist_epoch > epoch0 and scr.plain_text() == "",
              f"hist={len(scr.history)} cursor={snap3j['cursor']} epoch={scr.hist_epoch}")
        for i in range(1, 8):
            scr.feed("再填充%d\r\n" % i)
        scr.clear_scrollback()
        check("clear_scrollback 仅清历史、保留当前可见画面",
              len(scr.history) == 0 and any("再填充" in ln for ln in scr.plain_text().splitlines()))
        scr.clear_all()
        snap_clear = scr.snapshot(include_history=True)
        check("TerminalScreen.clear_all 同时清空可见屏幕、回滚历史、选区状态与光标位置",
              scr.plain_text() == "" and snap_clear["history"] == [] and snap_clear["cursor"] == [0, 0]
              and all(not ln["runs"] for ln in snap_clear["lines"]) and not scr.alt)

        sess = st.SshSession(host="127.0.0.1", argv=[sys.executable, "-c", "pass"], cols=40, rows=5)
        for i in range(1, 12):
            sess._on_output("会话输出%d\r\n" % i)
        old_cursor = max(1, sess.rev - 1)
        had_scroll = bool(sess.scroll_log)
        cleared = sess.clear_screen()
        check("SshSession.clear_screen 清空屏幕/历史/滚动日志并返回 reset 完整快照",
              had_scroll and cleared.get("ok") and cleared.get("reset") is True and cleared.get("changed") is True
              and cleared.get("cursor") == sess.rev and cleared.get("screen", {}).get("history") == []
              and all(not ln.get("runs") for ln in cleared.get("screen", {}).get("lines", []))
              and sess.plain_text() == "" and not sess.scroll_log and sess.scroll_floor_rev == sess.rev,
              str(cleared)[:200])
        old_read = sess.read(cursor=old_cursor, wait=0)
        check("旧游标读取在清屏后收到 reset=True 的空历史快照（强制三端重置画面）",
              old_read.get("reset") is True and old_read.get("cursor") == sess.rev
              and old_read.get("screen", {}).get("history") == [])
        sess._on_output("leak-line\r\n\x1b[3J\x1b[H\x1b[2Jafter-3j\r\n")
        s3 = sess.read(cursor=max(1, sess.rev - 1), wait=0)
        check("输出流中的 CSI 3J 触发会话层清理滚动日志并让旧游标触发完整重置",
              sess.scroll_floor_rev == sess.rev and s3.get("reset") is True
              and s3.get("screen", {}).get("history") == [] and "leak-line" not in sess.plain_text(),
              f"plain={sess.plain_text()!r} reset={s3.get('reset')}")
        check("clear_session 不存在的会话返回 closed 错误", st.clear_session("ssh-missing").get("closed") is True)

        # 真实假 SSH 会话 + HTTP /api/ssh/clear
        argv = [sys.executable, "-u", str(FAKE), "-p", "2222", "-l", "demo", "127.0.0.1"]
        status, opened = req("POST", "/api/ssh/open", {"host": "127.0.0.1", "port": 2222, "user": "demo",
                                                       "auth": "password", "cols": 86, "rows": 20,
                                                       "name": "清屏测试", "_argv": argv})
        sid = str((opened.get("session") or {}).get("id") or "")
        check("POST /api/ssh/open 打开假 SSH 会话", status == 200 and opened.get("ok") and bool(sid), str(opened)[:200])
        sess2 = st.get_session(sid) if sid else None
        try:
            ready_text = wait_plain(sess2, "Connected to demo@127.0.0.1", timeout=15) if sess2 else ""
            for cmd in ("alpha", "beta", "gamma"):
                req("POST", "/api/ssh/input", {"id": sid, "data": cmd + "\r"})
            wait_plain(sess2, "GOT:gamma", timeout=15) if sess2 else None
            _prompt_end = time.time() + 8
            while sess2 and time.time() < _prompt_end and not sess2.plain_text().rstrip().endswith("fake$"):
                time.sleep(0.08)
            status, clr = req("POST", "/api/ssh/clear", {"id": sid})
            _clr_lines = clr.get("screen", {}).get("lines", []) or []
            _top = "".join(str(r[1]) for r in ((_clr_lines[0].get("runs") if _clr_lines else []) or [])).rstrip()
            # v3.0.39 起清屏类似 clear：首行保留提示符，其余行/回滚历史清空
            check("POST /api/ssh/clear 清空会话屏幕/历史并返回 reset 快照，首行保留提示符且会话仍在运行",
                  status == 200 and clr.get("ok") and clr.get("reset") is True and clr.get("alive") is True
                  and clr.get("status") == "running" and clr.get("screen", {}).get("history") == []
                  and _top == "fake$"
                  and all(not ln.get("runs") for ln in _clr_lines[1:])
                  and "GOT:gamma" not in (sess2.plain_text() if sess2 else "GOT:gamma"),
                  f"status={status} top={_top!r} clr={str(clr)[:160]} plain={(sess2.plain_text() if sess2 else '')[-120:]!r}")
            req("POST", "/api/ssh/input", {"id": sid, "data": "after-clear\r"})
            after_text = wait_plain(sess2, "GOT:after-clear", timeout=15) if sess2 else ""
            check("清屏后同一 SSH 会话仍可继续输入并输出", "GOT:after-clear" in after_text)
            status, bad = req("POST", "/api/ssh/clear", {})
            check("POST /api/ssh/clear 缺少会话标识返回 400", status == 400 and bad.get("ok") is False)
            status, gone = req("POST", "/api/ssh/clear", {"id": "ssh-not-exist"})
            check("POST /api/ssh/clear 不存在的会话返回 404", status == 404 and gone.get("closed") is True)
        finally:
            if sid:
                req("POST", "/api/ssh/close", {"id": sid})

        print("== 4. SSH 打开日志目录：后端辅助函数 + /api/ssh/open-log-dir ==")
        opened_paths = []
        log_dir_custom = DATA_DIR / "custom_ssh_logs" / "nested"
        with patch.object(st.os, "startfile", side_effect=lambda p: opened_paths.append(str(p)), create=True):
            info_dir = st.open_log_directory(str(log_dir_custom))
        check("open_log_directory 创建不存在的日志目录并调用系统文件管理器打开",
              info_dir.get("ok") is True and Path(info_dir.get("path") or "") == log_dir_custom
              and log_dir_custom.is_dir() and opened_paths == [str(log_dir_custom)], f"{info_dir} {opened_paths}")
        saved_dir = DATA_DIR / "saved_ssh_logs"
        old_settings = st.get_settings()
        st.save_settings({"font_size": 13, "default_save_log": False, "default_log_dir": str(saved_dir),
                          "trust_new": True, "ai_exec_enabled": True, "ai_max_rounds": 12})
        opened_paths.clear()
        try:
            with patch.object(st.os, "startfile", side_effect=lambda p: opened_paths.append(str(p)), create=True):
                status, r = req("POST", "/api/ssh/open-log-dir", {})
            check("POST /api/ssh/open-log-dir 留空时使用已保存的默认日志目录，自动创建并打开",
                  status == 200 and r.get("ok") and Path(r.get("path") or "") == saved_dir
                  and saved_dir.is_dir() and opened_paths == [str(saved_dir)], f"{r} {opened_paths}")
            req_dir = DATA_DIR / "req_ssh_logs"
            opened_paths.clear()
            with patch.object(st.os, "startfile", side_effect=lambda p: opened_paths.append(str(p)), create=True):
                status, r = req("POST", "/api/ssh/open-log-dir", {"log_dir": str(req_dir)})
            check("POST /api/ssh/open-log-dir 传入当前输入目录时优先使用该目录",
                  status == 200 and r.get("ok") and Path(r.get("path") or "") == req_dir
                  and req_dir.is_dir() and opened_paths == [str(req_dir)], f"{r} {opened_paths}")
            file_as_dir = DATA_DIR / "not-a-dir.txt"
            file_as_dir.write_text("x", encoding="utf-8")
            status, r = req("POST", "/api/ssh/open-log-dir", {"log_dir": str(file_as_dir)})
            check("POST /api/ssh/open-log-dir 目标为文件时返回 400 中文错误",
                  status == 400 and r.get("ok") is False and "打开日志目录失败" in str(r.get("error")), str(r))
        finally:
            st.save_settings({"font_size": old_settings.get("font_size", 13),
                              "default_save_log": old_settings.get("default_save_log", False),
                              "default_log_dir": old_settings.get("default_log_dir", ""),
                              "trust_new": old_settings.get("trust_new", True),
                              "ai_exec_enabled": old_settings.get("ai_exec_enabled", True),
                              "ai_max_rounds": old_settings.get("ai_max_rounds", 12)})
    finally:
        try:
            httpd.shutdown()
            httpd.server_close()
        except Exception:  # noqa: BLE001
            pass
        st.close_all_sessions()

    print("== 5. 三端静态/结构检查：笔记按钮与弹窗、清屏、打开日志目录、客户端日志高度 ==")
    web_index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    tk_ctrl = (ROOT / "app" / "desktop" / "controller.py").read_text(encoding="utf-8-sig")
    tk_notes = (ROOT / "app" / "desktop" / "notes_window.py").read_text(encoding="utf-8-sig")
    tk_ssh = (ROOT / "app" / "desktop" / "ssh_terminal.py").read_text(encoding="utf-8-sig")
    tk_agent = (ROOT / "app" / "desktop" / "agent.py").read_text(encoding="utf-8-sig")
    nat_program = (ROOT / "windows_native" / "Program.cs").read_text(encoding="utf-8-sig")
    nat_notes = (ROOT / "windows_native" / "NotesDialog.cs").read_text(encoding="utf-8-sig")
    nat_ssh = (ROOT / "windows_native" / "SshTerminal.cs").read_text(encoding="utf-8-sig")

    idx_report = web_index.find('id="btnReport"')
    idx_notes = web_index.find('id="btnNotes"')
    idx_fixes = web_index.find('id="btnFixes"')
    check("Web 主界面：「笔记」按钮保留在顶栏（导出报告已移至「AI诊断」右侧），点击在主界面内嵌打开 #panelNotes（旧 #notesModal 弹窗已移除）",
          idx_report >= 0 and idx_notes > idx_report and idx_notes < idx_fixes
          and 'id="panelNotes"' in web_index and 'id="notesModal"' not in web_index
          and 'id="btnCloseNotes"' not in web_index
          and "$('#btnNotes').addEventListener('click', openNotesView)" in web_app
          and "switchTab('notes')" in web_app and "function openNotesView" in web_app)
    check("Web 内嵌笔记（v3.0.44 兼容）：无默认根/新建按钮/格式下拉；标题下同一行 保存/加粗/代码块/颜色/背景色/字号/管理 + 管理菜单收纳导出与打开笔记目录 + 右键菜单",
          all(k in web_index for k in ('id="notesTree"', 'id="notesEditor"', 'id="btnNotesSave"', 'id="btnNotesExport"',
                                       'id="btnNotesOpenDir"', 'id="notesMenu"', 'id="notesTools"', 'id="btnNotesBold"',
                                       'id="btnNotesCode"', 'id="notesColor"', 'id="notesBg"', 'id="btnNotesSize"',
                                       'id="notesSizeMenu"', 'id="btnNotesManage"', 'id="notesManageMenu"',
                                       'contenteditable="true"', '>打开笔记目录<'))
          and not any(k in web_index for k in ('id="btnNotesNewFolder"', 'id="btnNotesNewFile"', 'id="notesExt"',
                                               'id="btnNotesCopy"', 'id="btnNotesCut"', 'id="btnNotesPaste"',
                                               'id="btnNotesSelectAll"'))
          and all(k in web_app for k in ("function notesNewFolder", "function notesNewFile", "function notesExport",
                                         "function notesRenderTree", "function notesTreeMenuAt", "function notesOpenDir",
                                         "function notesBold", "function notesCodeBlock", "function notesApplyColor",
                                         "function notesApplyBg", "function notesSerializeEditor", "function notesHandlePaste",
                                         "function notesApplyFontSize", "function notesInPre",
                                         "在此新建笔记", "/api/notes/mkdir", "/api/notes/create", "/api/notes/save",
                                         "/api/notes/rename", "/api/notes/delete", "/api/notes/delete-dir",
                                         "/api/notes/export-html", "/api/notes/open-dir"))
          and "'我的笔记'" not in web_app and "addDir('', '我的笔记', 0)" not in web_app
          and all(k in web_css for k in (".notes-panel", ".notes-workspace", ".notes-side", ".notes-tree",
                                          ".notes-editor", ".notes-fmt-btn", ".notes-size-wrap", ".notes-tree-note.active")))
    check("Web SSH 清屏：调用 /api/ssh/clear 应用 reset 快照（首行保留提示符；local 回退同时清空屏幕与历史），并丢弃旧游标轮询",
          "async function sshClearView()" in web_app and "/api/ssh/clear" in web_app
          and "ssh.screen = sshBlankScreen()" in web_app and "nextCursor < Number(ssh.cursor || 0)" in web_app
          and "sshClearViewLocal" in web_app and "在首行保留当前提示符" in web_app and "保留提示符" in web_index)
    check("Web SSH 设置：日志目录行新增「打开日志目录」按钮并调用 /api/ssh/open-log-dir",
          'id="btnSshOpenLogDir"' in web_index and "打开日志目录" in web_index
          and "openSshLogDir" in web_app and "/api/ssh/open-log-dir" in web_app
          and "$('#btnSshOpenLogDir').addEventListener('click', openSshLogDir)" in web_app
          and ".ssh-dir-row" in web_css)

    check("Tk 主界面：「笔记」按钮位于左侧栏（v3.0.41 导出报告已移至顶部 AI诊断 右侧；v3.0.44 右侧并排「常用工具」），点击在主界面内嵌打开 NotesWindow（parent=panel_notes）",
          '("📝 笔记", self.open_notes, "🧰 常用工具", self.open_tools),' in tk_ctrl
          and 'self.top_report_btn = PillButton(tabs_box, "导出报告"' in tk_ctrl
          and "def open_notes(self)" in tk_ctrl and "self.switch_tab(\"notes\")" in tk_ctrl
          and "def _ensure_notes_embedded" in tk_ctrl
          and "win = NotesWindow(self, parent=self.panel_notes)" in tk_ctrl
          and "NotesWindow(self)" not in tk_ctrl)
    check("Tk 内嵌笔记（v3.0.40）：无默认根/新建按钮/格式下拉；右键新建、富文本格式化、粘贴图片与导出",
          all(k in tk_notes for k in ("def new_folder", "def new_note", "def save", "def export_note",
                                      "def rename_note", "def delete_note", "def delete_folder",
                                      "def copy_selection", "def cut_selection",
                                      "def paste_clipboard", "def select_all", "def undo_edit", "def redo_edit",
                                      "def toggle_bold", "def toggle_code_block", "def apply_text_color",
                                      "def apply_bg_color", "def insert_image_data_url", "def _serialize_rich",
                                      "def _load_rich", "RICH_PREFIX", "editor_menu", "NotesTree.Treeview",
                                      "popup_rounded_menu", "def _on_tree_menu", "def _on_ctrl_s",
                                      "def open_notes_directory", "notes.open_directory()", "打开目录",
                                      "加粗", "代码块", "文字颜色", "背景色"))
          and '"我的笔记"' not in tk_notes and 'add_folder("", "", "我的笔记")' not in tk_notes
          and "ext_combo" not in tk_notes
          and "tk.Text(" in tk_notes and "filedialog.asksaveasfilename" in tk_notes)
    check("Tk SSH 清屏：直接调用 sess.clear_screen() 并同步重置本地屏幕/历史（服务端保留顶部提示符）",
          "def _clear_view(self):" in tk_ssh and "sess.clear_screen()" in tk_ssh
          and "self._history = []" in tk_ssh and "self._screen = self._blank_screen_state()" in tk_ssh
          and "保留顶部提示符" in tk_ssh)
    check("Tk SSH 设置：日志目录行新增「打开日志目录」按钮并调用 ssh.open_log_directory",
          "打开日志目录" in tk_ssh and "def _open_log_dir(self)" in tk_ssh
          and "ssh.open_log_directory(raw)" in tk_ssh and "self.open_log_dir_btn" in tk_ssh)

    check("原生主界面：「笔记」按钮位于顶部工具栏（v3.0.41 导出报告已移至 AI诊断 右侧），点击在主界面内嵌打开笔记视图",
          'notesTabButton = (RoundedButton)Btn("笔记", (s, e) => OpenNotes());' in nat_program
          and 'Bar(chatTab, reportTabButton, Btn("新会话"' in nat_program
          and 'bool notes = mode == "notes";' in nat_program and "EnsureNotesPanel();" in nat_program
          and ("private void OpenNotes()" in nat_program or "private void OpenNotes()" in nat_notes)
          and 'SwitchTabMode("notes");' in nat_notes)
    check("原生内嵌笔记（v3.0.40）：无默认根/新建按钮/格式下拉；标题下 保存/导出/打开目录 + 富文本格式工具与图片支持",
          all(k in nat_notes for k in ("sealed class NotesPanel", "internal sealed class NotesTree",
                                       "新建目录", "新建笔记", "删除目录", "删除笔记",
                                       "重命名", "保存", "导出", "打开目录", "加粗", "代码块", "文字颜色", "背景色",
                                       "笔记编辑区", "api/notes/save", "api/notes/export-html",
                                       "api/notes/mkdir", "api/notes/create", "api/notes/rename", "api/notes/delete",
                                       "api/notes/delete-dir", "api/notes/open-dir", "RichTextBox", "ContextMenuStrip",
                                       "SaveFileDialog", "RoundedMenuForm", "NotesRich.SerializeRtf",
                                       "NotesRich.BuildEditorRtf", "ToggleBold", "ToggleCodeBlock"))
          and '"我的笔记"' not in nat_notes and "新建笔记格式" not in nat_notes and "extCombo" not in nat_notes
          and 'SurfaceDialog("笔记"' not in nat_notes
          and not any(tok in nat_notes for tok in ('$"', '?.', 'nameof(', 'out var', 'out _')))
    check("原生 SSH 清屏：POST /api/ssh/clear 应用 reset 快照（服务端保留顶部提示符）+ 旧游标轮询丢弃 + 本地兜底 ResetView",
          "api/ssh/clear" in nat_ssh and "ClearViewAsync" in nat_ssh and "view.ResetView();" in nat_ssh
          and "nextCursor < cursor" in nat_ssh and "保留提示符" in nat_ssh)
    check("原生 SSH 设置：默认日志目录行新增「打开日志目录」按钮并调用 /api/ssh/open-log-dir",
          'Btn("打开日志目录"' in nat_ssh and "api/ssh/open-log-dir" in nat_ssh
          and "打开日志目录失败" in nat_ssh)
    check("客户端日志区域优化（v3.0.39）：Tk Text 固定 6 行、不换行、右侧滚动条与收起/展开，日志追加不再自动撑高窗口",
          "tk.Text(log_in, height=6" in tk_agent and 'wrap="none"' in tk_agent
          and "self.log_scroll = tk.Scrollbar(log_in" in tk_agent
          and "def toggle_logs(self):" in tk_agent and "收起日志" in tk_agent and "展开日志" in tk_agent
          and "round(780 * self._layout_scale)" in tk_agent
          and "def _fit_window_height(self, allow_shrink: bool = False)" in tk_agent
          and "def _schedule_fit_window" not in tk_agent and "def _run_fit_window" not in tk_agent)

    reg_dialogs = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8-sig")
    check("原生回归 dialogs 已覆盖内嵌笔记全流程（v3.0.40 富文本/图片）与 SSH 设置「打开日志目录」按钮",
          "VerifyNotesDialog(" in reg_dialogs and "OfType<NotesTree>()" in reg_dialogs
          and "SaveNotesFromShortcut()" in reg_dialogs and "PASS 笔记内嵌视图" in reg_dialogs
          and all(k in reg_dialogs for k in ("笔记编辑区", "在此新建笔记", "我的笔记", "打开目录", "加粗", "代码块",
                                               "文字颜色", "背景色", "NotesRich", "data:image/png;base64",
                                               "重命名", "删除笔记", "删除目录",
                                               'FindDialogButton(dlg, "打开日志目录")'))
          and 'WaitDialog("笔记")' not in reg_dialogs)

    print(f"\nv3.0.38 测试全部通过：{passed} 项检查")
    print(f"TOTAL {passed}")
    shutil.rmtree(DATA_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
