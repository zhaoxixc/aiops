<#
    主机信息收集：系统/主机、CPU、内存（逐根）、磁盘与分区、网卡/IP/MAC 等
    管理端一键体检「收集主机信息」模块会以 -NoPause -NoSave 方式调用本脚本：
    只在目标电脑（本机/远程）采集并输出报告文本，不在目标电脑保存任何文件，
    报告文件由管理端保存到本机 data\hostinfo\ 目录。
    也可单独运行：
        powershell -ExecutionPolicy Bypass -File host-info.ps1 [-NoPause] [-OutDir <目录>]
    单独运行时结果同时显示在屏幕，并保存为桌面上的 主机信息_<计算机名>_<时间戳>.txt（UTF-8 BOM）
#>
param([switch]$NoPause, [switch]$NoSave, [string]$OutDir = '')

$ErrorActionPreference = 'Continue'
$script:Lines = New-Object System.Collections.Generic.List[string]

# ============================================================
# 输出与格式化辅助
# ============================================================
function Get-DispWidth([string]$s) {
    $w = 0
    foreach ($c in $s.ToCharArray()) { if ([int]$c -ge 0x2E80) { $w += 2 } else { $w += 1 } }
    return $w
}

function Pad-DispRight([string]$s, [int]$width) {
    $w = Get-DispWidth $s
    if ($w -ge $width) { return $s }
    return $s + (' ' * ($width - $w))
}

function Add-Line([string]$text = '') { [void]$script:Lines.Add($text) }

function Add-MainHeader([string]$title) {
    Add-Line ('=' * 64)
    $pad = [int][math]::Floor((64 - (Get-DispWidth $title)) / 2)
    if ($pad -lt 0) { $pad = 0 }
    Add-Line ((' ' * $pad) + $title)
    Add-Line ('=' * 64)
}

function Add-Section([string]$title) {
    Add-Line ''
    Add-Line ('[' + $title + ']')
    Add-Line ('-' * 64)
}

function Add-Kv([string]$key, $value) {
    Add-Line ('  ' + (Pad-DispRight $key 18) + ' : ' + $value)
}

function Add-SubKv([string]$key, $value) {
    Add-Line ('      ' + (Pad-DispRight $key 14) + ' : ' + $value)
}

function Format-Size([double]$bytes) {
    if ($bytes -ge 1TB) { return ('{0:0.##} TB' -f ($bytes / 1TB)) }
    if ($bytes -ge 1GB) { return ('{0:0.##} GB' -f ($bytes / 1GB)) }
    if ($bytes -ge 1MB) { return ('{0:0.##} MB' -f ($bytes / 1MB)) }
    if ($bytes -ge 1KB) { return ('{0:0.##} KB' -f ($bytes / 1KB)) }
    return ('{0} B' -f [int64]$bytes)
}

function Format-BytesExact([double]$bytes) {
    return ('{0:N0} 字节' -f [int64]$bytes)
}

function Format-Duration($span) {
    if ($null -eq $span) { return '-' }
    if ($span.TotalSeconds -lt 0) { $span = [TimeSpan]::Zero }
    if ($span.TotalDays -ge 1) {
        return ('{0} 天 {1} 小时 {2} 分 {3} 秒' -f [math]::Floor($span.TotalDays), $span.Hours, $span.Minutes, $span.Seconds)
    }
    if ($span.TotalHours -ge 1) {
        return ('{0} 小时 {1} 分 {2} 秒' -f [math]::Floor($span.TotalHours), $span.Minutes, $span.Seconds)
    }
    if ($span.TotalMinutes -ge 1) {
        return ('{0} 分 {1} 秒' -f [math]::Floor($span.TotalMinutes), $span.Seconds)
    }
    return ('{0} 秒' -f [math]::Floor($span.TotalSeconds))
}

function Format-DateTime($dt) {
    if ($null -eq $dt) { return '-' }
    if ($dt -is [datetime]) { return $dt.ToString('yyyy-MM-dd HH:mm:ss') }
    $s = [string]$dt
    if (-not $s) { return '-' }
    try { return [Management.ManagementDateTimeConverter]::ToDateTime($s).ToString('yyyy-MM-dd HH:mm:ss') } catch { return $s }
}

function Clean-Str($s) {
    if ($null -eq $s) { return '' }
    return ([string]$s).Trim()
}

function Get-CimData([string]$className, [string]$ns = 'root/cimv2') {
    try { return @(Get-CimInstance -ClassName $className -Namespace $ns -ErrorAction Stop) }
    catch { return @() }
}

function Get-Prop($obj, [string]$name, $default = '') {
    if ($null -eq $obj) { return $default }
    $p = $obj.PSObject.Properties[$name]
    if ($null -eq $p -or $null -eq $p.Value) { return $default }
    return $p.Value
}

function Convert-PrefixToMask([int]$prefix) {
    if ($prefix -lt 0 -or $prefix -gt 32) { return '' }
    $bits = ('1' * $prefix) + ('0' * (32 - $prefix))
    return ('{0}.{1}.{2}.{3}' -f `
        [Convert]::ToByte($bits.Substring(0, 8), 2), `
        [Convert]::ToByte($bits.Substring(8, 8), 2), `
        [Convert]::ToByte($bits.Substring(16, 8), 2), `
        [Convert]::ToByte($bits.Substring(24, 8), 2))
}

function Get-MemoryTypeName($dimm) {
    $code = 0
    $smt = Get-Prop $dimm 'SMBIOSMemoryType' 0
    if ($smt) { $code = [int]$smt }
    if (-not $code) {
        $mt = Get-Prop $dimm 'MemoryType' 0
        if ($mt) { $code = [int]$mt }
    }
    $map = @{
        1 = 'Other'; 2 = 'DRAM'; 3 = 'SDRAM'; 17 = 'SDRAM'; 18 = 'SGRAM'; 19 = 'RDRAM'
        20 = 'DDR'; 21 = 'DDR2'; 22 = 'DDR2 FB-DIMM'; 24 = 'DDR3'; 25 = 'FBD2'
        26 = 'DDR4'; 27 = 'LPDDR'; 28 = 'LPDDR2'; 29 = 'LPDDR3'; 30 = 'LPDDR4'
        31 = 'Logical non-volatile'; 32 = 'HBM'; 33 = 'HBM2'; 34 = 'DDR5'
        35 = 'LPDDR5'; 36 = 'HBM3'
    }
    if ($code -le 0) { return '未知' }
    if ($map.ContainsKey($code)) { return $map[$code] }
    return ('未知(类型码 {0})' -f $code)
}

