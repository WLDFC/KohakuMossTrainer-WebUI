"""配置页、高级参数表与参数方案的处理函数（不创建界面控件）。"""

from __future__ import annotations

import ast
import json
import pprint
import re
from pathlib import Path

import gradio as gr

import km
from ui_consts import (
    ADV_COLUMNS, ADV_EXCLUDED, ALGOS, ALL_GROUPS, BASE_PRECISIONS, BATCHINGS,
    CAPTION_TEMPLATES, DEFAULT_PRESET, DEFAULTS, KNOB_ZH, OPTIMIZERS, PRECISIONS,
    PRESET_KEYS, PROFILES, REPEAT_PREFIXES, RESOLUTION_MODES, SAVE_FORMATS, SOURCES,
    TRAIN_KEYS, TRAIN_KNOBS, TRAIN_TEXT_KEYS, UI_KEYS, UPSCALES, VRAMS,
)
from handlers_common import _busy, _extra_overrides, _resolve, _valid_name

def _knob_label(name: str) -> str:
    """参数名显示：小写英文（中文对照）；没有对照时只显示小写英文。"""
    zh = KNOB_ZH.get(name)
    return f"{name.lower()}（{zh}）" if zh else name.lower()


def _knob_key(cell) -> str:
    """从表格「参数」单元格还原原始大写参数名（供 --set 覆盖与配置存取使用）。"""
    text = str(cell or "").strip()
    for sep in ("（", "("):
        text = text.split(sep, 1)[0]
    return text.strip().upper()


# ======================= 高级参数表（全部 knobs） =======================
def _adv_meta() -> list[dict]:
    return [m for m in km.train_knob_meta() if m["name"] not in ADV_EXCLUDED]


def _adv_rows() -> list[dict]:
    return [
        {"分组": m["section"], "参数": _knob_label(m["name"]), "默认值": m["default_text"], "当前值": m["default_text"]}
        for m in _adv_meta()
    ]


def _adv_df(rows: list[dict]):
    import pandas as pd

    return pd.DataFrame(rows, columns=ADV_COLUMNS)


def adv_groups() -> list[str]:
    seen: list[str] = []
    for m in _adv_meta():
        if m["section"] not in seen:
            seen.append(m["section"])
    return [ALL_GROUPS, *seen]


def on_adv_filter(group, query, state):
    group = "" if group in (None, "", ALL_GROUPS) else group
    query = (query or "").strip().lower()
    rows = [
        row for row in (state or [])
        if (not group or row["分组"] == group)
        and (not query or query in str(row["参数"]).lower())
    ]
    return _adv_df(rows)


def on_adv_edit(df, state):
    """把表格里改过的「当前值」合并回完整状态（表格可能只显示筛选后的子集）。"""
    state = state or _adv_rows()
    if df is None:
        return state
    if hasattr(df, "to_dict"):
        incoming = df.to_dict("records")
    else:
        incoming = [dict(zip(ADV_COLUMNS, row)) for row in df]
    by_name = {row["参数"]: row for row in state}
    for row in incoming:
        name = str(row.get("参数", "")).strip()
        if name in by_name:
            value = row.get("当前值")
            by_name[name]["当前值"] = "" if value is None else str(value)
    return state


def on_adv_reset():
    rows = _adv_rows()
    return rows, _adv_df(rows), ALL_GROUPS


def _advanced_overrides(state) -> tuple[dict, list[str]]:
    """只收集与默认值不同的行，按类型转换成 Python 值。"""
    meta = {m["name"]: m for m in _adv_meta()}
    out: dict = {}
    errors: list[str] = []
    for row in state or []:
        name = _knob_key(row.get("参数"))
        if name not in meta:
            continue
        current = str(row.get("当前值", "")).strip()
        default = str(row.get("默认值", "")).strip()
        if not current or current == default:
            continue
        try:
            out[name] = km.convert_knob(meta[name]["kind"], current)
        except (ValueError, SyntaxError, TypeError) as exc:
            errors.append(f"{name}: {exc}")
    return out, errors


# ============================ 环境 / 配置 ============================
def on_doctor():
    for text, _ in km.stream(km.doctor_cmd(), tag="doctor"):
        yield text


def _dropout_rate(value, default: float, label: str) -> float:
    """0~1 之间的概率值：空值取默认，非法输入抛 ValueError。"""
    try:
        rate = float(value if value not in (None, "") else default)
    except (TypeError, ValueError):
        raise ValueError(f"{label} 需为 0~1 之间的数字") from None
    if not 0.0 <= rate <= 1.0:
        raise ValueError(f"{label} 需在 0~1 之间")
    return rate


def _caption_knobs(
    template: str, p_nl: float, shuffle: bool = True, keep_first: int = 0,
    tag_dropout: float = 0.1,
) -> dict:
    """按模板生成完整 CAPTION（各模板构造器只接受自己的键）。

    nl / mix 的自然语言分支带 keep（artist 前缀）和 fallback（没有 caption_nl 的图
    回退到 tags 模板），与 tags 模板共用同一套标签参数。
    """
    tags = {
        "template": "tags",
        "keep": ["artist"],
        "keep_first": int(keep_first or 0),
        "shuffle": bool(shuffle),
        "tag_dropout": _dropout_rate(tag_dropout, 0.1, "标签丢弃概率 tag_dropout"),
        "underscores": True,
        "unescape": True,
    }
    nl = {"template": "nl", "keep": ["artist"], "fallback": tags}
    if template == "nl":
        return nl
    if template == "mix":
        return {"template": "mix", "p_nl": float(p_nl or 0.5), "tags": tags, "nl": nl}
    return tags


def _validation_overlap_problem(data: str, val_data: str) -> str | None:
    """验证集目录不能与训练集目录相同或互相包含（folder 递归扫描会把对方一起扫进来）。"""
    val_text = str(val_data or "").strip()
    if not val_text:
        return None
    try:
        train = _resolve(data).resolve()
        val = _resolve(val_text).resolve()
    except OSError:
        return None
    if train == val:
        return "验证集目录不能与训练集目录相同"
    if train in val.parents:
        return "验证集目录不能在训练集目录内部（验证图会被训练集一起扫到）"
    if val in train.parents:
        return "训练集目录不能在验证集目录内部（训练图会被验证集一起扫到）"
    return None


