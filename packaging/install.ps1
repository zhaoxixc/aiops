param(
  [string]$TargetDir = "",
  [switch]$Silent,
  [switch]$NoShortcuts,
  [switch]$NoRegistry
)
$ErrorActionPreference = 'Stop'
$AppName = 'Windows AI助手'
$AppExe = 'Windows AI助手-管理端'
$AgentExe = 'Windows AI助手-客户端'
$LegacyAppExe = 'Windows AI助手'
$LegacyAgentExe = 'Windows AI助手-协助端'
$SourceDir = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $TargetDir) {
  $TargetDir = Join-Path $env:LOCALAPPDATA ('Programs\' + $AppName)
}
$TargetDir = $TargetDir.TrimEnd('\')
$exeSrc = Join-Path $SourceDir ($AppExe + '.exe')
$agentSrc = Join-Path $SourceDir ($AgentExe + '.exe')
foreach ($f in @($exeSrc, $agentSrc)) {
  if (-not (Test-Path -LiteralPath $f -PathType Leaf)) {
    Write-Host ('找不到安装源文件：' + $f)
    Write-Host '请先把压缩包完整解压到文件夹，再在解压后的文件夹里运行 安装.cmd。'
    exit 1
  }
}
# 检查目标目录里是否有正在运行的程序（仅提示，不强行结束；同时检查旧文件名进程；其他目录的便携版不受影响）
$procNames = @(($AppExe + '.exe'), ($AgentExe + '.exe'), ($LegacyAppExe + '.exe'), ($LegacyAgentExe + '.exe'))
$targetPrefix = $TargetDir.TrimEnd('\') + '\'
$running = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
  ($procNames -contains $_.Name) -and $_.ExecutablePath -and $_.ExecutablePath.StartsWith($targetPrefix, [System.StringComparison]::OrdinalIgnoreCase)
})
if ($running.Count -gt 0) {
  Write-Host '检测到目标目录中的 Windows AI助手 正在运行，请先关闭后重新运行安装。'
  exit 2
}
New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
# 复制程序文件（保留已有 data\config.json 与 data\ 下用户数据）
foreach ($name in @(($AppExe + '.exe'), ($AgentExe + '.exe'))) {
  Copy-Item -LiteralPath (Join-Path $SourceDir $name) -Destination (Join-Path $TargetDir $name) -Force
}
# 清理旧版本命名的 exe，避免升级后目录里残留两份程序
foreach ($oldName in @(($LegacyAppExe + '.exe'), ($LegacyAgentExe + '.exe'))) {
  $oldPath = Join-Path $TargetDir $oldName
  if (Test-Path -LiteralPath $oldPath -PathType Leaf) {
    Remove-Item -LiteralPath $oldPath -Force -ErrorAction SilentlyContinue
  }
}
foreach ($extra in @('使用说明.txt', '安装.cmd', '卸载.cmd', 'install.ps1', 'uninstall.ps1')) {
  $src = Join-Path $SourceDir $extra
  if (Test-Path -LiteralPath $src -PathType Leaf) {
    Copy-Item -LiteralPath $src -Destination (Join-Path $TargetDir $extra) -Force
  }
}
# 首次安装时放置默认模型配置模板；已有配置不覆盖
$dstData = Join-Path $TargetDir 'data'
New-Item -ItemType Directory -Path $dstData -Force | Out-Null
$srcCfg = Join-Path $SourceDir 'data\config.json'
$dstCfg = Join-Path $dstData 'config.json'
if ((Test-Path -LiteralPath $srcCfg -PathType Leaf) -and (-not (Test-Path -LiteralPath $dstCfg -PathType Leaf))) {
  Copy-Item -LiteralPath $srcCfg -Destination $dstCfg -Force
}
$version = ''
try { $version = [string](Get-Item -LiteralPath (Join-Path $TargetDir ($AppExe + '.exe'))).VersionInfo.FileVersion } catch {}
if (-not $version) { $version = '1.09' }
# 写入安装标记（卸载脚本据此确认目标目录确实是一次安装，避免误删解压目录）
Set-Content -LiteralPath (Join-Path $TargetDir '.windows-ai-assistant-installed') -Value $version -Encoding ASCII
# 桌面 / 开始菜单快捷方式
if (-not $NoShortcuts) {
  $ws = New-Object -ComObject WScript.Shell
  $startDir = Join-Path ([Environment]::GetFolderPath('Programs')) $AppName
  New-Item -ItemType Directory -Path $startDir -Force | Out-Null
  # 清理旧版快捷方式名
  foreach ($oldLnk in @(($LegacyAppExe + '.lnk'), ($LegacyAgentExe + '.lnk'))) {
    $p = Join-Path $startDir $oldLnk
    if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Force -ErrorAction SilentlyContinue }
  }
  $s1 = $ws.CreateShortcut((Join-Path $startDir ($AppExe + '.lnk')))
  $s1.TargetPath = Join-Path $TargetDir ($AppExe + '.exe')
  $s1.WorkingDirectory = $TargetDir
  $s1.IconLocation = (Join-Path $TargetDir ($AppExe + '.exe')) + ',0'
  $s1.Description = 'Windows AI助手-管理端（本机排障 / 连接其他电脑远程排障）'
  $s1.Save()
  $s2 = $ws.CreateShortcut((Join-Path $startDir ($AgentExe + '.lnk')))
  $s2.TargetPath = Join-Path $TargetDir ($AgentExe + '.exe')
  $s2.WorkingDirectory = $TargetDir
  $s2.IconLocation = (Join-Path $TargetDir ($AgentExe + '.exe')) + ',0'
  $s2.Description = 'Windows AI助手-客户端（让其他人远程协助这台电脑）'
  $s2.Save()
  $desktop = [Environment]::GetFolderPath('Desktop')
  if ($desktop) {
    $oldDesktop = Join-Path $desktop ($LegacyAppExe + '.lnk')
    if (Test-Path -LiteralPath $oldDesktop) { Remove-Item -LiteralPath $oldDesktop -Force -ErrorAction SilentlyContinue }
    $s3 = $ws.CreateShortcut((Join-Path $desktop ($AppExe + '.lnk')))
    $s3.TargetPath = Join-Path $TargetDir ($AppExe + '.exe')
    $s3.WorkingDirectory = $TargetDir
    $s3.IconLocation = (Join-Path $TargetDir ($AppExe + '.exe')) + ',0'
    $s3.Description = 'Windows AI助手-管理端（本机排障 / 连接其他电脑远程排障）'
    $s3.Save()
  }
}
# 写入 HKCU 卸载项（用户级安装，无需管理员；可在「设置 → 应用」中看到并卸载）
if (-not $NoRegistry) {
  $regPath = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\WindowsAIHelper'
  New-Item -Path $regPath -Force | Out-Null
  $sizeKB = 0
  foreach ($f in @(Get-ChildItem -LiteralPath $TargetDir -Recurse -File -ErrorAction SilentlyContinue)) { $sizeKB += [double]$f.Length }
  $uninstallCmd = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $TargetDir 'uninstall.ps1') + '"'
  Set-ItemProperty -Path $regPath -Name DisplayName -Value $AppName
  Set-ItemProperty -Path $regPath -Name DisplayVersion -Value $version
  Set-ItemProperty -Path $regPath -Name Publisher -Value $AppName
  Set-ItemProperty -Path $regPath -Name InstallLocation -Value $TargetDir
  Set-ItemProperty -Path $regPath -Name DisplayIcon -Value ((Join-Path $TargetDir ($AppExe + '.exe')) + ',0')
  Set-ItemProperty -Path $regPath -Name UninstallString -Value $uninstallCmd
  Set-ItemProperty -Path $regPath -Name QuietUninstallString -Value ($uninstallCmd + ' -Silent')
  Set-ItemProperty -Path $regPath -Name NoModify -Value 1 -Type DWord
  Set-ItemProperty -Path $regPath -Name NoRepair -Value 1 -Type DWord
  Set-ItemProperty -Path $regPath -Name EstimatedSize -Value ([int][math]::Round($sizeKB / 1KB))
}
Write-Host ''
Write-Host ('已安装到：' + $TargetDir)
Write-Host '可从桌面或开始菜单的「Windows AI助手-管理端」启动；可在「设置 → 应用」或安装目录的 卸载.cmd 卸载。'
if (-not $Silent) { Write-Host '正在运行的旧版助手需先关闭，安装不会覆盖已有的 data 配置和历史记录。' }
exit 0
