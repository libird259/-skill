#!/usr/bin/env python3
"""apple-product-film v3.0 Public CLI (Module 1: plan | capture | render | encode | build | verify).

Example:
  python scripts/film.py build --project examples/fan/film.json --out build/fan_run --shot macro_press --batch-size 40
"""
from __future__ import annotations
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import struct
import subprocess
import sys
import time

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import detect_toolchain  # noqa: E402
import plan as plan_mod  # noqa: E402
import extract_crypto_matte as matte_mod  # noqa: E402
import composite_overlay as comp_mod  # noqa: E402
import mix_audio as mix_mod  # noqa: E402
import assemble_edit as edit_mod  # noqa: E402
import verify_master_mp4 as qa_mod  # noqa: E402


def load_plan(project: Path, out_dir: Path, recompile: bool = True) -> dict:
    plan_file = out_dir / "edit-plan.json"
    if recompile or not plan_file.exists():
        return plan_mod.compile_plan(project, out_dir)
    return json.loads(plan_file.read_text(encoding="utf-8"))


def select_shots(plan: dict, shot_id: str | None) -> list[dict]:
    if not shot_id:
        return plan["shots"]
    hits = [s for s in plan["shots"] if s["id"] == shot_id]
    if not hits:
        raise KeyError(f"Shot '{shot_id}' not found in edit-plan.json (available: {[s['id'] for s in plan['shots']]})")
    return hits


def run_capture(plan: dict, out_dir: Path, shot_id: str | None) -> None:
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node.js not found in PATH")
    cap_script = SCRIPT_DIR / "capture_ui.mjs"
    for shot in select_shots(plan, shot_id):
        for ub in shot.get("ui_bindings", []):
            seq_dir = out_dir / ub["sequence_rel_dir"]
            manifest_path = seq_dir / "capture_manifest.json"
            ui_spec = plan["ui_sources"][ub["ui_source_id"]]
            expected_sig = hashlib.sha256(json.dumps({
                "html_sha256": ui_spec["html_sha256"],
                "width": ui_spec["width"],
                "height": ui_spec["height"],
                "dpr": ui_spec["dpr"],
                "duration_frames": shot["duration_frames"],
                "pad_pre": shot["motion_pad_before"],
                "pad_post": shot["motion_pad_after"],
                "events": shot["events"],
                "binding": ub,
            }, sort_keys=True).encode("utf-8")).hexdigest()[:16]

            if manifest_path.exists():
                old = json.loads(manifest_path.read_text(encoding="utf-8"))
                if old.get("cache_key") == expected_sig and old.get("frame_count") == ub["capture_frames"]:
                    all_ok = all((seq_dir / f"frame_{i:04d}.png").exists() for i in range(1, ub["capture_frames"] + 1))
                    if all_ok:
                        print(f"[capture] Cache HIT ({expected_sig}): {ub['sequence_rel_dir']} ({ub['capture_frames']} frames)")
                        continue

            if seq_dir.exists():
                shutil.rmtree(seq_dir)
            seq_dir.mkdir(parents=True, exist_ok=True)
            cmd = [
                node, str(cap_script),
                "--plan", str(out_dir / "edit-plan.json"),
                "--shot", shot["id"],
                "--instance", ub["instance_id"],
                "--out", str(seq_dir),
                "--cache-key", expected_sig,
            ]
            print(f"[capture] Capturing real UI '{ub['ui_source_id']}' for {shot['id']}/{ub['instance_id']} ({ub['capture_frames']} frames)...")
            subprocess.run(cmd, check=True)


def shot_variant_dir(out_dir: Path, shot_id: str, variant: str, preview: bool) -> Path:
    suffix = f"{variant}_preview" if preview else variant
    return out_dir / "renders" / f"{shot_id}__{suffix}"


