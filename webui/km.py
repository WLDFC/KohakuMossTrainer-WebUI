"""KohakuMossTrainer-WebUI 后端辅助层。

只做以下几件事，供 `app.py` 调用：
1. 解析仓库与虚拟环境路径，拼装 `kogine` / `kohakumoss-config` 命令；
2. 以流式方式执行子进程（逐行产出，供 Gradio 实时显示），并记下每个任务的开始 / 结束与退出码；
3. 读取训练产物（metrics.jsonl、samples、checkpoints、export）；
4. 提供停止任务、校验配置等运行期操作；
5. TensorBoard 旁路（`webui/tb.py`）的启动、停止与状态查询；
6. 读取训练配置的层，给出常用训练参数在配置里的值（右栏「默认参数」的取值来源）。

本模块不导入 gradio，可单独用于脚本调试。
"""

from __future__ import annotations

import ast
import importlib.metadata
import importlib.util
import json
import os
import pprint
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

# 仓库根目录：webui/ 的上一级
REPO = Path(__file__).resolve().parents[1]
VENV_SCRIPTS = REPO / ".venv" / "Scripts"
CONFIG_DIR = REPO / "configs" / "user"
RUNS_DIR = REPO / "runs" / "moss"

TRAIN_SCRIPT = "scripts/train/moss.py"
SAMPLE_SCRIPT = "scripts/sample/sample.py"
EXPORT_SCRIPT = "scripts/export/export.py"
DATA_SCRIPTS = {
    "检查数据集": "scripts/data/inspect_data.py",
    "缓存文本": "scripts/data/cache_text.py",
    "缓存潜变量": "scripts/data/cache_latents.py",
}
# 数据集图片后缀（与上游 kohakumoss_data.sources.base.IMAGE_EXTS 一致）
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".jxl", ".avif")
# 界面「宽高比范围」留空（不限制）时写进配置的宽区间，不裁剪任何正常图片。
# 不能写 0（上游 clamp_aspect 会除以最小值），上限也别过大（bucket 模式的桶按它生成）。
NO_ASPECT_LIMIT = (0.01, 100.0)

_STREAMS: dict[str, subprocess.Popen] = {}
# 本界面最近一次以某个 tag 启动的任务：属于哪个运行、何时开始 / 结束、退出码、是不是被「停止」
# 结束的。状态行（train_status）和「停止」靠它；登记在界面进程里，页面刷新不会丢。
_JOBS: dict[str, dict] = {}
# 同一个 tag 同一时间只跑一个任务：已经占位（_STARTING）或已经登记了活着的进程（_STREAMS）都算「在跑」。
# 「检查 + 占位」必须一气呵成，否则两次同时启动都能通过检查，所以用一把锁。
_STARTING: set[str] = set()
_LOCK = threading.Lock()
_TAG_ZH = {
    "train": "训练", "sample": "采样", "data": "数据准备", "export": "导出",
    "config": "生成配置", "check": "校验配置",
}


def _exe(name: str) -> str:
    """优先使用 .venv 里的可执行文件，找不到则退回 PATH。"""
    path = VENV_SCRIPTS / f"{name}.exe"
    return str(path) if path.exists() else name


KOGINE = _exe("kogine")
KMCONFIG = _exe("kohakumoss-config")
DOCTOR = _exe("kohakumoss-doctor")
PYTHON = str(VENV_SCRIPTS / "python.exe") if (VENV_SCRIPTS / "python.exe").exists() else sys.executable


def child_env() -> dict[str, str]:
    """子进程环境：无缓冲输出 + UTF-8 + 关闭 Gradio 遥测。"""
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["GRADIO_ANALYTICS_ENABLED"] = "False"
    return env


def rel(path: Path | str) -> str:
    """相对仓库根目录的 POSIX 路径（kogine 命令里使用）。"""
    return Path(path).resolve().relative_to(REPO).as_posix()


def config_paths(name: str) -> tuple[Path, Path]:
    """(训练配置, 数据配置) 的路径。"""
    return CONFIG_DIR / f"{name}.py", CONFIG_DIR / f"{name}_data.py"


def run_dir(name: str) -> Path:
    return RUNS_DIR / (name or "run")


def _arg(value) -> str:
    """把 Python 值渲染成 kogine `--set` 能解析的字面量。

    kogine 把 `--set` 的值按字符串收下，再按参数类型转换：str 参数原样使用
    （不会去掉 repr 加的引号），所以字符串不能加引号；其余类型（数字、布尔、
    元组、字典、列表）交给 repr，由转换层按字面量解析。
    """
    return value if isinstance(value, str) else repr(value)


def build_config_cmd(
    name: str,
    weights: str,
    data: str,
    source: str = "kohya",
    algo: str = "lora",
    steps: int = 0,
    prompt: str = "",
    vram: str = "auto",
    precision: str = "",
) -> list[str]:
    """`kohakumoss-config new train`：生成配置并做一次校验。"""
    args = [
        KMCONFIG, "new", "train",
        "--weights", weights,
        "--data", data,
        "--source", source,
        "--algo", algo,
        "--name", name,
        "--force",
        "--vram", vram or "auto",
    ]
    if steps and steps > 0:
        args += ["--steps", str(int(steps))]
    if prompt.strip():
        args += ["--prompt", prompt.strip()]
    if precision:
        args += ["--precision", precision]
    return args


def check_config_cmd(name: str) -> list[str]:
    return [KMCONFIG, "check", rel(config_paths(name)[0])]


def patch_data_config(
    name: str,
    dataset_updates: dict | None = None,
    caption: dict | None = None,
    knobs: dict[str, str] | None = None,
    dataset_entry: dict | None = None,
) -> str | None:
    """把数据集条目字段、CAPTION 与其它顶层配置项写回生成的训练配置。

    `<name>_data.py` 通过 use_config 继承训练配置，因此改训练配置即可同时生效。
    `dataset_entry` 给出时整条替换 DATASETS 的第 0 条（自动同步时改路径/数据源；
    不给时按 `dataset_updates` 原地更新字段）。
    `knobs` 是 {配置项名: Python 字面量源码}（如 {"RESOLUTION_MODE": "'bucket'"}）；
    已有同名赋值就原地替换，没有就追加到文件末尾。成功返回 None，失败返回错误说明。
    """
    path = config_paths(name)[0]
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
    except (OSError, SyntaxError) as exc:
        return f"无法读取训练配置 {path.name}：{exc}"
    lines = source.splitlines(keepends=True)
    edits: list[tuple[int, int, list[str]]] = []
    has_caption = False
    existing: dict[str, tuple[int, int]] = {}
    for node in tree.body:
        if (
            not isinstance(node, ast.Assign)
            or len(node.targets) != 1
            or not isinstance(node.targets[0], ast.Name)
        ):
            continue
        key = node.targets[0].id
        if key in (knobs or {}):
            existing[key] = (node.lineno - 1, node.end_lineno)
        if key == "DATASETS":
            try:
                value = ast.literal_eval(node.value)
            except (ValueError, SyntaxError):
                return "DATASETS 不是字面量，无法自动写入，请手动修改。"
            if not (isinstance(value, list) and value and isinstance(value[0], dict)):
                return "DATASETS 结构无法识别，请手动修改。"
            if dataset_entry is not None:
                value[0] = dataset_entry
            else:
                value[0].update(dataset_updates or {})
            text = pprint.pformat(value, width=88, sort_dicts=False)
            edits.append((node.lineno - 1, node.end_lineno, [f"DATASETS = {text}\n"]))
        elif key == "CAPTION":
            has_caption = True
            if caption is not None:
                text = pprint.pformat(caption, width=88, sort_dicts=False)
                edits.append((node.lineno - 1, node.end_lineno, [f"CAPTION = {text}\n"]))
    appended: list[str] = []
    for key, text in (knobs or {}).items():
        if key in ("DATASETS", "CAPTION"):
            continue
        if key in existing:
            start, end = existing[key]
            edits.append((start, end, [f"{key} = {text}\n"]))
        else:
            appended.append(f"{key} = {text}\n")
    if caption is not None and not has_caption:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append(f"\nCAPTION = {pprint.pformat(caption, width=88, sort_dicts=False)}\n")
    if appended:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.append("\n" + "".join(appended))
    for start, end, new in sorted(edits, reverse=True):
        lines[start:end] = new
    try:
        path.write_text("".join(lines), encoding="utf-8")
    except OSError as exc:
        return f"写入训练配置失败：{exc}"
    return None


