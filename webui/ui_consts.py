"""WebUI 的常量、选项列表与中文对照表（纯数据，不依赖 Gradio）。"""

from __future__ import annotations

import re

import km

ALGOS = [
    "lora", "locon", "loha", "lokr", "oft", "boft", "glora",
    "ia3", "dylora", "tlora", "full",
]
SOURCES = ["kohya", "folder", "jsonl", "parquet", "webdataset"]
CAPTION_TEMPLATES = ["tags", "nl", "mix"]
REPEAT_PREFIXES = ["first", "product", "ignore"]
RESOLUTION_MODES = ["resize", "bucket", "square_crop", "shifted_square"]
UPSCALES = ["never", "to_area"]
# 配置页保存/导入的字段，顺序与界面上的控件一致
UI_KEYS = [
    "run_name", "model", "text_encoder", "vae", "dataset", "val_dataset",
    "algo", "preset", "train_text_refiner", "dora", "source", "steps", "seed",
    "vram", "precision", "base_precision",
    "txt_as", "caption", "p_nl", "text_drop", "tag_dropout",
    "repeat_prefix", "include_root", "artist_from_folder",
    "shuffle", "keep_first", "flip", "validate_every",
    "prompt", "sample_cfg", "sample_shift", "sample_size", "sample_negative",
    "resolution_mode", "resolution", "aspect_range", "upscale",
]
# 「3. 训练」页常用训练参数在方案文件里的键，顺序与界面控件一致（训练步数只在配置页，不在这里）
TRAIN_KEYS = [
    "lr", "warmup", "dim", "alpha", "sample_every", "sample_steps", "save_every", "keep_last",
    "save_format", "resume", "init_from", "memory_profile", "optimizer", "betas",
    "weight_decay", "grad_acc", "batching", "max_tokens", "batch_size",
]
# 一套已保存的方案覆盖的全部界面字段；高级参数表另按参数名存放
PRESET_KEYS = UI_KEYS + TRAIN_KEYS
# 训练页各控件对应的配置参数名（「默认参数」按它们取值）；后三个是文本框，填源码写法而不是数值
TRAIN_KNOBS = dict(zip(TRAIN_KEYS, km.TRAIN_KNOB_NAMES))
TRAIN_TEXT_KEYS = ("lr", "betas", "weight_decay")
# 右栏「参数方案」下拉框里的内置方案：只填训练页、复位高级参数表，配置页不动
DEFAULT_PRESET = "默认参数"
# 各控件在 build() 里的初始值，build() 创建完控件后填入；训练页常用参数的初始值就是「留空 = 沿用配置」
DEFAULTS: dict = {}
VRAMS = ["auto", "24", "16", "12", "8", "6"]
PRECISIONS = ["auto", "bf16", "fp16"]
# 冻结底模精度（BASE_PRECISION），与训练精度 PRECISIONS 独立；auto = 按 DiT 权重文件自身存的精度
BASE_PRECISIONS = ["auto", "compute", "fp8", "int8", "quant", "fp8_compute", "mxfp8"]
# 后两个是 12G / 6G 显存层用的方案名（docs/guides/configs.md 的 VRAM 表），「默认参数」会把它们填进来
PROFILES = [
    "", "balanced", "low", "minimal", "speed", "auto",
    "ckpt-ring4-actoff-optstream-gradoff", "ckpt-ring2-actoff-optcpu-gradoff",
]
FORMATS = ["comfy", "hf", "lycoris", "merged", "diffusers"]
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
SIZE_RE = re.compile(r"^\d+[xX]\d+$")
ADAPTER_RE = re.compile(r"^(.*):([0-9]*\.?[0-9]+)$")

USE_CONFIG = "（使用配置）"
OPTIMIZERS = [
    USE_CONFIG, "adamw", "adamw16", "adamw8bit", "adamw8bit_kernel",
    "muon", "prodigy", "schedule_free",
]
BATCHINGS = [USE_CONFIG, "tokens", "tokens_ffd", "count"]
SAVE_FORMATS = [USE_CONFIG, "comfy", "hf", "both", "none"]

# 这些参数已有独立控件，高级参数表里不再重复
ADV_EXCLUDED = {
    "LR", "STEPS", "DIM", "ALPHA", "SAMPLE_EVERY", "SAMPLE_STEPS", "SAVE_EVERY", "KEEP_LAST",
    "SAVE_FORMAT", "RESUME", "INIT_FROM", "MEMORY_PROFILE",
    "OPTIMIZER", "BETAS", "WEIGHT_DECAY", "GRAD_ACC",
    "BATCHING", "MAX_TOKENS", "BATCH_SIZE",
    "PRESET", "TRAIN_TEXT_REFINER", "SEED", "FLIP", "TEXT_DROP",
    "DORA", "SAMPLE_CFG", "SAMPLE_SHIFT", "SAMPLE_SIZE", "SAMPLE_NEGATIVE",
    "BASE_PRECISION",
}
ADV_COLUMNS = ["分组", "参数", "默认值", "当前值"]
ALL_GROUPS = "全部"

