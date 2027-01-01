"""远程协助脚本/脚本包生成（PowerShell 版协助端的下载内容）。

主控端「另存协助端」时既可复制独立的协助端 exe，也保留 PowerShell 脚本版作为备选。
"""
from __future__ import annotations

import io
import zipfile

from .util import BASE_DIR

README_TEXT = (
    "Windows AI助手-客户端（PowerShell 版协助脚本）使用说明\r\n"
    "==========================================\r\n"
    "1. 解压本压缩包到任意文件夹；\r\n"
    "2. 双击「启动协助.cmd」（如弹出“用户账户控制”请点击“是”，以便后续修复可以直接执行）；\r\n"
    "3. 把黑色窗口里显示的【连接地址】和【配对码】发给帮你排障的人；\r\n"
    "4. 排障结束后，关闭该黑色窗口（或按 Ctrl+C）即可结束协助。\r\n\r\n"
    "说明：\r\n"
    "- 本脚本只使用 Windows 自带的 PowerShell，无需安装任何软件；\r\n"
    "- 默认配对码是本机主网卡 MAC 地址；优先使用 v3 加密传输（HKDF-SHA256 + HMAC-SHA256-CTR + 认证标签），并兼容 v2 HMAC-SHA256 签名、时间戳与随机数防重放；\r\n"
    "- 首次连接默认直接连接，无需本机弹窗确认：管理端通过配对码签名校验后会自动加入当前配对码的信任列表\r\n"
    "  （保存在 %LOCALAPPDATA%\\WindowsAI助手\\agent_trust.json），更换配对码后旧信任自动失效；\r\n"
    "- 对方连接后默认只能做只读检查；任何修改都需要对方点击「批准并执行」后才会在本机执行；\r\n"
    "- 自动配对、认证失败与远程操作都会记录到 %LOCALAPPDATA%\\WindowsAI助手\\agent_audit.log；\r\n"
    "- 配对码或签名连续校验失败 5 次，协助脚本会自动退出。\r\n"
)


def build_ps1_bytes() -> bytes:
    """返回带 BOM 的协助端 PowerShell 脚本字节。"""
    agent_dir = BASE_DIR / "remote_agent"
    ps1_text = (agent_dir / "pc_remote_agent.ps1").read_text(encoding="utf-8-sig")
    return b"\xef\xbb\xbf" + ps1_text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8")


def build_agent_zip() -> bytes:
    """返回协助脚本 zip 包（启动 cmd + ps1 + 使用说明）。"""
    agent_dir = BASE_DIR / "remote_agent"
    ps1_bytes = build_ps1_bytes()
    try:
        cmd_bytes = (agent_dir / "启动协助.cmd").read_bytes()
    except Exception:  # noqa: BLE001
        cmd_bytes = (
            "@echo off\r\nchcp 65001 >nul\r\ntitle PC Remote Agent\r\ncd /d \"%~dp0\"\r\n"
            "powershell -NoProfile -ExecutionPolicy Bypass -File \"%~dp0pc_remote_agent.ps1\" %*\r\npause\r\n"
        ).encode("utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("启动协助.cmd", cmd_bytes)
        zf.writestr("pc_remote_agent.ps1", ps1_bytes)
        zf.writestr("使用说明.txt", README_TEXT.encode("utf-8-sig"))
    return buf.getvalue()