function Get-CpuArchName($code) {
    if ($null -eq $code) { return '未知' }
    switch ([int]$code) {
        0 { return 'x86' }
        1 { return 'MIPS' }
        2 { return 'Alpha' }
        3 { return 'PowerPC' }
        5 { return 'ARM' }
        6 { return 'Itanium' }
        9 { return 'x64' }
        12 { return 'ARM64' }
        default { return ('未知(架构码 {0})' -f [int]$code) }
    }
}

function Get-DriveTypeName([int]$t) {
    switch ($t) {
        2 { return '可移动磁盘' }
        3 { return '本地固定磁盘' }
        4 { return '网络映射盘' }
        5 { return '光驱' }
        6 { return 'RAM 盘' }
        default { return ('类型 {0}' -f $t) }
    }
}

function Get-PartitionTypeName([string]$t) {
    switch ($t) {
        'System'   { return 'EFI 系统分区' }
        'Reserved' { return 'Microsoft 保留分区 (MSR)' }
        'Recovery' { return '恢复分区' }
        'Basic'    { return '基本数据分区' }
        'IFS'      { return '基本数据分区' }
        'Hidden'   { return '隐藏分区' }
        default    { if ($t) { return $t } else { return '未知分区' } }
    }
}

function Get-NetStatusName([string]$s) {
    switch ($s) {
        'Up'           { return 'Up（已连接）' }
        'Disconnected' { return 'Disconnected（未连接）' }
        'Disabled'     { return 'Disabled（已禁用）' }
        'Not Present'  { return 'Not Present（不存在）' }
        default        { return $s }
    }
}

# 从原始 SMBIOS 表解析 Type 17（Memory Device）：包含已插和空插槽
# 说明：部分 BIOS 的 Win32_PhysicalMemoryArray.MemoryDevices 会少报（如 2 槽只报 1），
#       而原始 SMBIOS 的 Type 17 条目（Size=0 为空槽）才和 CPU-Z 看到的一致。
function Get-SmbiosMemoryDevices {
    $entries = New-Object System.Collections.ArrayList
    $ok = $false
    try {
        $tables = @(Get-CimInstance -Namespace 'root\wmi' -ClassName 'MSSmBios_RawSMBiosTables' -ErrorAction Stop)
        if ($tables.Count -gt 0) {
            $raw = [byte[]]$tables[0].SMBiosData
            if ($raw -and $raw.Length -ge 16) {
                $pos = 0
                $guard = 0
                while ($pos + 1 -lt $raw.Length -and $guard -lt 512) {
                    $guard++
                    $type = [int]$raw[$pos]
                    $len = [int]$raw[$pos + 1]
                    if ($len -lt 4 -or ($pos + $len) -gt $raw.Length) { break }
                    $bytes = New-Object byte[] $len
                    [Array]::Copy($raw, $pos, $bytes, 0, $len)

                    # 定位到字符串区并跳过（空字符串集是两个 NUL）
                    $sPos = $pos + $len
                    $strs = New-Object System.Collections.ArrayList
                    if (($sPos + 1) -lt $raw.Length -and $raw[$sPos] -eq 0 -and $raw[$sPos + 1] -eq 0) {
                        $sPos += 2
                    } else {
                        while ($sPos -lt $raw.Length -and $raw[$sPos] -ne 0) {
                            $st = $sPos
                            while ($sPos -lt $raw.Length -and $raw[$sPos] -ne 0) { $sPos++ }
                            [void]$strs.Add([Text.Encoding]::ASCII.GetString($raw, $st, ($sPos - $st)).Trim())
                            $sPos++
                        }
                        if ($sPos -lt $raw.Length -and $raw[$sPos] -eq 0) { $sPos++ }
                    }

                    if ($type -eq 17 -and $len -ge 0x12) {
                        # 0x0C: Size（0 = 未安装内存条，0xFFFF = 未知，0x7FFF = 见 Extended Size）
                        $sizeField = [BitConverter]::ToUInt16($bytes, 0x0C)
                        $locIdx = [int]$bytes[0x10]
                        $loc = ''
                        if ($locIdx -ge 1 -and ($locIdx - 1) -lt $strs.Count) { $loc = [string]$strs[$locIdx - 1] }
                        if (-not $loc) { $loc = ('插槽 {0}' -f ($entries.Count + 1)) }
                        [void]$entries.Add(@{ Locator = $loc.Trim(); Empty = ($sizeField -eq 0) })
                    }

                    $pos = $sPos
                    if ($type -eq 127) { break }
                }
                if ($entries.Count -gt 0) { $ok = $true }
            }
        }
    } catch { }
    return @{ Ok = $ok; Entries = @($entries) }
}

# 最近一次"真实启动/休眠恢复"（含快速启动）的系统事件时间
function Get-LatestBootEventTime {
    try {
        $ev = @(Get-WinEvent -FilterHashtable @{
            LogName = 'System'; ProviderName = 'Microsoft-Windows-Kernel-Boot'; Id = 27
        } -MaxEvents 1 -ErrorAction Stop) | Select-Object -First 1
        if ($ev -and $ev.TimeCreated) { return $ev.TimeCreated }
    } catch { }
    return $null
}

# 最近一次从睡眠/低功耗唤醒的时间
function Get-LatestWakeTime {
    try {
        $ev = @(Get-WinEvent -FilterHashtable @{
            LogName = 'System'; ProviderName = 'Microsoft-Windows-Power-Troubleshooter'; Id = 1
        } -MaxEvents 1 -ErrorAction Stop) | Select-Object -First 1
        if ($ev -and $ev.TimeCreated) { return $ev.TimeCreated }
    } catch { }
    return $null
}

# ============================================================
# 采集数据
# ============================================================
$now = Get-Date
$os = @(Get-CimData 'Win32_OperatingSystem') | Select-Object -First 1
$cs = @(Get-CimData 'Win32_ComputerSystem') | Select-Object -First 1
$bios = @(Get-CimData 'Win32_BIOS') | Select-Object -First 1
$board = @(Get-CimData 'Win32_BaseBoard') | Select-Object -First 1
$product = @(Get-CimData 'Win32_ComputerSystemProduct') | Select-Object -First 1
$cpus = @(Get-CimData 'Win32_Processor')
$mems = @(Get-CimData 'Win32_PhysicalMemory')
$memArrays = @(Get-CimData 'Win32_PhysicalMemoryArray')
$videos = @(Get-CimData 'Win32_VideoController')
$batteries = @(Get-CimData 'Win32_Battery')

$computerName = if ($env:COMPUTERNAME) { $env:COMPUTERNAME } else { Clean-Str (Get-Prop $cs 'Name') }

