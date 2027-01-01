"""运行数据维护：日志轮转、临时目录/截图清理、备份占用统计与清理。"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from .util import (BACKUP_DIR, DATA_DIR, HOSTINFO_DIR, SCREENSHOT_DIR, TMP_DIR,
                   append_rotating_log, file_signature, load_json, now_str, save_json)

MAX_LOG_BYTES = 2 * 1024 * 1024
LOG_BACKUPS = 3
SCREENSHOT_KEEP_DAYS = 30
SCREENSHOT_KEEP_LATEST = 300
BACKUP_KEEP_DAYS = 90
BACKUP_KEEP_LATEST = 50
HOSTINFO_KEEP_DAYS = 180
HOSTINFO_KEEP_LATEST = 200
POLICY_PATH = DATA_DIR / "maintenance_policy.json"
POLICY_DEFAULTS = {
    "backup_keep_days": BACKUP_KEEP_DAYS,
    "backup_keep_latest": BACKUP_KEEP_LATEST,
    "screenshot_keep_days": SCREENSHOT_KEEP_DAYS,
    "screenshot_keep_latest": SCREENSHOT_KEEP_LATEST,
    "hostinfo_keep_days": HOSTINFO_KEEP_DAYS,
    "hostinfo_keep_latest": HOSTINFO_KEEP_LATEST,
    # 数据备份自动执行（1 开启 / 0 关闭）与间隔（小时，0 关闭）；审计锚点导出间隔（小时，0 关闭）
    "data_backup_enabled": 1,
    "data_backup_interval_hours": 24,
    "audit_anchor_interval_hours": 24,
}
_POLICY_LIMITS = {
    "backup_keep_days": (0, 3650), "backup_keep_latest": (0, 1000),
    "screenshot_keep_days": (0, 3650), "screenshot_keep_latest": (0, 5000),
    "hostinfo_keep_days": (0, 3650), "hostinfo_keep_latest": (0, 5000),
    "data_backup_enabled": (0, 1), "data_backup_interval_hours": (0, 720),
    "audit_anchor_interval_hours": (0, 720),
}
_stats_lock = threading.RLock()
_stats_cache: dict | None = None
_stats_cache_at = 0.0
STATS_CACHE_TTL = 5.0
_count_cache: dict[str, tuple] = {}
_LOG_BASES = ("server.log", "remote_audit.log", "agent_audit.log")
_RECORD_LABELS = {
    "history.json": "会话历史",
    "report.json": "导出报告",
    "fixes.json": "修改方案",
    "devices.json": "设备记录",
    "device_groups.json": "设备记录",
    "config.json": "模型配置",
    "session.json": "会话状态",
    "device_sessions.json": "会话状态",
    "ui_state.json": "界面状态",
    "wininit_history.json": "旧版工具历史",
    "agent.json": "客户端配置",
    "client_id": "管理端标识",
}


def _log_file_names() -> set[str]:
    names: set[str] = set()
    for base in _LOG_BASES:
        names.add(base)
        for index in range(1, LOG_BACKUPS + 1):
            names.add(f"{base}.{index}")
    return names


def get_policy() -> dict:
    """读取持久化的运行数据保留策略（缺失/非法字段回退默认值）。"""
    raw = load_json(POLICY_PATH, {}, quarantine=True)
    src = raw if isinstance(raw, dict) else {}
    out = dict(POLICY_DEFAULTS)
    for key, default in POLICY_DEFAULTS.items():
        lo, hi = _POLICY_LIMITS[key]
        try:
            value = int(src.get(key, default))
        except (TypeError, ValueError):
            value = default
        out[key] = max(lo, min(hi, value))
    return out


def save_policy(patch: dict | None = None) -> dict:
    """合并保存保留策略并返回生效后的完整策略。"""
    current = get_policy()
    if isinstance(patch, dict):
        for key, default in POLICY_DEFAULTS.items():
            if key not in patch or patch.get(key) is None:
                continue
            lo, hi = _POLICY_LIMITS[key]
            try:
                value = int(patch.get(key))
            except (TypeError, ValueError):
                value = int(current.get(key, default))
            current[key] = max(lo, min(hi, value))
    save_json(POLICY_PATH, current, compact=True)
    invalidate_stats()
    return current


def _json_list_count(path: Path) -> int:
    try:
        sig = file_signature(path)
        cached = _count_cache.get(str(path))
        if cached is not None and cached[0] == sig:
            return int(cached[1])
        data = load_json(path, [], quarantine=True)
        count = len(data) if isinstance(data, list) else 0
        _count_cache[str(path)] = (sig, count)
        return count
    except Exception:  # noqa: BLE001
        return 0


def _dir_size(path: Path) -> tuple[int, int]:
    count = 0
    total = 0
    try:
        if not path.exists():
            return 0, 0
        for p in path.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                    count += 1
                except OSError:
                    pass
    except OSError:
        pass
    return count, total


def rotate_log_file(path: Path, max_bytes: int = MAX_LOG_BYTES, backups: int = LOG_BACKUPS) -> bool:
    """日志超过上限时轮转：name -> name.1 -> name.2 ...；返回是否发生轮转。"""
    try:
        path = Path(path)
        if not path.exists() or path.stat().st_size <= max_bytes:
            return False
        if backups <= 0:
            path.write_text("", encoding="utf-8")
            return True
        oldest = path.with_name(f"{path.name}.{backups}")
        try:
            if oldest.exists():
                oldest.unlink()
        except OSError:
            pass
        for index in range(backups - 1, 0, -1):
            src = path.with_name(f"{path.name}.{index}")
            dst = path.with_name(f"{path.name}.{index + 1}")
            try:
                if src.exists():
                    os.replace(src, dst)
            except OSError:
                pass
        try:
            os.replace(path, path.with_name(f"{path.name}.1"))
        except OSError:
            try:
                path.write_text("", encoding="utf-8")
            except OSError:
                return False
        return True
    except Exception:  # noqa: BLE001
        return False


def cleanup_tmp_dir(max_age_hours: float | None = None) -> dict:
    """清理 data/tmp；max_age_hours=None 时清空全部，否则只删超龄文件。"""
    removed = 0
    freed = 0
    cutoff = (time.time() - float(max_age_hours) * 3600.0) if max_age_hours is not None else None
    try:
        if not TMP_DIR.exists():
            return {"removed": 0, "freed": 0}
        for entry in list(TMP_DIR.iterdir()):
            try:
                if cutoff is not None and entry.stat().st_mtime >= cutoff:
                    continue
                if entry.is_dir():
                    cnt, size = _dir_size(entry)
                    shutil.rmtree(entry, ignore_errors=True)
                    removed += cnt
                    freed += size
                else:
                    size = entry.stat().st_size
                    entry.unlink()
                    removed += 1
                    freed += size
            except OSError:
                continue
    except OSError:
        pass
    return {"removed": removed, "freed": freed}


def _screenshot_files() -> list[tuple[float, int, Path]]:
    files: list[tuple[float, int, Path]] = []
    try:
        if not SCREENSHOT_DIR.exists():
            return files
        for p in SCREENSHOT_DIR.iterdir():
            if p.is_file():
                try:
                    st = p.stat()
                    files.append((st.st_mtime, st.st_size, p))
                except OSError:
                    pass
    except OSError:
        pass
    files.sort(key=lambda item: item[0], reverse=True)
    return files


def _screenshot_should_delete(index: int, mtime: float, cutoff: float, keep_days: int, keep_latest: int) -> bool:
    """与旧清理逻辑保持一致：按天数和最近数量两个上限保留截图。"""
    if index < keep_latest and mtime >= cutoff:
        return False
    if index < keep_latest and keep_days <= 0:
        return False
    if mtime >= cutoff and index >= keep_latest and keep_latest <= 0:
        return False
    return True


def screenshot_cleanup_candidates(keep_days: int = SCREENSHOT_KEEP_DAYS, keep_latest: int = SCREENSHOT_KEEP_LATEST) -> list[tuple[float, int, Path]]:
    files = _screenshot_files()
    cutoff = time.time() - max(0, int(keep_days)) * 86400.0
    keep_latest = max(0, int(keep_latest))
    keep_days = int(keep_days)
    return [item for index, item in enumerate(files)
            if _screenshot_should_delete(index, item[0], cutoff, keep_days, keep_latest)]


def cleanup_screenshots(keep_days: int = SCREENSHOT_KEEP_DAYS, keep_latest: int = SCREENSHOT_KEEP_LATEST) -> dict:
    """删除超过 keep_days 或超出 keep_latest 的旧截图/远程图片。"""
    removed = 0
    freed = 0
    try:
        for _mtime, size, path in screenshot_cleanup_candidates(keep_days, keep_latest):
            try:
                path.unlink()
                removed += 1
                freed += size
            except OSError:
                pass
    except OSError:
        pass
    return {"removed": removed, "freed": freed}


def _folder_files(folder: Path) -> list[tuple[float, int, Path]]:
    files: list[tuple[float, int, Path]] = []
    try:
        if not folder.exists():
            return files
        for p in folder.iterdir():
            if p.is_file():
                try:
                    st = p.stat()
                    files.append((st.st_mtime, st.st_size, p))
                except OSError:
                    pass
    except OSError:
        pass
    files.sort(key=lambda item: item[0], reverse=True)
    return files


def hostinfo_cleanup_candidates(keep_days: int = HOSTINFO_KEEP_DAYS,
                                keep_latest: int = HOSTINFO_KEEP_LATEST) -> list[tuple[float, int, Path]]:
    files = _folder_files(HOSTINFO_DIR)
    cutoff = time.time() - max(0, int(keep_days)) * 86400.0
    keep_latest = max(0, int(keep_latest))
    keep_days = int(keep_days)
    return [item for index, item in enumerate(files)
            if _screenshot_should_delete(index, item[0], cutoff, keep_days, keep_latest)]


def cleanup_hostinfo(keep_days: int = HOSTINFO_KEEP_DAYS, keep_latest: int = HOSTINFO_KEEP_LATEST) -> dict:
    """按天数和最近数量清理主机信息报告文件。"""
    removed = 0
    freed = 0
    try:
        for _mtime, size, path in hostinfo_cleanup_candidates(keep_days, keep_latest):
            try:
                path.unlink()
                removed += 1
                freed += size
            except OSError:
                pass
    except OSError:
        pass
    return {"removed": removed, "freed": freed}


def preview_hostinfo_cleanup(keep_days: int = HOSTINFO_KEEP_DAYS,
                             keep_latest: int = HOSTINFO_KEEP_LATEST) -> dict:
    candidates = hostinfo_cleanup_candidates(keep_days, keep_latest)
    return {"removed": len(candidates), "freed": sum(size for _mtime, size, _p in candidates),
            "keep_days": int(keep_days), "keep_latest": int(keep_latest)}


def backup_stats() -> dict:
    """统计 data/backups 的备份目录数量、文件数与占用空间。"""
    try:
        fixes = []
        try:
            from . import state
            fixes = state.load_fixes()
        except Exception:  # noqa: BLE001
            fixes = []
        protected: set[str] = set()
        for fix in fixes or []:
            if not isinstance(fix, dict):
                continue
            fid = str(fix.get("id") or "")
            status = str(fix.get("status") or "")
            rb = str(fix.get("rollback_status") or "")
            if status in ("pending", "running") or rb == "running":
                if fid:
                    protected.add(fid)
        dirs = [p for p in BACKUP_DIR.iterdir() if p.is_dir()] if BACKUP_DIR.exists() else []
        files = 0
        total = 0
        oldest = 0.0
        newest = 0.0
        for d in dirs:
            cnt, size = _dir_size(d)
            files += cnt
            total += size
            try:
                mt = d.stat().st_mtime
                oldest = mt if not oldest else min(oldest, mt)
                newest = max(newest, mt)
            except OSError:
                pass
        return {
            "count": len(dirs), "files": files, "bytes": total,
            "protected": len(protected & {d.name for d in dirs}),
            "oldest": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(oldest)) if oldest else "",
            "newest": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(newest)) if newest else "",
            "path": str(BACKUP_DIR),
        }
    except Exception:  # noqa: BLE001
        return {"count": 0, "files": 0, "bytes": 0, "protected": 0, "oldest": "", "newest": "", "path": str(BACKUP_DIR)}


def _open_fix_ids(fixes: list | None = None) -> set[str]:
    if fixes is None:
        try:
            from . import state
            fixes = state.load_fixes()
        except Exception:  # noqa: BLE001
            fixes = []
    out: set[str] = set()
    for fix in fixes or []:
        if not isinstance(fix, dict):
            continue
        fid = str(fix.get("id") or "")
        if not fid:
            continue
        if str(fix.get("status") or "") in ("pending", "running") or str(fix.get("rollback_status") or "") == "running":
            out.add(fid)
    return out


def backup_cleanup_candidates(keep_days: int = BACKUP_KEEP_DAYS, keep_latest: int = BACKUP_KEEP_LATEST) -> dict:
    """计算会被清理的旧备份目录（不执行删除），供清理前预览与清理共用。"""
    protected = _open_fix_ids()
    dirs: list[tuple[float, Path]] = []
    try:
        if BACKUP_DIR.exists():
            for d in BACKUP_DIR.iterdir():
                if d.is_dir():
                    try:
                        dirs.append((d.stat().st_mtime, d))
                    except OSError:
                        pass
    except OSError:
        pass
    dirs.sort(key=lambda item: item[0], reverse=True)
    cutoff = time.time() - max(0, int(keep_days)) * 86400.0
    keep_latest = max(0, int(keep_latest))
    remove: list[tuple[Path, int]] = []
    skipped = 0
    for index, (mtime, d) in enumerate(dirs):
        if d.name in protected:
            skipped += 1
            continue
        if index < keep_latest:
            continue
        if mtime >= cutoff and int(keep_days) > 0:
            continue
        _cnt, size = _dir_size(d)
        remove.append((d, size))
    return {"remove": remove, "skipped": skipped, "total": len(dirs)}


def preview_backup_cleanup(keep_days: int = BACKUP_KEEP_DAYS, keep_latest: int = BACKUP_KEEP_LATEST) -> dict:
    info = backup_cleanup_candidates(keep_days, keep_latest)
    return {"removed": len(info["remove"]), "freed": sum(size for _d, size in info["remove"]),
            "skipped": info["skipped"], "total": info["total"]}


def cleanup_backups(keep_days: int = BACKUP_KEEP_DAYS, keep_latest: int = BACKUP_KEEP_LATEST) -> dict:
    """清理旧备份目录：始终保留最近 keep_latest 个和待确认/执行中/还原中方案的备份。"""
    removed = 0
    freed = 0
    skipped = 0
    try:
        info = backup_cleanup_candidates(keep_days, keep_latest)
        skipped = info["skipped"]
        for d, size in info["remove"]:
            shutil.rmtree(d, ignore_errors=True)
            if not d.exists():
                removed += 1
                freed += size
    except Exception:  # noqa: BLE001
        pass
    return {"removed": removed, "freed": freed, "skipped": skipped}


def log_stats() -> dict:
    files = []
    total = 0
    candidates = []
    for base_name in _LOG_BASES:
        base = DATA_DIR / base_name
        for suffix in ("", ".1", ".2", ".3"):
            p = base.with_name(base.name + suffix) if suffix else base
            if p not in candidates:
                candidates.append(p)
    seen = set()
    for p in candidates:
        if p in seen or not p.exists():
            continue
        seen.add(p)
        try:
            st = p.stat()
            files.append({"name": p.name, "bytes": st.st_size,
                          "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime))})
            total += st.st_size
        except OSError:
            pass
    return {"files": files, "bytes": total}


def _record_stats() -> dict:
    """统计 data 目录下的会话、报告、方案、设备、配置等主体数据（不含日志与已单列的目录）。"""
    log_names = _log_file_names()
    groups: dict[str, list[int]] = {}
    files = 0
    total = 0
    history_bytes = 0
    history_messages = 0
    report_entries = 0
    fixes_count = 0
    try:
        data_items = sorted(DATA_DIR.iterdir(), key=lambda p: p.name)
    except OSError:
        data_items = []
    for p in data_items:
        try:
            if not p.is_file() or p.name in log_names:
                continue
            size = p.stat().st_size
        except OSError:
            continue
        label = _RECORD_LABELS.get(p.name, "其他数据")
        bucket = groups.setdefault(label, [0, 0])
        bucket[0] += size
        bucket[1] += 1
        total += size
        files += 1
        if p.name == "history.json":
            history_bytes += size
            history_messages = _json_list_count(p)
        elif p.name == "report.json":
            report_entries = _json_list_count(p)
        elif p.name == "fixes.json":
            fixes_count = _json_list_count(p)
    images_dir = DATA_DIR / "history_images"
    image_files, image_bytes = _dir_size(images_dir)
    if image_files or image_bytes:
        bucket = groups.setdefault("会话历史", [0, 0])
        bucket[0] += image_bytes
        bucket[1] += image_files
        history_bytes += image_bytes
        total += image_bytes
        files += image_files
    # v3.0.54：按主机独立的远程对话历史（data/device_history/<hash>.json）统一计入「会话历史」
    device_history_dir = DATA_DIR / "device_history"
    try:
        device_history_files = sorted(device_history_dir.glob("*.json")) if device_history_dir.exists() else []
    except OSError:
        device_history_files = []
    for p in device_history_files:
        try:
            size = p.stat().st_size
        except OSError:
            continue
        bucket = groups.setdefault("会话历史", [0, 0])
        bucket[0] += size
        bucket[1] += 1
        history_bytes += size
        history_messages += _json_list_count(p)
        total += size
        files += 1
    ordered_labels = ["会话历史", "导出报告", "修改方案", "设备记录", "模型配置", "会话状态", "界面状态", "其他数据"]
    items = []
    for label in ordered_labels + [k for k in groups if k not in ordered_labels]:
        if label in groups and label not in [x["label"] for x in items]:
            size, count = groups[label]
            items.append({"label": label, "bytes": size, "files": count})
    return {
        "bytes": total,
        "files": files,
        "items": items,
        "history": {"bytes": history_bytes, "messages": history_messages},
        "report": {"bytes": next((x["bytes"] for x in items if x["label"] == "导出报告"), 0), "entries": report_entries},
        "fixes": {"bytes": next((x["bytes"] for x in items if x["label"] == "修改方案"), 0), "count": fixes_count},
    }


def open_data_dir() -> dict:
    """在系统文件管理器中打开固定的 data 目录（不接受外部路径）。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = str(DATA_DIR)
    if sys.platform == "win32":
        starter = getattr(os, "startfile", None)
        if starter is not None:
            starter(path)
        else:
            subprocess.Popen(["explorer.exe", path])
    else:
        subprocess.Popen(["xdg-open", path])
    return {"path": path}


