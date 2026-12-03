#!/usr/bin/env node
/**
 * v3.0 Module 2: Deterministic Frame-Indexed Transparent Typography & Bento Overlay Renderer.
 *
 * Uses Headless Chrome + native Node 24 CDP WebSocket with
 * `Emulation.setDefaultBackgroundColorOverride({ r:0, g:0, b:0, a:0 })`
 * and `Page.captureScreenshot({ format: 'png', fromSurface: true })`
 * to export true 32-bit RGBA transparent PNG sequences (full CSS blur, tabular-nums,
 * SVG waveforms, border sweeps, and CJK typography with zero third-party npm dependencies!).
 *
 * Usage:
 *   node scripts/render_overlay.mjs --plan build/m1_delivery_v2/edit-plan.json --overlay title_behind_dual --out build/m1_delivery_v2/overlays/title_behind_dual --cache-key <key>
 */
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { spawn } from 'node:child_process';

function arg(flag, fallback = null) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}

const planPath = path.resolve(arg('--plan'));
const overlayId = arg('--overlay');
const outDir = path.resolve(arg('--out'));
const cacheKey = arg('--cache-key', 'manual');
const startLocalArg = arg('--start', null);
const endLocalArg = arg('--end', null);

const plan = JSON.parse(fs.readFileSync(planPath, 'utf-8'));
const projectRoot = path.resolve(plan.project_root);
const ov = (plan.overlays || []).find(o => o.id === overlayId);
if (!ov) throw new Error(`Overlay '${overlayId}' not found in edit-plan.json`);

const htmlFile = path.resolve(projectRoot, ov.html_rel);
const htmlDir = path.dirname(htmlFile);
const width = Number(plan.resolution[0]);
const height = Number(plan.resolution[1]);
const fps = Number(plan.fps);
const totalFrames = Number(ov.duration_frames);
const startLocal = startLocalArg !== null ? Math.max(0, Number(startLocalArg)) : 0;
const endLocal = endLocalArg !== null ? Math.min(totalFrames, Number(endLocalArg)) : totalFrames;

fs.mkdirSync(outDir, { recursive: true });

function findChrome() {
  for (const p of [
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  ]) {
    if (fs.existsSync(p)) return p;
  }
  return 'google-chrome';
}

const mime = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp', '.svg': 'image/svg+xml', '.json': 'application/json',
};

const INJECT = `<script>
window.__OVERLAY_DATA__ = ${JSON.stringify({
  id: ov.id,
  kind: ov.kind,
  width,
  height,
  fps,
  duration_frames: totalFrames,
  copy: ov.copy || {},
  product_specs: ov.product_specs || {},
})};
</script>`;

