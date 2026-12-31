# -*- coding: utf-8 -*-
"""SSH 终端 AI 助手：调用当前配置的模型，在指定的 SSH 会话中执行排查/安装任务。

流程：用户输入自然语言 → 模型通过 ssh_exec / ssh_read_screen / ssh_send_input 操作当前 SSH 会话 →
返回最终中文总结与执行步骤。v3.0.34 起改为流式实现：推理/正文增量、步骤开始与命令实时输出均通过事件
实时推送，供 HTTP SSE 接口与 Tk 直接消费；同时保留 run_task 非流式封装兼容旧调用。
"""
from __future__ import annotations

import json
import queue
import re
import threading
import time

from . import llm, state
from . import ssh_terminal as ssh

MAX_ROUND_LIMIT = 30
MAX_COMMAND_CHARS = 8000
MAX_STEP_OUTPUT = 4000

SSH_SYSTEM_PROMPT = """你是「Windows AI助手」的 SSH 终端助手，正在通过一个已经建立的 SSH 会话操作远程主机。

当前连接：{target}（会话 #{sid}；系统信息未知，请先自行探测）。

## 工作准则
1. 用户要求查看或完成某项任务时，直接调用工具在远程主机上执行命令（不要只在回答里给出命令而不执行）。
2. 使用 `ssh_exec` 执行命令并读取输出。先探测环境再动手：例如先 `command -v rz`、`which rz`、`cat /etc/os-release`、`uname -a` 等判断系统类型与包管理器，再选择对应安装命令。
3. 安装软件必须使用非交互参数（例如 apt-get install -y、yum install -y、dnf install -y、zypper -n install、apk add 等），避免需要确认/密码交互的命令；若命令需要较长时间，可把 timeout 设为 120～600 秒。
4. 用户说「如果没有就安装」时：先检查是否存在；已经存在就直接说明无需安装；不存在才执行安装并验证安装结果（如再次 `command -v`）。
5. 禁止执行明显破坏性命令（如 rm -rf /、mkfs、dd 写盘、格式化、diskpart、shutdown、reboot 等），也不要修改 SSH 配置或删除用户数据。
6. 同一命令失败时先看输出定位原因，最多重试 2 次；远程主机没有 sudo 权限或需要密码时如实说明。
7. 最终使用中文简洁总结：执行了哪些命令、关键输出、任务是否完成、后续建议。不要编造未实际执行的命令或输出。
"""

SSH_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "ssh_exec",
            "description": "在当前 SSH 会话的远程主机上执行一条 shell 命令并等待结束，返回命令输出文本。支持 Linux sh/bash 与 Windows PowerShell/cmd 常见命令；命令应尽量非交互（安装类请加 -y 等参数）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "要在远程主机上执行的完整命令"},
                    "timeout": {"type": "integer", "description": "等待命令结束的超时秒数（5-600，默认 60）"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ssh_read_screen",
            "description": "读取当前 SSH 终端屏幕最近的内容（用于查看尚未结束的命令输出或交互提示），返回纯文本。",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ssh_send_input",
            "description": "向当前 SSH 终端发送一行输入并回车（用于回答交互式提示，如确认 y/n）。一般情况优先使用非交互命令，不需要本工具。",
            "parameters": {
                "type": "object",
                "properties": {"text": {"type": "string", "description": "要发送的一行文本（会自动追加回车）"}},
                "required": ["text"],
            },
        },
    },
]

_BLOCKED_PATTERNS = [
    (re.compile(r"\brm\s+(-[a-z]*r[a-z]*f[a-z]*|-[a-z]*f[a-z]*r[a-z]*)\s+/(\s|$|\*)", re.I), "删除根目录"),
    (re.compile(r"\bmkfs(\.[a-z0-9]+)?\b", re.I), "格式化文件系统"),
    (re.compile(r"\bdd\b[^\n]*\bof=/dev/(sd|hd|vd|nvme|mmcblk)", re.I), "写入磁盘设备"),
    (re.compile(r"\b(shutdown|reboot|poweroff|halt)\b", re.I), "关机或重启"),
    (re.compile(r"\binit\s+[06]\b", re.I), "切换运行级别"),
    (re.compile(r"\bformat\s+[a-z]:", re.I), "格式化磁盘"),
    (re.compile(r"\bdiskpart\b", re.I), "磁盘分区操作"),
    (re.compile(r"\bdel\s+/[sqf]\b[^\n]*[a-z]:\\", re.I), "删除系统盘文件"),
    (re.compile(r"\brd\s+/s\b[^\n]*[a-z]:\\", re.I), "删除系统盘目录"),
    (re.compile(r"remove-item\b[^\n]*-recurse[^\n]*-force[^\n]*[a-z]:\\", re.I), "删除系统盘目录"),
    (re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:", re.I), "fork 炸弹"),
]


def blocked_reason(command: str) -> str:
    """返回高风险命令的拦截原因；安全返回空字符串。"""
    cmd = str(command or "")
    for pattern, label in _BLOCKED_PATTERNS:
        if pattern.search(cmd):
            return label
    return ""


def _content_text(content) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, dict):
                parts.append(str(part.get("text") or ""))
            elif isinstance(part, str):
                parts.append(part)
        return "".join(parts)
    return str(content)


