"""生成 Markdown 格式的排障报告。"""
from __future__ import annotations

import re
from datetime import datetime

from . import fixes, probes, state
from .secret import redact_text
from .util import now_str

FIX_STATUS_TEXT = {
    "pending": "待确认", "running": "执行中", "done": "已执行", "failed": "执行失败", "skipped": "已跳过",
}
ROLLBACK_STATUS_TEXT = {"running": "还原中", "done": "已还原", "failed": "还原失败"}
LEVEL_TEXT = {"ok": "正常", "info": "提示", "warn": "注意", "error": "严重"}
LOCAL_DEVICE_LABEL = "本机"


def _filename_part(value, fallback: str = "") -> str:
    """清掉文件名非法字符与空白，得到安全的文件名片段（保留中文、字母、数字、点、横线、下划线）。"""
    text = str(value or "").strip()
    text = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", text)
    text = re.sub(r"\s+", "_", text)
    text = re.sub(r"_+", "_", text)
    text = text.strip("._ ")
    return text[:60] or fallback


REPORT_FORMATS = ("md", "html", "pdf")


def normalize_format(fmt) -> str:
    """归一化报告导出格式：md（默认）/ html / pdf。"""
    text = str(fmt or "md").strip().lower().lstrip(".")
    if text in ("html", "htm"):
        return "html"
    if text == "pdf":
        return "pdf"
    return "md"


def report_format_ext(fmt) -> str:
    return "." + normalize_format(fmt)


def session_export_filename(host_name="", ip="", when=None, ext="md") -> str:
    """导出「当前会话」时的默认文件名：AI诊断_主机名_IP地址_年月日时分秒.md（支持 html/pdf 扩展名）。"""
    stamp = (when or datetime.now()).strftime("%Y%m%d%H%M%S")
    host = _filename_part(host_name, "本机")
    addr = _filename_part(ip, "IP")
    return f"AI诊断_{host}_{addr}_{stamp}{report_format_ext(ext)}"


def _code_block(text: str, lang: str = "") -> str:
    text = (text or "").strip()
    return f"```{lang}\n{text}\n```"


def _entry_device(entry: dict) -> str:
    """报告条目所属设备：本机统一显示为「本机」，远程设备显示设备名。"""
    if not isinstance(entry, dict):
        return LOCAL_DEVICE_LABEL
    if entry.get("kind") == "check":
        res = entry.get("result") or {}
        info = res.get("device") or {}
        if info.get("remote") and info.get("name"):
            return str(info.get("name"))
        return str(entry.get("device") or info.get("name") or LOCAL_DEVICE_LABEL)
    return str(entry.get("device") or LOCAL_DEVICE_LABEL)


def _fix_device(fix: dict) -> str:
    """修改方案所属设备：device_id 为 local/空 表示本机，否则显示 device_name。"""
    if not isinstance(fix, dict):
        return LOCAL_DEVICE_LABEL
    if fix.get("device_id") in (None, "", "local"):
        return LOCAL_DEVICE_LABEL
    return str(fix.get("device_name") or fix.get("device_id") or LOCAL_DEVICE_LABEL)


def _same_device(a: str, b: str) -> bool:
    a, b = str(a or "").strip(), str(b or "").strip()
    if a == b:
        return True
    if a == LOCAL_DEVICE_LABEL or b == LOCAL_DEVICE_LABEL:
        return False
    return a.lower() == b.lower()


def _entry_time(entry: dict) -> str:
    if entry.get("kind") == "check":
        res = entry.get("result") or {}
        return str(res.get("generated_at") or entry.get("time") or "")
    return str(entry.get("time") or "")


def _norm_range(value, *, end: bool = False) -> str:
    text = str(value or "").strip().replace("T", " ")
    if len(text) == 10 and text[4:5] == "-" and text[7:8] == "-":
        text += " 23:59:59" if end else " 00:00:00"
    return text


def _in_range(stamp: str, since: str, until: str) -> bool:
    stamp = str(stamp or "")
    if since and (not stamp or stamp < since):
        return False
    if until and (not stamp or stamp > until):
        return False
    return True


def _entry_device_info(entry: dict) -> tuple[str, str]:
    """返回 (设备分组键, 展示名)。新条目按 device_id 分组，兼容仅记录设备名的旧条目。"""
    label = _entry_device(entry)
    did = str(entry.get("device_id") or "").strip()
    if not did:
        did = "local" if label == LOCAL_DEVICE_LABEL else ("name:" + label.lower())
    return did, label


def _fix_device_info(fix: dict) -> tuple[str, str]:
    raw_id = fix.get("device_id")
    did = "local" if raw_id in (None, "", "local") else str(raw_id)
    return did, _fix_device(fix)


def _device_meta(key: str, label: str) -> dict:
    return {"id": key, "label": label, "remote": key != "local"}


def _session_filter(entries: list[dict], fix_list: list[dict], session_id: str) -> tuple[list[dict], list[dict]]:
    """按诊断会话过滤记录：优先 session_id，兼容旧方案通过本轮 proposal_ids 归属。"""
    sid = str(session_id or "").strip().lower()
    if not sid:
        return [], []
    kept_entries = [e for e in entries if str(e.get("session_id") or "").strip().lower() == sid]
    proposal_ids: set[str] = set()
    for e in kept_entries:
        for pid in e.get("proposal_ids") or []:
            if pid:
                proposal_ids.add(str(pid))
    kept_fixes = [f for f in fix_list
                  if str(f.get("session_id") or "").strip().lower() == sid
                  or str(f.get("id") or "") in proposal_ids]
    return kept_entries, kept_fixes


