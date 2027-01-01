"""只读系统探测：全部通过 PowerShell / CIM 采集真实证据，不做任何修改。"""
from __future__ import annotations

import re
import threading
import time

from .ps_runner import ps_lit, run_json, run_script

DEVICE_ERROR_CODES = {
    1: "设备未正确配置",
    3: "驱动程序损坏或系统内存不足",
    9: "设备信息无效",
    10: "设备无法启动",
    12: "资源不足/资源冲突（找不到足够的可用资源）",
    14: "设备需要重启才能正常工作",
    16: "无法识别设备的全部资源",
    18: "需要重新安装驱动程序",
    19: "注册表信息不完整",
    21: "Windows 正在移除该设备",
    22: "设备已被禁用",
    24: "设备不存在或未正确安装",
    28: "驱动程序未安装",
    31: "系统无法加载该设备所需的驱动程序",
    32: "驱动程序的启动类型被禁用",
    37: "设备驱动程序无法初始化",
    39: "驱动程序加载失败或已损坏",
    40: "驱动程序损坏或服务标记错误",
    43: "设备已被系统停止（设备报告了问题）",
    45: "设备当前未连接",
    52: "无法验证设备驱动程序的数字签名",
    53: "设备保留供调试使用",
}


def describe_error_code(code) -> str:
    try:
        return DEVICE_ERROR_CODES.get(int(code), f"错误码 {code}")
    except Exception:
        return f"错误码 {code}"


# 简单的进程内缓存（同一会话内避免重复耗时探测）
_cache: dict[str, tuple[float, object]] = {}
_cache_lock = threading.Lock()


def _cached(key: str, ttl: float, fn):
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    value = fn()
    with _cache_lock:
        _cache[key] = (now, value)
    return value


def invalidate_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _check(res):
    if isinstance(res, dict) and res.get("__error"):
        raise RuntimeError(res["__error"])
    return res


# ------------------------------------------------------------------ 1. 系统总览
def probe_system_overview() -> dict:
    script = r"""
$os = Get-CimInstance Win32_OperatingSystem
$cs = Get-CimInstance Win32_ComputerSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$gpus = @(Get-CimInstance Win32_VideoController | ForEach-Object { [string]$_.Name })
$disks = @()
foreach ($d in @(Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3" -ErrorAction SilentlyContinue)) {
  $total = if ($d.Size) { [double]$d.Size } else { 0 }
  $free = if ($d.FreeSpace) { [double]$d.FreeSpace } else { 0 }
  $pct = if ($total -gt 0) { [math]::Round($free * 100 / $total, 1) } else { 0 }
  $disks += [pscustomobject]@{
    Drive = [string]$d.DeviceID
    Label = [string]$d.VolumeName
    TotalGB = [math]::Round($total / 1GB, 1)
    FreeGB = [math]::Round($free / 1GB, 1)
    FreePct = $pct
  }
}
$boot = $os.LastBootUpTime
$uptime = if ($boot) { [math]::Round(((Get-Date) - $boot).TotalHours, 1) } else { 0 }
$totalRam = if ($cs.TotalPhysicalMemory) { [double]$cs.TotalPhysicalMemory } else { 0 }
$freeRamKB = if ($os.FreePhysicalMemory) { [double]$os.FreePhysicalMemory } else { 0 }
$freeRamBytes = $freeRamKB * 1KB
$usedPct = if ($totalRam -gt 0) { [math]::Round(($totalRam - $freeRamBytes) * 100 / $totalRam, 1) } else { 0 }
[pscustomobject]@{
  Hostname = [string]$env:COMPUTERNAME
  User = [string]$env:USERNAME
  OS = [string]$os.Caption
  OSVersion = [string]$os.Version
  Build = [string]$os.BuildNumber
  Manufacturer = [string]$cs.Manufacturer
  Model = [string]$cs.Model
  BootTime = if ($boot) { $boot.ToString('yyyy-MM-dd HH:mm:ss') } else { '' }
  UptimeHours = $uptime
  CpuName = if ($cpu) { ([string]$cpu.Name).Trim() } else { '' }
  CpuCores = if ($cpu) { [int]$cpu.NumberOfCores } else { 0 }
  CpuLogical = if ($cpu) { [int]$cpu.NumberOfLogicalProcessors } else { 0 }
  RamTotalGB = [math]::Round($totalRam / 1GB, 1)
  RamFreeGB = [math]::Round($freeRamBytes / 1GB, 1)
  RamUsedPct = $usedPct
  Gpus = $gpus
  Disks = $disks
}
"""
    return _check(run_json(script, timeout=45))


# ------------------------------------------------------------------ 2. 异常设备
def probe_device_errors() -> dict:
    script = r"""
$devices = @()
foreach ($d in @(Get-CimInstance Win32_PnPEntity -ErrorAction SilentlyContinue)) {
  $code = $d.ConfigManagerErrorCode
  if ($null -ne $code -and [int]$code -ne 0) {
    $devices += [pscustomobject]@{
      Name = [string]$d.Name
      InstanceId = [string]$d.DeviceID
      ErrorCode = [int]$code
      Class = [string]$d.PNPClass
      Status = [string]$d.Status
      Present = [bool]$d.Present
    }
  }
}
[pscustomobject]@{ Count = $devices.Count; Devices = $devices }
"""
    res = _check(run_json(script, timeout=60))
    for d in res.get("Devices") or []:
        if not (d.get("Name") or "").strip():
            d["Name"] = d.get("InstanceId") or "(未命名设备)"
        d["ErrorText"] = describe_error_code(d.get("ErrorCode"))
    # 有名称的真实设备排在前面
    devices = res.get("Devices") or []
    devices.sort(key=lambda d: (d.get("Name") == d.get("InstanceId"), d.get("ErrorCode") or 0))
    res["Devices"] = devices
    return res


# ------------------------------------------------------------------ 3. 设备详情（含驱动）
def probe_device_detail(keyword: str) -> dict:
    kw = (keyword or "").strip()
    if not kw:
        return {"Keyword": "", "Count": 0, "Matches": []}
    script = r"""
$kw = __KW__
$hits = @(Get-CimInstance Win32_PnPEntity -ErrorAction SilentlyContinue | Where-Object {
  ([string]$_.Name -like "*$kw*") -or ([string]$_.DeviceID -like "*$kw*")
} | Select-Object -First 2)
$allDrivers = $null
$matches = @()
foreach ($h in $hits) {
  $drv = $null
  try {
    $did = [string]$h.DeviceID
    $wqlDid = $did.Replace('\', '\\').Replace("'", "''")
    $drv = Get-CimInstance Win32_PnPSignedDriver -Filter ("DeviceID='" + $wqlDid + "'") -ErrorAction SilentlyContinue | Select-Object -First 1
  } catch {}
  if (-not $drv) {
    try {
      if ($null -eq $allDrivers) { $allDrivers = @(Get-CimInstance Win32_PnPSignedDriver -ErrorAction SilentlyContinue) }
      $drv = $allDrivers | Where-Object { [string]$_.DeviceID -eq [string]$h.DeviceID } | Select-Object -First 1
    } catch {}
  }
  $matches += [pscustomobject]@{
    Name = [string]$h.Name
    InstanceId = [string]$h.DeviceID
    Class = [string]$h.PNPClass
    Status = [string]$h.Status
    Present = [bool]$h.Present
    ErrorCode = [int]$h.ConfigManagerErrorCode
    Service = [string]$h.Service
    Manufacturer = [string]$h.Manufacturer
    DriverVersion = if ($drv) { [string]$drv.DriverVersion } else { '' }
    DriverProvider = if ($drv) { [string]$drv.DriverProviderName } else { '' }
    DriverDate = if ($drv -and $drv.DriverDate) { $drv.DriverDate.ToString('yyyy-MM-dd') } else { '' }
    InfName = if ($drv) { [string]$drv.InfName } else { '' }
  }
}
[pscustomobject]@{ Keyword = $kw; Count = $matches.Count; Matches = $matches }
"""
    script = script.replace("__KW__", ps_lit(kw))
    res = _check(run_json(script, timeout=90))
    for m in res.get("Matches") or []:
        m["ErrorText"] = describe_error_code(m.get("ErrorCode"))
    return res


# ------------------------------------------------------------------ 4. 磁盘与缓存
def probe_disk_space() -> dict:
    script = r"""
$dirs = @(
  @{ Key = '用户临时文件'; Path = $env:TEMP },
  @{ Key = '系统临时文件'; Path = (Join-Path $env:SystemRoot 'Temp') },
  @{ Key = '微信缓存(WeChat Files)'; Path = (Join-Path $env:USERPROFILE 'Documents\WeChat Files') },
  @{ Key = '微信缓存(xwechat_files)'; Path = (Join-Path $env:USERPROFILE 'Documents\xwechat_files') },
  @{ Key = '企业微信缓存'; Path = (Join-Path $env:USERPROFILE 'Documents\WXWork') },
  @{ Key = '钉钉缓存'; Path = (Join-Path $env:APPDATA 'DingTalk') },
  @{ Key = 'Windows更新缓存'; Path = (Join-Path $env:SystemRoot 'SoftwareDistribution\Download') },
  @{ Key = '回收站'; Path = 'C:\$Recycle.Bin' }
)
$caches = @()
foreach ($d in $dirs) {
  try {
    if ($d.Path -and (Test-Path -LiteralPath $d.Path -ErrorAction SilentlyContinue)) {
      $sum = 0
      foreach ($f in @(Get-ChildItem -LiteralPath $d.Path -Recurse -Force -File -ErrorAction SilentlyContinue)) { $sum += $f.Length }
      $caches += [pscustomobject]@{ Name = $d.Key; Path = [string]$d.Path; SizeMB = [math]::Round($sum / 1MB, 1) }
    }
  } catch {}
}
$caches = @($caches | Sort-Object -Property SizeMB -Descending)
# 回收站项目数/条目（内置可信 COM 查询；只读，不经过 run_readonly_query 只读保护）
# 这样模型无需自己写 New-Object -ComObject Shell.Application（该写法会被只读保护拦截）
$rbCount = $null; $rbItems = @(); $rbError = ''; $rbTotalBytes = 0.0
try {
  $sh = New-Object -ComObject Shell.Application
  $rb = $sh.Namespace(10)
  if ($null -ne $rb) {
    $all = @($rb.Items())
    $rbCount = $all.Count
    foreach ($it in $all) {
      try { $rbTotalBytes += [double]$it.Size } catch {}
    }
    foreach ($it in @($all | Select-Object -First 20)) {
      $szkb = 0.0
      try { $szkb = [math]::Round([double]$it.Size / 1KB, 1) } catch {}
      $rbItems += [pscustomobject]@{ Name = [string]$it.Name; Path = [string]$it.Path; SizeKB = $szkb }
    }
  } else { $rbCount = 0 }
} catch {
  $rbError = [string]$_.Exception.Message
}
if ($null -eq $rbCount) {
  # COM 不可用时回退：统计各磁盘 $Recycle.Bin 下 $I* 元数据文件数量与 $R* 数据大小
  try {
    $n = 0
    foreach ($drv in @(Get-PSDrive -PSProvider FileSystem -ErrorAction SilentlyContinue)) {
      $rbin = Join-Path ($drv.Root) '$Recycle.Bin'
      foreach ($si in @(Get-ChildItem -LiteralPath $rbin -Force -Directory -ErrorAction SilentlyContinue)) {
        $n += @(Get-ChildItem -LiteralPath $si.FullName -Force -File -Filter '$I*' -ErrorAction SilentlyContinue).Count
        foreach ($rf in @(Get-ChildItem -LiteralPath $si.FullName -Force -File -Filter '$R*' -ErrorAction SilentlyContinue)) { $rbTotalBytes += [double]$rf.Length }
      }
    }
    $rbCount = $n
  } catch {}
}
if ($null -ne $rbCount) {
  $rbMB = [math]::Round($rbTotalBytes / 1MB, 1)
  $hasRb = $false
  foreach ($c in $caches) { if ($c.Name -eq '回收站') { $c.SizeMB = $rbMB; $hasRb = $true } }
  if (-not $hasRb) { $caches += [pscustomobject]@{ Name = '回收站'; Path = '(所有磁盘回收站)'; SizeMB = $rbMB } }
  $caches = @($caches | Sort-Object -Property SizeMB -Descending)
}
[pscustomobject]@{ Caches = $caches; RecycleBinCount = $rbCount; RecycleBinItems = @($rbItems); RecycleBinError = $rbError }
"""
    res = _check(run_json(script, timeout=60))
    overview = probe_system_overview()
    return {"Caches": res.get("Caches") or [], "Disks": overview.get("Disks") or [],
            "RecycleBinCount": res.get("RecycleBinCount"), "RecycleBinItems": res.get("RecycleBinItems") or [],
            "RecycleBinError": res.get("RecycleBinError") or ""}


