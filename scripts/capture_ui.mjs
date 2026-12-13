#!/usr/bin/env node
/**
 * v3.1 Deterministic Frame-Indexed UI & Web-App Capturer (Headless Chrome -> Lossless sRGB PNG Sequence).
 *
 * Supports two modes seamlessly:
 *   1. Hardware display binding (`--instance <id>`): renders UI for a 3D Cycles display texture via
 *      `window.__FILM_SET_FRAME__(localFrame, tSec, cfg)`.
 *   2. Standalone `web_capture` shot (no `--instance`): captures a real interactive web/desktop frontend
 *      directly to 1920x1080 lossless PNGs, optionally injecting the monotonic 60.000fps virtual clock
 *      (`clock_mode: "virtual_60hz"`) and serving multi-file `static_root` assets (WAV/JS/CSS/PNG).
 */
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { spawn } from 'node:child_process';
import { VIRTUAL_CLOCK_SCRIPT, findChrome, sleep } from './capture_ui_60fps_template.mjs';

function arg(flag, fallback = null) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}

const planPath = path.resolve(arg('--plan'));
const shotId = arg('--shot');
const instanceId = arg('--instance', null);
const outDir = path.resolve(arg('--out'));
const cacheKey = arg('--cache-key', 'manual');

const plan = JSON.parse(fs.readFileSync(planPath, 'utf-8'));
const projectRoot = path.resolve(plan.project_root);
const shot = plan.shots.find(s => s.id === shotId);
if (!shot) throw new Error(`Shot '${shotId}' not found in edit-plan.json`);

let ub = null;
let uiSourceId = null;
let totalCaptureFrames = shot.duration_frames;
let padPre = shot.motion_pad_before || 0;

if (instanceId) {
  ub = (shot.ui_bindings || []).find(b => b.instance_id === instanceId);
  if (!ub) throw new Error(`No ui_binding for instance '${instanceId}' in shot '${shotId}'`);
  uiSourceId = ub.ui_source_id;
  totalCaptureFrames = ub.capture_frames;
} else {
  uiSourceId = shot.ui_source_id;
  if (!uiSourceId) throw new Error(`Shot '${shotId}' has no ui_source_id`);
  totalCaptureFrames = shot.duration_frames + padPre + (shot.motion_pad_after || 0);
}

const uiSpec = plan.ui_sources[uiSourceId];
if (!uiSpec) throw new Error(`UI source '${uiSourceId}' missing from edit-plan.json`);
const htmlFile = path.resolve(projectRoot, uiSpec.html_rel);
const htmlDir = path.dirname(htmlFile);
const staticRoot = uiSpec.static_root_rel ? path.resolve(projectRoot, uiSpec.static_root_rel) : projectRoot;
const useVirtualClock = uiSpec.clock_mode === 'virtual_60hz';

const fps = plan.fps;
const outW = Math.round(uiSpec.width * uiSpec.dpr);
const outH = Math.round(uiSpec.height * uiSpec.dpr);

fs.mkdirSync(outDir, { recursive: true });

const HARNESS = `<script>
window.__CAPTURE_CONFIG__ = ${JSON.stringify({
  totalCaptureFrames,
  padPre,
  fps,
  width: outW,
  height: outH,
  useVirtualClock,
  events: instanceId ? (shot.events || []).filter(e => e.instance_id === instanceId) : (shot.events || []),
  allEvents: shot.events || [],
  instanceId,
  initialState: (ub && ub.initial_state) ? ub.initial_state : null,
  shotId,
  camera: shot.camera || {},
})};
(async () => {
  try {
    if (document.fonts && document.fonts.ready) await document.fonts.ready;
    const imgs = Array.from(document.images);
    await Promise.all(imgs.map(im => im.complete ? Promise.resolve() : new Promise(r => { im.onload = r; im.onerror = r; })));
    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
    const cfg = window.__CAPTURE_CONFIG__;
    if (cfg.useVirtualClock && typeof window.__initVirtualClock === 'function') {
      window.__initVirtualClock();
      await window.__stepToVTime(0);
    }
    for (let idx = 1; idx <= cfg.totalCaptureFrames; idx++) {
      const localFrame = (idx - 1) - cfg.padPre;
      const tSec = localFrame / cfg.fps;
      if (cfg.useVirtualClock && typeof window.__stepToVTime === 'function') {
        await window.__stepToVTime(Math.max(0, (idx - 1) * (1000 / cfg.fps)));
      }
      if (typeof window.__FILM_SET_FRAME__ !== 'function') {
        throw new Error('UI HTML must define window.__FILM_SET_FRAME__(localFrame, tSec, cfg) returning a Canvas element');
      }
      const canvas = await window.__FILM_SET_FRAME__(localFrame, tSec, cfg);
      if (!cfg.useVirtualClock) {
        await new Promise(r => requestAnimationFrame(r));
      }
      const blob = await new Promise(res => canvas.toBlob(res, 'image/png'));
      const r = await fetch('/__frame?idx=' + idx, { method: 'POST', body: blob });
      if (!r.ok) throw new Error('Frame upload failed ' + r.status);
    }
    await fetch('/__done', { method: 'POST' });
  } catch (err) {
    await fetch('/__error', { method: 'POST', body: String(err.stack || err) });
  }
})();
</script>`;

