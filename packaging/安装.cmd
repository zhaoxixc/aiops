@echo off
chcp 65001 >nul
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" echo [install] failed with exit code %RC%.
if /i "%~1"=="-Silent" exit /b %RC%
echo.
pause
exit /b %RC%
