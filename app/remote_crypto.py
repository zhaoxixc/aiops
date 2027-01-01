"""远程协助协议 v3 / v4 传输加密工具（Python 与 PowerShell 协助端共用同一信封格式）。

v3（兼容保留）在 v2 配对码 HMAC 签名基础上增加传输机密性：
- 由规范化配对码经 HKDF-SHA256 派生 enc_key / mac_key；
- HMAC-SHA256-CTR 密钥流与 UTF-8 JSON 明文异或得到密文；
- 请求信封：{"v":3,"id":..,"ts":..,"nonce":..,"client_id":..,"ek":..,"box":..,"tag":..}
  其中 box = base64(密文)，
  tag = HMAC-SHA256(mac_key, "itexe-remote-v3\\n" + id + "\\n" + ts + "\\n" + nonce + "\\n" + client_id + "\\n" + ek + "\\n" + box)；
- 响应信封：{"v":3,"id":..,"ek":..,"box":..,"tag":..}
  tag = HMAC-SHA256(mac_key, "itexe-remote-v3-resp\\n" + id + "\\n" + ek + "\\n" + box)；

v4（首选）：Windows CNG / BCrypt 的 AES-256-GCM（非 Windows 或 CNG 不可用时回退纯 Python AES-GCM 实现）：
- 由规范化配对码经 HKDF-SHA256 分别派生请求方向密钥与响应方向密钥（salt = "itexe-remote-v4"）；
- 12 字节随机 IV，16 字节认证标签，AAD 绑定信封头字段（请求：id/ts/nonce/client_id；响应：id）；
- 请求信封：{"v":4,"id":..,"ts":..,"nonce":..,"client_id":..,"iv":<24 hex>,"box":base64(密文),"tag":<32 hex>}；
- 响应信封：{"v":4,"id":..,"iv":<24 hex>,"box":base64(密文),"tag":<32 hex>}；
- 旧版 v3 / v2 协助端与管理端继续可用：客户端按 v4 -> v3 -> v2 逐级回退，协助端同时接受 v2 / v3 / v4。
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import json
import os
import re
import sys

V2 = 2
V3 = 3
V4 = 4
REQUEST_DOMAIN = "itexe-remote-v3"
RESPONSE_DOMAIN = "itexe-remote-v3-resp"
_SALT = b"itexe-remote-v3"
_ENC_INFO = b"itexe-remote-v3/enc"
_MAC_INFO = b"itexe-remote-v3/mac"
REQUEST_DOMAIN_V4 = "itexe-remote-v4"
RESPONSE_DOMAIN_V4 = "itexe-remote-v4-resp"
_SALT_V4 = b"itexe-remote-v4"
_REQ_INFO_V4 = b"itexe-remote-v4/request"
_RESP_INFO_V4 = b"itexe-remote-v4/response"
_HEX24 = re.compile(r"^[0-9a-f]{24}$")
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
    if version == V4:
        body = _open_request_v4(code, envelope)
        return {
            "id": body["id"], "ts": body["ts"], "nonce": body["nonce"], "client_id": body["client_id"],
            "method": body["method"], "params": body["params"], "version": V4,
        }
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
        "version": V3,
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
    if version == V4:
        return _open_response_v4(code, envelope, expected_id)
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


# ============================================================ v4：AES-256-GCM
def derive_keys_v4(code: str) -> tuple[bytes, bytes]:
    """由规范化配对码派生 v4 请求/响应方向密钥 (req_key, resp_key)，各 32 字节。"""
    ikm = normalize_code(code).encode("ascii", "ignore")
    req_key = hkdf_sha256(ikm, _SALT_V4, _REQ_INFO_V4, 32)
    resp_key = hkdf_sha256(ikm, _SALT_V4, _RESP_INFO_V4, 32)
    return req_key, resp_key


def _aad_request_v4(req_id: str, ts: int, nonce: str, client_id: str) -> bytes:
    return "\n".join([REQUEST_DOMAIN_V4, str(req_id), str(int(ts)), str(nonce), str(client_id)]).encode("utf-8")


def _aad_response_v4(req_id: str) -> bytes:
    return "\n".join([RESPONSE_DOMAIN_V4, str(req_id)]).encode("utf-8")


# ---------------------------------------------------------------- 纯 Python AES-256-GCM（非 Windows / CNG 不可用时的兜底）
def _gmul(a: int, b: int) -> int:
    p = 0
    for _ in range(8):
        if b & 1:
            p ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1B
        b >>= 1
    return p


def _make_aes_sbox() -> bytes:
    box = []
    for x in range(256):
        inv = 0
        if x:
            for y in range(1, 256):
                if _gmul(x, y) == 1:
                    inv = y
                    break
        b = inv
        rot = lambda v, n: ((v << n) | (v >> (8 - n))) & 0xFF
        box.append(b ^ rot(b, 1) ^ rot(b, 2) ^ rot(b, 3) ^ rot(b, 4) ^ 0x63)
    return bytes(box)


_SBOX = _make_aes_sbox()


def _xtime(a: int) -> int:
    return ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else (a << 1) & 0xFF


def _aes256_expand_key(key: bytes) -> list[list[int]]:
    if len(key) != 32:
        raise ValueError("AES-256 密钥必须为 32 字节")
    w = [list(key[i:i + 4]) for i in range(0, 32, 4)]
    rcon = 1
    for i in range(8, 60):
        temp = list(w[i - 1])
        if i % 8 == 0:
            temp = temp[1:] + temp[:1]
            temp = [_SBOX[b] for b in temp]
            temp[0] ^= rcon
            rcon = _xtime(rcon)
        elif i % 8 == 4:
            temp = [_SBOX[b] for b in temp]
        w.append([w[i - 8][j] ^ temp[j] for j in range(4)])
    rounds: list[list[int]] = []
    for r in range(15):
        rk: list[int] = []
        for j in range(4):
            rk.extend(w[r * 4 + j])
        rounds.append(rk)
    return rounds


def _aes256_encrypt_block(round_keys: list[list[int]], block: bytes) -> bytes:
    s = [block[i] ^ round_keys[0][i] for i in range(16)]
    for r in range(1, 15):
        s = [_SBOX[b] for b in s]
        s = [s[0], s[5], s[10], s[15],
             s[4], s[9], s[14], s[3],
             s[8], s[13], s[2], s[7],
             s[12], s[1], s[6], s[11]]
        if r < 14:
            for c in range(4):
                i = c * 4
                a0, a1, a2, a3 = s[i], s[i + 1], s[i + 2], s[i + 3]
                s[i] = _xtime(a0) ^ (_xtime(a1) ^ a1) ^ a2 ^ a3
                s[i + 1] = a0 ^ _xtime(a1) ^ (_xtime(a2) ^ a2) ^ a3
                s[i + 2] = a0 ^ a1 ^ _xtime(a2) ^ (_xtime(a3) ^ a3)
                s[i + 3] = (_xtime(a0) ^ a0) ^ a1 ^ a2 ^ _xtime(a3)
        rk = round_keys[r]
        s = [s[i] ^ rk[i] for i in range(16)]
    return bytes(s)


def _gf128_mul(x: int, y: int) -> int:
    z = 0
    v = y
    for i in range(128):
        if (x >> (127 - i)) & 1:
            z ^= v
        if v & 1:
            v = (v >> 1) ^ 0xE1000000000000000000000000000000
        else:
            v >>= 1
    return z


def _ghash(h: int, data: bytes) -> int:
    y = 0
    for i in range(0, len(data), 16):
        block = data[i:i + 16].ljust(16, b"\x00")
        y = _gf128_mul(y ^ int.from_bytes(block, "big"), h)
    return y


def _inc32(counter: int) -> int:
    return (counter & ~0xFFFFFFFF) | ((counter + 1) & 0xFFFFFFFF)


def _gctr(round_keys: list[list[int]], icb: int, data: bytes) -> bytes:
    if not data:
        return b""
    out = bytearray()
    cb = icb
    for i in range(0, len(data), 16):
        stream = _aes256_encrypt_block(round_keys, cb.to_bytes(16, "big"))
        chunk = data[i:i + 16]
        out.extend(bytes(a ^ b for a, b in zip(chunk, stream)))
        cb = _inc32(cb)
    return bytes(out)


def _aes_gcm_encrypt_python(key: bytes, nonce: bytes, plaintext: bytes, aad: bytes) -> tuple[bytes, bytes]:
    rk = _aes256_expand_key(key)
    h = int.from_bytes(_aes256_encrypt_block(rk, b"\x00" * 16), "big")
    j0 = nonce + b"\x00\x00\x00\x01"
    ct = _gctr(rk, _inc32(int.from_bytes(j0, "big")), plaintext)
    pad_aad = (16 - len(aad) % 16) % 16
    pad_ct = (16 - len(ct) % 16) % 16
    length_block = (len(aad) * 8).to_bytes(8, "big") + (len(ct) * 8).to_bytes(8, "big")
    s = _ghash(h, aad + b"\x00" * pad_aad + ct + b"\x00" * pad_ct + length_block)
    tag = bytes(a ^ b for a, b in zip(_aes256_encrypt_block(rk, j0), s.to_bytes(16, "big")))
    return ct, tag


def _aes_gcm_decrypt_python(key: bytes, nonce: bytes, ciphertext: bytes, tag: bytes, aad: bytes) -> bytes:
    rk = _aes256_expand_key(key)
    h = int.from_bytes(_aes256_encrypt_block(rk, b"\x00" * 16), "big")
    j0 = nonce + b"\x00\x00\x00\x01"
    pad_aad = (16 - len(aad) % 16) % 16
    pad_ct = (16 - len(ciphertext) % 16) % 16
    length_block = (len(aad) * 8).to_bytes(8, "big") + (len(ciphertext) * 8).to_bytes(8, "big")
    s = _ghash(h, aad + b"\x00" * pad_aad + ciphertext + b"\x00" * pad_ct + length_block)
    expect = bytes(a ^ b for a, b in zip(_aes256_encrypt_block(rk, j0), s.to_bytes(16, "big")))
    if not hmac.compare_digest(expect, tag):
        raise ValueError("认证标签校验失败")
    return _gctr(rk, _inc32(int.from_bytes(j0, "big")), ciphertext)


# ---------------------------------------------------------------- Windows CNG / BCrypt AES-GCM
class _BCRYPT_AUTH_INFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("dwInfoVersion", ctypes.c_uint32),
        ("pbNonce", ctypes.c_void_p),
        ("cbNonce", ctypes.c_uint32),
        ("pbAuthData", ctypes.c_void_p),
        ("cbAuthData", ctypes.c_uint32),
        ("pbTag", ctypes.c_void_p),
        ("cbTag", ctypes.c_uint32),
        ("pbMacContext", ctypes.c_void_p),
        ("cbMacContext", ctypes.c_uint32),
        ("cbAAD", ctypes.c_uint32),
        ("cbData", ctypes.c_uint64),
        ("dwFlags", ctypes.c_uint32),
    ]


_CNG_LOCK = None
_CNG_STATE: dict | None = None
_CNG_FAILED = False


def _cng_forced_off() -> bool:
    return str(os.environ.get("ITEXE_AES_GCM_PURE") or "").strip().lower() in ("1", "true", "yes", "on")


def _cng_init() -> dict | None:
    global _CNG_LOCK, _CNG_STATE, _CNG_FAILED
    if _cng_forced_off() or sys.platform != "win32":
        return None
    if _CNG_STATE is not None:
        return _CNG_STATE
    if _CNG_FAILED:
        return None
    import threading
    if _CNG_LOCK is None:
        _CNG_LOCK = threading.Lock()
    with _CNG_LOCK:
        if _CNG_STATE is not None:
            return _CNG_STATE
        if _CNG_FAILED:
            return None
        try:
            bcrypt = ctypes.WinDLL("bcrypt", use_last_error=True)
            bcrypt.BCryptOpenAlgorithmProvider.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_wchar_p,
                                                           ctypes.c_wchar_p, ctypes.c_uint32]
            bcrypt.BCryptOpenAlgorithmProvider.restype = ctypes.c_int32
            bcrypt.BCryptSetProperty.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p,
                                                 ctypes.c_uint32, ctypes.c_uint32]
            bcrypt.BCryptSetProperty.restype = ctypes.c_int32
            bcrypt.BCryptGetProperty.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p,
                                                 ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_uint32]
            bcrypt.BCryptGetProperty.restype = ctypes.c_int32
            bcrypt.BCryptGenerateSymmetricKey.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                                          ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
                                                          ctypes.c_uint32, ctypes.c_uint32]
            bcrypt.BCryptGenerateSymmetricKey.restype = ctypes.c_int32
            for name in ("BCryptEncrypt", "BCryptDecrypt"):
                fn = getattr(bcrypt, name)
                fn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p,
                               ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32,
                               ctypes.POINTER(ctypes.c_uint32), ctypes.c_uint32]
                fn.restype = ctypes.c_int32
            bcrypt.BCryptDestroyKey.argtypes = [ctypes.c_void_p]
            bcrypt.BCryptDestroyKey.restype = ctypes.c_int32
            bcrypt.BCryptCloseAlgorithmProvider.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            bcrypt.BCryptCloseAlgorithmProvider.restype = ctypes.c_int32
            h_alg = ctypes.c_void_p()
            status = bcrypt.BCryptOpenAlgorithmProvider(ctypes.byref(h_alg), "AES", None, 0)
            if status != 0 or not h_alg.value:
                raise OSError("BCryptOpenAlgorithmProvider failed: 0x%08x" % (status & 0xFFFFFFFF))
            mode = ctypes.create_unicode_buffer("ChainingModeGCM")
            status = bcrypt.BCryptSetProperty(h_alg, "ChainingMode", ctypes.cast(mode, ctypes.c_void_p),
                                              ctypes.sizeof(mode), 0)
            if status != 0:
                bcrypt.BCryptCloseAlgorithmProvider(h_alg, 0)
                raise OSError("BCryptSetProperty(GCM) failed: 0x%08x" % (status & 0xFFFFFFFF))
            obj_len = ctypes.c_uint32(0)
            written = ctypes.c_uint32(0)
            status = bcrypt.BCryptGetProperty(h_alg, "ObjectLength", ctypes.byref(obj_len), 4,
                                              ctypes.byref(written), 0)
            if status != 0 or obj_len.value <= 0:
                bcrypt.BCryptCloseAlgorithmProvider(h_alg, 0)
                raise OSError("BCryptGetProperty(ObjectLength) failed")
            _CNG_STATE = {"bcrypt": bcrypt, "h_alg": h_alg, "obj_len": int(obj_len.value)}
            return _CNG_STATE
        except Exception:  # noqa: BLE001
            _CNG_FAILED = True
            return None


def _cng_gcm(encrypt: bool, key: bytes, nonce: bytes, data: bytes, aad: bytes, tag: bytes) -> tuple[bytes, bytes]:
    state = _cng_init()
    if state is None:
        raise OSError("CNG unavailable")
    bcrypt = state["bcrypt"]
    h_key = ctypes.c_void_p()
    key_obj = ctypes.create_string_buffer(state["obj_len"])
    status = bcrypt.BCryptGenerateSymmetricKey(state["h_alg"], ctypes.byref(h_key), key_obj, state["obj_len"],
                                               key, len(key), 0)
    if status != 0 or not h_key.value:
        raise OSError("BCryptGenerateSymmetricKey failed: 0x%08x" % (status & 0xFFFFFFFF))
    try:
        nonce_buf = ctypes.create_string_buffer(nonce, len(nonce))
        aad_buf = ctypes.create_string_buffer(aad, len(aad)) if aad else None
        tag_buf = ctypes.create_string_buffer(tag, 16) if not encrypt else ctypes.create_string_buffer(16)
        in_buf = ctypes.create_string_buffer(data, len(data)) if data else None
        out_buf = ctypes.create_string_buffer(max(1, len(data)))
        info = _BCRYPT_AUTH_INFO()
        info.cbSize = ctypes.sizeof(_BCRYPT_AUTH_INFO)
        info.dwInfoVersion = 1
        info.pbNonce = ctypes.cast(nonce_buf, ctypes.c_void_p)
        info.cbNonce = len(nonce)
        info.pbAuthData = ctypes.cast(aad_buf, ctypes.c_void_p) if aad_buf is not None else None
        info.cbAuthData = len(aad)
        info.pbTag = ctypes.cast(tag_buf, ctypes.c_void_p)
        info.cbTag = 16
        info.pbMacContext = None
        info.cbMacContext = 0
        info.cbAAD = 0
        info.cbData = 0
        info.dwFlags = 0
        result = ctypes.c_uint32(0)
        fn = bcrypt.BCryptEncrypt if encrypt else bcrypt.BCryptDecrypt
        status = fn(h_key, ctypes.cast(in_buf, ctypes.c_void_p) if in_buf is not None else None, len(data),
                    ctypes.cast(ctypes.byref(info), ctypes.c_void_p), None, 0,
                    ctypes.cast(out_buf, ctypes.c_void_p), len(data), ctypes.byref(result), 0)
        if status != 0:
            if not encrypt:
                raise ValueError("认证标签校验失败")
            raise OSError("AES-GCM 加密失败: 0x%08x" % (status & 0xFFFFFFFF))
        out = out_buf.raw[:result.value]
        if encrypt:
            return out, tag_buf.raw[:16]
        return out, tag
    finally:
        try:
            bcrypt.BCryptDestroyKey(h_key)
        except Exception:  # noqa: BLE001
            pass


def aes_gcm_backend() -> str:
    """当前生效的 AES-256-GCM 实现：cng（Windows BCrypt）或 python（纯 Python 兜底）。"""
    return "cng" if _cng_init() is not None else "python"


def aes_gcm_encrypt(key: bytes, nonce: bytes, plaintext: bytes, aad: bytes = b"") -> tuple[bytes, bytes]:
    """AES-256-GCM 加密，返回 (ciphertext, tag16)。优先使用 Windows CNG / BCrypt，失败时回退纯 Python。"""
    if len(key) != 32:
        raise ValueError("AES-256-GCM 密钥必须为 32 字节")
    if len(nonce) != 12:
        raise ValueError("AES-256-GCM nonce 必须为 12 字节")
    if _cng_init() is not None:
        try:
            return _cng_gcm(True, key, nonce, plaintext, aad, b"")
        except ValueError:
            raise
        except Exception:  # noqa: BLE001
            pass
    return _aes_gcm_encrypt_python(key, nonce, plaintext, aad)


def aes_gcm_decrypt(key: bytes, nonce: bytes, ciphertext: bytes, tag: bytes, aad: bytes = b"") -> bytes:
    """AES-256-GCM 解密并校验 16 字节标签；失败抛出 ValueError。"""
    if len(key) != 32:
        raise ValueError("AES-256-GCM 密钥必须为 32 字节")
    if len(nonce) != 12:
        raise ValueError("AES-256-GCM nonce 必须为 12 字节")
    if len(tag) != 16:
        raise ValueError("认证标签长度错误")
    if _cng_init() is not None:
        try:
            return _cng_gcm(False, key, nonce, ciphertext, aad, tag)[0]
        except ValueError:
            raise
        except Exception:  # noqa: BLE001
            pass
    return _aes_gcm_decrypt_python(key, nonce, ciphertext, tag, aad)


def seal_request_v4(code: str, req_id: str, ts: int, nonce: str, client_id: str,
                    method: str, params: dict | None, *, iv: bytes | None = None) -> dict:
    """构造 v4 AES-256-GCM 加密请求信封。iv 仅用于固定测试向量注入随机数。"""
    req_key, _resp_key = derive_keys_v4(code)
    iv_bytes = bytes(iv) if iv is not None else os.urandom(12)
    if len(iv_bytes) != 12:
        raise ValueError("iv 必须为 12 字节")
    body = _compact_json({"method": str(method), "params": params if isinstance(params, dict) else {}})
    aad = _aad_request_v4(req_id, ts, nonce, client_id)
    cipher, tag = aes_gcm_encrypt(req_key, iv_bytes, body, aad)
    return {
        "v": V4, "id": str(req_id), "ts": int(ts), "nonce": str(nonce), "client_id": str(client_id),
        "iv": iv_bytes.hex(), "box": base64.b64encode(cipher).decode("ascii"), "tag": tag.hex(),
    }


def _open_request_v4(code: str, envelope: dict) -> dict:
    req_id = str(envelope.get("id") or "")
    try:
        ts = int(envelope.get("ts"))
    except (TypeError, ValueError):
        raise ValueError("请求时间戳无效") from None
    nonce = str(envelope.get("nonce") or "").lower()
    client_id = str(envelope.get("client_id") or "").lower()
    iv_hex = str(envelope.get("iv") or "").lower()
    box = str(envelope.get("box") or "")
    tag_hex = str(envelope.get("tag") or "").lower()
    if not _HEX32.match(nonce) or not _HEX32.match(client_id) or not _HEX24.match(iv_hex):
        raise ValueError("请求标识格式错误")
    if not _HEX32.match(tag_hex) or not box:
        raise ValueError("请求签名无效")
    req_key, _resp_key = derive_keys_v4(code)
    try:
        cipher = base64.b64decode(box, validate=True)
    except Exception:
        raise ValueError("请求参数格式错误") from None
    try:
        plain = aes_gcm_decrypt(req_key, bytes.fromhex(iv_hex), cipher, bytes.fromhex(tag_hex),
                                _aad_request_v4(req_id, ts, nonce, client_id))
    except ValueError:
        raise ValueError("配对码错误或请求签名无效") from None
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


def seal_response_v4(code: str, req_id: str, resp: dict, *, iv: bytes | None = None) -> dict:
    """构造 v4 AES-256-GCM 加密响应信封。"""
    _req_key, resp_key = derive_keys_v4(code)
    iv_bytes = bytes(iv) if iv is not None else os.urandom(12)
    if len(iv_bytes) != 12:
        raise ValueError("iv 必须为 12 字节")
    cipher, tag = aes_gcm_encrypt(resp_key, iv_bytes, _compact_json(resp), _aad_response_v4(req_id))
    return {
        "v": V4, "id": str(req_id), "iv": iv_bytes.hex(),
        "box": base64.b64encode(cipher).decode("ascii"), "tag": tag.hex(),
    }


def _open_response_v4(code: str, envelope: dict, expected_id: str = "") -> dict:
    req_id = str(envelope.get("id") or "")
    if expected_id and req_id != str(expected_id):
        raise ValueError("远程端响应编号不匹配")
    iv_hex = str(envelope.get("iv") or "").lower()
    box = str(envelope.get("box") or "")
    tag_hex = str(envelope.get("tag") or "").lower()
    if not _HEX24.match(iv_hex) or not _HEX32.match(tag_hex) or not box:
        raise ValueError("远程端响应校验失败")
    _req_key, resp_key = derive_keys_v4(code)
    try:
        cipher = base64.b64decode(box, validate=True)
    except Exception:
        raise ValueError("远程端返回了无法解析的内容") from None
    try:
        plain = aes_gcm_decrypt(resp_key, bytes.fromhex(iv_hex), cipher, bytes.fromhex(tag_hex),
                                _aad_response_v4(req_id))
    except ValueError:
        raise ValueError("远程端响应签名无效") from None
    try:
        resp = json.loads(plain.decode("utf-8"))
    except Exception:
        raise ValueError("远程端返回了无法解析的内容") from None
    if not isinstance(resp, dict):
        raise ValueError("远程端返回格式错误")
    return resp
