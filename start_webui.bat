@echo off
setlocal
cd /d "%~dp0"

set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo.
    echo [ERROR] Virtual environment not found: %PY%
    echo Create .venv and install dependencies first.
    echo.
    pause
    exit /b 1
)

echo ============================================
echo   KohakuMossTrainer-WebUI
echo   URL: http://127.0.0.1:7860
echo   The browser opens automatically.
echo   Close this window to stop the server.
echo ============================================
echo.

"%PY%" "%~dp0webui\app.py"
set "CODE=%ERRORLEVEL%"

if not "%CODE%"=="0" (
    echo.
    echo [INFO] Server exited with code %CODE%.
    echo Common cause: port 7860 already in use. Set KM_WEBUI_PORT to change it.
    pause
)

endlocal
