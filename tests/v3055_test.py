"""v3.0.55 回归测试：SSH 终端多主机会话保持、去底部提示、AI 输出样式与当前会话导出文件名（原生 / Tk / Web 三端同步）。

覆盖：
- 版本号同步（native 3.0.55 / app 1.45，保留 v3.0.54 / v1.44 等历史文档）；
- 后端会话导出文件名：report.session_export_filename / _filename_part、util.local_ipv4、/api/status local_ip、
  /api/report/filename（本机 / 远程 / 非 session 原名）、/api/report?download=1&scope=session 的
  Content-Disposition 与 X-Export-Filename、scope=current/all 保持原名；
- HTTP：/api/ssh/ai/stream 互斥按 SSH 会话隔离（不同会话可并发、同一会话并发 409 ssh_ai_busy）；
- 三端静态锚点：Web / Tk / 原生按主机独立会话与 AI 输出、切换不关闭旧会话、删除 / 退出关闭对应会话、
  去除底部与左侧提示、AI 输出样式参考 AI 诊断（用户右对齐气泡 / 助手头部 / 去掉「AI 回答：」标签）、
  当前会话文件名、WebView2 宿主 api/report/filename 透传；
- Tk 行为探针：两台主机独立 SSH 会话，切主机后旧会话保持且画面缓存可恢复，AI 结果按主机隔离，
  后台主机 AI 完成后切回显示结果，关闭窗口关闭全部会话；
- C# 5 语法约束、禁用词 / 缺字风险字符、源码 UTF-8 无 BOM + LF 编码规范。

用法: python tests/v3055_test.py
"""
from __future__ import annotations

import json
import os
import queue
import re
import socket
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_v3055_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"
os.environ["ITEXE_SSH_EXE"] = str(ROOT / "tests" / "fake_ssh.py")
os.environ.pop("ITEXE_SSH_TEST_ALLOW_ARGV", None)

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


