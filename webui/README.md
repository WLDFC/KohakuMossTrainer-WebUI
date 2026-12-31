# KohakuMossTrainer-WebUI 维护说明

本目录是**独立于上游仓库的本地 WebUI 层**：`webui/`、三个 `start_webui*` 脚本、`install_deps.bat`
和 `tools/release/` 现已全部提交进本仓库（2026-12-31 起仓库是独立的公开 GitHub 仓库
`WLDFC/KohakuMossTrainer-WebUI`，`origin` 指向它，历史为单提交 `526fd12` + `9226d26`，不再从上游 `git pull`；
上游英文说明存档在 `docs/upstream-README.md`，README 配图在 `docs/assets/`）。
`.gitignore` 排除了 `webui/assets/build_id.txt`、`.mimosa/`（本机安全扫描工具生成）与 `.screenshots/`；
`dist/` 是发版打包产物（已 gitignore），都不属于 WebUI。

本文对 Gradio 行为的描述基于 2026-12 在 gradio 6.33.0、tensorboard 2.22.0 上的实测，升级后值得复核。

## 目录与职责

| 文件 | 职责 |
|---|---|
| `webui/app.py` | 启动入口：`main()` 启动 Gradio 服务；再导出原有名字（`build` / `DEFAULTS` / `_busy` / `on_*` 等），旧脚本仍可用 `import app; app.build()` |
| `webui/ui_build.py` | Gradio 界面：七个标签页、事件绑定、参数行辅助函数（`_set_row` / `_set_text` / `_path_field` / `_pick`）与 `build()` |
| `webui/ui_consts.py` | 常量与选项列表（`ALGOS` / `UI_KEYS` / `TRAIN_KEYS` / `DEFAULTS` / `KNOB_ZH` 等），纯数据 |
| `webui/ui_style.py` | `CSS` 与页面脚本（`_FIT_JS` / `_HELP_JS` / `_LIGHTBOX_JS` / `_page_js` / 开发模式自动刷新） |
| `webui/handlers_common.py` | 处理函数共用小工具：`_valid_name` / `_busy` / `_resolve` / `_parse_adapters` / `_extra_overrides` / `_encoder_overrides` |
| `webui/handlers_params.py` | 配置页、高级参数表、参数方案、启动自动载入/自动生成/自动回写、校验/预览配置的处理函数 |
| `webui/handlers_tasks.py` | 数据准备、训练、采样、导出、运行记录、TensorBoard 的处理函数 |
| `webui/help_text.py` | 每个参数的说明文字（点标签旁「?」弹出的内容）：一个 `HELP` 字典，纯数据，`ui_build.py` 按 key 取用 |
| `webui/km.py` | 后端辅助层，不 import gradio：命令拼装、子进程执行与登记、产物解析、训练状态、启动前自检、系统对话框选路径、界面参数存取、TensorBoard 启停、静态读取训练配置的层（「默认参数」的取值来源）、把数据设置、预设层和单个模型文件的三个路径写回生成的配置（`patch_data_config` / `patch_layers` / `patch_knobs` / `patch_single_file`） |
| `webui/tb.py` | TensorBoard 旁路：把 `runs/moss/<run>/metrics.jsonl` 增量转存成事件文件（`runs/tensorboard/<run>/`），并在自己进程里提供 TensorBoard 服务；可脱离界面单独运行 |
| `webui/dev.py` | 开发模式：监视 `webui/` 改动并重启后端，改写构建号触发页面自动刷新 |
| `webui/assets/build_id.txt` | 开发模式的构建号，每次重启就绪后改写（已加入 `.gitignore`） |
| `webui/assets/icons/folder.svg` | 路径输入框的白色线条文件夹图标 |
| `webui/assets/fonts/` | 空目录，没有在用（界面用的是系统字体），可以删 |
| `start_webui.bat` / `start_webui.ps1` | 启动脚本（Windows，提示用英文避免 GBK 乱码） |
| `start_webui_dev.bat` | 开发模式启动（改代码后页面自动刷新） |

虚拟环境：仓库根目录 `.venv`（Python 3.12，由 uv 管理、没有 pip）。WebUI 额外依赖 `gradio`、`pandas`，
以及可选的 `tensorboard`（没装时只是「训练监控」页的 TensorBoard 按钮不可用，自检里是一条提醒）。
`install_deps.bat`（`scripts/install/install.ps1` 末尾）已自动安装这三个包，重跑一次即可补齐；
手动装包用 `uv pip install --python .venv\Scripts\python.exe <包名>`。

## 启动与验证

```powershell
.\start_webui.bat                                  # http://127.0.0.1:7860
# 或
.venv\Scripts\python.exe webui\app.py

# 开发模式：改 webui\ 下的代码文件自动重启后端，页面自动刷新
.\start_webui_dev.bat
# 或
.venv\Scripts\python.exe webui\dev.py

# TensorBoard（不经过界面）：同步指标并启动服务，默认 http://127.0.0.1:6006
.venv\Scripts\python.exe webui\tb.py
# 只把现有 metrics.jsonl 转存成事件文件，不启动服务
.venv\Scripts\python.exe webui\tb.py --once
```

环境变量与参数：

- `KM_WEBUI_PORT`（WebUI 端口，默认 7860）、`KM_WEBUI_BROWSER=0`（WebUI 和 `tb.py` 都不自动开浏览器）、
  `KM_TB_PORT`（TensorBoard 端口，默认 6006）。
- `tb.py` 另外接受 `--port`、`--interval`（同步间隔秒数，默认 3）、`--runs`（运行目录，默认 `runs/moss`）、
  `--logdir`（事件文件目录，默认 `runs/tensorboard`）、`--once`、`--no-browser`。

开发模式的机制：`dev.py` 监视 `webui/` 下的 `.py/.svg/.css/.js/.json/.html`（忽略 `build_id.txt`
与 `__pycache__`），有改动就结束旧进程重新拉起；**新进程真正监听端口后**才改写
`assets/build_id.txt`，页面脚本每 1.5 秒读一次该文件，值变了就 `location.reload()`，
所以不会刷新到还没起来的服务上。刷新脚本只在 `KM_WEBUI_DEV=1`（由 `dev.py` 设置）时注入，
直接跑 `app.py` 完全不受影响。

开发模式三条注意：

1. 启动前先关掉正在运行的 WebUI，端口被占用会直接提示退出。
2. 它靠重启进程生效，只适合调界面。重启只结束界面进程，界面启动的子进程不会跟着结束：
   - 正在跑的训练会继续在后台跑，但新界面不再持有它的进程登记：状态行只能按指标推断，
     「停止训练」对它无效（会提示「没有正在运行的任务」），要停只能在任务管理器里结束。
   - TensorBoard（`tb.py`）照常运行，新界面按端口认出它，地址栏恢复，「停止」也仍然有效。
3. 有人正在用开发模式时，每保存一次 `webui/*.py` 都会触发一次重启。agent 改代码前先确认没有任务在跑。

快速验证（不打开浏览器）：

```powershell
.venv\Scripts\python.exe -c "import sys; sys.path.insert(0,'webui'); import app; app.build(); print('ok')"
.venv\Scripts\python.exe -c "import sys; sys.path.insert(0,'webui'); import km; print(km.selfcheck()[0])"
```

## 使用流程

上游把一次训练拆成「生成配置 → 检查数据集 → 缓存文本 → 缓存潜变量 → 训练」五条命令（上游 `README.md` 的快速开始）。
配置现在由前端自动维护，界面上不再有「生成配置」按钮，最少两次点击：

1. **「1. 配置」**：页面启动时自动载入与当前 `run_name` 同名的已保存方案（`configs/user/<run>_ui.json`）；
   没有方案缓存但已有 `configs/user/<run>.py` 时从配置反推回填配置页；两者都没有就保持默认界面。
   修改配置页任意参数都会自动写回 `configs/user/<运行名>.py`（覆盖数据集路径/格式/标注、验证集目录与验证间隔、`CAPTION`（含 `tag_dropout`）、`TEXT_DROP`、
   `PRESET` / `TRAIN_TEXT_REFINER` / `DORA`、`SEED` / `FLIP`、步数、分辨率与分桶、`model`/`text_encoder`/`vae`、算法/显存/精度预设层、训练内采样的提示词 / `SAMPLE_CFG` / `SAMPLE_NEGATIVE`）；配置文件或 `<运行名>_data.py`
   不存在且 model、数据集路径有效时自动生成一次（首次约 28 秒，过程写入执行日志）。日志末尾会带中文「校验通过 / 校验失败」。
   训练步数（`STEPS`）和分辨率/分桶都在配置页设置并写进配置，训练页没有步数覆盖入口。
   「校验配置」「预览配置」只用于检查和查看（预览会展开「配置预览」折叠区，并把内容写到执行日志）。
   验证集：顶层「验证集目录」（可选，留空 = 不启用，固定按 `folder` 递归扫描）写入 `VALIDATION['datasets']`，
   配置页「验证间隔 validate_every（步）」写入 `VALIDATE_EVERY`（0 = 关闭验证）；验证集沿用训练集的标注 / CAPTION / 分辨率设置，
   图片同样要有 `.txt` / `.caption` 标注，不能与训练集目录相同或互相包含；`VALIDATION` 里用户改过的 `sigmas` / `seed` / `batches` 会保留。
2. **「2. 数据准备」→「全部执行」**：依次运行检查数据集、缓存文本、缓存潜变量，哪一步失败就停在那一步。
   日志里的 `catalog: N images` 和 `"rows": N` 是数据集里的图片数。三个单独的按钮用于只重跑其中一步。
   配置了验证集时，「缓存文本」「缓存潜变量」会在训练集之后再对验证集跑一遍（同一份 `<run>_data.py` + `--set DATASETS=[验证集条目]`，
   同一缓存目录；缓存键按图片路径 / 字幕生成，训练时的验证 loader 能直接命中）；「检查数据集」仍只检查训练集，避免统计混入验证集。
   「检查图片比例」只读图片头（不写缓存、不占显卡），按当前宽高比范围 / 分辨率模式统计会被裁剪的图片并列出名单
   （填了验证集目录时一并分节检查验证集）；
   配置页「宽高比范围」**留空 = 不限制**（配置写 `(0.01, 100.0)`，实际不裁剪，由用户自己把握比例），
   填了范围才按边界居中裁剪。
3. **「3. 训练」→「开始训练」**：训练页的参数留空 = 用配置里的值（`dim` / `alpha` / `keep_last` 已预填 32 / 32.0 / 1）。
   想看到具体数字或微调，先点右栏「读取参数」（选「默认参数」），它只填训练页，不动配置页。

之后在「4. 训练监控」看曲线和采样，「6. 导出」把 checkpoint 转成 ComfyUI / LyCORIS 文件，「5. 采样」用导出的适配器出图，
「7. 运行记录」看每次运行的汇总。

**混合打标（一部分图是 tag、一部分是自然语言 NL）怎么配**：框架把两种标注存成两个字段——`row.tags` 和 `row.caption_nl`。
`.txt` 按整个数据集的 `txt_as` 解析（`tags` 拆成标签，`nl` 整段保留）；`.caption` 旁路文件恒进 `caption_nl`，不受 `txt_as` 影响；
`.json` / `jsonl` / `parquet` 可同时提供两者。`CAPTION` 模板：`tags` 只用 `row.tags`；`nl` 有 `caption_nl` 就用、没有自动回退
tags 模板；`mix` 有 `caption_nl` 才按 `p_nl` 选 NL，否则走 tags（每张图必须同时有两个字段，否则随机落到 tags 分支会得到空字幕）。
同一个 kohya 目录里两种标注混放（每图只有一种）时：**把 NL 的 `.txt` 改名成 `.caption`，`txt_as = tags`、`CAPTION 模板 = nl`**；
前端生成的 `nl` / `mix` 模板会自动带 `keep: ["artist"]`（触发词前缀）和同一套 tags `fallback` 参数。若以后每张图同时有
`.txt`（tag）和 `.caption`（NL），则改成 `CAPTION 模板 = mix` + `p_nl`（约 0.3~0.5）。注意 NL 字幕原本如果不含触发词，
必须靠 `artist_from_folder=name` + `CAPTION` 的 `keep: ["artist"]` 加上（目录名 `1_2.5D` 会提取出 `2.5D`）。