def _validation_knobs(name: str, val_data, validate_every, txt_as) -> dict[str, str]:
    """验证集配置项：VALIDATION（只替换 datasets，保留用户改过的 sigmas/seed/batches）
    与 VALIDATE_EVERY。验证集固定用 folder 格式递归扫描；目录留空 = 不启用验证。

    非法输入抛 ValueError（由调用方决定报错还是静默跳过）。
    """
    every = int(validate_every or 0)
    if every < 0:
        raise ValueError("验证间隔需为 >= 0 的整数（0 = 关闭验证）")
    data = str(val_data or "").strip()
    found = km.config_knobs(km.config_paths(name)[0]).get("VALIDATION")
    old = dict(found[0]) if found and isinstance(found[0], dict) else {}
    if not data:
        if every > 0:
            raise ValueError("填了验证间隔，但验证集目录为空：请填写验证集目录，或把验证间隔改为 0")
        old.pop("datasets", None)
        return {
            "VALIDATION": pprint.pformat(old, width=88, sort_dicts=False),
            "VALIDATE_EVERY": "0",
        }
    root = _resolve(data)
    if not root.is_dir():
        raise ValueError(f"验证集目录不存在：{data}")
    if not km.dataset_images(root, "folder"):
        raise ValueError(f"验证集目录里没有图片：{data}")
    old["datasets"] = [{"source": "folder", "path": root.as_posix(), "txt_as": txt_as or "tags"}]
    return {
        "VALIDATION": pprint.pformat(old, width=88, sort_dicts=False),
        "VALIDATE_EVERY": str(every),
    }


def _parse_aspect(aspect) -> tuple[float, float] | None:
    """界面的宽高比范围：留空 = 不限制（返回 None）；否则解析成 (最小, 最大)，非法时抛 ValueError。"""
    text = str(aspect or "").strip()
    if not text:
        return None
    try:
        value = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        raise ValueError("宽高比范围格式应为 (最小, 最大)，例如 (0.33, 3.0)；留空 = 不限制") from None
    if not (
        isinstance(value, (tuple, list)) and len(value) == 2
        and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in value)
    ):
        raise ValueError("宽高比范围格式应为 (最小, 最大)，例如 (0.33, 3.0)；留空 = 不限制")
    lo, hi = float(value[0]), float(value[1])
    if not (0 < lo <= hi):
        raise ValueError("宽高比范围需满足 0 < 最小 <= 最大；留空 = 不限制")
    return lo, hi


def _adapter_knobs(preset, train_text_refiner, dora=False) -> dict[str, str]:
    """适配器挂载范围：PRESET（留空回落默认 attn-mlp）、是否训练 text-refiner 块、DoRA 开关。"""
    text = str(preset or "").strip() or "attn-mlp"
    return {
        "PRESET": repr(text),
        "TRAIN_TEXT_REFINER": repr(bool(train_text_refiner)),
        "DORA": repr(bool(dora)),
    }


def _seed_flip_knobs(seed, flip) -> dict[str, str]:
    """数据/训练随机种子与水平翻转增强。"""
    try:
        value = int(seed if seed not in (None, "") else 0)
    except (TypeError, ValueError):
        raise ValueError("随机种子 seed 需为整数") from None
    return {"SEED": str(value), "FLIP": repr(bool(flip))}


def _text_drop_knob(text_drop) -> dict[str, str]:
    """空提示词丢弃概率（TEXT_DROP）：0~1 之间的小数，训练时按该概率把字幕当空串。"""
    return {"TEXT_DROP": repr(_dropout_rate(text_drop, 0.1, "空提示词丢弃概率 text_drop"))}


def _parse_sample_size(size) -> tuple[int, int]:
    """训练内采样尺寸：支持 (高, 宽) 元组写法或 高x宽，必须是 16 的正整数倍。"""
    if isinstance(size, (tuple, list)) and len(size) == 2:
        raw: list = list(size)
    else:
        text = str(size or "").strip()
        if not text:
            return 1024, 1024
        try:
            value = ast.literal_eval(text)
        except (ValueError, SyntaxError):
            value = None
        if isinstance(value, (tuple, list)) and len(value) == 2:
            raw = list(value)
        else:
            match = re.match(r"^\s*(\d+)\s*[xX×]\s*(\d+)\s*$", text)
            if not match:
                raise ValueError(
                    "训练内采样尺寸 sample_size 格式应为 (高, 宽) 或 高x宽，例如 (1024, 1024)"
                ) from None
            raw = [match.group(1), match.group(2)]
    try:
        h, w = int(raw[0]), int(raw[1])
    except (TypeError, ValueError):
        raise ValueError("训练内采样尺寸 sample_size 需为整数") from None
    if h <= 0 or w <= 0 or h % 16 or w % 16:
        raise ValueError("训练内采样尺寸 sample_size 需为 16 的正整数倍")
    return h, w


def _sample_size_text(value) -> str:
    """从配置里的 SAMPLE_SIZE 还原界面文本；缺失或非法时回落 (1024, 1024)。"""
    try:
        h, w = _parse_sample_size(value)
    except ValueError:
        h = w = 1024
    return f"({h}, {w})"


def _base_precision_knob(base_precision) -> dict[str, str]:
    """冻结底模精度（BASE_PRECISION）：auto 按权重文件自身精度，其余按选项写入。"""
    value = str(base_precision or "auto")
    if value not in BASE_PRECISIONS:
        value = "auto"
    return {"BASE_PRECISION": repr(value)}


def _sample_knobs(
    sample_cfg, sample_negative, sample_shift=5.0, sample_size="(1024, 1024)",
) -> dict[str, str]:
    """训练内采样的引导强度、时间步偏移、尺寸与负面词
    （SAMPLE_CFG / SAMPLE_SHIFT / SAMPLE_SIZE / SAMPLE_NEGATIVE）。"""
    try:
        cfg = float(sample_cfg if sample_cfg not in (None, "") else 3.0)
    except (TypeError, ValueError):
        raise ValueError("训练内采样引导强度 sample_cfg 需为数字") from None
    if cfg < 0:
        raise ValueError("训练内采样引导强度 sample_cfg 需 >= 0")
    try:
        shift = float(sample_shift if sample_shift not in (None, "") else 5.0)
    except (TypeError, ValueError):
        raise ValueError("训练内采样偏移 sample_shift 需为数字") from None
    if shift <= 0:
        raise ValueError("训练内采样偏移 sample_shift 需 > 0")
    h, w = _parse_sample_size(sample_size)
    return {
        "SAMPLE_CFG": repr(cfg),
        "SAMPLE_SHIFT": repr(shift),
        "SAMPLE_SIZE": f"({h}, {w})",
        "SAMPLE_NEGATIVE": repr(str(sample_negative or "")),
    }


