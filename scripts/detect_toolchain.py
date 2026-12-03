#!/usr/bin/env python3
"""v3.1 Toolchain & Hardware Capability Probe.

Supports track-aware probing (`--track software|hardware|hybrid`) so pure-software projects
NEVER require, probe, or launch Blender. Set `APF_DISABLE_BLENDER=1` to simulate a
Blender-free environment during testing.
"""
from __future__ import annotations
from pathlib import Path
import argparse
import json
import os
import platform
import shutil
import subprocess
import sys


def find_blender() -> str | None:
    if os.environ.get("APF_DISABLE_BLENDER", "").strip().lower() in ("1", "true", "yes"):
        return None
    hit = shutil.which("blender")
    if hit:
        return hit
    for base in (Path("C:/Program Files/Blender Foundation"), Path("/Applications/Blender.app/Contents/MacOS")):
        if base.exists():
            found = sorted(base.rglob("blender.exe" if sys.platform == "win32" else "Blender"), reverse=True)
            if found:
                return str(found[0])
    return None


def find_chrome() -> str | None:
    if os.environ.get("CHROME_BIN") and Path(os.environ["CHROME_BIN"]).exists():
        return os.environ["CHROME_BIN"]
    for name in ("chrome", "google-chrome", "chromium"):
        hit = shutil.which(name)
        if hit:
            return hit
    for p in (
        Path("C:/Program Files/Google/Chrome/Application/chrome.exe"),
        Path("C:/Program Files (x86)/Google/Chrome/Application/chrome.exe"),
        Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
    ):
        if p.exists():
            return str(p)
    return None


def _find_winget_bin(exe_name: str) -> str | None:
    if sys.platform != "win32":
        return None
    local_app = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Microsoft" / "WinGet"
    link = local_app / "Links" / exe_name
    if link.exists():
        return str(link)
    pkgs = local_app / "Packages"
    if pkgs.exists():
        hits = sorted(pkgs.rglob(exe_name), reverse=True)
        if hits:
            return str(hits[0])
    return None


def find_ffmpeg() -> str | None:
    if os.environ.get("FFMPEG_BIN") and Path(os.environ["FFMPEG_BIN"]).exists():
        return os.environ["FFMPEG_BIN"]
    hit = shutil.which("ffmpeg") or _find_winget_bin("ffmpeg.exe")
    if hit:
        return hit
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def find_ffprobe(ffmpeg_exe: str | None) -> str | None:
    if os.environ.get("FFPROBE_BIN") and Path(os.environ["FFPROBE_BIN"]).exists():
        return os.environ["FFPROBE_BIN"]
    hit = shutil.which("ffprobe") or _find_winget_bin("ffprobe.exe")
    if hit:
        return hit
    if ffmpeg_exe:
        sibling = Path(ffmpeg_exe).with_name("ffprobe.exe" if sys.platform == "win32" else "ffprobe")
        if sibling.exists():
            return str(sibling)
    return None


def probe_gpu_vram() -> dict:
    smi = shutil.which("nvidia-smi")
    if not smi:
        return {"available": False, "gpus": []}
    try:
        out = subprocess.check_output(
            [smi, "--query-gpu=name,memory.total,memory.free,memory.used,driver_version", "--format=csv,noheader,nounits"],
            text=True, timeout=8,
        ).strip()
        gpus = []
        for line in out.splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 5:
                gpus.append({
                    "name": parts[0],
                    "memory_total_mib": int(parts[1]),
                    "memory_free_mib": int(parts[2]),
                    "memory_used_mib": int(parts[3]),
                    "driver_version": parts[4],
                })
        return {"available": bool(gpus), "gpus": gpus}
    except Exception as exc:
        return {"available": False, "error": str(exc), "gpus": []}


