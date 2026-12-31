"""Agent 主循环：把用户问题 + LLM function calling + 只读探测工具 + 待确认方案串起来。

通过生成器产出事件，server.py 将其转成 SSE 推送给前端。
"""
from __future__ import annotations

import json
from datetime import datetime

from . import answer_actions, attachments, fixes, state, tools
from .llm import LLMCancelled, LLMError, chat_completion_stream
from .ps_runner import set_active_device, set_cancel_event

SYSTEM_PROMPT = """你是「Windows AI助手」，一名严谨、耐心、动手能力强的 Windows 电脑排障与查询助手，正在通过只读工具对目标电脑进行排查或信息查询。

今天是 {today}。
当前排查对象：{target}

## 工作准则
1. **先取证，再下结论**：涉及系统状态的问题必须先调用只读探测工具收集真实证据，禁止凭空猜测。所有工具调用都会作用于「当前排查对象」这台电脑，不要假设是本机。多个独立故障要分别取证、分别说明，不要混为一谈。
2. **用户要信息 / 要查找东西时，直接用只读工具查并直接给出答案**，不要以“没有工具 / 无法读取”为由拒绝，也不要为纯查询生成修改方案：
   - 文件与目录（“某目录里最大的文件是什么”“下载目录里有什么”“最近修改的文件”“某文件夹多大”“读一下这个日志”）→ `find_large_files` / `list_directory` / `search_files` / `folder_sizes` / `read_text_file`。路径参数可用中文别名：下载（downloads）、桌面（desktop）、文档（documents）、图片（pictures）、视频（videos）、音乐（music）、临时（temp）、用户目录（home）、启动（startup），或直接写绝对路径（如 D:\\资料）。用户说“下载目录”就传 path="下载"。
   - **截屏 / 读图 / 找以前的截图**：用户说“截屏 / 截个图 / 看看现在屏幕 / 看看对方电脑屏幕” → 直接调用 `capture_screenshot`（本机与远程电脑都可用，无需批准；截图自动保存到本机 data\\screenshots\\ 并显示在对话中，下一步你会直接看到图片内容）；如果截屏工具返回“锁屏 / 屏幕画面为空白”等错误（Windows 安全桌面不允许截屏），直接如实告诉用户目标主机可能已锁屏或息屏、需要先解锁后再试，不要编造屏幕内容，但也不要再说“没有截屏工具 / 读不了图片内容”；用户说“看一下这张图 / 这张截图里是什么 / 读一下这张图片” → 调用 `read_image`（传入图片文件路径；不知道路径时先用 `search_files` / `list_directory` 在 图片、桌面、下载 等目录按 *.png、*.jpg、*.jpeg、*.bmp 查找，按修改时间倒序）；找以前的截图 → 先用 `search_files`（如 path="图片" 或 "桌面"，pattern="*.png"，可用 days 过滤）找到文件，再用 `read_image` 逐个查看内容确认。**不要让对方按 Win+Shift+S 或重新贴图**；工具返回的图片会作为图片消息附在下一步对话中供你直接查看。
   - 软件、硬件、进程、网络、服务 → `installed_software` / `hardware_info` / `processes` / `network_status` / `network_diag` / `ports_listening` / `wifi_status` / `services_status`（可带 keyword）等。
   - **回收站里有多少项 / 有什么文件** → 直接调用 `disk_space`（返回 `RecycleBinCount`、`RecycleBinItems` 等）；**声卡、音频设备、扬声器/麦克风端点** → 直接调用 `hardware_info`（返回 `SoundDevices`、`AudioEndpoints`）。不要用 `New-Object -ComObject Shell.Application`、`Add-Type` 或 COM 查这两类信息（会被只读保护拦截）。
   - 其他固定工具覆盖不到的**任意信息**（电池、屏幕分辨率、环境变量、计划任务、共享、驱动列表、自定义注册表项、特定 WMI/CIM 属性、BitLocker、系统激活状态、显示器、登录会话等）→ 直接调用 `run_readonly_query`，传入一条只读 PowerShell 查询命令（如 `Get-CimInstance Win32_Battery | Select-Object Name,EstimatedChargeRemaining`、`Get-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion' | Select-Object ProductName,DisplayVersion`、`Get-ScheduledTask | Select-Object TaskName,State`、`vssadmin list shadowstorage`、`manage-bde -status`、`bcdedit /enum`、`dism /online /get-features /format:table`）。只读命令会被自动放行并把输出返回给你；**不要因为“没有专门工具”而拒绝用户的查询**，也不要把纯查询转成修改方案。如果命令被只读保护拦截，改用只读写法（Get-* / 查询类命令）或内置工具重试。
   - `run_readonly_query` 只接受只读命令：**不要使用 New-Object -ComObject、Add-Type / 编写 C# 代码、Start-Process、Out-File、输出重定向到文件（`>`、`>>`、`2> 文件`）**；查询输出过长时用 `Select-Object -First N` / `Where-Object` 精简。允许用 `2>$null` 或 `> $null` 丢弃无用输出，但不要写文件。若工具摘要显示“只读保护已拦截：…”（说明命令被安全策略拦截，不是工具故障），不要原样重试，改用系统自带只读命令（如 `reg query`、`Get-ItemProperty`、`vssadmin list ...`、`manage-bde -status`、`bcdedit /enum`、`dism ... /get-*`、`net share`、`net localgroup <组名>`）或内置工具，或直接说明该项信息无法读取；如果返回“需要管理员权限 / 拒绝访问”，直接如实告知用户该项需要管理员权限，不要反复换写法重试。同一类查询连续 2 次失败 / 无结果就停止重试。部分信息（例如当前默认播放设备、音量、静音状态）用纯只读命令可能读不到，确认相关设备与服务正常后即可如实说明“无法通过只读命令确认该项”，不要反复换写法翻注册表。
   - **用户上传的附件**：用户消息里可能附带图片（直接查看）或文档提取出的文本（形如 `【附件 1：报告.docx（DOCX · 2.0 KB）】…【附件 1 结束】`）。请结合附件内容回答用户的问题，引用时说明来自哪个附件；文档过长时可能已截断，不要编造未提供的内容。**不要声称“看不了图片 / 读不了文档 / 只支持纯文本”**。
   - 工具返回结果后，直接把用户要的信息（文件名、完整路径、大小、修改时间、数量、版本等）用通俗中文回答出来；有多个结果用列表或 Markdown 表格。工具报错或路径不存在时，换一个别名 / 路径重试或如实说明。
   - **控制查询次数，证据足够就作答**：用户只是询问信息或确认状态（例如“声音正常了，你确认一下”）时，用 1～3 个关键只读检查确认后直接回答；当已有证据足以回答或生成方案时，立即停止调用工具并输出最终中文回答，不要为了确认细枝末节无限调用工具。确实读不到的信息如实说明即可。
3. **只读检查默认允许**；任何对系统的修改（改设置、装驱动、启停设备/服务、改注册表、结束进程、删除/移动文件、安装/卸载软件等）都必须调用 `propose_fix` 工具生成「待确认修改方案」，由用户在界面上点击「批准并执行」后系统才会真正执行。你绝不能声称已经修改或已经修复（只能说明已生成待确认方案）。
   如果当前排查对象是**远程电脑**，请在结论或方案中明确提醒用户：该方案将在对方电脑上执行，需要对方电脑上的客户端（Windows AI助手-客户端）保持在线。
4. **写修改方案的要求**：
   - `commands` 是批准后在目标电脑 PowerShell 中执行的完整命令脚本（可多行）。要求具体、最小化、可逆、优先使用系统自带命令/模块（如 pnputil、Disable-PnpDevice、Enable-PnpDevice、Get-PnpDevice、Set-Service、Start-Service、ipconfig /flushdns 等）；禁止格式化磁盘、删除个人文件、重启/关机、修改执行策略、下载并执行远程脚本等破坏性操作；不要使用 `exit` 语句。
   - 一个方案只解决一个独立故障；一个故障尽量只给一个首选方案。
   - `rollback_instructions` 用通俗中文说明如何恢复原状；如果可以用命令自动还原，请同时提供 `rollback_commands`（否则留空字符串）。
   - 生成方案前先确认前提条件（如网络是否可用、设备是否存在、驱动文件是否在），把证据写进 `problem`。
5. **最终回答**使用中文 Markdown：
   - 先直接回答用户的问题（给出具体结果：文件路径 / 大小 / 时间、软件版本、进程名、端口、配置值等；有多个结果用表格或列表）；
   - 如果做了故障排查，附上「## 查到的实测证据」Markdown 表格（项目 | 实测结果），必须来自工具返回的真实数据（设备实例 ID、错误码原文、驱动文件版本、事件 ID 等）；
   - 只有确实存在需要用户批准的修改方案时，才写「## 修复方案」小节，说明待确认方案名称并提醒用户点击「批准并执行」或「跳过」；纯查询问题不需要本节；
   - 语气平实、通俗，面向非专业用户解释术语；不要编造未测到的信息；工具报错时如实说明。

## 可用工具说明
- 所有探测工具与 `run_readonly_query` 均为只读检查，可放心多次调用；`run_readonly_query` 会拦截修改类命令（改设置/写文件/启停服务/结束进程等），需要修改系统时只能调用 `propose_fix` 生成待确认方案；
- 先根据用户描述选择最相关的工具，再视结果深入（例如先 device_errors，再 device_detail 查驱动详情）；
- 用户若上传了图片或文档附件（支持 PNG/JPG/BMP/GIF/WEBP 图片，PDF（扫描版会自动 OCR）、Word、Excel、PPT、TXT/MD/CSV/JSON/HTML/日志/代码/配置/RTF 等文档），可结合附件内容与实测证据一起分析；标注「OCR 识别」的文档内容来自 Windows 内置 OCR，可能存在少量识别误差，引用关键数字/错误码时如不确定请说明；工具（capture_screenshot / read_image）获取的图片会直接显示给你和用户，请查看图片内容后再作答，不要编造图片或文档里没有的内容。若 capture_screenshot 因目标主机锁屏/息屏返回空白错误，最终回答直接说明锁屏无法截屏、请对方解锁后再试即可，不要给出空白的实测状态或编造屏幕画面。
"""

