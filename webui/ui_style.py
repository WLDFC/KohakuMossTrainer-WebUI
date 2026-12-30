"""WebUI 的样式与页面脚本：CSS、分栏高度校正、参数说明浮层、开发模式自动刷新。"""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import quote

FOLDER_ICON = Path(__file__).resolve().parent / "assets" / "icons" / "folder.svg"
BUILD_FILE = Path(__file__).resolve().parent / "assets" / "build_id.txt"

# 开发模式：dev.py 每次重启就绪后改写 build_id.txt，页面轮询到变化后自动刷新。
# 首次加载时先读一次当前构建号作为基准，避免依赖服务端启动时的快照。
_RELOAD_JS = """
(async () => {
  const url = __KM_BUILD_URL__;
  let seen = '';
  try {
    const first = await fetch(url, {cache: 'no-store'});
    if (!first.ok) return;
    seen = (await first.text()).trim();
  } catch (e) { return; }
  if (!seen) return;
  setInterval(async () => {
    try {
      const r = await fetch(url, {cache: 'no-store'});
      if (!r.ok) return;
      const id = (await r.text()).trim();
      if (id && id !== seen) location.reload();
    } catch (e) {}
  }, 1500);
})();
"""


def _dev_reload_js() -> str | None:
    """只有 dev.py 启动（KM_WEBUI_DEV=1）时才注入自动刷新脚本。"""
    if os.environ.get("KM_WEBUI_DEV") != "1" or not BUILD_FILE.exists():
        return None
    url = "/gradio_api/file=" + quote(str(BUILD_FILE).replace("\\", "/"))
    return _RELOAD_JS.replace("__KM_BUILD_URL__", json.dumps(url))


# 让左右分栏铺满视口剩余高度：标题/自检区高度变化（折叠展开）后自动重算，
# 这样左侧参数区滚动、右侧预览固定，整页不出现滚动条。
_FIT_JS = """
(() => {
  const fit = () => {
    const shell = document.querySelector('.km-shell');
    if (!shell) return;
    const top = shell.getBoundingClientRect().top + window.scrollY;
    shell.style.height = Math.max(320, window.innerHeight - top - 8) + 'px';
  };
  let tries = 0;
  const timer = setInterval(() => {
    if (document.querySelector('.km-shell') || ++tries > 50) {
      clearInterval(timer);
      fit();
    }
  }, 200);
  window.addEventListener('resize', fit);
  document.addEventListener('click', () => setTimeout(fit, 350), true);
})();
"""