def make_http(base):
    def req(method, path, body=None, timeout=30, raw=False):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(base + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"} if data is not None else {})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as resp:
                content = resp.read().decode("utf-8", "replace")
                if raw:
                    return resp.status, content, dict(resp.headers)
                try:
                    return resp.status, json.loads(content)
                except Exception:  # noqa: BLE001
                    return resp.status, content
        except urllib.error.HTTPError as exc:
            content = exc.read().decode("utf-8", "replace")
            if raw:
                return exc.code, content, dict(exc.headers)
            try:
                return exc.code, json.loads(content)
            except Exception:  # noqa: BLE001
                return exc.code, content
    return req


def _tk_all_text(widget, tk_mod):
    parts = []

    def walk(w):
        try:
            if isinstance(w, tk_mod.Label):
                parts.append(str(w.cget("text")))
            elif isinstance(w, tk_mod.Text):
                parts.append(w.get("1.0", "end"))
        except Exception:  # noqa: BLE001
            pass
        try:
            for child in w.winfo_children():
                walk(child)
        except Exception:  # noqa: BLE001
            pass

    walk(widget)
    return "\n".join(parts)


def _tk_multi_host_probe(ssh, ssh_agent, tkssh, tk_mod):
    root = tk_mod.Tk()
    root.withdraw()

    class Ctrl:
        def __init__(self):
            self.root = root
            self.q = queue.Queue()
            self.config = {"llm": {"model": "mock-model"}}

        def _post(self, fn):
            self.q.put(fn)

        def _log_exc(self):
            traceback.print_exc()

    ctrl = Ctrl()

    def pump(pred=None, timeout=10.0):
        end = time.time() + timeout
        while time.time() < end:
            try:
                while True:
                    ctrl.q.get_nowait()()
            except queue.Empty:
                pass
            try:
                root.update()
            except Exception:  # noqa: BLE001
                pass
            if pred is None:
                time.sleep(0.04)
                continue
            try:
                if pred():
                    return True
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            time.sleep(0.04)
        return False

    def plain(win):
        try:
            # 窄终端下连接横幅可能折行，拼接后再匹配
            return "".join(win._plain_lines())
        except Exception:  # noqa: BLE001
            return ""

    def has_line(win, text):
        try:
            return any(str(ln).strip() == text for ln in win._plain_lines())
        except Exception:  # noqa: BLE001
            return False

    result = {}
    win = None
    orig_iter = ssh_agent.iter_task_events
    try:
        a = ssh.save_connection({"name": "主机A", "host": "127.0.0.1", "port": 22, "user": "demo",
                                 "auth": "password", "password": "pwA", "save_log": False})
        b = ssh.save_connection({"name": "主机B", "host": "127.0.0.2", "port": 22, "user": "demo",
                                 "auth": "password", "password": "pwB", "save_log": False})
        win = tkssh.SshTerminalWindow(ctrl, parent=root)
        win._load_choices()
        pump(timeout=0.25)
        ka, kb = "saved:" + a["id"], "saved:" + b["id"]
        node_a, node_b = win._host_nodes.get(ka), win._host_nodes.get(kb)
        result["nodes"] = bool(node_a and node_b and not win._host_states)
        win._connect_host_item(node_a)
        connected_a = pump(lambda: win._active_key == ka and win.session is not None and win.session.alive
                           and "Connected to demo@127.0.0.1" in plain(win), 20)
        sa = win.session
        win._queue_input("echo A-ONE\r")
        has_a_input = pump(lambda: has_line(win, "A-ONE"), 10)
        # 切到主机 B：A 的会话保持、B 新建独立会话
        win._connect_host_item(node_b)
        connected_b = pump(lambda: win._active_key == kb and win.session is not None and win.session.alive
                           and "Connected to demo@127.0.0.2" in plain(win), 20)
        sb = win.session
        win._queue_input("echo B-ONE\r")
        has_b_input = pump(lambda: has_line(win, "B-ONE"), 10)
        a_kept = bool(sa is not None and sb is not None and sa.alive and sb.alive and sa is not sb
                      and win._host_states[ka]["session"] is sa and win._host_states[kb]["session"] is sb)

        # 主机 B 的 AI 输出（右对齐气泡 + 助手头部）
        def fake_b(sid, text, cancel_check=None, request_id="", max_rounds=None):
            st = {"tool": "ssh_exec", "command": "echo AI-B", "ok": True, "output": "AI-B",
                  "error": "", "duration_ms": 12, "timed_out": False, "blocked": False}
            yield {"type": "reasoning", "text": "B思考"}
            yield {"type": "step_start", "index": 1, "tool": "ssh_exec", "command": "echo AI-B"}
            yield {"type": "step", "index": 1, "step": st}
            yield {"type": "delta", "text": "B回答内容"}
            yield {"type": "done", "result": {"ok": True, "answer": "B回答内容", "steps": [st], "rounds": 1,
                                              "cancelled": False, "error": "", "session_id": sid,
                                              "request_id": request_id, "reasoning": "B思考"}}

        ssh_agent.iter_task_events = fake_b
        win.ai_var.set("任务B")
        win._ai_run()
        b_ai_done = pump(lambda: win._ai_has_result and not win._ai_running, 15)
        b_body = _tk_all_text(win.ai_log_body, tk_mod)
        b_ai_ok = b_ai_done and "B回答内容" in b_body and "Windows AI助手" in b_body and "AI 回答：" not in b_body
        b_frame = win._host_states[kb]["ai"].get("_ai_log_body")

        # 切回主机 A：A 的会话与 A-ONE 画面缓存恢复，不显示 B 的输出，A 侧无 AI 结果
        win._connect_host_item(node_a)
        pump(timeout=0.4)
        a_restored = (win._active_key == ka and win.session is sa and sa.alive
                      and has_line(win, "A-ONE") and not has_line(win, "B-ONE")
                      and win.host_var.get() == "127.0.0.1")
        a_ai_clean = (not win._ai_has_result) and ("B回答内容" not in _tk_all_text(win.ai_log_body, tk_mod))

        # 主机 A 启动较慢 AI，运行中切到 B，B 保留自己的 AI 结果；A 在后台完成后切回可见
        def slow_a(sid, text, cancel_check=None, request_id="", max_rounds=None):
            st = {"tool": "ssh_exec", "command": "echo AI-A2", "ok": True, "output": "AI-A2",
                  "error": "", "duration_ms": 11, "timed_out": False, "blocked": False}
            yield {"type": "reasoning", "text": "A2思考"}
            for _i in range(6):
                time.sleep(0.1)
                yield {"type": "delta", "text": "A"}
            yield {"type": "done", "result": {"ok": True, "answer": "A2结果", "steps": [st], "rounds": 1,
                                              "cancelled": False, "error": "", "session_id": sid,
                                              "request_id": request_id, "reasoning": "A2思考"}}

        ssh_agent.iter_task_events = slow_a
        win.ai_var.set("任务A2")
        win._ai_run()
        pump(timeout=0.2)
        a_running = bool(win._ai_running)
        win._connect_host_item(node_b)
        pump(timeout=0.35)
        b_restored = (win._active_key == kb and win.session is sb and sb.alive
                      and has_line(win, "B-ONE") and not has_line(win, "A-ONE")
                      and win._ai_has_result and "B回答内容" in _tk_all_text(win.ai_log_body, tk_mod)
                      and win._host_states[kb]["ai"].get("_ai_log_body") is b_frame)
        a_bg_done = pump(lambda: (not win._host_states[ka]["ai"].get("_ai_running"))
                         and win._host_states[ka]["ai"].get("_ai_has_result"), 15)
        win._connect_host_item(node_a)
        pump(timeout=0.4)
        a_body = _tk_all_text(win.ai_log_body, tk_mod)
        a_ai_visible = (win._active_key == ka and win._ai_has_result and "A2结果" in a_body
                        and "B回答内容" not in a_body)
        both_alive = bool(sa.alive and sb.alive)
        result.update({
            "connected_a": connected_a, "connected_b": connected_b,
            "has_a_input": has_a_input, "has_b_input": has_b_input,
            "a_kept": a_kept, "b_ai_ok": b_ai_ok, "a_restored": a_restored,
            "a_ai_clean": a_ai_clean, "a_running": a_running, "b_restored": b_restored,
            "a_bg_done": a_bg_done, "a_ai_visible": a_ai_visible, "both_alive": both_alive,
        })
        win.close()
        pump(timeout=0.2)
        closed = pump(lambda: (not sa.alive) and (not sb.alive), 8)
        result["closed_all"] = bool(closed)
        win = None
    finally:
        ssh_agent.iter_task_events = orig_iter
        try:
            if win is not None and not win.closed:
                win.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            root.destroy()
        except Exception:  # noqa: BLE001
            pass
    return result


def main():
    print("== 1. 版本号与文档记录 ==")
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    app_init = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    version_sync = (ROOT / "tools" / "version_sync.py").read_text(encoding="utf-8")
    build_native = (ROOT / "tools" / "build_native.py").read_text(encoding="utf-8-sig")
    readme = ((ROOT / "README.md").read_text(encoding="utf-8") + "\n" + (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    usage_txt = (ROOT / "dist" / "使用说明.txt").read_text(encoding="utf-8")
    handoff = (ROOT / "HANDOFF_v3.0.55.md").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.55 / app 1.45，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync
          and __import__("app").__version__ == "1.48",
          str(version))
    check("文档记录 v3.0.55 / v1.45 SSH 终端多主机会话保持 / 去提示 / AI 输出样式 / 当前会话导出文件名并保留 v3.0.54 / v1.44 历史记录",
          all(k in build_native for k in ("SSH 终端多主机会话保持、去底部提示、AI 输出样式与当前会话导出文件名优化（v3.0.55",
                                          "原生 v3.0.55", "桌面版 v1.45", "v3055_test.py",
                                          "每个主机的 AI 诊断会话独立（v3.0.54",
                                          "原生 v3.0.54", "桌面版 v1.44"))
          and all(k in readme for k in ("v3.0.55", "Setup-3.0.55.exe", "v1.45", "SSH 终端多主机会话保持",
                                        "### v3.0.55 原生管理端安装版", "最新版为 v3.0.55",
                                        "### v3.0.54 原生管理端安装版（历史版本", "Setup-3.0.54.exe",
                                        "v1.44", "最新版为 v3.0.54"))
          and all(k in usage_txt for k in ("Windows AI助手（v1.48 桌面版）使用说明", "v1.45 更新", "v3.0.55",
                                           "SSH 终端多主机会话保持",
                                           "v1.44 更新", "v3.0.54", "每个主机的 AI 诊断会话独立"))
          and "Handoff 文档：Windows AI助手 v3.0.55 / v1.45" in handoff
          and "TOTAL" in handoff,
          "docs missing")

    from app import devices, report, ssh_agent, ssh_terminal as ssh, state, util  # noqa: E402
    import server  # noqa: E402

    print("== 2. 后端：当前会话导出文件名与本机出网 IP ==")
    when = datetime(2026, 12, 29, 21, 30, 45)
    fn = report.session_export_filename("主机A", "192.168.1.2", when=when)
    check("report.session_export_filename：AI诊断_主机名_IP地址_年月日时分秒.md",
          fn == "AI诊断_主机A_192.168.1.2_20261229213045.md", fn)
    fn_safe = report.session_export_filename(" 我的/主机: A* ", "10.0.0.5\n", when=when)
    check("session_export_filename 清理文件名非法字符与空白（中文保留，空值回退本机 / IP）",
          fn_safe == "AI诊断_我的_主机_A_10.0.0.5_20261229213045.md"
          and report.session_export_filename("", "", when=when) == "AI诊断_本机_IP_20261229213045.md",
          f"{fn_safe} / {report.session_export_filename('', '', when=when)}")
    local_ip = util.local_ipv4()
    check("util.local_ipv4() 返回 IPv4 字符串（默认出站网卡，失败回退解析或 127.0.0.1）",
          isinstance(local_ip, str) and re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", local_ip) is not None,
          str(local_ip))

    print("== 3. HTTP：/api/status local_ip、/api/report/filename 与下载响应文件名 ==")
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    req = make_http(f"http://127.0.0.1:{httpd.server_port}")
    try:
        st, status_data = req("GET", "/api/status")
        check("GET /api/status 返回 local_ip（与 util.local_ipv4 一致）",
              st == 200 and status_data.get("local_ip") == local_ip and status_data.get("hostname") == socket.gethostname(),
              str(status_data)[:200])
        local_host = report._filename_part(socket.gethostname(), "本机")
        local_ip_part = report._filename_part(local_ip, "IP")
        local_pat = r"AI诊断_" + re.escape(local_host) + r"_" + re.escape(local_ip_part) + r"_\d{14}\.md"
        st, fn_local = req("GET", "/api/report/filename?scope=session")
        check("GET /api/report/filename?scope=session（本机）：AI诊断_主机名_本机出网IP_时间.md",
              st == 200 and fn_local.get("ok") and re.fullmatch(local_pat, str(fn_local.get("filename") or "")) is not None,
              str(fn_local))

        devices._save([
            {"id": "dev-r1", "name": "远程别名", "host": "10.1.2.3", "port": 28765,
             "code": "AAAA-BBBB-CCCC", "code_type": "random", "disconnected": False,
             "info": {"hostname": "WIN-REMOTE", "os": "Windows 11", "user": "admin", "elevated": True}},
            {"id": "dev-r2", "name": "远程B", "host": "10.9.9.9", "port": 28765,
             "code": "DDDD-EEEE-FFFF", "code_type": "random", "disconnected": False},
        ])
        st, fn_r1 = req("GET", "/api/report/filename?scope=session&device_id=dev-r1")
        st2, fn_r2 = req("GET", "/api/report/filename?scope=session&device_id=dev-r2")
        check("GET /api/report/filename?scope=session&device_id=：远程取 info.hostname + host，无主机名回退设备名称 + host",
              st == 200 and re.fullmatch(r"AI诊断_WIN-REMOTE_10\.1\.2\.3_\d{14}\.md", str(fn_r1.get("filename") or "")) is not None
              and st2 == 200 and re.fullmatch(r"AI诊断_远程B_10\.9\.9\.9_\d{14}\.md", str(fn_r2.get("filename") or "")) is not None,
              f"{fn_r1} / {fn_r2}")
        st, fn_cur = req("GET", "/api/report/filename?scope=current&device_id=dev-r1")
        st2, fn_all = req("GET", "/api/report/filename?scope=all")
        check("GET /api/report/filename：scope=current / all 保持原名「排障报告_当前设备_…」/「排障报告_全部设备_…」",
              st == 200 and re.fullmatch(r"排障报告_当前设备_\d{8}_\d{4}\.md", str(fn_cur.get("filename") or "")) is not None
              and st2 == 200 and re.fullmatch(r"排障报告_全部设备_\d{8}_\d{4}\.md", str(fn_all.get("filename") or "")) is not None,
              f"{fn_cur} / {fn_all}")

        stub_ov = {"Hostname": "H", "OS": "Windows", "OSVersion": "10", "Model": "M"}
        with patch.object(report.probes, "probe_system_overview", return_value=stub_ov):
            st_md, md_text, hdr = req("GET", "/api/report?scope=session&device_id=dev-r1&download=1", raw=True)
            st_cur, _cur_text, hdr_cur = req("GET", "/api/report?scope=current&device_id=dev-r1&download=1", raw=True)
            st_all, _all_text, hdr_all = req("GET", "/api/report?scope=all&download=1", raw=True)
        cd = str(hdr.get("Content-Disposition") or "")
        xfn = urllib.parse.unquote(str(hdr.get("X-Export-Filename") or ""))
        expected_star = "filename*=UTF-8''" + urllib.parse.quote(xfn)
        check("GET /api/report?download=1&scope=session：Content-Disposition 的 filename* 与 X-Export-Filename 同步新文件名",
              st_md == 200 and re.fullmatch(r"AI诊断_WIN-REMOTE_10\.1\.2\.3_\d{14}\.md", xfn) is not None
              and expected_star in cd,
              f"cd={cd} xfn={xfn}")
        check("GET /api/report?download=1：scope=current / all 保持排障报告原名（不出现 AI诊断_ 前缀）",
              st_cur == 200 and st_all == 200
              and "AI%E8%AF%8A%E6%96%AD_" not in str(hdr_cur.get("Content-Disposition") or "")
              and "AI%E8%AF%8A%E6%96%AD_" not in str(hdr_all.get("Content-Disposition") or "")
              and "Content-Disposition" in hdr_cur and "Content-Disposition" in hdr_all
              and "X-Export-Filename" not in hdr_cur and "X-Export-Filename" not in hdr_all,
              f"cur={hdr_cur.get('Content-Disposition')} all={hdr_all.get('Content-Disposition')}")

        print("== 4. HTTP：SSH AI 互斥按会话隔离（不同主机可并发、同一会话并发 409） ==")
        gate = threading.Event()
        entered = []
        entered_lock = threading.Lock()

        def _fake_iter(sid, text, cancel_check=None, request_id="", max_rounds=None):
            with entered_lock:
                entered.append((sid, request_id))
            gate.wait(15)
            yield {"type": "delta", "text": "AI-" + sid}
            yield {"type": "done", "result": {"ok": True, "answer": "AI-" + sid, "steps": [], "rounds": 0,
                                              "cancelled": False, "error": "", "session_id": sid,
                                              "request_id": request_id, "reasoning": ""}}

        httpd_ai = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd_ai.serve_forever, daemon=True).start()
        ai_base = f"http://127.0.0.1:{httpd_ai.server_port}"
        results = {}

        def _stream_job(tag, sid, rid):
            try:
                r = urllib.request.urlopen(urllib.request.Request(
                    ai_base + "/api/ssh/ai/stream",
                    data=json.dumps({"id": sid, "text": "check " + sid, "request_id": rid}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}, method="POST"), timeout=30)
                results[tag] = (r.status, r.read().decode("utf-8", "replace"))
                r.close()
            except urllib.error.HTTPError as exc:
                results[tag] = (exc.code, exc.read().decode("utf-8", "replace"))
            except Exception as exc:  # noqa: BLE001
                results[tag] = (-1, str(exc))

        try:
            with patch.object(ssh_agent, "iter_task_events", _fake_iter):
                ta = threading.Thread(target=_stream_job, args=("A", "sess-A", "req-A"), daemon=True)
                ta.start()
                end = time.time() + 10
                while time.time() < end and not any(x[0] == "sess-A" for x in entered):
                    time.sleep(0.02)
                tb = threading.Thread(target=_stream_job, args=("B", "sess-B", "req-B"), daemon=True)
                tb.start()
                end = time.time() + 10
                while time.time() < end and not any(x[0] == "sess-B" for x in entered):
                    time.sleep(0.02)
                both_entered = (any(x[0] == "sess-A" for x in entered)
                                and any(x[0] == "sess-B" for x in entered))
                try:
                    r_busy = urllib.request.urlopen(urllib.request.Request(
                        ai_base + "/api/ssh/ai/stream",
                        data=json.dumps({"id": "sess-A", "text": "again", "request_id": "req-A2"}).encode("utf-8"),
                        headers={"Content-Type": "application/json"}, method="POST"), timeout=10)
                    busy_status, busy_body = r_busy.status, r_busy.read().decode("utf-8", "replace")
                    r_busy.close()
                except urllib.error.HTTPError as exc:
                    busy_status, busy_body = exc.code, exc.read().decode("utf-8", "replace")
                gate.set()
                ta.join(15)
                tb.join(15)
            body_a = results.get("A", (0, ""))[1]
            body_b = results.get("B", (0, ""))[1]
            check("POST /api/ssh/ai/stream：不同 SSH 会话可并发执行 AI（不被全局互斥拦截）且各自收到完整事件",
                  both_entered and results.get("A", (0, ""))[0] == 200 and results.get("B", (0, ""))[0] == 200
                  and "AI-sess-A" in body_a and "AI-sess-B" in body_b and "done" in body_a and "done" in body_b,
                  f"entered={entered} res={ {k: (v[0], v[1][:80]) for k, v in results.items()} }")
            check("同一 SSH 会话并发 AI 仍返回 409 ssh_ai_busy（按会话互斥）",
                  busy_status == 409 and "ssh_ai_busy" in busy_body,
                  f"status={busy_status} body={busy_body[:160]}")
        finally:
            gate.set()
            httpd_ai.shutdown()
            httpd_ai.server_close()
    finally:
        httpd.shutdown()
        httpd.server_close()

    print("== 5. 三端静态锚点：每主机独立会话 / 去提示 / AI 样式 / 当前会话文件名 ==")
    server_src = (ROOT / "server.py").read_text(encoding="utf-8")
    web_src = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    web_index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    tk_src = (ROOT / "app" / "desktop" / "ssh_terminal.py").read_text(encoding="utf-8")
    tk_ctrl = (ROOT / "app" / "desktop" / "controller.py").read_text(encoding="utf-8")
    nat_ssh = (ROOT / "windows_native" / "SshTerminal.cs").read_text(encoding="utf-8")
    nat_ops = (ROOT / "windows_native" / "Operations.cs").read_text(encoding="utf-8")
    nat_reg = (ROOT / "windows_native" / "RegressionDialogs.cs").read_text(encoding="utf-8")
    host_cs = (ROOT / "windows_host" / "Program.cs").read_text(encoding="utf-8")

    check("server.py：按 SSH 会话互斥（_SSH_AI_BY_SESSION）、/api/report/filename、/api/status local_ip、下载响应头",
          not missing(server_src, (
              "_SSH_AI_BY_SESSION: dict[str, str] = {}",
              "if _SSH_AI_BY_SESSION.get(sid) in _SSH_AI_ACTIVE:",
              "_SSH_AI_BY_SESSION[sid] = request_id",
              'elif path == "/api/report/filename":',
              "host_name, ip_addr = self._session_export_host(req_did)",
              "filename = report.session_export_filename(host_name, ip_addr)",
              '"local_ip": local_ipv4(),',
              'headers["X-Export-Filename"] = quoted',
              "def _session_export_host(device_id: str = \"\") -> tuple:",
          )), str(missing(server_src, ("_SSH_AI_BY_SESSION: dict[str, str] = {}",))))

    ai_order_ok = 0 <= web_src.find("sshAiAppendUser(log, text);") < web_src.find("sshAiAppendHead(log);") \
        and "sshAiAppendUser(log, text);" in web_src
    check("Web app.js：按主机独立 HostState / 切换只切视图不关闭旧会话 / 删除与退出关闭对应会话 / 后台连接不覆盖当前主机",
          not missing(web_src, (
              "activeKey: '', hosts: {},",
              "function sshHostKey(kind, item)",
              "function sshNewAiState()",
              "function sshSwitchHost(key)",
              "ssh.token += 1; // 停止上一台主机的读取循环，但不关闭服务端 SSH 会话",
              "if (hs.id && hs.alive) {",
              "if (hs.connecting) {",
              "const connectKey = ssh.activeKey;",
              "if (connectKey !== ssh.activeKey) {",
              "function sshDropHostById(id)",
              "function sshCloseAllHostSessions()",
              "api('/api/ssh/close', { method: 'POST', body: { id: delHs.id } })",
              "sshDropHostById(cid);",
          )), str(missing(web_src, ("function sshSwitchHost(key)",))))
    check("Web app.js：每主机独立 AI 输出节点 / SSE 按发起主机归属 / 切回恢复面板与状态 / 助手头部在用户气泡之后",
          ai_order_ok
          and not missing(web_src, (
              "logEl = document.createElement('div')",
              "function sshAiRestoreForActive()",
              "function sshAiStatusFor(hostKey, text, tone)",
              "function sshAiAppendHead(log)",
              "'Windows AI助手'",
              "ai-block ai-head msg-head",
              "ai-block ai-user",
              "ai-user-text",
              "function sshAiRun",
              "/api/ssh/ai/stream",
              "sshAiSetRunningFor(hostKey, true)",
              "function sshAiMarkdown(r)",
              "function sshAiReasonEnsure(ui)",
              "function sshAiReasonFinish(ui, collapse)",
          ))
          and "AI 回答：" not in web_src,
          str(missing(web_src, ("function sshAiAppendHead(log)",))))
    order_web = (web_src.find("sshAiAppendUser(log, text);"), web_src.find("sshAiAppendHead(log);"))
    check("Web index/styles：移除 .ssh-side-tip 与左侧提示；SSH AI 样式改为 AI 诊断风格（助手头部 / 右对齐气泡 / 步骤胶囊 / 回答透明）",
          "ssh-side-tip" not in web_index and "ssh-side-tip" not in web_css
          and "右键空白处：添加主机 / 新建分组" not in web_index
          and "点击左侧主机直接连接" not in web_index
          and all(k in web_css for k in (
              ".ssh-ai-log .ai-head.msg-head",
              ".ssh-ai-log .ai-user { display: flex; justify-content: flex-end; }",
              ".ssh-ai-log .ai-user-text {",
              ".ssh-ai-log .ai-md { max-width: none; }",
              ".ssh-ai-log .ai-step-head {",
              ".ssh-tree-host.active",
              ".ssh-tree-badge.connected",
              ".ssh-tree-badge.ai-busy",
          )),
          f"index_tip={'ssh-side-tip' in web_index or 'ssh-side-tip' in web_css}")
    check("Web downloadReport：scope=session 用 reportExportFilename 生成 AI诊断_主机名_IP_时间.md，current/all 保持排障报告原名",
          not missing(web_src, (
              "function reportExportFilename(scope, dev)",
              "if (scope === 'session') {",
              "'AI诊断_' + reportFilenamePart(host, '本机') + '_' + reportFilenamePart(ip, 'IP') + '_' + ts + '.md'",
              "const tag = scope === 'current' ? '当前设备_' : '';",
              "return '排障报告_' + tag",
              "a.download = reportExportFilename(scope || 'all', dev);",
          )), str(missing(web_src, ("function reportExportFilename(scope, dev)",))))
    check("Tk ssh_terminal.py：按主机独立 HostState（会话 / 屏幕 / 历史 / AI frame / 事件队列 / 输入队列）、切换不关闭旧会话、删除 / 退出关闭对应会话",
          not missing(tk_src, (
              "def _host_key_of(kind: str, item: dict) -> str:",
              "def _new_host_state(self, key: str, kind: str, item: dict, label: str) -> dict:",
              "def _activate_host(self, key: str):",
              "def _drop_host_state(self, key: str):",
              "def _connect_host_item(self, node):",
              "def _run_in_ai_host(self, key, fn):",
              "def _close_all_host_sessions(self):",
              "已恢复 SSH 会话 %s%s",
              "self._host_states: dict[str, dict] = {}",
              "_ai_events\": queue.Queue()",
              "if hs is not None and hs.get(\"session\") is not None and getattr(hs[\"session\"], \"alive\", False):",
              "def _ai_poll(self):",
              "for key, hs in list(self._host_states.items()):",
          )), str(missing(tk_src, ("def _activate_host(self, key: str):",))))
    check("Tk ssh_terminal.py：去除底部与左侧提示；AI 输出参考 AI 诊断（右对齐任务气泡 / 助手头部 / 无「AI 回答：」标签）",
          "右键空白处：添加主机 / 新建分组" not in tk_src
          and "提示：点击左侧主机直接连接" not in tk_src
          and "AI 回答：" not in tk_src
          and all(k in tk_src for k in (
              "def _ai_insert_assistant_head(self):",
              "Windows AI助手",
              "def _ai_insert_user(self, text: str):",
              "self._ai_insert_user(text)",
              "self._ai_insert_assistant_head()",
              "C[\"bubble_bg\"]",
              "bg=ai_bg",
          )),
          "tk tips/ai style")
    check("Tk controller.py：local_status 带 local_ip；export_report 对 scope=session 用 report.session_export_filename（本机 hostname+IP、远程 hostname/name+host）",
          not missing(tk_ctrl, (
              '"local_ip": local_ipv4(),',
              "local_ipv4",
              "report.session_export_filename(host_name, ip_addr)",
              "host_name = (dev_rec.get(\"hostname\") or _dev_info.get(\"hostname\")",
              "ip_addr = (self.status or {}).get(\"local_ip\") or \"127.0.0.1\"",
              'initial_file = f"排障报告_{scope_tag}_{tag}.md"',
          )), str(missing(tk_ctrl, ("report.session_export_filename(host_name, ip_addr)",))))

    check("原生 SshTerminal.cs：每主机 HostState / 切换不关闭旧会话 / 后台 AI 事件按主机上下文排空 / 退出关闭全部会话",
          not missing(nat_ssh, (
              "Rtf.UserMessage(text ?? \"\")",
              "AssistantHead(string model)",
              "\"Windows AI助手\"",
              "sb.Append(UserBlock(userText));",
              "sb.Append(AssistantHead(\"\"));",
              "hostStates",
              "activeHostKey",
              "private SshHostState ActiveHost()",
              "private void ActivateHost(string key)",
              "private void DropHostState(string key)",
              "private void CloseAllHostSessions()",
              "private void DrainAllAiEvents()",
              "private void ExecuteInAiHost(SshHostState h, Action fn)",
              "private bool HasHostState(SshHostState h)",
              "private void DrainAiEventsForHost(SshHostState h)",
              "aiCtxHost",
              "NewAiFeed(",
              "EnsureHostFeed(",
          )), str(missing(nat_ssh, ("private void DrainAllAiEvents()",))))
    check("原生 SshTerminal.cs：移除底部整行提示与左侧「右键空白处」提示；聊天风格保留 AI 诊断样式",
          "右键空白处：添加主机 / 新建分组" not in nat_ssh
          and "提示：点击左侧主机" not in nat_ssh
          and "Text = \"提示：" not in nat_ssh
          and "AI 回答：" not in nat_ssh,
          "native tips")
    check("原生 Operations.cs / WebView2 宿主 Program.cs：当前会话导出文件名走 AI诊断_主机名_IP_年月日时分秒.md，current/all 保持原名",
          not missing(nat_ops, (
              "SessionReportFileName()",
              "SafeReportPart(",
              "AI诊断_",
              'string tag = scope == "current" ? "当前设备_" : "全部设备_";',
              'if (scope == "session") fileName = SessionReportFileName();',
              'ip = J.Str(status, "local_ip", "127.0.0.1");',
          ))
          and not missing(host_cs, (
              "api/report/filename?scope=session&device_id=",
              "AI诊断_本机_IP_",
              'string tag = scope == "current" ? "当前设备_" : "全部设备_";',
          )), str(missing(nat_ops, ("SessionReportFileName()",))))
    check("原生 RegressionDialogs.cs：适配去提示与 AI 气泡 / 助手头部断言",
          not missing(nat_reg, (
              "SSH 主机列表仍残留右键操作提示",
              "SSH 底部仍残留提示行",
              "aiRtf.Contains(@\"\\qr\")",
              "aiRtf.Contains(\"Windows AI\")",
          )) and "SSH 主机列表缺少右键操作提示" not in nat_reg,
          str(missing(nat_reg, ("SSH 主机列表仍残留右键操作提示",))))

    print("== 6. Tk 多主机行为探针（真实 Tk 窗口 + fake_ssh） ==")
    import tkinter as tk  # noqa: E402
    import app.desktop.ssh_terminal as tkssh  # noqa: E402
    probe = _tk_multi_host_probe(ssh, ssh_agent, tkssh, tk)
    check("Tk 行为探针：点击主机 A/B 各自建立独立 SSH 会话，切换不关闭旧会话，输入输出与画面缓存按主机恢复",
          probe.get("nodes") and probe.get("connected_a") and probe.get("connected_b")
          and probe.get("has_a_input") and probe.get("has_b_input")
          and probe.get("a_kept") and probe.get("a_restored") and probe.get("both_alive"),
          str(probe))
    check("Tk 行为探针：AI 运行结果按主机隔离（B 的 AI 输出显示助手头部 / 回答且无「AI 回答：」；A 侧不串入 B 结果）",
          probe.get("b_ai_ok") and probe.get("a_ai_clean") and probe.get("a_ai_visible"),
          str(probe))
    check("Tk 行为探针：A 的 AI 运行中切到 B，B 保留自己的 AI 结果，A 在后台完成后切回可见；关闭窗口关闭全部主机会话",
          probe.get("a_running") and probe.get("b_restored") and probe.get("a_bg_done")
          and probe.get("a_ai_visible") and probe.get("closed_all"),
          str(probe))

    print("== 7. C# 5 语法约束 / 禁用词 / 缺字字符 / 文件编码 ==")
    changed_cs = {"SshTerminal.cs": nat_ssh, "Operations.cs": nat_ops,
                  "RegressionDialogs.cs": nat_reg, "Program.cs": host_cs}
    cs_tokens = ('$"', "?.", "nameof(", "out var", "out _")
    bad_tokens = {}
    for name, src in changed_cs.items():
        hits = [t for t in cs_tokens if t in src]
        if hits:
            bad_tokens[name] = hits
    check("v3.0.55 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）",
          not bad_tokens, str(bad_tokens))

    changed = (
        "version.json", "app/__init__.py", "tools/version_sync.py", "tools/build_native.py",
        "app/util.py", "app/report.py", "server.py",
        "web/app.js", "web/styles.css", "web/index.html",
        "app/desktop/ssh_terminal.py", "app/desktop/controller.py",
        "windows_native/SshTerminal.cs", "windows_native/Operations.cs", "windows_native/RegressionDialogs.cs",
        "windows_host/Program.cs",
        "tests/v3055_test.py", "tests/ssh_terminal_test.py", "tests/desktop_test.py", "tests/webview2_test.py",
        "tests/v3054_test.py", "tests/v3053_test.py", "tests/v3052_test.py", "tests/v3051_test.py",
        "tests/v3050_test.py", "tests/v3049_test.py", "tests/v3048_test.py", "tests/v3047_test.py",
        "tests/v3046_test.py", "tests/v3045_test.py", "tests/v3044_test.py", "tests/v3043_test.py",
        "tests/v3042_test.py",
        "README.md", "dist/使用说明.txt", "HANDOFF_v3.0.55.md",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = []
    for rel in changed:
        raw = (ROOT / rel).read_bytes()
        text = raw.decode("utf-8-sig")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("v3.0.55 改动文件无禁用词与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）",
          not bad, str(bad))

    crlf_docs = ("README.md", "dist/使用说明.txt", "HANDOFF_v3.0.55.md")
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
    check("v3.0.55 改动源码 / 测试 UTF-8 无 BOM + LF，README / 使用说明 / HANDOFF 无 BOM + CRLF，build_native.py BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.55 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