def single_file_placeholder(name: str) -> str:
    """「model」是单个模型文件时，交给上游生成器的占位路径（不需要存在）。

    生成器规定单个文件的 WEIGHTS 必须同时给出 VAE / TEXT_ENCODER，而命令行没有这两个开关，
    直接传文件会被它拒绝、一个文件都不写。所以先用这个不存在的路径让它把配置写出来
    （它只提示路径不存在），随后由 `patch_single_file` 把真实的三个路径写进去。
    """
    return (CONFIG_DIR / f"{name}_single_file_weights").as_posix()


_COMMENT_ASSIGN = re.compile(r"^#\s*([A-Z][A-Z0-9_]*)\s*=")


def _knob_literal(value) -> str:
    """knob 值在配置文件里的写法：路径用双引号 + 正斜杠（与生成器一致），其他值沿用 pprint。"""
    if isinstance(value, Path):
        value = value.as_posix()
    if isinstance(value, str):
        return json.dumps(value)
    return pprint.pformat(value, width=88, sort_dicts=False)


def _commented_assign(lines: list[str], name: str) -> tuple[int, int, ast.Assign | None] | None:
    """生成器注释掉的 `# NAME = …`：`(起始行, 结束行, 解析出的赋值)`，行区间是 `[start, end)`。

    值可能有多行（字典、列表），后面几行同样以 `#` 开头，攒到能解析成一个语句为止。
    没有这一行返回 None；解析出来不是 `NAME = …` 的赋值时第三项为 None。
    """
    for start, line in enumerate(lines):
        match = _COMMENT_ASSIGN.match(line)
        if not match or match.group(1) != name:
            continue
        chunk: list[str] = []
        for end in range(start, len(lines)):
            if not lines[end].startswith("#"):
                break
            chunk.append(lines[end].lstrip("#").strip())
            try:
                node = ast.parse("\n".join(chunk)).body[0]
            except SyntaxError:
                continue
            is_assign = (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == name
            )
            return start, end + 1, node if is_assign else None
    return None


def patch_knobs(path: Path, values: dict) -> str | None:
    """把 `values`（knob 名 → 值）写成配置文件里生效的赋值。

    - 文件里已有 `NAME = …`：整段替换；
    - 只有生成器注释掉的 `# NAME = …`：换成生效的一行，上面的说明注释保留；
    - 都没有：追加到文件末尾。
    值也可以传一个函数，它收到原值（取不到则为 None）、返回要写入的值。
    成功返回 None，失败返回错误说明。
    """
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
    except (OSError, SyntaxError) as exc:
        return f"无法读取配置 {path.name}：{exc}"
    lines = source.splitlines(keepends=True)
    active: dict[str, ast.stmt] = {}
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else (
            [node.target] if isinstance(node, ast.AnnAssign) else []
        )
        if len(targets) == 1 and isinstance(targets[0], ast.Name):
            active[targets[0].id] = node
    edits: list[tuple[int, int, list[str]]] = []
    tail: list[str] = []
    for name, value in values.items():
        live = active.get(name)
        span = commented = None
        if live is None:
            found = _commented_assign(lines, name)
            if found is not None:
                span, commented = found[:2], found[2]
        old = None
        holder = live if live is not None else commented
        if holder is not None:
            try:
                old = ast.literal_eval(holder.value)
            except (ValueError, SyntaxError, AttributeError):
                pass
        if callable(value):
            if old is None:
                return f"{path.name} 里的 {name} 不是字面量，无法自动修改，请手动修改。"
            try:
                value = value(old)
            except Exception as exc:
                return f"{path.name} 里的 {name} 无法按预期修改（{exc}），请手动修改。"
        text = f"{name} = {_knob_literal(value)}\n"
        if live is not None:
            edits.append((live.lineno - 1, live.end_lineno, [text]))
        elif span is not None:
            edits.append((span[0], span[1], [text]))
        else:
            tail.append(text)
    for start, end, new in sorted(edits, reverse=True):
        lines[start:end] = new
    if tail:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines += ["\n", *tail]
    try:
        path.write_text("".join(lines), encoding="utf-8")
    except OSError as exc:
        return f"写入配置 {path.name} 失败：{exc}"
    return None


_USE_CONFIG_RE = re.compile(r'^(\s*use_config\(\s*")([^"]+)("\s*\)\s*)$')


def patch_layers(name: str, algo: str, source: str, vram: str, precision: str) -> str | None:
    """把训练配置的 use_config 预设层改成与界面选择一致（算法 / 数据源 / 显存 / 精度）。

    按 `kohakumoss-config new train` 的选层规则：base 固定 base_lora；algo 用
    algo_<algo>.py；data 用 data_<source>.py；vram=auto 用 vram_auto.py，否则按容量
    选最大能容下的一层；precision=auto 时保留现有精度层（与生成时检测到的显卡一致）。
    成功返回 None，失败返回错误说明。
    """
    path = config_paths(name)[0]
    try:
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    except OSError as exc:
        return f"无法读取训练配置 {path.name}：{exc}"
    moss = REPO / "configs" / "moss"
    targets: dict[str, Path] = {}
    algo_path = moss / "algo" / f"algo_{algo}.py"
    if not algo_path.is_file():
        return f"找不到算法预设层 {algo_path.name}"
    targets["algo"] = algo_path
    data_path = moss / "data" / f"data_{source}.py"
    if not data_path.is_file():
        return f"找不到数据源预设层 {data_path.name}"
    targets["data"] = data_path
    if str(vram) == "auto":
        vram_path = moss / "vram" / "vram_auto.py"
    else:
        vram_path = vram_layer(algo, str(vram))
    if vram_path is None or not vram_path.is_file():
        return f"显存 {vram} GiB 没有对应的显存预设层"
    targets["vram"] = vram_path
    if precision not in ("", "auto", None):
        prec_path = moss / "precision" / f"precision_{precision}.py"
        if not prec_path.is_file():
            return f"找不到精度预设层 {prec_path.name}"
        targets["precision"] = prec_path
    config_dir = path.parent
    changed = False
    for i, line in enumerate(lines):
        match = _USE_CONFIG_RE.match(line.rstrip("\r\n"))
        if not match:
            continue
        old = match.group(2)
        parts = Path(old).parts
        group = next((g for g in ("algo", "data", "vram", "precision") if g in parts), None)
        if group not in targets:
            continue
        new = Path(os.path.relpath(targets[group], config_dir)).as_posix()
        if new != old:
            newline = line[len(line.rstrip("\r\n")):]
            lines[i] = f"{match.group(1)}{new}{match.group(3)}{newline}"
            changed = True
    if not changed:
        return None
    try:
        path.write_text("".join(lines), encoding="utf-8")
    except OSError as exc:
        return f"写入训练配置失败：{exc}"
    return None


def patch_single_file(name: str, weights: str, text_encoder: str, vae: str) -> str | None:
    """「model」是单个模型文件：单文件里只有 DiT，文本编码器和 VAE 必须另外指定。

    把三个路径写进训练配置的 WEIGHTS / TEXT_ENCODER / VAE；数据配置里「缓存文本」
    「缓存潜变量」用的编码器路径也改成这两个文件。成功返回 None，失败返回错误说明。
    """
    train, data = config_paths(name)

    def with_path(new: str):
        return lambda old: {**old, "path": new}

    problem = patch_knobs(
        train, {"WEIGHTS": weights, "TEXT_ENCODER": text_encoder, "VAE": vae}
    )
    if problem:
        return problem
    return patch_knobs(
        data,
        {
            "TEXT_ENCODER_KWARGS": with_path(text_encoder),
            "IMAGE_ENCODER_KWARGS": with_path(vae),
        },
    )


def ui_settings_name(name: str) -> str:
    """界面参数方案的名字：只保留字母、数字、点、下划线和连字符，空名按 default。"""
    return re.sub(r"[^0-9A-Za-z_.-]+", "_", (name or "").strip()) or "default"


def ui_settings_path(name: str) -> Path:
    """界面参数的保存位置：configs/user/<运行名>_ui.json。"""
    return CONFIG_DIR / f"{ui_settings_name(name)}_ui.json"


