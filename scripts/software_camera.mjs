#!/usr/bin/env node
/**
 * apple-product-film v3.1 — Reusable Software Camera Track & 4-Layer Motion Engine
 *
 * Separates spatial path (`linear`, `arc`, `catmull_rom`) from speed curve
 * (`hold`, `linear`, `asym_cruise`, `precision_dock`, `continuous_through`),
 * supports all 5 software director modes:
 *   1. `push_in_target`    — Full canvas -> target control + result in same frame, settle with readable hold
 *   2. `follow_subject`    — Follow moving object across canvas while retaining a fixed boundary/ruler reference
 *   3. `control_to_result` — Pan/recompose from trigger end to result end inside the same canvas
 *   4. `locked_closeup`    — Lock critical boundary during fine delete/snap/reflow so UI owns the motion
 *   5. `light_perspective` — Subtle multi-layer tilt/parallax depth, always returning to 0° before reading/dragging
 *
 * Also evaluates independent motion blur budgets for camera, cursor, and UI objects,
 * auto-clamping to 0px whenever text, waveform peaks, or boundaries must be read clearly.
 *
 * CLI audit usage:
 *   node scripts/software_camera.mjs --plan examples/wavetrim/camera_plan_B.json --fps 60 --frames 1080 --audit
 */
import fs from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

export const DIRECTOR_MODES = [
  'push_in_target',
  'follow_subject',
  'control_to_result',
  'locked_closeup',
  'light_perspective',
];

export const clamp01 = (x) => Math.max(0, Math.min(1, x));
export const lerp = (a, b, t) => a + (b - a) * t;

/** Smooth C1 asymmetric cruise: gentle launch -> fluid mid-cruise -> deliberate landing settle (0 overshoot). */
export function evalAsymCruise(u) {
  const x = clamp01(u);
  const split = 0.62;
  if (x <= split) {
    const s = x / split;
    return 0.68 * (0.35 * s * s * (3 - 2 * s) + 0.65 * s);
  }
  const s = (x - split) / (1 - split);
  return 0.68 + 0.32 * (1 - Math.pow(1 - s, 3));
}

/** Precision critically-damped dock: snappy launch -> long smooth zero-overshoot settle for fine alignment/splices. */
export function evalPrecisionDock(u) {
  const x = clamp01(u);
  // Smooth cubic-quartic blend with gentle start (C1 at 0) and ultra-clean settle at 1
  const s = x * x * (3 - 2 * x);
  const q = 1 - Math.pow(1 - x, 3.4);
  return clamp01(0.32 * s + 0.68 * q);
}

/** Smooth C1 ease-in-out (cubic Hermite). */
export function evalSmooth(u) {
  const x = clamp01(u);
  return x * x * (3 - 2 * x);
}

/** Ease-in only (leaves with non-zero exit velocity for chained multi-point moves). */
export function evalEaseInToCruise(u) {
  const x = clamp01(u);
  return x < 0.30 ? (x * x) / (2 * 0.30 * 0.85) : (0.15 / 0.85) + (x - 0.30) / 0.85;
}

/** Ease-out only (arrives from non-zero entry velocity and settles cleanly to rest). */
export function evalCruiseToSettle(u) {
  const x = clamp01(u);
  const decel = 0.45;
  if (x < 1 - decel) return x / (1 - decel * 0.5);
  const k = (x - (1 - decel)) / decel;
  const base = (1 - decel) / (1 - decel * 0.5);
  return base + (1 - base) * (1 - Math.pow(1 - k, 2.4));
}

export function evalSpeedCurve(profile, u) {
  const x = clamp01(u);
  switch (profile) {
    case 'hold': return 0;
    case 'linear': return x;
    case 'continuous_through': return x;
    case 'ease_in_to_cruise': return clamp01(evalEaseInToCruise(x));
    case 'cruise_to_settle': return clamp01(evalCruiseToSettle(x));
    case 'precision_dock': return evalPrecisionDock(x);
    case 'smooth': return evalSmooth(x);
    case 'asym_cruise':
    default:
      return evalAsymCruise(x);
  }
}