def _normalize_assistant_message(msg: dict) -> dict:
    out = {"role": "assistant", "content": _content_text(msg.get("content")).strip()}
    tool_calls = msg.get("tool_calls") or []
    if tool_calls:
        norm_calls = []
        for i, tc in enumerate(tool_calls):
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function") or {}
            args = fn.get("arguments")
            if not isinstance(args, str):
                try:
                    args = json.dumps(args or {}, ensure_ascii=False)
                except Exception:  # noqa: BLE001
                    args = "{}"
            norm_calls.append({
                "id": tc.get("id") or ("ssh_call_%d" % i),
                "type": "function",
                "function": {"name": fn.get("name") or "", "arguments": args},
            })
        out["tool_calls"] = norm_calls
    return out


def _target_label(sess) -> str:
    user = (sess.user + "@") if sess.user else ""
    host = sess.host or "remote-host"
    port = (":%d" % sess.port) if sess.port not in (22, None) else ""
    name = (" · " + sess.name) if sess.name else ""
    return "%s%s%s%s" % (name, user, host, port)


def _step_display(step: dict) -> dict:
    out = dict(step)
    output = str(out.get("output") or "")
    if len(output) > MAX_STEP_OUTPUT:
        out["output"] = output[:MAX_STEP_OUTPUT] + "\n…（输出过长，已截断）"
        out["truncated"] = True
    return out


def _exec_tool(sess, name: str, args: dict, settings: dict, cancel_check=None, on_output=None) -> tuple[dict, dict]:
    """在会话中执行一个工具，返回 (step, tool_result_for_llm)。"""
    step = {"tool": name, "command": "", "ok": False, "output": "", "error": "", "duration_ms": 0,
            "timed_out": False, "blocked": False}
    started = time.monotonic()
    try:
        if name == "ssh_exec":
            command = str(args.get("command") or "")
            step["command"] = command
            if not command.strip():
                step["error"] = "命令为空"
                return step, {"ok": False, "error": "命令为空"}
            if len(command) > MAX_COMMAND_CHARS:
                step["error"] = "命令过长（最多 %d 字符）" % MAX_COMMAND_CHARS
                return step, {"ok": False, "error": step["error"]}
            reason = blocked_reason(command)
            if reason:
                step["blocked"] = True
                step["error"] = "已拦截高风险命令（%s），请改用安全、最小化的命令" % reason
                return step, {"ok": False, "blocked": True, "error": step["error"], "command": command}
            if not bool(settings.get("ai_exec_enabled", True)):
                step["error"] = "已在 SSH 设置中关闭「允许模型执行命令」"
                return step, {"ok": False, "error": step["error"]}
            try:
                timeout = float(args.get("timeout") or 60)
            except (TypeError, ValueError):
                timeout = 60.0
            timeout = max(5.0, min(600.0, timeout))
            res = sess.run_command(command, timeout=timeout, cancel_check=cancel_check, on_output=on_output)
            step["command"] = command
            step["ok"] = bool(res.get("ok"))
            step["output"] = str(res.get("output") or "")
            step["error"] = str(res.get("error") or "")
            step["timed_out"] = bool(res.get("timed_out"))
            step["cancelled"] = bool(res.get("cancelled"))
            step["truncated"] = bool(res.get("truncated"))
            step["alive"] = bool(res.get("alive"))
            return step, {
                "ok": step["ok"], "command": command, "output": step["output"],
                "timed_out": step["timed_out"], "truncated": step["truncated"],
                "cancelled": step["cancelled"], "error": step["error"],
                "hint": "若命令超时，可能是交互式提示或执行时间较长；安装命令请使用非交互参数（如 -y）。",
            }
        if name == "ssh_read_screen":
            with sess.cond:
                text = "\n".join(sess.screen.plain_lines())
            tail = text[-6000:]
            step["ok"] = True
            step["output"] = tail
            return step, {"ok": True, "output": tail}
        if name == "ssh_send_input":
            text = str(args.get("text") or "")
            if not text:
                step["error"] = "输入为空"
                return step, {"ok": False, "error": "输入为空"}
            ok = sess.write(text.rstrip("\r\n") + "\r")
            time.sleep(0.25)
            step["command"] = text
            step["ok"] = bool(ok)
            step["error"] = "" if ok else "输入发送失败（会话可能已断开）"
            return step, {"ok": bool(ok), "sent": text, "error": step["error"]}
        step["error"] = "未知工具：%s" % name
        return step, {"ok": False, "error": step["error"]}
    except Exception as exc:  # noqa: BLE001
        step["error"] = "执行工具失败：%s" % exc
        return step, {"ok": False, "error": step["error"]}
    finally:
        step["duration_ms"] = int((time.monotonic() - started) * 1000)


