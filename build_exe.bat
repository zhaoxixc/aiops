@echo off
chcp 65001 >nul
title 构建 Windows AI助手 exe（管理端 + 客户端）
cd /d "%~dp0"
echo [1/5] 生成图标与版本资源（单一来源 version.json）…
python tools\make_icon.py || goto :err
python tools\version_sync.py --no-dist || goto :err
echo [2/5] 打包管理端 exe（Windows AI助手-管理端.exe）…
if exist "dist\Windows AI助手.exe" del /f /q "dist\Windows AI助手.exe" >nul 2>nul
if exist "dist\Windows AI助手-协助端.exe" del /f /q "dist\Windows AI助手-协助端.exe" >nul 2>nul
python -m PyInstaller --noconfirm --clean --onefile --windowed --name "Windows AI助手-管理端" --icon "build\app.ico" --version-file "build\version_controller.txt" --add-data "build/app.ico;build" --add-data "remote_agent;remote_agent" --add-data "app/resources;app/resources" --add-data "app/design_tokens.json;app" --add-data "version.json;." desktop_controller.py
if errorlevel 1 goto :err
echo [3/5] 打包客户端 exe（Windows AI助手-客户端.exe）…
python -m PyInstaller --noconfirm --clean --onefile --windowed --name "Windows AI助手-客户端" --icon "build\app.ico" --version-file "build\version_agent.txt" --add-data "build/app.ico;build" --add-data "app/design_tokens.json;app" --add-data "version.json;." desktop_agent.py
if errorlevel 1 goto :err
echo [4/5] 准备 dist\data 本机配置（已存在则保留用户配置，不覆盖）…
if not exist dist\data mkdir dist\data
if not exist dist\data\config.json if exist data\config.json copy /y data\config.json dist\data\config.json >nul
echo [5/5] 组装发布 zip（不含真实 api_key，附带安装/卸载脚本）…
python tools\pack_release.py || goto :err
if /I "%~1"=="--fast" (
  echo [6/6] 打包快速启动版（目录模式）…
  python tools\build_fast.py || goto :err
)
echo.
echo 构建完成：
echo   dist\Windows AI助手-管理端.exe     （管理端 / 主控端）
echo   dist\Windows AI助手-客户端.exe     （客户端 / 被控端）
echo   dist\Windows AI助手-v版本-免安装版.zip  （分发压缩包：两个 exe + 使用说明 + 干净配置模板 + 安装/卸载脚本，版本号来自 version.json）
echo 把 dist 目录里的两个 exe + data 文件夹 + 使用说明.txt 一起拷走即可免安装使用。
pause
exit /b 0
:err
echo 构建失败，请查看上面的错误信息。
pause
exit /b 1