# ------------------------------------------------------------------ 5. 事件日志
def probe_events(log_name: str = "System", days: int = 7, include_warnings: bool = False, max_events: int = 25) -> dict:
    log_name = log_name if log_name in ("System", "Application") else "System"
    try:
        days = max(1, min(30, int(days)))
        max_events = max(1, min(60, int(max_events)))
    except Exception:
        days, max_events = 7, 25
    levels = "@(1,2,3)" if include_warnings else "@(1,2)"
    script = r"""
$start = (Get-Date).AddDays(-__DAYS__)
$levels = __LEVELS__
$events = @()
try {
  $raw = @(Get-WinEvent -FilterHashtable @{ LogName = __LOG__; StartTime = $start; Level = $levels } -MaxEvents __MAX__ -ErrorAction SilentlyContinue)
  foreach ($e in $raw) {
    $msg = ''
    try { $msg = (([string]$e.Message) -replace '\s+', ' ').Trim() } catch {}
    if ($msg.Length -gt 180) { $msg = $msg.Substring(0, 180) + '…' }
    $events += [pscustomobject]@{
      Time = $e.TimeCreated.ToString('MM-dd HH:mm')
      Id = [int]$e.Id
      Level = [string]$e.LevelDisplayName
      Provider = [string]$e.ProviderName
      Message = $msg
    }
  }
} catch {}
[pscustomobject]@{ LogName = __LOG__; Days = __DAYS__; Count = $events.Count; Events = $events }
"""
    script = (script.replace("__DAYS__", str(days)).replace("__LEVELS__", levels)
              .replace("__MAX__", str(max_events)).replace("__LOG__", ps_lit(log_name)))
    return _check(run_json(script, timeout=60))


# ------------------------------------------------------------------ 6. 崩溃与蓝屏
_WER_NON_APP_EVENTS = {"livekernelevent", "bluescreen", "livekerneldump", "watchdog", "ucmucsi"}


def _clean_crash_app_name(value) -> str:
    """把崩溃事件里的应用名/路径归一为文件名；数字/十六进制等非应用值返回空字符串。"""
    s = str(value or "").strip().strip('"').strip("'").strip()
    if not s:
        return ""
    for sep in ("\\", "/"):
        if sep in s:
            s = s.rsplit(sep, 1)[-1]
    s = s.strip().strip('"').strip("'").strip()
    if not s or s.isdigit():
        return ""
    if re.fullmatch(r"0[xX][0-9a-fA-F]+", s) or (re.fullmatch(r"[0-9a-fA-F]{3,}", s) and "." not in s):
        return ""
    return s


def _refine_crash_records(records) -> list:
    """清洗并去重应用崩溃记录。

    - Application Error / Application Hang：应用名在 Properties[0]（脚本已写到 App）；
    - Windows Error Reporting（Event 1001）：应用名在消息的 Problem signature: P1；
      LiveKernelEvent / BlueScreen 等系统/内核事件不算应用崩溃，剔除；
    - 同一次崩溃常同时写入 Application Error 和两条 WER（type 0 / type 5），按「应用 + 分钟」去重。
    """
    out: list = []
    seen: set = set()
    for r in records or []:
        if not isinstance(r, dict):
            continue
        provider = str(r.get("Provider") or "")
        app = _clean_crash_app_name(r.get("App"))
        p1 = _clean_crash_app_name(r.get("P1"))
        event_name = str(r.get("EventName") or "").strip()
        if provider == "Windows Error Reporting":
            if event_name.lower() in _WER_NON_APP_EVENTS:
                continue
            if not app:
                app = p1
        elif not app:
            app = p1
        minute = str(r.get("Minute") or r.get("Time") or "")
        key = (app.lower(), minute)
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "Time": str(r.get("Time") or ""),
            "Id": r.get("Id"),
            "Provider": provider,
            "App": app,
            "Message": str(r.get("Message") or ""),
        })
    return out


def probe_app_crashes(days: int = 7) -> dict:
    try:
        days = max(1, min(30, int(days)))
    except Exception:
        days = 7
    script = r"""
$start = (Get-Date).AddDays(-__DAYS__)
$crashes = @()
try {
  $raw = @(Get-WinEvent -FilterHashtable @{ LogName = 'Application'; StartTime = $start; Id = @(1000, 1001, 1002) } -MaxEvents 200 -ErrorAction SilentlyContinue | Where-Object { $_.ProviderName -in @('Application Error', 'Application Hang', 'Windows Error Reporting') })
  foreach ($e in $raw | Select-Object -First 120) {
    $app = ''
    $p1 = ''
    $eventName = ''
    $props = @()
    try { foreach ($p in $e.Properties) { $props += [string]$p.Value } } catch {}
    $msg = ''
    try { $msg = (([string]$e.Message) -replace '\s+', ' ').Trim() } catch {}
    if ([string]$e.ProviderName -eq 'Windows Error Reporting') {
      if ($props.Count -gt 2) { $eventName = [string]$props[2] }
      if ($msg -match 'Event Name:\s*([^\s]+)') { $eventName = $Matches[1] }
      if ($msg -match 'P1:\s*([^\s]+)') { $p1 = $Matches[1] }
    } else {
      if ($props.Count -gt 0) { $app = [string]$props[0] }
      if (-not $app -and $msg -match 'Faulting application name:\s*([^,\s]+)') { $app = $Matches[1] }
    }
    if ($msg.Length -gt 180) { $msg = $msg.Substring(0, 180) + '…' }
    $crashes += [pscustomobject]@{
      Time = $e.TimeCreated.ToString('MM-dd HH:mm')
      Minute = $e.TimeCreated.ToString('yyyy-MM-dd HH:mm')
      Id = [int]$e.Id
      Provider = [string]$e.ProviderName
      App = $app
      P1 = $p1
      EventName = $eventName
      Message = $msg
    }
  }
} catch {}
$minidumps = @()
try {
  $mdDir = Join-Path $env:SystemRoot 'Minidump'
  if (Test-Path -LiteralPath $mdDir) {
    foreach ($m in @(Get-ChildItem -LiteralPath $mdDir -Filter '*.dmp' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 10)) {
      $minidumps += [pscustomobject]@{ Name = $m.Name; Time = $m.LastWriteTime.ToString('yyyy-MM-dd HH:mm'); SizeKB = [math]::Round($m.Length / 1KB, 0) }
    }
  }
} catch {}
$bugchecks = @()
try {
  $bc = @(Get-WinEvent -FilterHashtable @{ LogName = 'System'; StartTime = $start; Id = 1001 } -MaxEvents 20 -ErrorAction SilentlyContinue | Where-Object { [string]$_.ProviderName -like '*WER-SystemErrorReporting*' -or ([string]$_.Message -match 'bugcheck|蓝屏|错误检查') })
  foreach ($b in $bc) {
    $msg = ''
    try { $msg = (([string]$b.Message) -replace '\s+', ' ').Trim() } catch {}
    if ($msg.Length -gt 200) { $msg = $msg.Substring(0, 200) + '…' }
    $bugchecks += [pscustomobject]@{ Time = $b.TimeCreated.ToString('MM-dd HH:mm'); Message = $msg }
  }
} catch {}
[pscustomobject]@{ Days = __DAYS__; Crashes = $crashes; Minidumps = $minidumps; BugChecks = $bugchecks }
"""
    script = script.replace("__DAYS__", str(days))
    res = _check(run_json(script, timeout=60))
    res["Crashes"] = _refine_crash_records(res.get("Crashes") or [])
    return res


# ------------------------------------------------------------------ 7. 启动项与进程
def probe_startup_items() -> dict:
    script = r"""
$runKeys = @(
  'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run',
  'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce',
  'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run',
  'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run',
  'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce'
)
$reg = @()
foreach ($p in $runKeys) {
  try {
    if (Test-Path -LiteralPath $p) {
      $item = Get-Item -LiteralPath $p -ErrorAction SilentlyContinue
      if ($item) {
        foreach ($n in $item.GetValueNames()) {
          $v = [string]$item.GetValue($n)
          $scope = if ($p.StartsWith('HKLM')) { 'HKLM' } else { 'HKCU' }
          $reg += [pscustomobject]@{ Scope = $scope; Name = $n; Command = $v }
        }
      }
    }
  } catch {}
}
$files = @()
foreach ($f in @([Environment]::GetFolderPath('Startup'), [Environment]::GetFolderPath('CommonStartup'))) {
  try {
    if ($f -and (Test-Path -LiteralPath $f)) {
      foreach ($x in @(Get-ChildItem -LiteralPath $f -File -ErrorAction SilentlyContinue)) {
        if ($x.Name -ne 'desktop.ini') { $files += [pscustomobject]@{ Name = $x.Name; Path = $x.FullName } }
      }
    }
  } catch {}
}
$procs = @()
foreach ($pr in @(Get-Process -ErrorAction SilentlyContinue | Sort-Object -Property WorkingSet64 -Descending | Select-Object -First 8)) {
  $procs += [pscustomobject]@{ Name = [string]$pr.ProcessName; MemMB = [math]::Round($pr.WorkingSet64 / 1MB, 0) }
}
[pscustomobject]@{ Registry = $reg; StartupFolders = $files; TopProcesses = $procs }
"""
    return _check(run_json(script, timeout=60))


