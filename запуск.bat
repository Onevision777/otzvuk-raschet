@echo off
chcp 65001 >nul
title Отзвук · Расчёт
cd /d "%~dp0"

set "PY=python"
where python >nul 2>nul || set "PY=py -3"

%PY% -c "import sys" >nul 2>nul
if errorlevel 1 goto :nopython

%PY% -c "import openpyxl, requests, webview" >nul 2>nul
if errorlevel 1 (
    echo Installing dependencies: openpyxl, requests, pywebview ...
    %PY% -m pip install openpyxl requests pywebview >nul 2>nul
    if errorlevel 1 %PY% -m pip install --user openpyxl requests pywebview
    if errorlevel 1 goto :depserror
)

echo Starting calculator ...
%PY% main.py
if errorlevel 1 goto :error
exit /b 0

:nopython
echo Python was not found. Install Python 3.10+ from https://www.python.org/downloads/
echo IMPORTANT: check "Add Python to PATH" during installation.
pause
exit /b 1

:depserror
echo Failed to install dependencies. Run manually:
echo   python -m pip install openpyxl requests pywebview
pause
exit /b 1

:error
echo Application exited with an error. See the message above.
pause
exit /b 1
