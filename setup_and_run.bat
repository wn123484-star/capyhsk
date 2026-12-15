@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "Dang" del /f /q "Dang" >nul 2>&1

echo ======================================================================
echo   CAPYHSK - KHOI TAO MOI TRUONG VA CHAY UNG DUNG LOCAL
echo   Thu muc: "%~dp0"
echo ======================================================================

set "SYS_PY="
py -3 --version >nul 2>&1
if not errorlevel 1 set "SYS_PY=py -3"
if not "%SYS_PY%"=="" goto found_python

python --version >nul 2>&1
if not errorlevel 1 set "SYS_PY=python"

:found_python
if "%SYS_PY%"=="" goto err_no_python
echo [1/5] Phat hien Python: %SYS_PY%

if exist ".venv\Scripts\python.exe" goto venv_ready
echo [2/5] Chua co .venv - Dang tao moi truong ao...
%SYS_PY% -m venv ".venv"
if errorlevel 1 goto err_venv
goto venv_done

:venv_ready
echo [2/5] Da tim thay moi truong ao .venv.

:venv_done
set "VENV_PY=%~dp0.venv\Scripts\python.exe"
set "VENV_PIP=%~dp0.venv\Scripts\pip.exe"

echo [3/5] Kiem tra thu vien trong .venv...
"%VENV_PY%" "scripts\bootstrap.py" check_deps
if not errorlevel 1 goto deps_ok

echo       Dang cai dat hoac cap nhat thu vien tu requirements.txt...
"%VENV_PY%" -m pip install --upgrade pip --quiet
"%VENV_PIP%" install -r requirements.txt
if errorlevel 1 goto err_pip
"%VENV_PY%" "scripts\bootstrap.py" mark_deps

:deps_ok
echo [4/5] Kiem tra tep .env, thu vien offline va Git...
"%VENV_PY%" "scripts\bootstrap.py" setup_env
if exist "scripts\fetch_vendor_assets.py" "%VENV_PY%" "scripts\fetch_vendor_assets.py"

if exist ".git" goto git_ok
git --version >nul 2>&1
if errorlevel 1 goto git_skip
git init >nul
git branch -M main >nul 2>&1
echo       Da khoi tao kho Git cuc bo.
goto run_app

:git_ok
echo       Da phat hien kho Git.
goto run_app

:git_skip
echo       May chua cai Git, bo qua khoi tao Git.

:run_app
echo [5/5] Dang khoi dong CapyHSK tai http://127.0.0.1:5000 ...
echo       Giu cua so nay mo khi dang hoc. Nhan Ctrl+C de tat web.
start "" "http://127.0.0.1:5000"
"%VENV_PY%" run.py
if errorlevel 1 echo [CANH BAO] May chu vua dung voi ma loi %errorlevel%.
pause
exit /b 0

:err_no_python
echo [LOI] Khong tim thay Python 3.10 tro len. Hay cai Python va chon Add to PATH.
pause
exit /b 1

:err_venv
echo [LOI] Khong the tao moi truong ao .venv.
pause
exit /b 1

:err_pip
echo [LOI] Cai dat thu vien that bai. Hay kiem tra ket noi Internet.
pause
exit /b 1