def open_backup_dir(fix_id: str) -> dict:
    """在系统文件管理器中打开某条方案对应的执行前快照目录（严格校验 ID 与路径）。"""
    import re
    clean = str(fix_id or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", clean):
        raise ValueError("方案 ID 无效")
    folder = (BACKUP_DIR / clean).resolve()
    try:
        folder.relative_to(BACKUP_DIR.resolve())
    except ValueError:
        raise ValueError("快照目录无效") from None
    if not folder.is_dir():
        raise FileNotFoundError("该方案还没有执行前快照目录")
    if sys.platform == "win32":
        starter = getattr(os, "startfile", None)
        if starter is not None:
            starter(str(folder))
        else:
            subprocess.Popen(["explorer.exe", str(folder)])
    else:
        subprocess.Popen(["xdg-open", str(folder)])
    return {"path": str(folder)}


def invalidate_stats() -> None:
    global _stats_cache, _stats_cache_at
    with _stats_lock:
        _stats_cache = None
        _stats_cache_at = 0.0


def data_backup_stats() -> dict:
    """数据备份目录（data/data_backups）占用与份数。"""
    try:
        from . import data_backup
        folder = data_backup.DATA_BACKUP_DIR
        keep = data_backup.BACKUP_KEEP
    except Exception:  # noqa: BLE001
        folder = DATA_DIR / "data_backups"
        keep = 20
    files, total = _dir_size(folder)
    try:
        zips = list(folder.glob("data-backup-*.zip")) if folder.exists() else []
        count = len(zips)
        latest = max((p.stat().st_mtime for p in zips), default=0.0)
        latest_at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(latest)) if latest else ""
    except OSError:
        count, latest_at = 0, ""
    return {"files": files, "bytes": total, "count": count, "latest_at": latest_at,
            "keep": int(keep), "path": str(folder)}


