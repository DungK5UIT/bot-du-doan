@echo off
chcp 65001 >nul
title Bot du doan Metaculus
cd /d "%~dp0"
set PYTHONUTF8=1
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>nul
if errorlevel 1 (
  echo Chua co uv. Mo PowerShell chay lenh: irm https://astral.sh/uv/install.ps1 ^| iex
  pause
  exit /b
)
where claude >nul 2>nul
if errorlevel 1 (
  echo Khong thay lenh claude.
  pause
  exit /b
)
echo Lan dau se tai thu vien, cho vai phut.
uv sync --locked >nul 2>nul
if not errorlevel 1 goto hoi
echo Dang cap nhat uv len ban moi...
pushd "%TEMP%"
uv self update
popd
uv sync --locked
if errorlevel 1 (
  echo Van chua duoc. Chup man hinh nay gui Claude.
  pause
  exit /b
)

:hoi
set "METACULUS_TOKEN="
echo.
echo Dan token cua bot Metaculus vao day. Token chi nam trong cua so nay.
set /p "METACULUS_TOKEN=Token: "

:chon
echo.
echo   1 = lam thu 2 cau o khu thu nghiem
echo   2 = treo thi that
set "CHON="
set /p "CHON=Chon 1 hoac 2: "
if "%CHON%"=="1" goto thu
if "%CHON%"=="2" goto treo
goto chon

:thu
uv run --no-sync python treo.py --thu
if errorlevel 2 goto hoi
goto chon

:treo
uv run --no-sync python treo.py
if errorlevel 2 goto hoi
echo.
echo Bot dung, 60 giay nua tu chay lai. Muon tat han thi dong cua so.
timeout /t 60 /nobreak >nul
goto treo
