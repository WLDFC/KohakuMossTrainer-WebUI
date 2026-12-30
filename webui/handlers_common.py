"""处理函数共用的小工具：运行名校验、任务互斥提示、路径与覆盖参数解析。"""

from __future__ import annotations

from pathlib import Path

import gradio as gr

import km
from ui_consts import ADAPTER_RE, NAME_RE

def _valid_name(name: str) -> str | None:
    name = (name or "").strip()
    if not name:
        return "请先填写运行名（RUN_NAME）。"
    if not NAME_RE.match(name):
        return "运行名只能包含字母、数字、点、下划线和连字符。"
    return None


def _busy(tag: str) -> bool:
    """这个任务已经在跑：弹一条提示并返回 True。

    不往日志框里写，否则会把正在滚动的那份日志盖掉。真正不让第二个进程启动的是 km.stream()
    自己的占位检查，这里只是让提示更明显；两次点击几乎同时到达时由 km.stream() 兜底。
    """
    message = km.busy(tag)
    if message:
        gr.Info(message)
    return bool(message)


def _parse_adapters(text: str) -> list[tuple[str, float]]:
    """每行 `路径` 或 `路径:强度`。"""
    out: list[tuple[str, float]] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = ADAPTER_RE.match(line)
        if m:
            out.append((m.group(1).strip(), float(m.group(2))))
        else:
            out.append((line, 1.0))
    return out


def _resolve(path: str) -> Path:
    p = Path(path.strip()).expanduser()
    return p if p.is_absolute() else (km.REPO / p)


def _extra_overrides(text_encoder: str, vae: str) -> dict:
    """training / sampling 的 TEXT_ENCODER、VAE 覆盖项；空值表示自动查找。"""
    out: dict = {}
    for key, value, label in (
        ("TEXT_ENCODER", text_encoder, "text_encoder"),
        ("VAE", vae, "vae"),
    ):
        if (value or "").strip():
            path = _resolve(value)
            if not path.exists():
                raise ValueError(f"{label} 路径不存在：{value}")
            out[key] = str(path)
    return out


def _encoder_overrides(text_encoder: str, vae: str) -> dict:
    """数据缓存阶段的编码器权覆盖（TEXT_ENCODER_KWARGS / IMAGE_ENCODER_KWARGS）。"""
    out: dict = {}
    if (text_encoder or "").strip():
        out["TEXT_ENCODER_KWARGS"] = {"path": str(_resolve(text_encoder)), "device": "cuda"}
    if (vae or "").strip():
        out["IMAGE_ENCODER_KWARGS"] = {"path": str(_resolve(vae)), "device": "cuda"}
    return out
