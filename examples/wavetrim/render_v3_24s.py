#!/usr/bin/env python3
"""Render WaveTrim v3 24.00s Full-Speed Dynamic Animatic + 390px + 9s Opening A/B + Speed/Playhead Chart + 4 Keyframes."""
from __future__ import annotations
from pathlib import Path
import argparse
import json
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
TOTAL_FRAMES = 1440  # 24.00s
OPENING_AB_FRAMES = 540  # 9.00s (0-5.20s travel + 5.20-7.70s pullback + 7.70-9.00s landing settle)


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


def build_same_gain_24s_audio(wt_dir: Path, out_wav: Path) -> None:
    """Exact 0.00 dB matched-gain 24.00s audio: FULL 4.750s raw Before + FULL 3.042s cut After."""
    raw = read_wav(wt_dir / "sources" / "studio_take_raw.wav")
    cut = read_wav(wt_dir / "sources" / "studio_take_cut.wav")
    buf = np.zeros((int(round(24.00 * SR)), 2), dtype=np.float64)

    # FULL Before playback: 0.250s .. 5.000s (exact 0.0 dB, unmasked!)
    b0 = int(round(0.250 * SR))
    buf[b0 : b0 + len(raw)] += raw

    # Subtle tactile UI clicks ONLY during quiet edit beats
    for ts, fq, d, a in [(9.35, 960.0, 0.024, 0.14), (11.20, 1180.0, 0.022, 0.11), (14.00, 1520.0, 0.042, 0.22)]:
        ck = synth_click(fq, d, a)
        i0 = int(round(ts * SR))
        buf[i0 : i0 + len(ck)] += ck

    # FULL After playback: 16.250s .. 19.292s (exact SAME 0.0 dB gain, crosses 1.55s seam at 17.800s!)
    a0 = int(round(16.250 * SR))
    buf[a0 : a0 + len(cut)] += cut

    save_wav(out_wav, buf)


def encode_mp4(ffmpeg: str, seq_dir: Path, audio_wav: Path, out_mp4: Path, dur_sec: float, ss_audio: float = 0.0, out_390: Path | None = None) -> None:
    subprocess.run([
        ffmpeg, "-y", "-v", "error",
        "-framerate", str(FPS), "-start_number", "1", "-i", str(seq_dir / "frame_%04d.png"),
        "-ss", f"{ss_audio:.6f}", "-t", f"{dur_sec:.6f}", "-i", str(audio_wav),
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", "scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p",
        "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", str(FPS),
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
        "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2",
        "-t", f"{dur_sec:.6f}", "-movflags", "+faststart", str(out_mp4),
    ], check=True)
    if out_390:
        subprocess.run([
            ffmpeg, "-y", "-v", "error", "-i", str(out_mp4),
            "-vf", "scale=390:220:flags=lanczos",
            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS),
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
            "-c:a", "copy", "-movflags", "+faststart", str(out_390),
        ], check=True)


def load_font(size: int):
    try:
        return ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", size)
    except Exception:
        return ImageFont.load_default()


