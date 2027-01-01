<#
  Windows AI助手-客户端 · PowerShell 版协助脚本（pc_remote_agent.ps1）
  ------------------------------------------------------------
  作用：在「需要被协助的电脑」上运行一个轻量、带配对码保护的协助端。
       Windows AI助手（主控端）通过局域网直连本脚本监听的端口，执行：
         - ping / info          状态与计算机信息
         - run_json             只读探测脚本（由主控端下发）
         - run_script           经用户在主控端点击「批准并执行」后的修改脚本
  用法：双击压缩包里的「启动协助.cmd」，或：
         powershell -NoProfile -ExecutionPolicy Bypass -File .\pc_remote_agent.ps1
  参数：-Port 28765（默认）  -Code XXXX-XXXX-XXXX（可选，默认使用本机当前 IP 对应网卡的 MAC 地址，取不到时随机生成）
        -Elevated（内部使用：UAC 提权重启后的标记）
        -NoElevate（调试/测试：不尝试 UAC 提权）
  说明：关闭本窗口或按 Ctrl+C 即结束协助；管理员运行时退出会自动移除临时防火墙规则。
#>
param(
  [int]$Port = 28765,
  [string]$Code = '',
  [switch]$Elevated,
  [switch]$NoElevate
)

$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'
$WarningPreference = 'SilentlyContinue'
try {
  [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
  $OutputEncoding = New-Object System.Text.UTF8Encoding($false)
} catch {}

function Test-IsAdmin {
  try {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $p = New-Object Security.Principal.WindowsPrincipal($id)
    return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
  } catch { return $false }
}

# ---------------------------------------------------------------- 1) UAC 自动提权（一次）
if (-not (Test-IsAdmin) -and -not $Elevated -and -not $NoElevate) {
  Write-Host '正在请求管理员权限（如弹出“用户账户控制”请点击“是”）…' -ForegroundColor Yellow
  $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $PSCommandPath + '"'), '-Port', [string]$Port, '-Elevated')
  if ($Code) { $argList += @('-Code', $Code) }
  try {
    Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList $argList | Out-Null
    exit 0
  } catch {
    Write-Host '未获得管理员授权，将以标准权限继续（只读检查不受影响，部分修复可能失败）。' -ForegroundColor Yellow
    Write-Host ''
  }
}

$script:IsAdmin = Test-IsAdmin

# ---------------------------------------------------------------- 2) 配对码（默认：本机当前 IP 对应网卡的 MAC 地址）
# 未指定 -Code 时默认使用本机当前出站 IP 所在网卡的 MAC 地址（格式 XXXX-XXXX-XXXX）；
# 取不到 MAC 时回退为随机生成 12 位；-Code 指定的码若不等于本机 MAC 码则视为随机码。
$script:CodeType = 'random'
$codeMacDisplay = ''
$codeMacCode = ''
$codePrimaryIp = ''
try {
  $udp = New-Object System.Net.Sockets.UdpClient
  try {
    $udp.Connect('10.255.255.255', 1)
    $codePrimaryIp = ([System.Net.IPEndPoint]$udp.Client.LocalEndPoint).Address.ToString()
  } finally { try { $udp.Close() } catch {} }
} catch {}
$codeNics = @()
try {
  $codeNics = @(Get-CimInstance Win32_NetworkAdapterConfiguration -ErrorAction SilentlyContinue |
    Where-Object { $_.IPEnabled -eq $true -and $_.MACAddress } | ForEach-Object {
      [pscustomobject]@{
        Mac = ([string]$_.MACAddress).ToUpper()
        IPs = @($_.IPAddress | Where-Object { $_ -match '^\d+\.\d+\.\d+\.\d+$' })
        Gateways = @($_.DefaultIPGateway | Where-Object { $_ })
      }
    })
} catch {}
$codePrimaryMac = ''
if ($codePrimaryIp) {
  $m = $codeNics | Where-Object { @($_.IPs) -contains $codePrimaryIp } | Select-Object -First 1
  if ($m) { $codePrimaryMac = [string]$m.Mac }
}
if (-not $codePrimaryMac) {
  $m = $codeNics | Where-Object { @($_.Gateways).Count -gt 0 } | Select-Object -First 1
  if ($m) { $codePrimaryMac = [string]$m.Mac }
}
if (-not $codePrimaryMac -and $codeNics.Count -gt 0) { $codePrimaryMac = [string]$codeNics[0].Mac }
$codeMacNorm = ($codePrimaryMac -replace '[^0-9A-Fa-f]', '').ToUpper()
if ($codeMacNorm.Length -eq 12 -and $codeMacNorm -ne '000000000000') {
  $codeMacDisplay = $codeMacNorm.Substring(0,2) + ':' + $codeMacNorm.Substring(2,2) + ':' + $codeMacNorm.Substring(4,2) + ':' + $codeMacNorm.Substring(6,2) + ':' + $codeMacNorm.Substring(8,2) + ':' + $codeMacNorm.Substring(10,2)
  $codeMacCode = $codeMacNorm.Substring(0,4) + '-' + $codeMacNorm.Substring(4,4) + '-' + $codeMacNorm.Substring(8,4)
}
if (-not $Code) {
  if ($codeMacCode) {
    $Code = $codeMacCode
    $script:CodeType = 'mac'
  } else {
    $bytes = New-Object byte[] 6
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $Code = (($bytes | ForEach-Object { $_.ToString('X2') }) -join '')
    $script:CodeType = 'random'
  }
} elseif ($codeMacCode -and (($Code -replace '[^0-9A-Za-z]', '').ToUpper()) -eq $codeMacNorm) {
  $script:CodeType = 'mac'
}
$norm = ($Code -replace '[^0-9A-Za-z]', '').ToUpper()
if ($norm.Length -lt 6) {
  Write-Host '配对码太短（至少 6 位字母/数字）。' -ForegroundColor Red
  exit 1
}
$script:ExpectedCode = $norm

# ---- 安全协议 v2：HMAC-SHA256 签名 / 防重放 / 首次连接自动配对 / 已配对管理端列表 / 审计日志
$script:TrustDir = Join-Path $env:LOCALAPPDATA 'WindowsAI助手'
if (-not $env:LOCALAPPDATA) { $script:TrustDir = Join-Path $env:TEMP 'WindowsAI助手' }
$script:AuditDir = $script:TrustDir
$script:TrustPath = Join-Path $script:TrustDir 'agent_trust.json'
$script:AuditPath = Join-Path $script:TrustDir 'agent_audit.log'
$script:Nonces = @{}
try {
  $sha = [Security.Cryptography.SHA256]::Create()
  $hb = $sha.ComputeHash([Text.Encoding]::ASCII.GetBytes($script:ExpectedCode))
  $script:CodeFp = (((($hb | ForEach-Object { $_.ToString('x2') }) -join '')).Substring(0, 16))
} catch { $script:CodeFp = '' }