数据准备只在数据集或相关设置变化后重做：图片增删、描述文件改动、分辨率 / 裁剪 / 翻转 / 描述模板这类设置、
换 VAE 或文本编码器文件。中断后再点一次会跳过已经算好的部分。缓存默认写到 `<数据集目录>/cache/`
（上游 `CACHE_DIR` 为空时的规则）。注意上游用 `os.path.splitext` 判断目录名是否像文件路径：
数据集目录名里带点（例如 `train\aki\2.5D写实`）时缓存会落到上一级 `train\aki\cache\`，多个带点子目录共用同一个缓存库
（缓存键是内容哈希，条目不会冲突，只是体积累加；删那个 `cache` 会连带清掉其它带点子目录的缓存）。
缓存缺失或对不上时训练启动会失败：日志**最下方**会追加「错误摘要」和中文原因/建议（如 `CacheMiss` 会区分文本缓存还是潜变量缓存）。
改了字幕模板/触发词只需重做「缓存文本」；改了分辨率、裁剪或模型/编码器/VAE 才需要重做「缓存潜变量」或全部缓存。

常见卡点（2026-12-20 按这台机器上的真实路径核对过前三条）：

| 现象 | 原因 | 怎么办 |
|---|---|---|
| 自动生成配置时提示「model 填的是单个 DiT 权重文件，必须同时填写 text_encoder 和 vae」 | 单个文件里只有 DiT，文本编码器和 VAE 要单独给 | 填上 `text_encoder`、`vae` 两个路径（两个参数旁的「?」里有推荐的文件名） |
| 自动生成配置时报 `TRANSFORMER: no transformer file in …` | `model` 填的是 ComfyUI 的 `models` 目录，但 DiT 文件不在 `diffusion_models/` 这一层，或文件名不是 `moss_image_base_*` / `moss_image_sft_*` | `model` 改填那个 DiT 文件本身，并填上 `text_encoder`、`vae` |
| 生成日志里有警告 `no images in the subfolders`，随后「检查数据集」失败（退出码 1） | 「数据集格式」是 `kohya`（要求 `数字_名称` 子目录），图片却直接放在数据集根目录 | 「数据集格式」改成 `folder`；或在「数据集与标注」里勾 `include_root`；改完会自动写回配置 |
| 描述是自然语言句子，界面却按标签在用 | `txt_as` 和「CAPTION 模板」默认都是 `tags`（按逗号拆成标签） | 单一种 NL：两项都改成 `nl`；tag + NL 混合见「使用流程」里的「混合打标」，改完自动写回并重做「缓存文本」 |
| 启动后配置页路径是空的，但配置文件其实存在 | 没有 `_ui.json` 方案缓存且当前 `run_name` 与已有配置文件名不一致 | 页面会在无缓存时按当前 `run_name` 从已有配置反推回填；确实两者都没有就填好 model 和数据集，首次改参数/输入完成后自动生成配置 |
| 「检查数据集」里 `captioned_share` 小于 1 | 有图片没有同名描述文件 | 对照 `catalog` 的图片数补齐描述文件 |
| 「检查数据集」里 `overlong_dropped` 大于 0 | 这些样本的描述超过每步 token 上限（`MAX_TOKENS`），被 `OVERLONG="drop"` 丢掉，不参与训练 | 调大高级参数表里的 `MAX_TOKENS`，或把 `OVERLONG` 改成 `truncate_text`（截断描述）或 `drop_tokens`（随机丢图片 token） |
| 「开始训练」立刻失败，提示先运行缓存脚本或缓存对不上 | 没做数据准备，或做完之后改了分辨率、描述模板、VAE 等 | 看日志最下面「错误摘要」的中文建议：文本缓存不一致重跑「缓存文本」，潜变量缓存不一致重跑「缓存潜变量」，不确定就回「2. 数据准备」点「全部执行」 |
| 「开始训练」报 `MAX_TOKENS must be >= 2` | 训练页 `max_tokens` 填了 `0`（数字框清空/方案里的 0 会被当 0 传） | 留空（= 用配置里的值）或填 ≥ 2（16G 预设 8192） |

## 与上游的契约（更新上游后重点检查）

WebUI 不 import 训练框架内部模块，只依赖以下命令行与文件契约：

1. 脚本路径：`scripts/train/moss.py`、`scripts/sample/sample.py`、`scripts/export/export.py`、
   `scripts/data/{inspect_data,cache_text,cache_latents}.py`
2. 命令：`kogine run <脚本> --config <cfg> --set KEY=值`（字符串值原样传递、不加引号，kogine 不会去掉引号）；
   `--set` 的数值/元组/字典按 Python 字面量解析，字符串直接使用；
   `kohakumoss-config new train --weights/--data/--source/--algo/--steps/--name/--vram/--precision/--prompt/--force`；
   `kohakumoss-config check <cfg>`。`kohakumoss-doctor` 目前只在自检里检查可执行文件在不在。
3. `--set` 参数名：`km.py` 中的 `TRAIN_KNOBS`、`SAMPLE_KNOBS`、`EXPORT_KNOBS`、`CONFIG_FLAGS`
   「默认参数」静态读取训练配置的层（`configs/moss/_base` / `algo` / `vram` 里的赋值与 `use_config` 行），
   规则见 `docs/guides/configs.md` 的 Layers 一节，选显存层的规则见上游 `src/kohakumoss/cli/config/presets.py`；
   上游改了层文件的名字或写法（比如参数不再是字面量）时，「默认参数」会少填或填错，自检不覆盖这一项。
4. 产物布局：`configs/user/<run>.py`、`<run>_data.py`；`runs/moss/<run>/metrics.jsonl`、
   `config.json`（训练启动时写入的生效参数，状态行从中读总步数 `STEPS`）、`samples/step_XXXXXXXX/*.png`、
   `checkpoints/step_*/trainable.safetensors`、`export/<run>-comfy.safetensors`
5. 指标名：`metrics.jsonl` 中的 `step`、`loss`、`lr`、`tokens_per_s`；状态行另读每行的 `time`；
   TensorBoard 旁路读全部数值字段，分组名对照上游 `docs/guides/logging.md` 的 Metric names
6. 数据脚本的 `TEXT_ENCODER_KWARGS` / `IMAGE_ENCODER_KWARGS`（界面缓存文本、潜变量时用来覆盖编码器权重）：
   这两个名字不在自检范围内，`km.guard("data")` 只检查脚本在不在
7. 说明文字（`webui/help_text.py`）里提到的选项和默认值，核对自 `scripts/train/moss.py` 的 knobs、
   `configs/moss/_base/base_lora.py` 与 `configs/moss/{algo,vram}/` 的预设、`docs/guides/` 与 `docs/concepts/`。
   这是人工核对的内容，自检不覆盖：上游改了默认值或选项，要手动改说明文字。
8. 配置生成器的三个行为（自动生成配置时内部仍调用 `on_generate`，配置缺失/首次创建时触发；上游改了要跟着改）：
   - 写任何文件之前先校验合成后的参数：单个文件的 `WEIGHTS` 必须同时有 `TEXT_ENCODER` 和 `VAE`
     （`src/kohakumoss/training/checks/objective.py` 的 `component_problems`），而不存在的路径只给警告——
     所以界面用占位路径生成、再回写真实路径（见「关键设计决策」的「参数与配置」）；
   - `model` 是目录时只在 `diffusion_models/` 这一层按 `moss_image_{base,sft}_int8_convrot` / `_bf16` 找 DiT
     （`src/kohakumoss/weights/layout.py`），找不到就拒绝生成；
   - 生成的训练配置里，生成器设置的参数是生效赋值，其余参数是注释掉的 `# NAME = 值`
     （`src/kohakumoss/cli/config/full.py`），`km.patch_knobs` 靠这个格式把被注释的行启用；
     数据配置 `<运行名>_data.py` 里两个编码器的 `path` 是生效的字典赋值，`patch_single_file` 改的是它。
9. 数据源与字幕字段约定：`.txt` 按 `txt_as` 解析成 `row.tags` 或 `row.caption_nl`；`.caption` 恒进 `caption_nl`；
   `.json` / `jsonl` / `parquet` 可同时带 `tags` 与 `caption`；`CAPTION` 模板 `tags` 只用 `row.tags`，
   `nl` 有 `caption_nl` 就用、没有时回退 tags 模板，`mix` 有 `caption_nl` 才按 `p_nl` 选 NL（否则 tags）。
   对应上游 `src/kohakumoss_data/sources/base.py` 与 `caption/template.py`；WebUI 的 `_caption_knobs` 生成 `nl`/`mix`
   时会带 `keep: ["artist"]` 与同一套 tags `fallback` 参数。

**启动前自检**用 AST 静态解析训练脚本的模块级大写变量，与上述参数名单比对；
`kohakumoss-config --help` 用来比对 CLI 参数。自检变红时，按提示更新 `km.py` 对应常量即可。

## 界面结构

- **顶层**：标题，下面是默认折叠的「启动前自检」（页面加载时自动跑一次，可点「重新自检」）。
- **顶层两栏**（`build()` 里的 `km-shell`）：左栏是可编辑参数，右栏是参数预览与配置按钮。
- **左栏**（`km-main`）：`run_name` 与 5 个路径字段（model、text_encoder、vae、数据集目录、验证集目录，各占一行），
  前三个文件路径、数据集目录和验证集目录旁边有按钮，弹出 Windows 系统对话框选择。再往下是七个标签页：

  | 标签页 | 内容 |
  |---|---|
  | 1. 配置 | 算法、适配器挂载范围 `preset`、是否训练 text-refiner、DoRA 开关 `dora`、数据集格式、步数、随机种子 `seed`、显存、精度、底模精度 `base_precision`；表层的「数据集与标注」（含 `shuffle` / `keep_first` / `flip` / `text_drop` / `tag_dropout` / `validate_every`）；排在 `validate_every` 下面的训练内采样五项（训练内采样提示词、引导强度 `sample_cfg`、偏移 `sample_shift`、尺寸 `sample_size`、负面词 `sample_negative`，提示词与负面词为 5 行文本框）；折叠的「分辨率与分桶」（分辨率模式 / 边长 / 宽高比范围（留空 = 不限制）/ 放大）；「校验配置」「预览配置」（预览会展开折叠的配置预览并同时写入执行日志）；执行日志；参数改动自动写回配置，缺配置自动生成 |
  | 2. 数据准备 | 「检查数据集」「检查图片比例」（只读图片头，统计会被裁剪的图片，含验证集）、「缓存文本」「缓存潜变量」（各跑一步；有验证集时自动追加验证集一遍）、「全部执行」（依次跑检查数据集、缓存文本、缓存潜变量，失败即停）；执行日志 |
  | 3. 训练 | 「开始训练」「停止训练」；常用参数各占一行（配置页样式：左侧白色标题 + 说明 +「?」，右侧控件）：lr、warmup、batch_size、dim、alpha、sample_every、sample_steps、save_every、keep_last、save_format、resume（带「填 latest」按钮）、init_from、memory_profile，小标题「优化器 / 组批」下的 optimizer、betas、weight_decay、grad_acc、batching、max_tokens；折叠的「高级参数：全部可调参数」；训练日志（顶部两行是状态与最新指标，没有独立状态行） |
  | 4. 训练监控 | 训练状态行；loss 曲线独占一行；最新采样独占一行（三列，点击缩略图打开全屏大图，右上角 ✕ / 点遮罩 / Esc 关闭，查看时遮罩挡住其他控件）；TensorBoard 区 |
  | 5. 采样 | 每项一行（配置页样式）：prompt、negative、adapters（每行 `路径` 或 `路径:强度`）、采样步数（默认 25）、cfg、尺寸、种子、输出目录；「生成图片」；下方左日志右图库 |
  | 6. 导出 | 每项一行（配置页样式）：checkpoint 下拉 +「刷新检查点」、format、输出路径；「开始导出」；导出日志 |
  | 7. 运行记录 | 「刷新列表」；每个运行的步数 / loss / lr / 吞吐 / checkpoint 数 / 最近更新 |