def plot_speed_and_playhead_chart(tel_a_path: Path, tel_b_path: Path, out_png: Path) -> None:
    """Plot clean 2-panel diagram: Camera Speed (A linear vs B fluid curve) + Playhead Time + Selection/Splice markers."""
    tel_a = json.loads(tel_a_path.read_text(encoding="utf-8"))["frames"]
    tel_b = json.loads(tel_b_path.read_text(encoding="utf-8"))["frames"]

    W, H = 1600, 860
    im = Image.new("RGB", (W, H), (14, 18, 27))
    dr = ImageDraw.Draw(im)
    f_title = load_font(22)
    f_sub = load_font(15)
    f_lbl = load_font(13)

    dr.text((40, 22), "WaveTrim 24s 运镜速度曲线（A 匀速对照 vs B 新速度曲线）与播放头 / 选区时刻对照图", fill=(238, 244, 255), font=f_title)
    dr.text((40, 54), "青色实线 = B 新速度曲线（慢起漂移 → 追峰 → 入空白提前收速 → 前半利落拉回/后半长收速 → 精剪/回放锁死 0 px/s） | 橙色虚线 = A 匀速对照（0–9s）", fill=(160, 178, 204), font=f_sub)

    padL, padR = 88, 48
    plotW = W - padL - padR
    p1Y0, p1Y1 = 104, 460
    p2Y0, p2Y1 = 528, 790
    max_t = 24.0
    max_spd = max(900.0, max(x["cam_speed_px_s"] for x in tel_b) * 1.12)

    def tx(t: float) -> int:
        return int(round(padL + (t / max_t) * plotW))

    def sy(v: float) -> int:
        return int(round(p1Y1 - (min(max_spd, v) / max_spd) * (p1Y1 - p1Y0)))

    def py(ph: float) -> int:
        return int(round(p2Y1 - (min(5.0, ph) / 5.0) * (p2Y1 - p2Y0)))

    # Shaded story windows across both charts
    bands = [
        (1.80, 3.50, (66, 44, 18), "原始停顿 1.70s"),
        (9.35, 11.20, (58, 46, 20), "框选 9.35-11.20s"),
        (13.95, 14.65, (18, 56, 48), "0.5s拼合"),
        (16.25, 19.29, (18, 44, 62), "剪后完整回放"),
        (20.60, 24.00, (36, 42, 58), "波峰收进品牌"),
    ]
    for t0, t1, col, name in bands:
        x0, x1 = tx(t0), tx(t1)
        dr.rectangle((x0, p1Y0, x1, p1Y1), fill=col)
        dr.rectangle((x0, p2Y0, x1, p2Y1), fill=col)
        dr.text((x0 + 6, p1Y0 + 6), name, fill=(210, 224, 242), font=f_lbl)

    # Panel frames & gridlines
    for y0, y1 in [(p1Y0, p1Y1), (p2Y0, p2Y1)]:
        dr.rectangle((padL, y0, W - padR, y1), outline=(72, 88, 114), width=2)
    for sec in range(0, 25, 2):
        x = tx(float(sec))
        dr.line((x, p1Y0, x, p1Y1), fill=(42, 52, 68), width=1)
        dr.line((x, p2Y0, x, p2Y1), fill=(42, 52, 68), width=1)
        dr.text((x - 10, p2Y1 + 10), f"{sec}s", fill=(180, 196, 218), font=f_lbl)

    for v in range(0, int(max_spd) + 1, 250):
        y = sy(float(v))
        dr.line((padL, y, W - padR, y), fill=(42, 52, 68), width=1)
        dr.text((16, y - 8), f"{v} px/s", fill=(165, 182, 205), font=f_lbl)
    dr.text((padL + 8, p1Y0 - 24), "相机综合速度（px/s）", fill=(216, 228, 245), font=f_sub)

    for ph in [0, 1, 2, 3, 4, 5]:
        y = py(float(ph))
        dr.line((padL, y, W - padR, y), fill=(42, 52, 68), width=1)
        dr.text((28, y - 8), f"{ph}.0s", fill=(165, 182, 205), font=f_lbl)
    dr.text((padL + 8, p2Y0 - 24), "音频播放头位置（秒 · 1:1 真实音频时钟）", fill=(216, 228, 245), font=f_sub)

    # Plot A (linear opening 0-9s) in amber dashed
    pts_a = [(tx(x["t"]), sy(x["cam_speed_px_s"])) for x in tel_a]
    for i in range(0, len(pts_a) - 4, 6):
        dr.line((pts_a[i], pts_a[min(len(pts_a) - 1, i + 3)]), fill=(245, 158, 11), width=3)

    # Plot B (full 24s fluid curve) in bright teal solid
    pts_b = [(tx(x["t"]), sy(x["cam_speed_px_s"])) for x in tel_b]
    dr.line(pts_b, fill=(45, 212, 191), width=3)

    # Plot Playhead time (coral-red solid)
    pts_ph = [(tx(x["t"]), py(x["playhead_sec"])) for x in tel_b]
    dr.line(pts_ph, fill=(239, 68, 68), width=3)

    # Key vertical event pins
    for ts, lbl, col in [
        (7.70, "拉回落稳 7.70s", (148, 163, 184)),
        (9.35, "选区开始 9.35s", (251, 191, 36)),
        (14.15, "右波形滑入 14.15s", (52, 211, 153)),
        (17.80, "播放头过缝 17.80s", (56, 189, 248)),
    ]:
        x = tx(ts)
        dr.line((x, p1Y0, x, p2Y1), fill=col, width=2)
        dr.text((x + 5, p1Y1 - 24), lbl, fill=col, font=f_lbl)

    im.save(out_png)