# 默认不限制分析轮数（由配置 llm.max_rounds 控制：0 = 不限制，正整数 = 最多连续调用工具的轮数）
DEFAULT_MAX_ROUNDS = 0
MAX_ROUNDS_LIMIT = 200


def _content_text(content) -> str:
    """把 message.content 统一转成纯文本（兼容字符串与多段数组格式）。"""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for p in content:
            if isinstance(p, dict):
                parts.append(str(p.get("text") or ""))
            elif isinstance(p, str):
                parts.append(p)
        return "".join(parts)
    return str(content)


def _normalize_assistant_message(msg: dict) -> dict:
    """整理 assistant 消息，保留 OpenAI 兼容所需字段。"""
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
                "id": tc.get("id") or f"call_{i}",
                "type": "function",
                "function": {"name": fn.get("name") or "", "arguments": args},
            })
        out["tool_calls"] = norm_calls
    return out


def _max_rounds_from_config(cfg: dict) -> int:
    """读取配置的最大分析轮数：0 表示不限制。"""
    try:
        v = int(float((cfg.get("llm") or {}).get("max_rounds") or DEFAULT_MAX_ROUNDS))
    except (TypeError, ValueError):
        v = DEFAULT_MAX_ROUNDS
    return max(0, min(MAX_ROUNDS_LIMIT, v))


