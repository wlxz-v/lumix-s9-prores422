@echo off
chcp 65001 >nul
setlocal
set PYTHONUTF8=1
cd /d "%~dp0"
title LUMIX DC-S9 (FW 0210) ProRes 422 / 422 HQ Wizard

set "PY_CMD="
where python >nul 2>nul
if not errorlevel 1 set "PY_CMD=python"
if "%PY_CMD%"=="" (
    where py >nul 2>nul
    if not errorlevel 1 set "PY_CMD=py -3"
)
if "%PY_CMD%"=="" goto :no_python

%PY_CMD% tools\quick_unlock.py %*
echo.
if "%~1"=="--self-check" exit /b %errorlevel%
pause
exit /b %errorlevel%

:no_python
echo [ERROR] Python 3 not found in PATH.
echo Please install Python 3 (check 'Add Python to PATH'), or use web\index.html via HTTPS/localhost.
echo.
pause
exit /b 1
