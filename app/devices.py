"""远程设备记录与在线状态：data/devices.json + 带短缓存的在线探测。

状态语义：
- online     最近一次探测成功（协助端在线）
- offline    探测失败（协助端未运行 / 网络不可达；error_kind=auth 表示配对码已变更）
- disconnected  用户主动点击「断开」：不再自动探测该设备，界面显示「已断开」，可点「重连」恢复
"""
from __future__ import annotations

import copy
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import fixes, remote
from .util import DATA_DIR, file_signature, load_json, new_id, now_str, save_json

DEVICES_PATH = DATA_DIR / "devices.json"
GROUPS_PATH = DATA_DIR / "device_groups.json"
GROUP_NAME_MAX = 24
RESERVED_GROUP_NAMES = {"未分组"}
_lock = threading.RLock()
_ping_cache: dict[str, tuple[float, dict]] = {}
PING_TTL = 3.5
# 配对码不匹配（auth）时缓存永不过期：不再自动重试探测（避免用旧配对码把协助端认证失败锁停），
# 等用户手动点「重连」更新配对信息或重新添加设备后再恢复探测。
AUTH_TTL = 120.0
PING_TIMEOUT = 2.0
# last_online_at 等心跳字段最多每 60 秒落盘一次，减少无意义的整文件重写
HEARTBEAT_PERSIST_INTERVAL = 60.0
_last_online_persist: dict[str, float] = {}

_devices_cache: list | None = None
_devices_sig: tuple | None = None
_groups_cache: list[dict] | None = None
_groups_sig: tuple | None = None


def _load() -> list:
    global _devices_cache, _devices_sig
    with _lock:
        sig = file_signature(DEVICES_PATH)
        if _devices_cache is not None and sig == _devices_sig:
            return copy.deepcopy(_devices_cache)
        data = load_json(DEVICES_PATH, [], quarantine=True)
        items = data if isinstance(data, list) else []
        _devices_cache = items
        _devices_sig = sig
        return copy.deepcopy(items)


def _save(items: list) -> None:
    global _devices_cache, _devices_sig
    with _lock:
        if _devices_cache is not None and items == _devices_cache:
            return
        save_json(DEVICES_PATH, items, compact=True)
        _devices_cache = copy.deepcopy(items)
        _devices_sig = file_signature(DEVICES_PATH)


# ---------------------------------------------------------------- 设备分组
def _normalize_groups(data) -> list[dict]:
    if not isinstance(data, list):
        return []
    out: list[dict] = []
    seen_ids: set[str] = set()
    for g in data:
        if not isinstance(g, dict):
            continue
        gid = str(g.get("id") or "").strip()
        name = str(g.get("name") or "").strip()
        if not gid or not name or gid in seen_ids:
            continue
        seen_ids.add(gid)
        out.append({"id": gid, "name": name[:GROUP_NAME_MAX], "created_at": g.get("created_at") or now_str()})
    return out


def _load_groups() -> list[dict]:
    global _groups_cache, _groups_sig
    with _lock:
        sig = file_signature(GROUPS_PATH)
        if _groups_cache is not None and sig == _groups_sig:
            return [dict(g) for g in _groups_cache]
        data = load_json(GROUPS_PATH, [], quarantine=True)
        out = _normalize_groups(data)
        _groups_cache = out
        _groups_sig = sig
        return [dict(g) for g in out]


def _save_groups(groups: list[dict]) -> None:
    global _groups_cache, _groups_sig
    with _lock:
        normalized = _normalize_groups(groups)
        if _groups_cache is not None and normalized == _groups_cache:
            return
        save_json(GROUPS_PATH, normalized, compact=True)
        _groups_cache = normalized
        _groups_sig = file_signature(GROUPS_PATH)


def _clean_group_name(name: str) -> str:
    value = re.sub(r"[\r\n\t]+", " ", str(name or "")).strip()
    if not value:
        raise ValueError("分组名称不能为空")
    if value in RESERVED_GROUP_NAMES:
        raise ValueError("「未分组」是保留名称，请换一个分组名称")
    if len(value) > GROUP_NAME_MAX:
        raise ValueError(f"分组名称最多 {GROUP_NAME_MAX} 个字")
    return value


def list_groups() -> list[dict]:
    """列出自定义分组（按创建顺序）。"""
    return [dict(g) for g in _load_groups()]


def get_group(group_id: str) -> dict | None:
    if not group_id:
        return None
    for g in _load_groups():
        if g.get("id") == group_id:
            return g
    return None


