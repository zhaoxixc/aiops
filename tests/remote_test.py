"""远程协助端到端测试：本机同时扮演「主控端服务」与「对方电脑（协助端脚本）」。

覆盖：添加设备（配对码校验）→ 在线探测 → 远程一键体检 → 远程对话排查(SSE+方案绑定远程设备)
      → 批准远程执行 → 自动备份 → 远程一键还原 → 远程命令行 → 报告 → 协助脚本下载
      → 协助端离线探测 → 断开 / 重连（协助端重启后）→ 删除设备记录。

用法: python tests/remote_test.py
"""
import http.client
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
# 测试进程与 server 子进程必须共用同一数据目录（v2 协议按稳定 client_id 记录配对状态）
TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_remote_test_"))
os.environ["ITEXE_DATA_DIR"] = str(TEST_DATA_DIR)
from app import remote  # noqa: E402
APP_PORT = 8806
MOCK_PORT = 8809
AGENT_PORT = 28876
AGENT_CODE = "TEST-CODE-2677"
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


def req(method, path, body=None, timeout=120, raw=False):
    data = json.dumps(body or {}).encode("utf-8") if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers={"Content-Type": "application/json"} if data else {})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            content = resp.read()
            if raw:
                return resp.status, content, dict(resp.headers)
            text = content.decode("utf-8", "replace")
            try:
                return resp.status, json.loads(text)
            except Exception:
                return resp.status, text
    except urllib.error.HTTPError as e:
        content = e.read()
        if raw:
            return e.code, content, dict(e.headers)
        text = content.decode("utf-8", "replace")
        try:
            return e.code, json.loads(text)
        except Exception:
            return e.code, text


