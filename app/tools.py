"""暴露给大模型的工具：只读探测 / 查询工具 + propose_fix（OpenAI function-calling schema 与分发执行）。"""
from __future__ import annotations

import base64
import json
import os
import re
from datetime import datetime
from pathlib import Path

from . import probes, ps_runner
from .util import SCREENSHOT_DIR, truncate

# 工具的中文短标签（用于前端步骤提示）
TOOL_LABELS = {
    "system_overview": "系统总览",
    "device_errors": "设备管理器异常设备",
    "device_detail": "设备与驱动详情",
    "disk_space": "磁盘与缓存占用",
    "recent_events": "系统事件日志",
    "app_crashes": "崩溃与蓝屏记录",
    "startup_items": "开机启动项与进程",
    "network_status": "网络配置与连通性",
    "ports_listening": "监听端口",
    "services_status": "系统服务状态",
    "printer_status": "打印机与队列",
    "power_events": "电源与休眠事件",
    "list_directory": "查看目录内容",
    "find_large_files": "查找大文件",
    "search_files": "搜索文件",
    "folder_sizes": "统计文件夹大小",
    "read_text_file": "读取文本文件",
    "capture_screenshot": "屏幕截屏",
    "read_image": "读取图片",
    "installed_software": "已安装软件",
    "hardware_info": "硬件信息",
    "processes": "进程与资源占用",
    "network_diag": "网络诊断",
    "wifi_status": "无线网络状态",
    "run_readonly_query": "只读命令查询",
    "propose_fix": "生成修改方案",
}

_PATH_DESC = ("路径可用中文别名：下载/downloads、桌面/desktop、文档/documents、图片/pictures、视频/videos、"
              "音乐/music、临时/temp、用户目录/home、启动/startup；也可写绝对路径（如 D:\\资料）。")


def _tool(name: str, description: str, properties: dict | None = None, required: list | None = None) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties or {},
                "required": required or [],
            },
        },
    }


PROPOSE_FIX_SCHEMA = _tool(
    "propose_fix",
    "生成一条「待确认的修改方案」，会显示在界面右侧，由用户点击「批准并执行」后才会真正执行。"
    "凡是需要改动系统（改设置、装驱动、启停设备/服务、改注册表、结束进程、删除/移动文件、安装/卸载软件等）都必须调用本工具，不能只在文字里描述。"
    "一次只解决一个独立故障。纯只读查询（查看文件、列出目录、找大文件、查软件/硬件/进程/网络等）请直接调用对应的只读工具获取结果，不要调用本工具。",
    {
        "title": {"type": "string", "description": "方案标题，简短明确，如：重新加载触控板 I2C HID 设备（解决错误 12 资源冲突）"},
        "problem": {"type": "string", "description": "故障说明：看到的现象与实测证据（错误码、设备 ID、驱动状态等），1-3 句通俗中文"},
        "solution": {"type": "string", "description": "修复思路与影响范围说明（改什么、不改什么、需要什么前提），2-4 句通俗中文"},
        "commands": {"type": "string", "description": "批准后在本机 PowerShell 中执行的完整命令脚本（可多行）。要求具体、最小化、可逆；禁止格式化磁盘、删除个人文件、重启/关机等破坏性操作"},
        "rollback_instructions": {"type": "string", "description": "还原说明：用通俗中文告诉用户如何恢复原状"},
        "rollback_commands": {"type": "string", "description": "可选：可自动还原的 PowerShell 命令脚本（能还原时才提供，没有就留空字符串）"},
    },
    ["title", "problem", "solution", "commands", "rollback_instructions"],
)