def report_summary(since: str = "", until: str = "", scope: str = "all", session_id: str = "",
                   device_id: str = "") -> dict:
    """统计累计报告记录（可按时间范围过滤；scope=session 只统计指定主机当前诊断会话），用于导出/清理前的范围预览。"""
    since_s = _norm_range(since)
    until_s = _norm_range(until, end=True)
    entries = [e for e in state.get_report_entries() if isinstance(e, dict)
               and _in_range(_entry_time(e), since_s, until_s)]
    fix_list = [f for f in fixes.list_fixes() if isinstance(f, dict)
                and _in_range(str(f.get("created_at") or ""), since_s, until_s)]
    use_session = str(scope or "").lower() == "session"
    resolved_session = ""
    if use_session:
        sid = str(session_id or state.get_session_id(device_id or "local")).strip().lower()
        resolved_session = sid
        entries, fix_list = _session_filter(entries, fix_list, sid)
    stats: dict[str, dict] = {}

    def stat(key: str, label: str) -> dict:
        s = stats.setdefault(key, {
            "id": key, "label": label, "remote": key != "local",
            "user": 0, "assistant": 0, "check": 0, "fix": 0,
            "entries": 0, "first": "", "last": "",
        })
        if label and (not s["label"] or key == "local"):
            s["label"] = label
        return s

    def touch(s: dict, ts: str) -> None:
        ts = str(ts or "")
        if not ts:
            return
        if not s["last"] or ts > s["last"]:
            s["last"] = ts
        if not s["first"] or ts < s["first"]:
            s["first"] = ts

    for e in entries:
        key, label = _entry_device_info(e)
        s = stat(key, label)
        s["entries"] += 1
        kind = e.get("kind")
        if kind == "user":
            s["user"] += 1
        elif kind == "assistant":
            s["assistant"] += 1
        elif kind == "check":
            s["check"] += 1
        touch(s, _entry_time(e))
    for f in fix_list:
        key, label = _fix_device_info(f)
        s = stat(key, label)
        s["fix"] += 1
        touch(s, str(f.get("created_at") or ""))
    devices = sorted(stats.values(), key=lambda x: x["last"] or "", reverse=True)
    return {
        "generated_at": now_str(),
        "since": since_s,
        "until": until_s,
        "scope": "session" if use_session else "all",
        "session_id": resolved_session if use_session else "",
        "entries_total": len(entries),
        "fixes_total": len(fix_list),
        "devices": devices,
    }


def _scoped_data(scope="all", device=None, device_id=None, since="", until="", session_id=""):
    """按范围/时间/会话过滤报告记录，返回 (entries, fix_list, target, target_id, since_s, until_s, scope)。"""
    all_entries = [e for e in state.get_report_entries() if isinstance(e, dict)]
    all_fixes = [f for f in fixes.list_fixes() if isinstance(f, dict)]
    since_s = _norm_range(since)
    until_s = _norm_range(until, end=True)
    all_entries = [e for e in all_entries if _in_range(_entry_time(e), since_s, until_s)]
    all_fixes = [f for f in all_fixes if _in_range(str(f.get("created_at") or ""), since_s, until_s)]

    raw_scope = str(scope or "").lower()
    scope = raw_scope if raw_scope in ("current", "session") else "all"
    if scope == "session":
        # v3.0.54：指定 device_id 时按该主机独立的会话标识过滤；未指定时沿用本机会话
        sid = str(session_id or state.get_session_id(device_id or "local")).strip().lower()
        all_entries, all_fixes = _session_filter(all_entries, all_fixes, sid)
    target = str(device or LOCAL_DEVICE_LABEL).strip() or LOCAL_DEVICE_LABEL
    target_id = str(device_id or "").strip()

    def matches_entry(e: dict) -> bool:
        key, label = _entry_device_info(e)
        if target_id:
            if target_id == "local":
                return key == "local" or (not e.get("device_id") and label == LOCAL_DEVICE_LABEL)
            return key == target_id
        return _same_device(label, target)

    def matches_fix(f: dict) -> bool:
        key, label = _fix_device_info(f)
        if target_id:
            if target_id == "local":
                return key == "local"
            return key == target_id
        return _same_device(label, target)

    if scope == "current":
        entries = [e for e in all_entries if matches_entry(e)]
        fix_list = [f for f in all_fixes if matches_fix(f)]
    else:
        entries = all_entries
        fix_list = all_fixes
    return entries, fix_list, target, target_id, since_s, until_s, scope


def _machine_line() -> str:
    try:
        ov = probes.probe_system_overview()
        return f"{ov.get('Hostname')} · {ov.get('OS')}（{ov.get('OSVersion')}）· {ov.get('Model')}"
    except Exception:  # noqa: BLE001
        return "（未获取到设备信息）"


def _short_text(text, limit: int = 36) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= limit else s[: limit - 1] + "…"


