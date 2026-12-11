#!/usr/bin/env python3
"""Export an editable Windows JianYing Pro (CapCut CN) multi-track draft from a clean plate MP4 + timeline.json.

Bridges apple-product-film's 60fps Cycles/WebGL2 pipeline with video-shotcraft's JianYing draft workflow:
- Slices `plate_mp4` into individually speed-rampable / reorderable shot segments on track `底片`
- Generates native editable JianYing text tracks (`主标题`, `副标题`) so copy/size/color can be changed in seconds
- Greedy-packs overlapping peak-aligned SFX onto non-colliding audio lanes (`SFX1`, `SFX2`, ...)
- Bundles all video/audio files into `Resources/` for portable self-contained drafts
- Writes draft_content.json and draft_meta_info.json in Python.

Usage:
  python export_jianying_win.py --timeline timeline.json --out ./jianying_draft --name "MyFilm_60fps"
  python export_jianying_win.py --timeline timeline.json --out ./jianying_draft --name "MyFilm_60fps" --install
"""
from __future__ import annotations
from pathlib import Path
import argparse
import json
import os
import shutil
import subprocess
import time
import uuid
import wave

from plan import plate_ranges


def find_ffmpeg() -> str:
    hit = shutil.which("ffmpeg")
    if hit:
        return hit
    local_app = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Microsoft" / "WinGet" / "Packages"
    if local_app.exists():
        for cand in sorted(local_app.rglob("ffmpeg.exe"), reverse=True):
            return str(cand)
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def probe_duration_us(media_path: Path) -> int:
    if media_path.suffix.lower() == ".wav":
        try:
            with wave.open(str(media_path), "rb") as stream:
                return round(stream.getnframes() * 1_000_000 / stream.getframerate())
        except wave.Error:
            pass  # FFmpeg also supports non-PCM WAV files.
    ff = find_ffmpeg()
    out = subprocess.run([ff, "-hide_banner", "-i", str(media_path)], capture_output=True).stderr.decode("utf-8", "replace")
    for line in out.splitlines():
        if "Duration:" in line:
            part = line.split("Duration:")[1].split(",")[0].strip()
            h, m, s = part.split(":")
            return round((int(h) * 3600 + int(m) * 60 + float(s)) * 1_000_000)
    return 0


def f2us(frame: int, fps: int) -> int:
    return round(frame * 1_000_000 / fps)


def hex_to_rgb01(hex_str: str) -> list[float]:
    h = hex_str.lstrip("#")
    if len(h) != 6:
        return [1.0, 1.0, 1.0]
    return [round(int(h[i:i + 2], 16) / 255.0, 4) for i in (0, 2, 4)]


def make_text_material(text: str, font_size: float, color_hex: str) -> dict:
    mid = str(uuid.uuid4()).upper()
    rgb = hex_to_rgb01(color_hex)
    rich = {
        "styles": [{
            "fill": {"alpha": 1.0, "content": {"render_type": "solid", "solid": {"alpha": 1.0, "color": rgb}}},
            "font": {"id": "", "path": ""},
            "range": [0, len(text)],
            "size": font_size,
            "bold": True,
        }],
        "text": text,
    }
    return {
        "id": mid,
        "type": "text",
        "content": json.dumps(rich, ensure_ascii=False),
        "font_size": font_size,
        "alignment": 1,
        "letter_spacing": 0.0,
        "line_spacing": 0.02,
        "global_alpha": 1.0,
        "text_color": color_hex,
    }


def make_segment(mat_id: str, start_us: int, dur_us: int, src_start_us: int = 0, volume: float = 1.0, y_norm: float = 0.0) -> dict:
    return {
        "id": str(uuid.uuid4()).upper(),
        "material_id": mat_id,
        "target_timerange": {"start": start_us, "duration": dur_us},
        "source_timerange": {"start": src_start_us, "duration": dur_us},
        "speed": 1.0,
        "volume": volume,
        "visible": True,
        "clip": {
            "alpha": 1.0,
            "flip": {"horizontal": False, "vertical": False},
            "rotation": 0.0,
            "scale": {"x": 1.0, "y": 1.0},
            "transform": {"x": 0.0, "y": y_norm},
        },
        "extra_material_refs": [],
    }


