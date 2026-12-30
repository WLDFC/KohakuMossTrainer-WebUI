@echo off
setlocal
cd /d "%~dp0"

set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo.
    echo [ERROR] Virtual environment not found: %PY%
    echo Create .venv and install dependencies first.
    pause
    exit /b 1
)

echo ============================================
echo   KohakuMossTrainer-WebUI (dev, auto-reload)
echo   URL: http://127.0.0.1:7860
echo   Edit files under webui\ : the server restarts
echo   and the open page refreshes itself.
echo   Close this window to stop.
echo ============================================
echo.

"%PY%" "%~dp0webui\dev.py"
if not "%ERRORLEVEL%"=="0" (
    echo.
    echo [INFO] Dev server exited with code %ERRORLEVEL%.
    pause
)

endlocal
