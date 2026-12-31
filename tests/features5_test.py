"""v3.0.58 功能增补回归测试（不涉及版本号变更）。

覆盖五项功能（后端 + Web / Tk / 原生三端）：
1. SSH 终端上传下载：scp 进度解析、进度字段（percent/transferred/total/speed/eta/current/files_done/files_total/resumable）、
   多文件上传失败后断点续传（跳过已完成文件）、下载失败后续传、取消后可续传、release 清理暂存/临时目录、
   /api/ssh/transfer/resume 校验；
2. 报告导出：诊断摘要首页（设备信息 / 主要问题 / 处理结果 / 证据索引 / 时间轴）、HTML / PDF 输出与 /api/report?format=、
   /api/report/filename?format= 扩展名；
3. AI 回答内联操作与证据卡片：answer_actions.build_actions（copy_command/open_path/view_image/recheck/quick_tool）、
   tool_evidence、agent SSE 扩展字段、/api/open-path 校验；
4. 对话分区与类型标签（用户 / 助手回答 / 工具步骤 / 证据卡片 / 截图 / 方案卡片）三端静态锚点；
5. 体检模块折叠为摘要列表 + 体检摘要卡：check_summary_card / summarize_checks / /api/checks/summary /
   POST /api/checks/{id}/run 的 summary_card / /api/ui-state 的 check_collapsed；三端静态锚点、C# 5 语法约束与编码检查。

用法: python tests/features5_test.py
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_features5_"))
REMOTE_ROOT = DATA_DIR / "fake_scp_root"
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"
os.environ["ITEXE_QUICK_TOOLS_DRY_RUN"] = "1"
os.environ["ITEXE_OPEN_PATH_DRY_RUN"] = "1"
os.environ["ITEXE_SSH_EXE"] = str(ROOT / "tests" / "fake_ssh.py")
os.environ["ITEXE_SCP_EXE"] = str(ROOT / "tests" / "fake_scp.py")
os.environ["ITEXE_FAKE_SCP_ROOT"] = str(REMOTE_ROOT)
os.environ["ITEXE_FAKE_SCP_HOME"] = str(REMOTE_ROOT / "home")
os.environ["ITEXE_FAKE_SCP_LOG"] = str(DATA_DIR / "scp_calls.jsonl")
for _k in ("ITEXE_FAKE_SCP_PASSWORD", "ITEXE_FAKE_SCP_HOSTKEY", "ITEXE_FAKE_SCP_SLEEP",
           "ITEXE_FAKE_SCP_FAIL", "ITEXE_FAKE_SCP_FAIL_AFTER", "ITEXE_FAKE_SCP_PROGRESS"):
    os.environ.pop(_k, None)
(REMOTE_ROOT / "home").mkdir(parents=True, exist_ok=True)

from app import answer_actions, checks, report as report_mod, ssh_terminal as st, state  # noqa: E402
import server  # noqa: E402

passed = 0
SCP_ENV_KEYS = ("ITEXE_FAKE_SCP_PASSWORD", "ITEXE_FAKE_SCP_HOSTKEY", "ITEXE_FAKE_SCP_SLEEP",
                "ITEXE_FAKE_SCP_FAIL", "ITEXE_FAKE_SCP_FAIL_AFTER", "ITEXE_FAKE_SCP_PROGRESS")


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


def set_scp_env(**kw):
    for k in SCP_ENV_KEYS:
        os.environ.pop(k, None)
    for k, v in kw.items():
        if v is not None:
            os.environ[k] = str(v)


def make_req(base):
    def req(method, path, body=None, timeout=90, raw=False):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        r = urllib.request.Request(base + path, data=data, method=method,
                                   headers={"Content-Type": "application/json"} if data is not None else {})
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                raw_bytes = resp.read()
                if raw:
                    return resp.status, raw_bytes, dict(resp.headers)
                content = raw_bytes.decode("utf-8", "replace")
                try:
                    return resp.status, json.loads(content)
                except Exception:  # noqa: BLE001
                    return resp.status, content
        except urllib.error.HTTPError as e:
            raw_bytes = e.read()
            if raw:
                return e.code, raw_bytes, dict(e.headers)
            content = raw_bytes.decode("utf-8", "replace")
            try:
                return e.code, json.loads(content)
            except Exception:  # noqa: BLE001
                return e.code, content
    return req


def wait_transfer(req, tid, timeout=30):
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        code, tr = req("GET", "/api/ssh/transfer/status?id=" + urllib.parse.quote(tid))
        if code != 200 or not isinstance(tr, dict) or not tr.get("ok"):
            return last
        last = tr.get("transfer") or {}
        if last.get("state") != "running":
            return last
        time.sleep(0.1)
    return last


def header_value(headers, name):
    for k, v in (headers or {}).items():
        if str(k).lower() == name.lower():
            return str(v)
    return ""


def main():
    global passed
    print("== 1. SSH 传输进度解析与续传单元测试 ==")
    p1 = st.parse_scp_progress_line("hello.bin   45%  512.0KB  1.2MB/s   00:12")
    p2 = st.parse_scp_progress_line("file.txt 100% 2.0MB 3.0MB/s 1:02:03")
    check("parse_scp_progress_line：解析 scp 进度行（名称 / 百分比 / 已传字节 / 速度 / ETA，支持 时:分:秒），非进度行返回 None",
          isinstance(p1, dict) and p1["name"] == "hello.bin" and p1["percent"] == 45
          and p1["bytes"] == int(512.0 * 1024) and p1["speed"] == int(1.2 * 1024 * 1024) and p1["eta"] == 12
          and isinstance(p2, dict) and p2["eta"] == 3723
          and p2["bytes"] == 2 * 1024 * 1024 and p2["speed"] == 3 * 1024 * 1024
          and st.parse_scp_progress_line("Permission denied, please try again.") is None
          and st.parse_scp_progress_line("") is None,
          f"p1={p1} p2={p2}")
    check("_fmt_transfer_bytes / _fmt_transfer_eta：字节数与剩余时间格式化（B / KB / MB 与 mm:ss / h:mm:ss）",
          st._fmt_transfer_bytes(512) == "512 B" and st._fmt_transfer_bytes(1536) == "1.5 KB"
          and st._fmt_transfer_bytes(5 * 1024 * 1024) == "5.0 MB"
          and st._fmt_transfer_eta(75) == "01:15" and st._fmt_transfer_eta(3723) == "1:02:03"
          and st._fmt_transfer_eta(None) == "",
          f"{st._fmt_transfer_bytes(1536)} {st._fmt_transfer_eta(75)}")

    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    req = make_req(base)
    trans_dir = DATA_DIR / "ssh_transfers"
    scp_log = DATA_DIR / "scp_calls.jsonl"
    try:
        print("== 2. SSH 上传下载进度显示与断点续传（HTTP + fake scp） ==")
        st_open, open_res = req("POST", "/api/ssh/open", {
            "host": "10.9.8.7", "user": "demo", "password": "pw123", "auth": "password", "trust_new": True})
        sid = ((open_res.get("session") or {}).get("id") or "") if isinstance(open_res, dict) else ""
        check("HTTP /api/ssh/open：建立测试 SSH 会话（fake ssh）", st_open == 200 and bool(sid), str(open_res)[:200])

        src_dir = DATA_DIR / "resume_src"
        src_dir.mkdir(parents=True, exist_ok=True)
        fa, fb, fc = src_dir / "a.txt", src_dir / "b.txt", src_dir / "c.txt"
        fa.write_text("alpha-content", encoding="utf-8")
        fb.write_text("beta-" * 400, encoding="utf-8")
        fc.write_text("gamma-" * 600, encoding="utf-8")
        total_size = sum(p.stat().st_size for p in (fa, fb, fc))

        set_scp_env(ITEXE_FAKE_SCP_PASSWORD="pw123", ITEXE_FAKE_SCP_PROGRESS="1", ITEXE_FAKE_SCP_FAIL_AFTER="1")
        st_up, up_res = req("POST", "/api/ssh/upload", {
            "id": sid, "paths": [str(fa), str(fb), str(fc)], "remote_dir": "/resume_up"})
        tid1 = ((up_res.get("transfer") or {}).get("id") or "") if isinstance(up_res, dict) else ""
        info1 = wait_transfer(req, tid1) if tid1 else {}
        prog1 = info1.get("progress") or {}
        progress_keys = {"percent", "transferred", "total", "speed", "eta", "current", "files_done",
                         "files_total", "resumable", "resumed_from", "resumed_files"}
        check("POST /api/ssh/upload（进度 + 失败保留续传）：多文件上传在第二个文件处失败后状态 error，"
              "返回 progress（含 percent/transferred/total/speed/eta/current/files_done/files_total/resumable）与 files_state，"
              "已完成 1 个文件且 resumable=True",
              st_up == 200 and info1.get("state") == "error" and info1.get("resumable") is True
              and prog1.get("resumable") is True and progress_keys <= set(prog1)
              and prog1.get("files_total") == 3 and prog1.get("files_done") == 1 and prog1.get("total") == total_size
              and float(prog1.get("percent") or 0) > 0 and int(prog1.get("transferred") or 0) >= fa.stat().st_size
              and isinstance(info1.get("files_state"), list) and len(info1["files_state"]) == 3
              and info1["files_state"][0].get("done") is True and info1["files_state"][1].get("done") is False
              and (REMOTE_ROOT / "resume_up" / "a.txt").is_file()
              and not (REMOTE_ROOT / "resume_up" / "b.txt").exists(),
              f"st={st_up} info={json.dumps(info1, ensure_ascii=False)[:600]}")

        calls_before = len(scp_log.read_text(encoding="utf-8").splitlines()) if scp_log.exists() else 0
        set_scp_env(ITEXE_FAKE_SCP_PASSWORD="pw123", ITEXE_FAKE_SCP_PROGRESS="1")
        st_res, res_res = req("POST", "/api/ssh/transfer/resume", {"id": tid1})
        tid2 = ((res_res.get("transfer") or {}).get("id") or "") if isinstance(res_res, dict) else ""
        info2 = wait_transfer(req, tid2) if tid2 else {}
        prog2 = info2.get("progress") or {}
        lines = [json.loads(ln) for ln in scp_log.read_text(encoding="utf-8").splitlines() if ln.strip()] \
            if scp_log.exists() else []
        resume_call = lines[-1] if len(lines) > calls_before else {}
        argv_text = " ".join(str(x) for x in (resume_call.get("argv") or []))
        check("POST /api/ssh/transfer/resume：上传续传生成新任务（resume_of=旧任务、resumed_files>=1），"
              "仅重传剩余文件（不重复上传已完成文件），完成后 100% 且 resumable=False",
              st_res == 200 and isinstance(res_res, dict) and res_res.get("ok") and bool(tid2) and tid2 != tid1
              and info2.get("state") == "done" and info2.get("resume_of") == tid1
              and int(prog2.get("resumed_files") or 0) >= 1 and float(prog2.get("percent") or 0) >= 100.0
              and info2.get("resumable") is False and prog2.get("resumable") is False
              and all((REMOTE_ROOT / "resume_up" / n).is_file() for n in ("a.txt", "b.txt", "c.txt"))
              and (REMOTE_ROOT / "resume_up" / "b.txt").read_text(encoding="utf-8") == fb.read_text(encoding="utf-8")
              and (REMOTE_ROOT / "resume_up" / "c.txt").read_text(encoding="utf-8") == fc.read_text(encoding="utf-8")
              and "b.txt" in argv_text and "c.txt" in argv_text and "a.txt" not in argv_text,
              f"st={st_res} res={str(res_res)[:160]} info2={json.dumps(info2, ensure_ascii=False)[:360]} argv={argv_text[:260]}")

        req("POST", "/api/ssh/transfer/release", {"id": tid1})
        req("POST", "/api/ssh/transfer/release", {"id": tid2})
        time.sleep(0.3)
        leftover_stage = sorted(p.name for p in trans_dir.glob("stage-*")) if trans_dir.exists() else []
        check("release 清理：续传完成后释放旧任务与新任务，不残留暂存目录",
              not leftover_stage, str(leftover_stage))

        c_bad1, bad1 = req("POST", "/api/ssh/transfer/resume", {})
        c_bad2, bad2 = req("POST", "/api/ssh/transfer/resume", {"id": "xfer-missing"})
        c_bad3, bad3 = req("POST", "/api/ssh/transfer/resume", {"id": tid1})
        c_bad4, bad4 = req("POST", "/api/ssh/transfer/resume", {"id": tid2})
        check("POST /api/ssh/transfer/resume 校验：缺少任务标识 / 任务不存在 / 已续传或已释放的旧任务 / 已完成任务均返回 400",
              c_bad1 == 400 and c_bad2 == 400 and c_bad3 == 400 and c_bad4 == 400
              and all(isinstance(x, dict) and not x.get("ok") for x in (bad1, bad2, bad3, bad4)),
              f"{c_bad1} {c_bad2} {c_bad3} {c_bad4} {bad1} {bad2} {bad3} {bad4}")

        # ---- 下载失败 -> 续传
        dl_remote = REMOTE_ROOT / "dl_resume"
        dl_remote.mkdir(parents=True, exist_ok=True)
        (dl_remote / "x.txt").write_text("x-content", encoding="utf-8")
        (dl_remote / "y.txt").write_text("y-content-2", encoding="utf-8")
        set_scp_env(ITEXE_FAKE_SCP_PASSWORD="pw123", ITEXE_FAKE_SCP_FAIL_AFTER="0")
        st_dl, dl_res = req("POST", "/api/ssh/download", {"id": sid, "remote_path": "/dl_resume"})
        dl_tid1 = ((dl_res.get("transfer") or {}).get("id") or "") if isinstance(dl_res, dict) else ""
        dl_info1 = wait_transfer(req, dl_tid1) if dl_tid1 else {}
        dl_prog1 = dl_info1.get("progress") or {}
        dl_dirs_before = sorted(p.name for p in trans_dir.glob("dl-*")) if trans_dir.exists() else []
        check("POST /api/ssh/download 失败保留续传：状态 error、resumable=True、progress.files_total>=1，未完成下载临时目录保留",
              st_dl == 200 and dl_info1.get("state") == "error" and dl_info1.get("resumable") is True
              and int(dl_prog1.get("files_total") or 0) >= 1 and len(dl_dirs_before) >= 1,
              f"{st_dl} {str(dl_res)[:160]} info={json.dumps(dl_info1, ensure_ascii=False)[:360]} dirs={dl_dirs_before}")

        set_scp_env(ITEXE_FAKE_SCP_PASSWORD="pw123")
        st_dr, dr_res = req("POST", "/api/ssh/transfer/resume", {"id": dl_tid1})
        dl_tid2 = ((dr_res.get("transfer") or {}).get("id") or "") if isinstance(dr_res, dict) else ""
        dl_info2 = wait_transfer(req, dl_tid2) if dl_tid2 else {}
        if dl_tid2:
            st_arc, arc_bytes, _hdr = req(
                "GET", "/api/ssh/transfer/archive?id=" + urllib.parse.quote(dl_tid2), raw=True, timeout=60)
        else:
            st_arc, arc_bytes = 0, b""
        zip_names = []
        if arc_bytes:
            try:
                with zipfile.ZipFile(io.BytesIO(arc_bytes)) as zf:
                    zip_names = sorted(zf.namelist())
            except Exception:  # noqa: BLE001
                zip_names = []
        check("POST /api/ssh/transfer/resume：下载续传在新临时目录重新拉取，完成后可经 ticket 下载 ZIP 且包含全部文件",
              st_dr == 200 and isinstance(dr_res, dict) and dr_res.get("ok") and bool(dl_tid2) and dl_tid2 != dl_tid1
              and dl_info2.get("state") == "done" and dl_info2.get("resume_of") == dl_tid1
              and dl_info2.get("resumable") is False and st_arc == 200 and arc_bytes[:2] == b"PK"
              and any(n.endswith("x.txt") for n in zip_names) and any(n.endswith("y.txt") for n in zip_names),
              f"{st_dr} {str(dr_res)[:160]} info2={json.dumps(dl_info2, ensure_ascii=False)[:300]} arc={st_arc} names={zip_names}")

        req("POST", "/api/ssh/transfer/release", {"id": dl_tid1})
        time.sleep(0.25)
        req("POST", "/api/ssh/transfer/release", {"id": dl_tid2})
        time.sleep(0.25)
        dl_dirs_after = sorted(p.name for p in trans_dir.glob("dl-*")) if trans_dir.exists() else []
        check("release 清理：释放下载续传的旧任务与新任务后，临时下载目录全部清理",
              not dl_dirs_after, str(dl_dirs_after))

        # ---- 取消后可续传
        set_scp_env(ITEXE_FAKE_SCP_PASSWORD="pw123", ITEXE_FAKE_SCP_SLEEP="3")
        st_cu, cu_res = req("POST", "/api/ssh/upload", {"id": sid, "paths": [str(fa)], "remote_dir": "/cancel_up"})
        cu_tid = ((cu_res.get("transfer") or {}).get("id") or "") if isinstance(cu_res, dict) else ""
        time.sleep(0.7)
        st_cc, cc_res = req("POST", "/api/ssh/transfer/cancel", {"id": cu_tid})
        cu_info = wait_transfer(req, cu_tid, timeout=10) if cu_tid else {}
        check("POST /api/ssh/transfer/cancel：取消运行中的上传后状态 cancelled、resumable=True 且提示可续传",
              st_cu == 200 and st_cc == 200 and cu_info.get("state") == "cancelled"
              and cu_info.get("resumable") is True and "续传" in str(cu_info.get("message") or ""),
              f"{str(cc_res)[:160]} {json.dumps(cu_info, ensure_ascii=False)[:300]}")
        req("POST", "/api/ssh/transfer/release", {"id": cu_tid})
        set_scp_env()
        req("POST", "/api/ssh/close", {"id": sid})

        print("== 3. 体检摘要卡与 /api/checks 接口 ==")
        ov = checks.run_check("overview")
        card = checks.check_summary_card(ov)
        check("checks.check_summary_card：摘要卡包含评分等级 / 问题计数 / 关键发现 / 证据与发现数量",
              isinstance(card, dict) and card.get("module") == "overview" and isinstance(card.get("score"), int)
              and card.get("level") in ("good", "mid", "low")
              and {"error_count", "warn_count", "info_count", "ok_count", "issue_count", "key_findings",
                   "evidence_count", "finding_count"} <= set(card)
              and card["issue_count"] == card["error_count"] + card["warn_count"]
              and isinstance(card["key_findings"], list) and len(card["key_findings"]) <= 3
              and card["evidence_count"] == len(ov.get("evidence") or [])
              and card["finding_count"] == len(ov.get("findings") or []),
              str(card)[:300])
        fake_res = {
            "module": "overview", "name": "系统健康总览", "score": 58, "summary": "发现 3 项需关注问题",
            "generated_at": "2026-12-30T10:00:00",
            "findings": [
                {"level": "error", "title": "E1", "detail": "d1"},
                {"level": "warn", "title": "W1", "detail": "d2"},
                {"level": "warn", "title": "W2", "detail": "d3"},
                {"level": "warn", "title": "W3", "detail": "d4"},
                {"level": "info", "title": "I1", "detail": ""},
                {"level": "ok", "title": "O1", "detail": ""},
            ],
            "evidence": [{"item": "系统盘", "value": "C: 可用 2 GB"}, {"item": "内存", "value": "16 GB"}],
        }
        fake_card = checks.check_summary_card(fake_res)
        check("check_summary_card：低分等级 low、问题计数准确、关键发现只取前 3 条严重/注意项",
              fake_card["level"] == "low" and fake_card["error_count"] == 1 and fake_card["warn_count"] == 3
              and fake_card["info_count"] == 1 and fake_card["ok_count"] == 1 and fake_card["issue_count"] == 4
              and [k["title"] for k in fake_card["key_findings"]] == ["E1", "W1", "W2"]
              and fake_card["evidence_count"] == 2 and fake_card["finding_count"] == 6,
              str(fake_card))

        state.reset_report()
        state.add_report_entry({"kind": "user", "text": "C 盘空间不足 HELP-ME-DISK", "device": "本机",
                                "device_id": "local", "time": "2026-12-30T09:50:00"})
        state.add_report_entry({"kind": "assistant", "text": "建议先清理 Windows 更新缓存", "device": "本机",
                                "device_id": "local", "time": "2026-12-30T09:51:00"})
        state.add_report_entry({"kind": "check", "text": "体检摘要测试", "device": "本机",
                                "device_id": "local", "time": "2026-12-30T10:00:00", "result": dict(fake_res, device={"id": "local", "name": "本机", "remote": False})})
        summary_data = checks.summarize_checks(state.get_report_entries(), "local")
        items = {it.get("id"): it for it in (summary_data.get("items") or [])}
        ov_item = items.get("overview") or {}
        check("checks.summarize_checks：按设备汇总最近一次体检摘要（ran/score/issue_count/summary/overall）",
              len(summary_data.get("items") or []) == len(checks.CHECK_MODULES) and ov_item.get("ran") is True
              and ov_item.get("score") == 58 and ov_item.get("issue_count") == 4
              and ov_item.get("summary") == "发现 3 项需关注问题"
              and int((summary_data.get("overall") or {}).get("checked") or 0) == 1,
              str(summary_data)[:300])

        st_sum, sum_res = req("GET", "/api/checks/summary?device_id=local")
        sum_items = (sum_res.get("items") or []) if isinstance(sum_res, dict) else []
        check("GET /api/checks/summary：返回设备体检摘要列表与总览（overview 已检且分数/问题数匹配）",
              st_sum == 200 and sum_res.get("ok") and len(sum_items) == len(checks.CHECK_MODULES)
              and any(it.get("id") == "overview" and it.get("ran") and it.get("score") == 58 for it in sum_items)
              and (sum_res.get("overall") or {}).get("checked") == 1,
              str(sum_res)[:300])

        st_run, run_res = req("POST", "/api/checks/overview/run", {"device_id": "local"}, timeout=120)
        run_card = run_res.get("summary_card") if isinstance(run_res, dict) else None
        check("POST /api/checks/overview/run：响应新增 summary_card（与 result 匹配且含计数/关键发现/等级）",
              st_run == 200 and isinstance(run_res, dict) and run_res.get("ok")
              and isinstance(run_res.get("result"), dict) and isinstance(run_card, dict)
              and run_card.get("module") == "overview" and run_card.get("score") == run_res["result"].get("score")
              and run_card.get("level") in ("good", "mid", "low")
              and run_card.get("finding_count") == len(run_res["result"].get("findings") or []),
              str(run_res)[:300])

        st_ui, ui_res = req("PUT", "/api/ui-state", {"check_collapsed": True})
        st_ui2, ui_state = req("GET", "/api/ui-state")
        check("PUT /api/ui-state：允许保存 check_collapsed 布尔偏好并在 GET 中返回",
              st_ui == 200 and ui_res.get("ok") and ui_res.get("state", {}).get("check_collapsed") is True
              and st_ui2 == 200 and ui_state.get("check_collapsed") is True, str(ui_state)[:200])

        print("== 4. 报告诊断摘要首页与 HTML / PDF 导出 ==")
        md_all = report_mod.build_report(scope="all")
        i_sum, i_over = md_all.find("## 诊断摘要"), md_all.find("## 报告概览")
        section_keys = ("### 设备信息", "### 主要问题", "### 处理结果", "### 证据索引", "### 时间轴")
        sum_section = md_all[i_sum:i_over] if 0 <= i_sum < i_over else ""
        check("report.build_report：报告头后插入「## 诊断摘要」首页（设备信息 / 主要问题 / 处理结果 / 证据索引 / 时间轴）并以 page-break 与正文分隔，"
              "摘要包含体检发现的问题与实测证据",
              i_sum >= 0 and i_over > i_sum and "<!-- page-break -->" in md_all[i_sum:i_over]
              and all(k in sum_section for k in section_keys)
              and "E1" in sum_section and "系统盘" in sum_section and "本机" in sum_section
              and "HELP-ME-DISK" in md_all[i_over:],
              md_all[:600])

        html_text = report_mod.report_to_html(markdown=md_all)
        check("report.report_to_html：生成独立可打印 HTML（含诊断摘要首页、分页样式与表格）",
              html_text.startswith("<!DOCTYPE html>") and "诊断摘要" in html_text
              and "设备信息" in html_text and "主要问题" in html_text and "page-break" in html_text
              and "<table>" in html_text and "@media print" in html_text,
              html_text[:200])

        st_html, html_bytes, html_headers = req("GET", "/api/report?scope=all&format=html", raw=True, timeout=60)
        html_body = html_bytes.decode("utf-8", "replace")
        check("GET /api/report?format=html：返回 text/html 报告并包含诊断摘要",
              st_html == 200 and "text/html" in header_value(html_headers, "Content-Type").lower()
              and "<!DOCTYPE html>" in html_body and "诊断摘要" in html_body and "E1" in html_body,
              f"{st_html} {header_value(html_headers, 'Content-Type')} len={len(html_bytes)}")

        st_pdf, pdf_bytes, pdf_headers = req("GET", "/api/report?scope=all&format=pdf", raw=True, timeout=150)
        if report_mod.find_report_browser():
            check("GET /api/report?format=pdf：调用本机 Edge/Chrome 无头模式生成有效 PDF（%PDF 头 + application/pdf）",
                  st_pdf == 200 and pdf_bytes[:5] == b"%PDF-" and len(pdf_bytes) > 3000
                  and "application/pdf" in header_value(pdf_headers, "Content-Type").lower(),
                  f"{st_pdf} {header_value(pdf_headers, 'Content-Type')} head={pdf_bytes[:16]!r} len={len(pdf_bytes)}")
        else:
            check("GET /api/report?format=pdf：未找到浏览器时返回 500 JSON 错误提示",
                  st_pdf == 500 and "error" in json.loads(pdf_bytes.decode("utf-8", "replace")),
                  f"{st_pdf} {pdf_bytes[:120]!r}")

        st_fn1, fn1 = req("GET", "/api/report/filename?scope=session&device_id=local")
        st_fn2, fn2 = req("GET", "/api/report/filename?scope=session&device_id=local&format=html")
        st_fn3, fn3 = req("GET", "/api/report/filename?scope=session&device_id=local&format=pdf")
        check("/api/report/filename：按 format 返回 .md / .html / .pdf 扩展名（当前会话仍为 AI诊断_主机_IP_时间）",
              st_fn1 == 200 and str(fn1.get("filename") or "").endswith(".md") and fn1.get("format") == "md"
              and st_fn2 == 200 and str(fn2.get("filename") or "").endswith(".html") and fn2.get("format") == "html"
              and st_fn3 == 200 and str(fn3.get("filename") or "").endswith(".pdf") and fn3.get("format") == "pdf"
              and str(fn3.get("filename") or "").startswith("AI诊断_"),
              f"{fn1} {fn2} {fn3}")

        st_dl2, _b, dl_headers = req("GET", "/api/report?download=1&scope=session&device_id=local&format=html", raw=True, timeout=60)
        xname = urllib.parse.unquote(header_value(dl_headers, "X-Export-Filename"))
        check("GET /api/report?download=1&format=html：下载响应头 X-Export-Filename 为 .html 文件名",
              st_dl2 == 200 and xname.startswith("AI诊断_") and xname.endswith(".html"),
              f"{st_dl2} xname={xname}")

        print("== 5. AI 回答内联操作与工具证据卡片 ==")
        img_dir = DATA_DIR / "imgs"
        img_dir.mkdir(parents=True, exist_ok=True)
        img_file = img_dir / "shot.png"
        img_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 24)
        note_file = DATA_DIR / "说明 文件.txt"
        note_file.write_text("hello", encoding="utf-8")
        md_answer = (
            "## 排查结论\n\n先清理缓存目录，再重新检测。\n\n"
            "```powershell\nGet-ChildItem C:\\Windows\\Temp | Measure-Object\n```\n\n"
            f"日志位于 `{note_file}`，截图见 {img_file}。\n\n"
            "建议完成后重新检测「系统健康总览」。"
        )
        actions = answer_actions.build_actions(
            md_answer, images=[{"path": str(img_file), "name": "shot.png", "source": "screenshot"}])
        by_type = {}
        for act in actions:
            by_type.setdefault(act.get("type"), []).append(act)
        copy_act = (by_type.get("copy_command") or [{}])[0]
        open_act = (by_type.get("open_path") or [{}])[0]
        view_act = (by_type.get("view_image") or [{}])[0]
        recheck_act = (by_type.get("recheck") or [{}])[0]
        quick_act = (by_type.get("quick_tool") or [{}])[0]
        check("answer_actions.build_actions：从回答提取复制命令 / 打开路径 / 查看原图 / 重新检测 / 创建快捷工具，且每个动作带 id",
              all(by_type.get(t) for t in ("copy_command", "open_path", "view_image", "recheck", "quick_tool"))
              and "Get-ChildItem" in str(copy_act.get("text") or "")
              and os.path.normcase(str(open_act.get("path") or "")) == os.path.normcase(str(note_file.resolve()))
              and str(view_act.get("data") or "").startswith("data:image/png;base64,")
              and view_act.get("path") == str(img_file)
              and recheck_act.get("module") == "overview"
              and quick_act.get("target") in (str(note_file.resolve()), str(img_file), str(note_file), str(img_file))
              and all(str(a.get("id") or "").startswith("act") for a in actions),
              json.dumps(actions, ensure_ascii=False)[:700])
        remote_actions = answer_actions.build_actions(md_answer, images=[{"path": str(img_file)}], remote=True)
        check("answer_actions.build_actions(remote=True)：不为远程设备暴露本机 open_path（避免打开管理端本机路径）",
              not any(a.get("type") == "open_path" for a in remote_actions)
              and any(a.get("type") == "recheck" for a in remote_actions),
              json.dumps(remote_actions, ensure_ascii=False)[:400])

        ev_ok = answer_actions.tool_evidence("run_readonly_query", "只读查询", {"command": "Get-Date"},
                                             {"data": {"ExitCode": 0, "Output": "2026-12-31 10:00:00"}}, True, "完成")
        ev_fail = answer_actions.tool_evidence("run_readonly_query", "只读查询", {"command": "bad-cmd"},
                                               {"error": "命令被拒绝"}, False, "失败")
        fix_ev = answer_actions.tool_evidence("propose_fix", "生成修改方案",
                                              {"title": "清理临时文件", "commands": "Remove-Item C:\\Temp\\* -Force",
                                               "path": str(note_file)},
                                              {"data": {}}, True, "已生成方案")
        check("answer_actions.tool_evidence：成功/失败/修改方案均产出证据卡片（title/ok/summary/items/actions），"
              "修改方案附带复制修改指令与打开路径按钮",
              ev_ok.get("title") == "只读查询" and ev_ok.get("ok") is True
              and any(it.get("item") == "退出码" and it.get("value") == "0" for it in ev_ok.get("items") or [])
              and any(a.get("type") == "copy_command" and "Get-Date" in a.get("text", "") for a in ev_ok.get("actions") or [])
              and ev_fail.get("ok") is False and any(it.get("item") == "失败原因" for it in ev_fail.get("items") or [])
              and any(it.get("item") == "方案标题" for it in fix_ev.get("items") or [])
              and any(a.get("label") == "复制修改命令" for a in fix_ev.get("actions") or [])
              and any(a.get("type") == "open_path" for a in fix_ev.get("actions") or []),
              json.dumps({"ok": ev_ok, "fail": ev_fail, "fix": fix_ev}, ensure_ascii=False)[:700])

        st_op1, op1 = req("POST", "/api/open-path", {"path": str(note_file)})
        st_op2, op2 = req("POST", "/api/open-path", {"path": str(DATA_DIR / "not-exists-xyz.txt")})
        st_op3, op3 = req("POST", "/api/open-path", {"path": "  "})
        st_op4, op4 = req("POST", "/api/open-path", {"path": str(img_dir), "reveal": True})
        check("POST /api/open-path：真实存在的路径在干跑模式下返回 ok+dry_run（文件 reveal 与目录均通过），不存在返回 404、空路径返回 400",
              st_op1 == 200 and op1.get("ok") and op1.get("dry_run") is True
              and os.path.normcase(str(op1.get("path") or "")) == os.path.normcase(str(note_file.resolve()))
              and st_op2 == 404 and isinstance(op2, dict) and not op2.get("ok")
              and st_op3 == 400 and isinstance(op3, dict) and not op3.get("ok")
              and st_op4 == 200 and op4.get("ok") and op4.get("dry_run") is True,
              f"{st_op1} {op1} {st_op2} {op2} {st_op3} {op3} {st_op4} {op4}")

        agent_src = (ROOT / "app" / "agent.py").read_text(encoding="utf-8")
        check("app/agent.py SSE 扩展：tool_start 附 command/path，tool_end 附 evidence/actions，final 附 actions（由 answer_actions 生成）",
              not missing(agent_src, (
                  "from . import answer_actions", "answer_actions.tool_evidence(",
                  'end_ev["evidence"] = evidence', 'end_ev["actions"] = evidence.get("actions") or []',
                  'final_ev["actions"] = answer_actions.build_actions(final_content',
                  "turn_images", "turn_tools",
              )), str(missing(agent_src, ("answer_actions.tool_evidence(",))))
    finally:
        try:
            httpd.shutdown()
            httpd.server_close()
        except Exception:  # noqa: BLE001
            pass

    print("== 6. 三端静态锚点（Web / Tk / 原生） ==")
    web_index = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    web_app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    web_css = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    tk_ssh = (ROOT / "app" / "desktop" / "ssh_terminal.py").read_text(encoding="utf-8")
    tk_ctrl = (ROOT / "app" / "desktop" / "controller.py").read_text(encoding="utf-8")
    nat_ssh = (ROOT / "windows_native" / "SshTerminal.cs").read_text(encoding="utf-8")
    nat_ops = (ROOT / "windows_native" / "Operations.cs").read_text(encoding="utf-8")
    nat_chat = (ROOT / "windows_native" / "Chat.cs").read_text(encoding="utf-8")
    nat_feed = (ROOT / "windows_native" / "Feed.cs").read_text(encoding="utf-8")
    nat_program = (ROOT / "windows_native" / "Program.cs").read_text(encoding="utf-8")
    nat_dialogs = (ROOT / "windows_native" / "Dialogs.cs").read_text(encoding="utf-8")

    web_missing = missing(web_index, (
        'id="reportFormat"', 'id="checkOverall"', 'id="btnCheckToggle"',
        'id="sshTransferBar"', 'id="sshProgressFill"', 'id="btnSshCancelTransfer"', 'id="btnSshResumeTransfer"',
    )) + missing(web_app, (
        "function sshShowTransferBar(info, opts)", "function sshProgressLine(info)",
        "async function sshCancelActiveTransfer()", "async function sshResumeTransfer()",
        "function renderCheckCardHtml(res, summaryCard)", "function updateCheckOverall()",
        "async function loadCheckSummary()", "function setCheckCollapsed(collapsed, persist)",
        "function renderAnswerActions(container, actions, scope)", "function addEvidenceCard(shell, ev)",
        "async function handleAnswerAction(payloadText)", "function reportFormatValue()",
        "/api/ssh/transfer/resume", "/api/open-path", "/api/checks/summary",
        "体检摘要", "助手回答", "证据卡片", "查看原图",
    )) + missing(web_css, (
        ".evidence-card", ".evidence-head", ".answer-actions", ".ans-btn", ".code-copy",
        ".check-list.collapsed .check-desc", ".check-badge", ".check-counts", ".check-details",
        ".ssh-transfer-bar", ".ssh-progress-fill", ".ssh-progress-text", ".image-card",
        "content: '工具步骤'", "content: '方案卡片'", ".proposal-list:not(:empty)::before",
    ))
    check("Web 五功能静态锚点：SSH 进度条/取消/续传、报告格式选择、体检折叠与摘要卡、回答内联按钮与证据卡片、消息类型样式",
          not web_missing, str(web_missing))

    tk_missing = missing(tk_ssh, (
        "def _transfer_progress_text(info: dict)", "def _clear_resumable_transfer(self)",
        "def _set_resumable_transfer(self, tid: str)", "def _resume_transfer(self)",
        '"label": "续传上次传输"', "ssh.resume_transfer(tid)", "可右键终端选择「续传上次传输」继续",
        '("导出", self._export_output,', '("下载", self._download_file,', '("上传", self._upload_files,',
    )) + missing(tk_ctrl, (
        "self.check_last: dict[str, dict] = {}", "self.check_collapsed = False",
        "def _check_overall_text(self)", "def toggle_check_collapsed(self)", "def load_check_summary(self)",
        'def _render_check_card(self, parent, res: dict, summary_card: dict | None = None)',
        "def _add_evidence_card(self, shell: dict, ev: dict)", "def _render_answer_actions(self, shell: dict, actions: list)",
        "def _handle_answer_action(self, act: dict)", "def _open_local_path(self, path: str)",
        "def _create_quick_tool(self, name: str, target: str, kind: str = \"\")",
        "体检摘要", "助手回答", "工具步骤", "证据卡片", "方案卡片", "查看原图",
        "report.report_to_html(markdown=md)", "report.report_pdf_bytes(report.report_to_html(markdown=md))",
        'filetypes=[("Markdown 文件", "*.md"), ("HTML 网页（含诊断摘要首页）", "*.html"),',
        "check_collapsed", "checks.summarize_checks(", "checks.check_summary_card(result)",
    ))
    check("Tk 五功能静态锚点：SSH 进度/续传按钮、体检折叠摘要列表与摘要卡、回答动作/证据卡片/类型标签、HTML+PDF 报告导出",
          not tk_missing, str(tk_missing))

    nat_missing = missing(nat_ssh, (
        "TransferProgressText(", "ResumeLastTransferAsync()", "SaveDownloadedAsync(",
        '"api/ssh/transfer/resume"', "续传上次传输（断点续传）", "可右键终端选择「续传上次传输」继续",
    )) + missing(nat_ops, (
        "ReportFormatExt(", "ReportFormatLabel(", "reportFormatChoice", "ToggleCheckCollapsed()",
        "LoadCheckSummary(string deviceId)", "BuildCheckSummaryCard(", "api/checks/summary?device_id=",
        "体检摘要", "summary_card", "查看完整结果（发现 ", "checkCollapsed", "checkLast",
    )) + missing(nat_chat, (
        "AddAnswerActions(", "EvidenceCard(", "TypeChip(\"工具步骤\"", "TypeChip(\"助手回答\"",
        "助手回答", "查看原图", "HandleAnswerAction(", "api/quick-tools/add",
    )) + missing(nat_feed, (
        "internal static string TypeChip(", "internal static string EvidenceCard(", "方案卡片",
    )) + missing(nat_program, (
        "checkToggleButton", "check_collapsed", "check_summary", "checkLast", "助手回答",
    )) + missing(nat_dialogs, (
        "reportFormatChoice", "ReportFormatFromIndex(", "formatCombo", "导出格式", "Markdown 文档（.md，纯文本）",
    ))
    check("原生五功能静态锚点：SSH 进度/续传、报告格式、体检折叠与摘要卡、证据卡片与类型标签、回答内联操作",
          not nat_missing, str(nat_missing))

    print("== 7. C# 5 语法约束 / 禁用词与缺字字符 / 文件编码 ==")
    changed_cs = {"Program.cs": nat_program, "Operations.cs": nat_ops, "Dialogs.cs": nat_dialogs,
                  "Chat.cs": nat_chat, "Feed.cs": nat_feed, "SshTerminal.cs": nat_ssh}
    cs_tokens = ("?.", "nameof(", "out var", "out _")
    bad_tokens = {}
    for name, src in changed_cs.items():
        hits = [t for t in cs_tokens if t in src]
        if re.search(r'(?<![@*)\\])\$"', src):
            hits.append('$"')
        if hits:
            bad_tokens[name] = hits
    check("改动原生 C# 文件保持 C# 5 语法约束（无 $\"、?.、nameof(、out var、out _）", not bad_tokens, str(bad_tokens))

    changed = (
        "app/ssh_terminal.py", "app/report.py", "app/answer_actions.py", "app/agent.py", "app/checks.py",
        "server.py", "tests/fake_scp.py", "tests/features5_test.py",
        "web/index.html", "web/app.js", "web/styles.css",
        "app/desktop/controller.py", "app/desktop/ssh_terminal.py",
        "windows_native/Program.cs", "windows_native/Operations.cs", "windows_native/Dialogs.cs",
        "windows_native/Chat.cs", "windows_native/Feed.cs", "windows_native/SshTerminal.cs",
    )
    banned_glyphs = ("\u25b8", "\u25be", "\u21bb", "\u25cb")
    enc_bad = []
    for rel in changed:
        raw = (ROOT / rel).read_bytes()
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" in raw:
            enc_bad.append(rel + ":encoding")
            continue
        text = raw.decode("utf-8")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs) or "\ufffd" in text:
            enc_bad.append(rel + ":text")
    check("改动文件均为 UTF-8 无 BOM + LF，且不含禁用词、缺字风险字符（U+25B8/U+25BE/U+21BB/U+25CB）与替换符 U+FFFD",
          not enc_bad, str(enc_bad))

    doc_bad = []
    for rel in ("README.md", "CHANGELOG.md"):
        raw = (ROOT / rel).read_bytes()
        text = raw.decode("utf-8")
        if raw.startswith(b"\xef\xbb\xbf") or b"\r\n" not in raw or raw.replace(b"\r\n", b"").count(b"\n"):
            doc_bad.append(rel + ":encoding")
        if "\u540c\u4e8b" in text or any(g in text for g in banned_glyphs) or any(
                k not in text for k in ("断点续传", "诊断摘要", "证据卡片", "体检摘要卡")):
            doc_bad.append(rel + ":text")
    check("README / CHANGELOG 追加记录五项功能（断点续传 / 诊断摘要 / 证据卡片 / 体检摘要卡），"
          "保持 UTF-8 无 BOM + CRLF 且无禁用词与缺字字符",
          not doc_bad, str(doc_bad))

    print(f"v3.0.58 功能增补测试全部通过：{passed} 项检查")


if __name__ == "__main__":
    main()
