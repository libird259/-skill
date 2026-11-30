#!/usr/bin/env python3
"""Auto-discover local rendering toolchain (Blender Cycles OptiX, Chrome, FFmpeg, Node, Three.js)."""
from pathlib import Path
import json
import shutil
import subprocess
import sys


def find_blender() -> str | None:
    in_path = shutil.which("blender")
    if in_path:
        return in_path
    candidates = []
    for base in [Path("C:/Program Files/Blender Foundation"), Path("/Applications/Blender.app/Contents/MacOS")]:
        if base.exists():
            candidates.extend(sorted(base.rglob("blender.exe" if sys.platform == "win32" else "Blender"), reverse=True))
    return str(candidates[0]) if candidates else None


def find_chrome() -> str | None:
    for name in ["chrome", "google-chrome", "chromium"]:
        hit = shutil.which(name)
        if hit:
            return hit
    for p in [
        Path("C:/Program Files/Google/Chrome/Application/chrome.exe"),
        Path("C:/Program Files (x86)/Google/Chrome/Application/chrome.exe"),
        Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
    ]:
        if p.exists():
            return str(p)
    return None


def find_ffmpeg() -> str | None:
    hit = shutil.which("ffmpeg")
    if hit:
        return hit
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def find_three_js(search_root: Path) -> str | None:
    for cand in search_root.rglob("node_modules/three/package.json"):
        return str(cand.parent)
    return None


def main() -> None:
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path.cwd()
    blender = find_blender()
    blender_ver = None
    if blender:
        try:
            out = subprocess.check_output([blender, "--version"], text=True, timeout=10)
            blender_ver = out.splitlines()[0].strip()
        except Exception as exc:
            blender_ver = f"error: {exc}"

    report = {
        "python": sys.executable,
        "node": shutil.which("node"),
        "blender": blender,
        "blender_version": blender_ver,
        "chrome": find_chrome(),
        "ffmpeg": find_ffmpeg(),
        "three_js_dir": find_three_js(root),
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    missing = [k for k in ("node", "chrome", "ffmpeg") if not report[k]]
    if missing:
        sys.exit(f"Missing required tools: {', '.join(missing)}")


if __name__ == "__main__":
    main()
