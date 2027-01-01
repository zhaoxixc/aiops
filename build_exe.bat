@echo off
chcp 65001 >nul
title 构建 Windows AI助手（客户端 exe + 原生管理端安装包）
cd /d "%~dp0"
echo 正在构建客户端 exe、原生管理端与安装包，并刷新发布清单…
python tools\build_release.py
if errorlevel 1 goto :err
echo.
echo 构建完成（产物位于 dist\）：
echo   客户端 exe：dist\Windows AI助手-客户端.exe
echo   安装包：   dist\Windows AI助手-Setup-<版本>.exe
echo   发布清单： dist\SHA256SUMS.txt / dist\release_manifest.json
pause
exit /b 0
:err
echo 构建失败，请查看上面的错误信息。
pause
exit /b 1