def _resolution_knobs(mode, side, aspect, upscale) -> dict[str, str]:
    """分辨率 / 分桶相关的数据配置项，值写成 Python 字面量源码（由 km.patch_data_config 写入）。

    aspect 留空 = 不限制宽高比（写 km.NO_ASPECT_LIMIT 的宽区间，实际不裁剪）。
    """
    side = int(side or 1024)
    if side < 64:
        raise ValueError("分辨率边长至少 64 像素")
    lo, hi = _parse_aspect(aspect) or km.NO_ASPECT_LIMIT
    return {
        "RESOLUTION_MODE": repr(mode or "resize"),
        "TARGET_AREA": repr(side * side),
        "ASPECT_RANGE": f"({lo!r}, {hi!r})",
        "UPSCALE": repr(upscale or "never"),
    }


def _dataset_updates(source, txt_as, repeat_prefix, include_root, artist) -> dict:
    """只写该数据源支持的字段，避免把 kohya 参数塞给 jsonl 等源。"""
    if source == "kohya":
        return {
            "txt_as": txt_as,
            "repeat_prefix": repeat_prefix,
            "include_root": bool(include_root),
            "artist_from_folder": (artist or "").strip() or None,
        }
    if source == "folder":
        return {"txt_as": txt_as}
    return {}


# 由配置页统一管理的 DATASETS 条目字段；其余字段（weight、caption、root、image_col…）原样保留
_ENTRY_OWNED_KEYS = (
    "source", "path", "txt_as", "repeat_prefix", "include_root", "artist_from_folder",
)
# 换数据源时仍通用的数据集级字段（数据源本身看不到它们，见 docs/concepts/data.md）
_ENTRY_SHARED_KEYS = ("weight", "caption", "loss_weight", "catalog", "import_to")


def _dataset_entry(source, data, txt_as, repeat_prefix, include_root, artist, old=None) -> dict:
    """按界面字段构造 DATASETS 第 0 条，供自动写入配置时整条替换。

    同一数据源保留旧条目里额外字段（如 weight、hash_content、root）；切换数据源时
    只保留通用的数据集级字段，避免把 kohya / jsonl 的专属参数带给新数据源。
    """
    old = old if isinstance(old, dict) else {}
    entry: dict = {"source": source, "path": _resolve(data).as_posix()}
    same_source = old.get("source") == source
    for key, value in old.items():
        if key in _ENTRY_OWNED_KEYS:
            continue
        if same_source or key in _ENTRY_SHARED_KEYS:
            entry[key] = value
    if source == "kohya":
        entry.update({
            "repeat_prefix": repeat_prefix,
            "artist_from_folder": (artist or "").strip() or None,
            "txt_as": txt_as,
            "include_root": bool(include_root),
        })
    elif source == "folder":
        entry["txt_as"] = txt_as
    return entry


def _steps_knob(steps) -> dict[str, str]:
    """steps 的配置写法：>0 用界面值；0 表示预设值（base_lora.py 的 STEPS）。"""
    value = int(steps or 0)
    if value <= 0:
        base = km.REPO / "configs" / "moss" / "_base" / "base_lora.py"
        found = km.config_knobs(base).get("STEPS")
        value = int(found[0]) if found else 4000
    return {"STEPS": str(value)}


def _ui_state(values) -> dict:
    """界面字段（配置页 + 训练页常用参数），顺序与 PRESET_KEYS 一致。"""
    return {key: value for key, value in zip(PRESET_KEYS, values)}


def _adv_values(table) -> dict:
    """高级参数表的「当前值」（表中就是全部可调训练参数；支持 State 行列表或表格）。"""
    if table is None:
        return {}
    if hasattr(table, "to_dict"):
        if getattr(table, "empty", True):
            return {}
        rows = table.to_dict("records")
    elif isinstance(table, list):
        rows = table
    else:
        return {}
    out = {}
    for row in rows:
        name = _knob_key(row.get("参数"))
        if name:
            out[name] = str(row.get("当前值", "")).strip()
    return out


def _ui_text(state: dict, adv: dict | None = None) -> str:
    """参数预览：每行 `key = value`；训练页常用参数、高级参数各有一行分组标题。"""
    lines = []
    for keys, title in (
        (UI_KEYS, None),
        (TRAIN_KEYS, "# ---- 训练页常用参数（空 = 沿用配置文件） ----"),
    ):
        if title:
            lines += ["", title]
        for key in keys:
            value = state.get(key)
            if isinstance(value, str):
                value = json.dumps(value, ensure_ascii=False)
            lines.append(f"{key} = {value}")
    if adv:
        lines += ["", "# ---- 高级参数（训练脚本） ----"]
        lines += [f"{key} = {value}" for key, value in adv.items()]
    return "\n".join(lines)


def on_ui_preview(*values) -> str:
    state = _ui_state(values[:-1])
    return _ui_text(state, _adv_values(values[-1]))


def _preset_names() -> list[str]:
    """方案下拉框的全部选项：「默认参数」在首位，后面是已保存方案。"""
    return [DEFAULT_PRESET, *km.ui_settings_names()]


def _preset_update(selected):
    """方案下拉框的更新：刷新选项，并选中 selected。"""
    return gr.update(choices=_preset_names(), value=selected)


def on_preset_refresh(choice):
    """点「读取参数」时先刷新方案列表（页面打开后新存的文件也能选到）。
    选中的文件已经被删掉就清空选择，不换成别的方案。"""
    names = _preset_names()
    return gr.update(choices=names, value=choice if choice in names else None)


def on_preset_init(run_name):
    """页面加载：默认选中与当前运行名同名的已保存方案，没有就选「默认参数」。"""
    name = km.ui_settings_name(run_name)
    selected = name if km.ui_settings_path(name).exists() else DEFAULT_PRESET
    return _preset_update(selected)