def stats(fresh: bool = False) -> dict:
    global _stats_cache, _stats_cache_at
    now = time.time()
    with _stats_lock:
        if not fresh and _stats_cache is not None and (now - _stats_cache_at) < STATS_CACHE_TTL:
            return _stats_cache
    backups = backup_stats()
    tmp_files, tmp_bytes = _dir_size(TMP_DIR)
    shot_files, shot_bytes = _dir_size(SCREENSHOT_DIR)
    host_files, host_bytes = _dir_size(HOSTINFO_DIR)
    dbackups = data_backup_stats()
    logs = log_stats()
    records = _record_stats()
    total_bytes = (int(backups.get("bytes") or 0) + tmp_bytes + shot_bytes + host_bytes
                   + int(dbackups.get("bytes") or 0)
                   + int(logs.get("bytes") or 0) + int(records.get("bytes") or 0))
    total_files = (int(backups.get("files") or 0) + tmp_files + shot_files + host_files
                   + int(dbackups.get("files") or 0)
                   + len(logs.get("files") or []) + int(records.get("files") or 0))
    result = {
        "generated_at": now_str(),
        "data_dir": str(DATA_DIR),
        "policy": get_policy(),
        "total": {"bytes": total_bytes, "files": total_files},
        "backups": backups,
        "data_backups": dbackups,
        "tmp": {"files": tmp_files, "bytes": tmp_bytes, "path": str(TMP_DIR)},
        "screenshots": {"files": shot_files, "bytes": shot_bytes, "path": str(SCREENSHOT_DIR)},
        "hostinfo": {"files": host_files, "bytes": host_bytes, "path": str(HOSTINFO_DIR)},
        "logs": logs,
        "records": records,
    }
    with _stats_lock:
        _stats_cache = result
        _stats_cache_at = time.time()
    return result


