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
    """列出可用数据备份（最新在前），并附带自动备份状态（auto）。"""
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
            entries = manifest.get("files") if isinstance(manifest.get("files"), list) else []
            items.append({
                "name": path.name, "bytes": st.st_size, "valid": True,
                "created_at": str(manifest.get("created_at") or ""),
                "modified_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "label": str(manifest.get("label") or ""),
                "imported_at": str(manifest.get("imported_at") or ""),
                "files": len(entries),
                "data_schema_version": int(manifest.get("data_schema_version") or 0),
            })
        return {"backups": items, "dir": "data/data_backups", "keep": BACKUP_KEEP, "auto": auto_status(items)}


def auto_status(backups: list[dict] | None = None) -> dict:
    """自动备份当前状态：开关、间隔、最近一次备份与距离下次自动备份的整小时数（用于三端展示）。"""
    try:
        from . import maintenance
        policy = maintenance.get_policy()
    except Exception:  # noqa: BLE001
        policy = {}
    try:
        enabled = int(policy.get("data_backup_enabled", 1) or 0) == 1
    except (TypeError, ValueError):
        enabled = True
    try:
        hours = float(policy.get("data_backup_interval_hours", 24))
    except (TypeError, ValueError):
        hours = 24.0
    latest = latest_backup_mtime()
    last_at = ""
    last_name = ""
    last_label = ""
    if backups:
        last_name = str(backups[0].get("name") or "")
        last_label = str(backups[0].get("label") or "")
        last_at = str(backups[0].get("created_at") or backups[0].get("modified_at") or "")
    elif latest > 0:
        last_at = datetime.fromtimestamp(latest).strftime("%Y-%m-%d %H:%M:%S")
    next_at = ""
    hours_remaining = None
    due = False
    if enabled and hours > 0:
        if latest > 0:
            remain_sec = latest + hours * 3600.0 - time.time()
            due = remain_sec <= 0
            if due:
                hours_remaining = 0
            else:
                hours_remaining = int(remain_sec // 3600.0) + (1 if remain_sec % 3600.0 > 0.5 else 0)
            next_at = datetime.fromtimestamp(latest + hours * 3600.0).strftime("%Y-%m-%d %H:%M:%S")
        else:
            due = True
            hours_remaining = 0
    return {
        "enabled": enabled, "interval_hours": hours,
        "last_backup_at": last_at, "last_backup_name": last_name, "last_backup_label": last_label,
        "next_due_at": next_at, "hours_remaining": hours_remaining, "due": due,
    }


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


def _verify_zip_backup(path: Path) -> dict:
    """校验备份 ZIP 的清单、路径安全与逐文件 SHA256（导入外部备份时使用）。"""
    try:
        with zipfile.ZipFile(path) as zf:
            try:
                raw = zf.read(MANIFEST_NAME)
            except KeyError:
                raise ValueError("备份文件缺少清单 manifest.json") from None
            try:
                info = json.loads(raw.decode("utf-8"))
            except Exception:  # noqa: BLE001
                raise ValueError("备份清单格式错误") from None
            if not isinstance(info, dict) or info.get("kind") != _BACKUP_KIND:
                raise ValueError("不是有效的数据备份清单")
            entries = info.get("files")
            if not isinstance(entries, list) or not entries:
                raise ValueError("备份清单缺少文件列表")
            names = set(zf.namelist())
            for item in entries:
                if not isinstance(item, dict):
                    raise ValueError("备份清单格式错误")
                rel = str(item.get("path") or "")
                if not _safe_rel(rel):
                    raise ValueError("备份条目路径不安全：" + rel)
                if rel not in names:
                    raise ValueError("备份缺少文件：" + rel)
                expect_sha = str(item.get("sha256") or "")
                expect_size = int(item.get("bytes") or 0)
                digest = hashlib.sha256()
                size = 0
                with zf.open(rel) as fp:
                    for chunk in iter(lambda: fp.read(1024 * 1024), b""):
                        digest.update(chunk)
                        size += len(chunk)
                if size != expect_size or digest.hexdigest() != expect_sha:
                    raise ValueError("备份文件校验失败：" + rel)
            return info
    except zipfile.BadZipFile:
        raise ValueError("备份文件损坏，无法读取清单") from None


def preview_restore(name: str) -> dict:
    """还原前差异预览：对比备份清单与当前数据目录，返回将新增 / 将更新的文件与保持不变的文件。"""
    with _lock:
        path = resolve_backup_file(name)
        try:
            manifest = _read_manifest(path)
        except zipfile.BadZipFile:
            raise ValueError("备份文件损坏，无法读取清单") from None
        entries = manifest.get("files")
        if not isinstance(entries, list) or not entries:
            raise ValueError("备份清单缺少文件列表")
        backup_map: dict[str, tuple[str, int]] = {}
        for item in entries:
            if not isinstance(item, dict):
                raise ValueError("备份清单格式错误")
            rel = str(item.get("path") or "")
            if not _safe_rel(rel):
                raise ValueError("备份条目路径不安全：" + rel)
            backup_map[rel] = (str(item.get("sha256") or ""), int(item.get("bytes") or 0))
        current: dict[str, tuple[str, int]] = {}
        for rel, file_path in _collect_files(DATA_DIR):
            try:
                current[rel] = (_sha256_file(file_path), int(file_path.stat().st_size))
            except OSError:
                continue
        added: list[dict] = []
        modified: list[dict] = []
        unchanged = 0
        for rel in sorted(backup_map):
            sha, size = backup_map[rel]
            cur = current.get(rel)
            if cur is None:
                added.append({"path": rel, "bytes": size})
            elif cur[0] != sha:
                modified.append({"path": rel, "bytes": size, "current_bytes": cur[1]})
            else:
                unchanged += 1
        untouched = [{"path": rel, "bytes": current[rel][1]}
                     for rel in sorted(current) if rel not in backup_map]
        return {
            "name": path.name,
            "created_at": str(manifest.get("created_at") or ""),
            "label": str(manifest.get("label") or ""),
            "data_schema_version": int(manifest.get("data_schema_version") or 0),
            "total": len(backup_map),
            "added": added,
            "modified": modified,
            "unchanged": unchanged,
            "untouched": untouched,
            "added_count": len(added),
            "modified_count": len(modified),
            "untouched_count": len(untouched),
            "pre_restore_backup": True,
        }


def export_backup(name: str, target: str) -> dict:
    """把指定备份复制导出到用户选择的绝对路径（如 U 盘 / 其他目录）。"""
    with _lock:
        src = resolve_backup_file(name)
        raw_target = str(target or "").strip()
        if not raw_target:
            raise ValueError("请选择导出位置")
        dest = Path(raw_target).expanduser()
        if not dest.is_absolute():
            raise ValueError("导出位置必须是绝对路径")
        try:
            if dest.resolve() == src.resolve():
                raise ValueError("导出位置不能与备份源文件相同")
        except OSError:
            pass
        if dest.exists() and dest.is_dir():
            raise ValueError("导出位置必须是文件路径，不能是目录")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + f".{os.getpid()}.export.tmp")
        try:
            shutil.copyfile(src, tmp)
            os.replace(tmp, dest)
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
        return {"name": src.name, "target": str(dest), "bytes": dest.stat().st_size,
                "sha256": _sha256_file(dest)}


