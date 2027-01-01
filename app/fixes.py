"""待确认的修改方案：安全校验、自动备份、批准执行、跳过、一键还原、操作记录。"""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timedelta

from . import devices, probes, state
from .ps_runner import run_json, run_script, set_active_device
from .secret import redact_obj, redact_text
from .util import DATA_DIR, BACKUP_DIR, append_rotating_log, now_str, new_id, save_json, truncate

# 高危命令黑名单：批准执行前强制校验
_BLOCK_RULES: list[tuple[str, str]] = [
    (r"\bformat-volume\b|\bformat(\.com)?\s+[a-z]:", "禁止格式化磁盘"),
    (r"\b(clear-disk|initialize-disk|remove-partition|diskpart)\b", "禁止磁盘分区/初始化操作"),
    (r"\b(remove-item|ri|del|erase|rmdir|rd)\b[^\r\n]*(\\windows\\|\\program files|system32|\\users\\[^\\\r\n]+\\documents)",
     "禁止删除系统目录或个人文档目录"),
    (r"\breg\s+delete\b", "禁止使用 reg delete 删除注册表项"),
    (r"\b(bcdedit|vssadmin\s+delete|wevtutil\s+cl|cipher\s+/w)\b", "禁止修改引导配置/删除卷影副本/清除日志/擦除磁盘"),
    (r"\b(restart-computer|stop-computer|shutdown(\.exe)?\s+/[rsp])\b", "禁止自动重启或关机（请让用户手动重启）"),
    (r"\b(set-executionpolicy|enable-psremoting|winrm\s+quickconfig)\b", "禁止修改 PowerShell 执行策略或开启远程管理"),
    (r"\bnet\s+user\s+\S+[^\r\n]*/add\b", "禁止创建系统账户"),
    (r"\b(iex|invoke-expression)\b[^\r\n]*(\$\(|downloadstring|http)", "禁止下载并直接执行远程脚本"),
    (r"(downloadstring|invoke-webrequest|\biwr\b|\bcurl\b|\bwget\b)[^\r\n|]*\|\s*(iex|invoke-expression)\b", "禁止下载并直接执行远程脚本"),
]

_exec_lock = threading.Lock()
_status_lock = threading.RLock()
# 操作记录自动清理：待确认 / 执行中 / 还原中的方案始终保留；历史记录仅保留最近 200 条且不超过 90 天
HISTORY_LIMIT = 200
HISTORY_MAX_AGE_DAYS = 90
# 自动清理 / 清空操作记录前，把被移除的历史记录归档为 JSONL（便于事后追溯）
ARCHIVE_DIR = DATA_DIR / "archive"
ARCHIVE_PATH = ARCHIVE_DIR / "fixes_archive.jsonl"
ARCHIVE_MAX_BYTES = 5 * 1024 * 1024


def _archive_removed(items: list) -> int:
    """把被清理的历史操作记录追加到归档 JSONL（脱敏后写入；写失败不影响清理）。"""
    if not items:
        return 0
    now = now_str()
    lines = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            record = redact_obj(item)
            record["_archived_at"] = now
            lines.append(json.dumps(record, ensure_ascii=False, separators=(",", ":")))
        except Exception:  # noqa: BLE001
            continue
    if not lines:
        return 0
    try:
        append_rotating_log(ARCHIVE_PATH, "\n".join(lines) + "\n", max_bytes=ARCHIVE_MAX_BYTES, backups=2)
        return len(lines)
    except Exception:  # noqa: BLE001
        return 0


def archive_info() -> dict:
    """返回操作记录归档文件概况（路径 / 大小 / 条数）。"""
    try:
        if not ARCHIVE_PATH.exists():
            return {"path": "data/archive/fixes_archive.jsonl", "exists": False, "entries": 0, "bytes": 0}
        text = ARCHIVE_PATH.read_text(encoding="utf-8", errors="replace")
        return {"path": "data/archive/fixes_archive.jsonl", "exists": True,
                "entries": sum(1 for line in text.splitlines() if line.strip()),
                "bytes": ARCHIVE_PATH.stat().st_size}
    except OSError:
        return {"path": "data/archive/fixes_archive.jsonl", "exists": False, "entries": 0, "bytes": 0}


