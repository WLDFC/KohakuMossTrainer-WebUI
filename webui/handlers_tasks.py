"""数据准备、训练、采样、导出、运行记录与 TensorBoard 的处理函数。"""

from __future__ import annotations

import ast
import os
import re
import webbrowser

import gradio as gr

import km
from ui_consts import SIZE_RE, USE_CONFIG
from handlers_common import (
    _busy, _encoder_overrides, _extra_overrides, _parse_adapters, _resolve, _valid_name,
)
from handlers_params import _advanced_overrides, _parse_aspect, _validation_overlap_problem

# ============================ 公共 ============================
_ERROR_LINE_RE = re.compile(
    r"(?:^|[.\s])(?:[A-Za-z_][A-Za-z0-9_]*(?:Error|Exception)|CacheMiss):\s"
)


def _error_digest(text: str) -> list[str]:
    """从命令输出尾部挑出关键报错行（异常类型 + 消息），统一追加到日志最下面。"""
    hits: list[str] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("File "):
            continue
        if _ERROR_LINE_RE.search(line) and line not in hits:
            hits.append(line)
    return hits[-5:]


def _append_error_summary(text: str, hint: str) -> str:
    """把错误摘要和处理提示接在日志最下面（人的视线落在日志框底部）。"""
    digest = _error_digest(text)
    summary = ""
    if digest:
        summary += "\n\n===== 错误摘要 =====\n" + "\n".join(digest)
    return (text or "") + summary + hint


# ============================ 数据准备 ============================
_DATA_DESC = {
    "检查数据集": "扫描数据集，统计图片/字幕并规划分桶",
    "缓存文本": "编码字幕，写入文本缓存（text.db）",
    "缓存潜变量": "编码图片，写入潜变量缓存（latents.db）",
}


def _validation_datasets(name: str) -> list[dict]:
    """训练配置里的验证集条目（VALIDATION['datasets']）；没有则空列表。"""
    found = km.config_knobs(km.config_paths(name)[0]).get("VALIDATION")
    if not found or not isinstance(found[0], dict):
        return []
    datasets = found[0].get("datasets")
    if not isinstance(datasets, (list, tuple)):
        return []
    return [entry for entry in datasets if isinstance(entry, dict)]


def _data_stream(scripts: list[str], name: str, overrides: dict | None = None):
    """依次执行数据脚本；每一步的开始、命令输出和结果都累积进日志。

    配置了验证集时，「缓存文本」「缓存潜变量」会在训练集之后对验证集再跑一遍
    （同一份数据配置 + --set DATASETS=验证集条目）：缓存键按图片/字幕生成，
    训练时的验证 loader 能直接命中；「检查数据集」仍只看训练集，避免统计混入验证集。
    """
    data_cfg = km.config_paths(name)[1]
    if not data_cfg.exists():
        yield (
            f"缺少数据配置：{data_cfg}\n"
            "请先在「1. 配置」页确认 model 和数据集路径（配置会自动生成）。"
        )
        return
    val_datasets = _validation_datasets(name)
    passes: list[tuple[str, str, dict | None]] = []
    for script in scripts:
        passes.append((script, "", overrides))
        if val_datasets and script in ("缓存文本", "缓存潜变量"):
            val_overrides = {**(overrides or {}), "DATASETS": val_datasets}
            passes.append((script, "验证集", val_overrides))
    total = len(passes)
    log = f"开始数据准备：共 {total} 步（{' → '.join(scripts)}）\n"
    if val_datasets:
        log += f"验证集：{len(val_datasets)} 个条目（缓存文本 / 缓存潜变量时会一并处理）\n"
    yield log
    for index, (script, label, script_overrides) in enumerate(passes, 1):
        desc = _DATA_DESC.get(script, "")
        tag = f"（{label}）" if label else ""
        head = f"\n===== [{index}/{total}] {script}{tag} ====="
        if desc:
            head += f"：{desc}"
        log += head + "\n"
        yield log
        output = ""
        code = None
        for text, code in km.stream(km.data_cmd(script, name, script_overrides), tag="data"):
            output = text
            yield log + text
        if output:
            log += output if output.endswith("\n") else output + "\n"
        if code not in (0, None):
            log += f"\n[{script}{tag} 失败，退出码 {code}]\n"
            if total > 1:
                log += f"数据准备中止：停在「{script}{tag}」（第 {index}/{total} 步），后面的步骤没有运行。\n"
            hint = "\n[处理建议] 请查看上面的报错摘要；参数/数据集问题请按提示修改后重试，字幕或分辨率变更需重跑对应缓存。\n"
            log = _append_error_summary(log, hint)
            yield log
            return
        log += f"[{script}{tag} 完成，退出码 0]\n"
        yield log
    if total > 1:
        log += f"\n全部完成：{total} 步都成功（退出码 0）。\n"
        yield log