def on_save_ui(*values):
    """把当前界面存成 configs/user/<运行名>_ui.json，并让方案下拉框选中新存的这一套。"""
    state = _ui_state(values[:-1])
    state.update(_adv_values(values[-1]))
    name = km.ui_settings_name(state.get("run_name"))
    path = km.save_ui_settings(name, state)
    gr.Info(f"已保存参数：{path}（方案「{name}」，可用「读取参数」载回）")
    return _preset_update(name)


def _train_defaults(state: dict) -> tuple[dict, str]:
    """「默认参数」给训练页常用参数控件的值 = 训练配置给这些参数的值（km.train_config_knobs），
    所以填入后训练的效果和留空时一样，只是把数字摆出来看。文本框填源码写法（1e-4、(0.9, 0.95)），
    数字框填整数；下拉框只接受选项列表里的值，其余留空。返回 (值, 来源说明)。"""
    algo = str(state.get("algo") or "lora")
    vram = str(state.get("vram") or "auto")
    knobs, source = km.train_config_knobs(str(state.get("run_name") or "").strip(), algo, vram)
    choices = {
        "memory_profile": PROFILES, "optimizer": OPTIMIZERS, "batching": BATCHINGS,
        "save_format": SAVE_FORMATS,
    }
    out = {key: DEFAULTS.get(key) for key in TRAIN_KEYS}
    for key, name in TRAIN_KNOBS.items():
        if name not in knobs:
            continue
        value, text = knobs[name]
        if key == "warmup":
            # SCHEDULE 是 dict，训练页只暴露 warmup 一个字段
            out[key] = value.get("warmup") if isinstance(value, dict) else None
        elif key in choices:
            out[key] = value if value in choices[key] else DEFAULTS[key]
        else:
            out[key] = text if key in TRAIN_TEXT_KEYS else value
    label = "auto" if vram == "auto" else f"{vram} GiB"
    return out, f"{source}（{algo}，显存 {label}）"


def _default_status(values: dict, source: str) -> str:
    """读取「默认参数」后的状态提示；取不到值的项在这里说明是沿用配置。"""
    names = {"memory_profile": "显存方案", "max_tokens": "每步 token 预算"}
    blank = [names[key] for key in names if values.get(key) in (None, "")]
    text = f"已读取「默认参数」：训练页 {len(TRAIN_KEYS)} 项按{source}填入，高级参数表已复位，配置页没有改动。"
    if blank:
        text += f"{'、'.join(blank)}留空 = 沿用配置。"
    return text + "改了算法或显存后再读取一次。"


def _loaded_status(label: str, data: dict) -> str:
    n_cfg = sum(key in data for key in UI_KEYS)
    n_train = sum(key in data for key in TRAIN_KEYS)
    if not (n_cfg or n_train):
        return "文件里没有可用的参数。"
    text = f"已读取「{label}」：{n_cfg} 项配置页参数"
    if n_train:
        text += f" + {n_train} 项训练页常用参数"
    else:
        text += "（文件是旧版保存的，不含训练页常用参数，这些项保持不变）"
    return text + "，高级参数表已同步。"


def _sanitize_loaded_data(data: dict) -> dict:
    """过滤旧方案里的非法数字：dim/alpha 为 0 或负数会直接让训练报错（Gradio 空数字框显示为 0），
    读取时忽略它们，界面保持当前值/默认值（dim 32、alpha 32.0）。"""
    cleaned = dict(data)
    for key in ("dim", "alpha"):
        if key not in cleaned:
            continue
        raw = cleaned[key]
        try:
            invalid = raw in (None, "") or float(raw) <= 0
        except (TypeError, ValueError):
            invalid = True
        if invalid:
            cleaned.pop(key)
    return cleaned


def _apply_ui(data: dict, current: dict | None = None, status: str = ""):
    """把一套方案填回界面。方案里没有的界面字段保持原值；高级参数表先回到默认值，
    再套用方案里的参数。current 是界面当前的值，只用来拼参数预览；status 是弹窗提示文字。"""
    data = _sanitize_loaded_data(data)
    if status:
        gr.Info(status)
    updates = [gr.update(value=data[key]) if key in data else gr.update() for key in PRESET_KEYS]
    rows = _adv_rows()
    for row in rows:
        name = _knob_key(row["参数"])
        if name in data and str(data[name]).strip():
            row["当前值"] = str(data[name])
    adv = {_knob_key(row["参数"]): row["当前值"] for row in rows}
    shown = {**(current or {}), **{key: data[key] for key in PRESET_KEYS if key in data}}
    return updates + [_adv_df(rows), rows, _ui_text(shown, adv)]


def _empty_apply(status: str):
    if status:
        gr.Info(status)
    return [gr.update() for _ in PRESET_KEYS] + [
        gr.update(), gr.update(), gr.update(),
    ]


_VRAM_LAYER_RE = re.compile(r"^vram_(\d+)g(_full)?$")
_PRECISION_LAYER_RE = re.compile(r"^precision_(bf16|fp16)$")


def _layer_from_config(source: str, group: str) -> str:
    """已生成配置里某个预设层组的文件名（不含 .py）：algo / data / vram / precision。"""
    for match in re.finditer(r'use_config\(\s*"([^"]+)"\s*\)', source):
        target = Path(match.group(1))
        if group in target.parts:
            return target.stem
    return ""


def _tag_dropout_from(value) -> float:
    """从配置里取 tag_dropout，缺失或非法时回落 0.1。"""
    try:
        rate = float(0.1 if value is None else value)
    except (TypeError, ValueError):
        rate = 0.1
    return rate if 0.0 <= rate <= 1.0 else 0.1


