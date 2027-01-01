"""Windows AI助手-客户端（协助端 / 被控端）原生桌面程序。

对方电脑上双击运行的独立窗口程序：
  - 界面显示「连接地址 + 配对码」，一键复制发给对方；
  - 内置 TCP 服务（NDJSON 协议，与 PowerShell 版客户端完全兼容）：
      ping / info / run_json（只读探测）/ run_script（管理端用户批准的修改或手动命令）；
  - 启动时尝试 UAC 提权（管理员可直接执行修复）；管理员运行时自动添加临时防火墙规则并在退出时移除；
  - 同一来源在 60 秒内配对码/签名连续错误 5 次，仅临时限制该来源 60 秒（可在界面解除），不会退出客户端；
    点窗口关闭按钮会收纳到系统托盘继续等待连接（右键托盘图标可退出），用完后点「退出」或托盘菜单「退出」即结束。
"""
from __future__ import annotations

import ctypes
import hashlib
import hmac
import json
import os
import platform
import queue
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

import tkinter as tk

from . import about_help, autostart
from .dialogs import DialogHero, dialog_card, primary_button, secondary_button, show_confirm, show_notice
from .theme import (C, F, FAM, FAM_EMOJI, FAM_MONO, PillButton, RoundedBox, ScrollFrame, TagChip,
                    apply_window_icon, bind_mousewheel, bind_repaint_on_restore, cancel_window_timers,
                    center_window, draw_brand_logo, layout_scale, link_label, popup_rounded_menu,
                    repaint_window, resource_path, round_rect, show_toast, show_window, widget_bg)
from .tray import TrayIcon
from .. import remote_crypto
from ..util import DATA_DIR, append_rotating_log, file_signature, load_json, now_str, save_json

PS = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
CREATE_NO_WINDOW = 0x08000000
DEFAULT_PORT = 28765
APP_TITLE = "Windows AI助手-客户端"  # 窗口标题 / 任务栏 / 托盘提示统一名称
# 配对码持久化：同一台电脑重新打开客户端后配对码保持不变，管理端保存的设备记录才能直接「重连」
AGENT_STATE_PATH = DATA_DIR / "agent.json"
AGENT_TRUST_PATH = DATA_DIR / "agent_trust.json"
AGENT_AUDIT_PATH = DATA_DIR / "agent_audit.log"
PROTOCOL_VERSION = 2
PROTOCOL_VERSION_V3 = remote_crypto.V3
PROTOCOL_VERSION_V4 = remote_crypto.V4
ENCRYPTED_PROTOCOLS = (remote_crypto.V3, remote_crypto.V4)
TS_TOLERANCE = 300
NONCE_TTL = 600
PAIR_TIMEOUT = 120.0
_TRUST_LOCK = threading.RLock()
_TRUST_CACHE: dict | None = None
_TRUST_SIG: tuple | None = None
TOUCH_PERSIST_INTERVAL = 30.0

# 认证失败限制：按来源 IP 在时间窗口内计数，超限后仅临时限制该来源，不退出客户端
AUTH_FAIL_LIMIT = 5
AUTH_FAIL_WINDOW = 60.0
AUTH_BLOCK_SECONDS = 60.0


def _code_fp(code: str) -> str:
    return hashlib.sha256(normalize_code(code).encode("ascii", "ignore")).hexdigest()[:16]


def _load_trust_store() -> dict:
    global _TRUST_CACHE, _TRUST_SIG
    sig = file_signature(AGENT_TRUST_PATH)
    if _TRUST_CACHE is not None and sig == _TRUST_SIG:
        return _TRUST_CACHE
    data = load_json(AGENT_TRUST_PATH, {}, quarantine=True)
    _TRUST_CACHE = data if isinstance(data, dict) else {}
    _TRUST_SIG = sig
    return _TRUST_CACHE


def _save_trust_store(store: dict) -> None:
    global _TRUST_CACHE, _TRUST_SIG
    save_json(AGENT_TRUST_PATH, store, compact=True)
    _TRUST_CACHE = store
    _TRUST_SIG = file_signature(AGENT_TRUST_PATH)


def trusted_clients(code: str) -> list[dict]:
    """返回当前配对码下已允许连接的管理端列表。"""
    fp = _code_fp(code)
    with _TRUST_LOCK:
        items = _load_trust_store().get(fp)
        return [dict(x) for x in items if isinstance(x, dict)] if isinstance(items, list) else []


def is_trusted_client(client_id: str, code: str) -> bool:
    cid = str(client_id or "").lower()
    return any(str(x.get("id") or "") == cid for x in trusted_clients(code))


def _save_trusted(code: str, client_id: str, name: str, peer: str) -> None:
    fp = _code_fp(code)
    cid = str(client_id or "").lower()
    with _TRUST_LOCK:
        store = _load_trust_store()
        items = store.get(fp) if isinstance(store.get(fp), list) else []
        now = now_str()
        found = False
        for item in items:
            if isinstance(item, dict) and str(item.get("id") or "") == cid:
                item.update({"name": name or item.get("name") or "", "last_peer": peer,
                             "last_seen": now, "paired_at": item.get("paired_at") or now})
                found = True
                break
        if not found:
            items.append({"id": cid, "name": name or "", "peer": peer, "last_peer": peer,
                          "paired_at": now, "last_seen": now})
        # 只保留最近 32 个已配对管理端
        items = items[-32:]
        store[fp] = items
        _save_trust_store(store)


def _touch_trusted(code: str, client_id: str, peer: str) -> None:
    fp = _code_fp(code)
    cid = str(client_id or "").lower()
    with _TRUST_LOCK:
        store = _load_trust_store()
        items = store.get(fp) if isinstance(store.get(fp), list) else []
        changed = False
        now_ts = time.time()
        for item in items:
            if isinstance(item, dict) and str(item.get("id") or "") == cid:
                item["last_peer"] = peer
                prev = str(item.get("last_seen") or "")
                try:
                    prev_ts = time.mktime(time.strptime(prev, "%Y-%m-%d %H:%M:%S")) if prev else 0.0
                except Exception:  # noqa: BLE001
                    prev_ts = 0.0
                # 节流：last_seen 最多每 30 秒落盘一次，避免每个远程请求都重写信任文件
                if now_ts - prev_ts >= TOUCH_PERSIST_INTERVAL:
                    item["last_seen"] = now_str()
                    changed = True
                break
        if changed:
            store[fp] = items
            _save_trust_store(store)


def revoked_clients(code: str) -> list[dict]:
    """返回当前配对码下已被移除信任的管理端（需要恢复允许后才能再次连接）。"""
    fp = _code_fp(code)
    with _TRUST_LOCK:
        bucket = _load_trust_store().get("_revoked")
        items = bucket.get(fp) if isinstance(bucket, dict) else None
        return [dict(x) for x in items if isinstance(x, dict)] if isinstance(items, list) else []


def is_revoked_client(client_id: str, code: str) -> bool:
    cid = str(client_id or "").lower()
    return any(str(x.get("id") or "") == cid for x in revoked_clients(code))


def revoke_trusted_client(client_id: str, code: str) -> bool:
    """移除信任并记入当前配对码的拒绝列表，避免被移除的管理端在下一次请求时又被自动加入信任。"""
    fp = _code_fp(code)
    cid = str(client_id or "").lower()
    with _TRUST_LOCK:
        store = _load_trust_store()
        items = store.get(fp) if isinstance(store.get(fp), list) else []
        target = next((x for x in items if isinstance(x, dict) and str(x.get("id") or "") == cid), None)
        if target is None:
            return False
        store[fp] = [x for x in items if not (isinstance(x, dict) and str(x.get("id") or "") == cid)]
        bucket = store.get("_revoked") if isinstance(store.get("_revoked"), dict) else {}
        blocked = bucket.get(fp) if isinstance(bucket.get(fp), list) else []
        blocked = [x for x in blocked if not (isinstance(x, dict) and str(x.get("id") or "") == cid)]
        blocked.append({
            "id": cid,
            "name": str(target.get("name") or ""),
            "peer": str(target.get("last_peer") or target.get("peer") or ""),
            "revoked_at": now_str(),
        })
        bucket[fp] = blocked[-32:]
        store["_revoked"] = bucket
        _save_trust_store(store)
        return True


def revoke_all_trusted_clients(code: str) -> int:
    """移除当前配对码下的全部信任并加入拒绝列表。"""
    items = trusted_clients(code)
    removed = 0
    for item in items:
        if revoke_trusted_client(str(item.get("id") or ""), code):
            removed += 1
    return removed


def restore_revoked_client(client_id: str, code: str) -> bool:
    """恢复被拒绝管理端的连接资格（下次签名请求通过后会重新加入信任列表）。"""
    fp = _code_fp(code)
    cid = str(client_id or "").lower()
    with _TRUST_LOCK:
        store = _load_trust_store()
        bucket = store.get("_revoked") if isinstance(store.get("_revoked"), dict) else {}
        blocked = bucket.get(fp) if isinstance(bucket.get(fp), list) else []
        remain = [x for x in blocked if not (isinstance(x, dict) and str(x.get("id") or "") == cid)]
        if len(remain) == len(blocked):
            return False
        bucket[fp] = remain
        store["_revoked"] = bucket
        _save_trust_store(store)
        return True


def _sign_v2(code: str, req_id: str, method: str, ts: int, nonce: str,
             client_id: str, params_json: str) -> str:
    message = "\n".join(["itexe-remote-v2", str(req_id), str(method), str(int(ts)),
                         str(nonce), str(client_id), str(params_json)])
    key = normalize_code(code).encode("ascii", "ignore")
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).hexdigest()

JSON_TEMPLATE = r"""
$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'
$WarningPreference = 'SilentlyContinue'
$__result = $null; $__err = ''
try { $__result = & {
__BODY__
} } catch { $__err = ($_ | Out-String).Trim() }
if ($__err) {
  $__payload = ConvertTo-Json -InputObject @{ __error = $__err } -Depth 4 -Compress
} else {
  if ($null -eq $__result) { $__result = @() }
  $__payload = ConvertTo-Json -InputObject $__result -Depth 9 -Compress
}
[IO.File]::WriteAllText('__OUT__', [string]$__payload, (New-Object System.Text.UTF8Encoding($false)))
"""

SCRIPT_TEMPLATE = r"""
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$WarningPreference = 'SilentlyContinue'
$__code = 0
$__out = ''
try {
    $__out = & {
__BODY__
    } 2>&1 | Out-String -Width 300
    if ($null -ne $LASTEXITCODE -and $LASTEXITCODE -ne 0) { $__code = [int]$LASTEXITCODE }
} catch {
    $__out = [string]$__out + "`n" + ($_ | Out-String)
    $__code = 1
}
[IO.File]::WriteAllText('__OUT__', [string]$__out, (New-Object System.Text.UTF8Encoding($false)))
[IO.File]::WriteAllText('__EXIT__', [string]$__code, (New-Object System.Text.UTF8Encoding($false)))
"""


# ---------------------------------------------------------------- 基础信息
def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001
        return False


def normalize_code(code: str) -> str:
    return "".join(ch for ch in (code or "") if ch.isalnum()).upper()


def generate_code() -> str:
    raw = uuid.uuid4().hex[:12].upper()
    return f"{raw[0:4]}-{raw[4:8]}-{raw[8:12]}"


def format_code(code: str) -> str:
    norm = normalize_code(code)
    if len(norm) == 12:
        return f"{norm[0:4]}-{norm[4:8]}-{norm[8:12]}"
    if len(norm) == 8:
        return f"{norm[0:4]}-{norm[4:8]}"
    return norm


def _load_saved_state() -> dict:
    """读取 agent.json 中保存的配对码信息（code / code_type / mac）；损坏时返回空字段。"""
    data = load_json(AGENT_STATE_PATH, {})
    out = {"code": "", "code_type": "", "mac": ""}
    if not isinstance(data, dict):
        return out
    norm = normalize_code(str(data.get("code") or ""))
    if len(norm) >= 6:
        out["code"] = format_code(norm)
    ctype = str(data.get("code_type") or "").strip().lower()
    if ctype in ("mac", "random"):
        out["code_type"] = ctype
    out["mac"] = normalize_mac(data.get("mac") or "")
    return out


