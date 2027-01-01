"""全局搜索聚合（第 7 项，Ctrl+K 命令面板）：笔记 / 设备 / 操作记录 / 常用工具。"""
from __future__ import annotations

import re

GROUP_LIMIT = 8


def _tokens(query: str) -> list[str]:
    return [t.lower() for t in re.split(r"\s+", str(query or "").strip()) if t]


def _hit(text: str, tokens: list[str]) -> bool:
    hay = str(text or "").lower()
    return all(tok in hay for tok in tokens)


def _clip(value, limit: int = 120) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit] + ("…" if len(text) > limit else "")


def search_notes_group(tokens: list[str], query: str, limit: int) -> tuple[list[dict], int]:
    from . import notes
    try:
        res = notes.search_notes(query, limit=limit)
    except Exception:  # noqa: BLE001
        return [], 0
    items: list[dict] = []
    for r in res.get("results") or []:
        items.append({
            "kind": "note",
            "id": str(r.get("path") or ""),
            "title": str(r.get("name") or ""),
            "subtitle": str(r.get("dir") or "笔记"),
            "detail": _clip(r.get("snippet") or "", 100),
            "path": str(r.get("path") or ""),
        })
    return items[:limit], int(res.get("total") or len(items))


def search_devices_group(tokens: list[str], limit: int) -> tuple[list[dict], int]:
    from . import devices
    try:
        listing = devices.list_devices(ping=False)
    except Exception:  # noqa: BLE001
        return [], 0
    matched: list[dict] = []
    for d in listing:
        hay = " ".join(str(d.get(k) or "") for k in (
            "name", "host", "port", "hostname", "os", "user", "group_name", "code_mac", "transport", "id"))
        if not _hit(hay, tokens):
            continue
        state = ("离线" if d.get("online") is False else ("在线" if d.get("online") else "未探测"))
        if d.get("disconnected"):
            state = "已断开"
        transport = str(d.get("transport") or "")
        transport_label = {"v4": "加密 v4", "v3": "加密 v3", "v2": "未加密 v2"}.get(transport, "")
        subtitle_parts = ["%s:%s" % (d.get("host") or "", d.get("port") or ""), state]
        if d.get("group_name"):
            subtitle_parts.append("分组：" + str(d.get("group_name")))
        if transport_label:
            subtitle_parts.append(transport_label)
        matched.append({
            "kind": "device",
            "id": str(d.get("id") or ""),
            "title": str(d.get("name") or d.get("host") or ""),
            "subtitle": " · ".join(subtitle_parts),
            "detail": str(d.get("os") or d.get("hostname") or ""),
        })
    return matched[:limit], len(matched)


def search_fixes_group(tokens: list[str], limit: int) -> tuple[list[dict], int]:
    from . import fixes
    try:
        listing = fixes.list_fixes()
    except Exception:  # noqa: BLE001
        return [], 0
    matched: list[dict] = []
    for f in listing:
        hay = " ".join(str(f.get(k) or "") for k in (
            "title", "problem", "solution", "commands", "device_name", "id", "status"))
        if not _hit(hay, tokens):
            continue
        status_map = {"pending": "待确认", "running": "执行中", "done": "已执行成功", "failed": "执行失败",
                      "skipped": "已跳过"}
        status = status_map.get(str(f.get("status") or ""), str(f.get("status") or ""))
        if f.get("rollback_status") == "done":
            status = "已还原"
        elif f.get("rollback_status") == "running":
            status = "还原中"
        elif f.get("rollback_status") == "failed":
            status = "还原失败"
        matched.append({
            "kind": "fix",
            "id": str(f.get("id") or ""),
            "title": str(f.get("title") or f.get("problem") or "修改方案")[:80],
            "subtitle": "操作记录 · %s · %s" % (status, f.get("created_at") or ""),
            "detail": _clip(f.get("solution") or f.get("problem") or "", 100),
        })
    return matched[:limit], len(matched)


def search_tools_group(tokens: list[str], limit: int) -> tuple[list[dict], int]:
    from . import quick_tools
    try:
        listing = quick_tools.list_tools()
    except Exception:  # noqa: BLE001
        return [], 0
    matched: list[dict] = []
    for t in listing:
        hay = " ".join(str(t.get(k) or "") for k in ("name", "target", "kind"))
        if not _hit(hay, tokens):
            continue
        matched.append({
            "kind": "tool",
            "id": str(t.get("id") or ""),
            "title": str(t.get("name") or ""),
            "subtitle": "常用工具 · " + ("命令" if t.get("kind") == "command" else "文件/网址"),
            "detail": _clip(t.get("target") or "", 100),
        })
    return matched[:limit], len(matched)


def search_all(query: str, limit: int = GROUP_LIMIT) -> dict:
    q = str(query or "").strip()
    try:
        max_n = max(1, min(50, int(limit or GROUP_LIMIT)))
    except (TypeError, ValueError):
        max_n = GROUP_LIMIT
    tokens = _tokens(q)
    if not tokens:
        return {"ok": True, "query": q, "total": 0, "groups": []}
    groups: list[dict] = []
    total = 0
    for kind, label, fn in (
        ("note", "笔记", lambda: search_notes_group(tokens, q, max_n)),
        ("device", "设备", lambda: search_devices_group(tokens, max_n)),
        ("fix", "操作记录", lambda: search_fixes_group(tokens, max_n)),
        ("tool", "常用工具", lambda: search_tools_group(tokens, max_n)),
    ):
        try:
            items, count = fn()
        except Exception:  # noqa: BLE001
            items, count = [], 0
        groups.append({"kind": kind, "label": label, "items": items, "total": count})
        total += count
    return {"ok": True, "query": q, "total": total, "groups": groups}