# 参数说明浮层：整个页面只有一个（.km-pop，position: fixed），挂在界面根节点下，点「?」时填入文字并定位。
# 不做成每个控件自带一个浮层，是因为 Gradio 的组件包装层都是 overflow: hidden：
# 控件自带的浮层伸不出自己的边界，还会被后面的行盖住。
_HELP_JS = """
(() => {
  const init = () => {
    const root = document.querySelector('.gradio-container');
    if (!root || document.querySelector('.km-pop')) return;
    const pop = document.createElement('div');
    pop.className = 'km-pop';
    pop.setAttribute('role', 'tooltip');
    root.appendChild(pop);
    let owner = null;    // 当前显示的说明对应的触发元素
    let place = null;    // 重新定位用

    // 原生标签的说明由 Gradio 渲染成文字 + <br>，这里把 <br> 还原成换行
    const read = (el) => Array.from(el.childNodes)
      .map((n) => (n.nodeName === 'BR' ? '\\n' : n.textContent)).join('');

    const close = () => { pop.classList.remove('open'); owner = null; };

    const open = (trigger, text, anchor) => {
      if (!text || !text.trim()) return;
      owner = trigger;
      pop.textContent = text;
      pop.classList.add('open');
      place = () => {
        const r = anchor.getBoundingClientRect();
        if (r.bottom < 0 || r.top > window.innerHeight) { close(); return; }   // 触发元素已被滚出视野
        const w = pop.offsetWidth, h = pop.offsetHeight;
        const vw = window.innerWidth, vh = window.innerHeight;
        // 默认与控件左对齐；右侧放不下时左移，尽量留在左栏（.km-main）内，不盖住右栏的参数预览
        const column = anchor.closest('.km-main');
        const rightEdge = column ? column.getBoundingClientRect().right : vw - 8;
        const left = Math.max(8, Math.min(r.left, rightEdge - w - 8));
        let top = r.bottom + 8;                          // 默认放在控件下方
        if (top + h > vh - 8) {                          // 下方放不下：移到上方；再放不下就贴窗口底边
          top = r.top - h - 8 >= 8 ? r.top - h - 8 : Math.max(8, vh - h - 8);
        }
        pop.style.left = left + 'px';
        pop.style.top = top + 'px';
      };
      place();
    };

    // 原生标签上的「?」是样式的伪元素，不是真实节点：
    // 点击落在标签文字末尾之后（即「?」所在的位置）才算点中了「?」
    const onIcon = (span, x) => {
      const range = document.createRange();
      range.selectNodeContents(span);
      const rects = range.getClientRects();
      if (!rects.length) return false;
      const textEnd = rects[rects.length - 1].right;           // 最后一行文字的右端
      const icon = Math.min(textEnd + 6, span.getBoundingClientRect().right - 19);   // 「?」左缘
      return x >= icon - 3;
    };

    document.addEventListener('click', (e) => {
      const target = e.target instanceof Element ? e.target : null;
      if (target && target.closest('.km-pop')) return;           // 点在浮层里（比如选中文字）：保持打开
      const custom = target && target.closest('.km-help');       // 自定义标签行上的「?」
      if (custom) {
        e.preventDefault();
        const body = custom.querySelector('.km-body');
        if (owner === custom) close(); else open(custom, body ? body.textContent : '', custom);
        return;
      }
      const span = target && target.closest('[data-testid="block-info"].has-info');   // 原生标签
      if (span && onIcon(span, e.clientX)) {
        e.preventDefault();                                       // 点「?」时不要把焦点移进输入框
        const info = span.nextElementSibling;                     // Gradio 渲染的说明文字（样式已隐藏）
        const text = info && info.classList.contains('info-text') ? read(info) : '';
        if (owner === span) close(); else open(span, text, span.parentElement);
        return;
      }
      close();                                                    // 点了别处：关闭
    }, true);
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') close();
      // 自定义标签行上的「?」可以聚焦，键盘也能打开
      const focused = e.target instanceof Element && e.target.classList.contains('km-help');
      if (focused && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); e.target.click(); }
    });
    // 触发元素被滚动或窗口变化后位置会错开：跟着重新定位
    const moved = (el) => el === document || (el instanceof Element && el !== pop && el.contains(owner));
    document.addEventListener('scroll', (e) => { if (owner && place && moved(e.target)) place(); }, true);
    window.addEventListener('resize', () => { if (owner && place) place(); });
  };
  let tries = 0;
  const timer = setInterval(() => {
    if (document.querySelector('.gradio-container') || ++tries > 50) { clearInterval(timer); init(); }
  }, 200);
})();
"""


# 最新采样全屏大图：点击缩略图打开全屏遮罩（关闭 Gradio 自带的小图预览），右上角 X / 点遮罩 / Esc 关闭。
_LIGHTBOX_JS = """
(() => {
  const ensure = () => {
    let box = document.querySelector('.km-lightbox');
    if (box) return box;
    box = document.createElement('div');
    box.className = 'km-lightbox';
    box.setAttribute('role', 'dialog');
    box.setAttribute('aria-modal', 'true');
    const img = document.createElement('img');
    img.className = 'km-lightbox-img';
    const close = document.createElement('button');
    close.className = 'km-lightbox-close';
    close.type = 'button';
    close.setAttribute('aria-label', '关闭大图');
    close.textContent = '✕';
    close.addEventListener('click', (e) => { e.stopPropagation(); hide(); });
    box.appendChild(img);
    box.appendChild(close);
    box.addEventListener('click', (e) => { if (e.target === box) hide(); });
    document.body.appendChild(box);
    return box;
  };
  const hide = () => {
    const box = document.querySelector('.km-lightbox');
    if (box) box.classList.remove('open');
    document.documentElement.style.overflow = '';
  };
  const open = (src, alt) => {
    const box = ensure();
    const img = box.querySelector('.km-lightbox-img');
    img.src = src;
    img.alt = alt || '';
    box.classList.add('open');
    document.documentElement.style.overflow = 'hidden';
  };
  document.addEventListener('click', (e) => {
    const target = e.target instanceof Element ? e.target : null;
    if (!target) return;
    if (target.closest('.km-lightbox')) return;
    const thumb = target.closest('#train-gallery .thumbnail-item');
    if (!thumb) return;
    const img = thumb.querySelector('img');
    if (!img) return;
    e.preventDefault();
    e.stopPropagation();
    open(img.currentSrc || img.src, img.alt || '');
  }, true);
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') hide(); });
})();
"""