def _is_open_fix(fix: dict) -> bool:
    return fix.get("status") in ("pending", "running") or fix.get("rollback_status") == "running"


def _history_time(fix: dict) -> str:
    return str(fix.get("finished_at") or fix.get("rollback_finished_at") or fix.get("created_at") or "")


def _prune_items(fixes: list) -> list:
    """返回清理后的列表：仅删除超过条数/天数上限的历史记录，保留待确认与执行中的方案。"""
    history = [f for f in fixes if not _is_open_fix(f)]
    if not history:
        return fixes
    active_ids = {id(f) for f in fixes if _is_open_fix(f)}
    history.sort(key=_history_time, reverse=True)
    cutoff = (datetime.now() - timedelta(days=HISTORY_MAX_AGE_DAYS)).strftime("%Y-%m-%d %H:%M:%S")
    keep_ids = set(active_ids)
    for index, item in enumerate(history):
        if index >= HISTORY_LIMIT:
            break
        stamp = _history_time(item)
        if stamp and stamp < cutoff:
            continue
        keep_ids.add(id(item))
    if len(keep_ids) == len(fixes):
        return fixes
    return [item for item in fixes if id(item) in keep_ids]


def _removed_items(fixes: list, kept: list) -> list:
    kept_ids = {id(item) for item in kept}
    return [item for item in fixes if id(item) not in kept_ids]


def _load_pruned() -> list:
    def mutate(fixes: list):
        kept = _prune_items(fixes)
        if len(kept) != len(fixes):
            _archive_removed(_removed_items(fixes, kept))
            return kept, kept
        return None, kept
    return state.mutate_fixes(mutate)


def prune_history() -> int:
    """自动清理操作记录（只清理已完成/已跳过/已还原记录；备份目录不会自动删除），被移除记录先归档。"""
    with _status_lock:
        def mutate(fixes: list):
            kept = _prune_items(fixes)
            removed = len(fixes) - len(kept)
            if removed:
                _archive_removed(_removed_items(fixes, kept))
                return kept, removed
            return None, 0
        return state.mutate_fixes(mutate)


def recover_interrupted() -> int:
    """服务启动时恢复上次异常退出遗留的「执行中/还原中」记录，避免永久卡住。"""
    with _status_lock:
        def mutate(fixes: list):
            note = "执行被中断：程序在上次执行过程中退出，实际结果未知，请核对后重试或按还原命令处理。"
            rnote = "还原被中断：程序在上次还原过程中退出，实际结果未知，请核对后重试。"
            changed = 0
            for fix in fixes:
                if not isinstance(fix, dict):
                    continue
                if fix.get("status") == "running":
                    fix["status"] = "failed"
                    fix["finished_at"] = now_str()
                    if fix.get("exit_code") is None:
                        fix["exit_code"] = -1
                    old = str(fix.get("stderr") or "").strip()
                    fix["stderr"] = truncate((old + "\n" + note) if old else note, 2000)
                    changed += 1
                if fix.get("rollback_status") == "running":
                    fix["rollback_status"] = "failed"
                    fix["rollback_finished_at"] = now_str()
                    if fix.get("rollback_exit_code") is None:
                        fix["rollback_exit_code"] = -1
                    old = str(fix.get("rollback_stderr") or "").strip()
                    fix["rollback_stderr"] = truncate((old + "\n" + rnote) if old else rnote, 2000)
                    changed += 1
            return (fixes if changed else None), changed
        result = state.mutate_fixes(mutate)
        try:
            count = int(result or 0)
            if count:
                from .util import record_recovery_note
                record_recovery_note(
                    "interrupted", state.FIXES_PATH,
                    f"上次异常退出遗留 {count} 条执行中/还原中记录，已标记为失败并写入中断说明，请核对实际结果")
        except Exception:  # noqa: BLE001
            pass
        return result


