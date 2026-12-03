#!/usr/bin/env node
/**
 * WaveTrim v2 — 9.50s (570 frames @ 60fps) 4-Shot Dynamic Animatic Capture (ZERO Blender).
 *
 * Shot 1 (0.00-3.25s): Dark macro lateral travel (3.10x) into real 1.70s silence (zero UI chrome)
 * Shot 2 (3.25-4.75s): Pull-back reveal into daylight WaveTrim workspace + amber drag selection
 * Shot 3 (4.75-7.95s): Push-in & locked close-up -> approved 0.50s staggered splice + matched-gain playback across 1.55s seam
 * Shot 4 (7.95-9.50s): Real tightened waveform smoothly condenses into the WaveTrim brand emblem + "剪掉多余的停顿。"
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
const camPlanPath = path.resolve(arg('--camera-plan', path.join(projectRoot, 'animatic_v2_camera_plan.json')));

const cameraPlan = JSON.parse(fs.readFileSync(camPlanPath, 'utf-8'));
const { runCaptureSession, sleep } = await import(
  pathToFileURL(path.join(skillDir, 'scripts', 'capture_ui_60fps_template.mjs')).href
);
const { evaluateCameraAt, evaluateMotionBlur, evalSpeedCurve, auditCameraPlan, clamp01, lerp } = await import(
  pathToFileURL(path.join(skillDir, 'scripts', 'software_camera.mjs')).href
);

const FPS = 60;
const TOTAL_FRAMES = 570; // 9.50s
const W = 1920, H = 1080;
const DPR = Number(cameraPlan.canvas?.capture_dpr || 2.5);
const smoothstep = (a, b, x) => { const u = clamp01((x - a) / Math.max(1e-6, b - a)); return u * u * (3 - 2 * u); };

const audit = auditCameraPlan(cameraPlan, FPS, TOTAL_FRAMES);
if (!audit.ok) throw new Error(`Animatic camera audit failed: ${audit.issues.join('; ')}`);

// Inject a lightweight Waveform-to-Brand endcard overlay layer directly into the real WaveTrim page for Shot 4 (7.95-9.50s)
let htmlSource = fs.readFileSync(path.join(projectRoot, 'app', 'index.html'), 'utf-8');
const brandOverlaySnippet = `
<div id="brand-endcard" style="position:fixed;inset:0;z-index:10000;pointer-events:none;opacity:0;display:flex;align-items:center;justify-content:center;background:radial-gradient(ellipse 75% 70% at 50% 45%, #ffffff 0%, #f1f5f9 62%, #e2e8f0 100%);">
  <div id="brand-lockup" style="display:flex;flex-direction:column;align-items:center;text-align:center;transform:translateY(18px);">
    <div style="display:flex;align-items:center;gap:28px;">
      <div id="brand-wave-emblem" style="width:118px;height:86px;border-radius:22px;background:linear-gradient(135deg,#0f172a 0%,#132531 100%);border:2px solid rgba(45,212,191,0.45);box-shadow:0 18px 42px rgba(15,23,42,0.18), inset 0 1px 0 rgba(255,255,255,0.08);display:flex;align-items:center;justify-content:center;padding:12px;">
        <svg viewBox="0 0 92 56" width="92" height="56" fill="none">
          <path d="M4 28 L12 10 L20 44 L28 16 L36 38 L44 22 L46 28 L52 6 L60 48 L68 14 L76 42 L84 20 L88 28" stroke="#2dd4bf" stroke-width="5.2" stroke-linecap="round" stroke-linejoin="round"/>
          <line x1="46" y1="6" x2="46" y2="50" stroke="#10b981" stroke-width="2.6" stroke-dasharray="4 4"/>
        </svg>
      </div>
      <div style="font-size:108px;font-weight:900;letter-spacing:-0.035em;color:#0f172a;line-height:1;">WaveTrim</div>
    </div>
    <div style="margin-top:34px;font-size:48px;font-weight:800;letter-spacing:-0.015em;color:#0f766e;">剪掉多余的停顿。</div>
    <div style="margin-top:26px;padding:10px 26px;border-radius:999px;background:rgba(15,23,42,0.06);border:1px solid rgba(15,23,42,0.08);font-size:22px;font-weight:700;color:#475569;font-family:Consolas,'Microsoft YaHei UI',sans-serif;letter-spacing:0.01em;">已剪除 1.70 s · 前后同增益 0.0 dB</div>
  </div>
</div>
<script>
window.__wtBrand = {
  setPhase(p) {
    const el = document.getElementById('brand-endcard');
    const lk = document.getElementById('brand-lockup');
    const em = document.getElementById('brand-wave-emblem');
    if (p <= 0.001) { el.style.opacity = '0'; return; }
    el.style.opacity = String(Math.min(1, p * 1.45));
    const settle = 1 - Math.pow(1 - Math.min(1, p), 3);
    lk.style.transform = 'translateY(' + ((1 - settle) * 26).toFixed(2) + 'px) scale(' + (0.94 + 0.06 * settle).toFixed(4) + ')';
    em.style.transform = 'scaleX(' + (1.65 - 0.65 * settle).toFixed(4) + ')';
  }
};
</script>
</body>`;
htmlSource = htmlSource.replace('</body>', brandOverlaySnippet);

fs.mkdirSync(outDir, { recursive: true });
const t0 = Date.now();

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
    let prevCam = evaluateCameraAt(cameraPlan, 0);
    let prevCur = null;
    let prevSlide = 0;

    for (let f = 0; f < TOTAL_FRAMES; f++) {
      const t = f / FPS;
      const vMs = f * DT;
      const dtSec = 1 / FPS;
      const cam = evaluateCameraAt(cameraPlan, t);

      // Cursor (Layer 4)
      let cur = null;
      if (t >= 3.65 && t < 3.85) {
        const p = evalSpeedCurve('asym_cruise', clamp01((t - 3.65) / 0.20));
        cur = { x: lerp(ptPause0.x - 110, ptPause0.x, p), y: lerp(ptPause0.y + 80, ptPause0.y, p), mode: 'ibeam', dragging: false };
      } else if (t >= 3.85 && t < 4.65) {
        const p = evalSpeedCurve('asym_cruise', clamp01((t - 3.85) / 0.80));
        cur = { x: lerp(ptPause0.x, ptPause1.x, p), y: ptPause0.y, mode: 'ibeam', dragging: true };
      } else if (t >= 4.65 && t < 5.30) {
        const p = smoothstep(4.65, 4.95, t);
        cur = { x: lerp(ptPause1.x, ptPause1.x + 28, p), y: lerp(ptPause0.y, ptPause0.y + 42, p), mode: 'pointer', dragging: false };
      }

      const curVel = (cur && prevCur && !cur.dragging)
        ? { vx: (cur.x - prevCur.x) / dtSec, vy: (cur.y - prevCur.y) / dtSec }
        : { vx: 0, vy: 0 };

      // Approved 0.50s right-waveform solo glide (5.33s..5.83s, 30 frames!)
      let slideP = 0;
      let uiVelPxS = 0;
      if (t >= 5.33 && t <= 5.83) {
        const u = clamp01((t - 5.33) / 0.50);
        slideP = evalSpeedCurve('precision_dock', u);
        const rawVel = (Math.max(0, slideP - prevSlide) * 1.70 * pxPerSec) / dtSec;
        uiVelPxS = u < 0.72 ? rawVel : 0;
      } else if (t > 5.83) {
        slideP = 1.0;
      }

      const blurs = evaluateMotionBlur(cameraPlan, prevCam, cam, dtSec, curVel, uiVelPxS);

      if (t < 3.25) {
        // SHOT 1: Macro lateral travel into silence (audio plays raw[0.45s..3.70s] at exact 1.0x!)
        const ph = 0.45 + t;
        await evalJS(`
          window.__wtBrand.setPhase(0);
          window.__wt.setStatus('原始录音 · 聆听中段停顿', 'before');
          window.__wt.setPlayhead(${ph.toFixed(6)}, true);
          window.__wt.setPauseHint(0);
          window.__wt.setTargetAnchor(null, 0);
          window.__wt.setRightClusterFocus(0);
          window.__wt.setDelKeyHint(0, false);
        `);
      } else if (t < 3.85) {
        // SHOT 2A: Pull-back reveal into daylight WaveTrim workspace
        const ph = lerp(3.70, 1.55, smoothstep(3.30, 3.78, t));
        const ancA = smoothstep(3.60, 3.82, t);
        await evalJS(`
          window.__wtBrand.setPhase(0);
          window.__wt.setStatus('定位多余停顿 · 1.55 s – 3.25 s', 'edit');
          window.__wt.setPlayhead(${ph.toFixed(6)}, false);
          window.__wt.setTargetAnchor(1.55, ${ancA.toFixed(4)});
          window.__wt.setRightClusterFocus(0);
          window.__wt.setDelKeyHint(0, false);
        `);
      } else if (t < 4.65) {
        // SHOT 2B: Real amber drag selection inside full daylight workspace
        const p = evalSpeedCurve('asym_cruise', clamp01((t - 3.85) / 0.80));
        const selB = lerp(1.55, 3.25, p);
        const rf = smoothstep(4.35, 4.65, t);
        await evalJS(`
          window.__wtBrand.setPhase(0);
          window.__wt.setStatus('框选多余停顿 · ${(selB - 1.55).toFixed(2)} s', 'edit');
          window.__wt.setPlayhead(1.55, false);
          window.__wt.setTargetAnchor(1.55, 1.0);
          window.__wt.setSelection(1.55, ${selB.toFixed(6)}, 1.0, 1.0);
          window.__wt.setRightClusterFocus(${rf.toFixed(4)});
          window.__wt.setDelKeyHint(0, false);
        `);
      } else if (t < 5.15) {
        // SHOT 3A: Push-in into locked splice framing (arrives at 0 px/s BEFORE delete!)
        const delA = smoothstep(4.85, 5.10, t);
        await evalJS(`
          window.__wtBrand.setPhase(0);
          window.__wt.setStatus('已选多余停顿 · 1.70 s', 'edit');
          window.__wt.setPlayhead(1.55, false);
          window.__wt.setTargetAnchor(1.55, 1.0);
          window.__wt.setSelection(1.55, 3.25, 1.0, 1.0);
          window.__wt.setRightClusterFocus(1.0);
          window.__wt.setDelKeyHint(${delA.toFixed(4)}, false);
        `);
      } else if (t < 5.33) {
        // SHOT 3B (Phase 1): Locked close-up -> Del presses & amber clears FIRST!
        const clr = smoothstep(5.15, 5.33, t);
        const pressed = t >= 5.16 && t <= 5.30;
        const delA = 1 - smoothstep(5.22, 5.33, t);
        await evalJS(`
          window.__wtBrand.setPhase(0);
          window.__wt.setStatus('执行波纹剪除 · Del', 'edit');
          window.__wt.setPlayhead(1.55, false);
          window.__wt.setTargetAnchor(1.55, 1.0);
          window.__wt.setSelection(1.55, 3.25, ${(1 - clr * 0.92).toFixed(4)}, ${(1 - Math.min(1, clr * 1.4)).toFixed(4)});
          window.__wt.setRightClusterFocus(1.0);
          window.__wt.setDelKeyHint(${delA.toFixed(4)}, ${pressed});
        `);
      } else if (t < 5.83 + 0.001) {
        // SHOT 3C (Phase 2): Approved 0.50s SOLO right-waveform glide & zero-bounce dock!
        if (!cutInitiated) {
          cutInitiated = true;
          await evalJS(`
            window.__wt.setSelection(1.55, 3.25, 0, 0);
            window.__wt.beginChoreographedCut();
            window.__wt.setDelKeyHint(0, false);
          `);
        }
        const rf = 1 - smoothstep(5.76, 5.83, t);
        await evalJS(`
          window.__wtBrand.setPhase(0);
          window.__wt.setPlayhead(1.55, false);
          window.__wt.setTargetAnchor(1.55, 1.0);
          window.__wt.setRightClusterFocus(${rf.toFixed(4)});
          window.__wt.setRippleSlideProgress(${slideP.toFixed(6)}, ${blurs.uiObjectBlurPx.toFixed(2)});
        `);
      } else if (t < 6.22) {
        // SHOT 3D (Phase 3): Confirmation badge appears ONLY AFTER dock + quick rewind to 0.80s (stays inside close-up!)
        const badgeA = smoothstep(5.88, 6.08, t);
        const dockPulse = t >= 5.88 ? Math.sin(clamp01((t - 5.88) / 0.32) * Math.PI) * 0.90 : 0;
        const ph = lerp(1.55, 0.80, smoothstep(5.98, 6.20, t));
        await evalJS(`
          window.__wtBrand.setPhase(0);
          window.__wt.setRippleSlideProgress(1.0, 0.0);
          window.__wt.setRightClusterFocus(0);
          window.__wt.setTargetAnchor(null, 0);
          window.__wt.setPlayhead(${ph.toFixed(6)}, false);
          window.__wt.setSpliceBadge(${badgeA.toFixed(4)}, ${dockPulse.toFixed(4)});
        `);
      } else if (t < 7.95) {
        // SHOT 3E: Real matched-gain 0.0 dB After playback (cut[0.80s..2.53s], crosses 1.55s seam at t=6.97s!)
        const ph = Math.min(3.042, 0.80 + (t - 6.22));
        const dist = Math.abs(ph - 1.55);
        const pulse = dist < 0.30 ? Math.pow(1 - dist / 0.30, 1.8) : 0;
        await evalJS(`
          window.__wtBrand.setPhase(0);
          window.__wt.setSpliceBadge(1.0, ${pulse.toFixed(4)});
          window.__wt.setPlayhead(${ph.toFixed(6)}, true);
        `);
      } else {
        // SHOT 4: Smooth condensation from tightened waveform into minimalist WaveTrim Brand Endcard!
        const bp = smoothstep(7.95, 8.60, t);
        await evalJS(`
          window.__wt.setPlayhead(2.53, false);
          window.__wtBrand.setPhase(${bp.toFixed(4)});
        `);
      }

      if (cur) {
        await evalJS(`window.__wt.setCursor(${cur.x.toFixed(2)}, ${cur.y.toFixed(2)}, '${cur.mode}', ${blurs.cursorBlurPx.toFixed(2)})`);
      } else {
        await evalJS('window.__wt.setCursor(null)');
      }
      await evalJS(`window.__wt.setCameraMotionBlur(${blurs.cameraBlurPx.toFixed(2)})`);
      await evalJS(`window.__stepToVTime(${vMs.toFixed(4)})`);

      const res = await cdp.send('Page.captureScreenshot', {
        format: 'png',
        clip: { x: cam.vx, y: cam.vy, width: cam.vw, height: cam.vh, scale: W / cam.vw },
      });
      fs.writeFileSync(path.join(outDir, `frame_${String(f + 1).padStart(4, '0')}.png`), Buffer.from(res.data, 'base64'));

      prevCam = cam;
      prevCur = cur;
      prevSlide = slideP;
      if ((f + 1) % 150 === 0 || f === TOTAL_FRAMES - 1) {
        console.log(`[WaveTrim v2 animatic] ${f + 1}/${TOTAL_FRAMES} (${((Date.now() - t0) / 1000).toFixed(1)}s)`);
      }
    }
  },
});
console.log(`[WaveTrim v2 animatic] DONE (${TOTAL_FRAMES} frames in ${((Date.now() - t0) / 1000).toFixed(1)}s) -> ${outDir}`);
