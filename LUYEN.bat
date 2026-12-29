@echo off
chcp 65001 >nul
title Luyen tap bot du doan
cd /d "%~dp0"
set PYTHONUTF8=1
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
uv run --no-sync python luyen.py
echo.
pause