def ui_settings_names() -> list[str]:
    """已保存的方案名（configs/user/*_ui.json 去掉 _ui 后缀），按名称排序。"""
    if not CONFIG_DIR.is_dir():
        return []
    suffix = "_ui.json"
    return sorted(
        path.name[: -len(suffix)] for path in CONFIG_DIR.glob(f"*{suffix}")
        if len(path.name) > len(suffix)
    )


def save_ui_settings(name: str, data: dict) -> str:
    """把界面参数写成 JSON，返回绝对路径。"""
    path = ui_settings_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


def load_ui_settings(path: str) -> tuple[dict | None, str | None]:
    """读取界面参数 JSON；返回 (数据, 错误信息)。"""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"读取失败：{exc}"
    if not isinstance(data, dict):
        return None, "文件内容不是 JSON 对象。"
    return data, None


# ============================ 训练集图片比例检查 ============================
def _is_image(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in IMAGE_EXTS


def dataset_images(root: Path, source: str, include_root: bool = False) -> list[Path]:
    """按上游 kohya / folder 数据源的扫描范围列出图片（只用于比例检查，不读标注）。"""
    if source == "kohya":
        images: list[Path] = []
        if include_root:
            images += [p for p in root.iterdir() if _is_image(p)]
        for sub in root.iterdir():
            if sub.is_dir():
                images += [p for p in sub.iterdir() if _is_image(p)]
        return sorted(images, key=lambda p: p.relative_to(root).as_posix())
    if source == "folder":
        images = []
        for folder, dirs, files in os.walk(root):
            dirs.sort()
            base = Path(folder)
            images += [base / name for name in sorted(files) if _is_image(base / name)]
        return images
    return []


def _probe_size(path: Path) -> tuple[int, int]:
    """只读图片头拿 (宽, 高)，按 EXIF 方向旋转（与上游 probe_image 一致）。"""
    from PIL import Image

    with Image.open(path) as img:
        w, h = img.size
        orientation = img.getexif().get(0x0112, 1)
    if orientation in (5, 6, 7, 8):
        w, h = h, w
    return w, h


def _ratio_text(aspect: float) -> str:
    """宽高比的易读写法：4.00:1 / 1:4.00。"""
    return f"{aspect:.2f}:1" if aspect >= 1 else f"1:{1 / aspect:.2f}"


def _quantile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    pos = (len(values) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(values) - 1)
    frac = pos - lo
    return values[lo] * (1 - frac) + values[hi] * frac


def ratio_report(
    root: Path,
    source: str = "kohya",
    include_root: bool = False,
    aspect_range: tuple[float, float] | None = None,
    mode: str = "resize",
    side: int = 1024,
) -> str:
    """检查训练集图片宽高比：统计分布、列出按当前设置会被裁剪的图片。

    aspect_range 为 None 表示不限制（界面留空，配置写 NO_ASPECT_LIMIT）。
    只读图片头，不写缓存、不占显卡。
    """
    if source not in ("kohya", "folder"):
        return (
            f"当前数据源「{source}」不支持按目录扫描图片比例（仅支持 kohya / folder）。"
        )
    if not root.is_dir():
        return f"数据集目录不存在或不是目录：{root}"
    paths = dataset_images(root, source, include_root)
    if not paths:
        if source == "kohya":
            return (
                f"没有找到图片：kohya 格式只扫描第一层子目录（N_名称）；"
                f"图片直接放在根目录时请勾选 include_root，或把数据集格式改成 folder。\n{root}"
            )
        return f"没有找到图片：{root}"

    rows: list[tuple[str, int, int, float]] = []
    failed: list[str] = []
    for path in paths:
        rel = path.relative_to(root).as_posix()
        try:
            w, h = _probe_size(path)
        except Exception:
            failed.append(rel)
            continue
        if w <= 0 or h <= 0:
            failed.append(rel)
            continue
        rows.append((rel, w, h, w / h))

    if aspect_range is None:
        setting = "不限制宽高比（不裁剪）"
    else:
        lo, hi = aspect_range
        setting = f"宽高比范围 ({lo}, {hi})（超出范围居中裁到边界）"
    lines = [
        f"开始检查图片比例：{root}（{source}）",
        f"当前设置：{setting}；分辨率模式 {mode}，目标边长 {side}px",
        f"共扫描到 {len(rows)} 张图片" + (f"（读取失败 {len(failed)} 张，已跳过）" if failed else ""),
    ]
    if failed:
        lines += [f"  - 读取失败：{rel}" for rel in failed[:5]]
        if len(failed) > 5:
            lines.append(f"  ...（其余 {len(failed) - 5} 张未列出）")
    if not rows:
        return "\n".join(lines)

    aspects = sorted(r[3] for r in rows)
    quantiles = (
        ("最小", 0.0), ("P5", 0.05), ("P25", 0.25), ("中位", 0.5),
        ("P75", 0.75), ("P95", 0.95), ("最大", 1.0),
    )
    lines.append(
        "宽高比（宽/高）分布：" + " | ".join(
            f"{label} {_quantile(aspects, q):.2f}" for label, q in quantiles
        )
    )
    landscape = sum(1 for _, w, h, _ in rows if w > h)
    portrait = sum(1 for _, w, h, _ in rows if w < h)
    lines.append(f"方向：横图 {landscape} 张，方图 {len(rows) - landscape - portrait} 张，竖图 {portrait} 张")

    if mode in ("square_crop", "shifted_square"):
        non_square = [r for r in rows if r[1] != r[2]]
        lines.append("")
        if not non_square:
            lines.append("裁剪检查：所有图片都是正方形，不会被裁剪。")
        else:
            lines.append(
                f"裁剪检查：分辨率模式为 {mode}，所有非正方形图都会被裁成正方形"
                f"（宽高比范围不参与）：共 {len(non_square)} 张"
            )
            for rel, w, h, a in non_square[:20]:
                s = min(w, h)
                lines.append(f"  - {rel}  {w}×{h}  比例 {_ratio_text(a)} → 居中裁成 {s}×{s}")
            if len(non_square) > 20:
                lines.append(f"  ...（只列出前 20 张，其余 {len(non_square) - 20} 张未列出）")
    elif aspect_range is None:
        lines.append("")
        lines.append("裁剪检查：未限制宽高比，所有图片保留原始比例，不会被裁剪。")
        extreme = [r for r in rows if r[3] > 3.0 or r[3] < 1 / 3]
        if extreme:
            lines.append(
                f"提示：以下 {len(extreme)} 张图片比例较极端（宽/高 > 3 或 < 1/3），"
                "不会被裁剪，但固定面积下短边会很小，请确认是否合适："
            )
            for rel, w, h, a in extreme[:20]:
                lines.append(f"  - {rel}  {w}×{h}  比例 {_ratio_text(a)}")
            if len(extreme) > 20:
                lines.append(f"  ...（只列出前 20 张，其余 {len(extreme) - 20} 张未列出）")
        else:
            lines.append("（没有比例特别极端的图片：全部在 3:1 ~ 1:3 以内）")
    else:
        lo, hi = aspect_range
        out = [r for r in rows if r[3] > hi or r[3] < lo]
        lines.append("")
        if not out:
            lines.append("裁剪检查：没有图片超出当前宽高比范围，不会被裁剪。")
        else:
            lines.append(
                f"裁剪检查：超出当前范围、会被裁剪 {len(out)} 张"
                f"（宽/高 < {lo} 或 > {hi}）"
            )
            for rel, w, h, a in out[:20]:
                if a > hi:
                    cw, ch = max(1, round(h * hi)), h
                    how = f"居中裁成 {cw}×{ch}（左右各裁约 {(w - cw) // 2}px）"
                else:
                    cw, ch = w, max(1, round(w / lo))
                    how = f"居中裁成 {cw}×{ch}（上下各裁约 {(h - ch) // 2}px）"
                lines.append(f"  - {rel}  {w}×{h}  比例 {_ratio_text(a)} → {how}")
            if len(out) > 20:
                lines.append(f"  ...（只列出前 20 张，其余 {len(out) - 20} 张未列出）")
            lines.append(
                "建议：清空「宽高比范围」（留空 = 不限制），或放宽范围 / 先处理这些图片；"
                "改动后需重做「缓存潜变量」。"
            )
        if mode == "bucket":
            lines.append(
                "注意：分辨率模式为 bucket，范围内的图也会按最近的桶做少量居中裁剪"
                "（实际损失见「检查数据集」输出的 crop_loss_mean）；上面只统计会被裁到边界比例的图片。"
            )
    return "\n".join(lines)


def data_cmd(script: str, name: str, overrides: dict | None = None) -> list[str]:
    args = [KOGINE, "run", DATA_SCRIPTS[script], "--config", rel(config_paths(name)[1])]
    return _with_overrides(args, overrides or {})


def _with_overrides(args: list[str], overrides: dict) -> list[str]:
    for key, value in overrides.items():
        if value is None or value == "":
            continue
        args += ["--set", f"{key}={_arg(value)}"]
    return args


def train_cmd(name: str, overrides: dict | None = None) -> list[str]:
    args = [KOGINE, "run", TRAIN_SCRIPT, "--config", rel(config_paths(name)[0])]
    return _with_overrides(args, overrides or {})


def sample_cmd(
    weights: str,
    prompt: str,
    negative: str = "",
    adapters: list[tuple[str, float]] | None = None,
    out: str = "runs/samples",
    steps: int = 50,
    cfg: float = 3.0,
    size: str = "1024x1024",
    seed: int = 0,
    text_encoder: str = "",
    vae: str = "",
) -> list[str]:
    """直接以 --set 方式调用采样脚本，不生成中间配置。"""
    args = [
        KOGINE, "run", SAMPLE_SCRIPT,
        "--set", f"WEIGHTS={_arg(weights)}",
        "--set", f"PROMPT={_arg(prompt)}",
        "--set", f"OUT={_arg(out)}",
        "--set", f"STEPS={_arg(int(steps))}",
        "--set", f"CFG={_arg(float(cfg))}",
        "--set", f"SIZES={_arg([size])}",
        "--set", f"SEED_BASE={_arg(int(seed))}",
        "--set", "PROGRESS=False",
    ]
    if negative.strip():
        args += ["--set", f"NEGATIVE={_arg(negative.strip())}"]
    if adapters:
        args += ["--set", f"ADAPTERS={_arg([f'{p}:{m}' for p, m in adapters])}"]
    if text_encoder.strip():
        args += ["--set", f"TEXT_ENCODER={_arg(text_encoder.strip())}"]
    if vae.strip():
        args += ["--set", f"VAE={_arg(vae.strip())}"]
    return args


def export_cmd(weights: str, adapter: str, out: str, fmt: str = "comfy") -> list[str]:
    return [
        KOGINE, "run", EXPORT_SCRIPT,
        "--set", f"WEIGHTS={_arg(weights)}",
        "--set", f"ADAPTER={_arg(adapter)}",
        "--set", f"OUT={_arg(out)}",
        "--set", f"FORMAT={_arg(fmt)}",
    ]


def doctor_cmd() -> list[str]:
    return [DOCTOR]


def stream(
    args: list[str], tag: str = "job", max_lines: int = 400, tick: float = 0.25, run: str = "",
):
    """流式执行命令，并把同一个 tag 的重复启动拦下来。

    界面的队列允许同一个事件并发（连点两次会同时跑两份），所以这里自己把关：这个 tag 已经有
    任务在跑（或正在启动）时不启动进程，只产出 (一句说明, 1)。
    """
    if not _claim(tag):
        yield f"{busy(tag)}\n", 1
        return
    try:
        yield from _stream(args, tag, max_lines, tick, run)
    finally:
        _STARTING.discard(tag)


def _stream(args: list[str], tag: str, max_lines: int, tick: float, run: str):
    """流式执行命令：逐行产出日志尾部（限制行数，避免页面负载过大）。

    产出 (text, exit_code)；运行中 exit_code 为 None。`run` 是这个任务属于哪个运行
    （训练时传运行名）；开始 / 结束时刻和退出码记进 _JOBS[tag]，供状态行与「停止」使用。
    """
    header = "$ " + " ".join(f'"{a}"' if " " in a else a for a in args) + "\n"
    proc = subprocess.Popen(
        args,
        cwd=str(REPO),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env=child_env(),
    )
    _STREAMS[tag] = proc
    _JOBS[tag] = {
        "pid": proc.pid, "run": run, "started": time.time(),
        "ended": None, "code": None, "stopped": False,
    }
    lines: list[str] = [header]
    last = 0.0
    try:
        assert proc.stdout is not None
        for raw in proc.stdout:
            line = raw.rstrip("\n")
            if len(line) > 2000:
                line = line[:2000] + " …"
            lines.append(line)
            del lines[:-max_lines]
            now = time.monotonic()
            if now - last >= tick:
                last = now
                yield "".join(f"{x}\n" for x in lines), None
        code = proc.wait()
        if _JOBS.get(tag, {}).get("pid") == proc.pid:
            # 同一个 tag 又被启动过时，这里已经是新任务的记录，不能拿旧任务的退出码去盖
            _JOBS[tag].update(ended=time.time(), code=code)
        lines.append(f"\n[exit {code}]")
        yield "".join(f"{x}\n" for x in lines), code
    finally:
        if _STREAMS.get(tag) is proc:  # 同上：只清掉自己的登记
            _STREAMS.pop(tag, None)


def stop(tag: str) -> str:
    """结束某个流式任务（含子进程树）。"""
    proc = _STREAMS.get(tag)
    if proc is None or proc.poll() is not None:
        return "没有正在运行的任务。"
    _kill_tree(proc.pid)
    if _JOBS.get(tag, {}).get("pid") == proc.pid:
        _JOBS[tag]["stopped"] = True  # 状态行据此显示「已停止」，而不是「失败」
    return f"已请求停止（pid {proc.pid}）。"


def busy(tag: str) -> str | None:
    """这个 tag 已经有任务在跑（或正在启动）时，返回给界面看的说明；否则返回 None。"""
    proc = _STREAMS.get(tag)
    if proc is not None and proc.poll() is None:
        return (
            f"已有{_TAG_ZH.get(tag, tag)}任务在运行（pid {proc.pid}），这次没有启动。"
            "请等它结束，或先停止它。"
        )
    if tag in _STARTING:
        return f"已有{_TAG_ZH.get(tag, tag)}任务正在启动，这次没有启动。"
    return None


def _claim(tag: str) -> bool:
    """给任务占位；这个 tag 已经在跑或正在启动时返回 False。"""
    with _LOCK:
        if busy(tag) is not None:
            return False
        _STARTING.add(tag)
        return True


def read_metrics(name: str, limit: int | None = 5000) -> list[dict]:
    """读取 metrics.jsonl，返回最近的 limit 行（None = 全部）。"""
    path = run_dir(name) / "metrics.jsonl"
    if not path.exists():
        return []
    rows = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    except OSError:
        return []
    return rows[-limit:] if limit else rows


def log_tail(name: str, lines: int = 400) -> str:
    """运行目录 log.txt 的最后 lines 行（训练不是本界面启动时，训练日志框用它兜底）。"""
    path = run_dir(name) / "log.txt"
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.splitlines()[-lines:])


