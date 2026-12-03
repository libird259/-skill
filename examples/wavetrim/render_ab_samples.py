#!/usr/bin/env python3
"""Render controlled 6.50s A/B WaveTrim motion samples (5.95-12.45s, 390 frames @ 60fps).

Produces identical-size (1920x1080), identical-audio ([5.95s..12.45s]), identical-speed (1.0x) MP4s:
  - Sample A: Locked Close-Up (`camera_plan_A.json`) -> isolates UI choreography
  - Sample B: Directed Camera (`camera_plan_B.json`) -> isolates what camera push-lock-pull adds
Plus 390px playable previews and a 390px side-by-side keyframe comparison strip.
"""
from __future__ import annotations
from pathlib import Path
import argparse
import os
import subprocess
import sys
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import detect_toolchain  # noqa: E402
import plan as plan_mod  # noqa: E402

START_FRAME = 357  # 5.95s
END_FRAME = 747    # 12.45s (exact 390 frames = 6.50s!)
FPS = 60


def encode_clip(ffmpeg: str, seq_dir: Path, audio_wav: Path, out_mp4: Path, out_390: Path) -> None:
    ss = START_FRAME / FPS
    dur = (END_FRAME - START_FRAME) / FPS
    cmd = [
        ffmpeg, "-y", "-v", "error",
        "-framerate", str(FPS), "-start_number", "1", "-i", str(seq_dir / "frame_%04d.png"),
        "-ss", f"{ss:.6f}", "-t", f"{dur:.6f}", "-i", str(audio_wav),
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", "scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p",
        "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", str(FPS),
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
        "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2",
        "-t", f"{dur:.6f}", "-movflags", "+faststart", str(out_mp4),
    ]
    subprocess.run(cmd, check=True)

    cmd_390 = [
        ffmpeg, "-y", "-v", "error",
        "-i", str(out_mp4),
        "-vf", "scale=390:220:flags=lanczos",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
        "-c:a", "copy", "-movflags", "+faststart", str(out_390),
    ]
    subprocess.run(cmd_390, check=True)


def build_ab_strip(dir_a: Path, dir_b: Path, out_png: Path) -> None:
    beats = [
        (6.05, "1. 起幅 6.05s"),
        (6.90, "2. 拖拽中 6.90s"),
        (7.75, "3. 选区停稳 7.75s"),
        (8.26, "4. Del 先清选区 8.26s"),
        (8.56, "5. 右波形独立滑入 8.56s"),
        (8.86, "6. 无回弹贴合 8.86s"),
        (9.18, "7. 拼合后出绿标 9.18s"),
        (12.35, "8. 过缝后拉回 12.35s"),
    ]
    pw, ph, pad, cap = 390, 219, 14, 28
    cols = 2
    rows = len(beats)
    canvas = Image.new("RGB", (pw * cols + pad * 3, (ph + cap) * rows + pad * (rows + 1)), (12, 16, 24))
    dr = ImageDraw.Draw(canvas)
    try:
        fnt = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 15)
    except Exception:
        fnt = ImageFont.load_default()

    for r, (ts, label) in enumerate(beats):
        idx = max(1, min(END_FRAME - START_FRAME, int(round(ts * FPS)) - START_FRAME + 1))
        fa = dir_a / f"frame_{idx:04d}.png"
        fb = dir_b / f"frame_{idx:04d}.png"
        y = pad + r * (ph + cap + pad)
        for c, (tag, fp) in enumerate([("A 固定近景", fa), ("B 导演运镜", fb)]):
            x = pad + c * (pw + pad)
            dr.text((x + 2, y), f"{tag} | {label}", fill=(228, 238, 252), font=fnt)
            im = Image.open(fp).convert("RGB").resize((pw, ph), Image.Resampling.LANCZOS)
            canvas.paste(im, (x, y + cap))
    canvas.save(out_png)


def main() -> None:
    os.environ["APF_DISABLE_BLENDER"] = "1"
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "build" / "wavetrim_motion_ab")
    args = ap.parse_args()

    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    tc = detect_toolchain.collect_report(include_blender=False, track="software")
    ffmpeg = tc["ffmpeg"]["executable"]
    wt_dir = REPO_ROOT / "examples" / "wavetrim"
    film_json = wt_dir / "film.json"
    plan_mod.compile_plan(film_json, out_dir)
    plan_json = out_dir / "edit-plan.json"
    audio_wav = wt_dir / "sources" / "wavetrim_18s_audio.wav"
    cap_js = wt_dir / "capture_wavetrim_clean_plate.mjs"

    for tag, cam_file, mp4_name, mp4_390_name in [
        ("A", "camera_plan_A.json", "wavetrim_A_locked_closeup_6_5s.mp4", "wavetrim_A_locked_closeup_390px.mp4"),
        ("B", "camera_plan_B.json", "wavetrim_B_directed_camera_6_5s.mp4", "wavetrim_B_directed_camera_390px.mp4"),
    ]:
        seq_dir = out_dir / f"seq_{tag}"
        print(f"=== Capturing Sample {tag} ({cam_file}, f{START_FRAME}..f{END_FRAME}) ===")
        subprocess.run([
            "node", str(cap_js),
            "--plan", str(plan_json),
            "--shot", "wavetrim_canvas",
            "--out", str(seq_dir),
            "--skill-dir", str(REPO_ROOT),
            "--camera-plan", str(wt_dir / cam_file),
            "--choreography", str(wt_dir / "ui_choreography.json"),
            "--start-frame", str(START_FRAME),
            "--end-frame", str(END_FRAME),
        ], check=True)
        encode_clip(ffmpeg, seq_dir, audio_wav, out_dir / mp4_name, out_dir / mp4_390_name)
        print(f"[OK] Sample {tag} -> {out_dir / mp4_name}")

    strip_p = out_dir / "ab_sequence_390px_strip.png"
    build_ab_strip(out_dir / "seq_A", out_dir / "seq_B", strip_p)
    print(f"[OK] Side-by-side 390px comparison strip -> {strip_p}")


if __name__ == "__main__":
    main()
