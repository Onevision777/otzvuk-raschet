@echo off
chcp 65001 >nul
title Build Video Dubbing Calculator
cd /d "%~dp0"

set "PY=python"
where python >nul 2>nul || set "PY=py -3"

%PY% build_app.py
if errorlevel 1 (
    echo Build failed. See the message above.
    pause
    exit /b 1
)
echo.
echo Build finished. Look at dist\OtzvukRaschet\
pause
exit /b 0
