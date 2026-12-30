// Standalone release panel server for KohakuMossTrainer.
// Uses only Node built-ins (no express, no project backend needed):
//   node tools/release/serve.js  ->  http://127.0.0.1:8130/ (also serves panel.html + APIs)
//   RELEASE_PANEL_PORT=8131 node tools/release/serve.js  -> custom port
//   RELEASE_REPO=owner/repo node tools/release/serve.js  -> override GitHub repo detection
'use strict';

const http = require('http');
const fs = require('fs');
const path = require('path');
const { spawn, execSync } = require('child_process');
const {
  ROOT,
  OUT_DIR,
  VERSION_JSON_PATH,
  detectRepo,
  currentBranch,
  readVersion,
  UPDATE_ZIP_RE,
  FULL_ZIP_RE,
  git,
} = require('./release-common');

const PORT = Number(process.env.RELEASE_PANEL_PORT) || 8130;
const PANEL_URL = `http://localhost:${PORT}`;
const PANEL = path.join(__dirname, 'panel.html');
const TOOLS_DIR = __dirname;

let busy = false;

function latestZip(re) {
  if (!fs.existsSync(OUT_DIR)) return null;
  const files = fs.readdirSync(OUT_DIR)
    .filter((f) => re.test(f))
    .map((name) => ({ name, mtimeMs: fs.statSync(path.join(OUT_DIR, name)).mtimeMs }));
  if (!files.length) return null;
  files.sort((a, b) => b.mtimeMs - a.mtimeMs);
  return { name: files[0].name, packedAt: new Date(files[0].mtimeMs).toISOString() };
}

function readPackagedVersion() {
  try {
    const data = JSON.parse(fs.readFileSync(VERSION_JSON_PATH, 'utf8'));
    return data.version || '';
  } catch {
    return '';
  }
}

function gitDirty() {
  const out = git(['status', '--porcelain']);
  return out === null ? null : out.length > 0;
}

function sendJson(res, status, body) {
  const data = JSON.stringify(body);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(data),
    'Cache-Control': 'no-store',
  });
  res.end(data);
}

function runTool(script, args, onLine) {
  return new Promise((resolve) => {
    const child = spawn(process.execPath, [path.join(TOOLS_DIR, script), ...args], { cwd: ROOT });
    let buffer = '';
    const feed = (chunk) => {
      buffer += chunk.toString('utf8');
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop();
      for (const line of lines) if (line) onLine(line);
    };
    child.stdout.on('data', feed);
    child.stderr.on('data', feed);
    child.on('close', (code) => {
      if (buffer) onLine(buffer);
      resolve(code == null ? -1 : code);
    });
    child.on('error', (err) => {
      onLine(`[异常] ${err.message}`);
      resolve(-1);
    });
  });
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, PANEL_URL);
  const pathname = url.pathname;
  try {
    if (req.method === 'GET' && (pathname === '/' || pathname === '/panel.html')) {
      const html = fs.readFileSync(PANEL);
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' });
      res.end(html);
      return;
    }

    if (req.method === 'GET' && pathname === '/api/release-tools/status') {
      sendJson(res, 200, {
        version: readVersion(),
        repo: detectRepo(),
        branch: currentBranch(),
        dirty: gitDirty(),
        busy,
        updateZip: latestZip(UPDATE_ZIP_RE),
        fullZip: latestZip(FULL_ZIP_RE),
        packagedVersion: readPackagedVersion(),
      });
      return;
    }

    if (req.method === 'POST' && pathname === '/api/release-tools/package') {
      if (busy) {
        sendJson(res, 409, { error: '已有打包/上传任务在运行，请等它结束。' });
        return;
      }
      busy = true;
      const full = url.searchParams.get('full') === '1';
      const lines = [];
      let code = -1;
      try {
        code = await runTool('make-update-package.js', full ? ['--full'] : [], (line) => lines.push(line));
      } finally {
        busy = false;
      }
      sendJson(res, 200, { ok: code === 0, code, output: lines });
      return;
    }

    if (req.method === 'GET' && pathname === '/api/release-tools/upload') {
      const tag = String(url.searchParams.get('tag') || '').trim();
      if (!/^v?[0-9A-Za-z._-]+$/.test(tag)) {
        sendJson(res, 400, { error: 'tag 格式非法' });
        return;
      }
      if (busy) {
        sendJson(res, 409, { error: '已有打包/上传任务在运行，请等它结束。' });
        return;
      }
      const updateZip = latestZip(UPDATE_ZIP_RE);
      if (!updateZip) {
        sendJson(res, 400, { error: 'dist 里没有更新包（kohakumoss-update-*.zip），请先打包。' });
        return;
      }
      const wantFull = url.searchParams.get('full') === '1';
      const fullZip = latestZip(FULL_ZIP_RE);
      if (wantFull && !fullZip) {
        sendJson(res, 400, { error: 'dist 里没有完整包（kohakumoss-full-*.zip），请先点「打包完整包」。' });
        return;
      }

      busy = true;
      res.writeHead(200, {
        'Content-Type': 'text/event-stream; charset=utf-8',
        'Cache-Control': 'no-cache',
        Connection: 'keep-alive',
      });
      const send = (type, text) => res.write(`data: ${JSON.stringify({ type, text })}\n\n`);
      try {
        const files = [`dist/${updateZip.name}`, 'dist/version.json'];
        if (wantFull) files.push(`dist/${fullZip.name}`);
        send('line', `上传 ${tag}：${files.join(', ')}`);
        const code = await runTool('release-upload.js', [tag, ...files, '--replace'], (line) => send('line', line));
        if (code === 0) send('done', '上传完成，附件已核验。');
        else send('error', `上传失败（退出码 ${code}），可修正后重试。`);
      } finally {
        busy = false;
        res.end();
      }
      return;
    }

    sendJson(res, 404, { error: 'not found' });
  } catch (err) {
    try {
      sendJson(res, 500, { error: err && err.message ? err.message : String(err) });
    } catch {
      res.end();
    }
  }
});

function openBrowser(url) {
  if (process.env.RELEASE_NO_OPEN === '1') return;
  const cmd = process.platform === 'win32'
    ? `start "" "${url}"`
    : (process.platform === 'darwin' ? `open "${url}"` : `xdg-open "${url}"`);
  try {
    execSync(cmd, { stdio: 'ignore', shell: true });
  } catch {
    // Opening the browser is best-effort; keep the server alive either way.
  }
}

server.on('error', (err) => {
  if (err.code === 'EADDRINUSE') {
    console.log('面板已在运行，直接打开页面…');
    openBrowser(PANEL_URL);
  } else {
    console.error('启动失败：', err.message);
    process.exit(1);
  }
});

server.listen(PORT, '127.0.0.1', () => {
  console.log(`KohakuMossTrainer 发版面板运行中：${PANEL_URL}（关闭本窗口即退出）`);
  openBrowser(PANEL_URL);
});