def rotate_all_logs() -> dict:
    rotated = 0
    for name in _LOG_BASES:
        if rotate_log_file(DATA_DIR / name):
            rotated += 1
    return {"rotated": rotated}


def preview_all(targets: list[str] | None = None, keep_days: int | None = None,
                keep_latest: int | None = None, screenshots_days: int | None = None,
                screenshots_latest: int | None = None, hostinfo_days: int | None = None,
                hostinfo_latest: int | None = None) -> dict:
    """计算清理预览（不执行任何删除）。"""
    policy = get_policy()
    wanted = {str(t) for t in (targets or []) if str(t).strip()}
    if not wanted:
        wanted = {"tmp", "logs", "screenshots"}
    if "backups" in wanted or keep_days is not None:
        wanted.add("backups")
    if hostinfo_days is not None or hostinfo_latest is not None:
        wanted.add("hostinfo")
    days = policy["backup_keep_days"] if keep_days is None else int(keep_days)
    latest = policy["backup_keep_latest"] if keep_latest is None else int(keep_latest)
    actions: dict = {}
    total_removed = 0
    total_freed = 0
    if "tmp" in wanted:
        tmp_files, tmp_bytes = _dir_size(TMP_DIR)
        actions["tmp"] = {"removed": tmp_files, "freed": tmp_bytes}
        total_removed += tmp_files
        total_freed += tmp_bytes
    if "logs" in wanted:
        count = 0
        names = []
        for name in _LOG_BASES:
            p = DATA_DIR / name
            try:
                if p.exists() and p.stat().st_size > MAX_LOG_BYTES:
                    count += 1
                    names.append(name)
            except OSError:
                pass
        actions["logs"] = {"rotated": count, "files": names}
    if "screenshots" in wanted:
        sd = policy["screenshot_keep_days"] if screenshots_days is None else int(screenshots_days)
        sl = policy["screenshot_keep_latest"] if screenshots_latest is None else int(screenshots_latest)
        candidates = screenshot_cleanup_candidates(sd, sl)
        freed = sum(size for _mtime, size, _p in candidates)
        actions["screenshots"] = {"removed": len(candidates), "freed": freed,
                                  "keep_days": int(sd), "keep_latest": int(sl)}
        total_removed += len(candidates)
        total_freed += freed
    if "hostinfo" in wanted:
        hd = policy["hostinfo_keep_days"] if hostinfo_days is None else int(hostinfo_days)
        hl = policy["hostinfo_keep_latest"] if hostinfo_latest is None else int(hostinfo_latest)
        info = preview_hostinfo_cleanup(hd, hl)
        actions["hostinfo"] = info
        total_removed += int(info.get("removed") or 0)
        total_freed += int(info.get("freed") or 0)
    if "backups" in wanted:
        info = preview_backup_cleanup(days, latest)
        info = dict(info)
        info["keep_days"] = int(days)
        info["keep_latest"] = int(latest)
        actions["backups"] = info
        total_removed += int(info.get("removed") or 0)
        total_freed += int(info.get("freed") or 0)
    return {"time": now_str(), "actions": actions, "total_removed": total_removed, "total_freed": total_freed}


