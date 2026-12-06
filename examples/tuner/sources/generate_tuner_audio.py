#!/usr/bin/env python3
"""Deterministic 48 kHz Acoustic Guitar D3 Synthesizer & Frame-Synced Pitch Curve Generator.

Synthesizes `sources/tuner_demo_6s.wav` (6.000s / 288,000 stereo samples @ 48 kHz, MIT License)
and `sources/tuner_pitch_track.json` (360 frames @ 60.000fps, including authentic ~33ms tracker latency).

Musical timeline (exact 1:1 real time):
  - 0.15s .. 1.55s : Pluck 1 at -36.0 cents (143.811 Hz, audibly flat D3)
  - 1.65s .. 3.90s : Pluck 2 starts at -36.0 cents, smoothly tightens across 1.85s..3.35s
                     to exact 0.0 cents (146.8324 Hz D3) using critically-damped precision dock,
                     with a subtle mid-glide sustain pluck at 2.45s so pitch arrival stays vivid
  - 4.70s .. 5.88s : Pluck 3 clean confirmation at exact 0.0 cents (146.8324 Hz), matched peak/RMS
  - 5.90s .. 6.00s : Strict digital zero tail (0.0 dBFS peak noise floor = 0.0, zero pop)
"""
from __future__ import annotations
from pathlib import Path
import json
import math
import wave
import numpy as np

SR = 48000
FPS = 60
DURATION_SEC = 6.0
TOTAL_SAMPLES = int(round(DURATION_SEC * SR))
TOTAL_FRAMES = int(round(DURATION_SEC * FPS))
D3_HZ = 146.8323839587038  # D3 (A4 = 440 Hz)


def precision_dock(u: float) -> float:
    x = max(0.0, min(1.0, u))
    s = x * x * (3.0 - 2.0 * x)
    q = 1.0 - (1.0 - x) ** 3.4
    return max(0.0, min(1.0, 0.32 * s + 0.68 * q))


def cents_to_hz(cents: float) -> float:
    return D3_HZ * (2.0 ** (cents / 1200.0))


def acoustic_cents_at(t: float) -> float:
    if t < 1.85:
        return -36.0
    if t <= 3.35:
        return -36.0 * (1.0 - precision_dock((t - 1.85) / 1.50))
    return 0.0


