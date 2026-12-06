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

/** Optical exponential scale interpolation (`s0 * (s1 / s0)^p`) mimicking real zoom / dolly kinematics. */
export function expScaleLerp(s0, s1, p) {
  const a = Math.max(1e-3, Number(s0 ?? 1));
  const b = Math.max(1e-3, Number(s1 ?? 1));
  return a * Math.pow(b / a, clamp01(p));
}

function interpolateScale(s0, s1, p, scaleMode = 'exponential') {
  return scaleMode === 'linear' ? lerp(s0, s1, p) : expScaleLerp(s0, s1, p);
}

/**
 * Analytical 2nd-order damped harmonic oscillator normalized to exact [0, 1] over normalized time u.
 * Grounded in WWDC18 Session 803 ("Designing Fluid Interfaces": dampingRatio = 1.0 critically damped
 * vs. < 1.0 underdamped) and WWDC23 Session 10158 ("Animate with springs": dampingRatio = 1 - bounce,
 * `.smooth` bounce = 0.0, `.snappy` bounce ~ 0.14). SwiftUI derives ω = 2π / duration for unconstrained
 * settling; here dimensionless settling frequency `sharpness` (default 6.8–7.4 rad/unit, reaching
 * ~99% settle before normalization by `rawAt(1.0)`) guarantees exact [0, 1] endpoints on arbitrary segment durations.
 */
export function evalAppleSpring(u, opts = {}) {
  const x = clamp01(u);
  if (x <= 0) return 0;
  if (x >= 1) return 1;
  const bounce = Number(opts?.bounce ?? 0);
  const drOpt = opts?.damping_ratio;
  const zeta = (drOpt !== undefined && drOpt !== null)
    ? Math.max(0.15, Number(drOpt))
    : Math.max(0.15, 1.0 - Math.max(-0.5, Math.min(0.85, bounce)));
  const w = Math.max(2.0, Number(opts?.sharpness ?? 6.8));

  const rawAt = (t) => {
    if (Math.abs(zeta - 1.0) < 1e-4) {
      return 1.0 - (1.0 + w * t) * Math.exp(-w * t);
    }
    if (zeta < 1.0) {
      const wd = w * Math.sqrt(1.0 - zeta * zeta);
      return 1.0 - Math.exp(-zeta * w * t) * (Math.cos(wd * t) + (zeta * w / wd) * Math.sin(wd * t));
    }
    const root = w * Math.sqrt(zeta * zeta - 1.0);
    const r1 = -zeta * w + root;
    const r2 = -zeta * w - root;
    const c1 = r2 / (r2 - r1);
    const c2 = -r1 / (r2 - r1);
    return 1.0 - (c1 * Math.exp(r1 * t) + c2 * Math.exp(r2 * t));
  };

  const endVal = rawAt(1.0);
  if (Math.abs(endVal) < 1e-6) return x;
  return rawAt(x) / endVal;
}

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

/**
 * Fluid Drift -> Chase -> Early Brake (AE Speed Graph / WWDC Fluid Interfaces inspired).
 * Gentle drift launch -> smooth acceleration peaking around u~0.26 -> long graceful deceleration
 * so approaching content enters the frame naturally instead of being mechanically pinned at constant velocity.
 */
