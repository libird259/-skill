#!/usr/bin/env node
/**
 * v3.0 Module 1: Deterministic Frame-Indexed Real UI Capturer (Headless Chrome -> Lossless sRGB PNG Sequence).
 *
 * Drives the product UI HTML via `window.__FILM_SET_FRAME__(localFrame, tSec, events)` after fonts/images settle,
 * exporting `frame_0001.png .. frame_NNNN.png` + `capture_manifest.json` with SHA-256 verification.
 *
 * Usage:
 *   node scripts/capture_ui.mjs --plan build/edit-plan.json --shot macro_press --instance fan_main --out build/ui_captures/macro_press_fan_main --cache-key <key>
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
const shotId = arg('--shot');
const instanceId = arg('--instance');
const outDir = path.resolve(arg('--out'));
const cacheKey = arg('--cache-key', 'manual');

const plan = JSON.parse(fs.readFileSync(planPath, 'utf-8'));
const projectRoot = path.resolve(plan.project_root);
const shot = plan.shots.find(s => s.id === shotId);
if (!shot) throw new Error(`Shot '${shotId}' not found in edit-plan.json`);
const ub = shot.ui_bindings.find(b => b.instance_id === instanceId);
if (!ub) throw new Error(`No ui_binding for instance '${instanceId}' in shot '${shotId}'`);
const uiSpec = plan.ui_sources[ub.ui_source_id];
const htmlFile = path.resolve(projectRoot, uiSpec.html_rel);
const htmlDir = path.dirname(htmlFile);

const totalCaptureFrames = ub.capture_frames;
const padPre = shot.motion_pad_before;
const fps = plan.fps;
const outW = Math.round(uiSpec.width * uiSpec.dpr);
const outH = Math.round(uiSpec.height * uiSpec.dpr);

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

const HARNESS = `<script>
window.__CAPTURE_CONFIG__ = ${JSON.stringify({
  totalCaptureFrames,
  padPre,
  fps,
  width: outW,
  height: outH,
  events: shot.events.filter(e => e.instance_id === instanceId),
  allEvents: shot.events,
  instanceId,
  shotId,
})};
(async () => {
  try {
    if (document.fonts && document.fonts.ready) await document.fonts.ready;
    const imgs = Array.from(document.images);
    await Promise.all(imgs.map(im => im.complete ? Promise.resolve() : new Promise(r => { im.onload = r; im.onerror = r; })));
    await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
    const cfg = window.__CAPTURE_CONFIG__;
    for (let idx = 1; idx <= cfg.totalCaptureFrames; idx++) {
      const localFrame = (idx - 1) - cfg.padPre;
      const tSec = localFrame / cfg.fps;
      if (typeof window.__FILM_SET_FRAME__ !== 'function') {
        throw new Error('UI HTML must define window.__FILM_SET_FRAME__(localFrame, tSec, cfg) returning a Canvas element');
      }
      const canvas = await window.__FILM_SET_FRAME__(localFrame, tSec, cfg);
      await new Promise(r => requestAnimationFrame(r));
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
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css',
  '.png': 'image/png', '.jpg': 'image/jpeg', '.webp': 'image/webp', '.svg': 'image/svg+xml', '.json': 'application/json',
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
          instance_id: instanceId,
          ui_source_id: ub.ui_source_id,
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
        console.log(`[capture] Wrote ${received} lossless PNG frames (${outW}x${outH}) -> ${outDir}`);
        srv.closeAllConnections();
        srv.close();
        return;
      }
      res.end('ok');
      return;
    }

    const rel = decodeURIComponent(u.pathname).slice(1) || path.basename(htmlFile);
    let fp = path.join(htmlDir, rel);
    if (!fs.existsSync(fp)) fp = path.join(projectRoot, rel);
    if (!fs.existsSync(fp) || !fs.statSync(fp).isFile()) { res.writeHead(404); res.end(); return; }
    if (path.resolve(fp).toLowerCase() === htmlFile.toLowerCase()) {
      let html = fs.readFileSync(fp, 'utf-8');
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
  const prof = path.join(outDir, '.chrome_cap_prof');
  fs.mkdirSync(prof, { recursive: true });
  const url = `http://127.0.0.1:${srv.address().port}/${encodeURIComponent(path.basename(htmlFile))}`;
  browser = spawn(findChrome(), [
    '--headless=new', '--use-gl=angle', '--use-angle=d3d11', '--no-sandbox',
    '--disable-dev-shm-usage', '--disable-background-timer-throttling',
    `--window-size=${uiSpec.width},${uiSpec.height}`, `--force-device-scale-factor=${uiSpec.dpr}`,
    `--user-data-dir=${prof}`, url,
  ], { stdio: ['ignore', 'ignore', 'pipe'] });
  browser.on('exit', code => {
    fs.rmSync(prof, { recursive: true, force: true });
    if (!finished) {
      console.error(`Chrome UI capture exited prematurely (${code})`);
      process.exit(1);
    }
  });
});
