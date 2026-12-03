#!/usr/bin/env node
/**
 * Monotonic Virtual-Clock 60.000fps Chrome DOM & Canvas UI Capture Template (v3.0).
 *
 * Works for BOTH mobile/hybrid web UIs AND full-HD desktop software apps (`mobile: false`, `staticRoot`):
 *   1. Keeps 100% REAL UI animation durations untouched (never stretches CSS/WAAPI timing).
 *   2. Injects a strictly monotonic virtual clock overriding performance.now, rAF, setTimeout,
 *      and pausing/advancing every WAAPI & CSS Animation relative to its exact `birthVTime`.
 *   3. Supports projection-matched DPR:
 *      - 1x / 2x DPR (1920x1080 / 3840x2160) for desktop pure-software canvas apps (`mobile: false`)
 *      - 3x DPR (1170x2532) for full mobile screens
 *      - 4x DPR native element clips & viewport-aligned macros
 *   4. Optional `staticRoot` serves external JS/CSS/WAV/PNG assets from any real local software project.
 */
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';

const STATIC_MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.wav': 'audio/wav',
  '.mp3': 'audio/mpeg',
  '.ogg': 'audio/ogg',
  '.woff2': 'font/woff2',
};

export const VIRTUAL_CLOCK_SCRIPT = `
<script>
(() => {
  const realPerfNow = performance.now.bind(performance);
  const realRAF = window.requestAnimationFrame.bind(window);
  const realSetTimeout = window.setTimeout.bind(window);
  const realClearTimeout = window.clearTimeout.bind(window);

  window.__vClockActive = false;
  window.__vTimeMs = 0;
  const vRafQueue = [];
  let vRafId = 1;
  const vTimers = new Map();
  let vTimerId = 100000;

  window.performance.now = () => (window.__vClockActive ? window.__vTimeMs : realPerfNow());
  window.requestAnimationFrame = (cb) => {
    if (!window.__vClockActive) return realRAF(cb);
    const id = ++vRafId;
    vRafQueue.push({ id, cb });
    return id;
  };
  window.cancelAnimationFrame = (id) => {
    const idx = vRafQueue.findIndex(x => x.id === id);
    if (idx >= 0) vRafQueue.splice(idx, 1);
  };
  window.setTimeout = (fn, ms = 0, ...args) => {
    if (!window.__vClockActive) return realSetTimeout(fn, ms, ...args);
    const id = ++vTimerId;
    vTimers.set(id, { fn, args, due: window.__vTimeMs + Math.max(0, Number(ms) || 0) });
    return id;
  };
  window.clearTimeout = (id) => {
    if (vTimers.has(id)) { vTimers.delete(id); return; }
    realClearTimeout(id);
  };

  const tracked = new Map();

  window.__initVirtualClock = () => {
    window.__vClockActive = true;
    window.__vTimeMs = 0;
    tracked.clear();
    vTimers.clear();
    for (const a of document.getAnimations()) {
      const cur = typeof a.currentTime === 'number' ? a.currentTime : 0;
      tracked.set(a, { birthVTime: 0, initialCurrentTime: cur });
      a.pause();
    }
  };

  window.__freezeNewAtCurrentTick = () => {
    let added = 0;
    for (const a of document.getAnimations()) {
      if (!tracked.has(a)) {
        a.pause();
        a.currentTime = 0;
        tracked.set(a, { birthVTime: window.__vTimeMs, initialCurrentTime: 0 });
        added++;
      }
    }
    return added;
  };

  window.__stepToVTime = async (targetMs) => {
    if (targetMs < window.__vTimeMs) {
      throw new Error('Virtual clock must remain strictly monotonic: ' + targetMs + ' < ' + window.__vTimeMs);
    }
    window.__vTimeMs = targetMs;
    for (const [id, t] of Array.from(vTimers.entries())) {
      if (targetMs >= t.due) {
        vTimers.delete(id);
        try { if (typeof t.fn === 'function') t.fn(...t.args); } catch {}
      }
    }
    for (const a of document.getAnimations()) {
      if (!tracked.has(a)) {
        a.pause();
        a.currentTime = 0;
        tracked.set(a, { birthVTime: targetMs, initialCurrentTime: 0 });
      }
    }
    for (const [a, meta] of tracked.entries()) {
      try {
        a.currentTime = meta.initialCurrentTime + Math.max(0, targetMs - meta.birthVTime);
      } catch {}
    }
    const batch = vRafQueue.splice(0, vRafQueue.length);
    for (const item of batch) {
      try { item.cb(targetMs); } catch {}
    }
    await new Promise(r => realRAF(() => realRAF(r)));
  };
})();
</script>
`;