function Write-AgentAudit {
  param([string]$EventName, $Fields)
  try {
    if (-not (Test-Path -LiteralPath $script:AuditDir)) { New-Item -ItemType Directory -Path $script:AuditDir -Force | Out-Null }
    if (Test-Path -LiteralPath $script:AuditPath) {
      try {
        $fi = Get-Item -LiteralPath $script:AuditPath -ErrorAction SilentlyContinue
        if ($fi -and $fi.Length -gt 2097152) { Move-Item -LiteralPath $script:AuditPath -Destination ($script:AuditPath + '.1') -Force }
      } catch {}
    }
    $entry = [ordered]@{ time = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss'); event = $EventName }
    if ($Fields) { foreach ($k in @($Fields.Keys)) { $entry[$k] = $Fields[$k] } }
    $line = ($entry | ConvertTo-Json -Compress -Depth 4)
    [IO.File]::AppendAllText($script:AuditPath, [string]$line + "`r`n", (New-Object System.Text.UTF8Encoding($false)))
  } catch {}
}

function Get-TrustedClients {
  try {
    if (Test-Path -LiteralPath $script:TrustPath) {
      $raw = [IO.File]::ReadAllText($script:TrustPath, [Text.Encoding]::UTF8)
      if ($raw -and $raw.Trim()) {
        $obj = ConvertFrom-Json $raw
        if ($obj -and $obj.clients) { return @($obj.clients) }
      }
    }
  } catch {}
  return @()
}

function Test-TrustedClient {
  param([string]$Cid)
  if (-not $script:CodeFp) { return $false }
  foreach ($c in @(Get-TrustedClients)) {
    if ([string]$c.id -eq $Cid -and [string]$c.code_fp -eq $script:CodeFp) { return $true }
  }
  return $false
}

function Save-TrustedClient {
  param([string]$Cid, [string]$Name, [string]$Peer)
  try {
    if (-not (Test-Path -LiteralPath $script:TrustDir)) { New-Item -ItemType Directory -Path $script:TrustDir -Force | Out-Null }
    $list = New-Object System.Collections.ArrayList
    foreach ($c in @(Get-TrustedClients)) {
      # 保留其他配对码分组的管理端记录，只替换当前配对码下同一 client_id 的条目
      if ([string]$c.code_fp -eq $script:CodeFp -and [string]$c.id -eq $Cid) { continue }
      [void]$list.Add($c)
    }
    $stamp = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
    [void]$list.Add([pscustomobject]@{ id = $Cid; code_fp = $script:CodeFp; name = $Name; peer = $Peer; paired_at = $stamp; last_seen = $stamp })
    if ($list.Count -gt 32) { $list = $list.GetRange($list.Count - 32, 32) }
    $obj = @{ clients = @($list) }
    [IO.File]::WriteAllText($script:TrustPath, ($obj | ConvertTo-Json -Depth 5), (New-Object System.Text.UTF8Encoding($false)))
  } catch {}
}

function Test-SignedRequest {
  param($Req)
  $out = @{ ok = $false; error = '请求格式错误'; params = @{}; method = ''; client_id = ''; req_id = '' }
  try {
    $out.req_id = [string]$Req.id
    $out.method = [string]$Req.method
    $ver = 0
    try { $ver = [int]$Req.v } catch {}
    if ($ver -ne 2) { $out.error = '对方管理端版本过旧或不支持安全签名协议，请使用新版管理端'; return $out }
    $ts = [int64]0
    try { $ts = [int64]$Req.ts } catch { $out.error = '请求时间戳无效'; return $out }
    $nonce = ([string]$Req.nonce).ToLower()
    $cid = ([string]$Req.client_id).ToLower()
    $sig = ([string]$Req.sig).ToLower()
    if ($nonce -notmatch '^[0-9a-f]{32}$' -or $cid -notmatch '^[0-9a-f]{32}$') { $out.error = '请求标识格式错误'; return $out }
    if (-not ($Req.PSObject.Properties.Name -contains 'params_json') -or -not ($Req.params_json -is [string])) { $out.error = '请求参数格式错误'; return $out }
    $pjson = [string]$Req.params_json
    $nowEpoch = [int64][DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    if ([Math]::Abs($nowEpoch - $ts) -gt 300) { $out.error = '请求时间戳已过期（请校准双方电脑时间）'; return $out }
    $signText = (@('itexe-remote-v2', $out.req_id, $out.method, [string]$ts, $nonce, $cid, $pjson) -join "`n")
    $keyBytes = [Text.Encoding]::ASCII.GetBytes($script:ExpectedCode)
    $hmac = New-Object System.Security.Cryptography.HMACSHA256 -ArgumentList (,$keyBytes)
    $sigBytes = $hmac.ComputeHash([Text.Encoding]::UTF8.GetBytes($signText))
    $expected = (($sigBytes | ForEach-Object { $_.ToString('x2') }) -join '')
    if ($expected -ne $sig) { $out.error = '配对码错误或请求签名无效'; return $out }
    if ($script:Nonces.ContainsKey($nonce) -and [double]$script:Nonces[$nonce] -gt $nowEpoch) { $out.error = '请求已过期或重复（防重放校验未通过）'; return $out }
    $script:Nonces[$nonce] = ($nowEpoch + 600)
    if ($script:Nonces.Count -gt 2000) {
      foreach ($k in @($script:Nonces.Keys)) { if ([double]$script:Nonces[$k] -le $nowEpoch) { $script:Nonces.Remove($k) } }
    }
    $parsed = $null
    if ($pjson.Trim()) { try { $parsed = ConvertFrom-Json $pjson } catch { $parsed = $null } }
    if ($null -eq $parsed) { $parsed = [pscustomobject]@{} }
    $out.params = $parsed
    $out.client_id = $cid
    $out.ok = $true
    $out.error = ''
  } catch { $out.error = '请求校验失败' }
  return $out
}

# ---- 安全协议 v3：HKDF-SHA256 + HMAC-SHA256-CTR + Encrypt-then-MAC（与 app/remote_crypto.py 信封格式一致）
function ConvertTo-HexStr {
  param([byte[]]$Bytes)
  if ($null -eq $Bytes -or $Bytes.Length -eq 0) { return '' }
  return (($Bytes | ForEach-Object { $_.ToString('x2') }) -join '')
}
function Get-HexBytes {
  param([string]$Hex)
  if (-not $Hex) { return ,(New-Object byte[] 0) }
  $n = [int]($Hex.Length / 2)
  $b = New-Object byte[] $n
  for ($i = 0; $i -lt $n; $i++) { $b[$i] = [Convert]::ToByte($Hex.Substring($i * 2, 2), 16) }
  return ,$b
}
function Get-HmacSha256Bytes {
  param([byte[]]$Key, [byte[]]$Data)
  $h = New-Object System.Security.Cryptography.HMACSHA256 -ArgumentList (,$Key)
  try { return ,($h.ComputeHash($Data)) } finally { $h.Dispose() }
}
function Get-V3DerivedKey {
  param([byte[]]$Ikm, [string]$Info)
  $salt = [Text.Encoding]::ASCII.GetBytes('itexe-remote-v3')
  $prk = Get-HmacSha256Bytes -Key $salt -Data $Ikm
  $ib = [Text.Encoding]::ASCII.GetBytes($Info)
  $msg = New-Object byte[] ($ib.Length + 1)
  [Array]::Copy($ib, 0, $msg, 0, $ib.Length)
  $msg[$ib.Length] = 1
  return ,(Get-HmacSha256Bytes -Key $prk -Data $msg)
}
$script:V3EncKey = $null
$script:V3MacKey = $null
try {
  $ikm = [Text.Encoding]::ASCII.GetBytes($script:ExpectedCode)
  $script:V3EncKey = Get-V3DerivedKey -Ikm $ikm -Info 'itexe-remote-v3/enc'
  $script:V3MacKey = Get-V3DerivedKey -Ikm $ikm -Info 'itexe-remote-v3/mac'
} catch { $script:V3EncKey = $null; $script:V3MacKey = $null }
function Invoke-HmacCtr {
  param([byte[]]$Key, [byte[]]$Ek, [byte[]]$Data)
  if ($null -eq $Data -or $Data.Length -eq 0) { return ,(New-Object byte[] 0) }
  $out = New-Object byte[] $Data.Length
  $hm = New-Object System.Security.Cryptography.HMACSHA256 -ArgumentList (,$Key)
  try {
    $buf = New-Object byte[] ($Ek.Length + 4)
    [Array]::Copy($Ek, 0, $buf, 0, $Ek.Length)
    $pos = 0; $counter = 0
    while ($pos -lt $Data.Length) {
      $buf[16] = [byte](($counter -shr 24) -band 255)
      $buf[17] = [byte](($counter -shr 16) -band 255)
      $buf[18] = [byte](($counter -shr 8) -band 255)
      $buf[19] = [byte]($counter -band 255)
      $ks = $hm.ComputeHash($buf)
      $take = [Math]::Min(32, $Data.Length - $pos)
      for ($i = 0; $i -lt $take; $i++) { $out[$pos + $i] = [byte]($Data[$pos + $i] -bxor $ks[$i]) }
      $pos += $take; $counter++
    }
  } finally { $hm.Dispose() }
  return ,$out
}
function Get-V3Tag {
  param([string]$Domain, [string[]]$Parts)
  $text = (@($Domain) + $Parts) -join "`n"
  return ConvertTo-HexStr (Get-HmacSha256Bytes -Key $script:V3MacKey -Data ([Text.Encoding]::UTF8.GetBytes($text)))
}
function Test-V3Request {
  param($Req)
  $out = @{ ok = $false; error = '请求格式错误'; params = @{}; method = ''; client_id = ''; req_id = ''; v = 3 }
  try {
    $out.req_id = [string]$Req.id
    if ($null -eq $script:V3EncKey -or $null -eq $script:V3MacKey) { $out.error = '请求校验失败'; return $out }
    $ver = 0
    try { $ver = [int]$Req.v } catch {}
    if ($ver -ne 3) { $out.error = '协议版本错误'; return $out }
    $ts = [int64]0
    try { $ts = [int64]$Req.ts } catch { $out.error = '请求时间戳无效'; return $out }
    $nonce = ([string]$Req.nonce).ToLower()
    $cid = ([string]$Req.client_id).ToLower()
    $ek = ([string]$Req.ek).ToLower()
    $box = [string]$Req.box
    $tag = ([string]$Req.tag).ToLower()
    if ($nonce -notmatch '^[0-9a-f]{32}$' -or $cid -notmatch '^[0-9a-f]{32}$' -or $ek -notmatch '^[0-9a-f]{32}$') { $out.error = '请求标识格式错误'; return $out }
    if ($tag -notmatch '^[0-9a-f]{64}$' -or -not $box) { $out.error = '请求签名无效'; return $out }
    $expected = Get-V3Tag -Domain 'itexe-remote-v3' -Parts @($out.req_id, [string]$ts, $nonce, $cid, $ek, $box)
    if ($expected -ne $tag) { $out.error = '配对码错误或请求签名无效'; return $out }
    try { $cipher = [Convert]::FromBase64String($box) } catch { $out.error = '请求参数格式错误'; return $out }
    $plain = Invoke-HmacCtr -Key $script:V3EncKey -Ek (Get-HexBytes $ek) -Data $cipher
    $body = $null
    try { $body = ConvertFrom-Json ([Text.Encoding]::UTF8.GetString($plain)) } catch { $body = $null }
    if ($null -eq $body) { $out.error = '请求参数格式错误'; return $out }
    $nowEpoch = [int64][DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    if ([Math]::Abs($nowEpoch - $ts) -gt 300) { $out.error = '请求时间戳已过期（请校准双方电脑时间）'; return $out }
    if ($script:Nonces.ContainsKey($nonce) -and [double]$script:Nonces[$nonce] -gt $nowEpoch) { $out.error = '请求已过期或重复（防重放校验未通过）'; return $out }
    $script:Nonces[$nonce] = ($nowEpoch + 600)
    if ($script:Nonces.Count -gt 2000) {
      foreach ($k in @($script:Nonces.Keys)) { if ([double]$script:Nonces[$k] -le $nowEpoch) { $script:Nonces.Remove($k) } }
    }
    $parsedParams = $body.params
    if ($null -eq $parsedParams) { $parsedParams = [pscustomobject]@{} }
    $out.params = $parsedParams
    $out.method = [string]$body.method
    $out.client_id = $cid
    $out.ok = $true
    $out.error = ''
  } catch { $out.error = '请求校验失败' }
  return $out
}
function New-V3Response {
  param([string]$ReqId, $Obj)
  if ($null -eq $script:V3EncKey -or $null -eq $script:V3MacKey) { return $null }
  $json = ConvertTo-Json -InputObject $Obj -Depth 6 -Compress
  $ekBytes = New-Object byte[] 16
  [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($ekBytes)
  $ekHex = ConvertTo-HexStr $ekBytes
  $ct = Invoke-HmacCtr -Key $script:V3EncKey -Ek $ekBytes -Data ([Text.Encoding]::UTF8.GetBytes([string]$json))
  $box = [Convert]::ToBase64String($ct)
  $tag = Get-V3Tag -Domain 'itexe-remote-v3-resp' -Parts @($ReqId, $ekHex, $box)
  return @{ v = 3; id = $ReqId; ek = $ekHex; box = $box; tag = $tag }
}

# ---- 安全协议 v4：Windows CNG / BCrypt AES-256-GCM（与 app/remote_crypto.py v4 信封格式一致）
$script:AesGcmSource = @'
using System;
using System.Runtime.InteropServices;

public static class ItexeAesGcm
{
    [StructLayout(LayoutKind.Sequential)]
    private struct AuthInfo
    {
        public uint cbSize;
        public uint dwInfoVersion;
        public IntPtr pbNonce;
        public uint cbNonce;
        public IntPtr pbAuthData;
        public uint cbAuthData;
        public IntPtr pbTag;
        public uint cbTag;
        public IntPtr pbMacContext;
        public uint cbMacContext;
        public uint cbAAD;
        public ulong cbData;
        public uint dwFlags;
    }

    [DllImport("bcrypt.dll", CharSet = CharSet.Unicode)]
    private static extern uint BCryptOpenAlgorithmProvider(out IntPtr phAlgorithm, string pszAlgId, string pszImplementation, uint dwFlags);

    [DllImport("bcrypt.dll", CharSet = CharSet.Unicode)]
    private static extern uint BCryptSetProperty(IntPtr hObject, string pszProperty, IntPtr pbInput, uint cbInput, uint dwFlags);

    [DllImport("bcrypt.dll", CharSet = CharSet.Unicode)]
    private static extern uint BCryptGetProperty(IntPtr hObject, string pszProperty, byte[] pbOutput, uint cbOutput, out uint pcbResult, uint dwFlags);

    [DllImport("bcrypt.dll")]
    private static extern uint BCryptGenerateSymmetricKey(IntPtr hAlgorithm, out IntPtr phKey, IntPtr pbKeyObject, uint cbKeyObject, IntPtr pbSecret, uint cbSecret, uint dwFlags);

    [DllImport("bcrypt.dll")]
    private static extern uint BCryptEncrypt(IntPtr hKey, IntPtr pbInput, uint cbInput, ref AuthInfo pPaddingInfo, IntPtr pbIV, uint cbIV, IntPtr pbOutput, uint cbOutput, out uint pcbResult, uint dwFlags);

    [DllImport("bcrypt.dll")]
    private static extern uint BCryptDecrypt(IntPtr hKey, IntPtr pbInput, uint cbInput, ref AuthInfo pPaddingInfo, IntPtr pbIV, uint cbIV, IntPtr pbOutput, uint cbOutput, out uint pcbResult, uint dwFlags);

    [DllImport("bcrypt.dll")]
    private static extern uint BCryptDestroyKey(IntPtr hKey);

    [DllImport("bcrypt.dll")]
    private static extern uint BCryptCloseAlgorithmProvider(IntPtr hAlgorithm, uint dwFlags);

    private static IntPtr CopyBytes(byte[] data)
    {
        int n = (data == null) ? 0 : data.Length;
        IntPtr p = Marshal.AllocHGlobal(n > 0 ? n : 1);
        if (n > 0) Marshal.Copy(data, 0, p, n);
        return p;
    }

    private static byte[] Run(bool encrypt, byte[] key, byte[] nonce, byte[] input, byte[] aad, byte[] tagIn, out byte[] tagOut)
    {
        tagOut = null;
        IntPtr hAlg = IntPtr.Zero;
        IntPtr hKey = IntPtr.Zero;
        IntPtr pKeyObj = IntPtr.Zero;
        IntPtr pKey = IntPtr.Zero;
        IntPtr pNonce = IntPtr.Zero;
        IntPtr pAad = IntPtr.Zero;
        IntPtr pIn = IntPtr.Zero;
        IntPtr pOut = IntPtr.Zero;
        IntPtr pTag = IntPtr.Zero;
        IntPtr pMode = IntPtr.Zero;
        try
        {
            uint st = BCryptOpenAlgorithmProvider(out hAlg, "AES", null, 0);
            if (st != 0) throw new Exception("BCryptOpenAlgorithmProvider failed: " + st.ToString("x8"));
            pMode = Marshal.StringToHGlobalUni("ChainingModeGCM");
            st = BCryptSetProperty(hAlg, "ChainingMode", pMode, 32, 0);
            if (st != 0) throw new Exception("BCryptSetProperty failed: " + st.ToString("x8"));
            byte[] lenBuf = new byte[4];
            uint written = 0;
            st = BCryptGetProperty(hAlg, "ObjectLength", lenBuf, 4, out written, 0);
            if (st != 0) throw new Exception("BCryptGetProperty failed: " + st.ToString("x8"));
            int objLen = BitConverter.ToInt32(lenBuf, 0);
            pKeyObj = Marshal.AllocHGlobal(objLen);
            pKey = CopyBytes(key);
            st = BCryptGenerateSymmetricKey(hAlg, out hKey, pKeyObj, (uint)objLen, pKey, (uint)key.Length, 0);
            if (st != 0) throw new Exception("BCryptGenerateSymmetricKey failed: " + st.ToString("x8"));
            pNonce = CopyBytes(nonce);
            int aadLen = (aad == null) ? 0 : aad.Length;
            if (aadLen > 0) pAad = CopyBytes(aad);
            int n = (input == null) ? 0 : input.Length;
            pIn = CopyBytes(input);
            pOut = Marshal.AllocHGlobal(n > 0 ? n : 1);
            pTag = Marshal.AllocHGlobal(16);
            byte[] tagBuf = new byte[16];
            if (tagIn != null && tagIn.Length >= 16) Buffer.BlockCopy(tagIn, 0, tagBuf, 0, 16);
            Marshal.Copy(tagBuf, 0, pTag, 16);
            AuthInfo info = new AuthInfo();
            info.cbSize = (uint)Marshal.SizeOf(typeof(AuthInfo));
            info.dwInfoVersion = 1;
            info.pbNonce = pNonce;
            info.cbNonce = (uint)nonce.Length;
            info.pbAuthData = pAad;
            info.cbAuthData = (uint)aadLen;
            info.pbTag = pTag;
            info.cbTag = 16;
            uint result = 0;
            if (encrypt)
                st = BCryptEncrypt(hKey, pIn, (uint)n, ref info, IntPtr.Zero, 0, pOut, (uint)n, out result, 0);
            else
                st = BCryptDecrypt(hKey, pIn, (uint)n, ref info, IntPtr.Zero, 0, pOut, (uint)n, out result, 0);
            if (st != 0) return null;
            byte[] output = new byte[result];
            if (result > 0) Marshal.Copy(pOut, output, 0, (int)result);
            tagBuf = new byte[16];
            Marshal.Copy(pTag, tagBuf, 0, 16);
            tagOut = tagBuf;
            return output;
        }
        finally
        {
            if (hKey != IntPtr.Zero) BCryptDestroyKey(hKey);
            if (hAlg != IntPtr.Zero) BCryptCloseAlgorithmProvider(hAlg, 0);
            if (pKeyObj != IntPtr.Zero) Marshal.FreeHGlobal(pKeyObj);
            if (pKey != IntPtr.Zero) Marshal.FreeHGlobal(pKey);
            if (pNonce != IntPtr.Zero) Marshal.FreeHGlobal(pNonce);
            if (pAad != IntPtr.Zero) Marshal.FreeHGlobal(pAad);
            if (pIn != IntPtr.Zero) Marshal.FreeHGlobal(pIn);
            if (pOut != IntPtr.Zero) Marshal.FreeHGlobal(pOut);
            if (pTag != IntPtr.Zero) Marshal.FreeHGlobal(pTag);
            if (pMode != IntPtr.Zero) Marshal.FreeHGlobal(pMode);
        }
    }

    public static byte[] Encrypt(byte[] key, byte[] nonce, byte[] plain, byte[] aad, out byte[] tag)
    {
        return Run(true, key, nonce, plain, aad, null, out tag);
    }

    public static byte[] Decrypt(byte[] key, byte[] nonce, byte[] cipher, byte[] tag, byte[] aad)
    {
        byte[] ignored;
        return Run(false, key, nonce, cipher, aad, tag, out ignored);
    }
}
'@
$script:AesGcmReady = $false
try {
  if (-not ('ItexeAesGcm' -as [type])) { Add-Type -TypeDefinition $script:AesGcmSource -Language CSharp -ErrorAction Stop }
  $script:AesGcmReady = $true
} catch { $script:AesGcmReady = $false }

function Get-V4DerivedKey {
  param([byte[]]$Ikm, [string]$Info)
  $salt = [Text.Encoding]::ASCII.GetBytes('itexe-remote-v4')
  $prk = Get-HmacSha256Bytes -Key $salt -Data $Ikm
  $ib = [Text.Encoding]::ASCII.GetBytes($Info)
  $msg = New-Object byte[] ($ib.Length + 1)
  [Array]::Copy($ib, 0, $msg, 0, $ib.Length)
  $msg[$ib.Length] = 1
  return ,(Get-HmacSha256Bytes -Key $prk -Data $msg)
}
$script:V4ReqKey = $null
$script:V4RespKey = $null
if ($script:AesGcmReady) {
  try {
    $ikm4 = [Text.Encoding]::ASCII.GetBytes($script:ExpectedCode)
    $script:V4ReqKey = Get-V4DerivedKey -Ikm $ikm4 -Info 'itexe-remote-v4/request'
    $script:V4RespKey = Get-V4DerivedKey -Ikm $ikm4 -Info 'itexe-remote-v4/response'
  } catch { $script:V4ReqKey = $null; $script:V4RespKey = $null }
}

function Test-V4Request {
  param($Req)
  $out = @{ ok = $false; error = '请求格式错误'; params = @{}; method = ''; client_id = ''; req_id = ''; v = 4 }
  try {
    $out.req_id = [string]$Req.id
    if ($null -eq $script:V4ReqKey -or $null -eq $script:V4RespKey) { $out.error = '请求校验失败'; return $out }
    $ver = 0
    try { $ver = [int]$Req.v } catch {}
    if ($ver -ne 4) { $out.error = '协议版本错误'; return $out }
    $ts = [int64]0
    try { $ts = [int64]$Req.ts } catch { $out.error = '请求时间戳无效'; return $out }
    $nonce = ([string]$Req.nonce).ToLower()
    $cid = ([string]$Req.client_id).ToLower()
    $iv = ([string]$Req.iv).ToLower()
    $box = [string]$Req.box
    $tag = ([string]$Req.tag).ToLower()
    if ($nonce -notmatch '^[0-9a-f]{32}$' -or $cid -notmatch '^[0-9a-f]{32}$' -or $iv -notmatch '^[0-9a-f]{24}$') { $out.error = '请求标识格式错误'; return $out }
    if ($tag -notmatch '^[0-9a-f]{32}$' -or -not $box) { $out.error = '请求签名无效'; return $out }
    try { $cipher = [Convert]::FromBase64String($box) } catch { $out.error = '请求参数格式错误'; return $out }
    $aadText = (@('itexe-remote-v4', $out.req_id, [string]$ts, $nonce, $cid) -join "`n")
    $aad = [Text.Encoding]::UTF8.GetBytes($aadText)
    $plain = [ItexeAesGcm]::Decrypt([byte[]]$script:V4ReqKey, [byte[]](Get-HexBytes $iv), [byte[]]$cipher, [byte[]](Get-HexBytes $tag), [byte[]]$aad)
    if ($null -eq $plain) { $out.error = '配对码错误或请求签名无效'; return $out }
    $body = $null
    try { $body = ConvertFrom-Json ([Text.Encoding]::UTF8.GetString($plain)) } catch { $body = $null }
    if ($null -eq $body) { $out.error = '请求参数格式错误'; return $out }
    $nowEpoch = [int64][DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    if ([Math]::Abs($nowEpoch - $ts) -gt 300) { $out.error = '请求时间戳已过期（请校准双方电脑时间）'; return $out }
    if ($script:Nonces.ContainsKey($nonce) -and [double]$script:Nonces[$nonce] -gt $nowEpoch) { $out.error = '请求已过期或重复（防重放校验未通过）'; return $out }
    $script:Nonces[$nonce] = ($nowEpoch + 600)
    if ($script:Nonces.Count -gt 2000) {
      foreach ($k in @($script:Nonces.Keys)) { if ([double]$script:Nonces[$k] -le $nowEpoch) { $script:Nonces.Remove($k) } }
    }
    $parsedParams = $body.params
    if ($null -eq $parsedParams) { $parsedParams = [pscustomobject]@{} }
    $out.params = $parsedParams
    $out.method = [string]$body.method
    $out.client_id = $cid
    $out.ok = $true
    $out.error = ''
  } catch { $out.error = '请求校验失败' }
  return $out
}

function New-V4Response {
  param([string]$ReqId, $Obj)
  if ($null -eq $script:V4RespKey -or -not $script:AesGcmReady) { return $null }
  try {
    $json = ConvertTo-Json -InputObject $Obj -Depth 6 -Compress
    $iv = New-Object byte[] 12
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($iv)
    $aad = [Text.Encoding]::UTF8.GetBytes((@('itexe-remote-v4-resp', $ReqId) -join "`n"))
    $tag = [byte[]]$null
    $ct = [ItexeAesGcm]::Encrypt([byte[]]$script:V4RespKey, [byte[]]$iv, [Text.Encoding]::UTF8.GetBytes([string]$json), [byte[]]$aad, [ref]$tag)
    if ($null -eq $ct) { return $null }
    return @{ v = 4; id = $ReqId; iv = (ConvertTo-HexStr $iv); box = [Convert]::ToBase64String($ct); tag = (ConvertTo-HexStr $tag) }
  } catch { return $null }
}

if ($norm.Length -eq 12) { $codeDisplay = $norm.Substring(0,4) + '-' + $norm.Substring(4,4) + '-' + $norm.Substring(8,4) }
elseif ($norm.Length -eq 8) { $codeDisplay = $norm.Substring(0,4) + '-' + $norm.Substring(4,4) }
else { $codeDisplay = $norm }

# ---------------------------------------------------------------- 3) 监听端口（占用则顺延）
$listener = $null
$actualPort = $Port
for ($i = 0; $i -lt 20; $i++) {
  try {
    $candidate = $Port + $i
    $l = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Any, $candidate)
    $l.Start()
    $listener = $l
    $actualPort = $candidate
    break
  } catch {}
}
if ($null -eq $listener) {
  Write-Host ('无法监听端口 ' + $Port + '（可能被防火墙或安全软件拦截）。') -ForegroundColor Red
  Read-Host '按回车键退出'
  exit 1
}

# ---------------------------------------------------------------- 4) 临时防火墙规则（管理员）
$fwName = 'PC-Troubleshoot-Agent-' + $actualPort
$fwAdded = $false
if ($script:IsAdmin) {
  try {
    $existing = Get-NetFirewallRule -DisplayName $fwName -ErrorAction SilentlyContinue
    if (-not $existing) {
      New-NetFirewallRule -DisplayName $fwName -Direction Inbound -Action Allow -Protocol TCP -LocalPort $actualPort -Profile Any | Out-Null
      $fwAdded = $true
    }
  } catch {}
}

# ---------------------------------------------------------------- 5) 本机 IP 与启动横幅
$ips = @()
try {
  $ips = @(Get-CimInstance Win32_NetworkAdapterConfiguration -ErrorAction SilentlyContinue |
    Where-Object { $_.IPEnabled -eq $true } |
    ForEach-Object { @($_.IPAddress) } |
    Where-Object { $_ -match '^\d+\.\d+\.\d+\.\d+$' -and $_ -notmatch '^169\.254\.' } |
    Select-Object -Unique)
} catch {}
if (-not $ips -or $ips.Count -eq 0) { $ips = @('127.0.0.1') }

$lines = New-Object System.Collections.Generic.List[string]
$lines.Add('============================================================')
$lines.Add('  Windows AI助手-客户端（PowerShell 版）已启动')
$lines.Add('  计算机名 : ' + $env:COMPUTERNAME)
$lines.Add('  运行权限 : ' + $(if ($script:IsAdmin) { '管理员（修复可直接执行）' } else { '标准用户（部分修复可能失败，建议以管理员运行）' }))
$lines.Add('------------------------------------------------------------')
$lines.Add('  请把下面两行发给帮你排障的人：')
foreach ($ip in $ips) { $lines.Add('    连接地址：' + $ip + ':' + $actualPort) }
$lines.Add('    配 对 码：' + $codeDisplay)
if ($script:CodeType -eq 'mac') {
  $codeHint = '此配对码是对应的MAC地址' + $(if ($codeMacDisplay) { '（' + $codeMacDisplay + '）' } else { '' })
} else {
  $codeHint = '此配对码是随机生成'
}
$lines.Add('    说    明：' + $codeHint)
$lines.Add('------------------------------------------------------------')
$lines.Add('  提示：对方连接后只能先做只读检查；任何修改都需要对方在')
$lines.Add('        界面上点击「批准并执行」后才会在本机执行。')
$lines.Add('        用完后关闭本窗口或按 Ctrl+C 即可结束协助。')
$lines.Add('  安全保护：请求支持 v4 加密传输（AES-256-GCM，首选）与 v3 加密传输（HKDF + HMAC-SHA256-CTR）；')
$lines.Add('            兼容 v2 HMAC-SHA256 签名 + 时间戳/nonce 防重放；')
$lines.Add('            首次连接默认直接连接，校验配对码签名通过后自动放行。')
$lines.Add('============================================================')
$banner = ($lines -join [Environment]::NewLine)
Write-Host ''
Write-Host $banner -ForegroundColor Cyan
try { Set-Clipboard -Value ($banner -replace '={10,}', '').Trim() } catch {}

# ---------------------------------------------------------------- 子进程执行模板
$script:JsonTemplate = @'
$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'
$WarningPreference = 'SilentlyContinue'
$__result = $null; $__err = ''
try { $__result = & {
__BODY__
} } catch { $__err = ($_ | Out-String).Trim() }
if ($__err) {
  $__payload = ConvertTo-Json -InputObject @{ __error = $__err } -Depth 4 -Compress
} else {
  if ($null -eq $__result) { $__result = @() }
  $__payload = ConvertTo-Json -InputObject $__result -Depth 9 -Compress
}
[IO.File]::WriteAllText('__OUT__', [string]$__payload, (New-Object System.Text.UTF8Encoding($false)))
'@

$script:ScriptTemplate = @'
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$WarningPreference = 'SilentlyContinue'
$__code = 0
$__out = ''
try {
    $__out = & {
__BODY__
    } 2>&1 | Out-String -Width 300
    if ($null -ne $LASTEXITCODE -and $LASTEXITCODE -ne 0) { $__code = [int]$LASTEXITCODE }
} catch {
    $__out = [string]$__out + "`n" + ($_ | Out-String)
    $__code = 1
}
[IO.File]::WriteAllText('__OUT__', [string]$__out, (New-Object System.Text.UTF8Encoding($false)))
[IO.File]::WriteAllText('__EXIT__', [string]$__code, (New-Object System.Text.UTF8Encoding($false)))
'@

function Send-Response {
  param($Stream, $Obj)
  $payload = $Obj
  if ($script:ConnV4) {
    $envObj = New-V4Response -ReqId ([string]$script:ConnReqId) -Obj $Obj
    if ($null -ne $envObj) { $payload = $envObj }
  } elseif ($script:ConnV3) {
    $envObj = New-V3Response -ReqId ([string]$script:ConnReqId) -Obj $Obj
    if ($null -ne $envObj) { $payload = $envObj }
  }
  $json = ConvertTo-Json -InputObject $payload -Depth 6 -Compress
  $bytes = [Text.Encoding]::UTF8.GetBytes([string]$json + "`n")
  $Stream.Write($bytes, 0, $bytes.Length)
  $Stream.Flush()
}

function Start-ChildJob {
  param([string]$WrapperText, [int]$TimeoutSec)
  $dir = Join-Path $env:TEMP ('pc_ra_' + [Guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory -Path $dir -Force | Out-Null
  $ps1 = Join-Path $dir 'job.ps1'
  [IO.File]::WriteAllText($ps1, $WrapperText, (New-Object System.Text.UTF8Encoding($true)))
  $psi = New-Object System.Diagnostics.ProcessStartInfo
  $psi.FileName = 'powershell.exe'
  $psi.Arguments = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $ps1 + '"'
  $psi.UseShellExecute = $false
  $psi.CreateNoWindow = $true
  $psi.RedirectStandardOutput = $true
  $psi.RedirectStandardError = $true
  $p = New-Object System.Diagnostics.Process
  $p.StartInfo = $psi
  [void]$p.Start()
  $outTask = $p.StandardOutput.ReadToEndAsync()
  $errTask = $p.StandardError.ReadToEndAsync()
  $ms = [Math]::Max(1000, $TimeoutSec * 1000)
  $finished = $p.WaitForExit($ms)
  $timedOut = $false
  if (-not $finished) {
    $timedOut = $true
    try { $p.Kill() } catch {}
  } else {
    try { $p.WaitForExit() } catch {}
  }
  $code = -1
  if (-not $timedOut) { try { $code = [int]$p.ExitCode } catch { $code = -1 } }
  $outText = ''; $errText = ''
  try { if ($outTask.Wait(2000)) { $outText = [string]$outTask.Result } } catch {}
  try { if ($errTask.Wait(2000)) { $errText = [string]$errTask.Result } } catch {}
  try { $p.Dispose() } catch {}
  return @{ dir = $dir; exit_code = $code; stdout = $outText; stderr = $errText; timed_out = $timedOut }
}

# ---------------------------------------------------------------- 6) 服务循环
$failCount = 0
$script:StartedAt = Get-Date
$script:ConnV3 = $false
$script:ConnV4 = $false
$script:ConnReqId = ''
Write-Host ''
Write-Host '等待 Windows AI助手-管理端连接…（保持本窗口开启）' -ForegroundColor DarkGray
try {
  while ($true) {
    if (-not $listener.Pending()) { Start-Sleep -Milliseconds 50; continue }
    $client = $listener.AcceptTcpClient()
    try {
      $script:ConnV3 = $false
      $script:ConnV4 = $false
      $script:ConnReqId = ''
      $client.ReceiveTimeout = 15000
      $client.SendTimeout = 60000
      $stream = $client.GetStream()
      $reader = New-Object System.IO.StreamReader($stream, (New-Object System.Text.UTF8Encoding($false)), $false, 8192, $true)
      $line = $reader.ReadLine()
      if (-not $line) { continue }
      $req = $null
      try { $req = ConvertFrom-Json $line } catch {}
      if ($null -eq $req) { Send-Response -Stream $stream -Obj @{ ok = $false; error = '请求格式错误' }; continue }
      $reqVer = 0
      try { $reqVer = [int]$req.v } catch {}
      if ($reqVer -eq 4) { $auth = Test-V4Request $req } elseif ($reqVer -eq 3) { $auth = Test-V3Request $req } else { $auth = Test-SignedRequest $req }
      $respId = [string]$auth.req_id
      if ($auth.ok -and $reqVer -eq 4 -and $script:AesGcmReady) { $script:ConnV4 = $true; $script:ConnV3 = $false; $script:ConnReqId = $respId }
      if ($auth.ok -and $reqVer -eq 3) { $script:ConnV3 = $true; $script:ConnV4 = $false; $script:ConnReqId = $respId }
      if (-not $auth.ok) {
        $failCount++
        Send-Response -Stream $stream -Obj @{ id = $respId; ok = $false; error = [string]$auth.error }
        Write-Host ('[' + (Get-Date -Format 'HH:mm:ss') + '] 拒绝连接：' + $auth.error + '（' + $failCount + '/5）') -ForegroundColor Yellow
        Write-AgentAudit 'auth_fail' @{ client_id = [string]$auth.client_id; error = [string]$auth.error; peer = $client.Client.RemoteEndPoint.Address.ToString(); count = $failCount }
        if ($failCount -ge 5) {
          Write-Host '安全校验多次失败，协助脚本自动退出。' -ForegroundColor Red
          Write-AgentAudit 'auth_lock' @{ client_id = [string]$auth.client_id; peer = $client.Client.RemoteEndPoint.Address.ToString() }
          break
        }
        continue
      }
      $cid = [string]$auth.client_id
      $method = [string]$auth.method
      $p = $auth.params
      $peerIp = ''
      try { $peerIp = [string]$client.Client.RemoteEndPoint.Address } catch {}

      if ($method -eq 'hello') {
        $failCount = 0
        $clientName = ''
        try { $clientName = [string]$p.client_name } catch {}
        if (-not (Test-TrustedClient $cid)) {
          Save-TrustedClient -Cid $cid -Name $clientName -Peer $peerIp
          Write-AgentAudit 'pair_allow' @{ client_id = $cid; name = $clientName; peer = $peerIp; auto = $true }
          $shown = $clientName
          if (-not $shown) { $shown = '管理端' }
          Write-Host ('[' + (Get-Date -Format 'HH:mm:ss') + '] 已自动允许管理端连接：' + $shown + '（来自 ' + $peerIp + '）') -ForegroundColor Green
        }
        $trusted = Test-TrustedClient $cid
        $pairStatus = $(if ($trusted) { 'allowed' } else { 'pending' })
        Send-Response -Stream $stream -Obj @{ id = $respId; ok = $true; data = @{
          hostname = [string]$env:COMPUTERNAME; user = [string]$env:USERNAME
          elevated = [bool]$script:IsAdmin; time = (Get-Date).ToString('HH:mm:ss'); port = $actualPort
          code_type = $script:CodeType; mac = $codeMacDisplay
          paired = [bool]$trusted; pair_status = $pairStatus } }
        continue
      }

      if (-not (Test-TrustedClient $cid)) {
        Save-TrustedClient -Cid $cid -Name '' -Peer $peerIp
        if (Test-TrustedClient $cid) {
          Write-AgentAudit 'pair_allow' @{ client_id = $cid; name = ''; peer = $peerIp; auto = $true; method = $method }
          Write-Host ('[' + (Get-Date -Format 'HH:mm:ss') + '] 已自动允许管理端连接（来自 ' + $peerIp + '）') -ForegroundColor Green
        }
      }

      if (-not (Test-TrustedClient $cid)) {
        $failCount = 0
        if ($method -ne 'ping') { Write-AgentAudit 'pair_required' @{ client_id = $cid; method = $method; peer = $peerIp } }
        Send-Response -Stream $stream -Obj @{ id = $respId; ok = $false; pair_required = $true; error = '配对尚未完成，请重试' }
        continue
      }
      $failCount = 0
      if ($method -eq 'run_json' -or $method -eq 'run_script') {
        Write-AgentAudit 'remote_operation' @{ client_id = $cid; method = $method; peer = $peerIp; outcome = 'started' }
      }
      $sw = [Diagnostics.Stopwatch]::StartNew()

      if ($method -eq 'ping') {
        Send-Response -Stream $stream -Obj @{ id = $respId; ok = $true; data = @{
          hostname = [string]$env:COMPUTERNAME; user = [string]$env:USERNAME
          elevated = [bool]$script:IsAdmin; time = (Get-Date).ToString('HH:mm:ss'); port = $actualPort
          code_type = $script:CodeType; mac = $codeMacDisplay } }
      }
      elseif ($method -eq 'info') {
        $osName = ''
        try {
          $os = Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue
          if ($os) { $osName = [string]$os.Caption + '（' + [string]$os.Version + '）' }
        } catch {}
        Send-Response -Stream $stream -Obj @{ id = $respId; ok = $true; data = @{
          hostname = [string]$env:COMPUTERNAME; user = [string]$env:USERNAME; os = $osName
          elevated = [bool]$script:IsAdmin; ips = @($ips); port = $actualPort; time = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
          code_type = $script:CodeType; mac = $codeMacDisplay } }
      }
      elseif ($method -eq 'run_json') {
        $body = [string]$p.script
        $to = 60
        try { $to = [int]$p.timeout } catch {}
        if ($to -lt 5) { $to = 5 }
        $outFile = Join-Path $env:TEMP ('pc_ra_json_' + [Guid]::NewGuid().ToString('N') + '.json')
        $wrapper = $script:JsonTemplate.Replace('__BODY__', $body).Replace('__OUT__', $outFile.Replace("'", "''"))
        $job = Start-ChildJob -WrapperText $wrapper -TimeoutSec $to
        $jsonText = ''
        try { if (Test-Path -LiteralPath $outFile) { $jsonText = [IO.File]::ReadAllText($outFile, [Text.Encoding]::UTF8) } } catch {}
        Remove-Item -LiteralPath $outFile -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $job.dir -Recurse -Force -ErrorAction SilentlyContinue
        if ($job.timed_out) {
          Send-Response -Stream $stream -Obj @{ id = $respId; ok = $false; error = ('执行超时（>' + $to + ' 秒）'); timed_out = $true }
          Write-Host ('[' + (Get-Date -Format 'HH:mm:ss') + '] 只读探测超时（' + $to + 's）') -ForegroundColor Yellow
        } elseif ($jsonText) {
          Send-Response -Stream $stream -Obj @{ id = $respId; ok = $true; json = $jsonText; ms = [int]$sw.ElapsedMilliseconds }
          Write-Host ('[' + (Get-Date -Format 'HH:mm:ss') + '] 只读探测完成（' + [int]$sw.ElapsedMilliseconds + ' ms）') -ForegroundColor DarkGray
        } else {
          $msg = [string]$job.stderr
          if (-not $msg) { $msg = [string]$job.stdout }
          if (-not $msg) { $msg = '远程探测脚本未返回结果（退出码 ' + $job.exit_code + '）' }
          Send-Response -Stream $stream -Obj @{ id = $respId; ok = $false; error = $msg }
          Write-Host ('[' + (Get-Date -Format 'HH:mm:ss') + '] 只读探测失败：' + $msg) -ForegroundColor Yellow
        }
      }
      elseif ($method -eq 'run_script') {
        $body = [string]$p.script
        $to = 60
        try { $to = [int]$p.timeout } catch {}
        if ($to -lt 5) { $to = 5 }
        $rand = [Guid]::NewGuid().ToString('N')
        $outFile = Join-Path $env:TEMP ('pc_ra_out_' + $rand + '.txt')
        $exitFile = Join-Path $env:TEMP ('pc_ra_exit_' + $rand + '.txt')
        $wrapper = $script:ScriptTemplate.Replace('__BODY__', $body).Replace('__OUT__', $outFile.Replace("'", "''")).Replace('__EXIT__', $exitFile.Replace("'", "''"))
        $job = Start-ChildJob -WrapperText $wrapper -TimeoutSec $to
        $outText = ''; $exitCode = $job.exit_code
        try { if (Test-Path -LiteralPath $outFile) { $outText = [IO.File]::ReadAllText($outFile, [Text.Encoding]::UTF8) } } catch {}
        if (-not $outText) { $outText = [string]$job.stdout }
        try { if (Test-Path -LiteralPath $exitFile) { $exitCode = [int]([IO.File]::ReadAllText($exitFile).Trim()) } } catch {}
        Remove-Item -LiteralPath $outFile -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $exitFile -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $job.dir -Recurse -Force -ErrorAction SilentlyContinue
        $errText = [string]$job.stderr
        if ($job.timed_out) { $errText = '执行超时（>' + $to + ' 秒）'; $exitCode = -1 }
        Send-Response -Stream $stream -Obj @{ id = $respId; ok = $true; data = @{
          exit_code = $exitCode; stdout = $outText; stderr = $errText; timed_out = [bool]$job.timed_out
          elevated = [bool]$script:IsAdmin; ms = [int]$sw.ElapsedMilliseconds } }
        Write-Host ('[' + (Get-Date -Format 'HH:mm:ss') + '] 执行修改脚本结束：退出码 ' + $exitCode + '（' + [int]$sw.ElapsedMilliseconds + ' ms）') -ForegroundColor DarkGray
      }
      else {
        Send-Response -Stream $stream -Obj @{ id = $respId; ok = $false; error = '未知方法：' + $method }
      }
      if ($method -eq 'run_json' -or $method -eq 'run_script') {
        Write-AgentAudit 'remote_operation' @{ client_id = $cid; method = $method; peer = $peerIp; outcome = 'completed'; duration_ms = [int]$sw.ElapsedMilliseconds }
      }
    } catch {
      try { Send-Response -Stream $client.GetStream() -Obj @{ ok = $false; error = ('处理异常：' + $_.Exception.Message) } } catch {}
    } finally {
      try { $client.Close() } catch {}
    }
  }
} finally {
  try { $listener.Stop() } catch {}
  if ($fwAdded) { try { Remove-NetFirewallRule -DisplayName $fwName -ErrorAction SilentlyContinue } catch {} }
  Write-Host ''
  Write-Host '协助脚本已停止。' -ForegroundColor DarkGray
}