def on_data_one(script, name, text_encoder, vae):
    if _busy("data"):
        yield gr.update()
        return
    problem = km.guard("data")
    if problem:
        yield problem
        return
    err = _valid_name(name)
    if err:
        yield err
        return
    yield from _data_stream([script], name.strip(), _encoder_overrides(text_encoder, vae))


def on_data_all(name, text_encoder, vae):
    if _busy("data"):
        yield gr.update()
        return
    problem = km.guard("data")
    if problem:
        yield problem
        return
    err = _valid_name(name)
    if err:
        yield err
        return
    yield from _data_stream(list(km.DATA_SCRIPTS), name.strip(), _encoder_overrides(text_encoder, vae))


def _data_button(script: str):
    """单个数据按钮（检查数据集 / 缓存文本 / 缓存潜变量）的处理函数。

    必须返回「生成器函数本身」：Gradio 只对流式处理 `inspect.isgeneratorfunction` 认可的函数，
    写成 `lambda n, te, va: on_data_one(…)` 时 lambda 只是返回了一个生成器对象，Gradio 会把它
    直接转成文字（日志框里只出现一行 `<generator object …>`），脚本根本不会运行。
    """
    def run(name, text_encoder, vae):
        yield from on_data_one(script, name, text_encoder, vae)

    return run


def on_check_ratio(dataset, val_dataset, source, include_root, aspect, res_mode, res_side):
    """「检查图片比例」：按当前宽高比范围和分辨率模式，统计会被裁剪的图片并列出名单。

    填了验证集目录时一并检查验证集（folder 递归扫描），分开展示。
    只读图片头（Pillow），不写缓存、不占显卡；结果写到数据准备页的执行日志。
    """
    data = (dataset or "").strip()
    if not data:
        return "数据集目录为空：请先在上方填写数据集目录。"
    root = _resolve(data)
    if not root.exists():
        return f"数据集路径不存在：{data}"
    try:
        aspect_range = _parse_aspect(aspect)
    except ValueError as exc:
        return str(exc)
    try:
        side = int(res_side or 1024)
    except (TypeError, ValueError):
        side = 1024
    mode = str(res_mode or "resize")
    report = km.ratio_report(root, str(source or "kohya"), bool(include_root), aspect_range, mode, side)
    val_data = (val_dataset or "").strip()
    if val_data:
        report += "\n\n===== 验证集（folder 格式，递归扫描）=====\n"
        overlap = _validation_overlap_problem(data, val_data)
        if overlap:
            report += overlap
        else:
            val_root = _resolve(val_data)
            if not val_root.is_dir():
                report += f"验证集目录不存在：{val_data}"
            else:
                report += km.ratio_report(val_root, "folder", False, aspect_range, mode, side)
    return report


