#!/usr/bin/env node
/**
 * WaveTrim v3 — 24.00s (1440 frames @ 60fps) Full-Speed Dynamic Animatic Capture (ZERO Blender).
 *
 * Uses `scripts/software_camera.mjs` with Speed-Graph curves (`fluid_drift_chase_brake`, `fast_open_long_settle`),
 * staggered pan/zoom channels, full 4.75s Before + full 3.04s After at 0.00 dB matched gain,
 * approved 0.50s locked splice, and a TRUE real-PCM Waveform-to-Brand morph (zero crossfade!).
 *
 * Supports `--camera-plan <json> --start-frame <f0> --end-frame <f1> --telemetry-out <json>`.
 */
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

function arg(flag, fb = null) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fb;
}

const outDir = path.resolve(arg('--out'));
const projectRoot = path.resolve(arg('--project-root'));
const skillDir = path.resolve(arg('--skill-dir'));
const camPlanPath = path.resolve(arg('--camera-plan', path.join(projectRoot, 'camera_plan_24s_B_fluid.json')));
const telemetryOut = arg('--telemetry-out', null) ? path.resolve(arg('--telemetry-out')) : null;

const FPS = 60;
const TOTAL_FRAMES = 1440; // 24.00s
const START_FRAME = Math.max(0, Number(arg('--start-frame', '0')));
const END_FRAME = Math.min(TOTAL_FRAMES, Number(arg('--end-frame', String(TOTAL_FRAMES))));

const cameraPlan = JSON.parse(fs.readFileSync(camPlanPath, 'utf-8'));
const { runCaptureSession, sleep } = await import(
  pathToFileURL(path.join(skillDir, 'scripts', 'capture_ui_60fps_template.mjs')).href
);
const { evaluateCameraAt, evaluateMotionBlur, evalSpeedCurve, auditCameraPlan, clamp01, lerp } = await import(
  pathToFileURL(path.join(skillDir, 'scripts', 'software_camera.mjs')).href
);

const W = 1920, H = 1080;
const DPR = Number(cameraPlan.canvas?.capture_dpr || 2.0);
const smoothstep = (a, b, x) => { const u = clamp01((x - a) / Math.max(1e-6, b - a)); return u * u * (3 - 2 * u); };

const audit = auditCameraPlan(cameraPlan, FPS, END_FRAME);
if (!audit.ok) throw new Error(`24s camera plan audit failed: ${audit.issues.join('; ')}`);