def load_saved_code() -> str:
    """读取上次保存的配对码（没有或损坏时返回空字符串）。"""
    return _load_saved_state().get("code", "")


def save_saved_code(code: str, code_type: str = "", mac: str = "") -> None:
    ctype = code_type if code_type in ("mac", "random") else ""
    try:
        # 保留 agent.json 中其它字段（如 v3.0.51 的开机自启开关 autostart），避免保存配对码时被覆盖
        raw = load_json(AGENT_STATE_PATH, {})
        data = dict(raw) if isinstance(raw, dict) else {}
        data.update({
            "code": format_code(code),
            "code_type": ctype,
            "mac": normalize_mac(mac),
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
        save_json(AGENT_STATE_PATH, data)
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- 网卡 MAC（默认配对码）
_MAC_CACHE: dict[str, str] = {}


def normalize_mac(raw) -> str:
    """把 MAC 地址归一为 AA:BB:CC:DD:EE:FF（12 位十六进制，非法返回空字符串）。"""
    digits = re.sub(r"[^0-9A-Fa-f]", "", str(raw or "")).upper()
    if len(digits) == 12 and digits != "000000000000":
        return ":".join(digits[i:i + 2] for i in range(0, 12, 2))
    return ""


def code_from_mac(mac: str) -> str:
    """把 MAC 地址转成与管理端一致的配对码格式 XXXX-XXXX-XXXX（失败返回空字符串）。"""
    norm = normalize_mac(mac)
    if not norm:
        return ""
    digits = norm.replace(":", "")
    return f"{digits[0:4]}-{digits[4:8]}-{digits[8:12]}"


def _query_network_adapters() -> list[dict]:
    """通过 CIM 查询已启用 IP 的网卡（描述 / MAC / IP / 默认网关）。查询失败返回空列表。"""
    cmd = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
           "Get-CimInstance Win32_NetworkAdapterConfiguration -Filter 'IPEnabled=True' "
           "| Select-Object Description,MACAddress,IPAddress,DefaultIPGateway | ConvertTo-Json -Compress")
    try:
        r = subprocess.run([PS, "-NoProfile", "-NonInteractive", "-Command", cmd],
                           capture_output=True, timeout=8, creationflags=CREATE_NO_WINDOW)
        text = (r.stdout or b"").decode("utf-8", "replace").strip()
        if r.returncode != 0 or not text:
            return []
        data = json.loads(text)
    except Exception:  # noqa: BLE001
        return []
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return []
    out: list[dict] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        mac = normalize_mac(item.get("MACAddress"))
        if not mac:
            continue
        ips = item.get("IPAddress") or []
        if isinstance(ips, str):
            ips = [ips]
        gws = item.get("DefaultIPGateway") or []
        if isinstance(gws, str):
            gws = [gws]
        out.append({
            "description": str(item.get("Description") or ""),
            "mac": mac,
            "ips": [str(x).strip() for x in ips if str(x).strip()],
            "gateways": [str(x).strip() for x in gws if str(x).strip()],
        })
    return out


def get_mac_for_ip(ip: str = "") -> str:
    """返回与指定 IP 对应的网卡 MAC（找不到时优先取有默认网关的网卡，再退到第一块网卡）。"""
    adapters = _query_network_adapters()
    if not adapters:
        return ""
    if ip:
        for a in adapters:
            if ip in a["ips"]:
                return a["mac"]
    for a in adapters:
        if a["gateways"]:
            return a["mac"]
    return adapters[0]["mac"]


def detect_primary_mac(ips: list[str] | None = None) -> str:
    """按本机主 IP（默认出站网卡）定位对应网卡的 MAC 地址；同一 IP 的结果在进程内缓存。"""
    ips = list(ips or [])
    primary = ips[0] if ips else ""
    key = primary or "__default__"
    if key in _MAC_CACHE:
        return _MAC_CACHE[key]
    # get_mac_for_ip already falls back to the default gateway or first adapter.
    mac = get_mac_for_ip(primary if not primary.startswith("127.") else "")
    _MAC_CACHE[key] = mac
    return mac


def get_ips() -> list[str]:
    ips: list[str] = []

    def add(ip: str):
        if not ip or ip.startswith("127.") or ip.startswith("169.254.") or ip in ips:
            return
        if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", ip):
            ips.append(ip)

    # 默认出站网卡 IP 放最前面（UDP connect 不发包）
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("10.255.255.255", 1))
            add(s.getsockname()[0])
        finally:
            s.close()
    except Exception:  # noqa: BLE001
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            add(info[4][0])
    except Exception:  # noqa: BLE001
        pass
    try:
        for info in socket.getaddrinfo("", None, socket.AF_INET):
            add(info[4][0])
    except Exception:  # noqa: BLE001
        pass
    if not ips:
        ips = ["127.0.0.1"]
    return ips


def get_os_caption() -> str:
    """类似 PowerShell 的 (Get-CimInstance Win32_OperatingSystem).Caption（版本）。

    优先用 CIM 取本地化系统名（如 “Microsoft Windows 11 家庭版 中文版（10.0.26200）”），失败则读注册表。
    """
    try:
        cmd = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
               "$o=Get-CimInstance Win32_OperatingSystem -ErrorAction Stop; "
               "$o.Caption + '（' + [string]$o.Version + '）'")
        r = subprocess.run([PS, "-NoProfile", "-NonInteractive", "-Command", cmd],
                           capture_output=True, timeout=8, creationflags=CREATE_NO_WINDOW)
        text = (r.stdout or b"").decode("utf-8", "replace").strip()
        if r.returncode == 0 and text:
            return text
    except Exception:  # noqa: BLE001
        pass
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as k:
            def q(name: str) -> str:
                try:
                    return str(winreg.QueryValueEx(k, name)[0])
                except Exception:  # noqa: BLE001
                    return ""

            product = q("ProductName") or "Windows"
            build = q("CurrentBuildNumber") or q("CurrentBuild")
            ubr = q("UBR")
            display = q("DisplayVersion")
        if build.isdigit() and int(build) >= 22000 and product.startswith("Windows 10"):
            product = "Windows 11" + product[len("Windows 10"):]
        ver = f"10.0.{build}" if build else platform.version()
        if ubr:
            ver += f".{ubr}"
        suffix = f" {display}" if display else ""
        return f"Microsoft {product}（{ver}）".replace("Microsoft Microsoft ", "Microsoft ")
    except Exception:  # noqa: BLE001
        return f"Microsoft {platform.system()} {platform.release()}（{platform.version()}）"