TOOL_SPECS = [
    # ---- 文件与目录（只读直接查询）
    _tool("find_large_files",
          "在指定目录中查找最大的文件（只读，直接返回文件名、完整路径、大小、修改时间）。"
          "用户问“下载目录中最大的文件是什么”“找出最大的视频/压缩包/文件”等必须调用本工具直接查询，不要生成修改方案。默认递归搜索子目录。"
          + _PATH_DESC,
          {"path": {"type": "string", "description": "要查找的目录路径或别名，默认 用户目录（home）；“下载目录”传 下载 或 downloads"},
           "top": {"type": "integer", "description": "返回最大的前 N 个文件，1-30，默认 10"},
           "min_size_mb": {"type": "number", "description": "只统计不小于该大小的文件（MB），默认 0"},
           "pattern": {"type": "string", "description": "文件名通配符，如 *.mp4 / *.zip，默认 *"},
           "recursive": {"type": "boolean", "description": "是否递归子目录，默认 true"},
           "depth": {"type": "integer", "description": "递归深度 1-12，不填为不限"}}),
    _tool("list_directory",
          "列出指定目录下的文件和子文件夹（只读，直接返回名称、类型、大小、修改时间、完整路径）。"
          "用于“某目录里有什么”“下载目录的文件列表”“桌面最近改了什么”等；也支持递归和文件名通配符。" + _PATH_DESC,
          {"path": {"type": "string", "description": "目录路径或别名，默认 用户目录（home）"},
           "pattern": {"type": "string", "description": "文件名通配符，如 *.pdf；默认 *"},
           "recursive": {"type": "boolean", "description": "是否递归子目录，默认 false"},
           "sort_by": {"type": "string", "enum": ["name", "size", "modified"], "description": "排序方式，默认 name"},
           "max_items": {"type": "integer", "description": "最多返回条数 1-100，默认 40"},
           "depth": {"type": "integer", "description": "递归时最大深度 1-12，不填为不限"}}),
    _tool("search_files",
          "在指定目录下按文件名通配符递归搜索文件（只读），可按最近 N 天修改过滤，按修改时间倒序返回。"
          "用于“找一下某个文件在哪”“最近的 Word/PDF/图片文件”等。" + _PATH_DESC,
          {"pattern": {"type": "string", "description": "文件名关键字或通配符，如 *.pdf、*报告*、*.mp4"},
           "path": {"type": "string", "description": "搜索起始目录或别名，默认 用户目录（home）"},
           "days": {"type": "integer", "description": "只看最近 N 天修改过的文件，0 表示不限（默认 0）"},
           "max_results": {"type": "integer", "description": "最多返回条数 1-100，默认 30"}},
          ["pattern"]),
    _tool("folder_sizes",
          "统计某目录下各子文件夹的占用大小（只读，按从大到小排序）。用于“哪个文件夹最占空间 / C 盘哪里占满了”。"
          "内部使用系统原生 robocopy /L /MT:32 多线程扫描（跳过 junction/符号链接避免死循环），速度很快："
          "整个用户目录通常 10 秒内、C:\\ 根目录约 20 秒完成；整体仍保留 60 秒时间预算，"
          "超大目录超出预算时返回已统计的部分并标注 Partial/Note（还有多少文件夹未统计），"
          "无权限访问的文件夹单独计入 UnreadableCount/Unreadable 并说明，不会笼统报失败。"
          "如返回 Partial 可改为指定其下更具体的子目录再查；不要对 C:\\ 根目录反复调用。",
          {"path": {"type": "string", "description": "目录路径或别名，默认 用户目录（home）"},
           "top": {"type": "integer", "description": "返回最大的前 N 个文件夹，1-30，默认 10"}}),
    _tool("read_text_file",
          "读取指定文本文件的内容（只读，最大 2MB，默认返回前 6000 字）。用于查看日志、配置文件、hosts、错误输出等。"
          "path 需为完整路径或别名路径下的文件（如 下载\\日志.txt）。注意：要查看图片/截图内容请用 read_image，不要用本工具。",
          {"path": {"type": "string", "description": "文件路径（绝对路径，或 下载\\xxx.txt 这类相对用户目录的路径）"},
           "max_chars": {"type": "integer", "description": "最多读取字符数 200-20000，默认 6000"},
           "tail": {"type": "boolean", "description": "是否只取文件末尾（看日志最后几行时用），默认 false"}},
          ["path"]),
    _tool("capture_screenshot",
          "截取当前排查对象（本机或已连接的远程电脑）的整个桌面画面（只读，无需批准）。"
          "用户说“截屏 / 截个图 / 看看现在屏幕 / 看看对方电脑屏幕 / 帮我截取当前画面”时直接调用本工具，不要拒绝，也不要让对方按 Win+Shift+S 或 PrtSc。"
          "截屏图片会自动保存到本机 data\\screenshots\\ 并在对话中显示给用户，同时你会在下一步直接看到图片内容，可据此分析屏幕上的报错或窗口。"
          "如果目标主机处于锁屏、息屏或安全桌面，Windows 不允许截取画面，工具会返回空白/锁屏错误；此时请直接告诉用户目标主机可能已锁屏、需要先解锁后再截屏，不要编造屏幕内容，也不要输出空白的实测状态表格。",
          {}),
    _tool("read_image",
          "读取并查看目标电脑上的图片文件内容（只读，无需批准）。支持 PNG / JPG / JPEG / BMP / GIF / TIFF / WEBP，默认最大 8MB。"
          "图片会显示给用户，并让你在下一步直接看到图片内容。用于“看一下这张图片/这张截图里是什么/帮我读一下桌面的截图/看看下载目录里的照片”等。"
          "不知道路径时先用 search_files 或 list_directory 找到完整路径，再调用本工具；找以前的截图可在 图片/桌面/下载 目录按 *.png、*.jpg、*.jpeg、*.bmp 搜索并按修改时间倒序。"
          "不要声称“只能读文本文件、读不了图片内容”，也不要让用户重新贴图。" + _PATH_DESC,
          {"path": {"type": "string", "description": "图片文件路径（绝对路径，或 图片\\xxx.png / 桌面\\xxx.png 这类相对用户目录的路径）"},
           "max_mb": {"type": "integer", "description": "允许的最大文件大小（MB），1-12，默认 8"}},
          ["path"]),
    # ---- 系统 / 设备 / 网络 / 服务（原有只读探测）
    _tool("system_overview", "获取本机系统总览：操作系统、计算机型号、CPU、内存占用、显卡、各磁盘容量与开机时长。排查卡顿、空间、基础信息时优先调用。"),
    _tool("device_errors", "列出设备管理器中所有异常设备（ConfigManagerErrorCode 非 0），包含设备名称、实例 ID、错误码与状态。排查硬件不工作（无声音、触控板失灵、摄像头、网卡、蓝牙等）时调用。"),
    _tool("device_detail", "按关键字（设备名或实例 ID 片段，如 ACPI\\MSFT0001、Realtek、声卡、触控板）查询设备详情及驱动信息：状态、错误码、驱动版本/提供商/日期/INF。",
          {"keyword": {"type": "string", "description": "设备名或实例 ID 的关键字片段"}}, ["keyword"]),
    _tool("disk_space", "获取各磁盘容量/剩余空间，常见缓存目录（临时文件、微信、企业微信、钉钉、Windows 更新缓存、回收站）的大小，"
                        "以及回收站项目数与前 20 项条目（RecycleBinCount / RecycleBinItems / RecycleBinError）。"
                        "排查 C 盘满、清理空间或“回收站里有什么”时调用；回收站信息已内置，不要再用 New-Object -ComObject Shell.Application 查询。"),
    _tool("recent_events", "读取 Windows 事件日志中的严重/错误级别事件。排查蓝屏、异常重启、服务报错、驱动错误时调用；Application 日志可用于查软件崩溃。",
          {"log_name": {"type": "string", "enum": ["System", "Application"], "description": "日志名称，默认 System"},
           "days": {"type": "integer", "description": "回看天数 1-30，默认 7"},
           "include_warnings": {"type": "boolean", "description": "是否包含警告级别，默认 false"},
           "max_events": {"type": "integer", "description": "最多返回条数 1-60，默认 25"}}),
    _tool("app_crashes", "查询近 N 天（默认 7）的应用崩溃/无响应记录（Application Error/Hang、Windows 错误报告）、蓝屏错误检查记录（BugCheck）以及 C:\\Windows\\Minidump 转储文件。排查蓝屏、闪退时调用。",
          {"days": {"type": "integer", "description": "回看天数 1-30，默认 7"}}),
    _tool("startup_items", "列出开机自启项（注册表 Run/RunOnce、启动文件夹）及内存占用最高的 8 个进程。排查开机慢、卡顿时调用。"),
    _tool("network_status", "获取网络状态：已配置网卡的 IP/网关/DNS/状态、系统代理设置、hosts 文件自定义记录、默认网关是否可达、域名解析是否正常。排查断网、打不开网页、代理问题时调用。"),
    _tool("network_diag", "对指定主机名 / IP / 网址做 DNS 解析、Ping 延迟测试；填写 port 时还会测试该 TCP 端口是否可连通。用于排查“某网站/某服务器/某系统打不开、连不上”。",
          {"target": {"type": "string", "description": "目标主机名、IP、网址或 主机:端口，如 www.baidu.com、192.168.1.10:3389"},
           "port": {"type": "integer", "description": "可选：要测试的 TCP 端口号（1-65535）"}},
          ["target"]),
    _tool("ports_listening", "列出本机正在监听的 TCP 端口及对应进程，以及已建立连接数。排查端口占用、远程桌面/VNC 暴露时调用。"),
    _tool("services_status", "查询 Windows 服务：默认列出设为自动启动但当前未运行的服务及近 7 天服务异常记录；传入 keyword 时还会列出名称/显示名匹配该关键字的服务（状态、启动类型、运行账户、路径）。用于“某服务有没有启动/某个服务是什么”。",
          {"keyword": {"type": "string", "description": "可选：服务名或显示名关键字，如 spooler、wuauserv、蓝牙"}}),
    _tool("wifi_status", "获取无线网络状态：当前连接的 SSID、信号、速率等（netsh wlan show interfaces），以及本机保存过的 WiFi 配置名称列表。排查 Wi-Fi 连不上、信号差时调用。"),
    _tool("run_readonly_query",
          "在目标电脑上执行一条任意只读 PowerShell 查询命令并返回文本输出（无需批准）。"
          "用于回答固定工具没有覆盖的任何信息查询，例如：电池健康、屏幕分辨率、环境变量、计划任务、共享、驱动列表、"
          "自定义注册表项、特定 WMI/CIM 属性、BitLocker 状态、已连接显示器、系统激活状态、开机时间等。"
          "回收站项目数/条目请用 disk_space 工具，声卡与音频设备请用 hardware_info 工具（已内置，无需自己写 COM/Add-Type）。"
          "只允许只读命令：Get-* / Select-Object / Where-Object / Sort-Object / Measure-Object / Format-Table 等，"
          "以及 systeminfo、ipconfig /all、netstat -ano、tasklist、reg query、sc query、schtasks /query、"
          "netsh wlan show ... / netsh advfirewall show ...、wevtutil qe、vssadmin list ...、manage-bde -status、"
          "bcdedit /enum、dism /online /get-*、net share、net localgroup <组名> 等查询类原生命令。"
          "禁止修改类命令（Set-*/New-*/Remove-*/Start-*/Stop-*/Restart-*/Invoke-*/Out-File/写文件重定向 > 等）、"
          "New-Object -ComObject、Add-Type / 编写 C# 代码，这些会被自动拦截；"
          "允许 2>&1、2>$null、> $null（丢弃输出），引号字符串里的 => 等符号不会被误判。"
          "输出过长时用 Select-Object -First N / Where-Object 精简，不要用 Out-File 写文件；"
          "被只读保护拦截（摘要显示“只读保护已拦截：…”）时不要原样重试，改用系统自带只读命令或内置工具，或说明无法读取。"
          "需要修改系统时请改用 propose_fix。不要在命令里使用 exit、Start-Sleep、交互式命令或子 shell。",
          {"command": {"type": "string", "description": "只读 PowerShell 命令或查询管道，例如 Get-CimInstance Win32_Battery | Select-Object Name,EstimatedChargeRemaining；vssadmin list shadowstorage；Get-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion' | Select-Object ProductName,DisplayVersion"},
           "timeout": {"type": "integer", "description": "超时秒数 5-60，默认 25；查询较慢时适当加大"}},
          ["command"]),
    _tool("printer_status", "获取打印后台服务（Spooler）状态、打印机列表（状态/默认/共享/脱机/错误）以及打印队列任务。排查打印机问题时调用。"),
    _tool("power_events", "获取近 7 天电源相关事件：异常关机（Event 41）、计划内重启（1074）、睡眠/唤醒（42/107/109），以及 powercfg 上次唤醒源信息。排查自动重启、休眠异常时调用。"),
    # ---- 软件 / 硬件 / 进程
    _tool("installed_software", "列出电脑上已安装的软件（名称、版本、发布者、安装日期、占用大小），可按名称/发布者关键字过滤。用于“装了什么软件”“某软件是什么版本/什么时候装的”。",
          {"keyword": {"type": "string", "description": "可选：软件名称或发布者关键字，如 微信、Chrome、Microsoft；不填列出全部（最多 80 个）"}}),
    _tool("hardware_info", "获取详细硬件信息：BIOS 版本与日期、主板型号、每根内存条的容量/频率/厂商/型号、硬盘型号与健康状态（Get-PhysicalDisk）、显卡与驱动版本、电池电量与状态，"
                           "以及声卡（SoundDevices）与音频端点（AudioEndpoints）。用于“电脑配置/内存条/硬盘健康/电池/声音设备/音频设备”等问题；查声音相关硬件时直接用本工具，不要用 Add-Type 或 COM。"),
    _tool("processes", "列出进程及资源占用（约 0.7 秒实时采样的 CPU 占用百分比、内存占用、CPU 累计秒数、可执行文件路径），可按进程名关键字过滤、按内存或 CPU 排序。用于“哪个进程占 CPU/内存高”“某个程序在不在运行”。",
          {"keyword": {"type": "string", "description": "可选：进程名关键字，如 chrome、WeChat、node"},
           "top": {"type": "integer", "description": "返回前 N 个，1-40，默认 15"},
           "sort": {"type": "string", "enum": ["mem", "cpu"], "description": "排序方式：mem=内存占用（默认），cpu=实时 CPU 占用"}}),
    PROPOSE_FIX_SCHEMA,
]