def probe_blender_capabilities(blender_exe: str) -> dict:
    expr = (
        "import bpy, json; "
        "prefs=bpy.context.preferences.addons['cycles'].preferences; "
        "prefs.compute_device_type='OPTIX'; prefs.refresh_devices(); "
        "optix=[d.name for d in prefs.devices if d.type=='OPTIX']; "
        "cuda=[d.name for d in prefs.devices if d.type=='CUDA']; "
        "has_agx=False\n"
        "try:\n"
        "    bpy.context.scene.view_settings.view_transform='AgX'\n"
        "    has_agx=(bpy.context.scene.view_settings.view_transform=='AgX')\n"
        "except Exception:\n"
        "    has_agx=False\n"
        "print('__BLENDER_PROBE__' + json.dumps({"
        "'version': bpy.app.version_string, "
        "'version_tuple': list(bpy.app.version), "
        "'optix_devices': optix, "
        "'cuda_devices': cuda, "
        "'has_agx': has_agx, "
        "'has_compositor_node_tree': hasattr(bpy.context.scene, 'node_tree')"
        "}))"
    )
    try:
        out = subprocess.check_output(
            [blender_exe, "-b", "--factory-startup", "--python-expr", expr],
            text=True, stderr=subprocess.STDOUT, timeout=25,
        )
        for line in out.splitlines():
            if line.startswith("__BLENDER_PROBE__"):
                return json.loads(line[len("__BLENDER_PROBE__"):])
        return {"error": "Probe marker missing", "raw_tail": out[-400:]}
    except Exception as exc:
        return {"error": str(exc)}


def probe_ffmpeg_encoders(ffmpeg_exe: str) -> dict:
    try:
        out = subprocess.check_output([ffmpeg_exe, "-hide_banner", "-encoders"], text=True, stderr=subprocess.STDOUT, timeout=10)
        return {
            "has_libx264": "libx264" in out,
            "has_aac": " aac " in out,
            "has_exr": True,
        }
    except Exception as exc:
        return {"error": str(exc)}


def collect_report(include_blender: bool = True, track: str = "hybrid") -> dict:
    if track == "software":
        include_blender = False

    chrome = find_chrome()
    ffmpeg = find_ffmpeg()
    ffprobe = find_ffprobe(ffmpeg)
    node = shutil.which("node")
    ffcap = probe_ffmpeg_encoders(ffmpeg) if ffmpeg else {"error": "FFmpeg not found"}

    if include_blender:
        blender = find_blender()
        bcap = probe_blender_capabilities(blender) if blender else {"error": "Blender not found"}
        gpu = probe_gpu_vram()
        optix_ready = bool(bcap.get("optix_devices")) and bool(bcap.get("has_agx"))
        blender_block = {"executable": blender, **bcap}
    else:
        blender = None
        gpu = {"available": False, "skipped": True, "gpus": []}
        optix_ready = False
        blender_block = {"executable": None, "skipped": True, "reason": "software track (no 3D shots)"}

    stage_ready = {
        "plan": True,
        "capture": bool(node and chrome),
        "native_import": bool(ffmpeg and ffprobe),
        "render_preview": bool(blender) if include_blender else True,
        "render_final_optix": optix_ready if include_blender else True,
        "encode": bool(ffmpeg and ffcap.get("has_libx264")),
        "verify_ffprobe": bool(ffprobe),
    }

    return {
        "track": track,
        "platform": platform.platform(),
        "python": {"executable": sys.executable, "version": platform.python_version()},
        "node": node,
        "chrome": chrome,
        "blender": blender_block,
        "gpu": gpu,
        "ffmpeg": {"executable": ffmpeg, **ffcap},
        "ffprobe": ffprobe,
        "stage_readiness": stage_ready,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="v3.1 Toolchain & Track-Aware Capability Probe")
    ap.add_argument("--track", choices=["software", "hardware", "hybrid"], default="hybrid")
    ap.add_argument("--root", type=Path, default=None, help="Optional project root (accepted for CLI symmetry)")
    ap.add_argument(
        "--require-stage",
        choices=["plan", "capture", "native_import", "render_preview", "render_final_optix", "encode", "verify_ffprobe"],
        default=None,
    )
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    rep = collect_report(include_blender=(args.track != "software"), track=args.track)
    txt = json.dumps(rep, indent=2, ensure_ascii=False)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(txt, encoding="utf-8")
    print(txt)

    if args.require_stage and not rep["stage_readiness"].get(args.require_stage):
        sys.exit(f"Stage '{args.require_stage}' prerequisite failed! Check stage_readiness above.")


if __name__ == "__main__":
    main()