Add-MainHeader '主机信息收集报告'
Add-Line ('  生成时间: ' + $now.ToString('yyyy-MM-dd HH:mm:ss'))
Add-Line ('  计算机名: ' + $computerName)

# ---------- 一、系统与主机 ----------
Add-Section '一、系统与主机'

$currentUser = Clean-Str (Get-Prop $cs 'UserName')
if (-not $currentUser) { $currentUser = ($env:USERDOMAIN + '\' + $env:USERNAME) }
$domainText = ''
if ([bool](Get-Prop $cs 'PartOfDomain' $false)) { $domainText = '域: ' + (Clean-Str (Get-Prop $cs 'Domain')) }
else { $domainText = '工作组: ' + (Clean-Str (Get-Prop $cs 'Workgroup')) }

$mfr = Clean-Str (Get-Prop $cs 'Manufacturer')
$model = Clean-Str (Get-Prop $cs 'Model')
$biosMaker = Clean-Str (Get-Prop $bios 'Manufacturer')
$biosVer = Clean-Str (Get-Prop $bios 'SMBIOSBIOSVersion')
$boardMaker = Clean-Str (Get-Prop $board 'Manufacturer')
$boardProduct = Clean-Str (Get-Prop $board 'Product')
$boardSn = Clean-Str (Get-Prop $board 'SerialNumber')

$osCaption = Clean-Str (Get-Prop $os 'Caption')
$osVer = Clean-Str (Get-Prop $os 'Version')
$osBuild = Clean-Str (Get-Prop $os 'BuildNumber')
$osArch = Clean-Str (Get-Prop $os 'OSArchitecture')
if ($osArch -eq '64-bit') { $osArch = '64 位' } elseif ($osArch -eq '32-bit') { $osArch = '32 位' }

# Windows 10/11 各版本（家庭版/专业版/企业版/教育版/LTSC 等）的 EditionID 与功能更新版本
$winVerReg = $null
try { $winVerReg = Get-ItemProperty -LiteralPath 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' -ErrorAction Stop } catch { }
$editionId = ''
$displayVer = ''
$ubr = ''
if ($winVerReg) {
    $editionId = Clean-Str (Get-Prop $winVerReg 'EditionID')
    $displayVer = Clean-Str (Get-Prop $winVerReg 'DisplayVersion')
    if (-not $displayVer) { $displayVer = Clean-Str (Get-Prop $winVerReg 'ReleaseId') }
    $ubr = Clean-Str (Get-Prop $winVerReg 'UBR')
}
$editionMap = @{
    'Core' = '家庭版'; 'CoreSingleLanguage' = '家庭版单语言版'; 'CoreCountrySpecific' = '家庭中文版'
    'Professional' = '专业版'; 'ProfessionalN' = '专业版 N'; 'ProfessionalEducation' = '专业教育版'
    'ProfessionalWorkstation' = '专业工作站版'; 'Enterprise' = '企业版'; 'EnterpriseN' = '企业版 N'
    'EnterpriseS' = '企业版 LTSC'; 'EnterpriseSN' = '企业版 LTSC N'; 'Education' = '教育版'
    'EducationN' = '教育版 N'; 'IoTEnterprise' = 'IoT 企业版'; 'IoTEnterpriseS' = 'IoT 企业版 LTSC'
    'Starter' = '简易版'; 'Ultimate' = '旗舰版'; 'UltimateN' = '旗舰版 N'; 'ServerRdsh' = '多会话版'
}
$editionParts = @()
if ($editionId) {
    if ($editionMap.ContainsKey($editionId)) { $editionParts += ("{0}（{1}）" -f $editionId, $editionMap[$editionId]) }
    else { $editionParts += $editionId }
}
if ($displayVer) { $editionParts += ('功能更新 ' + $displayVer) }

$kernelBoot = Get-Prop $os 'LastBootUpTime' $null
$bootEvent = Get-LatestBootEventTime
$currentStart = $kernelBoot
$startSource = 'WMI LastBootUpTime'
if ($bootEvent -and ($null -eq $kernelBoot -or $bootEvent -gt $kernelBoot)) {
    $currentStart = $bootEvent
    $startSource = 'Kernel-Boot 事件 27，含快速启动/休眠恢复'
}
$uptimeText = '-'
if ($currentStart -is [datetime]) { $uptimeText = Format-Duration ((Get-Date) - $currentStart) }
$kernelSessionText = '-'
if ($kernelBoot -is [datetime]) { $kernelSessionText = Format-Duration ((Get-Date) - $kernelBoot) }
$wakeTime = Get-LatestWakeTime
$fastStartup = $null
try {
    $fsv = (Get-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power' -Name HiberbootEnabled -ErrorAction Stop).HiberbootEnabled
    if ($null -ne $fsv) { $fastStartup = [int]$fsv }
} catch { }
$fastStartupText = '未知'
if ($fastStartup -eq 1) { $fastStartupText = '已启用（关机为内核休眠，快速启动/休眠恢复后 WMI 启动时间不重置）' }
elseif ($fastStartup -eq 0) { $fastStartupText = '未启用' }

$firmware = $env:firmware_type
if (-not $firmware) {
    if (Test-Path 'HKLM:\SYSTEM\CurrentControlSet\Control\SecureBoot\State') { $firmware = 'UEFI' }
    else { $firmware = 'Legacy BIOS（或未知）' }
}
$secureBoot = ''
try {
    $sbv = (Get-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\SecureBoot\State' -ErrorAction Stop).UEFISecureBootEnabled
    if ($null -ne $sbv) { if ([int]$sbv -eq 1) { $secureBoot = '开启' } else { $secureBoot = '关闭' } }
} catch { }
if (-not $secureBoot -and $firmware -eq 'UEFI') {
    try { if (Confirm-SecureBootUEFI -ErrorAction Stop) { $secureBoot = '开启' } else { $secureBoot = '关闭' } } catch { }
}
if (-not $secureBoot) { $secureBoot = '未知' }

$tzName = ''
try { $tzName = [TimeZoneInfo]::Local.DisplayName } catch { }

Add-Kv '计算机名' $computerName
Add-Kv '当前用户' $currentUser
Add-Kv '所属域/工作组' $domainText
Add-Kv '制造商/型号' (($mfr + ' ' + $model).Trim())
Add-Kv '整机序列号' (Clean-Str (Get-Prop $bios 'SerialNumber'))
Add-Kv 'UUID' (Clean-Str (Get-Prop $product 'UUID'))
Add-Kv '主板' (($boardMaker + ' ' + $boardProduct + ' (SN: ' + $boardSn + ')').Trim())
Add-Kv 'BIOS' (($biosMaker + ' ' + $biosVer + '  发布日期 ' + (Format-DateTime (Get-Prop $bios 'ReleaseDate' $null))).Trim())
Add-Kv '操作系统' $osCaption
Add-Kv '系统版本' ("{0} (Build {1}{2})" -f $osVer, $osBuild, $(if ($ubr) { '.' + $ubr } else { '' }))
if ($editionParts.Count -gt 0) { Add-Kv '版本类型' ($editionParts -join ' · ') }
Add-Kv '系统架构' $osArch
Add-Kv '安装时间' (Format-DateTime (Get-Prop $os 'InstallDate' $null))
Add-Kv '本次开机/恢复时间' ("{0}（{1}）" -f (Format-DateTime $currentStart), $startSource)
Add-Kv '已运行' $uptimeText
if ($wakeTime) { Add-Kv '最近唤醒时间' (Format-DateTime $wakeTime) }
Add-Kv '快速启动' $fastStartupText
Add-Kv '内核启动时间(WMI)' ("{0}（内核会话时长 {1}）" -f (Format-DateTime $kernelBoot), $kernelSessionText)
Add-Kv '启动模式/安全启动' ("{0} / 安全启动: {1}" -f $firmware, $secureBoot)
Add-Kv '系统目录' (Clean-Str (Get-Prop $os 'SystemDirectory'))
if ($tzName) { Add-Kv '时区' $tzName }

if ($videos.Count -gt 0) {
    $vi = 0
    foreach ($v in $videos) {
        $vi++
        $vparts = @()
        $vname = Clean-Str (Get-Prop $v 'Name')
        if ($vname) { $vparts += $vname }
        $vram = [double](Get-Prop $v 'AdapterRAM' 0)
        if ($vram -gt 0) { $vparts += ('显存 ' + (Format-Size $vram)) }
        $vdrv = Clean-Str (Get-Prop $v 'DriverVersion')
        if ($vdrv) { $vparts += ('驱动 ' + $vdrv) }
        $vrx = Get-Prop $v 'CurrentHorizontalResolution' $null
        $vry = Get-Prop $v 'CurrentVerticalResolution' $null
        if ($vrx -and $vry) { $vparts += ('当前分辨率 {0}x{1}' -f $vrx, $vry) }
        if ($vi -eq 1) { Add-Kv '显卡' ($vparts -join ' | ') }
        else { Add-Line ('  ' + (' ' * 18) + ' : ' + ($vparts -join ' | ')) }
    }
} else {
    Add-Kv '显卡' '未获取到'
}

if ($batteries.Count -gt 0) {
    $bt = $batteries[0]
    $btBits = @()
    $btName = Clean-Str (Get-Prop $bt 'Name')
    if ($btName) { $btBits += $btName }
    $charge = Get-Prop $bt 'EstimatedChargeRemaining' $null
    if ($null -ne $charge) { $btBits += ("电量 {0}%" -f $charge) }
    $bStatus = Get-Prop $bt 'BatteryStatus' $null
    if ($null -ne $bStatus) { $btBits += ("状态码 {0}" -f $bStatus) }
    $bVolt = Get-Prop $bt 'DesignVoltage' $null
    if ($bVolt) { $btBits += ("设计电压 {0} mV" -f $bVolt) }
    Add-Kv '电池' ($btBits -join ' | ')
}

# ---------- 二、CPU ----------
Add-Section '二、CPU'
if ($cpus.Count -eq 0) {
    Add-Line '  未能获取 CPU 信息。'
} else {
    $totalCores = 0
    $totalLogical = 0
    foreach ($c in $cpus) {
        $totalCores += [int](Get-Prop $c 'NumberOfCores' 0)
        $totalLogical += [int](Get-Prop $c 'NumberOfLogicalProcessors' 0)
    }
    Add-Kv '物理 CPU 数量' ("{0} 颗" -f $cpus.Count)
    Add-Kv '核心/线程合计' ("{0} 个物理核心 / {1} 个逻辑处理器" -f $totalCores, $totalLogical)

    $ci = 0
    foreach ($c in $cpus) {
        $ci++
        $cname = Clean-Str (Get-Prop $c 'Name')
        $cMake = Clean-Str (Get-Prop $c 'Manufacturer')
        $cSocket = Clean-Str (Get-Prop $c 'SocketDesignation')
        $cCores = [int](Get-Prop $c 'NumberOfCores' 0)
        $cLogical = [int](Get-Prop $c 'NumberOfLogicalProcessors' 0)
        $maxMhz = [double](Get-Prop $c 'MaxClockSpeed' 0)
        $curMhz = [double](Get-Prop $c 'CurrentClockSpeed' 0)
        $l2 = [double](Get-Prop $c 'L2CacheSize' 0)
        $l3 = [double](Get-Prop $c 'L3CacheSize' 0)
        $archCode = Get-Prop $c 'Architecture' $null
        $cpuArch = Get-CpuArchName $archCode
        $pidVal = Clean-Str (Get-Prop $c 'ProcessorId')

        $freqText = '未知'
        if ($maxMhz -gt 0) {
            $freqText = ('{0:0.00} GHz' -f ($maxMhz / 1000))
            if ($curMhz -gt 0 -and [math]::Abs($curMhz - $maxMhz) -gt 1) {
                $freqText += ('（当前 {0:0.00} GHz）' -f ($curMhz / 1000))
            }
        } elseif ($curMhz -gt 0) {
            $freqText = ('{0:0.00} GHz' -f ($curMhz / 1000))
        }
        $cacheBits = @()
        if ($l2 -gt 0) { $cacheBits += ('L2 ' + (Format-Size ($l2 * 1KB))) }
        if ($l3 -gt 0) { $cacheBits += ('L3 ' + (Format-Size ($l3 * 1KB))) }
        $cacheText = if ($cacheBits.Count -gt 0) { $cacheBits -join ' / ' } else { '未知' }

        if ($cpus.Count -gt 1) {
            Add-Line ''
            Add-Line ("  [{0}] {1}" -f $ci, $cname)
            $useSub = $true
        } else {
            $useSub = $false
        }

        $items = [ordered]@{
            '型号'      = $cname
            '制造商'    = $cMake
            '插槽'      = $cSocket
            '核心/线程' = ("{0} 核 / {1} 线程" -f $cCores, $cLogical)
            '主频'      = $freqText
            '缓存'      = $cacheText
            '架构'      = $cpuArch
            'ProcessorId' = $pidVal
        }
        foreach ($k in $items.Keys) {
            if ($useSub) { Add-SubKv $k $items[$k] } else { Add-Kv $k $items[$k] }
        }
    }
}

# ---------- 三、内存 ----------
Add-Section '三、内存'
$sumStick = 0.0
foreach ($m in $mems) { $sumStick += [double](Get-Prop $m 'Capacity' 0) }
$totalPhysical = [double](Get-Prop $cs 'TotalPhysicalMemory' 0)
$visibleKB = [double](Get-Prop $os 'TotalVisibleMemorySize' 0)
$smbiosMem = Get-SmbiosMemoryDevices
$smbiosEntries = @($smbiosMem.Entries)
$smbiosEmpty = @($smbiosEntries | Where-Object { $_.Empty })
$slotTotal = 0
foreach ($ma in $memArrays) { $slotTotal += [int](Get-Prop $ma 'MemoryDevices' 0) }
# 部分 BIOS 的 MemoryDevices 少报，以原始 SMBIOS Type 17 条目数 / 已插条数 / WMI 值三者的最大值为准
if ($smbiosEntries.Count -gt $slotTotal) { $slotTotal = $smbiosEntries.Count }
if ($mems.Count -gt $slotTotal) { $slotTotal = $mems.Count }

$installedBytes = if ($sumStick -gt 0) { $sumStick } else { $totalPhysical }
Add-Kv '已安装内存' ("{0}（{1}）" -f (Format-Size $installedBytes), (Format-BytesExact $installedBytes))
if ($visibleKB -gt 0) {
    Add-Kv '系统可识别内存' ("{0}（{1}）" -f (Format-Size ($visibleKB * 1KB)), (Format-BytesExact ($visibleKB * 1KB)))
}
if ($mems.Count -eq 0) {
    if ($slotTotal -gt 0) {
        Add-Kv '内存条数量' ("未能读取内存条明细（SMBIOS 报告插槽共 {0} 个）" -f $slotTotal)
    } else {
        Add-Kv '内存条数量' '未能读取内存条明细（可能受权限或平台限制）'
    }
} else {
    if ($slotTotal -gt 0) {
        Add-Kv '内存条数量' ("{0} 根（插槽: 已使用 {0} / 共 {1}）" -f $mems.Count, $slotTotal)
    } else {
        Add-Kv '内存条数量' ("{0} 根" -f $mems.Count)
    }
    $typeNames = @($mems | ForEach-Object { Get-MemoryTypeName $_ } | Select-Object -Unique)
    Add-Kv '内存类型' ($typeNames -join '、')

    $speedNames = @()
    foreach ($m in $mems) {
        $sp = [int](Get-Prop $m 'ConfiguredClockSpeed' 0)
        if ($sp -le 0) { $sp = [int](Get-Prop $m 'Speed' 0) }
        if ($sp -gt 0) { $speedNames += ("{0} MHz" -f $sp) }
    }
    $speedNames = @($speedNames | Select-Object -Unique)
    if ($speedNames.Count -gt 0) { Add-Kv '内存频率' ($speedNames -join '、') }

    Add-Line ''
    Add-Line '  逐根明细:'
    $mi = 0
    foreach ($m in $mems) {
        $mi++
        $cap = [double](Get-Prop $m 'Capacity' 0)
        $typ = Get-MemoryTypeName $m
        $cfg = [int](Get-Prop $m 'ConfiguredClockSpeed' 0)
        $rated = [int](Get-Prop $m 'Speed' 0)
        $freqText = '未知'
        if ($cfg -gt 0) {
            $freqText = ("{0} MHz" -f $cfg)
            if ($rated -gt 0 -and $rated -ne $cfg) { $freqText += ("（标称 {0} MT/s）" -f $rated) }
        } elseif ($rated -gt 0) {
            $freqText = ("{0} MHz" -f $rated)
        }
        $loc = Clean-Str (Get-Prop $m 'DeviceLocator')
        $bank = Clean-Str (Get-Prop $m 'BankLabel')
        $slotText = $loc
        if ($bank -and $bank -ne $loc) {
            if ($slotText) { $slotText += (' / ' + $bank) } else { $slotText = $bank }
        }
        if (-not $slotText) { $slotText = '未知' }
        $mMfr = Clean-Str (Get-Prop $m 'Manufacturer')
        $mPn = Clean-Str (Get-Prop $m 'PartNumber')
        $mSn = Clean-Str (Get-Prop $m 'SerialNumber')

        Add-Line ("    条 {0}: 插槽 {1} | 容量 {2} | 类型 {3} | 频率 {4}" -f $mi, $slotText, (Format-Size $cap), $typ, $freqText)
        $detail = @()
        if ($mMfr) { $detail += ('厂商 ' + $mMfr) }
        if ($mPn) { $detail += ('部件号 ' + $mPn) }
        if ($mSn) { $detail += ('序列号 ' + $mSn) }
        if ($detail.Count -gt 0) { Add-Line ('           ' + ($detail -join ' | ')) }
    }
    $emptyLocators = @($smbiosEmpty | ForEach-Object { $_.Locator })
    $emptyCount = $slotTotal - $mems.Count
    if ($emptyCount -lt 0) { $emptyCount = 0 }
    if ($emptyLocators.Count -gt 0) {
        Add-Line ("    空插槽: {0} 个 -> {1}" -f $emptyLocators.Count, ($emptyLocators -join '、'))
    } elseif ($emptyCount -gt 0) {
        Add-Line ("    空插槽: {0} 个（位置未知）" -f $emptyCount)
    }
}

# ---------- 四、磁盘与分区 ----------
Add-Section '四、磁盘与分区'
$disks = @()
if ($null -ne (Get-Command Get-Disk -ErrorAction SilentlyContinue)) {
    try { $disks = @(Get-Disk -ErrorAction SilentlyContinue | Sort-Object Number) } catch { $disks = @() }
}
if ($disks.Count -gt 0) {
    $pdMap = @{}
    foreach ($pd in @(Get-PhysicalDisk -ErrorAction SilentlyContinue)) {
        $pdMap[[string]$pd.DeviceId] = $pd
    }
    $diskInfos = New-Object System.Collections.ArrayList
    $totalParts = 0
    foreach ($d in $disks) {
        $parts = @()
        try { $parts = @(Get-Partition -DiskNumber $d.Number -ErrorAction SilentlyContinue | Sort-Object PartitionNumber) } catch { $parts = @() }
        $totalParts += $parts.Count
        [void]$diskInfos.Add(@{ Disk = $d; Parts = $parts; Pd = $pdMap[[string]$d.Number] })
    }
    Add-Kv '磁盘总数' ("{0} 块" -f $disks.Count)
    Add-Kv '分区总数' ("{0} 个（含系统/保留/恢复等隐藏分区）" -f $totalParts)

    foreach ($info in $diskInfos) {
        $d = $info.Disk
        $parts = $info.Parts
        $pd = $info.Pd
        $dNo = [int](Get-Prop $d 'Number' 0)
        $dModel = Clean-Str (Get-Prop $d 'FriendlyName')
        $dSize = [double](Get-Prop $d 'Size' 0)
        $dBus = Clean-Str (Get-Prop $d 'BusType')
        if (-not $dBus) { $dBus = '未知' }
        $dStyle = Clean-Str (Get-Prop $d 'PartitionStyle')
        if (-not $dStyle) { $dStyle = '未知' }
        $dHealth = Clean-Str (Get-Prop $d 'HealthStatus')
        $dOps = @(Get-Prop $d 'OperationalStatus' @())
        $dSerial = Clean-Str (Get-Prop $d 'SerialNumber')
        $dFw = Clean-Str (Get-Prop $d 'FirmwareVersion')
        $dMedia = ''
        if ($pd) {
            $dMedia = Clean-Str (Get-Prop $pd 'MediaType')
            if ($dMedia -match '^\d+$') { $dMedia = '' }
            if ($dMedia -eq 'Unspecified') { $dMedia = '' }
        }

        Add-Line ''
        Add-Line ("  [磁盘 {0}] {1}" -f $dNo, $dModel)
        Add-SubKv '容量' ("{0}（{1}）" -f (Format-Size $dSize), (Format-BytesExact $dSize))
        $mediaText = if ($dMedia) { $dMedia } else { '未知' }
        Add-SubKv '接口/介质' ("{0} / {1}" -f $dBus, $mediaText)
        $opText = ''
        if ($dOps.Count -gt 0) { $opText = ' (' + ($dOps -join ', ') + ')' }
        Add-SubKv '分区表/状态' ("{0} / 健康: {1}{2}" -f $dStyle, $(if ($dHealth) { $dHealth } else { '未知' }), $opText)
        if ($dSerial) { Add-SubKv '序列号' $dSerial }
        if ($dFw) { Add-SubKv '固件版本' $dFw }
        Add-SubKv '分区数量' ("{0} 个" -f $parts.Count)

        $sumPart = 0.0
        foreach ($p in $parts) {
            $pNo = Get-Prop $p 'PartitionNumber' '?'
            $pSize = [double](Get-Prop $p 'Size' 0)
            $sumPart += $pSize
            $pTypeRaw = Clean-Str (Get-Prop $p 'Type')
            $pType = Get-PartitionTypeName $pTypeRaw
            $dl = Get-Prop $p 'DriveLetter' ''
            $letter = ''
            if ([string]$dl -match '^[A-Za-z]$') { $letter = ([string]$dl).ToUpper() + ':' }

            Add-Line ("      分区 {0}: {1}  大小 {2}（{3}）" -f $pNo, $pType, (Format-Size $pSize), (Format-BytesExact $pSize))

            $vol = $null
            try { $vol = $p | Get-Volume -ErrorAction SilentlyContinue } catch { $vol = $null }
            $volBits = @()
            if ($letter) { $volBits += ('盘符 ' + $letter) } else { $volBits += '盘符 无' }
            if ($vol) {
                $vLabel = Clean-Str (Get-Prop $vol 'FileSystemLabel')
                if ($vLabel) { $volBits += ('卷标 ' + $vLabel) }
                $vFs = Clean-Str (Get-Prop $vol 'FileSystem')
                if ($vFs) { $volBits += ('文件系统 ' + $vFs) }
                $vSize = [double](Get-Prop $vol 'Size' 0)
                $vFree = [double](Get-Prop $vol 'SizeRemaining' 0)
                if ($vSize -gt 0) {
                    $vUsed = if ($vSize -ge $vFree) { $vSize - $vFree } else { 0 }
                    $volBits += ('可用 {0}' -f (Format-Size $vFree))
                    $volBits += ('已用 {0}' -f (Format-Size $vUsed))
                }
            } elseif (-not $letter) {
                $volBits += '未挂载卷/无文件系统'
            } else {
                $volBits += '无文件系统信息'
            }
            Add-Line ('              ' + ($volBits -join ' | '))
        }
        $gap = $dSize - $sumPart
        if ($gap -gt 1MB) {
            Add-Line ("      未分区/分区间隙（容量差）: {0}（{1}）" -f (Format-Size $gap), (Format-BytesExact $gap))
        }
    }
} else {
    # Storage 模块缺失/服务异常时的回退（WMI）
    $wdisks = @(Get-CimData 'Win32_DiskDrive')
    $wparts = @(Get-CimData 'Win32_DiskPartition')
    Add-Kv '磁盘总数' ("{0} 块" -f $wdisks.Count)
    Add-Kv '分区总数' ("{0} 个" -f $wparts.Count)
    foreach ($d in $wdisks) {
        $dIdx = [int](Get-Prop $d 'Index' 0)
        $dSize = [double](Get-Prop $d 'Size' 0)
        Add-Line ''
        Add-Line ("  [磁盘 {0}] {1}" -f $dIdx, (Clean-Str (Get-Prop $d 'Model')))
        Add-SubKv '容量' ("{0}（{1}）" -f (Format-Size $dSize), (Format-BytesExact $dSize))
        Add-SubKv '接口' (Clean-Str (Get-Prop $d 'InterfaceType'))
        $dParts = @($wparts | Where-Object { [int](Get-Prop $_ 'DiskIndex' -1) -eq $dIdx })
        Add-SubKv '分区数量' ("{0} 个" -f $dParts.Count)
        foreach ($p in $dParts) {
            $pSize = [double](Get-Prop $p 'Size' 0)
            Add-Line ("      分区 {0}: {1}  大小 {2}（{3}）" -f (Get-Prop $p 'Index' '?'), (Clean-Str (Get-Prop $p 'Type')), (Format-Size $pSize), (Format-BytesExact $pSize))
        }
    }
}

# ---------- 盘符与卷汇总 ----------
$lds = @(Get-CimData 'Win32_LogicalDisk' | Sort-Object DeviceID)
if ($lds.Count -gt 0) {
    Add-Line ''
    Add-Line '  [盘符与卷汇总]'
    foreach ($ld in $lds) {
        $dev = Clean-Str (Get-Prop $ld 'DeviceID')
        $dt = [int](Get-Prop $ld 'DriveType' 0)
        $dtName = Get-DriveTypeName $dt
        $ldFs = Clean-Str (Get-Prop $ld 'FileSystem')
        $ldLabel = Clean-Str (Get-Prop $ld 'VolumeName')
        $ldSize = [double](Get-Prop $ld 'Size' 0)
        $ldFree = [double](Get-Prop $ld 'FreeSpace' 0)
        $bits = @()
        $bits += ('[' + $dtName + ']')
        if ($ldFs) { $bits += $ldFs } else { $bits += '无文件系统' }
        if ($ldSize -gt 0) {
            $ldUsed = if ($ldSize -ge $ldFree) { $ldSize - $ldFree } else { 0 }
            $ldPct = [math]::Round(($ldUsed / $ldSize) * 100, 1)
            $bits += ('总 ' + (Format-Size $ldSize))
            $bits += ('可用 ' + (Format-Size $ldFree))
            $bits += ('已用 {0}（{1}%）' -f (Format-Size $ldUsed), $ldPct)
        } else {
            $bits += '无媒体/无容量'
        }
        if ($ldLabel) { $bits += ('卷标 ' + $ldLabel) }
        $prov = Clean-Str (Get-Prop $ld 'ProviderName')
        if ($prov) { $bits += ('位置 ' + $prov) }
        Add-Line ("    {0,-3} {1}" -f $dev, ($bits -join ' | '))
    }
}

# ---------- 五、网卡与网络 ----------
Add-Section '五、网卡与网络（IP / MAC）'
$rawAdapters = @()
if ($null -ne (Get-Command Get-NetAdapter -ErrorAction SilentlyContinue)) {
    try { $rawAdapters = @(Get-NetAdapter -IncludeHidden -ErrorAction SilentlyContinue) } catch { $rawAdapters = @() }
}
if ($rawAdapters.Count -gt 0) {
    $allAdapters = @($rawAdapters | Where-Object {
        if (-not [string]::IsNullOrWhiteSpace([string]$_.MacAddress)) { return $true }
        # 没有 MAC 但确实拿到 IP 的接口（如 PPPoE / VPN 拨号）也保留
        $aidx = Get-Prop $_ 'ifIndex' $null
        if ($null -ne $aidx) {
            $aips = @(Get-NetIPAddress -InterfaceIndex $aidx -ErrorAction SilentlyContinue | Where-Object {
                ([string]$_.IPAddress) -notlike '127.*' -and ([string]$_.IPAddress) -ne '::1'
            })
            if ($aips.Count -gt 0) { return $true }
        }
        return $false
    })
    $statusOrder = {
        switch ([string]$_.Status) {
            'Up' { 0 }
            'Disconnected' { 1 }
            'Disabled' { 2 }
            'Not Present' { 3 }
            default { 4 }
        }
    }
    $adapters = @($allAdapters | Sort-Object @{ Expression = $statusOrder }, @{ Expression = { [string]$_.Name } })
    $upCount = @($allAdapters | Where-Object { [string]$_.Status -eq 'Up' }).Count
    Add-Kv '网卡数量' ("{0} 个（含虚拟/未连接；无 MAC 且无 IP 的伪接口已省略）" -f $adapters.Count)
    Add-Kv '当前已连接' ("{0} 个" -f $upCount)

    if ($adapters.Count -eq 0) {
        Add-Line '  未检测到网卡。'
    }
    $ai = 0
    foreach ($a in $adapters) {
        $ai++
        $aName = Clean-Str (Get-Prop $a 'Name')
        $aDesc = Clean-Str (Get-Prop $a 'InterfaceDescription')
        $aStatus = Clean-Str (Get-Prop $a 'Status')
        $aMac = Clean-Str (Get-Prop $a 'MacAddress')
        if (-not $aMac) { $aMac = '(无 MAC)' }
        $aLink = Clean-Str (Get-Prop $a 'LinkSpeed')
        $aIdx = Get-Prop $a 'ifIndex' $null
        $aVirtual = [bool](Get-Prop $a 'Virtual' $false)
        $aType = if ($aVirtual) { '虚拟网卡' } else { '物理网卡' }
        $aDriver = Clean-Str (Get-Prop $a 'DriverProvider')
        $aDrvVer = Clean-Str (Get-Prop $a 'DriverVersion')

        Add-Line ''
        Add-Line ("  [{0}] {1}（{2}）" -f $ai, $aName, $aDesc)
        Add-Line ("      状态 {0} | 类型 {1} | 速率 {2} | ifIndex {3}" -f (Get-NetStatusName $aStatus), $aType, $(if ($aLink) { $aLink } else { '未知' }), $aIdx)
        Add-Line ("      MAC  {0}" -f $aMac)
        if ($aDriver -or $aDrvVer) {
            Add-Line ("      驱动 {0}" -f (($aDriver + ' ' + $aDrvVer).Trim()))
        }

        $ipList = @()
        if ($null -ne $aIdx) {
            try { $ipList = @(Get-NetIPAddress -InterfaceIndex $aIdx -ErrorAction SilentlyContinue) } catch { $ipList = @() }
        }
        $v4 = @($ipList | Where-Object { [string]$_.AddressFamily -eq 'IPv4' } | Sort-Object @{ Expression = { if (([string]$_.IPAddress).StartsWith('169.254.')) { 1 } else { 0 } } }, @{ Expression = { [string]$_.IPAddress } })
        $v6 = @($ipList | Where-Object { [string]$_.AddressFamily -eq 'IPv6' } | Sort-Object @{ Expression = { if (([string]$_.IPAddress).StartsWith('fe80')) { 1 } else { 0 } } }, @{ Expression = { [string]$_.IPAddress } })

        if ($v4.Count -eq 0) {
            Add-Line '      IPv4 无'
        } else {
            $first = $true
            foreach ($ip in $v4) {
                $addr = [string]$ip.IPAddress
                $plen = [int]$ip.PrefixLength
                $mask = Convert-PrefixToMask $plen
                $extra = @()
                if ($mask) { $extra += ('子网掩码 ' + $mask) }
                if ($addr.StartsWith('169.254.')) { $extra += 'APIPA 自动私有地址' }
                $suffix = if ($extra.Count -gt 0) { '（' + ($extra -join '，') + '）' } else { '' }
                if ($first) {
                    Add-Line ("      IPv4 {0}/{1}{2}" -f $addr, $plen, $suffix)
                    $first = $false
                } else {
                    Add-Line ("           {0}/{1}{2}" -f $addr, $plen, $suffix)
                }
            }
        }

        if ($v6.Count -eq 0) {
            Add-Line '      IPv6 无'
        } else {
            $first6 = $true
            foreach ($ip in $v6) {
                if ($first6) {
                    Add-Line ("      IPv6 {0}/{1}" -f $ip.IPAddress, $ip.PrefixLength)
                    $first6 = $false
                } else {
                    Add-Line ("           {0}/{1}" -f $ip.IPAddress, $ip.PrefixLength)
                }
            }
        }

        $gws = @()
        if ($null -ne $aIdx) {
            try {
                $g4 = @(Get-NetRoute -InterfaceIndex $aIdx -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue | ForEach-Object { [string]$_.NextHop } | Where-Object { $_ -and $_ -ne '0.0.0.0' })
                $g6 = @(Get-NetRoute -InterfaceIndex $aIdx -DestinationPrefix '::/0' -ErrorAction SilentlyContinue | ForEach-Object { [string]$_.NextHop } | Where-Object { $_ -and $_ -ne '::' })
                $gws = @($g4 + $g6 | Select-Object -Unique)
            } catch { $gws = @() }
        }
        Add-Line ("      网关 {0}" -f $(if ($gws.Count -gt 0) { $gws -join ', ' } else { '无' }))

        $dns = @()
        if ($null -ne $aIdx) {
            try {
                $dns = @(Get-DnsClientServerAddress -InterfaceIndex $aIdx -ErrorAction SilentlyContinue | ForEach-Object { @($_.ServerAddresses) } | Where-Object { $_ } | Select-Object -Unique)
            } catch { $dns = @() }
        }
        Add-Line ("      DNS  {0}" -f $(if ($dns.Count -gt 0) { $dns -join ', ' } else { '无' }))

        $dhcpText = '未知'
        if ($null -ne $aIdx) {
            try {
                $nii = @(Get-NetIPInterface -InterfaceIndex $aIdx -AddressFamily IPv4 -ErrorAction SilentlyContinue) | Select-Object -First 1
                if ($nii) {
                    $dh = [string]$nii.Dhcp
                    if ($dh -eq 'Enabled') { $dhcpText = '已启用' }
                    elseif ($dh -eq 'Disabled') { $dhcpText = '未启用（静态 IP）' }
                }
            } catch { }
        }
        Add-Line ("      DHCP {0}" -f $dhcpText)
    }
} else {
    # NetAdapter 模块缺失/服务异常时的回退（WMI）
    $cfgs = @(Get-CimData 'Win32_NetworkAdapterConfiguration' | Where-Object {
        $m = Clean-Str (Get-Prop $_ 'MACAddress')
        $d = Clean-Str (Get-Prop $_ 'Description')
        $m -and ($d -notmatch 'WAN Miniport')
    })
    Add-Kv '网卡数量' ("{0} 个（有 MAC 的网卡）" -f $cfgs.Count)
    $ai = 0
    foreach ($c in $cfgs) {
        $ai++
        Add-Line ''
        Add-Line ("  [{0}] {1}" -f $ai, (Clean-Str (Get-Prop $c 'Description')))
        Add-Line ("      MAC  {0}" -f (Clean-Str (Get-Prop $c 'MACAddress')))
        $ips = @(Get-Prop $c 'IPAddress' @())
        $subs = @(Get-Prop $c 'IPSubnet' @())
        if ($ips.Count -eq 0) {
            Add-Line '      IP   无'
        } else {
            for ($k = 0; $k -lt $ips.Count; $k++) {
                $sub = ''
                if ($k -lt $subs.Count) { $sub = [string]$subs[$k] }
                $suffix = if ($sub) { ' / ' + $sub } else { '' }
                if ($k -eq 0) { Add-Line ("      IP   {0}{1}" -f $ips[$k], $suffix) }
                else { Add-Line ("           {0}{1}" -f $ips[$k], $suffix) }
            }
        }
        $gw = @(Get-Prop $c 'DefaultIPGateway' @())
        Add-Line ("      网关 {0}" -f $(if ($gw.Count -gt 0) { $gw -join ', ' } else { '无' }))
        $dns = @(Get-Prop $c 'DNSServerSearchOrder' @())
        Add-Line ("      DNS  {0}" -f $(if ($dns.Count -gt 0) { $dns -join ', ' } else { '无' }))
        $dh = Get-Prop $c 'DHCPEnabled' $null
        Add-Line ("      DHCP {0}" -f $(if ($dh -eq $true) { '已启用' } elseif ($dh -eq $false) { '未启用（静态 IP）' } else { '未知' }))
    }
}

Add-Line ''
Add-Line ('=' * 64)
Add-Line ('  报告结束  生成时间 ' + (Get-Date).ToString('yyyy-MM-dd HH:mm:ss'))

# ============================================================
# 仅输出报告文本（一键体检：由管理端保存到管理端电脑）
# ============================================================
if ($NoSave) {
    foreach ($line in $script:Lines) { Write-Output $line }
    return
}

# ============================================================
# 保存报告到桌面并显示
# ============================================================
$saveDir = $OutDir
if (-not $saveDir) {
    try { $saveDir = [Environment]::GetFolderPath('Desktop') } catch { $saveDir = '' }
}
if (-not $saveDir) { $saveDir = Join-Path $env:USERPROFILE 'Desktop' }
if (-not (Test-Path -LiteralPath $saveDir)) {
    try { New-Item -ItemType Directory -Path $saveDir -Force | Out-Null } catch { }
}
if (-not (Test-Path -LiteralPath $saveDir)) { $saveDir = (Get-Location).Path }

$safeName = ($computerName -replace '[\\/:*?"<>|]', '_')
$reportFile = Join-Path $saveDir ("主机信息_{0}_{1}.txt" -f $safeName, $now.ToString('yyyyMMdd_HHmmss'))
$saved = $false
try {
    [IO.File]::WriteAllLines($reportFile, $script:Lines.ToArray(), (New-Object Text.UTF8Encoding($true)))
    $saved = $true
} catch {
    $reportFile = ''
}

foreach ($line in $script:Lines) {
    if ($line -match '^={10,}$') { Write-Host $line -ForegroundColor Cyan }
    elseif ($line -match '^\[.+\]$') { Write-Host $line -ForegroundColor Yellow }
    else { Write-Host $line }
}
Write-Host ''
if ($saved) {
    Write-Host ('报告已保存: ' + $reportFile) -ForegroundColor Green
} else {
    Write-Host '警告: 报告文件保存失败（仅显示在屏幕上）。' -ForegroundColor Red
}
if (-not $NoPause) { Read-Host '按回车退出' }
if ($saved) { exit 0 } else { exit 1 }
