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


def session_export_filename(host_name="", ip="", when=None) -> str:
    """导出「当前会话」时的默认文件名：AI诊断_主机名_IP地址_年月日时分秒.md。"""
    stamp = (when or datetime.now()).strftime("%Y%m%d%H%M%S")
    host = _filename_part(host_name, "本机")
    addr = _filename_part(ip, "IP")
    return f"AI诊断_{host}_{addr}_{stamp}.md"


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


def build_report(scope: str = "all", device: str | None = None, device_id: str | None = None,
                 since: str = "", until: str = "", session_id: str = "") -> str:
    """生成排障报告 Markdown。

    scope="all"     导出全部设备累计记录（按设备最近活动倒序分组，最新设备在前）；
    scope="current" 只导出当前设备记录（优先按 device_id 精确匹配，兼容按设备名匹配）；
    scope="session" 只导出当前诊断会话记录（自上次「新会话」以来，按 session_id / proposal_ids 归属）。
    """
    cfg = state.get_config()
    llm = cfg.get("llm") or {}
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

    machine_line = ""
    try:
        ov = probes.probe_system_overview()
        machine_line = f"{ov.get('Hostname')} · {ov.get('OS')}（{ov.get('OSVersion')}）· {ov.get('Model')}"
    except Exception:  # noqa: BLE001
        machine_line = "（未获取到设备信息）"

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
        "## 报告概览",
        "",
    ]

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