def create_group(name: str) -> dict:
    """新建设备分组；重名 / 空名 / 保留名称抛 ValueError（中文原因）。"""
    value = _clean_group_name(name)
    with _lock:
        groups = _load_groups()
        low = value.lower()
        if any(str(g.get("name") or "").lower() == low for g in groups):
            raise ValueError(f"已存在同名分组「{value}」")
        group = {"id": new_id("grp"), "name": value, "created_at": now_str()}
        groups.append(group)
        _save_groups(groups)
    return dict(group)


def rename_group(group_id: str, name: str) -> dict | None:
    value = _clean_group_name(name)
    with _lock:
        groups = _load_groups()
        target = next((g for g in groups if g.get("id") == group_id), None)
        if target is None:
            return None
        low = value.lower()
        if any(g.get("id") != group_id and str(g.get("name") or "").lower() == low for g in groups):
            raise ValueError(f"已存在同名分组「{value}」")
        target["name"] = value
        _save_groups(groups)
        return dict(target)


def delete_group(group_id: str) -> bool:
    """删除分组；组内设备自动移到「未分组」（group_id 置空），不会删除设备。"""
    with _lock:
        groups = _load_groups()
        remain = [g for g in groups if g.get("id") != group_id]
        if len(remain) == len(groups):
            return False
        _save_groups(remain)
        items = _load()
        changed = False
        for d in items:
            if d.get("group_id") == group_id:
                d["group_id"] = ""
                changed = True
        if changed:
            _save(items)
    return True


def set_device_group(device_id: str, group_id: str) -> dict | None:
    """把设备移入指定分组（group_id 为空字符串表示移出到未分组）。设备不存在返回 None；分组不存在抛 ValueError。"""
    gid = str(group_id or "").strip()
    if gid and get_group(gid) is None:
        raise ValueError("分组不存在或已被删除")
    found = None
    with _lock:
        items = _load()
        for d in items:
            if d.get("id") == device_id:
                d["group_id"] = gid
                found = dict(d)
                break
        if found is not None:
            _save(items)
    if found is None:
        return None
    out = sanitize(found)
    out["busy"] = device_id in _busy_ids()
    cached = _ping_cache.get(device_id)
    if cached:
        info = cached[1]
        out["online"] = bool(info.get("online"))
        out["error_kind"] = info.get("error_kind") or ""
        out["error"] = info.get("error") or ""
    else:
        out["online"] = False if out.get("disconnected") else None
        out["error_kind"] = ""
        out["error"] = ""
    return out


def get_device(device_id: str) -> dict | None:
    if not device_id or device_id == "local":
        return None
    for d in _load():
        if d.get("id") == device_id:
            return d
    return None


def _normalize_code_type(value) -> str:
    s = str(value or "").strip().lower()
    return s if s in ("mac", "random") else ""


def format_mac_display(raw) -> str:
    """把 MAC 地址归一为 AA:BB:CC:DD:EE:FF（失败返回空字符串）。"""
    digits = re.sub(r"[^0-9A-Fa-f]", "", str(raw or "")).upper()
    if len(digits) == 12:
        return ":".join(digits[i:i + 2] for i in range(0, 12, 2))
    return ""


def _code_meta_from_info(info: dict, code: str = "") -> tuple[str, str]:
    info = info if isinstance(info, dict) else {}
    ctype = _normalize_code_type(info.get("code_type"))
    cmac = format_mac_display(info.get("mac"))
    if not ctype and cmac and remote.normalize_code(code) == remote.normalize_code(cmac):
        ctype = "mac"
    return ctype, cmac


def sanitize(device: dict) -> dict:
    """去掉配对码等敏感字段，返回给前端展示。"""
    info = device.get("info") or {}
    gid = str(device.get("group_id") or "").strip()
    group = get_group(gid) if gid else None
    return {
        "id": device.get("id"),
        "name": device.get("name") or info.get("hostname") or device.get("host"),
        "host": device.get("host"),
        "port": device.get("port"),
        "hostname": info.get("hostname") or "",
        "os": info.get("os") or "",
        "user": info.get("user") or "",
        "elevated": bool(info.get("elevated")),
        "added_at": device.get("added_at"),
        "last_online_at": device.get("last_online_at"),
        "disconnected": bool(device.get("disconnected")),
        "group_id": group["id"] if group else "",
        "group_name": group["name"] if group else "",
        "code_type": _normalize_code_type(device.get("code_type")),
        "code_mac": format_mac_display(device.get("code_mac")),
        # 最近一次成功连接协商出的传输协议：v4（AES-256-GCM）/ v3（加密）/ v2（未加密）
        "transport": str(device.get("transport") or "").strip().lower()
        if str(device.get("transport") or "").strip().lower() in ("v4", "v3", "v2") else "",
    }