class CdpClient {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.nextId = 1;
    this.pending = new Map();
  }
  async connect() {
    await new Promise((resolve, reject) => {
      this.ws = new WebSocket(this.wsUrl);
      this.ws.addEventListener('open', resolve);
      this.ws.addEventListener('error', reject);
      this.ws.addEventListener('message', ev => {
        const msg = JSON.parse(String(ev.data));
        if (msg.id && this.pending.has(msg.id)) {
          const { res, rej } = this.pending.get(msg.id);
          this.pending.delete(msg.id);
          if (msg.error) rej(new Error(msg.error.message || JSON.stringify(msg.error)));
          else res(msg.result);
        }
      });
    });
  }
  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((res, rej) => {
      this.pending.set(id, { res, rej });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  close() {
    try { this.ws?.close(); } catch {}
  }
}

const srv = http.createServer((req, res) => {
  const u = new URL(req.url, 'http://127.0.0.1');
  const rel = decodeURIComponent(u.pathname).slice(1) || path.basename(htmlFile);
  let fp = path.join(htmlDir, rel);
  if (!fs.existsSync(fp)) fp = path.join(projectRoot, rel);
  if (!fs.existsSync(fp) || !fs.statSync(fp).isFile()) { res.writeHead(404); res.end(); return; }
  if (path.resolve(fp).toLowerCase() === htmlFile.toLowerCase()) {
    let html = fs.readFileSync(fp, 'utf-8');
    html = html.includes('</head>') ? html.replace('</head>', `${INJECT}</head>`) : `${INJECT}${html}`;
    res.setHeader('Content-Type', 'text/html; charset=utf-8');
    res.end(html);
    return;
  }
  res.setHeader('Content-Type', mime[path.extname(fp).toLowerCase()] || 'application/octet-stream');
  fs.createReadStream(fp).pipe(res);
});

async function run() {
  await new Promise(r => srv.listen(0, '127.0.0.1', r));
  const port = srv.address().port;
  const pageUrl = `http://127.0.0.1:${port}/${encodeURIComponent(path.basename(htmlFile))}`;
  const prof = path.join(outDir, '.chrome_ov_prof');
  fs.rmSync(prof, { recursive: true, force: true });
  fs.mkdirSync(prof, { recursive: true });

  const browser = spawn(findChrome(), [
    '--headless=new', '--no-sandbox', '--disable-dev-shm-usage',
    '--disable-background-timer-throttling', '--hide-scrollbars',
    '--remote-debugging-port=0',
    `--window-size=${width},${height}`,
    '--force-device-scale-factor=1',
    `--user-data-dir=${prof}`,
    'about:blank',
  ], { stdio: ['ignore', 'ignore', 'pipe'] });

  let wsBrowserUrl = null;
  await new Promise((resolve, reject) => {
    let buf = '';
    const timer = setTimeout(() => reject(new Error('Timed out waiting for Chrome DevTools WS')), 20000);
    browser.stderr.on('data', chunk => {
      buf += chunk.toString('utf-8');
      const m = buf.match(/DevTools listening on (ws:\/\/[^\s]+)/);
      if (m) {
        clearTimeout(timer);
        wsBrowserUrl = m[1];
        resolve();
      }
    });
    browser.on('exit', code => {
      clearTimeout(timer);
      if (!wsBrowserUrl) reject(new Error(`Chrome exited prematurely (${code}): ${buf.slice(-400)}`));
    });
  });

  const devHost = new URL(wsBrowserUrl).host;
  const targets = await (await fetch(`http://${devHost}/json/list`)).json();
  const pageTarget = targets.find(t => t.type === 'page') || targets[0];
  const cdp = new CdpClient(pageTarget.webSocketDebuggerUrl);

  try {
    await cdp.connect();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', {
      width, height, deviceScaleFactor: 1, mobile: false,
    });
    // CRITICAL: True RGBA alpha=0 transparent canvas background!
    await cdp.send('Emulation.setDefaultBackgroundColorOverride', {
      color: { r: 0, g: 0, b: 0, a: 0 },
    });

    await cdp.send('Page.navigate', { url: pageUrl });
    // Wait until document & fonts & __OVERLAY_SET_FRAME__ are ready
    for (let i = 0; i < 120; i++) {
      const r = await cdp.send('Runtime.evaluate', {
        expression: `(async () => {
          if (document.readyState !== 'complete') return false;
          if (document.fonts && document.fonts.ready) await document.fonts.ready;
          return typeof window.__OVERLAY_SET_FRAME__ === 'function';
        })()`,
        awaitPromise: true,
        returnByValue: true,
      });
      if (r?.result?.value === true) break;
      await new Promise(res => setTimeout(res, 80));
    }

    const seqHash = crypto.createHash('sha256');
    let layoutTelemetry = null;
    let blankPngCache = null;
    const t0 = Date.now();

    for (let lf = startLocal; lf < endLocal; lf++) {
      const bf = lf + 1;
      const tSec = lf / fps;
      const evalRes = await cdp.send('Runtime.evaluate', {
        expression: `(async () => {
          const info = await window.__OVERLAY_SET_FRAME__(${lf}, ${tSec}, window.__OVERLAY_DATA__);
          await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
          return info || null;
        })()`,
        awaitPromise: true,
        returnByValue: true,
      });
      if (evalRes?.exceptionDetails) {
        throw new Error('Overlay JS exception: ' + JSON.stringify(evalRes.exceptionDetails));
      }
      const val = evalRes?.result?.value;
      if (val && (lf === endLocal - 1 || lf === Math.floor((startLocal + endLocal) / 2))) {
        layoutTelemetry = val;
      }
      let buf;
      if (val && val.blank === true && blankPngCache) {
        buf = blankPngCache;
      } else {
        const shot = await cdp.send('Page.captureScreenshot', {
          format: 'png',
          fromSurface: true,
          captureBeyondViewport: false,
        });
        buf = Buffer.from(shot.data, 'base64');
        if (val && val.blank === true && !blankPngCache) {
          blankPngCache = buf;
        }
      }
      fs.writeFileSync(path.join(outDir, `frame_${String(bf).padStart(4, '0')}.png`), buf);
      seqHash.update(buf);
    }

    const elapsedSec = ((Date.now() - t0) / 1000).toFixed(2);
    const renderedCount = endLocal - startLocal;
    if (startLocal === 0 && endLocal === totalFrames) {
      const manifest = {
        overlay_id: overlayId,
        kind: ov.kind,
        cache_key: cacheKey,
        html_rel: ov.html_rel,
        html_sha256: ov.html_sha256,
        width,
        height,
        fps,
        transparent_rgba: true,
        frame_count: renderedCount,
        elapsed_sec: Number(elapsedSec),
        sequence_sha256: seqHash.digest('hex'),
        layout_telemetry: layoutTelemetry,
      };
      fs.writeFileSync(path.join(outDir, 'overlay_manifest.json'), JSON.stringify(manifest, null, 2), 'utf-8');
    }
    console.log(`[overlay] Rendered ${renderedCount} transparent RGBA PNG frames (${width}x${height}) in ${elapsedSec}s -> ${outDir}`);
  } finally {
    cdp.close();
    browser.kill();
    srv.closeAllConnections();
    srv.close();
    setTimeout(() => fs.rmSync(prof, { recursive: true, force: true }), 150);
  }
}

run().catch(err => {
  console.error('[overlay error]', err);
  process.exit(1);
});