def effective_render_cache_key(plan: dict, out_dir: Path, shot: dict, variant: str, samples: int, res_scale: float) -> str:
    ui_digests = {}
    for ub in shot.get("ui_bindings", []):
        mpath = out_dir / ub["sequence_rel_dir"] / "capture_manifest.json"
        if mpath.exists():
            ui_digests[ub["instance_id"]] = json.loads(mpath.read_text(encoding="utf-8")).get("sequence_sha256", "")
    payload = {
        "shot_cache_key": shot["cache_key"],
        "ui_digests": ui_digests,
        "variant": variant,
        "samples": samples,
        "res_scale": res_scale,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def frame_is_complete(shot_dir: Path, bframe: int, cache_key: str) -> bool:
    meta_f = shot_dir / "frames" / f"frame_{bframe:04d}.meta.json"
    beauty_f = shot_dir / "beauty" / f"beauty_{bframe:04d}.exr"
    crypto_f = shot_dir / "crypto" / f"crypto_{bframe:04d}.exr"
    disp_f = shot_dir / "display" / f"display_{bframe:04d}.png"
    if not (meta_f.exists() and beauty_f.exists() and crypto_f.exists() and disp_f.exists()):
        return False
    if beauty_f.stat().st_size < 1024 or crypto_f.stat().st_size < 1024 or disp_f.stat().st_size < 512:
        return False
    try:
        meta = json.loads(meta_f.read_text(encoding="utf-8"))
        return meta.get("cache_key") == cache_key and meta.get("blender_frame") == bframe
    except Exception:
        return False


def poll_peak_vram_mib() -> int | None:
    gpu = detect_toolchain.probe_gpu_vram()
    if gpu.get("gpus"):
        return max(g["memory_used_mib"] for g in gpu["gpus"])
    return None


def run_render(
    plan: dict,
    out_dir: Path,
    shot_id: str | None,
    start_local: int | None,
    end_local: int | None,
    samples_override: int | None,
    preview: bool,
    variant: str,
    batch_size: int,
    allow_cpu_preview: bool = False,
) -> None:
    tc = detect_toolchain.collect_report()
    blender = tc["blender"]["executable"]
    if not blender:
        raise RuntimeError("Blender 4.5 LTS executable not found")
    if not preview and not tc["stage_readiness"]["render_final_optix"]:
        raise RuntimeError("OptiX device probe FAILED! Final hardware render aborted per v3.0 contract.")
    if preview and not tc["stage_readiness"]["render_final_optix"] and not allow_cpu_preview:
        raise RuntimeError("OptiX not available; pass --allow-cpu-preview explicitly for CPU test preview.")

    entry = SCRIPT_DIR / "cycles_studio_template.py"
    for shot in select_shots(plan, shot_id):
        dur = shot["duration_frames"]
        s_local = 0 if start_local is None else max(0, start_local)
        e_local = dur if end_local is None else min(dur, end_local)
        if e_local <= s_local:
            raise ValueError(f"Empty render frame range [{s_local}, {e_local}) for shot '{shot['id']}'")

        samples = samples_override if samples_override is not None else (24 if preview else int(shot["samples"]))
        res_scale = 0.5 if preview else 1.0
        shot_dir = shot_variant_dir(out_dir, shot["id"], variant, preview)
        shot_dir.mkdir(parents=True, exist_ok=True)
        cache_key = effective_render_cache_key(plan, out_dir, shot, variant, samples, res_scale)

        # Invalidate stale cache marker if inputs changed!
        key_file = shot_dir / "cache_key.txt"
        if key_file.exists() and key_file.read_text(encoding="utf-8").strip() != cache_key:
            print(f"[render] Input change detected for {shot['id']} ({variant}): invalidating stale cache ({key_file.read_text().strip()} -> {cache_key})")
            for sub in ("beauty", "crypto", "display", "frames"):
                sp = shot_dir / sub
                if sp.exists():
                    shutil.rmtree(sp)
        key_file.write_text(cache_key, encoding="utf-8")

        # Determine exact pending Blender frames [s_local+1 .. e_local]
        requested_bframes = list(range(s_local + 1, e_local + 1))
        pending = [bf for bf in requested_bframes if not frame_is_complete(shot_dir, bf, cache_key)]
        skipped = len(requested_bframes) - len(pending)
        if skipped:
            print(f"[render] Resume cache HIT: skipping {skipped}/{len(requested_bframes)} completed frames for {shot['id']} ({variant})")
        if not pending:
            print(f"[render] All {len(requested_bframes)} frames already up-to-date for {shot['id']} ({variant})")
            continue

        # Chunk contiguous pending frames into batches so each Blender run stays fast & resumable
        batches: list[list[int]] = []
        cur: list[int] = []
        for bf in pending:
            if cur and (bf != cur[-1] + 1 or len(cur) >= batch_size):
                batches.append(cur)
                cur = [bf]
            else:
                cur.append(bf)
        if cur:
            batches.append(cur)

        metrics_file = shot_dir / "render_metrics.json"
        metrics = json.loads(metrics_file.read_text(encoding="utf-8")) if metrics_file.exists() else {
            "shot_id": shot["id"],
            "variant": variant,
            "preview": preview,
            "blender_version": tc["blender"].get("version"),
            "optix_devices": tc["blender"].get("optix_devices", []),
            "samples": samples,
            "res_scale": res_scale,
            "cache_key": cache_key,
            "batches": [],
        }

        for bi, batch in enumerate(batches, start=1):
            bf_start, bf_end = batch[0], batch[-1]
            t0 = time.perf_counter()
            vram_before = poll_peak_vram_mib()
            cmd = [
                blender, "-b", "--factory-startup",
                "-P", str(entry), "--",
                "--plan", str(out_dir / "edit-plan.json"),
                "--shot", shot["id"],
                "--out", str(shot_dir),
                "--cache-key", cache_key,
                "--variant", variant,
                "--samples", str(samples),
                "--res-scale", str(res_scale),
                "--frame-start", str(bf_start),
                "--frame-end", str(bf_end),
            ]
            if preview:
                cmd.append("--preview")
            if allow_cpu_preview:
                cmd.append("--allow-cpu-preview")
            print(f"[render] {shot['id']} ({variant}) batch {bi}/{len(batches)}: Blender frames [{bf_start}..{bf_end}] @ {samples} spp...")
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
            peak_vram = vram_before or 0
            log_lines = []
            assert proc.stdout is not None
            for line in proc.stdout:
                log_lines.append(line)
                if "Fra:" in line and "Mem:" in line:
                    v = poll_peak_vram_mib()
                    if v and v > peak_vram:
                        peak_vram = v
                if line.startswith("[studio]") or line.startswith("[cycles]") or "Error" in line or "Traceback" in line:
                    print(" ", line.rstrip())
            rc = proc.wait()
            elapsed = round(time.perf_counter() - t0, 2)
            (shot_dir / f"blender_batch_{bf_start:04d}_{bf_end:04d}.log").write_text("".join(log_lines), encoding="utf-8")
            if rc != 0:
                raise RuntimeError(f"Blender failed on frames [{bf_start}..{bf_end}] (exit {rc}); check log in {shot_dir}")

            # Verify every frame in batch actually landed cleanly
            missing = [bf for bf in batch if not frame_is_complete(shot_dir, bf, cache_key)]
            if missing:
                raise RuntimeError(f"Render incomplete! Missing frames after Blender exit: {missing[:10]}")

            n_frames = len(batch)
            metrics["batches"].append({
                "blender_frames": [bf_start, bf_end],
                "count": n_frames,
                "elapsed_sec": elapsed,
                "sec_per_frame": round(elapsed / n_frames, 3),
                "peak_vram_mib_sampled": peak_vram or None,
            })
            metrics["disk_bytes"] = sum(f.stat().st_size for f in shot_dir.rglob("*") if f.is_file())
            metrics_file.write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"[render] Batch {bi}/{len(batches)} done: {n_frames} frames in {elapsed}s ({elapsed/n_frames:.2f}s/f) | sampled VRAM={peak_vram} MiB")