def backup_info(fix_id: str) -> dict:
    """返回某条方案执行前快照目录的实际内容清单（不含注册表/文件本体）。"""
    clean_id = str(fix_id or "").strip()
    if not clean_id or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for ch in clean_id):
        return {"exists": False, "path": "", "files": [], "bytes": 0, "files_count": 0}
    folder = BACKUP_DIR / clean_id
    try:
        folder.resolve().relative_to(BACKUP_DIR.resolve())
    except Exception:  # noqa: BLE001
        return {"exists": False, "path": "", "files": [], "bytes": 0, "files_count": 0}
    files = []
    total = 0
    if folder.is_dir():
        try:
            for p in sorted(folder.rglob("*")):
                if p.is_file():
                    try:
                        size = p.stat().st_size
                    except OSError:
                        size = 0
                    total += size
                    files.append({"name": p.relative_to(folder).as_posix(), "bytes": size})
        except OSError:
            pass
    return {
        "exists": folder.is_dir(),
        "path": f"data/backups/{clean_id}",
        "files": files,
        "bytes": total,
        "files_count": len(files),
        "note": "执行前快照仅包含方案、机器信息与设备状态清单，不包含注册表或文件本体；还原依赖方案的还原命令。",
    }


def clear_history() -> int:
    """手动清空操作记录：删除已完成/已跳过/已还原记录，保留待确认与执行中的方案及备份文件；被移除记录先归档。"""
    with _status_lock:
        def mutate(fixes: list):
            kept = [fix for fix in fixes if _is_open_fix(fix)]
            removed = len(fixes) - len(kept)
            if removed:
                _archive_removed(_removed_items(fixes, kept))
                return kept, removed
            return None, 0
        return state.mutate_fixes(mutate)


def delete_history(ids: list[str]) -> dict:
    """按 id 删除指定的操作记录（支持多选）；待确认/执行中/还原中的方案始终保留。

    返回 {"removed": 实际删除条数, "skipped": 因执行中/待确认而保留的条数}。
    备份文件不随记录删除。
    """
    wanted = {str(item).strip() for item in (ids or []) if str(item).strip()}
    if not wanted:
        return {"removed": 0, "skipped": 0}
    with _status_lock:
        def mutate(fixes: list):
            kept = []
            removed = 0
            skipped = 0
            for fix in fixes:
                if fix.get("id") in wanted:
                    if _is_open_fix(fix):
                        kept.append(fix)
                        skipped += 1
                    else:
                        removed += 1
                else:
                    kept.append(fix)
            return (kept if removed else None), {"removed": removed, "skipped": skipped}
        return state.mutate_fixes(mutate)


def lint_commands(script: str) -> list[str]:
    """返回命中的高危规则说明列表（空列表 = 通过）。"""
    if not (script or "").strip():
        return ["修改命令为空"]
    violations = []
    for pattern, reason in _BLOCK_RULES:
        if re.search(pattern, script, flags=re.IGNORECASE):
            violations.append(reason)
    return violations


def _resolve_fix_device(fix: dict) -> tuple[dict | None, str | None]:
    """根据方案绑定的 device_id 返回远程设备记录；本机返回 (None, None)；设备丢失返回 (None, 错误信息)。"""
    dev_id = fix.get("device_id") or "local"
    if dev_id == "local":
        return None, None
    dev = devices.get_device(dev_id)
    if not dev:
        return None, f"该方案绑定的远程设备「{fix.get('device_name') or dev_id}」已不存在（可能已被清理），无法执行"
    return dev, None


def create_fix_from_proposal(args: dict, device: dict | None = None) -> dict:
    """由大模型 propose_fix 工具调用创建一条待确认方案（可绑定到远程设备）。"""
    if not isinstance(args, dict):
        raise ValueError("方案参数格式错误")
    title = str(args.get("title") or "").strip()
    problem = str(args.get("problem") or "").strip()
    solution = str(args.get("solution") or "").strip()
    commands = str(args.get("commands") or "").strip()
    rollback_instructions = str(args.get("rollback_instructions") or "").strip()
    rollback_commands = str(args.get("rollback_commands") or "").strip()
    if not title or not commands:
        raise ValueError("方案缺少标题或修改命令")
    if not rollback_instructions:
        rollback_instructions = "本次修改前已自动备份当前状态；如需恢复，请参考「操作记录」中的备份与修改命令。"
    fix_device_id = state.normalize_device_id((device or {}).get("id"))
    fix = {
        "id": new_id("fix"),
        "title": title[:120],
        "problem": problem[:1200],
        "solution": solution[:1200],
        "commands": commands[:4000],
        "rollback_instructions": rollback_instructions[:1500],
        "rollback_commands": rollback_commands[:4000],
        "lint_violations": lint_commands(commands),
        "device_id": fix_device_id,
        "device_name": (device or {}).get("name") or "本机",
        "session_id": state.get_session_id(fix_device_id),
        "status": "pending",
        "created_at": now_str(),
        "approved_at": None,
        "finished_at": None,
        "backup_path": "",
        "exit_code": None,
        "stdout": "",
        "stderr": "",
        "elevated": False,
        "rollback_status": None,
        "rollback_exit_code": None,
        "rollback_stdout": "",
        "rollback_stderr": "",
        "rollback_finished_at": None,
    }
    with _status_lock:
        def add(fixes: list):
            kept = _prune_items(fixes)
            kept.append(fix)
            return kept, None
        state.mutate_fixes(add)
    return fix