// Inject TRUE real-PCM Waveform-to-Brand morph canvas into the live WaveTrim page for Shot 6 (20.60-24.00s)
let htmlSource = fs.readFileSync(path.join(projectRoot, 'app', 'index.html'), 'utf-8');
const morphOverlaySnippet = `
<canvas id="brand-morph-canvas" width="3840" height="2160" style="position:fixed;inset:0;width:1920px;height:1080px;z-index:10000;pointer-events:none;display:none;"></canvas>
<script>
window.__wtMorph = {
  render(bgAlpha, morphP, textP, camVx, camVy, camVw, camVh) {
    const cv = document.getElementById('brand-morph-canvas');
    if (bgAlpha <= 0.001 && morphP <= 0.001) { cv.style.display = 'none'; return; }
    cv.style.display = 'block';
    const ctx = cv.getContext('2d');
    const W = 1920, H = 1080;
    ctx.setTransform(2, 0, 0, 2, 0, 0);
    ctx.clearRect(0, 0, W, H);

    // 1. Clean editorial backdrop gradually replacing editor chrome while hero waveform stays 100% visible!
    const grad = ctx.createRadialGradient(W * 0.5, H * 0.46, 40, W * 0.5, H * 0.5, W * 0.65);
    grad.addColorStop(0, '#ffffff');
    grad.addColorStop(0.62, '#f1f5f9');
    grad.addColorStop(1, '#e2e8f0');
    ctx.save();
    ctx.globalAlpha = Math.max(0, Math.min(1, bgAlpha));
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, W, H);
    ctx.restore();

    // 2. Read REAL PCM samples around the 1.55s splice seam [1.12s .. 1.98s] (Beats 4 + 5!)
    const info = window.__wt.getPCM();
    const { chL, sr, canvasRect, RULER_H, PAD_X, MAX_VIEW_DUR } = info;
    const tA = 1.12, tB = 1.98;
    const sA = Math.max(0, Math.round(tA * sr));
    const sB = Math.min(chL.length, Math.round(tB * sr));

    // Exact screen coordinates of [tA..tB] inside the current camera viewport!
    const secToCanvasX = (sec) => canvasRect.left + PAD_X + (sec / MAX_VIEW_DUR) * (canvasRect.width - PAD_X * 2);
    const waveTopClient = canvasRect.top + RULER_H + 18;
    const waveBotClient = canvasRect.bottom - 22;
    const toScreenX = (cx) => ((cx - camVx) / camVw) * W;
    const toScreenY = (cy) => ((cy - camVy) / camVh) * H;

    const srcX0 = toScreenX(secToCanvasX(tA));
    const srcX1 = toScreenX(secToCanvasX(tB));
    const srcY0 = toScreenY(waveTopClient);
    const srcY1 = toScreenY(waveBotClient);
    const srcCx = (srcX0 + srcX1) * 0.5;
    const srcCy = (srcY0 + srcY1) * 0.5;
    const srcW = Math.max(40, srcX1 - srcX0);
    const srcH = Math.max(40, srcY1 - srcY0);

    // Target emblem box beside "WaveTrim" (centered lockup!)
    const dstW = 126, dstH = 90;
    const dstCx = 668, dstCy = 468;

    // Smooth curved arc from live waveform position into the brand emblem!
    const p = Math.max(0, Math.min(1, morphP));
    const arcY = -Math.sin(p * Math.PI) * 52;
    const curCx = srcCx + (dstCx - srcCx) * p;
    const curCy = srcCy + (dstCy - srcCy) * p + arcY;
    const curW = srcW + (dstW - srcW) * p;
    const curH = srcH + (dstH - srcH) * p;
    const curX = curCx - curW * 0.5;
    const curY = curCy - curH * 0.5;
    const radius = 10 + 14 * p;

    // 3. Dark-teal rounded emblem container forms smoothly around the condensing real waveform!
    ctx.save();
    ctx.globalAlpha = Math.max(0.12, Math.min(1, 0.15 + 0.85 * Math.pow(p, 0.7)));
    if (p > 0.25) {
      ctx.shadowColor = 'rgba(15, 23, 42, ' + (0.20 * p).toFixed(3) + ')';
      ctx.shadowBlur = 38 * p;
      ctx.shadowOffsetY = 16 * p;
    }
    const boxGrad = ctx.createLinearGradient(curX, curY, curX + curW, curY + curH);
    boxGrad.addColorStop(0, '#0f172a');
    boxGrad.addColorStop(1, '#132a36');
    ctx.fillStyle = boxGrad;
    ctx.beginPath();
    ctx.roundRect(curX, curY, curW, curH, radius);
    ctx.fill();
    ctx.shadowColor = 'transparent';
    ctx.strokeStyle = 'rgba(45, 212, 191, ' + (0.22 + 0.36 * p).toFixed(3) + ')';
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.restore();

    // 4. Draw the EXACT REAL PCM WAVEFORM inside the condensing box (clipped cleanly!)
    ctx.save();
    ctx.beginPath();
    ctx.roundRect(curX + 2, curY + 2, curW - 4, curH - 4, Math.max(2, radius - 2));
    ctx.clip();

    const padIn = 10 * p;
    const wX0 = curX + padIn;
    const wW = Math.max(20, curW - padIn * 2);
    const midY = curCy;
    const halfH = (curH - padIn * 2) * (0.43 - 0.04 * p);
    const nBins = Math.max(28, Math.min(220, Math.round(wW * (1.0 - 0.55 * p))));
    const sampStep = Math.max(1, (sB - sA) / nBins);

    ctx.beginPath();
    for (let i = 0; i <= nBins; i++) {
      const a = Math.floor(sA + i * sampStep);
      const b = Math.min(sB, Math.max(a + 1, Math.floor(sA + (i + 1) * sampStep)));
      let hi = 0;
      const stride = Math.max(1, Math.floor((b - a) / 24));
      for (let k = a; k < b; k += stride) {
        const v = Math.abs(chL[k]);
        if (v > hi) hi = v;
      }
      const x = wX0 + (i / nBins) * wW;
      const y = midY - Math.max(1.5, hi * halfH);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    for (let i = nBins; i >= 0; i--) {
      const a = Math.floor(sA + i * sampStep);
      const b = Math.min(sB, Math.max(a + 1, Math.floor(sA + (i + 1) * sampStep)));
      let hi = 0;
      const stride = Math.max(1, Math.floor((b - a) / 24));
      for (let k = a; k < b; k += stride) {
        const v = Math.abs(chL[k]);
        if (v > hi) hi = v;
      }
      const x = wX0 + (i / nBins) * wW;
      ctx.lineTo(x, midY + Math.max(1.5, hi * halfH));
    }
    ctx.closePath();
    ctx.fillStyle = 'rgba(20, 184, 166, ' + (0.46 + 0.16 * p).toFixed(3) + ')';
    ctx.fill();
    ctx.strokeStyle = '#5eead4';
    ctx.lineWidth = 1.6 + 1.2 * p;
    ctx.stroke();

    // Real 1.55s emerald splice line inside the condensing waveform!
    const spliceFrac = (1.55 - tA) / (tB - tA);
    const sx = wX0 + spliceFrac * wW;
    ctx.strokeStyle = '#10b981';
    ctx.lineWidth = 2.6;
    ctx.setLineDash([5, 4]);
    ctx.beginPath(); ctx.moveTo(sx, curY + 8); ctx.lineTo(sx, curY + curH - 8); ctx.stroke();
    ctx.setLineDash([]);
    ctx.restore();

    // 5. Brand Wordmark & One-Line Promise settle cleanly AFTER the waveform emblem arrives!
    if (textP > 0.001) {
      const tp = Math.max(0, Math.min(1, textP));
      const eWord = 1 - Math.pow(1 - Math.min(1, tp / 0.65), 3);
      const eSub = 1 - Math.pow(1 - Math.max(0, Math.min(1, (tp - 0.22) / 0.65)), 3);
      const eMeta = 1 - Math.pow(1 - Math.max(0, Math.min(1, (tp - 0.42) / 0.58)), 3);

      ctx.save();
      ctx.globalAlpha = eWord;
      ctx.fillStyle = '#0f172a';
      ctx.font = '900 108px "PingFang SC", "Microsoft YaHei UI", "Segoe UI Variable", sans-serif';
      ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
      ctx.fillText('WaveTrim', 762 + (1 - eWord) * 24, 472);
      ctx.restore();

      ctx.save();
      ctx.globalAlpha = eSub;
      ctx.fillStyle = '#0f766e';
      ctx.font = '800 46px "PingFang SC", "Microsoft YaHei UI", sans-serif';
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText('剪掉多余的停顿。', W * 0.5, 586 + (1 - eSub) * 16);
      ctx.restore();

      ctx.save();
      ctx.globalAlpha = eMeta;
      const metaTxt = '已剪除 1.70 s · 前后同增益 0.0 dB';
      ctx.font = '700 22px Consolas, "Microsoft YaHei UI", sans-serif';
      const tw = ctx.measureText(metaTxt).width;
      const pillW = tw + 48, pillH = 44;
      const px = W * 0.5 - pillW * 0.5, py = 650 + (1 - eMeta) * 12;
      ctx.fillStyle = 'rgba(15, 23, 42, 0.055)';
      ctx.strokeStyle = 'rgba(15, 23, 42, 0.09)';
      ctx.lineWidth = 1.5;
      ctx.beginPath(); ctx.roundRect(px, py, pillW, pillH, 22); ctx.fill(); ctx.stroke();
      ctx.fillStyle = '#475569';
      ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.fillText(metaTxt, W * 0.5, py + pillH * 0.5 + 1);
      ctx.restore();
    }
  }
};
</script>
</body>`;
htmlSource = htmlSource.replace('</body>', morphOverlaySnippet);