- **参数说明「?」**：每个输入控件的标签后面有一个「?」图标，点击弹出该参数的说明（见「关键设计决策」的
  「参数说明」）。再点一次、点别处或按 Esc 关闭。
- **训练状态**：训练监控页顶部有一行状态；训练页没有独立状态行，状态写进「训练日志」框顶部的两行
  （纯文本，下面才是命令输出尾部；`_log_text` 拼接，`train_tail` 保存日志尾部，计时器每 3 秒刷新，
  训练进行中的流式输出也会带上最新状态）。第一行是运行状态（运行中 / 已结束 / 失败 / 已停止）加进度
  （当前步 / 总步数、已用时间、预计剩余），第二行是最近一行指标和平均速度（秒/步）。
- **TensorBoard 区**（训练监控页底部）：「启动 TensorBoard」「停止」按钮、地址栏（运行中是可点击的
  链接，新标签页打开）和日志框。
- **右栏**（`cfg-side`）：`参数预览` 文本框 + 「参数方案」下拉框（内置「默认参数」+ 已保存的每一套）
  + 保存/读取/导出/导入四个按钮；保存、读取、导出、导入的结果用页面顶部居中的紧凑弹窗提示（`gr.Info`，
  去掉了 Gradio 弹窗的「信息」标题行），不占右栏高度。
- **滚动方式**：只有左栏滚动；右栏固定不动，预览文本框自带滚动条，下拉框和四个按钮贴底。
  两栏高度由 `_FIT_JS` 按视口实时计算（`视口高 − 分栏顶部 − 8px`），
  窗口缩放、展开/收起自检区、切换标签页后都会重算；整页不出现滚动条。
- **参数方案**：右栏底部的下拉框决定「读取参数」读哪一套。「默认参数」在首位，其余是「保存参数」存下的方案
  （名字 = 保存时的运行名）。点「读取参数」时先刷新列表，所以页面打开之后新存的文件也能选到。
  **页面加载时**会自动载入当前 `run_name` 的同名方案并回填全部字段（没有方案缓存时从已有训练配置反推回填配置页，
  两者都没有才保持默认界面）；如果此时训练配置或缺 `<run>_data.py` 且 model/数据集有效，会自动生成一次配置。
  读取「默认参数」只填训练页的常用参数、复位高级参数表，**配置页不动**；读取已保存的方案会连配置页一起换掉。

## 关键设计决策

### 决策摘要

> 只记录“改了会伤筋动骨”的决策；细节与踩坑见下面各小节。以后若出现多人 / 多 agent 频繁改这个前端、
> 或需要正式记录被否决的方案，再把本表每条扩成 `webui/docs/adr/` 下的独立文件。

| 决策 | 放弃的方案 | 关键约束 |
|---|---|---|
| 纯 Python 单进程 Gradio 6，无前端构建 | React/Vue + 打包器 | 无 `node_modules`，改完即用；样式集中在 `ui_style.py` |
| 只通过 CLI 契约与上游交互，不 import 训练框架 | 直接调用 `kohakumoss` 模块 | 上游改内部 API 不影响 WebUI，只受 `km.selfcheck()` 约束 |
| 配置自动维护，删除「生成配置」按钮 | 手动点按钮生成 | 改参数即写回；生成只在缺配置时触发 |
| 参数分表层与高级表，高级表由 AST 动态生成 | 全量手写表单 | 上游新增 knobs 自动出现；表层只放高频项，`ADV_EXCLUDED` 去重 |
| 高级表改动走 `--set`，配置页改动写回文件 | 全部写回文件 | 常用控件优先于高级表；`SCHEDULE` 这类 dict 特殊合并（只替换 `warmup`） |
| 宽高比默认不限制，提供「检查图片比例」 | 默认按 `(0.33, 3.0)` 硬裁 | 框架不替用户悄悄改数据；留空写 `(0.01, 100.0)` |
| 验证集缓存用 `--set DATASETS` 单独跑一遍 | 把验证集并进 `DATASETS` | 「检查数据集」与步数计划不混入验证集；样本序号 / seed 与验证 loader 一致 |
| 任务互斥用进程级 tag 占位 | 依赖 Gradio 队列 | 连点不重复启动，状态在 `km._JOBS` |
| TensorBoard 旁路只转存 `metrics.jsonl` | 训练中直接写事件 | 训练崩溃也不丢曲线，可脱离界面运行 |
| 仅监听 `127.0.0.1`、无鉴权 | 对外暴露 / 加登录 | 只给本机用；改 `0.0.0.0` 前必须先加鉴权 |

### 选型与布局

- **Gradio 而非自建前端**：纯 Python、单进程、流式日志/图片/图表原生支持，不需要 Node 构建链。
- **系统字体**：英文用 `Segoe UI`、中文 `Microsoft YaHei`、等宽 `Consolas`；不内置字体，避免体积与授权问题。
- **左右分栏独立滚动**：左栏 `overflow-y: auto`、右栏 `overflow: hidden` 并让预览逐层 flex 撑满；
  Gradio 的 Column 默认 `flex-wrap: wrap`，两栏都必须显式 `nowrap`，否则内容超高时会被折成多列（横向溢出）。
- **文件夹选择走服务端**：文件用 WinForms `OpenFileDialog`（带模型文件过滤），文件夹用
  `IFileOpenDialog`（`FOS_PICKFOLDERS`），外观与系统「打开」对话框一致；只适合本机访问。
- **输入框外观统一**（2026-12-21，都在 `ui_style.py` 的 `CSS` 里）：
  - 高度统一 32px：下拉框 `.gradio-container .container > .wrap:has(input.border-none)`（边框画在 `.wrap` 上，
    内部 `input.border-none` 去边框并撑满高度）、数字框 `label.block > input[type="number"]`、
    单行文本框 `textarea[rows="1"]`（多行文本框 `rows > 1`，如日志、配置预览，不受影响）。
  - 去掉输入框外面的组件容器层：最内层 `.block`（排除 `.gr-accordion` 与含 `.table-wrap` 的块）和 `div.form`
    背景透明、留白为 0，只保留输入框自身的 1px 边框（`--input-border-color`，聚焦 `--input-border-color-focus`）。
  - 页面顶部只留 `# KohakuMossTrainer-WebUI` 标题（副标题已删），`.gradio-container` 的 `padding-top` 收到 6px。
  - 踩坑：下拉框的 `:has(input.border-none)` 必须限定在 `.container > .wrap` 上——页面根部也有一个 `.wrap`，
    整页都包含下拉框的 `input`，不限定的全局选择器会命中根容器、给它设上高度，把整页布局弄乱（2026-12-21 踩过）。
  - 注意 Gradio 把组件包了两层：数字框/滑块内部还有一层 `label.block`，只匹配「最内层 `.block`」会漏掉它们。
  - **配置页样式的参数行**（`.set-row`）：左侧白色标题 + 灰色说明 +「?」（`.set-text` / `.set-title` / `.set-desc`），
    右侧控件（`.set-control` 限宽 380px），行间分隔线；同一行多个控件用 `.set-inline`。训练页 / 采样页 / 导出页
    的参数都复用这套样式（`ui_build._set_row`）。
  - **右栏「参数方案」标签与间距**（2026-12-21）：Gradio 下拉框的标签实际是 `span[data-testid="block-info"]`
    （不是 `<label>`），底色来自 `--block-title-*` 变量；`.preset-pick` 覆盖为无背景、白色 14px/600 文字，
    并给 `.block.preset-pick` 加 `margin-top: 14px` 与上方参数预览拉开距离。
  - **顶部弹窗（`gr.Info`）**（2026-12-21）：`.toast-wrap` 改为顶部水平居中（`left: 50%` + `translateX(-50%)`，
    宽度 `min(560px, 100vw - 24px)`）；`.toast-header` 绝对定位到右上角、只保留关闭按钮，隐藏图标和
    `.toast-title-row`（「信息」标题与折叠箭头），正文 `.toast-messages` 收紧内边距，弹窗高度明显降低。
  - **最新采样全屏大图**（2026-12-21）：`train_gallery` 设 `allow_preview=False` 关掉 Gradio 自带的小图预览，
    加 `elem_id="train-gallery"`；`_LIGHTBOX_JS` 在捕获阶段拦截 `.thumbnail-item` 点击，打开
    `.km-lightbox` 全屏遮罩（`position: fixed; inset: 0; z-index: 9999`）显示原图，右上角
    `.km-lightbox-close` 的 ✕ / 点遮罩 / Esc 关闭；遮罩覆盖整个页面并锁住页面滚动，查看期间不能操作参数。

### 参数与配置

- **高级参数表动态生成**：`km.train_knob_meta()` 用 AST 解析训练脚本，上游新增 knobs 会自动出现在表中，
  无需改 WebUI。已有独立控件的参数列在 `ADV_EXCLUDED`，不在表里重复出现。
- **配置页参数自动写回 / 自动生成**（2026-12-22，取代原来的「生成配置」按钮）：
  - `on_auto_sync`（配置页 37 个字段任一改动触发，本身是生成器，结果写到执行日志；`ui_build` 给这些控件统一绑定事件）：
    配置存在时调用 `km.patch_data_config` 写 `DATASETS[0]` / `CAPTION` / `TEXT_DROP` / `VALIDATION` / `VALIDATE_EVERY` / `PRESET` / `TRAIN_TEXT_REFINER` / `DORA` / `SEED` / `FLIP` / `BASE_PRECISION` / `SAMPLE_CFG` / `SAMPLE_SHIFT` / `SAMPLE_SIZE` / `SAMPLE_NEGATIVE` / `STEPS`（0 写回预设 4000）/ 分辨率与分桶 4 项 /
    非空 `SAMPLE_PROMPTS`，再调用 `km.patch_layers` 切换 algo / data / vram / precision 预设层，单文件模型由
    `_model_paths_problem` + `km.patch_single_file` 写 `WEIGHTS` / `TEXT_ENCODER` / `VAE`；`_dataset_entry` 切换数据源时
    清掉旧数据源专属字段并保留 `weight` 等通用字段；参数为空、路径无效或宽高比非法时静默跳过，不把半成品写进配置
    （宽高比范围留空是合法值：写 `km.NO_ASPECT_LIMIT = (0.01, 100.0)`，表示不限制、不裁剪；`_ui_from_config` 遇到这个区间会还原成留空）。
    验证集：`_validation_knobs` 把验证集目录写成 `VALIDATION['datasets'] = [{'source': 'folder', 'path': ..., 'txt_as': ...}]`
    （保留原 `VALIDATION` 里用户改过的 `sigmas` / `seed` / `batches`）；目录留空时移除 `datasets` 并把 `VALIDATE_EVERY` 写 0；
    验证间隔 > 0 但目录为空、目录不存在/没有图片、目录与训练集相同或互相包含时报错不写入（验证集路径输入到一半不存在时静默跳过）。
  - 训练配置或 `<run>_data.py` 缺失时，只要 model 和数据集路径有效就自动调用 `on_generate`（带 `--force` 生成），
    日志累积生成过程并追加中文「校验通过 / 校验失败」结论；首次生成约 28 秒（生成器检测硬件较慢），之后改参数即时写回。
  - `on_startup` + `on_auto_ensure` 挂在 `demo.load` 链上：优先载入 `configs/user/<run>_ui.json` 缓存；没有缓存但已有训练配置时
    用 `_ui_from_config` 从配置反推配置页（路径、数据集、`txt_as`、CAPTION 模板、`shuffle`/`keep_first`、`artist_from_folder`、
    steps、算法/显存/精度层、分辨率等）；两者都没有则保持默认界面。加载后配置缺失且参数有效时自动生成；
    「读取参数」「导入配置」后同样接 `on_auto_ensure` 检查。
  - 「生成配置」按钮已删除，`on_generate` 仅作为内部函数被自动流程调用；「校验配置」和「预览配置」保留，预览会展开
    折叠区并把内容写入执行日志（之前只更新折叠区里的内容，看起来像点击无反应）。
