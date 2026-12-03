#!/usr/bin/env node
/**
 * WaveTrim 18.00s 60.000fps Clean-Plate Web Capture (`web_capture` shot kind, ZERO Blender).
 *
 * Uses `scripts/capture_ui_60fps_template.mjs` monotonic 60Hz virtual clock + CDP native clip/scale
 * to output 100% clean, title-free 1920x1080 lossless PNG frames (`frame_0001.png .. frame_1080.png`).
 *
 * Camera choreography adapts `video-shotcraft/references/shots/data/timeline-travel.md` (Apache-2.0):
 *   - 0.00-5.60s: 1.00x steady full desktop overview during Before playback (playhead & VU meter guide eye)
 *   - 5.60-6.40s: 3-stage timeline-travel push-in (ease-in -> travel -> final-12% brake) onto 1.55-3.25s gap
 *   - 6.40-8.20s: 100% STEADY HOLD during amber drag selection
 *   - 8.20-8.85s: chrome-snapped glide to toolbar+waveform view (vx=0, vy=54) framing "剪除选区 Del" + selection
 *   - 8.85-10.60s: 100% STEADY HOLD across click & 240ms ripple-cut slide-closed so right waveform closing is unmistakable
 *   - 10.60-11.65s: pull-back to 1.00x full overview
 *   - 12.10-15.15s: timeline-travel push & glide across the 1.55s emerald splice seam (13.65s crossing)
 *   - 15.15-16.35s: smooth pull-back to 1.00x full overview
 *   - 16.35-18.00s: steady hold (editable summary card composites cleanly as a separate foreground_overlay!)
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { pathToFileURL } from 'node:url';

function arg(flag, fallback = null) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}

const planPath = path.resolve(arg('--plan'));
const shotId = arg('--shot', 'wavetrim_canvas');
const outDir = path.resolve(arg('--out'));
const skillDir = path.resolve(arg('--skill-dir'));
const cacheKey = arg('--cache-key', 'manual');

const plan = JSON.parse(fs.readFileSync(planPath, 'utf-8'));
const projectRoot = path.resolve(plan.project_root);
const shot = plan.shots.find(s => s.id === shotId);
if (!shot) throw new Error(`Shot '${shotId}' not found`);
const TOTAL_FRAMES = Number(shot.duration_frames);
const FPS = Number(plan.fps);

const { runCaptureSession, sleep } = await import(
  pathToFileURL(path.join(skillDir, 'scripts', 'capture_ui_60fps_template.mjs')).href
);

const htmlSource = fs.readFileSync(path.join(projectRoot, 'app', 'index.html'), 'utf-8');
const W = 1920, H = 1080;

const clamp01 = (x) => Math.max(0, Math.min(1, x));
const lerp = (a, b, t) => a + (b - a) * t;
const smoothstep = (a, b, x) => { const t = clamp01((x - a) / Math.max(1e-6, b - a)); return t * t * (3 - 2 * t); };

// Adapted from video-shotcraft/references/shots/data/timeline-travel.md:
// 3-segment piecewise curve [0, 0.15, 0.88, 1] -> [0, 0.055, 0.90, 1] (ease-in -> sprint -> crisp final-12% brake)
function evalTimelineTravel(t, tStart, tEnd) {
  const u = clamp01((t - tStart) / Math.max(1e-6, tEnd - tStart));
  if (u <= 0.15) {
    const k = u / 0.15;
    return 0.055 * (k * k);
  }
  if (u <= 0.88) {
    const k = (u - 0.15) / (0.88 - 0.15);
    return 0.055 + (0.90 - 0.055) * k;
  }
  const k = (u - 0.88) / 0.12;
  return 0.90 + 0.10 * (1 - Math.pow(1 - k, 3));
}

function evalCamera(t) {
  let scale = 1.0, cx = 960, cy = 540;
  if (t < 5.60) {
    scale = 1.00; cx = 960; cy = 540;
  } else if (t < 6.40) {
    const p = evalTimelineTravel(t, 5.60, 6.40);
    scale = lerp(1.00, 1.32, p);
    cx = lerp(960, 960, p);
    cy = lerp(540, 595, p);
  } else if (t < 8.20) {
    scale = 1.32; cx = 960; cy = 595;
  } else if (t < 8.85) {
    const p = evalTimelineTravel(t, 8.20, 8.85);
    scale = lerp(1.32, 1.18, p);
    cx = lerp(960, 813, p);
    cy = lerp(595, 512, p);
  } else if (t < 10.60) {
    // 100% steady hold during click & ripple-cut slide-closed!
    scale = 1.18; cx = 813; cy = 512;
  } else if (t < 11.65) {
    const p = evalTimelineTravel(t, 10.60, 11.65);
    scale = lerp(1.18, 1.00, p);
    cx = lerp(813, 960, p);
    cy = lerp(512, 540, p);
  } else if (t < 12.10) {
    scale = 1.00; cx = 960; cy = 540;
  } else if (t < 15.15) {
    const pIn = evalTimelineTravel(t, 12.10, 13.30);
    const pPan = evalTimelineTravel(t, 12.10, 15.15);
    scale = lerp(1.00, 1.24, pIn);
    cx = lerp(960, 774, pIn) + lerp(0, 120, pPan);
    cy = lerp(540, 602, pIn);
  } else if (t < 16.35) {
    const p = evalTimelineTravel(t, 15.15, 16.35);
    scale = lerp(1.24, 1.00, p);
    cx = lerp(894, 960, p);
    cy = lerp(602, 540, p);
  } else {
    scale = 1.00; cx = 960; cy = 540;
  }
  const vw = W / scale, vh = H / scale;
  const vx = Math.max(0, Math.min(W - vw, cx - vw / 2));
  const vy = Math.max(0, Math.min(H - vh, cy - vh / 2));
  return { vx, vy, vw, vh, scale };
}

const seqHash = crypto.createHash('sha256');
const tStart = Date.now();

await runCaptureSession({
  htmlSource,
  staticRoot: projectRoot,
  outRoot: outDir,
  workDir: path.dirname(outDir),
  windowSize: '1920,1080',
  async runShots({ cdp, evalJS, setViewport, DT }) {
    // 1.5x internal DPR keeps waveform canvas razor-sharp when CDP clips & scales to exact 1920x1080 PNG!
    await setViewport(1920, 1080, 1.5, false);
    for (let i = 0; i < 60; i++) {
      if (await evalJS('Boolean(window.__wt && window.__wt.ready)')) break;
      await sleep(50);
    }
    if (!(await evalJS('Boolean(window.__wt && window.__wt.ready)'))) {
      throw new Error('WaveTrim failed to load sources/studio_take_raw.wav');
    }

    await evalJS('window.__initVirtualClock()');
    await evalJS('window.__stepToVTime(0)');

    const ptPause0 = await evalJS('window.__wt.secToClientPoint(1.55, 0.52)');
    const ptPause1 = await evalJS('window.__wt.secToClientPoint(3.25, 0.52)');
    const cutBtn = await evalJS('window.__wt.rectOf("#btn-cut")');

    let didCut = false;
    for (let f = 0; f < TOTAL_FRAMES; f++) {
      const t = f / FPS;
      const vMs = f * DT;

      if (t < 0.85) {
        await evalJS(`
          window.__wt.setStatus('原始录音 · 含多余停顿（04.75 s）', 'before');
          window.__wt.setPlayhead(0.0, false);
          window.__wt.setPauseHint(0);
          window.__wt.setCursor(null);
        `);
      } else if (t < 5.60) {
        const ph = Math.min(4.75, t - 0.85);
        const hintIn = smoothstep(1.58, 1.88, ph);
        const hintOut = 1 - smoothstep(3.30, 3.65, ph);
        const hint = ph >= 1.55 && ph <= 3.70 ? hintIn * hintOut : 0;
        await evalJS(`
          window.__wt.setStatus('剪前试听 · 04.75 s（注意中段 1.70 s 停顿）', 'before');
          window.__wt.setPlayhead(${ph.toFixed(6)}, true);
          window.__wt.setPauseHint(${hint.toFixed(4)});
          window.__wt.setCursor(null);
        `);
      } else if (t < 6.45) {
        const p = smoothstep(5.85, 6.42, t);
        const cx = lerp(ptPause0.x - 140, ptPause0.x, p);
        const cy = lerp(ptPause0.y + 110, ptPause0.y, p);
        await evalJS(`
          window.__wt.setStatus('定位多余停顿 · 1.55 s – 3.25 s', 'edit');
          window.__wt.setPlayhead(1.55, false);
          window.__wt.setPauseHint(${(1 - smoothstep(5.60, 6.10, t)).toFixed(4)});
          window.__wt.setCursor(${cx.toFixed(2)}, ${cy.toFixed(2)}, 'ibeam');
        `);
      } else if (t < 7.65) {
        const p = smoothstep(6.45, 7.62, t);
        const selB = lerp(1.55, 3.25, p);
        const cx = lerp(ptPause0.x, ptPause1.x, p);
        await evalJS(`
          window.__wt.setStatus('框选停顿区间 · ${(selB - 1.55).toFixed(2)} s', 'edit');
          window.__wt.setPauseHint(0);
          window.__wt.setSelection(1.55, ${selB.toFixed(6)});
          window.__wt.setPlayhead(${selB.toFixed(6)}, false);
          window.__wt.setCursor(${cx.toFixed(2)}, ${ptPause0.y.toFixed(2)}, 'ibeam');
        `);
      } else if (t < 8.40) {
        await evalJS(`
          window.__wt.setStatus('已选多余停顿 · 1.70 s', 'edit');
          window.__wt.setSelection(1.55, 3.25);
          window.__wt.setCursor(${ptPause1.x.toFixed(2)}, ${ptPause1.y.toFixed(2)}, 'pointer');
        `);
      } else if (t < 9.55) {
        const p = smoothstep(8.42, 9.25, t);
        const cx = lerp(ptPause1.x, cutBtn.cx, p);
        const cy = lerp(ptPause1.y, cutBtn.cy, p);
        const pressed = t >= 9.48;
        await evalJS(`
          window.__wt.setStatus('准备执行波纹剪除 · Del', 'edit');
          window.__wt.setCutPressed(${pressed});
          window.__wt.setCursor(${cx.toFixed(2)}, ${cy.toFixed(2)}, 'pointer');
        `);
      } else if (t < 10.60) {
        if (!didCut) {
          didCut = true;
          await evalJS(`
            window.__wt.setCutPressed(false);
            window.__wt.rippleCut();
            window.__wt.setStatus('波纹剪除完成 · 04.75 s → 03.04 s', 'after');
          `);
        }
        const fadeOutCur = t < 10.35;
        await evalJS(`
          window.__wt.setCursor(${fadeOutCur ? `${cutBtn.cx.toFixed(2)}, ${cutBtn.cy.toFixed(2)}, 'pointer'` : 'null'});
          window.__wt.tick();
        `);
      } else if (t < 12.10) {
        const ph = lerp(1.55, 0.0, smoothstep(10.80, 11.45, t));
        await evalJS(`
          window.__wt.setCursor(null);
          window.__wt.setPlayhead(${ph.toFixed(6)}, false);
          window.__wt.setStatus('剪后对比 · 同增益 0.0 dB（即将回放）', 'after');
        `);
      } else if (t < 15.142) {
        const ph = Math.min(3.042, t - 12.10);
        const distSplice = Math.abs(ph - 1.55);
        const pulse = distSplice < 0.35 ? Math.pow(1 - distSplice / 0.35, 1.8) : 0;
        await evalJS(`
          window.__wt.setStatus('剪后回放 · 越过 1.55 s 剪点，节奏紧扣', 'after');
          window.__wt.setSplicePulse(${pulse.toFixed(4)});
          window.__wt.setPlayhead(${ph.toFixed(6)}, true);
        `);
      } else {
        await evalJS(`
          window.__wt.setSplicePulse(0);
          window.__wt.setPlayhead(3.042, false);
          window.__wt.setStatus('剪辑完成 · 04.75 s → 03.04 s · 同增益 0.0 dB', 'after');
        `);
      }

      await evalJS(`window.__stepToVTime(${vMs.toFixed(4)})`);
      const cam = evalCamera(t);
      const res = await cdp.send('Page.captureScreenshot', {
        format: 'png',
        clip: { x: cam.vx, y: cam.vy, width: cam.vw, height: cam.vh, scale: W / cam.vw },
      });
      const buf = Buffer.from(res.data, 'base64');
      fs.writeFileSync(path.join(outDir, `frame_${String(f + 1).padStart(4, '0')}.png`), buf);
      seqHash.update(buf);

      if ((f + 1) % 180 === 0 || f === TOTAL_FRAMES - 1) {
        console.log(`[WaveTrim clean-plate web_capture] ${f + 1}/${TOTAL_FRAMES} (${((Date.now() - tStart) / 1000).toFixed(1)}s)`);
      }
    }
  },
});

const manifest = {
  shot_id: shotId,
  shot_kind: 'web_capture',
  clock_mode: 'virtual_60hz',
  cache_key: cacheKey,
  width: W,
  height: H,
  fps: FPS,
  frame_count: TOTAL_FRAMES,
  sequence_sha256: seqHash.digest('hex'),
  shotcraft_reference: {
    card: 'references/shots/data/timeline-travel.md',
    license: 'Apache-2.0 (Copyright 2026 Wei Yihao)',
    adaptation: '3-segment timeline-travel velocity curve [0,0.15,0.88,1]->[0,0.055,0.90,1] adapted to real WaveTrim ruler ticks; steady hold during drag-selection & ripple-cut; native daylight design tokens preserved.',
  },
};
fs.writeFileSync(path.join(outDir, 'capture_manifest.json'), JSON.stringify(manifest, null, 2), 'utf-8');
console.log(`[DONE] WaveTrim ${TOTAL_FRAMES} clean-plate PNGs -> ${outDir}`);