# ------------------------------------------------------------------ 8. 网络状态
def probe_network_status() -> dict:
    script = r"""
# 使用 Win32_NetworkAdapterConfiguration（~0.4s），比 Get-NetIPConfiguration（可能 10s+）快很多
$netAdapters = @{}
foreach ($na in @(Get-CimInstance Win32_NetworkAdapter -ErrorAction SilentlyContinue)) { $netAdapters[[int]$na.Index] = $na }
$adapters = @()
foreach ($c in @(Get-CimInstance Win32_NetworkAdapterConfiguration -ErrorAction SilentlyContinue | Where-Object { $_.IPEnabled -eq $true })) {
  $na = $netAdapters[[int]$c.Index]
  $name = if ($na -and $na.NetConnectionID) { [string]$na.NetConnectionID } else { [string]$c.Description }
  $status = 'Up'
  if ($na) {
    $ncs = [int]$na.NetConnectionStatus
    if ($ncs -eq 2) { $status = 'Up' }
    elseif ($ncs -eq 7) { $status = 'MediaDisconnected' }
    elseif ($ncs -eq 0) { $status = 'Disconnected' }
    else { $status = 'State' + $ncs }
  }
  $ips = @($c.IPAddress | Where-Object { $_ -match '^\d+\.\d+\.\d+\.\d+$' }) -join ', '
  $gws = @($c.DefaultIPGateway | Where-Object { $_ }) -join ', '
  $dns = @($c.DNSServerSearchOrder | Where-Object { $_ -match '^\d+\.\d+\.\d+\.\d+$' }) -join ', '
  $adapters += [pscustomobject]@{
    Name = $name
    Description = [string]$c.Description
    Status = $status
    IPv4 = $ips
    Gateway = $gws
    DNS = $dns
  }
}
$proxyEnable = 0; $proxyServer = ''; $pac = ''; $bypass = ''
try {
  $inet = Get-ItemProperty -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' -ErrorAction SilentlyContinue
  if ($inet) {
    $proxyEnable = [int]$inet.ProxyEnable
    $proxyServer = [string]$inet.ProxyServer
    $pac = [string]$inet.AutoConfigURL
    $bypass = [string]$inet.ProxyOverride
  }
} catch {}
$hostsPath = Join-Path $env:SystemRoot 'System32\drivers\etc\hosts'
$hostsCount = 0; $hostsEntries = @()
try {
  if (Test-Path -LiteralPath $hostsPath) {
    foreach ($line in @(Get-Content -LiteralPath $hostsPath -ErrorAction SilentlyContinue)) {
      $t = [string]$line
      $t = $t.Trim()
      if ($t -and -not $t.StartsWith('#')) {
        $hostsCount++
        if ($hostsEntries.Count -lt 20) { $hostsEntries += $t }
      }
    }
  }
} catch {}
$gw = ''
foreach ($a in $adapters) {
  if ($a.Gateway) { $gw = @($a.Gateway -split ',')[0].Trim(); break }
}
$gatewayOk = $null
if ($gw) {
  try {
    $ping = New-Object System.Net.NetworkInformation.Ping
    $reply = $ping.Send($gw, 1500)
    $gatewayOk = ($reply.Status -eq 'Success')
  } catch { $gatewayOk = $false }
}
$dnsOk = $false
try {
  $task = [System.Net.Dns]::GetHostAddressesAsync('www.baidu.com')
  if ($task.Wait(3000) -and $task.Result.Count -gt 0) { $dnsOk = $true }
} catch { $dnsOk = $false }
[pscustomobject]@{
  Adapters = $adapters
  Proxy = [pscustomobject]@{ ProxyEnable = $proxyEnable; ProxyServer = $proxyServer; AutoConfigURL = $pac; Bypass = $bypass }
  Hosts = [pscustomobject]@{ Count = $hostsCount; Entries = $hostsEntries }
  Gateway = $gw
  GatewayReachable = $gatewayOk
  DnsResolvable = $dnsOk
}
"""
    return _check(run_json(script, timeout=60))


# ------------------------------------------------------------------ 9. 监听端口
def probe_ports_listening() -> dict:
    script = r"""
$procMap = @{}
foreach ($pr in @(Get-Process -ErrorAction SilentlyContinue)) { $procMap[[int]$pr.Id] = [string]$pr.ProcessName }
$listen = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue)
$seen = @{}
$rows = @()
foreach ($c in $listen) {
  $port = [int]$c.LocalPort
  if ($seen.ContainsKey($port)) { continue }
  $seen[$port] = $true
  $pn = '?'
  $opid = [int]$c.OwningProcess
  if ($procMap.ContainsKey($opid)) { $pn = $procMap[$opid] }
  $rows += [pscustomobject]@{ Port = $port; Address = [string]$c.LocalAddress; PID = $opid; Process = $pn }
}
$rows = @($rows | Sort-Object -Property Port)
$est = 0
try { $est = @(Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue).Count } catch {}
[pscustomobject]@{ ListeningCount = $rows.Count; EstablishedCount = $est; Ports = $rows }
"""
    return _check(run_json(script, timeout=60))


# ------------------------------------------------------------------ 10. 服务状态
def probe_services_status(keyword: str = "") -> dict:
    kw = (keyword or "").strip()
    script = r"""
$kw = __KW__
$auto = @()
foreach ($s in @(Get-CimInstance Win32_Service -Filter "StartMode='Auto'" -ErrorAction SilentlyContinue)) {
  if ($s.State -ne 'Running') {
    $auto += [pscustomobject]@{ Name = [string]$s.Name; DisplayName = [string]$s.DisplayName; State = [string]$s.State; Path = [string]$s.PathName }
  }
}
$matches = @()
if ($kw) {
  foreach ($s in @(Get-CimInstance Win32_Service -ErrorAction SilentlyContinue)) {
    if (([string]$s.Name -like ('*' + $kw + '*')) -or ([string]$s.DisplayName -like ('*' + $kw + '*'))) {
      $matches += [pscustomobject]@{ Name = [string]$s.Name; DisplayName = [string]$s.DisplayName; State = [string]$s.State; StartMode = [string]$s.StartMode; StartName = [string]$s.StartName; Path = [string]$s.PathName }
      if ($matches.Count -ge 40) { break }
    }
  }
}
$errs = @()
try {
  $start = (Get-Date).AddDays(-7)
  $ev = @()
  try {
    $ev = @(Get-WinEvent -FilterHashtable @{ LogName = 'System'; ProviderName = 'Service Control Manager'; StartTime = $start } -MaxEvents 60 -ErrorAction SilentlyContinue | Where-Object { $_.Id -in @(7000, 7001, 7023, 7024, 7031, 7034) })
  } catch {}
  foreach ($e in $ev) {
    $msg = ''
    try { $msg = (([string]$e.Message) -replace '\s+', ' ').Trim() } catch {}
    if ($msg.Length -gt 180) { $msg = $msg.Substring(0, 180) + '…' }
    $errs += [pscustomobject]@{ Time = $e.TimeCreated.ToString('MM-dd HH:mm'); Id = [int]$e.Id; Message = $msg }
  }
} catch {}
[pscustomobject]@{ Keyword = $kw; Matches = $matches; AutoNotRunning = $auto; RecentErrors = $errs }
"""
    script = script.replace("__KW__", ps_lit(kw))
    return _check(run_json(script, timeout=60))


# ------------------------------------------------------------------ 11. 打印机
def probe_printer_status() -> dict:
    script = r"""
$printers = @()
foreach ($p in @(Get-CimInstance Win32_Printer -ErrorAction SilentlyContinue)) {
  $printers += [pscustomobject]@{
    Name = [string]$p.Name
    Default = [bool]$p.Default
    Shared = [bool]$p.Shared
    WorkOffline = [bool]$p.WorkOffline
    Status = [string]$p.PrinterStatus
    ErrorState = [string]$p.DetectedErrorState
    Driver = [string]$p.DriverName
    Port = [string]$p.PortName
  }
}
$jobs = @()
try {
  foreach ($j in @(Get-CimInstance Win32_PrintJob -ErrorAction SilentlyContinue)) {
    $jobs += [pscustomobject]@{ Document = [string]$j.Document; JobStatus = [string]$j.JobStatus; TotalPages = [int]$j.TotalPages }
  }
} catch {}
$spooler = 'Unknown'
try { $spooler = [string](Get-Service -Name Spooler -ErrorAction SilentlyContinue).Status } catch {}
[pscustomobject]@{ Spooler = $spooler; Printers = $printers; Jobs = $jobs }
"""
    return _check(run_json(script, timeout=45))


# ------------------------------------------------------------------ 12. 电源/休眠事件
def probe_power_events() -> dict:
    script = r"""
$lastWake = ''
try { $lastWake = (& powercfg /lastwake 2>&1 | Out-String).Trim() } catch {}
$events = @()
try {
  $start = (Get-Date).AddDays(-7)
  $ev = @(Get-WinEvent -FilterHashtable @{ LogName = 'System'; StartTime = $start; Id = @(41, 42, 107, 109, 1074) } -MaxEvents 40 -ErrorAction SilentlyContinue)
  foreach ($e in $ev) {
    $msg = ''
    try { $msg = (([string]$e.Message) -replace '\s+', ' ').Trim() } catch {}
    if ($msg.Length -gt 160) { $msg = $msg.Substring(0, 160) + '…' }
    $events += [pscustomobject]@{ Time = $e.TimeCreated.ToString('MM-dd HH:mm'); Id = [int]$e.Id; Provider = [string]$e.ProviderName; Message = $msg }
  }
} catch {}
[pscustomobject]@{ LastWake = $lastWake; Events = $events }
"""
    return _check(run_json(script, timeout=60))

# ================================================================== 只读查询工具（文件 / 软件 / 硬件 / 进程 / 网络）
_PS_PATH_HELPER = r"""
function Resolve-ItexePath([string]$inputPath) {
  $s = [string]$inputPath
  if ($null -eq $s) { $s = '' }
  $s = $s.Trim().Trim('"').Trim("'")
  if (-not $s) { $s = '~' }
  $profileDir = [Environment]::GetFolderPath('UserProfile')
  $dl = ''
  try {
    $sf = Get-ItemProperty -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders' -ErrorAction SilentlyContinue
    if ($sf) { $dl = [Environment]::ExpandEnvironmentVariables([string]$sf.'{374DE290-123F-4565-9164-39C4925E467B}') }
  } catch {}
  if (-not $dl -or -not (Test-Path -LiteralPath $dl)) { $dl = Join-Path $profileDir 'Downloads' }
  $map = @{
    '~' = $profileDir; 'home' = $profileDir; '用户目录' = $profileDir; '用户主目录' = $profileDir;
    'downloads' = $dl; 'download' = $dl; '下载' = $dl; '下载目录' = $dl;
    'desktop' = [Environment]::GetFolderPath('Desktop'); '桌面' = [Environment]::GetFolderPath('Desktop');
    'documents' = [Environment]::GetFolderPath('Personal'); '文档' = [Environment]::GetFolderPath('Personal');
    'pictures' = [Environment]::GetFolderPath('MyPictures'); '图片' = [Environment]::GetFolderPath('MyPictures');
    'music' = [Environment]::GetFolderPath('MyMusic'); '音乐' = [Environment]::GetFolderPath('MyMusic');
    'videos' = [Environment]::GetFolderPath('MyVideos'); '视频' = [Environment]::GetFolderPath('MyVideos');
    'startup' = [Environment]::GetFolderPath('Startup'); '启动' = [Environment]::GetFolderPath('Startup'); '启动文件夹' = [Environment]::GetFolderPath('Startup');
    'temp' = $env:TEMP; '临时' = $env:TEMP; '临时目录' = $env:TEMP;
    'windows' = $env:SystemRoot; '系统目录' = $env:SystemRoot;
    'programfiles' = $env:ProgramFiles; 'program files' = $env:ProgramFiles;
    'recyclebin' = 'C:\$Recycle.Bin'; '回收站' = 'C:\$Recycle.Bin'
  }
  $key = $s.ToLowerInvariant()
  if ($map.ContainsKey($key)) {
    $s = [string]$map[$key]
  } elseif ($s.Contains('%')) {
    $s = [Environment]::ExpandEnvironmentVariables($s)
  }
  if ($s.StartsWith('~/') -or $s.StartsWith('~\')) { $s = Join-Path $profileDir $s.Substring(2) }
  elseif ($s.StartsWith('~')) { $s = $profileDir }
  $s = $s.Replace('/', '\')
  # 支持「别名\文件名」形式（如 图片\截图.png、桌面\报错.png、下载\日志.txt）
  if (-not $map.ContainsKey($key)) {
    $sep = $s.IndexOf('\')
    if ($sep -gt 0) {
      $head = $s.Substring(0, $sep).ToLowerInvariant()
      if ($map.ContainsKey($head)) { $s = Join-Path ([string]$map[$head]) $s.Substring($sep + 1) }
    }
  }
  if ($s -match '^[A-Za-z]:$') { $s = $s + '\' }
  if (-not [IO.Path]::IsPathRooted($s)) { $s = Join-Path $profileDir $s }
  try { $s = [IO.Path]::GetFullPath($s) } catch {}
  return $s
}
"""