def build_4keyframes_and_morph_strip(seq_b: Path, out_dir: Path) -> None:
    kfs = [
        ("k1_first_sight.png", 160, "K1 第一次看见它 · 2.67s（微距进入沉默）"),
        ("k2_understand_tool.png", 525, "K2 理解它 · 8.75s（拉回落稳认出 WaveTrim）"),
        ("k3_see_change.png", 863, "K3 看见变化 · 14.38s（锁镜半秒右波形贴合）"),
        ("k4_remember_brand.png", 1390, "K4 记住产品名 · 23.17s（真实波峰收进品牌图形）"),
    ]
    pw, ph, pad, cap = 390, 219, 14, 30
    strip = Image.new("RGB", (pw * 2 + pad * 3, (ph + cap) * 2 + pad * 3), (12, 16, 24))
    dr = ImageDraw.Draw(strip)
    fnt = load_font(15)
    for idx, (fname, fno, label) in enumerate(kfs):
        im = Image.open(seq_b / f"frame_{fno:04d}.png").convert("RGB")
        im.save(out_dir / fname)
        r, c = divmod(idx, 2)
        x = pad + c * (pw + pad)
        y = pad + r * (ph + cap + pad)
        dr.text((x + 2, y), label, fill=(230, 240, 255), font=fnt)
        strip.paste(im.resize((pw, ph), Image.Resampling.LANCZOS), (x, y + cap))
    strip.save(out_dir / "keyframes_v3_4beat_390px.png")

    # 5-frame Shot 6 real-PCM waveform-to-brand morph progression strip!
    morph_beats = [
        (1236, "20.60s 剪后真实波峰"),
        (1266, "21.10s 背景退场·留核心波峰"),
        (1292, "21.53s 真实波峰弧线收束"),
        (1322, "22.03s 落入徽标·字标浮现"),
        (1380, "23.00s WaveTrim 品牌定格"),
    ]
    mw, mh = 320, 180
    mstrip = Image.new("RGB", (mw * 5 + pad * 6, mh + cap + pad * 2), (12, 16, 24))
    mdr = ImageDraw.Draw(mstrip)
    mfnt = load_font(14)
    for i, (fno, lbl) in enumerate(morph_beats):
        im = Image.open(seq_b / f"frame_{fno:04d}.png").convert("RGB").resize((mw, mh), Image.Resampling.LANCZOS)
        x = pad + i * (mw + pad)
        mdr.text((x + 2, pad), lbl, fill=(228, 238, 252), font=mfnt)
        mstrip.paste(im, (x, pad + cap))
    mstrip.save(out_dir / "shot6_waveform_morph_strip.png")


