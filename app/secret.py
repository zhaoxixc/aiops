"""本机密钥保护：Windows DPAPI 加解密、配置接口脱敏与文本脱敏。"""
from __future__ import annotations

import base64
import ctypes
import re
import sys
import threading
import time

API_KEY_MASK = "********"
_DPAPI_PREFIX = "dpapi:v1:"
_PLAIN_PREFIX = "plain:v1:"


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_available() -> bool:
    return sys.platform == "win32"


def _dpapi_call(protect: bool, data: bytes) -> bytes:
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    buf = ctypes.create_string_buffer(data, len(data))
    in_blob = _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DataBlob()
    func = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    func.argtypes = [ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.c_void_p,
                     ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_DataBlob)]
    func.restype = ctypes.c_int
    if not func(ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)):
        raise OSError(ctypes.get_last_error(), "DPAPI operation failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def protect_text(value: str) -> str:
    """把敏感文本加密为可写入 JSON 的字符串；空值保持为空。"""
    text = str(value or "")
    if not text:
        return ""
    if text.startswith(_DPAPI_PREFIX) or text.startswith(_PLAIN_PREFIX):
        return text
    raw = text.encode("utf-8")
    if _dpapi_available():
        try:
            return _DPAPI_PREFIX + base64.b64encode(_dpapi_call(True, raw)).decode("ascii")
        except Exception:  # noqa: BLE001
            pass
    return _PLAIN_PREFIX + base64.b64encode(raw).decode("ascii")


def unprotect_text(value: str) -> str:
    """读取配置中的敏感文本（兼容历史明文配置）。"""
    text = str(value or "")
    if not text:
        return ""
    if text.startswith(_DPAPI_PREFIX):
        try:
            raw = _dpapi_call(False, base64.b64decode(text[len(_DPAPI_PREFIX):]))
            return raw.decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return ""
    if text.startswith(_PLAIN_PREFIX):
        try:
            return base64.b64decode(text[len(_PLAIN_PREFIX):]).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return ""
    return text


def is_protected(value: str) -> bool:
    text = str(value or "")
    return text.startswith(_DPAPI_PREFIX) or text.startswith(_PLAIN_PREFIX)


def mask_key(value: str) -> str:
    """返回给前端展示的掩码：已保存密钥只显示固定星号，不泄露长度。"""
    return API_KEY_MASK if str(value or "").strip() else ""


_SECRET_CACHE_LOCK = threading.Lock()
_SECRET_CACHE: tuple[float, tuple[str, ...]] | None = None
_SECRET_CACHE_TTL = 2.0


def clear_secret_cache() -> None:
    """配置变更后清空已知密钥缓存（下次脱敏重新读取配置）。"""
    global _SECRET_CACHE
    with _SECRET_CACHE_LOCK:
        _SECRET_CACHE = None


def _known_secrets() -> list[str]:
    """读取配置中已保存的 API Key 列表（2 秒短缓存 + 配置保存时主动失效）。"""
    global _SECRET_CACHE
    now = time.time()
    with _SECRET_CACHE_LOCK:
        if _SECRET_CACHE is not None and now - _SECRET_CACHE[0] < _SECRET_CACHE_TTL:
            return list(_SECRET_CACHE[1])
    found: list[str] = []
    try:
        from . import state as _state
        cfg = _state.get_config()
        for item in cfg.get("models") or []:
            key = str((item or {}).get("api_key") or "")
            if len(key) >= 6:
                found.append(key)
        key = str((cfg.get("llm") or {}).get("api_key") or "")
        if len(key) >= 6:
            found.append(key)
    except Exception:  # noqa: BLE001
        pass
    with _SECRET_CACHE_LOCK:
        _SECRET_CACHE = (now, tuple(sorted(set(found), key=len, reverse=True)))
    return list(sorted(set(found), key=len, reverse=True))


def _redact_with(text: str, known: list[str], extra: list[str] | None = None) -> str:
    out = str(text or "")
    secrets = [s for s in (extra or []) if isinstance(s, str) and len(s) >= 6]
    secrets.extend(known or [])
    for secret in sorted(set(secrets), key=len, reverse=True):
        out = out.replace(secret, "***")
    out = re.sub(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s\"']+", r"\1***", out)
    out = re.sub(r"\bsk-[A-Za-z0-9_\-]{6,}\b", "sk-***", out)
    # JSON / key=value 形态的敏感字段（保留字段名，只遮盖值）
    out = re.sub(
        r"(?i)((?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|secret|password|passwd|pwd|token)\s*[\"']?\s*[:=]\s*[\"']?)([^\s\"',;&]+)",
        r"\1***", out)
    # 本地服务会话令牌、请求头与 URL 查询参数
    out = re.sub(r"(?i)(x-itexe-token\s*[:=]\s*)[^\s\"']+", r"\1***", out)
    out = re.sub(r"(?i)(itexe_web_session=)[^;\s\"']+", r"\1***", out)
    out = re.sub(r"(?i)([?&](?:token|api_key|apikey|access_token|key)=)[^&#\s\"']+", r"\1***", out)
    return out


def redact_text(text: str, extra_secrets: list[str] | None = None) -> str:
    """脱敏日志/错误/报告/操作记录文本中的 API Key、令牌、口令等敏感信息。"""
    return _redact_with(text, _known_secrets(), extra_secrets)


_SECRET_KEYS = ("api_key", "apikey", "api-key", "authorization", "token", "access_token",
                "refresh_token", "client_secret", "password", "passwd", "secret")


def _redact_record_with(record: dict, known: list[str], skip_keys: tuple[str, ...]) -> dict:
    out = {}
    for key, value in (record or {}).items():
        name = str(key)
        if name.lower() in _SECRET_KEYS:
            text = str(value or "")
            out[key] = mask_key(text) if text else ""
        elif name in skip_keys:
            out[key] = value
        elif isinstance(value, dict):
            out[key] = _redact_record_with(value, known, ())
        elif isinstance(value, list):
            out[key] = [_redact_record_with(v, known, ()) if isinstance(v, dict)
                        else (_redact_with(v, known) if isinstance(v, str) else v) for v in value]
        elif isinstance(value, str):
            out[key] = _redact_with(value, known)
        else:
            out[key] = value
    return out


def redact_record(record: dict, *, skip_keys: tuple[str, ...] = ("time", "event")) -> dict:
    """对日志/审计记录做递归脱敏：敏感字段名直接掩码，其余字符串做文本脱敏。"""
    return _redact_record_with(record, _known_secrets(), skip_keys)


def _redact_obj_with(value, known: list[str]):
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if str(k).lower() in _SECRET_KEYS:
                out[k] = mask_key(str(v or ""))
            else:
                out[k] = _redact_obj_with(v, known)
        return out
    if isinstance(value, list):
        return [_redact_obj_with(v, known) for v in value]
    if isinstance(value, str):
        return _redact_with(value, known)
    return value


def redact_obj(value):
    """递归脱敏对象中的密钥字段，用于导出/诊断。"""
    return _redact_obj_with(value, _known_secrets())