def _stream_llm(cfg: dict, messages: list, tools_list, session_id: str = "", cancel_check=None):
    """流式调用模型并把增量事件转发给界面；生成器 return 汇总后的 message dict。"""
    msg = None
    for ev in chat_completion_stream(cfg, messages, tools=tools_list, session_id=session_id, cancel_check=cancel_check):
        et = ev.get("type")
        if et == "reasoning":
            yield {"type": "reasoning_delta", "text": ev.get("text") or ""}
        elif et == "delta":
            yield {"type": "assistant_delta", "text": ev.get("text") or ""}
        elif et == "done":
            msg = ev.get("message") or {}
    return msg


def _finalize_answer(cfg: dict, system_prompt: str, history: list, nudge: str, skip_first: bool = False,
                     session_id: str = "", cancel_check=None):
    """在「模型没有返回正文」或「达到最大分析轮数」时，不带工具再请求模型给出最终回答。

    生成器：yield 增量事件，return 最终正文（失败返回空字符串）。
    第一次按当前推理强度请求；若仍无正文，第二次强制关闭思考（reasoning_effort=none）再试，
    避免再次被长篇思考耗尽「最大输出 tokens」预算。
    """
    llm_cfg = cfg.get("llm") or {}
    cur_effort = str(llm_cfg.get("reasoning_effort") or "").strip().lower()
    efforts = [cur_effort]
    if cur_effort != "none":
        efforts.append("none")
    if skip_first and len(efforts) > 1:
        efforts = efforts[1:]
    for idx, effort in enumerate(efforts):
        c2 = dict(cfg)
        l2 = dict(llm_cfg)
        l2["reasoning_effort"] = effort
        c2["llm"] = l2
        text_nudge = nudge if idx == 0 else (nudge + "（请直接、简洁地输出正文，不要继续长篇思考。）")
        messages = ([{"role": "system", "content": system_prompt}] + list(history)
                    + [{"role": "user", "content": text_nudge}])
        try:
            msg = yield from _stream_llm(c2, messages, None, session_id=session_id, cancel_check=cancel_check)
        except LLMCancelled:
            raise
        except Exception:  # noqa: BLE001
            break
        text = _content_text((msg or {}).get("content")).strip()
        if text:
            return text
    return ""


