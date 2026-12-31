"""端到端冒烟测试：mock 模型 + 临时数据目录，完整走一遍
配置 → 体检 → 对话排查(SSE + 工具调用 + 方案生成) → 批准执行 → 一键还原 → 导出报告。

用法: python tests/smoke_test.py
"""
import base64
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_PORT = 8795
MOCK_PORT = 8799
BASE = f"http://127.0.0.1:{APP_PORT}"

passed = 0


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        print(f"  [FAIL] {name} {extra}")
        raise SystemExit(1)


def wait_port(port, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.25)
    return False


def req(method, path, body=None, timeout=120):
    data = json.dumps(body or {}).encode("utf-8") if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw


def main():
    data_dir = Path(tempfile.mkdtemp(prefix="itexe_test_"))
    env = dict(os.environ)
    env.update({"ITEXE_DATA_DIR": str(data_dir), "ITEXE_NO_ELEVATE": "1", "PYTHONIOENCODING": "utf-8"})
    procs = []
    try:
        mock = subprocess.Popen([sys.executable, str(ROOT / "tests" / "mock_llm.py"), str(MOCK_PORT)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, env=env)
        procs.append(mock)
        app = subprocess.Popen([sys.executable, str(ROOT / "server.py"), "--no-browser", "--port", str(APP_PORT)],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
        procs.append(app)
        assert wait_port(MOCK_PORT), "mock llm 启动失败"
        assert wait_port(APP_PORT), "app server 启动失败"

        print("== 1. 基础接口 ==")
        st, status = req("GET", "/api/status")
        check("GET /api/status", st == 200 and status.get("ok") and status.get("hostname"))
        st, html = req("GET", "/")
        check("GET / 首页 HTML（含「添加文件」按钮与图片/文档粘贴提示）",
              st == 200 and "Windows AI助手" in html and "添加文件" in html and "图片、文档" in html
              and "添加截图" not in html)
        st, mods = req("GET", "/api/checks")
        check("GET /api/checks 10 个模块（含「收集主机信息」）",
              len(mods.get("modules", [])) == 10
              and any(m.get("id") == "host_info" and m.get("name") == "收集主机信息" for m in mods.get("modules", [])))
        sample_b64 = base64.b64encode("冒烟测试文档内容 SMOKE-DOC".encode("utf-8")).decode("ascii")
        st, pr = req("POST", "/api/attachment/parse",
                     {"name": "冒烟说明.txt", "data": "data:text/plain;base64," + sample_b64})
        doc_parsed = pr.get("document") or {}
        check("POST /api/attachment/parse 解析上传文档（txt/base64 → 提取文本与元信息）",
              st == 200 and pr.get("ok") is True and doc_parsed.get("kind") == "document"
              and doc_parsed.get("name") == "冒烟说明.txt" and "SMOKE-DOC" in (doc_parsed.get("text") or ""),
              str(pr)[:200])
        old_b64 = base64.b64encode(b"legacy-doc-bytes").decode("ascii")
        st, pr_bad = req("POST", "/api/attachment/parse", {"name": "旧文档.doc", "data": old_b64})
        check("POST /api/attachment/parse 拒绝旧版 .doc 并返回中文提示",
              st == 400 and pr_bad.get("ok") is False and "旧版 Office" in (pr_bad.get("error") or ""),
              str(pr_bad)[:200])

        print("== 2. 模型配置 ==")
        cfg = {"llm": {"base_url": f"http://127.0.0.1:{MOCK_PORT}/v1", "api_key": "", "model": "mock-model",
                       "temperature": 0.1, "max_tokens": 1024, "timeout": 60,
                       "context_window": 450000, "reasoning_effort": "high", "max_rounds": 30,
                       "user_agent": "SmokeTestBot/1.0"}}
        st, r = req("PUT", "/api/config", cfg)
        saved_llm = (r.get("config") or {}).get("llm") or {}
        check("PUT /api/config（含最大上下文 450000、推理强度 high、最大分析轮数 30、User-Agent）",
              st == 200 and r.get("ok") and saved_llm.get("model") == "mock-model"
              and saved_llm.get("context_window") == 450000 and saved_llm.get("reasoning_effort") == "high"
              and saved_llm.get("max_rounds") == 30 and saved_llm.get("user_agent") == "SmokeTestBot/1.0",
              str(saved_llm)[:200])
        st, r = req("POST", "/api/config/test", cfg)
        check("POST /api/config/test", r.get("ok") is True and "正常" in r.get("reply", ""), str(r))
        st, status = req("GET", "/api/status")
        check("status 显示已配置模型", status.get("base_url_configured") is True and status.get("model") == "mock-model")

        print("== 3. 一键体检 ==")
        t0 = time.time()
        st, r = req("POST", "/api/checks/overview/run")
        res = r.get("result") or {}
        check(f"POST /api/checks/overview/run ({time.time() - t0:.1f}s)",
              st == 200 and r.get("ok") and res.get("score") is not None and len(res.get("findings", [])) >= 2,
              str(r)[:200])
        check("体检结果包含实测证据表格", len(res.get("evidence", [])) >= 3)
        t0 = time.time()
        st, r = req("POST", "/api/checks/host_info/run", timeout=180)
        hres = r.get("result") or {}
        saved = Path(str(hres.get("saved_path") or ""))
        check(f"POST /api/checks/host_info/run ({time.time() - t0:.1f}s)：主机信息保存到管理端 data\\hostinfo 并显示路径",
              st == 200 and r.get("ok") and hres.get("module") == "host_info"
              and hres.get("saved_path") and saved.is_file()
              and saved.parent == data_dir / "hostinfo"
              and saved.read_bytes()[:3] == b"\xef\xbb\xbf"
              and "主机信息收集报告" in saved.read_text(encoding="utf-8-sig")
              and any(row.get("item") == "保存位置（管理端）" and str(saved) == row.get("value")
                      for row in hres.get("evidence", []))
              and any("保存位置" in (f.get("detail") or "") and str(saved) in (f.get("detail") or "")
                      for f in hres.get("findings", [])),
              str(r)[:300])

        print("== 4. 对话排查（SSE + 工具调用 + 方案生成）==")
        conn = http.client.HTTPConnection("127.0.0.1", APP_PORT, timeout=180)
        conn.request("POST", "/api/chat",
                     body=json.dumps({"text": "电脑突然没声音了，帮我看看", "images": []}).encode("utf-8"),
                     headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        check("POST /api/chat 返回 200 事件流", resp.status == 200 and "text/event-stream" in (resp.getheader("Content-Type") or ""))
        events = []
        for raw_line in resp:
            line = raw_line.decode("utf-8", "replace").strip()
            if line.startswith("data:"):
                try:
                    events.append(json.loads(line[5:].strip()))
                except Exception:
                    pass
        resp.close()
        conn.close()
        types = [e.get("type") for e in events]
        check("收到 tool_start / tool_end", "tool_start" in types and "tool_end" in types, str(types))
        check("收到流式正文增量 assistant_delta（多段）", types.count("assistant_delta") >= 5, str(types.count("assistant_delta")))
        check("收到流式思考增量 reasoning_delta", types.count("reasoning_delta") >= 2, str(types.count("reasoning_delta")))
        streamed = "".join(e.get("text") or "" for e in events if e.get("type") == "assistant_delta")
        check("收到 proposal 事件", "proposal" in types, str(types))
        final = next((e for e in events if e.get("type") == "final"), None)
        check("收到 final 且含 Markdown 表格", final and "一句话结论" in final.get("content", "") and "| --- |" in final.get("content", ""))
        check("流式增量拼接结果与 final 正文一致", final is not None and streamed.strip() == (final.get("content") or ""),
              f"streamed={len(streamed)} final={len((final or {}).get('content') or '')}")
        check("流以 done 结束", types and types[-1] == "done", str(types[-3:]))

        print("== 5. 待确认方案 ==")
        st, r = req("GET", "/api/fixes")
        fixes = r.get("fixes", [])
        check("生成 1 条待确认方案", len(fixes) == 1 and fixes[0].get("status") == "pending", str(fixes)[:200])
        fix_id = fixes[0]["id"]
        check("方案含修改指令与还原说明", "hello from pc-troubleshoot-assistant" in fixes[0].get("commands", "") and fixes[0].get("rollback_instructions"))

        print("== 6. 批准并执行 ==")
        st, r = req("POST", f"/api/fixes/{fix_id}/approve")
        check("POST approve 成功", st == 200 and r.get("ok"), str(r))
        done = None
        for _ in range(80):
            time.sleep(0.5)
            _, r = req("GET", "/api/fixes")
            f = next((x for x in r.get("fixes", []) if x["id"] == fix_id), None)
            if f and f.get("status") in ("done", "failed"):
                done = f
                break
        check("方案执行完成且退出码 0", done and done["status"] == "done" and done.get("exit_code") == 0,
              str(done)[:300] if done else "timeout")
        check("执行输出正确", "hello from pc-troubleshoot-assistant" in (done.get("stdout") or ""))
        backup_dir = data_dir / "backups" / fix_id
        check("执行前快照已生成（方案 + 机器信息 + 设备状态清单）",
              backup_dir.is_dir() and (backup_dir / "fix.json").exists() and (backup_dir / "devices_snapshot.json").exists(),
              str(list(backup_dir.glob('*')) if backup_dir.exists() else 'no dir'))

        print("== 7. 一键还原 ==")
        st, r = req("POST", f"/api/fixes/{fix_id}/rollback")
        check("POST rollback 成功", st == 200 and r.get("ok"), str(r))
        rolled = None
        for _ in range(60):
            time.sleep(0.5)
            _, r = req("GET", "/api/fixes")
            f = next((x for x in r.get("fixes", []) if x["id"] == fix_id), None)
            if f and f.get("rollback_status") in ("done", "failed"):
                rolled = f
                break
        check("还原完成", rolled and rolled.get("rollback_status") == "done" and "rollback executed" in (rolled.get("rollback_stdout") or ""),
              str(rolled)[:300] if rolled else "timeout")

        print("== 8. 手动命令行 ==")
        st, r = req("POST", "/api/command", {"command": "Write-Output 'cmd-ok 中文测试'"})
        check("POST /api/command", st == 200 and r.get("ok") and r.get("exit_code") == 0 and "cmd-ok 中文测试" in r.get("stdout", ""), str(r)[:200])

        print("== 9. 导出报告 ==")
        st, md = req("GET", "/api/report")
        check("GET /api/report 含各章节", st == 200 and "电脑排障报告" in md and "一句话结论" in md and "测试修复方案" in md and "一键还原" not in md.split("## 二")[0],
              str(md)[:120])
        check("报告包含已还原状态与系统健康总览", "已还原" in md and "系统健康总览" in md)
        check("报告包含收集主机信息模块及管理端保存路径",
              "收集主机信息" in md and "主机信息文件（管理端）" in md and str(saved) in md
              and str(saved) != "")

        print("== 10. 新会话重置（保留累计报告）与报告清理 ==")
        st, r = req("POST", "/api/chat/reset")
        st_h, hist = req("GET", "/api/chat/history")
        st_md, r2 = req("GET", "/api/report")
        check("POST /api/chat/reset 清空当前对话但保留累计导出报告记录",
              st == 200 and r.get("ok") and st_h == 200 and hist.get("total") == 0
              and hist.get("messages") == [] and st_md == 200
              and "（暂无排查记录）" not in r2 and "测试修复方案" in r2)
        st, rc = req("POST", "/api/report/clear", {})
        st_md2, r3 = req("GET", "/api/report")
        check("POST /api/report/clear 单独清理累计报告记录后报告无排查记录",
              st == 200 and rc.get("removed", 0) > 0 and st_md2 == 200 and "（暂无排查记录）" in r3, str(rc)[:160])

        print(f"\n全部通过：{passed} 项检查 ✅")
    finally:
        for p in procs:
            try:
                p.terminate()
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        shutil.rmtree(data_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
