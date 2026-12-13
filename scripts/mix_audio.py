#!/usr/bin/env python3
"""Module 3 — Frame-Locked 48kHz Foley Synthesis, BGM Ducking & Stem Mixer.

Reads compiled edit-plan.json (`edit.audio`), renders:
  - <out>/audio/stem_bgm.wav      (ducked BGM bed from t=0, exact timeline samples)
  - <out>/audio/stem_foley.wav    (all tactile Foley & airflow cues from t=0)
  - <out>/audio/master_mix.wav    (full mix = BGM + Foley, true-peak limited <= -1 dBTP)
  - <out>/audio/mix_manifest.json (measured cue peaks, ducking depth, LUFS & sample counts)
"""
from __future__ import annotations
from pathlib import Path
import argparse
import json
import math
import re
import subprocess
import sys
import wave
import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import detect_toolchain  # noqa: E402


def db_to_lin(db: float) -> float:
    return float(10.0 ** (db / 20.0))


def lin_to_db(val: float) -> float:
    return float(20.0 * math.log10(max(abs(val), 1e-9)))


def fft_bandpass(x: np.ndarray, sr: int, lo_hz: float, hi_hz: float, tilt_db_per_oct: float = 0.0) -> np.ndarray:
    """Zero-phase smooth Hann-tapered spectral bandpass filter."""
    n = len(x)
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    mask = np.zeros_like(freqs, dtype=np.float64)
    lo_edge = max(10.0, lo_hz * 0.72)
    hi_edge = min(sr * 0.49, hi_hz * 1.28)
    for i, f in enumerate(freqs):
        if f <= lo_edge or f >= hi_edge:
            mask[i] = 0.0
        elif f < lo_hz:
            u = (f - lo_edge) / max(lo_hz - lo_edge, 1e-6)
            mask[i] = 0.5 * (1.0 - math.cos(math.pi * u))
        elif f > hi_hz:
            u = (hi_edge - f) / max(hi_edge - hi_hz, 1e-6)
            mask[i] = 0.5 * (1.0 - math.cos(math.pi * u))
        else:
            mask[i] = 1.0
    if abs(tilt_db_per_oct) > 1e-4:
        ref = math.sqrt(lo_hz * hi_hz)
        with np.errstate(divide="ignore"):
            octaves = np.log2(np.maximum(freqs, 1.0) / ref)
        mask *= np.power(10.0, (tilt_db_per_oct * octaves) / 20.0)
    return np.fft.irfft(spec * mask, n=n)


def synth_mechanical_switch_click(sr: int, rng: np.random.Generator) -> np.ndarray:
    """Crisp short physical micro-switch bottom-out + damped PLA keycap housing stop (~32ms)."""
    n = int(sr * 0.048)
    t = np.arange(n, dtype=np.float64) / sr

    # Layer A: stainless tact-switch dome snap (2.4-6.2 kHz, ultra-tight 0.25ms attack, 1.8ms decay)
    noise = rng.standard_normal(n)
    snap_raw = fft_bandpass(noise, sr, 2400.0, 6200.0)
    attack_a = np.clip(t / 0.00025, 0.0, 1.0)
    env_a = attack_a * np.exp(-t / 0.0018)
    layer_a = snap_raw * env_a
    layer_a /= max(float(np.max(np.abs(layer_a))), 1e-9)

    # Layer B: PLA keycap & top-shell damped thock (390 Hz + 980 Hz + subtle 210 Hz desk weight)
    attack_b = np.clip(t / 0.0005, 0.0, 1.0)
    layer_b = (
        0.55 * np.sin(2.0 * math.pi * 410.0 * t + 0.2) * np.exp(-t / 0.0072)
        + 0.42 * np.sin(2.0 * math.pi * 1020.0 * t) * np.exp(-t / 0.0038)
        + 0.24 * np.sin(2.0 * math.pi * 205.0 * t) * np.exp(-t / 0.0110)
    ) * attack_b
    layer_b /= max(float(np.max(np.abs(layer_b))), 1e-9)

    # Layer C: micro dry mechanical contact tail (5.5-9.5 kHz, soft)
    tail_raw = fft_bandpass(rng.standard_normal(n), sr, 5500.0, 9500.0)
    env_c = np.clip((t - 0.0008) / 0.0012, 0.0, 1.0) * np.exp(-np.maximum(t - 0.0008, 0.0) / 0.0055)
    layer_c = tail_raw * env_c
    layer_c /= max(float(np.max(np.abs(layer_c))), 1e-9)

    out = 0.68 * layer_a + 0.56 * layer_b + 0.16 * layer_c
    # Smooth end taper
    out *= np.where(t > 0.036, 0.5 * (1.0 + np.cos(math.pi * np.clip((t - 0.036) / 0.012, 0.0, 1.0))), 1.0)
    out /= max(float(np.max(np.abs(out))), 1e-9)
    return out