def _clamp_int(value, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(value)))
    except Exception:  # noqa: BLE001
        return default


def probe_list_directory(path: str = "", pattern: str = "*", recursive: bool = False,
                         max_items: int = 40, sort_by: str = "name", depth: int = 0) -> dict:
    """列出目录内容（只读）。path 支持中文别名：下载/桌面/文档/图片/视频/音乐/临时/用户目录/启动 或绝对路径。"""
    pattern = (pattern or "*").strip() or "*"
    max_items = _clamp_int(max_items, 1, 100, 40)
    depth = _clamp_int(depth, 0, 12, 0)
    sort_by = sort_by if sort_by in ("name", "size", "modified") else "name"
    script = _PS_PATH_HELPER + r"""
$root = Resolve-ItexePath(__PATH__)
if (-not (Test-Path -LiteralPath $root)) {
  [pscustomobject]@{ Path = $root; Exists = $false; Error = '目录不存在'; Count = 0; Items = @() }
  return
}
if (-not (Test-Path -LiteralPath $root -PathType Container)) {
  [pscustomobject]@{ Path = $root; Exists = $false; Error = '路径不是目录'; Count = 0; Items = @() }
  return
}
$pat = __PATTERN__
$recursive = __RECURSIVE__
$depth = __DEPTH__
$max = __MAX__
$sort = __SORT__
$gci = @{ LiteralPath = $root; Force = $true; ErrorAction = 'SilentlyContinue' }
if ($recursive) {
  $gci['Recurse'] = $true
  if ($depth -gt 0) { $gci['Depth'] = $depth }
}
$raw = @(Get-ChildItem @gci | Where-Object { $_.Name -like $pat })
$files = 0; $dirs = 0; $total = [double]0
$rows = @()
foreach ($f in $raw) {
  $isDir = [bool]$f.PSIsContainer
  $len = 0.0
  if (-not $isDir) { $len = [double]$f.Length; $files++; $total += $len } else { $dirs++ }
  $rows += [pscustomobject]@{
    Name = [string]$f.Name
    Type = if ($isDir) { 'folder' } else { 'file' }
    SizeMB = if ($isDir) { 0 } else { [math]::Round($len / 1MB, 2) }
    Modified = if ($f.LastWriteTime) { $f.LastWriteTime.ToString('yyyy-MM-dd HH:mm') } else { '' }
    Extension = if ($isDir) { '' } else { [string]$f.Extension }
    Path = [string]$f.FullName
  }
}
if ($sort -eq 'size') {
  $rows = @($rows | Sort-Object -Property @{ Expression = { [double]$_.SizeMB }; Descending = $true })
} elseif ($sort -eq 'modified') {
  $rows = @($rows | Sort-Object -Property @{ Expression = { [string]$_.Modified }; Descending = $true })
} else {
  $folders = @($rows | Where-Object { $_.Type -eq 'folder' } | Sort-Object -Property Name)
  $fs = @($rows | Where-Object { $_.Type -eq 'file' } | Sort-Object -Property Name)
  $rows = @($folders + $fs)
}
$count = $rows.Count
if ($count -gt $max) { $rows = @($rows | Select-Object -First $max) }
[pscustomobject]@{
  Path = $root
  Exists = $true
  Error = ''
  Recursive = $recursive
  Pattern = $pat
  Count = $count
  TotalFiles = $files
  TotalDirs = $dirs
  TotalSizeMB = [math]::Round($total / 1MB, 2)
  Truncated = ($count -gt $max)
  Items = $rows
}
"""
    script = (script.replace("__PATH__", ps_lit(path))
              .replace("__PATTERN__", ps_lit(pattern))
              .replace("__RECURSIVE__", "$true" if recursive else "$false")
              .replace("__DEPTH__", str(depth))
              .replace("__MAX__", str(max_items))
              .replace("__SORT__", ps_lit(sort_by)))
    return _check(run_json(script, timeout=90))


def probe_find_large_files(path: str = "", top: int = 10, min_size_mb: float = 0,
                           pattern: str = "*", recursive: bool = True, depth: int = 0) -> dict:
    """在目录中查找最大的文件（只读，直接返回路径/大小/修改时间）。"""
    top = _clamp_int(top, 1, 30, 10)
    try:
        min_size_mb = max(0.0, float(min_size_mb or 0))
    except Exception:  # noqa: BLE001
        min_size_mb = 0.0
    depth = _clamp_int(depth, 0, 12, 0)
    pattern = (pattern or "*").strip() or "*"
    script = _PS_PATH_HELPER + r"""
$root = Resolve-ItexePath(__PATH__)
if (-not (Test-Path -LiteralPath $root -PathType Container)) {
  [pscustomobject]@{ Path = $root; Exists = $false; Error = '目录不存在'; Count = 0; Items = @() }
  return
}
$pat = __PATTERN__
$minBytes = [double]__MINMB__ * 1MB
$max = __TOP__
$recursive = __RECURSIVE__
$depth = __DEPTH__
$gci = @{ LiteralPath = $root; Force = $true; File = $true; ErrorAction = 'SilentlyContinue' }
if ($recursive) {
  $gci['Recurse'] = $true
  if ($depth -gt 0) { $gci['Depth'] = $depth }
}
$count = 0; $total = [double]0; $limited = $false
# 只把 FileInfo 引用放进 ArrayList（不逐个创建对象），排序取前 N 后再生成结果，几万个文件也只需 1-2 秒
$cands = New-Object System.Collections.ArrayList
foreach ($f in @(Get-ChildItem @gci)) {
  if ($pat -ne '*' -and -not ($f.Name -like $pat)) { continue }
  $len = [double]$f.Length
  if ($len -lt $minBytes) { continue }
  $count++; $total += $len
  [void]$cands.Add($f)
  if ($cands.Count -ge 100000) { $limited = $true; break }
}
$top = @($cands | Sort-Object -Property Length -Descending | Select-Object -First $max)
$rows = @()
foreach ($f in $top) {
  $rows += [pscustomobject]@{
    Name = [string]$f.Name
    Path = [string]$f.FullName
    SizeMB = [math]::Round([double]$f.Length / 1MB, 2)
    Modified = if ($f.LastWriteTime) { $f.LastWriteTime.ToString('yyyy-MM-dd HH:mm') } else { '' }
    Extension = [string]$f.Extension
  }
}
[pscustomobject]@{
  Path = $root
  Exists = $true
  Error = ''
  Recursive = $recursive
  Pattern = $pat
  Count = $count
  CountLimited = $limited
  TotalSizeMB = [math]::Round($total / 1MB, 2)
  Items = $rows
}
"""
    script = (script.replace("__PATH__", ps_lit(path))
              .replace("__PATTERN__", ps_lit(pattern))
              .replace("__MINMB__", repr(min_size_mb))
              .replace("__TOP__", str(top))
              .replace("__RECURSIVE__", "$true" if recursive else "$false")
              .replace("__DEPTH__", str(depth)))
    return _check(run_json(script, timeout=120))


def probe_search_files(pattern: str, path: str = "", days: int = 0, max_results: int = 30) -> dict:
    """按文件名通配符搜索文件（只读），可按最近 N 天修改过滤。"""
    pattern = (pattern or "").strip()
    if not pattern:
        return {"Error": "缺少文件名关键字或通配符（如 *.pdf 或 *报告*）", "Items": [], "Count": 0}
    if "*" not in pattern and "?" not in pattern:
        pattern = "*" + pattern + "*"
    days = _clamp_int(days, 0, 3650, 0)
    max_results = _clamp_int(max_results, 1, 100, 30)
    script = _PS_PATH_HELPER + r"""
$root = Resolve-ItexePath(__PATH__)
if (-not (Test-Path -LiteralPath $root -PathType Container)) {
  [pscustomobject]@{ Path = $root; Exists = $false; Error = '目录不存在'; Count = 0; Items = @() }
  return
}
$pat = __PATTERN__
$days = __DAYS__
$max = __MAX__
$since = $null
if ($days -gt 0) { $since = (Get-Date).AddDays(-$days) }
$count = 0
$cands = New-Object System.Collections.ArrayList
foreach ($f in @(Get-ChildItem -LiteralPath $root -Recurse -Force -File -ErrorAction SilentlyContinue)) {
  if (-not ($f.Name -like $pat)) { continue }
  if ($since -and $f.LastWriteTime -lt $since) { continue }
  $count++
  [void]$cands.Add($f)
  if ($cands.Count -ge 5000) { break }
}
$top = @($cands | Sort-Object -Property LastWriteTime -Descending | Select-Object -First $max)
$rows = @()
foreach ($f in $top) {
  $rows += [pscustomobject]@{
    Name = [string]$f.Name
    Path = [string]$f.FullName
    SizeMB = [math]::Round([double]$f.Length / 1MB, 2)
    Modified = if ($f.LastWriteTime) { $f.LastWriteTime.ToString('yyyy-MM-dd HH:mm') } else { '' }
    Extension = [string]$f.Extension
  }
}
[pscustomobject]@{ Path = $root; Exists = $true; Error = ''; Pattern = $pat; Days = $days; Count = $count; Truncated = ($count -gt $max); Items = $rows }
"""
    script = (script.replace("__PATH__", ps_lit(path))
              .replace("__PATTERN__", ps_lit(pattern))
              .replace("__DAYS__", str(days))
              .replace("__MAX__", str(max_results)))
    return _check(run_json(script, timeout=120))