def _as_bool(v) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    return str(v).strip().lower() in ("1", "true", "yes", "y", "是")


_DISPATCH = {
    "system_overview": lambda a: probes.probe_system_overview(),
    "device_errors": lambda a: probes.probe_device_errors(),
    "device_detail": lambda a: probes.probe_device_detail(str(a.get("keyword") or "")),
    "disk_space": lambda a: probes.probe_disk_space(),
    "recent_events": lambda a: probes.probe_events(
        str(a.get("log_name") or "System"), a.get("days", 7), _as_bool(a.get("include_warnings")), a.get("max_events", 25)),
    "app_crashes": lambda a: probes.probe_app_crashes(a.get("days", 7)),
    "startup_items": lambda a: probes.probe_startup_items(),
    "network_status": lambda a: probes.probe_network_status(),
    "network_diag": lambda a: probes.probe_network_diag(str(a.get("target") or ""), a.get("port", 0)),
    "ports_listening": lambda a: probes.probe_ports_listening(),
    "services_status": lambda a: probes.probe_services_status(str(a.get("keyword") or "")),
    "wifi_status": lambda a: probes.probe_wifi_status(),
    "printer_status": lambda a: probes.probe_printer_status(),
    "power_events": lambda a: probes.probe_power_events(),
    "list_directory": lambda a: probes.probe_list_directory(
        str(a.get("path") or ""), str(a.get("pattern") or "*"), _as_bool(a.get("recursive", False)),
        a.get("max_items", 40), str(a.get("sort_by") or "name"), a.get("depth", 0)),
    "find_large_files": lambda a: probes.probe_find_large_files(
        str(a.get("path") or ""), a.get("top", 10), a.get("min_size_mb", 0),
        str(a.get("pattern") or "*"), _as_bool(a.get("recursive", True)), a.get("depth", 0)),
    "search_files": lambda a: probes.probe_search_files(
        str(a.get("pattern") or ""), str(a.get("path") or ""), a.get("days", 0), a.get("max_results", 30)),
    "folder_sizes": lambda a: probes.probe_folder_sizes(str(a.get("path") or ""), a.get("top", 10)),
    "read_text_file": lambda a: probes.probe_read_text_file(
        str(a.get("path") or ""), a.get("max_chars", 6000), _as_bool(a.get("tail", False))),
    "installed_software": lambda a: probes.probe_installed_software(str(a.get("keyword") or "")),
    "hardware_info": lambda a: probes.probe_hardware_info(),
    "processes": lambda a: probes.probe_processes(
        str(a.get("keyword") or ""), a.get("top", 15), str(a.get("sort") or "mem")),
    "run_readonly_query": lambda a: probes.probe_readonly_query(
        str(a.get("command") or ""), a.get("timeout", 25)),
}


