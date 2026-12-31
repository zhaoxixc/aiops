"""真实模型联调测试：针对正在运行的「Windows AI助手」服务，
用当前配置的模型（OpenCode 同步过来的 dsv41-flash 等）走一遍：
  1. 状态检查（模型已配置）
  2. 模型连通性测试 (/api/config/test)
  3. 真实对话排查（SSE：工具调用 → 取证 → 最终结论）
  4. 导出报告抽查

用法:
  python tests/live_test.py [--url http://127.0.0.1:8765] [--prompt "..."]
"""
from __future__ import annotations

import argparse
import http.client
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROMPT = "帮我快速看一下这台电脑的内存占用和磁盘剩余空间，用工具查完告诉我有没有需要注意的。"


def call_json(method: str, url: str, body: dict | None = None, timeout: int = 300):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if data else {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--prompt", default=DEFAULT_PROMPT)
    args = parser.parse_args()
    base = args.url.rstrip("/")
    parsed = urllib.parse.urlparse(base)

    print("== 1. 服务状态 ==")
    st = call_json("GET", base + "/api/status")
    print(f"  模型: {st.get('model')} | 已配置接口: {st.get('base_url_configured')} | 待确认方案: {st.get('pending_count')}")
    if not st.get("base_url_configured"):
        print("  [FAIL] 模型接口尚未配置")
        sys.exit(1)

    print("== 2. 模型连通性测试 ==")
    t0 = time.time()
    r = call_json("POST", base + "/api/config/test", {})
    if not r.get("ok"):
        print(f"  [FAIL] {r.get('error')}")
        sys.exit(1)
    print(f"  [PASS] {time.time() - t0:.1f}s，模型回复: {r.get('reply', '')[:60]}")

    print("== 3. 真实对话排查（SSE 事件流）==")
    print(f"  提问: {args.prompt}")
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port or 80, timeout=300)
    conn.request("POST", "/api/chat",
                 body=json.dumps({"text": args.prompt, "images": []}).encode("utf-8"),
                 headers={"Content-Type": "application/json"})
    resp = conn.getresponse()
    if resp.status != 200:
        print(f"  [FAIL] HTTP {resp.status}: {resp.read().decode('utf-8', 'replace')[:300]}")
        sys.exit(1)

    t0 = time.time()
    events = []
    delta_chunks = 0
    delta_chars = 0
    reasoning_chars = 0
    for raw_line in resp:
        line = raw_line.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        try:
            ev = json.loads(line[5:].strip())
        except Exception:
            continue
        events.append(ev)
        et = ev.get("type")
        if et == "tool_start":
            print(f"  → 调用工具: {ev.get('label')} [{ev.get('name')}]")
        elif et == "tool_end":
            flag = "OK" if ev.get("ok") else "FAIL"
            print(f"  ← {flag}: {ev.get('label')} · {ev.get('summary')}")
        elif et == "assistant_delta":
            delta_chunks += 1
            delta_chars += len(ev.get("text") or "")
        elif et == "reasoning_delta":
            reasoning_chars += len(ev.get("text") or "")
        elif et == "proposal":
            print(f"  ★ 生成待确认方案: {ev.get('fix', {}).get('title')}")
        elif et == "error":
            print(f"  [ERROR] {ev.get('message')}")
        elif et == "final":
            print(f"  ✔ 最终回答已生成（{len(ev.get('content') or '')} 字）")
    resp.close()
    conn.close()

    types = [e.get("type") for e in events]
    final = next((e for e in events if e.get("type") == "final"), None)
    tool_rounds = types.count("tool_start")
    summary = {}
    for t in types:
        summary[t] = summary.get(t, 0) + 1
    print(f"  耗时 {time.time() - t0:.1f}s | 事件统计: " + ", ".join(f"{k}×{v}" for k, v in summary.items()))
    print(f"  流式输出：正文 {delta_chunks} 段 / {delta_chars} 字，思考过程 {reasoning_chars} 字")

    ok = bool(final) and types and types[-1] == "done" and tool_rounds >= 1 and "error" not in types
    if not ok:
        print("  [FAIL] 对话排查未按预期完成")
        sys.exit(1)
    print("  [PASS] 对话排查完成（工具调用 → 取证 → 结论 全链路正常）")

    out_dir = ROOT / "data" / "tmp"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "live_final.md"
    out_file.write_text(final.get("content") or "", encoding="utf-8")
    print(f"  最终回答已保存: {out_file}")

    print("== 4. 导出报告抽查 ==")
    with urllib.request.urlopen(base + "/api/report", timeout=60) as rp:
        md = rp.read().decode("utf-8", "replace")
    has_all = ("电脑排障报告" in md) and ("一句话结论" in md[:200000]) or ("查到的实测证据" in md) or ("实测证据" in md)
    print(f"  [{'PASS' if has_all else 'WARN'}] 报告 {len(md)} 字符，含本次对话记录: {'是' if args.prompt[:10] in md else '否'}")

    print("\n真实模型联调通过 ✅")


if __name__ == "__main__":
    main()
