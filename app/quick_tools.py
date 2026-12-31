"""常用工具：在主界面内嵌管理工具快捷方式（程序 / 文件 / 文件夹 / CMD 命令）。

- 数据保存在 <数据目录>/quick_tools.json（id / name / kind / target / icon / source_path）；
- kind=path：启动时用系统默认方式打开路径（exe、文档、文件夹、.lnk、.url 等）；
- kind=command：作为 CMD 命令执行（例如 control 打开控制面板、ms-settings: 打开系统设置）；
- 上传的文件复制到 <数据目录>/quick_tools_files/ 下，不依赖原文件位置；
- 图标优先用系统 API 提取原图标（PNG data URI），失败时前端显示内置默认图标；
- 环境变量 ITEXE_QUICK_TOOLS_DRY_RUN=1 时只校验并返回将要执行的动作，不真正启动程序（测试用）。
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path

from .util import DATA_DIR, load_json, save_json

TOOLS_PATH = DATA_DIR / "quick_tools.json"
FILES_DIR = DATA_DIR / "quick_tools_files"
ICONS_DIR = DATA_DIR / "quick_tools_icons"
MAX_UPLOAD_BYTES = 64 * 1024 * 1024  # 单个上传文件上限 64 MB
MAX_TOOLS = 60
_lock = threading.RLock()
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{2,47}$")
_ICON_CACHE: dict[str, str] = {}


def _dry_run() -> bool:
    return str(os.environ.get("ITEXE_QUICK_TOOLS_DRY_RUN") or "").strip() in ("1", "true", "yes", "on")


def _ensure_dirs() -> None:
    FILES_DIR.mkdir(parents=True, exist_ok=True)
    ICONS_DIR.mkdir(parents=True, exist_ok=True)


def _new_id() -> str:
    digest = hashlib.sha1(("%s|%s|%s" % (time.time_ns(), os.getpid(), threading.get_ident())).encode("utf-8")).hexdigest()[:10]
    return "qt-" + digest


def _clean_text(value, limit: int = 260) -> str:
    return re.sub(r"[\x00-\x1f]", "", str(value or "")).strip()[:limit]


def _load_items() -> list[dict]:
    data = load_json(TOOLS_PATH, [])
    if not isinstance(data, list):
        return []
    out: list[dict] = []
    for raw in data:
        if not isinstance(raw, dict):
            continue
        tid = _clean_text(raw.get("id"), 64)
        target = _clean_text(raw.get("target"), 1000)
        if not tid or not target:
            continue
        kind = str(raw.get("kind") or "").strip().lower()
        if kind not in ("path", "command"):
            kind = "command" if _looks_like_command(target) else "path"
        out.append({
            "id": tid,
            "name": _clean_text(raw.get("name"), 80) or _default_name(target),
            "kind": kind,
            "target": target,
            "icon": str(raw.get("icon") or "")[:2_000_000] if str(raw.get("icon") or "").startswith("data:image/") else "",
            "source_path": _clean_text(raw.get("source_path"), 1000),
            "created_at": str(raw.get("created_at") or ""),
        })
    return out[:MAX_TOOLS]


def _save_items(items: list[dict]) -> None:
    save_json(TOOLS_PATH, items)


def _default_name(target: str) -> str:
    t = str(target or "").strip().strip('"')
    if not t:
        return "未命名工具"
    base = t.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    name = base.rsplit(".", 1)[0] if "." in base and not base.startswith(".") else base
    return _clean_text(name or t, 60) or "未命名工具"


def _looks_like_command(target: str) -> bool:
    t = str(target or "").strip().strip('"')
    if not t:
        return False
    if re.match(r"^[A-Za-z]:[\\/]", t) or t.startswith(("\\\\", ".\\", "./", "~")):
        return False
    if re.match(r"^[a-z][a-z0-9+.-]*:", t, re.I) and not re.match(r"^[A-Za-z]:[\\/]", t):
        return True  # ms-settings: / shell: 等协议
    first = t.split()[0].strip('"')
    if os.path.exists(t) or os.path.exists(first):
        return False
    if first.lower().endswith((".exe", ".cmd", ".bat", ".lnk", ".url", ".msc", ".cpl")):
        return True
    return True


def normalize_kind(kind: str, target: str) -> str:
    k = str(kind or "").strip().lower()
    if k in ("path", "file", "program", "app"):
        return "path"
    if k in ("command", "cmd", "shell"):
        return "command"
    t = str(target or "").strip().strip('"')
    if not t:
        return "path"
    if os.path.exists(t):
        return "path"
    if re.match(r"^[A-Za-z]:[\\/]", t) or t.startswith("\\\\"):
        return "path"
    if t.lower().startswith(("http://", "https://", "www.")):
        return "command"
    return "command"


def extract_icon(path: str) -> str:
    """提取 exe / dll / lnk 等文件的原图标并返回 PNG data URI；失败返回空字符串。"""
    raw_path = str(path or "").strip().strip('"')
    if not raw_path or sys.platform != "win32" or _dry_run():
        return ""
    try:
        resolved = str(Path(raw_path).expanduser())
        if not os.path.exists(resolved):
            return ""
        if os.path.isdir(resolved):
            return ""
        st = os.stat(resolved)
        key = hashlib.sha1((resolved.lower() + "|" + str(st.st_mtime_ns) + "|" + str(st.st_size)).encode("utf-8")).hexdigest()
        if key in _ICON_CACHE:
            return _ICON_CACHE[key]
        _ensure_dirs()
        out_path = ICONS_DIR / (key + ".png")
        if not out_path.is_file():
            env = dict(os.environ)
            env["ITEXE_QT_ICON_SRC"] = resolved
            env["ITEXE_QT_ICON_OUT"] = str(out_path)
            script = (
                "Add-Type -AssemblyName System.Drawing;"
                "$p=$env:ITEXE_QT_ICON_SRC;$o=$env:ITEXE_QT_ICON_OUT;"
                "try{$i=[System.Drawing.Icon]::ExtractAssociatedIcon($p);"
                "if($i){$b=$i.ToBitmap();$b.Save($o,[System.Drawing.Imaging.ImageFormat]::Png);$b.Dispose();$i.Dispose()}}catch{}"
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-STA", "-Command", script],
                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=12, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
            )
        if not out_path.is_file():
            _ICON_CACHE[key] = ""
            return ""
        data = out_path.read_bytes()
        if not data or not data.startswith(b"\x89PNG"):
            _ICON_CACHE[key] = ""
            return ""
        uri = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
        _ICON_CACHE[key] = uri
        return uri
    except Exception:  # noqa: BLE001
        return ""


def list_tools() -> list[dict]:
    with _lock:
        items = _load_items()
    for it in items:
        it["exists"] = (os.path.exists(it["target"]) if it.get("kind") == "path" else True)
    return items


def _prepare_target(target, kind: str = "") -> tuple[str, str]:
    """校验并规范化工具目标，返回 (target, kind)；供 add_tool / update_tool 共用。"""
    raw_target = _clean_text(target, 1000).strip('"')
    if not raw_target:
        raise ValueError("请填写工具路径或 CMD 命令")
    if "\n" in raw_target or "\r" in raw_target:
        raise ValueError("路径或命令不能包含换行")
    k = normalize_kind(kind, raw_target)
    if k == "path":
        expanded = os.path.expandvars(os.path.expanduser(raw_target))
        if not os.path.exists(expanded):
            raise ValueError("找不到该文件或目录：" + raw_target)
        raw_target = str(Path(expanded).resolve())
    else:
        low = raw_target.lower()
        if re.match(r"^[a-z]:[\\/]", raw_target) and os.path.exists(raw_target):
            k = "path"
        elif low.startswith(("http://", "https://")):
            pass  # 允许用 start 打开网址
    return raw_target, k


def add_tool(name, target, kind: str = "") -> dict:
    raw_target, k = _prepare_target(target, kind)
    label = _clean_text(name, 80) or _default_name(raw_target)
    icon = extract_icon(raw_target) if k == "path" else ""
    item = {
        "id": _new_id(), "name": label, "kind": k, "target": raw_target,
        "icon": icon, "source_path": raw_target if k == "path" else "",
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    with _lock:
        items = _load_items()
        if len(items) >= MAX_TOOLS:
            raise ValueError("常用工具数量已达上限（%d 个）" % MAX_TOOLS)
        items.append(item)
        _save_items(items)
    item["exists"] = True
    return item


def _safe_filename(filename: str) -> str:
    base = str(filename or "").replace("\\", "/").split("/")[-1].strip()
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base).strip().rstrip(".")
    if not base:
        base = "tool.exe"
    if len(base) > 120:
        stem, dot, ext = base.rpartition(".")
        if dot and len(ext) <= 10:
            base = stem[: 110] + "." + ext
        else:
            base = base[:120]
    return base


def upload_tool(filename, data_b64, name="") -> dict:
    """保存上传/拖拽的文件到工具目录并创建快捷方式（data_b64 可为带 data: 前缀的完整 data URI）。"""
    raw = str(data_b64 or "")
    if "," in raw and raw.lstrip().lower().startswith("data:"):
        raw = raw.split(",", 1)[1]
    try:
        payload = base64.b64decode(re.sub(r"\s+", "", raw), validate=False)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("文件内容不是有效的 base64 数据：%s" % exc) from exc
    if not payload:
        raise ValueError("文件内容为空")
    if len(payload) > MAX_UPLOAD_BYTES:
        raise ValueError("文件过大（限 %d MB）" % (MAX_UPLOAD_BYTES // (1024 * 1024)))
    safe = _safe_filename(filename)
    _ensure_dirs()
    tid = _new_id()
    dest = FILES_DIR / (tid + "_" + safe)
    dest.write_bytes(payload)
    label = _clean_text(name, 80) or _default_name(safe)
    icon = extract_icon(str(dest))
    item = {
        "id": tid, "name": label, "kind": "path", "target": str(dest),
        "icon": icon, "source_path": "", "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    with _lock:
        items = _load_items()
        if len(items) >= MAX_TOOLS:
            try:
                dest.unlink()
            except OSError:
                pass
            raise ValueError("常用工具数量已达上限（%d 个）" % MAX_TOOLS)
        items.append(item)
        _save_items(items)
    item["exists"] = True
    return item


def update_tool(tool_id, name=None, target=None, kind: str = "") -> dict:
    """编辑已有常用工具的名称 / 目标 / 类型；目标或类型变化时重新提取图标并清理旧上传副本。"""
    tid = str(tool_id or "").strip()
    if not tid:
        raise ValueError("缺少工具标识")
    with _lock:
        items = _load_items()
        idx = next((i for i, it in enumerate(items) if it["id"] == tid), -1)
        if idx < 0:
            raise FileNotFoundError("常用工具不存在")
        old = items[idx]
        raw_target, new_kind = _prepare_target(target, kind)
        label = _clean_text(name, 80) or _default_name(raw_target)
        old_target = str(old.get("target") or "")
        icon = str(old.get("icon") or "")
        if new_kind == "path":
            if new_kind != old.get("kind") or raw_target != old_target or not icon:
                icon = extract_icon(raw_target)
        else:
            icon = ""
        item = dict(old)
        item.update({
            "name": label, "kind": new_kind, "target": raw_target,
            "icon": icon, "source_path": raw_target if new_kind == "path" else "",
        })
        items[idx] = item
        _save_items(items)
        # 旧目标是本程序上传保存的副本且已不再被任何工具引用时，清理旧副本文件
        if old_target and old_target != raw_target:
            still_used = any(str(it.get("target") or "") == old_target for it in items)
            if not still_used:
                try:
                    tpath = Path(old_target).resolve()
                    tpath.relative_to(FILES_DIR.resolve())
                    if tpath.is_file():
                        tpath.unlink()
                except Exception:  # noqa: BLE001
                    pass
    item["exists"] = (os.path.exists(item["target"]) if item["kind"] == "path" else True)
    return item


def delete_tool(tool_id) -> dict:
    tid = str(tool_id or "").strip()
    if not tid:
        raise ValueError("缺少工具标识")
    with _lock:
        items = _load_items()
        found = None
        rest = []
        for it in items:
            if it["id"] == tid and found is None:
                found = it
            else:
                rest.append(it)
        if found is None:
            raise FileNotFoundError("常用工具不存在")
        _save_items(rest)
    target = found.get("target") or ""
    try:
        tpath = Path(target).resolve()
        tpath.relative_to(FILES_DIR.resolve())
        if tpath.is_file():
            tpath.unlink()
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "deleted": tid, "tools": list_tools()}


_GUI_COMMAND_NAMES = {
    "control", "control.exe", "explorer", "explorer.exe", "notepad", "notepad.exe",
    "taskmgr", "taskmgr.exe", "mstsc", "mstsc.exe", "regedit", "regedit.exe",
    "mmc", "mmc.exe", "calc", "calc.exe", "mspaint", "mspaint.exe",
}  # fmt: skip
_GUI_COMMAND_SUFFIXES = (".msc", ".cpl", ".lnk", ".url")


def command_launch_plan(target: str) -> dict:
    """返回 Windows 下 CMD 命令的启动计划（启动与测试共用）。

    v3.0.49：不再把整条命令交给 `cmd /c start "" <命令>`（start 会把带空格的首个参数当成
    可执行文件名，导致「netsh wlan show interfaces」被当成文件名而报找不到文件）。
    普通命令直接用 `cmd /k <命令>` 在新控制台执行并保留输出；控制面板等 GUI 命令用隐藏的
    `cmd /c <命令>` 启动，网址仍然交给系统默认浏览器。
    """
    cmd = str(target or "").strip()
    low = cmd.lower()
    if low.startswith(("http://", "https://")):
        return {"mode": "url", "argv": [cmd]}
    comspec = os.environ.get("COMSPEC") or "cmd.exe"
    first = (cmd.split(None, 1)[0] if cmd else "").strip('"').lower()
    if first in _GUI_COMMAND_NAMES or first.endswith(_GUI_COMMAND_SUFFIXES) or low.startswith(("ms-settings:", "shell:")):
        return {"mode": "gui", "argv": ["cmd.exe", "/d", "/s", "/c", cmd],
                "command_line": '{} /d /s /c "{}"'.format(comspec, cmd)}
    return {"mode": "console", "argv": ["cmd.exe", "/d", "/s", "/k", cmd],
            "command_line": '{} /d /s /k "{}"'.format(comspec, cmd)}


def reorder_tools(ids) -> list[dict]:
    """按前端拖拽后的 id 顺序保存常用工具排列；必须与现有工具集合完全一致。"""
    if not isinstance(ids, list) or any(not isinstance(x, str) for x in ids):
        raise ValueError("工具排序列表格式不正确")
    wanted = [x.strip() for x in ids]
    with _lock:
        items = _load_items()
        current = [it["id"] for it in items]
        if len(wanted) != len(current) or len(set(wanted)) != len(wanted) or set(wanted) != set(current):
            raise ValueError("工具顺序与现有列表不一致，请刷新后重试")
        if wanted != current:
            by_id = {it["id"]: it for it in items}
            _save_items([by_id[i] for i in wanted])
    return list_tools()


def launch_tool(tool_id) -> dict:
    tid = str(tool_id or "").strip()
    if not tid:
        raise ValueError("缺少工具标识")
    with _lock:
        items = _load_items()
    item = next((it for it in items if it["id"] == tid), None)
    if item is None:
        raise FileNotFoundError("常用工具不存在")
    target = item["target"]
    kind = item["kind"]
    if kind == "path" and not os.path.exists(target):
        raise FileNotFoundError("工具路径不存在：" + target)
    plan = command_launch_plan(target) if kind == "command" else None
    if _dry_run():
        result = {"ok": True, "dry_run": True, "id": tid, "kind": kind, "target": target}
        if plan is not None:
            result["launch_mode"] = plan["mode"]
            result["argv"] = list(plan["argv"])
            if plan.get("command_line"):
                result["command_line"] = plan["command_line"]
        return result
    try:
        if sys.platform == "win32":
            if kind == "path":
                try:
                    os.startfile(target)  # type: ignore[attr-defined]
                except Exception:
                    subprocess.Popen(["cmd.exe", "/d", "/s", "/c", "start", "", target], shell=False,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            else:
                assert plan is not None
                if plan["mode"] == "url":
                    os.startfile(target.strip())  # type: ignore[attr-defined]
                elif plan["mode"] == "gui":
                    subprocess.Popen(plan["command_line"], shell=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                else:
                    # 独立控制台窗口：netsh / ipconfig / ping 等命令输出保持可见，不随 cmd /k 立即关闭；
                    # 传入原始命令行并仅加一层外层引号，避免 list2cmdline 把整条命令包成 start 的“文件名”
                    subprocess.Popen(plan["command_line"], shell=False, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0x10))
        elif sys.platform == "darwin":
            subprocess.Popen(["open" if kind == "path" else "/bin/sh", target if kind == "path" else "-c", target])
        else:
            if kind == "path":
                subprocess.Popen(["xdg-open", target])
            else:
                subprocess.Popen(["/bin/sh", "-c", target])
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("启动失败：%s" % exc) from exc
    result = {"ok": True, "id": tid, "kind": kind, "target": target}
    if plan is not None:
        result["launch_mode"] = plan["mode"]
    return result


_URL_RE = re.compile(r"^[a-z][a-z0-9+.-]*://", re.I)


def normalize_url(value) -> str:
    """把笔记里识别到的网址规范为 http/https URL；其它协议一律拒绝。"""
    raw = str(value or "").strip().strip("<>")
    if not raw:
        raise ValueError("缺少网址")
    if raw.lower().startswith("www."):
        raw = "http://" + raw
    elif not _URL_RE.match(raw) and re.match(r"^[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?:[:/?#].*)?$", raw):
        raw = "http://" + raw
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("只支持打开 http / https 网址")
    if any(ch in raw for ch in ("\r", "\n", "\x00")):
        raise ValueError("网址格式不正确")
    return raw
