#!/usr/bin/env python3
"""Windows AI助手 —— 本地服务入口（Python 标准库实现，零第三方依赖）。

用法:
    python server.py                # 启动并自动打开浏览器 http://127.0.0.1:8765
    python server.py --no-browser   # 不自动打开浏览器
    python server.py --port 8800    # 指定端口
"""
from __future__ import annotations

import argparse
import base64
import hmac
import json
import mimetypes
import os
import platform
import re
import shutil
import socket
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app import __version__, audit, checks, data_backup, devices, fixes, maintenance, notes, probes, quick_tools, remote, secret, ssh_terminal, state
from app import search as global_search  # noqa: E402 # noqa: E402
from app.ps_runner import is_admin, run_script, set_active_device, set_cancel_event  # noqa: E402
from app.util import (DATA_DIR, FROZEN, WEB_DIR, clear_recovery_notes, get_recovery_notes,  # noqa: E402
                      load_json, local_ipv4, save_json, truncate)

MAX_BODY = 32 * 1024 * 1024  # 允许粘贴几 MB 的截图
SSH_UPLOAD_MAX_BYTES = 20 * 1024 * 1024  # Web 端经 base64 上传到 SSH 主机的单次总大小上限


def _safe_upload_name(name: str) -> str:
    """从浏览器上传的文件名中取出安全的基名（去掉路径与非法字符）。"""
    base = str(name or "").replace("\\", "/").split("/")[-1].strip()
    base = re.sub(r'[\x00-\x1f<>:"|?*]+', "_", base).strip(" .")
    return base[:180] or "upload.bin"
UI_STATE_PATH = DATA_DIR / "ui_state.json"
WEB_TOKEN_PATH = DATA_DIR / "web_token"
_UI_STATE_LOCK = threading.Lock()
_CHAT_LOCK = threading.Lock()
_CHAT_ACTIVE: dict[str, threading.Event] = {}
_CHAT_LATEST = {"id": ""}
_COMMAND_LOCK = threading.Lock()
_COMMAND_ACTIVE: dict[str, threading.Event] = {}
_COMMAND_LATEST = {"id": ""}
_SSH_AI_LOCK = threading.Lock()
_SSH_AI_ACTIVE: dict[str, threading.Event] = {}
_SSH_AI_BY_SESSION: dict[str, str] = {}
_SSH_AI_LATEST = {"id": ""}

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
}

