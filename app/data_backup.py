"""数据目录备份与还原：ZIP + manifest.json + 逐文件 SHA256。

- 备份范围：数据目录顶层 JSON / JSONL 文件（config / devices / fixes / history / report / session /
  ui_state / data_schema / device_sessions / quick_tools / ssh_connections / remote_audit_chain.json 等）、
  client_id、itexe.db（SQLite 索引）、remote_audit_chain_key.dat（DPAPI 保护的审计 HMAC 密钥）、
  notes/、device_history/ 与 audit_anchors/；不包含运行缓存、截图、备份目录、日志与历史图片。
- 保留最近 20 份 data_backups/data-backup-*.zip；还原前自动再做一份 pre-restore 安全备份，
  逐文件校验 SHA256 与路径安全（禁止绝对路径 / 路径穿越 / 非白名单目录），完成后清理内存缓存、
  补跑 schema 迁移、按还原后的镜像文件重建 SQLite 索引并返回 audit_integrity（审计链校验结果）。
- auto_backup_if_due()：按维护策略（data_backup_enabled / data_backup_interval_hours）定期自动备份。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

from .util import DATA_DIR, now_str

DATA_BACKUP_DIR = DATA_DIR / "data_backups"
BACKUP_KEEP = 20
MANIFEST_NAME = "manifest.json"
_BACKUP_KIND = "itexe-data-backup"
_NAME_RE = re.compile(r"^data-backup-[0-9A-Za-z._-]+\.zip$")
_TOP_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\.jsonl?$")
_TOP_SPECIAL = ("client_id", "itexe.db", "remote_audit_chain_key.dat")
_INCLUDE_DIRS = ("notes", "device_history", "audit_anchors")
_EXCLUDED_DIRS = ("backups", "data_backups", "tmp", "screenshots", "hostinfo", "history_images", "archive", "__pycache__")
_lock = threading.RLock()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _collect_files(data_dir: Path) -> list[tuple[str, Path]]:
    files: list[tuple[str, Path]] = []
    try:
        entries = sorted(data_dir.iterdir(), key=lambda p: p.name)
    except OSError:
        return files
    for path in entries:
        if not path.is_file():
            continue
        name = path.name
        if name in _TOP_SPECIAL or (_TOP_FILE_RE.match(name) and not name.endswith(".tmp")):
            files.append((name, path))
    for dirname in _INCLUDE_DIRS:
        folder = data_dir / dirname
        if not folder.is_dir():
            continue
        try:
            candidates = sorted(folder.rglob("*"))
        except OSError:
            continue
        for path in candidates:
            if not path.is_file():
                continue
            rel = path.relative_to(data_dir)
            if any(part in _EXCLUDED_DIRS for part in rel.parts):
                continue
            if path.suffix in (".tmp", ".pyc"):
                continue
            files.append((rel.as_posix(), path))
    return files


def _sanitize_label(label: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", str(label or "").strip()).strip("-")[:40]
    return slug or "manual"


def _read_manifest(zip_path: Path) -> dict:
    with zipfile.ZipFile(zip_path) as zf:
        raw = zf.read(MANIFEST_NAME)
    info = json.loads(raw.decode("utf-8"))
    if not isinstance(info, dict) or info.get("kind") != _BACKUP_KIND:
        raise ValueError("不是有效的数据备份清单")
    return info


def _schema_version() -> int:
    try:
        raw = json.loads((DATA_DIR / "data_schema.json").read_text(encoding="utf-8"))
        return int(raw.get("version") or 0) if isinstance(raw, dict) else 0
    except Exception:  # noqa: BLE001
        return 0


def _prune_locked() -> int:
    try:
        backups = sorted(DATA_BACKUP_DIR.glob("data-backup-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return 0
    removed = 0
    for path in backups[BACKUP_KEEP:]:
        try:
            path.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def create_backup(label: str = "manual") -> dict:
    """创建数据目录 ZIP 备份（含清单与逐文件 SHA256），返回备份信息。"""
    with _lock:
        DATA_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        slug = _sanitize_label(label)
        name = f"data-backup-{stamp}-{slug}.zip"
        target = DATA_BACKUP_DIR / name
        tmp = DATA_BACKUP_DIR / (name + ".tmp")
        schema_version = _schema_version()
        entries: list[dict] = []
        try:
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                for rel, path in _collect_files(DATA_DIR):
                    try:
                        data = path.read_bytes()
                    except OSError:
                        continue
                    zf.writestr(rel, data)
                    entries.append({"path": rel, "bytes": len(data), "sha256": _sha256_bytes(data)})
                manifest = {
                    "schema": 1, "kind": _BACKUP_KIND, "created_at": now_str(), "label": slug,
                    "data_schema_version": schema_version, "files": entries,
                    "includes": list(_INCLUDE_DIRS), "special": list(_TOP_SPECIAL),
                    "excluded": list(_EXCLUDED_DIRS), "tool": "data_backup.py",
                }
                zf.writestr(MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2))
            os.replace(tmp, target)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        _prune_locked()
        st = target.stat()
        return {
            "name": name, "bytes": st.st_size, "files": len(entries), "label": slug,
            "created_at": manifest["created_at"], "data_schema_version": schema_version,
            "sha256": _sha256_file(target),
        }


def list_backups() -> dict:
    """列出可用数据备份（最新在前）。"""
    with _lock:
        DATA_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        items: list[dict] = []
        try:
            paths = sorted(DATA_BACKUP_DIR.glob("data-backup-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            paths = []
        for path in paths:
            if not _NAME_RE.match(path.name):
                continue
            try:
                st = path.stat()
                manifest = _read_manifest(path)
            except Exception:  # noqa: BLE001
                items.append({"name": path.name, "bytes": path.stat().st_size if path.exists() else 0,
                              "valid": False, "created_at": "", "label": "", "files": 0,
                              "data_schema_version": 0, "modified_at": ""})
                continue
            items.append({
                "name": path.name, "bytes": st.st_size, "valid": True,
                "created_at": str(manifest.get("created_at") or ""),
                "modified_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "label": str(manifest.get("label") or ""),
                "files": len(manifest.get("files") or []) if isinstance(manifest.get("files"), list) else 0,
                "data_schema_version": int(manifest.get("data_schema_version") or 0),
            })
        return {"backups": items, "dir": "data/data_backups", "keep": BACKUP_KEEP}


def resolve_backup_file(name: str) -> Path:
    clean = str(name or "").strip()
    if not _NAME_RE.match(clean) or ".." in clean:
        raise ValueError("备份文件名无效")
    root = DATA_BACKUP_DIR.resolve()
    path = (DATA_BACKUP_DIR / clean).resolve()
    try:
        path.relative_to(root)
    except Exception:  # noqa: BLE001
        raise ValueError("备份文件名无效") from None
    if not path.is_file():
        raise FileNotFoundError("备份文件不存在")
    return path


def _safe_rel(rel: str) -> bool:
    text = str(rel or "").replace("\\", "/")
    if not text or text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        return False
    parts = text.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    if len(parts) == 1:
        return parts[0] in _TOP_SPECIAL or bool(_TOP_FILE_RE.match(parts[0]))
    return parts[0] in _INCLUDE_DIRS


def restore_backup(name: str, safety_backup: bool = True) -> dict:
    """校验并还原数据备份；还原前默认创建 pre-restore 安全备份。"""
    with _lock:
        path = resolve_backup_file(name)
        try:
            manifest = _read_manifest(path)
        except zipfile.BadZipFile:
            raise ValueError("备份文件损坏，无法读取清单") from None
        entries = manifest.get("files")
        if not isinstance(entries, list) or not entries:
            raise ValueError("备份清单缺少文件列表")
        plan: list[tuple[str, str, int]] = []
        for item in entries:
            if not isinstance(item, dict):
                raise ValueError("备份清单格式错误")
            rel = str(item.get("path") or "")
            if not _safe_rel(rel):
                raise ValueError("备份条目路径不安全：" + rel)
            plan.append((rel, str(item.get("sha256") or ""), int(item.get("bytes") or 0)))
        stage = Path(tempfile.mkdtemp(prefix="itexe_restore_"))
        restored: list[str] = []
        try:
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
                for rel, expect_sha, expect_size in plan:
                    if rel not in names:
                        raise ValueError("备份缺少文件：" + rel)
                    data = zf.read(rel)
                    if len(data) != expect_size or _sha256_bytes(data) != expect_sha:
                        raise ValueError("备份文件校验失败：" + rel)
                    dest = stage / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
                    restored.append(rel)
            safety = ""
            if safety_backup:
                try:
                    safety = create_backup(label="pre-restore").get("name", "")
                except Exception:  # noqa: BLE001
                    safety = ""
            for rel in restored:
                src = stage / rel
                dst = DATA_DIR / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                tmp = dst.with_name(dst.name + f".{os.getpid()}.restore.tmp")
                shutil.copyfile(src, tmp)
                os.replace(tmp, dst)
        finally:
            shutil.rmtree(stage, ignore_errors=True)
        try:
            from . import state as _state
            _state.reset_caches()
            _state.ensure_schema()
        except Exception:  # noqa: BLE001
            pass
        storage_info: dict = {}
        try:
            from . import storage as _storage
            storage_info = _storage.rebuild_from_files()
        except Exception:  # noqa: BLE001
            storage_info = {}
        audit_integrity: dict = {}
        try:
            from . import audit as _audit
            audit_integrity = _audit.verify_chain()
        except Exception:  # noqa: BLE001
            audit_integrity = {}
        return {
            "name": path.name, "restored": len(restored), "files": restored,
            "safety_backup": safety,
            "data_schema_version": int(manifest.get("data_schema_version") or 0),
            "storage": storage_info,
            "audit_integrity": audit_integrity,
        }


def latest_backup_mtime() -> float:
    """最近一份数据备份的修改时间（没有备份返回 0）。"""
    try:
        paths = sorted(DATA_BACKUP_DIR.glob("data-backup-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
        return float(paths[0].stat().st_mtime) if paths else 0.0
    except OSError:
        return 0.0


def auto_backup_if_due() -> dict | None:
    """按维护策略定期自动备份：到达间隔（data_backup_interval_hours）且开关开启时创建 auto 备份。"""
    try:
        from . import maintenance
        policy = maintenance.get_policy()
    except Exception:  # noqa: BLE001
        policy = {"data_backup_enabled": 1, "data_backup_interval_hours": 24}
    try:
        if not int(policy.get("data_backup_enabled", 1)):
            return None
        hours = float(policy.get("data_backup_interval_hours", 24))
    except (TypeError, ValueError):
        hours = 24.0
    if hours <= 0:
        return None
    latest = latest_backup_mtime()
    if latest and (time.time() - latest) < hours * 3600.0:
        return None
    try:
        return create_backup(label="auto")
    except Exception:  # noqa: BLE001
        return None