def run_encode(plan: dict, out_dir: Path, shot_id: str | None, variant: str, preview: bool) -> list[Path]:
    tc = detect_toolchain.collect_report()
    ff = tc["ffmpeg"]["executable"]
    if not ff:
        raise RuntimeError("FFmpeg executable not found")
    outputs = []
    for shot in select_shots(plan, shot_id):
        shot_dir = shot_variant_dir(out_dir, shot["id"], variant, preview)
        disp_dir = shot_dir / "display"
        dur = shot["duration_frames"]
        missing = [f for f in range(1, dur + 1) if not (disp_dir / f"display_{f:04d}.png").exists()]
        if missing:
            raise FileNotFoundError(f"Cannot encode {shot['id']} ({variant}): missing {len(missing)} display frames (first: {missing[:5]})")

        mp4_dir = out_dir / "mp4"
        mp4_dir.mkdir(parents=True, exist_ok=True)
        suffix = f"__{variant}_preview" if preview else ("" if variant == "default" else f"__{variant}")
        target = mp4_dir / f"{shot['id']}{suffix}.mp4"
        tmp = mp4_dir / f".{shot['id']}{suffix}.tmp.mp4"

        cmd = [
            ff, "-v", "error", "-y",
            "-framerate", str(plan["fps"]),
            "-start_number", "1",
            "-i", str(disp_dir / "display_%04d.png"),
            "-frames:v", str(dur),
            "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setparams=range=limited:color_primaries=bt709:color_trc=bt709:colorspace=bt709",
            "-c:v", "libx264",
            "-x264-params", "colorprim=bt709:transfer=bt709:colormatrix=bt709",
            "-preset", "medium", "-crf", "16", "-profile:v", "high", "-level:v", "4.2",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-movflags", "+faststart",
            str(tmp),
        ]
        subprocess.run(cmd, check=True)
        tmp.replace(target)
        print(f"[encode] Published atomic MP4 -> {target} ({target.stat().st_size / (1024*1024):.2f} MB)")
        outputs.append(target)
    return outputs