def probe_folder_sizes(path: str = "", top: int = 10, budget_sec: int = 60) -> dict:
    """统计目录下各子文件夹的总大小（只读）。

    用系统自带的 robocopy /L 原生扫描（/MT:32 多线程枚举 + /XJ 跳过 junction/符号链接，避免死循环）：
    实测整个用户目录约 6 秒、C:\\ 根目录约 18 秒，比单线程 robocopy 快 4~8 倍；
    整体仍保留时间预算（默认 60 秒）：超大目录超出预算时返回已统计的部分并说明剩余未完成的文件夹，
    无权限访问的文件夹单独列为 Unreadable，不再笼统报“探测失败”。
    """
    top = _clamp_int(top, 1, 30, 10)
    budget_sec = _clamp_int(budget_sec, 10, 120, 60)
    script = _PS_PATH_HELPER + r"""
$root = Resolve-ItexePath(__PATH__)
if (-not (Test-Path -LiteralPath $root -PathType Container)) {
  [pscustomobject]@{ Path = $root; Exists = $false; Error = '目录不存在'; Folders = @(); Count = 0 }
  return
}
$top = __TOP__
$budgetSec = __BUDGET__
$robocopy = Join-Path $env:SystemRoot 'System32\robocopy.exe'
$swAll = [System.Diagnostics.Stopwatch]::StartNew()
$dirs = @(Get-ChildItem -LiteralPath $root -Force -Directory -ErrorAction SilentlyContinue | Where-Object { -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) })
function Measure-WithRobocopy([string]$dir, [int]$timeoutMs) {
  try {
    $darg = $dir
    if ($darg.EndsWith(':\')) { $darg = $darg + '.' }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $robocopy
    # /MT:32：robocopy 在 /L 仅枚举模式下也会多线程并行遍历，AppData/WinSxS 可提速 4~8 倍
    $psi.Arguments = '"' + $darg + '" NULL /L /S /XJ /BYTES /NFL /NDL /NJH /NP /R:0 /W:0 /MT:32'
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $p = [System.Diagnostics.Process]::Start($psi)
    $outTask = $p.StandardOutput.ReadToEndAsync()
    $errTask = $p.StandardError.ReadToEndAsync()
    if (-not $p.WaitForExit([int]$timeoutMs)) {
      try { $p.Kill() } catch {}
      return @{ Ok = $false; TimedOut = $true }
    }
    $txt = ''
    try { $txt = $outTask.Result } catch {}
    $nums = @()
    foreach ($line in ($txt -split "`r?`n")) {
      if ($line -match '^\s*[^\d:]+\:\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)') {
        $nums += ,@([double]$Matches[1], [double]$Matches[2], [double]$Matches[3])
      }
    }
    if ($nums.Count -ge 3) {
      return @{ Ok = $true; TimedOut = $false; Bytes = [double]$nums[2][0]; Files = [long]$nums[1][0] }
    }
    return @{ Ok = $false; TimedOut = $false; ExitCode = $p.ExitCode }
  } catch { return @{ Ok = $false; TimedOut = $false; ExitCode = -1 } }
}
$rows = @(); $total = [double]0; $pending = @(); $unreadable = @(); $haveRc = Test-Path -LiteralPath $robocopy -PathType Leaf
foreach ($d in $dirs) {
  $remainMs = [int](($budgetSec - $swAll.Elapsed.TotalSeconds) * 1000)
  if ($remainMs -lt 1500) { $pending += [string]$d.Name; continue }
  $res = $null
  if ($haveRc) {
    $res = Measure-WithRobocopy $d.FullName $remainMs
  } else {
    # 极少数系统缺少 robocopy 时回退到 PowerShell 逐目录统计
    $b = [double]0; $c = 0
    foreach ($f in @(Get-ChildItem -LiteralPath $d.FullName -Recurse -Force -File -ErrorAction SilentlyContinue)) { $b += [double]$f.Length; $c++ }
    $res = @{ Ok = $true; TimedOut = $false; Bytes = $b; Files = [long]$c }
  }
  if ($null -eq $res -or -not $res.Ok) {
    if ($res -and $res.TimedOut) { $pending += [string]$d.Name } else { $unreadable += [string]$d.Name }
    continue
  }
  $bytes = [double]$res.Bytes
  $total += $bytes
  $rows += [pscustomobject]@{ Name = [string]$d.Name; Path = [string]$d.FullName; SizeMB = [math]::Round($bytes / 1MB, 2); SizeGB = [math]::Round($bytes / 1GB, 2); Files = [long]$res.Files }
}
$rootBytes = [double]0; $rootCount = 0
foreach ($f in @(Get-ChildItem -LiteralPath $root -Force -File -ErrorAction SilentlyContinue)) { $rootBytes += [double]$f.Length; $rootCount++ }
if ($rootCount -gt 0) {
  $total += $rootBytes
  $rows += [pscustomobject]@{ Name = '（直接位于此目录的文件）'; Path = $root; SizeMB = [math]::Round($rootBytes / 1MB, 2); SizeGB = [math]::Round($rootBytes / 1GB, 2); Files = $rootCount }
}
$rows = @($rows | Sort-Object -Property @{ Expression = { [double]$_.SizeMB }; Descending = $true })
$count = $rows.Count
if ($count -gt $top) { $rows = @($rows | Select-Object -First $top) }
$note = ''
if ($pending.Count -gt 0) {
  $note = "已达到统计时间上限（$budgetSec 秒），还有 $($pending.Count) 个文件夹未统计（例如 $($pending[0])，通常包含大量文件）；可指定更具体的子目录再查。"
}
if ($unreadable.Count -gt 0) {
  $extra = "另有 $($unreadable.Count) 个文件夹无法访问（无权限或被占用，例如 $($unreadable[0])），未计入合计。"
  if ($note) { $note = $note + ' ' + $extra } else { $note = $extra }
}
[pscustomobject]@{ Path = $root; Exists = $true; Error = ''; Count = $count; Truncated = ($count -gt $top); Partial = ($pending.Count -gt 0); PendingCount = $pending.Count; Pending = @($pending | Select-Object -First 20); UnreadableCount = $unreadable.Count; Unreadable = @($unreadable | Select-Object -First 20); Note = $note; ElapsedSec = [math]::Round($swAll.Elapsed.TotalSeconds, 1); TotalGB = [math]::Round($total / 1GB, 2); TotalMB = [math]::Round($total / 1MB, 2); Folders = $rows }
"""
    script = (script.replace("__PATH__", ps_lit(path)).replace("__TOP__", str(top))
              .replace("__BUDGET__", str(budget_sec)))
    return _check(run_json(script, timeout=budget_sec + 30))


def probe_read_text_file(path: str, max_chars: int = 6000, tail: bool = False) -> dict:
    """读取小文本文件内容（只读，最多 2MB；用于查看日志/配置）。"""
    max_chars = _clamp_int(max_chars, 200, 20000, 6000)
    script = _PS_PATH_HELPER + r"""
$p = Resolve-ItexePath(__PATH__)
if (-not (Test-Path -LiteralPath $p -PathType Leaf)) {
  [pscustomobject]@{ Path = $p; Exists = $false; Error = '文件不存在'; Content = '' }
  return
}
$fi = Get-Item -LiteralPath $p -ErrorAction SilentlyContinue
$size = 0
if ($fi) { $size = [long]$fi.Length }
if ($size -gt 2MB) {
  [pscustomobject]@{ Path = $p; Exists = $true; SizeKB = [math]::Round($size / 1KB, 1); Error = '文件过大（超过 2MB），无法整体读取'; Content = '' }
  return
}
$bytes = [IO.File]::ReadAllBytes($p)
$head = $bytes
if ($bytes.Length -gt 1024) { $head = $bytes[0..1023] }
$isBin = $false
foreach ($b in $head) { if ($b -eq 0) { $isBin = $true; break } }
if ($isBin) {
  [pscustomobject]@{ Path = $p; Exists = $true; SizeKB = [math]::Round($size / 1KB, 1); Error = '看起来是二进制文件，无法按文本读取'; Content = '' }
  return
}
$text = [Text.Encoding]::UTF8.GetString($bytes)
if ($text.Contains([char]0xFFFD)) { $text = [Text.Encoding]::Default.GetString($bytes) }
$total = $text.Length
$max = __MAX__
$tail = __TAIL__
$truncated = $false
if ($total -gt $max) {
  $truncated = $true
  if ($tail) { $text = $text.Substring($total - $max) } else { $text = $text.Substring(0, $max) }
}
[pscustomobject]@{ Path = $p; Exists = $true; Error = ''; SizeKB = [math]::Round($size / 1KB, 1); TotalChars = $total; Truncated = $truncated; Tail = $tail; Content = $text }
"""
    script = (script.replace("__PATH__", ps_lit(path))
              .replace("__MAX__", str(max_chars))
              .replace("__TAIL__", "$true" if tail else "$false"))
    return _check(run_json(script, timeout=45))


_PS_SHOT_SAVE_HELPER = r"""
function Save-ItexePngBase64($image, [int]$maxDim) {
  $ow = [int]$image.Width; $oh = [int]$image.Height
  if ($ow -le 0 -or $oh -le 0) { throw '无法读取图片尺寸' }
  $nw = $ow; $nh = $oh
  if ($ow -gt $maxDim -or $oh -gt $maxDim) {
    $scale = [Math]::Min($maxDim / [double]$ow, $maxDim / [double]$oh)
    $nw = [int][Math]::Max(1, [Math]::Round($ow * $scale))
    $nh = [int][Math]::Max(1, [Math]::Round($oh * $scale))
  }
  $bmp = New-Object System.Drawing.Bitmap($nw, $nh)
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  try {
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
    $g.DrawImage($image, 0, 0, $nw, $nh)
  } finally { $g.Dispose() }
  $ms = New-Object System.IO.MemoryStream
  try {
    $bmp.Save($ms, [System.Drawing.Imaging.ImageFormat]::Png)
    $b64 = [Convert]::ToBase64String($ms.ToArray())
  } finally { $ms.Dispose(); $bmp.Dispose() }
  return @{ Width = $nw; Height = $nh; OrigWidth = $ow; OrigHeight = $oh; Base64 = $b64 }
}
"""


# 判断截屏结果是否整幅几乎单色（Windows 锁屏安全桌面 / 息屏 / 远程会话未连接时
# CopyFromScreen 只会得到纯黑或纯色位图）。返回 True 表示画面为空，不应保存或显示给模型。
_PS_SHOT_BLANK_HELPER = r"""
function Test-ItexeBitmapBlank($image) {
  $w = [int]$image.Width; $h = [int]$image.Height
  if ($w -le 0 -or $h -le 0) { return $true }
  $first = $image.GetPixel([int]($w / 2), [int]($h / 2))
  $cols = [Math]::Min(24, $w); $rows = [Math]::Min(16, $h)
  for ($iy = 0; $iy -lt $rows; $iy++) {
    $y = [int](($iy + 0.5) * $h / $rows)
    if ($y -ge $h) { $y = $h - 1 }
    for ($ix = 0; $ix -lt $cols; $ix++) {
      $x = [int](($ix + 0.5) * $w / $cols)
      if ($x -ge $w) { $x = $w - 1 }
      $p = $image.GetPixel($x, $y)
      if ([Math]::Abs([int]$p.R - [int]$first.R) -gt 8 -or
          [Math]::Abs([int]$p.G - [int]$first.G) -gt 8 -or
          [Math]::Abs([int]$p.B - [int]$first.B) -gt 8) { return $false }
    }
  }
  return $true
}
"""


def probe_capture_screenshot(max_dim: int = 1920) -> dict:
    """截取当前排查对象（本机或远程电脑）的整个桌面画面，返回 PNG 的 Base64 与尺寸。

    只读操作（不修改目标电脑任何数据），用于 AI 截屏工具；多显示器时截取整个虚拟桌面，
    超过 max_dim 时等比缩小，降低传输与模型图片开销。
    锁屏时 Windows 会禁止普通程序访问安全桌面（截到纯黑/纯色空白位图），
    此时返回明确错误，不生成图片，避免把空白画面当成实测结果展示。
    """
    max_dim = _clamp_int(max_dim, 640, 1920, 1920)
    script = r"""
$__shot_ok = $false; $__shot_err = ''; $__shot_b64 = ''; $__shot_w = 0; $__shot_h = 0
$__shot_ow = 0; $__shot_oh = 0; $__shot_mc = 0; $__shot_locked = $false
try {
  try {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
  } catch { throw ('加载系统绘图组件失败：' + $_.Exception.Message) }
  try {
    Add-Type -Namespace ItexeNative -Name DpiHelper -MemberDefinition '[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool SetProcessDPIAware();' -ErrorAction SilentlyContinue | Out-Null
    [ItexeNative.DpiHelper]::SetProcessDPIAware() | Out-Null
  } catch {}
""" + _PS_SHOT_SAVE_HELPER + _PS_SHOT_BLANK_HELPER + r"""
  $vs = [System.Windows.Forms.SystemInformation]::VirtualScreen
  $left = [int]$vs.Left; $top = [int]$vs.Top; $w = [int]$vs.Width; $h = [int]$vs.Height
  if ($w -le 0 -or $h -le 0) { throw '无法获取屏幕尺寸（当前可能没有可用的交互式桌面）' }
  $src = New-Object System.Drawing.Bitmap($w, $h, [System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
  try {
    $g = [System.Drawing.Graphics]::FromImage($src)
    try {
      $g.CopyFromScreen($left, $top, 0, 0, (New-Object System.Drawing.Size($w, $h)), [System.Drawing.CopyPixelOperation]::SourceCopy)
    } finally { $g.Dispose() }
    $blank = $false
    try { $blank = Test-ItexeBitmapBlank $src } catch {}
    if ($blank) {
      $__shot_ok = $false
      $lockHint = $false
      try { if (@(Get-Process -Name LogonUI -ErrorAction SilentlyContinue).Count -gt 0) { $lockHint = $true } } catch {}
      $__shot_locked = $lockHint
      if ($lockHint) {
        $__shot_err = '目标主机当前处于锁屏状态，Windows 锁屏界面属于安全桌面，无法直接截屏，请先解锁主机后再试'
      } else {
        $__shot_err = '屏幕画面为空白（可能已锁屏、息屏、远程会话未连接或处于安全桌面），未生成截图'
      }
    } else {
      $saved = Save-ItexePngBase64 $src __MAXDIM__
      $__shot_b64 = [string]$saved.Base64
      $__shot_w = [int]$saved.Width; $__shot_h = [int]$saved.Height
      $__shot_ow = [int]$saved.OrigWidth; $__shot_oh = [int]$saved.OrigHeight
      try { $__shot_mc = @([System.Windows.Forms.Screen]::AllScreens).Count } catch {}
      $__shot_ok = [bool]($__shot_b64.Length -gt 0)
      if (-not $__shot_ok) { $__shot_err = '未生成图像数据' }
    }
  } finally { $src.Dispose() }
} catch {
  $__shot_ok = $false
  $__shot_err = $_.Exception.Message
}
[pscustomobject]@{
  Ok = $__shot_ok; Error = $__shot_err; Base64 = $__shot_b64
  Width = $__shot_w; Height = $__shot_h; OrigWidth = $__shot_ow; OrigHeight = $__shot_oh
  MonitorCount = $__shot_mc; Locked = $__shot_locked
}
"""
    script = script.replace("__MAXDIM__", str(max_dim))
    return _check(run_json(script, timeout=60))


