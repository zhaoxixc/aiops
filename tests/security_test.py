"""安全增强回归：远程 v3 传输加密与旧版回退 / 本地 HTTP 安全加固 / 敏感信息脱敏。

覆盖：
- app/remote_crypto.py：HKDF-SHA256 派生、HMAC-SHA256-CTR 加解密、请求/响应信封固定向量、
  篡改密文/标签/外层字段被拒绝；
- Python 协助端 AgentCore：v3 客户端正常连接、审计记录 transport=v3、原始 v3 重放被拒绝、
  旧 v2 请求仍被新协助端接受；
- 旧 v2 协助端兼容：客户端探测 v3 被拒后自动回退 v2、后续请求直接 v2、审计记录 transport_fallback，
  ITEXE_REMOTE_REQUIRE_V3=1 禁用回退；
- 本地 HTTP 服务：所有响应携带安全响应头（nosniff / DENY / no-referrer / CORP / COOP / Permissions-Policy），
  HTML 页面带 CSP，跨站 Sec-Fetch-Site / 非法 Host / 非法 Origin / 无 token 浏览器请求被拒绝，
  Web token 换取 HttpOnly Cookie 正常，桌面 token 校验正常；
- 敏感信息脱敏：redact_text / redact_record / redact_obj 与审计日志写入脱敏。

用法: python tests/security_test.py
"""
from __future__ import annotations

import http.client
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA_DIR = Path(tempfile.mkdtemp(prefix="itexe_security_"))
os.environ["ITEXE_DATA_DIR"] = str(DATA_DIR)
os.environ["ITEXE_NO_ELEVATE"] = "1"

from app import audit, remote, remote_crypto, secret, state  # noqa: E402
from app.desktop import agent as desktop_agent  # noqa: E402
import server  # noqa: E402

passed = 0
CODE = "TEST-CODE-2677"


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        print(f"  [FAIL] {name} {extra}")
        raise SystemExit(1)


