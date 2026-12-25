@echo off
rem Opens the booking app. While this window is open, Save sends your settings to GitHub.
title Booking App
cd /d "%~dp0"
set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY (
    echo Python isn't installed on this computer, so the app can't start.
    pause
    exit /b 1
)
%PY% -u sync-helper.py --open
if errorlevel 1 pause