def build_report(scope: str = "all", device: str | None = None, device_id: str | None = None,
                 since: str = "", until: str = "", session_id: str = "") -> str:
    """生成排障报告 Markdown。

    scope="all"     导出全部设备累计记录（按设备最近活动倒序分组，最新设备在前）；
    scope="current" 只导出当前设备记录（优先按 device_id 精确匹配，兼容按设备名匹配）；
    scope="session" 只导出当前诊断会话记录（自上次「新会话」以来，按 session_id / proposal_ids 归属）。
    """
    cfg = state.get_config()
    llm = cfg.get("llm") or {}
    entries, fix_list, target, target_id, since_s, until_s, scope = _scoped_data(
        scope, device, device_id, since, until, session_id)
    machine_line = _machine_line()

    # 设备统计（按 device_id 分组，展示最新名称；用于概览表 + 远程设备列表 + 分组排序）
    stats: dict[str, dict] = {}

    def stat(key: str, label: str) -> dict:
        s = stats.setdefault(key, {
            "id": key, "label": label, "user": 0, "assistant": 0, "check": 0, "fix": 0,
            "first": "", "last": "",
        })
        if label and (not s["label"] or key == "local"):
            s["label"] = label
        return s

    def touch(s: dict, ts: str) -> None:
        ts = str(ts or "")
        if not ts:
            return
        if not s["last"] or ts > s["last"]:
            s["last"] = ts
        if not s["first"] or ts < s["first"]:
            s["first"] = ts

    groups: dict[str, list[dict]] = {}
    for e in entries:
        key, label = _entry_device_info(e)
        groups.setdefault(key, []).append(e)
        s = stat(key, label)
        # 同一 device_id 改名后，用最近一条记录的名称作为展示名
        if label and _entry_time(e) >= (s["last"] or ""):
            s["label"] = label
        kind = e.get("kind")
        if kind == "user":
            s["user"] += 1
        elif kind == "assistant":
            s["assistant"] += 1
        elif kind == "check":
            s["check"] += 1
        touch(s, _entry_time(e))
    for f in fix_list:
        key, label = _fix_device_info(f)
        s = stat(key, label)
        if label and str(f.get("created_at") or "") >= (s["last"] or ""):
            s["label"] = label
        s["fix"] += 1
        touch(s, str(f.get("created_at") or ""))

    # 分组顺序：最近有记录的设备排在最前，避免当前排查的设备被大量旧记录淹没
    group_order = sorted(
        groups.keys(),
        key=lambda key: stats.get(key, {}).get("last") or max((_entry_time(e) for e in groups[key]), default=""),
        reverse=True,
    )
    remote_names = [s["label"] for s in sorted(stats.values(), key=lambda x: x["last"] or "", reverse=True)
                    if s["id"] != "local" and s["label"] != LOCAL_DEVICE_LABEL]
    stats_order = sorted(stats.values(), key=lambda x: x["last"] or "", reverse=True)
    if scope == "current":
        cur_label = next((s["label"] for s in stats.values() if s["id"] == target_id), "") if target_id else ""
        scope_text = f"当前设备「{cur_label or target}」"
    elif scope == "session":
        scope_text = "仅当前会话（本次诊断）"
    else:
        scope_text = "全部设备（本机 + 所有已连接远程设备）"

    lines = [
        "# 电脑排障报告",
        "",
        f"- 生成时间：{now_str()}",
        f"- 报告范围：{scope_text}",
    ]
    if since_s or until_s:
        lines.append(f"- 时间范围：{since_s or '最早'} ～ {until_s or '最新'}")
    lines += [
        f"- 运行管理端的电脑（本机）：{machine_line}",
        f"- 远程设备：{'、'.join(remote_names) if remote_names else '无'}",
        f"- 模型：{llm.get('model') or '未配置'}",
        "- 运行模式：本机自助 + 远程协助（默认只读检查 · 执行前保存快照 · 修改需人工批准）",
        "",
    ]
    # 诊断摘要首页：设备信息 / 主要问题 / 处理结果 / 证据索引 / 时间轴（位于报告最前，便于快速浏览）
    summary_data = _summary_from(entries, fix_list, machine_line=machine_line, scope=scope, scope_text=scope_text,
                                 since_s=since_s, until_s=until_s, model=llm.get("model") or "未配置")
    lines += summary_markdown(summary_data)
    lines += ["<!-- page-break -->", "", "## 报告概览", ""]

    n_user = sum(1 for e in entries if e.get("kind") == "user")
    n_assistant = sum(1 for e in entries if e.get("kind") == "assistant")
    n_check = sum(1 for e in entries if e.get("kind") == "check")
    status_counts: dict[str, int] = {}
    for f in fix_list:
        st = str(f.get("status") or "pending")
        status_counts[st] = status_counts.get(st, 0) + 1
    summary = (f"本报告包含：用户提问 {n_user} 条、助手回答 {n_assistant} 条、一键体检 {n_check} 项、"
               f"修改方案 {len(fix_list)} 个")
    if fix_list:
        parts = [f"{FIX_STATUS_TEXT.get(k, k)} {v}" for k, v in status_counts.items()]
        summary += f"（{' / '.join(parts)}）"
    lines += [summary + "。", ""]
    if stats_order:
        lines += [
            "| 设备 | 类型 | 用户提问 | 助手回答 | 一键体检 | 修改方案 | 最近记录 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for s in stats_order:
            dtype = "本机" if s["id"] == "local" else "远程"
            lines.append(f"| {s['label']} | {dtype} | {s['user']} | {s['assistant']} | {s['check']} | "
                         f"{s['fix']} | {s['last'] or '-'} |")
        lines.append("")
    elif scope == "current":
        lines += [f"当前设备「{target}」暂无排查记录与修改方案。", ""]
    elif scope == "session":
        lines += ["当前会话暂无排查记录与修改方案。", ""]
    else:
        lines += ["暂无排查记录与修改方案。", ""]

    lines += ["## 一、排查过程", ""]
    if not entries:
        if scope == "current":
            empty_entry_note = f"（当前设备「{target}」暂无排查记录）"
        elif scope == "session":
            empty_entry_note = "（当前会话暂无排查记录）"
        else:
            empty_entry_note = "（暂无排查记录）"
        lines += [empty_entry_note, ""]

    fix_map = {f.get("id"): f for f in fix_list}
    idx = 0
    for key in group_order:
        group = sorted(groups[key], key=_entry_time)
        s = stats.get(key) or {}
        label = s.get("label") or LOCAL_DEVICE_LABEL
        dtype = "本机" if key == "local" else "远程"
        lines += [
            f"### 设备：{label}（{dtype} · {len(group)} 条记录 · 最近 {s.get('last') or '-'}）",
            "",
        ]
        for entry in group:
            idx += 1
            kind = entry.get("kind")
            time_str = entry.get("time") or _entry_time(entry)
            dev = _entry_device(entry)
            dev_tag = f" · 远程 {dev}" if dev and dev != LOCAL_DEVICE_LABEL else ""
            if kind == "user":
                lines.append(f"#### {idx}. 用户{dev_tag} · {time_str}")
                lines.append("")
                lines.append(entry.get("text") or "（空）")
                if entry.get("images"):
                    lines.append("")
                    lines.append(f"（附带 {entry.get('images')} 张图片）")
                docs = entry.get("documents")
                if isinstance(docs, list) and docs:
                    lines.append("")
                    lines.append(f"（附带文档 {len(docs)} 个）")
                    for d in docs:
                        if not isinstance(d, dict):
                            continue
                        dn = str(d.get("name") or "附件")
                        bits = []
                        ext = str(d.get("ext") or "").lstrip(".").upper()
                        if ext:
                            bits.append(ext)
                        try:
                            sz = int(d.get("size") or 0)
                        except (TypeError, ValueError):
                            sz = 0
                        if sz:
                            bits.append(f"{sz / 1024:.1f} KB")
                        try:
                            ch = int(d.get("chars") or 0)
                        except (TypeError, ValueError):
                            ch = 0
                        if ch:
                            bits.append(f"{ch} 字")
                        if d.get("truncated"):
                            bits.append("内容已截断")
                        if d.get("note"):
                            bits.append(str(d.get("note")))
                        suffix = f"（{' · '.join(bits)}）" if bits else ""
                        lines.append(f"- {dn}{suffix}")
                lines.append("")
            elif kind == "assistant":
                lines.append(f"#### {idx}. 助手{dev_tag} · {time_str}")
                lines.append("")
                lines.append(entry.get("text") or "")
                lines.append("")
                imgs = entry.get("images")
                if isinstance(imgs, list) and imgs:
                    lines.append(f"（本轮查看/截取的图片 {len(imgs)} 张）")
                    lines.append("")
                    for ip in imgs:
                        lines.append(f"- `{ip}`")
                    lines.append("")
                pids = entry.get("proposal_ids") or []
                if pids:
                    lines.append("本轮生成的修改方案：")
                    for pid in pids:
                        f = fix_map.get(pid)
                        if f:
                            lines.append(f"- 《{f.get('title')}》—— 状态：{FIX_STATUS_TEXT.get(f.get('status'), f.get('status'))}")
                    lines.append("")
            elif kind == "check":
                res = entry.get("result") or {}
                dev_info = res.get("device") or {}
                dev_tag2 = f" · 远程 {dev_info.get('name')}" if dev_info.get("remote") else ""
                lines.append(f"#### {idx}. 一键体检{dev_tag2} · {res.get('name')} · "
                             f"{res.get('generated_at') or time_str}（健康度 {res.get('score')}）")
                lines.append("")
                lines.append(f"**结论：** {res.get('summary') or ''}")
                lines.append("")
                if res.get("saved_path"):
                    lines.append(f"**主机信息文件（管理端）：** `{res.get('saved_path')}`")
                    lines.append("")
                for f in res.get("findings") or []:
                    detail = f" —— {f.get('detail')}" if f.get("detail") else ""
                    lines.append(f"- [{LEVEL_TEXT.get(f.get('level'), f.get('level'))}] **{f.get('title')}**{detail}")
                lines.append("")
                ev = res.get("evidence") or []
                if ev:
                    lines.append("| 项目 | 实测结果 |")
                    lines.append("| --- | --- |")
                    for row in ev:
                        item = str(row.get("item", "")).replace("|", "\\|").replace("\n", " ")
                        val = str(row.get("value", "")).replace("|", "\\|").replace("\n", " ")
                        lines.append(f"| {item} | {val} |")
                    lines.append("")

    lines += ["## 二、修改方案与执行记录", ""]
    if not fix_list:
        lines += ["（暂无修改方案）", ""]
    for i, f in enumerate(fix_list, 1):
        status = FIX_STATUS_TEXT.get(f.get("status"), f.get("status"))
        lines.append(f"### {i}. [{status}] {f.get('title')}")
        lines.append("")
        if f.get("problem"):
            lines.append(f"- **故障说明：** {f.get('problem')}")
        if f.get("solution"):
            lines.append(f"- **修复思路：** {f.get('solution')}")
        dev_text = "本机" if f.get("device_id") in (None, "", "local") else f"远程 · {f.get('device_name') or f.get('device_id')}"
        lines.append(f"- **执行设备：** {dev_text}")
        lines.append(f"- **生成时间：** {f.get('created_at') or '-'}")
        if f.get("approved_at"):
            lines.append(f"- **批准时间：** {f.get('approved_at')}")
        if f.get("finished_at"):
            lines.append(f"- **结束时间：** {f.get('finished_at')}")
        if f.get("status") in ("done", "failed"):
            lines.append(f"- **执行结果：** {status}（退出码 {f.get('exit_code')}）")
        if f.get("backup_path"):
            lines.append(f"- **执行前快照：** `{f.get('backup_path')}`（含方案、机器信息与设备状态清单，不含注册表/文件本体）")
        lines.append("")
        lines.append("**修改指令：**")
        lines.append("")
        lines.append(_code_block(f.get("commands") or "", "powershell"))
        lines.append("")
        if (f.get("stdout") or "").strip():
            lines.append("**执行输出：**")
            lines.append("")
            lines.append(_code_block(f.get("stdout") or "", "text"))
            lines.append("")
        if (f.get("stderr") or "").strip():
            lines.append("**错误输出：**")
            lines.append("")
            lines.append(_code_block(f.get("stderr") or "", "text"))
            lines.append("")
        if f.get("rollback_instructions"):
            lines.append(f"**还原说明：** {f.get('rollback_instructions')}")
            lines.append("")
        if f.get("rollback_status"):
            lines.append(f"**还原状态：** {ROLLBACK_STATUS_TEXT.get(f.get('rollback_status'), f.get('rollback_status'))}"
                         + (f"（退出码 {f.get('rollback_exit_code')}）" if f.get("rollback_exit_code") is not None else ""))
            lines.append("")
        lines.append("---")
        lines.append("")

    lines += [
        "## 说明",
        "",
        "- 本报告由「Windows AI助手」自动生成，探测数据来自目标电脑实时采集，修改操作均需人工批准并在执行前保存快照"
        "（方案、机器信息与设备状态清单）。还原依赖方案中的还原命令，快照不包含注册表或文件本体。",
        "- 本机修复需要管理员权限（UAC 弹窗确认）；远程修复需要对方客户端（Windows AI助手-客户端）以管理员身份运行。",
        "- 导出时可选择「当前会话（本次诊断）」「当前设备」或「全部设备」并按时间筛选；「新会话」只会清空当前对话（保留累计导出报告记录、修改方案与操作记录），"
        "累计报告记录可在导出报告入口按设备/时间清理。",
        "",
    ]
    # 报告与诊断输出统一脱敏：即使对话/命令输出中出现 API Key 或 Authorization 头也不会外泄
    return redact_text("\n".join(lines))


# ====================================================================== 诊断摘要首页
def _summary_from(entries: list, fix_list: list, *, machine_line: str = "", scope: str = "all",
                  scope_text: str = "", since_s: str = "", until_s: str = "", model: str = "") -> dict:
    """根据已过滤的记录与方案生成「诊断摘要」结构化数据（设备信息/主要问题/处理结果/证据索引/时间轴）。"""
    stats: dict[str, dict] = {}

    def stat(key: str, label: str) -> dict:
        s = stats.setdefault(key, {
            "id": key, "label": label, "user": 0, "assistant": 0, "check": 0, "fix": 0,
            "first": "", "last": "",
        })
        if label and (not s["label"] or key == "local"):
            s["label"] = label
        return s

    def touch(s: dict, ts: str) -> None:
        ts = str(ts or "")
        if not ts:
            return
        if not s["last"] or ts > s["last"]:
            s["last"] = ts
        if not s["first"] or ts < s["first"]:
            s["first"] = ts

    for e in entries:
        key, label = _entry_device_info(e)
        s = stat(key, label)
        kind = e.get("kind")
        if kind in ("user", "assistant", "check"):
            s[kind] += 1
        touch(s, _entry_time(e))
    for f in fix_list:
        key, label = _fix_device_info(f)
        s = stat(key, label)
        s["fix"] += 1
        touch(s, str(f.get("created_at") or ""))
    stats_order = sorted(stats.values(), key=lambda x: x["last"] or "", reverse=True)
    devices = [{
        "name": s["label"], "type": "本机" if s["id"] == "local" else "远程", "remote": s["id"] != "local",
        "records": s["user"] + s["assistant"] + s["check"], "user": s["user"], "assistant": s["assistant"],
        "checks": s["check"], "fixes": s["fix"], "last": s["last"],
    } for s in stats_order]

    # ---- 主要问题：体检中严重/需关注项 + 执行失败的修改方案
    level_order = {"error": 0, "warn": 1}
    problems: list[dict] = []
    for e in entries:
        if e.get("kind") != "check":
            continue
        res = e.get("result") or {}
        dev = _entry_device(e)
        for f in res.get("findings") or []:
            if not isinstance(f, dict):
                continue
            lv = str(f.get("level") or "info")
            if lv not in level_order:
                continue
            problems.append({
                "level": lv, "title": str(f.get("title") or ""), "detail": str(f.get("detail") or ""),
                "device": dev, "source": "体检·" + str(res.get("name") or ""), "time": _entry_time(e),
            })
    for f in fix_list:
        status = str(f.get("status") or "pending")
        if status == "failed" or str(f.get("rollback_status") or "") == "failed":
            detail = str(f.get("stderr") or "").strip() or ("退出码 %s" % f.get("exit_code"))
            problems.append({
                "level": "error", "title": "修改执行失败：" + str(f.get("title") or ""),
                "detail": _short_text(detail, 80), "device": _fix_device(f), "source": "修改方案",
                "time": str(f.get("finished_at") or f.get("created_at") or ""),
            })
    problems.sort(key=lambda p: str(p.get("time") or ""), reverse=True)
    problems.sort(key=lambda p: level_order.get(p.get("level"), 2))
    problems_total = len(problems)

    # ---- 处理结果：体检得分概况 + 修改方案状态
    check_results: list[dict] = []
    for e in entries:
        if e.get("kind") != "check":
            continue
        res = e.get("result") or {}
        try:
            score = int(res.get("score") or 0)
        except (TypeError, ValueError):
            score = 0
        check_results.append({
            "name": str(res.get("name") or ""), "score": score, "summary": str(res.get("summary") or ""),
            "device": _entry_device(e), "time": _entry_time(e),
        })
    scores = [c["score"] for c in check_results]
    check_avg = (sum(scores) / float(len(scores))) if scores else None
    fix_status: dict[str, int] = {}
    for f in fix_list:
        st = str(f.get("status") or "pending")
        fix_status[st] = fix_status.get(st, 0) + 1
    rolled_back = sum(1 for f in fix_list if str(f.get("rollback_status") or "") == "done")
    fix_items = []
    for f in sorted(fix_list, key=lambda x: str(x.get("created_at") or ""), reverse=True):
        st = str(f.get("status") or "pending")
        fix_items.append({
            "title": str(f.get("title") or ""), "status": st, "status_text": FIX_STATUS_TEXT.get(st, st),
            "device": _fix_device(f), "time": str(f.get("finished_at") or f.get("created_at") or ""),
        })

    # ---- 证据索引：体检实测证据 / 图片截图 / 方案执行输出与快照
    evidence: list[dict] = []
    for e in entries:
        kind = e.get("kind")
        if kind == "check":
            res = e.get("result") or {}
            rows = res.get("evidence") or []
            detail = "；".join("%s=%s" % (r.get("item", ""), r.get("value", ""))
                              for r in rows[:2] if isinstance(r, dict))
            evidence.append({
                "title": "体检·%s（健康度 %s，实测 %d 项）" % (res.get("name") or "", res.get("score"), len(rows)),
                "source": _entry_device(e), "detail": _short_text(detail, 120), "location": "一、排查过程",
            })
        elif kind == "assistant":
            imgs = e.get("images") if isinstance(e.get("images"), list) else []
            if imgs:
                evidence.append({
                    "title": "图片/截图证据（%d 张）" % len(imgs), "source": _entry_device(e),
                    "detail": _short_text("；".join(str(x) for x in imgs[:2]), 120), "location": "一、排查过程",
                })
    for f in fix_list:
        out_bits = []
        if str(f.get("stdout") or "").strip():
            out_bits.append("stdout " + str(f.get("stdout")).strip())
        if str(f.get("stderr") or "").strip():
            out_bits.append("stderr " + str(f.get("stderr")).strip())
        if out_bits:
            evidence.append({
                "title": "执行输出·%s（退出码 %s）" % (f.get("title") or "", f.get("exit_code")),
                "source": _fix_device(f), "detail": _short_text(" / ".join(out_bits), 120),
                "location": "二、修改方案与执行记录",
            })
        if f.get("backup_path"):
            evidence.append({
                "title": "执行前快照·%s" % (f.get("title") or ""), "source": _fix_device(f),
                "detail": str(f.get("backup_path")), "location": "二、修改方案与执行记录",
            })
    evidence_total = len(evidence)
    evidence_index = [dict(row, id="E%d" % (i + 1)) for i, row in enumerate(evidence[:30])]

    # ---- 时间轴：按时间排序的关键事件（保留最近 24 条）
    timeline: list[dict] = []
    for e in entries:
        kind = e.get("kind")
        ts = _entry_time(e)
        if not ts:
            continue
        if kind == "user":
            text = "用户提问：" + _short_text(e.get("text"), 30)
        elif kind == "assistant":
            text = "助手回答：" + _short_text(e.get("text"), 30)
        elif kind == "check":
            res = e.get("result") or {}
            text = "一键体检·%s（健康度 %s）" % (res.get("name") or "", res.get("score"))
        else:
            continue
        timeline.append({"time": ts, "text": text, "device": _entry_device(e)})
    for f in fix_list:
        title = str(f.get("title") or "")
        dev = _fix_device(f)
        if f.get("created_at"):
            timeline.append({"time": str(f.get("created_at")),
                             "text": "生成修改方案：" + _short_text(title, 28), "device": dev})
        if f.get("approved_at"):
            timeline.append({"time": str(f.get("approved_at")),
                             "text": "批准并执行：" + _short_text(title, 28), "device": dev})
        if f.get("finished_at"):
            st = str(f.get("status") or "")
            timeline.append({"time": str(f.get("finished_at")),
                             "text": "执行结束（%s）：%s" % (FIX_STATUS_TEXT.get(st, st), _short_text(title, 24)),
                             "device": dev})
    timeline.sort(key=lambda x: str(x.get("time") or ""))
    timeline_total = len(timeline)

    return {
        "generated_at": now_str(),
        "scope": scope,
        "scope_text": scope_text,
        "since": since_s,
        "until": until_s,
        "machine_line": machine_line,
        "model": model,
        "devices": devices,
        "problems": problems[:10],
        "problems_total": problems_total,
        "problems_overflow": max(0, problems_total - 10),
        "check_results": check_results,
        "check_avg_score": round(check_avg, 1) if check_avg is not None else None,
        "check_low_count": sum(1 for s in scores if s < 65),
        "fixes_total": len(fix_list),
        "fix_status": fix_status,
        "rolled_back": rolled_back,
        "fix_items": fix_items,
        "evidence_index": evidence_index,
        "evidence_total": evidence_total,
        "evidence_overflow": max(0, evidence_total - 30),
        "timeline": timeline[-24:],
        "timeline_total": timeline_total,
        "timeline_overflow": max(0, timeline_total - 24),
        "counts": {
            "entries": len(entries),
            "user": sum(1 for e in entries if e.get("kind") == "user"),
            "assistant": sum(1 for e in entries if e.get("kind") == "assistant"),
            "check": sum(1 for e in entries if e.get("kind") == "check"),
        },
    }


def diagnostic_summary(scope: str = "all", device: str | None = None, device_id: str | None = None,
                       since: str = "", until: str = "", session_id: str = "") -> dict:
    """返回与 build_report 相同范围过滤下的诊断摘要数据。"""
    entries, fix_list, target, target_id, since_s, until_s, scope = _scoped_data(
        scope, device, device_id, since, until, session_id)
    if scope == "current":
        cur_label = ""
        for e in entries:
            key, label = _entry_device_info(e)
            if (target_id and key == target_id) or (not target_id and _same_device(label, target)):
                cur_label = label
        scope_text = "当前设备「%s」" % (cur_label or target)
    elif scope == "session":
        scope_text = "仅当前会话（本次诊断）"
    else:
        scope_text = "全部设备（本机 + 所有已连接远程设备）"
    cfg = state.get_config()
    llm = cfg.get("llm") or {}
    return _summary_from(entries, fix_list, machine_line=_machine_line(), scope=scope, scope_text=scope_text,
                         since_s=since_s, until_s=until_s, model=llm.get("model") or "未配置")


def summary_markdown(summary: dict) -> list[str]:
    """把诊断摘要结构化数据渲染为 Markdown 行列表（位于报告首页）。"""
    if not isinstance(summary, dict):
        return []
    lines = [
        "## 诊断摘要", "",
        "> 报告首页摘要：设备信息、主要问题、处理结果、证据索引与时间轴；详细排查过程与执行输出见后续章节。", "",
    ]
    # 设备信息
    lines += ["### 设备信息", ""]
    devices = summary.get("devices") or []
    if devices:
        lines += ["| 设备 | 类型 | 排查记录 | 一键体检 | 修改方案 | 最近记录 |", "| --- | --- | --- | --- | --- | --- |"]
        for d in devices:
            name = str(d.get("name") or "").replace("|", "\\|")
            lines.append("| %s | %s | %s | %s | %s | %s |" % (
                name, d.get("type") or "", d.get("records", 0), d.get("checks", 0), d.get("fixes", 0),
                d.get("last") or "-"))
        lines.append("")
    else:
        lines += ["- 暂无设备记录。", ""]
    lines.append("- 运行管理端的电脑（本机）：%s" % (summary.get("machine_line") or "（未获取到设备信息）"))
    lines.append("- 模型：%s" % (summary.get("model") or "未配置"))
    lines.append("- 报告范围：%s；生成时间：%s" % (summary.get("scope_text") or "", summary.get("generated_at") or ""))
    if summary.get("since") or summary.get("until"):
        lines.append("- 时间范围：%s ～ %s" % (summary.get("since") or "最早", summary.get("until") or "最新"))
    lines.append("")
    # 主要问题
    lines += ["### 主要问题", ""]
    problems = summary.get("problems") or []
    if problems:
        for p in problems:
            detail = (" —— " + str(p.get("detail"))) if p.get("detail") else ""
            lines.append("- [%s] **%s**%s（%s · %s）" % (
                LEVEL_TEXT.get(p.get("level"), p.get("level") or ""), p.get("title") or "", detail,
                p.get("device") or LOCAL_DEVICE_LABEL, p.get("source") or ""))
        if int(summary.get("problems_overflow") or 0) > 0:
            lines.append("- … 另有 %d 项详见正文" % int(summary.get("problems_overflow")))
    else:
        lines.append("- 未发现明显问题。")
    lines.append("")
    # 处理结果
    lines += ["### 处理结果", ""]
    check_results = summary.get("check_results") or []
    if check_results:
        lines.append("- 一键体检 %d 项，平均健康度 %s，其中 %d 项健康度低于 65。" % (
            len(check_results), summary.get("check_avg_score") if summary.get("check_avg_score") is not None else "-",
            int(summary.get("check_low_count") or 0)))
    else:
        lines.append("- 一键体检：未执行。")
    fixes_total = int(summary.get("fixes_total") or 0)
    if fixes_total:
        st_counts = summary.get("fix_status") or {}
        parts = ["%s %s" % (FIX_STATUS_TEXT.get(k, k), v) for k, v in st_counts.items()]
        extra = ("；已还原 %d 个" % int(summary.get("rolled_back") or 0)) if summary.get("rolled_back") else ""
        lines.append("- 修改方案 %d 个：%s%s。" % (fixes_total, " / ".join(parts), extra))
        for it in (summary.get("fix_items") or [])[:10]:
            lines.append("  - [%s] %s（%s · %s）" % (
                it.get("status_text") or "", it.get("title") or "",
                it.get("device") or LOCAL_DEVICE_LABEL, it.get("time") or "-"))
    else:
        lines.append("- 修改方案：暂无。")
    lines.append("")
    # 证据索引
    lines += ["### 证据索引", ""]
    ev = summary.get("evidence_index") or []
    if ev:
        lines += ["| 编号 | 证据 | 来源 | 位置 | 摘要 |", "| --- | --- | --- | --- | --- |"]
        for row in ev:
            vals = [str(row.get(k) or "").replace("|", "\\|").replace("\n", " ")
                    for k in ("id", "title", "source", "location", "detail")]
            lines.append("| " + " | ".join(vals) + " |")
        lines.append("")
        if int(summary.get("evidence_overflow") or 0) > 0:
            lines += ["（另有 %d 条证据未列入索引，详见正文）" % int(summary.get("evidence_overflow")), ""]
    else:
        lines += ["- 暂无结构化证据（未执行体检、未产生图片或执行输出）。", ""]
    # 时间轴
    lines += ["### 时间轴", ""]
    timeline = summary.get("timeline") or []
    if timeline:
        if int(summary.get("timeline_overflow") or 0) > 0:
            lines.append("- …（更早的 %d 条记录已省略，详见正文）" % int(summary.get("timeline_overflow")))
        for t in timeline:
            lines.append("- %s · %s（%s）" % (str(t.get("time") or "-")[:19], t.get("text") or "",
                                              t.get("device") or LOCAL_DEVICE_LABEL))
        lines.append("")
    else:
        lines += ["- 暂无时间轴记录。", ""]
    return lines


# ====================================================================== HTML / PDF 导出
def _inline_html(text: str) -> str:
    """把一行 Markdown 行内语法（`code` / **粗体** / [文字](http链接)）转为安全 HTML。"""
    out = []
    for part in re.split(r"(`[^`]*`)", str(text or "")):
        if len(part) >= 2 and part.startswith("`") and part.endswith("`"):
            out.append("<code>" + _html_escape(part[1:-1]) + "</code>")
            continue
        s = _html_escape(part)
        s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
        s = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", r'<a href="\2" target="_blank" rel="noopener">\1</a>', s)
        out.append(s)
    return "".join(out)


def _html_escape(text) -> str:
    return (str(text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _split_md_table_row(line: str) -> list[str]:
    raw = str(line or "").strip()
    if raw.startswith("|"):
        raw = raw[1:]
    if raw.endswith("|") and not raw.endswith("\\|"):
        raw = raw[:-1]
    cells = re.split(r"(?<!\\)\|", raw)
    return [c.strip().replace("\\|", "|") for c in cells]


def markdown_to_html(md: str) -> str:
    """把排障报告 Markdown 转成独立 HTML 片段（标题/段落/列表/表格/代码块/引用/分隔线/分页标记）。"""
    lines = str(md or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    html: list[str] = []
    i = 0
    n = len(lines)

    def is_block_start(idx: int) -> bool:
        if idx >= n:
            return True
        s = lines[idx].strip()
        if not s or s.startswith(("#", "```", ">", "<!-- page-break", "---")):
            return True
        if s.startswith(("- ", "* ")) or re.match(r"^\d+\.\s", s):
            return True
        if s.startswith("|") and idx + 1 < n and re.match(r"^\s*\|?[\s:|-]+\|?\s*$", lines[idx + 1]) and "-" in lines[idx + 1]:
            return True
        return False

    while i < n:
        line = lines[i]
        s = line.strip()
        if not s:
            i += 1
            continue
        if "<!-- page-break" in s:
            html.append('<div class="page-break"></div>')
            i += 1
            continue
        if s.startswith("```"):
            lang = s[3:].strip()
            code_lines = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            cls = (' class="lang-' + _html_escape(lang) + '"') if lang else ""
            html.append("<pre><code%s>%s</code></pre>" % (cls, _html_escape("\n".join(code_lines))))
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            level = len(m.group(1))
            html.append("<h%d>%s</h%d>" % (level, _inline_html(m.group(2)), level))
            i += 1
            continue
        if s in ("---", "***", "___"):
            html.append("<hr>")
            i += 1
            continue
        if s.startswith(">"):
            quote_lines = []
            while i < n and lines[i].strip().startswith(">"):
                quote_lines.append(lines[i].strip()[1:].strip())
                i += 1
            html.append("<blockquote>" + "<br>".join(_inline_html(q) for q in quote_lines) + "</blockquote>")
            continue
        if s.startswith("|") and i + 1 < n and "-" in lines[i + 1] and re.match(r"^\s*\|?[\s:|-]+\|?\s*$", lines[i + 1]):
            head = _split_md_table_row(s)
            i += 2
            body_rows = []
            while i < n and lines[i].strip().startswith("|"):
                body_rows.append(_split_md_table_row(lines[i]))
                i += 1
            html.append("<table><thead><tr>" + "".join("<th>%s</th>" % _inline_html(c) for c in head) + "</tr></thead><tbody>")
            for row in body_rows:
                html.append("<tr>" + "".join("<td>%s</td>" % _inline_html(c) for c in row) + "</tr>")
            html.append("</tbody></table>")
            continue
        if s.startswith(("- ", "* ")):
            items = []
            while i < n and lines[i].strip().startswith(("- ", "* ")):
                items.append(lines[i].strip()[2:].strip())
                i += 1
            html.append("<ul>" + "".join("<li>%s</li>" % _inline_html(it) for it in items) + "</ul>")
            continue
        if re.match(r"^\d+\.\s", s):
            items = []
            while i < n and re.match(r"^\d+\.\s", lines[i].strip()):
                items.append(re.sub(r"^\d+\.\s+", "", lines[i].strip()))
                i += 1
            html.append("<ol>" + "".join("<li>%s</li>" % _inline_html(it) for it in items) + "</ol>")
            continue
        para = [s]
        i += 1
        while i < n and lines[i].strip() and not is_block_start(i):
            para.append(lines[i].strip())
            i += 1
        html.append("<p>" + "<br>".join(_inline_html(x) for x in para) + "</p>")
    return "\n".join(html)


_REPORT_HTML_CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { margin: 0; padding: 28px 34px 48px; background: #f3f6f4; color: #1f2a24;
  font: 14px/1.65 "Microsoft YaHei", "Segoe UI", "PingFang SC", sans-serif; }
main { max-width: 980px; margin: 0 auto; background: #fff; border: 1px solid #dbe5df; border-radius: 12px;
  padding: 30px 38px 42px; box-shadow: 0 8px 26px rgba(15, 40, 28, .06); }
h1 { font-size: 25px; margin: 0 0 14px; color: #14392b; letter-spacing: .5px; }
h2 { font-size: 19px; margin: 28px 0 12px; padding-bottom: 6px; border-bottom: 2px solid #d9ebe1; color: #14392b; }
h2 + h3 { margin-top: 14px; }
h3 { font-size: 15.5px; margin: 18px 0 8px; color: #1e5c44; }
h4 { font-size: 14px; margin: 14px 0 6px; color: #234437; }
p { margin: 6px 0; }
ul, ol { margin: 6px 0 10px; padding-left: 24px; }
li { margin: 3px 0; }
blockquote { margin: 10px 0 14px; padding: 9px 14px; background: #f1f8f4; border-left: 4px solid #46a377;
  border-radius: 0 8px 8px 0; color: #2c4a3c; }
code { font-family: Consolas, "Cascadia Mono", Menlo, monospace; font-size: 12.5px; background: #eef3f0;
  color: #174a36; padding: 1px 5px; border-radius: 4px; word-break: break-all; }
pre { background: #0f1c17; color: #d9efe3; padding: 12px 14px; border-radius: 8px; overflow: auto; margin: 8px 0 12px; }
pre code { background: transparent; color: inherit; padding: 0; white-space: pre-wrap; word-break: break-word; }
table { width: 100%; border-collapse: collapse; margin: 8px 0 14px; font-size: 13px; }
th, td { border: 1px solid #d8e3dc; padding: 6px 9px; text-align: left; vertical-align: top; word-break: break-word; }
th { background: #eef6f1; color: #1c4635; font-weight: 600; }
tr:nth-child(even) td { background: #fafcfb; }
hr { border: 0; border-top: 1px solid #dbe5df; margin: 18px 0; }
a { color: #167a52; }
.page-break { height: 0; margin: 0; }
.summary-tag { display: inline-block; margin-left: 8px; padding: 2px 9px; border-radius: 999px;
  background: #e7f5ee; color: #1a6a4a; font-size: 12px; font-weight: 600; vertical-align: middle; }
@media print {
  @page { size: A4; margin: 14mm 13mm; }
  body { background: #fff; padding: 0; font-size: 12px; }
  main { max-width: none; border: 0; border-radius: 0; box-shadow: none; padding: 0; }
  .page-break { page-break-after: always; break-after: page; }
  h2, h3 { break-after: avoid; }
  table, pre, tr { break-inside: avoid; }
  .summary-tag { display: none; }
}
"""


def report_to_html(scope: str = "all", device: str | None = None, device_id: str | None = None,
                   since: str = "", until: str = "", session_id: str = "", markdown: str | None = None) -> str:
    """生成独立可打印的 HTML 报告（首页为诊断摘要，支持浏览器打印 / PDF 导出）。"""
    md = markdown if markdown is not None else build_report(scope, device=device, device_id=device_id,
                                                            since=since, until=until, session_id=session_id)
    body = markdown_to_html(redact_text(md))
    # 在首页摘要标题上打标，打印时与后续正文分页
    body = body.replace("<h2>诊断摘要</h2>", '<h2>诊断摘要<span class="summary-tag">首页摘要</span></h2>', 1)
    return ("<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            "<title>电脑排障报告 · 诊断摘要</title>\n<style>" + _REPORT_HTML_CSS + "</style>\n</head>\n<body>\n<main>\n"
            + body + "\n</main>\n</body>\n</html>\n")


def find_report_browser() -> str:
    """定位可用的 Chromium 内核浏览器（Edge / Chrome），用于 HTML 转 PDF；可用 ITEXE_REPORT_BROWSER_EXE 覆盖。"""
    import os
    import shutil as _shutil

    override = str(os.environ.get("ITEXE_REPORT_BROWSER_EXE") or os.environ.get("ITEXE_EDGE_EXE") or "").strip()
    if override and os.path.isfile(override):
        return override
    candidates = []
    if os.environ.get("ProgramFiles(x86)"):
        candidates.append(os.path.join(os.environ["ProgramFiles(x86)"], "Microsoft", "Edge", "Application", "msedge.exe"))
    if os.environ.get("ProgramFiles"):
        candidates.append(os.path.join(os.environ["ProgramFiles"], "Microsoft", "Edge", "Application", "msedge.exe"))
        candidates.append(os.path.join(os.environ["ProgramFiles"], "Google", "Chrome", "Application", "chrome.exe"))
    if os.environ.get("LOCALAPPDATA"):
        candidates.append(os.path.join(os.environ["LOCALAPPDATA"], "Google", "Chrome", "Application", "chrome.exe"))
        candidates.append(os.path.join(os.environ["LOCALAPPDATA"], "Microsoft", "Edge", "Application", "msedge.exe"))
    for path in candidates:
        if os.path.isfile(path):
            return path
    for name in ("msedge", "msedge.exe", "chrome", "chrome.exe"):
        found = _shutil.which(name)
        if found:
            return found
    return ""


def report_pdf_bytes(html: str, timeout: int = 90) -> bytes:
    """调用 Edge/Chrome 无头模式把 HTML 报告打印为 PDF，返回 PDF 字节。"""
    import os
    import subprocess
    import tempfile

    exe = find_report_browser()
    if not exe:
        raise RuntimeError("未检测到 Microsoft Edge 或 Chrome，无法直接导出 PDF（可改用 HTML 导出后打印为 PDF）")
    with tempfile.TemporaryDirectory(prefix="itexe-report-") as td:
        html_path = os.path.join(td, "report.html")
        pdf_path = os.path.join(td, "report.pdf")
        profile = os.path.join(td, "profile")
        with open(html_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(html or "")
        url = "file:///" + html_path.replace("\\", "/")
        cmd = [exe, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
               "--disable-extensions", "--disable-sync", "--no-pdf-header-footer",
               "--user-data-dir=" + profile, "--print-to-pdf=" + pdf_path, url]
        kwargs = {"capture_output": True, "timeout": max(10, int(timeout))}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        try:
            proc = subprocess.run(cmd, **kwargs)
        except subprocess.TimeoutExpired:
            raise RuntimeError("导出 PDF 超时（浏览器未在限定时间内完成打印）")
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("导出 PDF 失败：%s" % exc)
        data = b""
        if os.path.isfile(pdf_path):
            try:
                with open(pdf_path, "rb") as fh:
                    data = fh.read()
            except Exception:  # noqa: BLE001
                data = b""
        if not data.startswith(b"%PDF"):
            detail = ""
            try:
                raw = (proc.stderr or b"") + b"\n" + (proc.stdout or b"")
                detail = " ".join(raw.decode("utf-8", "replace").split())[:200]
            except Exception:  # noqa: BLE001
                detail = ""
            raise RuntimeError("导出 PDF 失败：浏览器未生成 PDF 文件" + ("（" + detail + "）" if detail else ""))
        return data
