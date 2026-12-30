"""Gradio 界面布局与事件绑定。"""

from __future__ import annotations

import html
from contextlib import contextmanager

import gradio as gr

import km
from help_text import HELP
from ui_consts import (
    ADV_COLUMNS, ALL_GROUPS, ALGOS, BASE_PRECISIONS, BATCHINGS, CAPTION_TEMPLATES,
    DEFAULT_PRESET, DEFAULTS, FORMATS, OPTIMIZERS, PRECISIONS, PRESET_KEYS, PROFILES,
    REPEAT_PREFIXES, RESOLUTION_MODES, SAVE_FORMATS, SOURCES, UPSCALES, USE_CONFIG, VRAMS,
)
from ui_style import FOLDER_ICON
from handlers_params import (
    _adv_df, _adv_rows, _preset_names, adv_groups, on_adv_edit, on_adv_filter,
    on_adv_reset, on_auto_ensure, on_auto_sync, on_check_config, on_export_ui,
    on_import_ui, on_load_ui, on_preview_open, on_preset_refresh, on_save_ui,
    on_startup, on_ui_preview,
)
from handlers_tasks import (
    TB_IDLE, _data_button, _tb_link, on_check_ratio, on_data_all, on_export,
    on_monitor, on_refresh_checkpoints, on_refresh_runs, on_sample, on_stop,
    on_tb_start, on_tb_stop, on_train,
)

def _pick(mode: str):
    """返回路径选择回调：mode 决定系统对话框是选模型文件还是选文件夹。"""

    def handler(start: str):
        path = km.pick_path(mode, start or "")
        return path if path else gr.update()

    return handler


def _help_icon(text: str) -> str:
    """自定义标签行上的「?」图标。

    原生控件走组件的 info=（由样式在标签后画出同样的图标），这里用于 HTML 拼出来的标签行。
    .km-body 只是文字的载体，页面上不显示；页面脚本读取它放进全局浮层。
    """
    return (
        '<span class="km-help" tabindex="0" role="button" aria-label="查看参数说明">'
        f'<span class="km-q">?</span><span class="km-body">{html.escape(text)}</span></span>'
    )


def _set_text(title: str, desc: str, help_text: str | None = None) -> str:
    """参数行左侧：参数名（可带「?」图标）+ 中文说明。"""
    icon = _help_icon(help_text) if help_text else ""
    return (
        f'<div class="set-title">{title}{icon}</div>'
        f'<div class="set-desc">{desc}</div>'
    )


@contextmanager
def _set_row(title: str, desc: str, help_key: str):
    """配置页风格的参数行：左侧白色标题 + 说明（带「?」），右侧在 with 块里放一个控件。"""
    with gr.Row(elem_classes=["set-row"]):
        gr.HTML(
            _set_text(title, desc, HELP[help_key]),
            container=False, padding=False, apply_default_css=False,
            elem_classes=["set-text"], scale=3, min_width=300,
        )
        yield


def _path_field(label: str, placeholder: str, help_text: str | None = None, scale: int = 1):
    """路径输入框 + 行内文件夹按钮（图标位于标签文字右侧）。

    原生 Textbox 的标签在组件内部，无法在标签行插入按钮，
    因此这里用 HTML 复刻原生标签样式，按钮与标签同处一行。
    """
    with gr.Column(scale=scale, elem_classes=["path-field"]):
        with gr.Row(elem_classes=["path-head"]):
            gr.HTML(
                f'<span class="path-label">{label}</span>'
                + (_help_icon(help_text) if help_text else ""),
                container=False, padding=False, apply_default_css=False,
                elem_classes=["path-label-wrap"],
            )
            btn = gr.Button(
                "", icon=str(FOLDER_ICON), scale=0, min_width=30,
                size="sm", elem_classes=["folder-btn"],
            )
        box = gr.Textbox(
            value="", show_label=False, container=True,
            lines=1, max_lines=1, placeholder=placeholder,
        )
    return box, btn


