#!/usr/bin/env python3
"""v3.0 Module 2: Optical Compositor & Atomic BT.709 MP4 Publisher.

Supports:
  1. `behind_subject_title`: True 3-layer optical composite:
       Out = Over(Plate * Matte32f, Over(TransparentTitleRGBA, Plate))
     so motion-blurred, anti-aliased Cycles foreground subjects (e.g. spinning 3-blade rotor)
     cleanly occlude the title behind them with zero haloing or cutout artifacts.
  2. `standalone_bento`: Composites transparent RGBA Bento sequence over an obsidian studio
     ambient canvas matching Module 1's color temperature.
"""
from __future__ import annotations
from pathlib import Path
import argparse
import hashlib
import json
import subprocess
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import detect_toolchain  # noqa: E402


def verify_rgba_transparency(png_path: Path) -> dict:
    from PIL import Image
    im = Image.open(png_path)
    has_alpha = "A" in im.getbands()
    if not has_alpha:
        return {"has_alpha": False, "min_alpha": 255, "max_alpha": 255}
    a_min, a_max = im.getchannel("A").getextrema()
    return {"has_alpha": True, "min_alpha": int(a_min), "max_alpha": int(a_max), "size": list(im.size)}


def composite_overlay(plan: dict, out_dir: Path, overlay_id: str) -> dict:
    tc = detect_toolchain.collect_report(include_blender=False, track=plan.get("track", "hybrid"))
    ff = tc["ffmpeg"]["executable"]
    ffprobe = tc["ffprobe"]
    if not ff:
        raise RuntimeError("FFmpeg not found")

    import assemble_edit as edit_mod

    ov = next((o for o in plan.get("overlays", []) if o["id"] == overlay_id), None)
    if not ov:
        raise KeyError(f"Overlay '{overlay_id}' not found in edit-plan.json")

    fps = int(plan["fps"])
    w, h = int(plan["resolution"][0]), int(plan["resolution"][1])
    dur = int(ov["duration_frames"])
    ov_dir = out_dir / ov["overlay_rel_dir"]
    ov_manifest_p = ov_dir / "overlay_manifest.json"
    if not ov_manifest_p.exists():
        raise FileNotFoundError(f"Missing overlay_manifest.json; run `film.py overlay` first: {ov_manifest_p}")
    ov_manifest = json.loads(ov_manifest_p.read_text(encoding="utf-8"))

    # Confirm genuine RGBA transparency on a middle frame
    alpha_check = verify_rgba_transparency(ov_dir / f"frame_{max(1, dur // 2):04d}.png")
    if not alpha_check["has_alpha"] or alpha_check["min_alpha"] != 0:
        raise RuntimeError(f"Overlay PNG sequence is not transparent RGBA: {alpha_check}")

    mp4_dir = out_dir / "mp4"
    mp4_dir.mkdir(parents=True, exist_ok=True)
    target = mp4_dir / f"{overlay_id}.mp4"
    tmp = mp4_dir / f".{overlay_id}.tmp.mp4"

    comp_meta_dir = out_dir / "composites" / overlay_id
    comp_meta_dir.mkdir(parents=True, exist_ok=True)

    if ov["kind"] == "behind_subject_title":
        plate_sid = ov["plate_shot_id"]
        plate_dir = out_dir / "renders" / f"{plate_sid}__default" / "display"
        matte_dir = out_dir / ov["matte_rel_dir"]
        matte_manifest_p = matte_dir / "matte_manifest.json"
        if not matte_manifest_p.exists():
            raise FileNotFoundError(f"Missing matte_manifest.json; run `film.py matte` first: {matte_manifest_p}")
        matte_manifest = json.loads(matte_manifest_p.read_text(encoding="utf-8"))

        # Validate complete plate & matte & overlay frames
        for i in range(1, dur + 1):
            if not (plate_dir / f"display_{i:04d}.png").exists():
                raise FileNotFoundError(f"Missing plate frame {plate_dir / f'display_{i:04d}.png'}")
            if not (matte_dir / f"matte_{i:04d}.png").exists():
                raise FileNotFoundError(f"Missing matte frame {matte_dir / f'matte_{i:04d}.png'}")

        shot_by_id = {s["id"]: s for s in plan.get("shots", [])}
        comp_key = hashlib.sha256(json.dumps({
            "overlay_sha256": ov_manifest["sequence_sha256"],
            "matte_sha256": matte_manifest["sequence_sha256"],
            "plate_shot_id": plate_sid,
            "plate_shot_cache_key": shot_by_id.get(plate_sid, {}).get("cache_key"),
            "kind": ov["kind"],
        }, sort_keys=True).encode("utf-8")).hexdigest()[:16]

        # Exact 3-layer optical composite:
        #   [bg] + [title_rgba] -> [mid];  ([fg_plate] + [matte_gray] -> [fg_rgba]);  [mid] + [fg_rgba] -> [out]
        filter_complex = (
            "[0:v]format=rgba,split=2[bg][fg_rgb];"
            "[1:v]format=rgba[title];"
            "[2:v]format=gray[matte];"
            "[bg][title]overlay=0:0:shortest=1:format=rgb[mid];"
            "[fg_rgb][matte]alphamerge[fg_rgba];"
            "[mid][fg_rgba]overlay=0:0:shortest=1:format=rgb,"
            "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
            "setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709[vout]"
        )
        cmd = [
            ff, "-v", "error", "-y",
            "-framerate", str(fps), "-start_number", "1", "-i", str(plate_dir / "display_%04d.png"),
            "-framerate", str(fps), "-start_number", "1", "-i", str(ov_dir / "frame_%04d.png"),
            "-framerate", str(fps), "-start_number", "1", "-i", str(matte_dir / "matte_%04d.png"),
            "-filter_complex", filter_complex,
            "-map", "[vout]",
            "-frames:v", str(dur),
            "-c:v", "libx264", "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
            "-preset", "medium", "-crf", "15", "-profile:v", "high", "-level:v", "4.2",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-movflags", "+faststart",
            str(tmp),
        ]
    elif ov["kind"] == "foreground_overlay":
        plate_sid = ov["plate_shot_id"]
        plate_dir, plate_pat = edit_mod.resolve_shot_plate(plan, out_dir, plate_sid)
        for i in range(1, dur + 1):
            if not (plate_dir / (plate_pat % i)).exists():
                raise FileNotFoundError(f"Missing plate frame {plate_dir / (plate_pat % i)}")

        shot_by_id = {s["id"]: s for s in plan.get("shots", [])}
        comp_key = hashlib.sha256(json.dumps({
            "overlay_sha256": ov_manifest["sequence_sha256"],
            "plate_shot_id": plate_sid,
            "plate_shot_cache_key": shot_by_id.get(plate_sid, {}).get("cache_key"),
            "kind": ov["kind"],
        }, sort_keys=True).encode("utf-8")).hexdigest()[:16]

        filter_complex = (
            f"[0:v]scale={w}:{h}:flags=lanczos,format=rgba[bg];"
            f"[1:v]scale={w}:{h}:flags=lanczos,format=rgba[ov];"
            "[bg][ov]overlay=0:0:shortest=1:format=rgb,"
            "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
            "setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709[vout]"
        )
        cmd = [
            ff, "-v", "error", "-y",
            "-framerate", str(fps), "-start_number", "1", "-i", str(plate_dir / plate_pat),
            "-framerate", str(fps), "-start_number", "1", "-i", str(ov_dir / "frame_%04d.png"),
            "-filter_complex", filter_complex,
            "-map", "[vout]",
            "-frames:v", str(dur),
            "-c:v", "libx264", "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
            "-preset", "medium", "-crf", "15", "-profile:v", "high", "-level:v", "4.2",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-movflags", "+faststart",
            str(tmp),
        ]
    else:
        # Standalone Bento: composite transparent RGBA overlay onto subtle obsidian studio backdrop
        comp_key = hashlib.sha256(json.dumps({
            "overlay_sha256": ov_manifest["sequence_sha256"],
            "background_color": ov.get("background_color", "#07090E"),
            "kind": ov["kind"],
        }, sort_keys=True).encode("utf-8")).hexdigest()[:16]

        # Build subtle obsidian studio gradient backdrop PNG (matches Module 1 obsidian floor/world tone)
        from PIL import Image
        import math
        bg_png = comp_meta_dir / "obsidian_studio_bg.png"
        bg = Image.new("RGB", (w, h), (7, 9, 14))
        px = bg.load()
        cx, cy = w * 0.34, h * 0.24
        max_r = math.hypot(w * 0.72, h * 0.72)
        for yy in range(h):
            dy = yy - cy
            for xx in range(w):
                dx = xx - cx
                d = min(1.0, math.hypot(dx, dy) / max_r)
                glow = (1.0 - d * d) ** 2
                px[xx, yy] = (
                    int(7 + 14 * glow),
                    int(9 + 17 * glow),
                    int(14 + 26 * glow),
                )
        bg.save(bg_png)

        filter_complex = (
            "[0:v]format=rgba[bg];"
            "[1:v]format=rgba[ov];"
            "[bg][ov]overlay=0:0:shortest=1:format=rgb,"
            "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
            "setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709[vout]"
        )
        cmd = [
            ff, "-v", "error", "-y",
            "-loop", "1", "-framerate", str(fps), "-i", str(bg_png),
            "-framerate", str(fps), "-start_number", "1", "-i", str(ov_dir / "frame_%04d.png"),
            "-filter_complex", filter_complex,
            "-map", "[vout]",
            "-frames:v", str(dur),
            "-c:v", "libx264", "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
            "-preset", "medium", "-crf", "15", "-profile:v", "high", "-level:v", "4.2",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-movflags", "+faststart",
            str(tmp),
        ]

    subprocess.run(cmd, check=True)
    tmp.replace(target)

    # ffprobe verification
    probe_info = {}
    if ffprobe:
        raw = subprocess.check_output(
            [ffprobe, "-v", "quiet", "-print_format", "json", "-show_streams", "-show_format", "-count_frames", str(target)],
            text=True,
        )
        pr = json.loads(raw)
        v = next(s for s in pr["streams"] if s["codec_type"] == "video")
        probe_info = {
            "width": v.get("width"),
            "height": v.get("height"),
            "r_frame_rate": v.get("r_frame_rate"),
            "nb_read_frames": int(v.get("nb_read_frames") or v.get("nb_frames") or 0),
            "duration_sec": float(pr["format"].get("duration", 0)),
            "codec": v.get("codec_name"),
            "pix_fmt": v.get("pix_fmt"),
            "color_space": v.get("color_space"),
        }

    manifest = {
        "overlay_id": overlay_id,
        "kind": ov["kind"],
        "composite_cache_key": comp_key,
        "mp4": str(target),
        "mp4_mb": round(target.stat().st_size / (1024 * 1024), 2),
        "overlay_transparent_check": alpha_check,
        "ffprobe": probe_info,
    }
    (comp_meta_dir / "composite_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[composite] Published atomic MP4 -> {target} ({manifest['mp4_mb']:.2f} MB) | {probe_info}")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="Composite Module 2 transparent overlay onto 3D plate or obsidian studio")
    ap.add_argument("--plan", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--overlay", type=str, required=True)
    args = ap.parse_args()

    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    composite_overlay(plan, args.out.resolve(), args.overlay)


if __name__ == "__main__":
    main()