# ============================ 训练 ============================
def _train_overrides(lr, dim, alpha, sample_every, sample_steps, save_every, keep_last,
                     save_format, profile, resume="", init_from="") -> dict:
    out: dict = {}
    if (lr or "").strip():
        out["LR"] = float(lr)
    if dim not in (None, ""):
        value = int(dim)
        if value > 0:
            out["DIM"] = value
    if alpha not in (None, ""):
        value = float(alpha)
        if value > 0:
            out["ALPHA"] = value
    if sample_every not in (None, ""):
        out["SAMPLE_EVERY"] = int(sample_every)
    if sample_steps not in (None, ""):
        value = int(sample_steps)
        if value > 0:
            out["SAMPLE_STEPS"] = value
    if save_every not in (None, ""):
        out["SAVE_EVERY"] = int(save_every)
    if keep_last not in (None, ""):
        out["KEEP_LAST"] = int(keep_last)
    if save_format and save_format != USE_CONFIG:
        out["SAVE_FORMAT"] = save_format
    if (resume or "").strip():
        out["RESUME"] = resume.strip()
    if (init_from or "").strip():
        out["INIT_FROM"] = init_from.strip()
    if (profile or "").strip():
        out["MEMORY_PROFILE"] = profile
    return out


def _common_overrides(optimizer, betas, weight_decay, grad_acc, batching, max_tokens, batch_size) -> dict:
    """优化器与 batch 相关的常用参数；空值表示沿用配置。"""
    out: dict = {}
    if optimizer and optimizer != USE_CONFIG:
        out["OPTIMIZER"] = optimizer
    if (betas or "").strip():
        value = ast.literal_eval(betas)
        if not (isinstance(value, (list, tuple)) and len(value) == 2):
            raise ValueError("BETAS 需为两个数字，例如 (0.9, 0.95)")
        out["BETAS"] = tuple(float(x) for x in value)
    if (weight_decay or "").strip():
        out["WEIGHT_DECAY"] = float(weight_decay)
    for key, value in (
        ("GRAD_ACC", grad_acc),
        ("MAX_TOKENS", max_tokens),
        ("BATCH_SIZE", batch_size),
    ):
        if value not in (None, ""):
            out[key] = int(value)
    if batching and batching != USE_CONFIG:
        out["BATCHING"] = batching
    return out


def _log_text(status: str, tail: str) -> str:
    """训练日志框的内容：顶部是状态两行（转成纯文本），下面是命令输出尾部。"""
    head = status.replace("**", "").replace("  \n", "\n")
    body = (tail or "").strip("\n")
    return f"{head}\n\n{body}\n" if body else f"{head}\n"


