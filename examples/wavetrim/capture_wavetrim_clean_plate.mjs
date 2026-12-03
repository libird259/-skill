#!/usr/bin/env node
/**
 * WaveTrim 60.000fps Clean-Plate Web Capture (`web_capture` shot kind, ZERO Blender).
 *
 * Driven by two editable JSON plans:
 *   1. `camera_plan` (`camera_plan_A.json` or `camera_plan_B.json`) -> evaluated by `scripts/software_camera.mjs`
 *   2. `ui_choreography` (`ui_choreography.json`) -> staggered 4-layer UI choreography:
 *        - Left waveform & 1.55s emerald target anchor stay rock-steady
 *        - Playhead anchors honestly at 1.55s on drag start (ZERO 9.55s teleport!)
 *        - Phase 1 (trigger): in-canvas Del press + amber selection pill/curtain clear FIRST
 *        - Phase 2 (hero): SOLO right waveform (led by its first cluster) glides & docks flush onto 1.55s (0 bounce)
 *        - Phase 3 (confirm): emerald seam glow & completion pill fade in ONLY AFTER dock settles
 *        - Independent motion blur budgets for camera, cursor, and sliding UI object (0 px on readable/landing beats)
 *
 * Supports optional `--camera-plan <path> --start-frame <f0> --end-frame <f1>` for fast A/B sample rendering!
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
const START_FRAME = Math.max(0, Number(arg('--start-frame', '0')));
const END_FRAME = Math.min(TOTAL_FRAMES, Number(arg('--end-frame', String(TOTAL_FRAMES))));

const camPlanPath = path.resolve(
  arg('--camera-plan') ||
  (shot.camera_plan_rel ? path.join(projectRoot, shot.camera_plan_rel) : path.join(projectRoot, 'camera_plan_B.json'))
);
const choreoPath = path.resolve(
  arg('--choreography') ||
  (shot.ui_choreography_rel ? path.join(projectRoot, shot.ui_choreography_rel) : path.join(projectRoot, 'ui_choreography.json'))
);

const cameraPlan = JSON.parse(fs.readFileSync(camPlanPath, 'utf-8'));
const choreo = JSON.parse(fs.readFileSync(choreoPath, 'utf-8'));

const { runCaptureSession, sleep } = await import(
  pathToFileURL(path.join(skillDir, 'scripts', 'capture_ui_60fps_template.mjs')).href
);
const {
  evaluateCameraAt,
  evaluateMotionBlur,
  evalSpeedCurve,
  auditCameraPlan,
  clamp01,
  lerp,
} = await import(
  pathToFileURL(path.join(skillDir, 'scripts', 'software_camera.mjs')).href
);

// Preflight audit on the editable camera plan
const camAudit = auditCameraPlan(cameraPlan, FPS, TOTAL_FRAMES);
if (!camAudit.ok) {
  throw new Error(`Camera plan audit FAILED (${camPlanPath}): ${camAudit.issues.join('; ')}`);
}
if (camAudit.warnings.length) {
  console.warn('[WaveTrim camera audit warnings]', camAudit.warnings);
}

const htmlSource = fs.readFileSync(path.join(projectRoot, 'app', 'index.html'), 'utf-8');
const W = Number(cameraPlan.canvas?.width || 1920);
const H = Number(cameraPlan.canvas?.height || 1080);
const DPR = Number(cameraPlan.canvas?.capture_dpr || 2.0);
const smoothstep = (a, b, x) => { const u = clamp01((x - a) / Math.max(1e-6, b - a)); return u * u * (3 - 2 * u); };

fs.mkdirSync(outDir, { recursive: true });
const seqHash = crypto.createHash('sha256');
const tStart = Date.now();

const AT = choreo.audio_timeline;
const L = choreo.layers;

await runCaptureSession({
  htmlSource,
  staticRoot: projectRoot,
  outRoot: outDir,
  workDir: path.dirname(outDir),
  windowSize: `${W},${H}`,
  async runShots({ cdp, evalJS, setViewport, DT }) {
    // 2.0x Retina DPR keeps waveform peaks, ruler labels, and close-up zoom razor-sharp!
    await setViewport(W, H, DPR, false);
    for (let i = 0; i < 60; i++) {
      if (await evalJS('Boolean(window.__wt && window.__wt.ready)')) break;
      await sleep(50);
    }
    if (!(await evalJS('Boolean(window.__wt && window.__wt.ready)'))) {
      throw new Error('WaveTrim failed to load sources/studio_take_raw.wav');
    }

    await evalJS('window.__initVirtualClock()');
    await evalJS('window.__stepToVTime(0)');

    const ptPause0 = await evalJS('window.__wt.secToClientPoint(1.55, 0.54)');
    const ptPause1 = await evalJS('window.__wt.secToClientPoint(3.25, 0.54)');
    const pxPerSec = (ptPause1.x - ptPause0.x) / (AT.pause_end_sec - AT.pause_start_sec);

    let cutInitiated = false;
    let prevCam = evaluateCameraAt(cameraPlan, Math.max(0, (START_FRAME - 1) / FPS));
    let prevCur = null;
    let prevSlideProgress = 0;

    // If starting mid-timeline (A/B window), ensure selection state is clean before START_FRAME
    const emitCount = END_FRAME - START_FRAME;
    for (let f = START_FRAME; f < END_FRAME; f++) {
      const t = f / FPS;
      const vMs = f * DT;
      const dtSec = 1 / FPS;

      // 1. Camera evaluation & velocity
      const cam = evaluateCameraAt(cameraPlan, t);

      // 2. Cursor evaluation (Layer 4 — independent curve & velocity!)
      let cur = null;
      if (t >= L.cursor.enter_start_sec && t < L.cursor.drag_start_sec) {
        const p = evalSpeedCurve('asym_cruise', clamp01((t - L.cursor.enter_start_sec) / (L.cursor.enter_end_sec - L.cursor.enter_start_sec)));
        cur = { x: lerp(ptPause0.x - 130, ptPause0.x, p), y: lerp(ptPause0.y + 95, ptPause0.y, p), mode: 'ibeam', dragging: false };
      } else if (t >= L.cursor.drag_start_sec && t < L.cursor.drag_end_sec) {
        // Drag handle follows input smoothly without bounce
        const p = evalSpeedCurve('asym_cruise', clamp01((t - L.cursor.drag_start_sec) / (L.cursor.drag_end_sec - L.cursor.drag_start_sec)));
        cur = { x: lerp(ptPause0.x, ptPause1.x, p), y: ptPause0.y, mode: 'ibeam', dragging: true };
      } else if (t >= L.cursor.drag_end_sec && t < L.cursor.fade_out_sec) {
        // Cursor gently parks slightly right/below handle — NEVER whips camera away to toolbar!
        const p = smoothstep(L.cursor.drag_end_sec, L.cursor.drag_end_sec + 0.30, t);
        cur = { x: lerp(ptPause1.x, ptPause1.x + 28, p), y: lerp(ptPause0.y, ptPause0.y + 42, p), mode: 'pointer', dragging: false };
      }

      const curVel = (cur && prevCur && !cur.dragging)
        ? { vx: (cur.x - prevCur.x) / dtSec, vy: (cur.y - prevCur.y) / dtSec }
        : { vx: 0, vy: 0 };

      // 3. Right waveform hero slide evaluation (Layer 2 — SOLO hero motion!)
      let slideProgress = 0;
      let uiVelPxS = 0;
      if (t >= L.right_waveform_hero.glide_start_sec && t <= L.right_waveform_hero.glide_end_sec) {
        const u = clamp01((t - L.right_waveform_hero.glide_start_sec) / (L.right_waveform_hero.glide_end_sec - L.right_waveform_hero.glide_start_sec));
        slideProgress = evalSpeedCurve(L.right_waveform_hero.curve || 'precision_dock', u);
        const dSlide = Math.max(0, slideProgress - prevSlideProgress);
        const rawVel = (dSlide * (AT.pause_end_sec - AT.pause_start_sec) * pxPerSec) / dtSec;
        // Clamp UI motion blur strictly to 0 in final 28% of dock so waveform peaks & splice seam land razor-sharp!
        uiVelPxS = u < 0.72 ? rawVel : 0;
      } else if (t > L.right_waveform_hero.glide_end_sec) {
        slideProgress = 1.0;
      }

      // 4. Separate Motion Blur budgets
      const blurs = evaluateMotionBlur(cameraPlan, prevCam, cam, dtSec, curVel, uiVelPxS);

      // 5. Drive the 4 independent UI layers on the real WaveTrim app
      const anchorAlpha = (t >= L.selection_and_anchor.anchor_reveal_start_sec && t < L.splice_confirmation.badge_fade_start_sec)
        ? smoothstep(L.selection_and_anchor.anchor_reveal_start_sec, L.selection_and_anchor.anchor_reveal_end_sec, t)
        : 0.0;

      const rightFocusAlpha = (t >= L.right_waveform_hero.focus_highlight_start_sec && t <= L.right_waveform_hero.focus_highlight_end_sec)
        ? smoothstep(L.right_waveform_hero.focus_highlight_start_sec, L.right_waveform_hero.focus_highlight_start_sec + 0.25, t)
          * (1 - smoothstep(L.right_waveform_hero.glide_end_sec - 0.06, L.right_waveform_hero.focus_highlight_end_sec, t))
        : 0.0;

      if (t < AT.before_start_sec) {
        await evalJS(`
          window.__wt.setStatus('原始录音 · 含多余停顿（04.75 s）', 'before');
          window.__wt.setPlayhead(0.0, false);
          window.__wt.setPauseHint(0);
          window.__wt.setTargetAnchor(null, 0);
          window.__wt.setRightClusterFocus(0);
          window.__wt.setDelKeyHint(0, false);
        `);
      } else if (t < AT.before_end_sec) {
        const ph = Math.min(4.75, t - AT.before_start_sec);
        const hintIn = smoothstep(1.58, 1.88, ph);
        const hintOut = 1 - smoothstep(3.30, 3.65, ph);
        const hint = ph >= 1.55 && ph <= 3.70 ? hintIn * hintOut : 0;
        await evalJS(`
          window.__wt.setStatus('剪前试听 · 04.75 s（注意中段 1.70 s 停顿）', 'before');
          window.__wt.setPlayhead(${ph.toFixed(6)}, true);
          window.__wt.setPauseHint(${hint.toFixed(4)});
          window.__wt.setTargetAnchor(null, 0);
          window.__wt.setRightClusterFocus(0);
          window.__wt.setDelKeyHint(0, false);
        `);
      } else if (t < L.cursor.drag_start_sec) {
        // Playhead settles honestly at 1.55s BEFORE drag begins (zero teleport later!)
        const ph = lerp(4.75, AT.pause_start_sec, smoothstep(5.65, 6.08, t));
        await evalJS(`
          window.__wt.setStatus('定位多余停顿 · 1.55 s – 3.25 s', 'edit');
          window.__wt.setPlayhead(${ph.toFixed(6)}, false);
          window.__wt.setPauseHint(${(1 - smoothstep(5.60, 5.95, t)).toFixed(4)});
          window.__wt.setTargetAnchor(${AT.pause_start_sec}, ${anchorAlpha.toFixed(4)});
          window.__wt.setRightClusterFocus(0);
          window.__wt.setDelKeyHint(0, false);
        `);
      } else if (t < L.cursor.drag_end_sec) {
        // Dragging right boundary 1.55s -> 3.25s while playhead & 1.55s anchor stay 100% locked!
        const p = evalSpeedCurve('asym_cruise', clamp01((t - L.cursor.drag_start_sec) / (L.cursor.drag_end_sec - L.cursor.drag_start_sec)));
        const selB = lerp(AT.pause_start_sec, AT.pause_end_sec, p);
        await evalJS(`
          window.__wt.setStatus('框选停顿区间 · ${(selB - AT.pause_start_sec).toFixed(2)} s', 'edit');
          window.__wt.setPauseHint(0);
          window.__wt.setPlayhead(${AT.pause_start_sec}, false);
          window.__wt.setTargetAnchor(${AT.pause_start_sec}, ${anchorAlpha.toFixed(4)});
          window.__wt.setSelection(${AT.pause_start_sec}, ${selB.toFixed(6)}, 1.0, 1.0);
          window.__wt.setRightClusterFocus(${rightFocusAlpha.toFixed(4)});
          window.__wt.setDelKeyHint(0, false);
        `);
      } else if (t < L.selection_and_anchor.curtain_clear_start_sec) {
        // Rock-steady Target Hold: viewer sees 1.55s anchor + 1.70s gap + highlighted right first cluster!
        const hintAlpha = smoothstep(L.selection_and_anchor.target_hold_end_sec - 0.35, L.selection_and_anchor.target_hold_end_sec - 0.12, t);
        await evalJS(`
          window.__wt.setStatus('已选多余停顿 · 1.70 s', 'edit');
          window.__wt.setPlayhead(${AT.pause_start_sec}, false);
          window.__wt.setTargetAnchor(${AT.pause_start_sec}, 1.0);
          window.__wt.setSelection(${AT.pause_start_sec}, ${AT.pause_end_sec}, 1.0, 1.0);
          window.__wt.setRightClusterFocus(${rightFocusAlpha.toFixed(4)});
          window.__wt.setDelKeyHint(${hintAlpha.toFixed(4)}, false);
        `);
      } else if (t < L.right_waveform_hero.glide_start_sec) {
        // PHASE 1 (Staggered Trigger): Del key presses -> selection pill & amber curtain clear BEFORE right waveform launches!
        const clearP = smoothstep(L.selection_and_anchor.curtain_clear_start_sec, L.selection_and_anchor.curtain_clear_end_sec, t);
        const pressed = t >= L.selection_and_anchor.del_key_press_sec && t <= L.selection_and_anchor.del_key_release_sec;
        const delAlpha = 1 - smoothstep(L.selection_and_anchor.del_key_press_sec + 0.08, L.right_waveform_hero.glide_start_sec, t);
        await evalJS(`
          window.__wt.setStatus('执行波纹剪除 · Del', 'edit');
          window.__wt.setPlayhead(${AT.pause_start_sec}, false);
          window.__wt.setTargetAnchor(${AT.pause_start_sec}, 1.0);
          window.__wt.setSelection(${AT.pause_start_sec}, ${AT.pause_end_sec}, ${(1 - clearP * 0.92).toFixed(4)}, ${(1 - Math.min(1, clearP * 1.4)).toFixed(4)});
          window.__wt.setRightClusterFocus(${rightFocusAlpha.toFixed(4)});
          window.__wt.setDelKeyHint(${delAlpha.toFixed(4)}, ${pressed});
        `);
      } else if (t < L.splice_confirmation.dock_settle_sec + 0.001) {
        // PHASE 2 (SOLO HERO MOTION): ONLY right waveform glides smoothly & docks flush onto 1.55s!
        if (!cutInitiated) {
          cutInitiated = true;
          // Ensure selection exists even when starting mid-timeline
          await evalJS(`
            window.__wt.setSelection(${AT.pause_start_sec}, ${AT.pause_end_sec}, 0, 0);
            window.__wt.beginChoreographedCut();
            window.__wt.setDelKeyHint(0, false);
          `);
        }
        await evalJS(`
          window.__wt.setStatus('右侧波形靠拢拼合 · 1.55 s', 'edit');
          window.__wt.setPlayhead(${AT.pause_start_sec}, false);
          window.__wt.setTargetAnchor(${AT.pause_start_sec}, 1.0);
          window.__wt.setRightClusterFocus(${rightFocusAlpha.toFixed(4)});
          window.__wt.setRippleSlideProgress(${slideProgress.toFixed(6)}, ${blurs.uiObjectBlurPx.toFixed(2)});
        `);
      } else if (t < L.splice_confirmation.rewind_start_sec) {
        // PHASE 3 (CONFIRMATION AFTER DOCK): waveform is 100% settled -> emerald glow & badge fade in!
        if (!cutInitiated) {
          cutInitiated = true;
          await evalJS(`window.__wt.setSelection(${AT.pause_start_sec}, ${AT.pause_end_sec}, 0, 0); window.__wt.beginChoreographedCut();`);
        }
        const badgeA = smoothstep(L.splice_confirmation.badge_fade_start_sec, L.splice_confirmation.badge_fade_end_sec, t);
        const dockPulse = t >= L.splice_confirmation.badge_fade_start_sec
          ? Math.sin(clamp01((t - L.splice_confirmation.badge_fade_start_sec) / 0.42) * Math.PI) * 0.95
          : 0.0;
        await evalJS(`
          window.__wt.setRippleSlideProgress(1.0, 0.0);
          window.__wt.setRightClusterFocus(${rightFocusAlpha.toFixed(4)});
          window.__wt.setTargetAnchor(null, 0);
          window.__wt.setPlayhead(${AT.pause_start_sec}, false);
          window.__wt.setSpliceBadge(${badgeA.toFixed(4)}, ${dockPulse.toFixed(4)});
          window.__wt.setStatus('波纹剪除完成 · 04.75 s → 03.04 s', 'after');
        `);
      } else if (t < AT.after_start_sec) {
        // Playhead smoothly glides 1.55s -> 0.00s preparing for After playback
        const ph = lerp(AT.pause_start_sec, 0.0, smoothstep(L.splice_confirmation.rewind_start_sec, L.splice_confirmation.rewind_end_sec, t));
        await evalJS(`
          window.__wt.setRippleSlideProgress(1.0, 0.0);
          window.__wt.setRightClusterFocus(0);
          window.__wt.setTargetAnchor(null, 0);
          window.__wt.setSpliceBadge(1.0, 0.0);
          window.__wt.setPlayhead(${ph.toFixed(6)}, false);
          window.__wt.setStatus('剪后对比 · 同增益 0.0 dB（即将回放）', 'after');
        `);
      } else if (t < AT.after_end_sec) {
        // Real After playback at linear audio clock crossing the 1.55s seam!
        const ph = Math.min(3.042, t - AT.after_start_sec);
        const distSplice = Math.abs(ph - AT.pause_start_sec);
        const pulse = distSplice < 0.34 ? Math.pow(1 - distSplice / 0.34, 1.8) : 0;
        await evalJS(`
          window.__wt.setSpliceBadge(1.0, ${pulse.toFixed(4)});
          window.__wt.setPlayhead(${ph.toFixed(6)}, true);
          window.__wt.setStatus('剪后回放 · 越过 1.55 s 剪点，节奏紧扣', 'after');
        `);
      } else {
        await evalJS(`
          window.__wt.setSpliceBadge(1.0, 0.0);
          window.__wt.setPlayhead(3.042, false);
          window.__wt.setStatus('剪辑完成 · 04.75 s → 03.04 s · 同增益 0.0 dB', 'after');
        `);
      }

      // Apply independent cursor & camera motion blur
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
      const buf = Buffer.from(res.data, 'base64');
      const outIdx = (START_FRAME === 0 && END_FRAME === TOTAL_FRAMES) ? (f + 1) : (f - START_FRAME + 1);
      fs.writeFileSync(path.join(outDir, `frame_${String(outIdx).padStart(4, '0')}.png`), buf);
      seqHash.update(buf);

      prevCam = cam;
      prevCur = cur;
      prevSlideProgress = slideProgress;

      const done = f - START_FRAME + 1;
      if (done % 180 === 0 || done === emitCount) {
        console.log(`[WaveTrim web_capture:${cameraPlan.plan_id}] ${done}/${emitCount} (${((Date.now() - tStart) / 1000).toFixed(1)}s)`);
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
  choreography_path: path.relative(projectRoot, choreoPath).replace(/\\/g, '/'),
  cache_key: cacheKey,
  width: W,
  height: H,
  dpr: DPR,
  fps: FPS,
  start_frame: START_FRAME,
  end_frame: END_FRAME,
  frame_count: END_FRAME - START_FRAME,
  sequence_sha256: seqHash.digest('hex'),
  elapsed_sec: Number(((Date.now() - tStart) / 1000).toFixed(2)),
};
fs.writeFileSync(path.join(outDir, 'capture_manifest.json'), JSON.stringify(manifest, null, 2), 'utf-8');
console.log(`[WaveTrim web_capture:${cameraPlan.plan_id}] DONE (${manifest.frame_count} frames in ${manifest.elapsed_sec}s) -> ${outDir}`);