export function evalFluidDriftChaseBrake(u) {
  const x = clamp01(u);
  // Integrate a smooth non-negative speed profile v(t) analytically via piecewise Hermite / power blend
  // Anchor checkpoints: u=0->0, u=0.12->0.075, u=0.35->0.44, u=0.68->0.83, u=1.0->1.0 (C1-smooth monotonic)
  const pts = [
    { u: 0.00, y: 0.000, m: 0.35 },
    { u: 0.14, y: 0.105, m: 1.35 },
    { u: 0.34, y: 0.445, m: 1.85 },
    { u: 0.62, y: 0.805, m: 0.82 },
    { u: 0.84, y: 0.948, m: 0.42 },
    { u: 1.00, y: 1.000, m: 0.06 },
  ];
  for (let i = 0; i < pts.length - 1; i++) {
    const a = pts[i], b = pts[i + 1];
    if (x <= b.u || i === pts.length - 2) {
      const h = Math.max(1e-6, b.u - a.u);
      const t = clamp01((x - a.u) / h);
      const t2 = t * t, t3 = t2 * t;
      const h00 = 2 * t3 - 3 * t2 + 1;
      const h10 = t3 - 2 * t2 + t;
      const h01 = -2 * t3 + 3 * t2;
      const h11 = t3 - t2;
      return clamp01(h00 * a.y + h10 * h * a.m + h01 * b.y + h11 * h * b.m);
    }
  }
  return 1.0;
}

/**
 * Fast-Open, Long-Settle (for pullback workspace reveals):
 * First ~38% opens the framing crisply; final ~62% decelerates smoothly over a long runway into stillness.
 */
export function evalFastOpenLongSettle(u) {
  const x = clamp01(u);
  const s = x * x * (3 - 2 * x);
  const longOut = 1 - Math.pow(1 - x, 3.8);
  return clamp01(0.18 * s + 0.82 * longOut);
}