def probe_read_image(path: str, max_mb: int = 8, max_dim: int = 1920) -> dict:
    """读取目标电脑上的图片文件，统一转为 PNG（WEBP 原样）并返回 Base64 与尺寸（只读）。

    支持 PNG / JPG / JPEG / BMP / GIF / TIFF / WEBP；默认最大 8MB，最长边超过 max_dim 时等比缩小。
    路径支持中文别名（图片/桌面/下载 等）与绝对路径。
    """
    max_mb = _clamp_int(max_mb, 1, 12, 8)
    max_dim = _clamp_int(max_dim, 640, 1920, 1920)
    max_bytes = max_mb * 1024 * 1024
    script = _PS_PATH_HELPER + r"""
$p = Resolve-ItexePath(__PATH__)
$__empty = @{ Ok = $false; Error = ''; Exists = $false; Path = $p; Name = ''; SizeBytes = 0
              Mime = ''; Width = 0; Height = 0; OrigWidth = 0; OrigHeight = 0; Converted = $false; Base64 = '' }
if (-not (Test-Path -LiteralPath $p -PathType Leaf)) {
  $__empty.Error = '文件不存在'; [pscustomobject]$__empty; return
}
$fi = Get-Item -LiteralPath $p -ErrorAction SilentlyContinue
$size = 0; if ($fi) { $size = [long]$fi.Length }
$__empty.Exists = $true; $__empty.SizeBytes = $size; $__empty.Name = if ($fi) { [string]$fi.Name } else { '' }
if ($size -le 0) {
  $__empty.Error = '文件为空（0 字节）'; [pscustomobject]$__empty; return
}
if ($size -gt __MAXBYTES__) {
  $__empty.Error = ('图片过大（' + [math]::Round($size / 1MB, 1) + ' MB），超过读取上限（__MAXMB__ MB）')
  [pscustomobject]$__empty; return
}
$bytes = [IO.File]::ReadAllBytes($p)
$isPng = ($bytes.Length -ge 8 -and $bytes[0] -eq 0x89 -and $bytes[1] -eq 0x50 -and $bytes[2] -eq 0x4E -and $bytes[3] -eq 0x47 -and $bytes[4] -eq 0x0D -and $bytes[5] -eq 0x0A -and $bytes[6] -eq 0x1A -and $bytes[7] -eq 0x0A)
$isJpg = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xFF -and $bytes[1] -eq 0xD8 -and $bytes[2] -eq 0xFF)
$isGif = ($bytes.Length -ge 6 -and $bytes[0] -eq 0x47 -and $bytes[1] -eq 0x49 -and $bytes[2] -eq 0x46)
$isBmp = ($bytes.Length -ge 2 -and $bytes[0] -eq 0x42 -and $bytes[1] -eq 0x4D)
$isTif = ($bytes.Length -ge 4 -and (($bytes[0] -eq 0x49 -and $bytes[1] -eq 0x49 -and $bytes[2] -eq 0x2A -and $bytes[3] -eq 0x00) -or ($bytes[0] -eq 0x4D -and $bytes[1] -eq 0x4D -and $bytes[2] -eq 0x00 -and $bytes[3] -eq 0x2A)))
$isWebp = ($bytes.Length -ge 12 -and $bytes[0] -eq 0x52 -and $bytes[1] -eq 0x49 -and $bytes[2] -eq 0x46 -and $bytes[3] -eq 0x46 -and $bytes[8] -eq 0x57 -and $bytes[9] -eq 0x45 -and $bytes[10] -eq 0x42 -and $bytes[11] -eq 0x50)
if (-not ($isPng -or $isJpg -or $isGif -or $isBmp -or $isTif -or $isWebp)) {
  $__empty.Error = '不是支持的图片格式（支持 PNG / JPG / JPEG / BMP / GIF / TIFF / WEBP）'
  [pscustomobject]$__empty; return
}
if ($isWebp) {
  $b64 = [Convert]::ToBase64String($bytes)
  [pscustomobject]@{ Ok = $true; Error = ''; Exists = $true; Path = $p; Name = [string]$fi.Name; SizeBytes = $size
                     Mime = 'image/webp'; Width = 0; Height = 0; OrigWidth = 0; OrigHeight = 0; Converted = $false; Base64 = $b64 }
  return
}
try { Add-Type -AssemblyName System.Drawing } catch { $__empty.Error = ('加载系统绘图组件失败：' + $_.Exception.Message); [pscustomobject]$__empty; return }
""" + _PS_SHOT_SAVE_HELPER + r"""
try {
  $ms = New-Object System.IO.MemoryStream
  $ms.Write($bytes, 0, $bytes.Length); $ms.Position = 0
  $img = [System.Drawing.Image]::FromStream($ms)
  try {
    $saved = Save-ItexePngBase64 $img __MAXDIM__
    $ow = [int]$saved.OrigWidth; $oh = [int]$saved.OrigHeight
    $nw = [int]$saved.Width; $nh = [int]$saved.Height
    $converted = (-not $isPng) -or ($nw -ne $ow) -or ($nh -ne $oh)
    [pscustomobject]@{ Ok = $true; Error = ''; Exists = $true; Path = $p; Name = [string]$fi.Name; SizeBytes = $size
                       Mime = 'image/png'; Width = $nw; Height = $nh; OrigWidth = $ow; OrigHeight = $oh
                       Converted = $converted; Base64 = [string]$saved.Base64 }
  } finally { $img.Dispose(); $ms.Dispose() }
} catch {
  $__empty.Error = ('解析图片失败：' + $_.Exception.Message)
  [pscustomobject]$__empty
}
"""
    script = (script.replace("__PATH__", ps_lit(path))
              .replace("__MAXBYTES__", str(max_bytes))
              .replace("__MAXMB__", str(max_mb))
              .replace("__MAXDIM__", str(max_dim)))
    return _check(run_json(script, timeout=90))


def probe_installed_software(keyword: str = "") -> dict:
    """列出已安装软件（读注册表 Uninstall 项，只读），可按名称/发布者关键字过滤。"""
    kw = (keyword or "").strip()
    script = r"""
$kw = __KW__
$paths = @(
  'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*',
  'HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*',
  'HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*'
)
$seen = @{}
$all = @()
foreach ($p in $paths) {
  foreach ($it in @(Get-ItemProperty -Path $p -ErrorAction SilentlyContinue)) {
    $name = [string]$it.DisplayName
    if (-not $name) { continue }
    if ($it.SystemComponent -eq 1) { continue }
    $key = ($name + '|' + [string]$it.DisplayVersion).ToLower()
    if ($seen.ContainsKey($key)) { continue }
    $seen[$key] = $true
    $all += [pscustomobject]@{
      Name = $name.Trim()
      Version = [string]$it.DisplayVersion
      Publisher = [string]$it.Publisher
      InstallDate = [string]$it.InstallDate
      SizeMB = if ($it.EstimatedSize) { [math]::Round([double]$it.EstimatedSize / 1024, 1) } else { 0 }
      InstallLocation = ([string]$it.InstallLocation).Trim()
    }
  }
}
$total = $all.Count
$items = @($all | Sort-Object -Property Name)
if ($kw) {
  $items = @($items | Where-Object { ([string]$_.Name -like ('*' + $kw + '*')) -or ([string]$_.Publisher -like ('*' + $kw + '*')) })
}
$count = $items.Count
$truncated = ($count -gt 80)
if ($truncated) { $items = @($items | Select-Object -First 80) }
[pscustomobject]@{ Keyword = $kw; TotalInstalled = $total; Count = $count; Truncated = $truncated; Items = $items }
"""
    script = script.replace("__KW__", ps_lit(kw))
    return _check(run_json(script, timeout=60))


def probe_hardware_info() -> dict:
    """硬件摘要：BIOS / 主板 / 内存条 / 硬盘（含健康状态）/ 显卡 / 电池。"""
    script = r"""
$bios = $null; $board = $null; $battery = @(); $mem = @(); $disks = @(); $gpus = @(); $phys = @(); $snd = @(); $endpoints = @()
try { $bios = Get-CimInstance Win32_BIOS -ErrorAction SilentlyContinue | Select-Object -First 1 } catch {}
try { $board = Get-CimInstance Win32_BaseBoard -ErrorAction SilentlyContinue | Select-Object -First 1 } catch {}
try {
  foreach ($b in @(Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue)) {
    $battery += [pscustomobject]@{ Name = [string]$b.Name; ChargePct = [int]$b.EstimatedChargeRemaining; Status = [string]$b.BatteryStatus; EstimatedRunTimeMin = [int]$b.EstimatedRunTime }
  }
} catch {}
try {
  foreach ($m in @(Get-CimInstance Win32_PhysicalMemory -ErrorAction SilentlyContinue)) {
    $cap = 0.0; if ($m.Capacity) { $cap = [math]::Round([double]$m.Capacity / 1GB, 1) }
    $spd = 0; if ($m.Speed) { $spd = [int]$m.Speed }
    $mem += [pscustomobject]@{ Slot = [string]$m.DeviceLocator; CapacityGB = $cap; SpeedMHz = $spd; Manufacturer = [string]$m.Manufacturer; PartNumber = ([string]$m.PartNumber).Trim() }
  }
} catch {}
try {
  foreach ($d in @(Get-CimInstance Win32_DiskDrive -ErrorAction SilentlyContinue)) {
    $sz = 0.0; if ($d.Size) { $sz = [math]::Round([double]$d.Size / 1GB, 1) }
    $disks += [pscustomobject]@{ Model = [string]$d.Model; SizeGB = $sz; Interface = [string]$d.InterfaceType; MediaType = [string]$d.MediaType }
  }
} catch {}
try {
  foreach ($g in @(Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue)) {
    $gpus += [pscustomobject]@{ Name = [string]$g.Name; DriverVersion = [string]$g.DriverVersion; DriverDate = if ($g.DriverDate) { $g.DriverDate.ToString('yyyy-MM-dd') } else { '' } }
  }
} catch {}
try {
  foreach ($p in @(Get-PhysicalDisk -ErrorAction SilentlyContinue)) {
    $sz = 0.0; if ($p.Size) { $sz = [math]::Round([double]$p.Size / 1GB, 1) }
    $phys += [pscustomobject]@{ Name = [string]$p.FriendlyName; MediaType = [string]$p.MediaType; BusType = [string]$p.BusType; Health = [string]$p.HealthStatus; SizeGB = $sz }
  }
} catch {}
# 声卡与音频端点（内置只读查询，模型查声音问题时无需自己写 Add-Type/COM）
try {
  foreach ($s in @(Get-CimInstance Win32_SoundDevice -ErrorAction SilentlyContinue)) {
    $snd += [pscustomobject]@{ Name = [string]$s.Name; Manufacturer = [string]$s.Manufacturer; Status = [string]$s.Status; DeviceID = [string]$s.DeviceID }
  }
} catch {}
try {
  foreach ($e in @(Get-PnpDevice -Class AudioEndpoint -ErrorAction SilentlyContinue)) {
    $endpoints += [pscustomobject]@{ Name = [string]$e.FriendlyName; Status = [string]$e.Status; InstanceId = [string]$e.InstanceId }
  }
} catch {}
$memTotal = 0.0
if ($mem.Count -gt 0) { $memTotal = [math]::Round((($mem | Measure-Object -Property CapacityGB -Sum).Sum), 1) }
if ($memTotal -le 0) {
  try {
    $cs = Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cs -and $cs.TotalPhysicalMemory) { $memTotal = [math]::Round([double]$cs.TotalPhysicalMemory / 1GB, 1) }
  } catch {}
}
$biosObj = $null
if ($bios) { $biosObj = [pscustomobject]@{ Manufacturer = [string]$bios.Manufacturer; Version = [string]$bios.SMBIOSBIOSVersion; ReleaseDate = if ($bios.ReleaseDate) { $bios.ReleaseDate.ToString('yyyy-MM-dd') } else { '' } } }
$boardObj = $null
if ($board) { $boardObj = [pscustomobject]@{ Manufacturer = [string]$board.Manufacturer; Product = [string]$board.Product } }
[pscustomobject]@{
  Bios = $biosObj
  BaseBoard = $boardObj
  MemoryModules = $mem
  MemoryTotalGB = $memTotal
  Disks = $disks
  PhysicalDisks = $phys
  Gpus = $gpus
  Battery = $battery
  SoundDevices = $snd
  AudioEndpoints = $endpoints
}
"""
    return _check(run_json(script, timeout=60))