def _plucked_string(
    n_samples: int,
    freqs_hz: np.ndarray,
    seed: int,
    damp: float = 0.9968,
    pick_brightness: float = 0.62,
) -> np.ndarray:
    """Variable-pitch Karplus-Strong fractional-delay plucked acoustic guitar string + warm body resonance."""
    rng = np.random.default_rng(seed)
    max_delay = int(math.ceil(SR / 120.0)) + 8
    buf = np.zeros(max_delay + n_samples, dtype=np.float64)

    init_delay = SR / float(freqs_hz[0])
    L0 = int(round(init_delay))
    # Shaped noise excitation (pick transient + warm low fundamental weighting)
    noise = rng.standard_normal(L0)
    # One-pole pre-smoothing so pick transient feels like acoustic bronze string, not harsh white burst
    exc = np.zeros(L0, dtype=np.float64)
    prev = 0.0
    a = 1.0 - pick_brightness
    for k in range(L0):
        prev = a * prev + (1.0 - a) * noise[k]
        exc[k] = prev
    # Subtle string pluck position comb
    pluck_p = max(2, L0 // 5)
    exc[pluck_p:] -= 0.42 * exc[:-pluck_p]
    exc -= np.mean(exc)
    exc /= max(float(np.max(np.abs(exc))), 1e-9)

    buf[max_delay : max_delay + L0] = exc
    out = np.zeros(n_samples, dtype=np.float64)
    y_lp = 0.0
    for i in range(n_samples):
        idx = max_delay + i
        if i >= L0:
            d = SR / float(freqs_hz[i])
            d_int = int(math.floor(d))
            frac = d - d_int
            s0 = buf[idx - d_int]
            s1 = buf[idx - d_int - 1]
            s2 = buf[idx - d_int - 2] if (idx - d_int - 2) >= 0 else s1
            # Linear fractional interpolation + warm string low-pass
            interp = (1.0 - frac) * s0 + frac * s1
            y_lp = 0.56 * interp + 0.44 * ((0.65 * s1) + (0.35 * s2))
            buf[idx] = damp * y_lp
        out[i] = buf[idx]
    return out


def synth_all() -> tuple[np.ndarray, list[dict]]:
    t_arr = np.arange(TOTAL_SAMPLES, dtype=np.float64) / SR
    audio = np.zeros((TOTAL_SAMPLES, 2), dtype=np.float64)

    def _synth_note_mono(t_start: float, t_end: float, freq_fn, seed: int, damp: float, gain: float, fade_out_ms: float = 45.0):
        i0 = int(round(t_start * SR))
        i1 = min(TOTAL_SAMPLES, int(round(t_end * SR)))
        n = max(1, i1 - i0)
        local_t = np.arange(n, dtype=np.float64) / SR + t_start
        freqs = np.array([freq_fn(float(x)) for x in local_t], dtype=np.float64)
        mono = _plucked_string(n, freqs, seed=seed, damp=damp)
        # Normalize note body peak to 1.0 before scaled envelope
        mono /= max(float(np.max(np.abs(mono))), 1e-9)
        fo_n = max(1, int(round((fade_out_ms / 1000.0) * SR)))
        env = np.ones(n, dtype=np.float64)
        atk_n = min(n, int(round(0.004 * SR)))
        env[:atk_n] = np.linspace(0.0, 1.0, atk_n)
        if fo_n < n:
            env[-fo_n:] = 0.5 * (1.0 + np.cos(np.pi * np.linspace(0.0, 1.0, fo_n)))
        return mono * env * gain

    # 1. Flat pluck (-36 cents)
    sig1 = _synth_note_mono(0.15, 1.56, lambda _t: cents_to_hz(-36.0), seed=20261, damp=0.9964, gain=0.68, fade_out_ms=60.0)
    # 2. Tuning glide pluck (-36 -> 0 cents across 1.85..3.35s) + gentle re-pluck sustain at 2.40s
    sig2a = _synth_note_mono(1.65, 3.85, lambda t: cents_to_hz(acoustic_cents_at(t)), seed=20262, damp=0.9974, gain=0.66, fade_out_ms=80.0)
    sig2b = _synth_note_mono(2.40, 3.85, lambda t: cents_to_hz(acoustic_cents_at(t)), seed=20263, damp=0.9972, gain=0.38, fade_out_ms=80.0)
    # 3. Clean in-tune confirmation pluck (0.0 cents), strictly RMS-matched to Pluck 1 for fair listening
    sig3 = _synth_note_mono(4.70, 5.88, lambda _t: cents_to_hz(0.0), seed=20264, damp=0.9964, gain=0.68, fade_out_ms=70.0)
    rms1 = float(np.sqrt(np.mean(sig1[int(0.03 * SR) : int(1.15 * SR)] ** 2)))
    rms3 = float(np.sqrt(np.mean(sig3[int(0.03 * SR) : int(1.15 * SR)] ** 2)))
    if rms3 > 1e-9:
        sig3 *= rms1 / rms3

    def place(t_start: float, sig: np.ndarray):
        i0 = int(round(t_start * SR))
        n = len(sig)
        shift = int(round(0.00035 * SR))
        audio[i0 : i0 + n, 0] += sig
        right = np.concatenate([np.zeros(shift), sig[:-shift]]) if shift < n else sig
        audio[i0 : i0 + n, 1] += 0.96 * right

    place(0.15, sig1)
    place(1.65, sig2a)
    place(2.40, sig2b)
    place(4.70, sig3)

    # Strict tail zero guard (5.88s..6.00s clean decay -> exact 0.0 after 5.90s)
    tail_cut = int(round(5.90 * SR))
    audio[tail_cut:, :] = 0.0

    # Normalize global stereo peak strictly to -3.0 dBFS (~0.7079)
    pk = float(np.max(np.abs(audio)))
    if pk > 1e-9:
        target_pk = 10.0 ** (-3.0 / 20.0)
        audio *= target_pk / pk

    # Build frame-indexed pitch track (~33.3 ms / 2-frame authentic DSP latency)
    track = []
    strobe_deg = 0.0
    for f in range(TOTAL_FRAMES):
        t_sec = f / FPS
        t_obs = max(0.0, t_sec - (2.0 / FPS))  # realistic 33.3 ms DSP window lag
        cents = acoustic_cents_at(t_obs)
        freq = cents_to_hz(cents)

        s0 = max(0, int(round(t_sec * SR)))
        s1 = min(TOTAL_SAMPLES, int(round((t_sec + 1.0 / FPS) * SR)))
        rms = float(np.sqrt(np.mean(audio[s0:s1] ** 2))) if s1 > s0 else 0.0
        env = min(1.0, rms / 0.24)

        # Sample local waveform snippet (64 points) for live mini waveform display
        wf_pts = []
        if s1 > s0:
            idxs = np.linspace(s0, max(s0, s1 - 1), 48).astype(int)
            wf_pts = [round(float(audio[idx, 0]), 4) for idx in idxs]
        else:
            wf_pts = [0.0] * 48

        strobe_deg = (strobe_deg + cents * 0.22) % 360.0
        locked = abs(cents) <= 2.0 and t_sec >= 3.20

        if t_sec < 1.85:
            status_text = "音高偏低 · -36.0 ¢（拨响 D3）"
        elif t_sec < 3.35:
            status_text = f"拧紧校准中 · {cents:+.1f} ¢"
        elif t_sec < 4.65:
            status_text = "准音锁定 · D3 0.0 ¢"
        else:
            status_text = "准音复弹确认 · 146.83 Hz"

        track.append({
            "frame": f,
            "t_sec": round(t_sec, 4),
            "cents": round(cents, 3),
            "freq_hz": round(freq, 2),
            "env": round(env, 4),
            "strobe_phase_deg": round(strobe_deg, 2),
            "locked": locked,
            "status_text": status_text,
            "waveform": wf_pts,
        })

    return audio, track


def main() -> None:
    out_dir = Path(__file__).resolve().parent
    audio, track = synth_all()
    wav_path = out_dir / "tuner_demo_6s.wav"
    pcm = np.round(np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())

    track_path = out_dir / "tuner_pitch_track.json"
    track_path.write_text(json.dumps({"fps": FPS, "frames": track}, indent=2, ensure_ascii=False), encoding="utf-8")

    # Report levels for Pluck 1 vs Pluck 3 sanity
    mono = audio.mean(axis=1)
    p1 = mono[int(0.18 * SR) : int(1.30 * SR)]
    p3 = mono[int(4.73 * SR) : int(5.85 * SR)]
    r1 = 20.0 * math.log10(max(float(np.sqrt(np.mean(p1 ** 2))), 1e-9))
    r3 = 20.0 * math.log10(max(float(np.sqrt(np.mean(p3 ** 2))), 1e-9))
    print(f"[tuner_audio] Wrote {wav_path} ({TOTAL_SAMPLES} samples @ {SR}Hz) & {track_path} ({len(track)} frames)")
    print(f"  Pluck1 RMS={r1:.2f} dBFS | Pluck3 RMS={r3:.2f} dBFS | delta={r3 - r1:+.2f} dB")


if __name__ == "__main__":
    main()
