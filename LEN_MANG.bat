@echo off
chcp 65001 >nul
title Dua bot len GitHub
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
set "R=DungK5UIT/bot-du-doan"
for %%c in (git gh claude) do (
  where %%c >nul 2>nul
  if errorlevel 1 (
    echo Khong thay lenh %%c.
    goto hong
  )
)
gh auth status >nul 2>nul
if errorlevel 1 call gh auth login -h github.com -p https -w
call gh auth setup-git

echo.
echo [1/4] Dua code moi len GitHub...
git add -A
git diff --cached --quiet
if errorlevel 1 git -c user.name=DungK5UIT commit -q -m "Cap nhat bot"
git -c user.name=DungK5UIT pull -q --rebase origin main
if errorlevel 1 (
  git rebase --abort >nul 2>nul
  goto hong
)
git push origin HEAD:main
if errorlevel 1 goto hong

rem Da co du token tren GitHub thi khong hoi lai
gh secret list -R %R% | findstr /b /c:"METACULUS_TOKEN" >nul
if errorlevel 1 goto token
gh secret list -R %R% | findstr /b /c:"CLAUDE_CODE_OAUTH_TOKEN" >nul
if errorlevel 1 goto token
echo.
echo Hai token da co san tren GitHub.
set "DOI="
set /p "DOI=Bam Enter de giu nguyen (go 1 roi Enter neu muon dan token moi): "
if "%DOI%"=="1" goto token
set "BAT="
for /f "tokens=1,2" %%i in ('gh variable list -R %R%') do if "%%i"=="BAT" set "BAT=%%j"
if not "%BAT%"=="1" (
  echo.
  echo Code da len, nhung bot dang TAT. Muon bat: gh variable set BAT -b 1 -R %R%
  pause
  exit /b 0
)
call gh workflow run 3_thi_that.yaml -R %R%
if errorlevel 1 goto hong
goto xong

:token

echo.
echo [2/4] Token cua bot Metaculus. Dan vao roi Enter, chu se khong hien ra.
call gh secret set METACULUS_TOKEN -R %R%
if errorlevel 1 goto hong

echo.
echo [3/4] Cho phep GitHub dung goi Claude cua ban. Trinh duyet se mo ra, bam dong y.
call claude setup-token
echo.
echo Chep doan sk-ant-oat... o tren, chep het neu no xuong dong, dan vao day roi Enter:
call gh secret set CLAUDE_CODE_OAUTH_TOKEN -R %R%
if errorlevel 1 goto hong

echo.
echo [4/4] Thu xem GitHub vao duoc Metaculus va Claude khong, cho vai phut...
call gh workflow run 1_kiem_tra.yaml -R %R%
if errorlevel 1 goto hong
timeout /t 12 /nobreak >nul
set "ID="
for /f %%i in ('gh run list -R %R% -w 1_kiem_tra.yaml -L 1 --json databaseId -q ".[0].databaseId"') do set "ID=%%i"
if "%ID%"=="" goto hong
call gh run watch %ID% -R %R% --exit-status >nul
if errorlevel 1 (
  gh run view %ID% -R %R% --log | findstr /c:"HỎNG" /c:"Error"
  echo Chay thu chua duoc nen CHUA bat thi that. Thuong la dan sai token, chay lai file nay.
  goto hong
)
call gh variable set BAT -b 1 -R %R%
if errorlevel 1 goto hong
call gh workflow run 3_thi_that.yaml -R %R%

:xong
echo.
echo XONG. Bot da chay tren GitHub. Gio dong cua so TREO.bat duoc roi, tat may cung khong sao.
echo Xem bot chay: https://github.com/%R%/actions
echo Muon tat bot: gh variable delete BAT -R %R%
echo.
pause
exit /b 0

:hong
echo.
echo Chua xong. Chup man hinh gui Claude, nho che token neu no dang hien.
pause
exit /b 1