def code_type_hint(device: dict) -> str:
    """管理端配对码来源提示文案：MAC 码 / 随机码（旧记录未知时为空字符串）。"""
    ctype = _normalize_code_type(device.get("code_type"))
    if ctype == "mac":
        return "此配对码是对应的MAC地址"
    if ctype == "random":
        return "此配对码是随机生成"
    return ""


def transport_label(transport) -> str:
    """设备卡片传输加密状态文案（v3.0.58 第 1 项）：取最近一次成功连接的协商协议。"""
    t = str(transport or "").lower()
    if t == "v4":
        return "加密 v4"
    if t == "v3":
        return "加密 v3"
    if t == "v2":
        return "未加密 v2"
    return ""


def device_matches(device: dict, query: str) -> bool:
    """按关键字搜索设备：名称 / IP / 端口 / 主机名 / 系统 / 用户 / 分组 / MAC / 配对码来源 / 传输加密。

    多个关键字用空格分隔时要求全部命中（不区分大小写）。
    """
    q = str(query or "").strip().lower()
    if not q:
        return True
    ctype = _normalize_code_type((device or {}).get("code_type"))
    mac = format_mac_display(device.get("code_mac"))
    transport = str((device or {}).get("transport") or "")
    parts = [
        device.get("name"), device.get("host"), device.get("hostname"), device.get("os"),
        device.get("user"), device.get("group_name"), mac, mac.replace(":", ""), device.get("id"),
        device.get("port"), device.get("code"),
        ctype, ("mac" if ctype == "mac" else ""), ("随机" if ctype == "random" else ""),
        code_type_hint(device), transport, transport_label(transport),
    ]
    hay = " ".join(str(p) for p in parts if p not in (None, "")).lower()
    return all(tok in hay for tok in q.split())


def _busy_ids() -> set:
    busy = set()
    try:
        for f in fixes.list_fixes():
            if f.get("device_id") and f.get("device_id") != "local":
                if f.get("status") == "running" or f.get("rollback_status") == "running":
                    busy.add(f["device_id"])
    except Exception:  # noqa: BLE001
        pass
    return busy


def _cache_entry(online: bool, *, error_kind: str = "", error: str = "", data: dict | None = None) -> dict:
    ttl = AUTH_TTL if error_kind in ("auth", "pair_denied") else PING_TTL
    info: dict = {"online": bool(online), "error_kind": error_kind, "error": error, "ttl": ttl}
    if data is not None:
        info["data"] = data
    return info


def _cache_alive(cached, now: float) -> bool:
    if not cached:
        return False
    info = cached[1]
    if info.get("error_kind") == "auth":
        # 配对码不匹配：不自动重试（等用户手动「重连」/更新配对信息；成功连接或重新添加设备会覆盖缓存）
        return True
    try:
        return (now - float(cached[0])) < float(info.get("ttl", PING_TTL))
    except Exception:  # noqa: BLE001
        return False


def _apply_cache(entry: dict, cached) -> None:
    if cached:
        info = cached[1]
        entry["online"] = bool(info.get("online"))
        entry["error_kind"] = info.get("error_kind") or ""
        entry["error"] = info.get("error") or ""
    else:
        entry["online"] = None
        entry["error_kind"] = ""
        entry["error"] = ""


def _device_sort_key(device: dict) -> tuple:
    """左栏诊断设备排序：在线优先，其次按名称字母顺序（不区分大小写），离线同样按名称排序。"""
    name = str(device.get("name") or device.get("host") or "")
    host = str(device.get("host") or "")
    return (0 if device.get("online") is not False else 1, name.casefold(), host.casefold(),
            str(device.get("id") or ""))