# ---------------------------------------------------------------- 客户端核心（无界面依赖）
class AgentCore:
    def __init__(self, port: int = DEFAULT_PORT, code: str = "", *, log=None, on_state=None, mac: str | None = None,
                 on_pair_request=None):
        self.port = int(port or DEFAULT_PORT)
        self.actual_port = self.port
        self.ips = get_ips()
        # 主 IP 对应网卡的 MAC 地址（用于默认配对码）；mac 参数主要供测试指定
        self.mac = normalize_mac(mac) if mac is not None else detect_primary_mac(self.ips)
        mac_code = code_from_mac(self.mac)
        if code:
            self.code = format_code(code)
            self.code_type = "mac" if (mac_code and normalize_code(self.code) == normalize_code(mac_code)) else "random"
        else:
            # 未显式指定配对码时：
            #   - 首次运行（或之前用的就是 MAC 码）→ 默认使用本机主 IP 对应网卡的 MAC 地址作为配对码；
            #   - 用户点过「更换配对码」→ 沿用保存的随机配对码（重开不变，管理端可直接重连）；
            #   - 旧版本（v1.05 及更早）留下的随机配对码保持原码不变，避免升级后管理端连接全部失效。
            saved = _load_saved_state()
            saved_code, saved_type = saved.get("code", ""), saved.get("code_type", "")
            if saved_code and saved_type == "random":
                self.code, self.code_type = saved_code, "random"
            elif saved_code and saved_type == "mac":
                if mac_code:
                    self.code, self.code_type = mac_code, "mac"
                else:
                    self.code, self.code_type = saved_code, "mac"
            elif saved_code and mac_code and normalize_code(saved_code) == normalize_code(mac_code):
                self.code, self.code_type = saved_code, "mac"
            elif saved_code:
                self.code, self.code_type = saved_code, "random"
            elif mac_code:
                self.code, self.code_type = mac_code, "mac"
            else:
                self.code, self.code_type = generate_code(), "random"
            save_saved_code(self.code, self.code_type, self.mac)
        self.expected = normalize_code(self.code)
        self.elevated = is_admin()
        self.hostname = socket.gethostname()
        self.user = os.environ.get("USERNAME") or ""
        self._os_caption: str | None = None
        self._log_cb = log or (lambda _m: None)
        self._state_cb = on_state or (lambda _k, _d=None: None)
        self._pair_lock = threading.Lock()
        self._pending_pairs: dict[str, dict] = {}
        self._nonces: dict[str, float] = {}
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._fw_added = False
        self._fw_name = ""
        self.fail_count = 0
        self._auth_fail_times: dict[str, list[float]] = {}
        self._auth_blocked_until: dict[str, float] = {}
        self.started_at = time.time()
        # 管理端连接状态：协议是「短连接 + 每次请求鉴权」，用最近一次合法请求的时间判断是否仍在线
        self.PEER_IDLE = 40.0
        self.last_peer = ""
        self.last_activity = 0.0
        self._peer_connected = False
        self._busy = False
        self._busy_count = 0
        self._state_lock = threading.Lock()   # 保护 fail_count / last_activity / _busy 等共享字段
        self._exec_lock = threading.Lock()    # run_json / run_script 串行执行（ping / info 不受阻塞）
    def os_caption(self) -> str:
        if self._os_caption is None:
            self._os_caption = get_os_caption()
        return self._os_caption

    def regenerate_code(self) -> str:
        """更换为随机生成的新配对码并保存（重新打开客户端后仍沿用新码）。"""
        self.code = generate_code()
        self.code_type = "random"
        self.expected = normalize_code(self.code)
        save_saved_code(self.code, self.code_type, self.mac)
        self._log("已更换配对码（随机生成，已保存，重开客户端后保持不变）")
        return self.code

    def use_mac_code(self) -> str:
        """改用本机主 IP 对应网卡的 MAC 地址作为配对码并保存；取不到 MAC 时返回空字符串。"""
        mac_code = code_from_mac(self.mac)
        if not mac_code:
            return ""
        self.code = mac_code
        self.code_type = "mac"
        self.expected = normalize_code(self.code)
        save_saved_code(self.code, self.code_type, self.mac)
        self._log("已改用网卡 MAC 地址作为配对码（已保存，重开客户端后保持不变）")
        return self.code

    def code_hint(self) -> str:
        """配对码来源提示（与管理端提示文案一致）。"""
        return "此配对码是对应的MAC地址" if self.code_type == "mac" else "此配对码是随机生成"

    def code_note(self) -> str:
        """客户端窗口里显示在配对码下方的简短说明。"""
        if self.code_type == "mac":
            return f"此配对码是对应的MAC地址（{self.mac or '本机网卡'}，重开后保持不变）"
        return "此配对码是随机生成（重开后保持不变）"

    def peer_alive(self, idle: float | None = None) -> bool:
        """管理端是否仍处于连接状态（最近有合法请求且当前没有长操作在执行）。"""
        idle = self.PEER_IDLE if idle is None else float(idle)
        with self._state_lock:
            return (bool(self._peer_connected) and self._busy_count == 0
                    and (time.time() - self.last_activity) <= idle)

    # ---- 回调
    def _log(self, msg: str):
        try:
            self._log_cb(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")
        except Exception:  # noqa: BLE001
            pass

    def _state(self, kind: str, detail=None):
        try:
            self._state_cb(kind, detail)
        except Exception:  # noqa: BLE001
            pass

    def _audit(self, event: str, **fields) -> None:
        """写入本机协助端审计日志（JSONL，按大小滚动）；字符串字段统一脱敏。"""
        try:
            from ..secret import redact_record
            record = {"time": now_str(), "event": event}
            for key, value in fields.items():
                if value is None:
                    continue
                record[key] = str(value).replace("\r", " ").replace("\n", " ")[:400] if isinstance(value, str) else value
            record = redact_record(record)
            append_rotating_log(AGENT_AUDIT_PATH,
                                json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
        except Exception:  # noqa: BLE001
            pass

    # ---- 安全协议 v2：HMAC 签名校验 / 防重放 / 首次连接自动配对
    def _verify_signed_request(self, req: dict) -> tuple[bool, str, dict, str, str, str]:
        """校验请求签名与时间戳/nonce。返回 (ok, error, params, method, client_id, req_id)。"""
        req_id = str(req.get("id") or "")
        method = str(req.get("method") or "")
        try:
            version = int(req.get("v") or 0)
        except (TypeError, ValueError):
            version = 0
        if version != PROTOCOL_VERSION:
            return False, "对方管理端版本过旧或不支持安全签名协议，请使用新版管理端", {}, method, "", req_id
        try:
            ts = int(req.get("ts"))
        except (TypeError, ValueError):
            return False, "请求时间戳无效", {}, method, "", req_id
        nonce = str(req.get("nonce") or "").lower()
        client_id = str(req.get("client_id") or "").lower()
        params_json = req.get("params_json")
        sig = str(req.get("sig") or "").lower()
        if not re.fullmatch(r"[0-9a-f]{32}", client_id) or not re.fullmatch(r"[0-9a-f]{32}", nonce):
            return False, "请求标识格式错误", {}, method, client_id, req_id
        if not isinstance(params_json, str):
            return False, "请求参数格式错误", {}, method, client_id, req_id
        if abs(time.time() - ts) > TS_TOLERANCE:
            return False, "请求时间戳已过期（请校准双方电脑时间）", {}, method, client_id, req_id
        expected = _sign_v2(self.code, req_id, method, ts, nonce, client_id, params_json)
        if not hmac.compare_digest(expected, sig):
            return False, "配对码错误或请求签名无效", {}, method, client_id, req_id
        now = time.time()
        with self._pair_lock:
            # 清理过期 nonce，限制缓存大小
            if len(self._nonces) > 4096:
                self._nonces = {k: v for k, v in self._nonces.items() if v > now}
            if self._nonces.get(nonce, 0) > now:
                return False, "请求已过期或重复（防重放校验未通过）", {}, method, client_id, req_id
            self._nonces[nonce] = now + NONCE_TTL
        try:
            params = json.loads(params_json or "{}")
        except Exception:  # noqa: BLE001
            return False, "请求参数格式错误", {}, method, client_id, req_id
        if not isinstance(params, dict):
            params = {}
        return True, "", params, method, client_id, req_id

    # ---- 安全协议 v3 / v4：加密信封（v4 AES-256-GCM；v3 HKDF-SHA256 + HMAC-SHA256-CTR + Encrypt-then-MAC）
    def _verify_v3_request(self, req: dict) -> tuple[bool, str, dict, str, str, str]:
        """校验并解密 v3 / v4 加密请求，同时做时间戳与 nonce 防重放校验。"""
        req_id = str(req.get("id") or "")
        try:
            body = remote_crypto.open_request(self.code, req)
        except ValueError as exc:
            return False, str(exc) or "请求签名无效", {}, "", "", req_id
        method = str(body.get("method") or "")
        client_id = str(body.get("client_id") or "")
        nonce = str(body.get("nonce") or "")
        params = body.get("params") if isinstance(body.get("params"), dict) else {}
        ts = int(body.get("ts") or 0)
        if abs(time.time() - ts) > TS_TOLERANCE:
            return False, "请求时间戳已过期（请校准双方电脑时间）", {}, method, client_id, req_id
        now = time.time()
        with self._pair_lock:
            if len(self._nonces) > 4096:
                self._nonces = {k: v for k, v in self._nonces.items() if v > now}
            if self._nonces.get(nonce, 0) > now:
                return False, "请求已过期或重复（防重放校验未通过）", {}, method, client_id, req_id
            self._nonces[nonce] = now + NONCE_TTL
        return True, "", params, method, client_id, req_id

    def _pair_entry_locked(self, client_id: str) -> dict | None:
        entry = self._pending_pairs.get(client_id)
        if not entry:
            return None
        if entry.get("status") == "pending" and time.time() - float(entry.get("ts") or 0) > PAIR_TIMEOUT:
            entry["status"] = "expired"
        return entry

    def resolve_pair(self, client_id: str, allow: bool, name: str = "", peer: str = "") -> None:
        """由界面线程调用：允许/拒绝某个管理端的连接请求。"""
        cid = str(client_id or "").lower()
        with self._pair_lock:
            entry = self._pending_pairs.get(cid) or {}
            entry["status"] = "allowed" if allow else "denied"
            entry["resolved_at"] = time.time()
            if name:
                entry["name"] = name
            if peer:
                entry["peer"] = peer
            self._pending_pairs[cid] = entry
            display_name = str(entry.get("name") or "")
            entry_peer = str(entry.get("peer") or "")
        if allow:
            _save_trusted(self.code, cid, display_name, entry_peer)
            self._audit("pair_allow", client_id=cid, name=display_name, peer=entry_peer)
            self._log(f"已允许管理端连接：{display_name or cid[:8]}（来自 {entry_peer or '?'}）")
        else:
            self._audit("pair_deny", client_id=cid, name=display_name, peer=entry_peer)
            self._log(f"已拒绝管理端连接请求：{display_name or cid[:8]}（来自 {entry_peer or '?'}）")

    def _pair_status(self, client_id: str, name: str, peer: str) -> str:
        """默认直接连接：签名校验通过的首次请求自动加入当前配对码的已信任列表，无需本机弹窗确认。"""
        if is_revoked_client(client_id, self.code):
            return "denied"
        if is_trusted_client(client_id, self.code):
            _touch_trusted(self.code, client_id, peer)
            return "allowed"
        try:
            _save_trusted(self.code, client_id, name, peer)
        except Exception:  # noqa: BLE001
            pass
        if not is_trusted_client(client_id, self.code):
            return "pending"
        self._audit("pair_allow", client_id=client_id, name=name or "", peer=peer, auto=True)
        self._log(f"已自动允许管理端连接：{name or client_id[:8]}（来自 {peer or '?'}）")
        return "allowed"

    def auth_block_remaining(self, peer: str) -> float:
        with self._state_lock:
            until = float(self._auth_blocked_until.get(peer) or 0.0)
        return max(0.0, until - time.time())

    def clear_auth_limits(self, peer: str | None = None) -> int:
        """解除某个来源或全部来源的临时认证限制。"""
        with self._state_lock:
            if peer is None:
                count = len(self._auth_blocked_until)
                self._auth_blocked_until.clear()
                self._auth_fail_times.clear()
                self.fail_count = 0
                return count
            had = 1 if self._auth_blocked_until.pop(peer, None) is not None else 0
            self._auth_fail_times.pop(peer, None)
            return had

    def _note_auth_failure(self, peer: str) -> tuple[int, float, bool]:
        now = time.time()
        with self._state_lock:
            times = [t for t in self._auth_fail_times.get(peer, []) if now - t < AUTH_FAIL_WINDOW]
            times.append(now)
            self.fail_count += 1
            if len(times) >= AUTH_FAIL_LIMIT:
                until = now + AUTH_BLOCK_SECONDS
                self._auth_blocked_until[peer] = until
                self._auth_fail_times[peer] = []
                return len(times), until, True
            self._auth_fail_times[peer] = times
            return len(times), 0.0, False

    def _note_auth_success(self, peer: str) -> None:
        with self._state_lock:
            self._auth_fail_times.pop(peer, None)
            self._auth_blocked_until.pop(peer, None)

    def banner_text(self) -> str:
        lines = [
            "============================================================",
            f"  {APP_TITLE} 已启动",
            f"  计算机名 : {self.hostname}",
            "  运行权限 : " + ("管理员（修复可直接执行）" if self.elevated else "标准用户（部分修复可能失败，建议以管理员运行）"),
            "------------------------------------------------------------",
            "  请把下面两行发给帮你排障的人：",
        ]
        for ip in self.ips:
            lines.append(f"    连接地址：{ip}:{self.actual_port}")
        lines.append(f"    配 对 码：{self.code}")
        if self.code_type == "mac":
            lines.append("    说    明：此配对码是对应的MAC地址" + (f"（{self.mac}）" if self.mac else ""))
        else:
            lines.append("    说    明：此配对码是随机生成")
        lines.append("------------------------------------------------------------")
        lines.append("  安全保护：v4 传输加密（AES-256-GCM，首选）、v3 传输加密（HKDF + HMAC-SHA256-CTR + 认证标签），")
        lines.append("        兼容 v2 请求 HMAC-SHA256 签名 + 时间戳/nonce 防重放；")
        lines.append("        首次连接默认直接连接，校验配对码签名通过后自动放行。")
        lines.append("  提示：对方连接后只能先做只读检查；任何修改都需要对方在")
        lines.append("        界面上点击「批准并执行」后才会在本机执行。")
        lines.append("        配对码固定保存在本机：关闭后重新打开客户端，配对码不变，")
        lines.append("        管理端可以直接点「重连」恢复连接。")
        lines.append("        点窗口关闭按钮会收纳到通知区域继续等待（不是退出）；")
        lines.append("        用完后点击「退出」或右键托盘图标退出即可结束。")
        lines.append("============================================================")
        return "\n".join(lines)

    # ---- 启动 / 停止
    def start(self) -> None:
        if not self.expected or len(self.expected) < 6:
            raise ValueError("配对码太短（至少 6 位字母/数字）")
        listener = None
        port = self.port
        for i in range(20):
            candidate = self.port + i
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.bind(("0.0.0.0", candidate))
                s.listen(8)
                s.settimeout(0.35)
                listener = s
                port = candidate
                break
            except OSError:
                try:
                    s.close()
                except Exception:  # noqa: BLE001
                    pass
                continue
        if listener is None:
            raise RuntimeError(f"无法监听端口 {self.port}（可能被防火墙或安全软件拦截）")
        self._sock = listener
        self.actual_port = port
        self._setup_firewall()
        self._stop.clear()
        self._thread = threading.Thread(target=self._accept_loop, name="agent-accept", daemon=True)
        self._thread.start()
        self._log(
            "客户端已启动：监听 0.0.0.0:%d，权限：%s，配对码：%s"
            % (self.actual_port, "管理员" if self.elevated else "标准用户", self.code)
        )
        self._log("等待 Windows AI助手-管理端连接…（保持本窗口开启）")
        self._state("idle", None)

    def stop(self) -> None:
        self._stop.set()
        with self._state_lock:
            self._peer_connected = False
            self._busy = False
            self._busy_count = 0
        try:
            if self._sock is not None:
                self._sock.close()
        except Exception:  # noqa: BLE001
            pass
        self._sock = None
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            try:
                t.join(timeout=3.0)
            except Exception:  # noqa: BLE001
                pass
        self._thread = None
        self._remove_firewall()

    # ---- 防火墙（仅管理员）
    def _setup_firewall(self):
        if not self.elevated:
            return
        name = f"PC-Troubleshoot-Agent-{self.actual_port}"
        self._fw_name = name
        try:
            chk = subprocess.run(
                ["netsh", "advfirewall", "firewall", "show", "rule", f"name={name}"],
                capture_output=True, timeout=15, creationflags=CREATE_NO_WINDOW,
            )
            if chk.returncode == 0:
                return
            res = subprocess.run(
                ["netsh", "advfirewall", "firewall", "add", "rule", f"name={name}",
                 "dir=in", "action=allow", "protocol=TCP", f"localport={self.actual_port}", "profile=any"],
                capture_output=True, timeout=15, creationflags=CREATE_NO_WINDOW,
            )
            if res.returncode == 0:
                self._fw_added = True
                self._log(f"已添加临时防火墙入站规则：{name}")
            else:
                self._log("添加防火墙规则失败（如对方无法连接，请手动放行 TCP %d 端口）" % self.actual_port)
        except Exception as exc:  # noqa: BLE001
            self._log(f"设置防火墙规则异常：{exc}")

    def _remove_firewall(self):
        if not self._fw_added or not self._fw_name:
            return
        try:
            subprocess.run(
                ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={self._fw_name}"],
                capture_output=True, timeout=15, creationflags=CREATE_NO_WINDOW,
            )
        except Exception:  # noqa: BLE001
            pass
        self._fw_added = False

    # ---- 连接处理：每个连接独立线程；重操作（run_json / run_script）串行，ping / info 即时响应
    def _accept_loop(self):
        sock = self._sock
        if sock is None:
            return
        while not self._stop.is_set():
            try:
                conn, addr = sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            # 把连接交给独立线程：长时间执行只读探测 / 修改脚本期间，管理端的心跳 ping
            # 仍能立刻得到响应，不会被误判为离线；管理端也能随时通过 info 确认在线。
            threading.Thread(target=self._serve_client, args=(conn, addr),
                             name="agent-client", daemon=True).start()
        with self._state_lock:
            self._peer_connected = False
            self._busy = False
            self._busy_count = 0
        self._state("stopped")

    def _serve_client(self, conn: socket.socket, addr):
        try:
            self._handle_client(conn, addr)
        except Exception:  # noqa: BLE001
            pass
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    def _send(self, stream: socket.socket, obj: dict, *, v3: bool = False, req_id: str = "",
              version: int = 0):
        payload = obj
        wire = int(version or 0) or (PROTOCOL_VERSION_V3 if v3 else 0)
        rid = req_id or str(obj.get("id") or "")
        if wire == PROTOCOL_VERSION_V4:
            try:
                payload = remote_crypto.seal_response_v4(self.code, rid, obj)
            except Exception:  # noqa: BLE001
                payload = obj
        elif wire == PROTOCOL_VERSION_V3:
            try:
                payload = remote_crypto.seal_response(self.code, rid, obj)
            except Exception:  # noqa: BLE001
                payload = obj
        data = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        stream.sendall(data)

    def _read_line(self, conn: socket.socket) -> bytes:
        buf = bytearray()
        while True:
            chunk = conn.recv(65536)
            if not chunk:
                break
            buf.extend(chunk)
            idx = buf.find(b"\n")
            if idx >= 0:
                return bytes(buf[:idx])
            if len(buf) > 64 * 1024 * 1024:
                break
        return bytes(buf)

    def _handle_client(self, conn: socket.socket, addr):
        peer = addr[0] if addr else "?"
        conn.settimeout(15)
        try:
            blocked = self.auth_block_remaining(peer)
            if blocked > 0:
                try:
                    self._send(conn, {"ok": False, "error": f"认证失败次数过多，请 {int(blocked) + 1} 秒后重试"})
                except Exception:  # noqa: BLE001
                    pass
                return
            raw = self._read_line(conn)
            if not raw.strip():
                return
            try:
                req = json.loads(raw.decode("utf-8", "replace"))
            except Exception:  # noqa: BLE001
                self._send(conn, {"ok": False, "error": "请求格式错误"})
                return
            if not isinstance(req, dict):
                self._send(conn, {"ok": False, "error": "请求格式错误"})
                return
            req_id = str(req.get("id") or "")
            try:
                wire_version = int(req.get("v") or 0)
            except (TypeError, ValueError):
                wire_version = 0
            use_v3 = wire_version in ENCRYPTED_PROTOCOLS
            if use_v3:
                ok, err, params, method, client_id, req_id = self._verify_v3_request(req)
            else:
                ok, err, params, method, client_id, req_id = self._verify_signed_request(req)
            if not ok:
                count, until, locked = self._note_auth_failure(peer)
                if locked:
                    message = f"认证失败次数过多（{count}/{AUTH_FAIL_LIMIT}），已临时限制该来源 {int(AUTH_BLOCK_SECONDS)} 秒"
                    self._send(conn, {"id": req_id, "ok": False, "error": message})
                    self._log(f"拒绝连接：{peer} {message}")
                    self._audit("auth_lock", client_id=client_id, peer=peer, count=count,
                                seconds=int(AUTH_BLOCK_SECONDS))
                    self._state("auth_locked", peer)
                else:
                    self._send(conn, {"id": req_id, "ok": False,
                                      "error": f"{err}（失败 {count}/{AUTH_FAIL_LIMIT}）"})
                    self._log(f"拒绝连接：{err}（{peer} {count}/{AUTH_FAIL_LIMIT}）")
                    self._audit("auth_fail", client_id=client_id, error=err, peer=peer, count=count)
                return

            self._note_auth_success(peer)
            # hello：首次连接自动配对（默认直接连接，不再弹窗确认）
            if method == "hello":
                client_name = str(params.get("client_name") or "")[:80]
                status = self._pair_status(client_id, client_name, peer)
                with self._state_lock:
                    self.fail_count = 0
                data = {
                    "hostname": self.hostname, "user": self.user, "elevated": self.elevated,
                    "time": datetime.now().strftime("%H:%M:%S"), "port": self.actual_port,
                    "code_type": self.code_type, "mac": self.mac,
                    "paired": status == "allowed", "pair_status": status,
                    "protocols": [remote_crypto.V4, remote_crypto.V3, remote_crypto.V2],
                    "transport": ("v%d" % wire_version) if use_v3 else "v2",
                }
                self._send(conn, {"id": req_id, "ok": True, "data": data}, v3=use_v3, req_id=req_id,
                           version=wire_version)
                return

            # 其他方法首次到达时同样自动配对，保证管理端可直接连接
            pair_status = "allowed" if is_trusted_client(client_id, self.code) else self._pair_status(client_id, "", peer)

            # 仅允许已配对管理端调用业务方法（信任写入失败等异常情况的兜底）
            if not is_trusted_client(client_id, self.code):
                denied = pair_status == "denied" or is_revoked_client(client_id, self.code)
                if method != "ping":
                    self._audit("pair_required", client_id=client_id, peer=peer, method=method,
                                denied=True if denied else None)
                self._send(conn, {"id": req_id, "ok": False, "pair_required": True,
                                  "pair_denied": bool(denied),
                                  "error": ("本机已移除对该管理端的信任，请在客户端「信任管理」中恢复，或更换配对码后重连"
                                            if denied else "配对尚未完成，请重试")},
                           v3=use_v3, req_id=req_id, version=wire_version)
                return

            with self._state_lock:
                self.fail_count = 0
            t0 = time.time()
            # 记录管理端活动：合法请求即视为「已连接」；首次或空闲超时后重新连上时记一条日志
            now = time.time()
            with self._state_lock:
                was_connected = self._peer_connected and (now - self.last_activity) <= self.PEER_IDLE
                self.last_peer = peer
                self.last_activity = now
                self._peer_connected = True
            _touch_trusted(self.code, client_id, peer)
            if not was_connected:
                self._log(f"管理端已连接（来自 {peer}）")
                self._audit("connected", client_id=client_id, peer=peer,
                            transport=(("v%d" % wire_version) if use_v3 else "v2"))
            busy = method in ("run_json", "run_script")
            if busy:
                # 重操作串行执行（与原先顺序处理语义一致），期间不影响 ping / info 即时响应
                self._exec_lock.acquire()
                with self._state_lock:
                    self._busy_count += 1
                    self._busy = True
                self._state("busy", peer)
            try:
                if method == "ping":
                    resp = {"ok": True, "data": {
                        "hostname": self.hostname, "user": self.user, "elevated": self.elevated,
                        "time": datetime.now().strftime("%H:%M:%S"), "port": self.actual_port,
                        "code_type": self.code_type, "mac": self.mac,
                        "protocols": [remote_crypto.V4, remote_crypto.V3, remote_crypto.V2],
                        "transport": ("v%d" % wire_version) if use_v3 else "v2",
                    }}
                elif method == "info":
                    resp = {"ok": True, "data": {
                        "hostname": self.hostname, "user": self.user, "os": self.os_caption(),
                        "elevated": self.elevated, "ips": list(self.ips), "port": self.actual_port,
                        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "code_type": self.code_type, "mac": self.mac,
                        "protocols": [remote_crypto.V4, remote_crypto.V3, remote_crypto.V2],
                        "transport": ("v%d" % wire_version) if use_v3 else "v2",
                    }}
                elif method == "run_json":
                    resp = self._do_run_json(params, t0)
                elif method == "run_script":
                    resp = self._do_run_script(params, t0)
                else:
                    resp = {"ok": False, "error": f"未知方法：{method}"}
            except Exception as exc:  # noqa: BLE001
                resp = {"ok": False, "error": f"处理异常：{exc}"}
            finally:
                with self._state_lock:
                    self.last_activity = time.time()
                    if busy:
                        self._busy_count = max(0, self._busy_count - 1)
                        self._busy = self._busy_count > 0
                    still_busy = self._busy
                    last_peer = self.last_peer
                if busy:
                    self._exec_lock.release()
                # 请求处理完成：回到「已连接」状态（不要退回「等待连接」，管理端仍在线）。
                # 若还有重操作在排队执行，则保持「正在处理请求…」直到全部结束。
                if not still_busy and self._peer_connected:
                    self._state("connected", last_peer or peer)
            if method in ("run_json", "run_script"):
                data_obj = resp.get("data") if isinstance(resp.get("data"), dict) else {}
                script_text = str(params.get("script") or "")
                self._audit(
                    "remote_operation", client_id=client_id, peer=peer, method=method,
                    ok=bool(resp.get("ok")),
                    duration_ms=int((time.time() - t0) * 1000),
                    script_sha256=hashlib.sha256(script_text.encode("utf-8", "replace")).hexdigest()[:12],
                    exit_code=data_obj.get("exit_code"),
                    timed_out=bool(data_obj.get("timed_out")),
                    error=str(resp.get("error") or "")[:200] if not resp.get("ok") else "",
                )
            resp = dict(resp)
            resp["id"] = req_id
            conn.settimeout(60)
            self._send(conn, resp, v3=use_v3, req_id=req_id, version=wire_version)
        except socket.timeout:
            pass
        except OSError:
            pass

    # ---- 子进程执行
    def _kill_tree(self, pid: int):
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, timeout=15, creationflags=CREATE_NO_WINDOW)
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _decode(b: bytes | None) -> str:
        if not b:
            return ""
        try:
            return b.decode("utf-8")
        except Exception:  # noqa: BLE001
            try:
                return b.decode("mbcs", "replace")
            except Exception:  # noqa: BLE001
                return b.decode("utf-8", "replace")

    def _run_child(self, wrapper_text: str, timeout_sec: int) -> dict:
        work = tempfile.mkdtemp(prefix="pc_ra_")
        ps1 = os.path.join(work, "job.ps1")
        with open(ps1, "w", encoding="utf-8-sig", newline="\r\n") as f:
            f.write(wrapper_text)
        proc = subprocess.Popen(
            [PS, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", ps1],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
        )
        timed_out = False
        try:
            out_b, err_b = proc.communicate(timeout=max(1, int(timeout_sec)))
            code = proc.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            self._kill_tree(proc.pid)
            try:
                out_b, err_b = proc.communicate(timeout=5)
            except Exception:  # noqa: BLE001
                out_b, err_b = b"", b""
            code = -1
        return {
            "dir": work, "exit_code": -1 if timed_out else int(code if code is not None else -1),
            "stdout": self._decode(out_b), "stderr": self._decode(err_b), "timed_out": timed_out,
        }

    @staticmethod
    def _read_text(path: str) -> str:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                return f.read()
        except Exception:  # noqa: BLE001
            return ""

    @staticmethod
    def _cleanup(work: str, *files: str):
        for f in files:
            try:
                if f and os.path.exists(f):
                    os.remove(f)
            except Exception:  # noqa: BLE001
                pass
        try:
            shutil.rmtree(work, ignore_errors=True)
        except Exception:  # noqa: BLE001
            pass

    def _do_run_json(self, params: dict, t0: float) -> dict:
        body = str(params.get("script") or "")
        to = 60
        try:
            to = int(params.get("timeout") or 60)
        except (TypeError, ValueError):
            pass
        to = max(5, to)
        out_file = os.path.join(tempfile.gettempdir(), "pc_ra_json_" + uuid.uuid4().hex + ".json")
        wrapper = JSON_TEMPLATE.replace("__BODY__", body).replace("__OUT__", out_file.replace("'", "''"))
        job = self._run_child(wrapper, to)
        json_text = self._read_text(out_file) if os.path.exists(out_file) else ""
        self._cleanup(job["dir"], out_file)
        ms = int((time.time() - t0) * 1000)
        if job["timed_out"]:
            self._log(f"只读探测超时（{to}s）")
            return {"ok": False, "error": f"执行超时（>{to} 秒）", "timed_out": True}
        if json_text:
            self._log(f"只读探测完成（{ms} ms）")
            return {"ok": True, "json": json_text, "ms": ms}
        msg = job["stderr"] or job["stdout"] or f"远程探测脚本未返回结果（退出码 {job['exit_code']}）"
        msg = msg.strip()
        self._log(f"只读探测失败：{msg[:200]}")
        return {"ok": False, "error": msg}

    def _do_run_script(self, params: dict, t0: float) -> dict:
        body = str(params.get("script") or "")
        to = 60
        try:
            to = int(params.get("timeout") or 60)
        except (TypeError, ValueError):
            pass
        to = max(5, to)
        rand = uuid.uuid4().hex
        out_file = os.path.join(tempfile.gettempdir(), "pc_ra_out_" + rand + ".txt")
        exit_file = os.path.join(tempfile.gettempdir(), "pc_ra_exit_" + rand + ".txt")
        wrapper = (SCRIPT_TEMPLATE.replace("__BODY__", body)
                   .replace("__OUT__", out_file.replace("'", "''"))
                   .replace("__EXIT__", exit_file.replace("'", "''")))
        job = self._run_child(wrapper, to)
        out_text = self._read_text(out_file) if os.path.exists(out_file) else ""
        exit_code = job["exit_code"]
        if not out_text:
            out_text = job["stdout"]
        ef = self._read_text(exit_file).strip()
        if ef:
            try:
                exit_code = int(ef)
            except (TypeError, ValueError):
                pass
        self._cleanup(job["dir"], out_file, exit_file)
        err_text = job["stderr"]
        if job["timed_out"]:
            err_text = f"执行超时（>{to} 秒）"
            exit_code = -1
        ms = int((time.time() - t0) * 1000)
        self._log(f"执行修改脚本结束：退出码 {exit_code}（{ms} ms）")
        return {"ok": True, "data": {
            "exit_code": exit_code, "stdout": out_text, "stderr": err_text,
            "timed_out": bool(job["timed_out"]), "elevated": self.elevated, "ms": ms,
        }}


# ---------------------------------------------------------------- UAC 提权
def relaunch_as_admin(port: int, code: str = "") -> bool:
    """通过 UAC 以管理员身份重新启动本程序；成功启动返回 True。"""
    args = ["--elevated", "--port", str(int(port))]
    if code:
        args += ["--code", code]
    try:
        if getattr(sys, "frozen", False):
            exe = sys.executable
            params = subprocess.list2cmdline(args)
            workdir = str(Path(sys.executable).resolve().parent)
        else:
            exe = sys.executable
            script = str(Path(sys.argv[0]).resolve())
            params = subprocess.list2cmdline([script] + args)
            workdir = str(Path(script).parent)
        shell32 = ctypes.windll.shell32
        shell32.ShellExecuteW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                                          ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_int]
        shell32.ShellExecuteW.restype = ctypes.c_void_p
        rc = shell32.ShellExecuteW(None, "runas", exe, params, workdir, 1)
        return int(rc or 0) > 32
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- 窗口界面
class AgentApp:
    def __init__(self, root: tk.Tk, port: int, code: str, *, auto_elevated_ok: bool = True,
                 mac: str | None = None, autostart_launch: bool = False):
        self.root = root
        try:
            root.withdraw()  # 先隐藏，界面全部搭好并定位后再显示，避免启动时先闪出小窗口
        except Exception:  # noqa: BLE001
            pass
        self.port = int(port)
        self.raw_code = code or ""
        self._mac_override = mac  # 主要供测试指定网卡 MAC（None = 自动检测）
        self._autostart_launch = bool(autostart_launch)  # v3.0.51：登录自启时在托盘后台启动
        self._autostart_hidden = False
        self.q: queue.Queue = queue.Queue()
        self.core: AgentCore | None = None
        self._closing = False
        self._copied_auto = False
        self._peer_connected = False
        self._addr_labels: list[str] = []
        self._startup_lock = threading.Lock()
        self._pending_core: AgentCore | None = None
        self._startup_events: list[tuple] = []

        root.title(APP_TITLE)
        root.configure(bg=C["bg"])
        apply_window_icon(root)
        # 点击窗口关闭按钮：不退出程序，收纳到系统托盘继续等待/保持连接（右键托盘图标可退出）
        root.protocol("WM_DELETE_WINDOW", self.on_minimize_to_tray)
        root.bind("<Destroy>", self._on_root_destroy, add="+")
        self.tray: TrayIcon | None = None
        self._tray_hint_shown = False

        # Keep the first window hidden until connection details and controls are ready.
        self._layout_scale = layout_scale(root)
        w = min(round(760 * self._layout_scale), root.winfo_screenwidth() - 80)
        # v3.0.39：运行日志区域固定展示约 6 行并支持上下滚动，窗口按内容自适应（不再随日志追加增高）
        h = min(round(780 * self._layout_scale), root.winfo_screenheight() - 110)
        center_window(root, w, h)
        root.minsize(min(round(620 * self._layout_scale), w), min(round(560 * self._layout_scale), h))
        self.log_card = None
        self.log_head = None
        self.log_toggle = None
        self._poll_queue()
        self._monitor_peer()
        bind_repaint_on_restore(root)
        if os.environ.get("ITEXE_GUI_TOPMOST") == "1":
            try:
                root.attributes("-topmost", True)
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=self._initialize_core, name="agent-startup", daemon=False).start()

    def _initialize_core(self):
        core = None
        try:
            with self._startup_lock:
                if self._closing:
                    return
            core = self._create_core()
            with self._startup_lock:
                if not self._closing:
                    self._pending_core = core
                    self.q.put(("ready", core))
                    return
            core.stop()
        except Exception as exc:  # noqa: BLE001
            if core is not None:
                core.stop()
            self.q.put(("startup_error", str(exc)))

    def _finish_startup(self, core):
        with self._startup_lock:
            self._pending_core = None
            self.core = core
        self.port = core.actual_port
        self._build_ui()
        for item in self._startup_events:
            if item[0] == "log":
                self._append_log(item[1])
            elif item[0] == "state":
                self._set_state(item[1], item[2])
        self._startup_events.clear()
        self._init_tray()
        # v3.0.51：开机自启（--autostart）时默认收纳在系统托盘后台等待连接，不弹窗打断登录；托盘不可用时仍正常显示窗口
        if self._autostart_launch and self.tray is not None:
            self._autostart_hidden = True
            try:
                self._append_log(f"[{datetime.now().strftime('%H:%M:%S')}] 已开机自启：客户端在系统托盘后台运行，"
                                 "点击托盘图标可打开窗口")
            except Exception:  # noqa: BLE001
                pass
            try:
                self.tray.notify(APP_TITLE, "已开机自启，正在后台等待连接；点击托盘图标打开窗口。")
            except Exception:  # noqa: BLE001
                pass
        else:
            show_window(self.root)
            # 窗口显示并完成映射后再按真实内容高度收紧：隐藏/刚显示时 winfo_reqheight 尚未计入完整内容，会误缩到最小高度
            try:
                self.root.after(80, self._fit_after_startup)
            except Exception:  # noqa: BLE001
                pass
            self.root.after(250, self._auto_copy)

    def _fit_after_startup(self):
        if getattr(self, "_closing", False):
            return
        self._fit_window_height(allow_shrink=True)

    def _fit_window_height(self, allow_shrink: bool = False):
        """按内容需要调整窗口高度（启动映射后、日志收起/展开时；日志追加不再触发自动增高）。"""
        try:
            self.root.update_idletasks()
            need = int(self.root.winfo_reqheight()) + 6
            cur_w = max(620, int(self.root.winfo_width()))
            cur_h = int(self.root.winfo_height())
            limit = max(420, int(self.root.winfo_screenheight()) - 90)
            target = min(need, limit)
            if allow_shrink:
                if abs(target - cur_h) > 2:
                    center_window(self.root, cur_w, target)
            elif target > cur_h + 2:
                center_window(self.root, cur_w, target)
        except Exception:  # noqa: BLE001
            pass

    # ---- 核心启停
    def _create_core(self):
        core = AgentCore(
            self.port, self.raw_code,
            log=lambda m: self.q.put(("log", m)),
            on_state=lambda k, d=None: self.q.put(("state", k, d)),
            mac=self._mac_override,
        )
        try:
            core.start()
        except Exception:
            core.stop()
            raise
        return core

    def _start_core(self):
        self.core = self._create_core()
        self.port = self.core.actual_port

    # ---- 界面搭建
    def _build_ui(self):
        root = self.root
        core = self.core
        assert core is not None

        # 顶部品牌栏（与管理端 BrandView 一致：墨绿 AI 圆角图标块 + 标题 + 说明 + 圆角权限徽标）
        header = tk.Frame(root, bg=C["panel"])
        header.pack(fill="x")
        header_in = tk.Frame(header, bg=C["panel"])
        header_in.pack(fill="x", padx=18, pady=10)
        logo = tk.Canvas(header_in, width=38, height=38, bg=C["panel"], highlightthickness=0, bd=0)
        logo.pack(side="left")
        draw_brand_logo(logo, 1, 1, 36)
        logo.bind("<Double-Button-1>", lambda _e: self.show_developer_info())
        self.brand_logo = logo
        title_box = tk.Frame(header_in, bg=C["panel"])
        title_box.pack(side="left", padx=(10, 0))
        tk.Label(title_box, text=APP_TITLE, bg=C["panel"], fg=C["text"],
                 font=F(12.5, "bold")).pack(anchor="w")
        tk.Label(title_box, text="远程协助 · 让对方通过局域网连接本机进行排障", bg=C["panel"],
                 fg=C["muted"], font=F(8.3)).pack(anchor="w", pady=(1, 0))
        perm_text = "管理员" if core.elevated else "标准用户"
        perm_bg = C["green_bg"] if core.elevated else C["amber_bg"]
        perm_fg = C["green_text"] if core.elevated else C["amber_text"]
        perm_border = C["green_border"] if core.elevated else C["amber_border"]
        self.perm_tag = TagChip(header_in, perm_text, bg=perm_bg, fg=perm_fg, border=perm_border,
                                font=F(8.3, "bold"), radius=10, padx=10, pady=4)
        self.perm_tag.pack(side="right")
        # v3.0.58：双击右上角身份徽标打开客户端设置菜单（信任管理 / 开机自启）
        try:
            self.perm_tag.configure(cursor="hand2")
        except Exception:  # noqa: BLE001
            pass
        self.perm_tag.bind("<Double-Button-1>", self._open_client_settings_menu)
        tk.Frame(root, bg=C["border"], height=1).pack(fill="x")

        # 主体
        body = tk.Frame(root, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=18, pady=(12, 10))
        foot = tk.Frame(body, bg=C["bg"])
        foot.pack(side="bottom", fill="x", pady=(10, 0))
        if not core.elevated:
            secondary_button(foot, "以管理员身份重启", self._restart_elevated, padx=14, pady=7).pack(side="left")
        self.unlock_btn = secondary_button(foot, "解除认证限制", self._unlock_auth_limits, padx=12, pady=7)
        self._update_trust_button()
        secondary_button(foot, "退出", self.on_close, danger=True, padx=20, pady=7).pack(side="right")
        # v3.0.51：开机自启默认启用（登录 Windows 后在托盘后台启动）；v3.0.58 起入口迁入右上角徽标双击设置菜单
        self.autostart_var = tk.BooleanVar(value=autostart.enabled())
        self._settings_menu = None

        # 状态行
        status_row = tk.Frame(body, bg=C["bg"])
        status_row.pack(fill="x", pady=(0, 8))
        self.dot = tk.Label(status_row, text="●", bg=C["bg"], fg=C["green"], font=F(10))
        self.dot.pack(side="left")
        self.state_label = tk.Label(status_row, text="客户端已启动 · 等待连接…", bg=C["bg"],
                                    fg=C["text2"], font=F(9.5, "bold"))
        self.state_label.pack(side="left", padx=(6, 0))
        tk.Label(status_row, text=f"端口 {self.port}", bg=C["bg"], fg=C["muted"], font=F(8.5)).pack(side="right")

        # 连接信息卡片：DialogHero 标题区 + 浅绿圆角信息面板 + 底部操作栏
        card = RoundedBox(body, bg=C["panel"], border=C["border"], radius=14)
        card.pack(fill="x")
        card_in = tk.Frame(card.body, bg=C["panel"])
        card_in.pack(fill="x", padx=8, pady=6)
        heading_box = tk.Frame(card_in, bg=C["panel"])
        heading_box.pack(fill="x", pady=(2, 0))
        tk.Label(heading_box, text="把下面的连接信息发给帮你排障的人", bg=C["panel"], fg=C["text"],
                 font=F(13, "bold"), anchor="w", justify="left").pack(fill="x")
        heading_detail = tk.Label(heading_box, text="在管理端点击「连接其他电脑」，粘贴下方连接信息即可连上本机。",
                                  bg=C["panel"], fg=C["muted"], font=F(9), anchor="w", justify="left",
                                  wraplength=640)
        heading_detail.pack(fill="x", pady=(3, 0))
        heading_box.bind("<Configure>", lambda e: heading_detail.configure(wraplength=max(180, e.width - 4)))

        addr_box = RoundedBox(card_in, bg=C["tint"], border=C["tint_border"], radius=12)
        addr_box.pack(fill="x", pady=(10, 0))
        addr_in = tk.Frame(addr_box.body, bg=C["tint"])
        addr_in.pack(fill="x", padx=8, pady=6)
        # v3.0.36：连接信息默认全部展示（不再使用固定高度的滚动容器，无滚动条、不裁切备用地址）
        self.addr_rows = tk.Frame(addr_in, bg=C["tint"])
        self.addr_rows.pack(fill="x")
        bind_mousewheel(root)
        self._build_addr_rows(core)

        tk.Frame(addr_in, bg=C["tint_border"], height=1).pack(fill="x", pady=(2, 6))

        # 配对码行
        code_row = tk.Frame(addr_in, bg=C["tint"])
        code_row.pack(fill="x")
        tk.Label(code_row, text="配 对 码", bg=C["tint"], fg=C["muted"], font=F(8.5)).pack(side="left")
        self.code_lbl = tk.Label(code_row, text=core.code, bg=C["tint"], fg=C["text"],
                                 font=(FAM_MONO, 19, "bold"))
        self.code_lbl.pack(side="left", padx=(12, 10))
        secondary_button(code_row, "复制", lambda: self._copy(self.core.code, "已复制配对码"),
                         padx=10, pady=3, font=F(8.3, "bold"), radius=7).pack(side="left")
        change_link = link_label(code_row, "更换配对码", self._change_code, bg=C["tint"],
                                 fg=C["green_text"], font=F(8.3))
        change_link.pack(side="left", padx=(10, 0))
        self.mac_link = link_label(code_row, "改用 MAC 配对码", self._use_mac_code, bg=C["tint"],
                                   fg=C["green_text"], font=F(8.3))
        if core.code_type != "mac" and core.mac:
            self.mac_link.pack(side="left", padx=(10, 0))
        self.code_hint_lbl = tk.Label(addr_in, text=core.code_note(), bg=C["tint"], fg=C["faint"],
                                      font=F(8.2), anchor="w", justify="left")
        self.code_hint_lbl.pack(fill="x", pady=(4, 0))

        btns = tk.Frame(card_in, bg=C["panel"])
        btns.pack(fill="x", pady=(10, 0))
        primary_button(btns, "复制全部连接信息", self._copy_all, padx=16, pady=7).pack(side="left")
        self.copy_hint = tk.Label(btns, text="", bg=C["panel"], fg=C["green_text"], font=F(8.5))
        self.copy_hint.pack(side="left", padx=(12, 0))

        # 安全提示卡（浅绿圆角提示，对应管理端连接弹窗的步骤提示卡）
        tip = RoundedBox(body, bg=C["tint"], border=C["tint_border"], radius=12)
        tip.pack(fill="x", pady=(10, 0))
        tip_in = tk.Frame(tip.body, bg=C["tint"])
        tip_in.pack(fill="x", padx=8, pady=5)
        tk.Label(tip_in, text="安全提示", bg=C["tint"], fg=C["green_text"], font=F(8.8, "bold")).pack(anchor="w")
        tip_text = tk.Label(tip_in, text="对方连接后先做只读检查。任何修改须在管理端批准后才能执行；双击右上角身份徽标可打开客户端设置菜单，管理信任管理与开机自启。关闭窗口会收纳至托盘，结束时请点「退出」。",
                            bg=C["tint"], fg=C["muted"], font=F(8.3), wraplength=640, justify="left")
        tip_text.pack(anchor="w", pady=(2, 0))
        tip_in.bind("<Configure>", lambda e: tip_text.configure(wraplength=max(180, e.width - 8)))

        # 运行日志（v3.0.40：卡片高度随 6 行日志自适应收缩，不再沿用 Canvas 默认 265px 高度留下空白；
        # 更多日志通过右侧滚动条上下滚动查看，可收起/展开）
        log_head = tk.Frame(body, bg=C["bg"])
        log_head.pack(fill="x", pady=(10, 4))
        self.log_head = log_head
        tk.Label(log_head, text="运行日志", bg=C["bg"], fg=C["text"], font=F(9.5, "bold")).pack(side="left")
        log_card = RoundedBox(body, bg=C["panel"], border=C["border"], radius=12, autoheight=True)
        log_card.pack(fill="x")
        self.log_card = log_card
        log_in = tk.Frame(log_card.body, bg=C["panel"])
        log_in.pack(fill="x", padx=6, pady=6)
        self.log_text = tk.Text(log_in, height=6, wrap="none", bd=0, highlightthickness=0, padx=10, pady=8,
                                bg="#fbfdfb", fg=C["text2"], font=(FAM_MONO, 9), spacing1=1, spacing3=2,
                                cursor="arrow", selectbackground=C["select_bg"], selectforeground=C["text"])
        self.log_text.pack(side="left", fill="both", expand=True)
        self.log_scroll = tk.Scrollbar(log_in, orient="vertical", command=self.log_text.yview, bg=C["hover"],
                                       troughcolor=C["hover_soft"], activebackground=C["border_strong"], relief="flat",
                                       bd=0, highlightthickness=0, width=10, elementborderwidth=0)
        self.log_scroll.pack(side="right", fill="y", padx=(2, 0))
        self.log_text.configure(yscrollcommand=self.log_scroll.set, state="disabled")

        self.log_toggle = PillButton(log_head, "收起日志", command=self.toggle_logs, bg=C["bg"], fg=C["green_text"],
                                     hover_bg=C["tint"], font=F(8.3), padx=9, pady=2, radius=7)
        self.log_toggle.pack(side="right")

    def toggle_logs(self):
        """收起/展开运行日志区域（收起后窗口按内容收缩，展开后恢复）。"""
        if self.log_card is None or self.log_toggle is None:
            return
        if self.log_card.winfo_manager():
            self.log_card.pack_forget()
            self.log_toggle.set_text("展开日志")
        else:
            self.log_card.pack(fill="x", after=self.log_head)
            self.log_toggle.set_text("收起日志")
        self._fit_window_height(allow_shrink=True)

    def _build_addr_rows(self, core: AgentCore):
        for w in self.addr_rows.winfo_children():
            w.destroy()
        self._addr_labels = []
        self.ip_rows = []
        for idx, ip in enumerate(core.ips):
            row = tk.Frame(self.addr_rows, bg=C["tint"])
            row.pack(fill="x", pady=(0, 4))
            label_text = "连接地址" if idx == 0 else "备用地址"
            tk.Label(row, text=label_text, bg=C["tint"], fg=C["muted"], font=F(8.5), width=6,
                     anchor="w").pack(side="left")
            addr = f"{ip}:{core.actual_port}"
            lbl = tk.Label(row, text=addr, bg=C["tint"], fg=C["text"],
                           font=(FAM_MONO, 13 if idx == 0 else 11, "bold"))
            lbl.pack(side="left", padx=(8, 10))
            secondary_button(row, "复制", lambda a=addr: self._copy(a, f"已复制地址 {a}"),
                             padx=9, pady=2, font=F(8.2, "bold"), radius=7).pack(side="left")
            if idx > 0:
                tk.Label(row, text="（多网卡 / VPN 地址，对方选能连通的那个）", bg=C["tint"], fg=C["faint"],
                         font=F(7.8)).pack(side="left")
            self._addr_labels.append(addr)

    # ---- 剪贴板 / 自动复制
    def _copy(self, text: str, hint: str = "已复制到剪贴板"):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
            if hint:
                show_toast(self.root, hint, 1600)
        except Exception:  # noqa: BLE001
            pass

    def _copy_all(self):
        if self.core is not None:
            self._copy(self.core.banner_text(), "已复制全部连接信息，发给对方即可")

    def _refresh_code_ui(self):
        """把 core 当前的配对码 / 来源提示 / 「改用 MAC 配对码」入口同步到窗口。"""
        core = self.core
        if core is None:
            return
        try:
            self.code_lbl.configure(text=core.code)
        except Exception:  # noqa: BLE001
            pass
        try:
            self.code_hint_lbl.configure(text=core.code_note())
        except Exception:  # noqa: BLE001
            pass
        try:
            if self.mac_link is not None:
                if core.code_type != "mac" and core.mac:
                    if not self.mac_link.winfo_manager():
                        self.mac_link.pack(side="left", padx=(10, 0))
                else:
                    self.mac_link.pack_forget()
        except Exception:  # noqa: BLE001
            pass
        self._update_trust_button()

    def _update_trust_button(self):
        """v3.0.58：信任管理入口迁入右上角徽标双击设置菜单，这里只记录已信任数量供菜单展示。"""
        core = self.core
        if core is None:
            return
        try:
            self._trust_count = len(trusted_clients(core.code))
        except Exception:  # noqa: BLE001
            self._trust_count = 0

    def _client_settings_items(self):
        """客户端设置菜单项：信任管理（显示已信任数量）与开机自启（显示当前开关状态）。"""
        core = self.core
        count = 0
        try:
            if core is not None:
                count = len(trusted_clients(core.code))
        except Exception:  # noqa: BLE001
            count = int(getattr(self, "_trust_count", 0) or 0)
        auto_on = bool(self.autostart_var.get()) if getattr(self, "autostart_var", None) is not None else autostart.enabled()
        return [
            {"label": f"信任管理（{count}）…" if count else "信任管理…", "command": self._open_trust_dialog},
            {"label": "开机自启：已开启（点击关闭）" if auto_on else "开机自启：已关闭（点击开启）",
             "command": self._toggle_autostart_from_menu},
        ]

    def _open_client_settings_menu(self, _event=None):
        """双击右上角「管理员 / 标准用户」徽标打开客户端设置菜单。"""
        cur = getattr(self, "_settings_menu", None)
        if cur is not None:
            try:
                if cur.winfo_exists():
                    cur.close_menu()
            except Exception:  # noqa: BLE001
                pass
            self._settings_menu = None
        try:
            tag = getattr(self, "perm_tag", None)
            self.root.update_idletasks()
            if tag is not None:
                x = int(tag.winfo_rootx() + tag.winfo_width() - 224)
                y = int(tag.winfo_rooty() + tag.winfo_height() + 6)
            else:
                x = int(self.root.winfo_rootx() + self.root.winfo_width() - 232)
                y = int(self.root.winfo_rooty() + 64)
            menu = popup_rounded_menu(self.root, x, y, self._client_settings_items(), width=220,
                                      on_close=lambda: setattr(self, "_settings_menu", None))
            self._settings_menu = menu
            return menu
        except Exception:  # noqa: BLE001
            self._settings_menu = None
            return None

    def _toggle_autostart_from_menu(self):
        """设置菜单切换开机自启：翻转开关后写入 / 删除 HKCU Run 并持久化到 agent.json。"""
        try:
            self.autostart_var.set(not bool(self.autostart_var.get()))
        except Exception:  # noqa: BLE001
            return
        self._toggle_autostart()

    def _toggle_autostart(self):
        """v3.0.51：切换开机自启：写入 / 删除 HKCU Run 启动项并持久化到 agent.json。"""
        want = bool(self.autostart_var.get())
        ok, msg = autostart.apply(want)
        if not ok:
            try:
                self.autostart_var.set(not want)
            except Exception:  # noqa: BLE001
                pass
        try:
            show_toast(self.root, msg, 3000 if not ok else 2600)
        except Exception:  # noqa: BLE001
            pass
        try:
            self._append_log(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")
        except Exception:  # noqa: BLE001
            pass

    def _unlock_auth_limits(self):
        core = self.core
        if core is None:
            return
        count = core.clear_auth_limits()
        self._hide_auth_unlock()
        self._set_state("idle")
        try:
            self._append_log(f"[{datetime.now().strftime('%H:%M:%S')}] 已手动解除认证限制"
                             + (f"（{count} 个来源）" if count else ""))
        except Exception:  # noqa: BLE001
            pass

    def _show_auth_unlock(self):
        btn = getattr(self, "unlock_btn", None)
        if btn is None:
            return
        try:
            if not btn.winfo_ismapped():
                btn.pack(side="left", padx=(8, 0))
        except Exception:  # noqa: BLE001
            pass

    def _hide_auth_unlock(self):
        btn = getattr(self, "unlock_btn", None)
        if btn is None:
            return
        try:
            if btn.winfo_ismapped():
                btn.pack_forget()
        except Exception:  # noqa: BLE001
            pass

    def _open_trust_dialog(self):
        """信任管理：查看当前配对码下已信任的管理端，支持移除（拒绝连接）与恢复允许。"""
        core = self.core
        if core is None:
            return
        cur = getattr(self, "_trust_dialog", None)
        if cur is not None:
            try:
                if cur.winfo_exists():
                    cur.lift()
                    cur.focus_force()
                    return cur
            except Exception:  # noqa: BLE001
                pass
            self._trust_dialog = None
        dlg = tk.Toplevel(self.root)
        self._trust_dialog = dlg
        dlg.withdraw()
        dlg.title("信任管理 - " + APP_TITLE)
        dlg.configure(bg=C["bg"])
        dlg.resizable(False, False)
        apply_window_icon(dlg)
        try:
            dlg.transient(self.root)
        except Exception:  # noqa: BLE001
            pass
        outer = tk.Frame(dlg, bg=C["bg"])
        outer.pack(fill="both", expand=True, padx=20, pady=(14, 16))
        hero = DialogHero(outer, "", "", "当前配对码下已信任的管理端可直接连接本机；移除后将拒绝其连接，可随时恢复允许。更换配对码后旧信任自动失效。")
        hero.pack(fill="x", pady=(0, 6))
        # v3.0.36：底部操作栏先以 side=bottom 占位，确保「全部移除 / 关闭」始终完整显示，不被列表卡片挤出窗口
        foot = tk.Frame(outer, bg=C["bg"])
        foot.pack(side="bottom", fill="x", pady=(10, 0))
        card = dialog_card(outer, autoheight=False)
        card.pack(fill="both", expand=True)
        box = tk.Frame(card.body, bg=C["panel"])
        box.pack(fill="both", expand=True, padx=8, pady=6)
        scroll = ScrollFrame(box, bg=C["panel"])
        scroll.canvas.configure(height=140, highlightthickness=0, bd=0)
        scroll.pack(fill="both", expand=True)
        clear_btn = secondary_button(foot, "全部移除", lambda: clear_all(), danger=True, padx=14, pady=7)
        close_btn = primary_button(foot, "关闭", lambda: close())
        close_btn.pack(side="right")

        def close():
            if getattr(self, "_trust_dialog", None) is dlg:
                self._trust_dialog = None
            try:
                dlg.destroy()
            except Exception:  # noqa: BLE001
                pass

        dlg.protocol("WM_DELETE_WINDOW", close)
        dlg.bind("<Escape>", lambda _e: close())

        def add_section(title: str):
            tk.Label(scroll.body, text=title, bg=C["panel"], fg=C["muted"], font=F(8.6, "bold"),
                     anchor="w").pack(fill="x", padx=2, pady=(4, 3))

        def add_row(item: dict, revoked: bool):
            row = tk.Frame(scroll.body, bg=C["panel"], highlightbackground=C["border"], highlightthickness=1)
            row.pack(fill="x", padx=2, pady=(0, 6))
            inner = tk.Frame(row, bg=C["panel"])
            inner.pack(fill="x", padx=10, pady=7)
            cid = str(item.get("id") or "")
            name = str(item.get("name") or "").strip() or ("管理端 " + (cid[:8] if cid else "未知"))
            tk.Label(inner, text=name, bg=C["panel"], fg=C["text"], font=F(9.5, "bold"),
                     anchor="w", justify="left").pack(anchor="w")
            peer = str(item.get("last_peer") or item.get("peer") or "未知")
            if revoked:
                meta = f"ID {cid[:12]}… · 来源 {peer} · 已于 {item.get('revoked_at') or '-'} 移除"
            else:
                meta = f"ID {cid[:12]}… · 最近来源 {peer} · 最近使用 {item.get('last_seen') or '-'}"
            tk.Label(inner, text=meta, bg=C["panel"], fg=C["muted"], font=F(8.2),
                     anchor="w", justify="left", wraplength=390).pack(anchor="w", pady=(2, 0))
            if revoked:
                btn = secondary_button(inner, "恢复允许", lambda cid=cid, nm=name: restore(cid, nm),
                                       padx=11, pady=4, font=F(8.4))
            else:
                btn = secondary_button(inner, "移除", lambda cid=cid, nm=name: remove(cid, nm),
                                       danger=True, padx=11, pady=4, font=F(8.4))
            btn.pack(side="right", padx=(10, 0), pady=(8, 0))

        def refresh():
            for w in scroll.body.winfo_children():
                w.destroy()
            try:
                current = self.core.code if self.core is not None else core.code
                trusted = trusted_clients(current)
                revoked = revoked_clients(current)
            except Exception:  # noqa: BLE001
                trusted, revoked = [], []
            add_section(f"已信任的管理端（{len(trusted)}）")
            if trusted:
                for item in trusted:
                    add_row(item, False)
            else:
                tk.Label(scroll.body, text="暂无已信任的管理端；合法配对码签名通过后会自动加入信任。",
                         bg=C["panel"], fg=C["faint"], font=F(8.6), anchor="w", justify="left").pack(
                    fill="x", padx=4, pady=(2, 8))
            if revoked:
                add_section(f"已移除/拒绝的管理端（{len(revoked)}）")
                for item in revoked:
                    add_row(item, True)
            if trusted:
                clear_btn.pack(side="left")
            else:
                clear_btn.pack_forget()
            # 列表高度随内容自适应（1~3 条紧凑展示，超过后滚动），避免弹窗出现大块空白
            try:
                scroll.body.update_idletasks()
                want = max(84, min(290, int(scroll.body.winfo_reqheight()) + 8))
                scroll.canvas.configure(height=want)
                card.configure(height=want + 26)
            except Exception:  # noqa: BLE001
                pass
            scroll.scroll_to_top()

        def remove(cid: str, name: str):
            ok = show_confirm(self.root, "移除信任",
                              f"移除后，管理端「{name}」将被拒绝连接本机，需在信任管理中恢复允许或更换配对码后才能再次连接。\n是否移除？",
                              confirm_text="移除", danger=True)
            try:
                if dlg.winfo_exists():
                    dlg.lift()
                    dlg.focus_force()
            except Exception:  # noqa: BLE001
                pass
            if not ok:
                return
            if revoke_trusted_client(cid, self.core.code):
                self.core._audit("trust_revoke", client_id=cid, name=name)
                self.core._log(f"已移除对管理端「{name}」的信任（后续连接将被拒绝）")
                refresh()
                self._update_trust_button()

        def restore(cid: str, name: str):
            if restore_revoked_client(cid, self.core.code):
                self.core._audit("trust_restore", client_id=cid, name=name)
                self.core._log(f"已恢复允许管理端「{name}」连接")
                refresh()

        def clear_all():
            ok = show_confirm(self.root, "移除全部信任",
                              "将移除当前配对码下所有已信任的管理端，并拒绝它们继续连接本机（可在此处逐条恢复或更换配对码）。\n是否继续？",
                              confirm_text="全部移除", danger=True)
            try:
                if dlg.winfo_exists():
                    dlg.lift()
                    dlg.focus_force()
            except Exception:  # noqa: BLE001
                pass
            if not ok:
                return
            count = revoke_all_trusted_clients(self.core.code)
            if count:
                self.core._audit("trust_revoke_all", count=count)
                self.core._log(f"已移除全部信任（{count} 个管理端），后续连接将被拒绝")
            refresh()
            self._update_trust_button()

        refresh()

        def fit_dialog():
            try:
                if not dlg.winfo_exists():
                    return
                outer.update_idletasks()
                need = int(outer.winfo_reqheight()) + 4
                limit = max(300, int(dlg.winfo_screenheight()) - 90)
                h = min(max(280, need), limit)
                if abs(int(dlg.winfo_height()) - h) > 2 or int(dlg.winfo_width()) != 620:
                    center_window(dlg, 620, h, self.root)
            except Exception:  # noqa: BLE001
                pass

        try:
            dlg.update_idletasks()
            # 先固定宽度再测量（默认宽度换行会导致高度算小、底部按钮被裁切）
            dlg.geometry("620x200")
            dlg.update_idletasks()
            fit_dialog()
            show_window(dlg)
            dlg.lift()
            dlg.focus_force()
            dlg.after(40, fit_dialog)
            dlg.after(160, fit_dialog)
        except Exception:  # noqa: BLE001
            pass
        return dlg

    def _change_code(self, confirm: bool = True):
        """更换为随机配对码并保存（旧的管理端设备记录会提示配对码已变更，需要重新粘贴连接信息）。"""
        if self.core is None:
            return
        ok = True
        if confirm:
            try:
                ok = show_confirm(
                    self.root, "更换配对码",
                    "将随机生成一个新的配对码（管理端会提示「此配对码是随机生成」）。\n"
                    "更换后，之前连接过的管理端会提示「配对码已变更」，需要重新粘贴新的连接信息。\n"
                    "新配对码会保存到本机：重新打开客户端后仍沿用新配对码。\n\n是否更换？",
                    confirm_text="更换配对码",
                )
            except Exception:  # noqa: BLE001
                ok = False
        if not ok:
            return
        code = self.core.regenerate_code()
        self._refresh_code_ui()
        self._copy(self.core.banner_text(), f"已更换配对码 {code}（随机生成），并复制全部连接信息")

    def _use_mac_code(self, confirm: bool = True):
        """改用本机当前 IP 对应网卡的 MAC 地址作为配对码并保存。"""
        if self.core is None or not self.core.mac:
            return
        ok = True
        if confirm:
            try:
                ok = show_confirm(
                    self.root, "改用 MAC 配对码",
                    "将改用本机当前 IP 对应网卡的 MAC 地址作为配对码（管理端会提示「此配对码是对应的MAC地址」）。\n"
                    "更换后，之前连接过的管理端会提示「配对码已变更」，需要重新粘贴新的连接信息。\n\n是否改用？",
                    confirm_text="改用 MAC 配对码",
                )
            except Exception:  # noqa: BLE001
                ok = False
        if not ok:
            return
        code = self.core.use_mac_code()
        if not code:
            show_toast(self.root, "未检测到可用网卡 MAC 地址，无法改用 MAC 配对码", 3200)
            return
        self._refresh_code_ui()
        self._copy(self.core.banner_text(), f"已改用 MAC 配对码 {code}，并复制全部连接信息")

    def _auto_copy(self):
        if self._closing or self.core is None:
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.core.banner_text())
            self.root.update_idletasks()
            self.copy_hint.configure(text="✓ 已自动复制到剪贴板")
        except Exception:  # noqa: BLE001
            pass

    # ---- 日志 / 状态
    def _append_log(self, line: str):
        try:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", line + "\n")
            # 只保留最近 500 行
            num = int(self.log_text.index("end-1c").split(".")[0])
            if num > 520:
                self.log_text.delete("1.0", f"{num - 500}.0")
            self.log_text.configure(state="disabled")
            self.log_text.see("end")
        except Exception:  # noqa: BLE001
            pass

    def _set_state(self, kind: str, detail=None):
        try:
            if kind == "busy":
                self._peer_connected = True
                self._hide_auth_unlock()
                self.dot.configure(fg=C["blue"])
                peer = detail or ""
                self.state_label.configure(text=f"已连接管理端 {peer} · 正在处理请求…".replace("  ", " "))
            elif kind == "connected":
                self._peer_connected = True
                self._hide_auth_unlock()
                self.dot.configure(fg=C["green"])
                peer = detail or ""
                t = datetime.now().strftime("%H:%M:%S")
                self.state_label.configure(text=f"已连接管理端 {peer} · 最近活动 {t}")
            elif kind == "idle":
                self._peer_connected = False
                self._hide_auth_unlock()
                self.dot.configure(fg=C["green"])
                self.state_label.configure(text="客户端运行中 · 等待连接…")
            elif kind == "stopped":
                self._peer_connected = False
                self.dot.configure(fg=C["faint"])
                self.state_label.configure(text="客户端已停止")
            elif kind == "auth_locked":
                self._peer_connected = False
                self.dot.configure(fg=C["red"])
                peer = detail or "该来源"
                self.state_label.configure(
                    text=f"来源 {peer} 认证失败次数过多，已临时限制 {int(AUTH_BLOCK_SECONDS)} 秒（不影响其他来源）")
                self._show_auth_unlock()
            elif kind == "auth_failed":
                self._peer_connected = False
                self.dot.configure(fg=C["red"])
                self.state_label.configure(text="认证失败次数过多，请稍后重试")
                self._show_auth_unlock()
        except Exception:  # noqa: BLE001
            pass

    def _monitor_peer(self):
        """管理端长时间无任何请求（关闭了控制端）时，自动把状态恢复为「等待连接」。"""
        if self._closing:
            return
        try:
            core = self.core
            if core is not None and self._peer_connected and not core._busy and not core.peer_alive(core.PEER_IDLE):
                self._set_state("idle")
                core._log(f"管理端已断开（超过 {int(core.PEER_IDLE)} 秒无操作），继续等待连接…")
        except Exception:  # noqa: BLE001
            pass
        try:
            self.root.after(2000, self._monitor_peer)
        except Exception:  # noqa: BLE001
            pass

    def _poll_queue(self):
        if self._closing:
            return
        try:
            while True:
                item = self.q.get_nowait()
                if item[0] == "ready":
                    try:
                        self._finish_startup(item[1])
                    except Exception as exc:  # noqa: BLE001
                        show_notice(self.root, "启动失败", f"启动失败：{exc}", danger=True)
                        self.on_close()
                        return
                elif item[0] == "startup_error":
                    show_notice(self.root, "启动失败", f"启动失败：{item[1]}", danger=True)
                    self.on_close()
                    return
                elif self.core is None and item[0] in ("log", "state"):
                    self._startup_events.append(item)
                elif item[0] == "log":
                    self._append_log(item[1])
                elif item[0] == "state":
                    self._set_state(item[1], item[2] if len(item) > 2 else None)
                elif item[0] == "tray":
                    if item[1] == "open":
                        self.restore_from_tray()
                    elif item[1] == "help":
                        self.show_help_dialog()
                    elif item[1] == "about":
                        self.show_about_dialog()
                    elif item[1] == "exit":
                        self.on_close()
        except queue.Empty:
            pass
        except Exception:  # noqa: BLE001
            pass
        try:
            self.root.after(80, self._poll_queue)
        except Exception:  # noqa: BLE001
            pass

    # ---- 系统托盘（关闭按钮收纳到通知区域；右键使用 Windows 原生系统菜单，与管理端一致）
    def _init_tray(self):
        try:
            icon = resource_path("build", "app.ico") or resource_path("app.ico")
            tray = TrayIcon(
                tooltip=f"{APP_TITLE}（端口 {self.port}）",
                icon_path=icon,
                open_text="打开主界面",
                help_text="帮助",
                about_text="关于",
                exit_text="退出",
                on_open=lambda: self.q.put(("tray", "open")),
                on_help=lambda: self.q.put(("tray", "help")),
                on_about=lambda: self.q.put(("tray", "about")),
                on_exit=lambda: self.q.put(("tray", "exit")),
            )
            if tray.start():
                self.tray = tray
            else:
                try:
                    tray.destroy()
                except Exception:  # noqa: BLE001
                    pass
                self.tray = None
        except Exception:  # noqa: BLE001
            self.tray = None

    def _on_root_destroy(self, event=None):
        try:
            if event is not None and event.widget is not self.root:
                return
        except Exception:  # noqa: BLE001
            pass
        with self._startup_lock:
            was_closing = self._closing
            self._closing = True
            pending = self._pending_core
            self._pending_core = None
        if pending is not None:
            pending.stop()
        elif not was_closing and self.core is not None:
            self.core.stop()
        cancel_window_timers(self.root)
        self._destroy_tray()

    def _destroy_tray(self):
        t = getattr(self, "tray", None)
        if t is not None:
            self.tray = None
            try:
                t.destroy()
            except Exception:  # noqa: BLE001
                pass

    def on_minimize_to_tray(self):
        """点击窗口关闭按钮：不退出客户端，收纳到系统托盘继续在后台等待/保持连接。"""
        if getattr(self, "_closing", False):
            return
        if self.tray is None or not self.tray.is_visible:
            # 托盘图标不可用时退化为原有退出流程，避免窗口隐藏后无法恢复
            self.on_close()
            return
        try:
            if str(self.root.state()) == "withdrawn":
                return
        except Exception:  # noqa: BLE001
            pass
        try:
            self.root.withdraw()
        except Exception:  # noqa: BLE001
            try:
                self.root.iconify()
            except Exception:  # noqa: BLE001
                pass
        if not getattr(self, "_tray_hint_shown", False):
            self._tray_hint_shown = True
            try:
                if self.tray is not None:
                    self.tray.notify(APP_TITLE, "程序继续在托盘运行并等待连接，点击托盘图标恢复。")
            except Exception:  # noqa: BLE001
                pass

    def restore_from_tray(self):
        """从系统托盘恢复并激活客户端窗口。"""
        if getattr(self, "_closing", False) or self.core is None:
            return
        try:
            show_window(self.root)
            self.root.focus_force()
        except Exception:  # noqa: BLE001
            try:
                self.root.deiconify()
            except Exception:  # noqa: BLE001
                pass

    def show_about_dialog(self):
        """托盘菜单「关于」：显示版本信息、开发者、联系方式。"""
        return about_help.show_about_dialog(self.root, app_name=APP_TITLE)

    def show_developer_info(self):
        """双击绿底 AI 图标：弹出开发者信息（开发者 / 联系方式两行）。"""
        return about_help.show_developer_info(self.root)

    def show_help_dialog(self):
        """托盘菜单「帮助」：显示常规使用指引（客户端 / 协助端）。"""
        return about_help.show_help_dialog(self.root, role="agent", app_name=APP_TITLE)

    # ---- 提权重启 / 关闭
    def _restart_elevated(self):
        if self.core is None:
            return
        if not show_confirm(self.root, "以管理员身份重启",
                            "将弹出「用户账户控制」窗口，请点击「是」。\n重启后连接地址端口不变，配对码保持当前显示的值。",
                            confirm_text="继续重启"):
            return
        port, code = self.core.actual_port, self.core.code
        self.core.stop()
        self.core = None
        ok = relaunch_as_admin(port, code)
        if ok:
            self._closing = True
            self._destroy_tray()
            cancel_window_timers(self.root)
            self.root.destroy()
            return
        show_notice(self.root, "未获得管理员授权",
                    "已取消提权，将继续以标准用户运行客户端（只读检查不受影响，部分修复可能失败）。",
                    action="知道了")
        self.raw_code = code
        self.port = port
        self._start_core()
        if self.core is not None:
            self.port = self.core.actual_port
            self._refresh_code_ui()
            self._build_addr_rows(self.core)
            self.perm_tag.set_state("标准用户", bg=C["amber_bg"], fg=C["amber_text"], border=C["amber_border"])
            self._set_state("idle")

    def _force_close(self):
        self.on_close()

    def on_close(self):
        """真正退出客户端（「退出」按钮与托盘菜单「退出」调用；窗口关闭按钮走 on_minimize_to_tray）。"""
        if self._closing:
            return
        with self._startup_lock:
            self._closing = True
            pending = self._pending_core
            self._pending_core = None
        self._destroy_tray()
        try:
            if self.core is not None:
                self.core.stop()
            elif pending is not None:
                pending.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            cancel_window_timers(self.root)
            self.root.destroy()
        except Exception:  # noqa: BLE001
            pass