def main() -> None:
    os.environ["APF_DISABLE_BLENDER"] = "1"
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "build" / "wavetrim_v3_24s")
    args = ap.parse_args()

    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    wt_dir = REPO_ROOT / "examples" / "wavetrim"
    tc = detect_toolchain.collect_report(include_blender=False, track="software")
    ffmpeg = tc["ffmpeg"]["executable"]

    audio_wav = out_dir / "wavetrim_v3_24s_audio.wav"
    build_same_gain_24s_audio(wt_dir, audio_wav)
    print(f"[1/5] Built exact 0.00 dB matched-gain 24.00s audio -> {audio_wav}")

    # Capture full 24s B (new fluid speed curve + true morph)
    seq_b = out_dir / "frames_B_24s"
    tel_b = out_dir / "telemetry_B_24s.json"
    subprocess.run([
        "node", str(wt_dir / "capture_v3_24s.mjs"),
        "--out", str(seq_b),
        "--project-root", str(wt_dir),
        "--skill-dir", str(REPO_ROOT),
        "--camera-plan", str(wt_dir / "camera_plan_24s_B_fluid.json"),
        "--telemetry-out", str(tel_b),
    ], check=True)

    # Capture 9s Opening A (linear baseline control, 0..540f, includes pullback & settle!)
    seq_a = out_dir / "frames_A_open9s"
    tel_a = out_dir / "telemetry_A_open9s.json"
    subprocess.run([
        "node", str(wt_dir / "capture_v3_24s.mjs"),
        "--out", str(seq_a),
        "--project-root", str(wt_dir),
        "--skill-dir", str(REPO_ROOT),
        "--camera-plan", str(wt_dir / "camera_plan_24s_A_linear_opening.json"),
        "--start-frame", "0",
        "--end-frame", str(OPENING_AB_FRAMES),
        "--telemetry-out", str(tel_a),
    ], check=True)

    # Encode 24s full roughcut + 390px
    mp4_24s = out_dir / "wavetrim_v3_24s_roughcut.mp4"
    mp4_390 = out_dir / "wavetrim_v3_24s_390px.mp4"
    encode_mp4(ffmpeg, seq_b, audio_wav, mp4_24s, 24.00, 0.0, mp4_390)
    print(f"[2/5] Encoded 24s roughcut & 390px -> {mp4_24s}")

    # Encode Opening 9s A (linear) & B (fluid) + side-by-side 9s compare MP4!
    mp4_a9 = out_dir / "ab_opening_A_linear_9s.mp4"
    mp4_b9 = out_dir / "ab_opening_B_fluid_speed_9s.mp4"
    encode_mp4(ffmpeg, seq_a, audio_wav, mp4_a9, 9.00, 0.0)
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-i", str(mp4_24s),
        "-t", "9.000000", "-c", "copy", "-movflags", "+faststart", str(mp4_b9),
    ], check=True)
    mp4_ab_cmp = out_dir / "ab_opening_compare_9s.mp4"
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-i", str(mp4_a9), "-i", str(mp4_b9),
        "-filter_complex",
        "[0:v]scale=960:540,pad=960:1080:0:270:color=#0c1018[L];"
        "[1:v]scale=960:540,pad=960:1080:0:270:color=#0c1018[R];"
        "[L][R]hstack=inputs=2,format=yuv420p[V]",
        "-map", "[V]", "-map", "1:a:0",
        "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-r", "60",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
        "-c:a", "copy", "-t", "9.000000", "-movflags", "+faststart", str(mp4_ab_cmp),
    ], check=True)
    print(f"[3/5] Encoded 9s opening A/B & side-by-side compare -> {mp4_ab_cmp}")

    # Plot Speed-Graph + Playhead + Selection-Start chart
    chart_p = out_dir / "camera_speed_playhead_chart.png"
    plot_speed_and_playhead_chart(tel_a, tel_b, chart_p)
    print(f"[4/5] Plotted camera speed + playhead chart -> {chart_p}")

    # Save 4 keyframes (390px + full-res) + Shot 6 morph strip
    build_4keyframes_and_morph_strip(seq_b, out_dir)
    print(f"[5/5] Saved 4 keyframes & Shot 6 waveform-to-brand morph strip -> {out_dir}")


if __name__ == "__main__":
    main()