def _summarize(name: str, data: dict) -> str:
    try:
        if isinstance(data, dict) and data.get("Error"):
            return str(data.get("Error"))[:36]
        if name == "system_overview":
            return f"{data.get('OS', '')} · 内存已用 {data.get('RamUsedPct', '?')}%"
        if name == "device_errors":
            return f"发现 {data.get('Count', 0)} 个异常设备"
        if name == "device_detail":
            return f"匹配 {data.get('Count', 0)} 个设备"
        if name == "disk_space":
            disks = data.get("Disks") or []
            c = next((d for d in disks if d.get("Drive") == "C:"), None)
            return f"C 盘剩余 {c.get('FreeGB')} GB（{c.get('FreePct')}%）" if c else "已获取磁盘信息"
        if name == "recent_events":
            return f"读取 {data.get('Count', 0)} 条事件"
        if name == "app_crashes":
            return f"崩溃 {len(data.get('Crashes') or [])} 条，蓝屏 {len(data.get('BugChecks') or [])} 条"
        if name == "startup_items":
            n = len(data.get("Registry") or []) + len(data.get("StartupFolders") or [])
            return f"{n} 个自启项"
        if name == "network_status":
            return f"{len(data.get('Adapters') or [])} 个网卡"
        if name == "network_diag":
            if data.get("Port") and data.get("PortOpen") is not None:
                return f"端口 {data.get('Port')} " + ("可连通" if data.get("PortOpen") else "不可连通")
            return "Ping 成功" if data.get("PingOk") else "目标不可达"
        if name == "ports_listening":
            return f"监听端口 {data.get('ListeningCount', 0)} 个"
        if name == "services_status":
            if data.get("Keyword"):
                return f"匹配 {len(data.get('Matches') or [])} 个服务"
            return f"{len(data.get('AutoNotRunning') or [])} 个自动服务未运行"
        if name == "wifi_status":
            return f"{len(data.get('Interfaces') or [])} 项无线信息"
        if name == "printer_status":
            return f"{len(data.get('Printers') or [])} 台打印机，队列 {len(data.get('Jobs') or [])} 个任务"
        if name == "power_events":
            return f"{len(data.get('Events') or [])} 条电源事件"
        if name == "list_directory":
            return f"{data.get('Count', 0)} 项（文件 {data.get('TotalFiles', 0)} 个）"
        if name == "find_large_files":
            items = data.get("Items") or []
            extra = f"，最大 {items[0].get('SizeMB')} MB" if items else ""
            return f"找到 {data.get('Count', 0)} 个文件{extra}"
        if name == "search_files":
            return f"匹配 {data.get('Count', 0)} 个文件"
        if name == "folder_sizes":
            base = f"{data.get('Count', 0)} 个文件夹 · 合计 {data.get('TotalGB', 0)} GB"
            if data.get("Partial"):
                base += f"（部分：还有 {data.get('PendingCount', 0)} 个未统计）"
            if data.get("UnreadableCount"):
                base += f"，{data.get('UnreadableCount')} 个无权限"
            return base
        if name == "read_text_file":
            return f"读取 {data.get('SizeKB', 0)} KB 文本"
        if name == "installed_software":
            return f"匹配 {data.get('Count', 0)} 个软件"
        if name == "hardware_info":
            return "已获取硬件信息"
        if name == "processes":
            return f"列出 {len(data.get('Items') or [])} 个进程（共 {data.get('TotalProcesses', 0)} 个）"
        if name == "run_readonly_query":
            if data.get("TimedOut"):
                return "只读查询超时"
            n = len(str(data.get("Output") or ""))
            if n:
                return f"只读查询完成（输出 {n} 字）"
            code = data.get("ExitCode")
            if code not in (0, None):
                err = " ".join(str(data.get("Error") or "").split())
                return f"只读查询失败（退出码 {code}）" + (f"：{err[:24]}" if err else "")
            return "只读查询完成（无输出）"
    except Exception:  # noqa: BLE001
        pass
    return "完成"


