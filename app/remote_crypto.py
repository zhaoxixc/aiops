"""远程协助协议 v3 传输加密工具（标准库实现，Python 与 PowerShell 协助端共用同一信封格式）。

v3 在 v2 配对码 HMAC 签名基础上增加传输机密性：
- 由规范化配对码经 HKDF-SHA256 派生 enc_key / mac_key；
- HMAC-SHA256-CTR 密钥流与 UTF-8 JSON 明文异或得到密文；
- 请求信封：{"v":3,"id":..,"ts":..,"nonce":..,"client_id":..,"ek":..,"box":..,"tag":..}
  其中 box = base64(密文)，
  tag = HMAC-SHA256(mac_key, "itexe-remote-v3\\n" + id + "\\n" + ts + "\\n" + nonce + "\\n" + client_id + "\\n" + ek + "\\n" + box)；
- 响应信封：{"v":3,"id":..,"ek":..,"box":..,"tag":..}
  tag = HMAC-SHA256(mac_key, "itexe-remote-v3-resp\\n" + id + "\\n" + ek + "\\n" + box)；
- 旧版 v2 协助端 / 管理端继续可用：客户端遇到旧协助端自动回退 v2，协助端同时接受 v2 与 v3。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re

V2 = 2
V3 = 3
REQUEST_DOMAIN = "itexe-remote-v3"
RESPONSE_DOMAIN = "itexe-remote-v3-resp"
_SALT = b"itexe-remote-v3"
_ENC_INFO = b"itexe-remote-v3/enc"
_MAC_INFO = b"itexe-remote-v3/mac"
_HEX32 = re.compile(r"^[0-9a-f]{32}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def normalize_code(code: str) -> str:
    return "".join(ch for ch in (code or "") if ch.isalnum()).upper()


def _hmac_sha256(key: bytes, message: bytes) -> bytes:
    return hmac.new(key, message, hashlib.sha256).digest()


def hkdf_sha256(ikm: bytes, salt: bytes, info: bytes, length: int = 32) -> bytes:
    """RFC 5869 HKDF-SHA256（提取 + 扩展）。"""
    prk = _hmac_sha256(salt, ikm)
    out = bytearray()
    block = b""
    counter = 1
    while len(out) < length:
        block = _hmac_sha256(prk, block + info + bytes([counter]))
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def derive_keys(code: str) -> tuple[bytes, bytes]:
    """由规范化配对码派生 (enc_key, mac_key)，各 32 字节。"""
    ikm = normalize_code(code).encode("ascii", "ignore")
    enc_key = hkdf_sha256(ikm, _SALT, _ENC_INFO, 32)
    mac_key = hkdf_sha256(ikm, _SALT, _MAC_INFO, 32)
    return enc_key, mac_key


def _xor_keystream(key: bytes, ek: bytes, data: bytes) -> bytes:
    """HMAC-SHA256-CTR：第 i 块密钥流 = HMAC(key, ek || uint32_be(i))。"""
    if not data:
        return b""
    out = bytearray(data)
    total = len(data)
    pos = 0
    counter = 0
    while pos < total:
        block = hmac.new(key, ek + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        take = min(32, total - pos)
        for index in range(take):
            out[pos + index] ^= block[index]
        pos += take
        counter += 1
    return bytes(out)


def _compact_json(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _tag(mac_key: bytes, domain: str, parts: list[str]) -> str:
    message = "\n".join([domain] + [str(p) for p in parts]).encode("utf-8")
    return hmac.new(mac_key, message, hashlib.sha256).hexdigest()


def seal_request(code: str, req_id: str, ts: int, nonce: str, client_id: str,
                 method: str, params: dict | None, *, ek: bytes | None = None) -> dict:
    """构造 v3 加密请求信封。ek 仅用于测试向量注入随机数。"""
    enc_key, mac_key = derive_keys(code)
    ek_bytes = bytes(ek) if ek is not None else os.urandom(16)
    if len(ek_bytes) != 16:
        raise ValueError("ek 必须为 16 字节")
    body = _compact_json({"method": str(method), "params": params if isinstance(params, dict) else {}})
    cipher = _xor_keystream(enc_key, ek_bytes, body)
    ek_hex = ek_bytes.hex()
    box = base64.b64encode(cipher).decode("ascii")
    header = [str(req_id), str(int(ts)), str(nonce), str(client_id), ek_hex, box]
    return {
        "v": V3, "id": str(req_id), "ts": int(ts), "nonce": str(nonce), "client_id": str(client_id),
        "ek": ek_hex, "box": box, "tag": _tag(mac_key, REQUEST_DOMAIN, header),
    }


def open_request(code: str, envelope: dict) -> dict:
    """校验并解密 v3 请求信封；失败抛出 ValueError（错误信息可直接回传）。"""
    if not isinstance(envelope, dict):
        raise ValueError("请求格式错误")
    req_id = str(envelope.get("id") or "")
    try:
        version = int(envelope.get("v") or 0)
    except (TypeError, ValueError):
        version = 0
    if version != V3:
        raise ValueError("协议版本错误")
    try:
        ts = int(envelope.get("ts"))
    except (TypeError, ValueError):
        raise ValueError("请求时间戳无效")
    nonce = str(envelope.get("nonce") or "").lower()
    client_id = str(envelope.get("client_id") or "").lower()
    ek_hex = str(envelope.get("ek") or "").lower()
    box = str(envelope.get("box") or "")
    tag = str(envelope.get("tag") or "").lower()
    if not _HEX32.match(nonce) or not _HEX32.match(client_id) or not _HEX32.match(ek_hex):
        raise ValueError("请求标识格式错误")
    if not _HEX64.match(tag) or not box:
        raise ValueError("请求签名无效")
    enc_key, mac_key = derive_keys(code)
    expected = _tag(mac_key, REQUEST_DOMAIN, [req_id, str(ts), nonce, client_id, ek_hex, box])
    if not hmac.compare_digest(expected, tag):
        raise ValueError("配对码错误或请求签名无效")
    try:
        cipher = base64.b64decode(box, validate=True)
    except Exception:
        raise ValueError("请求参数格式错误") from None
    plain = _xor_keystream(enc_key, bytes.fromhex(ek_hex), cipher)
    try:
        body = json.loads(plain.decode("utf-8"))
    except Exception:
        raise ValueError("请求参数格式错误") from None
    if not isinstance(body, dict):
        raise ValueError("请求参数格式错误")
    params = body.get("params")
    return {
        "id": req_id, "ts": ts, "nonce": nonce, "client_id": client_id,
        "method": str(body.get("method") or ""), "params": params if isinstance(params, dict) else {},
    }


def seal_response(code: str, req_id: str, resp: dict, *, ek: bytes | None = None) -> dict:
    """构造 v3 加密响应信封。"""
    enc_key, mac_key = derive_keys(code)
    ek_bytes = bytes(ek) if ek is not None else os.urandom(16)
    if len(ek_bytes) != 16:
        raise ValueError("ek 必须为 16 字节")
    cipher = _xor_keystream(enc_key, ek_bytes, _compact_json(resp))
    ek_hex = ek_bytes.hex()
    box = base64.b64encode(cipher).decode("ascii")
    return {
        "v": V3, "id": str(req_id), "ek": ek_hex, "box": box,
        "tag": _tag(mac_key, RESPONSE_DOMAIN, [str(req_id), ek_hex, box]),
    }


def open_response(code: str, envelope: dict, expected_id: str = "") -> dict:
    """校验并解密 v3 响应信封；失败抛出 ValueError。"""
    if not isinstance(envelope, dict):
        raise ValueError("远程端返回了无法解析的内容")
    try:
        version = int(envelope.get("v") or 0)
    except (TypeError, ValueError):
        version = 0
    if version != V3:
        raise ValueError("远程端返回了无法解析的内容")
    req_id = str(envelope.get("id") or "")
    if expected_id and req_id != str(expected_id):
        raise ValueError("远程端响应编号不匹配")
    ek_hex = str(envelope.get("ek") or "").lower()
    box = str(envelope.get("box") or "")
    tag = str(envelope.get("tag") or "").lower()
    if not _HEX32.match(ek_hex) or not _HEX64.match(tag) or not box:
        raise ValueError("远程端响应校验失败")
    enc_key, mac_key = derive_keys(code)
    expected = _tag(mac_key, RESPONSE_DOMAIN, [req_id, ek_hex, box])
    if not hmac.compare_digest(expected, tag):
        raise ValueError("远程端响应签名无效")
    try:
        cipher = base64.b64decode(box, validate=True)
    except Exception:
        raise ValueError("远程端返回了无法解析的内容") from None
    plain = _xor_keystream(enc_key, bytes.fromhex(ek_hex), cipher)
    try:
        resp = json.loads(plain.decode("utf-8"))
    except Exception:
        raise ValueError("远程端返回了无法解析的内容") from None
    if not isinstance(resp, dict):
        raise ValueError("远程端返回格式错误")
    return resp
