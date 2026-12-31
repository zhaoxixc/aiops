"""本机密钥保护：Windows DPAPI 加解密、配置接口脱敏与文本脱敏。"""
from __future__ import annotations

import base64
import ctypes
import re
import sys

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


def redact_text(text: str, extra_secrets: list[str] | None = None) -> str:
    """脱敏日志/错误/报告文本中的 API Key。"""
    out = str(text or "")
    secrets: list[str] = [s for s in (extra_secrets or []) if isinstance(s, str) and len(s) >= 6]
    try:
        from . import state as _state
        cfg = _state.get_config()
        for item in cfg.get("models") or []:
            key = str((item or {}).get("api_key") or "")
            if len(key) >= 6:
                secrets.append(key)
        key = str((cfg.get("llm") or {}).get("api_key") or "")
        if len(key) >= 6:
            secrets.append(key)
    except Exception:  # noqa: BLE001
        pass
    for secret in sorted(set(secrets), key=len, reverse=True):
        out = out.replace(secret, "***")
    out = re.sub(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s\"']+", r"\1***", out)
    out = re.sub(r"\bsk-[A-Za-z0-9_\-]{6,}\b", "sk-***", out)
    return out


def redact_obj(value):
    """递归脱敏对象中的密钥字段，用于导出/诊断。"""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if str(k).lower() in ("api_key", "apikey", "authorization"):
                out[k] = mask_key(str(v or ""))
            else:
                out[k] = redact_obj(v)
        return out
    if isinstance(value, list):
        return [redact_obj(v) for v in value]
    if isinstance(value, str):
        return redact_text(value)
    return value