def build() -> gr.Blocks:
    with gr.Blocks(title="KohakuMossTrainer-WebUI", fill_width=True) as demo:
        gr.Markdown("# KohakuMossTrainer-WebUI")
        with gr.Accordion("启动前自检（点击展开）", open=False):
            with gr.Row():
                sc_refresh = gr.Button("重新自检", size="sm", scale=0, min_width=110)
            sc_status = gr.Textbox(
                value="尚未自检。", label="自检结果", lines=12, autoscroll=False,
                interactive=False, buttons=["copy"],
            )
        with gr.Row(equal_height=False, elem_classes=["km-shell"]):
            with gr.Column(scale=3, elem_classes=["km-main"]):
                with gr.Row():
                    run_name = gr.Textbox(
                        value="my-lora", label="run_name（运行名）", scale=1, info=HELP["run_name"],
                    )
                    gr.Column(scale=3)
                weights, btn_model_path = _path_field(
                    "model（DiT 模型文件或模型根目录）",
                    r"例如 E:\models\ComfyUI\models",
                    help_text=HELP["model"],
                )
                text_encoder, btn_te_path = _path_field(
                    "text_encoder（文本编码器，留空自动查找）",
                    r"例如 ...\text_encoders\qwen3.5_9b_int8_convrot.safetensors",
                    help_text=HELP["text_encoder"],
                )
                vae, btn_vae_path = _path_field(
                    "vae（VAE，留空自动查找）",
                    r"例如 ...\vae\flux2-vae_small.safetensors",
                    help_text=HELP["vae"],
                )
                dataset, btn_dataset_path = _path_field(
                    "数据集目录",
                    r"例如 D:\data\my_set",
                    help_text=HELP["dataset"],
                )
                val_dataset, btn_val_path = _path_field(
                    "验证集目录（可选，留空 = 不启用）",
                    r"例如 D:\data\my_val（folder 格式，递归扫描，图片需有标注）",
                    help_text=HELP["val_dataset"],
                )

                with gr.Tabs():
                    # ---------- 配置 ----------
                    with gr.Tab("1. 配置"):
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "algo（算法）", "微调方式：lora 最常用，full 为全量微调。", HELP["algo"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            algo = gr.Dropdown(
                                ALGOS, value="lora", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "preset（适配器挂载范围）",
                                    "attn / attn-mlp / full-block / all，可加 +text-refiner / +modulation / +embed；"
                                    "也可填 toml 路径。默认 attn-mlp（只训练 DiT 注意力与 MLP）。",
                                    HELP["adapter_preset"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_preset = gr.Textbox(
                                value="attn-mlp", show_label=False,
                                placeholder="attn-mlp",
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "train_text_refiner（训练文本精炼器）",
                                    "默认关闭：只训练 DiT 主干；勾选后连两个 text-refiner 块一起训练。",
                                    HELP["train_text_refiner"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_ttr = gr.Checkbox(
                                value=False, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "dora（DoRA 开关）",
                                    "LoRA 的方向分解变体（weight-decompose）；默认关闭，只对 lora / locon / loha / lokr 有效。",
                                    HELP["dora"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_dora = gr.Checkbox(
                                value=False, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "数据集格式",
                                    "数据集组织方式；普通图片目录选 folder，N_名称 目录选 kohya。",
                                    HELP["source"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            source = gr.Dropdown(
                                SOURCES, value="kohya", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "steps（训练步数）", "总训练步数；填 0 表示使用预设值。", HELP["steps"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            steps = gr.Number(
                                value=0, precision=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "seed（随机种子）",
                                    "影响字幕打乱、训练内采样等随机过程；默认 0。改种子后需重做「缓存文本」。",
                                    HELP["seed"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_seed = gr.Number(
                                value=0, precision=0, minimum=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "显存（GiB）", "显卡容量；auto 自动选择匹配的显存方案。", HELP["vram"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            vram = gr.Dropdown(
                                VRAMS, value="auto", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "精度", "训练精度；auto 自动选择，也可强制 bf16 / fp16。", HELP["precision"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            precision = gr.Dropdown(
                                PRECISIONS, value="auto", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "底模精度 base_precision",
                                    "冻结底模的精度：auto 按权重文件自身精度；compute 反量化到 16 位；"
                                    "int8 / fp8 / quant / fp8_compute / mxfp8。",
                                    HELP["base_precision"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_base_precision = gr.Dropdown(
                                BASE_PRECISIONS, value="auto", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        gr.Markdown("### 数据集与标注（写入生成的配置）")
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "txt_as", "没有 caption 时 .txt 的用途：tags 按逗号分词，nl 当作句子。",
                                    HELP["txt_as"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_txt_as = gr.Dropdown(
                                ["tags", "nl"], value="tags", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "CAPTION 模板", "字幕生成方式：tags 用标签，nl 用自然语言，mix 按比例混合。",
                                    HELP["caption"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_caption = gr.Dropdown(
                                CAPTION_TEMPLATES, value="tags", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "mix 的自然语言比例 p_nl", "mix 模板中改用自然语言字幕的概率。",
                                    HELP["p_nl"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_pnl = gr.Slider(
                                0, 1, value=0.5, step=0.05, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "text_drop（空提示词丢弃概率）",
                                    "训练时按该概率把样本字幕当空串处理（默认 0.1），用于 CFG 的无条件分支；0 = 关闭。",
                                    HELP["text_drop"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_text_drop = gr.Slider(
                                0, 1, value=0.1, step=0.05, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "tag_dropout（标签丢弃概率）",
                                    "tags 模板下每个标签按该概率丢弃（默认 0.1）；只对 tags 模板（含 mix / nl 的 tags）生效。",
                                    HELP["tag_dropout"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_tag_dropout = gr.Slider(
                                0, 1, value=0.1, step=0.05, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "repeat_prefix", "kohya 目录前缀数字：first 取第一个，product 相乘，ignore 忽略。",
                                    HELP["repeat_prefix"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_repeat = gr.Dropdown(
                                REPEAT_PREFIXES, value="first", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "include_root", "是否把数据集根目录下的图片也纳入（重复 1 次）。",
                                    HELP["include_root"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_root = gr.Checkbox(
                                value=False, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "artist_from_folder", "从文件夹名提取作者：留空关闭，name 用整个名字，或填正则。",
                                    HELP["artist"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_artist = gr.Textbox(
                                value="name", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "shuffle（打乱标签）", "tags 模板下是否打乱标签顺序（分组内打乱）。",
                                    HELP["shuffle"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_shuffle = gr.Checkbox(
                                value=True, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "keep_first（保留前 N 个标签）",
                                    "前 N 个标签固定不动（不打乱、不丢弃），0 表示不保留。",
                                    HELP["keep_first"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_keep_first = gr.Number(
                                value=0, precision=0, minimum=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "flip（水平翻转增强）",
                                    "训练时随机水平翻转图片（数据增强）；默认关闭，开启后需重做「缓存潜变量」。",
                                    HELP["flip"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_flip = gr.Checkbox(
                                value=False, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "验证间隔 validate_every（步）",
                                    "每 N 步做一次验证损失；0 = 关闭（默认）。填了验证集目录后生效。",
                                    HELP["validate_every"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_validate_every = gr.Number(
                                value=0, precision=0, minimum=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "训练内采样提示词", "训练中周期性出图用的提示词；留空则使用数据集第一条字幕。",
                                    HELP["prompt"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            prompt = gr.Textbox(
                                show_label=False, lines=5,
                                placeholder="a lighthouse on a rocky coast at sunset",
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "sample_cfg（训练内采样引导强度）",
                                    "训练中出样图时的 CFG 引导强度（默认 3.0）；越大越贴提示词，0 = 关闭引导。",
                                    HELP["sample_cfg"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_sample_cfg = gr.Number(
                                value=3.0, precision=2, minimum=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "sample_shift（训练内采样偏移）",
                                    "训练中出样图的时间步偏移（默认 5.0）：越大越偏向高噪声，1.0 = 不偏移，必须 > 0；只影响样图，不影响训练本身。",
                                    HELP["sample_shift"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_sample_shift = gr.Number(
                                value=5.0, precision=2, minimum=0.01, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "sample_size（训练内采样尺寸）",
                                    "训练中出样图的尺寸（高, 宽），默认 (1024, 1024)，也支持 1024x1024；高和宽需为 16 的倍数。",
                                    HELP["sample_size"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_sample_size = gr.Textbox(
                                value="(1024, 1024)", placeholder="(1024, 1024)",
                                show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with gr.Row(elem_classes=["set-row"]):
                            gr.HTML(
                                _set_text(
                                    "sample_negative（训练内采样负面词）",
                                    "训练中出样图用的负面提示词；留空 = 不用负面词。",
                                    HELP["sample_negative"],
                                ),
                                container=False, padding=False, apply_default_css=False,
                                elem_classes=["set-text"], scale=3, min_width=300,
                            )
                            d_sample_negative = gr.Textbox(
                                show_label=False, lines=5,
                                placeholder="可选，例如 lowres, blurry",
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        gr.Markdown(
                            "修改后会自动写入配置（配置不存在时自动生成）。"
                            "`txt_as` 对 kohya/folder 生效；"
                            "`repeat_prefix`、`include_root`、`artist_from_folder` 只对 kohya 生效；"
                            "CAPTION 对所有数据源生效；`shuffle` / `keep_first` / `tag_dropout` 只对 tags 模板"
                            "（含 mix 里的 tags）生效。"
                            "`preset` / `train_text_refiner` / `dora` 决定训练哪些 DiT 部件与适配器写法"
                            "（默认只训练 DiT 主干）；"
                            "改 `seed` / `tag_dropout` 后需重做「缓存文本」，开启 `flip` 后需重做「缓存潜变量」；"
                            "改 `text_drop` 不影响缓存（空提示词始终在文本缓存里）；"
                            "`sample_cfg` / `sample_shift` / `sample_size` / `sample_negative` 只影响训练中出样图，不影响训练本身；"
                            "`base_precision` 决定冻结底模的精度（不影响缓存，`ALGO=full` 对预量化底模需选 `compute`）。"
                            "验证集固定按 `folder` 递归扫描，标注、分辨率、CAPTION 与训练集共用同一套设置；"
                            "填了验证集目录后，「缓存文本 / 缓存潜变量」会顺带把验证集也缓存。"
                        )
                        with gr.Accordion("分辨率与分桶（写入生成的配置）", open=False):
                            with gr.Row(elem_classes=["set-row"]):
                                gr.HTML(
                                    _set_text(
                                        "分辨率模式 resolution_mode",
                                        "resize 等比缩放到目标面积 | bucket 分桶 | square_crop 正方形裁剪 | "
                                        "shifted_square 随机偏移裁剪。",
                                        HELP["resolution_mode"],
                                    ),
                                    container=False, padding=False, apply_default_css=False,
                                    elem_classes=["set-text"], scale=3, min_width=300,
                                )
                                d_res_mode = gr.Dropdown(
                                    RESOLUTION_MODES, value="resize", show_label=False,
                                    scale=1, min_width=200, elem_classes=["set-control"],
                                )
                            with gr.Row(elem_classes=["set-row"]):
                                gr.HTML(
                                    _set_text(
                                        "分辨率（边长 px）",
                                        "目标面积 = 边长²（TARGET_AREA）；bucket 模式下各桶面积都接近它。",
                                        HELP["resolution"],
                                    ),
                                    container=False, padding=False, apply_default_css=False,
                                    elem_classes=["set-text"], scale=3, min_width=300,
                                )
                                d_res = gr.Number(
                                    value=1024, precision=0, minimum=64, show_label=False,
                                    scale=1, min_width=200, elem_classes=["set-control"],
                                )
                            with gr.Row(elem_classes=["set-row"]):
                                gr.HTML(
                                    _set_text(
                                        "宽高比范围 aspect_range",
                                        "留空 = 不限制（不裁剪）；或填 (最小, 最大)，例如 (0.33, 3.0)，超出范围会裁到边界。",
                                        HELP["aspect_range"],
                                    ),
                                    container=False, padding=False, apply_default_css=False,
                                    elem_classes=["set-text"], scale=3, min_width=300,
                                )
                                d_aspect = gr.Textbox(
                                    value="", placeholder="留空 = 不限制；例如 (0.33, 3.0)",
                                    show_label=False,
                                    scale=1, min_width=200, elem_classes=["set-control"],
                                )
                            with gr.Row(elem_classes=["set-row"]):
                                gr.HTML(
                                    _set_text(
                                        "放大 upscale",
                                        "never 不放大（小图保持原尺寸作独立桶）| to_area 放大到目标面积。",
                                        HELP["upscale"],
                                    ),
                                    container=False, padding=False, apply_default_css=False,
                                    elem_classes=["set-text"], scale=3, min_width=300,
                                )
                                d_upscale = gr.Dropdown(
                                    UPSCALES, value="never", show_label=False,
                                    scale=1, min_width=200, elem_classes=["set-control"],
                                )
                            gr.Markdown(
                                "修改后会自动写入已生成的配置；改动分辨率模式 / 边长 / 宽高比 / 放大后，"
                                "要重做「缓存潜变量」（文本缓存不受影响）。"
                            )
                        gr.Markdown(
                            "配置页的参数改动会自动写回配置脚本；配置文件不存在时会自动生成"
                            "（首次启动/载入方案时同样自动处理），改完可直接去「2. 数据准备」。"
                        )
                        with gr.Row():
                            btn_check = gr.Button("校验配置", variant="primary")
                            btn_preview = gr.Button("预览配置")
                        cfg_log = gr.Textbox(label="执行日志", lines=20, autoscroll=True, buttons=["copy"])
                        with gr.Accordion("配置预览", open=False) as cfg_preview_box:
                            cfg_preview = gr.Code(label="训练配置文件", language="python", lines=18)

                    # ---------- 数据 ----------
                    with gr.Tab("2. 数据准备"):
                        gr.Markdown(
                            "先做一次 `inspect_data` 确认计划，再缓存文本和潜变量；"
                            "缓存只需在数据集变化后重做。"
                            "「检查图片比例」按当前宽高比范围统计会被裁剪的图片（只读图片头，不占显卡）。"
                        )
                        with gr.Row():
                            btn_inspect = gr.Button("检查数据集", variant="primary")
                            btn_ratio = gr.Button("检查图片比例")
                            btn_text = gr.Button("缓存文本")
                            btn_latent = gr.Button("缓存潜变量")
                            btn_data_all = gr.Button("全部执行")
                        data_log = gr.Textbox(label="执行日志", lines=22, autoscroll=True, buttons=["copy"])

                    # ---------- 训练 ----------
                    with gr.Tab("3. 训练"):
                        with gr.Row():
                            btn_train = gr.Button("开始训练", variant="primary")
                            btn_stop = gr.Button("停止训练", variant="stop")
                        with _set_row(
                            "lr（学习率）",
                            "每步更新参数的幅度；留空沿用配置（lora 1e-4，loha/lokr 2e-4，full 5e-5）。",
                            "lr",
                        ):
                            t_lr = gr.Textbox(
                                value="", placeholder="1e-4", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "warmup（预热步数）",
                            "学习率从 0 线性升到目标值的步数；留空沿用配置（预设 100），0 = 不预热。",
                            "warmup",
                        ):
                            t_warmup = gr.Number(
                                value=None, precision=0, minimum=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "batch_size（批大小）",
                            "每批图片数；仅 count 组批模式生效，留空沿用配置。",
                            "batch_size",
                        ):
                            t_batch_size = gr.Number(
                                value=None, precision=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "dim（LoRA 秩维度）",
                            "低秩矩阵的宽度，决定能学多少细节；默认 32，清空沿用配置。",
                            "dim",
                        ):
                            t_dim = gr.Number(
                                value=32, precision=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "alpha（缩放系数）",
                            "实际缩放 = alpha / dim；默认 32，清空沿用配置。",
                            "alpha",
                        ):
                            t_alpha = gr.Number(
                                value=32.0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "sample_every（采样间隔）",
                            "每 N 步用采样提示词出一张样图；留空沿用配置（预设 500），0 关闭。",
                            "sample_every",
                        ):
                            t_sample_every = gr.Number(
                                value=None, precision=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "sample_steps（训练内采样步数）",
                            "训练中每张样图迭代几步；留空沿用配置（预设 50），常用 20～50。",
                            "sample_steps",
                        ):
                            t_sample_steps = gr.Number(
                                value=None, precision=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "save_every（保存间隔）",
                            "每 N 步保存一个 checkpoint；留空沿用配置（预设 500），0 关闭。",
                            "save_every",
                        ):
                            t_save_every = gr.Number(
                                value=None, precision=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "keep_last（保留最近几个 checkpoint）",
                            "只保留最近 N 个 checkpoint，更早的自动删除；默认 1，清空沿用配置，0 = 全部保留。",
                            "keep_last",
                        ):
                            t_keep_last = gr.Number(
                                value=1, precision=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "save_format（LoRA 导出格式）",
                            "comfy 只导 ComfyUI 版；hf 只导 LyCORIS 版；both 两种都导；none 不自动导出。",
                            "save_format",
                        ):
                            t_save_format = gr.Dropdown(
                                SAVE_FORMATS, value=USE_CONFIG, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "resume（续训断点）",
                            "填 checkpoint 目录或 latest：接着该断点继续训练（步数、优化器状态都继承），"
                            "例如 latest 或 checkpoints/step_000500；留空 = 从头开始。",
                            "resume",
                        ):
                            with gr.Row(elem_classes=["set-inline"]):
                                t_resume = gr.Textbox(
                                    value="", placeholder="latest 或断点目录",
                                    show_label=False, scale=3, min_width=200,
                                    elem_classes=["set-control"],
                                )
                                btn_resume_latest = gr.Button(
                                    "填 latest", scale=1, elem_classes=["set-inline-btn"],
                                )
                        with _set_row(
                            "init_from（初始权重）",
                            "填 checkpoint 目录：用该断点的可训练权重初始化一次全新训练（步数/优化器状态不继承），"
                            "例如 checkpoints/step_000500；留空不用。",
                            "init_from",
                        ):
                            t_init_from = gr.Textbox(
                                value="", placeholder="断点目录",
                                show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "memory_profile（显存方案）",
                            "speed → balanced → low → minimal，越省显存越慢；留空沿用配置。",
                            "memory_profile",
                        ):
                            t_profile = gr.Dropdown(
                                PROFILES, value="", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        gr.Markdown("### 优化器 / 组批")
                        with _set_row(
                            "optimizer（优化器）",
                            "梯度更新算法；「使用配置」沿用配置里的值（预设 adamw）。",
                            "optimizer",
                        ):
                            t_optimizer = gr.Dropdown(
                                OPTIMIZERS, value=USE_CONFIG, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "betas（动量参数）",
                            "AdamW 的两个动量系数，写成 (0.9, 0.95)；留空沿用配置。",
                            "betas",
                        ):
                            t_betas = gr.Textbox(
                                value="", placeholder="(0.9, 0.95)", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "weight_decay（权重衰减）",
                            "每次更新把参数往 0 轻拉一点以抑制过拟合；留空沿用配置（0.01）。",
                            "weight_decay",
                        ):
                            t_weight_decay = gr.Textbox(
                                value="", placeholder="0.01", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "grad_acc（梯度累积）",
                            "累积几个小批的梯度再更新一次；留空沿用配置（默认 1）。",
                            "grad_acc",
                        ):
                            t_grad_acc = gr.Number(
                                value=None, precision=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "batching（组批方式）",
                            "tokens 按 token 预算装批，tokens_ffd 先排序，count 按固定张数。",
                            "batching",
                        ):
                            t_batching = gr.Dropdown(
                                BATCHINGS, value=USE_CONFIG, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "max_tokens（每步 token 预算）",
                            "一批里图片 + 文字的 token 上限；留空沿用配置（随显存方案）。",
                            "max_tokens",
                        ):
                            t_max_tokens = gr.Number(
                                value=None, precision=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        gr.Markdown(
                            "留空/「使用配置」表示沿用配置文件。默认按 token 组批："
                            "`max_tokens` 相当于每步的批规模；只有 `batching=count` 时 `batch_size` 才生效。"
                        )

                        with gr.Accordion("高级参数：全部可调参数", open=False):
                            gr.Markdown(
                                "下表由训练脚本静态解析生成，共全部可调参数（已去掉上方独立控件覆盖的项）。"
                                "**只修改「当前值」列**；与默认值相同则不会传给训练命令。"
                                "列表/字典填 Python 字面量，例如 `[\"a\", \"b\"]`、`{\"input\": 0.05}`。"
                            )
                            with gr.Row():
                                adv_group = gr.Dropdown(
                                    adv_groups(), value=ALL_GROUPS, label="按分组筛选", scale=2,
                                )
                                adv_search = gr.Textbox(value="", label="按参数名搜索", scale=3)
                                adv_reset = gr.Button("重置全部参数", scale=1)
                            adv_table = gr.Dataframe(
                                value=_adv_df(_adv_rows()),
                                headers=ADV_COLUMNS,
                                datatype=["str", "str", "str", "str"],
                                interactive=True,
                                wrap=False,
                                max_height=420,
                                static_columns=[0, 1, 2],
                            )
                            adv_state = gr.State(_adv_rows())

                        train_log = gr.Textbox(label="训练日志", lines=24, autoscroll=True, buttons=["copy"])
                        # 命令输出尾部（不含顶部状态行），计时器据此重拼「状态 + 日志」
                        train_tail = gr.State("")

                    # ---------- 训练监控 ----------
                    with gr.Tab("4. 训练监控"):
                        monitor_status = gr.Markdown("正在读取训练状态…")
                        loss_plot = gr.LinePlot(
                            value=None, x="step", y="loss", title="loss 曲线",
                            x_title="step", y_title="loss", height=320, tooltip="axis",
                        )
                        gr.Markdown("### 最新采样")
                        train_gallery = gr.Gallery(
                            columns=3, height=320, object_fit="contain",
                            allow_preview=False, elem_id="train-gallery",
                        )
                        # TensorBoard 是旁路：读 metrics.jsonl 另存一份再起服务，不参与训练
                        with gr.Row():
                            btn_tb = gr.Button(
                                "启动 TensorBoard", variant="primary", scale=0, min_width=180,
                            )
                            btn_tb_stop = gr.Button("停止", variant="stop", scale=0, min_width=90)
                            tb_link = gr.HTML(TB_IDLE, elem_classes=["tb-link"], scale=3, min_width=0)
                        tb_log = gr.Textbox(
                            label="TensorBoard 日志", lines=6, autoscroll=True, buttons=["copy"],
                        )

                    # ---------- 采样 ----------
                    with gr.Tab("5. 采样"):
                        with _set_row(
                            "prompt（提示词）",
                            "想生成什么的文字描述，越具体越接近预期；留空不能生成。",
                            "s_prompt",
                        ):
                            s_prompt = gr.Textbox(
                                lines=2, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "negative（负面提示词）",
                            "不想要出现的内容；留空 = 不使用负面提示词。",
                            "s_negative",
                        ):
                            s_negative = gr.Textbox(
                                lines=2, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "adapters（适配器）",
                            "每行一个 LoRA：路径或 路径:强度（只写路径 = 1.0）；留空 = 不套 LoRA。",
                            "s_adapter",
                        ):
                            s_adapter = gr.Textbox(
                                lines=2, show_label=False,
                                placeholder=r"runs\moss\my-lora\export\my-lora-comfy.safetensors:0.8",
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "采样步数",
                            "出图时迭代的次数；越多细节越好但越慢，默认 25（官方设置 50）。",
                            "s_steps",
                        ):
                            s_steps = gr.Number(
                                value=25, precision=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "cfg（引导强度）",
                            "数值越大画面越严格贴合提示词；官方设置 3，一般保持 3。",
                            "s_cfg",
                        ):
                            s_cfg = gr.Number(
                                value=3.0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "尺寸",
                            "输出图片尺寸，格式为 高x宽，如 1024x1024、832x1216、1216x832。",
                            "s_size",
                        ):
                            s_size = gr.Textbox(
                                value="1024x1024", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "种子",
                            "随机种子；同一种子 + 同一提示词 + 同一参数 = 同一张图。",
                            "s_seed",
                        ):
                            s_seed = gr.Number(
                                value=0, precision=0, show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "输出目录",
                            "生成图片保存的文件夹；相对路径以仓库根目录为起点。",
                            "s_out",
                        ):
                            s_out = gr.Textbox(
                                value="runs/samples", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        btn_sample = gr.Button("生成图片", variant="primary")
                        with gr.Row():
                            with gr.Column(scale=2):
                                sample_log = gr.Textbox(label="采样日志", lines=14, autoscroll=True, buttons=["copy"])
                            with gr.Column(scale=3):
                                sample_gallery = gr.Gallery(
                                    columns=3, height=320, object_fit="contain", elem_id="sample-gallery",
                                )

                    # ---------- 导出 ----------
                    with gr.Tab("6. 导出"):
                        gr.Markdown("把一个 checkpoint 导出为 ComfyUI / LyCORIS / merged / diffusers 格式。")
                        with _set_row(
                            "checkpoint（检查点文件）",
                            "训练时定期保存的断点，每个对应训练到某一步的 LoRA；点「刷新检查点」列出可导出文件。",
                            "e_ckpt",
                        ):
                            with gr.Row(elem_classes=["set-inline"]):
                                e_ckpt = gr.Dropdown(
                                    choices=[], show_label=False, scale=3, min_width=200,
                                    elem_classes=["set-control"],
                                )
                                btn_ckpt = gr.Button(
                                    "刷新检查点", scale=1, elem_classes=["set-inline-btn"],
                                )
                        with _set_row(
                            "format（导出格式）",
                            "comfy 最常用；hf / lycoris 通用格式；merged / diffusers 得到完整模型。",
                            "e_fmt",
                        ):
                            e_fmt = gr.Dropdown(
                                FORMATS, value="comfy", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        with _set_row(
                            "输出路径",
                            "留空 = runs/moss/<运行名>/export/<运行名>-<格式>；相对路径以仓库根目录为起点。",
                            "e_out",
                        ):
                            e_out = gr.Textbox(
                                value="", show_label=False,
                                scale=1, min_width=200, elem_classes=["set-control"],
                            )
                        btn_run_export = gr.Button("开始导出", variant="primary")
                        export_log = gr.Textbox(label="导出日志", lines=16, autoscroll=True, buttons=["copy"])

                    # ---------- 运行记录 ----------
                    with gr.Tab("7. 运行记录"):
                        with gr.Row():
                            btn_runs = gr.Button("刷新列表", variant="primary")
                        runs_table = gr.Dataframe(
                            headers=["运行", "步数", "loss", "lr", "tok/s", "checkpoints", "最近更新"],
                            interactive=False, wrap=True,
                        )

            with gr.Column(scale=1, min_width=340, elem_classes=["cfg-side"]):
                gr.Markdown("### 参数预览")
                cfg_view = gr.Textbox(
                    value="", show_label=False, lines=32, interactive=False,
                    elem_classes=["cfg-view"],
                )
                # 参数方案：内置的「默认参数」+「保存参数」存下的每一套；选好后点「读取参数」
                preset_pick = gr.Dropdown(
                    choices=_preset_names(), value=DEFAULT_PRESET, elem_classes=["preset-pick"],  # 便于脚本定位
                    label="参数方案（默认 / 已保存）", info=HELP["preset"],
                )
                with gr.Row():
                    btn_save_ui = gr.Button("保存参数", size="sm")
                    btn_load_ui = gr.Button("读取参数", size="sm")
                with gr.Row():
                    btn_export = gr.Button("导出配置", size="sm")
                    btn_import = gr.UploadButton(
                        "导入配置", size="sm", file_types=[".json"],
                    )
                ui_export = gr.File(label="导出文件", visible=False, interactive=False)
        # ---------- 事件绑定 ----------
        sc_refresh.click(
            lambda: km.selfcheck()[1],
            outputs=sc_status,
            show_progress="hidden",
        )
        btn_check.click(on_check_config, inputs=run_name, outputs=cfg_log)
        btn_preview.click(
            on_preview_open, inputs=run_name,
            outputs=[cfg_preview, cfg_preview_box, cfg_log],
        )

        # ---------- 右侧参数预览 / 保存 / 读取 / 导出 / 导入 ----------
        ui_inputs = [
            run_name, weights, text_encoder, vae, dataset, val_dataset,
            algo, d_preset, d_ttr, d_dora, source, steps, d_seed, vram, precision,
            d_base_precision,
            d_txt_as, d_caption, d_pnl, d_text_drop, d_tag_dropout,
            d_repeat, d_root, d_artist,
            d_shuffle, d_keep_first, d_flip, d_validate_every,
            prompt, d_sample_cfg, d_sample_shift, d_sample_size, d_sample_negative,
            d_res_mode, d_res, d_aspect, d_upscale,
        ]
        # 一套方案覆盖的界面字段：配置页字段 + 训练页常用参数（顺序与 PRESET_KEYS 一致）
        train_inputs = [
            t_lr, t_warmup, t_dim, t_alpha, t_sample_every, t_sample_steps, t_save_every,
            t_keep_last, t_save_format, t_resume, t_init_from, t_profile, t_optimizer, t_betas,
            t_weight_decay, t_grad_acc, t_batching, t_max_tokens, t_batch_size,
        ]
        form_inputs = [*ui_inputs, *train_inputs]
        adv_inputs = [*form_inputs, adv_state]
        ui_outputs = [*form_inputs, adv_table, adv_state, cfg_view]
        # 记下各控件的初始值：训练页常用参数的初始值就是「留空 = 沿用配置」，「默认参数」填不了的项回到它
        DEFAULTS.update(zip(PRESET_KEYS, (comp.value for comp in form_inputs)))
        auto_inputs = ui_inputs
        # 页面启动：读取同名方案缓存；缺少配置文件时用当前参数自动生成
        demo.load(
            on_startup, inputs=form_inputs, outputs=[*ui_outputs, preset_pick],
            show_progress="hidden",
        ).then(
            on_auto_ensure, inputs=auto_inputs, outputs=cfg_log,
            show_progress="hidden",
        )
        for comp in form_inputs:
            comp.change(
                on_ui_preview, inputs=adv_inputs, outputs=cfg_view,
                show_progress="hidden",
            )
        # 配置页参数改动自动写回配置脚本（配置不存在时自动生成）
        for comp in (
            weights, text_encoder, vae, dataset, val_dataset, algo, d_preset, d_ttr, d_dora,
            source, steps, d_seed, vram, precision, d_base_precision, prompt,
            d_sample_cfg, d_sample_shift, d_sample_size, d_sample_negative,
            d_txt_as, d_caption, d_repeat, d_root, d_artist, d_shuffle, d_keep_first,
            d_flip, d_validate_every, d_res_mode, d_res, d_aspect, d_upscale,
        ):
            comp.input(
                on_auto_sync, inputs=auto_inputs, outputs=cfg_log,
                show_progress="hidden",
            )
        d_pnl.release(
            on_auto_sync, inputs=auto_inputs, outputs=cfg_log,
            show_progress="hidden",
        )
        d_text_drop.release(
            on_auto_sync, inputs=auto_inputs, outputs=cfg_log,
            show_progress="hidden",
        )
        d_tag_dropout.release(
            on_auto_sync, inputs=auto_inputs, outputs=cfg_log,
            show_progress="hidden",
        )
        btn_save_ui.click(on_save_ui, inputs=adv_inputs, outputs=preset_pick)
        # 先刷新方案列表再读取：页面打开后新存的文件也能选到，已被删掉的不会误读成别的方案
        btn_load_ui.click(on_preset_refresh, inputs=preset_pick, outputs=preset_pick).then(
            on_load_ui, inputs=[preset_pick, *form_inputs], outputs=ui_outputs,
        ).then(
            on_auto_ensure, inputs=auto_inputs, outputs=cfg_log,
            show_progress="hidden",
        )
        btn_export.click(
            on_export_ui, inputs=adv_inputs, outputs=[ui_export, preset_pick],
        )
        btn_import.upload(on_import_ui, inputs=[btn_import, *form_inputs], outputs=ui_outputs).then(
            on_auto_ensure, inputs=auto_inputs, outputs=cfg_log,
            show_progress="hidden",
        )

        btn_model_path.click(_pick("file"), inputs=weights, outputs=weights)
        btn_dataset_path.click(_pick("dir"), inputs=dataset, outputs=dataset)
        btn_val_path.click(_pick("dir"), inputs=val_dataset, outputs=val_dataset)
        btn_te_path.click(_pick("file"), inputs=text_encoder, outputs=text_encoder)
        btn_vae_path.click(_pick("file"), inputs=vae, outputs=vae)

        btn_inspect.click(
            _data_button("检查数据集"),
            inputs=[run_name, text_encoder, vae], outputs=data_log,
        )
        btn_ratio.click(
            on_check_ratio,
            inputs=[dataset, val_dataset, source, d_root, d_aspect, d_res_mode, d_res],
            outputs=data_log,
        )
        btn_text.click(
            _data_button("缓存文本"),
            inputs=[run_name, text_encoder, vae], outputs=data_log,
        )
        btn_latent.click(
            _data_button("缓存潜变量"),
            inputs=[run_name, text_encoder, vae], outputs=data_log,
        )
        btn_data_all.click(on_data_all, inputs=[run_name, text_encoder, vae], outputs=data_log)

        btn_resume_latest.click(lambda: "latest", outputs=t_resume)
        btn_train.click(
            on_train,
            inputs=[
                run_name, text_encoder, vae,
                t_lr, t_warmup, t_dim, t_alpha, t_sample_every, t_sample_steps, t_save_every,
                t_keep_last, t_save_format, t_resume, t_init_from, t_profile, t_optimizer,
                t_betas, t_weight_decay, t_grad_acc, t_batching, t_max_tokens, t_batch_size,
                adv_state,
            ],
            outputs=[train_log, train_tail],
        )
        btn_stop.click(on_stop, inputs=[run_name, train_tail], outputs=train_log)

        adv_table.change(
            on_adv_edit, inputs=[adv_table, adv_state], outputs=adv_state,
        ).then(on_ui_preview, inputs=adv_inputs, outputs=cfg_view)
        adv_group.change(on_adv_filter, inputs=[adv_group, adv_search, adv_state], outputs=adv_table)
        adv_search.change(on_adv_filter, inputs=[adv_group, adv_search, adv_state], outputs=adv_table)
        adv_reset.click(
            on_adv_reset, outputs=[adv_state, adv_table, adv_group],
        ).then(on_ui_preview, inputs=adv_inputs, outputs=cfg_view)

        btn_sample.click(
            on_sample,
            inputs=[
                run_name, weights, text_encoder, vae,
                s_adapter, s_prompt, s_negative, s_steps, s_cfg, s_size, s_seed, s_out,
            ],
            outputs=[sample_log, sample_gallery],
        )

        btn_ckpt.click(on_refresh_checkpoints, inputs=run_name, outputs=e_ckpt)
        btn_run_export.click(
            on_export,
            inputs=[run_name, weights, e_ckpt, e_fmt, e_out],
            outputs=export_log,
        )

        btn_runs.click(on_refresh_runs, outputs=runs_table)

        # TensorBoard：启动是长任务（流式日志）；停止后地址栏回到「未启动」。
        # 进程不随页面刷新而退出，所以页面加载时按端口状态恢复地址栏。
        btn_tb.click(on_tb_start, outputs=[tb_log, tb_link])
        btn_tb_stop.click(on_tb_stop, outputs=[tb_log, tb_link])
        demo.load(lambda: _tb_link(km.tb_port_open()), outputs=tb_link)

        # 自动刷新：监控页状态行 / loss 曲线 / 最新采样，训练页日志框顶部写入状态
        monitor_outputs = [monitor_status, loss_plot, train_gallery, train_log]
        timer = gr.Timer(3.0)
        timer.tick(
            on_monitor, inputs=[run_name, train_tail], outputs=monitor_outputs, show_progress="hidden",
        )

        demo.load(on_refresh_runs, outputs=runs_table)
        demo.load(on_monitor, inputs=[run_name, train_tail], outputs=monitor_outputs)
        demo.load(lambda: km.selfcheck()[1], outputs=sc_status)

    return demo