def _blocked_short(error: str) -> str:
    """从只读保护的完整错误信息里提取一句简短原因，用于界面 chip 摘要。"""
    text = str(error or "")
    marker = "命令被只读保护拦截："
    if marker in text:
        text = text.split(marker, 1)[1]
    for stop in ("。run_readonly_query", "。", "\n"):
        if stop in text:
            text = text.split(stop, 1)[0]
    return " ".join(text.split())[:64] or "只读保护已拦截"


def _as_int(v, default: int = 0, lo: int | None = None, hi: int | None = None) -> int:
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        n = default
    if lo is not None:
        n = max(lo, n)
    if hi is not None:
        n = min(hi, n)
    return n


def _safe_part(s: str) -> str:
    """把设备名等转成可安全用于文件名的片段。"""
    out = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(s or "")).strip(" .")
    return out[:40] or "本机"


def _unique_file(directory: Path, stem: str, suffix: str = ".png") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    base = stem
    n = 1
    while True:
        cand = directory / f"{base}{suffix}"
        if not cand.exists():
            return cand
        n += 1
        base = f"{stem}_{n}"


def _save_image_bytes(data: bytes, stem: str, suffix: str = ".png") -> Path:
    path = _unique_file(SCREENSHOT_DIR, stem, suffix)
    path.write_bytes(data)
    return path