def list_devices(ping: bool = False) -> list:
    """列出设备。ping=True 时对未命中缓存的设备并行探测在线状态（已断开的设备不探测）。

    返回顺序：在线设备优先，组内按名称字母顺序（不区分大小写）排列；离线设备在后并按名称排列。
    探测时先按 devices.json 顺序占位填充，避免缓存命中/并行探测先后影响结果顺序。
    """
    items = _load()
    now = time.time()
    busy = _busy_ids()
    results: list[dict | None] = [None] * len(items)
    to_ping: list[tuple[int, dict]] = []

    for index, d in enumerate(items):
        entry = sanitize(d)
        entry["busy"] = d["id"] in busy
        entry["error_kind"] = ""
        entry["error"] = ""
        if entry["disconnected"]:
            # 用户已主动断开：不再联系对方协助端
            entry["online"] = False
            results[index] = entry
            continue
        if not ping:
            _apply_cache(entry, _ping_cache.get(d["id"]))
            results[index] = entry
            continue
        if entry["busy"]:
            cached = _ping_cache.get(d["id"])
            entry["online"] = True if cached is None else bool(cached[1].get("online"))
            if cached:
                entry["error_kind"] = cached[1].get("error_kind") or ""
                entry["error"] = cached[1].get("error") or ""
            results[index] = entry
            continue
        cached = _ping_cache.get(d["id"])
        if _cache_alive(cached, now):
            _apply_cache(entry, cached)
            results[index] = entry
            continue
        to_ping.append((index, entry))

    if to_ping:
        records = {d["id"]: d for d in items}
        def check(item: tuple[int, dict]) -> tuple[int, dict]:
            index, e = item
            dev = records.get(e["id"])
            try:
                data = remote.ping(dev or {}, timeout=PING_TIMEOUT)
                _ping_cache[e["id"]] = (time.time(), _cache_entry(True, data=data))
                e["online"], e["error_kind"], e["error"] = True, "", ""
                e["last_online_at"] = now_str()
                # 记录本次成功协商出的传输协议（v4 AES-256-GCM / v3 加密 / v2 未加密）
                transport = remote.transport_label(dev or {}) or str(data.get("transport") or "")
                if transport in ("v4", "v3", "v2"):
                    e["transport"] = transport
                # 在线心跳顺带刷新配对码类型（MAC / 随机）与传输协议，旧设备记录无需手动重连即可显示
                ctype, cmac = _code_meta_from_info(data, str((dev or {}).get("code") or ""))
                need_meta = ctype and (e.get("code_type") != ctype or e.get("code_mac") != cmac)
                need_transport = transport in ("v4", "v3", "v2") and str((dev or {}).get("transport") or "") != transport
                if need_meta or need_transport:
                    with _lock:
                        cur = _load()
                        for d in cur:
                            if d.get("id") == e["id"]:
                                if need_meta:
                                    d["code_type"] = ctype
                                    d["code_mac"] = cmac
                                if need_transport:
                                    d["transport"] = transport
                                _save(cur)
                                break
                    if need_meta:
                        e["code_type"], e["code_mac"] = ctype, cmac
            except Exception as exc:  # noqa: BLE001
                kind = getattr(exc, "kind", "error") or "error"
                msg = str(exc)[:200]
                _ping_cache[e["id"]] = (time.time(), _cache_entry(False, error_kind=kind, error=msg))
                e["online"], e["error_kind"], e["error"] = False, kind, msg
            return index, e

        with ThreadPoolExecutor(max_workers=min(8, len(to_ping))) as pool:
            for index, e in pool.map(check, to_ping):
                results[index] = e

        ordered = [entry for entry in results if entry is not None]
        online_ids = {e["id"] for e in ordered if e.get("online") and not e.get("disconnected")}
        due_ids = {eid for eid in online_ids
                   if now - float(_last_online_persist.get(eid) or 0) >= HEARTBEAT_PERSIST_INTERVAL}
        if due_ids:
            with _lock:
                cur = _load()
                changed = False
                stamp = now_str()
                for d in cur:
                    if d.get("id") in due_ids and d.get("last_online_at") != stamp:
                        d["last_online_at"] = stamp
                        _last_online_persist[d.get("id")] = now
                        changed = True
                if changed:
                    _save(cur)
    ordered = [entry for entry in results if entry is not None]
    ordered.sort(key=_device_sort_key)
    return ordered