def cleanup_all(targets: list[str] | None = None, keep_days: int | None = None,
                keep_latest: int | None = None, screenshots_days: int | None = None,
                screenshots_latest: int | None = None, hostinfo_days: int | None = None,
                hostinfo_latest: int | None = None) -> dict:
    """一键清理入口。targets 缺省为 tmp / logs / screenshots；backups/hostinfo 需显式包含或传对应参数。"""
    policy = get_policy()
    wanted = {str(t) for t in (targets or []) if str(t).strip()}
    if not wanted:
        wanted = {"tmp", "logs", "screenshots"}
    if "backups" in wanted or keep_days is not None:
        wanted.add("backups")
    if hostinfo_days is not None or hostinfo_latest is not None:
        wanted.add("hostinfo")
    days = policy["backup_keep_days"] if keep_days is None else int(keep_days)
    latest = policy["backup_keep_latest"] if keep_latest is None else int(keep_latest)
    result: dict = {"time": now_str(), "actions": {}}
    if "tmp" in wanted:
        result["actions"]["tmp"] = cleanup_tmp_dir()
    if "logs" in wanted:
        result["actions"]["logs"] = rotate_all_logs()
    if "screenshots" in wanted:
        sd = policy["screenshot_keep_days"] if screenshots_days is None else int(screenshots_days)
        sl = policy["screenshot_keep_latest"] if screenshots_latest is None else int(screenshots_latest)
        result["actions"]["screenshots"] = cleanup_screenshots(sd, sl)
    if "hostinfo" in wanted:
        hd = policy["hostinfo_keep_days"] if hostinfo_days is None else int(hostinfo_days)
        hl = policy["hostinfo_keep_latest"] if hostinfo_latest is None else int(hostinfo_latest)
        result["actions"]["hostinfo"] = cleanup_hostinfo(hd, hl)
    if "backups" in wanted:
        result["actions"]["backups"] = cleanup_backups(days, latest)
    invalidate_stats()
    result["stats"] = stats(fresh=True)
    return result


