@echo off
rem ============================================================
rem KohakuMossTrainer release panel launcher
rem Starts tools\release\serve.js (http://127.0.0.1:8130) which
rem serves the panel page and opens it in the default browser.
rem No npm install needed: serve.js only uses Node built-ins.
rem Optional env: RELEASE_PANEL_PORT, RELEASE_REPO, RELEASE_REMOTE
rem ============================================================
start "KohakuMoss ReleasePanel" /min node "%~dp0serve.js"