def _is_cancelled(cancel_check) -> bool:
    try:
        return bool(cancel_check and cancel_check())
    except Exception:  # noqa: BLE001
        return False


def _step_preview(name: str, args: dict) -> str:
    if name == "ssh_exec":
        return str(args.get("command") or "")
    if name == "ssh_send_input":
        return str(args.get("text") or "")
    if name == "ssh_read_screen":
        return "读取终端屏幕"
    return str(name or "")


def _exec_tool_events(sess, name: str, args: dict, settings: dict, cancel_check, index: int):
    """在工作线程执行工具，实时产出 step_output 事件；结束时 return (step, tool_result)。"""
    events: "queue.Queue" = queue.Queue()

    def on_output(text):
        events.put(("output", text))

    def worker():
        try:
            step, tool_result = _exec_tool(sess, name, args, settings, cancel_check, on_output=on_output)
        except Exception as exc:  # noqa: BLE001
            step = {"tool": name, "command": _step_preview(name, args), "ok": False, "output": "",
                    "error": "执行工具失败：%s" % exc, "duration_ms": 0, "timed_out": False, "blocked": False}
            tool_result = {"ok": False, "error": step["error"]}
        events.put(("done", (step, tool_result)))

    threading.Thread(target=worker, name="ssh-ai-tool", daemon=True).start()
    while True:
        kind, payload = events.get()
        if kind == "output":
            yield {"type": "step_output", "index": index, "output": payload}
        else:
            return payload


def _stream_round(cfg, messages, tools, llm_session, cancel_check, sink):
    """流式调用一轮模型，产出 reasoning/delta 事件，结束时 return 汇总后的 message。"""
    msg = None
    for ev in llm.chat_completion_stream(cfg, messages, tools=tools, session_id=llm_session,
                                         cancel_check=cancel_check):
        if not isinstance(ev, dict):
            continue
        et = str(ev.get("type") or "")
        if et == "done":
            msg = ev.get("message") or {}
        elif et in ("reasoning", "delta"):
            text = str(ev.get("text") or "")
            if not text:
                continue
            sink.setdefault(et, []).append(text)
            yield ev
    return msg


