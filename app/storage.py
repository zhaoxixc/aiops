"""SQLite 本地存储 / 索引层：data/itexe.db（第 5 项：操作记录、按主机历史、审计日志）。

设计要点：
- JSON 文件（fixes.json / history.json / device_history/*.json）继续作为兼容镜像保留写入，
  外部直接读写 JSON 文件仍然有效：通过对比 meta 表中记录的镜像文件签名，检测到文件被外部改动时
  自动把文件内容重新导入 SQLite；
- 审计日志以 JSONL 文件（remote_audit.log*）为权威：SQLite 按文件签名增量解析（小文件全量重读，
  大文件仅在确认前缀未变时追加尾部），文件被篡改/截断时重建该文件对应索引；
- 复用 schema 迁移框架（state.SCHEMA_VERSION=3 -> migrate_to_sqlite）与数据备份机制
  （itexe.db 纳入 data_backup 白名单；还原后 rebuild_from_files() 让索引与镜像文件一致）。
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import sqlite3
import threading
from pathlib import Path

from .util import DATA_DIR, file_signature, load_json

DB_PATH = DATA_DIR / "itexe.db"
DB_SCHEMA_VERSION = 1
AUDIT_FULL_PARSE_LIMIT = 512 * 1024  # 小于 512 KB 的审计日志文件每次变化都全量重读
_lock = threading.RLock()


def _sig_text(sig) -> str:
    if not sig:
        return ""
    try:
        return "%d:%d:%d" % (int(sig[0]), int(sig[1]), int(sig[2]))
    except Exception:  # noqa: BLE001
        return ""


@contextlib.contextmanager
def _connect():
    """打开短连接（退出 with 时自动关闭，避免 Windows 下残留文件句柄阻止备份还原替换 itexe.db）。"""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        try:
            conn.execute("PRAGMA journal_mode=DELETE")
            conn.execute("PRAGMA synchronous=NORMAL")
        except sqlite3.DatabaseError:
            pass
        yield conn
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def _ensure(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS fixes (seq INTEGER PRIMARY KEY AUTOINCREMENT, fix_id TEXT, json TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS history (mirror_key TEXT NOT NULL, seq INTEGER NOT NULL, json TEXT NOT NULL, PRIMARY KEY(mirror_key, seq))")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS audit_files (path TEXT PRIMARY KEY, rank INTEGER NOT NULL, sig TEXT, "
        "consumed INTEGER NOT NULL, full_parsed INTEGER NOT NULL, total_lines INTEGER NOT NULL, prefix_hash TEXT)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS audit_events (id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT NOT NULL, "
        "line_no INTEGER NOT NULL, time TEXT, event TEXT, device_id TEXT, chain_hash TEXT, json TEXT NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_order ON audit_events(path, line_no)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_event ON audit_events(event)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_device ON audit_events(device_id)")


def _meta_get(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return str(row["value"]) if row is not None and row["value"] is not None else None


def _meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (key, str(value)))


def _mirror_key(path) -> str:
    p = Path(path)
    try:
        return p.resolve().relative_to(DATA_DIR.resolve()).as_posix()
    except Exception:  # noqa: BLE001
        return p.as_posix()


def _mirror_path(key: str) -> Path:
    return DATA_DIR / key.replace("/", "\\") if "\\" in str(DATA_DIR) else DATA_DIR / key


def _replace_fixes(conn: sqlite3.Connection, items: list) -> None:
    conn.execute("DELETE FROM fixes")
    rows = []
    for item in items or []:
        try:
            fix_id = str(item.get("id") or "") if isinstance(item, dict) else ""
            rows.append((fix_id, json.dumps(item, ensure_ascii=False, separators=(",", ":"))))
        except Exception:  # noqa: BLE001
            continue
    if rows:
        conn.executemany("INSERT INTO fixes(fix_id, json) VALUES(?, ?)", rows)


def _replace_history(conn: sqlite3.Connection, key: str, items: list) -> None:
    conn.execute("DELETE FROM history WHERE mirror_key=?", (key,))
    rows = []
    for seq, item in enumerate(items or []):
        try:
            rows.append((key, seq, json.dumps(item, ensure_ascii=False, separators=(",", ":"))))
        except Exception:  # noqa: BLE001
            continue
    if rows:
        conn.executemany("INSERT INTO history(mirror_key, seq, json) VALUES(?, ?, ?)", rows)


# ---------------------------------------------------------------- 操作记录（fixes.json）
def load_fixes(mirror_path, sig) -> list:
    """从 SQLite 读取操作记录；JSON 镜像文件签名变化（外部改动）时以文件为准重新导入。"""
    with _lock:
        with _connect() as conn:
            _ensure(conn)
            sig_text = _sig_text(sig)
            if sig is not None and _meta_get(conn, "fixes_mirror_sig") == sig_text:
                rows = conn.execute("SELECT json FROM fixes ORDER BY seq").fetchall()
                return [json.loads(r["json"]) for r in rows]
            if sig is None:
                items: list = []
            else:
                raw = load_json(Path(mirror_path), [], quarantine=True)
                items = raw if isinstance(raw, list) else []
            _replace_fixes(conn, items)
            _meta_set(conn, "fixes_mirror_sig", sig_text)
            conn.commit()
            return items


def save_fixes(items: list, sig) -> None:
    """在 JSON 镜像文件写入之后同步 SQLite 索引与镜像签名。"""
    with _lock:
        with _connect() as conn:
            _ensure(conn)
            _replace_fixes(conn, items)
            _meta_set(conn, "fixes_mirror_sig", _sig_text(sig))
            conn.commit()


# ---------------------------------------------------------------- 按主机对话历史（history.json / device_history/*.json）
def load_history(mirror_path, sig) -> list:
    """从 SQLite 读取指定主机历史；镜像文件签名变化（外部改动）时以文件为准重新导入。"""
    key = _mirror_key(mirror_path)
    with _lock:
        with _connect() as conn:
            _ensure(conn)
            sig_text = _sig_text(sig)
            meta_key = "hist:" + key + ":sig"
            if sig is not None and _meta_get(conn, meta_key) == sig_text:
                rows = conn.execute("SELECT json FROM history WHERE mirror_key=? ORDER BY seq", (key,)).fetchall()
                return [json.loads(r["json"]) for r in rows]
            if sig is None:
                items: list = []
            else:
                raw = load_json(Path(mirror_path), [], quarantine=True)
                items = raw if isinstance(raw, list) else []
            _replace_history(conn, key, items)
            _meta_set(conn, meta_key, sig_text)
            conn.commit()
            return items


def save_history(mirror_path, items: list, sig) -> None:
    key = _mirror_key(mirror_path)
    with _lock:
        with _connect() as conn:
            _ensure(conn)
            _replace_history(conn, key, items)
            _meta_set(conn, "hist:" + key + ":sig", _sig_text(sig))
            conn.commit()


def delete_history(mirror_path) -> None:
    key = _mirror_key(mirror_path)
    with _lock:
        with _connect() as conn:
            _ensure(conn)
            conn.execute("DELETE FROM history WHERE mirror_key=?", (key,))
            conn.execute("DELETE FROM meta WHERE key=?", ("hist:" + key + ":sig",))
            conn.commit()


# ---------------------------------------------------------------- 审计日志（remote_audit.log*，SQLite 增量索引）
def _parse_audit_line(raw: str) -> tuple[dict, str] | None:
    raw = raw.strip()
    if not raw:
        return None
    try:
        item = json.loads(raw)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(item, dict):
        return None
    return item, json.dumps(item, ensure_ascii=False, separators=(",", ":"))


def _insert_audit_rows(conn: sqlite3.Connection, path_text: str, rows: list) -> int:
    if not rows:
        return 0
    payload = []
    for line_no, item, raw_json in rows:
        payload.append((
            path_text, line_no, str(item.get("time") or ""), str(item.get("event") or ""),
            str(item.get("device_id") or ""), str(item.get("chain_hash") or ""), raw_json))
    conn.executemany(
        "INSERT INTO audit_events(path, line_no, time, event, device_id, chain_hash, json) VALUES(?, ?, ?, ?, ?, ?, ?)",
        payload)
    return len(payload)


def _prefix_hash(path: Path, length: int) -> str:
    try:
        with open(path, "rb") as f:
            data = f.read(max(0, min(length, 4096)))
        return hashlib.sha256(data).hexdigest()
    except OSError:
        return ""


def _sync_audit_file(conn: sqlite3.Connection, path: Path, path_text: str, rank: int,
                     sig, old: dict | None) -> None:
    size = int(sig[2]) if sig else 0
    sig_text = _sig_text(sig)
    can_incremental = False
    consumed = 0
    total_lines = 0
    if (old is not None and int(old["consumed"] or 0) > 0 and int(old["consumed"] or 0) <= size
            and size > AUDIT_FULL_PARSE_LIMIT):
        consumed = int(old["consumed"])
        total_lines = int(old["total_lines"] or 0)
        can_incremental = _prefix_hash(path, consumed) == str(old["prefix_hash"] or "")
    if can_incremental:
        try:
            with open(path, "rb") as f:
                f.seek(consumed)
                tail = f.read()
        except OSError:
            can_incremental = False
    if can_incremental:
        # 只消费完整行（末尾没有换行的半行留待下次同步）
        cut = tail.rfind(b"\n")
        if cut < 0:
            return
        complete = tail[:cut + 1]
        text = complete.decode("utf-8", errors="replace")
        rows = []
        for raw in text.splitlines():
            parsed = _parse_audit_line(raw)
            total_lines += 1
            if parsed is not None:
                rows.append((total_lines, parsed[0], parsed[1]))
        _insert_audit_rows(conn, path_text, rows)
        new_consumed = consumed + len(complete)
        conn.execute(
            "INSERT OR REPLACE INTO audit_files(path, rank, sig, consumed, full_parsed, total_lines, prefix_hash) "
            "VALUES(?, ?, ?, ?, ?, ?, ?)",
            (path_text, rank, sig_text, new_consumed, 1, total_lines, _prefix_hash(path, new_consumed)))
        return

    # 全量重读该文件
    conn.execute("DELETE FROM audit_events WHERE path=?", (path_text,))
    rows = []
    line_no = 0
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        content = ""
    for raw in content.splitlines():
        line_no += 1
        parsed = _parse_audit_line(raw)
        if parsed is not None:
            rows.append((line_no, parsed[0], parsed[1]))
    _insert_audit_rows(conn, path_text, rows)
    conn.execute(
        "INSERT OR REPLACE INTO audit_files(path, rank, sig, consumed, full_parsed, total_lines, prefix_hash) "
        "VALUES(?, ?, ?, ?, ?, ?, ?)",
        (path_text, rank, sig_text, size, 1, line_no, _prefix_hash(path, size)))


def audit_load_events(paths: list, sigs=None) -> list:
    """同步审计日志 SQLite 索引并返回按「当前文件在前、行号倒序（最新在前）」排列的全部事件。"""
    with _lock:
        with _connect() as conn:
            _ensure(conn)
            existing = {str(r["path"]): dict(r) for r in conn.execute("SELECT * FROM audit_files")}
            current = {str(p) for p in paths}
            for stale in list(existing):
                if stale not in current:
                    conn.execute("DELETE FROM audit_events WHERE path=?", (stale,))
                    conn.execute("DELETE FROM audit_files WHERE path=?", (stale,))
            for rank, path in enumerate(paths):
                path_text = str(path)
                sig = file_signature(path)
                if sig is None:
                    conn.execute("DELETE FROM audit_events WHERE path=?", (path_text,))
                    conn.execute("DELETE FROM audit_files WHERE path=?", (path_text,))
                    continue
                old = existing.get(path_text)
                if old is not None and old["sig"] == _sig_text(sig) and int(old["rank"] or 0) == rank:
                    continue
                _sync_audit_file(conn, Path(path), path_text, rank, sig, old)
            conn.commit()
            rows = conn.execute(
                "SELECT e.json FROM audit_events e JOIN audit_files f ON f.path = e.path "
                "ORDER BY f.rank ASC, e.line_no DESC").fetchall()
            out: list[dict] = []
            for row in rows:
                try:
                    item = json.loads(row["json"])
                except Exception:  # noqa: BLE001
                    continue
                if isinstance(item, dict):
                    out.append(item)
            return out


def audit_clear() -> None:
    with _lock:
        with _connect() as conn:
            _ensure(conn)
            conn.execute("DELETE FROM audit_events")
            conn.execute("DELETE FROM audit_files")
            conn.commit()


# ---------------------------------------------------------------- 迁移与还原重建
def migrate_to_sqlite() -> dict:
    """schema v3 迁移：把既有 fixes / 历史 / 审计日志导入 SQLite（幂等，以当前文件为准）。"""
    from . import audit as _audit
    result = {"storage": "sqlite", "db": "itexe.db", "fixes": 0, "histories": 0,
              "history_messages": 0, "audit_events": 0}
    fixes_path = DATA_DIR / "fixes.json"
    history_path = DATA_DIR / "history.json"
    device_dir = DATA_DIR / "device_history"
    with _lock:
        with _connect() as conn:
            _ensure(conn)
            conn.execute("DELETE FROM fixes")
            conn.execute("DELETE FROM history")
            conn.execute("DELETE FROM meta WHERE key = 'fixes_mirror_sig' OR key LIKE 'hist:%'")
            conn.execute("DELETE FROM audit_events")
            conn.execute("DELETE FROM audit_files")
            conn.commit()
        items = load_fixes(fixes_path, file_signature(fixes_path))
        result["fixes"] = len(items or [])
        hist_files = [history_path]
        try:
            if device_dir.exists():
                hist_files.extend(sorted(device_dir.glob("*.json")))
        except OSError:
            pass
        histories = 0
        messages = 0
        for path in hist_files:
            if path == history_path and not path.exists():
                continue
            data = load_history(path, file_signature(path))
            if path.exists() or data:
                histories += 1
                messages += len(data or [])
        result["histories"] = histories
        result["history_messages"] = messages
        try:
            events = audit_load_events(_audit._audit_paths())
            result["audit_events"] = len(events or [])
        except Exception:  # noqa: BLE001
            result["audit_events"] = 0
        with _connect() as conn:
            _ensure(conn)
            _meta_set(conn, "schema_version", str(DB_SCHEMA_VERSION))
            conn.commit()
    return result


def rebuild_from_files() -> dict:
    """数据备份还原后调用：丢弃旧索引并以当前镜像文件 / 审计日志重建。"""
    return migrate_to_sqlite()


def db_info() -> dict:
    try:
        size = DB_PATH.stat().st_size if DB_PATH.exists() else 0
    except OSError:
        size = 0
    return {"path": str(DB_PATH), "bytes": size, "schema": DB_SCHEMA_VERSION}