def add_device(host: str, port: int, code: str, name: str = "", device_id: str = "",
               group_id: str | None = None) -> dict:
    """验证并保存一台远程设备（通过 info 请求验证配对码）。device_id 非空时更新该已有设备。"""
    probe = {"host": host, "port": int(port), "code": code}
    # 首次连接默认直接自动配对（新版协助端立即通过，旧版协助端兼容等待确认）
    info = remote.fetch_info_paired(probe, timeout=8, pair_timeout=65)
    ctype, cmac = _code_meta_from_info(info, code)
    with _lock:
        items = _load()
        target_id = None
        existing = None
        if device_id:
            existing = next((d for d in items if d.get("id") == device_id), None)
        if existing is not None:
            target_id = device_id
        if not target_id:
            existing = next((d for d in items
                             if d.get("host") == host and int(d.get("port") or 0) == int(port)), None)
            if existing is not None:
                target_id = existing.get("id")
        if not target_id:
            target_id = new_id("dev")
        # 分组：显式传入时按传入（不存在则置空）；否则保留原设备的分组
        gid = str((existing or {}).get("group_id") or "")
        if group_id is not None:
            gid = str(group_id or "").strip()
        if gid and get_group(gid) is None:
            gid = ""
        device = {
            "id": target_id,
            "name": (name or info.get("hostname") or host).strip()[:40],
            "host": host,
            "port": int(port),
            "code": code,
            "code_type": ctype,
            "code_mac": cmac,
            "transport": remote.transport_label(probe) or str((existing or {}).get("transport") or ""),
            "group_id": gid,
            "info": {
                "hostname": info.get("hostname") or "",
                "os": info.get("os") or "",
                "user": info.get("user") or "",
                "elevated": bool(info.get("elevated")),
                "port": info.get("port") or int(port),
            },
            "added_at": (existing or {}).get("added_at") or now_str(),
            "last_online_at": now_str(),
            "disconnected": False,
        }
        # 去掉同 id 或同地址的旧记录（避免重复设备卡片）；更新已有设备时保持原位置，新设备追加在末尾
        replaced = False
        next_items = []
        for d in items:
            if d.get("id") == target_id or (d.get("host") == host and int(d.get("port") or 0) == int(port)):
                if not replaced:
                    next_items.append(device)
                    replaced = True
                continue
            next_items.append(d)
        if not replaced:
            next_items.append(device)
        _save(next_items)
    _ping_cache[target_id] = (time.time(), _cache_entry(True, data=info))
    out = sanitize(device)
    out.update({"online": True, "busy": False, "error_kind": "", "error": ""})
    return out


def set_disconnected(device_id: str, disconnected: bool = True) -> dict | None:
    """标记 / 取消「断开连接」。断开后不再自动探测该设备，点「重连」恢复。"""
    found = None
    with _lock:
        items = _load()
        for d in items:
            if d.get("id") == device_id:
                d["disconnected"] = bool(disconnected)
                found = dict(d)
                break
        if found is not None:
            _save(items)
    if found is None:
        return None
    _ping_cache.pop(device_id, None)
    out = sanitize(found)
    out.update({
        "busy": device_id in _busy_ids(),
        "online": False if disconnected else None,
        "error_kind": "", "error": "",
    })
    return out


def reconnect_device(device_id: str) -> dict:
    """用户点击「重连」：忽略缓存，立即用保存的连接信息重新验证并刷新设备信息。

    成功返回最新设备条目（并清除「已断开」标记）；失败抛出 RemoteError 并记录失败状态。
    """
    dev = get_device(device_id)
    if not dev:
        raise remote.RemoteError("设备不存在或已被清理", "protocol")
    try:
        info = remote.fetch_info_paired(dev, timeout=10.0, pair_timeout=65)
    except Exception as exc:  # noqa: BLE001
        kind = getattr(exc, "kind", "error") or "error"
        _ping_cache[device_id] = (time.time(), _cache_entry(False, error_kind=kind, error=str(exc)[:200]))
        raise
    now = time.time()
    saved = None
    ctype, cmac = _code_meta_from_info(info, str(dev.get("code") or ""))
    with _lock:
        items = _load()
        for d in items:
            if d.get("id") == device_id:
                old_info = d.get("info") or {}
                d["disconnected"] = False
                d["info"] = {
                    "hostname": info.get("hostname") or old_info.get("hostname") or "",
                    "os": info.get("os") or old_info.get("os") or "",
                    "user": info.get("user") or old_info.get("user") or "",
                    "elevated": bool(info.get("elevated")),
                    "port": info.get("port") or d.get("port"),
                }
                if ctype:
                    d["code_type"] = ctype
                    d["code_mac"] = cmac
                transport = remote.transport_label(dev) or str(info.get("transport") or "")
                if transport in ("v4", "v3", "v2"):
                    d["transport"] = transport
                d["last_online_at"] = now_str()
                saved = dict(d)
                break
        if saved is not None:
            _save(items)
    if saved is None:
        raise remote.RemoteError("设备不存在或已被清理", "protocol")
    _ping_cache[device_id] = (now, _cache_entry(True, data=info))
    out = sanitize(saved)
    out.update({
        "online": True,
        "busy": device_id in _busy_ids(),
        "error_kind": "", "error": "",
    })
    return out


def remove_device(device_id: str) -> bool:
    with _lock:
        items = _load()
        new_items = [d for d in items if d.get("id") != device_id]
        if len(new_items) == len(items):
            return False
        _save(new_items)
    _ping_cache.pop(device_id, None)
    return True