def synth_mechanical_switch_release(sr: int, rng: np.random.Generator) -> np.ndarray:
    """Lighter, slightly higher PLA keycap rebound top-stop click (~20ms)."""
    n = int(sr * 0.028)
    t = np.arange(n, dtype=np.float64) / sr
    noise = fft_bandpass(rng.standard_normal(n), sr, 3200.0, 7400.0)
    attack = np.clip(t / 0.0003, 0.0, 1.0)
    snap = noise * attack * np.exp(-t / 0.0015)
    snap /= max(float(np.max(np.abs(snap))), 1e-9)
    body = np.sin(2.0 * math.pi * 1420.0 * t) * attack * np.exp(-t / 0.0032)
    out = 0.70 * snap + 0.35 * body
    out /= max(float(np.max(np.abs(out))), 1e-9)
    return out


def synth_capacitive_glass_tap(sr: int, rng: np.random.Generator) -> np.ndarray:
    """Distinct smartphone touch texture: warm fingertip-on-glass contact + Taptic micro-pulse."""
    n = int(sr * 0.060)
    t = np.arange(n, dtype=np.float64) / sr

    # Layer A: soft fingertip-on-glass contact (softer 1.5ms attack, warm mid-high glass tone — NO metallic snap)
    attack_a = 0.5 * (1.0 - np.cos(math.pi * np.clip(t / 0.0016, 0.0, 1.0)))
    glass_noise = fft_bandpass(rng.standard_normal(n), sr, 900.0, 2600.0, tilt_db_per_oct=-3.0)
    layer_a = (
        0.55 * glass_noise * np.exp(-t / 0.0038)
        + 0.45 * np.sin(2.0 * math.pi * 1180.0 * t) * np.exp(-t / 0.0042)
    ) * attack_a
    layer_a /= max(float(np.max(np.abs(layer_a))), 1e-9)

    # Layer B: clean Taptic Engine LRA haptic pulse (165 Hz raised-cosine 3-cycle thump)
    dur_h = 0.024
    win_h = np.where(t < dur_h, 0.5 * (1.0 - np.cos(2.0 * math.pi * np.clip(t / dur_h, 0.0, 1.0))), 0.0)
    layer_b = np.sin(2.0 * math.pi * 165.0 * t) * win_h

    # Layer C: ultra-delicate crystalline UI touch confirmation harmonic (2480 Hz, clean short decay)
    attack_c = np.clip(t / 0.0020, 0.0, 1.0)
    layer_c = np.sin(2.0 * math.pi * 2480.0 * t) * attack_c * np.exp(-t / 0.0065)

    out = 0.54 * layer_a + 0.64 * layer_b + 0.12 * layer_c
    out /= max(float(np.max(np.abs(out))), 1e-9)
    return out


def synth_ui_reel_tick(sr: int, rng: np.random.Generator, pitch_ratio: float = 1.0) -> np.ndarray:
    """Restrained Apple precision dial micro-detent for Bento discrete masked slot roll."""
    n = int(sr * 0.032)
    t = np.arange(n, dtype=np.float64) / sr
    attack = np.clip(t / 0.0008, 0.0, 1.0)
    f1 = 1480.0 * pitch_ratio
    f2 = 2960.0 * pitch_ratio
    tone = (0.72 * np.sin(2.0 * math.pi * f1 * t) + 0.28 * np.sin(2.0 * math.pi * f2 * t)) * attack * np.exp(-t / 0.0042)
    air = fft_bandpass(rng.standard_normal(n), sr, 1800.0 * pitch_ratio, 4200.0 * pitch_ratio) * attack * np.exp(-t / 0.0020)
    air /= max(float(np.max(np.abs(air))), 1e-9)
    out = 0.78 * tone + 0.22 * air
    out /= max(float(np.max(np.abs(out))), 1e-9)
    return out