- **参数预览 = 37 个配置页字段 + 19 个训练页常用参数 + 高级参数表**：预览内容由 `on_ui_preview` 拼成，
  配置页字段和训练页常用参数各改一个控件都会刷新。保存写入 `configs/user/<运行名>_ui.json`（UTF-8 JSON），
  可导出/导入同结构文件，导入后会同步高级参数表。
- **一套方案覆盖全部界面字段**：文件里是 56 个界面键（`UI_KEYS` 37 + `TRAIN_KEYS` 19，小写）加 138 个高级参数
  （按参数名，大写）。2026-12-21 之前存的文件是 29 个界面键（含已移除的 `train_steps`，读取时忽略），
  缺少的新键（`preset` / `train_text_refiner` / `seed` / `flip` / `shuffle` / `keep_first` / `validate_every` / `val_dataset` / `warmup` / `resume` / `init_from` / 分辨率与分桶 4 项 / `dim` / `alpha` / `keep_last` / `sample_steps` / `save_format` / `base_precision` / `sample_shift` / `sample_size`）保持界面当前值；
  更早（2026-12-19 之前）的文件只有 17 个界面键，读取时训练页常用参数保持不变，状态提示会说明。
  之前把 `KEEP_LAST` 存成高级参数（大写键）的旧方案，读取时该项会被忽略（已不在高级参数表里），需要手动填 `keep_last`。
  重新「保存参数」一次就升级成新格式。
- **「参数方案」下拉框与「默认参数」**：
  - 「默认参数」把训练页 19 个常用参数填成**训练配置会给它们的值**，高级参数表复位，配置页不动。
    填入后的训练效果与留空相同（多出来的 `--set` 与配置里的值一致），只是把数字摆出来，方便查看和微调。
    训练页控件初始值：`dim = 32`、`alpha = 32.0`、`keep_last = 1`，其余留空 = 沿用配置；
    `warmup` 从 `SCHEDULE` 里取 `warmup` 值（改它时只替换 `SCHEDULE['warmup']`，保留 mode / end；高级表改过 `SCHEDULE` 时以高级表为底），
    `resume` / `init_from` 填源码里的原始值（留空 = 不用）。
    `keep_last` 初始 1 会作为 `--set KEEP_LAST=1` 覆盖配置（配置里默认是 3），想跟随配置就清空它。
  - **数字不写死，读上游的配置层**（`km.train_config_knobs`，只做 AST 静态解析、不执行代码）：
    已生成 `configs/user/<运行名>.py` 就沿它的 `use_config` 叠各层再叠它自己的赋值（`km.config_knobs`）；
    没生成时按 `kohakumoss-config new train` 的规则叠：基础层（full 用 `base_full`）→ 算法层 → 显存层
    （`km.vram_layer`，与上游 `presets.vram_layer` 同一规则：容量容得下的最大一层，full 只有 `24g_full`）。
    各层都没写的参数取训练脚本自己的默认值（`BETAS`、`GRAD_ACC`、`BATCH_SIZE`）。上游改了预设，这里自动跟着变。
    2026-12-20 与生成器实际写出的 12 个参数逐项比对过（lora / loha / lokr / oft / full，6–24 GiB 与 auto）；
    2026-12-21 训练页新增 `dim` / `alpha` 两个常用参数（同一条静态读取路径，LoRA 默认 32 / 32.0）；
    2026-12-22 训练页新增 `sample_steps`（训练内采样步数，上游默认 50）和 `save_format`（导出格式），
    也走同一条静态读取路径。
  - 取值的出处写进状态提示，例如「按预设层 base_lora → algo_lora → vram_16g（lora，显存 16 GiB）填入」。
    当前值：lora 学习率 1e-4（loha / lokr 2e-4，full 5e-5）、dim 32、alpha 32.0、每 500 步采样和存盘、
    保留最近 3 个 checkpoint（`KEEP_LAST`）、adamw、(0.9, 0.95)、0.01、梯度累积 1、按 token 组批；
    显存方案和每步 token 上限随显存层
    （24G balanced / 12288，16G low / 8192，12G / 8G / 6G 见 `docs/guides/configs.md` 的 VRAM 表）。
  - 只有一种情况会留空：显存选 auto 且还没生成配置时，显存方案和每步 token 上限取决于检测到的显卡
    （基础层里写的值会被显存层覆盖，不算数），留空 = 沿用配置，状态提示会说明。
  - 文本框填源码写法（`1e-4`、`(0.9, 0.95)`、`0.01`），数字框填整数；下拉框只接受选项列表里的值。
    12G / 6G / full 的专用方案名已加进 `PROFILES`，所以能显示出来。
  - `app.DEFAULTS` 在 `build()` 里从各控件的 `value=` 自动采集：训练页 19 项里 `dim` / `alpha` / `keep_last`
    有明确初始值（32 / 32.0 / 1），其余初始为空（「留空 = 沿用配置」）；「默认参数」填不了的项回到它。
  - 读取方案时文件里没有的界面字段保持原值；高级参数表先回到默认值再套用方案里的值。参数预览按
    「当前值 + 方案里的值」拼，所以旧格式文件读完后预览里训练页参数仍是界面上的真实值。
  - 选中的方案文件被删掉时，「读取参数」只清空选择并提示先选择，不会换成别的方案读。
  - 「保存参数」和「导出配置」写的是同一个文件，两者都会刷新下拉框并选中新存的那一套。
- **训练命令的覆盖项**（`on_train`）：高级参数表里「当前值 ≠ 默认值」的行，加上常用控件的值，合并成
  `--set KEY=值`；两者都有的参数以常用控件为准。`--set` 的字符串值直接写原值、**不加引号**
  （kogine 对字符串参数原样使用，`repr()` 的引号会被当成值的一部分：2026-12-20 曾因 `OPTIMIZER='adamw'`、
  路径带引号导致校验失败，`km._arg` 已改为只对非字符串值用 `repr()`）。
- **步数只有一个入口**：配置页的「步数」写入配置的 `STEPS`（列入 `ADV_EXCLUDED`，高级参数表里也没有）；
  训练页原先的「步数覆盖」控件已移除，`TRAIN_KNOBS` / `km.TRAIN_KNOB_NAMES` 里不含 `STEPS`。
- **`keep_last`（保留最近 N 个 checkpoint）**（2026-12-21）：原先只在高级参数表里，现在提升为训练页常用参数行，
  `ADV_EXCLUDED` 加入 `KEEP_LAST`；填 1 只留最新一份，0 全部保留，清空沿用配置（3）。每个 checkpoint 约 1.3GB
  （其中 `optim.pt` 约 850MB，是续训用的 AdamW 状态），自动清理逻辑在上游 `CheckpointManager.prune`。
- **`sample_steps`（训练内采样步数）**（2026-12-22）：原先只在高级参数表里，现在提升为训练页常用参数行（紧跟
  `sample_every`），`ADV_EXCLUDED` 加入 `SAMPLE_STEPS`，`TRAIN_KEYS` / `km.TRAIN_KNOB_NAMES` 同步加入。
  留空沿用配置（上游默认 50），常用 20～50；填 0 或负数忽略、不下发 `--set`。它和「5. 采样」页手动出图的采样步数
  （`STEPS`）是两个独立参数：训练中采样只认 `SAMPLE_STEPS`，手动「生成图片」只认「5. 采样」页的步数。
- **`save_format`（LoRA 导出格式）**（2026-12-22）：原先只在高级参数表里，现在提升为训练页常用参数行（紧跟
  `keep_last`），`ADV_EXCLUDED` 加入 `SAVE_FORMAT`，下拉选项 `SAVE_FORMATS = [使用配置, comfy, hf, both, none]`。
  `comfy` 只导出 ComfyUI 用的 `<run>-comfy.safetensors`（`lora_unet_*` 键），`hf` 只导出 `<run>-lycoris.safetensors`
  （diffusers 模块键），`both` 两种都导，`none` 不自动导出；「默认参数」从训练配置读取当前值（上游 base 层为 `both`），
  `my-lora` 方案设为 `comfy` 只保留 ComfyUI 文件。
- **2026-12-28 提升到表层的参数**：
  - 配置页：`preset`（适配器挂载范围，写 `PRESET`，留空回落 `attn-mlp`）、`train_text_refiner`（写 `TRAIN_TEXT_REFINER`，
    默认关；LoRA 下勾选由上游自动给 preset 追加 `+text-refiner`，full 时控制 text-refiner 块是否参与全量微调）、
    `seed`（写 `SEED`，默认 0；影响字幕打乱与采样，改后重做「缓存文本」）、`flip`（写 `FLIP`，默认关；改后重做「缓存潜变量」）。
    `ADV_EXCLUDED` 加入 `PRESET` / `TRAIN_TEXT_REFINER` / `SEED` / `FLIP`。
  - 训练页：`warmup`（映射 `SCHEDULE`，只替换 `SCHEDULE['warmup']`，保留 mode / end；高级表改过 `SCHEDULE` 时以它为底；
    由 `on_train` 在合并 `--set` 之后处理，不进 `_train_overrides`）、`resume`（写 `RESUME`，带「填 latest」按钮）、
    `init_from`（写 `INIT_FROM`）。三者只对本次训练生效；`ADV_EXCLUDED` 加入 `RESUME` / `INIT_FROM`，`SCHEDULE` 仍留在高级表。
  - 输入框占位符只放短提示（`latest 或断点目录` / `断点目录`），完整示例写在左侧标签说明里，避免窄输入框把占位文字截断。
- **`text_drop`（空提示词丢弃概率）**（2026-12-29）：原先只在高级参数表里，现在提升为配置页表层参数（紧跟 `p_nl`，
  `gr.Slider` 0~1、步进 0.05、默认 0.1；`UI_KEYS` / `ADV_EXCLUDED` 加入 `text_drop` / `TEXT_DROP`）。
  训练时每个样本按该概率把整条字幕当空串（用空提示词 embedding），即 CFG 的无条件/负向分支训练；验证集不丢弃；
  写入训练配置的 `TEXT_DROP`（`km.patch_data_config`，`handlers_params._text_drop_knob` 校验 0~1），反推时超范围回落 0.1。
  改它不需要重做缓存（空提示词始终在文本缓存里）。