def on_train(name, text_encoder, vae, lr, warmup, dim, alpha, sample_every, sample_steps,
             save_every, keep_last, save_format, resume, init_from, profile, optimizer,
             betas, weight_decay, grad_acc, batching, max_tokens, batch_size, adv_state):
    if _busy("train"):
        yield gr.update(), gr.update()
        return
    problem = km.guard("train")
    if problem:
        yield problem, problem
        return
    err = _valid_name(name)
    if err:
        yield err, err
        return
    name = name.strip()
    if not km.config_paths(name)[0].exists():
        msg = f"缺少训练配置：{km.config_paths(name)[0]}\n请先在「1. 配置」页确认 model 和数据集路径（配置会自动生成）。"
        yield msg, msg
        return
    warmup_value = None
    try:
        overrides = _train_overrides(
            lr, dim, alpha, sample_every, sample_steps, save_every, keep_last,
            save_format, profile, resume, init_from,
        )
        overrides.update(
            _common_overrides(optimizer, betas, weight_decay, grad_acc, batching, max_tokens, batch_size)
        )
        overrides.update(_extra_overrides(text_encoder, vae))
        if warmup not in (None, ""):
            warmup_value = int(warmup)
            if warmup_value < 0:
                raise ValueError("warmup 需为 >= 0 的整数")
    except (ValueError, SyntaxError) as exc:
        msg = f"覆盖参数格式错误：{exc}"
        yield msg, msg
        return
    advanced, errors = _advanced_overrides(adv_state)
    if errors:
        msg = "高级参数有误，请检查：\n- " + "\n- ".join(errors)
        yield msg, msg
        return
    merged = {**advanced, **overrides}  # 常用控件优先于参数表
    if warmup_value is not None:
        # SCHEDULE 是 dict：保留模式 / end 等其余键，只改 warmup；高级表里改过 SCHEDULE 时以它为底
        base_sched = merged.get("SCHEDULE")
        if not isinstance(base_sched, dict):
            found = km.config_knobs(km.config_paths(name)[0]).get("SCHEDULE")
            base_sched = dict(found[0]) if found and isinstance(found[0], dict) else {}
        merged["SCHEDULE"] = {**base_sched, "warmup": warmup_value}
    code = None
    text = ""
    for text, code in km.stream(km.train_cmd(name, merged), tag="train", run=name):
        yield _log_text(km.train_status(name), text), text
    if code not in (0, None):
        status = km.train_status(name)
        tail_text = text or ""
        if "已停止" in status:
            suffix = "\n\n[已停止] 训练已手动停止。"
        elif "CacheMiss" in tail_text or "missing from the offline cache" in tail_text:
            if "text embeddings missing" in tail_text:
                suffix = (
                    "\n\n[训练失败] 文本缓存与当前配置不一致（通常是改了 CAPTION / 触发词 / 描述模板）："
                    "请回「2. 数据准备」重跑「缓存文本」（潜变量缓存不用重做），再开始训练。"
                )
            elif "latent" in tail_text.lower():
                suffix = (
                    "\n\n[训练失败] 潜变量缓存与当前配置不一致（通常是改了分辨率 / 裁剪 / 编码器）："
                    "请回「2. 数据准备」重跑「缓存潜变量」或「全部执行」。"
                )
            else:
                suffix = (
                    "\n\n[训练失败] 离线缓存与当前配置不一致：请回「2. 数据准备」重跑「全部执行」。"
                )
        else:
            suffix = (
                f"\n\n[训练失败] 退出码 {code}：请查看上方的报错信息；常见原因："
                "dim/alpha 为 0、缓存未重建、配置有误或显存不足。"
            )
        final_tail = _append_error_summary(tail_text, suffix)
        yield _log_text(status, final_tail), final_tail


def on_stop(name, tail):
    """停止训练：把提示写进日志框（顶部状态行下一轮计时器会继续刷新）。"""
    return km.stop("train") + "\n\n" + _log_text(km.train_status(name), tail or km.log_tail(name))


def on_monitor(name, tail):
    """计时器每 3 秒调一次：监控页状态行 + loss 曲线 + 采样图，训练页日志框顶部写入状态。

    `tail` 是本界面启动的训练进程的输出流；不是本界面启动的（界面重启过、或命令行启动）
    时它为空，此时从运行目录的 log.txt 读最后 400 行兜底。
    """
    status, frame, images = km.monitor(name)
    return status, frame, images, _log_text(status, tail or km.log_tail(name))


# ============================ 采样 ============================
def on_sample(name, weights, text_encoder, vae, adapter_text, prompt, negative, steps, cfg, size, seed, out):
    if _busy("sample"):
        yield gr.update(), gr.update()
        return
    problem = km.guard("sample")
    if problem:
        yield problem, []
        return
    if not weights.strip() or not _resolve(weights).exists():
        yield "权重目录不存在。", []
        return
    try:
        _extra_overrides(text_encoder, vae)
    except ValueError as exc:
        yield str(exc), []
        return
    if not (prompt or "").strip():
        yield "请填写提示词。", []
        return
    if not SIZE_RE.match((size or "").strip()):
        yield "尺寸格式应为 HxW，例如 1024x1024。", []
        return
    adapters = _parse_adapters(adapter_text)
    for path, mult in adapters:
        if not _resolve(path).exists():
            yield f"适配器文件不存在：{path}", []
            return
    out_dir = str(_resolve(out or "runs/samples"))
    cmd = km.sample_cmd(
        str(_resolve(weights)), prompt.strip(), negative or "",
        adapters=[(str(_resolve(p)), m) for p, m in adapters],
        out=out_dir, steps=int(steps or 25), cfg=float(cfg or 3.0),
        size=size.strip().lower().replace("x", "x"), seed=int(seed or 0),
        text_encoder=str(_resolve(text_encoder)) if text_encoder.strip() else "",
        vae=str(_resolve(vae)) if vae.strip() else "",
    )
    log = ""
    for text, code in km.stream(cmd, tag="sample"):
        log = text
        yield log, []
    if code in (0, None):
        yield log, km.exported_images(out_dir)[-12:]