def test_remote_crypto():
    print("== 1. v3 传输加密算法与固定向量 ==")
    enc, mac = remote_crypto.derive_keys(CODE)
    check("HKDF-SHA256 由规范化配对码派生 enc_key / mac_key（固定测试向量）",
          enc.hex() == "793bee6bdcfecd036be7c0b4e93a57b9f7acbb9046df27ae0b02f74e1d78e6f3"
          and mac.hex() == "c6652a1c2f92c33b6423680d4acc415495a808332aa4462752be314464ca27a8",
          enc.hex() + " / " + mac.hex())
    check("配对码规范化忽略分隔符与大小写",
          remote_crypto.derive_keys("test-code-2677") == (enc, mac)
          and remote_crypto.derive_keys("TEST CODE 2677") == (enc, mac))

    rid = "abc123def456"
    ts = 1700000000
    nonce = "0123456789abcdef0123456789abcdef"
    cid = "fedcba9876543210fedcba9876543210"
    env = remote_crypto.seal_request(CODE, rid, ts, nonce, cid, "hello", {"client_name": "PC/测试"},
                                     ek=bytes(range(16)))
    check("v3 请求信封固定向量（v=3 / ek / box / tag）",
          env.get("v") == 3 and env.get("id") == rid and env.get("ts") == ts
          and env.get("nonce") == nonce and env.get("client_id") == cid
          and env.get("ek") == "000102030405060708090a0b0c0d0e0f"
          and env.get("box") == "usrRjRN9GlKANpLV8QwK5SO4YnLQewnqQy7kMAZWTKECbZshDQnseYFAVFeuIHCcIUBCCox2ww=="
          and env.get("tag") == "9e8ff00d647bd5fd0af14bdb0c035132c7c910f668614781d8752dbf53ff9698",
          str(env))
    body = remote_crypto.open_request(CODE, env)
    check("open_request 解密得到 method / params，外层字段一致",
          body.get("method") == "hello" and body.get("params") == {"client_name": "PC/测试"}
          and body.get("id") == rid and body.get("ts") == ts and body.get("client_id") == cid
          and body.get("nonce") == nonce, str(body))

    resp_env = remote_crypto.seal_response(CODE, rid, {"id": rid, "ok": True, "data": {"hostname": "PC", "msg": "测试响应"}},
                                           ek=bytes(range(16, 32)))
    check("v3 响应信封固定向量（v=3 / ek / box / tag）",
          resp_env.get("v") == 3 and resp_env.get("id") == rid
          and resp_env.get("ek") == "101112131415161718191a1b1c1d1e1f"
          and resp_env.get("box") == "0Hlk8oxl3whTZ5Azz14fgDW3n6nEuKT1z1GR0Z7+ukRauS8IOYU2sgetZBjKY/Rqnb0YDkutSUQJ7HZEMJpwPDv+x4O5+xfa41uXQ70="
          and resp_env.get("tag") == "0ba387a655fd2e493ef1c9d7205ec6d2838544333646c8d7e238df66b9b49ce4",
          str(resp_env))
    opened = remote_crypto.open_response(CODE, resp_env, rid)
    check("open_response 解密响应且校验请求编号",
          opened.get("ok") is True and opened.get("data", {}).get("msg") == "测试响应", str(opened))

    bad_cases = []
    for mutate in (
        lambda e: {**e, "box": "A" + e["box"][1:]},
        lambda e: {**e, "tag": "0" * 64},
        lambda e: {**e, "id": "other"},
        lambda e: {**e, "ts": e["ts"] + 1},
        lambda e: {**e, "nonce": "f" * 32},
        lambda e: {**e, "client_id": "0" * 32},
        lambda e: {**e, "ek": "f" * 32},
    ):
        try:
            remote_crypto.open_request(CODE, mutate(env))
            bad_cases.append("accepted")
        except ValueError:
            pass
    try:
        remote_crypto.open_request("WRONG-CODE-9999", env)
        bad_cases.append("wrong-code")
    except ValueError:
        pass
    try:
        remote_crypto.open_response(CODE, resp_env, "different-id")
        bad_cases.append("resp-id")
    except ValueError:
        pass
    for mutate in (lambda e: {**e, "box": "A" + e["box"][1:]}, lambda e: {**e, "tag": "1" * 64}):
        try:
            remote_crypto.open_response(CODE, mutate(resp_env), rid)
            bad_cases.append("resp-tamper")
        except ValueError:
            pass
    check("篡改密文 / 标签 / 外层字段 / 错误配对码 / 错误编号均被拒绝", not bad_cases, str(bad_cases))

    # 大于 32 字节分块的多块密钥流往返（含中文）
    long_params = {"text": "中文内容-" * 500, "lines": [str(i) for i in range(200)]}
    env_long = remote_crypto.seal_request(CODE, rid, ts, nonce, cid, "run_json", long_params)
    long_plain = json.dumps(long_params, ensure_ascii=False, separators=(",", ":"))
    check("多块 HMAC-CTR 加解密往返正确（密文不含明文特征）",
          remote_crypto.open_request(CODE, env_long).get("params") == long_params
          and "中文内容" not in json.dumps(env_long, ensure_ascii=False)
          and len(long_plain) > 1024)

    print("== 1b. v4 AES-256-GCM（CNG / 纯 Python）与固定向量 ==")
    nist_key, nist_iv = bytes(32), bytes(12)
    ct0, tag0 = remote_crypto._aes_gcm_encrypt_python(nist_key, nist_iv, b"", b"")
    ct1, tag1 = remote_crypto._aes_gcm_encrypt_python(nist_key, nist_iv, b"\x00" * 16, b"")
    check("纯 Python AES-256-GCM 通过 NIST SP 800-38D 测试向量",
          tag0.hex() == "530f8afbc74536b9a963b4f1c4cb738b" and ct0 == b""
          and ct1.hex() == "cea7403d4d606b6e074ec5d3baf39d18"
          and tag1.hex() == "d0d1c8a799996bf0265b98b5d48ab919", tag0.hex() + " / " + tag1.hex())
    backend = remote_crypto.aes_gcm_backend()
    sample = "AES-256-GCM 中文负载-" * 60
    c_enc, t_enc = remote_crypto.aes_gcm_encrypt(b"k" * 32, b"n" * 12, sample.encode("utf-8"), b"aad-123")
    c_py, t_py = remote_crypto._aes_gcm_encrypt_python(b"k" * 32, b"n" * 12, sample.encode("utf-8"), b"aad-123")
    check("AES-256-GCM 实现为 CNG（bcrypt）或纯 Python，且加解密往返与标签校验一致",
          backend in ("cng", "python") and c_enc == c_py and t_enc == t_py
          and remote_crypto.aes_gcm_decrypt(b"k" * 32, b"n" * 12, c_enc, t_enc, b"aad-123").decode("utf-8") == sample,
          "backend=" + backend)
    try:
        remote_crypto.aes_gcm_decrypt(b"k" * 32, b"n" * 12, c_enc, bytes([t_enc[0] ^ 1]) + t_enc[1:], b"aad-123")
        tag_bad = "accepted"
    except ValueError:
        tag_bad = ""
    check("AES-256-GCM 篡改认证标签被拒绝", not tag_bad)

    req_key, resp_key = remote_crypto.derive_keys_v4(CODE)
    check("v4 由规范化配对码经 HKDF-SHA256 派生独立请求/响应密钥",
          len(req_key) == 32 and len(resp_key) == 32 and req_key != resp_key
          and remote_crypto.derive_keys_v4("test-code-2677") == (req_key, resp_key), req_key.hex()[:16])
    env4 = remote_crypto.seal_request_v4(CODE, rid, ts, nonce, cid, "hello", {"client_name": "PC/测试"},
                                        iv=bytes(range(12)))
    check("v4 请求信封固定向量（v=4 / iv / box / tag）",
          env4.get("v") == 4 and env4.get("id") == rid and env4.get("ts") == ts
          and env4.get("nonce") == nonce and env4.get("client_id") == cid
          and env4.get("iv") == "000102030405060708090a0b"
          and env4.get("box") == "idz3pZ9O0odDt9xvI8WFF47P2dYNRLZ6O+VFUtAF0mTgh1wxbp3LNOKcByeEuMs1vn6HRDOp+A=="
          and env4.get("tag") == "cf96139dc4ac6f3c3a2982bc9b4e94e3", str(env4))
    body4 = remote_crypto.open_request(CODE, env4)
    check("open_request 自动识别 v4 信封并解密得到 method / params",
          body4.get("method") == "hello" and body4.get("params") == {"client_name": "PC/测试"}
          and body4.get("id") == rid and body4.get("ts") == ts and body4.get("client_id") == cid, str(body4))
    resp4 = remote_crypto.seal_response_v4(CODE, rid, {"ok": True, "data": {"x": "测试"}}, iv=bytes(range(12, 24)))
    check("v4 响应信封固定向量（v=4 / iv / box / tag）",
          resp4.get("v") == 4 and resp4.get("id") == rid
          and resp4.get("iv") == "0c0d0e0f1011121314151617"
          and resp4.get("box") == "eBX+eKP+w5HyfqXsatEqXlecviEJp1veS7rbVNrgxzO8"
          and resp4.get("tag") == "4c3fe635aa1828cdb781bc342e00a7ed", str(resp4))
    opened4 = remote_crypto.open_response(CODE, resp4, rid)
    check("open_response 自动识别 v4 信封并校验请求编号", opened4.get("data", {}).get("x") == "测试")
    bad4 = []
    for mutate in (
        lambda e: {**e, "box": "A" + e["box"][1:]},
        lambda e: {**e, "tag": "0" * 32},
        lambda e: {**e, "iv": "f" * 24},
        lambda e: {**e, "id": "other"},
        lambda e: {**e, "ts": e["ts"] + 1},
        lambda e: {**e, "nonce": "f" * 32},
        lambda e: {**e, "client_id": "0" * 32},
    ):
        try:
            remote_crypto.open_request(CODE, mutate(env4))
            bad4.append("accepted")
        except ValueError:
            pass
    try:
        remote_crypto.open_request("WRONG-CODE-9999", env4)
        bad4.append("wrong-code")
    except ValueError:
        pass
    for mutate in (lambda e: {**e, "box": "A" + e["box"][1:]}, lambda e: {**e, "tag": "1" * 32},
                   lambda e: {**e, "iv": "f" * 24}):
        try:
            remote_crypto.open_response(CODE, mutate(resp4), rid)
            bad4.append("resp-tamper")
        except ValueError:
            pass
    check("v4 篡改密文 / 标签 / IV / 外层字段 / 错误配对码均被拒绝", not bad4, str(bad4))
    long_env4 = remote_crypto.seal_request_v4(CODE, rid, ts, nonce, cid, "run_json", long_params)
    check("v4 多块 AES-GCM 加解密往返正确（密文不含明文特征）",
          remote_crypto.open_request(CODE, long_env4).get("params") == long_params
          and "中文内容" not in json.dumps(long_env4, ensure_ascii=False))


