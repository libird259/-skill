#!/usr/bin/env python3
"""v3.4 Auto Vertical 9:16 Reframe & 390px 4-Keyframe Storyboard Strip Exporter."""
from __future__ import annotations
from pathlib import Path
import argparse
import json
import subprocess
import sys
import tempfile
from PIL import Image

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import detect_toolchain  # noqa: E402


def _eval_focus_centers_from_camera_plan(camera_plan_path: Path, n_frames: int, fps: int) -> list[float]:
    import shutil
    plan_file = Path(camera_plan_path)
    if not plan_file.exists():
        raise FileNotFoundError(f"Camera plan not found: {plan_file}")
    node = shutil.which("node")
    cam_js = SCRIPT_DIR / "software_camera.mjs"
    if not node:
        raise RuntimeError("Node.js not found in PATH for camera_plan focus tracking")
    if not cam_js.exists():
        raise RuntimeError(f"Missing software_camera.mjs: {cam_js}")
    js_code = (
        "import fs from 'node:fs'; import { pathToFileURL } from 'node:url';"
        "const mod = await import(pathToFileURL(process.argv[2]).href);"
        "const plan = JSON.parse(fs.readFileSync(process.argv[3], 'utf-8'));"
        "const n = Number(process.argv[4]); const fps = Number(process.argv[5]);"
        "const out = []; for (let f = 0; f < n; f++) out.push(Number(mod.evaluateCameraAt(plan, f / fps).cx.toFixed(2)));"
        "process.stdout.write(JSON.stringify(out));"
    )
    proc = subprocess.run(
        [node, "--input-type=module", "-e", js_code, "eval_focus_centers", str(cam_js), str(plan_file), str(n_frames), str(fps)],
        capture_output=True, text=True, encoding="utf-8",
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError(
            f"Failed to evaluate camera_plan '{plan_file}' via software_camera.mjs "
            f"(exit={proc.returncode}): {proc.stderr.strip() or '(no stderr)'}"
        )
    return [float(x) for x in json.loads(proc.stdout)]


def export_vertical_pack(
    plan: dict,
    out_dir: Path,
    export_out: Path,
    camera_plan_path: Path | None = None,
    master_mp4_override: Path | None = None,
) -> dict:
    """Export 1080x1920 60/1 BT.709 vertical MP4 + 4-keyframe 390px phone-width storyboard strip."""
    tc = detect_toolchain.collect_report(include_blender=False, track=plan.get("track", "software"))
    ffmpeg = tc["ffmpeg"]["executable"]
    ffprobe = tc["ffprobe"]
    if not ffmpeg or not ffprobe:
        raise RuntimeError("FFmpeg & ffprobe required for export-vertical")

    ed = plan["edit"]
    master_id = ed["master_id"]
    src_mp4 = master_mp4_override.resolve() if master_mp4_override else (out_dir / "mp4" / f"{master_id}_master.mp4")
    if not src_mp4.exists():
        raise FileNotFoundError(f"Master MP4 not found: {src_mp4}")

    probe = json.loads(subprocess.check_output([
        ffprobe, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,nb_read_frames,duration",
        "-count_frames", "-of", "json", str(src_mp4),
    ], text=True, encoding="utf-8"))["streams"][0]
    src_w = int(probe["width"])
    src_h = int(probe["height"])
    fps = int(plan.get("fps", 60))
    n_frames = int(probe.get("nb_read_frames") or round(float(probe.get("duration", 1.0)) * fps))

    # Build focus-tracked crop_x timeline (9:16 portrait crop window inside 16:9 canvas: crop_w = src_h * 9 / 16)
    crop_h = src_h
    crop_w = int(round(src_h * 9 / 16))
    if crop_w % 2:
        crop_w -= 1
    crop_w = min(src_w, crop_w)

    centers = _eval_focus_centers_from_camera_plan(camera_plan_path, n_frames, fps) if camera_plan_path is not None else []
    if len(centers) >= 2:
        avg_cx = sum(centers) / len(centers)
    else:
        avg_cx = src_w * 0.5
    # Dynamic gentle piecewise/mean clamp expression if camera_plan varies, clamped strictly inside [0, src_w - crop_w]
    crop_x = int(max(0, min(src_w - crop_w, round(avg_cx - crop_w * 0.5))))
    if len(centers) >= 2:
        # Build piecewise-linear FFmpeg crop expression sampled cleanly at ~12 knots so focus sweeps follow smoothly
        step = max(1, len(centers) // 12)
        knots = [(f, max(0, min(src_w - crop_w, int(round(centers[f] - crop_w * 0.5))))) for f in range(0, len(centers), step)]
        if knots[-1][0] != len(centers) - 1:
            last_x = max(0, min(src_w - crop_w, int(round(centers[-1] - crop_w * 0.5))))
            knots.append((len(centers) - 1, last_x))
        expr = str(knots[-1][1])
        for i in range(len(knots) - 2, -1, -1):
            f0, x0 = knots[i]
            f1, x1 = knots[i + 1]
            span = max(1, f1 - f0)
            seg_expr = f"({x0}+({x1 - x0})*(n-{f0})/{span})"
            expr = f"if(lt(n,{f1}),{seg_expr},{expr})"
        crop_filter = f"crop={crop_w}:{crop_h}:x='{expr}':y=0"
    else:
        crop_filter = f"crop={crop_w}:{crop_h}:{crop_x}:0"

    export_out = Path(export_out).resolve()
    export_out.mkdir(parents=True, exist_ok=True)
    out_mp4 = export_out / f"{master_id}_vertical_9x16_1080x1920.mp4"

    vf = (
        f"{crop_filter},"
        "scale=1080:1920:flags=lanczos,"
        "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
        "setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
    )
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-i", str(src_mp4),
        "-vf", vf,
        "-c:v", "libx264", "-preset", "medium", "-crf", "16",
        "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-r", f"{fps}/1",
        "-c:a", "copy",
        "-movflags", "+faststart",
        str(out_mp4),
    ], check=True)

    # Render 4-keyframe 390px phone-width horizontal storyboard strip (for 390px Silhouette Gate!)
    kf_fracs = (0.08, 0.35, 0.65, 0.92)
    dur_sec = float(probe.get("duration") or (n_frames / fps))
    strip_w = 390
    card_w = 90
    card_h = 160
    pad = 6
    strip = Image.new("RGB", (strip_w, card_h + pad * 2), (10, 12, 18))
    with tempfile.TemporaryDirectory() as td:
        for i, frac in enumerate(kf_fracs):
            ts = max(0.0, min(max(0.0, dur_sec - 0.05), dur_sec * frac))
            png_p = Path(td) / f"kf_{i}.png"
            subprocess.run([
                ffmpeg, "-y", "-v", "error", "-ss", f"{ts:.4f}", "-i", str(out_mp4),
                "-vframes", "1", str(png_p),
            ], check=True)
            with Image.open(png_p) as im_raw:
                im = im_raw.convert("RGB").resize((card_w, card_h), Image.Resampling.LANCZOS)
            strip.paste(im, (pad + i * (card_w + pad * 2), pad))
    strip_path = export_out / "storyboard_4kf_390px.png"
    strip.save(strip_path)

    manifest = {
        "schema_version": "3.4",
        "source_master": str(src_mp4),
        "vertical_mp4": str(out_mp4),
        "resolution": [1080, 1920],
        "fps": fps,
        "camera_tracked": bool(centers),
        "storyboard_strip_390px": str(strip_path),
    }
    (export_out / "vertical_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"[export-vertical] Published 1080x1920 vertical pack -> {out_mp4}")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="Export 1080x1920 9:16 vertical MP4 & 390px storyboard strip.")
    ap.add_argument("--plan", type=Path, required=True)
    ap.add_argument("--build", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--camera-plan", type=Path, default=None)
    ap.add_argument("--master-mp4", type=Path, default=None)
    args = ap.parse_args()
    plan_doc = json.loads(args.plan.read_text(encoding="utf-8"))
    export_vertical_pack(plan_doc, args.build, args.out, camera_plan_path=args.camera_plan, master_mp4_override=args.master_mp4)


if __name__ == "__main__":
    main()