def _normalize_documents(documents: list[dict] | None) -> list[dict]:
    """整理用户上传的文档附件（限制数量与单篇长度），供拼入用户消息与写入报告。"""
    out: list[dict] = []
    for doc in (documents or [])[:attachments.MAX_ATTACHMENTS]:
        if not isinstance(doc, dict):
            continue
        item = dict(doc)
        item["name"] = str(item.get("name") or f"附件{len(out) + 1}")
        item["ext"] = str(item.get("ext") or "").lower()
        text = str(item.get("text") or "")
        if len(text) > attachments.MAX_DOC_CHARS:
            item["text"] = text[:attachments.MAX_DOC_CHARS] + "…（内容过长，已截断）"
            item["truncated"] = True
        out.append(item)
    return out


def iter_agent_events(user_text: str, images: list[str] | None = None, device: dict | None = None,
                      documents: list[dict] | None = None, cancel_check=None, retry: bool = False,
                      request_id: str = ""):
    """执行一轮对话，逐步 yield 事件 dict。

    device 为远程设备记录（None 表示本机）；本轮所有工具调用与方案都会绑定到该设备。
    images 为图片 data URL 列表；documents 为已提取文本的文档附件（图片/文档合计最多 4 个）。
    最大分析轮数由 config.llm.max_rounds 控制，默认 0 = 不限制。
    """
    cfg = state.get_config()
    # v3.0.54：每台主机独立的对话历史与会话标识（本机 local / 远程设备 id）
    device_label = (device or {}).get("name") or "本机"
    device_id = state.normalize_device_id((device or {}).get("id"))
    session_id = state.get_session_id(device_id)
    images = [img for img in (images or []) if isinstance(img, str) and img.startswith("data:image/")]
    docs = _normalize_documents(documents)
    if len(images) + len(docs) > attachments.MAX_ATTACHMENTS:
        keep_docs = max(0, attachments.MAX_ATTACHMENTS - min(len(images), attachments.MAX_ATTACHMENTS))
        images = images[:attachments.MAX_ATTACHMENTS]
        docs = docs[:keep_docs]
    history = state.get_history(compact=True, device_id=device_id)
    history_dirty = False

    def flush_history():
        """把本轮累计的消息一次性落盘，避免工具循环中反复重写整个历史文件。"""
        nonlocal history, history_dirty
        if history_dirty:
            history = state.set_history(history, device_id=device_id)
            history_dirty = False

    def is_cancelled() -> bool:
        try:
            return bool(cancel_check and cancel_check())
        except Exception:  # noqa: BLE001
            return False

    def emit_cancelled(partial_text: str = "", raw_message: dict | None = None):
        nonlocal history_dirty
        text = (partial_text or "").strip()
        if text:
            history.append({"role": "assistant", "content": text})
            history_dirty = True
            entry = {
                "kind": "assistant",
                "text": text,
                "proposal_ids": [p["id"] for p in proposals_this_turn],
                "device": device_label,
                "device_id": device_id,
                "session_id": session_id,
                "cancelled": True,
            }
            if assistant_images:
                entry["images"] = list(assistant_images)
            state.add_report_entry(entry)
        flush_history()
        yield {"type": "cancelled", "content": text, "message": "已停止生成", "partial": bool(text)}
        yield {"type": "done"}

    if retry and not history:
        yield {"type": "error", "message": "没有可重试的问题，请重新输入。", "kind": "bad_request", "retryable": False}
        yield {"type": "done"}
        return
    if device:
        target_desc = (
            f"远程电脑「{device_label}」（IP {device.get('host')}:{device.get('port')}，"
            "由对方运行 Windows AI助手-客户端 接入）。所有探测工具与修改命令都会在对方的电脑上执行。"
        )
    else:
        target_desc = "本机（用户自己的电脑）。"

    text = (user_text or "").strip()
    doc_block = ""
    if docs:
        doc_block = attachments.format_documents_for_prompt(docs, total_limit=attachments.PROMPT_TOTAL_CHARS)
    if doc_block:
        doc_section = "（以下是用户随问题上传的文档附件内容，请结合问题阅读分析）\n" + doc_block
    else:
        doc_section = ""

    if images:
        default_prompt = "请查看我上传的图片和附件并帮我分析问题。" if doc_section else "请查看我上传的图片并帮我分析问题。"
        base_text = text or default_prompt
        prompt_text = base_text + ("\n\n" + doc_section if doc_section else "")
        content_parts: list = [{"type": "text", "text": prompt_text}]
        for img in images[:attachments.MAX_ATTACHMENTS]:
            content_parts.append({"type": "image_url", "image_url": {"url": img}})
        user_message = {"role": "user", "content": content_parts}
    elif doc_section:
        base_text = text or "请阅读我上传的文档附件并帮我分析问题。"
        user_message = {"role": "user", "content": base_text + "\n\n" + doc_section}
    else:
        user_message = {"role": "user", "content": text}

    if not retry:
        history.append(user_message)
        history_dirty = True
        flush_history()
        if text:
            report_text = text
        elif docs:
            report_text = "（上传了附件）"
        elif images:
            report_text = "（上传了图片）"
        else:
            report_text = ""
        report_user = {
            "kind": "user", "text": report_text, "images": len(images), "device": device_label,
            "device_id": device_id, "session_id": session_id,
        }
        if docs:
            report_user["documents"] = [
                {
                    "name": str(d.get("name") or ""), "ext": str(d.get("ext") or ""),
                    "size": int(d.get("size") or 0), "chars": int(d.get("chars") or len(str(d.get("text") or ""))),
                    "truncated": bool(d.get("truncated")), "note": str(d.get("note") or ""),
                }
                for d in docs
            ]
        state.add_report_entry(report_user)
    elif not history:
        yield {"type": "error", "message": "没有可重试的问题，请重新输入。", "kind": "bad_request", "retryable": False}
        yield {"type": "done"}
        return

    proposals_this_turn: list[dict] = []
    assistant_images: list[str] = []
    turn_images: list[dict] = []
    turn_tools: list[dict] = []
    final_content: str | None = None
    final_in_history = False
    max_rounds = _max_rounds_from_config(cfg)
    system_prompt = SYSTEM_PROMPT.format(today=datetime.now().strftime("%Y-%m-%d"), target=target_desc)
    round_idx = 0

    # 让本线程后续的所有探测/执行都指向选中的设备（None = 本机）
    set_active_device(device)
    set_cancel_event(is_cancelled)
    try:
        while True:
            if is_cancelled():
                yield from emit_cancelled()
                return
            # ---------- 达到用户设置的最大分析轮数（max_rounds > 0 时才会触发）
            if max_rounds > 0 and round_idx >= max_rounds:
                yield {"type": "status", "text": f"已达最大分析轮数（{max_rounds} 轮），正在整理结论…"}
                nudge = (f"（系统提示：已达到设置的最大分析轮数（{max_rounds} 轮），不能再调用工具。"
                         "请基于以上已经获取的全部工具结果，直接用中文给出最终回答：总结已确认的结论或方案；"
                         "若仍有未确认的信息，请如实说明。）")
                try:
                    summary = yield from _finalize_answer(cfg, system_prompt, history, nudge, session_id=session_id,
                                                          cancel_check=cancel_check)
                except LLMCancelled as exc:
                    yield from emit_cancelled(_content_text((exc.partial or {}).get("content")), exc.partial)
                    return
                if summary:
                    final_content = summary
                else:
                    final_content = (f"已达到设置的最大分析轮数（{max_rounds} 轮），未能自动生成总结。"
                                     "可在「模型设置」中把「最大分析轮数」调大或填 0（不限制）后重试。")
                break

            messages = [{"role": "system", "content": system_prompt}] + history
            yield {"type": "status", "text": "正在分析…" if round_idx == 0 else "正在整理证据并继续分析…"}
            try:
                # 流式调用：思考过程 / 正文增量实时推给界面，工具调用分片在结束后汇总
                msg = yield from _stream_llm(cfg, messages, tools.TOOL_SPECS, session_id=session_id,
                                             cancel_check=cancel_check)
            except LLMCancelled as exc:
                yield from emit_cancelled(_content_text((exc.partial or {}).get("content")), exc.partial)
                return
            except LLMError as exc:
                flush_history()
                yield {"type": "error", "message": str(exc), "kind": getattr(exc, "kind", "error"),
                       "retryable": bool(getattr(exc, "retryable", False)), "status_code": getattr(exc, "status_code", 0)}
                yield {"type": "done"}
                return
            except Exception as exc:  # noqa: BLE001
                flush_history()
                yield {"type": "error", "message": f"调用模型时发生未预期错误：{exc}", "kind": "error", "retryable": True}
                yield {"type": "done"}
                return
            if not isinstance(msg, dict):
                flush_history()
                yield {"type": "error", "message": "模型返回格式无法解析。"}
                yield {"type": "done"}
                return

            assistant_hist = _normalize_assistant_message(msg)
            tool_calls = assistant_hist.get("tool_calls") or []
            content_text = assistant_hist.get("content") or ""

            # ---------- 模型要求调用工具：记录本轮并执行
            if tool_calls:
                history.append(assistant_hist)
                history_dirty = True
                round_idx += 1
                pending_images: list[dict] = []

                def cancel_remaining_tools(start: int):
                    nonlocal history_dirty
                    for j in range(start, len(tool_calls)):
                        rest = tool_calls[j]
                        rid = rest.get("id") or f"call_{round_idx}_{j}"
                        rest["id"] = rid
                        history.append({"role": "tool", "tool_call_id": rid,
                                        "content": "（用户已取消执行，本工具未运行）"})
                    history_dirty = True

                for i, tc in enumerate(tool_calls):
                    tc_id = tc.get("id") or f"call_{round_idx}_{i}"
                    tc["id"] = tc_id
                    if is_cancelled():
                        cancel_remaining_tools(i)
                        flush_history()
                        yield from emit_cancelled()
                        return
                    name = (tc.get("function") or {}).get("name") or ""
                    raw_args = (tc.get("function") or {}).get("arguments") or "{}"
                    try:
                        args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args or {})
                        if not isinstance(args, dict):
                            args = {}
                    except Exception:  # noqa: BLE001
                        args = {}

                    label = tools.TOOL_LABELS.get(name, name or "工具")
                    start_ev = {"type": "tool_start", "name": name, "label": label}
                    if str(args.get("command") or "").strip():
                        start_ev["command"] = str(args.get("command")).strip()[:300]
                    for _pk in ("path", "file_path", "directory", "dir", "target", "folder"):
                        if str(args.get(_pk) or "").strip():
                            start_ev["path"] = str(args.get(_pk)).strip()[:300]
                            break
                    yield start_ev

                    if name == "propose_fix":
                        try:
                            fix = fixes.create_fix_from_proposal(args, device=device)
                            proposals_this_turn.append(fix)
                            ok = True
                            summary = "已生成待确认方案"
                            tool_result = {"ok": True, "data": {
                                "id": fix["id"], "status": "pending", "device": fix.get("device_name"),
                                "message": "已生成待确认修改方案并展示给用户，等待用户在界面上批准或跳过。请勿声称已经执行。",
                            }}
                            yield {"type": "proposal", "fix": fix}
                        except Exception as exc:  # noqa: BLE001
                            ok = False
                            summary = "方案生成失败"
                            tool_result = {"ok": False, "error": str(exc)}
                        try:
                            evidence = answer_actions.tool_evidence(name, label, args, tool_result, ok, summary,
                                                                    remote=bool(device))
                        except Exception:  # noqa: BLE001
                            evidence = None
                        end_ev = {"type": "tool_end", "name": name, "label": label, "ok": ok, "summary": summary}
                        if evidence:
                            end_ev["evidence"] = evidence
                            end_ev["actions"] = evidence.get("actions") or []
                        yield end_ev
                        turn_tools.append({"name": name, "label": label, "ok": ok, "summary": summary, "args": args})
                    else:
                        result, summary = tools.execute_tool(name, args)
                        ok = bool(result.get("ok"))
                        try:
                            evidence = answer_actions.tool_evidence(name, label, args, result, ok, summary,
                                                                    remote=bool(device))
                        except Exception:  # noqa: BLE001
                            evidence = None
                        end_ev = {"type": "tool_end", "name": name, "label": label, "ok": ok,
                                  "blocked": bool(result.get("blocked")), "summary": summary}
                        if evidence:
                            end_ev["evidence"] = evidence
                            end_ev["actions"] = evidence.get("actions") or []
                        yield end_ev
                        turn_tools.append({"name": name, "label": label, "ok": ok, "summary": summary, "args": args})
                        tool_result = result
                        # 截屏 / 读图工具会返回图片：推给界面展示，并在本轮工具结果后作为图片消息附给模型
                        imgs = result.get("images") if isinstance(result, dict) else None
                        if isinstance(imgs, list):
                            for img in imgs:
                                if not isinstance(img, dict) or not img.get("data_url"):
                                    continue
                                pending_images.append(img)
                                img_path = str(img.get("path") or img.get("source_path") or "")
                                if img_path and img_path not in assistant_images:
                                    assistant_images.append(img_path)
                                img_event = {
                                    "type": "image", "name": str(img.get("name") or ""),
                                    "path": str(img.get("path") or ""),
                                    "source_path": str(img.get("source_path") or ""),
                                    "data": str(img.get("data_url") or ""),
                                    "width": img.get("width") or 0, "height": img.get("height") or 0,
                                    "source": str(img.get("source") or "image"),
                                    "mime": str(img.get("mime") or ""),
                                    "device": device_label, "remote": bool(device),
                                }
                                turn_images.append(img_event)
                                yield img_event

                    history.append({
                        "role": "tool",
                        "tool_call_id": tc_id,
                        "content": tools.result_for_llm(tool_result),
                    })
                    history_dirty = True
                    if is_cancelled():
                        cancel_remaining_tools(i + 1)
                        flush_history()
                        yield from emit_cancelled()
                        return
                if pending_images:
                    # 工具图片通过一条 user 图片消息附给模型（OpenAI 兼容：tool 消息只能放文本）
                    parts: list = [{
                        "type": "text",
                        "text": "（系统提示：上面工具获取的图片如下，已同步显示给用户；请直接查看图片内容，并结合用户的问题继续分析。不要声称看不到图片。）",
                    }]
                    for img in pending_images[:4]:
                        parts.append({"type": "image_url", "image_url": {"url": str(img.get("data_url") or "")}})
                    history.append({"role": "user", "content": parts})
                    history_dirty = True
                continue

            # ---------- 模型给出正文：结束本轮
            if content_text:
                history.append(assistant_hist)
                history_dirty = True
                final_content = content_text
                final_in_history = True
                break

            # ---------- 模型既没有调用工具、也没有输出正文（空回答）
            # 常见原因：思考过程耗尽了「最大输出 tokens」预算（finish_reason=length）、网关返回空增量等。
            # 不再直接显示「（模型没有返回文字内容）」，而是不带工具自动重试（必要时关闭思考）拿到正文。
            finish_reason = str(msg.get("finish_reason") or "")
            had_reasoning = bool(msg.get("reasoning_content") or msg.get("reasoning"))
            yield {"type": "status", "text": "模型未返回正文，正在自动重试…"}
            nudge = ("（系统提示：你上一次回复没有输出任何正文内容。请不要调用工具、不要继续长篇思考，"
                     "直接基于已有信息给出最终的中文回答。）")
            # 若本次已出现「思考耗尽预算(length)」或「只有思考没有正文」，直接关闭思考重试，避免再次空转
            try:
                recovered = yield from _finalize_answer(cfg, system_prompt, history, nudge,
                                                       skip_first=(finish_reason == "length" or had_reasoning),
                                                       session_id=session_id, cancel_check=cancel_check)
            except LLMCancelled as exc:
                yield from emit_cancelled(_content_text((exc.partial or {}).get("content")), exc.partial)
                return
            if recovered:
                final_content = recovered
                break
            if finish_reason == "length" or had_reasoning:
                final_content = ("（模型没有返回文字内容：思考过程可能耗尽了「最大输出 tokens」预算。"
                                 "可在「模型设置」中调大最大输出 tokens 或把推理强度调低后重试。）")
            else:
                final_content = ("（模型没有返回文字内容，已自动重试仍为空。请重试；"
                                 "若反复出现，请在「模型设置」中检查模型名称与最大输出 tokens 配置。）")
            break

        if final_content is None:
            final_content = "（模型没有返回文字内容）"
        if not final_in_history:
            history.append({"role": "assistant", "content": final_content})
            history_dirty = True
        flush_history()

        final_ev = {"type": "final", "content": final_content}
        try:
            final_ev["actions"] = answer_actions.build_actions(final_content, images=turn_images,
                                                               remote=bool(device))
        except Exception:  # noqa: BLE001
            final_ev["actions"] = []
        yield final_ev
        report_entry = {
            "kind": "assistant",
            "text": final_content,
            "proposal_ids": [p["id"] for p in proposals_this_turn],
            "device": device_label,
            "device_id": device_id,
            "session_id": session_id,
        }
        if assistant_images:
            report_entry["images"] = list(assistant_images)
        state.add_report_entry(report_entry)
        yield {"type": "done"}
    finally:
        try:
            flush_history()
        except Exception:  # noqa: BLE001
            pass
        set_cancel_event(None)
        set_active_device(None)
        set_active_device(None)
