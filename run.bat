@echo off
chcp 65001 >nul
title Windows AI助手
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo [错误] 未找到 Python，请先安装 Python 3.10 或更高版本并加入 PATH。
  pause
  exit /b 1
)
echo 正在启动「Windows AI助手」本地服务，请稍候…
python server.py
if errorlevel 1 (
  echo.
  echo 服务异常退出，请查看上面的错误信息。
  pause
)