def read_agent_log(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def main():
    data_dir = TEST_DATA_DIR
    agent_log = data_dir / "agent_out.log"
    env = dict(os.environ)
    env.update({"ITEXE_DATA_DIR": str(data_dir), "ITEXE_NO_ELEVATE": "1", "PYTHONIOENCODING": "utf-8",
                "ITEXE_AGENT_TEST_AUTO_PAIR": "1", "LOCALAPPDATA": str(data_dir / "localappdata")})
    procs = []
    agent = None
    log_handle = None
    try:
        mock = subprocess.Popen([sys.executable, str(ROOT / "tests" / "mock_llm.py"), str(MOCK_PORT)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, env=env)
        procs.append(mock)
        app = subprocess.Popen([sys.executable, str(ROOT / "server.py"), "--no-browser", "--port", str(APP_PORT)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, env=env)
        procs.append(app)
        agent_cmd = [r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                     "-File", str(ROOT / "remote_agent" / "pc_remote_agent.ps1"),
                     "-Port", str(AGENT_PORT), "-Code", AGENT_CODE, "-NoElevate"]
        log_handle = open(agent_log, "wb")

        def spawn_agent():
            p = subprocess.Popen(agent_cmd, stdout=log_handle, stderr=subprocess.STDOUT, env=env)
            procs.append(p)
            assert wait_port(AGENT_PORT), "远程协助端重启失败：" + read_agent_log(agent_log)[-400:]
            return p

        agent = spawn_agent()
        assert wait_port(MOCK_PORT), "mock llm 启动失败"
        assert wait_port(APP_PORT), "app server 启动失败"
        assert wait_port(AGENT_PORT), "远程协助端启动失败：" + read_agent_log(agent_log)[-400:]

        print("== 0. 已移除 run_tool（内嵌 Windows 初始化工具）==")
        probe_dev = {"host": "127.0.0.1", "port": AGENT_PORT, "code": AGENT_CODE}
        remote.ensure_paired(probe_dev, pair_timeout=10)
        rt_ok = False
        try:
            remote.rpc(probe_dev, "run_tool", {"files": [], "command": ["cmd.exe"], "stdin": "", "timeout": 5}, timeout=15)
        except remote.RemoteError as exc:
            rt_ok = "未知方法" in str(exc)
        check("PowerShell 协助端不再提供 run_tool 方法（返回未知方法），remote 模块不再暴露 run_tool_remote",
              rt_ok and not hasattr(remote, "run_tool_remote"), str(rt_ok))

        print("== 1. 设备列表与配对码校验 ==")
        st, r = req("GET", "/api/devices")
        check("初始设备列表为空", st == 200 and r.get("ok") and r.get("devices") == [])
        st, r = req("POST", "/api/devices", {"host": f"127.0.0.1:{AGENT_PORT}", "code": "WRONG-CODE-9999"})
        check("错误配对码被拒绝", st == 400 and r.get("ok") is False and "配对码" in r.get("error", ""), str(r))

        print("== 2. 添加远程设备 ==")
        st, r = req("POST", "/api/devices", {"host": f"127.0.0.1:{AGENT_PORT}", "code": AGENT_CODE, "name": "远程测试机"})
        dev = r.get("device") or {}
        check("POST /api/devices 成功", st == 200 and r.get("ok") and dev.get("name") == "远程测试机", str(r))
        check("设备信息完整且不泄露配对码",
              dev.get("host") == "127.0.0.1" and int(dev.get("port") or 0) == AGENT_PORT
              and (dev.get("hostname") or "").lower() == socket.gethostname().lower() and dev.get("online") is True
              and "code" not in dev and bool(dev.get("os")),
              str(dev))
        dev_id = dev["id"]
        st, r = req("GET", "/api/devices?ping=1")
        d0 = (r.get("devices") or [{}])[0]
        check("GET /api/devices?ping=1 在线", st == 200 and d0.get("online") is True and d0.get("busy") is False, str(d0))
        check("设备记录与列表带配对码来源（PowerShell 协助脚本指定非 MAC 码 → code_type=random）+ 分组字段",
              dev.get("code_type") == "random" and "code_mac" in dev and "group_id" in dev
              and d0.get("code_type") == "random" and isinstance(r.get("groups"), list),
              f"{dev} / groups={r.get('groups')}")

        print("== 2.1 设备分组（创建 / 重命名 / 删除 / 设备加入移出）==")
        st, r = req("POST", "/api/groups", {"name": "研发部"})
        g1 = r.get("group") or {}
        check("POST /api/groups 创建分组", st == 200 and r.get("ok") and g1.get("name") == "研发部" and bool(g1.get("id")), str(r))
        st, r = req("POST", "/api/groups", {"name": "运维组"})
        g2 = r.get("group") or {}
        check("创建第二个分组", st == 200 and r.get("ok") and g2.get("name") == "运维组", str(r))
        st, r = req("POST", "/api/groups", {"name": "研发部"})
        check("同名分组被拒绝（400）", st == 400 and r.get("ok") is False and "已存在" in r.get("error", ""), str(r))
        st, r = req("POST", "/api/groups", {"name": "未分组"})
        check("保留名称「未分组」被拒绝（400）", st == 400 and "未分组" in r.get("error", ""), str(r))
        st, r = req("POST", "/api/groups", {"name": "   "})
        check("空分组名被拒绝（400）", st == 400 and "不能为空" in r.get("error", ""), str(r))
        st, r = req("POST", f"/api/groups/{g1['id']}/rename", {"name": "运维组"})
        check("重命名为已存在的分组名被拒绝（400）", st == 400 and "已存在" in r.get("error", ""), str(r))
        st, r = req("POST", f"/api/groups/{g1['id']}/rename", {"name": "研发一组"})
        check("POST /api/groups/<id>/rename 重命名成功",
              st == 200 and (r.get("group") or {}).get("name") == "研发一组", str(r))
        st, r = req("POST", f"/api/devices/{dev_id}/group", {"group_id": g1["id"]})
        check("POST /api/devices/<id>/group 把设备加入分组",
              st == 200 and (r.get("device") or {}).get("group_id") == g1["id"]
              and (r.get("device") or {}).get("group_name") == "研发一组", str(r))
        st, r = req("GET", "/api/devices")
        d1 = (r.get("devices") or [{}])[0]
        gnames = sorted(g.get("name") for g in (r.get("groups") or []))
        check("GET /api/devices 返回分组列表与设备所属分组",
              st == 200 and d1.get("group_id") == g1["id"] and d1.get("group_name") == "研发一组"
              and gnames == sorted(["研发一组", "运维组"]), f"{d1} groups={gnames}")
        st, r = req("POST", f"/api/devices/{dev_id}/group", {"group_id": ""})
        check("group_id 为空字符串：设备移出到「未分组」", st == 200 and (r.get("device") or {}).get("group_id") == "")
        st, r = req("POST", f"/api/devices/{dev_id}/group", {"group_id": "grp-not-exist"})
        check("加入不存在的分组返回 400", st == 400 and "分组不存在" in r.get("error", ""), str(r))
        st, r = req("POST", "/api/devices/dev-not-exist/group", {"group_id": g1["id"]})
        check("给不存在的设备分组返回 404", st == 404 and r.get("ok") is False, str(r))
        st, r = req("POST", f"/api/devices/{dev_id}/group", {"group_id": g1["id"]})
        st, r = req("DELETE", f"/api/groups/{g2['id']}")
        check("DELETE /api/groups/<id> 删除空分组", st == 200 and r.get("ok") is True, str(r))
        st, r = req("DELETE", f"/api/groups/{g1['id']}")
        check("DELETE /api/groups/<id> 删除有设备的分组成功", st == 200 and r.get("ok") is True, str(r))
        st, r = req("GET", "/api/devices")
        d_after = next((x for x in (r.get("devices") or []) if x.get("id") == dev_id), {})
        check("删除分组后设备保留并自动移到「未分组」",
              d_after.get("id") == dev_id and d_after.get("name") == "远程测试机"
              and d_after.get("group_id") == "" and d_after.get("group_name") == ""
              and (r.get("groups") or []) == [], str(d_after))
        st, r = req("DELETE", f"/api/groups/{g1['id']}")
        check("重复删除分组返回 404", st == 404 and r.get("ok") is False, str(r))
        st, r = req("POST", "/api/groups/grp-not-exist/rename", {"name": "新名字"})
        check("重命名不存在的分组返回 404", st == 404 and r.get("ok") is False, str(r))

        print("== 2.2 PowerShell 协助脚本默认配对码（本机 IP 对应网卡 MAC）==")
        mac_log = data_dir / "agent_mac_out.log"
        mac_port = AGENT_PORT + 1
        mac_cmd = [r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                   "-File", str(ROOT / "remote_agent" / "pc_remote_agent.ps1"), "-Port", str(mac_port), "-NoElevate"]
        mac_handle = open(mac_log, "wb")
        mac_proc = subprocess.Popen(mac_cmd, stdout=mac_handle, stderr=subprocess.STDOUT, env=env)
        procs.append(mac_proc)
        try:
            mac_ready = wait_port(mac_port)
            mac_text = ""
            mac_code = ""
            for _ in range(30):
                time.sleep(0.2)
                mac_text = read_agent_log(mac_log)
                mm = re.search(r"配\s*对\s*码：\s*([0-9A-Za-z-]{13,17})", mac_text)
                if mm:
                    mac_code = mm.group(1)
                    break
            check("PowerShell 协助脚本不带 -Code 时默认使用主 IP 对应网卡 MAC 地址作为配对码（横幅提示此配对码是对应的MAC地址）",
                  mac_ready and bool(re.fullmatch(r"[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}", mac_code))
                  and "此配对码是对应的MAC地址" in mac_text, f"code={mac_code!r} len={len(mac_text)}")
            mac_dev = {"host": "127.0.0.1", "port": mac_port, "code": mac_code}
            remote.ensure_paired(mac_dev, pair_timeout=10)
            mac_ping = remote.ping(mac_dev)
            mac_info = remote.fetch_info(mac_dev)
            norm_mac = re.sub(r"[^0-9A-Fa-f]", "", str(mac_ping.get("mac") or "")).upper()
            check("PowerShell 协助端 ping/info 返回 code_type=mac 与网卡 MAC，且配对码等于 MAC 去掉分隔符",
                  mac_ping.get("code_type") == "mac" and len(norm_mac) == 12
                  and mac_code.replace("-", "") == norm_mac and mac_info.get("code_type") == "mac"
                  and mac_info.get("mac") == mac_ping.get("mac"),
                  f"ping={mac_ping} info={mac_info}")
        finally:
            try:
                mac_proc.kill()
                mac_proc.wait(timeout=5)
            except Exception:
                pass
            try:
                mac_handle.close()
            except Exception:
                pass

        print("== 3. 模型配置（mock）==")
        cfg = {"llm": {"base_url": f"http://127.0.0.1:{MOCK_PORT}/v1", "api_key": "", "model": "mock-model",
                       "temperature": 0.1, "max_tokens": 1024, "timeout": 60}}
        st, r = req("PUT", "/api/config", cfg)
        check("PUT /api/config", st == 200 and r.get("ok"))

        print("== 4. 远程一键体检 ==")
        t0 = time.time()
        st, r = req("POST", "/api/checks/overview/run", {"device_id": dev_id})
        res = r.get("result") or {}
        check(f"远程体检完成（{time.time() - t0:.1f}s）",
              st == 200 and r.get("ok") and res.get("score") is not None and len(res.get("evidence", [])) >= 3, str(r)[:300])
        check("体检结果标记为远程设备",
              (res.get("device") or {}).get("remote") is True and (res.get("device") or {}).get("name") == "远程测试机",
              str(res.get("device")))
        log_text = read_agent_log(agent_log)
        check("协助端日志出现只读探测记录", "只读探测完成" in log_text, log_text[-200:])

        print("== 4.1 远程「收集主机信息」：在目标电脑采集、保存到管理端电脑 ==")
        t1 = time.time()
        st, r = req("POST", "/api/checks/host_info/run", {"device_id": dev_id}, timeout=240)
        hres = r.get("result") or {}
        hpath = Path(str(hres.get("saved_path") or ""))
        hev = {row.get("item"): row.get("value") for row in hres.get("evidence", [])}
        htxt = hpath.read_text(encoding="utf-8-sig") if hpath.is_file() else ""
        check(f"远程收集主机信息完成（{time.time() - t1:.1f}s）：报告保存到管理端 data\\hostinfo 而非目标电脑桌面",
              st == 200 and r.get("ok") and hres.get("module") == "host_info" and hres.get("score") == 100
              and hpath.is_file() and hpath.parent == data_dir / "hostinfo"
              and hpath.name.startswith("主机信息_远程测试机_")
              and hpath.read_bytes()[:3] == b"\xef\xbb\xbf"
              and "主机信息收集报告" in htxt and "报告结束" in htxt
              and hev.get("保存位置（管理端）") == str(hpath) and bool(hev.get("计算机名"))
              and (hres.get("device") or {}).get("remote") is True
              and (hres.get("device") or {}).get("name") == "远程测试机",
              f"st={st} res={str(hres)[:240]} path={hpath}")
        hostinfo_saved = str(hpath)

        print("== 5. 远程对话排查（SSE + 工具调用 + 远程方案）==")
        conn = http.client.HTTPConnection("127.0.0.1", APP_PORT, timeout=180)
        conn.request("POST", "/api/chat",
                     body=json.dumps({"text": "电脑没声音了，帮我看看", "images": [], "device_id": dev_id}).encode("utf-8"),
                     headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        check("POST /api/chat 返回事件流", resp.status == 200 and "text/event-stream" in (resp.getheader("Content-Type") or ""))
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
        final = next((e for e in events if e.get("type") == "final"), None)
        check("事件含 tool_start/tool_end/proposal/final/done",
              "tool_start" in types and "tool_end" in types and "proposal" in types and "final" in types and types[-1] == "done",
              str(types))
        check("最终回答含 Markdown 表格", final and "| --- |" in final.get("content", ""))
        _, r = req("GET", "/api/fixes")
        fixes_list = r.get("fixes", [])
        check("生成的方案绑定到远程设备",
              len(fixes_list) == 1 and fixes_list[0].get("device_id") == dev_id and fixes_list[0].get("device_name") == "远程测试机",
              str(fixes_list)[:300])
        fix_id = fixes_list[0]["id"]

        print("== 6. 批准并在远程执行 ==")
        st, r = req("POST", f"/api/fixes/{fix_id}/approve")
        check("approve 成功", st == 200 and r.get("ok"), str(r))
        done = None
        for _ in range(120):
            time.sleep(0.5)
            _, r = req("GET", "/api/fixes")
            f = next((x for x in r.get("fixes", []) if x["id"] == fix_id), None)
            if f and f.get("status") in ("done", "failed"):
                done = f
                break
        check("远程执行完成且退出码 0", done and done["status"] == "done" and done.get("exit_code") == 0, str(done)[:300] if done else "timeout")
        check("远程执行输出正确", "hello from pc-troubleshoot-assistant" in (done.get("stdout") or ""))
        backup_dir = data_dir / "backups" / fix_id
        check("执行前快照已生成（方案 + 机器信息 + 远程设备状态清单）",
              backup_dir.is_dir() and (backup_dir / "devices_snapshot.json").exists() and (backup_dir / "fix.json").exists())
        check("协助端日志出现修改脚本执行记录", "执行修改脚本结束：退出码 0" in read_agent_log(agent_log))

        print("== 7. 远程一键还原 ==")
        st, r = req("POST", f"/api/fixes/{fix_id}/rollback")
        check("rollback 成功", st == 200 and r.get("ok"), str(r))
        rolled = None
        for _ in range(60):
            time.sleep(0.5)
            _, r = req("GET", "/api/fixes")
            f = next((x for x in r.get("fixes", []) if x["id"] == fix_id), None)
            if f and f.get("rollback_status") in ("done", "failed"):
                rolled = f
                break
        check("远程还原完成", rolled and rolled.get("rollback_status") == "done" and "rollback executed" in (rolled.get("rollback_stdout") or ""),
              str(rolled)[:300] if rolled else "timeout")

        print("== 8. 远程手动命令行 ==")
        st, r = req("POST", "/api/command", {"command": "Write-Output 'remote-cmd-ok 中文'", "device_id": dev_id})
        check("远程命令执行并返回输出", st == 200 and r.get("ok") and r.get("exit_code") == 0
              and "remote-cmd-ok 中文" in (r.get("stdout") or "") and (r.get("device") or {}).get("remote") is True, str(r)[:300])

        print("== 9. 导出报告 & 协助脚本下载 ==")
        st, md = req("GET", "/api/report")
        check("报告包含远程设备与执行设备信息",
              st == 200 and "远程设备：远程测试机" in md and "远程 · 远程测试机" in md and "远程 远程测试机" in md)
        check("报告包含「收集主机信息」体检结果及管理端保存路径",
              "收集主机信息" in md and "主机信息文件（管理端）" in md and hostinfo_saved in md)
        st, content, headers = req("GET", "/api/remote/script", raw=True)
        ok_zip = st == 200 and content[:2] == b"PK"
        names = []
        if ok_zip:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                names = zf.namelist()
        check("GET /api/remote/script 返回 zip（含启动脚本/ps1/说明）",
              ok_zip and any(n.endswith(".ps1") for n in names) and any(n.endswith(".cmd") for n in names), str(names))
        st, content, headers = req("GET", "/api/remote/script.ps1", raw=True)
        check("GET /api/remote/script.ps1 返回带 BOM 的 UTF-8 脚本（已移除 run_tool）",
              st == 200 and content[:3] == b"\xef\xbb\xbf" and b"run_tool" not in content)

        print("== 9.1 远程审计日志 / 维护统计与清理预览 / 新会话保留报告 ==")
        st, r = req("GET", "/api/remote/audit?limit=200")
        entries = r.get("entries") or []
        check("GET /api/remote/audit 返回远程操作审计记录（含 remote_call / pair_result 与日志路径）",
              st == 200 and r.get("ok") and len(entries) >= 1 and bool(r.get("path"))
              and any(e.get("event") == "remote_call" for e in entries)
              and all(e.get("time") and e.get("event") for e in entries), str(r)[:200])
        st, r_ev = req("GET", "/api/remote/audit?event=remote_call&device_id=" + dev_id + "&limit=20")
        check("GET /api/remote/audit 支持按事件类型与设备筛选",
              st == 200 and len(r_ev.get("entries") or []) >= 1
              and all(e.get("event") == "remote_call" and e.get("device_id") == dev_id for e in r_ev.get("entries") or []),
              str(r_ev)[:200])
        st, r = req("DELETE", "/api/remote/audit")
        st2, r_after = req("GET", "/api/remote/audit?limit=20")
        check("DELETE /api/remote/audit 清空审计日志", st == 200 and r.get("ok") and int(r.get("removed") or 0) >= 1
              and st2 == 200 and r_after.get("entries") == [], str(r))

        st, r = req("GET", "/api/maintenance")
        stats = r.get("stats") or {}
        check("GET /api/maintenance 返回完整占用分类（总量/主体数据/备份/临时/截图/主机信息/日志）",
              st == 200 and r.get("ok") and isinstance(stats.get("total"), dict)
              and isinstance(stats.get("records"), dict)
              and "history" in (stats.get("records") or {}) and "report" in (stats.get("records") or {})
              and all(k in stats for k in ("backups", "tmp", "screenshots", "hostinfo", "logs")),
              str(list(stats.keys())))
        st, r = req("POST", "/api/maintenance/preview", {"targets": ["backups"], "keep_days": 90, "keep_latest": 50})
        pv = (r.get("preview") or {}).get("actions", {}).get("backups") or {}
        check("POST /api/maintenance/preview 返回清理前预览（旧备份候选数量/释放空间，不执行删除）",
              st == 200 and r.get("ok") and "removed" in pv and "freed" in pv and "skipped" in pv, str(r)[:200])
        st, r = req("POST", "/api/maintenance/preview", {"targets": ["tmp", "screenshots", "logs"]})
        pacts = (r.get("preview") or {}).get("actions") or {}
        check("POST /api/maintenance/preview 支持临时/截图/日志清理预览",
              st == 200 and all(k in pacts for k in ("tmp", "screenshots", "logs")), str(pacts)[:200])

        report_file = data_dir / "report.json"
        before_report_count = len(json.loads(report_file.read_text(encoding="utf-8")))
        st, r = req("POST", "/api/chat/reset", {})
        after_reports = json.loads(report_file.read_text(encoding="utf-8"))
        check("POST /api/chat/reset（新会话）清空历史但保留累计导出报告记录",
              st == 200 and r.get("ok") and r.get("report_kept") is True
              and before_report_count > 0 and len(after_reports) == before_report_count
              and json.loads((data_dir / "history.json").read_text(encoding="utf-8")) == [],
              f"before={before_report_count} after={len(after_reports)}")
        st, r = req("POST", "/api/report/clear", {})
        after_clear = json.loads(report_file.read_text(encoding="utf-8"))
        check("POST /api/report/clear 单独清理累计报告记录并返回移除数量",
              st == 200 and r.get("ok") and r.get("removed") == before_report_count and after_clear == [],
              str(r))

        print("== 10. 离线探测 / 断开重连与删除设备 ==")
        agent.kill()
        try:
            agent.wait(timeout=5)
        except Exception:
            pass
        time.sleep(4.2)  # 超过在线探测缓存 TTL
        st, r = req("GET", "/api/devices?ping=1")
        d0 = (r.get("devices") or [{}])[0]
        check("协助端关闭后探测为离线", st == 200 and d0.get("online") is False, str(d0))
        st, r = req("POST", "/api/checks/overview/run", {"device_id": dev_id})
        check("离线设备仍可体检但返回失败提示（不崩溃）", st == 200 and r.get("ok") is True, str(r)[:200])
        st, r = req("POST", f"/api/devices/{dev_id}/disconnect", {})
        check("POST /api/devices/<id>/disconnect 标记「已断开」",
              st == 200 and r.get("ok") is True and (r.get("device") or {}).get("disconnected") is True
              and (r.get("device") or {}).get("online") is False, str(r)[:200])
        st, r = req("POST", f"/api/devices/{dev_id}/reconnect", {})
        check("协助端离线时重连返回 400 错误", st == 400 and r.get("ok") is False and bool(r.get("error")), str(r)[:200])
        agent = spawn_agent()
        st, r = req("POST", f"/api/devices/{dev_id}/reconnect", {})
        check("协助端重新打开后 POST /api/devices/<id>/reconnect 重连成功（恢复在线、清除已断开）",
              st == 200 and r.get("ok") is True and (r.get("device") or {}).get("online") is True
              and (r.get("device") or {}).get("disconnected") is False, str(r)[:240])
        st, r = req("GET", "/api/devices?ping=1")
        d0 = next((x for x in (r.get("devices") or []) if x.get("id") == dev_id), {})
        check("重连后设备列表显示在线且非断开", d0.get("online") is True and d0.get("disconnected") is False, str(d0)[:200])
        st, r = req("DELETE", f"/api/devices/{dev_id}")
        check("DELETE 删除设备记录", st == 200 and r.get("ok") is True)
        st, r = req("GET", "/api/devices")
        check("设备列表已清空", st == 200 and r.get("devices") == [])
        st, r = req("POST", "/api/chat", {"text": "hi", "device_id": dev_id})
        check("向已删除设备发对话返回 400 提示", st == 400 and "不存在" in r.get("error", ""), str(r))

        print(f"\n远程协助测试全部通过：{passed} 项检查 ✅")
    finally:
        if log_handle:
            try:
                log_handle.close()
            except Exception:
                pass
        for p in procs:
            try:
                p.terminate()
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        if not os.environ.get("ITEXE_KEEP_TEST_DATA"):
            shutil.rmtree(data_dir, ignore_errors=True)
        else:
            print("测试数据目录保留：", data_dir)


if __name__ == "__main__":
    main()
