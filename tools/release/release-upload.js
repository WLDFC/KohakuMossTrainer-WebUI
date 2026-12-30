// Upload KohakuMossTrainer release assets to GitHub Releases.
//
// Auth: token from git credential manager (same flow as lumen-light's tool); if missing,
//       ask for a PAT and store it via `git credential approve`.
// Repo: --repo owner/repo > RELEASE_REPO env > `git remote get-url origin`.
//
// Usage:
//   node tools/release/release-upload.js <tag> <file...> [--note text] [--title text] [--repo owner/repo] [--replace]
// Example:
//   node tools/release/release-upload.js v0.1.0 dist/kohakumoss-update-0.1.0.zip dist/version.json --replace
'use strict';

const fs = require('fs');
const path = require('path');
const readline = require('readline');
const { spawnSync } = require('child_process');
const { ROOT, detectRepo, currentBranch } = require('./release-common');

const API = 'https://api.github.com';
const UA = 'kohakumoss-trainer-release-upload';

function fail(msg) {
  console.error(`[上传失败] ${msg}`);
  process.exit(1);
}

function parseArgs() {
  const argv = process.argv.slice(2);
  const opt = (name) => {
    const i = argv.indexOf(name);
    return i > -1 ? argv[i + 1] : null;
  };
  const skip = new Set();
  for (const name of ['--note', '--title', '--repo']) {
    const i = argv.indexOf(name);
    if (i > -1) { skip.add(i); skip.add(i + 1); }
  }
  argv.forEach((a, i) => { if (a === '--replace') skip.add(i); });
  const positional = argv.filter((a, i) => !skip.has(i));
  return {
    tag: positional[0],
    files: positional.slice(1),
    note: opt('--note'),
    title: opt('--title'),
    repo: opt('--repo'),
    replace: argv.includes('--replace'),
  };
}

function normalizeTag(tag) {
  if (!tag) return '';
  return /^\d/.test(tag) ? `v${tag}` : tag;
}

function git(args, input) {
  const r = spawnSync('git', args, { cwd: ROOT, encoding: 'utf8', input, maxBuffer: 8 * 1024 * 1024 });
  return { status: r.status, stdout: String(r.stdout || ''), stderr: String(r.stderr || '') };
}

function readCredential() {
  const r = git(['credential', 'fill'], 'protocol=https\nhost=github.com\nusername=git\n\n');
  const line = r.stdout.split(/\r?\n/).find((l) => l.startsWith('password='));
  const password = line ? line.slice('password='.length) : '';
  if (password) {
    git(['credential', 'approve'], `protocol=https\nhost=github.com\nusername=git\npassword=${password}\n\n`);
    return password;
  }
  return '';
}

function askToken() {
  return new Promise((resolve) => {
    const rl = readline.createInterface({ input: process.stdin, output: process.stdout });
    rl.question('未读到 GitHub 凭据。请输入能写该仓库的 Personal Access Token（回车取消）：', (ans) => {
      rl.close();
      resolve(ans.trim());
    });
  });
}

async function getToken() {
  if (process.env.GITHUB_TOKEN) return process.env.GITHUB_TOKEN;
  let token = readCredential();
  if (!token) token = await askToken();
  if (!token) fail('没有 GitHub 凭据。先 git push 一次让凭据管理器保存 token，或设置 GITHUB_TOKEN。');
  return token;
}

async function gh(token, method, url, { json } = {}) {
  const headers = {
    Authorization: `Bearer ${token}`,
    Accept: 'application/vnd.github+json',
    'User-Agent': UA,
    'X-GitHub-Api-Version': '2022-11-28',
  };
  let body;
  if (json !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(json);
  }
  const res = await fetch(url, { method, headers, body });
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    const err = new Error(`${method} ${url} -> ${res.status} ${res.statusText}`);
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

async function ensureRelease(token, repo, tag, { title, note }) {
  try {
    const rel = await gh(token, 'GET', `${API}/repos/${repo}/releases/tags/${encodeURIComponent(tag)}`);
    console.log(`复用已有 Release：${rel.html_url}`);
    return rel;
  } catch (err) {
    if (err.status !== 404) throw err;
  }
  const branch = currentBranch();
  console.log(`创建 Release ${tag}（分支 ${branch}）…`);
  const created = await gh(token, 'POST', `${API}/repos/${repo}/releases`, {
    json: {
      tag_name: tag,
      target_commitish: branch,
      name: title || tag,
      body: note || `${tag} release`,
      draft: false,
      prerelease: false,
    },
  });
  console.log(`已创建 Release：${created.html_url}`);
  return created;
}

function formatBytes(n) {
  if (n >= 1048576) return `${(n / 1048576).toFixed(2)} MB`;
  return `${(n / 1024).toFixed(1)} KB`;
}

// Stream a release asset to uploads.github.com with progress feedback.
function uploadRaw(token, uploadUrl, body, name) {
  return new Promise((resolve, reject) => {
    const http = require('https');
    const total = body.length;
    let sent = 0;
    let ended = false;
    const done = () => {
      if (ended) return;
      ended = true;
      process.stdout.write('\n');
      req.end();
    };
    const req = http.request(uploadUrl.replace('{?name,label}', `?name=${encodeURIComponent(name)}`), {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: 'application/vnd.github+json',
        'User-Agent': UA,
        'Content-Type': 'application/octet-stream',
        'Content-Length': total,
      },
    }, (res) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => {
        const text = Buffer.concat(chunks).toString('utf8');
        let parsed = null;
        try { parsed = text ? JSON.parse(text) : null; } catch { parsed = text; }
        if (res.statusCode >= 200 && res.statusCode < 300) resolve(parsed);
        else {
          const err = new Error(`upload -> ${res.statusCode}`);
          err.status = res.statusCode;
          err.data = parsed;
          reject(err);
        }
      });
    });
    req.on('error', reject);
    req.setTimeout(600000, () => req.destroy(new Error('upload timeout')));
    const STEP = 64 * 1024;
    const feed = () => {
      if (ended) return;
      if (sent >= total) { done(); return; }
      const chunk = body.subarray(sent, Math.min(sent + STEP, total));
      sent += chunk.length;
      const pct = ((sent / total) * 100).toFixed(1);
      process.stdout.write(`\r  已传 ${(sent / 1048576).toFixed(1)}/${(total / 1048576).toFixed(1)} MB（${pct}%）`);
      if (sent >= total) { done(); return; }
      if (req.write(chunk)) setImmediate(feed);
      else req.once('drain', feed);
    };
    feed();
  });
}