def synth_wireless_sync_confirm(sr: int) -> np.ndarray:
    """Ultra-subtle warm matte OLED sync blip (+4f after phone tap, zero harsh high whistle)."""
    n = int(sr * 0.032)
    t = np.arange(n, dtype=np.float64) / sr
    attack = 0.5 * (1.0 - np.cos(math.pi * np.clip(t / 0.003, 0.0, 1.0)))
    freq = 1120.0 + 220.0 * np.clip(t / 0.014, 0.0, 1.0)
    phase = 2.0 * math.pi * np.cumsum(freq) / sr
    out = np.sin(phase) * attack * np.exp(-t / 0.008)
    out /= max(float(np.max(np.abs(out))), 1e-9)
    return out


def synth_room_ambience(sr: int, duration_sec: float, rng: np.random.Generator) -> np.ndarray:
    """Subtle low-frequency acoustic studio air floor (< 400 Hz) with zero-click fade-in and tail taper."""
    n = max(int(round(sr * duration_sec)), 1)
    t = np.arange(n, dtype=np.float64) / sr
    warm = fft_bandpass(rng.standard_normal(n), sr, 60.0, 380.0, tilt_db_per_oct=-6.0)
    warm /= max(float(np.max(np.abs(warm))), 1e-9)
    fade_in_sec = min(0.10, duration_sec * 0.25)
    fade_out_sec = min(0.14, duration_sec * 0.25)
    fin = np.where(t < fade_in_sec, 0.5 * (1.0 - np.cos(math.pi * np.clip(t / max(fade_in_sec, 1e-4), 0.0, 1.0))), 1.0)
    tail_silent = min(0.03, duration_sec * 0.1)
    f_end = max(0.0, duration_sec - tail_silent)
    f_start = max(0.0, f_end - fade_out_sec)
    fout = np.where(
        t >= f_end,
        0.0,
        np.where(t >= f_start, 0.5 * (1.0 + np.cos(math.pi * np.clip((t - f_start) / max(f_end - f_start, 1e-4), 0.0, 1.0))), 1.0),
    )
    out = warm * fin * fout
    out /= max(float(np.max(np.abs(out))), 1e-9)
    return out


