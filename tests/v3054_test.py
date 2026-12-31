"""v3.0.54 回归测试：每个主机的 AI 诊断会话独立（原生 / Tk / Web 三端同步）。

覆盖：
- 版本号同步（native 3.0.54 / app 1.44，保留 v3.0.53 / v1.43 等历史文档）；
- 后端 app/state.py：按主机独立的对话历史（data/history.json + data/device_history/<hash>.json）、
  独立会话标识（data/session.json + data/device_sessions.json）、历史图片隔离清理、删除设备清理；
- agent / fixes / report：对话读写、报告「当前会话」与修改方案 session_id 按主机隔离；
- HTTP 接口：/api/chat/history?device_id=、/api/chat/reset(device_id)、/api/desktop/init 首屏历史、
  /api/report/summary 与 /api/report 的 scope=session 按 device_id 过滤；
- 三端静态锚点：Web / 原生 C# / Tk 切换主机重载历史、「新会话」按当前主机重置、诊断中阻止切换、报告携带 device_id；
- C# 5 语法约束、禁用词、缺字风险字符与文件编码检查。

用法: python tests/v3054_test.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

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


def main():
    print("== 1. 版本号与文档记录 ==")
    version = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    app_init = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    version_sync = (ROOT / "tools" / "version_sync.py").read_text(encoding="utf-8")
    build_native = (ROOT / "tools" / "build_native.py").read_text(encoding="utf-8-sig")
    readme = ((ROOT / "README.md").read_text(encoding="utf-8") + "\n" + (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    usage_txt = (ROOT / "dist" / "使用说明.txt").read_text(encoding="utf-8")
    handoff = (ROOT / "HANDOFF_v3.0.54.md").read_text(encoding="utf-8")
    check("版本号同步：version.json = native 3.0.55 / app 1.45，app/__init__.py 回退版本与 version_sync 文档一致",
          version == {"native": "3.0.58", "app": "1.48"}
          and '_FALLBACK_VERSION = "1.48"' in app_init
          and '{"native": "3.0.58", "app": "1.48"}' in version_sync
          and __import__("app").__version__ == "1.48",
          str(version))
    check("文档记录 v3.0.54 / v1.44 每个主机独立的 AI 诊断会话并保留 v3.0.53 / v1.43 历史记录",
          all(k in build_native for k in ("每个主机的 AI 诊断会话独立（v3.0.54",
                                          "原生 v3.0.54", "桌面版 v1.44", "v3054_test.py",
                                          "对话滚轮平滑滚动同步修复（v3.0.53",
                                          "原生 v3.0.53", "桌面版 v1.43"))
          and all(k in readme for k in ("v3.0.54", "Setup-3.0.54.exe", "v1.44", "每个主机的 AI 诊断会话独立",
                                        "### v3.0.54 原生管理端安装版", "最新版为 v3.0.54",
                                        "### v3.0.53 原生管理端安装版（历史版本", "Setup-3.0.53.exe",
                                        "v1.43", "最新版为 v3.0.53", "WM_TIMER"))
          and all(k in usage_txt for k in ("Windows AI助手（v1.48 桌面版）使用说明", "v1.44 更新", "v3.0.54",
                                           "每个主机的 AI 诊断会话独立",
                                           "v1.43 更新", "v3.0.53", "对话滚轮平滑滚动同步修复"))
          and "Handoff 文档：Windows AI助手 v3.0.54 / v1.44" in handoff
          and "TOTAL" in handoff,
          "docs missing")

    data_dir = Path(tempfile.mkdtemp(prefix="itexe_v3054_"))
    os.environ["ITEXE_DATA_DIR"] = str(data_dir)
    os.environ["ITEXE_NO_ELEVATE"] = "1"
    from app import devices, fixes, maintenance, report, state, util  # noqa: E402
    import server  # noqa: E402

    print("== 2. 后端：按主机独立的对话历史与会话标识 ==")
    check("设备标识归一化：空值与 local 均指本机，其余保持设备 id",
          state.normalize_device_id(None) == "local" and state.normalize_device_id("") == "local"
          and state.normalize_device_id("local") == "local" and state.normalize_device_id(" dev-a ") == "dev-a")
    for did in ("local", "dev-a", "dev-b"):
        state.reset_history(did)
    sid_local = state.get_session_id()
    sid_a = state.get_session_id("dev-a")
    sid_b = state.get_session_id("dev-b")
    check("本机与各远程主机拥有独立 session_id（32 位十六进制且互不相同）",
          len({sid_local, sid_a, sid_b}) == 3
          and all(len(x) == 32 and all(c in "0123456789abcdef" for c in x) for x in (sid_local, sid_a, sid_b)))
    state.set_history([{"role": "user", "content": "LOCAL-HISTORY-ONLY"}])
    state.set_history([{"role": "user", "content": "REMOTE-A-HISTORY-ONLY"}], device_id="dev-a")
    state.set_history([{"role": "user", "content": "REMOTE-B-HISTORY-ONLY"}], device_id="dev-b")
    check("按主机写入与读取独立对话历史：本机 history.json 仅含本机消息，远程主机各自落盘 device_history",
          [m["content"] for m in state.get_history()] == ["LOCAL-HISTORY-ONLY"]
          and [m["content"] for m in state.get_history(device_id="dev-a")] == ["REMOTE-A-HISTORY-ONLY"]
          and [m["content"] for m in state.get_history(device_id="dev-b")] == ["REMOTE-B-HISTORY-ONLY"]
          and "LOCAL-HISTORY-ONLY" in state.HISTORY_PATH.read_text(encoding="utf-8")
          and "REMOTE-A-HISTORY-ONLY" not in state.HISTORY_PATH.read_text(encoding="utf-8")
          and len(list(state.DEVICE_HISTORY_DIR.glob("*.json"))) == 2,
          str(list(state.DEVICE_HISTORY_DIR.glob("*.json"))))
    view_a = state.get_display_history(20, device_id="dev-a")
    view_l = state.get_display_history(20)
    check("get_display_history 按 device_id 返回对应主机的可展示消息",
          [m["text"] for m in view_a.get("messages") or []] == ["REMOTE-A-HISTORY-ONLY"]
          and [m["text"] for m in view_l.get("messages") or []] == ["LOCAL-HISTORY-ONLY"])
    state.reset_history("dev-a")
    sid_a2 = state.get_session_id("dev-a")
    check("「新会话」只清空指定主机历史并只更换该主机 session_id，其他主机历史与标识保留",
          state.get_history(device_id="dev-a") == []
          and [m["content"] for m in state.get_history()] == ["LOCAL-HISTORY-ONLY"]
          and [m["content"] for m in state.get_history(device_id="dev-b")] == ["REMOTE-B-HISTORY-ONLY"]
          and sid_a2 != sid_a and state.get_session_id() == sid_local
          and state.get_session_id("dev-b") == sid_b)
    sid_b2 = state.reset_session_id("dev-b")
    check("reset_session_id(device_id) 只更换指定主机会话标识",
          sid_b2 != sid_b and state.get_session_id("dev-b") == sid_b2
          and state.get_session_id() == sid_local and state.get_session_id("dev-a") == sid_a2)
    state.set_history([{"role": "user", "content": "REMOTE-A-NEW"}], device_id="dev-a")
    check("远程主机历史与 session 标识持久化文件相互独立（device_sessions.json / session.json）",
          state.DEVICE_SESSION_PATH.exists() and "dev-a" in state.DEVICE_SESSION_PATH.read_text(encoding="utf-8")
          and "dev-a" not in state.SESSION_PATH.read_text(encoding="utf-8"))

    print("== 3. 历史图片隔离与删除设备清理 ==")
    state.set_history([{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]}], device_id="dev-b")
    img_files = list(state.HISTORY_IMAGES.glob("*.url"))
    check("远程主机对话历史中的图片进入统一的 history_images 引用存储",
          len(img_files) == 1, str(img_files))
    state.reset_history()
    check("清空本机对话不会删除仍被远程主机历史引用的图片",
          len(img_files) == 1 and img_files[0].exists())
    state.reset_history("dev-b")
    check("清空引用该图片的远程主机对话后才删除不再被任何主机引用的图片",
          not img_files[0].exists())
    state.set_history([{"role": "user", "content": "REMOTE-B-TEMP"}], device_id="dev-b")
    b_files_before = set(p.name for p in state.DEVICE_HISTORY_DIR.glob("*.json"))
    state.remove_device_history("dev-b")
    b_files_after = set(p.name for p in state.DEVICE_HISTORY_DIR.glob("*.json"))
    check("删除设备时清理该主机独立历史文件与 device_sessions 记录，其他主机不受影响",
          len(b_files_after) < len(b_files_before)
          and state.get_history(device_id="dev-b") == []
          and "dev-b" not in state.DEVICE_SESSION_PATH.read_text(encoding="utf-8")
          and [m["content"] for m in state.get_history(device_id="dev-a")] == ["REMOTE-A-NEW"]
          and [m["content"] for m in state.get_history()] == [], "remove_device_history")

    print("== 4. 报告「当前会话」与修改方案按主机隔离 ==")
    state.reset_report()
    state.mutate_fixes(lambda fl: ([], None))
    state.reset_history("dev-a")
    state.reset_history()
    sid_local = state.get_session_id()
    sid_a = state.get_session_id("dev-a")
    state.add_report_entry({"kind": "user", "text": "LOCAL-REPORT-ONLY", "device": "本机"})
    state.add_report_entry({"kind": "user", "text": "REMOTE-A-REPORT-ONLY", "device": "远程A",
                            "device_id": "dev-a"})
    entries = state.get_report_entries()
    check("add_report_entry 未显式给 session_id 时按记录所属 device_id 取对应主机的会话标识",
          entries[0].get("session_id") == sid_local and entries[1].get("session_id") == sid_a,
          str(entries))
    sum_a = report.report_summary(scope="session", device_id="dev-a")
    sum_l = report.report_summary(scope="session")
    check("report_summary(scope='session', device_id=...) 只统计该主机当前会话的记录",
          sum_a.get("entries_total") == 1 and sum_a.get("session_id") == sid_a
          and sum_l.get("entries_total") == 1 and sum_l.get("session_id") == sid_local,
          f"a={sum_a} l={sum_l}")
    stub_ov = {"Hostname": "H", "OS": "Windows", "OSVersion": "10", "Model": "M"}
    with patch.object(report.probes, "probe_system_overview", return_value=stub_ov):
        md_a = report.build_report(scope="session", device_id="dev-a")
        md_l = report.build_report(scope="session")
    check("build_report(scope='session', device_id=...) 只导出该主机当前会话内容",
          "REMOTE-A-REPORT-ONLY" in md_a and "LOCAL-REPORT-ONLY" not in md_a
          and "LOCAL-REPORT-ONLY" in md_l and "REMOTE-A-REPORT-ONLY" not in md_l)
    fix_a = fixes.create_fix_from_proposal({"title": "远程A方案", "commands": "Write-Output 1"},
                                           device={"id": "dev-a", "name": "远程A"})
    fix_l = fixes.create_fix_from_proposal({"title": "本机方案", "commands": "Write-Output 1"}, device=None)
    check("create_fix_from_proposal 按方案绑定主机登记独立 session_id 与 device_id",
          fix_a.get("device_id") == "dev-a" and fix_a.get("session_id") == sid_a
          and fix_l.get("device_id") == "local" and fix_l.get("session_id") == sid_local,
          f"{fix_a.get('session_id')} / {fix_l.get('session_id')}")
    stats = maintenance.stats(fresh=True)
    rec_stats = stats.get("records") or {}
    check("数据维护统计把 device_history 远程会话历史计入「会话历史」",
          (rec_stats.get("history") or {}).get("bytes", 0) > 0
          and any(i.get("label") == "会话历史" for i in rec_stats.get("items") or []),
          str(rec_stats)[:200])

    print("== 5. HTTP 接口按主机读写对话与报告会话 ==")
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    req = make_http(f"http://127.0.0.1:{httpd.server_port}")
    try:
        for did in ("local", "dev-a", "dev-b"):
            state.reset_history(did)
        state.set_history([{"role": "user", "content": "LOCAL-API-HISTORY"}])
        state.set_history([{"role": "user", "content": "DEV-A-API-HISTORY"}], device_id="dev-a")
        state.set_history([{"role": "user", "content": "DEV-B-API-HISTORY"}], device_id="dev-b")
        st_a, r_a = req("GET", "/api/chat/history?limit=10&device_id=dev-a")
        st_l, r_l = req("GET", "/api/chat/history?limit=10")
        check("GET /api/chat/history?device_id= 按主机返回独立对话历史（缺省仍返回本机）",
              st_a == 200 and r_a.get("ok") and r_a.get("device_id") == "dev-a"
              and [m.get("text") for m in r_a.get("messages") or []] == ["DEV-A-API-HISTORY"]
              and st_l == 200 and r_l.get("device_id") == "local"
              and [m.get("text") for m in r_l.get("messages") or []] == ["LOCAL-API-HISTORY"],
              f"{r_a} / {r_l}")
        sid_a_before = state.get_session_id("dev-a")
        sid_l_before = state.get_session_id()
        sid_b_before = state.get_session_id("dev-b")
        st_reset, r_reset = req("POST", "/api/chat/reset", {"device_id": "dev-a"})
        check("POST /api/chat/reset 按 device_id 只清空指定主机对话并只更换该主机 session_id",
              st_reset == 200 and r_reset.get("ok") and r_reset.get("device_id") == "dev-a"
              and state.get_history(device_id="dev-a") == []
              and [m["content"] for m in state.get_history()] == ["LOCAL-API-HISTORY"]
              and [m["content"] for m in state.get_history(device_id="dev-b")] == ["DEV-B-API-HISTORY"]
              and state.get_session_id("dev-a") != sid_a_before
              and state.get_session_id() == sid_l_before and state.get_session_id("dev-b") == sid_b_before,
              str(r_reset))
        devices._save([{"id": "dev-b", "name": "远程B", "host": "127.0.0.1", "port": 28765,
                        "code": "AAAA-BBBB-CCCC", "code_type": "random", "disconnected": False}])
        util.save_json(server.UI_STATE_PATH, {"active_device": "dev-b"})
        st_init, init_b = req("GET", "/api/desktop/init")
        util.save_json(server.UI_STATE_PATH, {"active_device": "ghost-device"})
        st_init2, init_l = req("GET", "/api/desktop/init")
        check("GET /api/desktop/init 按上次选中主机返回独立 history / history_device_id，已删除设备回退本机",
              st_init == 200 and init_b.get("history_device_id") == "dev-b"
              and [m.get("text") for m in (init_b.get("history") or {}).get("messages") or []] == ["DEV-B-API-HISTORY"]
              and st_init2 == 200 and init_l.get("history_device_id") == "local"
              and [m.get("text") for m in (init_l.get("history") or {}).get("messages") or []] == ["LOCAL-API-HISTORY"],
              f"{init_b.get('history_device_id')} / {init_l.get('history_device_id')}")
        util.save_json(server.UI_STATE_PATH, {"active_device": "local"})

        state.reset_report()
        state.reset_history("dev-a")
        state.add_report_entry({"kind": "user", "text": "LOCAL-HTTP-REPORT", "device": "本机"})
        state.add_report_entry({"kind": "user", "text": "DEV-A-HTTP-REPORT", "device": "远程A",
                                "device_id": "dev-a"})
        sid_a_now = state.get_session_id("dev-a")
        sid_l_now = state.get_session_id()
        st_sum, sum_sess = req("GET", "/api/report/summary?scope=session&device_id=dev-a")
        st_md, md_text, _headers = req("GET", "/api/report?scope=session&device_id=dev-a&download=1", raw=True)
        st_sum_l, sum_sess_l = req("GET", "/api/report/summary?scope=session")
        with patch.object(report.probes, "probe_system_overview", return_value=stub_ov):
            st_md_l, md_text_l, _headers_l = req("GET", "/api/report?scope=session&download=1", raw=True)
        check("GET /api/report/summary 与 /api/report（scope=session&device_id=）按指定主机独立会话过滤",
              st_sum == 200 and sum_sess.get("entries_total") == 1 and sum_sess.get("session_id") == sid_a_now
              and st_md == 200 and "DEV-A-HTTP-REPORT" in md_text and "LOCAL-HTTP-REPORT" not in md_text
              and st_sum_l == 200 and sum_sess_l.get("entries_total") == 1
              and sum_sess_l.get("session_id") == sid_l_now
              and st_md_l == 200 and "LOCAL-HTTP-REPORT" in md_text_l and "DEV-A-HTTP-REPORT" not in md_text_l,
              f"sum={sum_sess} l={sum_sess_l} md={md_text[:120]}")
    finally:
        httpd.shutdown()
        httpd.server_close()

    print("== 6. 三端静态锚点：切换主机重载独立对话 / 新会话按当前主机重置 ==")
    agent_src = (ROOT / "app" / "agent.py").read_text(encoding="utf-8")
    server_src = (ROOT / "server.py").read_text(encoding="utf-8")
    web_src = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    tk_src = (ROOT / "app" / "desktop" / "controller.py").read_text(encoding="utf-8")
    from app.desktop import theme as desktop_theme  # noqa: E402
    check("Tk 调色板四套主题均包含对话恢复横幅使用的 blue_border 键，避免按主机恢复历史时 KeyError",
          all("blue_border" in p for p in [desktop_theme.DEFAULT_PALETTE] + list(desktop_theme.THEMES.values())))
    chat_cs = (ROOT / "windows_native" / "Chat.cs").read_text(encoding="utf-8")
    ops_cs = (ROOT / "windows_native" / "Operations.cs").read_text(encoding="utf-8")
    prog_cs = (ROOT / "windows_native" / "Program.cs").read_text(encoding="utf-8")
    dlg_cs = (ROOT / "windows_native" / "Dialogs.cs").read_text(encoding="utf-8")
    check("agent.py：按 device_id 读取 / 保存独立对话历史与 session_id，报告条目显式登记对应主机 session_id",
          not missing(agent_src, (
              'device_id = state.normalize_device_id((device or {}).get("id"))',
              "session_id = state.get_session_id(device_id)",
              "state.get_history(compact=True, device_id=device_id)",
              "state.set_history(history, device_id=device_id)",
              "fixes.create_fix_from_proposal(args, device=device)",
          )) and agent_src.count('"session_id": session_id') >= 3,
          str(missing(agent_src, ('session_id = state.get_session_id(device_id)',))))
    check("server.py：/api/chat/history?device_id=、/api/chat/reset(device_id)、/api/desktop/init 首屏历史、删除设备清理与报告会话",
          not missing(server_src, (
              'history_device = state.normalize_device_id((qs.get("device_id") or ["local"])[0])',
              "state.get_display_history(limit_n, device_id=history_device)",
              'reset_device = state.normalize_device_id(body.get("device_id"))',
              "state.reset_history(reset_device)",
              "state.remove_device_history(dev_id)",
              '"history_device_id": init_device',
              "state.get_display_history(200, device_id=init_device)",
              "summary_device = state.normalize_device_id(raw_summary_device) if raw_summary_device else \"\"",
              'md = report.build_report(scope="session", since=since, until=until, session_id=sid,',
              '"session_id": state.get_session_id(result["device"]["id"])',
          )), str(missing(server_src, ("state.reset_history(reset_device)",))))
    check("web/app.js：切换主机 loadChatHistory 重新加载独立对话、诊断中阻止切换、新会话与报告携带当前主机 device_id",
          not missing(web_src, (
              "async function loadChatHistory(deviceId)",
              "/api/chat/history?limit=200&device_id=",
              "if (state.busy && !opts.force)",
              "toast('当前正在诊断中，请先停止生成或等待完成后再切换主机');",
              "state.lastChatDevice = id;",
              "loadChatHistory(id);",
              "loadChatHistory('local');",
              "loadChatHistory(activeDeviceIdForApi())",
              "await api('/api/chat/reset', { method: 'POST', body: { device_id: did } });",
              "'&device_id=' + encodeURIComponent(activeDeviceIdForApi());",
              "api('/api/report/summary?' + qs + '&scope=session')",
          )), str(missing(web_src, ("async function loadChatHistory(deviceId)",))))
    check("Tk controller.py：set_active_device 切换后 reload_chat_history、诊断中阻止切换、新会话重置当前主机、报告按主机会话",
          not missing(tk_src, (
              "def reload_chat_history(self, device_id: str = \"\"):",
              "return state.get_display_history(200, device_id=did)",
              "self.reload_chat_history(device_id)",
              'show_toast(self.root, "当前正在诊断中，请先停止生成或等待完成后再切换主机", 3200)',
              'state.reset_history(target_id)',
              'report.report_summary(since, "", scope="session", device_id=cur_dev_id)',
              "want_id = payload_dev_id or None",
              'state.add_report_entry({"kind": "check", "result": result, "device": result["device"]["name"],',
          )), str(missing(tk_src, ("def reload_chat_history(self, device_id: str = \"\"):",))))
    check("原生 Chat.cs / Program.cs：LoadChatHistory 按 device_id 拉取历史、ShowChatHistory 清屏后按主机恢复、新会话带 device_id",
          not missing(chat_cs, (
              "private async Task LoadChatHistory(string deviceId)",
              '"api/chat/history?limit=200&device_id="+EscKey(did)',
              "private void ShowChatHistory(Dictionary<string,object> view)",
              'await backend.Post("api/chat/reset",J.Make("device_id",device));',
              "if(TargetId!=device){lastChatDevice=TargetId;Observe(LoadChatHistory(TargetId));}",
          )) and not missing(prog_cs, (
              'ShowChatHistory(J.Map(initial, "history")); lastChatDevice = TargetId;',
              "feed.ClearFeed(); welcome = false; welcomeView.Visible = false; feed.Visible = true; feed.BringToFront();",
          )), str(missing(chat_cs, ("private async Task LoadChatHistory(string deviceId)",))))
    check("原生 Operations.cs / Dialogs.cs：SelectDevice 阻止诊断中切换并重载该主机历史、设备失效回退本机重载、报告会话携带 device_id",
          not missing(ops_cs, (
              "if (changed && (chatBusy || checksRunning.Count > 0))",
              "if (changed) { lastChatDevice = id; ShowChatHistory(null); Observe(LoadChatHistory(id)); }",
              'if (activeLost && ready && !chatBusy && checksRunning.Count == 0) { lastChatDevice = "local"; ShowChatHistory(null); Observe(LoadChatHistory("local")); }',
              'if (scope == "current" || scope == "session") url += "&device_id=" + EscKey(TargetId);',
          )) and not missing(dlg_cs, (
              'string deviceQuery = "&device_id=" + EscKey(TargetId);',
              'backend.Get("api/report/summary?scope=session&since=" + EscKey(since) + deviceQuery)',
          )), str(missing(ops_cs, ("if (changed) { lastChatDevice = id; ShowChatHistory(null); Observe(LoadChatHistory(id)); }",))))

    print("== 7. C# 5 语法约束 / 禁用词 / 缺字字符 / 文件编码 ==")
    changed_cs = {"Chat.cs": chat_cs, "Operations.cs": ops_cs, "Program.cs": prog_cs, "Dialogs.cs": dlg_cs}
    cs_tokens = ('$"', "?.", "nameof(", "out var", "out _")
    bad_tokens = {}
    for name, src in changed_cs.items():
        hits = [t for t in cs_tokens if t in src]
        if hits:
            bad_tokens[name] = hits
    check("v3.0.54 改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）",
          not bad_tokens, str(bad_tokens))

    changed = (
        "version.json", "app/__init__.py", "tools/version_sync.py", "tools/build_native.py",
        "app/state.py", "app/agent.py", "app/fixes.py", "app/report.py", "app/maintenance.py",
        "server.py", "web/app.js", "app/desktop/controller.py", "app/desktop/theme.py",
        "windows_native/Chat.cs", "windows_native/Program.cs", "windows_native/Operations.cs",
        "windows_native/Dialogs.cs",
        "tests/v3054_test.py", "tests/v3053_test.py", "tests/v3052_test.py", "tests/v3051_test.py",
        "tests/v3050_test.py", "tests/v3049_test.py", "tests/v3048_test.py", "tests/v3047_test.py",
        "tests/v3046_test.py", "tests/v3045_test.py", "tests/v3044_test.py", "tests/v3043_test.py",
        "tests/v3042_test.py", "tests/webview2_test.py",
        "README.md", "dist/使用说明.txt", "HANDOFF_v3.0.54.md",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    bad = []
    for rel in changed:
        raw = (ROOT / rel).read_bytes()
        text = raw.decode("utf-8-sig")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs):
            bad.append(rel)
    check("v3.0.54 改动文件无禁用词与缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）",
          not bad, str(bad))

    crlf_docs = ("README.md", "dist/使用说明.txt", "HANDOFF_v3.0.54.md")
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
    check("v3.0.54 改动源码 / 测试 UTF-8 无 BOM + LF，README / 使用说明 / HANDOFF 无 BOM + CRLF，build_native.py BOM + CRLF",
          not enc_bad, str(enc_bad))

    print(f"\nv3.0.54 测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