def _task_events_result(sid: str, task: str, cancel_check, request_id: str, max_rounds):
    """流式任务生成器：产出 reasoning/delta/answer_reset/step_start/step_output/step 事件，return 最终 result。"""
    result = {"ok": False, "answer": "", "steps": [], "rounds": 0, "cancelled": False,
              "error": "", "session_id": sid, "request_id": str(request_id or ""), "reasoning": ""}
    if not task:
        result["error"] = "请输入要交给模型的任务"
        return result
    sess = ssh.get_session(sid)
    if sess is None:
        result["error"] = "SSH 会话不存在或已关闭，请先连接后再让模型执行任务"
        return result
    if not sess.alive:
        result["error"] = "SSH 会话未连接或已断开，请先连接后再让模型执行任务"
        return result
    settings = ssh.get_settings()
    if not bool(settings.get("ai_exec_enabled", True)):
        result["error"] = "已在 SSH 终端「设置」中关闭「允许模型执行命令」，请先开启后再使用 AI 助手"
        return result
    try:
        cfg = state.get_config()
    except Exception as exc:  # noqa: BLE001
        result["error"] = "读取模型配置失败：%s" % exc
        return result
    limit = int(max_rounds or settings.get("ai_max_rounds") or 12)
    limit = max(1, min(MAX_ROUND_LIMIT, limit))
    system_prompt = SSH_SYSTEM_PROMPT.format(target=_target_label(sess), sid=sess.id[-6:])
    messages: list[dict] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": task},
    ]
    steps: list[dict] = []
    reasoning_parts: list[str] = []
    llm_session = "ssh-ai-" + (sess.id[-8:] or "session")
    rounds = 0
    answer = ""

    def finish_cancelled():
        result["cancelled"] = True
        result["error"] = "已停止"

    try:
        while rounds < limit:
            if _is_cancelled(cancel_check):
                finish_cancelled()
                break
            sink: dict = {"reasoning": [], "delta": []}
            msg = None
            stream = _stream_round(cfg, messages, SSH_TOOLS, llm_session, cancel_check, sink)
            try:
                while True:
                    try:
                        ev = next(stream)
                    except StopIteration as stop:
                        msg = stop.value
                        break
                    et = str(ev.get("type") or "")
                    text = str(ev.get("text") or "")
                    if not text:
                        continue
                    if et == "reasoning":
                        reasoning_parts.append(text)
                        yield {"type": "reasoning", "text": text}
                    elif et == "delta":
                        yield {"type": "delta", "text": text}
            except llm.LLMCancelled:
                finish_cancelled()
                break
            except llm.LLMError as exc:
                result["error"] = str(exc)
                break
            except Exception as exc:  # noqa: BLE001
                result["error"] = "调用模型时发生未预期错误：%s" % exc
                break
            if not isinstance(msg, dict):
                result["error"] = "模型返回格式无法解析"
                break
            assistant = _normalize_assistant_message(msg)
            tool_calls = assistant.get("tool_calls") or []
            content = assistant.get("content") or ""
            round_text = "".join(sink.get("delta") or [])
            if tool_calls:
                if round_text.strip():
                    yield {"type": "answer_reset"}
                messages.append(assistant)
                rounds += 1
                for idx, tc in enumerate(tool_calls):
                    if _is_cancelled(cancel_check):
                        finish_cancelled()
                        break
                    fn = tc.get("function") or {}
                    name = str(fn.get("name") or "")
                    raw_args = fn.get("arguments") or "{}"
                    try:
                        args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args or {})
                        if not isinstance(args, dict):
                            args = {}
                    except Exception:  # noqa: BLE001
                        args = {}
                    step_index = len(steps) + 1
                    yield {"type": "step_start", "index": step_index, "tool": name,
                           "command": _step_preview(name, args)}
                    tool_gen = _exec_tool_events(sess, name, args, settings, cancel_check, step_index)
                    step = None
                    tool_result = None
                    try:
                        while True:
                            try:
                                tev = next(tool_gen)
                            except StopIteration as stop:
                                step, tool_result = stop.value
                                break
                            yield tev
                    except Exception as exc:  # noqa: BLE001
                        step = {"tool": name, "command": _step_preview(name, args), "ok": False, "output": "",
                                "error": "执行工具失败：%s" % exc, "duration_ms": 0,
                                "timed_out": False, "blocked": False}
                        tool_result = {"ok": False, "error": step["error"]}
                    if step is None:
                        step = {"tool": name, "command": _step_preview(name, args), "ok": False, "output": "",
                                "error": "工具执行未返回结果", "duration_ms": 0,
                                "timed_out": False, "blocked": False}
                        tool_result = {"ok": False, "error": step["error"]}
                    steps.append(step)
                    yield {"type": "step", "index": len(steps), "step": _step_display(step)}
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.get("id") or ("ssh_call_%d_%d" % (rounds, idx)),
                        "content": json.dumps(tool_result, ensure_ascii=False),
                    })
                    if step.get("cancelled"):
                        finish_cancelled()
                        break
                if result["cancelled"]:
                    break
                continue
            if content:
                answer = content
                break
            # 模型既没有调用工具也没有正文：尝试关闭工具要求它直接总结
            rounds += 1
            messages.append({"role": "user", "content": "（系统提示：请不要调用工具，直接用中文总结上面的执行结果并回答用户。）"})
            break
        if not answer and not result["error"] and not result["cancelled"]:
            # 达到最大轮数或空回答：不带工具请求一次总结（同样流式输出）
            sink = {"reasoning": [], "delta": []}
            summary_messages = messages + [{
                "role": "user",
                "content": "（系统提示：已达到最大工具调用轮数或需要总结，请不要再调用工具，直接根据以上结果用中文给出最终回答。）",
            }]
            stream = _stream_round(cfg, summary_messages, None, llm_session, cancel_check, sink)
            final_msg = None
            try:
                while True:
                    try:
                        ev = next(stream)
                    except StopIteration as stop:
                        final_msg = stop.value
                        break
                    et = str(ev.get("type") or "")
                    text = str(ev.get("text") or "")
                    if not text:
                        continue
                    if et == "reasoning":
                        reasoning_parts.append(text)
                        yield {"type": "reasoning", "text": text}
                    elif et == "delta":
                        yield {"type": "delta", "text": text}
            except llm.LLMCancelled:
                finish_cancelled()
            except llm.LLMError as exc:
                result["error"] = str(exc)
            except Exception as exc:  # noqa: BLE001
                result["error"] = "调用模型时发生未预期错误：%s" % exc
            if not result["cancelled"] and not result["error"]:
                answer = _content_text((final_msg or {}).get("content")).strip()
                if not answer:
                    result["error"] = "模型没有返回正文内容，请重试或在「模型设置」中检查模型配置"
    except llm.LLMCancelled:
        finish_cancelled()
    except llm.LLMError as exc:
        result["error"] = str(exc)
    except Exception as exc:  # noqa: BLE001
        result["error"] = "调用模型时发生未预期错误：%s" % exc
    result["steps"] = steps
    result["rounds"] = rounds
    result["answer"] = answer
    result["reasoning"] = "".join(reasoning_parts)
    if result["cancelled"]:
        result["ok"] = False
    else:
        result["ok"] = bool(answer) and not result["error"]
    return result


