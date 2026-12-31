"""本地 Mock OpenAI 兼容服务（仅用于离线自测，不依赖任何第三方包）。

用法: python tests/mock_llm.py [port]
行为:
  - 无 tools 的请求（测试连接）→ 返回 "正常"
  - 有 tools 的请求 → 依次模拟：第1轮调用 system_overview + device_errors，
    第2轮调用 propose_fix，第3轮输出最终 Markdown 结论
  - 支持 stream=true 的 SSE 流式响应（含 thinking 推理增量、正文增量、tool_calls 分片）
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FINAL_TEXT = """## 一句话结论

经实测，这台电脑当前**没有声卡驱动**（错误码 28），与触摸板问题相互独立；下面给出可审批的修复方案。

## 查到的实测证据

| 项目 | 实测结果 |
| --- | --- |
| 设备 | Intel High Definition Audio (Realtek ALC257) |
| 状态 | Status = Error，错误码 28（驱动程序未安装） |
| 内存占用 | {ram}% |
| 操作系统 | {os} |

## 修复方案

1. 已生成待确认方案「测试修复方案（mock）」，请在右侧点击「批准并执行」或「跳过」。
2. 该方案只做演练输出，不改动任何系统设置。
"""

REASONING_TEXT = "先核对工具返回的系统总览与异常设备信息，确认证据完整，再按「一句话结论 / 实测证据 / 修复方案」的结构整理回答。"


def _chunks(text, size):
    return [text[i:i + size] for i in range(0, len(text), size)] or [""]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # 静默
        pass

    def _send(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---------------- 流式（SSE）helpers
    def _start_sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def _sse(self, obj):
        self.wfile.write(("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8"))
        self.wfile.flush()

    def _sse_chunk(self, model, delta, finish_reason=None):
        self._sse({
            "id": "chatcmpl-mock", "object": "chat.completion.chunk", "created": int(time.time()),
            "model": model,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
        })

    def _end_sse(self):
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def _stream_text(self, model, text, reasoning=""):
        self._start_sse()
        self._sse_chunk(model, {"role": "assistant", "content": ""})
        if reasoning:
            for piece in _chunks(reasoning, 18):
                self._sse_chunk(model, {"reasoning_content": piece})
                time.sleep(0.003)
        for piece in _chunks(text, 16):
            self._sse_chunk(model, {"content": piece})
            time.sleep(0.003)
        self._sse_chunk(model, {}, "stop")
        self._end_sse()

    def _stream_tool_calls(self, model, calls):
        """calls: [(call_id, name, args_str), ...] —— 模拟 OpenAI 的 tool_calls 分片增量。"""
        self._start_sse()
        self._sse_chunk(model, {"role": "assistant", "content": ""})
        for idx, (cid, name, args) in enumerate(calls):
            self._sse_chunk(model, {"tool_calls": [
                {"index": idx, "id": cid, "type": "function",
                 "function": {"name": name, "arguments": ""}}]})
            for piece in _chunks(args, 24):
                self._sse_chunk(model, {"tool_calls": [
                    {"index": idx, "function": {"arguments": piece}}]})
                time.sleep(0.002)
        self._sse_chunk(model, {}, "tool_calls")
        self._end_sse()

    # ---------------- 请求处理
    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            body = {}
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send({"error": {"message": "not found"}}, 404)
            return

        messages = body.get("messages") or []
        tools = body.get("tools") or []
        model = body.get("model") or "mock-model"
        stream = bool(body.get("stream"))

        def reply(message):
            self._send({
                "id": "chatcmpl-mock", "object": "chat.completion", "created": int(time.time()), "model": model,
                "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
            })

        if not tools:
            if stream:
                self._stream_text(model, "正常")
            else:
                reply({"role": "assistant", "content": "正常"})
            return

        tool_rounds = sum(1 for m in messages if m.get("role") == "assistant" and m.get("tool_calls"))

        # SSH 终端 AI 助手：工具列表仅包含 ssh_* 时走独立的模拟分支
        tool_names = {(t.get("function") or {}).get("name") for t in tools if isinstance(t, dict)}
        if "ssh_exec" in tool_names:
            if tool_rounds == 0:
                ssh_args = json.dumps({"command": "echo ITEXE-AI-OK", "timeout": 20}, ensure_ascii=False)
                calls = [("call_ssh_1", "ssh_exec", ssh_args)]
                if stream:
                    self._stream_tool_calls(model, calls)
                else:
                    reply({
                        "role": "assistant", "content": "",
                        "tool_calls": [
                            {"id": cid, "type": "function", "function": {"name": name, "arguments": args}}
                            for cid, name, args in calls
                        ],
                    })
                return
            last_output = ""
            for m in reversed(messages):
                if m.get("role") == "tool":
                    try:
                        data = json.loads(m.get("content") or "{}")
                        last_output = str(data.get("output") or data.get("error") or "")
                    except Exception:
                        last_output = str(m.get("content") or "")
                    break
            answer = "已完成：命令输出 " + (last_output.strip() or "（空）")
            if stream:
                self._stream_text(model, answer)
            else:
                reply({"role": "assistant", "content": answer})
            return

        if tool_rounds == 0:
            calls = [
                ("call_1", "system_overview", "{}"),
                ("call_2", "device_errors", "{}"),
            ]
            if stream:
                self._stream_tool_calls(model, calls)
            else:
                reply({
                    "role": "assistant", "content": "",
                    "tool_calls": [
                        {"id": cid, "type": "function", "function": {"name": name, "arguments": args}}
                        for cid, name, args in calls
                    ],
                })
            return

        if tool_rounds == 1:
            args = {
                "title": "测试修复方案（mock，仅演练）",
                "problem": "这是 mock 模型生成的演练方案：声卡设备报告错误码 28（驱动未安装），系统里没有匹配驱动。",
                "solution": "本方案只在终端输出一行文字用于验证审批与执行链路，不改动任何系统设置；批准前会自动备份当前设备状态快照。",
                "commands": "Write-Output 'hello from pc-troubleshoot-assistant'\nWrite-Output 'fix executed'",
                "rollback_instructions": "本方案未改动系统，无需还原；如需验证可自动还原，可点击「一键还原」按钮。",
                "rollback_commands": "Write-Output 'rollback executed'",
            }
            args_json = json.dumps(args, ensure_ascii=False)
            calls = [("call_3", "propose_fix", args_json)]
            if stream:
                self._stream_tool_calls(model, calls)
            else:
                reply({
                    "role": "assistant", "content": "",
                    "tool_calls": [
                        {"id": cid, "type": "function", "function": {"name": name, "arguments": args_json}}
                    ],
                })
            return

        # 从工具消息里取一些真实数据填充最终回答
        os_name, ram = "Windows", "?"
        for m in messages:
            if m.get("role") == "tool":
                try:
                    data = json.loads(m.get("content") or "{}")
                    d = data.get("data") or {}
                    if "OS" in d:
                        os_name = d.get("OS") or os_name
                        ram = d.get("RamUsedPct") if d.get("RamUsedPct") is not None else ram
                except Exception:
                    pass
        final_text = FINAL_TEXT.format(os=os_name, ram=ram)
        if stream:
            self._stream_text(model, final_text, reasoning=REASONING_TEXT)
        else:
            reply({"role": "assistant", "content": final_text})


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8799
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.daemon_threads = True
    print(f"mock llm listening on http://127.0.0.1:{port}/v1", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
