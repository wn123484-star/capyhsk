@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ======================================================================
echo   CAPYHSK - DAY MA NGUON LEN GITHUB (wn123484-star/capyhsk)
echo ======================================================================

git --version >nul 2>&1
if errorlevel 1 goto err_no_git

if not exist ".git" (
    git init
    git branch -M main
)

git status -s
echo.
set /p COMMIT_MSG="Nhap noi dung commit (Enter de dung mac dinh): "
if "%COMMIT_MSG%"=="" set "COMMIT_MSG=Update CapyHSK"

git add .
git commit -m "%COMMIT_MSG%"

git remote get-url origin >nul 2>&1
if not errorlevel 1 goto do_push

set "DEFAULT_REPO=https://github.com/wn123484-star/capyhsk.git"
set /p REPO_URL="Nhap link GitHub (Enter de dung %DEFAULT_REPO%): "
if "%REPO_URL%"=="" set "REPO_URL=%DEFAULT_REPO%"
git remote add origin "%REPO_URL%"
git branch -M main
git push -u origin main
goto done

:do_push
git push -u origin main

:done
echo.
echo Hoan tat thao tac Git!
pause
exit /b 0

:err_no_git
echo [LOI] Chua cai Git tren may nay.
pause
exit /b 1