fs.mkdirSync(outDir, { recursive: true });
const t0 = Date.now();
const telemetry = [];

await runCaptureSession({
  htmlSource,
  staticRoot: projectRoot,
  outRoot: outDir,
  workDir: path.dirname(outDir),
  windowSize: `${W},${H}`,
  async runShots({ cdp, evalJS, setViewport, DT }) {
    await setViewport(W, H, DPR, false);
    for (let i = 0; i < 60; i++) {
      if (await evalJS('Boolean(window.__wt && window.__wt.ready)')) break;
      await sleep(50);
    }
    if (!(await evalJS('Boolean(window.__wt && window.__wt.ready)'))) {
      throw new Error('WaveTrim failed to load WAV');
    }

    await evalJS('window.__initVirtualClock()');
    await evalJS('window.__stepToVTime(0)');

    const ptPause0 = await evalJS('window.__wt.secToClientPoint(1.55, 0.54)');
    const ptPause1 = await evalJS('window.__wt.secToClientPoint(3.25, 0.54)');
    const pxPerSec = (ptPause1.x - ptPause0.x) / 1.70;

    let cutInitiated = false;
    let prevCam = evaluateCameraAt(cameraPlan, Math.max(0, (START_FRAME - 1) / FPS));
    let prevCur = null;
    let prevSlide = 0;

    const emitCount = END_FRAME - START_FRAME;
    for (let f = START_FRAME; f < END_FRAME; f++) {
      const t = f / FPS;
      const vMs = f * DT;
      const dtSec = 1 / FPS;
      const cam = evaluateCameraAt(cameraPlan, t);

      // Compute exact camera velocity for speed-graph telemetry
      const camVx = (cam.cx - prevCam.cx) / dtSec;
      const camVy = (cam.cy - prevCam.cy) / dtSec;
      const camScaleVel = Math.abs(cam.scale - prevCam.scale) / dtSec * 420;
      const camSpeed = Math.hypot(camVx, camVy) + camScaleVel;

      // Cursor (Layer 4) — leads selection starting at 9.00s!
      let cur = null;
      if (t >= 9.00 && t < 9.35) {
        const p = evalSpeedCurve('asym_cruise', clamp01((t - 9.00) / 0.35));
        cur = { x: lerp(ptPause0.x - 130, ptPause0.x, p), y: lerp(ptPause0.y + 95, ptPause0.y, p), mode: 'ibeam', dragging: false };
      } else if (t >= 9.35 && t < 11.20) {
        const p = evalSpeedCurve('asym_cruise', clamp01((t - 9.35) / 1.85));
        cur = { x: lerp(ptPause0.x, ptPause1.x, p), y: ptPause0.y, mode: 'ibeam', dragging: true };
      } else if (t >= 11.20 && t < 14.12) {
        const p = smoothstep(11.20, 11.55, t);
        cur = { x: lerp(ptPause1.x, ptPause1.x + 28, p), y: lerp(ptPause0.y, ptPause0.y + 42, p), mode: 'pointer', dragging: false };
      }

      const curVel = (cur && prevCur && !cur.dragging)
        ? { vx: (cur.x - prevCur.x) / dtSec, vy: (cur.y - prevCur.y) / dtSec }
        : { vx: 0, vy: 0 };

      // Approved 0.50s solo right-waveform glide (14.15s..14.65s, 30 frames!)
      let slideP = 0;
      let uiVelPxS = 0;
      if (t >= 14.15 && t <= 14.65) {
        const u = clamp01((t - 14.15) / 0.50);
        slideP = evalSpeedCurve('precision_dock', u);
        const rawVel = (Math.max(0, slideP - prevSlide) * 1.70 * pxPerSec) / dtSec;
        uiVelPxS = u < 0.72 ? rawVel : 0;
      } else if (t > 14.65) {
        slideP = 1.0;
      }

      const blurs = evaluateMotionBlur(cameraPlan, prevCam, cam, dtSec, curVel, uiVelPxS);

      let playheadVal = 0.0;

      if (t < 0.25) {
        // Brief calm opening beat before Beat 1 rings at 0.25s
        playheadVal = 0.0;
        await evalJS(`
          window.__wtMorph.render(0, 0, 0, 0, 0, 1920, 1080);
          window.__wt.setStatus('原始录音 · 04.75 s', 'before');
          window.__wt.setPlayhead(0.0, false);
          window.__wt.setPauseHint(0);
          window.__wt.setTargetAnchor(null, 0);
          window.__wt.setRightClusterFocus(0);
          window.__wt.setDelKeyHint(0, false);
        `);
      } else if (t < 5.00) {
        // SHOT 1: Full 4.75s Before playback (raw[0.00..4.75s], 1.70s silence at t=1.80..3.50s!)
        playheadVal = Math.min(4.75, t - 0.25);
        await evalJS(`
          window.__wtMorph.render(0, 0, 0, 0, 0, 1920, 1080);
          window.__wt.setStatus('剪前试听 · 04.75 s（聆听中段停顿）', 'before');
          window.__wt.setPlayhead(${playheadVal.toFixed(6)}, true);
          window.__wt.setPauseHint(0);
          window.__wt.setTargetAnchor(null, 0);
          window.__wt.setRightClusterFocus(0);
          window.__wt.setDelKeyHint(0, false);
        `);
      } else if (t < 9.35) {
        // SHOT 2: Pullback reveal (5.20-7.70s) + generous 1.65s landing hold (7.70-9.35s) BEFORE selection begins!
        playheadVal = lerp(4.75, 1.55, smoothstep(7.75, 8.35, t));
        const ancA = smoothstep(8.25, 8.70, t);
        await evalJS(`
          window.__wtMorph.render(0, 0, 0, 0, 0, 1920, 1080);
          window.__wt.setStatus('WaveTrim · 真实可编辑时间轴', 'edit');
          window.__wt.setPlayhead(${playheadVal.toFixed(6)}, false);
          window.__wt.setTargetAnchor(1.55, ${ancA.toFixed(4)});
          window.__wt.setRightClusterFocus(0);
          window.__wt.setDelKeyHint(0, false);
        `);
      } else if (t < 11.20) {
        // SHOT 3A: Cursor leads amber drag selection 1.55s -> 3.25s (staggered camera push starts at 10.10s!)
        playheadVal = 1.55;
        const p = evalSpeedCurve('asym_cruise', clamp01((t - 9.35) / 1.85));
        const selB = lerp(1.55, 3.25, p);
        const rf = smoothstep(10.80, 11.20, t);
        await evalJS(`
          window.__wtMorph.render(0, 0, 0, 0, 0, 1920, 1080);
          window.__wt.setStatus('框选停顿区间 · ${(selB - 1.55).toFixed(2)} s', 'edit');
          window.__wt.setPlayhead(1.55, false);
          window.__wt.setTargetAnchor(1.55, 1.0);
          window.__wt.setSelection(1.55, ${selB.toFixed(6)}, 1.0, 1.0);
          window.__wt.setRightClusterFocus(${rf.toFixed(4)});
          window.__wt.setDelKeyHint(0, false);
        `);
      } else if (t < 13.95) {
        // SHOT 3B: Generous 2.75s rock-steady read hold — viewer sees both 1.55s & 3.25s boundaries and 1.70s gap clearly!
        playheadVal = 1.55;
        const delA = smoothstep(13.25, 13.65, t);
        await evalJS(`
          window.__wtMorph.render(0, 0, 0, 0, 0, 1920, 1080);
          window.__wt.setStatus('已选多余停顿 · 1.70 s', 'edit');
          window.__wt.setPlayhead(1.55, false);
          window.__wt.setTargetAnchor(1.55, 1.0);
          window.__wt.setSelection(1.55, 3.25, 1.0, 1.0);
          window.__wt.setRightClusterFocus(1.0);
          window.__wt.setDelKeyHint(${delA.toFixed(4)}, false);
        `);
      } else if (t < 14.15) {
        // SHOT 4A (Phase 1): Locked close-up -> Del presses & amber clears FIRST!
        playheadVal = 1.55;
        const clr = smoothstep(13.95, 14.15, t);
        const pressed = t >= 13.97 && t <= 14.12;
        const delA = 1 - smoothstep(14.04, 14.15, t);
        await evalJS(`
          window.__wtMorph.render(0, 0, 0, 0, 0, 1920, 1080);
          window.__wt.setStatus('执行波纹剪除 · Del', 'edit');
          window.__wt.setPlayhead(1.55, false);
          window.__wt.setTargetAnchor(1.55, 1.0);
          window.__wt.setSelection(1.55, 3.25, ${(1 - clr * 0.92).toFixed(4)}, ${(1 - Math.min(1, clr * 1.4)).toFixed(4)});
          window.__wt.setRightClusterFocus(1.0);
          window.__wt.setDelKeyHint(${delA.toFixed(4)}, ${pressed});
        `);
      } else if (t < 14.65 + 0.001) {
        // SHOT 4B (Phase 2): Approved 0.50s SOLO right-waveform glide & zero-bounce dock!
        playheadVal = 1.55;
        if (!cutInitiated) {
          cutInitiated = true;
          await evalJS(`
            window.__wt.setSelection(1.55, 3.25, 0, 0);
            window.__wt.beginChoreographedCut();
            window.__wt.setDelKeyHint(0, false);
          `);
        }
        const rf = 1 - smoothstep(14.58, 14.65, t);
        await evalJS(`
          window.__wtMorph.render(0, 0, 0, 0, 0, 1920, 1080);
          window.__wt.setPlayhead(1.55, false);
          window.__wt.setTargetAnchor(1.55, 1.0);
          window.__wt.setRightClusterFocus(${rf.toFixed(4)});
          window.__wt.setRippleSlideProgress(${slideP.toFixed(6)}, ${blurs.uiObjectBlurPx.toFixed(2)});
        `);
      } else if (t < 16.25) {
        // SHOT 4C (Phase 3): Emerald badge appears AFTER dock -> playhead rewinds to 0.00s as camera reframes for full After playback!
        const badgeA = smoothstep(14.74, 15.02, t);
        const dockPulse = t >= 14.74 ? Math.sin(clamp01((t - 14.74) / 0.45) * Math.PI) * 0.90 : 0;
        playheadVal = lerp(1.55, 0.0, smoothstep(15.55, 16.15, t));
        await evalJS(`
          window.__wtMorph.render(0, 0, 0, 0, 0, 1920, 1080);
          window.__wt.setRippleSlideProgress(1.0, 0.0);
          window.__wt.setRightClusterFocus(0);
          window.__wt.setTargetAnchor(null, 0);
          window.__wt.setPlayhead(${playheadVal.toFixed(6)}, false);
          window.__wt.setSpliceBadge(${badgeA.toFixed(4)}, ${dockPulse.toFixed(4)});
          window.__wt.setStatus('波纹剪除完成 · 04.75 s → 03.04 s', 'after');
        `);
      } else if (t < 19.292) {
        // SHOT 5A: FULL 3.042s After playback at exact 0.00 dB matched gain (crosses 1.55s seam at t=17.80s!)
        playheadVal = Math.min(3.042, t - 16.25);
        const dist = Math.abs(playheadVal - 1.55);
        const pulse = dist < 0.34 ? Math.pow(1 - dist / 0.34, 1.8) : 0;
        await evalJS(`
          window.__wtMorph.render(0, 0, 0, 0, 0, 1920, 1080);
          window.__wt.setSpliceBadge(1.0, ${pulse.toFixed(4)});
          window.__wt.setPlayhead(${playheadVal.toFixed(6)}, true);
          window.__wt.setStatus('剪后原速试听 · 同增益 0.0 dB', 'after');
        `);
      } else if (t < 20.60) {
        // SHOT 5B: Natural 1.30s acoustic tail decay hold!
        playheadVal = 3.042;
        await evalJS(`
          window.__wtMorph.render(0, 0, 0, 0, 0, 1920, 1080);
          window.__wt.setSpliceBadge(1.0, 0.0);
          window.__wt.setPlayhead(3.042, false);
        `);
      } else {
        // SHOT 6: TRUE real-PCM Waveform-to-Brand Morph (zero crossfade!)
        playheadVal = 3.042;
        const bgA = smoothstep(20.60, 21.20, t);
        const mP = evalSpeedCurve('fast_open_long_settle', clamp01((t - 20.85) / 1.15));
        const txtP = clamp01((t - 21.80) / 0.72);
        await evalJS(`
          window.__wt.setPlayhead(3.042, false);
          window.__wtMorph.render(${bgA.toFixed(4)}, ${mP.toFixed(4)}, ${txtP.toFixed(4)}, ${cam.vx.toFixed(2)}, ${cam.vy.toFixed(2)}, ${cam.vw.toFixed(2)}, ${cam.vh.toFixed(2)});
        `);
      }

      if (cur) {
        await evalJS(`window.__wt.setCursor(${cur.x.toFixed(2)}, ${cur.y.toFixed(2)}, '${cur.mode}', ${blurs.cursorBlurPx.toFixed(2)})`);
      } else {
        await evalJS('window.__wt.setCursor(null)');
      }
      await evalJS(`window.__wt.setCameraMotionBlur(${blurs.cameraBlurPx.toFixed(2)})`);
      await evalJS(`window.__stepToVTime(${vMs.toFixed(4)})`);

      // When brand morph canvas is active (t >= 20.60), capture full 1920x1080 directly (the morph canvas already maps exact cam viewport coordinates!)
      const clipRect = t >= 20.60
        ? { x: 0, y: 0, width: W, height: H, scale: 1 }
        : { x: cam.vx, y: cam.vy, width: cam.vw, height: cam.vh, scale: W / cam.vw };
      const res = await cdp.send('Page.captureScreenshot', { format: 'png', clip: clipRect });
      const outIdx = (START_FRAME === 0 && END_FRAME === TOTAL_FRAMES) ? (f + 1) : (f - START_FRAME + 1);
      fs.writeFileSync(path.join(outDir, `frame_${String(outIdx).padStart(4, '0')}.png`), Buffer.from(res.data, 'base64'));

      telemetry.push({
        f,
        t: Number(t.toFixed(4)),
        cam_speed_px_s: Number(camSpeed.toFixed(1)),
        cam_vx_px_s: Number(camVx.toFixed(1)),
        cam_scale: Number(cam.scale.toFixed(4)),
        playhead_sec: Number(playheadVal.toFixed(4)),
        segment_id: cam.segmentId,
      });

      prevCam = cam;
      prevCur = cur;
      prevSlide = slideP;
      const done = f - START_FRAME + 1;
      if (done % 180 === 0 || done === emitCount) {
        console.log(`[WaveTrim v3:${cameraPlan.plan_id}] ${done}/${emitCount} (${((Date.now() - t0) / 1000).toFixed(1)}s)`);
      }
    }
  },
});

if (telemetryOut) {
  fs.writeFileSync(telemetryOut, JSON.stringify({ plan_id: cameraPlan.plan_id, fps: FPS, frames: telemetry }, null, 2), 'utf-8');
}
console.log(`[WaveTrim v3:${cameraPlan.plan_id}] DONE (${END_FRAME - START_FRAME} frames in ${((Date.now() - t0) / 1000).toFixed(1)}s) -> ${outDir}`);