def iter_mp4_atoms(path: Path) -> list[str]:
    names = []
    with path.open("rb") as f:
        f.seek(0, 2)
        end = f.tell()
        pos = 0
        while pos + 8 <= end:
            f.seek(pos)
            size, kind = struct.unpack(">I4s", f.read(8))
            hdr = 8
            if size == 1:
                size = struct.unpack(">Q", f.read(8))[0]
                hdr = 16
            elif size == 0:
                size = end - pos
            if size < hdr or pos + size > end:
                raise ValueError(f"Corrupt MP4 atom at {pos}")
            names.append(kind.decode("latin1"))
            pos += size
    return names


def run_verify(plan: dict, out_dir: Path, shot_id: str | None, variant: str, preview: bool) -> None:
    tc = detect_toolchain.collect_report()
    ff = tc["ffmpeg"]["executable"]
    ffprobe = tc["ffprobe"]
    results = []
    failed = False

    for shot in select_shots(plan, shot_id):
        shot_dir = shot_variant_dir(out_dir, shot["id"], variant, preview)
        suffix = f"__{variant}_preview" if preview else ("" if variant == "default" else f"__{variant}")
        mp4 = out_dir / "mp4" / f"{shot['id']}{suffix}.mp4"
        dur = shot["duration_frames"]
        exp_w = int(plan["resolution"][0] * (0.5 if preview else 1.0))
        exp_h = int(plan["resolution"][1] * (0.5 if preview else 1.0))

        checks = {}
        # 1. EXR & Cryptomatte completeness + blend existence
        exr_ok = all((shot_dir / "beauty" / f"beauty_{i:04d}.exr").exists() for i in range(1, dur + 1))
        cry_ok = all((shot_dir / "crypto" / f"crypto_{i:04d}.exr").exists() for i in range(1, dur + 1))
        blend_ok = (shot_dir / f"{shot['id']}.blend").exists()
        checks["exr_beauty_sequence"] = "PASS" if exr_ok else "FAIL"
        checks["exr_crypto_32f_sequence"] = "PASS" if cry_ok else "FAIL"
        checks["editable_blend"] = "PASS" if blend_ok else "FAIL"

        # 2. MP4 faststart (streaming seek, never loads whole file into RAM)
        if mp4.exists():
            atoms = iter_mp4_atoms(mp4)
            checks["mp4_faststart"] = "PASS" if ("moov" in atoms and "mdat" in atoms and atoms.index("moov") < atoms.index("mdat")) else "FAIL"
            dec = subprocess.run([ff, "-v", "error", "-xerror", "-i", str(mp4), "-f", "null", "-"])
            checks["ffmpeg_strict_decode"] = "PASS" if dec.returncode == 0 else "FAIL"

            if ffprobe:
                raw = subprocess.check_output(
                    [ffprobe, "-v", "quiet", "-print_format", "json", "-show_streams", "-show_format", "-count_frames", str(mp4)],
                    text=True,
                )
                probe = json.loads(raw)
                v = next(s for s in probe["streams"] if s["codec_type"] == "video")
                nb_frames = int(v.get("nb_read_frames") or v.get("nb_frames") or 0)
                checks["ffprobe_stream"] = {
                    "status": "PASS" if (
                        v.get("width") == exp_w and v.get("height") == exp_h
                        and v.get("r_frame_rate") == "60/1" and v.get("avg_frame_rate") == "60/1"
                        and nb_frames == dur
                        and v.get("codec_name") == "h264" and v.get("pix_fmt") == "yuv420p"
                        and v.get("color_space") == "bt709" and v.get("color_primaries") == "bt709"
                        and v.get("color_transfer") == "bt709" and v.get("color_range") == "tv"
                    ) else "FAIL",
                    "width": v.get("width"),
                    "height": v.get("height"),
                    "r_frame_rate": v.get("r_frame_rate"),
                    "avg_frame_rate": v.get("avg_frame_rate"),
                    "nb_read_frames": nb_frames,
                    "duration_sec": float(probe["format"].get("duration", 0)),
                    "codec": v.get("codec_name"),
                    "pix_fmt": v.get("pix_fmt"),
                    "color_space": v.get("color_space"),
                    "color_primaries": v.get("color_primaries"),
                    "color_transfer": v.get("color_transfer"),
                    "color_range": v.get("color_range"),
                }
            else:
                checks["ffprobe_stream"] = {"status": "FAIL", "reason": "ffprobe binary not installed"}
        else:
            checks["mp4_exists"] = "FAIL"

        shot_pass = all(
            (v == "PASS" if isinstance(v, str) else v.get("status") == "PASS")
            for v in checks.values()
        )
        if not shot_pass:
            failed = True
        results.append({"shot_id": shot["id"], "variant": variant, "mp4": str(mp4), "checks": checks, "status": "PASS" if shot_pass else "FAIL"})

    rep_path = out_dir / f"verify_{shot_id or 'all'}_{variant}.json"
    rep_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(results, indent=2, ensure_ascii=False))
    if failed:
        sys.exit(1)