def startup_cleanup() -> dict:
    """服务启动时自动执行：清理 data/tmp、按保留策略清理截图/主机信息报告并回收孤立历史图片；
    按策略定期执行数据备份与审计锚点导出。"""
    policy = get_policy()
    try:
        cleanup_tmp_dir()
    except Exception:  # noqa: BLE001
        pass
    actions = {"tmp": {"removed": 0, "freed": 0}}
    try:
        actions["screenshots"] = cleanup_screenshots(policy["screenshot_keep_days"],
                                                     policy["screenshot_keep_latest"])
    except Exception:  # noqa: BLE001
        actions["screenshots"] = {"removed": 0, "freed": 0}
    try:
        actions["hostinfo"] = cleanup_hostinfo(policy["hostinfo_keep_days"], policy["hostinfo_keep_latest"])
    except Exception:  # noqa: BLE001
        actions["hostinfo"] = {"removed": 0, "freed": 0}
    try:
        from . import state
        actions["history_images"] = state.cleanup_orphan_history_images()
    except Exception:  # noqa: BLE001
        actions["history_images"] = {"removed": 0, "freed": 0}
    try:
        due = run_due_tasks()
        actions["data_backup"] = due["data_backup"]
        actions["audit_anchor"] = due["audit_anchor"]
    except Exception:  # noqa: BLE001
        actions["data_backup"] = {"created": False, "name": ""}
        actions["audit_anchor"] = {"created": False, "name": ""}
    invalidate_stats()
    return actions


def run_due_tasks() -> dict:
    """到期周期任务（v3.0.58）：自动数据备份与审计锚点导出（幂等，服务后台定时与启动清理共用）。"""
    result = {"data_backup": {"created": False, "name": ""}, "audit_anchor": {"created": False, "name": ""}}
    try:
        from . import data_backup
        created = data_backup.auto_backup_if_due()
        result["data_backup"] = {"created": bool(created), "name": str((created or {}).get("name") or "")}
    except Exception:  # noqa: BLE001
        pass
    try:
        policy = get_policy()
        from . import audit
        anchor = audit.auto_anchor_if_due(float(policy.get("audit_anchor_interval_hours", 24)))
        result["audit_anchor"] = {"created": bool(anchor), "name": str((anchor or {}).get("name") or "")}
    except Exception:  # noqa: BLE001
        pass
    if result["data_backup"]["created"] or result["audit_anchor"]["created"]:
        invalidate_stats()
    return result


def append_server_log(line: str) -> None:
    """供需要主动写 server.log 的代码使用（自带轮转）。"""
    try:
        append_rotating_log(DATA_DIR / "server.log", line if line.endswith("\n") else line + "\n")
    except Exception:  # noqa: BLE001
        pass
