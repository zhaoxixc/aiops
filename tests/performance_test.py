"""性能回归基准：操作记录 revision 条件查询与分页 / 清理归档、对话历史投影缓存与分页、审计大日志查询缓存与哈希链校验。

用法: python tests/performance_test.py
"""
from __future__ import annotations

import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_perf_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"

from app import audit, fixes, state  # noqa: E402
import server  # noqa: E402

passed = 0


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print(f"  [PASS] {name} {extra}")
    else:
        print(f"  [FAIL] {name} {extra}")
        raise SystemExit(1)


def timed(fn):
    t0 = time.perf_counter()
    result = fn()
    return result, (time.perf_counter() - t0) * 1000.0


def _http_get(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.request("GET", path)
        resp = conn.getresponse()
        raw = resp.read()
        return resp.status, raw
    finally:
        conn.close()


def main():
    try:
        print("== 1. 操作记录：revision 缓存 / 条件查询 / 分页 / 清理归档 ==")
        now = datetime.now()
        items = []
        for i in range(1500):
            stamp = (now - timedelta(minutes=i % 70)).strftime("%Y-%m-%d %H:%M:%S")
            items.append({
                "id": "fix-%04d" % i, "title": "历史方案 %d" % i, "status": "done",
                "created_at": stamp, "finished_at": stamp,
                "problem": "故障描述" * 30, "solution": "修复思路" * 30,
                "commands": "Write-Output 'ok'\n" * 8, "stdout": "输出内容" * 300,
            })
        state.save_fixes(items)
        _, t_rev_cold = timed(state.fixes_revision)
        rev0, t_rev_warm = timed(state.fixes_revision)
        check("1500 条操作记录 revision 首次计算后命中缓存（热调用 < 50ms）",
              t_rev_warm < 50.0 and len(rev0) == 16,
              f"cold={t_rev_cold:.1f}ms warm={t_rev_warm:.2f}ms")
        kept, t_list = timed(fixes.list_fixes)
        arch = fixes.archive_info()
        check("list_fixes 自动清理到 200 条并归档 1300 条历史记录（耗时 < 5s）",
              len(kept) == fixes.HISTORY_LIMIT and arch.get("entries", 0) == 1300 and t_list < 5000.0,
              f"kept={len(kept)} archive={arch.get('entries')} time={t_list:.1f}ms")
        rev_after_prune, t_rev_prune = timed(state.fixes_revision)
        check("清理后 revision 变化且再次缓存命中（< 50ms）",
              rev_after_prune != rev0 and t_rev_prune < 50.0, f"warm={t_rev_prune:.2f}ms")
        target = kept[-1]["id"]
        state.update_fix(target, {"status": "skipped"})
        rev_changed = state.fixes_revision()
        check("单条更新后 revision 立即变化", rev_changed != rev_after_prune)

        httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        httpd.desktop_token = ""
        httpd.web_token = ""
        port = httpd.server_port
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            st, full_raw = _http_get(port, "/api/fixes")
            full = json.loads(full_raw)
            rev = full.get("revision") or ""
            (st2, small_raw), t_unchanged = timed(lambda: _http_get(port, "/api/fixes?since=" + rev))
            small = json.loads(small_raw)
            check("/api/fixes?since= 未变化响应为小响应（< 300 字节，远小于完整列表）且 unchanged=true",
                  st == 200 and st2 == 200 and small.get("unchanged") is True and small.get("fixes") == []
                  and len(small_raw) < 300 and len(full_raw) > 10000,
                  f"full={len(full_raw)}B unchanged={len(small_raw)}B time={t_unchanged:.1f}ms")
            st3, page_raw = _http_get(port, "/api/fixes?limit=20&offset=0")
            page = json.loads(page_raw)
            check("/api/fixes?limit=20 分页只返回 20 条并带 total / has_more",
                  st3 == 200 and len(page.get("fixes") or []) == 20 and page.get("total") == 200
                  and page.get("has_more") is True and len(page_raw) < len(full_raw) / 3,
                  f"page={len(page_raw)}B")

            print("== 2. 对话历史：展示投影缓存 / revision / 分页 ==")
            state.reset_history()
            messages = []
            for i in range(400):
                messages.append({"role": "user", "content": f"问题{i} " + "内容" * 120})
                messages.append({"role": "assistant", "content": f"回答{i} " + "答案" * 260})
            state.set_history(messages)
            h1, t_h_first = timed(lambda: state.get_display_history(200))
            h2, t_h_second = timed(lambda: state.get_display_history(200))
            check("800 条历史首次投影后再次读取命中缓存（热调用 < 50ms）且 revision 一致",
                  len(h1.get("messages") or []) == 200 and h2.get("revision") == h1.get("revision")
                  and len(h1.get("revision") or "") == 16 and h2.get("truncated") is True
                  and h2.get("has_more") is True and t_h_second < 50.0 and t_h_second < max(t_h_first, 0.01) * 2 + 5.0,
                  f"first={t_h_first:.1f}ms warm={t_h_second:.2f}ms")
            pg = state.get_display_history(50, offset=100)
            check("get_display_history(limit=50, offset=100) 返回 50 条分页并保持 has_more",
                  len(pg.get("messages") or []) == 50 and pg.get("has_more") is True
                  and pg.get("offset") == 100 and pg.get("total") == 800
                  and pg["messages"][-1]["text"].startswith("回答"), str(pg)[:160])
            st, full_h_raw = _http_get(port, "/api/chat/history?limit=200&device_id=local")
            hrev = json.loads(full_h_raw).get("revision") or ""
            (st2, small_h_raw), t_h_unchanged = timed(
                lambda: _http_get(port, "/api/chat/history?limit=200&device_id=local&since=" + hrev))
            small_h = json.loads(small_h_raw)
            check("/api/chat/history?since= 未变化响应为小响应（< 300 字节）且 unchanged=true",
                  st == 200 and st2 == 200 and small_h.get("unchanged") is True
                  and small_h.get("messages") == [] and len(small_h_raw) < 300
                  and len(full_h_raw) > 10000,
                  f"full={len(full_h_raw)}B unchanged={len(small_h_raw)}B time={t_h_unchanged:.1f}ms")

            print("== 3. 审计日志：大日志查询缓存 / 哈希链校验性能 ==")
            audit.clear_events()
            n_chain = 1200
            t0 = time.perf_counter()
            for i in range(n_chain):
                audit.log_event("remote_call", device_id="dev-%d" % (i % 10), method="ping", ok=True, seq=i)
            t_write = (time.perf_counter() - t0) * 1000.0
            chain_res, t_verify = timed(audit.verify_chain)
            check("写入 1200 条带哈希链审计记录并校验完整性（校验 < 2s）",
                  chain_res.get("ok") is True and chain_res.get("checked") == n_chain
                  and chain_res.get("broken") == 0 and t_verify < 2000.0,
                  f"write={t_write:.0f}ms verify={t_verify:.1f}ms")
            p1, t_q_cold = timed(lambda: audit.query_events(limit=100))
            p2, t_q_warm = timed(lambda: audit.query_events(limit=100))
            f1, t_f_cold = timed(lambda: audit.query_events(limit=100, device_id="dev-3"))
            f2, t_f_warm = timed(lambda: audit.query_events(limit=100, device_id="dev-3"))
            check("query_events 同一筛选条件二次命中缓存（< 50ms）且结果一致",
                  p1 == p2 and f1 == f2 and f1.get("total") == n_chain // 10
                  and p1.get("total") == n_chain and t_q_warm < 50.0 and t_f_warm < 50.0,
                  f"all cold={t_q_cold:.1f}ms warm={t_q_warm:.2f}ms; filter cold={t_f_cold:.1f}ms warm={t_f_warm:.2f}ms")

            # 20000 行大日志（约 3MB）：加载 + 查询 + 导出筛选
            audit.clear_events()
            legacy_line = json.dumps({"time": "2026-12-31 10:00:00", "event": "remote_call",
                                      "device_id": "dev-x", "method": "run_json", "ok": True,
                                      "summary": "script_sha256=abcdef123456 timeout=60 first=Get-Process"},
                                     ensure_ascii=False, separators=(",", ":"))
            n_big = 20000
            audit.AUDIT_PATH.write_text("\n".join([legacy_line] * n_big) + "\n", encoding="utf-8")
            big_q, t_big_cold = timed(lambda: audit.query_events(limit=100, event="remote_call"))
            big_q2, t_big_warm = timed(lambda: audit.query_events(limit=100, event="remote_call"))
            big_verify, t_big_verify = timed(audit.verify_chain)
            check(f"20000 行遗留审计日志查询与重复查询命中缓存（< 50ms）/ 完整性校验兼容遗留记录",
                  big_q.get("total") == n_big and big_q2.get("total") == n_big and t_big_warm < 50.0
                  and big_verify.get("ok") is True and big_verify.get("legacy") == n_big
                  and big_verify.get("checked") == 0 and t_big_cold < 5000.0,
                  f"20000 行 cold={t_big_cold:.0f}ms warm={t_big_warm:.2f}ms verify={t_big_verify:.1f}ms")
        finally:
            httpd.shutdown()
            httpd.server_close()
        print(f"\n性能回归基准全部通过：{passed} 项检查")
    finally:
        if not os.environ.get("ITEXE_KEEP_TEST_DATA"):
            shutil.rmtree(DATA_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
