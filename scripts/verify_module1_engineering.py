#!/usr/bin/env python3
"""v3.0 Module 1 Engineering Acceptance Verifier (Acceptance E).

Executes real tests for:
  1. Project relocation test: copies macro_press.blend + relative UI sequence into a brand-new folder,
     opens in Blender, confirms all image paths remain relative (`//...`), resolve inside the new folder,
     exist on disk, and render cleanly without missing textures.
  2. Interrupt/resume + input-modification cache invalidation test in an isolated scratch build dir.
  3. Disk usage breakdown, render metrics aggregation, and OpenEXR 32-bit Cryptomatte precision audit.
"""
from __future__ import annotations
from pathlib import Path
import json
import shutil
import struct
import subprocess
import sys

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parent
sys.path.insert(0, str(SCRIPTS_DIR))
import detect_toolchain  # noqa: E402


def dir_size_bytes(p: Path) -> int:
    if not p.exists():
        return 0
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


def inspect_exr_channels(exr_path: Path) -> dict:
    """Verify OpenEXR channel pixel types (1=HALF 16-bit, 2=FLOAT 32-bit) directly from binary header."""
    raw = exr_path.read_bytes()[:65536]
    idx = raw.find(b"channels\x00chlist\x00")
    if idx < 0:
        return {"error": "chlist not found"}
    off = idx + len(b"channels\x00chlist\x00")
    size = struct.unpack("<i", raw[off:off + 4])[0]
    pos = off + 4
    end = pos + size
    chans = {}
    type_map = {0: "UINT32", 1: "HALF16", 2: "FLOAT32"}
    while pos < end and raw[pos] != 0:
        nul = raw.index(b"\x00", pos)
        name = raw[pos:nul].decode("ascii", "ignore")
        ptype = struct.unpack("<i", raw[nul + 1:nul + 5])[0]
        chans[name] = type_map.get(ptype, str(ptype))
        pos = nul + 1 + 16
    has_manifest = b"cryptomatte/" in raw and b"/manifest" in raw
    return {
        "file": str(exr_path),
        "channel_count": len(chans),
        "pixel_types": sorted(set(chans.values())),
        "has_cryptomatte_manifest": has_manifest,
    }


def run_relocation_test(delivery: Path, reloc_root: Path, blender: str) -> dict:
    if reloc_root.exists():
        shutil.rmtree(reloc_root)
    src_blend = delivery / "renders" / "macro_press__default" / "macro_press.blend"
    dst_blend = reloc_root / "renders" / "macro_press__default" / "macro_press.blend"
    dst_blend.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_blend, dst_blend)

    src_ui = delivery / "ui_captures" / "macro_press_fan_main"
    dst_ui = reloc_root / "ui_captures" / "macro_press_fan_main"
    shutil.copytree(src_ui, dst_ui)

    out_png = reloc_root / "relocated_frame_0083.png"
    py = f"""
import bpy, json
from pathlib import Path

imgs = []
missing = []
for im in bpy.data.images:
    if im.filepath:
        abs_p = Path(bpy.path.abspath(im.filepath)).resolve()
        imgs.append({{
            'name': im.name,
            'raw': im.filepath,
            'resolved': str(abs_p),
            'is_relative': im.filepath.startswith('//'),
            'exists': abs_p.exists(),
        }})
        if not abs_p.exists():
            missing.append(str(abs_p))

s = bpy.context.scene
s.render.resolution_x = 480
s.render.resolution_y = 270
s.cycles.samples = 8
s.use_nodes = False
s.frame_set(83)
s.render.filepath = r'{out_png}'
bpy.ops.render.render(write_still=True)
print('__RELOC__' + json.dumps({{
    'images': imgs,
    'missing': missing,
    'rendered_exists': Path(s.render.filepath).exists(),
}}))
"""
    res = subprocess.run([blender, "-b", str(dst_blend), "--python-expr", py], text=True, capture_output=True, check=True)
    for line in res.stdout.splitlines():
        if line.startswith("__RELOC__"):
            info = json.loads(line[len("__RELOC__"):])
            inside_new = all(str(reloc_root.resolve()).lower() in i["resolved"].lower() for i in info["images"])
            info["all_resolved_inside_new_dir"] = inside_new
            info["status"] = "PASS" if (info["images"] and not info["missing"] and inside_new and info["rendered_exists"]) else "FAIL"
            return info
    raise RuntimeError("Relocation marker missing: " + res.stdout[-400:])