export function findChrome() {
  for (const p of [
    process.env.CHROME_BIN,
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  ]) {
    if (p && fs.existsSync(p)) return p;
  }
  return 'google-chrome';
}

export const sleep = (ms) => new Promise(r => setTimeout(r, ms));

export async function connectCDP(wsUrl) {
  const ws = new WebSocket(wsUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  let id = 0;
  const pending = new Map();
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) {
      const { resolve, reject } = pending.get(m.id);
      pending.delete(m.id);
      if (m.error) reject(new Error(JSON.stringify(m.error)));
      else resolve(m.result);
    }
  };
  return {
    send: (method, params = {}) => new Promise((resolve, reject) => {
      const mid = ++id;
      pending.set(mid, { resolve, reject });
      ws.send(JSON.stringify({ id: mid, method, params }));
    }),
    close: () => ws.close(),
  };
}

/**
 * Reusable 60Hz virtual-clock session helper.
 * Supports both single-file HTML apps and multi-file desktop/web software projects via `staticRoot`.
 */
export async function runCaptureSession({
  htmlSource,
  staticRoot = null,
  apiHandler = null,
  outRoot,
  workDir = null,
  windowSize = '1920,1080',
  runShots,
}) {
  fs.mkdirSync(outRoot, { recursive: true });
  const normalizedHtml = htmlSource.replace(/\r\n/g, '\n');
  if (!normalizedHtml.includes('<head>')) throw new Error('Target HTML must contain <head>');
  const instrumentedHtml = normalizedHtml.replace('<head>', '<head>' + VIRTUAL_CLOCK_SCRIPT);

  const server = http.createServer((req, res) => {
    const u = new URL(req.url, 'http://127.0.0.1');
    if (u.pathname === '/' || u.pathname === '/index.html') {
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
      res.end(instrumentedHtml);
      return;
    }
    if (apiHandler && apiHandler(req, res, u)) return;
    if (staticRoot) {
      const rel = decodeURIComponent(u.pathname).replace(/^\/+/, '');
      const full = path.resolve(staticRoot, rel);
      if (full.startsWith(path.resolve(staticRoot)) && fs.existsSync(full) && fs.statSync(full).isFile()) {
        const ext = path.extname(full).toLowerCase();
        res.writeHead(200, { 'Content-Type': STATIC_MIME[ext] || 'application/octet-stream' });
        fs.createReadStream(full).pipe(res);
        return;
      }
    }
    res.writeHead(404);
    res.end('Not found');
  });

  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const port = server.address().port;
  const userDataDir = path.join(workDir || outRoot, `.cdp_60fps_${Date.now()}`);
  const debugPort = 9800 + Math.floor(Math.random() * 180);
  const chrome = spawn(findChrome(), [
    '--headless=new', '--no-sandbox', '--disable-dev-shm-usage', '--hide-scrollbars',
    `--remote-debugging-port=${debugPort}`, `--user-data-dir=${userDataDir}`,
    `--window-size=${windowSize}`, `http://127.0.0.1:${port}/index.html`,
  ], { stdio: ['ignore', 'ignore', 'pipe'] });

  let target = null;
  for (let i = 0; i < 50; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json();
      target = list.find(x => x.type === 'page');
      if (target) break;
    } catch {}
    await sleep(150);
  }
  if (!target) throw new Error('Chrome CDP target did not appear');

  const cdp = await connectCDP(target.webSocketDebuggerUrl);
  await cdp.send('Page.enable');
  await cdp.send('Runtime.enable');

  const evalJS = async (expr) => {
    const r = await cdp.send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails));
    return r.result?.value;
  };
  const snap = async (dir, name, opts = {}) => {
    const r = await cdp.send('Page.captureScreenshot', {
      format: opts.fmt || 'jpeg',
      ...(opts.fmt === 'png' ? {} : { quality: opts.quality ?? 95 }),
      ...(opts.clip ? { clip: opts.clip } : {}),
    });
    fs.writeFileSync(path.join(dir, name), Buffer.from(r.data, 'base64'));
  };
  const navigate = async (waitMs = 850) => {
    await cdp.send('Page.navigate', { url: `http://127.0.0.1:${port}/index.html` });
    await sleep(waitMs);
  };
  const setViewport = (width, height, deviceScaleFactor = 3, mobile = true) =>
    cdp.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor, mobile });

  try {
    await runShots({ cdp, evalJS, snap, navigate, setViewport, DT: 1000 / 60, outRoot, port });
  } finally {
    cdp.close();
    chrome.kill();
    server.close();
    await sleep(300);
    for (let i = 0; i < 4; i++) {
      try { fs.rmSync(userDataDir, { recursive: true, force: true }); break; } catch { await sleep(200); }
    }
  }
}
