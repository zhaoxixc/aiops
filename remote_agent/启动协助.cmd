@echo off
chcp 65001 >nul
title PC Remote Agent - Windows AI Assistant
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0pc_remote_agent.ps1" %*
echo.
pause
