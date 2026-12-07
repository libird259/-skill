#!/usr/bin/env python3
"""v3.4 Acoustic Transient Snapper: Snap camera peaks, whip-pans & tactile recoils within +-1 frame of real 48kHz transients."""
from __future__ import annotations
from pathlib import Path
import argparse
import copy
import json
import math
import sys
import wave
import numpy as np

CONSTANT_VELOCITY_PROFILES = {"hold", "linear", "continuous_through"}


def _read_wav_mono(wav_path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(wav_path), "rb") as wf:
        sr = int(wf.getframerate())
        ch = int(wf.getnchannels())
        sw = int(wf.getsampwidth())
        raw = wf.readframes(wf.getnframes())
    if sw == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    elif sw == 4:
        data = np.frombuffer(raw, dtype="<i4").astype(np.float64) / 2147483648.0
    else:
        raise ValueError(f"Unsupported WAV sample width {sw} bytes in {wav_path}")
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    return data, sr


def detect_audio_transients(
    wav_path: Path,
    fps: int = 60,
    min_gap_sec: float = 0.18,
    threshold_db: float = -24.0,
) -> list[dict]:
    """Detect frame-aligned acoustic transient peaks via continuous 1ms-hop 5ms RMS flux."""
    samples, sr = _read_wav_mono(Path(wav_path))
    if len(samples) == 0:
        return []
    win = max(1, min(len(samples), int(round(sr * 0.005))))  # 5ms window (~240 samples @ 48kHz)
    hop = max(1, int(round(sr * 0.001)))  # 1ms hop (~48 samples @ 48kHz, 80% overlap -> zero blind gaps)
    starts = np.arange(0, len(samples) - win + 1, hop, dtype=np.int64)
    if len(starts) == 0:
        starts = np.array([0], dtype=np.int64)
    sq = samples * samples
    csum = np.concatenate(([0.0], np.cumsum(sq, dtype=np.float64)))
    rms = np.sqrt((csum[starts + win] - csum[starts]) / float(win) + 1e-12)

    # Positive envelope flux emphasizes true hit onsets over steady sustain
    flux = np.maximum(0.0, np.diff(rms, prepend=rms[0] * 0.25 if len(rms) > 0 else 0.0))
    floor_amp = math.pow(10.0, threshold_db / 20.0)
    n_hops = len(rms)

    candidates = []
    for i in range(n_hops):
        if rms[i] >= floor_amp and flux[i] >= floor_amp * 0.35:
            left = flux[i - 1] if i > 0 else 0.0
            right = flux[i + 1] if i + 1 < n_hops else 0.0
            if flux[i] >= left and flux[i] >= right:
                w0 = int(starts[i])
                w1 = min(len(samples), w0 + win)
                onset_sample = w0 + int(np.argmax(np.abs(samples[w0:w1])))
                raw_t_sec = onset_sample / float(sr)
                candidates.append((raw_t_sec, float(flux[i]), float(rms[i])))

    selected: list[dict] = []
    for raw_t, _fl, pk in sorted(candidates, key=lambda x: x[1], reverse=True):
        if any(abs(raw_t - s["raw_t_sec"]) < min_gap_sec for s in selected):
            continue
        frame = int(round(raw_t * fps))
        if min_gap_sec > 0 and any(s["frame"] == frame for s in selected):
            continue
        peak_db = round(20.0 * math.log10(max(pk, 1e-12)), 2)
        selected.append({
            "frame": frame,
            "t_sec": round(frame / fps, 6),
            "raw_t_sec": round(raw_t, 6),
            "peak_db": peak_db,
        })

    selected.sort(key=lambda x: (x["raw_t_sec"], x["frame"]))
    return selected


