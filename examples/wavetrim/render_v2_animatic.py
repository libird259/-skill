#!/usr/bin/env python3
"""Render WaveTrim v2 9.50s Dynamic Animatic (4-Shot Redesign) + 4 Keyframes + Current-vs-New Comparison."""
from __future__ import annotations
from pathlib import Path
import argparse
import math
import os
import subprocess
import sys
import wave
import numpy as np
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import detect_toolchain  # noqa: E402

SR = 48000
FPS = 60
TOTAL_FRAMES = 570  # 9.50s


def read_wav(p: Path) -> np.ndarray:
    with wave.open(str(p), "rb") as wf:
        raw = np.frombuffer(wf.readframes(wf.getnframes()), dtype="<i2").reshape(-1, wf.getnchannels())
        return raw.astype(np.float64) / 32768.0


def save_wav(p: Path, stereo: np.ndarray) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.round(np.clip(stereo, -0.98, 0.98) * 32767.0).astype("<i2")
    with wave.open(str(p), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())


def synth_click(freq: float, dur: float, amp: float) -> np.ndarray:
    t = np.arange(int(round(dur * SR)), dtype=np.float64) / SR
    sig = (0.7 * np.sin(2 * math.pi * freq * t) + 0.3 * np.sin(2 * math.pi * freq * 2.1 * t)) * np.exp(-t * 145.0) * amp
    return np.column_stack([sig, sig])


def build_same_gain_9_5s_audio(wt_dir: Path, out_wav: Path) -> None:
    """Exact 0.00 dB matched-gain 9.50s soundtrack using the real studio_take_raw.wav and studio_take_cut.wav."""
    raw = read_wav(wt_dir / "sources" / "studio_take_raw.wav")
    cut = read_wav(wt_dir / "sources" / "studio_take_cut.wav")
    n_tot = int(round(9.50 * SR))
    buf = np.zeros((n_tot, 2), dtype=np.float64)

    # Shot 1 (0.00-3.25s): raw[0.45s .. 3.70s] at exact 0.0 dB (unmasked!)
    r0, r1 = int(round(0.45 * SR)), int(round(3.70 * SR))
    seg1 = raw[r0:r1].copy()
    f_edge = int(0.015 * SR)
    seg1[:f_edge] *= np.linspace(0.0, 1.0, f_edge)[:, None]
    seg1[-f_edge:] *= np.linspace(1.0, 0.0, f_edge)[:, None]
    buf[0 : len(seg1)] += seg1

    # Subtle tactile UI clicks (drag start 3.85s, drag end 4.65s, Del trigger 5.18s)
    for ts, fq, d, a in [(3.85, 960.0, 0.024, 0.14), (4.65, 1180.0, 0.022, 0.11), (5.18, 1520.0, 0.040, 0.20)]:
        ck = synth_click(fq, d, a)
        i0 = int(round(ts * SR))
        buf[i0 : i0 + len(ck)] += ck

    # Shot 3E (6.22-7.95s): cut[0.80s .. 2.53s] at EXACT SAME 0.0 dB gain (crosses 1.55s seam at t=6.97s!)
    c0, c1 = int(round(0.80 * SR)), int(round(2.53 * SR))
    seg2 = cut[c0:c1].copy()
    seg2[:f_edge] *= np.linspace(0.0, 1.0, f_edge)[:, None]
    seg2[-f_edge:] *= np.linspace(1.0, 0.0, f_edge)[:, None]
    a0 = int(round(6.22 * SR))
    buf[a0 : a0 + len(seg2)] += seg2

    save_wav(out_wav, buf)


def load_font(size: int):
    try:
        return ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", size)
    except Exception:
        return ImageFont.load_default()