def list_fixes() -> list:
    with _status_lock:
        fixes = _load_pruned()
        fixes.sort(key=lambda f: f.get("created_at") or "", reverse=True)
        return fixes


def _device_snapshot() -> list:
    """修改前的设备状态快照（用于备份/追溯）。"""
    script = r"""
$items = @()
try {
  foreach ($d in @(Get-PnpDevice -ErrorAction SilentlyContinue)) {
    $items += [pscustomobject]@{ Name = [string]$d.FriendlyName; InstanceId = [string]$d.InstanceId; Status = [string]$d.Status; Class = [string]$d.Class }
  }
} catch {}
if ($items.Count -eq 0) {
  try {
    foreach ($d in @(Get-CimInstance Win32_PnPEntity -ErrorAction SilentlyContinue)) {
      $items += [pscustomobject]@{ Name = [string]$d.Name; InstanceId = [string]$d.DeviceID; Status = [string]$d.Status; Class = [string]$d.PNPClass }
    }
  } catch {}
}
$items
"""
    res = run_json(script, timeout=45)
    if isinstance(res, list):
        return res
    if isinstance(res, dict) and res.get("__error"):
        return [{"error": res["__error"]}]
    return []


def _do_backup(fix: dict) -> str:
    """保存执行前快照（方案、机器信息与设备状态清单，不含注册表/文件本体），返回相对路径。"""
    backup_dir = BACKUP_DIR / fix["id"]
    backup_dir.mkdir(parents=True, exist_ok=True)
    machine = {}
    try:
        ov = probes.probe_system_overview()
        machine = {k: ov.get(k) for k in ("Hostname", "User", "OS", "OSVersion", "Model", "BootTime")}
    except Exception:  # noqa: BLE001
        pass
    save_json(backup_dir / "fix.json", fix)
    save_json(backup_dir / "meta.json", {"time": now_str(), "machine": machine,
                                         "note": "执行前快照：仅包含方案内容、机器信息与设备状态清单，不包含注册表或文件本体"})
    try:
        devices = _device_snapshot()
        save_json(backup_dir / "devices_snapshot.json", devices)
    except Exception:  # noqa: BLE001
        pass
    return f"data/backups/{fix['id']}"


def approve_fix(fix_id: str, force: bool = False) -> tuple[bool, object]:
    """批准并执行。返回 (ok, fix 或错误信息 / 需二次确认载荷)。

    命中高危命令黑名单时默认拒绝并返回 requires_confirm / risk；用户在界面明确二次确认后
    传 force=True 再次批准，记录 lint_override 后执行，与手动命令行的高风险确认保持一致。
    """
    with _status_lock:
        fix = state.get_fix(fix_id)
        if not fix:
            return False, "未找到该修改方案"
        if fix.get("status") != "pending":
            return False, f"当前状态为 {fix.get('status')}，无法重复执行"
        violations = lint_commands(fix.get("commands") or "")
        if violations and not force:
            return False, {
                "error": "高风险操作需要二次确认：" + "；".join(violations),
                "risk": violations,
                "requires_confirm": True,
            }
        dev, dev_err = _resolve_fix_device(fix)
        if dev_err:
            return False, dev_err
        patch = {"status": "running", "approved_at": now_str()}
        if violations:
            patch["lint_override"] = True
            patch["lint_override_at"] = now_str()
        fix = state.update_fix(fix_id, patch)
    t = threading.Thread(target=_run_fix_thread, args=(fix_id,), daemon=True)
    t.start()
    return True, fix


