@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ======================================================================
echo   CAPYHSK QA BOT - CHAY KIEM THU TU DONG TREN CSDL TAM CO LAP
echo ======================================================================

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" "scripts\qa_bot.py"
) else (
    python "scripts\qa_bot.py"
)

echo.
pause