- **2026-12-29 同时提升到配置页表层的参数**（`UI_KEYS` 30 → 34，高级参数表 144 → 141）：
  - `dora`（DoRA 开关，写 `DORA`，紧跟 `train_text_refiner`；`ADV_EXCLUDED` 加入 `DORA`；只对 lora / locon / loha / lokr 有效）；
  - `sample_cfg`（训练内采样引导强度，写 `SAMPLE_CFG`，数字框默认 3.0、最小 0；与「5. 采样」页的 cfg 独立）、
    `sample_negative`（训练内采样负面词，写 `SAMPLE_NEGATIVE`，留空不用；与「5. 采样」页的 negative 独立）；
    `ADV_EXCLUDED` 加入 `SAMPLE_CFG` / `SAMPLE_NEGATIVE`；`handlers_params._sample_knobs` 负责校验与字面量写法；
  - `tag_dropout`（标签丢弃概率）：CAPTION 里 tags 模板的 `tag_dropout`（原写死 0.1），`gr.Slider` 0~1、步进 0.05、默认 0.1；
    只对 tags 模板（含 mix 的 tags、nl 的 fallback）生效，改后需重做「缓存文本」；`_caption_knobs` 接收该值、
    `_ui_caption_knobs` 反推（缺失或非法回落 0.1）。
  - 四项都随 `on_auto_sync` / `on_generate` 写回配置，`_ui_from_config` 反推；改 `dora` / `sample_*` 不需要重做缓存。
  - 布局：`prompt` / `sample_cfg` / `sample_negative` 三行排在「验证间隔 validate_every」下面（`UI_KEYS` 与 `ui_inputs` 同步调整顺序，
    `on_auto_sync` 形参顺序与之一致）；`prompt` 与 `sample_negative` 两个文本框改为 `lines=5`（不再受单行输入框 32px 样式约束）。
- **2026-12-30 提升到配置页表层的参数**（`UI_KEYS` 34 → 37，高级参数表 141 → 138）：
  - `base_precision`（冻结底模精度，写 `BASE_PRECISION`，紧跟 `precision`；下拉选项 `BASE_PRECISIONS = auto / compute / fp8 / int8 / quant / fp8_compute / mxfp8`，
    默认 `auto` = 按 DiT 权重文件自身存的精度；`ALGO=full` 对预量化 DiT 不能用 `auto`，要选 `compute`）；
  - `sample_shift`（训练内采样时间步偏移，写 `SAMPLE_SHIFT`，`gr.Number` 默认 5.0、`minimum=0.01`，必须 > 0）；
  - `sample_size`（训练内采样尺寸，写 `SAMPLE_SIZE`，文本框默认 `(1024, 1024)`，支持 `(高, 宽)` 或 `高x宽`，高宽必须是 16 的倍数；
    `_parse_sample_size` 校验、`_sample_size_text` 反推）；
  - 三者都随 `on_auto_sync` / `on_generate` 写回（`_base_precision_knob` / `_sample_knobs` 负责校验与字面量写法），`_ui_from_config` 反推，
    `ADV_EXCLUDED` 加入 `BASE_PRECISION` / `SAMPLE_SHIFT` / `SAMPLE_SIZE`；只影响训练/训练内出样图，都不需要重做缓存。
  - 布局：`base_precision` 排在 `precision` 下方（「数据集与标注」标题前）；`sample_shift` / `sample_size` 排在 `sample_cfg` 与 `sample_negative` 之间。
- **宽高比范围默认不限制 + 「检查图片比例」**（2026-12-28）：
  - 配置页「宽高比范围」留空 = 不限制（写 `km.NO_ASPECT_LIMIT = (0.01, 100.0)`），`resize` 下保留原比例不裁剪；
    填了 `(最小, 最大)` 才在边界居中裁剪。`(0.01, 100.0)` 反推回界面时还原成留空。
  - 「检查图片比例」只读图片头（Pillow，含 EXIF 方向），不写缓存、不占显卡；按当前宽高比范围与分辨率模式统计会被裁的图片并列出名单，
    `resize` / `bucket` / `square_crop` / 不限制分别给出对应提示；填了验证集目录时分节一并检查验证集（`km.ratio_report`）。
- **验证集（2026-12-28）**：顶层「验证集目录」+ 配置页「验证间隔 validate_every（步）」写到 `VALIDATION['datasets']` 与
  `VALIDATE_EVERY`。验证集固定 `folder` 递归扫描，标注 / CAPTION / 分辨率沿用训练集；目录留空时移除 `datasets` 并写 `VALIDATE_EVERY=0`；
  验证间隔 > 0 但目录为空、目录不存在 / 无图片、与训练集目录相同或互相包含时报错不写入（路径输入中途不存在时静默跳过）。
  数据准备：「缓存文本 / 缓存潜变量」在训练集之后用同一份 `<run>_data.py` + `--set DATASETS=[验证集条目]` 再跑一遍
  （同一 `CACHE_DIR`，缓存键按图片 / 字幕生成，验证 loader 直接命中；单独一遍保证样本序号 / seed 与验证 loader 一致）；
  「检查数据集」仍只检查训练集，避免步数计划混入验证集。
- **`text_encoder` / `vae` 什么时候写进配置**：`model` 是模型目录时，这两个字段**不**写进生成的配置，只在训练和
  采样时作为 `--set TEXT_ENCODER/VAE` 覆盖，在缓存文本 / 潜变量时作为 `TEXT_ENCODER_KWARGS` / `IMAGE_ENCODER_KWARGS` 覆盖。
  `model` 是**单个 DiT 文件**时不一样：上游规定这种配置里必须同时有 `TEXT_ENCODER` 和 `VAE`（单文件里只有 DiT），
  而 `kohakumoss-config new train` 没有这两个开关，直接传文件会在写任何文件之前被拒绝。所以界面分两步：
  先用一个不存在的占位路径让生成器把配置写出来（`km.single_file_placeholder`，它只提示路径不存在，这条提示不显示），
  再由 `km.patch_single_file` 把 `WEIGHTS` / `TEXT_ENCODER` / `VAE` 写进训练配置、把数据配置里两个编码器的 `path`
  改成这两个文件。缺任意一个、或路径不存在时，自动生成会直接提示，不生成任何文件。
  - 把 ComfyUI 的 `models` 目录当 `model` 不一定行得通：生成器只在 `diffusion_models/` 这一层找
    `moss_image_base_*` / `moss_image_sft_*`，文件放在子目录里、或文件名是别的变体时同样被拒绝，这时只能填单个文件。
  生成之后界面还会把数据集条目、`CAPTION` 和分辨率/分桶设置（`RESOLUTION_MODE` / `TARGET_AREA` /
  `ASPECT_RANGE` / `UPSCALE`）写回训练配置（`km.patch_data_config`，按 AST 定位赋值语句：已有同名赋值原地替换、
  启用被注释的同名赋值、没有就追加到文件末尾）；最后的校验输出接在生成日志后面并带中文结论。
  生成配置后如果只改了 DATASETS/CAPTION/步数/分辨率等，自动走的是定点回写而不是重新生成，不会丢掉其它手工改动。

### 参数说明（标签旁的「?」）

- **文字与界面分离**：68 条说明都在 `webui/help_text.py` 的 `HELP` 字典里（顶部 6 项、配置页 31 项、训练页 19 项、
  采样页 8 项、导出页 3 项、右栏参数方案 1 项），`ui_build.py` 按 key 取。每条先说「这是什么」，再说「怎么选」，默认值写在括号里。
- **两类标签，同一个浮层**：
  - 原生标签的控件（`run_name` 和右栏的参数方案，共 2 个）：说明经组件的
    `info=` 交给 Gradio。Gradio 把它渲染成标签下方一段**常驻文字**（`.info-text`），样式里把这段文字隐藏，
    并在标签文字后面用伪元素画一个「?」。
  - 自定义标签行（顶部 5 个路径字段、配置页 28 个参数行、训练页 19 个、采样页 8 个、导出页 3 个）：标签是 HTML 拼的，
    用 `_help_icon()` 直接写一个 `.km-help`「?」，文字放在不显示的 `.km-body` 里。
- **浮层全局只有一个**（`.km-pop`，`position: fixed`，挂在 `.gradio-container` 下），由页面脚本 `_HELP_JS` 创建和
  定位：点「?」时读出对应的文字填进去，放在控件下方；下方放不下就翻到上方，右侧放不下就左移留在左栏
  （`.km-main`）内，不盖住参数预览。再点一次、点别处、按 Esc 都会关闭；触发元素被滚出视野时关闭，被滚动时
  跟着重新定位（日志框自动滚动这类无关的滚动事件不会关掉它）。
- **为什么不用每个控件自带的浮层**：Gradio 的组件包装层（`.block`、Row 内层的 `.form`）都是 `overflow: hidden`，
  控件自己弹出的浮层伸不出自己的边界，还会被后面的行盖住（实测）。
- **点「?」不动输入框的焦点**：点击事件在捕获阶段拦下并 `preventDefault()`，否则点 `<label>` 会把焦点移进输入框
  （下拉框还会展开选项）。点标签文字本身仍是浏览器默认行为（聚焦输入框），不弹说明。原生标签上的「?」不是真实
  节点，所以按位置判断：点击落在标签最后一行文字末尾之后才算点中。

### 任务执行

- **`km.stream()`**：起子进程、合并 stderr、逐行读取，每 0.25 秒产出一次日志尾部（最多保留 400 行，
  单行超过 2000 字符截断），产出 `(text, exit_code)`，运行中退出码为 `None`。`tag` 标识任务类型
  （`train` / `sample` / `data` / `export` / `config` / `check` / `tensorboard`），`run` 记它属于哪个运行。
- **同一任务不重复启动**（`km.stream` / `km.busy` / `app._busy`）：
  - Gradio 的队列允许同一个事件并发（见「Gradio 踩坑」），连点两次会同时跑两份处理函数，所以只能自己把关。
  - 真正把关的是 `km.stream()`：启动前先给 tag 占位（`_STARTING`），已有任务在跑或正在启动时不起进程，
    只产出一句说明和退出码 1。「检查 + 占位」在一把锁里完成，两次点击几乎同时到达也只有一个能启动。
    占位在生成器结束时释放，命令启动失败也会释放。
  - `handlers_params.py` / `handlers_tasks.py` 的各入口（训练、采样、数据准备、导出、自动生成配置、校验配置）开头先调 `_busy(tag)`：已经在跑就
    `gr.Info` 弹一条提示并返回一个空更新，**不往日志框写**，否则会把正在滚动的那份日志盖掉。
  - 只按 tag 互斥：训练在跑时仍然可以点采样或数据准备，它们会抢显存，可能失败。
- **多步任务的日志是累积的**：「全部执行」（`_data_stream`）开头列出总步骤数，每一步输出接在上一步后面并标注
  `===== [N/3] 步骤名 =====` 和 `[步骤名 完成，退出码 N]`，某一步失败就写 `[<步骤> 失败，退出码 N]` 并停止，后面的不再跑，
  最后汇总「全部完成：3 步都成功」；自动生成配置（`on_generate`）的日志同样累积，末尾接校验输出并追加中文结论。
  单独的「校验配置」按钮也只显示这一次校验的输出：以 `开始校验配置：configs/user/<run>.py` 开头，末尾明确写
  「校验通过」或「校验失败（退出码 N）」；「预览配置」会展开折叠区并把配置内容以 `===== 配置预览 =====` 写到执行日志。
- **失败时错误摘要放日志最下面**：训练或数据准备以非 0 退出码结束时，除了顶部状态行，日志末尾统一追加
  `===== 错误摘要 =====`：从输出中提取关键异常行（`ValueError:` / `CacheMiss:` / `RuntimeError:` 等，最多 5 行），
  再附中文处理建议（`CacheMiss` 按文本/潜变量缓存给出对应重跑按钮，其他失败列出常见原因）；手动停止显示 `[已停止]`，
  不算失败。实现见 `handlers_tasks.py` 的 `_error_digest` / `_append_error_summary` / `on_train` / `_data_stream`。
- **停止**：只有训练有停止按钮，但它用的 `km.stop(tag)` 对任意 tag 都有效——`taskkill /F /T` 结束整棵
  进程树，并在任务登记里打上 `stopped` 标记。