def iter_task_events(session_id: str, text: str, cancel_check=None, request_id: str = "",
                     max_rounds: int | None = None):
    """流式执行 SSH AI 任务，依次产出事件，最后一个事件固定为 {"type": "done", "result": result}。

    事件类型：
      reasoning    {"text": "..."}                模型思考增量
      delta        {"text": "..."}                最终回答正文增量（若该轮随后调用工具会收到 answer_reset）
      answer_reset {}                             丢弃当前轮已流式输出的过程正文
      step_start   {"index", "tool", "command"}   开始执行某个工具步骤（UI 可显示执行中卡片）
      step_output  {"index", "output"}            执行中命令的实时输出片段
      step         {"index", "step": {...}}       某个工具步骤完成（含状态/耗时/输出）
      done         {"result": {...}}              全部结束（成功/失败/取消都会发送）
    """
    sid = str(session_id or "").strip()
    task = str(text or "").strip()
    result = yield from _task_events_result(sid, task, cancel_check, request_id, max_rounds)
    yield {"type": "done", "result": result}


def run_task(session_id: str, text: str, cancel_check=None, request_id: str = "",
             on_step=None, max_rounds: int | None = None) -> dict:
    """非流式封装：消费 iter_task_events 并返回完整结果字典（兼容旧调用与测试）。"""
    result = {"ok": False, "answer": "", "steps": [], "rounds": 0, "cancelled": False,
              "error": "", "session_id": str(session_id or "").strip(), "request_id": str(request_id or ""),
              "reasoning": ""}
    try:
        for ev in iter_task_events(session_id, text, cancel_check=cancel_check, request_id=request_id,
                                   max_rounds=max_rounds):
            if not isinstance(ev, dict):
                continue
            et = str(ev.get("type") or "")
            if et == "step" and on_step is not None:
                try:
                    on_step(ev.get("step") or {})
                except Exception:  # noqa: BLE001
                    pass
            elif et == "done":
                res = ev.get("result")
                if isinstance(res, dict):
                    result = res
    except llm.LLMCancelled:
        result["cancelled"] = True
        result["error"] = "已停止"
    except llm.LLMError as exc:
        result["error"] = str(exc)
    except Exception as exc:  # noqa: BLE001
        result["error"] = "调用模型时发生未预期错误：%s" % exc
    return result