def select_overlays(plan: dict, overlay_id: str | None) -> list[dict]:
    overlays = plan.get("overlays", [])
    if not overlay_id:
        return overlays
    hits = [o for o in overlays if o["id"] == overlay_id]
    if not hits:
        raise KeyError(f"Overlay '{overlay_id}' not found in edit-plan.json (available: {[o['id'] for o in overlays]})")
    return hits


def run_matte(plan: dict, out_dir: Path, overlay_id: str | None) -> None:
    """Extract per-frame 32-bit Cryptomatte subject alpha mattes (cache-reused on copy edits!)."""
    for ov in select_overlays(plan, overlay_id):
        if not ov.get("matte_rel_dir") or not ov.get("matte_cache_key"):
            continue
        matte_dir = out_dir / ov["matte_rel_dir"]
        manifest_p = matte_dir / "matte_manifest.json"
        dur = int(ov["duration_frames"])
        expected_key = ov["matte_cache_key"]
        if manifest_p.exists():
            old = json.loads(manifest_p.read_text(encoding="utf-8"))
            if old.get("cache_key") == expected_key and old.get("frame_count") == dur:
                if all((matte_dir / f"matte_{i:04d}.png").exists() for i in range(1, dur + 1)):
                    print(f"[matte] Cache HIT ({expected_key}): {ov['matte_rel_dir']} ({dur} frames) — skipped 32-bit EXR extraction")
                    continue
        if matte_dir.exists():
            shutil.rmtree(matte_dir)
        exr_dir = out_dir / "renders" / f"{ov['plate_shot_id']}__default" / "crypto"
        print(f"[matte] Extracting {dur} frames from 32-bit Cryptomatte EXR -> {matte_dir} ...")
        matte_mod.extract_batch(
            exr_dir=exr_dir,
            frame_start=1,
            frame_end=dur,
            objects=ov["matte_objects"],
            out_dir=matte_dir,
            cache_key=expected_key,
        )