def _exec_device_info() -> tuple[str, bool]:
    dev = ps_runner.get_active_device()
    return str((dev or {}).get("name") or "本机"), bool(dev)


def _execute_screenshot() -> tuple[dict, str]:
    """截屏工具：捕获当前排查对象屏幕，PNG 保存到本机 data/screenshots，并把图片返回给界面/模型。"""
    raw = probes.probe_capture_screenshot()
    if not isinstance(raw, dict) or not raw.get("Ok") or not raw.get("Base64"):
        err = " ".join(str((raw or {}).get("Error") or "截屏失败").split())
        for prefix in ("截屏失败：", "截屏失败:"):
            if err.startswith(prefix):
                err = err[len(prefix):].strip()
                break
        err = err or "截屏失败"
        data = {"Locked": bool((raw or {}).get("Locked"))}
        return {"ok": False, "error": "截屏失败：" + err, "data": data}, f"截屏失败：{err[:48]}"
    b64 = str(raw.get("Base64") or "")
    try:
        png = base64.b64decode(b64)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"截屏数据解析失败：{exc}"}, "截屏失败：数据解析失败"
    device, remote = _exec_device_info()
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = f"截屏_{_safe_part(device)}_{ts}" if remote else f"截屏_{ts}"
    saved_path = ""
    save_err = ""
    try:
        saved_path = str(_save_image_bytes(png, stem, ".png"))
    except Exception as exc:  # noqa: BLE001
        save_err = str(exc)
    w = _as_int(raw.get("Width"), 0)
    h = _as_int(raw.get("Height"), 0)
    data = {
        "Path": saved_path, "Name": Path(saved_path).name if saved_path else f"{stem}.png",
        "Width": w, "Height": h,
        "OrigWidth": _as_int(raw.get("OrigWidth"), w), "OrigHeight": _as_int(raw.get("OrigHeight"), h),
        "MonitorCount": _as_int(raw.get("MonitorCount"), 0),
        "SizeKB": round(len(png) / 1024.0, 1), "Mime": "image/png",
        "Device": device, "Remote": remote, "Source": "screenshot",
        "Note": "" if saved_path else f"图片已截取但保存到 data\\screenshots 失败：{save_err}",
    }
    img = {
        "name": data["Name"], "path": saved_path, "source_path": "",
        "data_url": "data:image/png;base64," + b64,
        "width": w, "height": h, "source": "screenshot", "device": device, "remote": remote, "mime": "image/png",
    }
    summary = f"已截屏 {w}×{h}" + ("（远程）" if remote else "") + (f" · 已保存 {data['Name']}" if saved_path else "")
    return {"ok": True, "data": data, "images": [img]}, summary