def probe_processes(keyword: str = "", top: int = 15, sort: str = "mem") -> dict:
    """进程列表（含约 0.7 秒采样的 CPU 占用百分比、内存占用、路径）。"""
    kw = (keyword or "").strip()
    top = _clamp_int(top, 1, 40, 15)
    sort = sort if sort in ("mem", "cpu") else "mem"
    script = r"""
$kw = __KW__
$top = __TOP__
$sortBy = __SORT__
$cores = [Environment]::ProcessorCount
if (-not $cores -or $cores -lt 1) { $cores = 1 }
function Get-ItexeProcSnap {
  $h = @{}
  foreach ($p in @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)) {
    if ([int]$p.ProcessId -eq 0) { continue }
    $cpu = 0.0
    if ($p.KernelModeTime) { $cpu += [double]$p.KernelModeTime / 10000000.0 }
    if ($p.UserModeTime) { $cpu += [double]$p.UserModeTime / 10000000.0 }
    $mem = 0.0
    if ($p.WorkingSetSize) { $mem = [double]$p.WorkingSetSize }
    $h[[int]$p.ProcessId] = [pscustomobject]@{ Id = [int]$p.ProcessId; Name = [string]$p.Name; MemBytes = $mem; Cpu = $cpu; Path = [string]$p.ExecutablePath }
  }
  return $h
}
$a = Get-ItexeProcSnap
$t0 = Get-Date
Start-Sleep -Milliseconds 700
$b = Get-ItexeProcSnap
$elapsed = ((Get-Date) - $t0).TotalSeconds
if ($elapsed -le 0.05) { $elapsed = 0.7 }
$rows = @()
foreach ($k in @($b.Keys)) {
  $p = $b[$k]
  if ($kw -and -not ($p.Name -like ('*' + $kw + '*'))) { continue }
  $dcpu = 0.0
  if ($a.ContainsKey($k)) { $dcpu = $p.Cpu - $a[$k].Cpu }
  if ($dcpu -lt 0) { $dcpu = 0 }
  $pct = [math]::Round($dcpu / $elapsed / $cores * 100, 1)
  $rows += [pscustomobject]@{ Name = $p.Name; PID = $p.Id; MemMB = [math]::Round($p.MemBytes / 1MB, 0); CpuPct = $pct; CpuSeconds = [math]::Round($p.Cpu, 1); Path = $p.Path }
}
$total = $rows.Count
if ($sortBy -eq 'cpu') {
  $rows = @($rows | Sort-Object -Property @{ Expression = { [double]$_.CpuPct }; Descending = $true }, @{ Expression = { [double]$_.MemMB }; Descending = $true })
} else {
  $rows = @($rows | Sort-Object -Property @{ Expression = { [double]$_.MemMB }; Descending = $true })
}
$trunc = ($rows.Count -gt $top)
if ($trunc) { $rows = @($rows | Select-Object -First $top) }
[pscustomobject]@{ Keyword = $kw; SortBy = $sortBy; TotalProcesses = $b.Count; Count = $total; Truncated = $trunc; Items = $rows }
"""
    script = (script.replace("__KW__", ps_lit(kw)).replace("__TOP__", str(top)).replace("__SORT__", ps_lit(sort)))
    return _check(run_json(script, timeout=45))


def probe_network_diag(target: str, port: int = 0) -> dict:
    """对指定主机/URL 做 DNS 解析、Ping 与 TCP 端口连通性测试（只读）。"""
    target = (target or "").strip().strip('"').strip("'")
    if target:
        m = re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://([^/?#]+)", target)
        if m:
            target = m.group(1)
        target = target.split("/")[0]
        if target.startswith("[") and "]" in target:
            target = target[1:target.index("]")]
        elif target.count(":") == 1:
            hostpart, portpart = target.rsplit(":", 1)
            if portpart.isdigit() and not port:
                port = int(portpart)
            target = hostpart
    if not target:
        return {"Target": "", "Error": "缺少目标主机名、IP 或网址"}
    port = _clamp_int(port, 0, 65535, 0)
    script = r"""
$target = __TARGET__
$port = __PORT__
$ips = @(); $resolveErr = ''
try {
  $ips = @([System.Net.Dns]::GetHostAddresses($target) | ForEach-Object { [string]$_.IPAddressToString } | Where-Object { $_ -notmatch ':' })
} catch { $resolveErr = $_.Exception.Message }
$pingOk = $false; $pingMs = -1; $pingErr = ''
try {
  $ping = New-Object System.Net.NetworkInformation.Ping
  $times = @()
  for ($i = 0; $i -lt 2; $i++) {
    try {
      $r = $ping.Send($target, 2000)
      if ($r.Status -eq 'Success') { $times += [double]$r.RoundtripTime }
    } catch {}
  }
  if ($times.Count -gt 0) {
    $pingOk = $true
    $pingMs = [math]::Round((($times | Measure-Object -Average).Average), 0)
  }
} catch { $pingErr = $_.Exception.Message }
$portOpen = $null; $portMs = -1; $portErr = ''
if ($port -gt 0) {
  $portOpen = $false
  $client = $null
  try {
    $client = New-Object System.Net.Sockets.TcpClient
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $ar = $client.BeginConnect($target, $port, $null, $null)
    $ok = $ar.AsyncWaitHandle.WaitOne(2500, $false)
    if ($ok) {
      try { $client.EndConnect($ar); $portOpen = $true } catch { $portErr = $_.Exception.Message }
    } else { $portErr = '连接超时（2.5 秒）' }
    $sw.Stop(); $portMs = [int]$sw.ElapsedMilliseconds
  } catch { $portErr = $_.Exception.Message } finally { if ($client) { try { $client.Close() } catch {} } }
}
[pscustomobject]@{ Target = $target; ResolvedIPs = $ips; ResolveError = $resolveErr; PingOk = $pingOk; PingMs = $pingMs; PingError = $pingErr; Port = $port; PortOpen = $portOpen; PortMs = $portMs; PortError = $portErr }
"""
    script = script.replace("__TARGET__", ps_lit(target)).replace("__PORT__", str(port))
    return _check(run_json(script, timeout=45))


def probe_wifi_status() -> dict:
    """无线网络状态：当前连接的 SSID / 信号 / 速率 + 已保存的 WiFi 配置文件名（只读）。"""
    script = r"""
$iface = ''; $profiles = @(); $err = ''
try { $iface = (& netsh wlan show interfaces 2>&1 | Out-String) } catch { $err = $_.Exception.Message }
try {
  $ptxt = (& netsh wlan show profiles 2>&1 | Out-String)
  foreach ($line in ($ptxt -split "`r?`n")) {
    if ($line -match ':\s*(.+)$') {
      $name = $matches[1].Trim()
      if ($name -and -not ($profiles -contains $name)) { $profiles += $name }
    }
  }
} catch {}
$ifaceFields = @()
foreach ($line in ($iface -split "`r?`n")) {
  $t = $line.Trim()
  if ($t -match '^(SSID|BSSID|State|状态|Signal|信号|Radio type|无线电类型|Channel|信道|Receive rate|接收速率|Transmit rate|发送速率|Name|名称|Description|描述|Authentication|身份验证|Cipher|密码)\s*:\s*(.*)$') {
    $ifaceFields += ($matches[1].Trim() + ': ' + $matches[2].Trim())
  }
}
$raw = ''
if ($ifaceFields.Count -eq 0) {
  $raw = $iface.Trim()
  if ($raw.Length -gt 600) { $raw = $raw.Substring(0, 600) }
  if (-not $err) { $err = '未检测到无线网卡（或 WLAN AutoConfig 服务未启用）' }
}
[pscustomobject]@{ Error = $err; Interfaces = $ifaceFields; Profiles = @($profiles); Raw = $raw }
"""
    return _check(run_json(script, timeout=45))


# ================================================================== 任意只读信息查询（run_readonly_query）
# 说明：这是一条「只读」通道——用于回答固定工具覆盖不到的任意信息查询（电池、注册表、环境变量、
# 计划任务、共享、驱动、BitLocker 状态等）。为了不让 AI 未经审批就修改系统，这里按「修改类命令
# 黑名单」拦截常见写入/启停/执行/重定向等模式（尽力而为的防护，不是安全沙箱）；真正需要修改系统
# 的请求必须走 propose_fix 审批，或由用户在「命令行」页手动执行。


