"""开发模式：监视 webui/ 下的改动，自动重启 app.py；页面会自动刷新。

用法：
    .\\start_webui_dev.bat
或
    .venv\\Scripts\\python.exe webui\\dev.py

只监视代码与资源文件（.py/.svg/.css/.js/.json/.html），不监视 build_id.txt
与 __pycache__。Ctrl+C 结束。

刷新时机：新进程真正能接收请求后才改写 build_id.txt，因此已打开的页面
不会刷新到还没起来的服务上。
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
APP = ROOT / "app.py"
BUILD_FILE = ROOT / "assets" / "build_id.txt"
WATCH_SUFFIXES = {".py", ".svg", ".css", ".js", ".json", ".html"}
SKIP_DIRS = {"__pycache__"}
PORT = int(os.environ.get("KM_WEBUI_PORT", "7860"))


def snapshot() -> dict[str, int]:
    """(文件 -> mtime_ns)，用于判断是否有改动。"""
    out: dict[str, int] = {}
    for path in ROOT.rglob("*"):
        if not path.is_file() or path.name == BUILD_FILE.name:
            continue
        if SKIP_DIRS & set(path.parts):
            continue
        if path.suffix.lower() not in WATCH_SUFFIXES:
            continue
        try:
            out[str(path)] = path.stat().st_mtime_ns
        except OSError:
            pass
    return out


def bump_build_id() -> None:
    """改写构建号，让已打开的页面自动刷新。"""
    BUILD_FILE.parent.mkdir(parents=True, exist_ok=True)
    BUILD_FILE.write_text(f"{time.time():.6f}", encoding="utf-8")


def port_open() -> bool:
    """新进程是否已经开始监听端口（说明能接受请求了）。"""
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.5):
            return True
    except OSError:
        return False


def start_app() -> subprocess.Popen:
    env = os.environ.copy()
    env["KM_WEBUI_DEV"] = "1"  # 让 app.py 注入自动刷新脚本
    print("[dev] 启动 WebUI …", flush=True)
    return subprocess.Popen([sys.executable, str(APP)], cwd=str(REPO), env=env)


def main() -> int:
    child: subprocess.Popen | None = None
    if port_open():
        print(
            f"[dev] 端口 {PORT} 已被占用：请先关闭正在运行的 WebUI，"
            f"或用 KM_WEBUI_PORT 指定其他端口。",
            flush=True,
        )
        return 1
    if not BUILD_FILE.exists():
        bump_build_id()  # 首次运行先建好构建号文件，页面才能启用自动刷新
    try:
        while True:
            before = snapshot()
            child = start_app()
            ready = False
            while True:
                time.sleep(0.5)
                code = child.poll()
                if code is not None:
                    print(
                        f"[dev] WebUI 已退出（代码 {code}），改动文件后自动重启；Ctrl+C 结束。",
                        flush=True,
                    )
                    base = snapshot()
                    while snapshot() == base:
                        time.sleep(0.6)
                    break
                if snapshot() != before:
                    print("[dev] 检测到改动，重启 WebUI …", flush=True)
                    child.terminate()
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
                    break
                if not ready and port_open():
                    ready = True
                    bump_build_id()
                    print("[dev] WebUI 已就绪，已打开的页面会自动刷新。", flush=True)
    except KeyboardInterrupt:
        print("\n[dev] 已退出。", flush=True)
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