def build_4keyframe_strip(seq_dir: Path, out_dir: Path) -> None:
    """Save 4 full-res keyframes + 390px phone-width 4-panel silhouette test strip."""
    kfs = [
        ("k1_first_sight.png", 118, "K1 第一次看见它 · 1.95s（微距走进沉默）"),
        ("k2_understand_tool.png", 258, "K2 理解它 · 4.30s（拉回揭示真实时间轴）"),
        ("k3_see_change.png", 332, "K3 看见变化 · 5.53s（稳镜半秒右波形贴合）"),
        ("k4_remember_brand.png", 540, "K4 记住产品名 · 9.00s（波形收束品牌落版）"),
    ]
    pw, ph, pad, cap = 390, 219, 14, 30
    strip = Image.new("RGB", (pw * 2 + pad * 3, (ph + cap) * 2 + pad * 3), (12, 16, 24))
    dr = ImageDraw.Draw(strip)
    fnt = load_font(15)
    for idx, (fname, fno, label) in enumerate(kfs):
        src = seq_dir / f"frame_{fno:04d}.png"
        im = Image.open(src).convert("RGB")
        im.save(out_dir / fname)
        r, c = divmod(idx, 2)
        x = pad + c * (pw + pad)
        y = pad + r * (ph + cap + pad)
        dr.text((x + 2, y), label, fill=(230, 240, 255), font=fnt)
        strip.paste(im.resize((pw, ph), Image.Resampling.LANCZOS), (x, y + cap))
    strip.save(out_dir / "keyframes_4beat_390px.png")


def build_old_vs_new_comparison(ffmpeg: str, old_mp4: Path, new_seq: Path, new_mp4: Path, out_dir: Path) -> None:
    """Build 4x2 390px visual comparison strip + side-by-side 9.50s playable comparison MP4."""
    if not old_mp4.exists():
        return
    # Extract 4 representative beats from current 18s master for direct visual comparison:
    # Opening (2.50s), Tool/Selection (7.60s), Splice (8.60s), Ending (16.20s)
    old_beats = [
        (2.50, "现版｜开场 2.50s（整屏截图）"),
        (7.60, "现版｜框选 7.60s（近景截图）"),
        (8.60, "现版｜拼合 8.60s（已保留动作）"),
        (16.20, "现版｜收尾 16.20s（整屏+结果卡）"),
    ]
    new_beats = [
        (118, "新版｜K1 1.95s（微距走进沉默）"),
        (258, "新版｜K2 4.30s（拉回揭示工具）"),
        (332, "新版｜K3 5.53s（锁镜半秒拼合）"),
        (540, "新版｜K4 9.00s（WaveTrim 品牌落版）"),
    ]
    pw, ph, pad, cap = 390, 219, 14, 28
    canvas = Image.new("RGB", (pw * 2 + pad * 3, (ph + cap) * 4 + pad * 5), (12, 16, 24))
    dr = ImageDraw.Draw(canvas)
    fnt = load_font(15)
    for row in range(4):
        ots, olabel = old_beats[row]
        nf, nlabel = new_beats[row]
        tmp_old = out_dir / f".tmp_old_{row}.png"
        subprocess.run([ffmpeg, "-y", "-v", "error", "-ss", f"{ots:.3f}", "-i", str(old_mp4), "-frames:v", "1", str(tmp_old)], check=True)
        oim = Image.open(tmp_old).convert("RGB").resize((pw, ph), Image.Resampling.LANCZOS)
        nim = Image.open(new_seq / f"frame_{nf:04d}.png").convert("RGB").resize((pw, ph), Image.Resampling.LANCZOS)
        tmp_old.unlink(missing_ok=True)
        y = pad + row * (ph + cap + pad)
        dr.text((pad + 2, y), olabel, fill=(248, 210, 140), font=fnt)
        canvas.paste(oim, (pad, y + cap))
        dr.text((pad * 2 + pw + 2, y), nlabel, fill=(134, 239, 172), font=fnt)
        canvas.paste(nim, (pad * 2 + pw, y + cap))
    canvas.save(out_dir / "compare_old_vs_new_4beat_390px.png")

    # Also build a 9.50s side-by-side playable MP4 (Left: current v1.1 condensed 4 beats, Right: new v2 animatic with real audio!)
    # Current v1.1 condensed to exact 9.50s: [0.85..4.10 (3.25s)] + [6.50..8.00 (1.50s)] + [8.15..11.35 (3.20s)] + [15.50..17.05 (1.55s)] = 9.50s
    old_condensed = out_dir / ".tmp_old_9_5s.mp4"
    flt = (
        "[0:v]trim=start=0.85:end=4.10,setpts=PTS-STARTPTS[v0];"
        "[0:v]trim=start=6.50:end=8.00,setpts=PTS-STARTPTS[v1];"
        "[0:v]trim=start=8.15:end=11.35,setpts=PTS-STARTPTS[v2];"
        "[0:v]trim=start=15.50:end=17.05,setpts=PTS-STARTPTS[v3];"
        "[v0][v1][v2][v3]concat=n=4:v=1:a=0,fps=60[vout]"
    )
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-i", str(old_mp4),
        "-filter_complex", flt, "-map", "[vout]",
        "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p", "-r", "60",
        str(old_condensed),
    ], check=True)

    cmp_mp4 = out_dir / "compare_old_vs_new_9_5s.mp4"
    subprocess.run([
        ffmpeg, "-y", "-v", "error",
        "-i", str(old_condensed), "-i", str(new_mp4),
        "-filter_complex",
        "[0:v]scale=960:540,pad=960:1080:0:270:color=#0c1018[L];"
        "[1:v]scale=960:540,pad=960:1080:0:270:color=#0c1018[R];"
        "[L][R]hstack=inputs=2,format=yuv420p[V]",
        "-map", "[V]", "-map", "1:a:0",
        "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-r", "60",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
        "-c:a", "copy", "-t", "9.500000", "-movflags", "+faststart", str(cmp_mp4),
    ], check=True)
    old_condensed.unlink(missing_ok=True)


