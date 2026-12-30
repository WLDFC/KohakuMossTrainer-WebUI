// Shared helpers for the KohakuMossTrainer release tools:
// project paths, version (pyproject.toml), GitHub repo detection, file collection and hashes.
'use strict';

const fs = require('fs');
const path = require('path');
const crypto = require('crypto');
const { spawnSync } = require('child_process');

const ROOT = path.join(__dirname, '..', '..');
const OUT_DIR = path.join(ROOT, 'dist');
const VERSION_JSON_PATH = path.join(OUT_DIR, 'version.json');
const UPDATE_ZIP_RE = /^kohakumoss-update-.+\.zip$/;
const FULL_ZIP_RE = /^kohakumoss-full-.+\.zip$/;

// Never ship local/runtime/user directories even if they were accidentally tracked.
const FORBIDDEN_PREFIXES = ['configs/user/', 'runs/', 'dist/', '.git/', '.venv/', '.mimosa/', '.screenshots/'];
const SKIP_DIRS = new Set(['__pycache__', '.pytest_cache', '.ruff_cache', '.mypy_cache', '.cache', '.git', '.venv', '.mimosa', '.screenshots']);
const SKIP_FILES = new Set(['Thumbs.db', '.DS_Store']);

function git(args) {
  const r = spawnSync('git', args, { cwd: ROOT, encoding: 'utf8', maxBuffer: 128 * 1024 * 1024 });
  return r.status === 0 ? String(r.stdout || '').trim() : null;
}

// Accept https://github.com/o/r(.git), git@github.com:o/r.git, ssh://git@github.com/o/r or plain o/r.
function normalizeRepo(text) {
  const s = String(text || '').trim();
  if (!s) return '';
  const m = s.match(/github\.com[:/]+([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+?)(?:\.git)?\/?$/i);
  if (m) return `${m[1]}/${m[2]}`;
  if (/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(s)) return s.replace(/\.git$/i, '');
  return '';
}

// Target repo priority: --repo argument > RELEASE_REPO env > `git remote get-url <origin>`.
function detectRepo(explicit) {
  const direct = normalizeRepo(explicit || process.env.RELEASE_REPO || '');
  if (direct) return direct;
  const remote = process.env.RELEASE_REMOTE || 'origin';
  const url = git(['remote', 'get-url', remote]);
  return normalizeRepo(url || '');
}

function currentBranch() {
  const b = git(['rev-parse', '--abbrev-ref', 'HEAD']);
  return b && b !== 'HEAD' ? b : 'main';
}

// Read [project].version from pyproject.toml (no TOML library needed).
function readVersion() {
  const file = path.join(ROOT, 'pyproject.toml');
  if (!fs.existsSync(file)) return '';
  const text = fs.readFileSync(file, 'utf8');
  let inProject = false;
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (line.startsWith('[')) {
      inProject = line === '[project]';
      continue;
    }
    if (!inProject) continue;
    const m = line.match(/^version\s*=\s*["']([^"']+)["']/);
    if (m) return m[1];
  }
  return '';
}

// Stream the file so large archives never have to fit in memory.
function sha256File(file) {
  return new Promise((resolve, reject) => {
    const hash = crypto.createHash('sha256');
    fs.createReadStream(file)
      .on('data', (chunk) => hash.update(chunk))
      .on('end', () => resolve(hash.digest('hex')))
      .on('error', reject);
  });
}

function toPosix(rel) {
  return rel.split(path.sep).join('/');
}

function isJunk(rel) {
  if (!rel) return true;
  if (FORBIDDEN_PREFIXES.some((p) => rel === p.slice(0, -1) || rel.startsWith(p))) return true;
  if (rel === 'webui/assets/build_id.txt') return true;
  const parts = rel.split('/');
  if (parts.some((p) => SKIP_DIRS.has(p) || p.endsWith('.egg-info'))) return true;
  const name = parts[parts.length - 1];
  if (SKIP_FILES.has(name)) return true;
  if (/\.(pyc|pyo)$/i.test(name)) return true;
  if (/\.(safetensors|ckpt|pt|pth)$/i.test(name)) return true;
  return false;
}

// Collect local (possibly untracked) files under a project-relative directory.
function walkDir(relDir, out) {
  const base = path.join(ROOT, ...relDir.split('/'));
  if (!fs.existsSync(base)) return;
  const stack = [base];
  while (stack.length) {
    const dir = stack.pop();
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      const rel = toPosix(path.relative(ROOT, full));
      if (entry.isDirectory()) {
        if (SKIP_DIRS.has(entry.name) || entry.name.endsWith('.egg-info')) continue;
        stack.push(full);
      } else if (entry.isFile()) {
        if (!isJunk(rel)) out.push(rel);
      }
    }
  }
}

// Files tracked by git (null when git is unavailable / not a repository).
function trackedFiles() {
  const r = spawnSync('git', ['ls-files', '-z'], { cwd: ROOT, encoding: 'utf8', maxBuffer: 128 * 1024 * 1024 });
  if (r.status !== 0) return null;
  return String(r.stdout || '').split('\0').filter(Boolean);
}

module.exports = {
  ROOT,
  OUT_DIR,
  VERSION_JSON_PATH,
  UPDATE_ZIP_RE,
  FULL_ZIP_RE,
  git,
  normalizeRepo,
  detectRepo,
  currentBranch,
  readVersion,
  sha256File,
  toPosix,
  isJunk,
  walkDir,
  trackedFiles,
};