def _ui_caption_knobs(caption) -> tuple[str, float, bool, int, float]:
    """从 CAPTION 配置反推界面的 模板 / p_nl / shuffle / keep_first / tag_dropout。"""
    caption = caption if isinstance(caption, dict) else {}
    template = caption.get("template", "tags")
    if template == "nl":
        fallback = caption.get("fallback") if isinstance(caption.get("fallback"), dict) else {}
        return (
            "nl", 0.5, bool(fallback.get("shuffle", True)),
            int(fallback.get("keep_first", 0) or 0), _tag_dropout_from(fallback.get("tag_dropout")),
        )
    if template == "mix":
        tags = caption.get("tags") if isinstance(caption.get("tags"), dict) else {}
        nl = caption.get("nl") if isinstance(caption.get("nl"), dict) else {}
        fallback = nl.get("fallback") if isinstance(nl.get("fallback"), dict) else {}
        return (
            "mix",
            float(caption.get("p_nl", 0.5)),
            bool(tags.get("shuffle", fallback.get("shuffle", True))),
            int(tags.get("keep_first", fallback.get("keep_first", 0)) or 0),
            _tag_dropout_from(tags.get("tag_dropout", fallback.get("tag_dropout"))),
        )
    return (
        "tags",
        0.5,
        bool(caption.get("shuffle", True)),
        int(caption.get("keep_first", 0) or 0),
        _tag_dropout_from(caption.get("tag_dropout")),
    )


def _ui_from_config(path) -> dict:
    """没有 `_ui.json` 缓存时，从已生成的训练配置反推配置页参数。"""
    knobs = km.config_knobs(path)

    def val(name, default=None):
        item = knobs.get(name)
        return item[0] if item else default

    try:
        source_text = Path(path).read_text(encoding="utf-8")
    except OSError:
        source_text = ""
    datasets = val("DATASETS")
    entry = (
        datasets[0]
        if isinstance(datasets, list) and datasets and isinstance(datasets[0], dict)
        else {}
    )
    caption_template, p_nl, shuffle, keep_first, tag_dropout = _ui_caption_knobs(val("CAPTION"))
    area = val("TARGET_AREA")
    try:
        side = int(round(float(area) ** 0.5)) if area else 1024
    except (TypeError, ValueError):
        side = 1024
    aspect = val("ASPECT_RANGE")
    aspect_text = ""
    if isinstance(aspect, (tuple, list)) and len(aspect) == 2:
        try:
            pair = (float(aspect[0]), float(aspect[1]))
        except (TypeError, ValueError):
            pair = None
        # 配置里写的是「不限制」的宽区间时，界面上还原成留空
        if pair is not None and pair != km.NO_ASPECT_LIMIT:
            aspect_text = repr(pair)
    prompts = val("SAMPLE_PROMPTS")
    prompt_text = (
        prompts[0]
        if isinstance(prompts, (list, tuple)) and len(prompts) == 1 and isinstance(prompts[0], str)
        else ""
    )
    validation = val("VALIDATION")
    val_entry = {}
    if isinstance(validation, dict):
        val_datasets = validation.get("datasets")
        if (
            isinstance(val_datasets, (list, tuple)) and val_datasets
            and isinstance(val_datasets[0], dict)
        ):
            val_entry = val_datasets[0]
    try:
        validate_every = int(val("VALIDATE_EVERY", 0) or 0)
    except (TypeError, ValueError):
        validate_every = 0
    try:
        seed = int(val("SEED", 0) or 0)
    except (TypeError, ValueError):
        seed = 0
    try:
        text_drop = float(val("TEXT_DROP", 0.1))
    except (TypeError, ValueError):
        text_drop = 0.1
    if not 0.0 <= text_drop <= 1.0:
        text_drop = 0.1
    try:
        sample_cfg = float(val("SAMPLE_CFG", 3.0))
    except (TypeError, ValueError):
        sample_cfg = 3.0
    if sample_cfg < 0:
        sample_cfg = 3.0
    try:
        sample_shift = float(val("SAMPLE_SHIFT", 5.0))
    except (TypeError, ValueError):
        sample_shift = 5.0
    if sample_shift <= 0:
        sample_shift = 5.0
    sample_size = _sample_size_text(val("SAMPLE_SIZE", (1024, 1024)))
    sample_negative = str(val("SAMPLE_NEGATIVE", "") or "")
    base_precision = str(val("BASE_PRECISION") or "auto")
    if base_precision not in BASE_PRECISIONS:
        base_precision = "auto"
    vram_layer = _layer_from_config(source_text, "vram")
    vram_match = _VRAM_LAYER_RE.match(vram_layer) if vram_layer else None
    vram = str(int(vram_match.group(1))) if vram_match else "auto"
    prec_layer = _layer_from_config(source_text, "precision")
    prec_match = _PRECISION_LAYER_RE.match(prec_layer) if prec_layer else None
    precision = prec_match.group(1) if prec_match else "auto"
    algo = str(val("ALGO") or "")
    if not algo:
        algo_layer = _layer_from_config(source_text, "algo")
        algo = algo_layer[len("algo_"):] if algo_layer.startswith("algo_") else "lora"
    if algo not in ALGOS:
        algo = "lora"
    source = str(entry.get("source", "kohya") or "kohya")
    if source not in SOURCES:
        source = "kohya"
    if caption_template not in CAPTION_TEMPLATES:
        caption_template = "tags"
    if vram not in VRAMS:
        vram = "auto"
    if precision not in PRECISIONS:
        precision = "auto"
    resolution_mode = str(val("RESOLUTION_MODE", "resize") or "resize")
    if resolution_mode not in RESOLUTION_MODES:
        resolution_mode = "resize"
    upscale = str(val("UPSCALE", "never") or "never")
    if upscale not in UPSCALES:
        upscale = "never"
    repeat_prefix = str(entry.get("repeat_prefix", "first") or "first")
    if repeat_prefix not in REPEAT_PREFIXES:
        repeat_prefix = "first"
    txt_as = str(entry.get("txt_as", "tags") or "tags")
    if txt_as not in ("tags", "nl"):
        txt_as = "tags"
    return {
        "model": str(val("WEIGHTS", "") or ""),
        "text_encoder": str(val("TEXT_ENCODER", "") or ""),
        "vae": str(val("VAE", "") or ""),
        "dataset": str(entry.get("path", "") or ""),
        "val_dataset": str(val_entry.get("path", "") or ""),
        "algo": algo,
        "preset": str(val("PRESET", "attn-mlp") or "attn-mlp"),
        "train_text_refiner": bool(val("TRAIN_TEXT_REFINER", False)),
        "dora": bool(val("DORA", False)),
        "source": source,
        "steps": int(val("STEPS", 0) or 0),
        "seed": max(seed, 0),
        "vram": vram,
        "precision": precision,
        "base_precision": base_precision,
        "prompt": prompt_text,
        "sample_cfg": sample_cfg,
        "sample_shift": sample_shift,
        "sample_size": sample_size,
        "sample_negative": sample_negative,
        "txt_as": txt_as,
        "caption": caption_template,
        "p_nl": p_nl,
        "text_drop": text_drop,
        "tag_dropout": tag_dropout,
        "repeat_prefix": repeat_prefix,
        "include_root": bool(entry.get("include_root", False)),
        "artist_from_folder": entry.get("artist_from_folder") or "",
        "shuffle": shuffle,
        "keep_first": keep_first,
        "flip": bool(val("FLIP", False)),
        "validate_every": max(validate_every, 0),
        "resolution_mode": resolution_mode,
        "resolution": side,
        "aspect_range": aspect_text,
        "upscale": upscale,
    }


