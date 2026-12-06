#!/usr/bin/env node
/**
 * PitchLock Guitar Tuner 6.00s (360 frames @ 60.000fps) Clean-Plate Web Capture (`web_capture`, ZERO Blender).
 * Captures `app/index.html` + `app/style.css` at 2.0x Retina DPR while CDP outputs exact 1920x1080 PNG frames.
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { pathToFileURL } from 'node:url';

function arg(flag, fb = null) {
  const i = process.argv.indexOf(flag);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fb;
}

const planPath = path.resolve(arg('--plan'));
const shotId = arg('--shot', 'tuner_canvas');
const outDir = path.resolve(arg('--out'));
const skillDir = path.resolve(arg('--skill-dir'));
const cacheKey = arg('--cache-key', 'manual');

const plan = JSON.parse(fs.readFileSync(planPath, 'utf-8'));
const projectRoot = path.resolve(plan.project_root);
const shot = plan.shots.find(s => s.id === shotId);
if (!shot) throw new Error(`Shot '${shotId}' not found`);
const TOTAL_FRAMES = Number(shot.duration_frames);
const FPS = Number(plan.fps);
const W = Number(plan.resolution[0] || 1920);
const H = Number(plan.resolution[1] || 1080);

const camPlanPath = path.resolve(
  arg('--camera-plan') ||
  (shot.camera_plan_rel ? path.join(projectRoot, shot.camera_plan_rel) : path.join(projectRoot, 'camera_plan.json'))
);
const cameraPlan = JSON.parse(fs.readFileSync(camPlanPath, 'utf-8'));
const DPR = Number(cameraPlan.canvas?.capture_dpr || 2.0);

const { runCaptureSession, sleep } = await import(
  pathToFileURL(path.join(skillDir, 'scripts', 'capture_ui_60fps_template.mjs')).href
);
const { evaluateCameraAt, evaluateCameraParallax, auditCameraPlan } = await import(
  pathToFileURL(path.join(skillDir, 'scripts', 'software_camera.mjs')).href
);

const camAudit = auditCameraPlan(cameraPlan, FPS, TOTAL_FRAMES);
if (!camAudit.ok) throw new Error(`Camera plan audit failed: ${camAudit.issues.join('; ')}`);

const htmlSource = fs.readFileSync(path.join(projectRoot, 'app', 'index.html'), 'utf-8');
const trackDoc = JSON.parse(fs.readFileSync(path.join(projectRoot, 'sources', 'tuner_pitch_track.json'), 'utf-8'));
const pitchFrames = trackDoc.frames || [];
if (pitchFrames.length < TOTAL_FRAMES) {
  throw new Error(`tuner_pitch_track.json has ${pitchFrames.length} frames, expected >= ${TOTAL_FRAMES}`);
}

fs.mkdirSync(outDir, { recursive: true });
const seqHash = crypto.createHash('sha256');
const tStart = Date.now();

await runCaptureSession({
  htmlSource,
  staticRoot: projectRoot,
  outRoot: outDir,
  workDir: path.dirname(outDir),
  windowSize: `${W},${H}`,
  async runShots({ cdp, evalJS, setViewport, DT }) {
    await setViewport(W, H, DPR, false);
    for (let i = 0; i < 60; i++) {
      if (await evalJS('Boolean(window.__tuner && window.__tuner.ready)')) break;
      await sleep(50);
    }
    if (!(await evalJS('Boolean(window.__tuner && window.__tuner.ready)'))) {
      throw new Error('PitchLock tuner UI did not finish loading pitch track');
    }

    await evalJS('window.__initVirtualClock()');
    await evalJS('window.__stepToVTime(0)');

    for (let f = 0; f < TOTAL_FRAMES; f++) {
      const t = f / FPS;
      const vMs = f * DT;
      const camPrev = evaluateCameraAt(cameraPlan, Math.max(0, t - 1 / FPS));
      const cam = evaluateCameraAt(cameraPlan, t);
      const px = evaluateCameraParallax(camPrev, cam, 1 / FPS);

      let tiltX = 0, tiltY = 0, dockLagY = 0, bgShiftY = 0, sheenAlpha = 0, sweepPct = 50;
      if (t > 0.90 && t < 1.55) {
        const u2 = (t - 0.90) / 0.65;
        const env = Math.pow(Math.sin(Math.PI * u2), 1.25);
        tiltX = 2.6 * env;
        tiltY = -1.6 * env;
        dockLagY = 20 * env;
        bgShiftY = -10 * env;
        sheenAlpha = env;
        sweepPct = 10 + 85 * u2;
      } else if (t > 3.75 && t < 4.40) {
        const u3 = (t - 3.75) / 0.65;
        const env = Math.pow(Math.sin(Math.PI * u3), 1.25);
        tiltX = 4.2 * env;
        tiltY = 1.2 * env;
        dockLagY = 28 * env;
        bgShiftY = -14 * env;
        sheenAlpha = env;
        sweepPct = 5 + 95 * u3;
      }
      const depth = { tiltX, tiltY, dockLagY, bgShiftY, sheenAlpha, sweepPct };
      await evalJS(`window.__tuner.setFrameIndex(${f}); window.__tuner.setCameraParallax && window.__tuner.setCameraParallax(${JSON.stringify(px)}); window.__tuner.setDepth25D && window.__tuner.setDepth25D(${JSON.stringify(depth)});`);
      await evalJS(`window.__stepToVTime(${vMs.toFixed(4)})`);

      const clipRect = { x: cam.vx, y: cam.vy, width: cam.vw, height: cam.vh, scale: (W / cam.vw) / DPR };
      const res = await cdp.send('Page.captureScreenshot', { format: 'png', clip: clipRect });
      const buf = Buffer.from(res.data, 'base64');
      fs.writeFileSync(path.join(outDir, `frame_${String(f + 1).padStart(4, '0')}.png`), buf);
      seqHash.update(buf);

      if ((f + 1) % 120 === 0 || f === TOTAL_FRAMES - 1) {
        console.log(`[PitchLock 6s clean-plate] ${f + 1}/${TOTAL_FRAMES} (${((Date.now() - tStart) / 1000).toFixed(1)}s)`);
      }
    }
  },
});

const manifest = {
  shot_id: shotId,
  shot_kind: 'web_capture',
  clock_mode: 'virtual_60hz',
  camera_plan_id: cameraPlan.plan_id,
  camera_plan_path: path.relative(projectRoot, camPlanPath).replace(/\\/g, '/'),
  camera_audit: camAudit,
  cache_key: cacheKey,
  width: W,
  height: H,
  dpr: DPR,
  fps: FPS,
  frame_count: TOTAL_FRAMES,
  sequence_sha256: seqHash.digest('hex'),
  elapsed_sec: Number(((Date.now() - tStart) / 1000).toFixed(2)),
};
fs.writeFileSync(path.join(outDir, 'capture_manifest.json'), JSON.stringify(manifest, null, 2), 'utf-8');
console.log(`[PitchLock 6s clean-plate] DONE (${TOTAL_FRAMES} frames @ ${W}x${H} in ${manifest.elapsed_sec}s) -> ${outDir}`);
