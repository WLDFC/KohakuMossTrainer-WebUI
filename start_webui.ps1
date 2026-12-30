# 启动 KohakuMossTrainer-WebUI（仅本机访问：http://127.0.0.1:7860）
# 用法：右键 “使用 PowerShell 运行”，或在终端执行 .\start_webui.ps1
# 可选环境变量：KM_WEBUI_PORT=7860  KM_WEBUI_BROWSER=0（不自动打开浏览器）

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Error "未找到 .venv，请先按安装步骤创建虚拟环境。"
    exit 1
}

Write-Host "启动 KohakuMossTrainer-WebUI ..."
& $python (Join-Path $root "webui\app.py")