def main() -> None:
    os.environ["APF_DISABLE_BLENDER"] = "1"
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "build" / "wavetrim_v2_animatic")
    args = ap.parse_args()

    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    wt_dir = REPO_ROOT / "examples" / "wavetrim"
    tc = detect_toolchain.collect_report(include_blender=False, track="software")
    ffmpeg = tc["ffmpeg"]["executable"]

    audio_wav = out_dir / "wavetrim_v2_animatic_9_5s_audio.wav"
    build_same_gain_9_5s_audio(wt_dir, audio_wav)
    print(f"[1/4] Built matched-gain 9.50s audio -> {audio_wav}")

    seq_dir = out_dir / "frames"
    subprocess.run([
        "node", str(wt_dir / "capture_v2_animatic.mjs"),
        "--out", str(seq_dir),
        "--project-root", str(wt_dir),
        "--skill-dir", str(REPO_ROOT),
        "--camera-plan", str(wt_dir / "animatic_v2_camera_plan.json"),
    ], check=True)

    mp4_out = out_dir / "wavetrim_v2_animatic_9_5s.mp4"
    subprocess.run([
        ffmpeg, "-y", "-v", "error",
        "-framerate", str(FPS), "-start_number", "1", "-i", str(seq_dir / "frame_%04d.png"),
        "-i", str(audio_wav),
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", "scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p",
        "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", str(FPS),
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
        "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2",
        "-t", "9.500000", "-movflags", "+faststart", str(mp4_out),
    ], check=True)

    mp4_390 = out_dir / "wavetrim_v2_animatic_390px.mp4"
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-i", str(mp4_out),
        "-vf", "scale=390:220:flags=lanczos",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
        "-c:a", "copy", "-movflags", "+faststart", str(mp4_390),
    ], check=True)
    print(f"[2/4] Encoded 1080p60 & 390px animatic -> {mp4_out}")

    build_4keyframe_strip(seq_dir, out_dir)
    print(f"[3/4] Saved 4 keyframes & 390px silhouette strip -> {out_dir / 'keyframes_4beat_390px.png'}")

    old_mp4 = REPO_ROOT / "build" / "wavetrim_rc1" / "mp4" / "wavetrim_18s_master.mp4"
    build_old_vs_new_comparison(ffmpeg, old_mp4, seq_dir, mp4_out, out_dir)
    print(f"[4/4] Saved current-vs-new 4-beat strip & 9.50s side-by-side MP4 -> {out_dir / 'compare_old_vs_new_9_5s.mp4'}")


if __name__ == "__main__":
    main()