### 训练状态（`km.train_status`）

- 本界面启动的训练，状态是确定的：`km.stream()` 每启动一个任务，就把运行名、开始时刻、退出码、结束时刻
  记进 `km._JOBS[tag]`；被「停止」结束的训练显示「已停止」，而不是「失败（退出码 1）」。
  同一个 tag 被再次启动时，旧任务结束时不会盖掉新任务的记录。
- 登记只在界面进程的内存里。页面刷新不丢（Gradio 在客户端断开后不会关闭生成器，见「Gradio 踩坑」）；
  界面自己重启后登记就没了，这时只能按指标新旧推断，状态行会写明「不是本界面启动的」，
  训练日志框的正文改为从 `runs/moss/<run>/log.txt` 读最后 400 行（`km.log_tail`）兜底。
- 总步数取 `runs/moss/<run>/config.json` 的 `STEPS`（上游在训练启动时写入，含 `--set` 覆盖后的值）；
  已用时间从进程启动时刻算；预计剩余与第二行显示的「秒/步」都来自最近 20 行指标的平均每步秒数
  （`_seconds_per_step`，显示为 `6.24 秒/步`）。
- 一次刷新只读一遍 `metrics.jsonl`（`km.monitor`），同时产出状态行、loss 曲线和最新采样。

### TensorBoard 旁路

训练框架的 `LOGGER` 只有 `console` / `wandb`，不写事件文件。`webui/tb.py` 只读
`runs/moss/<run>/metrics.jsonl`、只写 `runs/tensorboard/<run>/`，不 import 框架，也不参与训练。

- **重建式启动**：每次启动先清空 `runs/tensorboard/` 再从头同步（事件文件随时能从 `metrics.jsonl` 重建），
  之后每 3 秒增量追加；TensorBoard 自己每隔几秒重载事件文件，训练中新出的点会自动出现。
- **同名 run 重跑 / 续训**：上游会原地改写 `metrics.jsonl`。`tb.py` 靠「文件变短」和「已读过的最后一行
  变了」两种迹象发现，然后新开一个事件文件（`SummaryWriter(purge_step=0)`，开头带 `SessionLog.START`），
  TensorBoard 读到它就丢弃这个 run 之前的点，旧曲线被新曲线替换。
- **指标分组**：`loss/total`、`opt/lr`、`speed/tokens_per_s` … 取自上游 `docs/guides/logging.md`
  的 Metric names。TensorBoard 按 `/` 前面的部分分栏，loss 不会被 lr、吞吐压成直线；上游新增的指标
  没有对照时归到 `detail/`，照常显示。
- **服务方式**：在 `tb.py` 自己的进程里提供（`tensorboard.program.TensorBoard`，不另起子进程），只监听
  `127.0.0.1`。进程不随 WebUI 重启而退出；界面用端口判断它是否在运行，所以刷新或重启界面后地址栏能恢复，
  「停止」对不是本界面启动的实例也有效（先确认端口上的确是 TensorBoard，再按端口找进程结束）。

### Gradio 踩坑

- **处理函数必须本身是生成器函数**：Gradio 6.33 用 `inspect.isgeneratorfunction` 判断要不要流式输出。写成
  `lambda n, te, va: on_data_one(…)` 时，lambda 只是*返回*了一个生成器对象，Gradio 把这个对象当成普通返回值转成文字，
  日志框里只出现一行 `<generator object on_data_one at 0x…>`，脚本根本不运行，也不报错（2026-12-20 实测；
  「检查数据集」「缓存文本」「缓存潜变量」三个按钮曾因此全部失效，只有「全部执行」能用）。要给同一个处理函数传
  固定参数，用返回生成器函数的工厂（`handlers_tasks._data_button`）。返回字符串的 `lambda` 不受影响。
  **给按钮绑定处理函数后，一定要在测试实例上真的点一次**，接口测试时注意只有一个返回值的接口 `gradio_client`
  直接返回字符串（再写 `[0]` 取到的是第一个字符）。
- **`elem_classes` 会落在两个元素上**：Gradio 把它同时加到组件外层 `.block` 和内层 `.prose`
  （HTML / Markdown）上。要给外层做弹性布局时选择器必须写成 `.block.xxx`，否则内层的链接和文字会被
  拆成上下两个弹性项（`.tb-link` 踩过）。
- **Row 默认顶对齐**（`unequal-height`）：想让同一行里较矮的元素垂直居中，要给它 `align-self: stretch`
  再在内部居中（见 `.block.tb-link`）。
- **客户端断开不会关闭生成器**：实测用接口连上、不取消直接断开，服务端的生成器照样跑到结束。
  所以刷新页面不打断日志读取、进程登记和「停止」；代价是被放弃的事件会一直占着一个队列名额，
  直到子进程结束。
- **队列允许同一个事件并发**：`app.py` 的 `main()` 设了 `default_concurrency_limit=8`，前一次点击还在跑时再触发一次，
  同一个处理函数会同时跑两份（实测峰值并发 2）。
- **组件的 `info=` 是常驻文字，不是图标提示**：渲染在标签下方的 `.info-text` 里，一直可见；带 `info` 的标签下边距
  还会从 8px 缩到 2px。参数说明的样式把这两处都改了（隐藏文字、下边距改回 8px，控件高度和没有说明时一致）。
- **组件包装层裁剪溢出**：每个组件外层的 `.block` 和 Row 内层的 `.form` 都是 `overflow: hidden`。要伸出控件边界的
  浮层必须挂到更外层并用 `position: fixed`（见「参数说明」）。
- **标签页标题有两套同名按钮**：DOM 里每个标签页标题有两个 `<button>`，一套不可见（高度 1px、在视口外）。
  自动化点击要选带 `aria-selected` 且高度正常的那个，点到隐藏的那套不会有任何效果。
- **下拉框的值在服务端按组件当前的选项校验**（`Dropdown.preprocess`，`allow_custom_value=False` 时）：
  不在 `choices` 里的值直接报 `Value: X is not in the list of choices`。事件返回的 `gr.update(choices=…)` 会写回
  **那个页面会话**的组件状态，所以界面里「保存 → 立刻读取」「刷新列表 → 选新项 → 读取」都正常（实测）；
  但 `gradio_client` 不在页面的会话里，拿它直接调用以该下拉框为输入的处理函数、并传一个新出现的选项，就会撞上这条校验。
  这类联动只能在浏览器里按真实点击测。
- **下拉框的选项列表是 `position: fixed` 的浮层**：不受 `.block` / `.cfg-side` 的 `overflow: hidden` 裁切，
  下方放不下时自动向上展开。右栏底部的参数方案贴着页面底边，14 个选项时列表从输入框一直向上铺到预览框上半部分，
  全部可见、都能点中（实测）。
- **下拉框标签不是 `<label>`**：Gradio 6.33 的 Dropdown 把标签渲染成 `span[data-testid="block-info"]`
  （外层 `div.container`），底色来自 `--block-title-*` 而不是 `--block-label-*`；按 `.xxx label` 写选择器不会命中
  （右栏参数方案标签曾因此没生效）。
- **`gr.Number(value=None)` 显示为 `0`**：不是空白。所以有非零默认值的训练页数字框（`dim` / `alpha` / `keep_last`）
  要显式给 `value=`，否则用户会看到 0 并被当成覆盖值传给训练。
- **弹窗与图库的 DOM 结构**：`gr.Info` 弹窗依赖 `.toast-wrap` / `.toast-body` / `.toast-header` /
  `.toast-title-row` / `.toast-messages`；Gallery 缩略图是 `.thumbnail-item`，`allow_preview=False` 关掉自带预览。
  升级 Gradio 后若弹窗样式或全屏大图失效，先检查这些类名是否还在。

## 常见修改入口

| 想改什么 | 去哪里 |
|---|---|
| 标签文字/布局/按钮 | `ui_build.py` 的 `build()` |
| 某个参数的说明文字、新增或删除一条说明 | `webui/help_text.py` 的 `HELP`（`ui_build.py` 里的 key 必须在这里有定义，否则 `build()` 直接报 `KeyError`） |
| 给新控件加「?」；浮层的外观、位置和开关规则 | 原生控件加 `info=HELP["key"]`；自定义标签行给 `_set_text(..., help_text=...)` 或 `_path_field(..., help_text=...)`。外观在 `ui_style.py` 的 `CSS`（`.km-q` / `.km-help` / `.km-pop`），定位与开关在 `_HELP_JS` |
| 分栏高度、滚动、预览铺满 | `ui_style.py` 的 `CSS`（`.km-shell` / `.km-main` / `.cfg-side`）与 `_FIT_JS` |
| 输入框高度（统一 32px）、边框色、去掉组件容器层 | `ui_style.py` 的 `CSS`（`.container > .wrap:has(input.border-none)` / `label.block > input[type="number"]` / `textarea[rows="1"]` / `.block`、`div.form` 透明）；只有单行文本框受 `textarea[rows="1"]` 限制，`prompt` / `sample_negative` 是 `lines=5` 的多行框，不受影响 |
| 顶部弹窗（`gr.Info`）的外观/位置/高度 | `ui_style.py` 的 `CSS`（`.toast-wrap` / `.toast-header` / `.toast-title-row` / `.toast-messages`） |
| 右栏参数方案标签样式、与预览的间距 | `ui_style.py` 的 `CSS`（`.preset-pick span[data-testid="block-info"]` / `.block.preset-pick`） |
| 最新采样点击打开全屏大图 | `ui_build.py` 的 `train_gallery`（`allow_preview=False`、`elem_id="train-gallery"`）+ `ui_style.py` 的 `_LIGHTBOX_JS` 与 `.km-lightbox*` 样式 |
| 字体/主题/宽度 | `ui_style.py` 的 `CSS` |
| 参数预览内容、保存/读取/导入/导出 | `handlers_params.py` 的 `on_ui_preview` / `on_save_ui` / `on_load_ui` / `on_import_ui` / `on_export_ui` |
| 启动自动载入方案、无缓存回填、缺配置自动创建 | `handlers_params.py` 的 `on_startup` / `_ui_from_config` / `on_auto_ensure` |
| 配置页参数自动写回、自动生成配置 | `handlers_params.py` 的 `on_auto_sync` / `_dataset_entry` / `_steps_knob` / `_model_paths_problem` / `on_generate`；`km.py` 的 `patch_data_config` / `patch_layers` |
| 校验配置 / 预览配置的中文日志与折叠区展开 | `handlers_params.py` 的 `on_check_config` / `on_preview_open`；`ui_build.py` 的 `cfg_preview_box` |
| 训练 / 数据准备失败时的日志尾部错误摘要与中文建议 | `handlers_tasks.py` 的 `_error_digest` / `_append_error_summary` / `on_train` / `_data_stream` |
| 参数方案下拉框（选项、默认选中哪一项、点「读取参数」前的刷新） | `handlers_params.py` 的 `_preset_names` / `on_preset_init` / `on_preset_refresh`，`km.py` 的 `ui_settings_names` |
| 「默认参数」给训练页填什么 | `handlers_params.py` 的 `_train_defaults`（控件 ↔ 参数名在 `TRAIN_KNOBS`）→ `km.py` 的 `train_config_knobs` / `vram_layer` / `config_knobs`；数字本身来自上游 `configs/moss/` 的层，不要在这里写死 |
| 读取后的提示文字 | `handlers_params.py` 的 `_default_status`（默认参数）/ `_loaded_status`（已保存方案、导入） |
| 一套方案覆盖哪些字段 | `ui_consts.py` 的 `UI_KEYS` / `TRAIN_KEYS`（`ui_build.py` 的 `build()` 里 `ui_inputs` / `train_inputs` 的顺序必须与之一致） |
| 新增专用控件 | `ui_consts.py` 的常量区 + `ADV_EXCLUDED` + `handlers_tasks.py` 的 `on_train` 签名与 `ui_build.py` 的绑定 |
| 新增配置页样式的参数行（标题 + 说明 + 控件） | `ui_build.py` 的 `_set_row`（上下文管理器：左侧 `_set_text`，`with` 块里放带 `show_label=False` 与 `elem_classes=["set-control"]` 的控件）；同一行多个控件用 `set-inline` |
| 新增/修改 `--set` 参数 | `km.py` 的 `build_config_cmd` / `data_cmd` / `train_cmd` / `sample_cmd` / `export_cmd` |
| 数据集 / 标注 / 分辨率与分桶怎么写进生成的配置 | `handlers_params.py` 的 `_dataset_updates` / `_caption_knobs` / `_resolution_knobs` / `_adapter_knobs` / `_seed_flip_knobs` / `_text_drop_knob` / `_base_precision_knob` / `_sample_knobs` / `_dropout_rate`，`km.py` 的 `patch_data_config`（通用 `knobs` 回写：已有则原地替换、没有则追加） |
| 验证集目录 / 验证间隔怎么写进配置、怎么校验 | `handlers_params.py` 的 `_validation_knobs` / `_validation_overlap_problem`；界面在 `ui_build.py` 的 `val_dataset` 与 `d_validate_every` |
| 验证集怎么参与缓存、怎么检查比例 | `handlers_tasks.py` 的 `_validation_datasets` / `_data_stream`（追加验证集一遍）/ `on_check_ratio`（分节检查验证集）；`km.py` 的 `ratio_report` |
| 自动生成配置怎么处理单个模型文件；往生成的配置里写某个参数 | `handlers_params.py` 的 `on_generate`；`km.py` 的 `single_file_placeholder` / `patch_single_file`，底层是 `patch_knobs`（替换已有赋值、启用生成器注释掉的 `# NAME = …`、或追加到文件末尾） |
| 三个数据按钮（检查数据集 / 缓存文本 / 缓存潜变量）绑定的函数 | `handlers_tasks.py` 的 `_data_button`（必须是生成器函数本身，原因见「Gradio 踩坑」） |
| 新增一个会执行命令的按钮 | `km.py` 里写 `xxx_cmd()`；`handlers_tasks.py`（或 `handlers_params.py`）里写处理函数，开头 `_busy(tag)` + `km.guard(...)`，再 `km.stream(cmd, tag=...)`；在 `km._TAG_ZH` 里给 tag 起中文名 |
| 自检规则 | `km.py` 的 `TRAIN_KNOBS` 等常量与 `selfcheck()` |
| 产物解析（曲线、图库、checkpoint） | `km.py` 的 `loss_frame` / `sample_images` / `checkpoints` |
| 训练状态行的措辞、进度与预计剩余的算法 | `km.py` 的 `train_status`（数据来自 `_JOBS`、`run_config`、`metrics.jsonl`） |
| 哪些任务互斥、重复启动时的提示文字 | `km.py` 的 `_TAG_ZH` / `busy` / `_claim`；各入口开头的 `handlers_common._busy(tag)` |
| TensorBoard 按钮、地址栏、启停 | `handlers_tasks.py` 的 `on_tb_start` / `on_tb_stop` / `_tb_link`，`km.py` 的 `tb_*` 函数 |
| TensorBoard 的同步规则、指标分组、启动参数 | `webui/tb.py` 的 `RunSync.sync` / `GROUPED` / `serve` |
| 开发模式（监视哪些文件、重启、刷新时机） | `webui/dev.py` |
| 发版打包范围、上传 GitHub Release、发版面板 | `tools/release/make-update-package.js`（`UPDATE_DIRS` / `UPDATE_ROOT_FILES` / `LOCAL_*` / `REQUIRED`）、`release-upload.js`、`release-common.js`、`serve.js` + `panel.html`；安装脚本入口 `install_deps.bat` |

