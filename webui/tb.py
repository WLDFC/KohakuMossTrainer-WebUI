"""TensorBoard 旁路：把训练指标转存成 TensorBoard 事件文件，并启动 TensorBoard。

用法：
    .venv\\Scripts\\python.exe webui\\tb.py             # 持续同步 + 启动 TensorBoard
    .venv\\Scripts\\python.exe webui\\tb.py --once      # 只同步一次就退出，不启动服务

训练框架本身不写 TensorBoard 事件文件，本脚本也不参与训练：只读
runs/moss/<run>/metrics.jsonl，只写 runs/tensorboard/<run>/（每个 run 一个子目录，
TensorBoard 里并排显示、可以叠加对比）。事件文件随时能从 metrics.jsonl 重建，所以每次
启动都先清空 runs/tensorboard/ 再从头同步。WebUI「训练监控」页的按钮运行的也是本文件；
同一时间只运行一份。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

try:
    from tensorboard import program
    from torch.utils.tensorboard import SummaryWriter
except ImportError as exc:  # tensorboard 没装时，torch 的 SummaryWriter 会在这里报 ImportError
    raise SystemExit(
        f"tensorboard 不可用（{exc}）。\n"
        "请先安装：uv pip install --python .venv\\Scripts\\python.exe tensorboard"
    ) from exc

REPO = Path(__file__).resolve().parents[1]
RUNS_DIR = REPO / "runs" / "moss"
LOG_DIR = REPO / "runs" / "tensorboard"
EVENT_PREFIX = "events.out.tfevents"
INTERVAL = 3.0  # 同步间隔（秒）；TensorBoard 自己每隔几秒重载事件文件
READY_TIMEOUT = 90.0  # 等 TensorBoard 开始监听的最长时间（首次启动要加载插件，比较慢）
WINDOW_TITLE = "KohakuMoss TensorBoard"

# TensorBoard 按「/」前面的部分分栏，同栏的指标画在同一张默认图里，
# loss（~0.1）不会被 lr（~1e-4）、吞吐（上千）压成直线。分组名取上游文档里的叫法
# （docs/guides/logging.md 的 Metric names，即上游给 wandb 的名字）；上游新增的指标
# 这里没有对照时归到 detail/，照常显示。
GROUPED = {
    "loss": "loss/total",
    "loss_task": "loss/flow",
    "loss_distill": "loss/distill",
    "concentration": "loss/concentration",
    "rms_loss": "loss/rms",
    "peak_loss": "loss/peak",
    "write_loss": "loss/write",
    "write_share_attn": "stream/write_attn",
    "write_share_ffn": "stream/write_ffn",
    "write_target": "stream/write_target",
    "stream_rms_q": "stream/rms",
    "stream_rms_q_block_max": "stream/rms_block_max",
    "stream_rms": "stream/rms_token",
    "stream_rms_block_max": "stream/rms_token_block_max",
    "stream_peak": "stream/peak",
    "lr": "opt/lr",
    "grad_norm": "opt/grad_norm",
    "outlier_over": "opt/outlier_over",
    "outlier_max": "opt/outlier_max",
    "loss_scale": "amp/scale",
    "skipped_steps": "amp/skipped",
    "step_time": "speed/step_time",
    "samples_per_s": "speed/img_per_s",
    "tokens_per_s": "speed/tokens_per_s",
}
PROBE_PREFIX = "grad_"


def say(text: str) -> None:
    """输出一行日志。WebUI 重启后 stdout 的管道就断了，写不出去也不能影响同步。"""
    try:
        print(text, flush=True)
    except OSError:
        pass


def tag_of(name: str) -> str:
    """指标在 TensorBoard 里的名字（带分组）。"""
    grouped = GROUPED.get(name)
    if grouped:
        return grouped
    if name.startswith(PROBE_PREFIX):
        return f"probe/{name[len(PROBE_PREFIX):]}"
    return f"detail/{name}"


def scalars(row: dict) -> list[tuple[str, float]]:
    """一行指标里能画的数值。非数值与 NaN/Inf 不写：训练因非有限值中止时，曲线停在那里。"""
    out = []
    for name, value in row.items():
        if name in ("step", "time") or isinstance(value, bool):
            continue
        if isinstance(value, (int, float)) and math.isfinite(value):
            out.append((tag_of(name), float(value)))
    return out


def _step_of(row) -> int | None:
    step = row.get("step") if isinstance(row, dict) else None
    return step if isinstance(step, int) and not isinstance(step, bool) else None


class RunSync:
    """一个 run 的同步进度：metrics.jsonl 读到哪里、事件文件写到哪一步。"""

    def __init__(self, events_dir: Path):
        self.events_dir = events_dir
        self.writer: SummaryWriter | None = None  # 读到第一行数据才创建，空 run 不占目录
        self.offset = 0  # metrics.jsonl 已读的字节数
        self.tail = b""  # 已读的最后一行（不含换行），用来发现文件被改写
        self.last_step = -1  # 已写入事件文件的最后一步
        self.rotate = False  # 下次写入前换一个新事件文件

    def sync(self, path: Path) -> int:
        """把 metrics.jsonl 新增的行写进事件文件，返回写入的行数。"""
        try:
            size = path.stat().st_size
            if size == self.offset:
                return 0
            with path.open("rb") as file:
                # 先核对已读过的最后一行：上游续训 / 重跑时会原地改写 metrics.jsonl，
                # 只看文件大小会漏掉「先截断、再写回同样长度」的情况。
                if self.tail:
                    file.seek(self.offset - len(self.tail) - 1)
                    intact = file.read(len(self.tail)) == self.tail
                else:
                    intact = True
                if size < self.offset or not intact:
                    self.offset, self.tail, self.last_step, self.rotate = 0, b"", -1, True
                file.seek(self.offset)
                data = file.read()
        except OSError:
            return 0  # 上游正在轮转这个文件，下一轮再看
        cut = data.rfind(b"\n") + 1
        if not cut:
            return 0  # 最后一行还没写完
        added = 0
        for line in data[:cut].split(b"\n")[:-1]:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            step = _step_of(row)
            if step is None or step <= self.last_step:
                continue
            if self.writer is None or self.rotate:
                self._open()
            wall_time = row["time"] if isinstance(row.get("time"), (int, float)) else time.time()
            for tag, value in scalars(row):
                self.writer.add_scalar(tag, value, step, walltime=wall_time)
            self.last_step, self.tail = step, line
            added += 1
        self.offset += cut
        if added:
            self.writer.flush()
        return added

    def _open(self) -> None:
        """新开一个事件文件。purge_step=0 让文件开头带一个 SessionLog.START，
        TensorBoard 读到后丢弃这个 run 之前加载的点，之后只显示本文件里的曲线
        （同名 run 重跑、续训时，旧曲线就这样被替换掉）。"""
        if self.writer is not None:
            self.writer.close()
        self.writer = SummaryWriter(log_dir=str(self.events_dir), purge_step=0)
        self.rotate = False

    def close(self) -> None:
        if self.writer is not None:
            self.writer.close()
            self.writer = None


class Syncer:
    """runs 目录下所有 run 的同步状态。"""

    def __init__(self, runs_dir: Path, log_dir: Path):
        self.runs_dir = runs_dir
        self.log_dir = log_dir
        self.runs: dict[str, RunSync] = {}

    def sweep(self) -> str:
        """扫一遍所有 run，返回一行摘要；没有新数据时返回空串。"""
        try:
            folders = sorted(p for p in self.runs_dir.iterdir() if p.is_dir())
        except OSError:
            return ""
        parts: list[str] = []
        for folder in folders:
            path = folder / "metrics.jsonl"
            if not path.is_file():
                continue
            run = self.runs.setdefault(folder.name, RunSync(self.log_dir / folder.name))
            added = run.sync(path)
            if added:
                parts.append(f"{folder.name} {added} 行")
        return "   ".join(parts)

    def close(self) -> None:
        for run in self.runs.values():
            run.close()


def sync_loop(syncer: Syncer, stop: threading.Event, interval: float) -> None:
    """后台线程：每隔 interval 秒扫一遍。出错只报告，不退出。"""
    while not stop.wait(interval):
        try:
            summary = syncer.sweep()
        except Exception as exc:  # 同步线程不能悄悄死掉
            say(f"[同步出错] {exc!r}")
            continue
        if summary:
            say(f"[同步] {summary}")


def clear_logdir(log_dir: Path) -> None:
    """删掉上次留下的事件文件：都能从 metrics.jsonl 重建，留着只会让 TensorBoard 启动时
    白读一遍再丢弃。被占用的删不掉也没关系，新文件开头的 START 会让 TensorBoard 忽略它们。"""
    if not log_dir.exists():
        return
    for path in log_dir.rglob(f"{EVENT_PREFIX}*"):
        try:
            path.unlink()
        except OSError:
            pass


def port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def announce(port: int, url: str, no_browser: bool) -> None:
    """服务在主线程里启动，所以由这个线程等它开始监听，然后报告地址、打开浏览器。"""
    deadline = time.monotonic() + READY_TIMEOUT
    while not port_open(port) and time.monotonic() < deadline:
        time.sleep(0.25)
    if not port_open(port):
        say(f"TensorBoard 没有在 {READY_TIMEOUT:.0f} 秒内开始监听 {url}，请看上方它的输出。")
        return
    say(f"TensorBoard 已就绪：{url}")
    if not no_browser and os.environ.get("KM_WEBUI_BROWSER", "1") != "0":
        webbrowser.open(url)


def serve(args, syncer: Syncer) -> int:
    url = f"http://127.0.0.1:{args.port}"
    if port_open(args.port):
        say(f"端口 {args.port} 已被占用：TensorBoard 可能已经在运行（{url}），请先关闭它。")
        return 1
    say(f"指标目录：{args.runs}\n事件文件：{args.logdir}")
    clear_logdir(args.logdir)
    summary = syncer.sweep()
    say(
        f"已同步：{summary}" if summary
        else f"{args.runs} 下还没有 metrics.jsonl，训练开始后会自动同步。"
    )
    stop = threading.Event()
    threading.Thread(target=sync_loop, args=(syncer, stop, args.interval), daemon=True).start()
    threading.Thread(target=announce, args=(args.port, url, args.no_browser), daemon=True).start()
    try:
        # 在本进程里提供服务（不另起子进程）：只监听本机，和 WebUI 一样，TensorBoard 没有鉴权。
        board = program.TensorBoard()
        board.configure(
            argv=["tensorboard"],
            logdir=str(args.logdir),
            host="127.0.0.1",
            port=args.port,
            window_title=WINDOW_TITLE,
        )
        return board.main()  # 阻塞到服务退出（Ctrl+C）
    except KeyboardInterrupt:
        say("\n正在停止 TensorBoard …")
        return 0
    finally:
        stop.set()
        syncer.close()


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # 重定向到 GBK 管道时，字符编不出来也不中断
    parser = argparse.ArgumentParser(
        description="把 metrics.jsonl 同步成 TensorBoard 事件文件，并启动 TensorBoard",
    )
    parser.add_argument("--port", type=int, default=int(os.environ.get("KM_TB_PORT", "6006")))
    parser.add_argument("--interval", type=float, default=INTERVAL, help="同步间隔（秒）")
    parser.add_argument("--once", action="store_true", help="只同步一次就退出，不启动 TensorBoard")
    parser.add_argument("--no-browser", action="store_true", help="就绪后不自动打开浏览器")
    parser.add_argument("--runs", type=Path, default=RUNS_DIR, help="训练运行目录（默认 runs/moss）")
    parser.add_argument("--logdir", type=Path, default=LOG_DIR, help="事件文件目录（默认 runs/tensorboard）")
    args = parser.parse_args()
    syncer = Syncer(args.runs, args.logdir)
    if args.once:
        summary = syncer.sweep()
        say(f"已同步：{summary}" if summary else f"{args.runs} 下没有可同步的 metrics.jsonl")
        syncer.close()
        return 0
    return serve(args, syncer)


if __name__ == "__main__":
    raise SystemExit(main())
