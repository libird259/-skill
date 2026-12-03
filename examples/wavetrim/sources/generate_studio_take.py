"""Generate 100% redistributable 48kHz Stereo studio acoustic take + exact splice + 18.000s film soundtrack.

Creates:
  1. sources/studio_take_raw.wav  (4.750s): 4-beat studio phrase -> 1.700s glaring dead pause (-46 dBFS room tone) -> 4-beat resolution
  2. sources/studio_take_cut.wav  (3.050s): Exact PCM ripple cut of [1.550s..3.250s] with 8ms cosine crossfade, IDENTICAL 0.0 dB gain!
  3. sources/wavetrim_18s_audio.wav (18.000s):
       - 0.850s..5.600s:  raw BEFORE take at 0.0 dB (unmasked!)
       - 6.50s / 9.55s:   subtle tactile UI click SFX (-14 / -10 dBFS)
       - 12.100s..15.150s: cut AFTER take at EXACT SAME 0.0 dB gain (unmasked!)
"""
from pathlib import Path
import json
import math
import wave
import numpy as np

SR = 48000
ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "sources"
SRC.mkdir(parents=True, exist_ok=True)

rng = np.random.default_rng(20261202)


def synth_warm_note(freq: float, dur: float, amp: float = 0.55) -> np.ndarray:
    """Warm acoustic Rhodes + plucked string harmonic burst with crisp studio transient."""
    n = int(round(dur * SR))
    t = np.arange(n, dtype=np.float64) / SR
    # Crisp attack (5ms) + natural acoustic body decay
    att = np.minimum(1.0, t / 0.005)
    env = att * (0.72 * np.exp(-t * 4.4) + 0.28 * np.exp(-t * 1.45))
    # Fundamental + rich even/odd studio harmonics + subtle hammer transient
    sig = (
        1.00 * np.sin(2 * np.pi * freq * t)
        + 0.42 * np.sin(2 * np.pi * freq * 2.0 * t) * np.exp(-t * 5.2)
        + 0.22 * np.sin(2 * np.pi * freq * 3.0 * t) * np.exp(-t * 8.0)
        + 0.10 * np.sin(2 * np.pi * freq * 4.0 * t) * np.exp(-t * 11.5)
        + 0.06 * np.sin(2 * np.pi * freq * 5.0 * t) * np.exp(-t * 16.0)
    )
    # Soft tactile pluck transient in first 12ms
    pluck = rng.normal(0.0, 0.14, n) * np.exp(-t * 210.0)
    out = (sig * env + pluck) * amp
    # Clean 10ms tail fade so no end click
    fade = min(int(0.012 * SR), n // 4)
    out[-fade:] *= np.linspace(1.0, 0.0, fade)
    return out


def synth_chord_hit(freqs: list[float], dur: float, amp: float = 0.24) -> np.ndarray:
    n = int(round(dur * SR))
    acc = np.zeros(n, dtype=np.float64)
    for i, f in enumerate(freqs):
        # Tiny 8ms human strum offset
        off = int(round(i * 0.007 * SR))
        note = synth_warm_note(f, max(0.05, dur - i * 0.007), amp / math.sqrt(len(freqs)))
        m = min(n - off, len(note))
        if m > 0:
            acc[off : off + m] += note[:m]
    return acc


def add_mono_to_stereo(buf: np.ndarray, start_sec: float, sig: np.ndarray, pan: float = 0.0):
    i0 = int(round(start_sec * SR))
    i1 = min(len(buf), i0 + len(sig))
    if i1 <= i0:
        return
    seg = sig[: i1 - i0]
    l_gain = math.cos((pan + 1.0) * math.pi / 4.0)
    r_gain = math.sin((pan + 1.0) * math.pi / 4.0)
    buf[i0:i1, 0] += seg * l_gain
    buf[i0:i1, 1] += seg * r_gain


def synth_ui_click(freq: float = 1280.0, dur: float = 0.032, amp: float = 0.16) -> np.ndarray:
    n = int(round(dur * SR))
    t = np.arange(n, dtype=np.float64) / SR
    return (np.sin(2 * np.pi * freq * t) * 0.7 + np.sin(2 * np.pi * freq * 2.1 * t) * 0.3) * np.exp(-t * 145.0) * amp


def save_wav(path: Path, stereo: np.ndarray):
    clipped = np.clip(stereo, -0.98, 0.98)
    pcm = (clipped * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())


def main():
    # --- 1. Build studio_take_raw.wav (4.750s) ---
    # 120 BPM-like crisp rhythmic pulse (0.375s per beat):
    #   Phrase 1: 0.05s, 0.425s, 0.800s, 1.175s (ends cleanly at 1.550s!)
    #   GLARING DEAD PAUSE: 1.550s .. 3.250s (exact 1.700s of quiet -46 dBFS mic room tone!)
    #   Phrase 2: 3.250s, 3.625s, 4.000s, 4.375s (4-beat resolution cadence to 4.750s!)
    raw_dur = 4.750
    raw = np.zeros((int(round(raw_dur * SR)), 2), dtype=np.float64)
    # Subtle natural studio room tone (-46 dBFS -> 0.005 RMS) so silence looks like a real mic track
    room = rng.normal(0.0, 0.0038, raw.shape)
    raw += room

    # Phrase 1 (ascending energetic Cmaj9 studio motif)
    p1_events = [
        (0.040, [261.63, 329.63, 392.00], 0.34, 0.78, -0.08),  # Beat 1: C4 major
        (0.415, [329.63, 392.00, 493.88], 0.34, 0.72,  0.06),  # Beat 2: Em
        (0.790, [392.00, 493.88, 587.33], 0.34, 0.80, -0.05),  # Beat 3: G
        (1.165, [493.88, 587.33, 659.25], 0.35, 0.82,  0.05),  # Beat 4: B-D-E lead-in!
    ]
    # Phrase 2 (resolving studio motif, starts right at 3.250s!)
    p2_events = [
        (3.250, [523.25, 659.25, 783.99], 0.34, 0.84, -0.06),  # Beat 5: C5 high bright answer!
        (3.625, [440.00, 523.25, 659.25], 0.34, 0.76,  0.06),  # Beat 6: Am
        (4.000, [392.00, 493.88, 587.33], 0.34, 0.78, -0.04),  # Beat 7: G
        (4.375, [261.63, 329.63, 392.00, 523.25], 0.36, 0.88, 0.00),  # Beat 8: Warm Cmaj home resolve!
    ]
    for st, freqs, dur, amp, pan in p1_events + p2_events:
        add_mono_to_stereo(raw, st, synth_chord_hit(freqs, dur, amp), pan=pan)

    # Hard-quiet the exact dead-pause valley [1.550s..3.245s] to authentic -46 dBFS mic room tone
    i_gap0 = int(round(1.550 * SR))
    i_gap1 = int(round(3.245 * SR))
    xf = int(round(0.015 * SR))
    raw[i_gap0 - xf : i_gap0] *= np.linspace(1.0, 0.08, xf)[:, None]
    raw[i_gap0:i_gap1] = rng.normal(0.0, 0.0036, (i_gap1 - i_gap0, 2))

    # Normalize raw peak to exact -3.0 dBFS (0.7079)
    peak = float(np.max(np.abs(raw)))
    gain = 0.7079 / max(1e-9, peak)
    raw *= gain
    save_wav(SRC / "studio_take_raw.wav", raw)

    # --- 2. Exact PCM Ripple Cut [1.550s..3.250s] with 8ms cosine crossfade (SAME 0.0 dB GAIN!) ---
    cut0 = int(round(1.550 * SR))
    cut1 = int(round(3.250 * SR))
    fade_n = int(round(0.008 * SR))
    part_a = raw[:cut0].copy()
    part_b = raw[cut1:].copy()
    # Smooth 8ms cosine crossfade across the splice boundary
    w = 0.5 * (1.0 - np.cos(np.pi * np.linspace(0.0, 1.0, fade_n)))[:, None]
    splice_head = part_a[-fade_n:] * (1.0 - w) + part_b[:fade_n] * w
    cut = np.vstack([part_a[:-fade_n], splice_head, part_b[fade_n:]])
    save_wav(SRC / "studio_take_cut.wav", cut)

    # --- 3. Assemble 24.000000s Film Audio Track (Exact Same 0.0 dB Gain Full Before & Full After!) ---
    film_dur = 24.000
    film = np.zeros((int(round(film_dur * SR)), 2), dtype=np.float64)
    # FULL Before playback: 0.250s .. 5.000s (100% raw unmasked, includes full 1.70s pause at 1.80-3.50s!)
    b0 = int(round(0.250 * SR))
    film[b0 : b0 + len(raw)] += raw

    # Subtle tactile UI feedback clicks ONLY during quiet edit window (never masking playback!)
    add_mono_to_stereo(film, 9.35, synth_ui_click(960.0, 0.024, 0.14), pan=0.0)   # Drag start
    add_mono_to_stereo(film, 11.20, synth_ui_click(1180.0, 0.022, 0.11), pan=0.0)  # Drag release
    add_mono_to_stereo(film, 14.00, synth_ui_click(1520.0, 0.042, 0.22), pan=0.0)  # Delete ripple-cut trigger!

    # FULL After playback: 16.250s .. 19.292s (100% cut unmasked, IDENTICAL 0.0 dB gain! Crosses 1.55s seam at 17.80s!)
    a0 = int(round(16.250 * SR))
    film[a0 : a0 + len(cut)] += cut

    save_wav(SRC / "wavetrim_24s_audio.wav", film)

    meta = {
        "sample_rate": SR,
        "film_duration_sec": film_dur,
        "raw_duration_sec": round(len(raw) / SR, 4),
        "cut_duration_sec": round(len(cut) / SR, 4),
        "pause_start_sec": 1.550,
        "pause_end_sec": 3.250,
        "pause_removed_sec": 1.700,
        "raw_peak_dbfs": round(20 * math.log10(float(np.max(np.abs(raw)))), 2),
        "cut_peak_dbfs": round(20 * math.log10(float(np.max(np.abs(cut)))), 2),
        "gain_delta_db": round(20 * math.log10(float(np.max(np.abs(cut))) / float(np.max(np.abs(raw)))), 3),
        "before_play_window": [0.250, round(0.250 + len(raw) / SR, 4)],
        "after_play_window": [16.250, round(16.250 + len(cut) / SR, 4)],
        "splice_play_hit_sec": round(16.250 + 1.550, 4),
    }
    (SRC / "audio_manifest.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print("[OK] Generated redistributable studio audio + exact same-gain 18s film track:")
    print(json.dumps(meta, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
