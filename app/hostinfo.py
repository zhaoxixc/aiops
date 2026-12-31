"""一键体检「收集主机信息」模块后端。

- 在当前线程的目标设备（本机 / 远程协助端）执行内置只读脚本 host-info.ps1：
  使用 ``-NoPause -NoSave`` 只回传报告文本，不在目标电脑保存任何文件；
- 报告文件统一由管理端保存到本机数据目录 ``data/hostinfo/主机信息_<设备>_<时间>.txt``
  （UTF-8 带 BOM、CRLF 换行，方便记事本直接打开）。
"""
from __future__ import annotations

import re
import socket
import sys
import time
from datetime import datetime
from pathlib import Path

from . import ps_runner
from .util import HOSTINFO_DIR

SCRIPT_NAME = "host-info.ps1"
REPORT_MARKER = "主机信息收集报告"


class HostInfoError(RuntimeError):
    """主机信息收集失败。"""


def script_path() -> Path:
    """内置 host-info.ps1 的路径（源码运行与 PyInstaller 打包后均适用）。"""
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        path = base / "app" / "resources" / SCRIPT_NAME
    else:
        path = Path(__file__).resolve().parent / "resources" / SCRIPT_NAME
    if not path.is_file():
        raise HostInfoError(f"缺少内置主机信息脚本：{path}")
    return path


def script_source() -> str:
    """读取内置脚本（去掉 BOM，统一为 LF），供 ps_runner 包装执行。"""
    text = script_path().read_text(encoding="utf-8-sig", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def build_body() -> str:
    """构造经 run_script 执行的脚本块：不保存文件、不暂停，仅把报告文本输出到标准输出。"""
    return "& {\n" + script_source() + "\n} -NoPause -NoSave\n"


def _safe_part(value, fallback: str = "设备", limit: int = 40) -> str:
    s = re.sub(r'[\\/:*?"<>|\s]+', "_", str(value or "")).strip("._ ")
    return (s[:limit].strip("._ ") or fallback)


def _report_hostname(text: str) -> str:
    m = re.search(r"^\s*计算机名\s*:\s*(.+?)\s*$", text or "", flags=re.M)
    return m.group(1).strip() if m else ""


def target_label(device: dict | None = None, report_text: str = "") -> str:
    """文件名中的设备标签：远程用设备备注名，本机用本机计算机名。"""
    device = device or {}
    if device:
        name = str(device.get("name") or device.get("host") or "").strip()
        if name:
            return name
    host = _report_hostname(report_text)
    if host:
        return host
    try:
        return socket.gethostname() or "本机"
    except Exception:  # noqa: BLE001
        return "本机"


def normalize_report(text: str) -> str:
    """规范化脚本回传的报告文本：统一 LF、去掉首尾空行、保留行内缩进。"""
    text = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln.rstrip() for ln in text.split("\n")]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return ""
    return "\n".join(lines) + "\n"


def save_report(text: str, device: dict | None = None, when: datetime | None = None) -> Path:
    """把报告文本保存到管理端 data/hostinfo/，返回保存的文件路径。"""
    when = when or datetime.now()
    HOSTINFO_DIR.mkdir(parents=True, exist_ok=True)
    label = _safe_part(target_label(device, text))
    stamp = when.strftime("%Y%m%d_%H%M%S")
    base = f"主机信息_{label}_{stamp}"
    path = HOSTINFO_DIR / f"{base}.txt"
    n = 2
    while path.exists():
        path = HOSTINFO_DIR / f"{base}_{n}.txt"
        n += 1
    body = text.replace("\r\n", "\n").replace("\r", "\n")
    data = b"\xef\xbb\xbf" + ("\r\n".join(body.split("\n"))).encode("utf-8")
    if not data.endswith(b"\r\n"):
        data += b"\r\n"
    path.write_bytes(data)
    return path