## 安装与发版（2026-12-31 更新）

本机除 WebUI 外还加了两样发版相关的东西，都不属于训练框架：

- **`install_deps.bat`**（仓库根）：双击后用 PowerShell 调 `scripts\install\install.ps1`（检测 GPU/驱动 →
  选 cu130/cu128/cu126/xpu/cpu → 建 `.venv`（Python 3.12）→ 装 torch 与 `-e ".[cuda]"` / `[xpu]` →
  装 WebUI 依赖 `gradio pandas tensorboard` → `kohakumoss-doctor`），结束时 `pause` 保留结果、失败时显示退出码与文档路径。
  内容纯 ASCII、CRLF。它只是包装，不重复安装逻辑；已存在 `.venv` 时复用并更新依赖，不删除 `configs/user` / `runs` / 数据集。
  2026-12-31 在 `install.ps1` 末尾补了 WebUI 依赖安装（之前要用户手动 `uv pip install gradio pandas tensorboard`）。
- **`tools/release/`**（拷贝自 lumen-light 并发版适配）：`make-update-package.js` / `release-upload.js` /
  `serve.js` / `panel.html` / `release-common.js` / `release-panel.bat`。
  - 面板：双击 `release-panel.bat` 或 `node tools/release/serve.js`，地址 `http://127.0.0.1:8130`
    （`RELEASE_PANEL_PORT` 可改）；`serve.js` 只用 Node 内置模块，不依赖 npm 或主项目后端。
  - 打包：`node tools/release/make-update-package.js [--full] [--repo owner/repo]`，版本读 `pyproject.toml`
    的 `[project].version`；产物在 `dist/`（已 gitignore）：
    - `kohakumoss-update-<版本>.zip`：`src/`、`scripts/`、`configs/{data,heal,moss,sample}/`、`webui/`、
      `start_webui*`、`install_deps.bat`，以及根级 `pyproject.toml` / `setup.py` / `MANIFEST.in` /
      `README.md` / `LICENSE`；
    - `kohakumoss-full-<版本>.zip`（`--full`）：更新包 + git 跟踪的其余文件（`docs/` 含 `docs/assets/` 配图、`tests/`、
      `examples/`、`.github/` 等）+ `tools/release/`；
    - `version.json`：版本 / 仓库 / 下载直链 / SHA256（流式计算）/ 文件数。
  - 两个包都**不含** `.venv`（3.74 GB，且 Windows 启动器与 editable `.pth` 写死绝对路径，换目录/机器不可用；
    依赖由用户跑安装脚本装）、`configs/user/`、`runs/`、`.git/`、`.mimosa/`、`.screenshots/`、`__pycache__`、
    `*.egg-info`、权重/数据文件（`release-common.js` 的 `SKIP_DIRS` 已含 `.mimosa` / `.screenshots`，子目录里的同名目录也会被排除）。
  - 上传：`release-upload.js <tag> <file...> [--replace]`；凭据取自 git 凭据管理器（或 `GITHUB_TOKEN`），
    仓库默认 `git remote origin`，可用 `RELEASE_REPO=owner/repo` 或 `--repo` 覆盖；`target_commitish` 取当前分支。
    实测 `release-upload.js` 上传大文件时遇到过 GitHub `408 Upload body timed out`，改用
    `gh release upload <tag> dist/*.zip dist/version.json -R <owner>/<repo> --clobber` 成功。
  - 2026-12-31 上架状态：`origin` = `https://github.com/WLDFC/KohakuMossTrainer-WebUI.git`（公开仓库，中文 About
    描述，topics：moss-image / lora / gradio / webui / finetuning）；仓库历史重写为单提交（`526fd12` 初始提交 +
    `9226d26` 安装脚本更新），**不能再 `git pull` 上游**，只能手动合并；`v0.1.0` Release 已发布（update / full /
    version.json 三个附件）。`.github/workflows/release.yml`（监听 `v*`，上游的 PyPI 发布流程）已
    `gh workflow disable`（`disabled_manually`），否则打 tag 会触发它并留下失败的 `pypi` deployment
    （用 `DELETE /repos/<owner>/<repo>/deployments/<id>` 清掉过）。
  - 启动器文件名用 ASCII 的 `release-panel.bat`（不用中文名），避免 Windows bsdtar 往 zip 写 GBK 文件名在
    非中文环境乱码。

## 已知限制

安全与平台：

- 仅监听 `127.0.0.1`，无鉴权；不要改成 `0.0.0.0` 暴露到公网。TensorBoard 同理。
- 路径选择走服务端 Windows 系统对话框：`model` / `text_encoder` / `vae` 为「打开」文件框（过滤常见模型
  文件），`数据集目录` / `验证集目录` 为同风格的系统文件夹选择窗口；模型根目录需手工输入。
- 不支持多 GPU 参数面板（上游 Windows 本身也不支持多卡）。
- 窗口高度过矮（可用高度小于 420px）时，`.km-shell` 的 `min-height` 会生效，整页仍会出现滚动条。
- 页面自动刷新只在开发模式生效；普通启动改完代码需重启后端并手动刷新。

会直接覆盖、界面不提示的操作：

- **配置缺失时自动生成总是带 `--force`**：训练配置或 `<run>_data.py` 任一缺失触发自动生成时，同名文件会被整体覆盖，
  手工改过的内容会丢；配置齐全时配置页改动只走定点回写（`patch_data_config` / `patch_layers`），不会重写整文件。
  手工改过配置后，避免只删其中一个配置而触发整体重建。
- **同名运行直接开训**：上游会把旧的 `metrics.jsonl` 和 `log.txt` 改名挪到一边，相当于从头开始。
  要接着练用训练页的 `resume`（checkpoint 目录或 `latest`，带「填 latest」按钮）；用旧 LoRA 起新训练用 `init_from`。
- **`run_name` 是全局的**：配置、训练、监控、导出、保存参数都看同一个字段。想看旧运行的曲线只能改它，
  而改完再点「开始训练」就是对着旧运行名开训（见上一条）。
- **「读取参数」直接覆盖界面当前的值**：已保存的方案连配置页（含运行名和 5 个路径）一起换掉；「默认参数」只换训练页的
  常用参数和高级参数表。想保留现在的设置先点「保存参数」；下拉框标签旁的「?」里写了这一点。
- **「默认参数」填的是读取那一刻配置会给的值**：之后在配置页改了算法或显存、或改了已生成的配置文件，
  已填的数字不会自己变，要再读取一次。

功能缺口：

- 没有一键流程：配置自动维护后，仍需「2. 数据准备」和「3. 训练」两步（见「使用流程」）。
  2026-12-20 向用户提议过加「一键开始」（一次点击依次做数据准备 + 训练，在一个日志框里显示，出错即停），用户还没决定。
- 自动生成配置不检查「数据集格式」和目录结构是否匹配：选了 `kohya` 而图片都在根目录时，上游只在生成日志里给一条警告，
  要到「检查数据集」才失败。可以在生成前看一眼数据集目录（根目录有图片、没有子目录 → 提示改成 `folder` 或勾 `include_root`）。
- 验证集（2026-12-28 加）：固定按 `folder` 递归扫描，不支持选 kohya / jsonl 等其他数据源；沿用训练集的标注 / CAPTION / 分辨率设置；
  缓存是「训练集一遍 + 验证集单独一遍（`--set DATASETS=[验证集条目]`）」，没有把验证集并进 `<run>_data.py` 的 `DATASETS`，
  这样「检查数据集」和步数计划不会混入验证集；验证集图片需要同名 `.txt` / `.caption` 标注；`PARALLEL` 非 `none` 时框架不支持训练中验证。
- 配置页参数改动触发的自动写回/自动生成是后台生成器，日志会写入「执行日志」；首次缺配置自动生成约 28 秒，期间该页面其它
  配置页改动事件会排队等待。页面刚打开且无缓存/无配置时路径为空，需要先填 model 和数据集才会自动生成。