class LegacyAgent(threading.Thread):
    """模拟只支持 v2 的旧协助端：收到 v3 返回版本过旧错误，收到合法 v2 返回成功。"""

    def __init__(self, code):
        super().__init__(daemon=True)
        self.code = code
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.seen: list[int] = []
        self.stop_evt = threading.Event()

    def run(self):
        while not self.stop_evt.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                conn.settimeout(5)
                data = b""
                try:
                    while b"\n" not in data:
                        chunk = conn.recv(65536)
                        if not chunk:
                            break
                        data += chunk
                except OSError:
                    continue
                try:
                    req = json.loads(data.split(b"\n", 1)[0].decode("utf-8"))
                except Exception:  # noqa: BLE001
                    req = {}
                try:
                    ver = int(req.get("v") or 0)
                except (TypeError, ValueError):
                    ver = 0
                self.seen.append(ver)
                rid = str(req.get("id") or "")
                if ver in (3, 4):
                    resp = {"id": rid, "ok": False,
                            "error": "对方管理端版本过旧或不支持安全签名协议，请使用新版管理端"}
                elif ver == 2:
                    expected = remote.sign_request(
                        self.code, rid, str(req.get("method") or ""), int(req.get("ts") or 0),
                        str(req.get("nonce") or ""), str(req.get("client_id") or ""),
                        str(req.get("params_json") or ""))
                    if expected == str(req.get("sig") or "").lower():
                        resp = {"id": rid, "ok": True, "data": {
                            "hostname": "LEGACY-PC", "user": "tester", "elevated": False,
                            "time": "00:00:00", "port": self.port}}
                    else:
                        resp = {"id": rid, "ok": False, "error": "配对码错误或请求签名无效"}
                else:
                    resp = {"id": rid, "ok": False, "error": "请求格式错误"}
                try:
                    conn.sendall((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
                except OSError:
                    pass

    def stop(self):
        self.stop_evt.set()
        try:
            self.sock.close()
        except OSError:
            pass


class V3OnlyAgent(threading.Thread):
    """模拟只支持 v3 的协助端：v4 请求返回旧协议错误，v3 信封可正常加解密。"""

    def __init__(self, code):
        super().__init__(daemon=True)
        self.code = code
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.seen: list[int] = []
        self.stop_evt = threading.Event()

    def run(self):
        while not self.stop_evt.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                conn.settimeout(5)
                data = b""
                try:
                    while b"\n" not in data:
                        chunk = conn.recv(65536)
                        if not chunk:
                            break
                        data += chunk
                except OSError:
                    continue
                try:
                    req = json.loads(data.split(b"\n", 1)[0].decode("utf-8"))
                except Exception:  # noqa: BLE001
                    req = {}
                try:
                    ver = int(req.get("v") or 0)
                except (TypeError, ValueError):
                    ver = 0
                self.seen.append(ver)
                rid = str(req.get("id") or "")
                try:
                    if ver == 4:
                        resp = {"id": rid, "ok": False, "error": "协议版本错误"}
                    elif ver == 3:
                        body = remote_crypto.open_request(self.code, req)
                        resp = remote_crypto.seal_response(self.code, rid, {
                            "id": rid, "ok": True, "json": json.dumps({"v3": True}),
                            "data": {"hostname": "V3-PC", "pair_status": "allowed", "paired": True},
                        })
                    else:
                        resp = {"id": rid, "ok": False, "error": "请求格式错误"}
                except Exception as exc:  # noqa: BLE001
                    resp = {"id": rid, "ok": False, "error": str(exc)}
                try:
                    conn.sendall((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
                except OSError:
                    pass

    def stop(self):
        self.stop_evt.set()
        try:
            self.sock.close()
        except OSError:
            pass


def test_python_agent_v3():
    print("== 2. Python 协助端 v4 加密 / v3 兼容 / v2 兼容 / 防重放 ==")
    remote.clear_transport_cache()
    audit.clear_events()
    core = desktop_agent.AgentCore(port=29131, code=CODE)
    core.elevated = False
    core.ips = ["127.0.0.1"]
    logs = []
    core._log_cb = logs.append
    core.start()
    try:
        port = core.actual_port
        dev = {"host": "127.0.0.1", "port": port, "code": CODE, "id": "dev-py", "name": "Python Agent"}
        info = remote.fetch_info_paired(dev, pair_timeout=10)
        check("v4 客户端与新版 Python 协助端 hello / info 正常，未触发回退",
              info.get("hostname") == core.hostname and remote.peer_protocol(dev) == 4
              and not remote.is_legacy_peer(dev) and remote.transport_label(dev) == "v4", str(info)[:200])
        ping = remote.ping(dev)
        check("v4 ping 正常返回", ping.get("hostname") == core.hostname, str(ping))

        # 原始 v4 请求：响应必须是 v4 信封，且可直接解密
        payload4, rid = remote._build_request_version(4, CODE, "ping", {})
        raw4 = remote._exchange_raw("127.0.0.1", port, payload4, 8.0)
        opened4 = remote_crypto.open_response(CODE, raw4, rid) if raw4.get("v") == 4 else {}
        check("新版 Python 协助端对 v4 请求返回 v4 AES-256-GCM 加密响应（无明文 method/params）",
              raw4.get("v") == 4 and opened4.get("ok") is True and "box" in raw4 and "sig" not in raw4,
              str(raw4)[:200])
        # 同一 nonce 重放被拒绝（明文错误，不泄露密文）
        replay = remote._exchange_raw("127.0.0.1", port, payload4, 8.0)
        check("重放同一 v4 请求被拒绝（nonce 防重放）",
              replay.get("v") != 4 and replay.get("ok") is False and "重复" in (replay.get("error") or ""),
              str(replay)[:200])

        # 原始 v3 请求：响应必须是 v3 信封，且可直接解密（新版协助端继续接受 v3 加密协议）
        payload3, rid3 = remote._build_request_v3(CODE, "ping", {})
        raw3 = remote._exchange_raw("127.0.0.1", port, payload3, 8.0)
        opened = remote_crypto.open_response(CODE, raw3, rid3) if raw3.get("v") == 3 else {}
        check("新版 Python 协助端对 v3 请求返回 v3 加密响应（兼容 v3 加密协议）",
              raw3.get("v") == 3 and opened.get("ok") is True and "box" in raw3 and "sig" not in raw3,
              str(raw3)[:200])

        # 旧 v2 客户端请求仍被新版协助端接受
        payload2 = remote._build_request(CODE, "ping", {})
        raw2 = remote._exchange_raw("127.0.0.1", port, payload2, 8.0)
        check("新版协助端继续兼容 v2 签名请求（POST 配对码 HMAC）",
              raw2.get("ok") is True and raw2.get("v") is None and (raw2.get("data") or {}).get("hostname") == core.hostname,
              str(raw2)[:200])

        # 篡改 v4 密文被拒绝并计入失败
        tampered = json.loads(payload4.decode("utf-8"))
        tampered["nonce"] = "1" * 32
        tampered["tag"] = "0" * 32
        bad = remote._exchange_raw("127.0.0.1", port, (json.dumps(tampered) + "\n").encode("utf-8"), 8.0)
        check("篡改 v4 认证标签被协助端拒绝", bad.get("ok") is False and "签名" in (bad.get("error") or ""), str(bad))

        # 篡改 v3 认证标签被拒绝
        tampered3 = json.loads(payload3.decode("utf-8"))
        tampered3["nonce"] = "2" * 32
        tampered3["tag"] = "0" * 64
        bad3 = remote._exchange_raw("127.0.0.1", port, (json.dumps(tampered3) + "\n").encode("utf-8"), 8.0)
        check("篡改 v3 认证标签被协助端拒绝", bad3.get("ok") is False and "签名" in (bad3.get("error") or ""), str(bad3))

        lines = [json.loads(x) for x in desktop_agent.AGENT_AUDIT_PATH.read_text(encoding="utf-8").splitlines() if x.strip()]
        conn_events = [x for x in lines if x.get("event") == "connected"]
        check("协助端审计记录 transport=v4", bool(conn_events) and any(x.get("transport") == "v4" for x in conn_events),
              str(conn_events[:2]))
        rj = remote.run_json_remote(dev, "1", timeout=20)
        calls = [e for e in audit.query_events(limit=50).get("entries", []) if e.get("event") == "remote_call"]
        check("管理端远程调用审计记录 transport=v4",
              rj == 1 and bool(calls) and all(c.get("transport") == "v4" for c in calls),
              str(calls[:2])[:200])
    finally:
        core.stop()


def test_legacy_fallback():
    print("== 3. v4 -> v3 -> v2 逐级回退 / 设置项与环境变量禁用回退 ==")
    audit.clear_events()
    remote.clear_transport_cache()
    legacy = LegacyAgent(CODE)
    legacy.start()
    dev = {"host": "127.0.0.1", "port": legacy.port, "code": CODE, "id": "dev-old", "name": "Legacy"}
    try:
        p1 = remote.ping(dev)
        check("客户端先发 v4 / v3 均被旧协助端以版本过旧拒绝后自动回退 v2 并成功",
              p1.get("hostname") == "LEGACY-PC" and legacy.seen == [4, 3, 2]
              and remote.is_legacy_peer(dev) and remote.transport_label(dev) == "v2",
              f"seen={legacy.seen} ping={p1}")
        p2 = remote.ping(dev)
        check("回退后再次请求直接使用 v2（不再发送 v4/v3 探测）",
              p2.get("hostname") == "LEGACY-PC" and legacy.seen == [4, 3, 2, 2], f"seen={legacy.seen}")
        ev = audit.query_events(limit=50)
        entries = ev.get("entries") or []
        fallback = [e for e in entries if e.get("event") == "transport_fallback"]
        check("审计记录逐级 transport_fallback（v4→v3 与 v3→v2）",
              len(fallback) == 2
              and {f.get("from_protocol") + ">" + f.get("to_protocol") for f in fallback} == {"v4>v3", "v3>v2"},
              str(fallback))
        remote.clear_transport_cache()
        os.environ["ITEXE_REMOTE_REQUIRE_V3"] = "1"
        try:
            blocked = False
            try:
                remote.ping(dev)
            except remote.RemoteError as exc:
                blocked = exc.kind == "protocol" and "v3" in str(exc) and "已禁用回退" in str(exc)
            check("ITEXE_REMOTE_REQUIRE_V3=1 时禁用回退并报 v3/v4 协议错误（不再发送 v2）",
                  blocked and legacy.seen[-1] == 3 and legacy.seen[-2] == 4, f"seen={legacy.seen}")
        finally:
            os.environ.pop("ITEXE_REMOTE_REQUIRE_V3", None)

        # 设置项（config.json → remote.allow_legacy_v2=false）同样禁用回退 v2
        state.update_config({"remote": {"allow_legacy_v2": False}})
        remote.clear_transport_cache()
        blocked_cfg = False
        try:
            remote.ping(dev)
        except remote.RemoteError as exc:
            blocked_cfg = exc.kind == "protocol" and "已禁用回退" in str(exc)
        cfg_saved = (state.get_config().get("remote") or {}).get("allow_legacy_v2") is False
        check("设置项 remote.allow_legacy_v2=false 禁用回退 v2（保存在 config.json）",
              blocked_cfg and cfg_saved, f"blocked={blocked_cfg} saved={cfg_saved}")
        state.update_config({"remote": {"allow_legacy_v2": True}})
        check("设置项可重新开启回退 v2", remote.allow_legacy_v2() is True)
    finally:
        legacy.stop()
        state.update_config({"remote": {"allow_legacy_v2": True}})

    # 只支持 v3 的协助端：v4 被拒后回退 v3 加密传输并缓存 v3
    audit.clear_events()
    remote.clear_transport_cache()
    v3agent = V3OnlyAgent(CODE)
    v3agent.start()
    dev3 = {"host": "127.0.0.1", "port": v3agent.port, "code": CODE, "id": "dev-v3", "name": "V3"}
    try:
        r1 = remote.rpc(dev3, "run_json", {"script": "x"}, timeout=5)
        check("v4 协助端不支持时回退 v3 加密传输并缓存 v3（非 legacy）",
              json.loads(r1.get("json") or "{}").get("v3") is True and v3agent.seen == [4, 3]
              and remote.peer_protocol(dev3) == 3 and remote.transport_label(dev3) == "v3"
              and not remote.is_legacy_peer(dev3), f"seen={v3agent.seen} r={r1}")
        r2 = remote.rpc(dev3, "run_json", {"script": "x"}, timeout=5)
        check("缓存 v3 后再次请求直接使用 v3 加密信封", v3agent.seen == [4, 3, 3] and bool(r2.get("json")),
              f"seen={v3agent.seen}")
        entries = audit.query_events(limit=50).get("entries") or []
        calls3 = [e for e in entries if e.get("event") == "remote_call"]
        fb3 = [e for e in entries if e.get("event") == "transport_fallback"]
        check("审计记录 v4→v3 回退事件与 transport=v3 调用",
              len(fb3) == 1 and fb3[0].get("from_protocol") == "v4" and fb3[0].get("to_protocol") == "v3"
              and len(calls3) >= 2 and all(c.get("transport") == "v3" for c in calls3),
              str(fb3[:1]) + " calls=" + str(len(calls3)))
    finally:
        v3agent.stop()


def _http_call(port, method, path, *, headers=None, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        hdrs = dict(headers or {})
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=payload, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}, raw
    finally:
        conn.close()


def test_http_hardening():
    print("== 4. 本地 HTTP 服务安全响应头与跨站 / token 校验 ==")
    web_token = "b" * 32
    httpd = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    httpd.desktop_token = ""
    httpd.web_token = web_token
    port = httpd.server_port
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    try:
        st, hdrs, raw = _http_call(port, "GET", "/api/status")
        check("JSON 响应携带统一安全响应头（nosniff / DENY / no-referrer / CORP / COOP / Permissions-Policy）",
              st == 200 and hdrs.get("x-content-type-options") == "nosniff"
              and hdrs.get("x-frame-options") == "DENY"
              and hdrs.get("referrer-policy") == "no-referrer"
              and hdrs.get("cross-origin-resource-policy") == "same-origin"
              and hdrs.get("cross-origin-opener-policy") == "same-origin"
              and "camera=()" in hdrs.get("permissions-policy", "")
              and hdrs.get("cache-control") == "no-store", str(hdrs))

        st, hdrs, raw = _http_call(port, "GET", "/api/status", headers={"Sec-Fetch-Site": "cross-site"})
        check("Sec-Fetch-Site: cross-site 的浏览器跨站请求被 403 拒绝", st == 403 and b"Cross-site" in raw, str(st))

        st, hdrs, raw = _http_call(port, "GET", "/api/status", headers={"Origin": "http://evil.example"})
        check("带非法 Origin 的请求被 403 拒绝（Web token 模式）", st == 403, str(st))

        st, hdrs, raw = _http_call(port, "GET", "/api/status", headers={"Host": "evil.example"})
        check("Host 头不是本机监听地址被 403 拒绝（防 DNS rebinding）", st == 403, str(st))

        browser_headers = {"Sec-Fetch-Mode": "cors", "Sec-Fetch-Site": "same-origin"}
        st, hdrs, raw = _http_call(port, "GET", "/api/status", headers=browser_headers)
        check("浏览器请求缺少会话凭据被 403 拒绝", st == 403, str(st))

        st, hdrs, raw = _http_call(port, "GET", "/api/status", headers={
            **browser_headers, "X-ITEXE-Token": web_token, "Origin": f"http://127.0.0.1:{port}"})
        check("携带正确 X-ITEXE-Token 与同源 Origin 的请求通过", st == 200, str(st))

        st, hdrs, raw = _http_call(port, "GET", "/?token=" + web_token)
        html = raw.decode("utf-8", "replace")
        csp = hdrs.get("content-security-policy", "")
        check("Web 首页注入 token meta、返回 HttpOnly SameSite=Strict Cookie 与严格 CSP + 安全响应头",
              st == 200 and f'<meta name="itexe-web-token" content="{web_token}">' in html
              and "HttpOnly" in hdrs.get("set-cookie", "") and "SameSite=Strict" in hdrs.get("set-cookie", "")
              and "script-src 'self'" in csp and "frame-src 'none'" in csp
              and hdrs.get("x-content-type-options") == "nosniff" and hdrs.get("x-frame-options") == "DENY",
              str(hdrs))
        cookie = hdrs.get("set-cookie", "").split(";", 1)[0]
        st, hdrs, raw = _http_call(port, "GET", "/api/status", headers={
            **browser_headers, "Cookie": cookie, "Origin": f"http://127.0.0.1:{port}"})
        check("使用换取的会话 Cookie 可访问本地接口", st == 200, str(st))
        st, hdrs, raw = _http_call(port, "POST", "/api/ui-state", body={"x": 1}, headers={
            **browser_headers, "Cookie": cookie, "Origin": "http://evil.example"})
        check("携带非法 Origin 的跨站 POST 被拒绝", st == 403, str(st))
        st, hdrs, raw = _http_call(port, "GET", "/", headers={"Host": "localhost:%d" % port})
        check("Host 为 localhost 时被允许（同端口）", st == 200, str(st))
    finally:
        httpd.shutdown()
        httpd.server_close()

    # 桌面模式 token：只接受 127.0.0.1 Host 与 X-ITEXE-Token，且拒绝 Origin 不匹配
    desktop_token = "c" * 40
    httpd2 = server.ReusableThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    httpd2.desktop_token = desktop_token
    httpd2.web_token = ""
    port2 = httpd2.server_port
    th2 = threading.Thread(target=httpd2.serve_forever, daemon=True)
    th2.start()
    try:
        good_host = f"127.0.0.1:{port2}"
        st, hdrs, raw = _http_call(port2, "GET", "/api/status", headers={"X-ITEXE-Token": desktop_token})
        check("桌面模式：正确 X-ITEXE-Token + 127.0.0.1 Host 通过并带安全响应头",
              st == 200 and hdrs.get("x-content-type-options") == "nosniff", str(st))
        st, hdrs, raw = _http_call(port2, "GET", "/api/status", headers={"X-ITEXE-Token": "x" * 40})
        check("桌面模式：错误 token 被 403 拒绝", st == 403, str(st))
        st, hdrs, raw = _http_call(port2, "GET", "/api/status",
                                   headers={"X-ITEXE-Token": desktop_token, "Origin": "http://127.0.0.1:9"})
        check("桌面模式：Origin 与 Host 不一致被 403 拒绝", st == 403, str(st))
        st, hdrs, raw = _http_call(port2, "GET", "/api/status",
                                   headers={"X-ITEXE-Token": desktop_token, "Host": f"localhost:{port2}"})
        check("桌面模式：Host 不是 127.0.0.1 被 403 拒绝", st == 403, str(st))
        st, hdrs, raw = _http_call(port2, "GET", "/api/status", headers={
            "X-ITEXE-Token": desktop_token, "Origin": f"http://{good_host}",
            "Sec-Fetch-Site": "cross-site"})
        check("桌面模式：跨站 Sec-Fetch-Site 仍被 403 拒绝", st == 403, str(st))
    finally:
        httpd2.shutdown()
        httpd2.server_close()


def test_redaction():
    print("== 5. 敏感信息脱敏（文本 / 对象 / 记录 / 审计日志） ==")
    raw_text = ("Authorization: Bearer secretBearer123 api_key=sk-plain-ABCDEF123456 "
                "password=hunter2? token=abc123456789&x=1 X-ITEXE-Token: desktopTokenXYZ "
                "itexe_web_session=webCookieXYZ https://127.0.0.1/?token=urlToken123 "
                "sk-abcdefghijklmnop")
    out = secret.redact_text(raw_text)
    leaked = [s for s in ("secretBearer123", "sk-plain-ABCDEF123456", "hunter2", "abc123456789",
                          "desktopTokenXYZ", "webCookieXYZ", "urlToken123", "sk-abcdefghijklmnop") if s in out]
    check("redact_text 遮盖 Bearer / api_key / password / 查询与请求头 / Cookie / sk- 形式的密钥",
          not leaked and "api_key=***" in out and "Authorization: Bearer ***" in out
          and "itexe_web_session=***" in out and "?token=***" in out, out + " leaked=" + str(leaked))

    obj = {"api_key": "sk-real", "nested": {"token": "tok-123", "note": "password=ppp999"}, "list": [{"secret": "s1"}]}
    red = secret.redact_obj(obj)
    check("redact_obj 递归掩码密钥字段并脱敏字符串",
          red["api_key"] == "********" and red["nested"]["token"] == "********"
          and "ppp999" not in red["nested"]["note"] and red["list"][0]["secret"] == "********", str(red))

    rec = secret.redact_record({"time": "2026-01-01 00:00:00", "event": "remote_call",
                                "error": "token=abc999", "api_key": "sk-should-hide",
                                "nested": {"password": "pw1", "x": "Authorization: Bearer bbb"}})
    check("redact_record 保留 time/event，脱敏其他字符串与敏感字段",
          rec["time"] == "2026-01-01 00:00:00" and rec["event"] == "remote_call"
          and "abc999" not in rec["error"] and rec["api_key"] == "********"
          and rec["nested"]["password"] == "********" and "bbb" not in rec["nested"]["x"], str(rec))

    audit.clear_events()
    audit.log_event("remote_call", device_id="dev-sec", error="Authorization: Bearer leakMe123456",
                    summary="token=leakSummary789 api_key=leakKey000111", extra_note="password=leakPass222")
    audit.log_event("remote_call", device_id="dev-sec", api_key="sk-leak-key-123456")
    log_text = audit.AUDIT_PATH.read_text(encoding="utf-8")
    leaked_log = [s for s in ("leakMe123456", "leakSummary789", "leakKey000111", "leakPass222", "sk-leak-key-123456")
                  if s in log_text]
    check("审计日志写入前统一脱敏（不在磁盘残留密钥 / 口令 / 令牌）", not leaked_log, log_text[:400])
    page = audit.query_events(limit=10)
    check("审计读取返回脱敏后的记录且字段保留",
          page.get("total") == 2 and all("***" in (e.get("error") or "") or e.get("api_key") == "********"
                                         for e in page.get("entries", [])), str(page)[:300])


def main():
    try:
        test_remote_crypto()
        test_python_agent_v3()
        test_legacy_fallback()
        test_http_hardening()
        test_redaction()
        print(f"\n安全增强测试全部通过：{passed} 项检查")
    finally:
        if not os.environ.get("ITEXE_KEEP_TEST_DATA"):
            shutil.rmtree(DATA_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
