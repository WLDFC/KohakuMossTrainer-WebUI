"""KohakuMossTrainer-WebUI 启动入口。

界面按职责拆分在 webui/ 下的模块里：
- ui_consts.py        常量、选项列表与中文对照
- ui_style.py         CSS 与页面脚本
- handlers_common.py  处理函数共用的小工具
- handlers_params.py  配置页、高级参数表与参数方案的处理函数
- handlers_tasks.py   数据准备、训练、采样、导出、运行记录、TensorBoard 的处理函数
- ui_build.py         界面布局与事件绑定
- help_text.py        参数说明文字

启动：
    .venv\\Scripts\\python.exe webui\\app.py
或双击/运行仓库根目录的 start_webui.ps1。

下面保留原有名字的再导出，旧脚本仍可用 `import app; app.build()`、`app.DEFAULTS` 等。
"""

from __future__ import annotations

import os

import gradio as gr

import km
from ui_style import CSS, _page_js
from ui_build import build

# ---- 兼容旧入口：原 app.py 里定义的名字 ----
from ui_consts import (
    ADAPTER_RE, ADV_COLUMNS, ADV_EXCLUDED, ALL_GROUPS, ALGOS, BASE_PRECISIONS,
    BATCHINGS, CAPTION_TEMPLATES, DEFAULT_PRESET, DEFAULTS, FORMATS, KNOB_ZH,
    NAME_RE, OPTIMIZERS, PRESET_KEYS, PRECISIONS, PROFILES, REPEAT_PREFIXES,
    RESOLUTION_MODES, SIZE_RE, SOURCES, TRAIN_KEYS, TRAIN_KNOBS,
    TRAIN_TEXT_KEYS, UI_KEYS, UPSCALES, USE_CONFIG, VRAMS,
)
from ui_style import BUILD_FILE, FOLDER_ICON, _FIT_JS, _HELP_JS, _RELOAD_JS, _dev_reload_js
from handlers_common import (
    _busy, _encoder_overrides, _extra_overrides, _parse_adapters, _resolve, _valid_name,
)
from handlers_params import (
    _adv_df, _adv_meta, _adv_rows, _adv_values, _advanced_overrides, _apply_ui,
    _caption_knobs, _dataset_updates, _default_status, _empty_apply, _knob_key,
    _knob_label, _loaded_status, _preset_names, _preset_update, _resolution_knobs,
    _train_defaults, _ui_state, _ui_text, adv_groups, on_adv_edit, on_adv_filter,
    on_adv_reset, on_check_config, on_doctor, on_export_ui, on_generate,
    on_import_ui, on_load_ui, on_preview, on_preset_init, on_preset_refresh,
    on_save_ui, on_ui_preview,
)
from handlers_tasks import (
    TB_IDLE, _common_overrides, _data_button, _data_stream, _log_text,
    _open_in_browser, _tb_link, _train_overrides, on_data_all, on_data_one,
    on_export, on_monitor, on_refresh_checkpoints, on_refresh_runs, on_sample,
    on_stop, on_tb_start, on_tb_stop, on_train,
)
from ui_build import _help_icon, _path_field, _pick, _set_row, _set_text


def _bypass_local_proxy() -> None:
    """让本机地址绕过 Windows 系统代理。

    Windows 开了系统代理（注册表 ProxyEnable=1，如 Clash 的 127.0.0.1:7890）时，
    urllib/httpx 会从注册表读到代理，但不读 ProxyOverride 里的 127.*，
    Gradio 启动自检 http://127.0.0.1:<port>/gradio_api/startup-events 会被发给代理而得到 502。
    显式设置 NO_PROXY 后，urllib 优先使用环境变量，不再只看注册表。
    """
    hosts = "127.0.0.1,localhost,::1"
    for key in ("NO_PROXY", "no_proxy"):
        cur = os.environ.get(key, "").strip()
        os.environ[key] = f"{cur},{hosts}" if cur else hosts


def main() -> None:
    _bypass_local_proxy()
    port = int(os.environ.get("KM_WEBUI_PORT", "7860"))
    inbrowser = os.environ.get("KM_WEBUI_BROWSER", "1") != "0"
    demo = build().queue(default_concurrency_limit=8)
    demo.launch(
        server_name="127.0.0.1",
        server_port=port,
        inbrowser=inbrowser,
        show_error=True,
        theme=gr.themes.Soft(),
        css=CSS,
        js=_page_js(),
        allowed_paths=[str(km.REPO)],
    )


if __name__ == "__main__":
    main()