def _execute_read_image(args: dict) -> tuple[dict, str]:
    """读图工具：读取目标电脑上的图片文件，转为 PNG/WEBP base64 返回给界面与模型。"""
    path_arg = str((args or {}).get("path") or "").strip()
    if not path_arg:
        return {"ok": False, "error": "缺少图片路径（path）"}, "读取图片失败：缺少路径"
    max_mb = _as_int((args or {}).get("max_mb"), 8, 1, 12)
    raw = probes.probe_read_image(path_arg, max_mb=max_mb)
    if not isinstance(raw, dict) or not raw.get("Ok") or not raw.get("Base64"):
        err = " ".join(str((raw or {}).get("Error") or "读取图片失败").split())
        return {"ok": False, "error": err}, f"读取图片失败：{err[:40]}"
    mime = str(raw.get("Mime") or "image/png")
    b64 = str(raw.get("Base64") or "")
    try:
        img_bytes = base64.b64decode(b64)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"图片数据解析失败：{exc}"}, "读取图片失败：数据解析失败"
    device, remote = _exec_device_info()
    src_path = str(raw.get("Path") or path_arg)
    name = str(raw.get("Name") or Path(src_path).name or "image")
    w = _as_int(raw.get("Width"), 0)
    h = _as_int(raw.get("Height"), 0)
    view_path = src_path
    saved_copy = False
    save_err = ""
    if remote:
        suffix = ".webp" if mime == "image/webp" else ".png"
        try:
            saved = _save_image_bytes(img_bytes, f"远程_{_safe_part(device)}_{Path(name).stem}", suffix)
            view_path = str(saved)
            saved_copy = True
        except Exception as exc:  # noqa: BLE001
            save_err = str(exc)
    data = {
        "Path": view_path, "SourcePath": src_path, "Name": name,
        "Width": w, "Height": h,
        "OrigWidth": _as_int(raw.get("OrigWidth"), w), "OrigHeight": _as_int(raw.get("OrigHeight"), h),
        "SizeKB": round(_as_int(raw.get("SizeBytes"), len(img_bytes)) / 1024.0, 1),
        "Mime": mime, "Converted": bool(raw.get("Converted")),
        "Device": device, "Remote": remote, "SavedCopy": saved_copy, "Source": "file",
        "Note": (f"远程图片预览副本保存失败：{save_err}" if save_err else ""),
    }
    img = {
        "name": name, "path": view_path, "source_path": src_path,
        "data_url": f"data:{mime};base64,{b64}",
        "width": w, "height": h, "source": "file", "device": device, "remote": remote, "mime": mime,
    }
    dim = f"{w}×{h}" if w and h else "尺寸未知"
    return {"ok": True, "data": data, "images": [img]}, f"读取图片 {dim}（{name}）"