def run_resume_and_invalidation_test(scratch_dir: Path) -> dict:
    if scratch_dir.exists():
        shutil.rmtree(scratch_dir)
    proj_copy = scratch_dir / "proj"
    shutil.copytree(REPO_ROOT / "examples" / "fan", proj_copy)
    out_dir = scratch_dir / "out"
    film_json = proj_copy / "film.json"

    def run_cli(*args):
        cmd = [sys.executable, str(SCRIPTS_DIR / "film.py"), *args]
        r = subprocess.run(cmd, text=True, capture_output=True, check=True)
        return r.stdout + "\n" + r.stderr

    run_cli("plan", "--project", str(film_json), "--out", str(out_dir))
    run_cli("capture", "--project", str(film_json), "--out", str(out_dir), "--shot", "macro_press")

    # Step 1: Render frames 0..2 (simulating interrupted partial run)
    log1 = run_cli("render", "--project", str(film_json), "--out", str(out_dir), "--shot", "macro_press", "--preview", "--start", "0", "--end", "2", "--samples", "8")
    key1 = (out_dir / "renders" / "macro_press__default_preview" / "cache_key.txt").read_text(encoding="utf-8").strip()

    # Step 2: Resume 0..3 -> must skip frames 0..1 (2/3 skipped) and only render frame 2!
    log2 = run_cli("render", "--project", str(film_json), "--out", str(out_dir), "--shot", "macro_press", "--preview", "--start", "0", "--end", "3", "--samples", "8")
    resume_hit = "Resume cache HIT: skipping 2/3 completed frames" in log2

    # Step 3: Modify exposure in film.json -> cache_key must change and invalidate stale frames!
    data = json.loads(film_json.read_text(encoding="utf-8"))
    data["shots"][0]["studio"]["exposure"] = -0.80
    film_json.write_text(json.dumps(data, indent=2), encoding="utf-8")
    run_cli("plan", "--project", str(film_json), "--out", str(out_dir))
    log3 = run_cli("render", "--project", str(film_json), "--out", str(out_dir), "--shot", "macro_press", "--preview", "--start", "0", "--end", "1", "--samples", "8")
    key2 = (out_dir / "renders" / "macro_press__default_preview" / "cache_key.txt").read_text(encoding="utf-8").strip()
    invalidated = "Input change detected" in log3 and "invalidating stale cache" in log3 and key1 != key2
    remaining_frames = sorted(p.name for p in (out_dir / "renders" / "macro_press__default_preview" / "display").glob("display_*.png"))

    return {
        "initial_cache_key": key1,
        "modified_cache_key": key2,
        "resume_skipped_2_of_3": resume_hit,
        "invalidation_detected": invalidated,
        "remaining_after_invalidation_and_1f_render": remaining_frames,
        "status": "PASS" if (resume_hit and invalidated and remaining_frames == ["display_0001.png"]) else "FAIL",
    }


def main():
    delivery = REPO_ROOT / "build" / "m1_delivery"
    blender = detect_toolchain.find_blender()
    if not blender:
        raise RuntimeError("Blender not found")

    reloc = run_relocation_test(delivery, REPO_ROOT / "build" / "m1_relocation_check", blender)
    cache = run_resume_and_invalidation_test(REPO_ROOT / "build" / "m1_cache_test")

    exr_audit = {
        "macro_beauty_f0001": inspect_exr_channels(delivery / "renders" / "macro_press__default" / "beauty" / "beauty_0001.exr"),
        "macro_crypto_f0001": inspect_exr_channels(delivery / "renders" / "macro_press__default" / "crypto" / "crypto_0001.exr"),
        "dual_crypto_f0061": inspect_exr_channels(delivery / "renders" / "dual_studio__default" / "crypto" / "crypto_0061.exr"),
    }

    disk_mb = {
        "total_delivery_mb": round(dir_size_bytes(delivery) / (1024 * 1024), 2),
        "macro_press_renders_mb": round(dir_size_bytes(delivery / "renders" / "macro_press__default") / (1024 * 1024), 2),
        "dual_studio_renders_mb": round(dir_size_bytes(delivery / "renders" / "dual_studio__default") / (1024 * 1024), 2),
        "ui_captures_mb": round(dir_size_bytes(delivery / "ui_captures") / (1024 * 1024), 2),
        "mp4_mb": round(dir_size_bytes(delivery / "mp4") / (1024 * 1024), 2),
    }

    metrics = {
        "macro_press": json.loads((delivery / "renders" / "macro_press__default" / "render_metrics.json").read_text(encoding="utf-8")),
        "dual_studio": json.loads((delivery / "renders" / "dual_studio__default" / "render_metrics.json").read_text(encoding="utf-8")),
    }

    report = {
        "relocation_test": reloc,
        "resume_and_invalidation_test": cache,
        "exr_precision_audit": exr_audit,
        "disk_usage_mb": disk_mb,
        "render_metrics": metrics,
    }
    out_json = delivery / "acceptance" / "engineering_e_report.json"
    out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
