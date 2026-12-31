"""一键体检模块：基于只读探测结果做规则化分析，不依赖大模型即可运行。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from . import probes
from .ps_runner import get_active_device, get_cancel_event, set_active_device, set_cancel_event
from .util import now_str

CHECK_MODULES = [
    {"id": "overview", "name": "系统健康总览", "desc": "硬件配置、开机时长、内存硬盘与设备错误", "category": "常用",
     "icon": "heart"},
    {"id": "host_info", "name": "收集主机信息", "desc": "硬件配置、内存硬盘与网卡 IP/MAC 存档到管理端", "category": "常用",
     "icon": "info"},
    {"id": "disk_cleanup", "name": "系统盘与聊天缓存瘦身", "desc": "微信/企微/钉钉缓存、临时垃圾与大文件占用", "category": "常用",
     "icon": "disk"},
    {"id": "network_proxy", "name": "办公断网与代理排查", "desc": "代理残留、域名解析失败与内外网连通性", "category": "常用",
     "icon": "wifi"},
    {"id": "printer", "name": "共享打印机与外设排查", "desc": "共享打印机离线、队列卡死与感叹号状态", "category": "常用",
     "icon": "printer"},
    {"id": "bsod_crash", "name": "蓝屏真凶与闪退定位", "desc": "扫描蓝屏记录揪出可疑驱动与高频闪退应用", "category": "系统",
     "icon": "bug"},
    {"id": "power_restart", "name": "自动重启与休眠排查", "desc": "无人时自动重启、更新重启与休眠唤醒异常", "category": "系统",
     "icon": "power"},
    {"id": "network_ports", "name": "网络连接与端口体检", "desc": "网卡地址、网关、域名映射与端口监听", "category": "系统",
     "icon": "port"},
    {"id": "startup_lag", "name": "电脑卡顿与开机自启", "desc": "卡顿、内存占用、开机自启项与后台进程", "category": "常用",
     "icon": "gauge"},
    {"id": "service_errors", "name": "软件闪退与服务报错", "desc": "近 7 天软件崩溃无响应与后台服务报错", "category": "系统",
     "icon": "service"},
]

_MODULE_MAP = {m["id"]: m for m in CHECK_MODULES}

PRINTER_STATUS = {"1": "其他", "2": "未知", "3": "空闲", "4": "打印中", "5": "预热", "6": "停止打印", "7": "脱机"}


def _finding(level: str, title: str, detail: str = "") -> dict:
    return {"level": level, "title": title, "detail": detail}


def _ev(item: str, value) -> dict:
    return {"item": str(item), "value": "" if value is None else str(value)}


def _score(findings: list) -> int:
    s = 100
    for f in findings:
        s -= {"error": 16, "warn": 8, "info": 1, "ok": 0}.get(f["level"], 0)
    return max(40, min(100, s))


def _summary(findings: list) -> str:
    errors = sum(1 for f in findings if f["level"] == "error")
    warns = sum(1 for f in findings if f["level"] == "warn")
    if errors:
        return f"发现 {errors} 项严重问题" + (f"、{warns} 项需要关注" if warns else "") + "，建议尽快处理。"
    if warns:
        return f"整体可用，有 {warns} 项需要关注。"
    return "未发现明显问题，状态良好。"


def _result(module_id: str, findings: list, evidence: list) -> dict:
    meta = _MODULE_MAP[module_id]
    return {
        "module": module_id,
        "name": meta["name"],
        "generated_at": now_str(),
        "score": _score(findings),
        "summary": _summary(findings),
        "findings": findings,
        "evidence": evidence,
    }


def _run_parallel(*calls):
    """并行执行若干探测函数，返回 [(ok, value_or_exc), ...]。

    注意：工作线程不会自动继承调用线程的线程本地上下文，
    这里显式把当前「远程目标设备」带入每个工作线程，保证体检指向正确的机器。
    """
    device = get_active_device()
    cancel_check = get_cancel_event()

    def wrap(fn, args):
        set_active_device(device)
        set_cancel_event(cancel_check)
        try:
            return True, fn(*args)
        except Exception as exc:  # noqa: BLE001
            return False, exc
        finally:
            set_active_device(None)
            set_cancel_event(None)

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        futures = [pool.submit(wrap, fn, args) for fn, args in calls]
        return [f.result() for f in futures]


# ------------------------------------------------------------------ 各模块
def check_overview() -> dict:
    (ok1, ov), (ok2, dev) = _run_parallel((probes.probe_system_overview, ()), (probes.probe_device_errors, ()))
    findings: list = []
    evidence: list = []
    if ok1:
        evidence += [
            _ev("操作系统", f"{ov.get('OS')}（{ov.get('OSVersion')}）"),
            _ev("计算机", f"{ov.get('Hostname')} · {ov.get('Manufacturer')} {ov.get('Model')}"),
            _ev("处理器", f"{ov.get('CpuName')}（{ov.get('CpuCores')} 核 {ov.get('CpuLogical')} 线程）"),
            _ev("内存", f"共 {ov.get('RamTotalGB')} GB，已用 {ov.get('RamUsedPct')}%，可用 {ov.get('RamFreeGB')} GB"),
            _ev("显卡", " / ".join(ov.get("Gpus") or []) or "未知"),
            _ev("开机时间", f"{ov.get('BootTime')}（已连续运行 {ov.get('UptimeHours')} 小时）"),
        ]
        used = float(ov.get("RamUsedPct") or 0)
        if used >= 90:
            findings.append(_finding("error", f"内存占用过高（{used}%）", f"可用内存仅 {ov.get('RamFreeGB')} GB，建议关闭高占用程序或排查内存泄漏。"))
        elif used >= 80:
            findings.append(_finding("warn", f"内存占用偏高（{used}%）", f"可用内存 {ov.get('RamFreeGB')} GB，可关注占用最高的进程。"))
        else:
            findings.append(_finding("ok", f"内存占用正常（{used}%）", ""))
        for d in ov.get("Disks") or []:
            free_pct = float(d.get("FreePct") or 0)
            desc = f"{d.get('Drive')} 共 {d.get('TotalGB')} GB，剩余 {d.get('FreeGB')} GB（{free_pct}%）"
            evidence.append(_ev(f"磁盘 {d.get('Drive')}", desc))
            if free_pct < 8:
                findings.append(_finding("error", f"磁盘 {d.get('Drive')} 空间严重不足", desc))
            elif free_pct < 15:
                findings.append(_finding("warn", f"磁盘 {d.get('Drive')} 空间偏低", desc))
        uptime = float(ov.get("UptimeHours") or 0)
        if uptime >= 720:
            findings.append(_finding("warn", f"已连续运行 {uptime / 24:.0f} 天未重启", "长期不重启容易积累卡顿与更新挂起，建议择机重启。"))
        elif uptime >= 168:
            findings.append(_finding("info", f"已连续运行 {uptime / 24:.1f} 天", "建议在方便时重启一次电脑。"))
    else:
        findings.append(_finding("error", "系统总览探测失败", str(ov)))

    if ok2:
        devices = dev.get("Devices") or []
        if devices:
            names = "、".join(f"{d.get('Name')}（错误码 {d.get('ErrorCode')}：{d.get('ErrorText')}）" for d in devices[:4])
            findings.append(_finding("warn", f"设备管理器有 {len(devices)} 个异常设备", names + ("…" if len(devices) > 4 else "")))
            for d in devices[:6]:
                evidence.append(_ev("异常设备", f"{d.get('Name')} · 错误码 {d.get('ErrorCode')}（{d.get('ErrorText')}）"))
        else:
            findings.append(_finding("ok", "设备管理器未发现异常设备", ""))
    else:
        findings.append(_finding("error", "设备状态探测失败", str(dev)))

    return _result("overview", findings, evidence)


def check_disk_cleanup() -> dict:
    try:
        data = probes.probe_disk_space()
    except Exception as exc:  # noqa: BLE001
        return _result("disk_cleanup", [_finding("error", "磁盘探测失败", str(exc))], [])
    findings: list = []
    evidence: list = []
    for d in data.get("Disks") or []:
        free_pct = float(d.get("FreePct") or 0)
        desc = f"{d.get('Drive')} 共 {d.get('TotalGB')} GB，剩余 {d.get('FreeGB')} GB（{free_pct}%）"
        evidence.append(_ev(f"磁盘 {d.get('Drive')}", desc))
        if free_pct < 8:
            findings.append(_finding("error", f"磁盘 {d.get('Drive')} 空间严重不足", desc))
        elif free_pct < 15:
            findings.append(_finding("warn", f"磁盘 {d.get('Drive')} 空间偏低", desc))
    caches = data.get("Caches") or []
    big = [c for c in caches if float(c.get("SizeMB") or 0) >= 300]
    total_mb = sum(float(c.get("SizeMB") or 0) for c in caches)
    for c in caches[:8]:
        evidence.append(_ev(f"缓存 · {c.get('Name')}", f"{c.get('SizeMB')} MB（{c.get('Path')}）"))
    if big:
        names = "、".join(f"{c.get('Name')} {c.get('SizeMB')} MB" for c in big[:4])
        findings.append(_finding("warn", f"发现 {len(big)} 个较大的可清理缓存目录", names + f"。本次为只读检测，未删除任何文件；合计可清理约 {total_mb / 1024:.1f} GB 中的大部分。"))
    elif total_mb >= 500:
        findings.append(_finding("info", f"缓存目录合计约 {total_mb:.0f} MB", "暂不需要清理，可在磁盘紧张时再处理。"))
    else:
        findings.append(_finding("ok", "未发现体积异常大的缓存目录", f"已检测目录合计约 {total_mb:.0f} MB。"))
    if not any(f["level"] in ("warn", "error") for f in findings):
        findings.append(_finding("ok", "各磁盘剩余空间充足", ""))
    return _result("disk_cleanup", findings, evidence)


def check_network_proxy() -> dict:
    try:
        net = probes.probe_network_status()
    except Exception as exc:  # noqa: BLE001
        return _result("network_proxy", [_finding("error", "网络状态探测失败", str(exc))], [])
    findings: list = []
    evidence: list = []
    adapters = [a for a in (net.get("Adapters") or []) if a.get("Status") == "Up" or a.get("IPv4")]
    if not adapters:
        findings.append(_finding("error", "未发现已连接的网络适配器", "请检查网线/Wi-Fi 是否开启。"))
    for a in adapters:
        evidence.append(_ev(f"网卡 · {a.get('Name')}", f"{a.get('Status')} · IP {a.get('IPv4') or '-'} · 网关 {a.get('Gateway') or '-'} · DNS {a.get('DNS') or '-'}"))
    gw = net.get("Gateway") or ""
    if gw:
        if net.get("GatewayReachable"):
            findings.append(_finding("ok", f"默认网关 {gw} 可达", ""))
        else:
            findings.append(_finding("warn", f"默认网关 {gw} 无响应", "局域网可能已断开，请检查网线/Wi-Fi 或交换机。"))
    if net.get("DnsResolvable"):
        findings.append(_finding("ok", "域名解析正常", ""))
    else:
        findings.append(_finding("warn", "域名解析失败", "可能是 DNS 配置异常或外网不通，可尝试刷新 DNS 或改用可用 DNS。"))
    proxy = net.get("Proxy") or {}
    if int(proxy.get("ProxyEnable") or 0) == 1 and proxy.get("ProxyServer"):
        findings.append(_finding("warn", f"系统代理处于开启状态：{proxy.get('ProxyServer')}", "如果当前无法上网且不需要代理，建议在「设置 → 网络和 Internet → 代理」中关闭；也可能是代理软件退出后留下的残留。"))
    if proxy.get("AutoConfigURL"):
        findings.append(_finding("info", f"配置了代理脚本（PAC）：{proxy.get('AutoConfigURL')}", ""))
    evidence.append(_ev("系统代理", f"开启={int(proxy.get('ProxyEnable') or 0) == 1}，服务器={proxy.get('ProxyServer') or '无'}，PAC={proxy.get('AutoConfigURL') or '无'}"))
    hosts = net.get("Hosts") or {}
    if hosts.get("Count"):
        findings.append(_finding("info", f"hosts 文件有 {hosts.get('Count')} 条自定义解析记录", "；".join((hosts.get("Entries") or [])[:5])))
        evidence.append(_ev("hosts 记录", "；".join((hosts.get("Entries") or [])[:10])))
    if not any(f["level"] in ("warn", "error") for f in findings):
        findings.append(_finding("ok", "网络连通性未发现明显异常", ""))
    return _result("network_proxy", findings, evidence)


def check_printer() -> dict:
    try:
        data = probes.probe_printer_status()
    except Exception as exc:  # noqa: BLE001
        return _result("printer", [_finding("error", "打印机探测失败", str(exc))], [])
    findings: list = []
    evidence: list = []
    spooler = data.get("Spooler") or ""
    evidence.append(_ev("打印后台处理服务(Spooler)", spooler))
    if spooler != "Running":
        findings.append(_finding("error", f"打印服务 Spooler 当前状态：{spooler}", "打印服务未运行会导致所有打印机不可用，可在服务管理器中启动。"))
    printers = data.get("Printers") or []
    jobs = data.get("Jobs") or []
    real = [p for p in printers if not str(p.get("Name", "")).startswith("Microsoft Print to PDF")
            and not str(p.get("Name", "")).startswith("Microsoft XPS")
            and not str(p.get("Name", "")).startswith("Fax")
            and "OneNote" not in str(p.get("Name", ""))]
    if not real:
        findings.append(_finding("info", "未发现已安装的实体/共享打印机", "如需使用共享打印机，请先添加。"))
    for p in real:
        status = PRINTER_STATUS.get(str(p.get("Status")), str(p.get("Status")))
        desc = f"{p.get('Name')} · 状态：{status} · 默认：{'是' if p.get('Default') else '否'} · 共享：{'是' if p.get('Shared') else '否'}"
        evidence.append(_ev("打印机", desc))
        if p.get("WorkOffline") or status in ("脱机", "停止打印"):
            findings.append(_finding("warn", f"打印机「{p.get('Name')}」处于{status if status != '空闲' else '脱机'}状态", "常见原因是打印机断电/休眠、网络不通或共享主机离线。"))
        err = str(p.get("ErrorState") or "0")
        if err not in ("0", "2", ""):
            findings.append(_finding("warn", f"打印机「{p.get('Name')}」报告错误状态（代码 {err}）", ""))
    if jobs:
        findings.append(_finding("warn", f"打印队列中有 {len(jobs)} 个任务", "；".join(f"{j.get('Document')}（{j.get('JobStatus')}）" for j in jobs[:4]) + "。如长期卡住可在打印队列中取消后重启 Spooler 服务。"))
        for j in jobs[:5]:
            evidence.append(_ev("队列任务", f"{j.get('Document')} · {j.get('JobStatus')} · {j.get('TotalPages')} 页"))
    if not any(f["level"] in ("warn", "error") for f in findings):
        findings.append(_finding("ok", "打印服务与打印机状态正常", ""))
    return _result("printer", findings, evidence)


def check_bsod_crash() -> dict:
    try:
        data = probes.probe_app_crashes(days=7)
    except Exception as exc:  # noqa: BLE001
        return _result("bsod_crash", [_finding("error", "崩溃记录探测失败", str(exc))], [])
    findings: list = []
    evidence: list = []
    bugchecks = data.get("BugChecks") or []
    minidumps = data.get("Minidumps") or []
    crashes = data.get("Crashes") or []
    if bugchecks:
        findings.append(_finding("error", f"近 7 天发现 {len(bugchecks)} 次蓝屏/错误检查记录", bugchecks[0].get("Message", "")[:140]))
        for b in bugchecks[:5]:
            evidence.append(_ev(f"蓝屏记录 {b.get('Time')}", b.get("Message", "")[:160]))
    elif minidumps:
        findings.append(_finding("warn", f"发现 {len(minidumps)} 个蓝屏转储文件", "最近一次：" + minidumps[0].get("Time", "")))
    if minidumps:
        for m in minidumps[:5]:
            evidence.append(_ev("蓝屏转储", f"{m.get('Name')} · {m.get('Time')} · {m.get('SizeKB')} KB"))
    groups: dict[str, int] = {}
    for c in crashes:
        app = (c.get("App") or "").strip() or "(未知应用)"
        groups[app] = groups.get(app, 0) + 1
    top = sorted(groups.items(), key=lambda kv: -kv[1])[:5]
    for app, cnt in top:
        evidence.append(_ev("崩溃应用", f"{app} · {cnt} 次"))
    if top:
        high = [f"{a}（{c} 次）" for a, c in top if c >= 3]
        if high:
            findings.append(_finding("warn", "存在高频崩溃/无响应的应用", "、".join(high) + "。建议更新或重装对应软件。"))
        findings.append(_finding("info", f"近 7 天共 {len(crashes)} 条应用崩溃/无响应记录", "高频应用：" + "、".join(f"{a}×{c}" for a, c in top[:3])))
        for c in crashes[:5]:
            evidence.append(_ev(f"崩溃记录 {c.get('Time')}", (c.get("App") or "") + " · " + (c.get("Message") or "")[:100]))
    if not bugchecks and not minidumps and not crashes:
        findings.append(_finding("ok", "近 7 天未发现蓝屏或应用崩溃记录", ""))
    return _result("bsod_crash", findings, evidence)


def check_power_restart() -> dict:
    (ok1, data), (ok2, ov) = _run_parallel((probes.probe_power_events, ()), (probes.probe_system_overview, ()))
    findings: list = []
    evidence: list = []
    if ok2:
        evidence.append(_ev("本次开机时间", f"{ov.get('BootTime')}（已运行 {ov.get('UptimeHours')} 小时）"))
    if not ok1:
        return _result("power_restart", [_finding("error", "电源事件探测失败", str(data))], evidence)
    events = data.get("Events") or []
    e41 = [e for e in events if e.get("Id") == 41]
    e1074 = [e for e in events if e.get("Id") == 1074]
    e42 = [e for e in events if e.get("Id") == 42]
    e_resume = [e for e in events if e.get("Id") in (107, 109)]
    if e41:
        findings.append(_finding("warn" if len(e41) < 3 else "error", f"近 7 天有 {len(e41)} 次异常关机（Event 41）", "可能原因：断电、死机强制关机、蓝屏或驱动异常。最近一次：" + (e41[0].get("Time") or "")))
    if e1074:
        findings.append(_finding("info", f"近 7 天有 {len(e1074)} 次计划内关机/重启（Event 1074）", "通常由 Windows 更新、用户或程序发起。"))
    if e42:
        findings.append(_finding("info", f"近 7 天有 {len(e42)} 次进入睡眠（Event 42）", ""))
    if e_resume:
        findings.append(_finding("info", f"近 7 天有 {len(e_resume)} 次睡眠唤醒记录", ""))
    for e in events[:10]:
        evidence.append(_ev(f"事件 {e.get('Id')} · {e.get('Time')}", f"{e.get('Provider')} · {(e.get('Message') or '')[:120]}"))
    last_wake = (data.get("LastWake") or "").replace("\r\n", " / ").replace("\n", " / ")
    if last_wake:
        evidence.append(_ev("上次唤醒信息", last_wake[:300]))
        if "唤醒源计数 - 0" in last_wake or "wake source count - 0" in last_wake.lower():
            findings.append(_finding("info", "上次唤醒未记录到具体唤醒源", "可能是电源键、合盖或网络唤醒。"))
    if not e41 and not e1074 and not e42 and not e_resume:
        findings.append(_finding("ok", "近 7 天未发现异常关机或休眠相关事件", ""))
    return _result("power_restart", findings, evidence)


def check_network_ports() -> dict:
    (ok1, net), (ok2, ports) = _run_parallel((probes.probe_network_status, ()), (probes.probe_ports_listening, ()))
    findings: list = []
    evidence: list = []
    if ok1:
        for a in [a for a in (net.get("Adapters") or []) if a.get("Status") == "Up" or a.get("IPv4")]:
            evidence.append(_ev(f"网卡 · {a.get('Name')}", f"{a.get('Status')} · IP {a.get('IPv4') or '-'} · 网关 {a.get('Gateway') or '-'} · DNS {a.get('DNS') or '-'}"))
        gw = net.get("Gateway") or ""
        if gw and net.get("GatewayReachable") is False:
            findings.append(_finding("warn", f"默认网关 {gw} 无响应", "局域网可能不通。"))
        if net.get("DnsResolvable") is False:
            findings.append(_finding("warn", "域名解析失败", "请检查 DNS 设置或外网连通性。"))
        hosts = net.get("Hosts") or {}
        if hosts.get("Count"):
            evidence.append(_ev("hosts 记录", "；".join((hosts.get("Entries") or [])[:10])))
    else:
        findings.append(_finding("error", "网络配置探测失败", str(net)))
    if ok2:
        rows = ports.get("Ports") or []
        findings.append(_finding("info", f"本机共有 {ports.get('ListeningCount', len(rows))} 个端口处于监听状态", f"当前已建立连接 {ports.get('EstablishedCount', 0)} 个。"))
        for r in rows[:15]:
            evidence.append(_ev(f"监听端口 {r.get('Port')}", f"{r.get('Process')}（PID {r.get('PID')}）· {r.get('Address')}"))
        risky = {3389: "远程桌面（RDP）", 5900: "VNC 远程控制", 5901: "VNC 远程控制", 23: "Telnet", 21: "FTP"}
        for r in rows:
            if int(r.get("Port") or 0) in risky:
                findings.append(_finding("info", f"端口 {r.get('Port')}（{risky[int(r['Port'])]}）正在监听，进程：{r.get('Process')}", "如不需要远程访问，建议关闭对应服务以减少暴露面。"))
    else:
        findings.append(_finding("error", "端口探测失败", str(ports)))
    if not any(f["level"] in ("warn", "error") for f in findings):
        findings.append(_finding("ok", "网络配置与端口监听未发现明显异常", ""))
    return _result("network_ports", findings, evidence)


def check_startup_lag() -> dict:
    (ok1, ov), (ok2, st) = _run_parallel((probes.probe_system_overview, ()), (probes.probe_startup_items, ()))
    findings: list = []
    evidence: list = []
    if ok1:
        used = float(ov.get("RamUsedPct") or 0)
        evidence.append(_ev("内存", f"共 {ov.get('RamTotalGB')} GB，已用 {used}%，可用 {ov.get('RamFreeGB')} GB"))
        if used >= 90:
            findings.append(_finding("error", f"内存占用过高（{used}%）", "卡顿很可能与内存不足有关，建议关闭高占用程序。"))
        elif used >= 80:
            findings.append(_finding("warn", f"内存占用偏高（{used}%）", "可用内存偏少，可能引起卡顿。"))
        else:
            findings.append(_finding("ok", f"内存占用正常（{used}%）", ""))
        evidence.append(_ev("开机时长", f"{ov.get('BootTime')}（已运行 {ov.get('UptimeHours')} 小时）"))
    else:
        findings.append(_finding("error", "系统总览探测失败", str(ov)))
    if ok2:
        procs = st.get("TopProcesses") or []
        for p in procs[:6]:
            evidence.append(_ev(f"进程内存 · {p.get('Name')}", f"{p.get('MemMB')} MB"))
        if procs and int(procs[0].get("MemMB") or 0) >= 1024:
            findings.append(_finding("info", f"内存占用最高的进程：{procs[0].get('Name')}（{procs[0].get('MemMB')} MB）", ""))
        reg = st.get("Registry") or []
        files = st.get("StartupFolders") or []
        total = len(reg) + len(files)
        names = [r.get("Name") for r in reg][:8] + [f.get("Name") for f in files][:4]
        evidence.append(_ev("开机自启项", f"共 {total} 项：" + "、".join(str(n) for n in names if n)))
        if total > 10:
            findings.append(_finding("warn", f"开机自启项较多（{total} 项）", "过多的自启程序会拖慢开机并占用内存：" + "、".join(str(n) for n in names[:6])))
        elif total > 0:
            findings.append(_finding("ok", f"开机自启项共 {total} 项", ""))
        else:
            findings.append(_finding("info", "未发现注册表/启动文件夹自启项", ""))
    else:
        findings.append(_finding("error", "启动项探测失败", str(st)))
    return _result("startup_lag", findings, evidence)


def check_service_errors() -> dict:
    (ok1, svc), (ok2, cr) = _run_parallel((probes.probe_services_status, ()), (probes.probe_app_crashes, (7,)))
    findings: list = []
    evidence: list = []
    if ok1:
        auto = svc.get("AutoNotRunning") or []
        errs = svc.get("RecentErrors") or []
        if auto:
            names = "、".join(str(s.get("DisplayName") or s.get("Name")) for s in auto[:5])
            lvl = "warn" if len(auto) > 4 else "info"
            findings.append(_finding(lvl, f"{len(auto)} 个设为自动启动的服务当前未运行", names + ("…" if len(auto) > 5 else "")))
            for s in auto[:8]:
                evidence.append(_ev("未运行服务", f"{s.get('DisplayName')}（{s.get('Name')}）· 状态 {s.get('State')}"))
        if errs:
            findings.append(_finding("warn", f"近 7 天有 {len(errs)} 条服务异常记录", errs[0].get("Message", "")[:120]))
            for e in errs[:8]:
                evidence.append(_ev(f"服务报错 {e.get('Time')}", (e.get("Message") or "")[:150]))
    else:
        findings.append(_finding("error", "服务状态探测失败", str(svc)))
    if ok2:
        crashes = cr.get("Crashes") or []
        bugchecks = cr.get("BugChecks") or []
        if crashes:
            findings.append(_finding("info", f"近 7 天有 {len(crashes)} 条软件崩溃/无响应记录", ""))
            for c in crashes[:6]:
                evidence.append(_ev(f"软件崩溃 {c.get('Time')}", f"{(c.get('App') or '未知')} · {(c.get('Message') or '')[:110]}"))
        if bugchecks:
            findings.append(_finding("error", f"近 7 天发现 {len(bugchecks)} 次蓝屏记录", bugchecks[0].get("Message", "")[:120]))
            for b in bugchecks[:4]:
                evidence.append(_ev(f"蓝屏 {b.get('Time')}", (b.get("Message") or "")[:150]))
    else:
        findings.append(_finding("error", "软件崩溃记录探测失败", str(cr)))
    if ok1 and ok2 and not (svc.get("AutoNotRunning") or svc.get("RecentErrors") or cr.get("Crashes") or cr.get("BugChecks")):
        findings.append(_finding("ok", "近 7 天未发现服务报错或软件崩溃记录", ""))
    return _result("service_errors", findings, evidence)


def check_host_info() -> dict:
    """收集目标电脑的主机信息，并把报告文件保存到管理端电脑。"""
    from . import hostinfo
    try:
        data = hostinfo.collect()
    except Exception as exc:  # noqa: BLE001
        return _result("host_info", [_finding("error", "主机信息收集失败", str(exc))], [])
    path = str(data.get("path") or "")
    findings = [_finding("ok", "主机信息已收集并保存到管理端", f"保存位置：{path}")]
    evidence = [_ev("保存位置（管理端）", path)]
    for item, value in hostinfo.summary_items(str(data.get("text") or "")):
        evidence.append(_ev(item, value))
    res = _result("host_info", findings, evidence)
    res["summary"] = "主机信息收集完成，报告已保存到管理端。"
    res["saved_path"] = path
    return res


_RUNNERS = {
    "overview": check_overview,
    "disk_cleanup": check_disk_cleanup,
    "network_proxy": check_network_proxy,
    "printer": check_printer,
    "host_info": check_host_info,
    "bsod_crash": check_bsod_crash,
    "power_restart": check_power_restart,
    "network_ports": check_network_ports,
    "startup_lag": check_startup_lag,
    "service_errors": check_service_errors,
}


def run_check(module_id: str) -> dict:
    fn = _RUNNERS.get(module_id)
    if not fn:
        raise KeyError(module_id)
    return fn()


def check_summary_card(result: dict) -> dict:
    """把体检结果压缩为「体检摘要卡」：评分等级 + 问题计数 + 关键问题 + 证据数（不直接铺开大量日志）。"""
    res = result if isinstance(result, dict) else {}
    findings = [f for f in (res.get("findings") or []) if isinstance(f, dict)]
    errors = [f for f in findings if f.get("level") == "error"]
    warns = [f for f in findings if f.get("level") == "warn"]
    infos = [f for f in findings if f.get("level") == "info"]
    oks = [f for f in findings if f.get("level") == "ok"]
    try:
        score = int(res.get("score") or 0)
    except (TypeError, ValueError):
        score = 0
    level = "good" if score >= 85 else ("mid" if score >= 65 else "low")
    key_findings = []
    for f in errors + warns:
        key_findings.append({"level": f.get("level") or "warn", "title": str(f.get("title") or ""),
                             "detail": str(f.get("detail") or "")})
        if len(key_findings) >= 3:
            break
    return {
        "module": str(res.get("module") or ""),
        "name": str(res.get("name") or ""),
        "generated_at": str(res.get("generated_at") or ""),
        "score": score,
        "level": level,
        "summary": str(res.get("summary") or ""),
        "error_count": len(errors),
        "warn_count": len(warns),
        "info_count": len(infos),
        "ok_count": len(oks),
        "issue_count": len(errors) + len(warns),
        "key_findings": key_findings,
        "evidence_count": len(res.get("evidence") or []),
        "finding_count": len(findings),
    }


def summarize_checks(entries: list, device_id: str = "local") -> dict:
    """从累计报告记录中提取指定设备各体检模块最近一次结果，生成可折叠摘要列表所需数据。"""
    did = str(device_id or "local").strip() or "local"
    latest: dict[str, tuple] = {}
    for e in entries or []:
        if not isinstance(e, dict) or e.get("kind") != "check":
            continue
        res = e.get("result") if isinstance(e.get("result"), dict) else {}
        mid = str(res.get("module") or "")
        if mid not in _MODULE_MAP:
            continue
        edid = str(e.get("device_id") or "").strip() or "local"
        if edid != did:
            continue
        ts = str(res.get("generated_at") or e.get("time") or "")
        prev = latest.get(mid)
        if prev is None or ts >= prev[0]:
            latest[mid] = (ts, res)
    items: list[dict] = []
    for m in CHECK_MODULES:
        row = {"id": m["id"], "name": m["name"], "category": m["category"], "icon": m["icon"],
               "ran": False, "score": None, "level": "", "summary": "", "issue_count": 0,
               "error_count": 0, "warn_count": 0, "generated_at": "", "device": {}}
        if m["id"] in latest:
            ts, res = latest[m["id"]]
            card = check_summary_card(res)
            row.update({"ran": True, "score": card["score"], "level": card["level"],
                        "summary": card["summary"], "issue_count": card["issue_count"],
                        "error_count": card["error_count"], "warn_count": card["warn_count"],
                        "generated_at": ts, "device": res.get("device") or {}})
        items.append(row)
    ran = [it for it in items if it["ran"]]
    avg = round(sum(it["score"] for it in ran) / float(len(ran)), 1) if ran else None
    error_total = sum(it["error_count"] for it in ran)
    warn_total = sum(it["warn_count"] for it in ran)
    issue_total = error_total + warn_total
    low_count = sum(1 for it in ran if it["score"] < 65)
    if not ran:
        text = "尚未体检"
    else:
        text = "已体检 %d/%d 项，平均健康度 %s，%s" % (
            len(ran), len(items), avg,
            ("发现 %d 项需关注（严重 %d / 注意 %d）" % (issue_total, error_total, warn_total))
            if issue_total else "未发现明显问题")
    overall = {
        "checked": len(ran), "total": len(items), "avg_score": avg,
        "issue_count": issue_total, "error_count": error_total, "warn_count": warn_total,
        "low_count": low_count, "last": max((it["generated_at"] for it in ran), default=""),
        "text": text,
    }
    return {"device_id": did, "items": items, "overall": overall}