def _mask_ps_literals(s: str) -> str:
    """把 PowerShell 命令中的字符串字面量/注释替换为空格（保留换行），避免把字符串内容误判为危险语法。

    处理单引号（'' 转义）、双引号（反引号 / "" 转义）、多行 here-string（@'...'@ / @"..."@）、
    行注释（# ...）与块注释（<# ... #>）。双引号内会被 PowerShell 真正执行的 $(...) 子表达式
    会递归保留为代码继续检查，避免被当作普通字符串绕过。
    """
    n = len(s)
    out = list(s)

    def blank(a: int, b: int) -> None:
        for k in range(max(0, a), min(n, b)):
            if out[k] not in "\r\n":
                out[k] = " "

    def scan_code(i: int, end: int, in_subexpr: bool = False) -> int:
        depth = 0
        while i < end:
            ch = s[i]
            if in_subexpr and ch == "(":
                depth += 1
                i += 1
                continue
            if in_subexpr and ch == ")":
                if depth == 0:
                    return i + 1
                depth -= 1
                i += 1
                continue
            # here-string: @" 或 @' 后紧跟换行，直到行首的 "@ / '@
            if ch == "@" and i + 1 < end and s[i + 1] in ("'", '"'):
                q = s[i + 1]
                k = i + 2
                while k < end and s[k] in " \t":
                    k += 1
                if k < end and s[k] in "\r\n":
                    pos = k
                    hs_end = -1
                    while True:
                        nl = s.find("\n", pos, end)
                        if nl == -1:
                            break
                        ls = nl + 1
                        if ls + 1 < end and s[ls] == q and s[ls + 1] == "@":
                            hs_end = ls + 2
                            break
                        pos = nl + 1
                    if hs_end == -1:
                        blank(i, end)
                        return end
                    blank(i, hs_end)
                    i = hs_end
                    continue
            if ch == "'":
                j = i + 1
                while j < end:
                    if s[j] == "'":
                        if j + 1 < end and s[j + 1] == "'":
                            j += 2
                            continue
                        break
                    j += 1
                q_end = min(end, j + 1)
                blank(i, q_end)
                i = q_end
                continue
            if ch == '"':
                j = i + 1
                seg_start = i
                while j < end:
                    if s[j] == "`" and j + 1 < end and s[j + 1] not in "\r\n":
                        j += 2
                        continue
                    if s[j] == "$" and j + 1 < end and s[j + 1] == "(":
                        blank(seg_start, j + 2)
                        k = scan_code(j + 2, end, in_subexpr=True)
                        blank(k - 1, k)
                        j = k
                        seg_start = j
                        continue
                    if s[j] == '"':
                        if j + 1 < end and s[j + 1] == '"':
                            j += 2
                            continue
                        break
                    j += 1
                q_end = min(end, j + 1)
                blank(seg_start, q_end)
                i = q_end
                continue
            if ch == "<" and i + 1 < end and s[i + 1] == "#":
                pos = s.find("#>", i + 2, end)
                c_end = end if pos == -1 else pos + 2
                blank(i, c_end)
                i = c_end
                continue
            if ch == "#" and (i == 0 or s[i - 1] in " \t\r\n;|({,"):
                nl = s.find("\n", i, end)
                c_end = end if nl == -1 else nl
                blank(i, c_end)
                i = c_end
                continue
            i += 1
        return i

    scan_code(0, n)
    return "".join(out)


_READONLY_BLOCK_RULES = [
    (re.compile(
        r"(?i)\b(?:set|new|remove|add|clear|move|copy|rename|restart|stop|start|suspend|resume|"
        r"install|uninstall|enable|disable|register|unregister|reset|update|initialize|repair|restore|"
        r"backup|export|import|save|mount|dismount|block|unblock|grant|revoke|publish|unpublish|sync|"
        r"protect|unprotect|lock|unlock|optimize|expand|compress|invoke|debug|trace|submit|approve|"
        r"deny|complete|confirm|tee|connect|disconnect|undo|redo|join|split|merge|switch|watch|"
        r"send|receive"
        r")-[a-z]+"),
     "修改类 cmdlet"),
    # 输出重定向到文件会被拦截；2>&1（合并流）与 > $null / 2>$null（丢弃输出）不算写文件，放行
    (re.compile(r"(?i)>>?(?!&)(?!\s*\$null\b)"), "输出重定向到文件（> / >>）"),
    (re.compile(r"(?i)(?:^|[;|\n(])\s*&\s"), "调用运算符 &"),
    (re.compile(r"(?i)(?:^|[;|\n(])\s*\.\s+\S"), "点源执行"),
    (re.compile(r"(?i)\b(?:iex|icm|irm|iwr)\b"), "Invoke 别名"),
    (re.compile(
        r"(?i)(?:^|[;|\n(])\s*(?:rm|del|erase|rd|rmdir|move|copy|xcopy|robocopy|ren|rename|replace|"
        r"mkdir|md|mklink|setx|taskkill|shutdown|diskpart|chkdsk|sfc|dism|takeown|icacls|cacls|attrib|"
        r"fsutil|vssadmin|manage-bde|mountvol|bcdedit|regedit|"
        r"reg\s+(?:add|delete|import|copy|restore|save|load|unload|restart)|"
        r"sc\s+(?:start|stop|delete|config|create|failure|sdset|pause|continue)|"
        r"net\s+(?:start|stop|pause|continue|user|localgroup|share|use|accounts|config)|"
        r"schtasks\s+/(?:create|change|delete|run|end)|"
        r"wmic\s+(?:\S+\s+)*call\b|"
        r"ipconfig\s+/(?:flushdns|registerdns|release|renew)|"
        r"wevtutil\s+(?:cl|cle|sl|im|um|ep|uninstall|configure)|"
        r"powercfg\s+/(?:change|set|hibernate|sleep|restore|import|export|delete|duplicatescheme|create)|"
        r"powershell|pwsh|cmd(?:\.exe)?|wscript|cscript|mshta|rundll32|regsvr32|certutil|bitsadmin|installutil)\b"),
     "系统修改 / 启动进程类命令"),
    (re.compile(r"(?i)\bnetsh\b.*\b(?:set|add|delete|reset|import|export)\b"),
     "netsh 修改类命令"),
    (re.compile(
        r"(?i)\.(?:delete|deletevalue|createsubkey|deletesubkey|writeall[a-z]*|appendall[a-z]*|"
        r"createtext|create|move|copy|replace|kill|invoke|setvalue|setaccesscontrol|openwrite|"
        r"start|stop)\s*\("),
     ".NET 写操作方法"),
    (re.compile(
        r"(?i)::\s*(?:delete|writeall[a-z]*|appendall[a-z]*|create|move|copy|kill|invoke|setvalue)"),
     ".NET 写操作方法"),
    (re.compile(r"(?i)\b(?:add-type|new-object|invoke-expression|invoke-command|invoke-webrequest|"
                r"invoke-restmethod|start-process|start-job|start-threadjob|start-transcript|"
                r"stop-transcript|remove-item|rename-item|move-item|copy-item|new-item|set-content|"
                r"add-content|clear-content|set-item|set-itemproperty|remove-itemproperty|out-file|"
                r"out-printer|out-gridview|write-eventlog|format-volume|format-partition|clear-disk|"
                r"resize-partition|set-acl)\b"),
     "修改类 cmdlet"),
]


# 只读例外：这些原生命令的「只读子命令 / 参数」本身不会修改系统，先整体屏蔽掉再走黑名单匹配；
# 同一命令的修改类用法（如 vssadmin delete shadows、bcdedit /set、manage-bde -off、dism /add-package）
# 不会匹配这些例外，仍会被黑名单拦截。
_READONLY_SAFE_PATTERNS = [
    # vssadmin list shadows / shadowstorage / writers / providers / volumes / disks / shares
    re.compile(r"(?i)(?:^|[;|\n(])\s*vssadmin(?:\.exe)?\s+list\b[^;|\n]*"),
    # manage-bde -status C: / manage-bde -protectors -get C:
    re.compile(r"(?i)(?:^|[;|\n(])\s*manage-bde(?:\.exe)?\s+(?:-status|-protectors\s+-get)\b[^;|\n]*"),
    # bcdedit /enum [all|{default}|...]
    re.compile(r"(?i)(?:^|[;|\n(])\s*bcdedit(?:\.exe)?\s+/enum\b[^;|\n]*"),
    # dism 只读查询：/Get-* 或 /Cleanup-Image /AnalyzeComponentStore|/ScanHealth|/CheckHealth，且不得带修改参数
    re.compile(
        r"(?i)(?:^|[;|\n(])\s*dism(?:\.exe)?\b"
        r"(?=[^;|\n]*\s/(?:get-[a-z]+|analyzecomponentstore|scanhealth|checkhealth)\b)"
        r"(?![^;|\n]*\s/(?:add-|remove-|enable-|disable-|set-|reset-|apply-|mount-|unmount-|commit-|delete-|"
        r"import-|export-|capture-|append-|split-|optimize-|revertpendingactions|restorehealth|"
        r"startcomponentcleanup|spsuperseded|resetbase|hide|unhide)\b)"
        r"[^;|\n]*"
    ),
    # net 只读列举：net share / net user / net localgroup / net use / net accounts（不带参数）
    # 以及 net localgroup <组名>（列出组成员，不带 /add、/delete 等参数）
    re.compile(r"(?i)(?:^|[;|\n(])\s*net(?:\.exe)?\s+share\s*(?:/\?|/help)?(?:\s+2>&1)?\s*(?=$|[;|\n])"),
    re.compile(r"(?i)(?:^|[;|\n(])\s*net(?:\.exe)?\s+(?:user|localgroup|use|accounts)\s*(?:/\?|/help)?(?:\s+2>&1)?\s*(?=$|[;|\n])"),
    re.compile(r"(?i)(?:^|[;|\n(])\s*net(?:\.exe)?\s+localgroup\s+[^/;|\n]+?(?:\s+2>&1)?\s*(?=$|[;|\n])"),
]


def _mask_readonly_safe(code: str) -> str:
    """屏蔽已确认安全的只读原生命令片段（保留分隔符与长度，便于其余黑名单规则继续检查）。"""
    def _repl(m: re.Match) -> str:
        txt = m.group(0)
        if txt[:1] in ";|\n(":
            return txt[0] + " " * (len(txt) - 1)
        return " " * len(txt)

    for rx in _READONLY_SAFE_PATTERNS:
        code = rx.sub(_repl, code)
    return code


def check_readonly_command(command: str) -> str:
    """检查一条只读查询命令；通过返回空字符串，被拦截时返回原因文字。"""
    s = str(command or "").strip()
    if not s:
        return "命令为空"
    if len(s) > 4000:
        return "命令过长（最多 4000 字符）"
    # 先屏蔽引号内字符串 / 注释，再屏蔽安全的只读原生命令（vssadmin list 等），最后按黑名单匹配：
    # 避免字符串里的 "=>"、">" 或只读原生命令被误判
    code = _mask_ps_literals(s)
    code = _mask_readonly_safe(code)
    for rx, reason in _READONLY_BLOCK_RULES:
        m = rx.search(code)
        if m:
            frag = " ".join(m.group(0).split())[:40]
            return f"{reason}（匹配到：{frag}）"
    return ""


def probe_readonly_query(command: str, timeout: int = 25) -> dict:
    """在目标电脑上执行一条只读 PowerShell 查询命令并返回文本输出（自动拦截修改类命令）。"""
    cmd = str(command or "").strip()
    bad = check_readonly_command(cmd)
    if bad:
        return {"__error": f"命令被只读保护拦截：{bad}。run_readonly_query 只允许查看信息的只读命令"
                           f"（Get-* / Select-Object / Where-Object 等，或 systeminfo、ipconfig /all、"
                           f"netstat -ano、tasklist、reg query、netsh wlan show ...、vssadmin list ...、"
                           f"manage-bde -status、bcdedit /enum、dism /online /get-* 等查询命令）；"
                           f"需要修改系统请改用 propose_fix 生成待确认方案。",
                "__blocked": True, "__reason": bad}
    timeout = _clamp_int(timeout, 5, 60, 25)
    wrapped = ("$ProgressPreference = 'SilentlyContinue'\n"
               "$WarningPreference = 'SilentlyContinue'\n" + cmd)
    res = run_script(wrapped, timeout=timeout)
    out = str(res.get("stdout") or "")
    err = str(res.get("stderr") or "")
    limit = 8000
    truncated = len(out) > limit
    if truncated:
        out = out[:limit] + f"\n…（输出过长已截断，共 {len(out)} 字符；请用 Select-Object -First / Where-Object 精简后再查）"
    return {
        "Command": cmd,
        "ExitCode": int(res.get("exit_code") if res.get("exit_code") is not None else -1),
        "TimedOut": bool(res.get("timed_out")),
        "Truncated": truncated,
        "Output": out.strip(),
        "Error": err.strip()[:2000],
    }