# ============================ 导出 ============================
def on_refresh_checkpoints(name):
    name = (name or "").strip()
    files = km.checkpoints(name) if name else []
    return gr.update(choices=files, value=files[0] if files else None)


def on_export(name, weights, checkpoint, fmt, out):
    if _busy("export"):
        yield gr.update()
        return
    problem = km.guard("export")
    if problem:
        yield problem
        return
    if not weights.strip() or not _resolve(weights).exists():
        yield "权重目录不存在。"
        return
    if not checkpoint:
        yield "请选择 checkpoint（先点「刷新 checkpoints」）。"
        return
    out_path = (out or "").strip()
    if not out_path:
        stem = (name or "run").strip()
        suffix = ".safetensors" if fmt != "diffusers" else ""
        out_path = f"runs/moss/{stem}/export/{stem}-{fmt}{suffix}"
    for text, _ in km.stream(
        km.export_cmd(str(_resolve(weights)), checkpoint, str(_resolve(out_path)), fmt),
        tag="export",
    ):
        yield text


# ============================ 运行记录 ============================
def on_refresh_runs():
    import pandas as pd

    rows = km.list_runs()
    if not rows:
        return pd.DataFrame(columns=["运行", "步数", "loss", "lr", "tok/s", "checkpoints", "最近更新"])
    return pd.DataFrame(rows)


# ============================ TensorBoard ============================
TB_IDLE = "TensorBoard 未启动。"


def _tb_link(running: bool) -> str:
    """「训练监控」页的 TensorBoard 地址栏：运行中是可点击的地址（新标签页打开）。"""
    if not running:
        return TB_IDLE
    url = km.tb_url()
    return (
        f'<a href="{url}" target="_blank" rel="noopener">打开 TensorBoard</a>'
        f"（{km.tb_hostport()}，仅本机）"
    )


def _open_in_browser(url: str) -> None:
    """和 WebUI 自己开浏览器用同一个开关（KM_WEBUI_BROWSER=0 关闭）。"""
    if os.environ.get("KM_WEBUI_BROWSER", "1") != "0":
        webbrowser.open(url)


def on_tb_start():
    """启动旁路进程（同步 metrics.jsonl + 起 TensorBoard），输出流到日志框；已在运行时只打开页面。"""
    if not km.tb_installed():
        yield (
            "未安装 tensorboard，无法启动。\n"
            "请先安装：uv pip install --python .venv\\Scripts\\python.exe tensorboard",
            TB_IDLE,
        )
        return
    if km.running(km.TB_TAG):
        yield "TensorBoard 正在启动或已经在运行。", _tb_link(km.tb_port_open())
        return
    if km.tb_port_open():
        _open_in_browser(km.tb_url())
        yield f"TensorBoard 已经在运行：{km.tb_url()}", _tb_link(True)
        return
    yield "正在启动 TensorBoard …", TB_IDLE
    for text, _ in km.stream(km.tb_cmd(), tag=km.TB_TAG):
        yield text, _tb_link(km.tb_port_open())


def on_tb_stop():
    return km.tb_stop(), _tb_link(km.tb_port_open())