def _run_fix_thread(fix_id: str) -> None:
    try:
        with _exec_lock:
            fix = state.get_fix(fix_id)
            if not fix:
                return
            device, dev_err = _resolve_fix_device(fix)
            if dev_err:
                state.update_fix(fix_id, {"status": "failed", "finished_at": now_str(),
                                          "exit_code": -1, "stderr": redact_text(dev_err)})
                return
            set_active_device(device)  # 本机为 None；远程则让探测/执行都走对方协助端
            try:
                backup_path = _do_backup(fix)
                state.update_fix(fix_id, {"backup_path": backup_path})
                res = run_script(fix.get("commands") or "", timeout=600, elevate=True)
            finally:
                set_active_device(None)
            # 执行后刷新探测缓存，保证后续体检/排查拿到最新状态
            probes.invalidate_cache()
            failed = res["exit_code"] != 0
            state.update_fix(fix_id, {
                "status": "failed" if failed else "done",
                "finished_at": now_str(),
                "exit_code": res["exit_code"],
                "stdout": truncate(redact_text(res.get("stdout") or ""), 6000),
                "stderr": truncate(redact_text(res.get("stderr") or ""), 2000),
                "elevated": bool(res.get("elevated")),
            })
    except Exception as exc:  # noqa: BLE001
        state.update_fix(fix_id, {"status": "failed", "finished_at": now_str(),
                                  "exit_code": -1, "stderr": truncate(f"执行异常：{redact_text(str(exc))}", 2000)})


def skip_fix(fix_id: str) -> tuple[bool, object]:
    with _status_lock:
        fix = state.get_fix(fix_id)
        if not fix:
            return False, "未找到该修改方案"
        if fix.get("status") != "pending":
            return False, "只有待确认的方案可以跳过"
        fix = state.update_fix(fix_id, {"status": "skipped", "finished_at": now_str()})
        return True, fix


def rollback_fix(fix_id: str) -> tuple[bool, object]:
    """执行可自动还原的 rollback_commands。"""
    with _status_lock:
        fix = state.get_fix(fix_id)
        if not fix:
            return False, "未找到该操作记录"
        if fix.get("status") not in ("done", "failed"):
            return False, "只有已执行的方案可以还原"
        if fix.get("rollback_status") in ("running", "done"):
            return False, "该方案已还原或正在还原"
        rb = (fix.get("rollback_commands") or "").strip()
        if not rb:
            return False, "该方案没有提供可自动执行的还原命令，请按「还原说明」手动处理"
        violations = lint_commands(rb)
        if violations:
            return False, "还原命令未通过安全校验：" + "；".join(violations)
        dev, dev_err = _resolve_fix_device(fix)
        if dev_err:
            return False, dev_err
        state.update_fix(fix_id, {"rollback_status": "running", "rollback_exit_code": None})
    t = threading.Thread(target=_run_rollback_thread, args=(fix_id, rb), daemon=True)
    t.start()
    return True, state.get_fix(fix_id)


def _run_rollback_thread(fix_id: str, rollback_commands: str) -> None:
    try:
        with _exec_lock:
            fix = state.get_fix(fix_id) or {}
            device, dev_err = _resolve_fix_device(fix)
            if dev_err:
                state.update_fix(fix_id, {"rollback_status": "failed", "rollback_finished_at": now_str(),
                                          "rollback_stderr": redact_text(dev_err)})
                return
            set_active_device(device)
            try:
                res = run_script(rollback_commands, timeout=600, elevate=True)
            finally:
                set_active_device(None)
            probes.invalidate_cache()
            failed = res["exit_code"] != 0
            state.update_fix(fix_id, {
                "rollback_status": "failed" if failed else "done",
                "rollback_exit_code": res["exit_code"],
                "rollback_stdout": truncate(redact_text(res.get("stdout") or ""), 4000),
                "rollback_stderr": truncate(redact_text(res.get("stderr") or ""), 2000),
                "rollback_finished_at": now_str(),
            })
    except Exception as exc:  # noqa: BLE001
        state.update_fix(fix_id, {"rollback_status": "failed", "rollback_finished_at": now_str(),
                                  "rollback_stderr": truncate(f"还原异常：{redact_text(str(exc))}", 2000)})