def on_startup(*values):
    """页面启动：优先自动载入同名已保存方案（configs/user/<run>_ui.json）；没有缓存时
    从已生成的配置反推配置页参数；两者都没有就保持默认界面。
    """
    state = _ui_state(values)
    name = km.ui_settings_name(state.get("run_name"))
    path = km.ui_settings_path(name)
    selected = name if path.exists() else DEFAULT_PRESET
    if selected != DEFAULT_PRESET:
        data, err = km.load_ui_settings(str(path))
        if err is None and data:
            data = _sanitize_loaded_data(data)
            updates = [
                gr.update(value=data[key]) if key in data else gr.update()
                for key in PRESET_KEYS
            ]
            rows = _adv_rows()
            for row in rows:
                key = _knob_key(row["参数"])
                if key in data and str(data[key]).strip():
                    row["当前值"] = str(data[key])
            adv = {_knob_key(row["参数"]): row["当前值"] for row in rows}
            shown = {**state, **{key: data[key] for key in PRESET_KEYS if key in data}}
            return updates + [
                _adv_df(rows), rows, _ui_text(shown, adv), _preset_update(selected),
            ]
    rows = _adv_rows()
    adv = {_knob_key(row["参数"]): row["当前值"] for row in rows}
    train_path = km.config_paths(name)[0] if name else None
    if train_path is not None and train_path.is_file():
        values_from_config = _ui_from_config(train_path)
        updates = [
            gr.update(value=values_from_config[key]) if key in values_from_config else gr.update()
            for key in PRESET_KEYS
        ]
        shown = {**state, **values_from_config}
        return updates + [
            _adv_df(rows), rows, _ui_text(shown, adv), _preset_update(DEFAULT_PRESET),
        ]
    return [gr.update() for _ in PRESET_KEYS] + [
        _adv_df(rows), rows, _ui_text(state, adv), _preset_update(selected),
    ]


def on_load_ui(choice, *values):
    """读取「参数方案」里选中的那一套：内置的「默认参数」，或 configs/user 里已保存的方案。"""
    if choice in (None, ""):
        return _empty_apply("请先在「参数方案」里选择要读取的参数。")
    current = _ui_state(values)
    if choice == DEFAULT_PRESET:
        defaults, source = _train_defaults(current)
        return _apply_ui(defaults, current, _default_status(defaults, source))
    path = km.ui_settings_path(choice)
    if not path.exists():
        return _empty_apply(f"没有可读取的参数文件：{path.name}")
    data, err = km.load_ui_settings(str(path))
    if err:
        return _empty_apply(err)
    return _apply_ui(data, current, _loaded_status(choice, data))


def on_import_ui(path, *values):
    if not path:
        return _empty_apply("未选择文件。")
    data, err = km.load_ui_settings(path)
    if err:
        return _empty_apply(err)
    return _apply_ui(data, _ui_state(values), _loaded_status(Path(path).name, data))


def on_export_ui(*values):
    state = _ui_state(values[:-1])
    state.update(_adv_values(values[-1]))
    name = km.ui_settings_name(state.get("run_name"))
    path = km.save_ui_settings(name, state)
    # 导出文件和「保存参数」是同一个文件，所以方案下拉框也要跟着刷新
    gr.Info(f"已生成导出文件：{path}")
    return gr.update(value=path, visible=True), _preset_update(name)