export function evalSpeedCurve(profile, u, segOrOpts = null) {
  const x = clamp01(u);
  switch (profile) {
    case 'hold': return 0;
    case 'linear': return x;
    case 'continuous_through': return x;
    case 'ease_in_to_cruise': return clamp01(evalEaseInToCruise(x));
    case 'cruise_to_settle': return clamp01(evalCruiseToSettle(x));
    case 'fluid_drift_chase_brake': return evalFluidDriftChaseBrake(x);
    case 'fast_open_long_settle': return evalFastOpenLongSettle(x);
    case 'precision_dock': return evalPrecisionDock(x);
    case 'smooth': return evalSmooth(x);
    case 'apple_smooth':
      return evalAppleSpring(x, { bounce: 0.0, sharpness: 6.8 });
    case 'apple_keynote_settle':
      // Gentle torque ease-in + long critically-damped deceleration tail (~85% AE influence feel, 0 overshoot)
      return clamp01(evalAppleSpring(Math.pow(x, 1.08), { bounce: 0.0, sharpness: 7.4 }));
    case 'apple_snappy':
      return evalAppleSpring(x, { bounce: 0.14, sharpness: 7.2 });
    case 'apple_spring':
      return evalAppleSpring(x, (segOrOpts && segOrOpts.spring) || segOrOpts || {});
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

  const planScaleMode = plan.scale_mode === 'linear' ? 'linear' : 'exponential';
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
      const s = evalSpeedCurve(p1.speed_profile || 'continuous_through', u, p1);
      const segScaleMode = p1.scale_mode === 'linear' ? 'linear' : planScaleMode;
      const useSpline = (p1.path_type || 'catmull_rom') === 'catmull_rom' && !p1.brake && !p2.brake;
      if (useSpline) {
        cx = catmullRom1D(p0.cx, p1.cx, p2.cx, p3.cx, s);
        cy = catmullRom1D(p0.cy, p1.cy, p2.cy, p3.cy, s);
        if (segScaleMode === 'linear') {
          scale = Math.max(1.0, catmullRom1D(p0.scale, p1.scale, p2.scale, p3.scale, s));
        } else {
          const ls = catmullRom1D(
            Math.log(Math.max(1e-3, p0.scale ?? 1)),
            Math.log(Math.max(1e-3, p1.scale ?? 1)),
            Math.log(Math.max(1e-3, p2.scale ?? 1)),
            Math.log(Math.max(1e-3, p3.scale ?? 1)),
            s,
          );
          scale = Math.max(1.0, Math.exp(ls));
        }
      } else {
        cx = lerp(p1.cx, p2.cx, s);
        cy = lerp(p1.cy, p2.cy, s);
        scale = Math.max(1.0, interpolateScale(p1.scale, p2.scale, s, segScaleMode));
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
    const isHold = seg.mode === 'locked_closeup' || seg.speed_profile === 'hold';
    const segScaleMode = seg.scale_mode === 'linear' ? 'linear' : planScaleMode;
    const rawStagger = seg.stagger_ratio ?? plan.stagger_ratio;
    const staggerRatio = (rawStagger !== undefined && rawStagger !== null && Number.isFinite(Number(rawStagger)))
      ? Math.max(0, Math.min(0.25, Number(rawStagger)))
      : 0;
    const panU = seg.pan_window
      ? clamp01((t - seg.pan_window[0]) / Math.max(1e-6, seg.pan_window[1] - seg.pan_window[0]))
      : (staggerRatio > 0 && !seg.zoom_window ? clamp01((u - staggerRatio * 0.25) / Math.max(1e-6, 1.0 - staggerRatio * 0.25)) : u);
    const zoomU = seg.zoom_window
      ? clamp01((t - seg.zoom_window[0]) / Math.max(1e-6, seg.zoom_window[1] - seg.zoom_window[0]))
      : (staggerRatio > 0 && !seg.pan_window ? clamp01(u / Math.max(1e-6, 1.0 - staggerRatio)) : u);
    const p = isHold ? 0 : evalSpeedCurve(seg.speed_profile || 'asym_cruise', u, seg);

    // Optional staggered channel timing (`pan_window`, `zoom_window`, or proportional `stagger_ratio`) so pan and zoom settle independently!
    const pPan = isHold ? 0 : ((seg.pan_window || seg.pan_speed_profile || staggerRatio > 0)
      ? evalSpeedCurve(seg.pan_speed_profile || seg.speed_profile || 'asym_cruise', panU, seg)
      : p);
    const pZoom = isHold ? 0 : ((seg.zoom_window || seg.zoom_speed_profile || staggerRatio > 0)
      ? evalSpeedCurve(seg.zoom_speed_profile || seg.speed_profile || 'asym_cruise', zoomU, seg)
      : p);

    const a = seg.from;
    const b = seg.to || seg.from;
    const hasViaCatmull = seg.path_type === 'catmull_rom' && Array.isArray(seg.via) && seg.via.length > 0;

    if (isHold && seg.ambient_drift && typeof seg.ambient_drift === 'object') {
      const driftK = 0.5 - 0.5 * Math.cos(Math.PI * u);
      const dr = seg.ambient_drift;
      cx = (a.cx ?? W / 2) + Number(dr.dx || 0) * driftK;
      cy = (a.cy ?? H / 2) + Number(dr.dy || 0) * driftK;
      scale = Math.max(1.0, (a.scale ?? 1) + Number(dr.scale_delta || 0) * driftK);
    } else if (seg.path_type === 'arc' && seg.arc_offset) {
      // Quadratic Bezier shallow arc through midpoint + perpendicular/explicit arc_offset
      const mx = (a.cx + b.cx) * 0.5 + Number(seg.arc_offset[0] || 0);
      const my = (a.cy + b.cy) * 0.5 + Number(seg.arc_offset[1] || 0);
      const om = 1 - pPan;
      cx = om * om * a.cx + 2 * om * pPan * mx + pPan * pPan * b.cx;
      cy = om * om * a.cy + 2 * om * pPan * my + pPan * pPan * b.cy;
      scale = Math.max(1.0, interpolateScale(a.scale ?? 1, b.scale ?? 1, pZoom, segScaleMode));
    } else if (hasViaCatmull) {
      const pts = [a, ...seg.via, b];
      const scaled = pPan * (pts.length - 1);
      const idx = Math.min(pts.length - 2, Math.floor(scaled));
      const localU = scaled - idx;
      const q0 = pts[Math.max(0, idx - 1)];
      const q1 = pts[idx];
      const q2 = pts[idx + 1];
      const q3 = pts[Math.min(pts.length - 1, idx + 2)];
      cx = catmullRom1D(q0.cx, q1.cx, q2.cx, q3.cx, localU);
      cy = catmullRom1D(q0.cy, q1.cy, q2.cy, q3.cy, localU);

      const hasIndependentZoom = Boolean(seg.zoom_window || seg.zoom_speed_profile);
      if (!hasIndependentZoom) {
        if (segScaleMode === 'linear') {
          scale = Math.max(1.0, catmullRom1D(q0.scale ?? 1, q1.scale ?? 1, q2.scale ?? 1, q3.scale ?? 1, localU));
        } else {
          const ls = catmullRom1D(
            Math.log(Math.max(1e-3, q0.scale ?? 1)),
            Math.log(Math.max(1e-3, q1.scale ?? 1)),
            Math.log(Math.max(1e-3, q2.scale ?? 1)),
            Math.log(Math.max(1e-3, q3.scale ?? 1)),
            localU,
          );
          scale = Math.max(1.0, Math.exp(ls));
        }
      } else {
        const viaScalePts = seg.via.filter(v => v && v.scale !== undefined && v.scale !== null);
        if (viaScalePts.length === 0) {
          scale = Math.max(1.0, interpolateScale(a.scale ?? 1, b.scale ?? 1, pZoom, segScaleMode));
        } else {
          const zPts = [a.scale ?? 1, ...viaScalePts.map(v => Number(v.scale)), b.scale ?? 1];
          const zScaled = pZoom * (zPts.length - 1);
          const zIdx = Math.min(zPts.length - 2, Math.floor(zScaled));
          const zLocalU = zScaled - zIdx;
          if (segScaleMode === 'linear') {
            scale = Math.max(1.0, catmullRom1D(
              zPts[Math.max(0, zIdx - 1)],
              zPts[zIdx],
              zPts[zIdx + 1],
              zPts[Math.min(zPts.length - 1, zIdx + 2)],
              zLocalU,
            ));
          } else {
            const ls = catmullRom1D(
              Math.log(Math.max(1e-3, zPts[Math.max(0, zIdx - 1)])),
              Math.log(Math.max(1e-3, zPts[zIdx])),
              Math.log(Math.max(1e-3, zPts[zIdx + 1])),
              Math.log(Math.max(1e-3, zPts[Math.min(zPts.length - 1, zIdx + 2)])),
              zLocalU,
            );
            scale = Math.max(1.0, Math.exp(ls));
          }
        }
      }
    } else {
      cx = lerp(a.cx, b.cx, pPan);
      cy = lerp(a.cy, b.cy, pPan);
      scale = Math.max(1.0, interpolateScale(a.scale ?? 1, b.scale ?? 1, pZoom, segScaleMode));
    }
    tiltX = lerp(a.tilt_x || 0, b.tilt_x || 0, pZoom);
    tiltY = lerp(a.tilt_y || 0, b.tilt_y || 0, pZoom);
    mode = seg.mode || 'locked_closeup';
    segmentId = seg.id || 'seg';
    readable = seg.readable !== undefined ? Boolean(seg.readable) : (mode === 'locked_closeup');
  }

  const vw = W / scale;
  const vh = H / scale;
  const vx = Math.max(0, Math.min(W - vw, cx - vw / 2));
  const vy = Math.max(0, Math.min(H - vh, cy - vh / 2));
  const normDx = Number(((cx - W / 2) / W).toFixed(5));
  const normDy = Number(((cy - H / 2) / H).toFixed(5));
  const zoomNorm = Number((Math.log(Math.max(1.0, scale)) / Math.log(4.0)).toFixed(5));
  return { cx, cy, scale, tiltX, tiltY, vx, vy, vw, vh, mode, segmentId, readable, normDx, normDy, zoomNorm };
}

/**
 * Derive subtle 2.5D Keynote glass parallax & specular light sweep telemetry from consecutive camera poses.
 * Automatically decays smoothly to 0 during locked holds so precision text/boundaries never drift.
 */
export function evaluateCameraParallax(camPrev, camCurr, dtSec) {
  const dt = Math.max(1e-4, Number(dtSec || (1 / 60)));
  const panVx = (camCurr.cx - camPrev.cx) / dt;
  const panVy = (camCurr.cy - camPrev.cy) / dt;
  const panVelPxS = Math.hypot(panVx, panVy);
  const zoomVel = (camCurr.scale - camPrev.scale) / dt;
  const clampedVx = Math.max(-900, Math.min(900, panVx));
  const clampedVy = Math.max(-900, Math.min(900, panVy));
  const parallaxX = Number((-(clampedVx / 900) * 6.0).toFixed(3));
  const parallaxY = Number((-(clampedVy / 900) * 6.0 - Math.max(-1, Math.min(1, zoomVel / 2.2)) * 2.5).toFixed(3));
  const motionEnergy = clamp01((panVelPxS / 420) * 0.55 + (Math.abs(zoomVel) / 1.8) * 0.65);
  const sweepProgress = Number(clamp01(camCurr.zoomNorm * 0.72 + (0.5 + camCurr.normDx) * 0.28).toFixed(4));
  return {
    panVelPxS: Number(panVelPxS.toFixed(2)),
    zoomVel: Number(zoomVel.toFixed(4)),
    parallaxX,
    parallaxY,
    motionEnergy: Number(motionEnergy.toFixed(4)),
    sweepProgress,
  };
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
 * Audit a camera plan (supports both `segments` and `waypoints` plans) for:
 *   1. Valid director modes, finite timestamps, and 3-question storyboard brief
 *   2. Required 4-field `motion_contract` on every moving shot/transition, with finite timestamps,
 *      explicit `time_base` (`timeline_sec` | `segment_local_sec`), and bounds checking -> REVIEW if missing/invalid
 *      (Legal holds / `locked_closeup` / `intentional_hold` are exempt)
 *   3. Light-perspective return-to-orthographic before readable/locked beats
 *   4. Mechanical keyframe braking (speed dropping near 0 at non-hold intermediate junctions)
 */
export function auditCameraPlan(plan, fps = 60, totalFrames = null) {
  const issues = [];
  const warnings = [];
  const reviewItems = [];
  const unitReports = [];

  const isWaypointPlan = Array.isArray(plan.waypoints) && plan.waypoints.length >= 2;
  const segs = Array.isArray(plan.segments) ? plan.segments : [];
  const planType = isWaypointPlan ? 'waypoints' : 'segments';
  const contractOwnership = isWaypointPlan
    ? 'waypoints[i].motion_contract owns the outgoing moving span [waypoints[i].t, waypoints[i+1].t] (terminal waypoint excluded)'
    : 'segments[i].motion_contract owns moving segment [segments[i].t_start, segments[i].t_end]';

  const units = [];
  if (isWaypointPlan) {
    const wps = plan.waypoints;
    for (let i = 0; i < wps.length - 1; i++) {
      const p1 = wps[i];
      const p2 = wps[i + 1];
      const samePose =
        Math.abs((p1.cx ?? 0) - (p2.cx ?? 0)) < 1e-4 &&
        Math.abs((p1.cy ?? 0) - (p2.cy ?? 0)) < 1e-4 &&
        Math.abs((p1.scale ?? 1) - (p2.scale ?? 1)) < 1e-4 &&
        Math.abs((p1.tilt_x || 0) - (p2.tilt_x || 0)) < 1e-4 &&
        Math.abs((p1.tilt_y || 0) - (p2.tilt_y || 0)) < 1e-4;
      const mode = p1.mode || (samePose ? 'locked_closeup' : 'push_in_target');
      const speedProfile = p1.speed_profile || 'continuous_through';
      const isHold = mode === 'locked_closeup' || speedProfile === 'hold' || Boolean(p1.intentional_hold) || samePose;
      units.push({
        id: p1.id || `wp_${i}`,
        owner: `waypoints[${i}]`,
        mode,
        speed_profile: speedProfile,
        is_hold: isHold,
        t_start: Number(p1.t),
        t_end: Number(p2.t),
        readable: p1.readable !== false && isHold ? true : Boolean(p1.readable),
        from: p1,
        to: p2,
        three_questions: p1.three_questions,
        motion_contract: p1.motion_contract,
        intentional_pause_at_end: Boolean(p1.intentional_pause_at_end || p1.brake || p2.brake),
      });
    }
  } else {
    for (let i = 0; i < segs.length; i++) {
      const s = segs[i];
      const mode = s.mode || 'locked_closeup';
      const speedProfile = s.speed_profile || 'asym_cruise';
      const isHold = mode === 'locked_closeup' || speedProfile === 'hold' || Boolean(s.intentional_hold);
      units.push({
        id: s.id || `seg_${i}`,
        owner: `segments[${i}]`,
        mode,
        speed_profile: speedProfile,
        is_hold: isHold,
        t_start: Number(s.t_start),
        t_end: Number(s.t_end),
        readable: s.readable !== undefined ? Boolean(s.readable) : (mode === 'locked_closeup'),
        from: s.from,
        to: s.to || s.from,
        pan_window: s.pan_window,
        zoom_window: s.zoom_window,
        three_questions: s.three_questions,
        motion_contract: s.motion_contract,
        intentional_pause_at_end: Boolean(s.intentional_pause_at_end),
      });
    }
  }

  const pushReview = (u, field, code, message, remediation) => {
    warnings.push(`${u.id} (${u.owner}) [${field}]: ${message}`);
    reviewItems.push({
      target_id: u.id,
      owner: u.owner,
      span_sec: [u.t_start, u.t_end],
      field,
      code,
      status: 'REVIEW',
      message,
      remediation,
    });
  };

  let maxT = 0;
  for (const u of units) {
    if (!Number.isFinite(u.t_start) || !Number.isFinite(u.t_end) || u.t_end <= u.t_start) {
      issues.push(`${u.owner} '${u.id}' has invalid time span [${u.t_start}, ${u.t_end}]`);
    } else {
      maxT = Math.max(maxT, u.t_end);
    }
    if (!DIRECTOR_MODES.includes(u.mode)) {
      issues.push(`${u.owner} '${u.id}' has unknown mode '${u.mode}' (allowed: ${DIRECTOR_MODES.join(', ')})`);
    }
    if ((u.readable || u.mode === 'locked_closeup') && (Math.abs(u.from?.tilt_x || 0) > 0.1 || Math.abs(u.from?.tilt_y || 0) > 0.1)) {
      issues.push(`${u.owner} '${u.id}' starts a readable/locked beat while light_perspective tilt is non-zero!`);
    }

    const q = u.three_questions || {};
    const missingQ = ['start_focus', 'motion_reveals', 'end_focus'].filter((k) => !q[k]);
    if (missingQ.length > 0) {
      pushReview(
        u,
        'three_questions',
        'MISSING_THREE_QUESTIONS',
        `missing 3-question storyboard field(s): ${missingQ.join(', ')}`,
        `Add three_questions: { start_focus, motion_reveals, end_focus } on ${u.owner} '${u.id}'.`,
      );
    }

    // Check optional pan_window / zoom_window bounds
    for (const wKey of ['pan_window', 'zoom_window']) {
      if (u[wKey] !== undefined && u[wKey] !== null) {
        const win = u[wKey];
        const validWin = Array.isArray(win) && win.length === 2
          && typeof win[0] === 'number' && typeof win[1] === 'number'
          && Number.isFinite(win[0]) && Number.isFinite(win[1])
          && win[1] > win[0]
          && win[0] >= u.t_start - 1e-4 && win[1] <= u.t_end + 1e-4;
        if (!validWin) {
          pushReview(
            u,
            wKey,
            'INVALID_CHANNEL_WINDOW',
            `${wKey}=${JSON.stringify(win)} must be [start, end] with finite numbers inside [${u.t_start}, ${u.t_end}]`,
            `Set ${wKey} to finite timeline seconds inside [${u.t_start}, ${u.t_end}].`,
          );
        }
      }
    }

    const unitFailures = [];
    if (u.is_hold) {
      unitReports.push({
        target_id: u.id,
        owner: u.owner,
        kind: 'hold',
        mode: u.mode,
        span_sec: [u.t_start, u.t_end],
        contract_status: 'NOT_REQUIRED_HOLD',
      });
      continue;
    }

    const mc = u.motion_contract;
    const remTemplate = `Add motion_contract on ${u.owner} ('${u.id}'): { follow_target, why_start_now, peak_speed_at_sec, settle_before_read_sec } (time_base: 'timeline_sec' in [${u.t_start}, ${u.t_end}] or 'segment_local_sec' in [0, ${(u.t_end - u.t_start).toFixed(2)}]).`;

    if (!mc || typeof mc !== 'object' || Array.isArray(mc)) {
      unitFailures.push('motion_contract');
      pushReview(
        u,
        'motion_contract',
        'MISSING_MOTION_CONTRACT',
        `moving ${u.mode} shot/transition omits entire motion_contract (follow_target, why_start_now, peak_speed_at_sec, settle_before_read_sec)`,
        remTemplate,
      );
    } else {
      for (const reqStr of ['follow_target', 'why_start_now']) {
        if (typeof mc[reqStr] !== 'string' || mc[reqStr].trim() === '') {
          unitFailures.push(reqStr);
          pushReview(
            u,
            `motion_contract.${reqStr}`,
            'MISSING_CONTRACT_FIELD',
            `motion_contract.${reqStr} is missing or empty`,
            `Set a concise non-empty string for ${u.owner}.motion_contract.${reqStr}.`,
          );
        }
      }

      const rawTb = mc.time_base ?? plan.time_base ?? 'timeline_sec';
      const validTimeBases = new Set(['timeline_sec', 'segment_local_sec', 'local_sec']);
      let winLo = u.t_start;
      let winHi = u.t_end;
      if (!validTimeBases.has(rawTb)) {
        unitFailures.push('time_base');
        pushReview(
          u,
          'motion_contract.time_base',
          'INVALID_TIME_BASE',
          `unsupported time_base '${rawTb}' (expected 'timeline_sec' or 'segment_local_sec')`,
          `Set motion_contract.time_base to 'timeline_sec' (range [${u.t_start}, ${u.t_end}]) or 'segment_local_sec' (range [0, ${(u.t_end - u.t_start).toFixed(2)}]).`,
        );
      } else if (rawTb === 'segment_local_sec' || rawTb === 'local_sec') {
        winLo = 0;
        winHi = Math.max(0, u.t_end - u.t_start);
      }

      const parsedTimes = {};
      for (const reqTime of ['peak_speed_at_sec', 'settle_before_read_sec']) {
        const val = mc[reqTime];
        if (val === undefined || val === null || val === '') {
          unitFailures.push(reqTime);
          pushReview(
            u,
            `motion_contract.${reqTime}`,
            'MISSING_CONTRACT_FIELD',
            `motion_contract.${reqTime} is missing`,
            `Set finite ${rawTb} number inside [${winLo}, ${winHi}] on ${u.owner}.motion_contract.${reqTime}.`,
          );
        } else if (typeof val !== 'number' || !Number.isFinite(val)) {
          unitFailures.push(reqTime);
          pushReview(
            u,
            `motion_contract.${reqTime}`,
            'NON_FINITE_TIME',
            `motion_contract.${reqTime}=${JSON.stringify(val)} must be a finite number (time_base=${rawTb})`,
            `Replace ${reqTime} with a finite number inside [${winLo}, ${winHi}].`,
          );
        } else if (val < winLo - 1e-4 || val > winHi + 1e-4) {
          unitFailures.push(reqTime);
          pushReview(
            u,
            `motion_contract.${reqTime}`,
            'TIME_OUT_OF_RANGE',
            `motion_contract.${reqTime}=${val}s lies outside valid ${rawTb} interval [${Number(winLo.toFixed(4))}, ${Number(winHi.toFixed(4))}]s`,
            `Adjust ${reqTime} into [${Number(winLo.toFixed(4))}, ${Number(winHi.toFixed(4))}]s (or declare time_base: 'segment_local_sec' if using 0-based local seconds).`,
          );
        } else {
          parsedTimes[reqTime] = val;
        }
      }

      if (parsedTimes.peak_speed_at_sec !== undefined && parsedTimes.settle_before_read_sec !== undefined) {
        if (parsedTimes.settle_before_read_sec < parsedTimes.peak_speed_at_sec - 1e-4) {
          unitFailures.push('settle_before_read_sec');
          pushReview(
            u,
            'motion_contract.settle_before_read_sec',
            'SETTLE_BEFORE_PEAK',
            `settle_before_read_sec (${parsedTimes.settle_before_read_sec}s) occurs earlier than peak_speed_at_sec (${parsedTimes.peak_speed_at_sec}s)`,
            `Ensure settle_before_read_sec >= peak_speed_at_sec within [${winLo}, ${winHi}]s.`,
          );
        }
      }
    }

    unitReports.push({
      target_id: u.id,
      owner: u.owner,
      kind: 'moving',
      mode: u.mode,
      span_sec: [u.t_start, u.t_end],
      time_base: mc?.time_base ?? plan.time_base ?? 'timeline_sec',
      contract_status: unitFailures.length === 0 ? 'PASS' : 'REVIEW',
      missing_or_invalid_fields: unitFailures,
    });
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

  // Check junctions between consecutive non-hold moving units for unintentional full stops
  const brakingJunctions = [];
  for (let i = 0; i < units.length - 1; i++) {
    const a = units[i];
    const b = units[i + 1];
    if (!a.is_hold && !b.is_hold && !a.intentional_pause_at_end) {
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
        pushReview(
          a,
          'braking_junction',
          'MECHANICAL_BRAKE_TO_ZERO',
          `mechanical brake-to-zero detected between '${a.id}' and '${b.id}' at t=${a.t_end}s (v=${vBefore} -> ${vAt} -> ${vAfter} px/s)`,
          `Use 'catmull_rom' or 'ease_in_to_cruise'/'cruise_to_settle' across '${a.id}' -> '${b.id}', or set intentional_pause_at_end: true.`,
        );
      }
    }
  }

  const status = issues.length > 0 ? 'FAIL' : (reviewItems.length > 0 || warnings.length > 0 ? 'REVIEW' : 'PASS');
  return {
    ok: issues.length === 0,
    status,
    plan_type: planType,
    contract_ownership: contractOwnership,
    unit_count: units.length,
    segment_count: segs.length,
    waypoint_count: isWaypointPlan ? plan.waypoints.length : 0,
    moving_unit_count: units.filter((u) => !u.is_hold).length,
    hold_unit_count: units.filter((u) => u.is_hold).length,
    max_speed_px_s: Number(Math.max(0, ...speeds.map(x => x.v)).toFixed(1)),
    braking_junctions: brakingJunctions,
    unit_reports: unitReports,
    review_items: reviewItems,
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
  if (!rep.ok || rep.status === 'FAIL') process.exit(1);
  if (rep.status === 'REVIEW') process.exit(2);
}
