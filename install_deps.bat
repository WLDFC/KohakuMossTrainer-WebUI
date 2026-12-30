@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo   KohakuMossTrainer dependency installer
echo   Detect GPU/driver -^> create .venv -^> install torch + kohakumoss -^> doctor
echo ============================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install\install.ps1"
set "CODE=%ERRORLEVEL%"

if not "%CODE%"=="0" (
    echo.
    echo [ERROR] Dependency install failed, exit code %CODE%. See the messages above.
    echo Fix the issue and run this file again. Docs: docs\guides\install.md and docs\guides\install-windows.md
) else (
    echo.
    echo [OK] Dependencies installed. Double-click start_webui.bat to launch the WebUI.
)
echo.
pause
endlocal