def on_generate(
    name, weights, data, source, algo, steps, prompt, vram, precision,
    txt_as, caption_template, p_nl, repeat_prefix, include_root, artist,
    shuffle, keep_first, res_mode, res_side, aspect, upscale, text_encoder, vae,
    val_data="", validate_every=0, preset="attn-mlp", train_text_refiner=False,
    seed=0, flip=False, text_drop=0.1, tag_dropout=0.1, dora=False,
    sample_cfg=3.0, sample_negative="", sample_shift=5.0,
    sample_size="(1024, 1024)", base_precision="auto",
):
    if _busy("config"):
        yield gr.update()
        return
    problem = km.guard("config")
    if problem:
        yield problem
        return
    err = _valid_name(name)
    if err:
        yield err
        return
    if not weights.strip() or not _resolve(weights).exists():
        yield f"model 路径不存在：{weights}（ComfyUI models 目录、HF 模型目录，或单个 DiT 权重文件）"
        return
    if not data.strip() or not _resolve(data).exists():
        yield f"数据集路径不存在：{data}"
        return
    overlap = _validation_overlap_problem(data, val_data)
    if overlap:
        yield overlap
        return
    try:
        val_knobs = _validation_knobs(name.strip(), val_data, validate_every, txt_as)
    except ValueError as exc:
        yield str(exc)
        return
    # 「model」是单个 DiT 文件：文件里只有 DiT，文本编码器和 VAE 必须另外给。
    # 上游生成器不收单个文件（命令行没有 TEXT_ENCODER / VAE 开关），所以先用占位路径
    # 让它写出配置，生成后再把三个真实路径写进去（patch_single_file）。
    single = _resolve(weights).is_file()
    components: dict = {}
    if single:
        if not (text_encoder or "").strip() or not (vae or "").strip():
            yield (
                "「model」填的是单个 DiT 权重文件，必须同时填写 text_encoder 和 vae 才能生成配置"
                "（单个文件里只有 DiT，另外两项要单独指定，见这两个参数旁的 ?）。"
            )
            return
        try:
            components = _extra_overrides(text_encoder, vae)  # 顺带检查两个路径存在
        except ValueError as exc:
            yield f"{exc}（model 是单个文件时 text_encoder 和 vae 必填）"
            return
    try:
        res_knobs = _resolution_knobs(res_mode, res_side, aspect, upscale)
        caption_knobs = _caption_knobs(caption_template, p_nl, shuffle, keep_first, tag_dropout)
        extra_knobs = {
            **_adapter_knobs(preset, train_text_refiner, dora),
            **_seed_flip_knobs(seed, flip),
            **_text_drop_knob(text_drop),
            **_base_precision_knob(base_precision),
            **_sample_knobs(sample_cfg, sample_negative, sample_shift, sample_size),
        }
    except ValueError as exc:
        yield str(exc)
        return
    prec = "" if precision in ("", "auto") else precision
    weights_arg = km.single_file_placeholder(name.strip()) if single else str(_resolve(weights))
    log = ""
    for text, code in km.stream(
        km.build_config_cmd(
            name.strip(), weights_arg, str(_resolve(data)),
            source=source, algo=algo, steps=int(steps or 0),
            prompt=prompt or "", vram=vram, precision=prec,
        ),
        tag="config",
    ):
        if single:
            # 生成器会对占位路径提示「does not exist」，那一条与用户无关（真实路径在下面写入），不显示
            text = "\n".join(
                line for line in text.split("\n") if "single_file_weights" not in line
            )
        log = text
        yield log
    if code not in (0, None):
        return
    if single:
        problem = km.patch_single_file(
            name.strip(), _resolve(weights).as_posix(),
            Path(components["TEXT_ENCODER"]).as_posix(), Path(components["VAE"]).as_posix(),
        )
        if problem:
            yield log + f"\n[底模路径未写入] {problem}"
            return
        log += (
            "\nmodel 是单个文件：已把 WEIGHTS / TEXT_ENCODER / VAE 写进配置"
            "（单文件里只有 DiT，文本编码器和 VAE 取自上面填的两个路径）。"
        )
        yield log
    problem = km.patch_data_config(
        name.strip(),
        _dataset_updates(source, txt_as, repeat_prefix, include_root, artist),
        caption_knobs,
        {**res_knobs, **val_knobs, **extra_knobs},
    )
    if problem:
        yield log + f"\n[数据设置未写入] {problem}"
        return
    log += "\n已写入数据设置（DATASETS / CAPTION / TEXT_DROP / VALIDATION / PRESET / DORA / SEED / FLIP / BASE_PRECISION / SAMPLE_CFG / SAMPLE_SHIFT / SAMPLE_SIZE / SAMPLE_NEGATIVE）。"
    log += "\n\n===== 校验配置 =====\n"
    yield log
    # 校验输出接在后面（不替换前面的日志），一次点击就能看到完整的生成过程
    check_log = ""
    code = None
    for text, code in km.stream(km.check_config_cmd(name.strip()), tag="check"):
        check_log = log + text
        yield check_log
    if code == 0:
        yield check_log + "\n校验通过：配置有效，可以继续「2. 数据准备」或「3. 训练」。\n"
    else:
        yield check_log + (
            f"\n校验失败（退出码 {code if code is not None else '未知'}）："
            "请按上面的错误提示检查配置项或路径后重试。\n"
        )


def _model_paths_problem(name, train_path, weights, text_encoder, vae) -> str | None:
    """把 model / text_encoder / vae 写回训练配置（以及数据配置的编码器路径）。

    model 是目录时 WEIGHTS 指向目录，text_encoder / vae 留空写成 ""（按目录自动查找）；
    是单个 DiT 文件时走 km.patch_single_file（三个路径必须齐全）。无效路径跳过、不覆盖。
    """
    weights = (weights or "").strip()
    if not weights:
        return None
    wpath = _resolve(weights)
    if not wpath.exists():
        return None
    te = (text_encoder or "").strip()
    vae_s = (vae or "").strip()
    if wpath.is_file():
        if not te or not vae_s:
            return "model 是单个文件，需同时填写 text_encoder 和 vae"
        te_path, vae_path = _resolve(te), _resolve(vae_s)
        if not te_path.exists() or not vae_path.exists():
            return "text_encoder 或 vae 路径不存在"
        return km.patch_single_file(
            name, wpath.as_posix(), te_path.as_posix(), vae_path.as_posix(),
        )
    values: dict = {"WEIGHTS": wpath.as_posix(), "TEXT_ENCODER": "", "VAE": ""}
    enc_paths = {
        "TEXT_ENCODER_KWARGS": wpath.as_posix(),
        "IMAGE_ENCODER_KWARGS": wpath.as_posix(),
    }
    for key, raw in (("TEXT_ENCODER", te), ("VAE", vae_s)):
        if not raw:
            continue
        resolved = _resolve(raw)
        if not resolved.exists():
            return f"{key.lower()} 路径不存在"
        values[key] = resolved.as_posix()
        enc_paths[
            "TEXT_ENCODER_KWARGS" if key == "TEXT_ENCODER" else "IMAGE_ENCODER_KWARGS"
        ] = resolved.as_posix()
    problem = km.patch_knobs(train_path, values)
    if problem:
        return problem
    data_path = km.config_paths(name)[1]
    if not data_path.is_file():
        return None
    return km.patch_knobs(
        data_path,
        {
            "TEXT_ENCODER_KWARGS": lambda old: {**(old or {}), "path": enc_paths["TEXT_ENCODER_KWARGS"]},
            "IMAGE_ENCODER_KWARGS": lambda old: {**(old or {}), "path": enc_paths["IMAGE_ENCODER_KWARGS"]},
        },
    )