def _page_js() -> str:
    """页面脚本：始终校正分栏高度、提供参数说明浮层与全屏大图；开发模式再叠加自动刷新。"""
    parts = [_FIT_JS, _HELP_JS, _LIGHTBOX_JS]
    reload_js = _dev_reload_js()
    if reload_js:
        parts.append(reload_js)
    return "\n".join(parts)


CSS = """
:root, .dark {
    --km-font: "Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei",
        system-ui, -apple-system, Arial, sans-serif;
    --km-mono: Consolas, "Courier New", monospace;
    /* 深色主题：石墨底 + 青蓝强调（覆盖主题变量，浅/深系统配色下都保持一致） */
    color-scheme: dark;
    --body-background-fill: #0b0e13 !important;
    --background-fill-primary: #0f151d !important;
    --background-fill-secondary: #151d27 !important;
    --background-fill-secondary-hover: #1b2532 !important;
    --block-background-fill: #121a24 !important;
    --panel-background-fill: #0f151d !important;
    --code-background-fill: #0a0f16 !important;
    --input-background-fill: #0a0f16 !important;
    --input-background-fill-focus: #0c131b !important;
    --table-even-background-fill: #101720 !important;
    --table-odd-background-fill: #131b25 !important;
    --checkbox-label-background-fill: #121a24 !important;
    --checkbox-label-background-fill-hover: #16202b !important;
    --checkbox-label-background-fill-selected: #12222f !important;
    --border-color-primary: #24303f !important;
    --border-color-secondary: #1c2633 !important;
    --border-color-accent: #2a4a63 !important;
    --border-color-accent-subdued: #1d3547 !important;
    --block-border-color: #202b39 !important;
    --panel-border-color: #1c2633 !important;
    --input-border-color: #26313f !important;
    --input-border-color-focus: #38bdf8 !important;
    --table-border-color: #1e2835 !important;
    --checkbox-border-color: #33465c !important;
    --checkbox-border-color-selected: #38bdf8 !important;
    --body-text-color: #d8e3ef !important;
    --body-text-color-subdued: #8ea1b6 !important;
    --text-color: #d8e3ef !important;
    --block-info-text-color: #8ea1b6 !important;
    --accordion-text-color: #c9d7e6 !important;
    --table-text-color: #d8e3ef !important;
    --input-placeholder-color: #64748b !important;
    --checkbox-label-text-color: #c9d7e6 !important;
    --color-accent: #38bdf8 !important;
    --color-accent-base: #0ea5e9 !important;
    --color-accent-soft: rgba(56, 189, 248, 0.14) !important;
    --color-accent-rgb: 56, 189, 248 !important;
    --link-text-color: #5cc8ff !important;
    --link-text-color-hover: #8ad9ff !important;
    --link-text-color-active: #8ad9ff !important;
    --link-text-color-visited: #5cc8ff !important;
    --color-text-link: #5cc8ff !important;
    --block-label-background-fill: #16344a !important;
    --block-label-text-color: #9bd8ff !important;
    --block-label-border-color: #1f3c55 !important;
    --block-label-shadow: none !important;
    --block-title-background-fill: #16344a !important;
    --block-title-text-color: #9bd8ff !important;
    --block-title-border-color: #1f3c55 !important;
    --button-primary-background-fill: #0e7490 !important;
    --button-primary-background-fill-hover: #0891b2 !important;
    --button-primary-text-color: #ffffff !important;
    --button-primary-text-color-hover: #ffffff !important;
    --button-primary-border-color: #0e7490 !important;
    --button-primary-border-color-hover: #0891b2 !important;
    --button-primary-border-color-focus: #38bdf8 !important;
    --button-secondary-background-fill: #1a2431 !important;
    --button-secondary-background-fill-hover: #223141 !important;
    --button-secondary-text-color: #d8e3ef !important;
    --button-secondary-text-color-hover: #ffffff !important;
    --button-secondary-border-color: #26313f !important;
    --button-secondary-border-color-hover: #33465c !important;
    --checkbox-background-color-selected: #0e7490 !important;
    --checkbox-background-color-hover: #16202b !important;
    --slider-color: #38bdf8 !important;
}
body {
    background: var(--body-background-fill) !important;
}
gradio-app, gradio-app * {
    font-family: var(--km-font) !important;
}
gradio-app pre, gradio-app code, gradio-app .cm-editor, gradio-app .cm-content,
gradio-app textarea[data-testid="textbox"] {
    font-family: var(--km-mono) !important;
}
/* 参数行：左侧参数名 + 中文说明，右侧输入控件 */
.set-row {
    align-items: center !important;
    gap: 24px !important;
    padding: 10px 6px !important;
    border-bottom: 1px solid var(--border-color-secondary);
}
.set-text, .set-text .html-container {
    padding: 0 !important;
    background: none !important;
    border: none !important;
}
.set-title {
    font-size: 14px;
    font-weight: 600;
    color: var(--body-text-color);
    line-height: 1.35;
}
.set-desc {
    margin-top: 2px;
    font-size: 12.5px;
    color: var(--body-text-color-subdued);
    line-height: 1.4;
}
.set-row > :not(.set-text) {
    flex: 0 1 380px !important;
    max-width: 380px !important;
    margin-left: auto;
}
/* 同一行里放多个控件（例如 checkpoint 下拉框 + 刷新按钮） */
.set-row > .set-inline {
    flex-wrap: nowrap !important;
    align-items: center !important;
    gap: 8px !important;
}
.set-inline .set-control {max-width: none; flex: 1 1 auto !important;}
.set-inline .set-inline-btn {flex: 0 0 auto !important;}
.set-control {max-width: 380px;}
/* 右栏：参数预览与下方「参数方案」之间留出间距 */
.block.preset-pick {margin-top: 14px !important;}
/* 右栏「保存参数 / 读取参数」与「导出配置 / 导入配置」两行按钮统一固定高度：
   自然高度 26px 在 125% 缩放下是 32.5 设备像素，两行取整后差 1px，固定为 4 的倍数（×1.25 / ×1.5 都是整数） */
.cfg-side .row button {
    height: 28px;
    min-height: 28px;
    padding-top: 0 !important;
    padding-bottom: 0 !important;
    box-sizing: border-box;
}
/* 这两行按钮之间的间距（左右、上下）从 16px 收紧到 8px：行内 gap 减半，第二行用负外边距抵掉父级 gap 的一半 */
.cfg-side .row {gap: 8px !important;}
.cfg-side .row + .row {margin-top: -8px;}
/* 右栏「参数方案」标签：去掉 Gradio 原生标签（span[data-testid=block-info]）的色块，改成白色文字 */
.preset-pick span[data-testid="block-info"] {
    margin: 0 0 8px 0 !important;
    padding: 0 !important;
    background: none !important;
    border: none !important;
    color: var(--body-text-color) !important;
    font-weight: 600 !important;
    font-size: 14px !important;
}
/* 右侧参数预览栏 */
.cfg-side {
    height: 100%;
    min-height: 0;
    display: flex !important;
    flex-direction: column !important;
    flex-wrap: nowrap !important;
    overflow: hidden;
}
.cfg-side .cm-editor, .cfg-side pre, .cfg-side code {font-size: 12px !important;}
/* form -> block -> wrap -> label/textarea 逐层放开高度，让预览撑满剩余空间 */
.cfg-side > .form {
    flex: 1 1 auto !important;
    min-height: 0 !important;
    display: flex !important;
    flex-direction: column !important;
}
.cfg-side .cfg-view {
    flex: 1 1 auto !important;
    min-height: 0 !important;
    display: flex !important;
    flex-direction: column !important;
}
.cfg-side .cfg-view > .wrap {
    flex: 1 1 auto !important;
    min-height: 0 !important;
}
.cfg-side .cfg-view label {
    height: 100% !important;
}
.cfg-side .cfg-view .input-container {
    height: 100% !important;
    min-height: 0 !important;
    display: flex !important;
    flex-direction: column !important;
}
.cfg-view textarea {
    font-family: var(--km-mono) !important;
    font-size: 12px !important;
    line-height: 1.5 !important;
    height: 100% !important;
    flex: 1 1 auto !important;
    min-height: 0 !important;
}
/* 左右分栏：只有左侧可编辑参数滚动，右侧预览固定并自带滚动条 */
.km-shell {
    height: calc(100vh - 168px); /* 兜底值，页面脚本会按实际标题高度再校正 */
    min-height: 420px;
    flex-wrap: nowrap !important;
    align-items: stretch !important;
}
.km-main {
    height: 100%;
    min-height: 0;
    flex-wrap: nowrap !important; /* 否则内容超高时会被折成多列（横向溢出） */
    overflow-y: auto;
    overflow-x: hidden;
    padding-right: 4px;
}
/* 路径字段：标签行 = 原生标签样式 + 紧贴其右的文件夹按钮 */
.path-field {gap: 0 !important;}
.path-head {
    align-items: center !important;
    gap: 6px !important;
    margin-bottom: 8px;
    padding-left: 12px;
    flex-wrap: nowrap;
}
.path-head > * {flex: 0 0 auto !important; width: auto !important; min-width: 0 !important;}
.path-label-wrap {padding: 0 !important; background: none !important; border: none !important;}
.path-label-wrap .html-container {padding-left: 0 !important; padding-right: 0 !important;}
.path-label {
    z-index: var(--layer-2);
    box-shadow: var(--block-label-shadow);
    border: var(--block-label-border-width) solid var(--block-label-border-color);
    border-top: none;
    border-left: none;
    border-radius: var(--block-label-radius);
    background: var(--block-label-background-fill);
    padding: var(--block-label-padding);
    color: var(--block-label-text-color);
    font-weight: var(--block-label-text-weight);
    font-size: var(--block-label-text-size);
    line-height: var(--line-sm);
    display: inline-flex;
    align-items: center;
    white-space: nowrap;
}
.folder-btn {
    min-width: 30px !important;
    max-width: 30px !important;
    height: 26px !important;
    align-self: center;
    padding: 0 !important;
}
.folder-btn img {
    width: 16px !important;
    height: 16px !important;
    opacity: 0.9;
}
/* TensorBoard 地址栏：和按钮同一行。elem_classes 会同时落在外层 .block 和内层 .prose 上，
   弹性布局只加在外层（内层保持普通排版，链接和说明文字才排在同一行）。
   Row 默认顶对齐，外层撑满行高后垂直居中。 */
.block.tb-link {
    display: flex !important;
    flex-direction: column;
    justify-content: center;
    align-self: stretch;
    min-width: 0;
    padding: 0 0 0 12px !important;
}
.tb-link {
    font-size: 14px;
    color: var(--body-text-color-subdued);
}
.tb-link .html-container {padding: 0 !important;}
.tb-link a {color: var(--link-text-color);}
.gradio-container {
    max-width: 100% !important;
    padding-top: 6px !important;
    padding-bottom: 0 !important;
}
.gradio-container h1 {margin: 0 0 8px !important;}
.main.fillable {padding-bottom: 0 !important;}
/* 输入框：细边框，颜色沿用原来的输入框边框色，聚焦时变青蓝 */
.gradio-container textarea,
.gradio-container input:not([type="checkbox"]):not([type="radio"]):not([type="range"]):not([type="file"]) {
    border: 1px solid var(--input-border-color) !important;
}
.gradio-container textarea:focus,
.gradio-container input:not([type="checkbox"]):not([type="radio"]):not([type="range"]):not([type="file"]):focus {
    border-color: var(--input-border-color-focus) !important;
}
/* 去掉输入框外面的组件容器层（底色带 + 留白），只保留输入框自己的细边框；
   折叠区（.gr-accordion）和表格（.table-wrap）保留自己的容器 */
.gradio-container .block:not(.gr-accordion):not(:has(.table-wrap)):has(textarea),
.gradio-container .block:not(.gr-accordion):not(:has(.table-wrap)):has(input:not([type="checkbox"]):not([type="radio"]):not([type="range"]):not([type="file"])) {
    background: transparent !important;
    box-shadow: none !important;
    padding: 0 !important;
}
/* Gradio 用 .form 包裹层的边框色背景 + 1px 间隙画分隔线；去掉上面容器层后
   滑块/数字框这类自身没有底色的控件会露出这层颜色，这里一并设为透明 */
.gradio-container div.form {
    background: transparent !important;
    box-shadow: none !important;
}
/* 统一输入控件的高度为 32px（下拉框 / 数字框 / 单行文本框），配置页与训练页一致；
   多行文本框（rows > 1，如日志、配置预览）不受影响。
   下拉框用 `.container > .wrap` 限定，避免误匹配页面根部的 .wrap 容器 */
.gradio-container .container > .wrap:has(input.border-none) {
    height: 32px;
    align-items: center;
    border: 1px solid var(--input-border-color) !important;
    border-radius: var(--input-radius) !important;
    box-sizing: border-box;
}
.gradio-container .container > .wrap:has(input.border-none):focus-within {
    border-color: var(--input-border-color-focus) !important;
}
.gradio-container .container > .wrap:has(input.border-none) .wrap-inner,
.gradio-container .container > .wrap:has(input.border-none) .secondary-wrap {
    height: 100%;
}
.gradio-container .container > .wrap:has(input.border-none) input.border-none {
    border: none !important;
    box-shadow: none !important;
    margin: 0 !important;
    height: 100%;
}
.gradio-container label.block > input[type="number"] {
    height: 32px;
    padding: 4px 10px;
    box-sizing: border-box;
}
.gradio-container textarea[rows="1"] {
    height: 32px !important;
    min-height: 0 !important;
    padding: 4px 10px !important;
    box-sizing: border-box !important;
}
footer {display: none !important;}

/* ===== 参数说明：「?」图标 + 全局浮层 =====
   两类标签、同一个浮层（.km-pop，由页面脚本 _HELP_JS 创建和定位）：
   · 原生标签（文本框 / 数字框 / 下拉框）：说明文字通过组件的 info= 交给 Gradio。
     Gradio 默认把这段文字一直显示在标签下方，这里把它隐藏，
     并在标签文字后面用伪元素画一个「?」；
   · 自定义标签行（顶部路径字段、配置页参数行）：HTML 里直接写一个 .km-help「?」。 */
[data-testid="block-info"].has-info {
    /* Gradio 给带说明的标签只留 2px 下边距；恢复成和普通标签一样，控件高度才不变 */
    margin-bottom: 8px !important;
    cursor: help;
}
[data-testid="block-info"].has-info::after,
.km-q {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex: none;
    width: 15px;
    height: 15px;
    border-radius: 50%;
    border: 1px solid var(--block-label-border-color);
    background: var(--block-label-background-fill);
    color: var(--block-label-text-color);
    font-size: 11px;
    font-weight: 700;
    line-height: 1;
    vertical-align: 2px;
}
[data-testid="block-info"].has-info::after {
    content: "?";
    margin-left: 6px;
}
[data-testid="block-info"].has-info:hover::after,
.km-help:hover .km-q,
.km-help:focus .km-q {
    border-color: var(--color-accent);
    background: var(--color-accent);
    color: #0b0e13;
}
[data-testid="block-info"].has-info + .info-text {display: none !important;}
.km-help {
    display: inline-flex;
    margin: -3px 0 -3px 4px; /* 负外边距 + 内边距：扩大可点范围，不改变排版 */
    padding: 3px;
    vertical-align: middle;
    cursor: help;
    outline: none;
}
.km-body {display: none;}
.km-pop {
    display: none;
    position: fixed;
    left: 0;
    top: 0;
    z-index: 1000;
    width: max-content;
    max-width: min(460px, calc(100vw - 16px));
    padding: 10px 13px;
    border: 1px solid var(--border-color-accent);
    border-radius: 8px;
    background: var(--background-fill-primary);
    color: var(--body-text-color);
    box-shadow: 0 10px 28px rgba(0, 0, 0, 0.5);
    font-size: 13px;
    line-height: 1.6;
    white-space: pre-line;
    cursor: auto;
}
.km-pop.open {display: block;}

/* ===== 顶部弹窗（gr.Info / gr.Warning 等）：页面顶部居中，去掉「信息」标题行以压缩高度 =====
   只保留正文和右上角关闭按钮；Gradio 的标题行（图标 + 标题 + 折叠箭头）绝对定位后不再占高度 */
.toast-wrap {
    left: 50% !important;
    right: auto !important;
    transform: translateX(-50%) !important;
    align-items: center !important;
    width: min(560px, calc(100vw - 24px)) !important;
}
.toast-wrap .toast-header {
    position: absolute !important;
    top: 2px !important;
    right: 2px !important;
    padding: 0 !important;
    background: none !important;
    pointer-events: none;
}
.toast-wrap .toast-header > div:first-child {display: none !important;}
.toast-wrap .toast-title-row {display: none !important;}
.toast-wrap .toast-close {
    pointer-events: auto;
    width: 22px !important;
    height: 22px !important;
    font-size: 16px !important;
}
.toast-wrap .toast-messages {padding: 8px 30px 8px 12px !important;}
.toast-wrap .toast-message-item {padding: 0 !important;}

/* ===== 最新采样全屏大图（点击缩略图打开；全屏遮罩盖住页面，期间不能操作其他控件） ===== */
.km-lightbox {
    display: none;
    position: fixed;
    inset: 0;
    z-index: 9999;
    background: rgba(3, 6, 10, 0.9);
    align-items: center;
    justify-content: center;
    padding: 32px;
    cursor: zoom-out;
}
.km-lightbox.open {display: flex;}
.km-lightbox-img {
    max-width: 100%;
    max-height: 100%;
    object-fit: contain;
    border-radius: 8px;
    box-shadow: 0 12px 48px rgba(0, 0, 0, 0.7);
    cursor: default;
}
.km-lightbox-close {
    position: fixed;
    top: 14px;
    right: 18px;
    z-index: 10000;
    width: 40px;
    height: 40px;
    padding: 0;
    border: 1px solid #33465c;
    border-radius: 50%;
    background: rgba(18, 26, 36, 0.92);
    color: #ffffff;
    font-size: 20px;
    line-height: 1;
    cursor: pointer;
}
.km-lightbox-close:hover {background: #1d3547; border-color: #38bdf8;}
#train-gallery .thumbnail-item {cursor: zoom-in;}
/* Gradio Gallery 在图片数少于 columns 时会把 --grid-cols 缩成图片数（单张图铺满整行）；
   这里固定 4 列方形格子、去掉滚动条、高度随内容自适应，保证每张缩略图完整显示 */
#train-gallery .grid-container, #sample-gallery .grid-container {
    grid-template-columns: repeat(4, minmax(0, 1fr)) !important;
    grid-auto-rows: auto !important;
}
#train-gallery .grid-wrap, #sample-gallery .grid-wrap {
    overflow: hidden !important;
    height: auto !important;
    min-height: 0 !important;
    max-height: none !important;
}
#train-gallery .thumbnail-item, #sample-gallery .thumbnail-item {
    aspect-ratio: 1 / 1 !important;
    height: auto !important;
}
#train-gallery .thumbnail-item > img, #sample-gallery .thumbnail-item > img {
    width: 100% !important;
    height: 100% !important;
    object-fit: contain !important;
}
"""