def build_pure_python_draft(tl: dict, draft_dir: Path, final_base: Path) -> Path:
    fps = int(tl.get("fps", 60))
    width = int(tl.get("width", 1920))
    height = int(tl.get("height", 1080))
    total_frames = int(tl["total_frames"])
    total_us = f2us(total_frames, fps)

    res_dir = draft_dir / "Resources"
    res_dir.mkdir(parents=True, exist_ok=True)

    def stage_media(src_str: str) -> tuple[Path, str]:
        src = Path(src_str).resolve()
        dst = res_dir / src.name
        if dst.resolve() != src:
            shutil.copy2(src, dst)
        return dst, str(final_base / src.name)

    materials = {"videos": [], "audios": [], "texts": []}
    tracks = []

    # 1. Video Plate Track (sliced cleanly per shot with microsecond zero-gap math)
    plate_local, plate_ref = stage_media(tl["plate_mp4"])
    plate_dur = probe_duration_us(plate_local) or total_us
    plate_id = str(uuid.uuid4()).upper()
    materials["videos"].append({
        "id": plate_id,
        "material_name": plate_local.name,
        "path": plate_ref,
        "type": "video",
        "width": width,
        "height": height,
        "duration": plate_dur,
        "has_audio": False,
    })
    v_segs = []
    for sh in tl["shots"]:
        s0, s1 = f2us(int(sh["from"]), fps), f2us(int(sh["to"]), fps)
        if s1 <= s0:
            continue
        v_segs.append(make_segment(plate_id, s0, s1 - s0, src_start_us=s0, volume=0.0))
    tracks.append({"id": str(uuid.uuid4()).upper(), "type": "video", "name": "底片", "segments": v_segs})

    # 2. Editable Native Text Tracks (Headline + Subline)
    head_segs, sub_segs = [], []
    for cap in tl.get("captions", []):
        c0, c1 = f2us(int(cap["from"]), fps), f2us(int(cap["to"]), fps)
        if c1 <= c0:
            continue
        light = bool(cap.get("light_bg", False))
        head_color = cap.get("color", "#1A1D24" if light else "#F5F5F7")
        sub_color = cap.get("sub_color", "#4A525C" if light else "#C2C8D0")
        if cap.get("title"):
            m = make_text_material(cap["title"], float(cap.get("size", 11.0)), head_color)
            materials["texts"].append(m)
            head_segs.append(make_segment(m["id"], c0, c1 - c0, y_norm=float(cap.get("y_norm", -0.72))))
        if cap.get("sub"):
            m2 = make_text_material(cap["sub"], float(cap.get("sub_size", 6.2)), sub_color)
            materials["texts"].append(m2)
            sub_segs.append(make_segment(m2["id"], c0, c1 - c0, y_norm=float(cap.get("sub_y_norm", -0.83))))
    if head_segs:
        tracks.append({"id": str(uuid.uuid4()).upper(), "type": "text", "name": "主标题", "segments": head_segs})
    if sub_segs:
        tracks.append({"id": str(uuid.uuid4()).upper(), "type": "text", "name": "副标题", "segments": sub_segs})

    # 3. BGM Track
    if tl.get("bgm") and Path(tl["bgm"]["src"]).exists():
        bgm_local, bgm_ref = stage_media(tl["bgm"]["src"])
        bgm_dur = min(total_us, probe_duration_us(bgm_local) or total_us)
        bgm_id = str(uuid.uuid4()).upper()
        materials["audios"].append({
            "id": bgm_id,
            "name": bgm_local.name,
            "path": bgm_ref,
            "type": "extract_music",
            "duration": bgm_dur,
        })
        tracks.append({
            "id": str(uuid.uuid4()).upper(),
            "type": "audio",
            "name": "BGM",
            "segments": [make_segment(bgm_id, 0, bgm_dur, volume=float(tl["bgm"].get("volume", 0.92)))],
        })

    # 4. Peak-Aligned SFX Tracks (Greedy non-overlapping lane assignment!)
    sfx_items = []
    audio_cache: dict[str, tuple[str, int]] = {}
    for sfx in tl.get("sfx", []):
        sp = Path(sfx["src"])
        if not sp.exists():
            continue
        key = str(sp.resolve())
        if key not in audio_cache:
            loc, ref = stage_media(key)
            dur = probe_duration_us(loc) or 400_000
            aid = str(uuid.uuid4()).upper()
            materials["audios"].append({"id": aid, "name": loc.name, "path": ref, "type": "sound", "duration": dur})
            audio_cache[key] = (aid, dur)
        aid, dur = audio_cache[key]
        target_f = int(sfx["target_frame"])
        peak_f = round(float(sfx.get("peak_sec", 0.0)) * fps)
        start_us = max(0, f2us(target_f - peak_f, fps))
        max_dur = min(dur, max(50_000, total_us - start_us))
        sfx_items.append((start_us, max_dur, aid, float(sfx.get("volume", 0.55))))

    lanes_end: list[int] = []
    lane_segs: list[list[dict]] = []
    for start_us, dur_us, aid, vol in sorted(sfx_items, key=lambda x: x[0]):
        idx = next((i for i, end in enumerate(lanes_end) if end <= start_us), len(lanes_end))
        if idx == len(lanes_end):
            lanes_end.append(0)
            lane_segs.append([])
        lanes_end[idx] = start_us + dur_us
        lane_segs[idx].append(make_segment(aid, start_us, dur_us, volume=vol))
    for i, segs in enumerate(lane_segs, start=1):
        tracks.append({"id": str(uuid.uuid4()).upper(), "type": "audio", "name": f"SFX{i}", "segments": segs})

    now_us = int(time.time() * 1_000_000)
    content = {
        "canvas_config": {"width": width, "height": height, "ratio": "16:9"},
        "color_space": 0,
        "create_time": now_us,
        "duration": total_us,
        "fps": float(fps),
        "id": str(uuid.uuid4()).upper(),
        "materials": materials,
        "name": draft_dir.name,
        "platform": {"os": "windows", "app_source": "jianyingpro"},
        "tracks": tracks,
        "update_time": now_us,
        "version": 360000,
    }
    meta = {
        "draft_id": content["id"],
        "draft_name": draft_dir.name,
        "draft_fold_path": str(final_base.parent),
        "draft_root_path": str(final_base.parent.parent),
        "tm_draft_create": now_us,
        "tm_draft_modified": now_us,
        "tm_duration": total_us,
    }
    (draft_dir / "draft_content.json").write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    (draft_dir / "draft_meta_info.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return draft_dir


def default_win_jianying_root() -> Path | None:
    for cand in (
        Path(os.path.expandvars(r"%LOCALAPPDATA%\JianyingPro\User Data\Projects\com.lveditor.draft")),
        Path.home() / "JianyingPro Drafts",
    ):
        if cand.is_dir():
            return cand
    return None


def timeline_from_edit_plan(plan_path: Path, build_dir: Path) -> dict:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    ed = plan["edit"]
    mid = ed["master_id"]
    clean_plate = build_dir / "edit" / f"{mid}_clean_plate.mp4"
    vid_only = build_dir / "edit" / f"{mid}_video_only.mp4"
    ov_by_id = {o["id"]: o for o in plan.get("overlays", [])}
    needs_clean = any(cl["source_kind"] == "overlay" and ov_by_id[cl["source_id"]].get("plate_shot_id")
                      for cl in ed["clips"])
    plate_mp4 = clean_plate if needs_clean else vid_only

    audio_mode = ed.get("audio", {}).get("mode", "bgm_foley")
    master_wav = build_dir / "audio" / "master_mix.wav"
    stem_bgm = build_dir / "audio" / "stem_bgm.wav"
    stem_foley = build_dir / "audio" / "stem_foley.wav"
    bgm_src = master_wav if audio_mode == "passthrough" else stem_bgm
    required = [plate_mp4, bgm_src]
    sfx = []
    if audio_mode != "passthrough":
        required.append(stem_foley)
        sfx.append({"src": str(stem_foley), "target_frame": 0, "peak_sec": 0.0, "volume": 1.0})
    for asset in required:
        if not asset.is_file() or not asset.stat().st_size:
            raise FileNotFoundError(f"Missing or empty {asset}. Run film.py build-edit before export.")

    ranges = plate_ranges(ed)
    captions = list(ed.get("workbench_captions") or [])
    if not captions and plan.get("overlays"):
        for cl in ed["clips"]:
            if cl["source_kind"] == "overlay" and cl["clip_id"] in ranges:
                ov = ov_by_id[cl["source_id"]]
                if not ov.get("plate_shot_id"):
                    continue
                cp = ov.get("copy", {})
                start, end = ranges[cl["clip_id"]]
                local = int(cp.get("start_frame", cp.get("enter_start_frame", 0)))
                if local >= cl["src_range"][1]:
                    continue
                start += max(0, local - cl["src_range"][0])
                if start >= end:
                    continue
                if cp.get("headline") or cp.get("title"):
                    captions.append({
                        "from": start,
                        "to": end,
                        "title": cp.get("headline") or cp.get("title"),
                        "sub": cp.get("sub") or cp.get("subline") or "",
                        "light_bg": plan.get("qa_declarations", {}).get("theme") == "light",
                    })

    return {
        "fps": int(plan["fps"]),
        "width": int(plan["resolution"][0]),
        "height": int(plan["resolution"][1]),
        "total_frames": int(ed["total_frames"]),
        "plate_mp4": str(plate_mp4),
        "shots": [{"id": cid, "from": start, "to": end} for cid, (start, end) in ranges.items()],
        "captions": captions,
        "bgm": {"src": str(bgm_src), "volume": 1.0},
        "sfx": sfx,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeline", type=Path, default=None)
    ap.add_argument("--plan", type=Path, default=None, help="Formal edit-plan.json from film.py")
    ap.add_argument("--build", type=Path, default=None, help="Build output dir containing edit/ and audio/")
    ap.add_argument("--out", type=Path, required=True, help="Staging output folder for the draft")
    ap.add_argument("--name", type=str, required=True, help="JianYing draft folder name")
    ap.add_argument("--install", action="store_true", help="Install directly into Windows JianYingPro draft root if detected")
    args = ap.parse_args()

    if args.plan:
        tl = timeline_from_edit_plan(args.plan.resolve(), (args.build or args.plan.parent).resolve())
    elif args.timeline:
        tl = json.loads(args.timeline.read_text(encoding="utf-8"))
    else:
        ap.error("Provide either --plan <edit-plan.json> or --timeline <timeline.json>")
    draft_dir = (args.out / args.name).resolve()
    draft_dir.mkdir(parents=True, exist_ok=True)

    install_root = default_win_jianying_root() if args.install else None
    final_base = (install_root / args.name / "Resources") if install_root else (draft_dir / "Resources")

    build_pure_python_draft(tl, draft_dir, final_base)
    if args.plan:
        handoff = {
            "fps": tl["fps"],
            "total_frames": tl["total_frames"],
            "shots": tl["shots"],
            "plate": f"Resources/{Path(tl['plate_mp4']).name}",
            "audio_tracks": [f"Resources/{Path(track['src']).name}" for track in [tl["bgm"], *tl["sfx"]]],
            "editable_caption_count": len(tl["captions"]),
            "baked_in_plate": ["Camera motion, product UI, transitions, standalone cards and tail holds"],
            "editable_layers": ["Shot boundaries, native title and subtitle text, audio tracks"],
            "relocation": "After moving the draft, relink media from Resources if prompted.",
        }
        (draft_dir / "handoff_manifest.json").write_text(json.dumps(handoff, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[JianYing] Built multi-track Windows draft ({len(tl['shots'])} shots, {len(tl.get('captions', []))} captions, {len(tl.get('sfx', []))} SFX) -> {draft_dir}")

    if args.install:
        if not install_root:
            print("[JianYing] JianYingPro draft directory not found on this machine; portable draft kept at staging folder.")
        else:
            target = install_root / args.name
            if target.exists():
                trash = install_root / ".vs-export-trash"
                trash.mkdir(exist_ok=True)
                shutil.move(str(target), str(trash / f"{args.name}.{int(time.time())}"))
            shutil.copytree(draft_dir, target)
            print(f"[JianYing] Installed into Windows JianYingPro -> {target}")


if __name__ == "__main__":
    main()
