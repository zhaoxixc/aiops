"""远程操作审计：管理端记录所有远程探测/执行/配对事件，写入本机滚动日志。

v3.0.58 增补：每条记录附带 SHA-256 哈希链（chain_prev / chain_hash），verify_chain() 可校验
记录是否被篡改、删除或尾部截断；筛选查询带结果缓存与哈希链校验缓存。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import threading
from datetime import datetime
from pathlib import Path

from .util import DATA_DIR, append_rotating_log, file_signature, load_json, now_str, save_json

AUDIT_PATH = DATA_DIR / "remote_audit.log"
CHAIN_PATH = DATA_DIR / "remote_audit_chain.json"
CHAIN_DOMAIN = "itexe-audit-chain-v1"
LOG_BACKUPS = 3
_lock = threading.RLock()
_cache: list[dict] | None = None
_cache_sig: tuple | None = None
_query_cache: dict[tuple, list[dict]] = {}
_verify_cache: dict[tuple, dict] = {}
_head_cache: tuple[tuple | None, str] | None = None


def _clip(value, limit: int = 400) -> str:
    text = str(value or "").replace("\r", " ").replace("\n", " ").strip()
    return text[:limit]


def _chain_body(record: dict) -> str:
    clean = {k: v for k, v in record.items() if k not in ("chain_prev", "chain_hash")}
    return json.dumps(clean, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _chain_hash(prev: str, record: dict) -> str:
    message = CHAIN_DOMAIN + "\n" + str(prev or "") + "\n" + _chain_body(record)
    return hashlib.sha256(message.encode("utf-8")).hexdigest()


def _read_chain_head() -> str:
    global _head_cache
    sig = file_signature(CHAIN_PATH)
    if _head_cache is not None and _head_cache[0] == sig:
        return _head_cache[1]
    raw = load_json(CHAIN_PATH, {}, quarantine=True)
    value = str(raw.get("last_hash") or "") if isinstance(raw, dict) else ""
    _head_cache = (sig, value)
    return value


def _write_chain_head(last_hash: str) -> None:
    global _head_cache
    save_json(CHAIN_PATH, {"last_hash": str(last_hash or ""), "updated_at": now_str()}, compact=True, sync=False)
    _head_cache = (file_signature(CHAIN_PATH), str(last_hash or ""))


def _invalidate_caches() -> None:
    global _cache
    _cache = None
    _query_cache.clear()
    _verify_cache.clear()


def log_event(event: str, **fields) -> dict:
    """追加一条带哈希链的审计记录；字符串字段统一脱敏；写文件失败不影响正常业务流程。"""
    with _lock:
        record: dict = {"time": now_str(), "event": event}
        for key, value in fields.items():
            if value is None:
                continue
            record[key] = _clip(value) if isinstance(value, str) else value
        try:
            from .secret import redact_record
            record = redact_record(record)
            for key in ("error", "summary"):
                if isinstance(record.get(key), str):
                    record[key] = _clip(record[key], 300)
        except Exception:  # noqa: BLE001
            pass
        try:
            prev = _read_chain_head()
            record["chain_prev"] = prev
            record["chain_hash"] = _chain_hash(prev, record)
            line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
            append_rotating_log(AUDIT_PATH, line + "\n")
            try:
                _write_chain_head(record["chain_hash"])
            except Exception:  # noqa: BLE001
                pass
            _invalidate_caches()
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


def _filtered_locked(device_id: str = "", event: str = "", since: str = "", until: str = "") -> list[dict]:
    key = (_file_sigs(), str(device_id or ""), str(event or ""), str(since or ""), str(until or ""))
    cached = _query_cache.get(key)
    if cached is not None:
        return cached
    filtered = _filter_events(_load_events_locked(), device_id, event, since, until)
    if len(_query_cache) > 64:
        _query_cache.clear()
    _query_cache[key] = filtered
    return filtered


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
            filtered = _filtered_locked(device_id, event, since, until)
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
                "script_sha256", "exit_code", "timed_out", "seconds", "transport")


def export_events(fmt: str = "json", device_id: str = "", event: str = "",
                  since: str = "", until: str = "") -> tuple[str, str, str]:
    """导出筛选后的审计日志；返回 (内容, MIME, 扩展名)。"""
    with _lock:
        filtered = list(_filtered_locked(device_id, event, since, until))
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


def verify_chain() -> dict:
    """校验审计日志哈希链完整性（按时间顺序跨轮转文件）。"""
    with _lock:
        try:
            sigs = (_file_sigs(), file_signature(CHAIN_PATH))
            cached = _verify_cache.get(sigs)
            if cached is not None:
                return dict(cached)
            checked = 0
            legacy = 0
            broken = 0
            malformed = 0
            first_broken = None
            last_hash: str | None = None
            seen_hashes: set[str] = set()
            for path in reversed(_audit_paths()):  # .3 -> .2 -> .1 -> 当前（时间从旧到新）
                try:
                    if not path.exists():
                        continue
                    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
                except Exception:  # noqa: BLE001
                    continue
                for line_no, raw in enumerate(lines, 1):
                    raw = raw.strip()
                    if not raw:
                        continue
                    try:
                        rec = json.loads(raw)
                    except Exception:  # noqa: BLE001
                        malformed += 1
                        continue
                    if not isinstance(rec, dict):
                        malformed += 1
                        continue
                    stored = str(rec.get("chain_hash") or "").lower()
                    if not stored:
                        legacy += 1
                        continue
                    prev = str(rec.get("chain_prev") or "").lower()
                    calc = _chain_hash(prev, rec)
                    link_ok = (last_hash is None) or (prev == last_hash)
                    if calc != stored or not link_ok:
                        broken += 1
                        if first_broken is None:
                            first_broken = {"file": path.name, "line": line_no,
                                            "event": str(rec.get("event") or ""),
                                            "reason": "hash" if calc != stored else "link"}
                    last_hash = stored
                    seen_hashes.add(stored)
                    checked += 1
            head = _read_chain_head().lower()
            # 头部哈希匹配最后一条记录；若进程在「追加日志」与「更新链头文件」之间异常退出，
            # 链头会停在已写入链中的某条记录上，此时只要 head 在本次校验到的链哈希集合中也视为一致。
            head_matches = (head == (last_hash or "") or head in seen_hashes) if checked > 0 else (head == "")
            result = {
                "ok": broken == 0 and malformed == 0 and head_matches,
                "checked": checked, "legacy": legacy, "broken": broken, "malformed": malformed,
                "first_broken": first_broken, "head": head[:16], "head_matches": bool(head_matches),
                "algorithm": "SHA-256 hash chain v1",
            }
        except Exception as exc:  # noqa: BLE001
            result = {"ok": False, "checked": 0, "legacy": 0, "broken": 0, "malformed": 0,
                      "first_broken": None, "head": "", "head_matches": False,
                      "algorithm": "SHA-256 hash chain v1", "error": str(exc)[:200]}
        if len(_verify_cache) > 16:
            _verify_cache.clear()
        _verify_cache[sigs] = dict(result)
        return result


def clear_events() -> int:
    """清空审计日志（含轮转出的历史文件，仍保留当前日志文件本身）并重置哈希链。"""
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
            global _head_cache
            try:
                _write_chain_head("")
            except Exception:  # noqa: BLE001
                _head_cache = None
            _cache = []
            _cache_sig = _file_sigs()
            _query_cache.clear()
            _verify_cache.clear()
            return count
    except Exception:  # noqa: BLE001
        return 0


def audit_path_text() -> str:
    return str(AUDIT_PATH)


def chain_path_text() -> str:
    return str(CHAIN_PATH)