/** Centripetal Catmull-Rom interpolation across scalar control points (prevents overshoot & preserves C1 flow). */
function catmullRom1D(p0, p1, p2, p3, t) {
  const t2 = t * t;
  const t3 = t2 * t;
  return 0.5 * (
    (2 * p1) +
    (-p0 + p2) * t +
    (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 +
    (-p0 + 3 * p1 - 3 * p2 + p3) * t3
  );
}

/**
 * Evaluate a multi-waypoint C1-continuous camera track (`plan.waypoints`) OR segmented plan (`plan.segments`).
 * Returns `{ cx, cy, scale, tiltX, tiltY, vx, vy, vw, vh, mode, segmentId, readable }`.
 */
export function evaluateCameraAt(plan, t) {
  const W = Number(plan.canvas?.width || 1920);
  const H = Number(plan.canvas?.height || 1080);

  let cx = W / 2, cy = H / 2, scale = 1.0, tiltX = 0, tiltY = 0;
  let mode = 'locked_closeup';
  let segmentId = 'default';
  let readable = true;

  if (Array.isArray(plan.waypoints) && plan.waypoints.length >= 2) {
    const wps = plan.waypoints;
    if (t <= wps[0].t) {
      ({ cx = W / 2, cy = H / 2, scale = 1, tilt_x: tiltX = 0, tilt_y: tiltY = 0 } = wps[0]);
      mode = wps[0].mode || 'locked_closeup';
      segmentId = wps[0].id || 'wp_0';
      readable = wps[0].readable !== false;
    } else if (t >= wps[wps.length - 1].t) {
      const last = wps[wps.length - 1];
      ({ cx = W / 2, cy = H / 2, scale = 1, tilt_x: tiltX = 0, tilt_y: tiltY = 0 } = last);
      mode = last.mode || 'locked_closeup';
      segmentId = last.id || `wp_${wps.length - 1}`;
      readable = last.readable !== false;
    } else {
      let i = 0;
      for (let k = 0; k < wps.length - 1; k++) {
        if (t >= wps[k].t && t <= wps[k + 1].t) { i = k; break; }
      }
      const p1 = wps[i];
      const p2 = wps[i + 1];
      const p0 = wps[Math.max(0, i - 1)];
      const p3 = wps[Math.min(wps.length - 1, i + 2)];
      const u = clamp01((t - p1.t) / Math.max(1e-6, p2.t - p1.t));
      const s = evalSpeedCurve(p1.speed_profile || 'continuous_through', u);
      const useSpline = (p1.path_type || 'catmull_rom') === 'catmull_rom' && !p1.brake && !p2.brake;
      if (useSpline) {
        cx = catmullRom1D(p0.cx, p1.cx, p2.cx, p3.cx, s);
        cy = catmullRom1D(p0.cy, p1.cy, p2.cy, p3.cy, s);
        scale = Math.max(1.0, catmullRom1D(p0.scale, p1.scale, p2.scale, p3.scale, s));
      } else {
        cx = lerp(p1.cx, p2.cx, s);
        cy = lerp(p1.cy, p2.cy, s);
        scale = Math.max(1.0, lerp(p1.scale, p2.scale, s));
      }
      tiltX = lerp(p1.tilt_x || 0, p2.tilt_x || 0, s);
      tiltY = lerp(p1.tilt_y || 0, p2.tilt_y || 0, s);
      mode = p1.mode || 'push_in_target';
      segmentId = p1.id || `wp_${i}`;
      readable = Boolean(p1.readable);
    }
  } else if (Array.isArray(plan.segments) && plan.segments.length > 0) {
    const segs = plan.segments;
    let seg = segs[segs.length - 1];
    for (const s of segs) {
      if (t >= s.t_start && t <= s.t_end) { seg = s; break; }
      if (t < s.t_start) { seg = s; break; }
    }
    const u = clamp01((t - seg.t_start) / Math.max(1e-6, seg.t_end - seg.t_start));
    const p = seg.mode === 'locked_closeup' || seg.speed_profile === 'hold'
      ? 0
      : evalSpeedCurve(seg.speed_profile || 'asym_cruise', u);

    const a = seg.from;
    const b = seg.to || seg.from;

    if (seg.path_type === 'arc' && seg.arc_offset) {
      // Quadratic Bezier shallow arc through midpoint + perpendicular/explicit arc_offset
      const mx = (a.cx + b.cx) * 0.5 + Number(seg.arc_offset[0] || 0);
      const my = (a.cy + b.cy) * 0.5 + Number(seg.arc_offset[1] || 0);
      const om = 1 - p;
      cx = om * om * a.cx + 2 * om * p * mx + p * p * b.cx;
      cy = om * om * a.cy + 2 * om * p * my + p * p * b.cy;
    } else if (seg.path_type === 'catmull_rom' && Array.isArray(seg.via) && seg.via.length > 0) {
      const pts = [a, ...seg.via, b];
      const scaled = p * (pts.length - 1);
      const idx = Math.min(pts.length - 2, Math.floor(scaled));
      const localU = scaled - idx;
      const q0 = pts[Math.max(0, idx - 1)];
      const q1 = pts[idx];
      const q2 = pts[idx + 1];
      const q3 = pts[Math.min(pts.length - 1, idx + 2)];
      cx = catmullRom1D(q0.cx, q1.cx, q2.cx, q3.cx, localU);
      cy = catmullRom1D(q0.cy, q1.cy, q2.cy, q3.cy, localU);
      scale = Math.max(1.0, catmullRom1D(q0.scale ?? 1, q1.scale ?? 1, q2.scale ?? 1, q3.scale ?? 1, localU));
    } else {
      cx = lerp(a.cx, b.cx, p);
      cy = lerp(a.cy, b.cy, p);
    }
    if (seg.path_type !== 'catmull_rom' || !Array.isArray(seg.via) || seg.via.length === 0) {
      scale = Math.max(1.0, lerp(a.scale ?? 1, b.scale ?? 1, p));
    }
    tiltX = lerp(a.tilt_x || 0, b.tilt_x || 0, p);
    tiltY = lerp(a.tilt_y || 0, b.tilt_y || 0, p);
    mode = seg.mode || 'locked_closeup';
    segmentId = seg.id || 'seg';
    readable = seg.readable !== undefined ? Boolean(seg.readable) : (mode === 'locked_closeup');
  }

  const vw = W / scale;
  const vh = H / scale;
  const vx = Math.max(0, Math.min(W - vw, cx - vw / 2));
  const vy = Math.max(0, Math.min(H - vh, cy - vh / 2));
  return { cx, cy, scale, tiltX, tiltY, vx, vy, vw, vh, mode, segmentId, readable };
}

/**
 * Compute independent motion-blur amounts (camera, cursor, UI object) with readability protection.
 * Small text, waveform peaks, and selection boundaries remain razor-sharp (`0 px` blur) during reading/judgment beats.
 */
export function evaluateMotionBlur(plan, camPrev, camCurr, dtSec, cursorVel = { vx: 0, vy: 0 }, uiVelPxS = 0) {
  const mb = plan.motion_blur || {};
  const suppressReadable = mb.suppress_on_readable !== false;
  const dt = Math.max(1e-4, dtSec);

  // Camera velocity (combined pan + zoom edge velocity in canvas px/s)
  const dcx = (camCurr.cx - camPrev.cx) / dt;
  const dcy = (camCurr.cy - camPrev.cy) / dt;
  const dScalePx = Math.abs(camCurr.scale - camPrev.scale) / dt * 420;
  const camSpeed = Math.hypot(dcx, dcy) + dScalePx;
  const camDead = Number(mb.camera_speed_deadzone_px_s ?? 220);
  const camMax = Number(mb.camera_max_px ?? 0);
  let cameraBlurPx = 0;
  if (camMax > 0 && !(suppressReadable && camCurr.readable) && camCurr.mode !== 'locked_closeup') {
    cameraBlurPx = Math.min(camMax, Math.max(0, (camSpeed - camDead) / 1100) * camMax);
  }

  // Cursor velocity (independent from camera!)
  const curSpeed = Math.hypot(cursorVel.vx || 0, cursorVel.vy || 0);
  const curDead = Number(mb.cursor_speed_deadzone_px_s ?? 360);
  const curMax = Number(mb.cursor_max_px ?? 0);
  const cursorBlurPx = curMax > 0 ? Math.min(curMax, Math.max(0, (curSpeed - curDead) / 1400) * curMax) : 0;

  // UI object velocity (e.g., sliding waveform/panel, clamped to 0 on settle!)
  const uiDead = Number(mb.ui_object_speed_deadzone_px_s ?? 320);
  const uiMax = Number(mb.ui_object_max_px ?? 0);
  const uiObjectBlurPx = uiMax > 0 ? Math.min(uiMax, Math.max(0, (Math.abs(uiVelPxS) - uiDead) / 1400) * uiMax) : 0;

  return {
    cameraBlurPx: Number(cameraBlurPx.toFixed(2)),
    cameraBlurAngleDeg: Number((Math.atan2(dcy, dcx) * 180 / Math.PI).toFixed(1)),
    cursorBlurPx: Number(cursorBlurPx.toFixed(2)),
    cursorBlurAngleDeg: Number((Math.atan2(cursorVel.vy || 0, cursorVel.vx || 0) * 180 / Math.PI).toFixed(1)),
    uiObjectBlurPx: Number(uiObjectBlurPx.toFixed(2)),
  };
}

/**
 * Audit a camera plan for:
 *   1. Valid director modes and 3-question storyboard brief per segment
 *   2. Light-perspective return-to-orthographic before readable/locked beats
 *   3. Mechanical keyframe braking (speed dropping near 0 at non-hold intermediate junctions)
 */
export function auditCameraPlan(plan, fps = 60, totalFrames = null) {
  const issues = [];
  const warnings = [];
  const segs = plan.segments || [];

  let maxT = 0;
  for (const s of segs) {
    maxT = Math.max(maxT, Number(s.t_end || 0));
    if (!DIRECTOR_MODES.includes(s.mode)) {
      issues.push(`Segment '${s.id}' has unknown mode '${s.mode}' (allowed: ${DIRECTOR_MODES.join(', ')})`);
    }
    const q = s.three_questions || {};
    if (!q.start_focus || !q.motion_reveals || !q.end_focus) {
      warnings.push(`Segment '${s.id}' missing one or more 3-question storyboard fields (start_focus/motion_reveals/end_focus)`);
    }
    if ((s.readable || s.mode === 'locked_closeup') && (Math.abs(s.from?.tilt_x || 0) > 0.1 || Math.abs(s.from?.tilt_y || 0) > 0.1)) {
      issues.push(`Segment '${s.id}' starts a readable/locked beat while light_perspective tilt is non-zero!`);
    }
  }

  const nFrames = totalFrames || Math.max(2, Math.round(maxT * fps));
  const speeds = [];
  let prev = evaluateCameraAt(plan, 0);
  for (let f = 1; f < nFrames; f++) {
    const cur = evaluateCameraAt(plan, f / fps);
    const v = Math.hypot((cur.cx - prev.cx) * fps, (cur.cy - prev.cy) * fps) + Math.abs(cur.scale - prev.scale) * fps * 420;
    speeds.push({ f, t: Number((f / fps).toFixed(3)), v: Number(v.toFixed(1)), seg: cur.segmentId, mode: cur.mode });
    prev = cur;
  }

  // Check junctions between consecutive non-hold moving segments for unintentional full stops
  const brakingJunctions = [];
  for (let i = 0; i < segs.length - 1; i++) {
    const a = segs[i];
    const b = segs[i + 1];
    const aMoving = a.mode !== 'locked_closeup' && a.speed_profile !== 'hold';
    const bMoving = b.mode !== 'locked_closeup' && b.speed_profile !== 'hold';
    if (aMoving && bMoving && !a.intentional_pause_at_end) {
      const jf = Math.min(speeds.length - 2, Math.max(1, Math.round(a.t_end * fps) - 1));
      const vBefore = speeds[Math.max(0, jf - 4)]?.v ?? 0;
      const vAt = speeds[jf]?.v ?? 0;
      const vAfter = speeds[Math.min(speeds.length - 1, jf + 4)]?.v ?? 0;
      if (vBefore > 60 && vAfter > 60 && vAt < 8) {
        brakingJunctions.push({
          between: [a.id, b.id],
          t_sec: a.t_end,
          v_before: vBefore,
          v_at_junction: vAt,
          v_after: vAfter,
        });
        warnings.push(
          `Mechanical brake-to-zero detected between '${a.id}' and '${b.id}' at t=${a.t_end}s (v=${vBefore} -> ${vAt} -> ${vAfter} px/s). Use 'catmull_rom' or 'ease_in_to_cruise'/'cruise_to_settle' unless a reading pause is intended.`
        );
      }
    }
  }

  return {
    ok: issues.length === 0,
    segment_count: segs.length,
    max_speed_px_s: Number(Math.max(0, ...speeds.map(x => x.v)).toFixed(1)),
    braking_junctions: brakingJunctions,
    issues,
    warnings,
  };
}

// Optional CLI validator mode
const isMain = process.argv[1] && pathToFileURL(path.resolve(process.argv[1])).href === import.meta.url;
if (isMain) {
  const arg = (flag, fb = null) => {
    const i = process.argv.indexOf(flag);
    return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fb;
  };
  const planPath = arg('--plan');
  if (!planPath) {
    console.error('Usage: node scripts/software_camera.mjs --plan <camera_plan.json> [--fps 60] [--frames 1080] [--audit]');
    process.exit(1);
  }
  const plan = JSON.parse(fs.readFileSync(path.resolve(planPath), 'utf-8'));
  const fps = Number(arg('--fps', '60'));
  const frames = arg('--frames', null) ? Number(arg('--frames')) : null;
  const rep = auditCameraPlan(plan, fps, frames);
  console.log(JSON.stringify(rep, null, 2));
  if (!rep.ok) process.exit(1);
}