# 本地 API 与页面统一安全响应头（防 MIME 嗅探 / 防嵌入 / 不泄露 Referer / 限制浏览器特性）
SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Frame-Options", "DENY"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
    ("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
)
HTML_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "connect-src 'self'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = f"Windows-AI-Assistant/{__version__}"

    def handle_one_request(self):
        try:
            super().handle_one_request()
        finally:
            # A persistent HTTP connection must not retain the last uploaded file.
            self._body_cache = None

    def parse_request(self):
        if not super().parse_request():
            return False
        # 浏览器跨站请求一律拒绝（本地服务只服务本机同源页面 / 原生宿主）
        if str(self.headers.get("Sec-Fetch-Site") or "").strip().lower() == "cross-site":
            self.close_connection = True
            self.send_error(403, "Cross-site request blocked")
            return False
        token = getattr(self.server, "desktop_token", "")
        if token:
            host = f"127.0.0.1:{self.server.server_port}"
            origin = self.headers.get("Origin")
            supplied = self.headers.get("X-ITEXE-Token", "")
            if (self.headers.get("Host") != host or (origin and origin != f"http://{host}")
                    or not hmac.compare_digest(supplied.encode("utf-8"), token.encode("utf-8"))):
                self.close_connection = True
                self.send_error(403, "Desktop session required")
                return False
            return True
        web_token = getattr(self.server, "web_token", "")
        if web_token and not self._web_token_ok(web_token):
            self.close_connection = True
            self.send_error(403, "Web session required")
            return False
        return True

    def _web_token_ok(self, web_token: str) -> bool:
        """Web 模式保护：校验 Host/Origin；浏览器请求必须携带会话 Cookie 或 X-ITEXE-Token。"""
        port = self.server.server_port
        host_header = str(self.headers.get("Host") or "")
        allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if host_header not in allowed_hosts:
            return False
        origin = str(self.headers.get("Origin") or "").strip()
        if origin:
            if origin not in {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}:
                return False
            # 同源 Origin 必须与 Host 一致，避免 DNS rebinding / 跨站请求
            if origin.split("://", 1)[-1] != host_header:
                return False
        referer = str(self.headers.get("Referer") or "").strip()
        if referer and origin:
            try:
                ref_host = urlparse(referer).netloc
            except Exception:  # noqa: BLE001
                ref_host = ""
            if ref_host and ref_host != host_header:
                return False
        supplied = str(self.headers.get("X-ITEXE-Token") or "")
        if supplied and hmac.compare_digest(supplied.encode("utf-8"), web_token.encode("utf-8")):
            return True
        cookie = str(self.headers.get("Cookie") or "")
        for part in cookie.split(";"):
            name, sep, value = part.strip().partition("=")
            if sep and name == "itexe_web_session" and hmac.compare_digest(value.encode("utf-8"), web_token.encode("utf-8")):
                return True
        # 浏览器发起的请求（跨站或同站）必须携带有效会话凭据
        is_browser = bool(self.headers.get("Sec-Fetch-Mode") or self.headers.get("Sec-Fetch-Site")
                          or self.headers.get("Origin") or self.headers.get("X-Requested-With") == "fetch")
        if not is_browser:
            # 本机非浏览器客户端（脚本/测试）没有 Origin/Sec-Fetch 头，保持兼容
            return True
        # 首次打开页面：允许带正确 token 查询参数的根路径 GET，用于换取 HttpOnly Cookie
        parsed = urlparse(self.path)
        if self.command == "GET" and parsed.path in ("/", "/index.html"):
            supplied_q = (parse_qs(parsed.query).get("token") or [""])[0]
            if supplied_q and hmac.compare_digest(supplied_q.encode("utf-8"), web_token.encode("utf-8")):
                return True
        return False

    # ------------------------------------------------------------ helpers
    def log_message(self, fmt, *args):  # noqa: A003
        try:
            sys.stdout.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), fmt % args))
            sys.stdout.flush()
        except Exception:
            pass

    def _send_security_headers(self) -> None:
        for name, value in SECURITY_HEADERS:
            self.send_header(name, value)

    def _send_json(self, obj, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, text: str, status: int = 200, content_type: str = "text/plain; charset=utf-8",
                   extra_headers: dict | None = None) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._send_security_headers()
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, data: bytes, content_type: str, filename: str | None = None,
                    extra_headers: dict | None = None) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self._send_security_headers()
        if filename:
            quoted = urllib.parse.quote(filename)
            self.send_header("Content-Disposition", f"attachment; filename=\"download.bin\"; filename*=UTF-8''{quoted}")
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _resolve_device(self, body: dict):
        """根据请求体里的 device_id 解析目标设备。返回 (device_dict_or_None, error)。"""
        did = str(body.get("device_id") or "local").strip() or "local"
        if did == "local":
            return None, None
        dev = devices.get_device(did)
        if not dev:
            return None, "远程设备不存在（可能已被清理），请重新连接后再试"
        return dev, None

    def _read_json(self) -> dict:
        cached = getattr(self, "_body_cache", None)
        if cached is not None:
            return cached
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self._body_cache = {}
            return self._body_cache
        if length > MAX_BODY:
            raise ValueError("请求体过大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw)
            data = data if isinstance(data, dict) else {}
        except Exception:
            data = {}
        self._body_cache = data
        return data

    def _serve_web(self, rel: str) -> None:
        rel = unquote(rel)
        if rel in ("", "/"):
            rel = "index.html"
        rel = rel.lstrip("/")
        target = (WEB_DIR / rel).resolve()
        try:
            target.relative_to(WEB_DIR.resolve())
        except ValueError:
            self._send_json({"ok": False, "error": "forbidden"}, 403)
            return
        if not target.is_file():
            self._send_json({"ok": False, "error": "not found"}, 404)
            return
        data = target.read_bytes()
        ctype = MIME.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        web_token = getattr(self.server, "web_token", "")
        extra_headers = {}
        if web_token and target.suffix.lower() == ".html":
            # 把会话令牌注入页面 meta，前端所有 /api 请求自动带 X-ITEXE-Token 头
            meta_tag = f'\n<meta name="itexe-web-token" content="{web_token}">\n'.encode("utf-8")
            if b"</head>" in data:
                data = data.replace(b"</head>", meta_tag + b"</head>", 1)
            parsed_q = parse_qs(urlparse(self.path).query)
            supplied_q = (parsed_q.get("token") or [""])[0]
            if supplied_q and hmac.compare_digest(supplied_q.encode("utf-8"), web_token.encode("utf-8")):
                extra_headers["Set-Cookie"] = f"itexe_web_session={web_token}; HttpOnly; SameSite=Strict; Path=/"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store" if target.suffix.lower() == ".html" else "no-cache")
        self._send_security_headers()
        for k, v in extra_headers.items():
            self.send_header(k, v)
        if target.suffix.lower() == ".html":
            # 本地页面始终应用严格 CSP；CSP 中 style-src 保留 'unsafe-inline' 兼容主题内联样式
            self.send_header("Content-Security-Policy", HTML_CSP)
        self.end_headers()
        self.wfile.write(data)

    # ------------------------------------------------------------ GET
    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        self._body_cache = None
        try:
            if path == "/api/status":
                self._api_status()
            elif path == "/api/config":
                self._send_json(state.public_config())
            elif path == "/api/checks":
                self._send_json({"modules": checks.CHECK_MODULES})
            elif path == "/api/checks/summary":
                raw_did = (qs.get("device_id") or ["local"])[0].strip() or "local"
                did = state.normalize_device_id(raw_did)
                try:
                    summary = checks.summarize_checks(state.get_report_entries(), did)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": "读取体检摘要失败：%s" % exc}, 500)
                else:
                    self._send_json({"ok": True, **summary})
            elif path == "/api/ui-state":
                with _UI_STATE_LOCK:
                    value = load_json(UI_STATE_PATH, {})
                self._send_json(value if isinstance(value, dict) else {})
            elif path == "/api/maintenance":
                self._send_json({"ok": True, "stats": maintenance.stats(), "policy": maintenance.get_policy()})
            elif path == "/api/recovery":
                self._send_json({"ok": True, "notes": get_recovery_notes()})
            elif path == "/api/chat/history":
                limit = (qs.get("limit") or ["200"])[0]
                # v3.0.54：支持按 device_id 读取各主机独立的 AI 诊断对话历史（缺省 local）
                try:
                    limit_n = int(limit)
                except (TypeError, ValueError):
                    limit_n = 200
                # v3.0.54：按主机返回独立的 AI 诊断对话历史（缺省 local 兼容旧调用）
                # v3.0.58 增补：展示投影缓存 + revision 条件查询（?since=）+ offset 分页
                history_device = state.normalize_device_id((qs.get("device_id") or ["local"])[0])
                try:
                    offset_n = max(0, int((qs.get("offset") or ["0"])[0]))
                except (TypeError, ValueError):
                    offset_n = 0
                since_rev = (qs.get("since") or [""])[0].strip()
                view = (state.get_display_history(limit_n, device_id=history_device) if offset_n <= 0
                        else state.get_display_history(limit_n, device_id=history_device, offset=offset_n))
                if since_rev and since_rev == view.get("revision"):
                    self._send_json({"ok": True, "device_id": history_device, "unchanged": True,
                                     "messages": [], "total": view.get("total", 0), "truncated": False,
                                     "revision": view.get("revision", ""), "offset": offset_n,
                                     "limit": view.get("limit", limit_n), "has_more": False})
                    return
                self._send_json({"ok": True, "device_id": history_device, **view})
            elif path == "/api/report/summary":
                from app import report
                since = (qs.get("since") or [""])[0]
                until = (qs.get("until") or [""])[0]
                summary_scope = (qs.get("scope") or ["all"])[0]
                summary_session = (qs.get("session_id") or [""])[0].strip()
                raw_summary_device = (qs.get("device_id") or [""])[0].strip()
                summary_device = state.normalize_device_id(raw_summary_device) if raw_summary_device else ""
                self._send_json({"ok": True, **report.report_summary(since, until, scope=summary_scope,
                                                                     session_id=summary_session,
                                                                     device_id=summary_device)})
            elif path == "/api/remote/audit":
                limit = (qs.get("limit") or ["100"])[0]
                try:
                    limit_n = int(limit)
                except (TypeError, ValueError):
                    limit_n = 100
                try:
                    offset_n = int((qs.get("offset") or ["0"])[0])
                except (TypeError, ValueError):
                    offset_n = 0
                dev_id = (qs.get("device_id") or [""])[0]
                event = (qs.get("event") or [""])[0]
                since = (qs.get("since") or [""])[0]
                until = (qs.get("until") or [""])[0]
                fmt = (qs.get("format") or [""])[0].lower()
                if fmt in ("json", "csv"):
                    content, ctype, ext = audit.export_events(fmt, dev_id, event, since, until)
                    tag = time.strftime("%Y%m%d_%H%M")
                    self._send_text(content, content_type=ctype,
                                    extra_headers={"Content-Disposition":
                                                   f'attachment; filename="remote_audit_{tag}.{ext}"'})
                    return
                page = audit.query_events(limit_n, dev_id, event, since, until, offset_n)
                self._send_json({"ok": True, **page, "path": audit.audit_path_text(),
                                 "integrity": audit.verify_chain()})
            elif path == "/api/remote/security":
                self._send_json({"ok": True, **remote.security_status()})
            elif path == "/api/remote/audit/anchor":
                self._send_json({"ok": True, "anchors": audit.list_anchors(100),
                                 "status": audit.verify_anchors()})
            elif path == "/api/data/backups":
                self._send_json({"ok": True, **data_backup.list_backups(), "archive": fixes.archive_info()})
            elif path == "/api/data/backup/download":
                name = (qs.get("name") or [""])[0].strip()
                try:
                    target = data_backup.resolve_backup_file(name)
                    self._send_bytes(target.read_bytes(), "application/zip", target.name)
                except FileNotFoundError:
                    self._send_json({"ok": False, "error": "备份文件不存在"}, 404)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, 400)
            elif path == "/api/desktop/init":
                # One local request supplies the native first screen, without pinging devices.
                cfg = state.get_config()
                fix_list = fixes.list_fixes()
                with _UI_STATE_LOCK:
                    prefs = load_json(UI_STATE_PATH, {})
                prefs = prefs if isinstance(prefs, dict) else {}
                device_list = devices.list_devices(ping=False)
                # v3.0.54：首次返回上次选中主机的独立对话历史；设备已不存在时回退本机
                init_device = state.normalize_device_id(prefs.get("active_device"))
                if init_device != "local" and not any(str(d.get("id") or "") == init_device for d in device_list):
                    init_device = "local"
                self._send_json({"status": self._status_data(cfg, fix_list), "config": state.public_config(cfg),
                                 "modules": checks.CHECK_MODULES, "prefs": prefs,
                                 "devices": device_list, "groups": devices.list_groups(),
                                 "fixes": fix_list, "recovery_notes": get_recovery_notes(),
                                 "policy": maintenance.get_policy(),
                                 "check_summary": checks.summarize_checks(state.get_report_entries(), init_device),
                                 "history": state.get_display_history(200, device_id=init_device),
                                 "history_device_id": init_device})
            elif path == "/api/fixes":
                # v3.0.58：返回内容修订号 revision；?since=<revision> 未变化时返回 unchanged=true（空列表），
                # 可选 limit / offset 从最新往前分页；无参数时保持 {"fixes": [...]} 兼容旧调用。
                fix_list = fixes.list_fixes()
                revision = state.fixes_revision()
                total = len(fix_list)
                since_rev = (qs.get("since") or [""])[0].strip()
                if since_rev and since_rev == revision:
                    self._send_json({"ok": True, "unchanged": True, "revision": revision,
                                     "fixes": [], "total": total})
                    return
                limit_raw = (qs.get("limit") or [""])[0].strip()
                offset_raw = (qs.get("offset") or [""])[0].strip()
                if limit_raw or offset_raw:
                    try:
                        lim = max(1, min(1000, int(limit_raw or "100")))
                    except (TypeError, ValueError):
                        lim = 100
                    try:
                        off = max(0, int(offset_raw or "0"))
                    except (TypeError, ValueError):
                        off = 0
                    end = max(0, total - off)
                    start = max(0, end - lim)
                    page = fix_list[start:end]
                    self._send_json({"ok": True, "unchanged": False, "revision": revision, "fixes": page,
                                     "total": total, "offset": off, "limit": lim, "has_more": start > 0})
                else:
                    self._send_json({"fixes": fix_list, "revision": revision, "total": total, "unchanged": False})
            elif path.startswith("/api/fixes/"):
                self._api_fix_detail(path)
            elif path == "/api/report":
                self._api_report(qs)
            elif path == "/api/report/filename":
                from app import report
                req_scope = (qs.get("scope") or ["all"])[0]
                req_did = (qs.get("device_id") or [""])[0].strip()
                req_fmt = report.normalize_format((qs.get("format") or ["md"])[0])
                ext = report.report_format_ext(req_fmt)
                if req_scope == "session":
                    host_name, ip_addr = self._session_export_host(req_did)
                    filename = report.session_export_filename(host_name, ip_addr)
                    if ext and ext != ".md" and filename.lower().endswith(".md"):
                        filename = filename[:-3] + ext
                elif req_scope == "current":
                    filename = "排障报告_当前设备_" + time.strftime("%Y%m%d_%H%M") + ext
                else:
                    filename = "排障报告_全部设备_" + time.strftime("%Y%m%d_%H%M") + ext
                self._send_json({"ok": True, "filename": filename, "format": req_fmt})
            elif path == "/api/devices":
                ping = (qs.get("ping") or ["0"])[0] in ("1", "true", "yes")
                self._send_json({"ok": True, "devices": devices.list_devices(ping=ping),
                                 "groups": devices.list_groups()})
            elif path == "/api/remote/script":
                self._api_remote_script(raw=False)
            elif path == "/api/remote/script.ps1":
                self._api_remote_script(raw=True)
            elif path == "/api/ssh/status":
                self._send_json(ssh_terminal.status_info())
            elif path == "/api/ssh/settings":
                self._send_json({"ok": True, "settings": ssh_terminal.get_settings()})
            elif path == "/api/ssh/read":
                self._api_ssh_read(qs)
            elif path == "/api/ssh/transfer/status":
                self._api_ssh_transfer_status(qs)
            elif path == "/api/ssh/transfer/file":
                self._api_ssh_transfer_file(qs)
            elif path == "/api/ssh/transfer/archive":
                self._api_ssh_transfer_archive(qs)
            elif path == "/api/notes":
                self._send_json(notes.list_notes())
            elif path == "/api/notes/search":
                self._api_notes_search(qs)
            elif path == "/api/search":
                q = str((qs.get("q") or [""])[0] or "")
                try:
                    limit_n = int((qs.get("limit") or ["8"])[0])
                except (TypeError, ValueError):
                    limit_n = 8
                self._send_json(global_search.search_all(q, limit_n))
            elif path == "/api/notes/draft":
                rel = str((qs.get("path") or [""])[0] or "")
                if not rel:
                    self._send_json({"ok": False, "error": "缺少笔记路径"}, 400)
                    return
                try:
                    self._send_json(notes.get_draft(rel))
                except FileNotFoundError as exc:
                    self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 404)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": "读取草稿失败：%s" % secret.redact_text(str(exc))}, 500)
            elif path == "/api/notes/history":
                self._api_notes_history(qs)
            elif path == "/api/notes/history/read":
                self._api_notes_history_read(qs)
            elif path == "/api/notes/trash":
                self._send_json(notes.list_trash())
            elif path == "/api/notes/backup":
                try:
                    payload, name = notes.backup_zip()
                    self._send_bytes(payload, "application/zip", name)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": "备份笔记失败：%s" % exc}, 500)
            elif path == "/api/notes/read":
                self._api_notes_read(qs, export=False)
            elif path == "/api/notes/export":
                self._api_notes_read(qs, export=True)
            elif path == "/api/notes/export-html":
                self._api_notes_export_html(qs)
            elif path == "/api/notes/export-markdown":
                self._api_notes_export_markdown(qs)
            elif path == "/api/quick-tools":
                self._send_json({"ok": True, "tools": quick_tools.list_tools()})
            elif path == "/api/meta":
                self._send_json({"version": __version__, "is_admin": is_admin()})
            elif path.startswith("/api/"):
                self._send_json({"ok": False, "error": "接口不存在"}, 404)
            else:
                self._serve_web(path)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._safe_error(500, f"服务器内部错误：{secret.redact_text(str(exc))}")

    def _safe_error(self, status: int, message: str) -> None:
        try:
            self._send_json({"ok": False, "error": secret.redact_text(message)}, status)
        except Exception:
            pass

    def _api_status(self) -> None:
        cfg = state.get_config()
        fix_list = fixes.list_fixes()
        self._send_json(self._status_data(cfg, fix_list))

    @staticmethod
    def _status_data(cfg: dict, fix_list: list) -> dict:
        pending = sum(1 for f in fix_list if f.get("status") == "pending")
        running = sum(1 for f in fix_list if f.get("status") == "running" or f.get("rollback_status") == "running")
        return {
            "ok": True,
            "version": __version__,
            "hostname": socket.gethostname(),
            "local_ip": local_ipv4(),
            "user": os.environ.get("USERNAME") or "",
            "os": platform.platform(),
            "is_admin": is_admin(),
            "model": (cfg.get("llm") or {}).get("model") or "",
            "base_url_configured": bool(((cfg.get("llm") or {}).get("base_url") or "").strip()),
            "pending_count": pending,
            "running_count": running,
            "fixes_total": len(fix_list),
        }

    @staticmethod
    def _session_export_host(device_id: str = "") -> tuple:
        """导出「当前会话」文件名使用的主机名与 IP 地址（本机取本机主机名 / 出站网卡 IP，远程取设备主机名 / 地址）。"""
        did = str(device_id or "").strip()
        host_name = socket.gethostname()
        ip_addr = local_ipv4()
        if did and did != "local":
            record = None
            try:
                record = devices.get_device(did)
            except Exception:  # noqa: BLE001
                record = None
            if isinstance(record, dict):
                info = record.get("info") or {}
                host_name = str(info.get("hostname") or record.get("name") or did)
                ip_addr = str(record.get("host") or ip_addr)
        return host_name, ip_addr

    def _api_report(self, qs: dict) -> None:
        from app import report

        scope = (qs.get("scope") or ["all"])[0]
        since = (qs.get("since") or [""])[0]
        until = (qs.get("until") or [""])[0]
        if scope == "current":
            did = (qs.get("device_id") or [""])[0].strip()
            label_q = (qs.get("device") or [""])[0].strip()
            if did and did != "local":
                device, error = self._resolve_device({"device_id": did})
                if error:
                    self._send_json({"ok": False, "error": error}, 400)
                    return
                label = (device or {}).get("name") or did
            elif did == "local":
                label = "本机"
            else:
                label = label_q or "本机"
            md = report.build_report(scope="current", device=label, device_id=did or None,
                                     since=since, until=until)
        elif scope == "session":
            sid = (qs.get("session_id") or [""])[0].strip()
            raw_did = (qs.get("device_id") or [""])[0].strip()
            did = state.normalize_device_id(raw_did) if raw_did else None
            # v3.0.54：按所选主机的独立会话标识导出「当前会话」，避免混入其他主机的记录
            md = report.build_report(scope="session", since=since, until=until, session_id=sid,
                                     device_id=did)
        else:
            md = report.build_report(since=since, until=until)
        fmt = report.normalize_format((qs.get("format") or ["md"])[0])
        ext = report.report_format_ext(fmt)
        headers = {}
        if qs.get("download"):
            tag = time.strftime("%Y%m%d_%H%M")
            if scope == "session":
                # v3.0.55：导出当前会话文件名格式 AI诊断_主机名_IP地址_年月日时分秒.md（HTML/PDF 换扩展名）
                did = (qs.get("device_id") or [""])[0].strip()
                host_name, ip_addr = self._session_export_host(did)
                filename = report.session_export_filename(host_name, ip_addr)
                if ext and ext != ".md" and filename.lower().endswith(".md"):
                    filename = filename[:-3] + ext
                quoted = urllib.parse.quote(filename)
                headers["Content-Disposition"] = (
                    f"attachment; filename=\"report_{tag}{ext}\"; filename*=UTF-8''{quoted}"
                )
                headers["X-Export-Filename"] = quoted
            else:
                quoted = urllib.parse.quote("排障报告_" + tag + ext)
                headers["Content-Disposition"] = (
                    f"attachment; filename=\"report_{tag}{ext}\"; filename*=UTF-8''{quoted}"
                )
        if fmt == "html":
            html = report.report_to_html(markdown=md)
            self._send_text(html, content_type="text/html; charset=utf-8", extra_headers=headers)
            return
        if fmt == "pdf":
            try:
                html = report.report_to_html(markdown=md)
                pdf_bytes = report.report_pdf_bytes(html)
            except RuntimeError as exc:
                self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 500)
                return
            self._send_bytes(pdf_bytes, "application/pdf", extra_headers=headers)
            return
        self._send_text(secret.redact_text(md), content_type="text/markdown; charset=utf-8", extra_headers=headers)

    # ------------------------------------------------------------ PUT
    def do_PUT(self):  # noqa: N802
        path = urlparse(self.path).path
        self._body_cache = None
        try:
            if path == "/api/config":
                body = self._read_json()
                cfg = state.update_config(body)
                self._send_json({"ok": True, "config": state.public_config(cfg)})
            elif path == "/api/ui-state":
                body = self._read_json()
                with _UI_STATE_LOCK:
                    old = load_json(UI_STATE_PATH, {})
                    value = old if isinstance(old, dict) else {}
                    for key in ("hide_thinking", "large", "left_closed", "right_closed", "check_collapsed"):
                        if isinstance(body.get(key), bool):
                            value[key] = body[key]
                    if isinstance(body.get("active_device"), str):
                        value["active_device"] = body["active_device"][:200]
                    for key in ("left_width", "right_width"):
                        if type(body.get(key)) is int and 210 <= body[key] <= 540:
                            value[key] = body[key]
                    if isinstance(body.get("cmd_history"), list):
                        value["cmd_history"] = [str(x) for x in body["cmd_history"]
                                                if isinstance(x, str) and x.strip()][-50:]
                    if isinstance(body.get("last_report_export"), str):
                        value["last_report_export"] = body["last_report_export"][:500]
                    theme = str(body.get("theme") or "").strip().lower()
                    if theme in ("default", "night", "eye", "ink"):
                        value["theme"] = theme
                    save_json(UI_STATE_PATH, value)
                self._send_json({"ok": True, "state": value})
            else:
                self._send_json({"ok": False, "error": "接口不存在"}, 404)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._safe_error(500, f"服务器内部错误：{secret.redact_text(str(exc))}")

    def do_DELETE(self):  # noqa: N802
        path = urlparse(self.path).path
        self._body_cache = None
        try:
            if path == "/api/fixes/history":
                removed = fixes.clear_history()
                self._send_json({"ok": True, "removed": removed})
            elif path == "/api/remote/audit":
                removed = audit.clear_events()
                self._send_json({"ok": True, "removed": removed})
            elif path.startswith("/api/groups/"):
                gid = unquote(path[len("/api/groups/"):]).strip("/")
                if devices.delete_group(gid):
                    self._send_json({"ok": True})
                else:
                    self._send_json({"ok": False, "error": "分组不存在"}, 404)
            elif path.startswith("/api/devices/"):
                dev_id = unquote(path[len("/api/devices/"):]).strip("/")
                if devices.remove_device(dev_id):
                    state.remove_device_history(dev_id)
                    self._send_json({"ok": True})
                else:
                    self._send_json({"ok": False, "error": "设备不存在"}, 404)
            else:
                self._send_json({"ok": False, "error": "接口不存在"}, 404)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._safe_error(500, f"服务器内部错误：{secret.redact_text(str(exc))}")

    # ------------------------------------------------------------ POST
    def do_POST(self):  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        self._body_cache = None
        try:
            # 先读掉请求体，避免 keep-alive 连接上残留 body 污染下一个请求
            if path != "/api/chat":
                self._read_json()
            if path == "/api/chat":
                self._api_chat()
            elif path == "/api/chat/stop":
                self._api_chat_stop()
            elif path == "/api/attachment/parse":
                self._api_attachment_parse()
            elif path == "/api/chat/reset":
                # 清屏 = 开启新会话：只清空所选主机的对话历史与图片，保留累计的导出报告记录
                body = self._read_json()
                reset_device = state.normalize_device_id(body.get("device_id"))
                with _CHAT_LOCK:
                    busy = bool(_CHAT_ACTIVE)
                if busy:
                    self._send_json({"ok": False, "error": "当前正在排查中，请先停止或等待完成后再开启新会话。"}, 409)
                    return
                state.reset_history(reset_device)
                self._send_json({"ok": True, "report_kept": True, "device_id": reset_device})
            elif path == "/api/report/clear":
                body = self._read_json()
                removed = state.clear_report_entries(
                    str(body.get("device_id") or ""), str(body.get("device") or body.get("device_label") or ""),
                    str(body.get("since") or ""), str(body.get("until") or ""))
                self._send_json({"ok": True, "removed": removed,
                                 "remaining": len(state.get_report_entries())})
            elif path == "/api/recovery/clear":
                clear_recovery_notes()
                self._send_json({"ok": True})
            elif path == "/api/data/backup":
                body = self._read_json()
                try:
                    info = data_backup.create_backup(label=str(body.get("label") or "manual"))
                    self._send_json({"ok": True, "backup": info,
                                     **{k: v for k, v in data_backup.list_backups().items() if k != "dir"}})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": f"创建数据备份失败：{secret.redact_text(str(exc))}"}, 400)
            elif path == "/api/data/restore":
                body = self._read_json()
                if body.get("confirm") is not True:
                    self._send_json({"ok": False, "error": "还原数据备份需要二次确认（confirm=true）"}, 400)
                    return
                try:
                    result = data_backup.restore_backup(str(body.get("name") or ""),
                                                        safety_backup=body.get("safety_backup") is not False)
                    self._send_json({"ok": True, "result": result})
                except FileNotFoundError:
                    self._send_json({"ok": False, "error": "备份文件不存在"}, 404)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": f"还原数据备份失败：{secret.redact_text(str(exc))}"}, 400)
            elif path == "/api/data/restore/preview":
                body = self._read_json()
                try:
                    preview = data_backup.preview_restore(str(body.get("name") or ""))
                    self._send_json({"ok": True, "preview": preview})
                except FileNotFoundError:
                    self._send_json({"ok": False, "error": "备份文件不存在"}, 404)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": f"读取还原差异失败：{secret.redact_text(str(exc))}"}, 400)
            elif path == "/api/data/backups/export":
                body = self._read_json()
                try:
                    info = data_backup.export_backup(str(body.get("name") or ""), str(body.get("target") or ""))
                    self._send_json({"ok": True, "export": info})
                except FileNotFoundError:
                    self._send_json({"ok": False, "error": "备份文件不存在"}, 404)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": f"导出数据备份失败：{secret.redact_text(str(exc))}"}, 400)
            elif path == "/api/data/backup/import":
                body = self._read_json()
                try:
                    info = data_backup.import_backup(str(body.get("source") or ""), str(body.get("label") or "import"))
                    self._send_json({"ok": True, "backup": info,
                                     **{k: v for k, v in data_backup.list_backups().items() if k != "dir"}})
                except FileNotFoundError as exc:
                    self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 404)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": f"导入数据备份失败：{secret.redact_text(str(exc))}"}, 400)
            elif path == "/api/data/backup/upload":
                body = self._read_json()
                try:
                    raw = body.get("data")
                    raw = raw if isinstance(raw, str) else ""
                    if "," in raw[:80] and raw.lstrip().startswith("data:"):
                        raw = raw.split(",", 1)[1]
                    try:
                        blob = base64.b64decode(raw, validate=True)
                    except Exception:  # noqa: BLE001
                        raise ValueError("上传的备份文件内容不是有效的 Base64") from None
                    if len(blob) > 20 * 1024 * 1024:
                        raise ValueError("Web 端上传备份上限 20 MB，较大的备份请使用桌面端「导入备份…」")
                    info = data_backup.import_uploaded_backup(str(body.get("filename") or ""), blob,
                                                              str(body.get("label") or "import"))
                    self._send_json({"ok": True, "backup": info,
                                     **{k: v for k, v in data_backup.list_backups().items() if k != "dir"}})
                except ValueError as exc:
                    self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": f"导入上传的数据备份失败：{secret.redact_text(str(exc))}"}, 400)
            elif path == "/api/data/backups/delete":
                body = self._read_json()
                try:
                    info = data_backup.delete_backup(str(body.get("name") or ""))
                    self._send_json({"ok": True, "deleted": info,
                                     **{k: v for k, v in data_backup.list_backups().items() if k != "dir"}})
                except FileNotFoundError:
                    self._send_json({"ok": False, "error": "备份文件不存在"}, 404)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": f"删除数据备份失败：{secret.redact_text(str(exc))}"}, 400)
            elif path == "/api/remote/security":
                body = self._read_json()
                try:
                    if "allow_legacy_v2" in body:
                        state.update_config({"remote": {"allow_legacy_v2": bool(body.get("allow_legacy_v2"))}})
                        remote.clear_transport_cache()
                    self._send_json({"ok": True, **remote.security_status()})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": "保存远程传输安全设置失败：%s" % secret.redact_text(str(exc))}, 400)
            elif path == "/api/remote/audit/anchor":
                body = self._read_json()
                try:
                    anchor = audit.create_anchor(str(body.get("label") or "manual"))
                    self._send_json({"ok": True, "anchor": anchor, "anchors": audit.list_anchors(100),
                                     "status": audit.verify_anchors()})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": "导出审计锚点失败：%s" % secret.redact_text(str(exc))}, 400)
            elif path == "/api/config/test":
                self._api_config_test()
            elif path == "/api/maintenance/open-data-dir":
                self._read_json()
                try:
                    info = maintenance.open_data_dir()
                    self._send_json({"ok": True, "path": info.get("path") or str(DATA_DIR)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": f"打开数据目录失败：{secret.redact_text(str(exc))}"}, 400)
            elif path == "/api/maintenance/policy":
                body = self._read_json()
                try:
                    self._send_json({"ok": True, "policy": maintenance.save_policy(body)})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": f"保存保留策略失败：{secret.redact_text(str(exc))}"}, 400)
            elif path in ("/api/maintenance/preview", "/api/maintenance/cleanup"):
                body = self._read_json()
                raw_targets = body.get("targets")
                targets = [str(t) for t in raw_targets] if isinstance(raw_targets, list) else None
                keep_days = body.get("keep_days")
                keep_latest = body.get("keep_latest")
                screenshots_days = body.get("screenshots_days")
                screenshots_latest = body.get("screenshots_latest")
                hostinfo_days = body.get("hostinfo_days")
                hostinfo_latest = body.get("hostinfo_latest")
                try:
                    days = int(keep_days) if keep_days is not None else None
                    latest = int(keep_latest) if keep_latest is not None else None
                    shot_days = int(screenshots_days) if screenshots_days is not None else None
                    shot_latest = int(screenshots_latest) if screenshots_latest is not None else None
                    hi_days = int(hostinfo_days) if hostinfo_days is not None else None
                    hi_latest = int(hostinfo_latest) if hostinfo_latest is not None else None
                    if path == "/api/maintenance/preview":
                        result = maintenance.preview_all(targets, days, latest, shot_days, shot_latest,
                                                         hi_days, hi_latest)
                        self._send_json({"ok": True, "preview": result})
                    else:
                        result = maintenance.cleanup_all(targets, days, latest, shot_days, shot_latest,
                                                         hi_days, hi_latest)
                        self._send_json({"ok": True, "result": result})
                except Exception as exc:  # noqa: BLE001
                    label = "生成清理预览失败" if path.endswith("/preview") else "清理失败"
                    self._send_json({"ok": False, "error": f"{label}：{secret.redact_text(str(exc))}"}, 400)
            elif path == "/api/groups":
                body = self._read_json()
                try:
                    group = devices.create_group(str(body.get("name") or ""))
                    self._send_json({"ok": True, "group": group})
                except ValueError as exc:
                    self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
            elif path.startswith("/api/groups/") and path.endswith("/rename"):
                gid = unquote(path[len("/api/groups/"):-len("/rename")]).strip("/")
                body = self._read_json()
                try:
                    group = devices.rename_group(gid, str(body.get("name") or ""))
                except ValueError as exc:
                    self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
                else:
                    if group is None:
                        self._send_json({"ok": False, "error": "分组不存在"}, 404)
                    else:
                        self._send_json({"ok": True, "group": group})
            elif path == "/api/devices":
                self._api_add_device()
            elif path.startswith("/api/devices/") and path.endswith("/group"):
                dev_id = unquote(path[len("/api/devices/"):-len("/group")]).strip("/")
                body = self._read_json()
                try:
                    dev = devices.set_device_group(dev_id, str(body.get("group_id") or ""))
                except ValueError as exc:
                    self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
                else:
                    if dev is None:
                        self._send_json({"ok": False, "error": "设备不存在"}, 404)
                    else:
                        self._send_json({"ok": True, "device": dev})
            elif path.startswith("/api/devices/") and path.endswith("/reconnect"):
                dev_id = unquote(path[len("/api/devices/"):-len("/reconnect")]).strip("/")
                try:
                    dev = devices.reconnect_device(dev_id)
                    self._send_json({"ok": True, "device": dev})
                except remote.RemoteError as exc:
                    self._send_json({"ok": False, "error": secret.redact_text(str(exc)), "kind": exc.kind}, 400)
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
            elif path.startswith("/api/devices/") and path.endswith("/disconnect"):
                dev_id = unquote(path[len("/api/devices/"):-len("/disconnect")]).strip("/")
                dev = devices.set_disconnected(dev_id, True)
                if dev is None:
                    self._send_json({"ok": False, "error": "设备不存在"}, 404)
                else:
                    self._send_json({"ok": True, "device": dev})
            elif path.startswith("/api/checks/") and path.endswith("/run"):
                module_id = path[len("/api/checks/"):-len("/run")]
                if module_id not in {m["id"] for m in checks.CHECK_MODULES}:
                    self._send_json({"ok": False, "error": "未知体检模块"}, 404)
                    return
                body = self._read_json()
                device, derr = self._resolve_device(body)
                if derr:
                    self._send_json({"ok": False, "error": derr}, 400)
                    return
                set_active_device(device)  # None = 本机；远程设备时体检的探测都会发往协助端
                try:
                    result = checks.run_check(module_id)
                finally:
                    set_active_device(None)
                result["device"] = {
                    "id": (device or {}).get("id", "local"),
                    "name": (device or {}).get("name", "本机"),
                    "remote": bool(device),
                }
                state.add_report_entry({"kind": "check", "result": result,
                                        "device": result["device"]["name"],
                                        "device_id": result["device"]["id"],
                                        "session_id": state.get_session_id(result["device"]["id"])})
                self._send_json({"ok": True, "result": result,
                                 "summary_card": checks.check_summary_card(result)})
            elif path == "/api/fixes/history/delete":
                body = self._read_json()
                raw_ids = body.get("ids")
                ids = [str(item) for item in raw_ids] if isinstance(raw_ids, list) else []
                result = fixes.delete_history(ids)
                self._send_json({"ok": True, "removed": result.get("removed", 0), "skipped": result.get("skipped", 0)})
            elif path.startswith("/api/fixes/") and path.endswith("/open-backup"):
                fix_id = unquote(path[len("/api/fixes/"):-len("/open-backup")]).strip("/")
                if not state.get_fix(fix_id):
                    self._send_json({"ok": False, "error": "找不到对应的修改方案"}, 404)
                    return
                try:
                    info = maintenance.open_backup_dir(fix_id)
                    self._send_json({"ok": True, "path": info.get("path") or ""})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
            elif path.startswith("/api/fixes/"):
                self._api_fix_action(path)
            elif path == "/api/command/stop":
                self._api_command_stop()
            elif path == "/api/command":
                self._api_command()
            elif path == "/api/ssh/open":
                self._api_ssh_open()
            elif path == "/api/ssh/clear":
                self._api_ssh_clear()
            elif path == "/api/ssh/open-log-dir":
                self._api_ssh_open_log_dir()
            elif path == "/api/ssh/input":
                self._api_ssh_input()
            elif path == "/api/ssh/resize":
                self._api_ssh_resize()
            elif path == "/api/ssh/close":
                self._api_ssh_close()
            elif path == "/api/ssh/upload":
                self._api_ssh_upload()
            elif path == "/api/ssh/download":
                self._api_ssh_download()
            elif path == "/api/ssh/transfer/cancel":
                self._api_ssh_transfer_cancel()
            elif path == "/api/ssh/transfer/release":
                self._api_ssh_transfer_release()
            elif path == "/api/ssh/transfer/resume":
                self._api_ssh_transfer_resume()
            elif path == "/api/ssh/connections/save":
                self._api_ssh_save_connection()
            elif path == "/api/ssh/connections/delete":
                self._api_ssh_delete_connection()
            elif path == "/api/ssh/groups":
                self._api_ssh_groups()
            elif path == "/api/ssh/settings":
                self._api_ssh_save_settings()
            elif path == "/api/ssh/ai/stream":
                self._api_ssh_ai_stream()
            elif path == "/api/ssh/ai":
                self._api_ssh_ai()
            elif path == "/api/ssh/ai/stop":
                self._api_ssh_ai_stop()
            elif path == "/api/open-url":
                self._api_open_url()
            elif path == "/api/open-path":
                self._api_open_path()
            elif path.startswith("/api/quick-tools/"):
                self._api_quick_tools(path)
            elif path.startswith("/api/notes/"):
                self._api_notes_post(path)
            elif path == "/api/shutdown":
                body = self._read_json()
                if str(body.get("confirm") or "") != "exit":
                    self._send_json({"ok": False, "error": "缺少确认参数"}, 400)
                    return
                self._send_json({"ok": True})
                # 在独立线程中关闭服务（serve_forever 退出后进程结束）
                def _shutdown():
                    try:
                        ssh_terminal.close_all_sessions()
                    except Exception:  # noqa: BLE001
                        pass
                    self.server.shutdown()

                threading.Timer(0.4, _shutdown).start()
            else:
                self._send_json({"ok": False, "error": "接口不存在"}, 404)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._safe_error(500, f"服务器内部错误：{secret.redact_text(str(exc))}")

    def _api_config_test(self) -> None:
        from app import llm

        body = self._read_json()
        cfg = state.get_config()
        incoming = body.get("llm") if isinstance(body.get("llm"), dict) else body
        raw_incoming = incoming if isinstance(incoming, dict) else {}
        model_id = str(body.get("model_id") or raw_incoming.get("id") or "").strip()
        incoming = state.resolve_llm_secret(raw_incoming, model_id)
        cfg["llm"] = state._merge_llm(cfg["llm"], incoming)  # noqa: SLF001
        try:
            reply = llm.test_connection(cfg)
            self._send_json({"ok": True, "reply": reply})
        except llm.LLMError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))})
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": "测试失败：" + secret.redact_text(str(exc))})

    def _api_add_device(self) -> None:
        """添加/更新一台远程设备：{host, port?, code, name?}，先通过协助端 info 验证配对码。"""
        body = self._read_json()
        raw_host = str(body.get("host") or "").strip()
        raw_host = re.sub(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", "", raw_host).strip("/")
        if "/" in raw_host:
            raw_host = raw_host.split("/", 1)[0]
        port = body.get("port")
        try:
            port = int(port) if port not in (None, "") else 0
        except (TypeError, ValueError):
            port = 0
        # 允许 "IP:端口" 直接填在地址栏（无 IPv6 场景）
        if ":" in raw_host and raw_host.count(":") == 1:
            h, p = raw_host.rsplit(":", 1)
            if p.isdigit():
                raw_host, port = h.strip(), int(p)
        if not port:
            port = 28765
        code = str(body.get("code") or "").strip()
        name = str(body.get("name") or "").strip()
        if not raw_host:
            self._send_json({"ok": False, "error": "请填写连接地址（对方电脑的 IP:端口）"}, 400)
            return
        if not re.match(r"^[A-Za-z0-9.\-]{1,253}$", raw_host):
            self._send_json({"ok": False, "error": "连接地址格式不正确（应为 IP 或主机名，如 172.16.64.58）"}, 400)
            return
        if not (0 < port < 65536):
            self._send_json({"ok": False, "error": "端口号无效（应为 1-65535）"}, 400)
            return
        if not code:
            self._send_json({"ok": False, "error": "请填写对方协助端窗口里显示的配对码"}, 400)
            return
        group_id = body.get("group_id")
        try:
            dev = devices.add_device(raw_host, port, code, name,
                                     group_id=None if group_id is None else str(group_id))
            self._send_json({"ok": True, "device": dev})
        except remote.RemoteError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": f"连接失败：{secret.redact_text(str(exc))}"}, 400)

    def _api_remote_script(self, raw: bool) -> None:
        """下载协助端脚本：raw=True 返回 .ps1（带 BOM）；否则返回 zip 包（含启动 cmd + ps1 + 说明）。"""
        from app import agent_bundle

        try:
            if raw:
                self._send_bytes(agent_bundle.build_ps1_bytes(), "application/octet-stream",
                                 filename="pc_remote_agent.ps1")
            else:
                self._send_bytes(agent_bundle.build_agent_zip(), "application/zip",
                                 filename="Windows AI助手-协助脚本.zip")
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": f"协助脚本缺失：{secret.redact_text(str(exc))}"}, 500)

    def _api_fix_detail(self, path: str) -> None:
        # GET /api/fixes/<id>：返回方案详情与执行前快照文件清单
        parts = path.strip("/").split("/")
        if len(parts) != 3 or parts[0] != "api" or parts[1] != "fixes":
            self._send_json({"ok": False, "error": "接口不存在"}, 404)
            return
        fix_id = unquote(parts[2]).strip()
        fix = state.get_fix(fix_id)
        if not fix:
            self._send_json({"ok": False, "error": "找不到对应的修改方案"}, 404)
            return
        self._send_json({"ok": True, "fix": fix, "backup": fixes.backup_info(fix_id)})

    def _api_fix_action(self, path: str) -> None:
        # /api/fixes/<id>/<action>
        parts = path.strip("/").split("/")
        if len(parts) != 4 or parts[0] != "api" or parts[1] != "fixes":
            self._send_json({"ok": False, "error": "接口不存在"}, 404)
            return
        fix_id, action = parts[2], parts[3]
        if action == "approve":
            body = self._read_json()
            ok, payload = fixes.approve_fix(fix_id, force=body.get("force") is True)
        elif action == "skip":
            ok, payload = fixes.skip_fix(fix_id)
        elif action == "rollback":
            ok, payload = fixes.rollback_fix(fix_id)
        else:
            self._send_json({"ok": False, "error": "未知操作"}, 404)
            return
        if ok:
            self._send_json({"ok": True, "fix": payload})
        else:
            error = {"ok": False, "error": str(payload)}
            if isinstance(payload, dict):
                error.update(payload)
                error["ok"] = False
            self._send_json(error, 400)

    def _api_command_stop(self) -> None:
        body = self._read_json()
        request_id = str(body.get("request_id") or "").strip()
        stopped = 0
        with _COMMAND_LOCK:
            targets = []
            if request_id:
                if request_id in _COMMAND_ACTIVE:
                    targets = [request_id]
            elif _COMMAND_LATEST["id"] in _COMMAND_ACTIVE:
                targets = [_COMMAND_LATEST["id"]]
            elif _COMMAND_ACTIVE:
                targets = [next(reversed(_COMMAND_ACTIVE))]
            for rid in targets:
                ev = _COMMAND_ACTIVE.get(rid)
                if ev is not None:
                    ev.set()
                    stopped += 1
        self._send_json({"ok": True, "stopped": stopped})

    def _api_command(self) -> None:
        body = self._read_json()
        command = str(body.get("command") or "").strip()
        if not command:
            self._send_json({"ok": False, "error": "命令为空"}, 400)
            return
        if len(command) > 4000:
            self._send_json({"ok": False, "error": "命令过长（限 4000 字符）"}, 400)
            return
        device, derr = self._resolve_device(body)
        if derr:
            self._send_json({"ok": False, "error": derr}, 400)
            return
        risk = fixes.lint_commands(command)
        force = bool(body.get("force"))
        if risk and not force:
            self._send_json({"ok": False, "error": "高风险命令需要确认：" + "；".join(risk),
                             "risk": risk, "requires_confirm": True}, 400)
            return
        elevate = bool(body.get("elevate"))
        request_id = str(body.get("request_id") or uuid.uuid4().hex).strip()[:64]
        cancel_event = threading.Event()
        with _COMMAND_LOCK:
            _COMMAND_ACTIVE[request_id] = cancel_event
            _COMMAND_LATEST["id"] = request_id
        set_active_device(device)
        set_cancel_event(cancel_event.is_set)
        try:
            res = run_script(command, timeout=90, elevate=elevate)
        finally:
            set_cancel_event(None)
            set_active_device(None)
            with _COMMAND_LOCK:
                if _COMMAND_ACTIVE.get(request_id) is cancel_event:
                    _COMMAND_ACTIVE.pop(request_id, None)
        self._send_json({
            "ok": True,
            "request_id": request_id,
            "exit_code": res.get("exit_code"),
            "stdout": truncate(res.get("stdout") or "", 20000),
            "stderr": truncate(res.get("stderr") or "", 4000),
            "timed_out": bool(res.get("timed_out")),
            "cancelled": bool(res.get("cancelled")),
            "elevated": bool(res.get("elevated")),
            "risk": risk,
            "device": {"id": (device or {}).get("id", "local"),
                       "name": (device or {}).get("name", "本机"),
                       "remote": bool(device)},
        })

    # ------------------------------------------------------------ 笔记
    def _api_notes_read(self, qs: dict, export: bool = False) -> None:
        rel = str((qs.get("path") or [""])[0] or "")
        if not rel:
            self._send_json({"ok": False, "error": "缺少笔记路径"}, 400)
            return
        try:
            data = notes.export_note(rel) if export else notes.read_note(rel)
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 404)
        except ValueError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": "读取笔记失败：%s" % exc}, 500)
        else:
            if not export:
                self._send_json(data)
                return
            quoted = urllib.parse.quote(data["name"])
            ascii_name = "note" + (data["ext"] if re.fullmatch(r"\.[A-Za-z0-9]+", data["ext"] or "") else ".txt")
            headers = {
                "Content-Disposition": "attachment; filename=\"%s\"; filename*=UTF-8''%s" % (ascii_name, quoted),
            }
            self._send_text(data["content"], content_type=data["content_type"], extra_headers=headers)

    def _api_notes_export_html(self, qs: dict) -> None:
        """v3.0.40：返回独立 HTML 导出文档（JSON：文件名 + HTML 内容，图片内嵌 data URI）。"""
        rel = str((qs.get("path") or [""])[0] or "")
        if not rel:
            self._send_json({"ok": False, "error": "缺少笔记路径"}, 400)
            return
        try:
            data = notes.export_html_note(rel)
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 404)
        except ValueError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": "导出笔记失败：%s" % exc}, 500)
        else:
            self._send_json(data)

    def _api_notes_search(self, qs: dict) -> None:
        q = str((qs.get("q") or [""])[0] or "")
        tag = str((qs.get("tag") or [""])[0] or "")
        limit = str((qs.get("limit") or [""])[0] or "")
        try:
            self._send_json(notes.search_notes(q, tag, int(limit) if limit else notes.SEARCH_LIMIT))
        except ValueError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": "搜索笔记失败：%s" % exc}, 500)

    def _api_notes_history(self, qs: dict) -> None:
        rel = str((qs.get("path") or [""])[0] or "")
        if not rel:
            self._send_json({"ok": False, "error": "缺少笔记路径"}, 400)
            return
        try:
            self._send_json(notes.history_list(rel))
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 404)
        except ValueError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": "读取版本历史失败：%s" % exc}, 500)

    def _api_notes_history_read(self, qs: dict) -> None:
        rel = str((qs.get("path") or [""])[0] or "")
        vid = str((qs.get("id") or [""])[0] or "")
        if not rel or not vid:
            self._send_json({"ok": False, "error": "缺少笔记路径或版本标识"}, 400)
            return
        try:
            self._send_json(notes.history_read(rel, vid))
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 404)
        except ValueError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": "读取历史版本失败：%s" % exc}, 500)

    def _api_notes_export_markdown(self, qs: dict) -> None:
        rel = str((qs.get("path") or [""])[0] or "")
        if not rel:
            self._send_json({"ok": False, "error": "缺少笔记路径"}, 400)
            return
        try:
            data = notes.export_markdown_note(rel)
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 404)
        except ValueError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": "导出 Markdown 失败：%s" % exc}, 500)
        else:
            self._send_json(data)

    def _api_notes_post(self, path: str) -> None:
        body = self._read_json()
        if path in ("/api/notes/draft", "/api/notes/draft/discard"):
            try:
                if path == "/api/notes/draft":
                    result = notes.save_draft(body.get("path"),
                                              body.get("content") if body.get("content") is not None else "")
                else:
                    result = notes.discard_draft(body.get("path"))
            except FileNotFoundError as exc:
                self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 404)
            except ValueError as exc:
                self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": "保存草稿失败：%s" % secret.redact_text(str(exc))}, 500)
            else:
                self._send_json(result)
            return
        if path == "/api/notes/open-dir":
            try:
                info = notes.open_directory()
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": "打开笔记目录失败：%s" % exc}, 400)
            else:
                self._send_json({"ok": True, "path": info.get("path") or ""})
            return
        try:
            if path == "/api/notes/mkdir":
                result = notes.create_folder(body.get("dir"), body.get("name"))
            elif path == "/api/notes/create":
                result = notes.create_note(body.get("dir"), body.get("name"), body.get("ext") or "",
                                           body.get("content") or "")
            elif path == "/api/notes/save":
                result = notes.save_note(body.get("path"), body.get("content") if body.get("content") is not None else "")
            elif path == "/api/notes/rename":
                result = notes.rename_note(body.get("path"), body.get("new_name"))
            elif path == "/api/notes/delete":
                result = notes.delete_note(body.get("path"))
            elif path == "/api/notes/rename-dir":
                result = notes.rename_folder(body.get("dir"), body.get("new_name"))
            elif path == "/api/notes/delete-dir":
                result = notes.delete_folder(body.get("dir"))
            elif path == "/api/notes/tags":
                result = notes.set_tags(body.get("path"), body.get("tags"))
            elif path == "/api/notes/history/restore":
                result = notes.history_restore(body.get("path"), body.get("id"))
            elif path == "/api/notes/trash/restore":
                result = notes.restore_trash(body.get("id"))
            elif path == "/api/notes/trash/purge":
                result = notes.purge_trash(body.get("id"))
            elif path == "/api/notes/trash/empty":
                result = notes.empty_trash()
            elif path == "/api/notes/import":
                result = notes.import_markdown_text(body.get("dir"), body.get("name"), body.get("content") or "")
            else:
                self._send_json({"ok": False, "error": "接口不存在"}, 404)
                return
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 404)
            return
        except ValueError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
            return
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._send_json({"ok": False, "error": "笔记操作失败：%s" % exc}, 500)
            return
        result["tree"] = notes.list_notes()
        self._send_json(result)

    # ------------------------------------------------------------ 常用工具 / 打开网址
    def _api_open_url(self) -> None:
        body = self._read_json()
        try:
            url = quick_tools.normalize_url(body.get("url"))
        except ValueError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
            return
        if quick_tools._dry_run() or str(os.environ.get("ITEXE_OPEN_URL_DRY_RUN") or "") in ("1", "true", "yes"):
            self._send_json({"ok": True, "url": url, "dry_run": True})
            return
        try:
            webbrowser.open(url)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": "打开网址失败：%s" % exc}, 400)
            return
        self._send_json({"ok": True, "url": url})

    def _api_open_path(self) -> None:
        """打开本机已存在的文件或目录（仅允许真实存在的本地路径，用于 AI 回答内联「打开路径」按钮）。"""
        body = self._read_json()
        raw = str(body.get("path") or "").strip().strip('"')
        if not raw:
            self._send_json({"ok": False, "error": "缺少要打开的路径"}, 400)
            return
        try:
            p = Path(os.path.expandvars(os.path.expanduser(raw))).resolve()
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": "路径无效：%s" % exc}, 400)
            return
        if not p.exists():
            self._send_json({"ok": False, "error": "路径不存在：" + raw}, 404)
            return
        if quick_tools._dry_run() or str(os.environ.get("ITEXE_OPEN_PATH_DRY_RUN") or "") in ("1", "true", "yes"):
            self._send_json({"ok": True, "path": str(p), "dry_run": True})
            return
        try:
            if body.get("reveal") and p.is_file():
                import subprocess
                subprocess.Popen(["explorer.exe", "/select,", str(p)])
            elif os.name == "nt":
                os.startfile(str(p))  # type: ignore[attr-defined]
            else:
                webbrowser.open(p.as_uri())
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": "打开路径失败：%s" % exc}, 400)
            return
        self._send_json({"ok": True, "path": str(p)})

    def _api_quick_tools(self, path: str) -> None:
        body = self._read_json()
        try:
            if path == "/api/quick-tools/add":
                tool = quick_tools.add_tool(body.get("name"), body.get("target"), body.get("kind") or "")
                self._send_json({"ok": True, "tool": tool, "tools": quick_tools.list_tools()})
            elif path == "/api/quick-tools/upload":
                tool = quick_tools.upload_tool(
                    body.get("filename") or body.get("name") or "tool.exe",
                    body.get("data") or body.get("data_url") or body.get("content_base64") or "",
                    body.get("name") or "",
                )
                self._send_json({"ok": True, "tool": tool, "tools": quick_tools.list_tools()})
            elif path == "/api/quick-tools/update":
                tool = quick_tools.update_tool(
                    body.get("id"), body.get("name"), body.get("target"), body.get("kind") or ""
                )
                self._send_json({"ok": True, "tool": tool, "tools": quick_tools.list_tools()})
            elif path == "/api/quick-tools/delete":
                result = quick_tools.delete_tool(body.get("id"))
                self._send_json(result)
            elif path == "/api/quick-tools/reorder":
                tools = quick_tools.reorder_tools(body.get("ids"))
                self._send_json({"ok": True, "tools": tools})
            elif path == "/api/quick-tools/launch":
                result = quick_tools.launch_tool(body.get("id"))
                self._send_json(result)
            else:
                self._send_json({"ok": False, "error": "接口不存在"}, 404)
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 404)
        except (ValueError, RuntimeError) as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._send_json({"ok": False, "error": "常用工具操作失败：%s" % exc}, 500)

    # ------------------------------------------------------------ SSH 终端
    def _api_ssh_clear(self) -> None:
        body = self._read_json()
        sid = str(body.get("id") or "").strip()
        if not sid:
            self._send_json({"ok": False, "error": "缺少 SSH 会话标识"}, 400)
            return
        result = ssh_terminal.clear_session(sid)
        self._send_json(result, 404 if result.get("closed") else 200)

    def _api_ssh_open_log_dir(self) -> None:
        body = self._read_json()
        raw = str(body.get("log_dir") or "").strip()
        if not raw:
            try:
                raw = str(ssh_terminal.get_settings().get("default_log_dir") or "").strip()
            except Exception:  # noqa: BLE001
                raw = ""
        try:
            info = ssh_terminal.open_log_directory(raw)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": "打开日志目录失败：%s" % exc}, 400)
        else:
            self._send_json({"ok": True, "path": info.get("path") or ""})

    def _api_ssh_read(self, qs: dict) -> None:
        """长轮询读取 SSH 终端输出：cursor=0 返回完整屏幕快照与历史，否则返回增量变化。"""
        sid = str((qs.get("id") or [""])[0] or "")
        cursor = str((qs.get("cursor") or ["0"])[0] or "0")
        wait = str((qs.get("wait") or ["1"])[0] or "1")
        if not sid:
            self._send_json({"ok": False, "error": "缺少 SSH 会话标识"}, 400)
            return
        try:
            cursor_n = int(cursor)
        except (TypeError, ValueError):
            cursor_n = 0
        try:
            wait_n = float(wait)
        except (TypeError, ValueError):
            wait_n = 1.0
        try:
            data = ssh_terminal.read_session(sid, cursor=cursor_n, wait=wait_n)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": f"读取 SSH 会话失败：{secret.redact_text(str(exc))}"}, 400)
            return
        status = 404 if not data.get("ok") and data.get("closed") else 200
        self._send_json(data, status)

    def _api_ssh_open(self) -> None:
        body = self._read_json()
        try:
            sess = ssh_terminal.open_session(body)
        except (ValueError, FileNotFoundError) as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
        except RuntimeError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": f"打开 SSH 会话失败：{secret.redact_text(str(exc))}"}, 400)
        else:
            self._send_json({"ok": True, "session": sess.info()})

    def _api_ssh_input(self) -> None:
        body = self._read_json()
        sid = str(body.get("id") or "").strip()
        data = body.get("data")
        if not sid:
            self._send_json({"ok": False, "error": "缺少 SSH 会话标识"}, 400)
            return
        if not isinstance(data, str):
            self._send_json({"ok": False, "error": "输入内容格式错误"}, 400)
            return
        if len(data) > 65536:
            data = data[:65536]
        result = ssh_terminal.send_input(sid, data)
        self._send_json(result, 404 if result.get("closed") else 200)

    def _api_ssh_resize(self) -> None:
        body = self._read_json()
        sid = str(body.get("id") or "").strip()
        if not sid:
            self._send_json({"ok": False, "error": "缺少 SSH 会话标识"}, 400)
            return
        try:
            cols = int(body.get("cols") or 100)
            rows = int(body.get("rows") or 30)
        except (TypeError, ValueError):
            self._send_json({"ok": False, "error": "窗口尺寸参数无效"}, 400)
            return
        result = ssh_terminal.resize_session(sid, cols, rows)
        self._send_json(result, 404 if result.get("closed") else 200)

    def _api_ssh_close(self) -> None:
        body = self._read_json()
        sid = str(body.get("id") or "").strip()
        if not sid:
            self._send_json({"ok": False, "error": "缺少 SSH 会话标识"}, 400)
            return
        self._send_json(ssh_terminal.close_session(sid))

    def _api_ssh_transfer_status(self, qs: dict) -> None:
        tid = str((qs.get("id") or [""])[0] or "").strip()
        if not tid:
            self._send_json({"ok": False, "error": "缺少文件传输任务标识"}, 400)
            return
        try:
            info = ssh_terminal.transfer_info(tid)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 404)
            return
        self._send_json({"ok": True, "transfer": info})

    def _api_ssh_transfer_file(self, qs: dict) -> None:
        tid = str((qs.get("id") or [""])[0] or "").strip()
        name = str((qs.get("name") or [""])[0] or "").strip()
        if not tid:
            self._send_json({"ok": False, "error": "缺少文件传输任务标识"}, 400)
            return
        try:
            path, fname = ssh_terminal.resolve_transfer_file(tid, name)
            data = path.read_bytes()
        except FileNotFoundError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 404)
            return
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
            return
        ctype = mimetypes.guess_type(fname)[0] or "application/octet-stream"
        self._send_bytes(data, ctype, fname)

    def _api_ssh_transfer_archive(self, qs: dict) -> None:
        tid = str((qs.get("id") or [""])[0] or "").strip()
        if not tid:
            self._send_json({"ok": False, "error": "缺少文件传输任务标识"}, 400)
            return
        try:
            data, fname = ssh_terminal.transfer_archive(tid)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
            return
        self._send_bytes(data, "application/zip", fname)

    def _api_ssh_upload(self) -> None:
        body = self._read_json()
        sid = str(body.get("id") or "").strip()
        if not sid:
            self._send_json({"ok": False, "error": "缺少 SSH 会话标识"}, 400)
            return
        remote_dir = str(body.get("remote_dir") or "").strip()
        paths = body.get("paths")
        if isinstance(paths, str):
            paths = [paths]
        local_paths: list[str] = [str(p) for p in paths if str(p or "").strip()] if isinstance(paths, list) else []
        staged_cleanup: list[str] = []
        files = body.get("files")
        if isinstance(files, list) and files:
            base = ssh_terminal._transfers_root()
            stage_dir = base / ("stage-" + uuid.uuid4().hex[:10])
            try:
                stage_dir.mkdir(parents=True, exist_ok=True)
                staged_cleanup.append(str(stage_dir))
                total_bytes = 0
                for idx, item in enumerate(files):
                    if not isinstance(item, dict):
                        continue
                    raw = str(item.get("data") or item.get("data_url") or "")
                    if "," in raw and raw.strip().lower().startswith("data:"):
                        raw = raw.split(",", 1)[1]
                    try:
                        payload = base64.b64decode(raw, validate=False)
                    except Exception:  # noqa: BLE001
                        raise ValueError("上传文件内容不是有效的 base64 数据")
                    total_bytes += len(payload)
                    if total_bytes > SSH_UPLOAD_MAX_BYTES:
                        raise ValueError("Web 端单次上传文件总大小不能超过 20MB（大文件请使用桌面客户端上传）")
                    fname = _safe_upload_name(str(item.get("name") or item.get("filename") or ("file-%d.bin" % (idx + 1))))
                    sub = stage_dir / str(idx)
                    sub.mkdir(parents=True, exist_ok=True)
                    dest = sub / fname
                    dest.write_bytes(payload)
                    local_paths.append(str(dest))
            except Exception as exc:  # noqa: BLE001
                shutil.rmtree(stage_dir, ignore_errors=True)
                self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
                return
        if not local_paths:
            self._send_json({"ok": False, "error": "请选择要上传的本地文件"}, 400)
            return
        try:
            info = ssh_terminal.start_upload(sid, local_paths, remote_dir, staged_cleanup=staged_cleanup)
        except (ValueError, RuntimeError, FileNotFoundError) as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": "启动上传失败：%s" % exc}, 400)
        else:
            self._send_json({"ok": True, "transfer": info})

    def _api_ssh_download(self) -> None:
        body = self._read_json()
        sid = str(body.get("id") or "").strip()
        if not sid:
            self._send_json({"ok": False, "error": "缺少 SSH 会话标识"}, 400)
            return
        remote_path = str(body.get("remote_path") or body.get("path") or "").strip()
        try:
            info = ssh_terminal.start_download(sid, remote_path)
        except (ValueError, RuntimeError) as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": "启动下载失败：%s" % exc}, 400)
        else:
            self._send_json({"ok": True, "transfer": info})

    def _api_ssh_transfer_cancel(self) -> None:
        body = self._read_json()
        tid = str(body.get("id") or "").strip()
        if not tid:
            self._send_json({"ok": False, "error": "缺少文件传输任务标识"}, 400)
            return
        try:
            info = ssh_terminal.cancel_transfer(tid)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 404)
        else:
            self._send_json({"ok": True, "transfer": info})

    def _api_ssh_transfer_resume(self) -> None:
        body = self._read_json()
        tid = str(body.get("id") or "").strip()
        if not tid:
            self._send_json({"ok": False, "error": "缺少文件传输任务标识"}, 400)
            return
        try:
            info = ssh_terminal.resume_transfer(tid)
        except (ValueError, RuntimeError, FileNotFoundError) as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": "续传失败：%s" % exc}, 400)
        else:
            self._send_json({"ok": True, "transfer": info})

    def _api_ssh_transfer_release(self) -> None:
        body = self._read_json()
        tid = str(body.get("id") or "").strip()
        if not tid:
            self._send_json({"ok": False, "error": "缺少文件传输任务标识"}, 400)
            return
        self._send_json(ssh_terminal.release_transfer(tid))

    def _api_ssh_save_connection(self) -> None:
        body = self._read_json()
        try:
            entry = ssh_terminal.save_connection(body)
        except ValueError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": f"保存连接失败：{secret.redact_text(str(exc))}"}, 400)
        else:
            self._send_json({"ok": True, "connection": entry, "saved": ssh_terminal.list_connections()})

    def _api_ssh_delete_connection(self) -> None:
        body = self._read_json()
        cid = str(body.get("id") or "").strip()
        if not cid:
            self._send_json({"ok": False, "error": "缺少连接标识"}, 400)
            return
        removed = ssh_terminal.delete_connection(cid)
        self._send_json({"ok": True, "removed": bool(removed), "saved": ssh_terminal.list_connections()})

    def _api_ssh_groups(self) -> None:
        """SSH 主机分组：action=create|rename|delete（支持空分组；重命名/删除同步更新已保存主机）。"""
        body = self._read_json()
        action = str(body.get("action") or "create").strip().lower()
        try:
            if action == "create":
                groups = ssh_terminal.create_host_group(body.get("name"))
            elif action == "rename":
                groups = ssh_terminal.rename_host_group(body.get("old_name"), body.get("new_name"))
            elif action == "delete":
                groups = ssh_terminal.delete_host_group(body.get("name"))
            else:
                raise ValueError("不支持的分组操作")
        except ValueError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": f"分组操作失败：{secret.redact_text(str(exc))}"}, 400)
        else:
            self._send_json({"ok": True, "groups": groups, "saved": ssh_terminal.list_connections()})

    def _api_ssh_save_settings(self) -> None:
        body = self._read_json()
        try:
            settings = ssh_terminal.save_settings(body)
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": f"保存 SSH 设置失败：{secret.redact_text(str(exc))}"}, 400)
        else:
            self._send_json({"ok": True, "settings": settings})

    def _api_ssh_ai(self) -> None:
        from app import ssh_agent

        body = self._read_json()
        sid = str(body.get("id") or "").strip()
        text = str(body.get("text") or "").strip()
        if not sid:
            self._send_json({"ok": False, "error": "缺少 SSH 会话标识"}, 400)
            return
        if not text:
            self._send_json({"ok": False, "error": "请输入要交给模型的任务"}, 400)
            return
        if len(text) > 4000:
            text = text[:4000]
        request_id = str(body.get("request_id") or "").strip()[:64] or uuid.uuid4().hex
        cancel_event = threading.Event()
        with _SSH_AI_LOCK:
            # v3.0.55：每个 SSH 会话独立互斥，切换主机不会中断其他主机正在运行的 AI 任务
            if _SSH_AI_BY_SESSION.get(sid) in _SSH_AI_ACTIVE:
                self._send_json({"ok": False, "code": "ssh_ai_busy",
                                 "error": "该 SSH 会话已有 AI 任务正在执行，请等待完成或先点击「停止」。"}, 409)
                return
            _SSH_AI_ACTIVE[request_id] = cancel_event
            _SSH_AI_BY_SESSION[sid] = request_id
            _SSH_AI_LATEST["id"] = request_id
        try:
            result = ssh_agent.run_task(sid, text, cancel_check=cancel_event.is_set, request_id=request_id)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            result = {"ok": False, "answer": "", "steps": [], "error": f"SSH AI 任务异常：{secret.redact_text(str(exc))}",
                      "request_id": request_id, "session_id": sid}
        finally:
            with _SSH_AI_LOCK:
                _SSH_AI_ACTIVE.pop(request_id, None)
                if _SSH_AI_BY_SESSION.get(sid) == request_id:
                    _SSH_AI_BY_SESSION.pop(sid, None)
        self._send_json(result)

    def _api_ssh_ai_stream(self) -> None:
        """SSH 终端 AI 执行（SSE 流式）：real-time 推送思考/正文增量、步骤开始/实时输出/完成与最终结果。"""
        from app import ssh_agent

        body = self._read_json()
        sid = str(body.get("id") or "").strip()
        text = str(body.get("text") or "").strip()
        if not sid:
            self._send_json({"ok": False, "error": "缺少 SSH 会话标识"}, 400)
            return
        if not text:
            self._send_json({"ok": False, "error": "请输入要交给模型的任务"}, 400)
            return
        if len(text) > 4000:
            text = text[:4000]
        request_id = str(body.get("request_id") or "").strip()[:64] or uuid.uuid4().hex
        cancel_event = threading.Event()
        with _SSH_AI_LOCK:
            # v3.0.55：每个 SSH 会话独立互斥，不同主机可各自运行 AI 任务
            if _SSH_AI_BY_SESSION.get(sid) in _SSH_AI_ACTIVE:
                self._send_json({"ok": False, "code": "ssh_ai_busy",
                                 "error": "该 SSH 会话已有 AI 任务正在执行，请等待完成或先点击「停止」。"}, 409)
                return
            _SSH_AI_ACTIVE[request_id] = cancel_event
            _SSH_AI_BY_SESSION[sid] = request_id
            _SSH_AI_LATEST["id"] = request_id
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self._send_security_headers()
        self.end_headers()
        self.close_connection = True

        def send_event(event: dict) -> None:
            etype = str(event.get("type") or "message")
            data = json.dumps(event, ensure_ascii=False)
            self.wfile.write(f"event: {etype}\ndata: {data}\n\n".encode("utf-8"))
            self.wfile.flush()

        try:
            for event in ssh_agent.iter_task_events(sid, text, cancel_check=cancel_event.is_set,
                                                    request_id=request_id):
                send_event(event)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            cancel_event.set()
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            err = f"SSH AI 任务异常：{secret.redact_text(str(exc))}"
            try:
                send_event({"type": "error", "error": err})
                send_event({"type": "done", "result": {
                    "ok": False, "answer": "", "steps": [], "rounds": 0, "cancelled": False,
                    "error": err, "session_id": sid, "request_id": request_id, "reasoning": "",
                }})
            except Exception:
                pass
        finally:
            with _SSH_AI_LOCK:
                _SSH_AI_ACTIVE.pop(request_id, None)
                if _SSH_AI_BY_SESSION.get(sid) == request_id:
                    _SSH_AI_BY_SESSION.pop(sid, None)

    def _api_ssh_ai_stop(self) -> None:
        body = self._read_json()
        request_id = str(body.get("request_id") or "").strip()
        sid = str(body.get("id") or "").strip()
        stopped = 0
        with _SSH_AI_LOCK:
            targets: list[str] = []
            if request_id:
                if request_id in _SSH_AI_ACTIVE:
                    targets = [request_id]
            elif sid and sid in _SSH_AI_BY_SESSION:
                rid = _SSH_AI_BY_SESSION[sid]
                if rid in _SSH_AI_ACTIVE:
                    targets = [rid]
            elif _SSH_AI_LATEST["id"] in _SSH_AI_ACTIVE:
                targets = [_SSH_AI_LATEST["id"]]
            elif _SSH_AI_ACTIVE:
                targets = [next(reversed(_SSH_AI_ACTIVE))]
            for rid in targets:
                ev = _SSH_AI_ACTIVE.get(rid)
                if ev is not None:
                    ev.set()
                    stopped += 1
        self._send_json({"ok": True, "stopped": stopped})

    @staticmethod
    def _sanitize_documents(raw, max_count: int) -> list[dict]:
        """整理前端上传/解析后的文档附件（限制数量、单篇长度与字段类型）。"""
        from app import attachments

        out: list[dict] = []
        if not isinstance(raw, list) or max_count <= 0:
            return out
        for item in raw[:max_count]:
            if not isinstance(item, dict):
                continue
            name = re.sub(r"[\r\n\x00-\x1f\x7f]+", " ", str(item.get("name") or "附件")).strip()
            name = Path(name).name[:200] or "附件"
            text = str(item.get("text") or "")
            truncated = bool(item.get("truncated"))
            if len(text) > attachments.MAX_DOC_CHARS:
                text = text[:attachments.MAX_DOC_CHARS] + f"\n…（内容过长，已截断：仅包含前 {attachments.MAX_DOC_CHARS} 字）"
                truncated = True
            ext = str(item.get("ext") or Path(name).suffix or "").lower()[:16]
            note = str(item.get("note") or "")[:500]

            def _int(key: str, hi: int) -> int:
                try:
                    return max(0, min(hi, int(float(item.get(key) or 0))))
                except (TypeError, ValueError):
                    return 0

            out.append({
                "kind": "document", "name": name, "ext": ext, "size": _int("size", 1024 * 1024 * 1024),
                "text": text, "chars": _int("chars", 10_000_000), "truncated": truncated, "note": note,
                "pages": _int("pages", 100000), "sheets": _int("sheets", 100000), "slides": _int("slides", 100000),
            })
        return out

    def _api_attachment_parse(self) -> None:
        from app import attachments

        """解析 Web 版上传的文档（base64 / data URL）→ 返回提取文本与元信息；图片由前端直接预览。"""
        body = self._read_json()
        name = re.sub(r"[\r\n\x00-\x1f\x7f]+", " ", str(body.get("name") or "")).strip()
        name = Path(name).name[:200]
        raw_data = str(body.get("data") or "")
        if not name:
            self._send_json({"ok": False, "error": "缺少文件名"}, 400)
            return
        if not raw_data:
            self._send_json({"ok": False, "error": "缺少文件内容"}, 400)
            return
        if raw_data.startswith("data:") and "," in raw_data:
            raw_data = raw_data.split(",", 1)[1]
        # 先按 base64 长度粗估，避免解码超大负载（20MB 文件 base64 约 26.7MB）
        if len(raw_data) > int(attachments.MAX_DOC_BYTES * 4 / 3) + 4096:
            self._send_json({"ok": False, "error": "文档过大（限 20MB）"}, 400)
            return
        try:
            data = base64.b64decode(raw_data, validate=False)
        except Exception:  # noqa: BLE001
            self._send_json({"ok": False, "error": "文件内容不是有效的 base64 数据"}, 400)
            return
        try:
            doc = attachments.document_from_bytes(name, data)
        except attachments.AttachmentError as exc:
            self._send_json({"ok": False, "error": secret.redact_text(str(exc))}, 400)
            return
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._send_json({"ok": False, "error": f"解析文档失败：{secret.redact_text(str(exc))}"}, 400)
            return
        self._send_json({"ok": True, "document": doc})

    def _api_chat(self) -> None:
        from app import agent, attachments

        body = self._read_json()
        retry = bool(body.get("retry"))
        text = str(body.get("text") or "").strip()
        images = body.get("images") if isinstance(body.get("images"), list) else []
        images = [img for img in images if isinstance(img, str) and img.startswith("data:image/")][:attachments.MAX_ATTACHMENTS]
        documents = self._sanitize_documents(body.get("documents"), attachments.MAX_ATTACHMENTS - len(images))
        if not retry and not text and not images and not documents:
            self._send_json({"ok": False, "error": "请输入问题或添加 / 粘贴图片、文档"}, 400)
            return
        device, derr = self._resolve_device(body)
        if derr:
            self._send_json({"ok": False, "error": derr}, 400)
            return
        request_id = str(body.get("request_id") or uuid.uuid4().hex).strip()[:64]
        cancel_event = threading.Event()
        with _CHAT_LOCK:
            if _CHAT_ACTIVE:
                busy_id = next(iter(_CHAT_ACTIVE), "")
                self._send_json({"ok": False, "error": "当前已有一个排查任务正在进行，请先停止或等待其完成后再提问。",
                                 "code": "chat_busy", "busy_request_id": busy_id}, 409)
                return
            _CHAT_ACTIVE[request_id] = cancel_event
            _CHAT_LATEST["id"] = request_id

        # 切换为 SSE 流式响应
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self._send_security_headers()
        self.end_headers()
        self.close_connection = True

        def send_event(event: dict) -> None:
            etype = str(event.get("type") or "message")
            data = json.dumps(event, ensure_ascii=False)
            self.wfile.write(f"event: {etype}\ndata: {data}\n\n".encode("utf-8"))
            self.wfile.flush()

        try:
            for event in agent.iter_agent_events(text, images, device=device, documents=documents,
                                                 cancel_check=cancel_event.is_set, retry=retry,
                                                 request_id=request_id):
                send_event(event)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            cancel_event.set()
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            try:
                send_event({"type": "error", "message": "排查过程发生异常：" + secret.redact_text(str(exc))})
                send_event({"type": "done"})
            except Exception:
                pass
        finally:
            with _CHAT_LOCK:
                if _CHAT_ACTIVE.get(request_id) is cancel_event:
                    _CHAT_ACTIVE.pop(request_id, None)

    def _api_chat_stop(self) -> None:
        """停止当前/指定的流式对话生成（已输出的内容由 agent 保存为部分回答）。"""
        body = self._read_json()
        request_id = str(body.get("request_id") or "").strip()
        stopped = 0
        with _CHAT_LOCK:
            targets: list[str] = []
            if request_id:
                if request_id in _CHAT_ACTIVE:
                    targets = [request_id]
            elif _CHAT_LATEST["id"] in _CHAT_ACTIVE:
                targets = [_CHAT_LATEST["id"]]
            elif _CHAT_ACTIVE:
                targets = [next(reversed(_CHAT_ACTIVE))]
            for rid in targets:
                ev = _CHAT_ACTIVE.get(rid)
                if ev is not None:
                    ev.set()
                    stopped += 1
        self._send_json({"ok": True, "stopped": stopped})


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _ensure_stdio():
    """--windowed 打包后 sys.stdout / sys.stderr 为 None：重定向到 data/server.log，避免 print 报错。"""
    if sys.stdout is not None and sys.stderr is not None:
        return None
    try:
        try:
            maintenance.rotate_log_file(DATA_DIR / "server.log")
        except Exception:  # noqa: BLE001
            pass
        stream = open(DATA_DIR / "server.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream
        return stream
    except Exception:
        if sys.stdout is None:
            sys.stdout = open(os.devnull, "w", encoding="utf-8")
        if sys.stderr is None:
            sys.stderr = open(os.devnull, "w", encoding="utf-8")
        return None


def _existing_instance(port: int) -> str | None:
    """探测默认端口上是否已有「Windows AI助手」在运行；有则返回 URL（用于单实例：再次双击 exe 直接打开页面）。"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=1.2) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
            if isinstance(data, dict) and data.get("ok") and "version" in data and "hostname" in data:
                token = ""
                try:
                    token = WEB_TOKEN_PATH.read_text(encoding="utf-8").strip()
                except Exception:  # noqa: BLE001
                    token = ""
                return f"http://127.0.0.1:{port}/" + (f"?token={token}" if token else "")
    except Exception:
        return None
    return None


def _print_banner(url: str) -> None:
    print("=" * 60)
    print("  Windows AI助手 (Windows AI Assistant)  v" + __version__)
    print("  本地地址: " + url)
    print("  运行方式: " + ("exe 免安装版（数据目录：" + str(DATA_DIR) + "）" if FROZEN else "源码模式"))
    print("  权限状态: " + ("管理员（修复可直接执行）" if is_admin() else "标准用户（修复执行时会弹出 UAC 提权）"))
    print("  退出方式: 页面左下角「退出程序」按钮，或按 Ctrl+C")
    print("=" * 60)


def main() -> None:
    _ensure_stdio()
    parser = argparse.ArgumentParser(description="Windows AI助手本地服务")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1，仅本机可访问）")
    parser.add_argument("--port", type=int, default=None, help="监听端口（默认 8765，被占用时自动顺延）")
    parser.add_argument("--no-browser", action="store_true", help="启动时不自动打开浏览器")
    parser.add_argument("--desktop", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--ready-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--parent-pid", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()

    desktop_token = os.environ.get("ITEXE_DESKTOP_TOKEN", "") if args.desktop else ""
    if args.desktop:
        if args.host != "127.0.0.1" or len(desktop_token) < 32 or not args.ready_file:
            parser.error("桌面模式需要本地会话凭据及就绪文件")
        args.no_browser = True
        args.port = 0
    web_token = ""
    if not args.desktop:
        web_token = os.environ.get("ITEXE_WEB_TOKEN", "").strip()
        if len(web_token) < 16:
            web_token = uuid.uuid4().hex

    # 启动维护：数据 schema、异常退出遗留的执行中记录、日志轮转与运行缓存清理（失败不影响启动）
    try:
        state.ensure_schema()
    except Exception:  # noqa: BLE001
        pass
    try:
        fixes.recover_interrupted()
    except Exception:  # noqa: BLE001
        pass
    try:
        maintenance.startup_cleanup()
        maintenance.rotate_all_logs()
    except Exception:  # noqa: BLE001
        pass

    if not args.no_browser:
        import webbrowser

    default_port = int(os.environ.get("ITEXE_PORT", "8765"))
    # 单实例：未显式指定端口时，若默认端口已有本服务在运行，直接打开已有页面并退出
    if args.port is None and args.host == "127.0.0.1":
        existing = _existing_instance(default_port)
        if existing:
            print(f"检测到「Windows AI助手」已在运行：{existing}")
            if not args.no_browser:
                webbrowser.open(existing)
            return

    httpd = None
    port = args.port if args.port is not None else default_port
    last_err = None
    for offset in range(0, 20):
        try:
            httpd = ReusableThreadingHTTPServer((args.host, port + offset), Handler)
            port = port + offset
            break
        except OSError as exc:
            last_err = exc
            continue
    if httpd is None:
        print(f"无法启动服务：端口 {args.port or default_port} 起连续 20 个端口都被占用（{last_err}）")
        sys.exit(2)

    port = httpd.server_port
    httpd.desktop_token = desktop_token
    httpd.web_token = web_token
    url = f"http://127.0.0.1:{port}/"
    display_url = url if (args.desktop or not web_token) else f"{url}?token={web_token}"
    if web_token:
        try:
            WEB_TOKEN_PATH.write_text(web_token, encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    if args.desktop:
        save_json(args.ready_file, {"port": port, "pid": os.getpid()})
        if args.parent_pid:
            def watch_parent():
                import ctypes
                from ctypes import wintypes

                kernel = ctypes.WinDLL("kernel32", use_last_error=True)
                kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
                kernel.OpenProcess.restype = wintypes.HANDLE
                kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
                kernel.CloseHandle.argtypes = [wintypes.HANDLE]
                handle = kernel.OpenProcess(0x00100000, False, args.parent_pid)
                if handle:
                    kernel.WaitForSingleObject(handle, 0xFFFFFFFF)
                    kernel.CloseHandle(handle)
                httpd.shutdown()

            threading.Thread(target=watch_parent, daemon=True).start()
    _print_banner(display_url)
    # v3.0.58：后台周期执行到期的自动数据备份与审计锚点导出（默认每 5 分钟检查一次，可由 ITEXE_MAINTENANCE_TICK_SEC 调整）
    try:
        tick_sec = max(30, int(os.environ.get("ITEXE_MAINTENANCE_TICK_SEC", "300")))
    except (TypeError, ValueError):
        tick_sec = 300

    def periodic_maintenance():
        while True:
            time.sleep(tick_sec)
            try:
                maintenance.run_due_tasks()
            except Exception:  # noqa: BLE001
                pass

    threading.Thread(target=periodic_maintenance, daemon=True).start()
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(display_url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n正在退出…")
    finally:
        try:
            ssh_terminal.close_all_sessions()
        except Exception:  # noqa: BLE001
            pass
        httpd.server_close()


if __name__ == "__main__":
    main()