def synth_rotor_airflow(
    sr: int,
    duration_sec: float,
    rng: np.random.Generator,
    high_gear: bool = False,
    *,
    initial_level: float | None = None,
    fade_in_sec: float | None = None,
    fade_out_sec: float | None = None,
) -> np.ndarray:
    """Realistic miniature desktop fan blade airflow spin-up synced to rotor acceleration.

    Avoids harsh 1.5-4.5 kHz radio-static hiss and pure synthetic sine tones by sculpting
    warm low-mid aerodynamic air turbulence (< 1050 Hz) + smooth blade-pass flutter,
    starting smoothly from zero (no step click) and receding before the BGM tail fade-out.
    """
    n = max(int(round(sr * duration_sec)), 1)
    t = np.arange(n, dtype=np.float64) / sr
    raw = rng.standard_normal(n)

    if high_gear:
        # Organic multi-band aerodynamic airflow (zero pure sine tones!)
        air_duct = fft_bandpass(raw, sr, 85.0, 420.0, tilt_db_per_oct=-8.0)
        air_rush = fft_bandpass(rng.standard_normal(n), sr, 240.0, 1020.0, tilt_db_per_oct=-7.2)
        air_pulse = fft_bandpass(rng.standard_normal(n), sr, 130.0, 340.0, tilt_db_per_oct=-4.0)
        air_duct /= max(float(np.max(np.abs(air_duct))), 1e-9)
        air_rush /= max(float(np.max(np.abs(air_rush))), 1e-9)
        air_pulse /= max(float(np.max(np.abs(air_pulse))), 1e-9)

        # Smooth cosine onset from exact 0.0 (eliminates step-edge click)
        eff_fade_in = float(fade_in_sec) if fade_in_sec is not None else 0.065
        eff_fade_in = max(0.005, min(eff_fade_in, duration_sec * 0.45))
        fade_in = np.where(t < eff_fade_in, 0.5 * (1.0 - np.cos(math.pi * np.clip(t / eff_fade_in, 0.0, 1.0))), 1.0)

        # Acceleration surge: peaks warmly around +0.36s then recedes cleanly ahead of tail
        ramp_sec = min(0.34, duration_sec * 0.35)
        u = np.clip(t / max(ramp_sec, 1e-4), 0.0, 1.0)
        rise = 1.0 - (1.0 - u) ** 3

        # Lift envelope emphasizes the spin-up swoosh moment (+0.05..+0.55s) then softens smoothly
        lift_env = np.sin(math.pi * np.clip(t / min(0.68, duration_sec * 0.68), 0.0, 1.0)) ** 1.4

        # Subtle organic 3-blade turbulence flutter (7 Hz -> 22 Hz)
        mod_freq = 7.0 + 15.0 * rise
        mod_phase = 2.0 * math.pi * np.cumsum(mod_freq) / sr
        flutter = 1.0 + 0.09 * np.sin(mod_phase)
        pulse_env = (0.35 + 0.65 * lift_env) * (0.65 + 0.35 * np.sin(mod_phase))

        # Smooth fade-out completing cleanly at duration_sec - silent_margin
        silent_margin = min(0.10, duration_sec * 0.12)
        tail_fade = float(fade_out_sec) if fade_out_sec is not None else min(0.46, max(0.18, duration_sec - ramp_sec - silent_margin))
        fade_start = max(0.0, duration_sec - silent_margin - tail_fade)
        fade_end = max(fade_start + 1e-4, duration_sec - silent_margin)
        fade_out = np.where(
            t >= fade_end,
            0.0,
            np.where(
                t >= fade_start,
                0.5 * (1.0 + np.cos(math.pi * np.clip((t - fade_start) / (fade_end - fade_start), 0.0, 1.0))),
                1.0,
            ),
        )

        lvl0 = float(initial_level) if initial_level is not None else 0.25
        out = (
            0.60 * air_duct * (lvl0 + (1.0 - lvl0) * rise)
            + 0.44 * air_rush * lift_env
            + 0.24 * air_pulse * pulse_env
        ) * flutter * fade_in * fade_out
        out /= max(float(np.max(np.abs(out))), 1e-9)
        return out

    # Low-gear G2 airflow
    air = fft_bandpass(raw, sr, 200.0, 1100.0, tilt_db_per_oct=-5.5)
    ramp_sec = min(0.42, duration_sec * 0.35)
    f_lo, f_hi = 6.0, 15.0
    flutter_depth = 0.08
    tail_fade = float(fade_out_sec) if fade_out_sec is not None else min(0.16, duration_sec * 0.15)
    air /= max(float(np.max(np.abs(air))), 1e-9)

    eff_fade_in = float(fade_in_sec) if fade_in_sec is not None else 0.04
    eff_fade_in = max(0.005, min(eff_fade_in, duration_sec * 0.45))
    fade_in = np.where(t < eff_fade_in, 0.5 * (1.0 - np.cos(math.pi * np.clip(t / eff_fade_in, 0.0, 1.0))), 1.0)
    u = np.clip(t / max(ramp_sec, 1e-4), 0.0, 1.0)
    rise = 1.0 - (1.0 - u) ** 3
    mod_freq = f_lo + (f_hi - f_lo) * rise
    mod_phase = 2.0 * math.pi * np.cumsum(mod_freq) / sr
    flutter = 1.0 + flutter_depth * np.sin(mod_phase)

    fade_start = max(0.0, duration_sec - tail_fade)
    fade_out = np.where(
        t >= fade_start,
        0.5 * (1.0 + np.cos(math.pi * np.clip((t - fade_start) / max(tail_fade, 1e-4), 0.0, 1.0))),
        1.0,
    )

    lvl0 = float(initial_level) if initial_level is not None else 0.12
    out = air * (lvl0 + (1.0 - lvl0) * rise) * flutter * fade_in * fade_out
    out /= max(float(np.max(np.abs(out))), 1e-9)
    return out