def run_config(name: str) -> dict:
    """训练启动时写进运行目录的 config.json（生效的全部参数，含 --set 覆盖）；没有则返回空字典。"""
    try:
        data = json.loads((run_dir(name) / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def loss_frame(name: str, limit: int = 2000, rows: list[dict] | None = None):
    """返回 loss 曲线 DataFrame（step, loss, lr）；无数据时返回空表。

    `rows` 是已经读好的指标行；不传时自己读（取最近 limit 行）。
    """
    import pandas as pd

    rows = read_metrics(name, limit=limit) if rows is None else rows[-limit:]
    data = [
        {
            "step": r.get("step"),
            "loss": r.get("loss"),
            "lr": r.get("lr"),
        }
        for r in rows
        if r.get("loss") is not None
    ]
    if not data:
        return pd.DataFrame(columns=["step", "loss", "lr"])
    return pd.DataFrame(data).dropna(subset=["step"])


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _fmt_duration(seconds: float) -> str:
    """时长的中文写法：45 秒 / 8 分 20 秒 / 1 小时 2 分。"""
    hours, rest = divmod(max(0, int(seconds)), 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} 小时 {minutes} 分"
    if minutes:
        return f"{minutes} 分 {secs} 秒"
    return f"{secs} 秒"


def _fmt_ago(seconds: float) -> str:
    """多久之前：刚刚 / 12 秒前 / 5 分前 / 2 小时前。"""
    seconds = max(0, int(seconds))
    if seconds < 5:
        return "刚刚"
    if seconds < 60:
        return f"{seconds} 秒前"
    if seconds < 3600:
        return f"{seconds // 60} 分前"
    return f"{seconds // 3600} 小时前"


def _seconds_per_step(rows: list[dict], window: int = 20) -> float | None:
    """最近 window 行的平均每步秒数；行数不够或步数没变时返回 None。"""
    recent = [r for r in rows if _number(r.get("step")) and _number(r.get("time"))][-window:]
    if len(recent) < 2:
        return None
    steps = recent[-1]["step"] - recent[0]["step"]
    seconds = recent[-1]["time"] - recent[0]["time"]
    return seconds / steps if steps > 0 and seconds > 0 else None


def _row_gap(rows: list[dict]) -> float:
    """最近各行之间隔多久（秒，取中位数）：用来判断多久没有新指标算停了。"""
    times = [r["time"] for r in rows[-12:] if _number(r.get("time"))]
    gaps = sorted(b - a for a, b in zip(times, times[1:]) if b > a)
    return gaps[len(gaps) // 2] if gaps else 0.0


def _metrics_text(row: dict) -> str:
    """一行指标里的常用项：loss / lr / tok/s / img/s（上千的数用千位分隔，不写成 1.4e+03）。"""
    parts = []
    for key, label in (
        ("loss", "loss"), ("lr", "lr"), ("tokens_per_s", "tok/s"), ("samples_per_s", "img/s"),
    ):
        if _number(row.get(key)):
            value = row[key]
            parts.append(f"{label} {value:,.0f}" if value >= 1000 else f"{label} {value:.3g}")
    return " · ".join(parts)


def train_status(name: str, rows: list[dict] | None = None) -> str:
    """训练页 / 监控页的状态行（两行 Markdown）：第一行是运行状态和进度，第二行是最近一行指标。

    本界面启动的训练看进程和退出码，状态是确定的；不是本界面启动的（命令行里跑的，或界面
    重启过）只能按指标的新旧推断，措辞上会说明是推断。总步数取训练启动时写进运行目录的
    config.json；预计剩余 = 最近 20 行的平均每步秒数 × 剩余步数。
    """
    name = (name or "").strip()
    if not name:
        return "未设置运行名。"
    if rows is None:
        rows = read_metrics(name, limit=None)
    now = time.time()
    steps = run_config(name).get("STEPS")
    total = steps if isinstance(steps, int) and not isinstance(steps, bool) and steps > 0 else None
    job = _JOBS.get("train") or {}
    mine = bool(job) and job.get("run") == name  # 这个运行是本界面启动的
    active = mine and running("train")
    last = rows[-1] if rows else {}
    step = last.get("step")

    state: list[str] = []
    live = False  # 现在还在跑（确定或推断）
    if active:
        live = True
        state = ["**运行中**", f"已用 {_fmt_duration(now - job['started'])}"]
    elif mine and job.get("code") is not None:
        code = job["code"]
        label = "已停止" if job.get("stopped") else "已结束" if code == 0 else "失败"
        state = [
            f"**{label}**" + (f"（退出码 {code}）" if code else ""),
            f"用时 {_fmt_duration(job['ended'] - job['started'])}",
        ]
    elif rows and _number(last.get("time")):
        live = now - last["time"] <= max(120.0, 6 * _row_gap(rows))
        state = ["**运行中**（不是本界面启动的，按指标更新判断）" if live
                 else "**已结束或中断**（不是本界面启动的，退出码未知）"]
        if live and _number(rows[0].get("time")):
            state.append(f"累计约 {_fmt_duration(now - rows[0]['time'])}")
    elif total:
        state = ["**已启动**（不是本界面启动的，还没有指标记录）"]
    else:
        state = ["**未开始**（这个运行还没有任何训练记录）"]

    rate = _seconds_per_step(rows) if rows else None  # 最近 20 行的平均每步秒数
    if step is not None:
        if live:
            percent = f"（{min(100, int(step) * 100 // total)}%）" if total else ""
            state.append(f"step {step}" + (f" / {total}" if total else "") + percent)
            if total and rate:
                state.append("收尾中" if step >= total else
                             f"预计剩余 {_fmt_duration(rate * (total - step))}")
        else:
            state.append("停在 " + f"step {step}" + (f" / {total}" if total else ""))
    elif active:
        state.append("正在启动，还没有指标")  # 加载模型、缓存数据这段时间还没有第一行指标
    elif not live and mine:
        state.append("还没有指标")
    if running("train") and not active and job.get("run"):
        state.append(f"（界面正在训练「{job['run']}」）")

    detail = _metrics_text(last) if rows else ""
    if rate:
        detail = f"{detail} · {rate:.2f} 秒/步" if detail else f"{rate:.2f} 秒/步"
    if rows and live and _number(last.get("time")):
        detail += f" · 最近指标 {_fmt_ago(now - last['time'])}"
    return "  \n".join(part for part in (" · ".join(state), detail) if part)


def sample_images(name: str, steps: int = 3) -> list[str]:
    """最近 steps 个采样目录里的 PNG（含 sheet.png 优先）。"""
    root = run_dir(name) / "samples"
    if not root.exists():
        return []
    folders = sorted((p for p in root.iterdir() if p.is_dir() and p.name.startswith("step_")), key=lambda p: p.name)
    picked: list[str] = []
    for folder in folders[-steps:]:
        sheet = folder / "sheet.png"
        if sheet.exists():
            picked.append(str(sheet))
            continue
        picked += [str(p) for p in sorted(folder.glob("*.png"))]
    return picked


def monitor(name: str):
    """监控页一次刷新要的全部内容：(状态行, loss DataFrame, 最新采样)；metrics 只读一次。"""
    name = (name or "").strip()
    if not name:
        return "未设置运行名。", None, []
    rows = read_metrics(name, limit=None)
    return train_status(name, rows), loss_frame(name, rows=rows), sample_images(name)


def exported_images(folder: str | Path = RUNS_DIR) -> list[str]:
    """采样输出目录里的 PNG。"""
    root = Path(folder)
    if not root.exists():
        return []
    return [str(p) for p in sorted(root.glob("*.png"))]


def checkpoints(name: str) -> list[str]:
    """运行目录下的 checkpoint（新到旧）。"""
    root = run_dir(name) / "checkpoints"
    if not root.exists():
        return []
    files = sorted(root.glob("step_*/trainable.safetensors"), key=lambda p: p.parent.name, reverse=True)
    latest = run_dir(name) / "trainable.safetensors"
    if latest.exists():
        files.insert(0, latest)
    return [str(p) for p in files]


def exports(name: str) -> list[str]:
    root = run_dir(name) / "export"
    if not root.exists():
        return []
    return [str(p) for p in sorted(root.glob("*.safetensors"))]


def list_runs() -> list[dict]:
    """扫描 runs/moss/*，返回每个运行的摘要。"""
    if not RUNS_DIR.exists():
        return []
    out = []
    for folder in sorted(RUNS_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not folder.is_dir():
            continue
        rows = read_metrics(folder.name, limit=200)
        last = rows[-1] if rows else {}
        out.append(
            {
                "运行": folder.name,
                "步数": last.get("step", 0) or 0,
                "loss": round(last["loss"], 5) if isinstance(last.get("loss"), float) else last.get("loss"),
                "lr": last.get("lr"),
                "tok/s": last.get("tokens_per_s"),
                "checkpoints": len(checkpoints(folder.name)),
                "最近更新": time.strftime("%Y-%m-%d %H:%M", time.localtime(folder.stat().st_mtime)),
            }
        )
    return out


def preview_config(name: str, limit: int = 400) -> str:
    """预览训练配置文本（截断，避免整份长配置塞满页面）。"""
    path = config_paths(name)[0]
    if not path.exists():
        return f"配置不存在：{path}"
    text = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if len(text) > limit:
        text = text[:limit] + [f"... （共 {len(text)} 行，已截断）"]
    return "\n".join(text)


# ============================ TensorBoard（旁路） ============================
# 训练本身不写 TensorBoard 事件文件：webui/tb.py 读 runs/moss/<run>/metrics.jsonl 另存一份，
# 并在它自己的进程里提供 TensorBoard 服务。只监听本机。
TB_TAG = "tensorboard"
TB_SCRIPT = REPO / "webui" / "tb.py"


def tb_port() -> int:
    return int(os.environ.get("KM_TB_PORT", "6006"))


def tb_url(port: int | None = None) -> str:
    return f"http://127.0.0.1:{tb_port() if port is None else port}"


def tb_hostport(port: int | None = None) -> str:
    """界面地址栏里显示的短形式：`127.0.0.1:6006`。"""
    return f"127.0.0.1:{tb_port() if port is None else port}"


def tb_installed() -> bool:
    """当前解释器里装没装 tensorboard（只查包的位置，不 import：import 要好几秒）。"""
    return importlib.util.find_spec("tensorboard") is not None


def tb_version() -> str:
    try:
        return importlib.metadata.version("tensorboard")
    except importlib.metadata.PackageNotFoundError:
        return ""


def tb_cmd(port: int | None = None) -> list[str]:
    """启动旁路进程：同步 metrics.jsonl，并在它的进程里提供 TensorBoard 服务。"""
    return [PYTHON, str(TB_SCRIPT), "--port", str(tb_port() if port is None else port)]


def port_open(port: int) -> bool:
    """本机端口上是否已经有服务在监听。"""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def tb_port_open() -> bool:
    """TensorBoard 是否已经在监听（包括界面重启之前启动的那个）。"""
    return port_open(tb_port())


def running(tag: str) -> bool:
    """某个流式任务的进程是否还在运行。"""
    proc = _STREAMS.get(tag)
    return proc is not None and proc.poll() is None


def tb_logdir(url: str) -> str | None:
    """`url` 上是不是 TensorBoard；是则返回它正在显示的事件目录，否则返回 None。"""
    try:
        with urllib.request.urlopen(f"{url}/data/logdir", timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (OSError, ValueError):
        return None
    logdir = data.get("logdir") if isinstance(data, dict) else None
    return logdir if isinstance(logdir, str) and logdir else None


def _pid_on_port(port: int) -> int | None:
    """监听本机 `port` 的进程 PID（Windows 的 netstat）；找不到返回 None。"""
    try:
        result = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True, text=True, errors="replace", timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(
        rf"^\s*TCP\s+\S+:{port}\s+\S+\s+LISTENING\s+(\d+)",
        result.stdout, re.MULTILINE,
    )
    return int(match.group(1)) if match else None


def _kill_tree(pid: int) -> None:
    """结束进程及其子进程树。taskkill 的输出是系统编码（GBK），按 UTF-8 解会报错，所以替换着读。"""
    subprocess.run(
        ["taskkill", "/F", "/T", "/PID", str(pid)],
        capture_output=True, text=True, errors="replace",
    )


def _wait_port_closed(port: int, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while port_open(port) and time.monotonic() < deadline:
        time.sleep(0.1)


def tb_stop(port: int | None = None) -> str:
    """结束 TensorBoard（同步和它在同一个进程里），返回给界面显示的说明。"""
    port = tb_port() if port is None else port
    proc = _STREAMS.get(TB_TAG)
    if proc is not None and proc.poll() is None:  # 本界面启动的，进程还记着
        _kill_tree(proc.pid)
        _wait_port_closed(port)
        return "已停止 TensorBoard。"
    if not port_open(port):
        return "TensorBoard 没有在运行。"
    # 界面重启之前启动的那个：进程已经不归本界面管，只能按端口找。
    if tb_logdir(tb_url(port)) is None:
        return f"端口 {port} 上运行的不是 TensorBoard（被其他程序占用），没有处理。"
    pid = _pid_on_port(port)
    if pid is None:
        return f"TensorBoard 在运行（{tb_url(port)}），但找不到它的进程，请手动关闭。"
    _kill_tree(pid)
    _wait_port_closed(port)
    return "已停止 TensorBoard（界面重启之前启动的那个）。"


# ======================= 启动前自检（参数契约） =======================
# 界面实际传给各脚本的 --set 参数名；上游改名后这里会显式报出来。
TRAIN_KNOBS = ("LR", "STEPS", "SAMPLE_EVERY", "SAVE_EVERY", "KEEP_LAST", "MEMORY_PROFILE")
SAMPLE_KNOBS = (
    "WEIGHTS", "PROMPT", "NEGATIVE", "ADAPTERS", "OUT",
    "STEPS", "CFG", "SIZES", "SEED_BASE", "PRECISION",
)
EXPORT_KNOBS = ("WEIGHTS", "ADAPTER", "OUT", "FORMAT")
CONFIG_FLAGS = (
    "--weights", "--data", "--source", "--algo",
    "--steps", "--name", "--vram", "--precision", "--prompt", "--force",
)

_KNOB_CACHE: dict[str, tuple[float, set[str]]] = {}
_CLI_FLAGS: set[str] | None = None


def script_knobs(script_rel: str) -> set[str]:
    """静态读取脚本模块级大写变量名（不执行脚本）；按 mtime 缓存。"""
    path = REPO / script_rel
    if not path.exists():
        return set()
    mtime = path.stat().st_mtime
    cached = _KNOB_CACHE.get(script_rel)
    if cached and cached[0] == mtime:
        return cached[1]
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return set()
    names: set[str] = set()
    for node in tree.body:
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        for target in targets:
            if isinstance(target, ast.Name) and target.id.isupper():
                names.add(target.id)
    _KNOB_CACHE[script_rel] = (mtime, names)
    return names


def missing_knobs(script_rel: str, needed: tuple[str, ...]) -> list[str]:
    """脚本里已不存在的参数名。"""
    have = script_knobs(script_rel)
    return [name for name in needed if name not in have]


def config_cli_flags() -> set[str]:
    """`kohakumoss-config new train --help` 暴露的参数（进程内缓存）。"""
    global _CLI_FLAGS
    if _CLI_FLAGS is None:
        try:
            result = subprocess.run(
                [KMCONFIG, "new", "train", "--help"],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=180, env=child_env(),
            )
            _CLI_FLAGS = set(re.findall(r"--[a-z][a-z0-9-]*", result.stdout))
        except (OSError, subprocess.SubprocessError):
            _CLI_FLAGS = set()
    return _CLI_FLAGS


def _executable_ok(path: str) -> bool:
    return Path(path).exists()


def selfcheck() -> tuple[bool, str]:
    """检查虚拟环境、入口脚本、参数契约与配置 CLI；返回 (是否全部通过, Markdown)。"""
    issues: list[str] = []
    notes: list[str] = []
    lines: list[str] = []

    def ok(text: str) -> None:
        lines.append(f"- ✅ {text}")

    def bad(text: str, hint: str = "") -> None:
        issues.append(text)
        lines.append(f"- ❌ {text}" + (f"（{hint}）" if hint else ""))

    def warn(text: str, hint: str = "") -> None:
        """可选项缺失：只提醒，不算自检失败。"""
        notes.append(text)
        lines.append(f"- ⚠️ {text}" + (f"（{hint}）" if hint else ""))

    # 1. 可执行入口
    if _executable_ok(PYTHON):
        ok("虚拟环境 python")
    else:
        bad("虚拟环境 python 缺失", f"{PYTHON}")
    for label, exe in (("kogine", KOGINE), ("kohakumoss-config", KMCONFIG), ("kohakumoss-doctor", DOCTOR)):
        if _executable_ok(exe):
            ok(f"{label} 可执行文件")
        else:
            bad(f"{label} 缺失", "重新执行安装脚本")

    # 2. 入口脚本
    for script in (TRAIN_SCRIPT, SAMPLE_SCRIPT, EXPORT_SCRIPT, *DATA_SCRIPTS.values()):
        if (REPO / script).exists():
            ok(f"脚本 {script}")
        else:
            bad(f"脚本不存在：{script}", "上游可能调整了目录结构")

    # 3. --set 参数契约
    for script, needed in (
        (TRAIN_SCRIPT, TRAIN_KNOBS),
        (SAMPLE_SCRIPT, SAMPLE_KNOBS),
        (EXPORT_SCRIPT, EXPORT_KNOBS),
    ):
        if not (REPO / script).exists():
            continue
        missing = missing_knobs(script, needed)
        if missing:
            bad(
                f"{Path(script).name} 缺少参数：{', '.join(missing)}",
                "上游可能改名，请更新 webui/km.py 对应常量",
            )
        else:
            ok(f"{Path(script).name} 参数契约匹配")

    # 4. 配置生成 CLI
    flags = config_cli_flags()
    if not flags:
        bad("无法读取 kohakumoss-config 的帮助信息", "检查虚拟环境是否完整")
    else:
        missing = [f for f in CONFIG_FLAGS if f not in flags]
        if missing:
            bad(f"kohakumoss-config 缺少参数：{', '.join(missing)}", "上游可能改动配置 CLI")
        else:
            ok("kohakumoss-config 参数契约匹配")

    # 5. 高级参数表依赖的参数清单
    count = len(train_knob_meta())
    if count:
        ok(f"训练脚本参数清单可解析（{count} 项）")
    else:
        bad("无法解析训练脚本参数清单", "高级参数表将不可用")

    # 6. TensorBoard（可选功能：没装不影响训练，只提醒）
    if tb_installed():
        ok(f"tensorboard {tb_version()} 已安装")
    else:
        warn(
            "未安装 tensorboard",
            "「训练监控」页的 TensorBoard 按钮不可用；安装："
            "uv pip install --python .venv\\Scripts\\python.exe tensorboard",
        )

    passed = not issues
    head = "启动前自检：" + ("✅ 全部通过" if passed else f"❌ {len(issues)} 项需要处理")
    if notes:
        head += f"（{len(notes)} 项提醒）"
    return passed, head + "\n" + "\n".join(lines)


def guard(kind: str) -> str | None:
    """执行动作前的快速拦截；返回错误说明，None 表示可以继续。"""
    def missing_script(script: str) -> str:
        return f"缺少脚本：{script}，上游可能调整了目录结构。"

    if kind == "config":
        missing = missing_knobs(TRAIN_SCRIPT, ("WEIGHTS", "DATASETS", "RUN_NAME", "STEPS"))
        if not (REPO / TRAIN_SCRIPT).exists():
            return missing_script(TRAIN_SCRIPT)
        if missing:
            return (
                f"{Path(TRAIN_SCRIPT).name} 已不包含参数：{', '.join(missing)}。\n"
                "上游可能重命名了参数，请更新 webui/km.py 中的参数清单。"
            )
        for script in DATA_SCRIPTS.values():
            if not (REPO / script).exists():
                return missing_script(script)
        return None

    pairs = {
        "train": (TRAIN_SCRIPT, TRAIN_KNOBS),
        "sample": (SAMPLE_SCRIPT, SAMPLE_KNOBS),
        "export": (EXPORT_SCRIPT, EXPORT_KNOBS),
    }
    if kind == "data":
        for script in DATA_SCRIPTS.values():
            if not (REPO / script).exists():
                return missing_script(script)
        return None
    pair = pairs.get(kind)
    if not pair:
        return None
    script, needed = pair
    if not (REPO / script).exists():
        return missing_script(script)
    missing = missing_knobs(script, needed)
    if missing:
        return (
            f"{Path(script).name} 已不包含参数：{', '.join(missing)}。\n"
            "上游可能重命名了参数，请更新 webui/km.py 中的参数清单。"
        )
    return None


# ======================= 训练参数清单（AST 静态解析） =======================
_SECTION_RE = re.compile(r"^#\s*=+\s*(.+?)\s*=+$")
_KNOB_META_CACHE: tuple[float, list[dict]] | None = None


def train_knob_meta() -> list[dict]:
    """解析训练脚本的模块级大写变量，返回
    [{"name", "section", "kind", "default_text"}, ...]。

    kind 取值：bool / int / float / str / literal（列表、元组、字典、None）/
    raw（无法静态求值的表达式，按源码文本处理）。按文件 mtime 缓存。
    """
    global _KNOB_META_CACHE
    path = REPO / TRAIN_SCRIPT
    if not path.exists():
        return []
    mtime = path.stat().st_mtime
    if _KNOB_META_CACHE and _KNOB_META_CACHE[0] == mtime:
        return _KNOB_META_CACHE[1]

    src = path.read_text(encoding="utf-8", errors="replace")
    tree = ast.parse(src)
    section_at: dict[int, str] = {}
    current = "OTHER"
    for lineno, line in enumerate(src.splitlines(), start=1):
        match = _SECTION_RE.match(line.strip())
        if match:
            current = match.group(1).strip().upper()
        section_at[lineno] = current

    out: list[dict] = []
    for node in tree.body:
        targets: list = []
        value = None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        if value is None:
            continue
        for target in targets:
            if not (isinstance(target, ast.Name) and target.id.isupper()):
                continue
            meta = {"name": target.id, "section": section_at.get(node.lineno, "OTHER")}
            try:
                parsed = ast.literal_eval(value)
            except (ValueError, SyntaxError, TypeError):
                meta.update(kind="raw", default_text=(ast.get_source_segment(src, value) or "").strip())
            else:
                if isinstance(parsed, bool):
                    meta.update(kind="bool", default_text=str(parsed))
                elif isinstance(parsed, int):
                    meta.update(kind="int", default_text=str(parsed))
                elif isinstance(parsed, float):
                    meta.update(kind="float", default_text=repr(parsed))
                elif isinstance(parsed, str):
                    meta.update(kind="str", default_text=parsed)
                else:
                    meta.update(kind="literal", default_text=repr(parsed))
            out.append(meta)

    _KNOB_META_CACHE = (mtime, out)
    return out


def convert_knob(kind: str, text: str):
    """把界面里的文本按参数类型转换成 Python 值（供 --set 序列化）。"""
    text = text.strip()
    if kind == "int":
        return int(text)
    if kind == "float":
        return float(text)
    if kind == "bool":
        low = text.lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off"):
            return False
        raise ValueError("布尔值请填 True 或 False")
    if kind == "str":
        if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
            parsed = ast.literal_eval(text)
            return parsed if isinstance(parsed, str) else text
        return text
    return ast.literal_eval(text)


# ======================= 训练配置的层（AST 静态读取） =======================
# 训练页常用参数对应的配置参数名
TRAIN_KNOB_NAMES = (
    "LR", "SCHEDULE", "DIM", "ALPHA", "SAMPLE_EVERY", "SAMPLE_STEPS", "SAVE_EVERY",
    "KEEP_LAST", "SAVE_FORMAT", "RESUME", "INIT_FROM", "MEMORY_PROFILE", "OPTIMIZER",
    "BETAS", "WEIGHT_DECAY", "GRAD_ACC", "BATCHING", "MAX_TOKENS", "BATCH_SIZE",
)
_VRAM_RE = re.compile(r"vram_(\d+)g(_full)?")
# 与上游 presets.VRAM_TOLERANCE 相同：容量比层的大小少不到 5% 也算容得下
_VRAM_TOLERANCE = 0.05


def config_knobs(path, _seen=frozenset()) -> dict:
    """一个配置文件生效的字面量参数：先按顺序叠它 use_config 的各层，再叠它自己的赋值
    （与 kohakumoss-config / kogine 的叠放规则一致，见 docs/guides/configs.md）。
    只做静态解析、不执行代码；求不出字面量的赋值跳过。返回 {参数名: (Python 值, 源码写法)}。"""
    path = Path(path)
    if not path.is_file():
        return {}
    resolved = path.resolve()
    if resolved in _seen:  # use_config 成环
        return {}
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
    except (OSError, SyntaxError):
        return {}
    out: dict = {}
    for node in tree.body:
        call = node.value if isinstance(node, ast.Expr) else None
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "use_config":
            arg = call.args[0] if call.args else None
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                target = Path(arg.value)
                out.update(config_knobs(target if target.is_absolute() else path.parent / target, _seen | {resolved}))
            continue
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        try:
            literal = ast.literal_eval(value)
        except (ValueError, SyntaxError, TypeError):
            continue
        text = (ast.get_source_segment(source, value) or "").strip()
        out.update({t.id: (literal, text) for t in targets if isinstance(t, ast.Name) and t.id.isupper()})
    return out


def vram_layer(algo: str, vram: str) -> Path | None:
    """按 `kohakumoss-config new train` 的规则（上游 presets.vram_layer）选显存层：
    取显卡容量容得下的最大一层，full 微调只有 24g_full。auto 取决于检测到的显卡，
    容量比最小的一层还小或比最大的一层还大时也不叠显存层，这些情况都返回 None。"""
    try:
        size = float(vram)
    except (TypeError, ValueError):
        return None
    full = algo == "full"
    matches = (_VRAM_RE.fullmatch(p.stem) for p in (REPO / "configs" / "moss" / "vram").glob("vram_*.py"))
    sizes = sorted(int(m.group(1)) for m in matches if m and bool(m.group(2)) == full)
    fits = [s for s in sizes if size >= s * (1 - _VRAM_TOLERANCE)]
    if not fits or size > sizes[-1]:
        return None
    return REPO / "configs" / "moss" / "vram" / f"vram_{max(fits)}g{'_full' if full else ''}.py"


def train_config_knobs(run_name: str, algo: str, vram: str) -> tuple[dict, str]:
    """训练页留空（沿用配置）时，训练配置会给 TRAIN_KNOB_NAMES 各参数的值。

    已生成 configs/user/<运行名>.py 就读它（沿 use_config 叠各层）；否则按
    `kohakumoss-config new train` 的规则叠：基础层（full 用 base_full）→ 算法层 → 显存层。
    各层都没写的参数取训练脚本自己的默认值。没叠显存层时（auto，或容量不合适），
    MEMORY_PROFILE / MAX_TOKENS 取决于检测到的显卡：基础层里写的值会被显存层覆盖，不算数，不返回。
    返回 ({参数名: (值, 源码写法)}, 取值来源的说明)。"""
    root = REPO / "configs" / "moss"
    config = config_paths(run_name)[0]
    vram_file = None
    if config.is_file():
        layers = [config]
        source = f"已生成的配置 {config.name}"
    else:
        layers = [root / "_base" / ("base_full.py" if algo == "full" else "base_lora.py")]
        if (root / "algo" / f"algo_{algo}.py").is_file():
            layers.append(root / "algo" / f"algo_{algo}.py")
        vram_file = vram_layer(algo, vram)
        if vram_file:  # full 的 24g_full 会把优化器换回 AdamW，和生成器一样叠在算法层之后
            layers.append(vram_file)
        source = "预设层 " + " → ".join(p.stem for p in layers)
    knobs: dict = {}
    for layer in layers:
        knobs.update(config_knobs(layer))
    script = {m["name"]: m for m in train_knob_meta()}
    out = {}
    for name in TRAIN_KNOB_NAMES:
        if name in knobs:
            out[name] = knobs[name]
        elif name in script:
            meta = script[name]
            out[name] = (convert_knob(meta["kind"], meta["default_text"]), meta["default_text"])
    if not config.is_file() and not vram_file:
        for name in ("MEMORY_PROFILE", "MAX_TOKENS"):
            out.pop(name, None)
    return out, source


MODEL_FILE_PATTERNS = "*.safetensors;*.ckpt;*.pt;*.pth;*.bin;*.gguf"

# 使用 Windows Vista+ 的系统文件对话框（IFileOpenDialog）选文件夹，
# 外观与系统「打开」对话框一致，替代老式 FolderBrowserDialog 的树状窗口。
_FOLDER_PICKER_TYPE = r"""
using System;
using System.Runtime.InteropServices;

public static class KMFolderPicker
{
    [ComImport, Guid("DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7")]
    private class FileOpenDialog { }

    [ComImport, Guid("d57c7288-d4ad-4768-be02-9d969532d960"),
     InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IFileOpenDialog
    {
        [PreserveSig] int Show(IntPtr hwndParent);
        void SetFileTypes(uint cFileTypes, IntPtr rgFilterSpec);
        void SetFileTypeIndex(uint iFileType);
        void GetFileTypeIndex(out uint piFileType);
        void Advise(IntPtr pfde, out uint pdwCookie);
        void Unadvise(uint dwCookie);
        void SetOptions(uint fos);
        void GetOptions(out uint pfos);
        void SetDefaultFolder(IShellItem psi);
        void SetFolder(IShellItem psi);
        void GetFolder(out IShellItem ppsi);
        void GetCurrentSelection(out IShellItem ppsi);
        void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string pszName);
        void GetFileName([MarshalAs(UnmanagedType.LPWStr)] out string pszName);
        void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string pszTitle);
        void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string pszText);
        void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string pszLabel);
        void GetResult(out IShellItem ppsi);
        void AddPlace(IShellItem psi, int fdap);
        void SetDefaultExtension([MarshalAs(UnmanagedType.LPWStr)] string pszDefaultExtension);
        void Close(int hr);
        void SetClientGuid(ref Guid guid);
        void ClearClientData();
        void SetFilter(IntPtr pFilter);
        void GetResults(out IntPtr ppenum);
        void GetSelectedItems(out IntPtr ppsai);
    }

    [ComImport, Guid("43826d1e-e718-42ee-bc55-a1e261c37bfe"),
     InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IShellItem
    {
        void BindToHandler(IntPtr pbc, ref Guid bhid, ref Guid riid, out IntPtr ppv);
        void GetParent(out IShellItem ppsi);
        void GetDisplayName(uint sigdnName, out IntPtr ppszName);
        void GetAttributes(uint sfgaoMask, out uint psfgaoAttribs);
        void Compare(IShellItem psi, uint hint, out int piOrder);
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    private static extern int SHCreateItemFromParsingName(
        string pszPath, IntPtr pbc, ref Guid riid, out IShellItem ppv);

    public static string PickFolder(string title, string initial)
    {
        IFileOpenDialog dlg = null;
        try
        {
            dlg = (IFileOpenDialog)new FileOpenDialog();
            uint options;
            dlg.GetOptions(out options);
            dlg.SetOptions(options | 0x00000020u | 0x00000040u); // FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM
            if (!string.IsNullOrEmpty(title)) dlg.SetTitle(title);
            if (!string.IsNullOrEmpty(initial))
            {
                Guid iid = typeof(IShellItem).GUID;
                IShellItem folder;
                if (SHCreateItemFromParsingName(initial, IntPtr.Zero, ref iid, out folder) == 0)
                {
                    try { dlg.SetFolder(folder); }
                    finally { Marshal.ReleaseComObject(folder); }
                }
            }
            if (dlg.Show(IntPtr.Zero) != 0) return string.Empty;
            IShellItem item;
            dlg.GetResult(out item);
            try
            {
                IntPtr name;
                item.GetDisplayName(0x80058000u, out name); // SIGDN_FILESYSPATH
                try { return Marshal.PtrToStringUni(name) ?? string.Empty; }
                finally { Marshal.FreeCoTaskMem(name); }
            }
            finally { Marshal.ReleaseComObject(item); }
        }
        catch (Exception) { return string.Empty; }
        finally { if (dlg != null) Marshal.ReleaseComObject(dlg); }
    }
}
"""


def _start_dir(start: str) -> str:
    """把界面里的路径转成对话框初始目录；文件则取其所在目录，无效则退回仓库根。"""
    raw = (start or "").strip()
    try:
        path = Path(raw).expanduser() if raw else REPO
        if not path.is_absolute():
            path = REPO / path
        if path.is_file():
            path = path.parent
        return str(path) if path.is_dir() else str(REPO)
    except (OSError, ValueError):
        return str(REPO)


def _run_powershell(script: str) -> str:
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=600, env=child_env(),
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip()


def pick_path(mode: str = "file", start: str = "") -> str:
    """弹出 Windows 系统选择框，返回所选路径；取消或失败返回空串。

    mode:
      "file" 系统「打开」对话框，选择模型文件（model / text_encoder / vae）；
      "dir"  同为资源管理器风格的系统窗口，只能选择文件夹（数据集目录）。
    """
    begin = _start_dir(start).replace("'", "''")
    prelude = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8;"
    )
    if mode == "dir":
        script = prelude + (
            "Add-Type -TypeDefinition @'\n" + _FOLDER_PICKER_TYPE + "\n'@;"
            f"[Console]::Out.Write([KMFolderPicker]::PickFolder('选择文件夹', '{begin}'))"
        )
    else:
        script = prelude + (
            "$d = New-Object System.Windows.Forms.OpenFileDialog;"
            "$d.Title = '选择模型文件';"
            f"$d.Filter = '模型文件|{MODEL_FILE_PATTERNS}|所有文件 (*.*)|*.*';"
            "$d.CheckFileExists = $true;"
            f"$d.InitialDirectory = '{begin}';"
            "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) "
            "{ [Console]::Out.Write($d.FileName) }"
        )
    return _run_powershell(script)
