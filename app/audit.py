"""远程操作审计：管理端记录所有远程探测/执行/配对事件，写入本机滚动日志。

v3.0.58 增补：
- 每条记录附带哈希链（chain_prev / chain_hash），verify_chain() 可校验记录是否被篡改、删除或尾部截断；
- HMAC 链（chain_alg="hmac-sha256-v2"）：链密钥保存在 data/remote_audit_chain_key.dat，由 Windows DPAPI
  保护（secret.protect_text）；兼容旧版 SHA-256 哈希链（无 chain_alg 或 chain_alg="sha256-v1"）记录；
- 审计锚点：create_anchor() 把当前链头 / 条数 / 时间 / HMAC 写入 data/audit_anchors/anchor-*.json，
  支持定期自动导出（auto_anchor_if_due）与人工导出/查看；
- 筛选查询带结果缓存与哈希链校验缓存；SQLite 索引由 app/storage.py 维护（审计 JSONL 文件仍为权威数据源）。
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from .util import DATA_DIR, append_rotating_log, file_signature, load_json, now_str, save_json

AUDIT_PATH = DATA_DIR / "remote_audit.log"
CHAIN_PATH = DATA_DIR / "remote_audit_chain.json"
CHAIN_KEY_PATH = DATA_DIR / "remote_audit_chain_key.dat"
ANCHOR_DIR = DATA_DIR / "audit_anchors"
CHAIN_DOMAIN = "itexe-audit-chain-v1"
ANCHOR_DOMAIN = "itexe-audit-anchor-v1"
CHAIN_ALG_V1 = "sha256-v1"
CHAIN_ALG_V2 = "hmac-sha256-v2"
ANCHOR_KEEP = 200
LOG_BACKUPS = 3
_lock = threading.RLock()
_cache: list[dict] | None = None
_cache_sig: tuple | None = None
_query_cache: dict[tuple, list[dict]] = {}
_verify_cache: dict[tuple, dict] = {}
_head_cache: tuple[tuple | None, str] | None = None
_key_cache: tuple[tuple | None, bytes] | None = None


def _clip(value, limit: int = 400) -> str:
    text = str(value or "").replace("\r", " ").replace("\n", " ").strip()
    return text[:limit]


def _chain_body(record: dict) -> str:
    clean = {k: v for k, v in record.items() if k not in ("chain_prev", "chain_hash")}
    return json.dumps(clean, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _chain_hash(prev: str, record: dict) -> str:
    """旧版 SHA-256 哈希链（无密钥）；也用于 HMAC 链的消息构造。"""
    message = CHAIN_DOMAIN + "\n" + str(prev or "") + "\n" + _chain_body(record)
    return hashlib.sha256(message.encode("utf-8")).hexdigest()


def _chain_hmac(key: bytes, prev: str, record: dict) -> str:
    message = CHAIN_DOMAIN + "\n" + str(prev or "") + "\n" + _chain_body(record)
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).hexdigest()


def _key_fp(key: bytes | None) -> str:
    if not key:
        return ""
    return hashlib.sha256(key).hexdigest()[:16]


def _chain_key(create: bool = True) -> bytes | None:
    """读取（或首次创建）审计链 HMAC 密钥；密钥文件由 DPAPI 保护（secret.protect_text）。"""
    global _key_cache
    sig = file_signature(CHAIN_KEY_PATH)
    if _key_cache is not None and sig is not None and _key_cache[0] == sig:
        return _key_cache[1]
    raw = ""
    try:
        if CHAIN_KEY_PATH.exists():
            raw = CHAIN_KEY_PATH.read_text(encoding="utf-8").strip()
    except OSError:
        raw = ""
    if raw:
        try:
            from .secret import unprotect_text
            text = unprotect_text(raw).strip().lower()
            if re.fullmatch(r"[0-9a-f]{64}", text):
                key = bytes.fromhex(text)
                _key_cache = (sig, key)
                return key
        except Exception:  # noqa: BLE001
            pass
    if not create:
        return None
    key = os.urandom(32)
    try:
        from .secret import protect_text
        CHAIN_KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = CHAIN_KEY_PATH.with_name(CHAIN_KEY_PATH.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(protect_text(key.hex()), encoding="utf-8")
        os.replace(tmp, CHAIN_KEY_PATH)
        _key_cache = (file_signature(CHAIN_KEY_PATH), key)
    except Exception:  # noqa: BLE001
        return None
    return key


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
    payload = {"last_hash": str(last_hash or ""), "updated_at": now_str(), "alg": CHAIN_ALG_V2}
    key = _chain_key(create=bool(last_hash))
    if key:
        payload["key_fp"] = _key_fp(key)
    save_json(CHAIN_PATH, payload, compact=True, sync=False)
    _head_cache = (file_signature(CHAIN_PATH), str(last_hash or ""))


def _invalidate_caches() -> None:
    global _cache
    _cache = None
    _query_cache.clear()
    _verify_cache.clear()


def log_event(event: str, **fields) -> dict:
    """追加一条带 HMAC 链的审计记录；字符串字段统一脱敏；写文件失败不影响正常业务流程。"""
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
            chain_key = _chain_key(create=True)
            record["chain_prev"] = prev
            if chain_key is not None:
                record["chain_alg"] = CHAIN_ALG_V2
                record["chain_hash"] = _chain_hmac(chain_key, prev, record)
            else:
                # 密钥不可用时退回无密钥 SHA-256 链（verify_chain 兼容校验，并在结果中标注）
                record["chain_alg"] = CHAIN_ALG_V1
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


def _anchor_paths() -> list[Path]:
    try:
        if not ANCHOR_DIR.exists():
            return []
        return sorted(ANCHOR_DIR.glob("anchor-*.json"), key=lambda p: (p.name, p.stat().st_mtime_ns), reverse=True)
    except OSError:
        return []


def _anchor_sig() -> tuple:
    try:
        return tuple((p.name, file_signature(p)) for p in _anchor_paths()[:12])
    except Exception:  # noqa: BLE001
        return ()


def _load_events_locked() -> list[dict]:
    global _cache, _cache_sig
    sig = _file_sigs()
    if _cache is not None and sig == _cache_sig:
        return _cache
    try:
        from . import storage
        items = storage.audit_load_events(_audit_paths(), sig)
    except Exception:  # noqa: BLE001
        items = None
    if items is None:
        # storage 不可用/异常时回退直接扫描日志文件（保持原有行为）
        items = []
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


def _read_anchor(path: Path) -> dict | None:
    raw = load_json(path, None)
    return raw if isinstance(raw, dict) else None


def _verify_anchor(record: dict, key: bytes | None) -> bool:
    if not isinstance(record, dict) or key is None:
        return False
    if str(record.get("key_fp") or "") and str(record.get("key_fp")) != _key_fp(key):
        return False
    message = "\n".join([ANCHOR_DOMAIN, str(record.get("head") or ""), str(record.get("checked") or 0),
                         str(record.get("created_at") or "")]).encode("utf-8")
    expect = hmac.new(key, message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expect, str(record.get("hmac") or "").lower())


def list_anchors(limit: int = 100) -> list[dict]:
    """列出审计锚点（最新在前），并标注 HMAC 校验是否通过。"""
    try:
        max_n = max(1, min(ANCHOR_KEEP, int(limit or 100)))
    except (TypeError, ValueError):
        max_n = 100
    key = _chain_key(create=False)
    out: list[dict] = []
    for path in _anchor_paths()[:max_n]:
        rec = _read_anchor(path)
        if not rec:
            continue
        try:
            st = path.stat()
            mtime = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        except OSError:
            mtime = ""
        out.append({
            "name": path.name,
            "created_at": str(rec.get("created_at") or mtime),
            "label": str(rec.get("label") or ""),
            "head": str(rec.get("head") or ""),
            "checked": int(rec.get("checked") or 0),
            "first_time": str(rec.get("first_time") or ""),
            "last_time": str(rec.get("last_time") or ""),
            "key_fp": str(rec.get("key_fp") or ""),
            "algorithm": str(rec.get("algorithm") or CHAIN_ALG_V2),
            "valid": bool(_verify_anchor(rec, key)),
            "bytes": int(rec.get("bytes") or 0) if rec.get("bytes") is not None else 0,
        })
    return out


def create_anchor(label: str = "manual") -> dict:
    """把当前审计链头 / 条数 / 时间 / HMAC 写入 data/audit_anchors/anchor-*.json 作为不可抵赖锚点。"""
    with _lock:
        key = _chain_key(create=True)
        if key is None:
            raise RuntimeError("审计链密钥不可用，无法导出锚点")
        count = 0
        first_time = ""
        last_time = ""
        for path in reversed(_audit_paths()):  # 旧 -> 新统计
            try:
                if not path.exists():
                    continue
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except Exception:  # noqa: BLE001
                continue
            for raw in lines:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    rec = json.loads(raw)
                except Exception:  # noqa: BLE001
                    continue
                if not isinstance(rec, dict) or not rec.get("chain_hash"):
                    continue
                count += 1
                stamp = str(rec.get("time") or "")
                if stamp:
                    if not first_time:
                        first_time = stamp
                    last_time = stamp
        head = _read_chain_head()
        created = now_str()
        record = {
            "schema": 1, "kind": "itexe-audit-anchor", "created_at": created,
            "label": _clip(label or "manual", 40), "head": head, "checked": count,
            "first_time": first_time, "last_time": last_time,
            "key_fp": _key_fp(key), "algorithm": CHAIN_ALG_V2,
        }
        message = "\n".join([ANCHOR_DOMAIN, head, str(count), created]).encode("utf-8")
        record["hmac"] = hmac.new(key, message, hashlib.sha256).hexdigest()
        ANCHOR_DIR.mkdir(parents=True, exist_ok=True)
        name = "anchor-" + datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".json"
        target = ANCHOR_DIR / name
        save_json(target, record, compact=True)
        # 只保留最近 ANCHOR_KEEP 个锚点
        try:
            for old in _anchor_paths()[ANCHOR_KEEP:]:
                old.unlink(missing_ok=True)
        except OSError:
            pass
        result = {"name": name, **record, "valid": True}
        _verify_cache.clear()
        return result


def verify_anchors() -> dict:
    """校验全部锚点的自身 HMAC 与最新锚点是否与当前审计链匹配。"""
    with _lock:
        key = _chain_key(create=False)
        anchors = list_anchors(ANCHOR_KEEP)
        valid = sum(1 for a in anchors if a.get("valid"))
        invalid = len(anchors) - valid
        head = _read_chain_head()
        latest = anchors[0] if anchors else None
        latest_matched = False
        if latest is not None:
            if str(latest.get("head") or "") == head:
                latest_matched = True
            else:
                try:
                    current = _load_events_locked()
                    hashes = {str(e.get("chain_hash") or "").lower() for e in current if e.get("chain_hash")}
                    latest_matched = str(latest.get("head") or "").lower() in hashes
                except Exception:  # noqa: BLE001
                    latest_matched = False
        return {"ok": invalid == 0, "count": len(anchors), "valid": valid, "invalid": invalid,
                "key_available": key is not None, "latest": latest, "latest_matched": bool(latest_matched)}


def auto_anchor_if_due(interval_hours: float | None = None) -> dict | None:
    """定期导出锚点：距上一个锚点超过策略间隔（或链头变化）时创建新锚点；返回锚点信息或 None。"""
    if interval_hours is None:
        try:
            from . import maintenance
            interval_hours = float(maintenance.get_policy().get("audit_anchor_interval_hours", 24))
        except Exception:  # noqa: BLE001
            interval_hours = 24.0
    if float(interval_hours) <= 0:
        return None
    paths = _anchor_paths()
    if paths:
        try:
            age = time.time() - paths[0].stat().st_mtime
            latest = _read_anchor(paths[0]) or {}
            if age < float(interval_hours) * 3600.0 and str(latest.get("head") or "") == _read_chain_head():
                return None
        except OSError:
            pass
    if not _read_chain_head():
        return None
    try:
        return create_anchor(label="auto")
    except Exception:  # noqa: BLE001
        return None


def verify_chain() -> dict:
    """校验审计日志哈希链完整性（HMAC-SHA256 v2，兼容旧 SHA-256 v1 记录；按时间顺序跨轮转文件）。"""
    with _lock:
        try:
            sigs = (_file_sigs(), file_signature(CHAIN_PATH), file_signature(CHAIN_KEY_PATH), _anchor_sig())
            cached = _verify_cache.get(sigs)
            if cached is not None:
                return dict(cached)
            checked = 0
            legacy = 0
            broken = 0
            malformed = 0
            unverified = 0
            hmac_checked = 0
            first_broken = None
            last_hash: str | None = None
            seen_hashes: set[str] = set()
            key = _chain_key(create=False)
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
                    alg = str(rec.get("chain_alg") or CHAIN_ALG_V1).lower()
                    link_ok = (last_hash is None) or (prev == last_hash)
                    if alg == CHAIN_ALG_V2:
                        if key is None:
                            # 密钥不可用（例如换机/密钥文件缺失）：只计 unverified，不误判为篡改
                            unverified += 1
                            calc_ok = True
                        else:
                            calc_ok = hmac.compare_digest(_chain_hmac(key, prev, rec), stored)
                            if calc_ok:
                                hmac_checked += 1
                    else:
                        calc_ok = hmac.compare_digest(_chain_hash(prev, rec), stored)
                    if not calc_ok or not link_ok:
                        broken += 1
                        if first_broken is None:
                            first_broken = {"file": path.name, "line": line_no,
                                            "event": str(rec.get("event") or ""),
                                            "reason": "hash" if not calc_ok else "link"}
                    last_hash = stored
                    seen_hashes.add(stored)
                    checked += 1
            head = _read_chain_head().lower()
            # 头部哈希匹配最后一条记录；若进程在「追加日志」与「更新链头文件」之间异常退出，
            # 链头会停在已写入链中的某条记录上，此时只要 head 在本次校验到的链哈希集合中也视为一致。
            head_matches = (head == (last_hash or "") or head in seen_hashes) if checked > 0 else (head == "")
            anchors = list_anchors(ANCHOR_KEEP)
            latest_anchor = anchors[0] if anchors else None
            latest_matched = None
            if latest_anchor is not None:
                lh = str(latest_anchor.get("head") or "").lower()
                latest_matched = bool(lh and (lh == head or lh in seen_hashes))
            result = {
                "ok": broken == 0 and malformed == 0 and head_matches,
                "checked": checked, "legacy": legacy, "broken": broken, "malformed": malformed,
                "unverified": unverified, "hmac_checked": hmac_checked, "key_fp": _key_fp(key),
                "first_broken": first_broken, "head": head[:16], "head_matches": bool(head_matches),
                "anchors": {"count": len(anchors),
                            "valid": sum(1 for a in anchors if a.get("valid")),
                            "latest_at": str(latest_anchor.get("created_at") or "") if latest_anchor else "",
                            "latest_matched": latest_matched},
                "algorithm": "HMAC-SHA256 chain v2 (compatible with SHA-256 hash chain v1)",
            }
        except Exception as exc:  # noqa: BLE001
            result = {"ok": False, "checked": 0, "legacy": 0, "broken": 0, "malformed": 0,
                      "unverified": 0, "hmac_checked": 0, "key_fp": "",
                      "first_broken": None, "head": "", "head_matches": False,
                      "anchors": {"count": 0, "valid": 0, "latest_at": "", "latest_matched": None},
                      "algorithm": "HMAC-SHA256 chain v2 (compatible with SHA-256 hash chain v1)",
                      "error": str(exc)[:200]}
        if len(_verify_cache) > 16:
            _verify_cache.clear()
        _verify_cache[sigs] = dict(result)
        return result


def clear_events() -> int:
    """清空审计日志（含轮转出的历史文件，仍保留当前日志文件本身）并重置哈希链。"""
    global _cache, _cache_sig, _head_cache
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
            try:
                _write_chain_head("")
            except Exception:  # noqa: BLE001
                _head_cache = None
            try:
                from . import storage
                storage.audit_clear()
            except Exception:  # noqa: BLE001
                pass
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