def run_overlay(plan: dict, out_dir: Path, overlay_id: str | None, start_local: int | None = None, end_local: int | None = None) -> None:
    """Render deterministic transparent RGBA PNG overlay sequence(s) via Headless Chrome CDP."""
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node.js not found in PATH")
    script = SCRIPT_DIR / "render_overlay.mjs"
    for ov in select_overlays(plan, overlay_id):
        ov_dir = out_dir / ov["overlay_rel_dir"]
        manifest_p = ov_dir / "overlay_manifest.json"
        dur = int(ov["duration_frames"])
        expected_key = ov["overlay_cache_key"]
        full_range = (start_local is None and end_local is None)
        if full_range and manifest_p.exists():
            old = json.loads(manifest_p.read_text(encoding="utf-8"))
            if old.get("cache_key") == expected_key and old.get("frame_count") == dur:
                if all((ov_dir / f"frame_{i:04d}.png").exists() for i in range(1, dur + 1)):
                    print(f"[overlay] Cache HIT ({expected_key}): {ov['overlay_rel_dir']} ({dur} frames)")
                    continue
            print(f"[overlay] Input/copy change detected for '{ov['id']}': invalidating overlay cache ({old.get('cache_key')} -> {expected_key})")
        if full_range and ov_dir.exists():
            shutil.rmtree(ov_dir)
        ov_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            node, str(script),
            "--plan", str(out_dir / "edit-plan.json"),
            "--overlay", ov["id"],
            "--out", str(ov_dir),
            "--cache-key", expected_key,
        ]
        if start_local is not None:
            cmd.extend(["--start", str(start_local)])
        if end_local is not None:
            cmd.extend(["--end", str(end_local)])
        print(f"[overlay] Rendering transparent RGBA overlay '{ov['id']}' ({ov['html_rel']})...")
        subprocess.run(cmd, check=True)


def run_composite(plan: dict, out_dir: Path, overlay_id: str | None) -> None:
    for ov in select_overlays(plan, overlay_id):
        comp_mod.composite_overlay(plan, out_dir, ov["id"])


def run_mix(plan: dict, out_dir: Path, bgm_override: Path | None = None) -> dict:
    return mix_mod.mix_edit_audio(plan, out_dir, bgm_override=bgm_override)


def run_assemble(plan: dict, out_dir: Path) -> dict:
    return edit_mod.assemble_edit(plan, out_dir)


def run_qa(project: Path, out_dir: Path, label: str = "delivery") -> dict:
    return qa_mod.run_qa(out_dir=out_dir, project_path=project, case_label=label)


