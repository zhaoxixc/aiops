"""远程协助客户端：通过 TCP（NDJSON，一行 JSON 请求 / 一行 JSON 响应）连接对方电脑上的协助端。

安全协议 v4（首选）/ v3（兼容，仍为加密传输）/ v2（旧协议，仅签名无加密）：
- v4 使用 Windows CNG / BCrypt 的 AES-256-GCM：由配对码经 HKDF-SHA256 分别派生请求/响应方向密钥，
  12 字节随机 IV、16 字节认证标签，AAD 绑定信封头字段（见 app/remote_crypto.py）；
- v3 由配对码经 HKDF-SHA256 派生 enc_key / mac_key，正文用 HMAC-SHA256-CTR 密钥流加密，
  并用 Encrypt-then-MAC 认证信封头与密文；
- v2 每个请求使用配对码派生的 HMAC-SHA256 签名，签名覆盖 v2 协议版本、请求 id、方法、时间戳、
  随机 nonce、稳定的管理端 client_id 与 params_json；时间戳允许 ±300 秒偏差，协助端缓存 nonce 拒绝重放；
- 客户端按 v4 -> v3 -> v2 逐级协商：先发 v4，若对方协助端明确返回「版本过旧 / 不支持安全签名协议」
  则依次回退 v3、v2；「允许回退 v2」可在设置项 remote.allow_legacy_v2 中关闭（环境变量
  ITEXE_REMOTE_REQUIRE_V3=1 同样可禁用回退，禁用后最低只接受到 v3 加密传输）；
- 首次连接默认直接连接：合法签名/加密请求到达后协助端自动把该 client_id 加入当前配对码的信任列表，
  无需被协助方弹窗确认；旧版协助端仍支持通过 hello 轮询完成确认（兼容保留）。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import platform
import queue
import socket
import threading
import time
import uuid

from . import audit, remote_crypto
from .util import DATA_DIR

PROTOCOL_VERSION = 2
PROTOCOL_VERSION_V3 = 3
PROTOCOL_VERSION_V4 = 4
TS_TOLERANCE = 300
PAIR_POLL_INTERVAL = 0.45
_CLIENT_ID_PATH = DATA_DIR / "client_id"
_CLIENT_ID_LOCK = threading.Lock()
_CLIENT_ID_CACHE: dict[str, str] = {}
# 已协商的协助端协议版本（按 host/port/配对码摘要缓存）：4 / 3 / 2；未缓存表示尚未探测
_PEER_VERSIONS: dict[tuple[str, int, str], int] = {}
_LEGACY_LOCK = threading.Lock()
_TRANSPORT_LOCK = _LEGACY_LOCK


class RemoteError(RuntimeError):
    """远程调用错误。kind: offline | timeout | cancelled | auth | pair | pair_denied | pair_timeout | protocol | remote | error"""

    def __init__(self, message: str, kind: str = "error"):
        super().__init__(message)
        self.kind = kind


def normalize_code(code: str) -> str:
    return "".join(ch for ch in (code or "") if ch.isalnum()).upper()


def get_client_id() -> str:
    """稳定的管理端 client_id（32 位小写十六进制），首次使用时生成并保存到 data/client_id。"""
    key = str(DATA_DIR)
    with _CLIENT_ID_LOCK:
        cached = _CLIENT_ID_CACHE.get(key)
        if cached:
            return cached
        try:
            value = _CLIENT_ID_PATH.read_text(encoding="utf-8").strip().lower()
        except Exception:  # noqa: BLE001
            value = ""
        if len(value) != 32 or any(ch not in "0123456789abcdef" for ch in value):
            value = uuid.uuid4().hex
            try:
                _CLIENT_ID_PATH.parent.mkdir(parents=True, exist_ok=True)
                tmp = _CLIENT_ID_PATH.with_name(_CLIENT_ID_PATH.name + f".{os.getpid()}.tmp")
                tmp.write_text(value, encoding="utf-8")
                os.replace(tmp, _CLIENT_ID_PATH)
            except Exception:  # noqa: BLE001
                pass
        _CLIENT_ID_CACHE[key] = value
        return value


def client_display_name() -> str:
    try:
        host = platform.node() or socket.gethostname()
    except Exception:  # noqa: BLE001
        host = "PC"
    user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    return f"{host}/{user}" if user else host


def sign_request(code: str, req_id: str, method: str, ts: int, nonce: str,
                 client_id: str, params_json: str) -> str:
    """v2 请求签名：HMAC-SHA256(key=规范化配对码, 签名串)。"""
    message = "\n".join(["itexe-remote-v2", str(req_id), str(method), str(int(ts)),
                         str(nonce), str(client_id), str(params_json)])
    key = normalize_code(code).encode("ascii")
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).hexdigest()


def _build_request(code: str, method: str, params: dict | None) -> bytes:
    req_id = uuid.uuid4().hex[:12]
    ts = int(time.time())
    nonce = uuid.uuid4().hex
    client_id = get_client_id()
    params_json = json.dumps(params or {}, ensure_ascii=False, separators=(",", ":"))
    sig = sign_request(code, req_id, method, ts, nonce, client_id, params_json)
    payload = {
        "v": PROTOCOL_VERSION, "id": req_id, "method": method, "ts": ts, "nonce": nonce,
        "client_id": client_id, "params_json": params_json, "sig": sig,
    }
    return (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def _build_request_v3(code: str, method: str, params: dict | None) -> tuple[bytes, str]:
    """构造加密的 v3 请求（返回 (bytes, req_id)）；明文正文只包含 method 与 params。"""
    req_id = uuid.uuid4().hex[:12]
    ts = int(time.time())
    nonce = uuid.uuid4().hex
    client_id = get_client_id()
    envelope = remote_crypto.seal_request(code, req_id, ts, nonce, client_id, method, params or {})
    return (json.dumps(envelope, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"), req_id


def _env_require_v3() -> bool:
    return str(os.environ.get("ITEXE_REMOTE_REQUIRE_V3") or "").strip().lower() in ("1", "true", "yes", "on")


def allow_legacy_v2() -> bool:
    """是否允许回退到 v2 旧协议（无传输加密）。

    优先读取设置项 config.json → remote.allow_legacy_v2（默认 True）；
    环境变量 ITEXE_REMOTE_REQUIRE_V3=1 具有最高优先级，强制禁用回退（最低仅接受 v3 加密传输）。
    """
    if _env_require_v3():
        return False
    try:
        from . import state as _state
        from .util import load_json
        raw = load_json(_state.CONFIG_PATH, {})
        section = raw.get("remote") if isinstance(raw, dict) else None
        if isinstance(section, dict) and "allow_legacy_v2" in section:
            return bool(section.get("allow_legacy_v2"))
    except Exception:  # noqa: BLE001
        pass
    return True


def require_v3_transport() -> bool:
    """是否已禁用回退 v2 旧协议（设置项或环境变量 ITEXE_REMOTE_REQUIRE_V3=1）。"""
    return not allow_legacy_v2()


def security_status() -> dict:
    """远程传输安全状态：当前策略、可用协议与 AES-256-GCM 实现。"""
    return {
        "allow_legacy_v2": allow_legacy_v2(),
        "env_force_v3": _env_require_v3(),
        "require_v3": require_v3_transport(),
        "preferred_protocol": "v4",
        "protocols": ["v4", "v3", "v2"],
        "encrypted_protocols": ["v4", "v3"],
        "aes_gcm_backend": remote_crypto.aes_gcm_backend(),
        "cipher": "AES-256-GCM + HKDF-SHA256（v4）",
        "legacy_cipher": "HMAC-SHA256-CTR + Encrypt-then-MAC（v3）",
    }


def _peer_key(device: dict, code: str) -> tuple[str, int, str]:
    try:
        port = int(device.get("port") or 0)
    except (TypeError, ValueError):
        port = 0
    digest = hashlib.sha256(normalize_code(code).encode("ascii", "ignore")).hexdigest()[:16]
    return (str(device.get("host") or "").strip(), port, digest)


def peer_protocol(device: dict) -> int:
    """已协商的协助端协议版本（4 / 3 / 2）；尚未探测时返回 0。"""
    code = str(device.get("code") or "")
    with _LEGACY_LOCK:
        return int(_PEER_VERSIONS.get(_peer_key(device, code)) or 0)


def transport_label(device: dict) -> str:
    """设备当前（或最近一次成功连接）使用的传输协议标签：v4 / v3 / v2 / 空字符串。"""
    ver = peer_protocol(device)
    return ("v%d" % ver) if ver in (2, 3, 4) else ""


def is_legacy_peer(device: dict) -> bool:
    """协助端是否只支持无传输加密的 v2 旧协议。"""
    return peer_protocol(device) == 2


def _remember_peer_protocol(device: dict, code: str, version: int) -> int:
    key = _peer_key(device, code)
    with _LEGACY_LOCK:
        previous = int(_PEER_VERSIONS.get(key) or 0)
        _PEER_VERSIONS[key] = int(version)
    return previous


def _mark_legacy_peer(device: dict, code: str) -> bool:
    key = _peer_key(device, code)
    with _LEGACY_LOCK:
        first = int(_PEER_VERSIONS.get(key) or 0) != 2
        _PEER_VERSIONS[key] = 2
    return first


def clear_transport_cache() -> None:
    """清空协助端协议协商缓存（测试或配对码/地址变化后可主动重置）。"""
    with _LEGACY_LOCK:
        _PEER_VERSIONS.clear()


def _is_legacy_protocol_response(resp: dict) -> bool:
    """判断响应是否为旧协助端对更高版本加密请求的协议版本拒绝。"""
    if not isinstance(resp, dict) or resp.get("ok"):
        return False
    err = str(resp.get("error") or "")
    return "版本过旧" in err or "不支持安全" in err


def _is_protocol_mismatch_response(resp: dict) -> bool:
    """旧版 v3 协助端对 v4 请求可能返回的错误（无法识别版本 / 请求格式错误）。"""
    if not isinstance(resp, dict) or resp.get("ok"):
        return False
    err = str(resp.get("error") or "")
    return "版本过旧" in err or "不支持安全" in err or "协议版本错误" in err or "请求格式错误" in err


def _build_request_version(version: int, code: str, method: str, params: dict | None) -> tuple[bytes, str]:
    if version == PROTOCOL_VERSION_V4:
        req_id = uuid.uuid4().hex[:12]
        ts = int(time.time())
        nonce = uuid.uuid4().hex
        client_id = get_client_id()
        envelope = remote_crypto.seal_request_v4(code, req_id, ts, nonce, client_id, method, params or {})
        return (json.dumps(envelope, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"), req_id
    if version == PROTOCOL_VERSION_V3:
        return _build_request_v3(code, method, params)
    return _build_request(code, method, params), ""


def _exchange_raw(host: str, port: int, payload: bytes, timeout: float, cancel_check=None) -> dict:
    """发送一条请求（已序列化的 JSON 行）并读取一行 JSON 响应（不判断 ok）。"""
    buf = bytearray()
    deadline = time.time() + float(timeout)
    try:
        if cancel_check and cancel_check():
            raise RemoteError("操作已取消", "cancelled")
        with socket.create_connection((host, port), timeout=min(4.0, float(timeout))) as sock:
            sock.sendall(payload)
            while True:
                if cancel_check and cancel_check():
                    raise RemoteError("操作已取消", "cancelled")
                remaining = deadline - time.time()
                if remaining <= 0:
                    raise socket.timeout()
                sock.settimeout(min(0.25, max(0.05, remaining)))
                try:
                    chunk = sock.recv(65536)
                except socket.timeout:
                    if deadline - time.time() <= 0:
                        raise
                    continue
                if not chunk:
                    break
                buf.extend(chunk)
                if b"\n" in buf:
                    break
                if len(buf) > 64 * 1024 * 1024:
                    raise RemoteError("远程端响应过大", "protocol")
    except RemoteError:
        raise
    except socket.timeout:
        raise RemoteError(f"连接 {host}:{port} 超时，请确认对方客户端（Windows AI助手-客户端）仍在运行且网络可达", "timeout") from None
    except ConnectionRefusedError:
        raise RemoteError(f"无法连接 {host}:{port}（连接被拒绝）：请确认对方已运行客户端（或 PowerShell 版协助脚本），端口和防火墙是否放行", "offline") from None
    except socket.gaierror:
        raise RemoteError(f"无法解析地址 {host}，请检查 IP 是否填写正确", "offline") from None
    except OSError as exc:
        if cancel_check and cancel_check():
            raise RemoteError("操作已取消", "cancelled") from None
        raise RemoteError(f"无法连接 {host}:{port}：{exc}", "offline") from None

    text = bytes(buf).split(b"\n", 1)[0].decode("utf-8", "replace").strip()
    if not text:
        raise RemoteError("远程端没有返回数据（连接可能被防火墙或安全软件中断）", "protocol")
    try:
        resp = json.loads(text)
    except Exception:
        raise RemoteError("远程端返回了无法解析的内容", "protocol") from None
    if not isinstance(resp, dict):
        raise RemoteError("远程端返回格式错误", "protocol")
    return resp


def _log_transport_fallback(device: dict, host: str, port: int, frm: str, to: str, note: str) -> None:
    try:
        audit.log_event(
            "transport_fallback", device_id=str(device.get("id") or ""),
            device_name=str(device.get("name") or ""), host=host, port=port,
            client_id=get_client_id(), from_protocol=frm, to_protocol=to, note=note)
    except Exception:  # noqa: BLE001
        pass


def _decode_envelope_response(code: str, raw: dict, version: int, req_id: str) -> dict | None:
    """处理加密信封响应：返回解析后的 dict；若为协助端明文错误则返回 None 交由调用方判断。"""
    if raw.get("v") == version:
        try:
            return remote_crypto.open_response(code, raw, req_id)
        except ValueError as exc:
            raise RemoteError(f"远程端响应校验失败：{exc}", "protocol") from None
    return None


def _rpc_once(device: dict, method: str, params: dict | None, timeout: float,
              cancel_check=None, _retry: bool = True) -> dict:
    """发送一条请求并返回解析后的响应 dict（不判断 ok）。

    默认使用 v4（AES-256-GCM）加密信封，对方不支持时按 v4 -> v3 -> v2 逐级回退；
    「允许回退 v2」可在设置项 remote.allow_legacy_v2 关闭（或环境变量 ITEXE_REMOTE_REQUIRE_V3=1）。
    cancel_check 返回 True 时中止等待并抛出 kind=cancelled 的 RemoteError。
    """
    host = str(device.get("host") or "").strip()
    try:
        port = int(device.get("port") or 0)
    except (TypeError, ValueError):
        port = 0
    if not host or not (0 < port < 65536):
        raise RemoteError("设备地址无效（host/port）", "protocol")
    code = str(device.get("code") or "")
    if len(normalize_code(code)) < 6:
        raise RemoteError("设备缺少有效的配对码", "auth")

    key = _peer_key(device, code)
    allow_v2 = allow_legacy_v2()
    with _LEGACY_LOCK:
        cached = int(_PEER_VERSIONS.get(key) or 0)
    if cached == 2 and not allow_v2:
        with _LEGACY_LOCK:
            _PEER_VERSIONS.pop(key, None)
        cached = 0

    # 已协商过版本：直接按缓存版本发送
    if cached in (PROTOCOL_VERSION_V3, PROTOCOL_VERSION_V4):
        payload, req_id = _build_request_version(cached, code, method, params)
        raw = _exchange_raw(host, port, payload, timeout, cancel_check)
        resp = _decode_envelope_response(code, raw, cached, req_id)
        if resp is not None:
            return resp
        if raw.get("ok") is False and _is_protocol_mismatch_response(raw) and _retry:
            # 对方协助端能力发生变化（例如被替换回旧版）：清缓存重新协商
            with _LEGACY_LOCK:
                _PEER_VERSIONS.pop(key, None)
            return _rpc_once(device, method, params, timeout, cancel_check, _retry=False)
        if raw.get("ok") is False and raw.get("error"):
            # 协助端在认证失败等场景无法解密/不加密时返回的明文错误，交由 _response_error 分类
            return raw
        raise RemoteError("远程端返回了无法解析的内容", "protocol")

    if cached == PROTOCOL_VERSION:
        return _exchange_raw(host, port, _build_request(code, method, params), timeout, cancel_check)

    # 尚未协商：v4 -> v3 加密协议逐级尝试
    rejected: list[int] = []
    for version in (PROTOCOL_VERSION_V4, PROTOCOL_VERSION_V3):
        payload, req_id = _build_request_version(version, code, method, params)
        raw = _exchange_raw(host, port, payload, timeout, cancel_check)
        resp = _decode_envelope_response(code, raw, version, req_id)
        if resp is not None:
            previous = _remember_peer_protocol(device, code, version)
            if previous != version and rejected:
                if version == PROTOCOL_VERSION_V3 and PROTOCOL_VERSION_V4 in rejected:
                    _log_transport_fallback(device, host, port, "v4", "v3",
                                            "对方协助端不支持 v4（AES-256-GCM），改用 v3 加密传输（HKDF + HMAC-SHA256-CTR）")
                elif version == PROTOCOL_VERSION and PROTOCOL_VERSION_V3 in rejected:
                    _log_transport_fallback(device, host, port, "v3", "v2",
                                            "对方协助端不支持 v3 加密传输，本次及后续请求改用 v2（签名 + 防重放，无传输加密）")
            return resp
        if raw.get("ok") is False and _is_protocol_mismatch_response(raw):
            rejected.append(version)
            continue
        if raw.get("ok") is False and raw.get("error"):
            return raw
        raise RemoteError("远程端返回了无法解析的内容", "protocol")

    # v4 与 v3 均被拒绝
    if not allow_v2:
        raise RemoteError("对方协助端版本过旧，不支持 v3/v4 加密传输（已禁用回退旧协议，请升级对方客户端）", "protocol")

    # 回退 v2 旧协议（签名 + 防重放，无传输加密）
    previous = _remember_peer_protocol(device, code, PROTOCOL_VERSION)
    if previous != PROTOCOL_VERSION:
        if PROTOCOL_VERSION_V4 in rejected and PROTOCOL_VERSION_V3 in rejected:
            _log_transport_fallback(device, host, port, "v4", "v3",
                                    "对方协助端不支持 v4（AES-256-GCM），尝试回退 v3")
        _log_transport_fallback(device, host, port, "v3", "v2",
                                "对方协助端不支持 v3 加密传输，本次及后续请求改用 v2（签名 + 防重放，无传输加密）")
    return _exchange_raw(host, port, _build_request(code, method, params), timeout, cancel_check)


def _response_error(resp: dict) -> RemoteError:
    err = str(resp.get("error") or "远程端执行失败")
    if resp.get("pair_denied"):
        return RemoteError(err, "pair_denied")
    if resp.get("pair_required"):
        return RemoteError(err, "pair")
    if resp.get("timed_out") or "超时" in err:
        kind = "timeout"
    elif "版本过旧" in err or "不支持安全" in err:
        kind = "protocol"
    elif "配对码" in err or "签名" in err or "安全校验" in err or "重放" in err or "时间戳" in err:
        kind = "auth"
    elif "确认" in err or "配对" in err:
        kind = "pair"
    elif "格式" in err or "未知方法" in err or "协议" in err:
        kind = "protocol"
    else:
        kind = "remote"
    return RemoteError(err, kind)


def _params_summary(method: str, params: dict | None) -> str:
    p = params if isinstance(params, dict) else {}
    if method in ("run_json", "run_script"):
        script = str(p.get("script") or "")
        digest = hashlib.sha256(script.encode("utf-8", "replace")).hexdigest()[:12]
        first = script.strip().splitlines()[0][:100] if script.strip() else ""
        return f"script_sha256={digest} timeout={p.get('timeout')} first={first}"
    if method == "hello":
        return f"client_name={p.get('client_name', '')}"
    try:
        return json.dumps(p, ensure_ascii=False, separators=(",", ":"))[:200]
    except Exception:  # noqa: BLE001
        return ""


def _audit_call(device: dict, method: str, params: dict | None, ok: bool, *,
                error: str = "", kind: str = "", duration_ms: int = 0, extra: dict | None = None) -> None:
    # 心跳/信息查询不作为操作审计记录，避免刷屏
    if method in ("ping", "info", "hello"):
        return
    fields = {
        "device_id": str(device.get("id") or ""),
        "device_name": str(device.get("name") or device.get("hostname") or ""),
        "host": str(device.get("host") or ""),
        "port": int(device.get("port") or 0),
        "client_id": get_client_id(),
        "method": method,
        "ok": bool(ok),
        "kind": kind,
        "error": error,
        "duration_ms": int(duration_ms),
        "summary": _params_summary(method, params),
        "transport": transport_label(device) or "v4",
    }
    if extra:
        fields.update(extra)
    audit.log_event("remote_call", **fields)


def _paired_handshake(device: dict, pair_timeout: float) -> None:
    """兼容旧版协助端：轮询 hello 直到 paired/denied/超时（新版协助端首次 hello 即自动配对）。"""
    deadline = time.time() + max(1.0, float(pair_timeout))
    host = str(device.get("host") or "")
    port = device.get("port") or 0
    audit.log_event("pair_request", device_id=str(device.get("id") or ""),
                    device_name=str(device.get("name") or ""), host=host, port=port,
                    client_id=get_client_id(), client_name=client_display_name())
    last_status = ""
    last_err: RemoteError | None = None
    while time.time() < deadline:
        remaining = max(1.0, deadline - time.time())
        try:
            resp = _rpc_once(device, "hello", {"client_name": client_display_name()},
                             timeout=min(6.0, max(2.0, remaining)))
        except RemoteError as exc:
            last_err = exc
            if exc.kind in ("offline", "protocol"):
                break
            time.sleep(min(PAIR_POLL_INTERVAL, max(0.05, deadline - time.time())))
            continue
        if not resp.get("ok"):
            err = _response_error(resp)
            audit.log_event("pair_result", device_id=str(device.get("id") or ""), host=host, port=port,
                            client_id=get_client_id(), result="error", error=str(err), kind=err.kind)
            raise err
        data = resp.get("data") or {}
        if data.get("paired"):
            audit.log_event("pair_result", device_id=str(device.get("id") or ""),
                            device_name=str(data.get("hostname") or device.get("name") or ""),
                            host=host, port=port, client_id=get_client_id(),
                            client_name=client_display_name(), result="allowed")
            return
        status = str(data.get("pair_status") or "pending")
        if status == "denied":
            audit.log_event("pair_result", device_id=str(device.get("id") or ""), host=host, port=port,
                            client_id=get_client_id(), result="denied")
            raise RemoteError("对方已拒绝此管理端连接（请让对方在客户端「信任管理」中恢复允许后重试）", "pair_denied")
        last_status = status
        time.sleep(min(PAIR_POLL_INTERVAL, max(0.05, deadline - time.time())))
    if last_err is not None and last_err.kind in ("offline", "protocol"):
        audit.log_event("pair_result", device_id=str(device.get("id") or ""), host=host, port=port,
                        client_id=get_client_id(), result="error", error=str(last_err), kind=last_err.kind)
        raise last_err
    audit.log_event("pair_result", device_id=str(device.get("id") or ""), host=host, port=port,
                    client_id=get_client_id(), result="timeout", status=last_status)
    raise RemoteError("等待对方确认连接超时：请让对方在客户端点击「允许连接」后重试", "pair_timeout")


def ensure_paired(device: dict, pair_timeout: float = 65.0) -> dict:
    """确保当前管理端 client_id 已完成配对；新版协助端默认自动直连，旧版则回退等待确认。"""
    try:
        resp = _rpc_once(device, "hello", {"client_name": client_display_name()}, timeout=6.0)
    except RemoteError:
        raise
    if not resp.get("ok"):
        err = _response_error(resp)
        audit.log_event("pair_result", device_id=str(device.get("id") or ""), host=str(device.get("host") or ""),
                        port=int(device.get("port") or 0), client_id=get_client_id(), result="error",
                        error=str(err), kind=err.kind)
        raise err
    data = resp.get("data") or {}
    if data.get("paired"):
        return data
    if str(data.get("pair_status") or "") == "denied":
        raise RemoteError("对方已拒绝此管理端连接（请让对方在客户端「信任管理」中恢复允许后重试）", "pair_denied")
    _paired_handshake(device, pair_timeout)
    # 拿到确认后再 hello 一次取设备基础信息
    try:
        resp2 = _rpc_once(device, "hello", {"client_name": client_display_name()}, timeout=6.0)
    except RemoteError:
        return data
    return (resp2.get("data") or data) if resp2.get("ok") else data


def rpc(device: dict, method: str, params: dict | None = None, timeout: float = 60,
        pair_timeout: float | None = None, cancel_check=None) -> dict:
    """向远程协助端发送一条已签名请求并读取响应。失败抛出 RemoteError。"""
    t0 = time.time()
    try:
        resp = _rpc_once(device, method, params, timeout, cancel_check=cancel_check)
    except RemoteError as exc:
        _audit_call(device, method, params, False, error=str(exc), kind=exc.kind,
                    duration_ms=int((time.time() - t0) * 1000))
        raise
    if not resp.get("ok") and resp.get("pair_required"):
        if resp.get("pair_denied"):
            err = _response_error(resp)
            _audit_call(device, method, params, False, error=str(err), kind=err.kind,
                        duration_ms=int((time.time() - t0) * 1000))
            raise err
        if pair_timeout and pair_timeout > 0:
            try:
                _paired_handshake(device, pair_timeout)
                resp = _rpc_once(device, method, params, timeout, cancel_check=cancel_check)
            except RemoteError as exc:
                _audit_call(device, method, params, False, error=str(exc), kind=exc.kind,
                            duration_ms=int((time.time() - t0) * 1000))
                raise
    if not resp.get("ok"):
        err = _response_error(resp)
        _audit_call(device, method, params, False, error=str(err), kind=err.kind,
                    duration_ms=int((time.time() - t0) * 1000))
        raise err
    duration_ms = int((time.time() - t0) * 1000)
    _audit_call(device, method, params, True, duration_ms=duration_ms)
    return resp


def ping(device: dict, timeout: float = 2.5) -> dict:
    """轻量心跳，返回 {hostname, user, elevated, time, port}。"""
    try:
        resp = rpc(device, "ping", timeout=timeout)
        return resp.get("data") or {}
    except RemoteError as exc:
        # 兼容旧调用方：保留异常类型，同时可读取设备卡片状态
        raise exc


def fetch_info(device: dict, timeout: float = 8) -> dict:
    """获取远程计算机信息（连接/添加设备时调用，同时验证配对码）。"""
    resp = rpc(device, "info", timeout=timeout)
    return resp.get("data") or {}


def fetch_info_paired(device: dict, timeout: float = 8, pair_timeout: float = 65.0) -> dict:
    """先完成首次连接自动配对（兼容旧版确认），再读取设备信息（添加/重连设备使用）。"""
    ensure_paired(device, pair_timeout=pair_timeout)
    return fetch_info(device, timeout=timeout)


def run_json_remote(device: dict, script: str, timeout: int = 90, cancel_check=None):
    """在远程端执行只读探测脚本并返回解析后的 JSON 对象。"""
    inner_timeout = max(5, int(timeout) - 6)
    resp = rpc(device, "run_json", {"script": script, "timeout": inner_timeout},
               timeout=float(timeout) + 12, cancel_check=cancel_check)
    text = resp.get("json")
    if text is None:
        raise RemoteError("远程端未返回探测结果", "protocol")
    try:
        return json.loads(text) if isinstance(text, str) else text
    except Exception:
        raise RemoteError("远程端探测结果解析失败", "protocol") from None


def run_script_remote(device: dict, script: str, timeout: int = 120, elevate: bool = False,
                      cancel_check=None) -> dict:
    """在远程端执行修改/手动命令脚本（权限取决于协助端启动时的权限），返回执行结果 dict。"""
    inner_timeout = max(5, int(timeout) - 5)
    resp = rpc(device, "run_script", {"script": script, "timeout": inner_timeout},
               timeout=float(timeout) + 15, cancel_check=cancel_check)
    data = resp.get("data") or {}
    return {
        "exit_code": data.get("exit_code", -1),
        "stdout": data.get("stdout") or "",
        "stderr": data.get("stderr") or "",
        "timed_out": bool(data.get("timed_out")),
        "elevated": bool(data.get("elevated")),
    }