def execute_tool(name: str, args: dict) -> tuple[dict, str]:
    """执行只读工具。返回 (结果对象, 给界面展示的短摘要)。"""
    args = args or {}
    if ps_runner.is_cancelled():
        return {"ok": False, "cancelled": True, "error": "操作已取消"}, "已取消"
    if name == "capture_screenshot":
        try:
            return _execute_screenshot()
        except Exception as exc:  # noqa: BLE001
            msg = " ".join(str(exc).split())
            return {"ok": False, "error": str(exc)}, (f"截屏失败：{msg[:40]}" if msg else "截屏失败")
    if name == "read_image":
        try:
            return _execute_read_image(args)
        except Exception as exc:  # noqa: BLE001
            msg = " ".join(str(exc).split())
            return {"ok": False, "error": str(exc)}, (f"读取图片失败：{msg[:40]}" if msg else "读取图片失败")
    if name not in _DISPATCH:
        return {"ok": False, "error": f"未知工具：{name}"}, "未知工具"
    try:
        if ps_runner.is_cancelled():
            return {"ok": False, "cancelled": True, "error": "操作已取消"}, "已取消"
        data = _DISPATCH[name](args or {})
        if isinstance(data, dict) and data.get("__cancelled"):
            return {"ok": False, "cancelled": True, "error": "操作已取消"}, "已取消"
        if ps_runner.is_cancelled():
            return {"ok": False, "cancelled": True, "error": "操作已取消"}, "已取消"
        if isinstance(data, dict) and data.get("__error"):
            err = str(data["__error"])
            if data.get("__blocked"):
                # 只读保护拦截 ≠ 工具故障：结果标记 blocked=True，界面用琥珀色提示；摘要给出具体被拦原因
                return {"ok": False, "blocked": True, "error": err}, f"只读保护已拦截：{_blocked_short(err)}"
            return {"ok": False, "error": err}, f"探测失败：{' '.join(err.split())[:40]}"
        if name == "run_readonly_query" and isinstance(data, dict):
            # 命令本身执行失败（超时 / 非零退出且无输出，如无管理员权限）：明确标记失败并保留原始输出给模型
            if data.get("TimedOut"):
                return {"ok": False, "error": "只读查询超时", "data": data}, "只读查询超时"
            code = data.get("ExitCode")
            if code not in (0, None) and not str(data.get("Output") or "").strip():
                err = " ".join(str(data.get("Error") or "").split()) or f"退出码 {code}"
                return {"ok": False, "error": err, "data": data}, (
                    f"只读查询失败（退出码 {code}）" + (f"：{err[:24]}" if err else ""))
        summary = _summarize(name, data)
        return {"ok": True, "data": data}, summary
    except Exception as exc:  # noqa: BLE001
        msg = " ".join(str(exc).split())
        return {"ok": False, "error": str(exc)}, (f"探测失败：{msg[:40]}" if msg else "探测失败")


def result_for_llm(result: dict, limit: int = 10000) -> str:
    """把工具结果压成给模型看的文本；图片（data_url）不作为大段 JSON 塞进工具消息，而是由 Agent 作为图片消息附上。"""
    payload = result
    if isinstance(result, dict) and result.get("images"):
        payload = dict(result)
        imgs = payload.pop("images", None) or []
        payload["attached_images"] = len(imgs)
    text = json.dumps(payload, ensure_ascii=False)
    return truncate(text, limit)