# 高级参数表的中文对照：参数名显示为「小写英文（中文）」，上游新增参数缺对照时只显示小写英文。
KNOB_ZH = {
    # MODEL
    "WEIGHTS": "权重目录",
    "VARIANT": "模型变体（base/sft）",
    "ARCH_OVERRIDES": "架构覆盖",
    "TRANSFORMER": "DiT 权重文件",
    "TEXT_ENCODER": "文本编码器",
    "TEXT_DEVICE": "文本编码设备",
    "TEXT_ENCODE": "文本编码模式",
    "VAE": "VAE 权重",
    "ENCODE_DEVICES": "编码设备",
    "ENCODE_DEPTH": "编码层深度",
    "ENCODE_CHUNK": "编码分块大小",
    "VAE_ENCODE": "VAE 编码模式",
    "VAE_DTYPE": "VAE 精度",
    "TRAIN_TEXT_REFINER": "训练文本精炼器",
    # DATA
    "DATASETS": "数据集列表",
    "RESOLUTION_MODE": "分辨率模式",
    "TARGET_AREA": "目标像素面积",
    "SIZE_STEP": "尺寸步进",
    "ASPECT_RANGE": "宽高比范围",
    "UPSCALE": "放大方式",
    "BATCHING": "组批方式",
    "MAX_TOKENS": "每步 token 预算",
    "OVERLONG": "超长处理",
    "BATCH_SIZE": "批大小",
    "MAX_SAMPLES": "最大样本数",
    "TOKEN_BUDGET": "token 预算",
    "CAPTION": "字幕配置",
    "TEXT_DROP": "空提示词丢弃概率",
    "LATENT_CACHE": "潜变量缓存",
    "TEXT_CACHE": "文本缓存",
    "CACHE_DIR": "缓存目录",
    "CACHE_DTYPE": "缓存精度",
    "CAPTION_VARIANTS": "字幕变体",
    "FLIP": "随机翻转",
    "CROP": "裁剪方式",
    "PLANNER_KWARGS": "规划器参数",
    "LATENT_ENCODER_ID": "潜变量编码器 ID",
    "LATENT_DRAW": "潜变量抽样",
    "TEXT_ENCODER_ID": "文本编码器 ID",
    "BACKGROUND": "背景色",
    "RESAMPLE": "重采样",
    "TEXT_CHARS_PER_TOKEN": "每 token 字符数",
    "TEXT_OVERHEAD_TOKENS": "文本额外 token",
    "MAX_TEXT_TOKENS": "文本最大 token",
    "PREFETCH": "预取数量",
    "PIN_MEMORY": "锁页内存",
    "NUM_WORKERS": "数据线程数",
    "DATA_RESCAN": "数据重扫描",
    "DATA_SCAN_WORKERS": "扫描线程数",
    "DATA_WAIT": "数据等待",
    "DATA_BALANCE": "数据均衡",
    "SEED": "随机种子",
    # ADAPTER
    "ALGO": "微调算法",
    "PRESET": "预设",
    "DIM": "秩维度",
    "ALPHA": "缩放 alpha",
    "ALGO_KWARGS": "算法参数",
    "DORA": "DoRA 开关",
    "DORA_DETACH": "DoRA 分离",
    "DROPOUT": "丢弃率",
    "ADAPTER_MODE": "适配器模式",
    "LORAPLUS_RATIO": "LoRA+ 比例",
    "TRAIN_NORMS": "训练归一化",
    # OBJECTIVE
    "TIMESTEP": "时间步采样",
    "TIMESTEP_KWARGS": "时间步参数",
    "LOSS": "损失函数",
    "LOSS_KWARGS": "损失参数",
    "WEIGHTING": "损失加权",
    "STREAM_LOSS": "流式损失",
    "CONCENTRATION_LOSS": "集中损失",
    "STREAM_LOSS_PROBE": "流式损失探测",
    "HARD_WEIGHT": "硬样本权重",
    "TEACHER": "教师模型",
    "DISTILL_WEIGHT": "蒸馏权重",
    "DISTILL_WEIGHTING": "蒸馏加权",
    "TEACHER_PRECISION": "教师精度",
    "TEACHER_STREAM": "教师流式",
    # OPTIM
    "OPTIMIZER": "优化器",
    "OPTIMIZER_KWARGS": "优化器参数",
    "LR": "学习率",
    "BETAS": "动量参数",
    "EPS": "数值稳定项 eps",
    "WEIGHT_DECAY": "权重衰减",
    "WD_RULES": "衰减规则",
    "WD_TARGET": "衰减目标",
    "OUTLIER_DECAY": "离群衰减",
    "SCHEDULE": "学习率调度",
    "GRAD_CLIP": "梯度裁剪",
    "STEP_SYNC": "步同步",
    "EMA": "指数滑动平均",
    # PRECISION
    "PRECISION": "训练精度",
    "KEEP_FP32": "保持 fp32 参数",
    "FP16_FIX": "fp16 修正",
    "FP16_FIX_KWARGS": "fp16 修正参数",
    # MEMORY
    "MEMORY_PROFILE": "显存方案",
    "MEMORY_AUTO_FORCE": "强制自动显存",
    "STEP_RELEASE": "步后释放",
    "CHECKPOINT": "梯度检查点",
    "STREAM": "流式加载",
    "STREAM_RESIDENT": "常驻显存",
    "PINNED": "锁页内存",
    "ACT_OFFLOAD": "激活卸载",
    "OPTIM_STATE": "优化器状态",
    "GRAD_OFFLOAD": "梯度卸载",
    "FUSED_STEP": "融合参数更新",
    "BASE_PRECISION": "基础精度",
    "FP8_RECIPE": "fp8 方案",
    "FP8_DGRAD": "fp8 梯度",
    "INT8_COMPUTE": "int8 计算",
    "INT8_DGRAD": "int8 梯度",
    "MEMORY_OVERRIDES": "显存覆盖",
    # PARALLEL
    "PARALLEL": "并行模式",
    "DIST_BACKEND": "分布式后端",
    "DEVICES": "使用设备",
    "PIPELINE_SCHEDULE": "流水线调度",
    "PIPELINE_SPLIT": "流水线切分",
    "MICROBATCHES": "微批次数",
    "FSDP_REDUCE": "FSDP 归约精度",
    "FSDP_RESHARD": "FSDP 重分片",
    "DDP_BACKEND": "DDP 后端",
    "DDP_REDUCE_DTYPE": "DDP 归约精度",
    "DDP_BUCKET_MB": "DDP 桶大小（MB）",
    "DIST_TIMEOUT": "通信超时",
    "DIST_GATE_TIMEOUT": "同步门超时",
    "DIST_BIND": "通信网卡/地址",
    # KERNELS
    "KERNELS": "算子实现",
    "TUNE": "自动调优",
    "RETUNE_STEPS": "重新调优步数",
    "COMPILE": "编译加速",
    # RUNTIME
    "DRIVER": "运行驱动",
    "STEPS": "训练步数",
    "GRAD_ACC": "梯度累积",
    "OUTPUT_DIR": "输出目录",
    "RUN_NAME": "运行名",
    # LOGGING
    "LOGGER": "日志后端",
    "PROJECT": "项目名",
    "LOG_EVERY": "日志间隔（步）",
    "METRICS_EVERY": "指标间隔（步）",
    "METRICS_LEVEL": "指标级别",
    "PROGRESS": "进度条",
    "NONFINITE_PATIENCE": "非有限值容忍步数",
    "TRACE_STEPS": "性能追踪步",
    "PROFILE_STEPS": "性能分析步",
    # SAMPLING
    "SAMPLE_PROMPTS": "训练内采样提示词",
    "SAMPLE_NEGATIVE": "采样负面词",
    "SAMPLE_EVERY": "每 N 步采样",
    "SAMPLE_STEPS": "采样步数",
    "SAMPLE_CFG": "采样引导强度",
    "SAMPLE_SHIFT": "采样 shift",
    "SAMPLE_SKIP_LAYERS": "采样跳过层",
    "SAMPLE_SIZE": "采样尺寸",
    "SAMPLE_SEEDS": "采样种子",
    "SAMPLE_BATCH": "采样批大小",
    "SAMPLE_COLUMNS": "采样拼图列数",
    "SAMPLE_AT_START": "第 0 步先采样",
    "VALIDATE_EVERY": "每 N 步验证",
    "VALIDATION": "验证配置",
    # CHECKPOINT / EXPORT
    "SAVE_EVERY": "每 N 步保存",
    "SAVE_MINUTES": "每 N 分钟保存",
    "KEEP_LAST": "保留最近 N 个",
    "FINAL_CHECKPOINT": "结束时保存 checkpoint",
    "RESUME": "恢复训练",
    "INIT_FROM": "初始权重",
    "SAVE_FORMAT": "保存格式",
    "SAVE_MERGED": "保存合并模型",
    "SAVE_FUSED_QKV": "融合 QKV 保存",
    "CHECKPOINT_EXPORT": "导出 checkpoint",
    "EXPORT_FORMATS": "导出格式",
}