async function uploadFile(token, uploadUrl, filePath, name) {
  const total = fs.statSync(filePath).size;
  console.log(`上传 ${name}（${formatBytes(total)}）…`);
  const body = fs.readFileSync(filePath);
  let lastErr;
  for (let attempt = 1; attempt <= 3; attempt += 1) {
    try {
      const data = await uploadRaw(token, uploadUrl, body, name);
      return data;
    } catch (err) {
      lastErr = err;
      const detail = err.data && typeof err.data === 'object' ? (err.data.message || JSON.stringify(err.data)) : '';
      console.log(`第 ${attempt} 次上传失败：${err.message}${detail ? `（${detail}）` : ''}`);
      if (err.status === 401 || err.status === 403) {
        fail(`GitHub 拒绝（${err.status}）：token 无效或没有该仓库写权限。${detail}`);
      }
      if (attempt < 3) await new Promise((r) => setTimeout(r, 2000 * attempt));
    }
  }
  fail(`上传失败（已重试 3 次）：${lastErr ? lastErr.message : '未知错误'}`);
}

async function deleteExistingAsset(token, repo, release, name) {
  const assets = (release.assets || []).filter((a) => a.name === name);
  for (const a of assets) {
    console.log(`删除同名旧附件：${a.name}`);
    await gh(token, 'DELETE', `${API}/repos/${repo}/releases/assets/${a.id}`);
  }
}

async function main() {
  const opts = parseArgs();
  const tag = normalizeTag(opts.tag);
  if (!tag) {
    fail('用法：node tools/release/release-upload.js <tag> <file...> [--replace] [--repo owner/repo] [--note text] [--title text]');
  }
  if (!opts.files.length) fail('缺少要上传的文件');
  const repo = detectRepo(opts.repo);
  if (!repo) {
    fail('无法识别 GitHub 仓库：请把 git remote origin 指到你的 GitHub 仓库，'
      + '或设置环境变量 RELEASE_REPO=owner/repo，或传 --repo owner/repo');
  }
  if (!/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repo)) fail(`仓库名不合法：${repo}`);

  const files = [];
  for (const f of opts.files) {
    const abs = path.isAbsolute(f) ? f : path.resolve(process.cwd(), f);
    if (!fs.existsSync(abs) || !fs.statSync(abs).isFile()) fail(`找不到要上传的文件：${f}`);
    files.push({ abs, name: path.basename(abs) });
  }

  console.log(`目标仓库：${repo}`);
  const token = await getToken();
  const release = await ensureRelease(token, repo, tag, { title: opts.title, note: opts.note });

  for (const { abs, name } of files) {
    if (opts.replace) await deleteExistingAsset(token, repo, release, name);
    const data = await uploadFile(token, release.upload_url, abs, name);
    const size = data && typeof data === 'object' && data.size != null
      ? formatBytes(data.size)
      : formatBytes(fs.statSync(abs).size);
    console.log(` 完成 ${name}（${size}）`);
  }

  console.log('核验 Release 附件…');
  const fresh = await gh(token, 'GET', `${API}/repos/${repo}/releases/tags/${encodeURIComponent(tag)}`);
  const names = (fresh.assets || []).map((a) => a.name);
  for (const { name } of files) {
    if (!names.includes(name)) fail(`核验失败：Release 里找不到 ${name}`);
  }
  console.log(`全部完成：${fresh.html_url}`);
  console.log(`附件：${(fresh.assets || []).map((a) => a.name).join(', ')}`);
}

main().catch((err) => {
  if (err && err.status) {
    const body = err.data && typeof err.data === 'object' ? (err.data.message || JSON.stringify(err.data)) : '';
    fail(`${err.message}${body ? `：${body}` : ''}`);
  }
  fail(err && err.message ? err.message : String(err));
});