IMPORT_MAX_BYTES = 512 * 1024 * 1024


def import_backup(source: str, label: str = "import") -> dict:
    """校验并导入外部数据备份 ZIP 到 data/data_backups（导入后标签记为 import，可继续还原）。"""
    raw = str(source or "").strip()
    if not raw:
        raise ValueError("请选择要导入的数据备份 ZIP 文件")
    src = Path(raw).expanduser()
    if not src.is_file():
        raise FileNotFoundError("要导入的备份文件不存在")
    try:
        if src.stat().st_size > IMPORT_MAX_BYTES:
            raise ValueError("备份文件过大（上限 512 MB）")
        if src.resolve().parent == DATA_BACKUP_DIR.resolve() and _NAME_RE.match(src.name):
            raise ValueError("该文件已在数据备份目录中，无需重复导入")
    except OSError:
        pass
    manifest = _verify_zip_backup(src)
    slug = _sanitize_label(label or "import")
    with _lock:
        DATA_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        name = f"data-backup-{stamp}-{slug}.zip"
        target = DATA_BACKUP_DIR / name
        tmp = DATA_BACKUP_DIR / (name + ".tmp")
        try:
            with zipfile.ZipFile(src) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zout:
                for info in zin.infolist():
                    if info.filename == MANIFEST_NAME:
                        continue
                    zout.writestr(info.filename, zin.read(info.filename))
                imported = dict(manifest)
                imported["label"] = slug
                imported["imported_at"] = now_str()
                imported["imported_from"] = src.name
                zout.writestr(MANIFEST_NAME, json.dumps(imported, ensure_ascii=False, indent=2))
            os.replace(tmp, target)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        _prune_locked()
        st = target.stat()
        entries = manifest.get("files") if isinstance(manifest.get("files"), list) else []
        return {
            "name": name, "bytes": st.st_size, "files": len(entries), "label": slug,
            "created_at": str(manifest.get("created_at") or ""), "imported_at": imported["imported_at"],
            "imported_from": src.name, "data_schema_version": int(manifest.get("data_schema_version") or 0),
            "sha256": _sha256_file(target), "imported": True,
        }


def import_uploaded_backup(filename: str, data: bytes, label: str = "import") -> dict:
    """导入浏览器上传的备份字节流（Web 端「导入备份」使用；先落临时文件再走 import_backup 校验）。"""
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise ValueError("上传的备份文件为空")
    if len(data) > IMPORT_MAX_BYTES:
        raise ValueError("备份文件过大（上限 512 MB）")
    suffix = ".zip" if str(filename or "").lower().endswith(".zip") else ".upload.zip"
    fd, temp_name = tempfile.mkstemp(prefix="itexe_import_", suffix=suffix)
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        temp_path.write_bytes(bytes(data))
        return import_backup(str(temp_path), label=label)
    finally:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass


def delete_backup(name: str) -> dict:
    """删除指定的数据备份文件（仅限 data/data_backups 下的合法备份文件名）。"""
    with _lock:
        path = resolve_backup_file(name)
        size = int(path.stat().st_size)
        path.unlink()
        return {"deleted": path.name, "bytes": size}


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
