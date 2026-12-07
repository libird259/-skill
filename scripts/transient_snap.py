#!/usr/bin/env python3
"""v3.4 Acoustic Transient Snapper: Snap camera peaks, whip-pans & tactile recoils within +-1 frame of real 48kHz transients."""
from __future__ import annotations
from pathlib import Path
import argparse
import copy
import json
import math
import wave
import numpy as np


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
    """Detect frame-aligned acoustic transient peaks in a PCM WAV via short-window RMS flux."""
    samples, sr = _read_wav_mono(Path(wav_path))
    if len(samples) == 0:
        return []
    win = max(1, int(round(sr * 0.005)))  # 5ms window (~240 samples @ 48kHz)
    hop = max(1, int(round(sr / max(1, fps))))  # exact 1-frame hop (800 samples @ 48kHz/60fps)
    n_hops = max(0, (len(samples) - win) // hop + 1)
    rms = np.zeros(n_hops, dtype=np.float64)
    for i in range(n_hops):
        seg = samples[i * hop : i * hop + win]
        rms[i] = float(np.sqrt(np.mean(seg * seg) + 1e-12))

    # Spectral/envelope positive flux emphasizes true hit onsets over steady sustain
    flux = np.maximum(0.0, np.diff(rms, prepend=rms[0] * 0.25 if n_hops > 0 else 0.0))
    floor_amp = math.pow(10.0, threshold_db / 20.0)
    min_gap_frames = max(1, int(round(min_gap_sec * fps)))

    candidates = []
    for i in range(n_hops):
        if rms[i] >= floor_amp and flux[i] >= floor_amp * 0.35:
            left = flux[i - 1] if i > 0 else 0.0
            right = flux[i + 1] if i + 1 < n_hops else 0.0
            if flux[i] >= left and flux[i] >= right:
                candidates.append((i, float(flux[i]), float(rms[i])))

    selected: list[dict] = []
    for idx, _fl, pk in sorted(candidates, key=lambda x: x[1], reverse=True):
        if any(abs(idx - s["frame"]) < min_gap_frames for s in selected):
            continue
        peak_db = round(20.0 * math.log10(max(pk, 1e-12)), 2)
        selected.append({
            "frame": int(idx),
            "t_sec": round(idx / fps, 6),
            "peak_db": peak_db,
        })

    selected.sort(key=lambda x: x["frame"])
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

        mc = seg.get("motion_contract")
        if isinstance(mc, dict) and isinstance(mc.get("peak_speed_at_sec"), (int, float)):
            orig_p = float(mc["peak_speed_at_sec"])
            tb = mc.get("time_base", updated.get("time_base", "timeline_sec"))
            if tb == "timeline_sec":
                lo, hi = t0 + 0.02, float(mc.get("settle_before_read_sec", t1)) - 0.01
                hit = _nearest(orig_p, lo=lo, hi=hi)
                if hit is not None:
                    mc["peak_speed_at_sec"] = hit["t_sec"]
                    snaps.append({"target": f"segments[{s_idx}].motion_contract.peak_speed_at_sec", "from_sec": orig_p, "to_sec": hit["t_sec"], "delta_ms": round((hit["t_sec"] - orig_p) * 1000.0, 2)})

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