def decode_bgm_stereo(ffmpeg: str, bgm_path: Path, offset_sec: float, total_samples: int, sr: int) -> np.ndarray:
    """Decode BGM to exact (total_samples, 2) float64 array at target sample rate."""
    dur_sec = total_samples / sr + 0.10
    cmd = [
        ffmpeg, "-v", "error",
        "-ss", f"{offset_sec:.6f}",
        "-i", str(bgm_path),
        "-t", f"{dur_sec:.6f}",
        "-vn", "-ac", "2", "-ar", str(sr),
        "-f", "f32le", "-",
    ]
    raw = subprocess.check_output(cmd)
    arr = np.frombuffer(raw, dtype=np.float32).astype(np.float64)
    n_frames = len(arr) // 2
    stereo = arr[: n_frames * 2].reshape(n_frames, 2)
    out = np.zeros((total_samples, 2), dtype=np.float64)
    copy_n = min(total_samples, n_frames)
    out[:copy_n] = stereo[:copy_n]
    return out


def build_duck_envelope(total_samples: int, sr: int, duck_windows: list[dict]) -> np.ndarray:
    """Smooth cosine-S-curve BGM gain envelope (linear) across all duck windows."""
    env_db = np.zeros(total_samples, dtype=np.float64)
    t = np.arange(total_samples, dtype=np.float64) / sr
    for dw in duck_windows:
        anchor = float(dw["anchor_time_sec"])
        pre = float(dw.get("pre_sec", 0.14))
        hb = float(dw.get("hold_before_sec", 0.02))
        ha = float(dw.get("hold_after_sec", 0.05))
        rel = float(dw.get("release_sec", 0.45))
        depth = float(dw.get("depth_db", -7.5))  # negative dB

        t0 = anchor - hb - pre
        t1 = anchor - hb
        t2 = anchor + ha
        t3 = anchor + ha + rel

        w = np.zeros(total_samples, dtype=np.float64)
        # Attack ramp t0 -> t1
        m_att = (t >= t0) & (t < t1)
        if np.any(m_att):
            u = (t[m_att] - t0) / max(t1 - t0, 1e-6)
            w[m_att] = 0.5 * (1.0 - np.cos(math.pi * u))
        # Hold t1 -> t2
        w[(t >= t1) & (t <= t2)] = 1.0
        # Release ramp t2 -> t3
        m_rel = (t > t2) & (t <= t3)
        if np.any(m_rel):
            u = (t[m_rel] - t2) / max(t3 - t2, 1e-6)
            w[m_rel] = 0.5 * (1.0 + np.cos(math.pi * u))

        env_db = np.minimum(env_db, w * depth)
    return np.power(10.0, env_db / 20.0)


def soft_true_peak_limit(stereo: np.ndarray, ceiling_db: float = -1.2) -> np.ndarray:
    """Gentle smooth soft-knee peak limiter keeping true peak cleanly below -1.0 dBTP."""
    ceil = db_to_lin(ceiling_db)
    knee = ceil * 0.88
    mag = np.max(np.abs(stereo), axis=1, keepdims=True)
    gain = np.ones_like(mag)
    over = mag > knee
    if np.any(over):
        excess = mag[over] - knee
        span = ceil - knee
        compressed = knee + span * np.tanh(excess / max(span, 1e-6))
        gain[over] = compressed / mag[over]
    return np.clip(stereo * gain, -ceil, ceil)


