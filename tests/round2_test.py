"""第 2 轮优化回归测试（后端 + 本地 HTTP 接口）。

覆盖：JSON 损坏隔离与恢复提示 / schema 标记 / 对话展示历史恢复 / 中断执行恢复 /
执行前快照清单 / 审计轮转与筛选分页导出清空 / 报告按 device_id 分组统计与按范围清理 /
维护保留策略与分类清理与缓存 / 客户端按来源限流与解除 / 信任移除与恢复 / pair_denied 优先 /
单对话并发拦截与停止 / 高风险命令确认与命令取消 / 报告、维护、审计等 HTTP 接口。

用法: python tests/round2_test.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_round2_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"

from app import agent as core_agent  # noqa: E402
from app import audit, devices, fixes, maintenance, remote, report, state, util  # noqa: E402
from app.desktop import agent as desktop_agent  # noqa: E402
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
    def req(method, path, body=None, timeout=60, raw=False):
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


def main():
    print("== 1. JSON 损坏隔离 / 恢复提示 / schema ==")
    util.clear_recovery_notes()
    broken = DATA_DIR / "broken.json"
    broken.write_text("{not valid json", encoding="utf-8")
    fallback = util.load_json(broken, {"fallback": True}, quarantine=True)
    quarantined = list(DATA_DIR.glob("broken.json.corrupt-*"))
    check("损坏 JSON 被隔离为 .corrupt-时间戳 并返回默认值",
          fallback == {"fallback": True} and not broken.exists() and len(quarantined) == 1)
    notes = util.get_recovery_notes()
    check("损坏隔离写入 data_recovery.json 提示",
          notes and notes[-1].get("kind") == "corrupt" and notes[-1].get("file") == "broken.json"
          and "隔离" in notes[-1].get("detail", ""), str(notes)[:200])
    schema = state.ensure_schema()
    check("state.ensure_schema 写入 data_schema.json 版本标记",
          schema.get("version", 0) >= 1 and state.SCHEMA_PATH.exists()
          and json.loads(state.SCHEMA_PATH.read_text(encoding="utf-8")).get("version") == schema.get("version"))

    print("== 2. 对话展示历史 / 恢复上次对话 ==")
    state.reset_history()
    state.set_history([
        {"role": "system", "content": "系统提示"},
        {"role": "user", "content": "你好，恢复测试"},
        {"role": "assistant", "content": "这是上次的回答"},
        {"role": "tool", "content": "工具返回"},
        {"role": "user", "content": [{"type": "text", "text": "带图片的问题"},
                                     {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]},
        {"role": "user", "content": "（系统提示：上面工具获取的图片如下：xxx）"},
    ])
    view = state.get_display_history(20)
    check("get_display_history 仅返回 user/assistant 文本并过滤系统注入",
          view.get("total") == 3 and len(view.get("messages", [])) == 3
          and view["messages"][0] == {"role": "user", "text": "你好，恢复测试"}
          and view["messages"][1] == {"role": "assistant", "text": "这是上次的回答"}
          and view["messages"][2] == {"role": "user", "text": "带图片的问题"}
          and view.get("truncated") is False, str(view)[:300])
    limited = state.get_display_history(1)
    check("get_display_history 限制条数时保留最近消息并标记 truncated",
          limited.get("truncated") is True and limited.get("total") == 3
          and len(limited.get("messages", [])) == 1
          and limited["messages"][0]["text"] == "带图片的问题", str(limited)[:200])

    print("== 3. 中断执行恢复 / 执行前快照 ==")
    from datetime import datetime
    now_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    util.clear_recovery_notes()
    state.save_fixes([
        {"id": "fix-run", "title": "运行中的方案", "status": "running",
         "rollback_status": "running", "device_id": "remote-1", "device_name": "远程A",
         "created_at": now_text, "approved_at": now_text},
        {"id": "fix-ok", "title": "已完成方案", "status": "done",
         "created_at": now_text, "approved_at": now_text, "finished_at": now_text},
    ])
    recovered = fixes.recover_interrupted()
    f_run = state.get_fix("fix-run") or {}
    check("recover_interrupted 将 running/rollback running 标为失败并写入中断说明",
          recovered == 2 and f_run.get("status") == "failed" and f_run.get("rollback_status") == "failed"
          and f_run.get("exit_code") == -1 and f_run.get("rollback_exit_code") == -1
          and "执行被中断" in (f_run.get("stderr") or "")
          and "还原被中断" in (f_run.get("rollback_stderr") or ""), str(f_run)[:300])
    rec_notes = util.get_recovery_notes()
    check("recover_interrupted 写入 interrupted 恢复提示",
          any(n.get("kind") == "interrupted" and "执行中/还原中" in n.get("detail", "") for n in rec_notes),
          str(rec_notes)[:200])
    check("recover_interrupted 再次调用幂等", fixes.recover_interrupted() == 0)

    snap_dir = DATA_DIR / "backups" / "fix-snap"
    snap_dir.mkdir(parents=True, exist_ok=True)
    (snap_dir / "fix.json").write_text("{}", encoding="utf-8")
    (snap_dir / "devices_snapshot.json").write_text("[]", encoding="utf-8")
    with patch.object(fixes.probes, "probe_system_overview", return_value={"Hostname": "H"}):
        with patch.object(fixes, "_device_snapshot", return_value=[]):
            rel = fixes._do_backup({"id": "fix-snap", "title": "快照方案", "status": "pending"})
    meta = json.loads((snap_dir / "meta.json").read_text(encoding="utf-8"))
    check("执行前快照保存方案/机器信息/设备清单，meta 文案为执行前快照且不含注册表本体",
          rel == "data/backups/fix-snap" and "执行前快照" in meta.get("note", "")
          and "不包含注册表" in meta.get("note", ""), str(meta)[:200])
    info = fixes.backup_info("fix-snap")
    check("backup_info 返回快照文件清单并拒绝非法 ID",
          info.get("exists") is True and info.get("files_count") == 3 and info.get("bytes", 0) > 0
          and "执行前快照" in info.get("note", "") and fixes.backup_info("../evil").get("exists") is False)

    print("== 4. 审计日志：轮转读取 / 筛选 / 分页 / 导出 / 清空 ==")
    audit.clear_events()

    def line(rec):
        return json.dumps(rec, ensure_ascii=False, separators=(",", ":"))

    old_rec = {"time": "2026-01-01 10:00:00", "event": "pair_request", "device_id": "dev-a", "device_name": "A"}
    mid_rec = {"time": "2026-02-01 10:00:00", "event": "remote_call", "device_id": "dev-a",
               "device_name": "A", "method": "run_json", "ok": False, "error": "模拟失败"}
    new_rec = {"time": "2026-03-01 10:00:00", "event": "remote_call", "device_id": "dev-b",
               "device_name": "B", "method": "ping", "ok": True}
    rotated2 = audit.AUDIT_PATH.with_name(audit.AUDIT_PATH.name + ".2")
    rotated1 = audit.AUDIT_PATH.with_name(audit.AUDIT_PATH.name + ".1")
    rotated2.write_text(line(old_rec) + "\n", encoding="utf-8")
    rotated1.write_text(line(mid_rec) + "\n", encoding="utf-8")
    audit.AUDIT_PATH.write_text(line(new_rec) + "\n", encoding="utf-8")
    page1 = audit.query_events(limit=2)
    check("审计读取跨 .1/.2 轮转文件，最新在前并返回总数/分页标记",
          page1.get("total") == 3 and page1.get("has_more") is True
          and [e.get("device_id") for e in page1.get("entries", [])] == ["dev-b", "dev-a"],
          str(page1)[:260])
    page2 = audit.query_events(limit=2, offset=2)
    check("审计分页 offset 读取剩余记录",
          len(page2.get("entries", [])) == 1 and page2.get("has_more") is False
          and page2["entries"][0].get("event") == "pair_request", str(page2)[:200])
    filt = audit.query_events(device_id="dev-a", event="remote_call", since="2026-01-15", until="2026-02-28")
    check("审计按设备/事件/时间范围筛选",
          filt.get("total") == 1 and filt["entries"][0].get("error") == "模拟失败"
          and filt["entries"][0].get("time", "").startswith("2026-02-01"), str(filt)[:200])
    csv_text, csv_mime, csv_ext = audit.export_events("csv", device_id="dev-a")
    json_text, json_mime, json_ext = audit.export_events("json", event="pair_request")
    parsed_json = json.loads(json_text)
    check("审计导出 CSV 含表头且只含筛选设备，导出 JSON 只含筛选事件",
          csv_ext == "csv" and "text/csv" in csv_mime and "device_id" in csv_text
          and "dev-a" in csv_text and "dev-b" not in csv_text and "模拟失败" in csv_text
          and json_ext == "json" and "application/json" in json_mime
          and len(parsed_json) == 1 and parsed_json[0].get("event") == "pair_request",
          csv_text[:200])
    rotated3 = audit.AUDIT_PATH.with_name(audit.AUDIT_PATH.name + ".3")
    rotated3.write_text(line({"time": "2025-01-01 00:00:00", "event": "connected", "device_id": "x"}) + "\n",
                        encoding="utf-8")
    removed = audit.clear_events()
    check("清空审计日志同时清理 .1～.3 轮转文件并返回总数",
          removed == 4 and audit.query_events().get("total") == 0
          and not rotated1.exists() and not rotated2.exists() and not rotated3.exists(), f"removed={removed}")
    ev = audit.log_event("remote_call", device_id="dev-srv", device_name="服务端设备",
                         method="run_json", ok=False, error="服务端模拟失败", duration_ms=12)
    audit.log_event("auth_fail", device_id="dev-srv", error="签名无效", count=1)
    check("audit.log_event 写入并可被查询", ev.get("event") == "remote_call" and audit.query_events().get("total") == 2)

    print("== 5. 报告：按 device_id 分组 / 时间统计 / 按范围清理 ==")
    state.reset_report()
    state.add_report_entry({"kind": "user", "text": "REMOTE-B 提问", "device": "远程B",
                            "device_id": "dev-b", "time": "2026-03-01 09:00:00"})
    state.add_report_entry({"kind": "assistant", "text": "REMOTE-B 回答", "device": "远程B",
                            "device_id": "dev-b", "time": "2026-03-01 09:01:00"})
    state.add_report_entry({"kind": "user", "text": "REMOTE-A 提问", "device": "远程A",
                            "device_id": "dev-a", "time": "2026-01-15 09:00:00"})
    state.add_report_entry({"kind": "user", "text": "LOCAL-OLD 提问", "device": "本机",
                            "time": "2026-01-01 08:00:00"})
    stub_ov = {"Hostname": "H", "OS": "Windows", "OSVersion": "10", "Model": "M"}
    with patch.object(report.probes, "probe_system_overview", return_value=stub_ov):
        md_b = report.build_report("current", device="远程B", device_id="dev-b")
        md_a = report.build_report("current", device="远程A", device_id="dev-a")
        md_all = report.build_report("all")
        md_b_jan = report.build_report("current", device="远程B", device_id="dev-b",
                                       since="2026-01-01", until="2026-01-31")
    check("按 device_id 导出当前设备报告：只含对应设备条目",
          "REMOTE-B 提问" in md_b and "REMOTE-B 回答" in md_b
          and "REMOTE-A" not in md_b and "LOCAL-OLD" not in md_b
          and "REMOTE-A 提问" in md_a and "REMOTE-B" not in md_a, md_b[:200])
    check("导出全部设备报告含所有设备，时间过滤生效",
          "REMOTE-B 提问" in md_all and "REMOTE-A 提问" in md_all and "LOCAL-OLD 提问" in md_all
          and "REMOTE-B 提问" not in md_b_jan and "时间范围" in md_b_jan, md_b_jan[:200])
    summary = report.report_summary()
    by_id = {d["id"]: d for d in summary.get("devices", [])}
    jan_summary = report.report_summary("2026-01-01", "2026-01-31")
    check("report_summary 按 device_id 统计问答与最近时间并支持时间范围",
          summary.get("entries_total") == 4 and by_id.get("dev-b", {}).get("user") == 1
          and by_id.get("dev-b", {}).get("assistant") == 1 and by_id.get("dev-b", {}).get("label") == "远程B"
          and by_id.get("local", {}).get("entries") == 1 and jan_summary.get("entries_total") == 2,
          str(summary)[:300])
    r1 = state.clear_report_entries(device_id="dev-a")
    r2 = state.clear_report_entries(since="2026-02-01")
    r3 = state.clear_report_entries(device_id="local", since="2025-01-01")
    check("按 device_id / 时间范围清理报告记录且只删除匹配项",
          r1 == 1 and r2 == 2 and r3 == 1 and state.get_report_entries() == [], f"{r1}/{r2}/{r3}")

    print("== 6. 维护：保留策略 / 分类清理 / 统计数据缓存 / 孤立图片回收 ==")
    saved_pol = maintenance.save_policy({
        "backup_keep_days": 123, "backup_keep_latest": 9,
        "screenshot_keep_days": 5, "screenshot_keep_latest": 7,
        "hostinfo_keep_days": 200, "hostinfo_keep_latest": 250})
    saved_again = maintenance.save_policy({"backup_keep_days": "bad", "unknown": 1})
    clamped = maintenance.save_policy({"backup_keep_latest": 999999})
    check("保留策略合并保存并持久化，非法值保留原值且超限截断",
          saved_pol.get("backup_keep_days") == 123 and saved_pol.get("hostinfo_keep_latest") == 250
          and maintenance.POLICY_PATH.exists()
          and saved_again.get("backup_keep_days") == 123 and "unknown" not in saved_again
          and clamped.get("backup_keep_latest") == 1000, str(clamped))
    maintenance.save_policy(dict(maintenance.POLICY_DEFAULTS))

    tmp_file = maintenance.TMP_DIR / "round2.tmp"
    maintenance.TMP_DIR.mkdir(parents=True, exist_ok=True)
    tmp_file.write_text("x" * 32, encoding="utf-8")
    maintenance.HOSTINFO_DIR.mkdir(parents=True, exist_ok=True)
    for name, age_days in (("h1.txt", 50), ("h2.txt", 40), ("h3.txt", 1)):
        p = maintenance.HOSTINFO_DIR / name
        p.write_text("hostinfo" * 8, encoding="utf-8")
        os.utime(p, (time.time() - age_days * 86400, time.time() - age_days * 86400))
    pv_host = maintenance.preview_all(["hostinfo"], hostinfo_days=0, hostinfo_latest=1)
    res_host = maintenance.cleanup_all(["tmp", "hostinfo"], hostinfo_days=0, hostinfo_latest=1)
    check("维护按类别预览并清理临时文件与旧主机信息（至少保留最近 N 个）",
          pv_host["actions"]["hostinfo"]["removed"] == 2
          and res_host["actions"]["hostinfo"]["removed"] == 2
          and res_host["actions"]["tmp"]["removed"] == 1
          and not tmp_file.exists() and (maintenance.HOSTINFO_DIR / "h3.txt").exists()
          and not (maintenance.HOSTINFO_DIR / "h1.txt").exists(), str(res_host)[:260])

    log_path = DATA_DIR / "server.log"
    log_path.write_bytes(b"L" * (maintenance.MAX_LOG_BYTES + 32))
    pv_log = maintenance.preview_all(["logs"])
    res_log = maintenance.cleanup_all(["logs"])
    check("日志轮转：超过 2MB 预览为轮转并重命名为 .1 历史文件",
          pv_log["actions"]["logs"]["rotated"] == 1 and "server.log" in pv_log["actions"]["logs"]["files"]
          and res_log["actions"]["logs"]["rotated"] == 1 and (DATA_DIR / "server.log.1").exists(),
          str(pv_log)[:200])

    cached1 = maintenance.stats(fresh=True)
    cached2 = maintenance.stats()
    cache_file = maintenance.TMP_DIR / "cache-probe.tmp"
    cache_file.write_text("cache-probe", encoding="utf-8")
    cached3 = maintenance.stats()
    maintenance.invalidate_stats()
    fresh = maintenance.stats()
    check("维护统计使用 TTL 缓存，invalidate_stats 后刷新计数",
          cached1.get("generated_at") == cached2.get("generated_at") == cached3.get("generated_at")
          and fresh.get("tmp", {}).get("files", 0) >= 1
          and fresh.get("generated_at", "") >= cached1.get("generated_at", ""),
          f"{cached1.get('generated_at')} / {fresh.get('generated_at')}")

    state.HISTORY_IMAGES.mkdir(parents=True, exist_ok=True)
    orphan = state.HISTORY_IMAGES / ("a" * 64 + ".url")
    orphan.write_text("data:image/png;base64,AAAA", encoding="utf-8")
    old_ts = time.time() - 600
    os.utime(orphan, (old_ts, old_ts))
    cleaned_img = state.cleanup_orphan_history_images(min_age_seconds=60)
    check("清理孤立 history_images 文件",
          cleaned_img.get("removed", 0) >= 1 and not orphan.exists(), str(cleaned_img))

    print("== 7. 客户端认证限流（按来源 IP）/ 信任移除与恢复 / pair_denied 优先 ==")
    core = object.__new__(desktop_agent.AgentCore)
    core.code = "TEST-CODE-1234"
    core.expected = "TESTCODE1234"
    core.fail_count = 0
    core._state_lock = threading.Lock()
    core._auth_fail_times = {}
    core._auth_blocked_until = {}
    core._pair_lock = threading.Lock()
    core._pending_pairs = {}
    core._nonces = {}
    for _ in range(desktop_agent.AUTH_FAIL_LIMIT - 1):
        _cnt, _until, locked = core._note_auth_failure("10.0.0.1")
        if locked:
            raise AssertionError("提前触发限流")
    count, _until, locked = core._note_auth_failure("10.0.0.1")
    other_count, _ou, other_locked = core._note_auth_failure("10.0.0.2")
    check("同一来源认证失败达到阈值后仅限制该来源 IP，其他来源不受影响",
          locked is True and count >= desktop_agent.AUTH_FAIL_LIMIT
          and core.auth_block_remaining("10.0.0.1") > 0 and core.auth_block_remaining("10.0.0.2") == 0
          and other_locked is False and other_count == 1, f"{count}/{other_count}")
    cleared = core.clear_auth_limits("10.0.0.1")
    check("解除认证限制：按来源解除并清空失败计数",
          cleared == 1 and core.auth_block_remaining("10.0.0.1") == 0
          and not core._auth_fail_times.get("10.0.0.1"))

    cid = "b" * 32
    desktop_agent._save_trusted(core.code, cid, "管理端A", "10.0.0.9")
    trusted_before = desktop_agent.is_trusted_client(cid, core.code)
    desktop_agent.revoke_trusted_client(cid, core.code)
    denied_status = (desktop_agent.is_trusted_client(cid, core.code),
                     desktop_agent.is_revoked_client(cid, core.code),
                     core._pair_status(cid, "", "10.0.0.9"))
    desktop_agent.restore_revoked_client(cid, core.code)
    restored_status = (desktop_agent.is_revoked_client(cid, core.code),
                       core._pair_status(cid, "", "10.0.0.9"),
                       desktop_agent.is_trusted_client(cid, core.code))
    check("移除信任后配对状态为 denied（拒绝自动重新配对），恢复允许后重新信任",
          trusted_before is True and denied_status == (False, True, "denied")
          and restored_status == (False, "allowed", True), f"{denied_status} / {restored_status}")

    err_denied = remote._response_error({"error": "等待确认或配对超时", "pair_denied": True})
    err_auth = remote._response_error({"error": "配对码错误或请求签名无效（失败 1/5）"})
    err_pair = remote._response_error({"error": "配对尚未完成，请重试", "pair_required": True})
    check("pair_denied 优先于普通配对/确认错误判定，配对码错误归为 auth",
          err_denied.kind == "pair_denied" and err_auth.kind == "auth" and err_pair.kind == "pair",
          f"{err_denied.kind}/{err_auth.kind}/{err_pair.kind}")

    denied_entry = devices._cache_entry(False, error_kind="pair_denied", error="对方已移除信任")
    auth_entry = devices._cache_entry(False, error_kind="auth", error="配对码已变更")
    check("设备探测缓存：pair_denied 使用延长 TTL，auth 缓存不自动过期",
          denied_entry.get("ttl") == devices.AUTH_TTL
          and devices._cache_alive((time.time(), denied_entry), time.time()) is True
          and devices._cache_alive((time.time() - devices.AUTH_TTL - 5, denied_entry), time.time()) is False
          and devices._cache_alive((time.time() - 99999, auth_entry), time.time()) is True)

    print("== 8. 本地 HTTP 接口（维护 / 审计 / 报告 / 恢复 / 快照 / UI 状态） ==")
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    http_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    http_thread.start()
    base = f"http://127.0.0.1:{httpd.server_port}"
    req = make_http(base)
    try:
        # 恢复上次对话 / 恢复提示 / 初始化首屏
        st, r = req("GET", "/api/chat/history?limit=10")
        check("GET /api/chat/history 返回可恢复对话",
              st == 200 and r.get("ok") and len(r.get("messages", [])) == 3
              and r["messages"][0].get("text") == "你好，恢复测试" and r.get("total") == 3, str(r)[:200])
        state.reset_report()
        state.add_report_entry({"kind": "user", "text": "LOCAL-API", "device": "本机",
                                "time": "2026-03-02 10:00:00"})
        state.add_report_entry({"kind": "user", "text": "REMOTE-API", "device": "远程B",
                                "device_id": "dev-b", "time": "2026-03-02 10:05:00"})
        st, init = req("GET", "/api/desktop/init")
        check("GET /api/desktop/init 返回 history / recovery_notes / policy",
              st == 200 and isinstance(init.get("history"), dict)
              and len(init["history"].get("messages", [])) == 3
              and isinstance(init.get("recovery_notes"), list) and "policy" in init,
              str(list(init.keys()))[:200])
        broken_api = DATA_DIR / "broken_api.json"
        broken_api.write_text("{bad api json", encoding="utf-8")
        util.load_json(broken_api, {}, quarantine=True)
        st, r = req("GET", "/api/recovery")
        check("GET /api/recovery 返回损坏隔离记录",
              st == 200 and any(n.get("file") == "broken_api.json" for n in r.get("notes", [])), str(r)[:200])
        st, r = req("POST", "/api/recovery/clear", {})
        st2, r2 = req("GET", "/api/recovery")
        check("POST /api/recovery/clear 清空恢复提示", st == 200 and st2 == 200 and r2.get("notes") == [])

        st, r = req("GET", "/api/report/summary")
        st_jan, r_jan = req("GET", "/api/report/summary?since=2026-03-02&until=2026-03-02")
        check("GET /api/report/summary 返回按设备统计与时间范围过滤",
              st == 200 and r.get("entries_total") == 2
              and any(d.get("id") == "dev-b" and d.get("entries") == 1 for d in r.get("devices", []))
              and st_jan == 200 and r_jan.get("entries_total") == 2,
              str(r)[:220])
        with patch.object(report.probes, "probe_system_overview", return_value=stub_ov):
            st, md_local, _h = req("GET", "/api/report?scope=current&device_id=local&download=1", raw=True)
            st_all, md_all_api, _h2 = req("GET", "/api/report?scope=all", raw=True)
        check("GET /api/report 支持 device_id 与 since/until 过滤",
              st == 200 and "LOCAL-API" in md_local and "REMOTE-API" not in md_local
              and st_all == 200 and "REMOTE-API" in md_all_api and "LOCAL-API" in md_all_api,
              md_local[:200])
        st, r = req("POST", "/api/report/clear", {"device_id": "dev-b"})
        st2, r2 = req("GET", "/api/report/summary")
        check("POST /api/report/clear 支持按 device_id 清理",
              st == 200 and r.get("removed") == 1 and r.get("remaining") == 1
              and st2 == 200 and r2.get("entries_total") == 1, str(r)[:200])

        st, r = req("GET", "/api/remote/audit?limit=1&offset=0")
        st_csv, csv_api, headers_csv = req("GET", "/api/remote/audit?format=csv&event=remote_call", raw=True)
        st_json, json_api, _hj = req("GET", "/api/remote/audit?format=json&device_id=dev-srv", raw=True)
        st_f, r_f = req("GET", "/api/remote/audit?event=auth_fail&since=2020-01-01")
        check("GET /api/remote/audit 支持筛选/分页与 CSV/JSON 导出",
              st == 200 and r.get("total") == 2 and r.get("has_more") is True and len(r.get("entries", [])) == 1
              and st_csv == 200 and "text/csv" in headers_csv.get("Content-Type", "")
              and "remote_call" in csv_api and "dev-srv" in csv_api
              and st_json == 200 and len(json.loads(json_api)) >= 1
              and st_f == 200 and r_f.get("total") == 1 and r_f["entries"][0].get("event") == "auth_fail",
              f"{st}/{st_csv}/{st_f}")
        st, r = req("DELETE", "/api/remote/audit")
        check("DELETE /api/remote/audit 清空审计日志", st == 200 and r.get("removed", 0) >= 2, str(r)[:160])

        # 维护接口
        st, r = req("GET", "/api/maintenance")
        st_pol, r_pol = req("POST", "/api/maintenance/policy", {"screenshot_keep_days": 12, "backup_keep_latest": 8})
        st_pv, r_pv = req("POST", "/api/maintenance/preview", {"targets": ["tmp", "hostinfo"],
                                                             "hostinfo_days": 0, "hostinfo_latest": 1})
        st_cl, r_cl = req("POST", "/api/maintenance/cleanup", {"targets": ["tmp"],
                                                             "hostinfo_days": 0, "hostinfo_latest": 1})
        check("维护接口：GET 返回 stats/policy，POST policy 保存，preview/cleanup 支持新参数",
              st == 200 and "stats" in r and "policy" in r
              and st_pol == 200 and r_pol.get("policy", {}).get("screenshot_keep_days") == 12
              and st_pv == 200 and "hostinfo" in r_pv.get("preview", {}).get("actions", {})
              and st_cl == 200 and "actions" in r_cl.get("result", {}), f"{st}/{st_pol}/{st_pv}/{st_cl}")
        with patch.object(maintenance, "open_data_dir", return_value={"path": str(DATA_DIR)}):
            st, r = req("POST", "/api/maintenance/open-data-dir", {})
        check("POST /api/maintenance/open-data-dir 返回数据目录路径",
              st == 200 and r.get("path") == str(DATA_DIR), str(r)[:160])

        # 快照详情与打开目录
        state.save_fixes(state.load_fixes() + [{"id": "fix-srv", "title": "服务端快照", "status": "done",
                                               "device_id": "local",
                                               "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}])
        srv_snap = DATA_DIR / "backups" / "fix-srv"
        srv_snap.mkdir(parents=True, exist_ok=True)
        (srv_snap / "fix.json").write_text("{}", encoding="utf-8")
        st, r = req("GET", "/api/fixes/fix-srv")
        with patch.object(maintenance, "open_backup_dir", return_value={"path": str(srv_snap)}):
            st_open, r_open = req("POST", "/api/fixes/fix-srv/open-backup", {})
        check("GET /api/fixes/<id> 返回快照清单，open-backup 打开快照目录",
              st == 200 and r.get("fix", {}).get("id") == "fix-srv"
              and r.get("backup", {}).get("exists") is True and r["backup"].get("files_count") == 1
              and st_open == 200 and r_open.get("path") == str(srv_snap), f"{str(r)[:180]} / {str(r_open)[:120]}")

        # ui-state 合并保存（含 cmd_history）
        st, r = req("PUT", "/api/ui-state", {"cmd_history": ["dir", "ipconfig"], "active_device": "local"})
        st2, r2 = req("PUT", "/api/ui-state", {"hide_thinking": True})
        st3, r3 = req("GET", "/api/ui-state")
        check("PUT /api/ui-state 合并保存并保留 cmd_history",
              st == 200 and st2 == 200 and st3 == 200
              and r3.get("cmd_history") == ["dir", "ipconfig"] and r3.get("hide_thinking") is True
              and r3.get("active_device") == "local", str(r3)[:200])

        print("== 9. 手动命令：高风险确认 / 强制继续 / 取消 / 单对话并发拦截 ==")
        risk_cmd = "Write-Output 'force-ok' # reg delete demo"
        check("高风险命令命中 lint 规则", bool(fixes.lint_commands(risk_cmd)))
        st, r = req("POST", "/api/command", {"command": risk_cmd, "device_id": "local"})
        st_force, rf = req("POST", "/api/command", {"command": risk_cmd, "device_id": "local",
                                                   "force": True, "request_id": "force-req-1"}, timeout=90)
        check("POST /api/command 高风险先返回 requires_confirm，force=true 后执行",
              st == 400 and r.get("requires_confirm") is True and isinstance(r.get("risk"), list)
              and len(r["risk"]) >= 1
              and st_force == 200 and rf.get("ok") is True and rf.get("request_id") == "force-req-1"
              and rf.get("exit_code") == 0 and "force-ok" in (rf.get("stdout") or "")
              and bool(rf.get("risk")), f"{str(r)[:160]} / {str(rf)[:200]}")

        cancel_result = {}

        def slow_command():
            try:
                code, data = req("POST", "/api/command",
                                 {"command": "Start-Sleep -Seconds 10; Write-Output 'late'",
                                  "device_id": "local", "request_id": "cmd-cancel-1"}, timeout=45)
                cancel_result["status"] = code
                cancel_result["data"] = data
            except Exception as exc:  # noqa: BLE001
                cancel_result["error"] = repr(exc)

        ct = threading.Thread(target=slow_command, daemon=True)
        ct.start()
        end = time.time() + 15
        while time.time() < end and "cmd-cancel-1" not in server._COMMAND_ACTIVE:
            time.sleep(0.05)
        active_cmd = "cmd-cancel-1" in server._COMMAND_ACTIVE
        st_stop, r_stop = req("POST", "/api/command/stop", {"request_id": "cmd-cancel-1"})
        ct.join(timeout=25)
        check("POST /api/command/stop 按 request_id 取消正在执行的命令并返回 cancelled",
              active_cmd and st_stop == 200 and r_stop.get("stopped") == 1 and not ct.is_alive()
              and cancel_result.get("status") == 200 and cancel_result.get("data", {}).get("cancelled") is True
              and cancel_result.get("data", {}).get("exit_code") == -3
              and cancel_result.get("data", {}).get("request_id") == "cmd-cancel-1",
              f"{str(r_stop)[:100]} / {str(cancel_result)[:240]}")

        stop_evt = threading.Event()

        def fake_iter(text, images, device=None, documents=None, cancel_check=None, retry=False, request_id=""):
            yield {"type": "token", "content": "正在处理…"}
            while not cancel_check():
                time.sleep(0.05)
            yield {"type": "done"}

        chat_result = {}

        def slow_chat():
            try:
                code, body, _headers = req("POST", "/api/chat", {"text": "慢任务", "request_id": "chat-1"},
                                           timeout=30, raw=True)
                chat_result["status"] = code
                chat_result["body"] = body
            except Exception as exc:  # noqa: BLE001
                chat_result["error"] = repr(exc)

        with patch.object(core_agent, "iter_agent_events", fake_iter):
            th = threading.Thread(target=slow_chat, daemon=True)
            th.start()
            end = time.time() + 15
            while time.time() < end and "chat-1" not in server._CHAT_ACTIVE:
                time.sleep(0.05)
            active_chat = "chat-1" in server._CHAT_ACTIVE
            st_busy, r_busy = req("POST", "/api/chat", {"text": "第二个任务", "request_id": "chat-2"})
            st_reset_busy, r_reset_busy = req("POST", "/api/chat/reset", {})
            st_stop_chat, r_stop_chat = req("POST", "/api/chat/stop", {"request_id": "chat-1"})
            th.join(timeout=15)
            st_reset, r_reset = req("POST", "/api/chat/reset", {})
        check("同一时间只允许一个 /api/chat，重复请求返回 409 chat_busy，排查中 reset 也返回 409",
              active_chat and st_busy == 409 and r_busy.get("code") == "chat_busy"
              and r_busy.get("busy_request_id") == "chat-1"
              and st_reset_busy == 409 and st_stop_chat == 200 and r_stop_chat.get("stopped") == 1
              and not th.is_alive() and chat_result.get("status") == 200
              and st_reset == 200 and r_reset.get("ok") is True and state.get_history() == [],
              f"{str(r_busy)[:160]} / reset_busy={st_reset_busy} / {str(chat_result)[:160]}")

        print("== 10. 旧备份清理保护执行中方案快照 ==")
        state.save_fixes(state.load_fixes() + [{"id": "fix-open", "title": "待确认方案", "status": "pending",
                                               "device_id": "local",
                                               "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}])
        open_dir = DATA_DIR / "backups" / "fix-open"
        open_dir.mkdir(parents=True, exist_ok=True)
        (open_dir / "fix.json").write_text("{}", encoding="utf-8")
        old_dir = DATA_DIR / "backups" / "fix-old"
        old_dir.mkdir(parents=True, exist_ok=True)
        (old_dir / "fix.json").write_text("{}", encoding="utf-8")
        old_ts = time.time() - 200 * 86400
        os.utime(old_dir, (old_ts, old_ts))
        os.utime(open_dir, (old_ts, old_ts))
        os.utime(srv_snap, (time.time(), time.time()))
        info = maintenance.backup_cleanup_candidates(0, 1)
        remove_names = [d.name for d, _size in info["remove"]]
        newest = max([p for p in (DATA_DIR / "backups").iterdir() if p.is_dir()],
                     key=lambda p: p.stat().st_mtime).name
        check("旧备份清理保留最近 N 个及待确认/执行中方案的执行前快照",
              newest not in remove_names and "fix-old" in remove_names
              and "fix-open" not in remove_names and info["skipped"] >= 1,
              f"remove={remove_names} newest={newest} skipped={info['skipped']}")
    finally:
        httpd.shutdown()
        httpd.server_close()

    print(f"\nALL PASS ({passed} checks)")


if __name__ == "__main__":
    main()
