// KohakuMossTrainer release packager: build update / full zips plus version.json for GitHub Releases.
//
// Usage: node tools/release/make-update-package.js [--version x.y.z] [--full] [--repo owner/repo]
//
// Output (dist/, already gitignored):
//   kohakumoss-update-<version>.zip  daily update package (runtime code, presets, WebUI, launchers)
//   kohakumoss-full-<version>.zip    full package with --full (update + docs/tests/examples/tools/.github)
//   version.json                     manifest: version / repo / direct download URL / sha256 / file count
//
// Scope tuned for this project:
//   update: selected directories + root files needed to run or update an existing install
//   full:   everything tracked by git + the local untracked WebUI layer (webui/, start scripts, tools/release)
//   never:  .venv/ (3.8 GB, Windows launchers and editable .pth embed absolute paths -> not relocatable;
//           install deps with uv per docs/guides/install.md), .git/, runs/, dist/, configs/user/ (private
//           user configs), .mimosa/, .screenshots/, caches, weights and datasets.
'use strict';

const fs = require('fs');
const path = require('path');
const { execFileSync } = require('child_process');
const {
  ROOT,
  OUT_DIR,
  VERSION_JSON_PATH,
  detectRepo,
  readVersion,
  sha256File,
  trackedFiles,
  walkDir,
  isJunk,
} = require('./release-common');

const TAR = process.platform === 'win32'
  ? path.join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'tar.exe')
  : 'tar';
const STAGE_DIR = path.join(OUT_DIR, '.staging');

// Update package scope (mirrors what the WebUI / CLI need at runtime).
const UPDATE_DIRS = ['src', 'scripts', 'configs/data', 'configs/heal', 'configs/moss', 'configs/sample', 'webui'];
const UPDATE_ROOT_FILES = [
  'pyproject.toml', 'setup.py', 'MANIFEST.in', 'README.md', 'LICENSE',
  'start_webui.bat', 'start_webui.ps1', 'start_webui_dev.bat', 'install_deps.bat',
];

// Local layer that may still be untracked in git but must ship with both packages.
const LOCAL_UPDATE_DIRS = ['webui'];
const LOCAL_FULL_DIRS = ['webui', 'tools/release'];
const LOCAL_ROOT_FILES = ['start_webui.bat', 'start_webui.ps1', 'start_webui_dev.bat', 'install_deps.bat'];

const REQUIRED = ['src', 'scripts', 'configs/moss', 'webui', 'pyproject.toml'];

function fail(msg) {
  console.error(`[打包失败] ${msg}`);
  process.exit(1);
}

function parseArgs() {
  const args = process.argv.slice(2);
  const opt = (name) => {
    const i = args.indexOf(name);
    return i > -1 ? args[i + 1] : null;
  };
  return { version: opt('--version'), repo: opt('--repo'), full: args.includes('--full') };
}

function pickVersion(override) {
  const version = override || readVersion();
  if (!version) fail('无法确定版本号：pyproject.toml [project].version 缺失且未传 --version');
  if (!/^[0-9A-Za-z._-]+$/.test(version)) fail(`版本号含非法字符：${version}`);
  return version;
}

function collectLocal(dirs, files, set) {
  for (const dir of dirs) {
    const out = [];
    walkDir(dir, out);
    out.forEach((f) => set.add(f));
  }
  for (const name of files) {
    if (fs.existsSync(path.join(ROOT, name)) && !isJunk(name)) set.add(name);
  }
}

function selectUpdateFiles(tracked) {
  const set = new Set();
  for (const rel of tracked || []) {
    if (isJunk(rel)) continue;
    const inPresetConfig = /^configs\/(data|heal|moss|sample)\//.test(rel);
    const allowed = UPDATE_ROOT_FILES.includes(rel) || inPresetConfig || UPDATE_DIRS.some(
      (d) => rel === d || rel.startsWith(d + '/'),
    );
    if (allowed) set.add(rel);
  }
  collectLocal(LOCAL_UPDATE_DIRS, LOCAL_ROOT_FILES, set);
  return [...set];
}