def on_auto_sync(
    name, weights, text_encoder, vae, data, val_data, algo, preset, train_text_refiner,
    dora, source, steps, seed, vram, precision, base_precision,
    txt_as, caption_template, p_nl, text_drop, tag_dropout, repeat_prefix, include_root,
    artist, shuffle, keep_first, flip, validate_every,
    prompt, sample_cfg, sample_shift, sample_size, sample_negative,
    res_mode, res_side, aspect, upscale,
):
    """配置页任意参数改动后，自动写回训练配置；配置还不存在时自动生成（不用再点「生成配置」）。

    存在配置：覆盖数据集路径/格式/标注、验证集目录与验证间隔、CAPTION（含 tag_dropout）、
    TEXT_DROP、PRESET / 训练 text-refiner / DORA、SEED / FLIP、步数、分辨率与分桶、
    模型与编码器路径、算法/显存/精度预设层、底模精度、训练内采样提示词 / CFG / 偏移 / 尺寸 / 负面词。
    缺少配置：参数有效时走一次生成流程。
    页面初始空值或输入过程中的非法值静默跳过，避免把半成品参数写进配置。
    """
    if _busy("config"):
        yield gr.update()
        return
    if _valid_name(name):
        yield gr.update()
        return
    if not (data or "").strip() or not _resolve(data).exists():
        yield gr.update()
        return
    train_path, data_path = km.config_paths(name.strip())
    if not train_path.is_file() or not data_path.is_file():
        if not (weights or "").strip() or not _resolve(weights).exists():
            yield "尚未生成配置：请先填写有效的 model 路径。"
            return
        yield from on_generate(
            name, weights, data, source, algo, steps, prompt, vram, precision,
            txt_as, caption_template, p_nl, repeat_prefix, include_root, artist,
            shuffle, keep_first, res_mode, res_side, aspect, upscale, text_encoder, vae,
            val_data=val_data, validate_every=validate_every,
            preset=preset, train_text_refiner=train_text_refiner, seed=seed, flip=flip,
            text_drop=text_drop, tag_dropout=tag_dropout, dora=dora,
            sample_cfg=sample_cfg, sample_negative=sample_negative,
            sample_shift=sample_shift, sample_size=sample_size,
            base_precision=base_precision,
        )
        return
    try:
        res_knobs = _resolution_knobs(res_mode, res_side, aspect, upscale)
        caption_knobs = _caption_knobs(caption_template, p_nl, shuffle, keep_first, tag_dropout)
        extra_knobs = {
            **_adapter_knobs(preset, train_text_refiner, dora),
            **_seed_flip_knobs(seed, flip),
            **_text_drop_knob(text_drop),
            **_base_precision_knob(base_precision),
            **_sample_knobs(sample_cfg, sample_negative, sample_shift, sample_size),
        }
    except ValueError:
        yield gr.update()
        return
    # 验证集路径输入到一半（不存在）时静默跳过，避免每次按键都报错
    if (val_data or "").strip() and not _resolve(val_data).is_dir():
        yield gr.update()
        return
    overlap = _validation_overlap_problem(data, val_data)
    if overlap:
        yield overlap
        return
    try:
        val_knobs = _validation_knobs(name.strip(), val_data, validate_every, txt_as)
    except ValueError as exc:
        yield f"验证集设置未写入：{exc}"
        return
    found = km.config_knobs(train_path).get("DATASETS")
    old_entry = (
        found[0][0]
        if found and isinstance(found[0], list) and found[0] and isinstance(found[0][0], dict)
        else None
    )
    entry = _dataset_entry(source, data, txt_as, repeat_prefix, include_root, artist, old_entry)
    knobs = {**res_knobs, **val_knobs, **extra_knobs, **_steps_knob(steps)}
    prompt_text = (prompt or "").strip()
    if prompt_text:
        knobs["SAMPLE_PROMPTS"] = json.dumps([prompt_text], ensure_ascii=False)
    problem = km.patch_data_config(
        name.strip(),
        caption=caption_knobs,
        knobs=knobs,
        dataset_entry=entry,
    )
    if problem:
        yield f"自动写入配置失败：{problem}"
        return
    problems: list[str] = []
    layer_problem = km.patch_layers(name.strip(), algo, source, vram, precision)
    if layer_problem:
        problems.append(layer_problem)
    model_problem = _model_paths_problem(
        name.strip(), train_path, weights, text_encoder, vae,
    )
    if model_problem:
        problems.append(model_problem)
    if problems:
        yield (
            f"已自动写入配置 {train_path.name} 的数据设置，但部分参数未写入："
            f"{'；'.join(problems)}。"
        )
        return
    yield (
        f"已自动写入配置 {train_path.name}（数据集/验证集/标注/预设/DoRA/种子/翻转/空提示词丢弃/标签丢弃/底模精度/采样CFG/采样偏移/采样尺寸/采样负面词/步数/分辨率/模型/算法/显存/精度）。"
        "改了字幕或种子需重做「缓存文本」；改了分辨率、模型或 FLIP 需重做数据缓存；填了验证集目录需重做「缓存文本」「缓存潜变量」。"
        "改底模精度或训练内采样参数不需要重做缓存。"
    )


def on_auto_ensure(*values):
    """页面启动或载入方案后：配置和数据配置都已存在就不动；缺失且参数有效时自动生成。"""
    name = values[0] if values else ""
    if _valid_name(name) is None:
        train_path, data_path = km.config_paths(name.strip())
        if train_path.is_file() and data_path.is_file():
            yield gr.update()
            return
    weights = values[1] if len(values) > 1 else ""
    data = values[4] if len(values) > 4 else ""
    if (
        not (weights or "").strip() or not _resolve(weights).exists()
        or not (data or "").strip() or not _resolve(data).exists()
    ):
        yield gr.update()
        return
    yield from on_auto_sync(*values)


def on_check_config(name):
    if _busy("check"):
        yield gr.update()
        return
    err = _valid_name(name)
    if err:
        yield err
        return
    file_name = km.config_paths(name.strip())[0].name
    log = f"开始校验配置：configs/user/{file_name}\n\n"
    yield log
    check_log = log
    code = None
    for text, code in km.stream(km.check_config_cmd(name.strip()), tag="check"):
        check_log = log + text
        yield check_log
    if code == 0:
        yield check_log + (
            f"\n校验通过：configs/user/{file_name} 有效，可以继续「2. 数据准备」或「3. 训练」。\n"
        )
    else:
        yield check_log + (
            f"\n校验失败（退出码 {code if code is not None else '未知'}）："
            "请按上面的错误提示检查配置项或路径后重试。\n"
        )


def on_preview(name):
    return km.preview_config((name or "run").strip())


def on_preview_open(name):
    """预览配置并展开「配置预览」折叠区，同时把内容写到执行日志（保证看得见反馈）。"""
    clean = (name or "run").strip()
    text = km.preview_config(clean)
    log = f"===== 配置预览：configs/user/{clean}.py =====\n\n{text}\n"
    return text, gr.update(open=True), log
