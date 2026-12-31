"""远程操作审计：管理端记录所有远程探测/执行/配对事件，写入本机滚动日志。"""
from __future__ import annotations

import csv
import io
import json
import re
import threading
from datetime import datetime
from pathlib import Path

from .util import DATA_DIR, append_rotating_log, file_signature, now_str

AUDIT_PATH = DATA_DIR / "remote_audit.log"
LOG_BACKUPS = 3
_lock = threading.RLock()
_cache: list[dict] | None = None
_cache_sig: tuple | None = None


def _clip(value, limit: int = 400) -> str:
    text = str(value or "").replace("\r", " ").replace("\n", " ").strip()
    return text[:limit]


def log_event(event: str, **fields) -> dict:
    """追加一条审计记录；写文件失败不影响正常业务流程。"""
    global _cache
    record = {"time": now_str(), "event": event}
    for key, value in fields.items():
        if value is None:
            continue
        record[key] = _clip(value) if isinstance(value, str) else value
    try:
        from .secret import redact_text
        if isinstance(record.get("error"), str):
            record["error"] = _clip(redact_text(record["error"]), 300)
        if isinstance(record.get("summary"), str):
            record["summary"] = _clip(redact_text(record["summary"]), 300)
    except Exception:  # noqa: BLE001
        pass
    try:
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        append_rotating_log(AUDIT_PATH, line + "\n")
        with _lock:
            _cache = None
    except Exception:  # noqa: BLE001
        pass
    return record


def _audit_paths() -> list[Path]:
    paths = [AUDIT_PATH]
    for index in range(1, LOG_BACKUPS + 1):
        paths.append(AUDIT_PATH.with_name(f"{AUDIT_PATH.name}.{index}"))
    return paths


def _file_sigs() -> tuple:
    return tuple((str(p), file_signature(p)) for p in _audit_paths())


def _load_events_locked() -> list[dict]:
    global _cache, _cache_sig
    sig = _file_sigs()
    if _cache is not None and sig == _cache_sig:
        return _cache
    items: list[dict] = []
    for path in _audit_paths():
        try:
            if not path.exists():
                continue
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception:  # noqa: BLE001
            continue
        for raw in reversed(lines):
            raw = raw.strip()
            if not raw:
                continue
            try:
                item = json.loads(raw)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(item, dict):
                items.append(item)
    _cache = items
    _cache_sig = sig
    return items


def _norm_time(value, *, end: bool = False) -> str:
    text = str(value or "").strip().replace("T", " ")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        text += " 23:59:59" if end else " 00:00:00"
    return text


def _filter_events(events: list[dict], device_id: str = "", event: str = "",
                   since: str = "", until: str = "") -> list[dict]:
    since_s = _norm_time(since)
    until_s = _norm_time(until, end=True)
    out: list[dict] = []
    for item in events:
        if device_id and str(item.get("device_id") or "") != device_id:
            continue
        if event and str(item.get("event") or "") != event:
            continue
        stamp = str(item.get("time") or "")
        if since_s and stamp and stamp < since_s:
            continue
        if until_s and stamp and stamp > until_s:
            continue
        out.append(item)
    return out


def query_events(limit: int = 100, device_id: str = "", event: str = "",
                 since: str = "", until: str = "", offset: int = 0) -> dict:
    """读取审计记录（包含轮转历史，最新在前），支持筛选、分页与总数。"""
    try:
        max_n = int(limit or 100)
    except (TypeError, ValueError):
        max_n = 100
    max_n = max(1, min(2000, max_n))
    try:
        off = max(0, int(offset or 0))
    except (TypeError, ValueError):
        off = 0
    try:
        with _lock:
            all_events = _load_events_locked()
            filtered = _filter_events(all_events, device_id, event, since, until)
    except Exception:  # noqa: BLE001
        filtered = []
    total = len(filtered)
    page = filtered[off:off + max_n]
    return {"entries": page, "total": total, "offset": off, "limit": max_n,
            "has_more": off + len(page) < total}


def read_events(limit: int = 100, device_id: str = "", event: str = "",
                since: str = "", until: str = "", offset: int = 0) -> list[dict]:
    """读取最近审计记录（最新在前）。"""
    return query_events(limit, device_id, event, since, until, offset).get("entries", [])


_CSV_COLUMNS = ("time", "event", "device_id", "device_name", "host", "port", "client_id", "peer",
                "method", "ok", "kind", "result", "error", "summary", "duration_ms", "count",
                "script_sha256", "exit_code", "timed_out", "seconds")


def export_events(fmt: str = "json", device_id: str = "", event: str = "",
                  since: str = "", until: str = "") -> tuple[str, str, str]:
    """导出筛选后的审计日志；返回 (内容, MIME, 扩展名)。"""
    with _lock:
        filtered = _filter_events(_load_events_locked(), device_id, event, since, until)
    fmt = str(fmt or "json").lower()
    if fmt == "csv":
        keys = list(_CSV_COLUMNS)
        seen = set(keys)
        for item in filtered:
            for key in item.keys():
                if key not in seen:
                    seen.add(key)
                    keys.append(str(key))
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(keys)
        for item in filtered:
            row = []
            for key in keys:
                value = item.get(key, "")
                if isinstance(value, bool):
                    value = "true" if value else "false"
                elif isinstance(value, (dict, list)):
                    value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
                row.append(_clip(value, 1000))
            writer.writerow(row)
        return buf.getvalue(), "text/csv; charset=utf-8", "csv"
    return json.dumps(filtered, ensure_ascii=False, indent=2), "application/json; charset=utf-8", "json"


def clear_events() -> int:
    """清空审计日志（含轮转出的历史文件，仍保留当前日志文件本身）。"""
    global _cache, _cache_sig
    try:
        with _lock:
            paths = _audit_paths()
            count = 0
            for path in paths:
                try:
                    if path.exists():
                        count += sum(1 for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
                                     if line.strip())
                except Exception:  # noqa: BLE001
                    pass
            try:
                AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
                AUDIT_PATH.write_text("", encoding="utf-8")
            except Exception:  # noqa: BLE001
                pass
            for path in paths[1:]:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            _cache = []
            _cache_sig = _file_sigs()
            return count
    except Exception:  # noqa: BLE001
        return 0


def audit_path_text() -> str:
    return str(AUDIT_PATH)
