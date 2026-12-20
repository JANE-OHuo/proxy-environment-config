@echo off
setlocal
title Clash Environment Versions
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" -Versions
if errorlevel 1 (
    echo.
    echo Setup stopped. See the details above.
    pause
    exit /b 1
)