function selectFullFiles(tracked) {
  const set = new Set();
  for (const rel of tracked || []) {
    if (!isJunk(rel)) set.add(rel);
  }
  collectLocal(LOCAL_FULL_DIRS, LOCAL_ROOT_FILES, set);
  return [...set];
}

// Copy the selected files into a small staging dir, then let Windows bsdtar (UTF-8 safe) zip it.
// Entry paths are relative to the project root, so extracting merges straight into an existing install.
function buildZip(zipName, files) {
  const zipPath = path.join(OUT_DIR, zipName);
  fs.rmSync(STAGE_DIR, { recursive: true, force: true });
  fs.mkdirSync(STAGE_DIR, { recursive: true });
  for (const rel of files) {
    const src = path.join(ROOT, ...rel.split('/'));
    const dst = path.join(STAGE_DIR, ...rel.split('/'));
    fs.mkdirSync(path.dirname(dst), { recursive: true });
    fs.copyFileSync(src, dst);
  }
  const top = [...new Set(files.map((rel) => rel.split('/')[0]))].sort();
  fs.rmSync(zipPath, { force: true });
  execFileSync(TAR, ['-a', '-cf', zipPath, ...top], { cwd: STAGE_DIR, stdio: 'inherit' });
  fs.rmSync(STAGE_DIR, { recursive: true, force: true });
  return { zipPath, top };
}

function mb(bytes) {
  return `${(bytes / 1048576).toFixed(2)} MB`;
}

async function main() {
  const opts = parseArgs();
  const version = pickVersion(opts.version);
  const repo = detectRepo(opts.repo);
  if (!repo) {
    fail('无法识别 GitHub 仓库：请把 git remote origin 指到你的 GitHub 仓库，'
      + '或设置环境变量 RELEASE_REPO=owner/repo，或传 --repo owner/repo');
  }
  for (const rel of REQUIRED) {
    if (!fs.existsSync(path.join(ROOT, rel))) fail(`项目缺少必需文件或目录：${rel}`);
  }
  const tracked = trackedFiles();
  if (tracked === null) fail('无法读取 git 跟踪文件清单（需要在 git 仓库内运行，且已安装 git）');

  fs.mkdirSync(OUT_DIR, { recursive: true });

  const zipName = `kohakumoss-update-${version}.zip`;
  const updateFiles = selectUpdateFiles(tracked).sort();
  if (!updateFiles.length) fail('更新包没有可打包的文件');
  const { zipPath: updateZip } = buildZip(zipName, updateFiles);
  const updateSize = fs.statSync(updateZip).size;
  const sha256 = await sha256File(updateZip);

  const versionJson = {
    version,
    repo,
    url: `https://github.com/${repo}/releases/latest/download/${zipName}`,
    sha256,
    fileCount: updateFiles.length,
    bytes: updateSize,
    generatedAt: new Date().toISOString(),
  };
  fs.writeFileSync(VERSION_JSON_PATH, `${JSON.stringify(versionJson, null, 2)}\n`, 'utf8');

  console.log('打包完成：');
  console.log(`  ${updateZip}  (${mb(updateSize)}, ${updateFiles.length} 个文件)`);
  console.log(`  ${VERSION_JSON_PATH}  (version=${version}, repo=${repo})`);

  if (opts.full) {
    const fullName = `kohakumoss-full-${version}.zip`;
    const fullFiles = selectFullFiles(tracked).sort();
    if (!fullFiles.length) fail('完整包没有可打包的文件');
    const { zipPath: fullZip } = buildZip(fullName, fullFiles);
    const fullSize = fs.statSync(fullZip).size;
    console.log(`  ${fullZip}  (${mb(fullSize)}, ${fullFiles.length} 个文件)`);
  }

  console.log('下一步：在发版面板点「上传」，或运行 node tools/release/release-upload.js。');
}

main().catch((err) => fail(err && err.message ? err.message : String(err)));