def main(argv: list[str] | None = None) -> int:
    import argparse

    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=APP_TITLE)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="监听端口（默认 28765，被占用自动顺延）")
    parser.add_argument("--code", default="", help="指定配对码（默认使用本机当前 IP 对应网卡的 MAC 地址，取不到时随机生成）")
    parser.add_argument("--elevated", action="store_true", help="内部参数：UAC 提权后的标记")
    parser.add_argument("--no-elevate", action="store_true", help="不尝试 UAC 提权（调试/测试用）")
    parser.add_argument("--autostart", action="store_true", help="内部参数：开机自启（登录后自动在系统托盘启动）")
    args = parser.parse_args(argv)

    norm = normalize_code(args.code)
    if args.code and len(norm) < 6:
        try:
            notice_root = tk.Tk()
            notice_root.withdraw()
            show_notice(notice_root, "配对码无效", "配对码太短（至少 6 位字母/数字）。", danger=True)
            notice_root.destroy()
        except Exception:  # noqa: BLE001
            pass
        return 1

    # 非管理员：先尝试 UAC 提权（提权成功则当前进程直接退出，由管理员窗口接管）；
    # v3.0.51：开机自启（--autostart）时不自动弹 UAC，静默以当前权限在托盘后台启动（可随时「以管理员身份重启」）
    if not is_admin() and not args.elevated and not args.no_elevate and not args.autostart:
        if relaunch_as_admin(args.port, args.code):
            return 0
    # v3.0.51：启动时按设置校正开机自启注册表（默认启用；测试可通过 ITEXE_AUTOSTART_DISABLE=1 跳过）
    try:
        autostart.sync_on_startup()
    except Exception:  # noqa: BLE001
        pass

    root = tk.Tk()
    root.withdraw()
    try:
        AgentApp(root, args.port, args.code, autostart_launch=args.autostart)
    except Exception as exc:  # noqa: BLE001
        try:
            root.withdraw()
            show_notice(root, "启动失败", f"启动失败：{exc}", danger=True)
        except Exception:  # noqa: BLE001
            pass
        try:
            root.destroy()
        except Exception:  # noqa: BLE001
            pass
        return 1
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