def _section_text(text: str, title: str) -> str:
    """取出报告里 ``[title]`` 小节正文（直到下一个 ``[小节]`` 或结束线）。"""
    lines = (text or "").split("\n")
    start = -1
    prefix = f"[{title}]"
    for i, line in enumerate(lines):
        if line.strip() == prefix:
            start = i + 1
            break
    if start < 0:
        return ""
    out = []
    for line in lines[start:]:
        if line.startswith("[") and line.rstrip().endswith("]"):
            break
        if line.startswith("==="):
            break
        out.append(line)
    return "\n".join(out)


def _kv(section: str, key: str) -> str:
    if not section:
        return ""
    pat = re.compile(r"^\s*" + re.escape(key) + r"\s*:\s*(.*?)\s*$")
    for line in section.split("\n"):
        m = pat.match(line)
        if m:
            return m.group(1).strip()
    return ""


def summary_items(text: str) -> list[tuple[str, str]]:
    """从报告中提取关键字段，供体检卡片证据表与导出报告展示。"""
    sys_sec = _section_text(text, "一、系统与主机")
    cpu_sec = _section_text(text, "二、CPU")
    mem_sec = _section_text(text, "三、内存")
    disk_sec = _section_text(text, "四、磁盘与分区")
    net_sec = _section_text(text, "五、网卡与网络（IP / MAC）")

    disk_total = _kv(disk_sec, "磁盘总数")
    part_total = _kv(disk_sec, "分区总数")
    disk_text = f"{disk_total} · 分区 {part_total}".strip(" ·") if disk_total else ""
    net_total = _kv(net_sec, "网卡数量")
    net_up = _kv(net_sec, "当前已连接")
    net_text = " / ".join(x for x in (net_total, f"已连接 {net_up}" if net_up else "") if x)
    pairs = [
        ("计算机名", _kv(sys_sec, "计算机名") or _report_hostname(text)),
        ("当前用户", _kv(sys_sec, "当前用户")),
        ("制造商/型号", _kv(sys_sec, "制造商/型号")),
        ("操作系统", _kv(sys_sec, "操作系统")),
        ("系统版本", _kv(sys_sec, "系统版本")),
        ("CPU", _kv(cpu_sec, "型号")),
        ("核心/线程", _kv(cpu_sec, "核心/线程")),
        ("内存", _kv(mem_sec, "已安装内存")),
        ("磁盘", disk_text),
        ("网卡", net_text),
    ]
    m_ip = re.search(r"^\s*IPv4\s+([0-9.]+/\d+)", net_sec, flags=re.M)
    if m_ip:
        pairs.append(("首个 IPv4", m_ip.group(1)))
    m_mac = re.search(r"^\s*MAC\s+(\S+)", net_sec, flags=re.M)
    if m_mac and m_mac.group(1) != "(无 MAC)":
        pairs.append(("首个 MAC", m_mac.group(1)))
    return [(k, v) for k, v in pairs if v]


def collect(timeout: int = 180) -> dict:
    """在目标设备上只读收集主机信息，并把报告保存到管理端电脑。

    返回 dict: path / file / text / bytes / device / elapsed_ms。
    失败抛出 HostInfoError（含脚本输出/错误信息）。
    """
    t0 = time.time()
    body = build_body()
    res = ps_runner.run_script(body, timeout=timeout)
    raw = str(res.get("stdout") or "")
    err = str(res.get("stderr") or "")
    text = normalize_report(raw)
    if res.get("timed_out"):
        raise HostInfoError(f"收集主机信息超时（>{timeout} 秒），目标电脑可能正忙")
    if not text or REPORT_MARKER not in text or "计算机名" not in text:
        detail = (err or raw or "脚本未返回主机信息报告").strip()
        raise HostInfoError(f"收集主机信息失败：{detail[:500]}")
    code = res.get("exit_code")
    if code not in (0, None) and "警告" in raw and "报告结束" not in raw:
        raise HostInfoError(f"收集主机信息失败（退出码 {code}）：{(err or raw).strip()[:400]}")
    device = ps_runner.get_active_device()
    path = save_report(text, device)
    return {
        "path": str(path),
        "file": path.name,
        "text": text,
        "bytes": path.stat().st_size,
        "device": dict(device) if device else None,
        "elapsed_ms": int((time.time() - t0) * 1000),
    }