const seqHash = crypto.createHash('sha256');
let received = 0;
let finished = false;
let browser = null;

const mime = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
  '.webp': 'image/webp', '.svg': 'image/svg+xml', '.json': 'application/json; charset=utf-8',
  '.wav': 'audio/wav', '.mp3': 'audio/mpeg', '.ogg': 'audio/ogg', '.woff2': 'font/woff2',
};

const srv = http.createServer(async (req, res) => {
  try {
    const u = new URL(req.url, 'http://127.0.0.1');
    if (req.method === 'POST') {
      const chunks = [];
      for await (const c of req) chunks.push(c);
      const buf = Buffer.concat(chunks);
      if (u.pathname === '/__frame') {
        const idx = Number(u.searchParams.get('idx'));
        if (!Number.isInteger(idx) || idx < 1 || idx > totalCaptureFrames) throw new Error('Bad frame idx ' + idx);
        fs.writeFileSync(path.join(outDir, `frame_${String(idx).padStart(4, '0')}.png`), buf);
        seqHash.update(buf);
        received++;
      } else if (u.pathname === '/__error') {
        throw new Error(buf.toString('utf-8'));
      } else if (u.pathname === '/__done') {
        if (received !== totalCaptureFrames) throw new Error(`Expected ${totalCaptureFrames} UI frames, got ${received}`);
        finished = true;
        res.end('ok');
        browser?.kill();
        const manifest = {
          shot_id: shotId,
          shot_kind: shot.kind,
          instance_id: instanceId,
          ui_source_id: uiSourceId,
          clock_mode: uiSpec.clock_mode || 'frame_callback',
          is_demo_ui: Boolean(uiSpec.is_demo_ui),
          html_sha256: uiSpec.html_sha256,
          cache_key: cacheKey,
          width: outW,
          height: outH,
          fps,
          pad_before: padPre,
          frame_count: received,
          sequence_sha256: seqHash.digest('hex'),
        };
        fs.writeFileSync(path.join(outDir, 'capture_manifest.json'), JSON.stringify(manifest, null, 2), 'utf-8');
        console.log(`[capture] Wrote ${received} lossless PNG frames (${outW}x${outH}, clock=${manifest.clock_mode}) -> ${outDir}`);
        srv.closeAllConnections();
        srv.close();
        return;
      }
      res.end('ok');
      return;
    }

    const rel = decodeURIComponent(u.pathname).replace(/^\/+/, '') || path.basename(htmlFile);
    let fp = path.join(htmlDir, rel);
    if (!fs.existsSync(fp)) fp = path.join(staticRoot, rel);
    if (!fs.existsSync(fp)) fp = path.join(projectRoot, rel);
    if (!fs.existsSync(fp) || !fs.statSync(fp).isFile()) { res.writeHead(404); res.end(); return; }
    if (path.resolve(fp).toLowerCase() === htmlFile.toLowerCase()) {
      let html = fs.readFileSync(fp, 'utf-8');
      if (useVirtualClock && html.includes('<head>')) {
        html = html.replace('<head>', '<head>' + VIRTUAL_CLOCK_SCRIPT);
      }
      html = html.includes('</body>') ? html.replace('</body>', `${HARNESS}</body>`) : `${html}${HARNESS}`;
      res.setHeader('Content-Type', 'text/html; charset=utf-8');
      res.end(html);
      return;
    }
    res.setHeader('Content-Type', mime[path.extname(fp).toLowerCase()] || 'application/octet-stream');
    fs.createReadStream(fp).pipe(res);
  } catch (e) {
    console.error('[capture error]', e);
    res.writeHead(500);
    res.end();
    browser?.kill();
    process.exit(1);
  }
});

srv.listen(0, '127.0.0.1', () => {
  const prof = path.join(outDir, `.chrome_cap_prof_${Date.now()}`);
  fs.mkdirSync(prof, { recursive: true });
  const url = `http://127.0.0.1:${srv.address().port}/${encodeURIComponent(path.basename(htmlFile))}`;
  browser = spawn(findChrome(), [
    '--headless=new', '--use-gl=angle', '--use-angle=d3d11', '--no-sandbox',
    '--disable-dev-shm-usage', '--disable-background-timer-throttling',
    `--window-size=${uiSpec.width},${uiSpec.height}`, `--force-device-scale-factor=${uiSpec.dpr}`,
    `--user-data-dir=${prof}`, url,
  ], { stdio: ['ignore', 'ignore', 'pipe'] });
  browser.on('exit', async (code) => {
    await sleep(300);
    for (let i = 0; i < 4; i++) {
      try { fs.rmSync(prof, { recursive: true, force: true }); break; } catch { await sleep(200); }
    }
    if (!finished) {
      console.error(`Chrome UI capture exited prematurely (${code})`);
      process.exit(1);
    }
  });
});
