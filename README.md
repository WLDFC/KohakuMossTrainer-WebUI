# KohakuMossTrainer-WebUI

[MOSS-Image](https://huggingface.co/OpenMOSS-Team/MOSS-Image-Base) 微调框架
[KohakuMossTrainer](https://github.com/KohakuBlueleaf/KohakuMossTrainer) 的本地 WebUI 版本：
在浏览器里完成「配置 → 数据准备 → 训练 → 监控 → 采样 → 导出」全流程，不用手写命令和配置文件。

> 本仓库在保留上游训练框架全部能力的基础上，新增了独立的 WebUI 层（`webui/`）、Windows 一键安装/启动脚本与发版工具。
> 上游英文原版说明存档于 [docs/upstream-README.md](docs/upstream-README.md)，上游文档索引见 [docs/README.md](docs/README.md)。

## 特性

- **全流程图形化**：7 个标签页覆盖配置、数据准备、训练、训练监控、采样、导出、运行记录。
- **配置自动维护**：修改界面参数自动写回 `configs/user/<运行名>.py`；缺少配置时自动生成；不再需要手动生成配置。
- **参数分层 + 中文说明**：高频参数在表层，全部可调参数在高级参数表；每个参数旁有「?」中文说明。
- **数据准备**：支持 kohya / folder 等数据源，内置图片比例检查、文本/潜变量缓存、验证集支持。
- **训练与监控**：LoRA / LoCon / LoHa / LoKr / OFT / BOFT / GLoRA / IA3 / DyLoRA / T-LoRA / 全量微调；loss 曲线、训练内采样、TensorBoard。
- **采样与导出**：用导出的适配器出图；一键导出 ComfyUI / LyCORIS / merged / diffusers 格式。
- **显存自适应**：6 GB ~ 24 GB+ 显存预设（auto / 24 / 16 / 12 / 8 / 6 GB）。
- **本地使用**：只监听 `127.0.0.1`，无鉴权，只给本机用；启动时自动让本机地址绕过 Windows 系统代理。

## 界面预览

![配置页：算法、显存、精度等参数与右侧参数预览](docs/assets/QQ_2026-12-30_03-34-39.webp)

![训练监控：loss 曲线、最新采样与参数预览](docs/assets/QQ_2026-12-30_03-34-13.webp)

## 环境要求

- Windows 10/11（WebUI 的启动脚本与系统路径对话框面向 Windows）。
- NVIDIA GPU（CUDA 12.6 及以上驱动）或 Intel Arc GPU；6 GB 显存起（推荐 12 GB+）。
- Python 3.12（安装脚本会自动创建虚拟环境）。
- 磁盘空间：模型权重约 15 GB（int8）或 26 GB（bf16），数据集另计。

## 安装

### 1. 安装训练框架依赖

双击仓库根目录的 `install_deps.bat`，或在 PowerShell 中执行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install\install.ps1
```

脚本会：检测 GPU 与驱动 → 选择对应的 torch 源（cu130 / cu128 / cu126 / xpu / cpu）→ 创建 `.venv`（Python 3.12）
→ 安装 torch 与 kohakumoss → 安装 WebUI 依赖（`gradio`、`pandas`、`tensorboard`）→ 运行 `kohakumoss-doctor` 环境诊断。

安装完成后 `.venv` 约 3.7 GB（含 torch cu130 与全部依赖；cpu 版会小一些），模型权重另计。

如果只补装 WebUI 依赖（例如旧环境）：

```powershell
uv pip install --python .venv\Scripts\python.exe gradio pandas tensorboard
# 没有 uv 时：
.venv\Scripts\python.exe -m pip install gradio pandas tensorboard
```

### 2. 下载模型权重

ComfyUI 布局（约 15 GB，int8 DiT + 文本编码器 + VAE）：

```powershell
hf download Comfy-Org/MOSS-Image diffusion_models/moss_image_base_int8_convrot.safetensors text_encoders/qwen3.5_9b_int8_convrot.safetensors vae/flux2-vae_small.safetensors --local-dir ComfyUI/models
```

或 Hugging Face 原版布局（约 26 GB，bf16）：

```powershell
hf download OpenMOSS-Team/MOSS-Image-Base --local-dir models/MOSS-Image-Base
```

文件说明与更多布局见 [docs/guides/weights.md](docs/guides/weights.md)。

## 启动

双击 `start_webui.bat`（或 `start_webui.ps1`），浏览器会自动打开 <http://127.0.0.1:7860>；关闭命令行窗口即停止服务。

可用环境变量：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `KM_WEBUI_PORT` | `7860` | WebUI 端口（端口被占用时修改） |
| `KM_WEBUI_BROWSER` | `1` | 设为 `0` 不自动打开浏览器 |
| `KM_TB_PORT` | `6006` | TensorBoard 端口 |

开发模式（修改 `webui/` 下代码后自动重启后端并刷新页面）：双击 `start_webui_dev.bat`。

## 快速上手

1. **「1. 配置」**：填写运行名 `run_name`，选择 `model` / `text_encoder` / `vae` 与数据集目录
   （路径框旁的按钮可弹出 Windows 系统对话框选择），再选算法、显存、精度、步数等。
   参数修改会自动写回 `configs/user/<运行名>.py`，缺少配置时自动生成。
2. **「2. 数据准备」→「全部执行」**：依次检查数据集 → 缓存文本 → 缓存潜变量，哪一步失败就停在哪一步；
   中断后重跑会跳过已经算好的部分。
3. **「3. 训练」→「开始训练」**：训练日志显示在页面底部，顶部两行是运行状态与最新指标。

训练过程中在「4. 训练监控」查看 loss 曲线与采样；完成后用「6. 导出」把 checkpoint 转成 ComfyUI / LyCORIS 文件，
用「5. 采样」出图，「7. 运行记录」查看历次运行汇总。

## 界面说明

| 标签页 | 内容 |
| --- | --- |
| 1. 配置 | 算法、适配器挂载范围 `preset`、DoRA、数据集格式、步数、随机种子、显存、精度、底模精度；数据集与标注（`txt_as`、CAPTION 模板、`shuffle`、`flip`、`tag_dropout`、验证间隔等）；训练内采样（提示词、引导强度、偏移、尺寸、负面词）；分辨率与分桶；「校验配置」「预览配置」 |
| 2. 数据准备 | 「检查数据集」「检查图片比例」「缓存文本」「缓存潜变量」「全部执行」 |
| 3. 训练 | 常用训练参数（`lr`、`warmup`、`batch_size`、`dim`、`alpha`、`sample_every`、`sample_steps`、`save_every`、`keep_last`、`save_format`、`resume`、`init_from`、`memory_profile`、优化器/组批等）与高级参数表 |
| 4. 训练监控 | 训练状态、loss 曲线、最新采样大图、TensorBoard |
| 5. 采样 | 提示词、负面词、适配器列表、步数、CFG、尺寸、种子、输出目录 |
| 6. 导出 | checkpoint 下拉选择、导出格式（`comfy` / `hf` / `lycoris` / `merged` / `diffusers`）、输出路径 |
| 7. 运行记录 | 每次运行的步数、loss、lr、吞吐、checkpoint 数、最近更新 |

参数方案：右栏底部的「参数方案」下拉框可保存/读取/导出/导入整套参数；页面启动时自动载入与当前 `run_name` 同名的方案。

## 数据集与标注

- **格式**：`kohya` 使用 `数字_名称` 一级子文件夹（不递归，根目录图片默认忽略，可勾 `include_root`）；`folder` 递归扫描所有图片。
- **标注**：`.txt` 按 `txt_as` 解析为 tags 或自然语言；`.caption` 恒为自然语言；`.json` / `.jsonl` / `.parquet` 可同时携带两者。
- **CAPTION 模板**：`tags` 只用标签；`nl` 有自然语言就用、否则回退 tags；`mix` 按 `p_nl` 混合。
- **混合打标**：同一目录里部分图用 tag、部分用自然语言时，把自然语言的 `.txt` 改名为 `.caption`，`txt_as` 选 `tags`、`CAPTION 模板` 选 `nl`。
- **验证集**：顶层「验证集目录」+ 配置页「验证间隔 validate_every（步）」；验证集沿用训练集的标注与分辨率设置，图片同样需要标注文件。
- **缓存**：仅改训练参数（lr、dim、steps 等）无需重跑缓存；改字幕模板/触发词只需重跑「缓存文本」；改分辨率/裁剪/VAE 需重跑「缓存潜变量」。

详细说明见 [docs/guides/datasets.md](docs/guides/datasets.md) 与 [docs/concepts/data.md](docs/concepts/data.md)。

## 显存与精度

配置页「显存」下拉框选择预设层：

| 选项 | 适合显存 | 说明 |
| --- | --- | --- |
| `auto` | 自动 | 按当前空闲显存选择能容纳的最快方案 |
| `24` | 24 GB | `balanced`，16 个常驻块，其余流式加载 |
| `16` | 16 GB | `low`，4 个常驻块，激活卸载，优化器状态放主机内存 |
| `12` | 12 GB | 4 个常驻块，激活与梯度卸载，优化器状态放主机内存 |
| `8` | 8 GB | `minimal`，2 个常驻块，激活与梯度卸载，VAE 分块 |
| `6` | 6 GB | 2 个常驻块，需要离线文本 + 潜变量缓存 |

精度：训练精度 `bf16` / `fp16`（自动适配无 bf16 的显卡）；底模精度 `auto` / `compute` / `fp8` / `int8` / `quant` / `fp8_compute` / `mxfp8`。
完整显存目录与实测速度见 [docs/upstream-README.md](docs/upstream-README.md) 与 [docs/concepts/profiles.md](docs/concepts/profiles.md)。

## 常见问题

| 现象 | 原因 | 解决 |
| --- | --- | --- |
| 提示「model 填的是单个 DiT 权重文件，必须同时填写 text_encoder 和 vae」 | 单个 DiT 文件不含文本编码器和 VAE | 填上 `text_encoder`、`vae` 路径 |
| 生成配置报 `no transformer file in …` | `model` 填了 ComfyUI 的 `models` 目录，但 DiT 文件不在 `diffusion_models/` 或文件名不符合 | 把 `model` 改填 DiT 文件本身，或检查目录结构 |
| 检查数据集失败 `no images in the subfolders` | 数据集格式选了 `kohya`，图片却在根目录 | 改为 `folder` 或勾选 `include_root` |
| 自然语言描述被当成标签 | `txt_as` 与 `CAPTION 模板` 默认是 `tags` | 改成 `nl`（混合打标见上文） |
| `captioned_share` 小于 1 | 有图片缺少同名描述文件 | 补齐 `.txt` / `.caption` |
| `overlong_dropped` 大于 0 | 描述超过 `MAX_TOKENS` 被丢弃 | 调大 `MAX_TOKENS` 或改 `OVERLONG` |
| 开始训练立即失败，提示缓存不一致 | 没做数据准备，或做完后改了分辨率/模板/VAE | 回「2. 数据准备」重跑「缓存文本」「缓存潜变量」或「全部执行」 |
| 报 `MAX_TOKENS must be >= 2` | 训练页 `max_tokens` 填了 0 | 留空（用配置值）或填 ≥ 2 |
| 启动后端口被占用 | 7860 被其他程序占用 | 设置 `KM_WEBUI_PORT` 后重启 |

## 文档

- 上游英文说明：[docs/upstream-README.md](docs/upstream-README.md)
- 上游文档索引：[docs/README.md](docs/README.md)（安装、配置、数据集、训练、推理、导出、性能表）
- WebUI 维护说明（开发者）：[webui/README.md](webui/README.md)
- 示例脚本：[scripts/examples/README.md](scripts/examples/README.md)

## 项目结构

```
webui/                WebUI 全部代码（Gradio 6，单进程，无前端构建）
start_webui.bat/.ps1  Windows 启动脚本
start_webui_dev.bat   开发模式启动（改代码自动重启并刷新）
install_deps.bat      依赖一键安装（调用 scripts/install/install.ps1）
tools/release/        发版打包 / 上传工具
docs/                 上游文档与上游 README 存档
```

## 许可证

[KohakuMoss License 1.0](LICENSE)：Apache License 2.0 附加一条命名条款——基于 KohakuMoss 的衍生作品、包、产品或服务名称中必须包含 "Kohaku"。
用本框架训练或生成的模型、适配器和图片不受影响。
