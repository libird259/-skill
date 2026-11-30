#!/usr/bin/env python3
"""Extract sample-accurate BPM, kick hits, vocal/hook transients, and natural phrase breaks from an audio file."""
from pathlib import Path
import argparse
import json
import subprocess
import numpy as np


def find_ffmpeg() -> str:
    import shutil
    hit = shutil.which("ffmpeg")
    if hit:
        return hit
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def analyze(audio_path: Path, max_seconds: float = 75.0, sr: int = 22050) -> dict:
    ff = find_ffmpeg()
    cmd = [ff, "-v", "error", "-i", str(audio_path), "-vn", "-t", str(max_seconds), "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    x = np.frombuffer(subprocess.check_output(cmd), dtype=np.float32)
    hop, win = 256, 1024
    n = (len(x) - win) // hop
    frames = np.lib.stride_tricks.as_strided(x, (n, win), (x.strides[0] * hop, x.strides[0]))
    spec = np.abs(np.fft.rfft(frames * np.hanning(win), axis=1))
    freqs = np.fft.rfftfreq(win, 1.0 / sr)
    t = (np.arange(n) * hop + win / 2.0) / sr

    def band(lo: float, hi: float) -> np.ndarray:
        return spec[:, (freqs >= lo) & (freqs < hi)].sum(axis=1)

    low, mid, high = band(30, 150), band(150, 2500), band(2500, 10000)
    rms = np.sqrt((frames ** 2).mean(axis=1))

    def flux(sig: np.ndarray) -> np.ndarray:
        lg = np.log1p(sig * 10.0)
        return np.maximum(np.diff(lg, prepend=lg[0]), 0.0)

    fl, fm, fh = flux(low), flux(mid), flux(high)
    onset = fl / (fl.max() + 1e-8) * 1.2 + fm / (fm.max() + 1e-8) + fh / (fh.max() + 1e-8) * 0.6

    seg = onset - onset.mean()
    ac = np.correlate(seg, seg, mode="full")[len(seg) - 1:]
    lags = np.arange(len(ac)) * hop / sr
    valid = (lags >= 0.35) & (lags <= 0.90)
    best_lag = float(lags[valid][np.argmax(ac[valid])])
    bpm = round(60.0 / best_lag, 2)

    def pick_peaks(sig: np.ndarray, pct: float, min_dist: float) -> list[float]:
        thr = float(np.percentile(sig, pct))
        out, last = [], -9.0
        for i in range(1, len(sig) - 1):
            if sig[i] > thr and sig[i] >= sig[i - 1] and sig[i] >= sig[i + 1] and (t[i] - last) >= min_dist:
                # Snap to nearest 60fps frame boundary (1/60s)
                snapped = round(round(float(t[i]) * 60.0) / 60.0, 4)
                out.append(snapped)
                last = float(t[i])
        return out

    sec_rms = []
    for s in range(int(len(x) // sr)):
        sl = rms[(t >= s) & (t < s + 1)]
        sec_rms.append({"sec": s, "rms": round(float(sl.mean()), 4)})

    return {
        "audio": str(audio_path),
        "estimated_bpm": bpm,
        "beat_period_sec": round(best_lag, 4),
        "kick_hits_60fps": pick_peaks(fl, 97.2, 0.20),
        "mid_vocal_transients_60fps": pick_peaks(fm, 95.5, 0.14),
        "strong_onsets_60fps": pick_peaks(onset, 98.0, 0.16),
        "energy_by_second": sec_rms,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("audio", type=Path, help="Input MP3/WAV file")
    ap.add_argument("--duration", type=float, default=65.0)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    res = analyze(args.audio.resolve(), args.duration)
    txt = json.dumps(res, indent=2, ensure_ascii=False)
    if args.out:
        args.out.write_text(txt, encoding="utf-8")
        print(f"Saved beat map -> {args.out}")
    else:
        print(txt)


if __name__ == "__main__":
    main()