def snap_camera_plan_to_audio(
    camera_plan: dict,
    transients: list[dict],
    fps: int = 60,
    max_snap_ms: float = 80.0,
) -> tuple[dict, list[dict]]:
    """Snap recoil_impulses and moving segment peak_speed_at_sec onto nearest audio transients inside bounds."""
    updated = copy.deepcopy(camera_plan)
    snaps: list[dict] = []
    if not transients:
        return updated, snaps
    max_snap_sec = max(0.0, float(max_snap_ms) / 1000.0)

    def _nearest(t_val: float, lo: float | None = None, hi: float | None = None) -> dict | None:
        best = None
        best_d = 1e9
        for tr in transients:
            tt = float(tr["t_sec"])
            if lo is not None and tt < lo + 1e-4:
                continue
            if hi is not None and tt > hi - 1e-4:
                continue
            d = abs(tt - t_val)
            if d <= max_snap_sec and d < best_d:
                best = tr
                best_d = d
        return best

    for idx, imp in enumerate(updated.get("recoil_impulses") or []):
        orig_t = float(imp.get("t_sec", 0.0))
        hit = _nearest(orig_t)
        if hit is not None:
            imp["t_sec"] = hit["t_sec"]
            snaps.append({"target": f"recoil_impulses[{idx}]", "from_sec": orig_t, "to_sec": hit["t_sec"], "delta_ms": round((hit["t_sec"] - orig_t) * 1000.0, 2)})

    for s_idx, seg in enumerate(updated.get("segments") or []):
        t0 = float(seg.get("t_start", 0.0))
        t1 = float(seg.get("t_end", t0))
        for r_idx, imp in enumerate(seg.get("recoil_impulses") or []):
            orig_t = float(imp.get("t_sec", t0))
            hit = _nearest(orig_t, lo=t0, hi=t1)
            if hit is not None:
                imp["t_sec"] = hit["t_sec"]
                snaps.append({"target": f"segments[{s_idx}].recoil_impulses[{r_idx}]", "from_sec": orig_t, "to_sec": hit["t_sec"], "delta_ms": round((hit["t_sec"] - orig_t) * 1000.0, 2)})

        profile = str(seg.get("speed_profile") or "asym_cruise")
        is_constant_profile = profile in CONSTANT_VELOCITY_PROFILES
        mc = seg.get("motion_contract")
        snapped_mc_peak = False
        if is_constant_profile:
            has_peak_target = (
                isinstance(mc, dict) and isinstance(mc.get("peak_speed_at_sec"), (int, float))
            ) or isinstance(seg.get("peak_time_sec"), (int, float))
            if has_peak_target:
                print(
                    f"[snap-audio] WARNING: segments[{s_idx}] ('{seg.get('id', s_idx)}') uses constant-velocity "
                    f"speed_profile '{profile}' which has no interior velocity peak to snap; skipping peak snap "
                    "(use an eased/spring profile such as apple_keynote_settle, whip_snap, asym_cruise, or smooth; "
                    "recoil_impulses still snap normally).",
                    file=sys.stderr,
                )
        else:
            if isinstance(mc, dict) and isinstance(mc.get("peak_speed_at_sec"), (int, float)):
                orig_p = float(mc["peak_speed_at_sec"])
                tb = mc.get("time_base", updated.get("time_base", "timeline_sec"))
                if tb == "timeline_sec":
                    lo, hi = t0 + 0.02, float(mc.get("settle_before_read_sec", t1)) - 0.01
                    hit = _nearest(orig_p, lo=lo, hi=hi)
                    if hit is not None:
                        mc["peak_speed_at_sec"] = hit["t_sec"]
                        seg["peak_time_sec"] = hit["t_sec"]
                        snapped_mc_peak = True
                        snaps.append({"target": f"segments[{s_idx}].motion_contract.peak_speed_at_sec", "from_sec": orig_p, "to_sec": hit["t_sec"], "delta_ms": round((hit["t_sec"] - orig_p) * 1000.0, 2)})
            if not snapped_mc_peak and isinstance(seg.get("peak_time_sec"), (int, float)):
                orig_pt = float(seg["peak_time_sec"])
                hi_limit = float(mc.get("settle_before_read_sec", t1)) if isinstance(mc, dict) else t1
                hit = _nearest(orig_pt, lo=t0 + 0.02, hi=hi_limit - 0.01)
                if hit is not None:
                    seg["peak_time_sec"] = hit["t_sec"]
                    snaps.append({"target": f"segments[{s_idx}].peak_time_sec", "from_sec": orig_pt, "to_sec": hit["t_sec"], "delta_ms": round((hit["t_sec"] - orig_pt) * 1000.0, 2)})

    return updated, snaps


def main() -> None:
    ap = argparse.ArgumentParser(description="Detect 48kHz audio transients and snap camera_plan.json impulses/peaks.")
    ap.add_argument("--wav", type=Path, required=True)
    ap.add_argument("--camera-plan", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--min-gap-sec", type=float, default=0.18)
    ap.add_argument("--threshold-db", type=float, default=-24.0)
    ap.add_argument("--max-snap-ms", type=float, default=80.0)
    args = ap.parse_args()

    transients = detect_audio_transients(args.wav, fps=args.fps, min_gap_sec=args.min_gap_sec, threshold_db=args.threshold_db)
    plan_doc = json.loads(args.camera_plan.read_text(encoding="utf-8"))
    snapped_doc, snaps = snap_camera_plan_to_audio(plan_doc, transients, fps=args.fps, max_snap_ms=args.max_snap_ms)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(snapped_doc, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[snap-audio] Detected {len(transients)} transient(s), snapped {len(snaps)} timestamp(s) -> {args.out}")


if __name__ == "__main__":
    main()
