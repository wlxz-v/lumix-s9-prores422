@echo off
chcp 65001 >nul
setlocal
set PYTHONUTF8=1
cd /d "%~dp0"
title LUMIX DC-S9 (FW 0210) ProRes 422 Web Activator (localhost:8765)

set "PY_CMD="
where python >nul 2>nul
if not errorlevel 1 set "PY_CMD=python"
if "%PY_CMD%"=="" (
    where py >nul 2>nul
    if not errorlevel 1 set "PY_CMD=py -3"
)
if "%PY_CMD%"=="" goto :no_python

echo ========================================================================
echo   LUMIX DC-S9 (FW 0210) ProRes 422 / 422 HQ Offline Web Activator
echo   Local Secure Context: http://127.0.0.1:8765/
echo   (Chrome / Edge WebUSB + WebSerial require localhost or HTTPS)
echo   Close this window when finished.
echo ========================================================================
echo.

if "%~1"=="--dry-run" (
    echo DRY-RUN OK: PY_CMD=%PY_CMD%
    exit /b 0
)

start "" http://localhost:8765/
%PY_CMD% -m http.server 8765 --bind 127.0.0.1 --directory web
pause
exit /b %errorlevel%

:no_python
echo [ERROR] Python 3 not found in PATH.
echo Please install Python 3 or host web\index.html on any HTTPS/localhost server.
echo.
pause
exit /b 1