- 「检查数据集」只显示上游的统计 JSON，「图片数」「有没有图片被排除」没有单独总结成一行，要自己在日志里找
  `catalog:` 和 `"rows"`。
- 采样、数据准备、导出、配置这几类任务没有停止按钮，被「已在运行」拦下后只能等正在跑的那个结束。
- 训练在跑时不阻止启动采样或数据准备，它们会抢显存。
- 计时器一直开着：没在训练时也每 3 秒读一次 `metrics.jsonl` 并刷新曲线和图库。
- 监控页只画 loss（`lr` 读进了表但没画），没有平滑、没有多次运行对比；这些靠 TensorBoard。
- 状态行对「不是本界面启动的」训练只能按指标新旧推断：超过 `max(120 秒, 6 × 最近各行间隔的中位数)` 没有
  新指标就显示「已结束或中断」，启动阶段或训练中采样较久时可能暂时判断不准；退出码也只有本界面启动的
  训练才有。
- 日志框只保留最后 400 行（本界面启动的训练是输出流尾部，否则是 `log.txt` 尾部），没有「打开运行目录」或查看完整日志的入口。

参数说明：

- 「高级参数：全部可调参数」表里的 138 个参数没有说明（表里只有参数名和默认值）；日志框、筛选框这类非参数控件也没有。
- 只支持点击，不支持悬停；没有在触屏上试过。
- 说明里的选项和默认值是 2026-12 按上游当时的内容人工核对的，上游更新后可能过时（见「与上游的契约」第 7 条）。
- 依赖 Gradio 的页面结构：标签的 `data-testid="block-info"` 加 `.has-info` 及其后的 `.info-text`；Dropdown 标签是
  `span[data-testid="block-info"]`；`gr.Info` 弹窗的 `.toast-*` 类名；Gallery 的 `.thumbnail-item` 与 `.grid-container`。
  升级 Gradio 后如果「?」、弹窗样式或全屏大图失效，先查这些结构；原生标签的「?」是按「标签最后一行文字末尾」的位置判断的。
- Gallery 的列数由 Gradio 按「min(columns, 图片数)」写进 `--grid-cols`，图片少于 3 张时第一张会铺满整行；
  `ui_style.py` 对 `#train-gallery` / `#sample-gallery` 用 `!important` 固定 4 列方形格子
  （`grid-template-columns: repeat(4, minmax(0, 1fr))`、`aspect-ratio: 1 / 1`），
  并覆盖 `.grid-wrap` 的 `height: auto` / `overflow: hidden`（去掉滚动条），缩略图用 `object-fit: contain` 完整显示。

TensorBoard：

- 只转存数值指标，采样图片不进 TensorBoard（看采样用「训练监控」页的图库）。NaN/Inf 的点不写，
  训练因非有限值中止时曲线停在那里。
- `webui/tb.py` 同一时间只运行一份（多份会往同一个目录写重复的事件）。端口默认 6006，
  被别的程序占用时直接提示，不会自己换端口。

写了但没接上、可以清理的：

- `handlers_params.py` 的 `on_doctor` 和 `km.py` 的 `doctor_cmd()`：环境诊断的输出流，没有绑定任何按钮。
- `km.py` 的 `exports()`：列出已导出文件，没有地方用到（导出页不显示结果文件）。
- `webui/assets/fonts/`：空目录。

## 给后续 agent 的接手指令

> 先读 `webui/README.md`、`webui/app.py`、`webui/ui_build.py`、`webui/km.py`、`webui/tb.py`；
> 要改处理函数再读 `webui/handlers_params.py` / `webui/handlers_tasks.py`，要改样式/脚本读 `webui/ui_style.py`，
> 要改参数说明时再读 `webui/help_text.py`。
>
> - **改动范围**：不要修改训练框架源码；WebUI 的所有改动限制在 `webui/` 与启动脚本
>   （`start_webui*.bat/ps1`）内；发版/安装相关的改动限制在 `install_deps.bat`、`scripts/install/install.ps1`、
>   `tools/release/` 和根 `README.md` 的安装说明内。
> - **改动前后**：改之前先跑 `km.selfcheck()` 与 `app.build()`；改完用
>   `KM_WEBUI_BROWSER=0 KM_WEBUI_PORT=78xx` 启动并 `curl http://127.0.0.1:78xx/` 验证返回 200。
> - **这个工作区同时是用户正在用的**：动手前先用 `netstat -ano` 看 7860（WebUI）和 6006（TensorBoard）
>   有没有在监听，有的话那是用户的进程，不要结束、不要抢端口；测试实例一律用别的端口。
>   用户开着开发模式时，保存 `webui/*.py` 会立刻重启他的界面，先确认没有任务在跑。
>   **先分清是哪种模式**：看 7860 上监听进程的命令行——`app.py` 的上级是 `dev.py` 才是开发模式；
>   直接就是 `app.py`（它的上级是 `.venv\Scripts\python.exe` 转发进程）是普通模式，不会自动重启，
>   会一直跑旧代码。普通模式下改完代码要提醒用户自己重启，不要替他结束进程。
> - **清理测试数据只删自己建的具体路径**（例如 `runs/moss/<测试运行名>`），不要整个删 `runs/`
>   之类的共享目录：用户可能同时在往里面写东西。删之前先列一遍。
> - **哪些是真实跑过的**：截至 2026-12-22，真实跑过的是「生成配置」（单个 DiT 文件 + text_encoder + vae）、
>   「检查数据集」（200 张图）、「缓存文本」（800 条 embedding，2.07 GB）、「缓存潜变量」（200 条，196 MB）
>   和「开始训练」（运行 `my-lora`：2026-12-20 02:23 启动，跑到 step 650 / 3600，03:51 后没有新指标，日志无报错；
>   step 200 / 400 / 600 的采样、checkpoint 和自动导出已生成）。「5. 采样」「6. 导出」页的按钮和 TensorBoard
>   按钮没在这台机器上真实点过；防重复启动、TensorBoard 同步是用模拟的 `metrics.jsonl` / `config.json` 和几秒就退出的
>   假进程验证的。涉及这些的改动照这个办法测，并在汇报里说明是模拟的。
>   2026-12-22 已实测：配置页全参数自动写回、启动自动载入同名方案、无缓存从已有配置反推回填、缺配置自动生成
>   （`zz-` 测试运行名，已清理）、校验配置与预览配置的中文日志/折叠区反馈；自动生成首次约 28 秒。
>   2026-12-28 已实测（未动用户配置/数据集）：`--set DATASETS=[验证集条目]` 实跑 `inspect_data`（临时 2 张图，退出码 0）；
>   验证集配置写入/保留/清空、重叠与空目录拦截（临时配置）；数据流 5 步顺序（模拟 `km.stream`）；`preset` / `train_text_refiner` /
>   `seed` / `flip` 写入与反推（临时配置）；`on_train` 的 `warmup` 合并 `SCHEDULE` 与 `RESUME` / `INIT_FROM` 覆盖（模拟 `km.train_cmd`）；
>   「检查图片比例」端点含验证集分节（测试实例 + `gradio_client`）；新控件标签在测试实例页面可见。未真实跑验证训练（需用户显卡与数据）。
>   2026-12-29 已实测（未动用户配置/数据集）：`TEXT_DROP` / `DORA` / `SAMPLE_CFG` / `SAMPLE_NEGATIVE` /
>   `CAPTION.tag_dropout` 写入与反推（临时 `zz-` 配置，含 mix/nl 的 `tag_dropout` 传递，已清理）；
>   `UI_KEYS` 34 项与 `ui_inputs` / `on_auto_sync` 顺序一致；`prompt` / `sample_negative` 为 `lines=5`、
>   三行采样参数位于 `validate_every` 下方；临时实例（7861）返回 200（测完已停）。
>   2026-12-30 已实测（未动用户配置/数据集）：`BASE_PRECISION` / `SAMPLE_SHIFT` / `SAMPLE_SIZE` 写回与反推
>   （临时配置文件，不写 `configs/user`；含非法值回落、`_parse_sample_size` 拒绝 0 / 非 16 倍数）；
>   `UI_KEYS` 37 项与 `ui_inputs` / `on_auto_sync` 顺序一致，高级参数表 141 → 138；`km.selfcheck()` 通过、
>   `app.build()` 正常；临时实例（7861）返回 200 且 `/config` 含三个新参数（测完已停，用户 7860 开发模式正常返回 200）。
>   发版工具：`make-update-package.js --full` 打出的更新包/完整包内容过滤正确（含 `install_deps.bat`，
>   不含 `.venv` / `configs/user` / 缓存 / `.git`）、SHA256 与 `version.json` 一致；面板 `/`、
>   `/api/release-tools/status`、`/api/release-tools/package` 与非法 tag 返回 400 已验证；测试产物已清理。
>   `install_deps.bat` 未实际执行（会联网改动 `.venv`）。
>   2026-12-31 已实测/已完成：训练监控状态行加「秒/步」（`km._seconds_per_step`，用现有 my-lora 数据验证输出
>   `6.56 秒/步`）；非本界面启动的训练日志兜底（`km.log_tail()` 读 `runs/moss/<run>/log.txt` 尾 400 行）；
>   Gallery 4 列方形格子 + `object-fit: contain` + 去掉滚动条（`app.build()` 通过、测试实例 200 含新 CSS 规则）；
>   `install.ps1` 末尾新增 `gradio pandas tensorboard` 安装步骤（PowerShell 语法解析通过、`uv pip install`
>   实测可执行、update 包内 `install.ps1` 已含 `webui deps install`）；仓库迁移到独立 GitHub 仓库
>   `WLDFC/KohakuMossTrainer-WebUI` 并发布 `v0.1.0`（打包内容、Release 附件、Contributors、deployment 清理已核对）；
>   图片从 `image/` 移到 `docs/assets/` 并在根 README 的「界面预览」引用。
> - **不要为了测试去触发「缓存文本」「缓存潜变量」「开始训练」**：它们会占用用户的显卡，缓存还会写进用户的数据集目录
>   （`<数据集>/cache/`）。要测先问用户。
> - **按钮绑定了不等于能用**：改过任何 `.click(...)` 之后，在测试实例上把那个按钮真的触发一次，确认日志框拿到的是命令输出，
>   而不是 `<generator object …>`（见「Gradio 踩坑」）。用 `gradio_client` 触发的要点：从 `client.config["dependencies"]`
>   和 `components` 里按按钮文字找到接口名（三个数据按钮的参数完全相同，不能靠参数认）；一次调用会等处理函数跑完才返回
>   （自动生成配置约 28 秒）；只有一个返回值的接口直接返回字符串。
> - **用真实路径测试留下的文件**：用 `zz-` 开头的运行名在测试实例上触发自动生成配置（配置页改参数或缺配置加载预设），会写出 `configs/user/zz-*.py` 和
>   `zz-*_data.py`；上游 import 配置时还会在 `configs/user/__pycache__/` 里留下 `zz-*.pyc`。三处都要删，删之前先各 `ls` 一遍。
> - **测保存 / 读取参数时不要动用户的方案文件**：`configs/user/` 里 `*_ui.json` 是用户自己存的。造测试方案用
>   独立的文件名（例如 `zz-` 开头），删的时候只删这些确切路径；跑之前和跑之后各 `ls` 一遍。
>   用户会同时在 7860 上操作（例如自己点「保存参数」），文件变了不一定是 agent 写的——先看文件格式再下结论。
> - **本机 agent 环境装有 Mimosa 安全钩子**，下面几种写法会被直接拦截、文件写不进去：用命令行参数或
>   用户输入拼出的子进程命令；对运行时拼出的 URL 发请求；用 Bash 的重定向或 heredoc 写 `.py` 文件
>   （`python x.py > log.txt` 也会被误判成在写 `x.py`）。改用进程内 API、`curl`、Write 工具即可。