def main() -> None:
    ap = argparse.ArgumentParser(description="apple-product-film v3.0 Public CLI (Modules 1, 2, 3 & 4 QA)")
    ap.add_argument(
        "command",
        choices=[
            "plan", "capture", "render", "encode", "build", "verify",
            "matte", "overlay", "composite", "build-overlay",
            "mix", "assemble", "build-edit", "qa",
        ],
    )
    ap.add_argument("--project", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--shot", type=str, default=None)
    ap.add_argument("--overlay", type=str, default=None, help="Overlay ID from film.json (e.g. title_behind_dual, bento_gears)")
    ap.add_argument("--bgm", type=Path, default=None, help="Optional override BGM audio file for Module 3 mix")
    ap.add_argument("--label", type=str, default="delivery", help="Optional label for QA report filenames")
    ap.add_argument("--start", type=int, default=None, help="0-based inclusive local start frame")
    ap.add_argument("--end", type=int, default=None, help="0-based exclusive local end frame")
    ap.add_argument("--samples", type=int, default=None)
    ap.add_argument("--preview", action="store_true")
    ap.add_argument("--allow-cpu-preview", action="store_true")
    ap.add_argument("--variant", type=str, default="default", choices=["default", "fixed_light", "screen_off"])
    ap.add_argument("--batch-size", type=int, default=45)
    args = ap.parse_args()

    out_dir = args.out.resolve()
    if args.command == "plan":
        plan_mod.compile_plan(args.project, out_dir)
    elif args.command == "capture":
        p = load_plan(args.project, out_dir)
        run_capture(p, out_dir, args.shot)
    elif args.command == "render":
        p = load_plan(args.project, out_dir)
        run_render(p, out_dir, args.shot, args.start, args.end, args.samples, args.preview, args.variant, args.batch_size, args.allow_cpu_preview)
    elif args.command == "encode":
        p = load_plan(args.project, out_dir, recompile=False)
        run_encode(p, out_dir, args.shot, args.variant, args.preview)
    elif args.command == "verify":
        p = load_plan(args.project, out_dir, recompile=False)
        run_verify(p, out_dir, args.shot, args.variant, args.preview)
    elif args.command == "matte":
        p = load_plan(args.project, out_dir)
        run_matte(p, out_dir, args.overlay)
    elif args.command == "overlay":
        p = load_plan(args.project, out_dir)
        run_overlay(p, out_dir, args.overlay, args.start, args.end)
    elif args.command == "composite":
        p = load_plan(args.project, out_dir)
        run_composite(p, out_dir, args.overlay)
    elif args.command == "build-overlay":
        p = load_plan(args.project, out_dir)
        run_matte(p, out_dir, args.overlay)
        run_overlay(p, out_dir, args.overlay)
        run_composite(p, out_dir, args.overlay)
    elif args.command == "mix":
        p = load_plan(args.project, out_dir)
        run_mix(p, out_dir, args.bgm)
    elif args.command == "assemble":
        p = load_plan(args.project, out_dir)
        run_assemble(p, out_dir)
    elif args.command == "build-edit":
        p = load_plan(args.project, out_dir)
        run_mix(p, out_dir, args.bgm)
        run_assemble(p, out_dir)
    elif args.command == "qa":
        rep = run_qa(args.project, out_dir, label=args.label)
        if rep["overall_status"] != "PASS":
            sys.exit(2 if rep["overall_status"] == "REVIEW" else 1)
    elif args.command == "build":
        p = load_plan(args.project, out_dir)
        run_capture(p, out_dir, args.shot)
        run_render(p, out_dir, args.shot, args.start, args.end, args.samples, args.preview, args.variant, args.batch_size, args.allow_cpu_preview)
        run_encode(p, out_dir, args.shot, args.variant, args.preview)
        run_verify(p, out_dir, args.shot, args.variant, args.preview)


if __name__ == "__main__":
    main()