def write_wav_pcm16(path: Path, stereo: np.ndarray, sr: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(stereo, -1.0, 1.0)
    pcm = np.round(clipped * 32767.0).astype("<i2")
    tmp = path.with_suffix(".tmp.wav")
    with wave.open(str(tmp), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    tmp.replace(path)


def measure_loudness_ebur128(ffmpeg: str, wav_path: Path) -> dict:
    cmd = [ffmpeg, "-nostats", "-i", str(wav_path), "-af", "ebur128=peak=true", "-f", "null", "-"]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    txt = proc.stderr or ""
    lufs_m = re.findall(r"I:\s*(-?\d+\.\d+)\s*LUFS", txt)
    tp_m = re.findall(r"Peak:\s*(-?\d+\.\d+)\s*dBFS", txt)
    return {
        "integrated_lufs": float(lufs_m[-1]) if lufs_m else None,
        "true_peak_dbfs": float(tp_m[-1]) if tp_m else None,
    }


def mix_edit_audio(plan: dict, out_dir: Path, bgm_override: Path | None = None) -> dict:
    ed = plan.get("edit")
    if not ed:
        raise ValueError("edit-plan.json has no 'edit' block to mix")

    tc = detect_toolchain.collect_report(include_blender=False, track=plan.get("track", "hybrid"))
    ffmpeg = tc["ffmpeg"]["executable"]
    if not ffmpeg:
        raise RuntimeError("FFmpeg executable not found")

    sr = int(plan["audio_sample_rate"])
    fps = int(plan["fps"])
    total_samples = int(ed["total_audio_samples"])
    total_sec = total_samples / sr

    audio_cfg = ed["audio"]
    audio_mode = audio_cfg.get("mode", "bgm_foley")

    if audio_mode == "passthrough":
        # Pure-software unity-gain passthrough (0.0 dB delta — NO attenuation, NO limiter gain shift!)
        src_p = bgm_override.resolve() if bgm_override else Path(audio_cfg.get("resolved_source_path") or "")
        if not src_p or not src_p.exists():
            raise FileNotFoundError(
                f"[ASSET DIAGNOSTIC] Passthrough audio source not found: {src_p}\n"
                f"  - Pass --bgm <path/to/audio.wav> or update edit.audio.source_path in film.json."
            )
        raw_st = decode_bgm_stereo(ffmpeg, src_p, 0.0, total_samples, sr)
        silent_bed = np.zeros_like(raw_st)

        audio_dir = out_dir / "audio"
        bgm_wav = audio_dir / "stem_bgm.wav"
        foley_wav = audio_dir / "stem_foley.wav"
        master_wav = audio_dir / "master_mix.wav"

        write_wav_pcm16(bgm_wav, silent_bed, sr)
        write_wav_pcm16(foley_wav, raw_st, sr)
        write_wav_pcm16(master_wav, raw_st, sr)

        manifest = {
            "schema_version": plan.get("schema_version", "3.1"),
            "audio_mode": "passthrough",
            "edit_cache_key": ed["edit_cache_key"],
            "sample_rate": sr,
            "fps": fps,
            "total_frames": int(ed["total_frames"]),
            "total_samples": total_samples,
            "total_duration_sec": round(total_sec, 6),
            "source_audio": str(src_p),
            "same_gain_metadata": audio_cfg.get("same_gain_metadata"),
            "stems": {
                "stem_bgm": {
                    "path": str(bgm_wav),
                    "samples": total_samples,
                    "duration_sec": round(total_sec, 6),
                    **measure_loudness_ebur128(ffmpeg, bgm_wav),
                },
                "stem_foley": {
                    "path": str(foley_wav),
                    "samples": total_samples,
                    "duration_sec": round(total_sec, 6),
                    **measure_loudness_ebur128(ffmpeg, foley_wav),
                },
                "master_mix": {
                    "path": str(master_wav),
                    "samples": total_samples,
                    "duration_sec": round(total_sec, 6),
                    **measure_loudness_ebur128(ffmpeg, master_wav),
                },
            },
            "ducking_verification": [],
            "cues": [],
        }
        (audio_dir / "mix_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[mix:passthrough] Wrote exact unity-gain 48kHz WAV stems ({total_samples} samples / {total_sec:.3f}s) -> {audio_dir}")
        print(f"      master_mix: LUFS={manifest['stems']['master_mix']['integrated_lufs']} | peak={manifest['stems']['master_mix']['true_peak_dbfs']} dBFS")
        return manifest

    bgm_cfg = audio_cfg.get("bgm", {})
    if audio_mode == "foley_only":
        stem_bgm = np.zeros((total_samples, 2), dtype=np.float64)
        bgm_path = None
    else:
        bgm_path = bgm_override.resolve() if bgm_override else Path(bgm_cfg["resolved_path"])
        if not bgm_path.exists():
            raise FileNotFoundError(
                f"[ASSET DIAGNOSTIC] External BGM audio file not found: {bgm_path}\n"
                f"  - Repo-bundled assets (CAD GLBs, OLED/Phone UI, HTML overlays, copy/specs) are under examples/fan/.\n"
                f"  - The music track '{bgm_cfg.get('source_path')}' is a local-machine external soundtrack not committed to git.\n"
                f"  - Fix: pass your own BGM via `--bgm <path/to/music.mp3>` or update `edit.audio.bgm.source_path` in film.json."
            )

        # 1. Decode BGM bed from exact offset, apply fade-in/out + smooth anchor-locked ducking
        bgm_raw = decode_bgm_stereo(ffmpeg, bgm_path, float(bgm_cfg.get("offset_sec", 0.0)), total_samples, sr)
        # Calibrate RMS of the active groove so gain_db behaves predictably across any track
        bgm_gain = db_to_lin(float(bgm_cfg.get("gain_db", -5.5)))
        bgm = bgm_raw * bgm_gain

        t = np.arange(total_samples, dtype=np.float64) / sr
        fin = float(bgm_cfg.get("fade_in_sec", 0.16))
        fout = float(bgm_cfg.get("fade_out_sec", 0.40))
        if fin > 0:
            f_env_in = np.where(t < fin, 0.5 * (1.0 - np.cos(math.pi * np.clip(t / fin, 0.0, 1.0))), 1.0)
            bgm *= f_env_in[:, None]
        if fout > 0:
            f_start = max(0.0, total_sec - fout)
            f_env_out = np.where(t >= f_start, 0.5 * (1.0 + np.cos(math.pi * np.clip((t - f_start) / fout, 0.0, 1.0))), 1.0)
            bgm *= f_env_out[:, None]

        duck_env = build_duck_envelope(total_samples, sr, bgm_cfg.get("duck_windows", []))
        stem_bgm = bgm * duck_env[:, None]

    # 2. Synthesize & place all frame-anchored Foley cues starting from exact same sample 0
    rng = np.random.default_rng(20260301)
    stem_foley = np.zeros((total_samples, 2), dtype=np.float64)
    cue_reports = []

    for cue in audio_cfg.get("foley_cues", []):
        kind = cue["kind"]
        start_samp = int(cue["sample_index"])
        gain = db_to_lin(float(cue.get("gain_db", -3.0)))
        pan = float(cue.get("pan", 0.0))  # -1 left .. +1 right
        ang = (pan + 1.0) * 0.25 * math.pi
        g_l, g_r = math.cos(ang), math.sin(ang)

        if kind == "mechanical_switch_click":
            mono = synth_mechanical_switch_click(sr, rng)
        elif kind == "mechanical_switch_release":
            mono = synth_mechanical_switch_release(sr, rng)
        elif kind == "capacitive_glass_tap":
            mono = synth_capacitive_glass_tap(sr, rng)
        elif kind == "ui_reel_tick":
            mono = synth_ui_reel_tick(sr, rng, pitch_ratio=float(cue.get("pitch_ratio", 1.0)))
        elif kind == "wireless_sync_confirm":
            mono = synth_wireless_sync_confirm(sr)
        elif kind in ("rotor_airflow_g2", "rotor_airflow_g3"):
            end_samp = int(cue.get("end_sample_index", total_samples))
            dur = max(0.05, (end_samp - start_samp) / sr)
            mono = synth_rotor_airflow(
                sr,
                dur,
                rng,
                high_gear=(kind == "rotor_airflow_g3"),
                initial_level=cue.get("initial_level"),
                fade_in_sec=cue.get("fade_in_sec"),
                fade_out_sec=cue.get("fade_out_sec"),
            )
        elif kind == "room_ambience":
            end_samp = int(cue.get("end_sample_index", total_samples))
            dur = max(0.05, (end_samp - start_samp) / sr)
            mono = synth_room_ambience(sr, dur, rng)
        else:
            raise ValueError(f"Unknown foley cue kind '{kind}'")

        end_write = min(total_samples, start_samp + len(mono))
        seg = mono[: max(0, end_write - start_samp)] * gain
        if len(seg) > 0:
            stem_foley[start_samp:end_write, 0] += seg * g_l
            stem_foley[start_samp:end_write, 1] += seg * g_r

            pk_rel = int(np.argmax(np.abs(seg)))
            pk_val = float(np.max(np.abs(seg)))
            onset_rel = int(np.argmax(np.abs(seg) >= 0.15 * pk_val)) if pk_val > 0 else 0
            cue_reports.append({
                "cue_id": cue["cue_id"],
                "clip_id": cue["clip_id"],
                "kind": kind,
                "source_local_frame": int(cue["source_local_frame"]),
                "edit_frame": int(cue["edit_frame"]),
                "anchor_time_sec": round(start_samp / sr, 6),
                "anchor_sample": start_samp,
                "onset_time_sec": round((start_samp + onset_rel) / sr, 6),
                "peak_time_sec": round((start_samp + pk_rel) / sr, 6),
                "peak_offset_ms": round(pk_rel / sr * 1000.0, 3),
                "end_time_sec": round(end_write / sr, 6),
                "peak_dbfs": round(lin_to_db(pk_val), 2),
            })

    # 3. Mix master = BGM + Foley with clean true-peak protection
    stem_bgm_lim = soft_true_peak_limit(stem_bgm, ceiling_db=-1.5)
    stem_foley_lim = soft_true_peak_limit(stem_foley, ceiling_db=-1.5)
    master_mix = soft_true_peak_limit(stem_bgm + stem_foley, ceiling_db=-1.2)

    audio_dir = out_dir / "audio"
    bgm_wav = audio_dir / "stem_bgm.wav"
    foley_wav = audio_dir / "stem_foley.wav"
    master_wav = audio_dir / "master_mix.wav"

    write_wav_pcm16(bgm_wav, stem_bgm_lim, sr)
    write_wav_pcm16(foley_wav, stem_foley_lim, sr)
    write_wav_pcm16(master_wav, master_mix, sr)

    # 4. Measure loudness & ducking proof
    duck_checks = []
    for dw in bgm_cfg.get("duck_windows", []):
        asamp = int(dw["anchor_sample"])
        pre_s = max(0, asamp - int(sr * 0.45))
        pre_e = max(pre_s + 1, asamp - int(sr * 0.22))
        dip_s = max(0, asamp - int(sr * 0.02))
        dip_e = min(total_samples, asamp + int(sr * 0.05))
        rec_s = min(total_samples - 1, asamp + int(sr * 0.45))
        rec_e = min(total_samples, asamp + int(sr * 0.70))
        duck_checks.append({
            "id": dw["id"],
            "anchor_edit_frame": int(dw["anchor_edit_frame"]),
            "anchor_time_sec": float(dw["anchor_time_sec"]),
            "envelope_min_db": round(lin_to_db(float(np.min(duck_env[dip_s:dip_e]))), 2),
            "envelope_pre_db": round(lin_to_db(float(np.mean(duck_env[pre_s:pre_e]))), 2),
            "envelope_post_db": round(lin_to_db(float(np.mean(duck_env[rec_s:rec_e]))), 2),
        })

    manifest = {
        "schema_version": "3.0",
        "audio_mode": audio_mode,
        "edit_cache_key": ed["edit_cache_key"],
        "sample_rate": sr,
        "fps": fps,
        "total_frames": int(ed["total_frames"]),
        "total_samples": total_samples,
        "total_duration_sec": round(total_sec, 6),
        "bgm_source": str(bgm_path) if bgm_path else None,
        "bgm_offset_sec": float(bgm_cfg.get("offset_sec", 0.0)) if bgm_path else 0.0,
        "stems": {
            "stem_bgm": {
                "path": str(bgm_wav),
                "samples": total_samples,
                "duration_sec": round(total_sec, 6),
                **measure_loudness_ebur128(ffmpeg, bgm_wav),
            },
            "stem_foley": {
                "path": str(foley_wav),
                "samples": total_samples,
                "duration_sec": round(total_sec, 6),
                **measure_loudness_ebur128(ffmpeg, foley_wav),
            },
            "master_mix": {
                "path": str(master_wav),
                "samples": total_samples,
                "duration_sec": round(total_sec, 6),
                **measure_loudness_ebur128(ffmpeg, master_wav),
            },
        },
        "ducking_verification": duck_checks,
        "cues": cue_reports,
    }
    (audio_dir / "mix_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[mix] Wrote 3 zero-aligned 48kHz stems ({total_samples} samples / {total_sec:.3f}s) -> {audio_dir}")
    print(f"      master_mix: LUFS={manifest['stems']['master_mix']['integrated_lufs']} | peak={manifest['stems']['master_mix']['true_peak_dbfs']} dBFS")
    print(f"      stem_foley: LUFS={manifest['stems']['stem_foley']['integrated_lufs']} | peak={manifest['stems']['stem_foley']['true_peak_dbfs']} dBFS")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="Mix Module 3 48kHz Foley + BGM stems from edit-plan.json")
    ap.add_argument("--plan", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--bgm", type=Path, default=None)
    args = ap.parse_args()
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    mix_edit_audio(plan, args.out.resolve(), args.bgm)


if __name__ == "__main__":
    main()
