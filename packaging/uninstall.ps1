param(
  [switch]$Silent,
  [switch]$KeepUserData,
  [switch]$NoShortcuts,
  [switch]$NoRegistry
)
$ErrorActionPreference = 'SilentlyContinue'
$AppName = 'Windows AI助手'
$AppExe = 'Windows AI助手-管理端'
$LegacyAppExe = 'Windows AI助手'
$TargetDir = (Split-Path -Parent $MyInvocation.MyCommand.Path).TrimEnd('\')
$marker = Join-Path $TargetDir '.windows-ai-assistant-installed'
if (-not (Test-Path -LiteralPath $marker -PathType Leaf)) {
  Write-Host '当前目录不是已安装的 Windows AI助手（未找到安装标记），无需卸载。'
  Write-Host '若是免安装版，直接删除整个文件夹即可。'
  exit 0
}
# 结束该安装目录下正在运行的管理端 / 客户端进程
$running = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
  $_.ExecutablePath -and $_.ExecutablePath.ToLower().StartsWith($TargetDir.ToLower())
})
foreach ($p in $running) {
  try { Stop-Process -Id ([int]$p.ProcessId) -Force -ErrorAction SilentlyContinue } catch {}
}
if ($running.Count -gt 0) { Start-Sleep -Milliseconds 600 }
if (-not $Silent -and (-not $KeepUserData)) {
  $ans = Read-Host '是否保留配置与历史数据（data 目录）？输入 Y 保留，直接回车则一并删除'
  if ($ans -match '^(y|yes|是)$') { $KeepUserData = $true }
}
# 删除快捷方式（同时清理旧版名称的桌面快捷方式）
if (-not $NoShortcuts) {
  try {
    $startDir = Join-Path ([Environment]::GetFolderPath('Programs')) $AppName
    if (Test-Path -LiteralPath $startDir) { Remove-Item -LiteralPath $startDir -Recurse -Force }
    $desktop = [Environment]::GetFolderPath('Desktop')
    foreach ($name in @($AppExe, $LegacyAppExe)) {
      $lnk = Join-Path $desktop ($name + '.lnk')
      if (Test-Path -LiteralPath $lnk) { Remove-Item -LiteralPath $lnk -Force }
    }
  } catch {}
}
# 删除 HKCU 卸载项
if (-not $NoRegistry) {
  Remove-Item -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\WindowsAIHelper' -Recurse -Force -ErrorAction SilentlyContinue
  # 删除客户端开机自启项（若存在）
  try {
    $runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
    if (Test-Path -LiteralPath $runKey) {
      Remove-ItemProperty -LiteralPath $runKey -Name 'Windows AI助手-客户端' -ErrorAction SilentlyContinue
    }
  } catch {}
}
# 删除程序文件（KeepUserData 时保留 data 目录）
$dataDir = Join-Path $TargetDir 'data'
Get-ChildItem -LiteralPath $TargetDir -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne 'data' } | ForEach-Object {
  Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue
}
if (-not $KeepUserData) {
  if (Test-Path -LiteralPath $dataDir) { Remove-Item -LiteralPath $dataDir -Recurse -Force -ErrorAction SilentlyContinue }
}
if (-not $KeepUserData) {
  # 计划任务：本脚本退出后删除安装目录（避免正在运行的 PowerShell 锁住脚本文件）
  $cmd = 'ping -n 2 127.0.0.1 >nul & rmdir /s /q "' + $TargetDir + '"'
  try { Start-Process -FilePath 'cmd.exe' -ArgumentList @('/c', $cmd) -WindowStyle Hidden } catch {}
  Write-Host '已卸载 Windows AI助手。'
} else {
  Write-Host ('已卸载 Windows AI助手程序，配置与历史数据保留在：' + $dataDir)
}
if (-not $Silent) { Read-Host '按回车键关闭' | Out-Null }
exit 0
