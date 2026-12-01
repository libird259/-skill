#!/usr/bin/env python3
"""v3.0 Module 1/2: Extract Anti-Aliased, Motion-Blurred Subject Matte(s) from 32-Bit Full-Float Cryptomatte EXR.

Supports both:
  - Single-frame mode (`--exr path/to/crypto_0061.exr --out matte.png`)
  - High-speed single-session batch sequence mode (`--exr-dir ... --start 1 --end 120 --out-dir ...`)
    which boots Blender once and extracts all frames with full 32-bit Cryptomatte precision + manifest.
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


BLENDER_EXTRACT_SINGLE = r"""
import bpy, sys, struct
from pathlib import Path

def read_exr_size(exr_path: Path):
    data = exr_path.read_bytes()[:65536]
    idx = data.find(b'dataWindow\x00box2i\x00')
    if idx >= 0:
        off = idx + len(b'dataWindow\x00box2i\x00') + 4
        x0, y0, x1, y1 = struct.unpack('<iiii', data[off:off + 16])
        return (x1 - x0 + 1, y1 - y0 + 1)
    return (1920, 1080)

argv = sys.argv[sys.argv.index('--') + 1:]
exr_path = Path(argv[0]).resolve()
matte_ids = argv[1]
out_png = Path(argv[2]).resolve()
out_png.parent.mkdir(parents=True, exist_ok=True)

w, h = read_exr_size(exr_path)
scene = bpy.context.scene
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete()

img = bpy.data.images.load(str(exr_path))
scene.render.resolution_x = w
scene.render.resolution_y = h
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = 'PNG'
scene.render.image_settings.color_mode = 'BW'
scene.render.image_settings.color_depth = '8'
scene.view_settings.view_transform = 'Raw'

scene.use_nodes = True
nt = scene.node_tree
nt.nodes.clear()

in_node = nt.nodes.new('CompositorNodeImage')
in_node.image = img

crypto = nt.nodes.new('CompositorNodeCryptomatteV2')
crypto.source = 'IMAGE'
crypto.image = img
avail_layers = [i.identifier for i in crypto.bl_rna.properties['layer_name'].enum_items]
chosen = next((l for l in avail_layers if 'CryptoObject' in l), avail_layers[0] if avail_layers else '')
if chosen:
    crypto.layer_name = chosen
crypto.matte_id = matte_ids

comp = nt.nodes.new('CompositorNodeComposite')
if len(in_node.outputs) > 0:
    nt.links.new(in_node.outputs[0], crypto.inputs['Image'])
nt.links.new(crypto.outputs['Matte'], comp.inputs['Image'])

scene.render.filepath = str(out_png)
bpy.ops.render.render(write_still=True)
print('[crypto] Extracted matte ->', out_png, 'layer=', chosen, 'size=', (w, h))
"""


BLENDER_EXTRACT_BATCH = r"""
import bpy, sys, struct
from pathlib import Path

def read_exr_size(exr_path: Path):
    data = exr_path.read_bytes()[:65536]
    idx = data.find(b'dataWindow\x00box2i\x00')
    if idx >= 0:
        off = idx + len(b'dataWindow\x00box2i\x00') + 4
        x0, y0, x1, y1 = struct.unpack('<iiii', data[off:off + 16])
        return (x1 - x0 + 1, y1 - y0 + 1)
    return (1920, 1080)

argv = sys.argv[sys.argv.index('--') + 1:]
exr_dir = Path(argv[0]).resolve()
frame_start = int(argv[1])
frame_end = int(argv[2])
matte_ids = argv[3]
out_dir = Path(argv[4]).resolve()
out_dir.mkdir(parents=True, exist_ok=True)

first_exr = exr_dir / f'crypto_{frame_start:04d}.exr'
w, h = read_exr_size(first_exr)

scene = bpy.context.scene
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete()
scene.render.resolution_x = w
scene.render.resolution_y = h
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = 'PNG'
scene.render.image_settings.color_mode = 'BW'
scene.render.image_settings.color_depth = '8'
scene.view_settings.view_transform = 'Raw'

scene.use_nodes = True
nt = scene.node_tree
nt.nodes.clear()

in_node = nt.nodes.new('CompositorNodeImage')
crypto = nt.nodes.new('CompositorNodeCryptomatteV2')
crypto.source = 'IMAGE'
comp = nt.nodes.new('CompositorNodeComposite')

first_img = bpy.data.images.load(str(first_exr), check_existing=False)
in_node.image = first_img
crypto.image = first_img
avail_layers = [i.identifier for i in crypto.bl_rna.properties['layer_name'].enum_items]
chosen = next((l for l in avail_layers if 'CryptoObject' in l), avail_layers[0] if avail_layers else '')
if chosen:
    crypto.layer_name = chosen
crypto.matte_id = matte_ids
if len(in_node.outputs) > 0:
    nt.links.new(in_node.outputs[0], crypto.inputs['Image'])
nt.links.new(crypto.outputs['Matte'], comp.inputs['Image'])

prev_img = first_img
for bf in range(frame_start, frame_end + 1):
    exr_p = exr_dir / f'crypto_{bf:04d}.exr'
    if not exr_p.exists():
        raise FileNotFoundError(f'Missing 32-bit Cryptomatte EXR: {exr_p}')
    if bf != frame_start:
        img = bpy.data.images.load(str(exr_p), check_existing=False)
        in_node.image = img
        crypto.image = img
        if chosen:
            crypto.layer_name = chosen
        crypto.matte_id = matte_ids
        if prev_img is not None:
            bpy.data.images.remove(prev_img)
        prev_img = img
    scene.render.filepath = str((out_dir / f'matte_{bf:04d}.png').resolve())
    bpy.ops.render.render(write_still=True)

print(f'[crypto] Batch extracted {frame_end - frame_start + 1} mattes ({w}x{h}, layer={chosen}) -> {out_dir}')
"""


def extract_batch(
    exr_dir: Path,
    frame_start: int,
    frame_end: int,
    objects: list[str],
    out_dir: Path,
    cache_key: str = "manual",
) -> dict:
    blender = detect_toolchain.find_blender()
    if not blender:
        raise RuntimeError("Blender not found")
    out_dir.mkdir(parents=True, exist_ok=True)
    matte_ids = ",".join(objects)
    cmd = [
        blender, "-b", "--factory-startup", "--python-expr", BLENDER_EXTRACT_BATCH,
        "--", str(exr_dir.resolve()), str(frame_start), str(frame_end), matte_ids, str(out_dir.resolve()),
    ]
    subprocess.run(cmd, check=True)

    h = hashlib.sha256()
    count = 0
    for bf in range(frame_start, frame_end + 1):
        p = out_dir / f"matte_{bf:04d}.png"
        if not p.exists():
            raise FileNotFoundError(f"Expected matte output missing: {p}")
        h.update(p.read_bytes())
        count += 1
    manifest = {
        "cache_key": cache_key,
        "exr_dir": str(exr_dir.resolve()),
        "frame_start": frame_start,
        "frame_end": frame_end,
        "frame_count": count,
        "matte_objects": objects,
        "sequence_sha256": h.hexdigest(),
    }
    (out_dir / "matte_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="Extract 32-bit Cryptomatte subject alpha PNG(s) from EXR")
    ap.add_argument("--exr", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--exr-dir", type=Path, default=None)
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--start", type=int, default=1)
    ap.add_argument("--end", type=int, default=1)
    ap.add_argument("--objects", type=str, required=True)
    ap.add_argument("--cache-key", type=str, default="manual")
    args = ap.parse_args()

    if args.exr_dir and args.out_dir:
        objs = [o.strip() for o in args.objects.split(",") if o.strip()]
        extract_batch(args.exr_dir, args.start, args.end, objs, args.out_dir, cache_key=args.cache_key)
        return

    if not args.exr or not args.out:
        raise SystemExit("Provide either (--exr and --out) or (--exr-dir and --out-dir)")
    blender = detect_toolchain.find_blender()
    if not blender:
        raise RuntimeError("Blender not found")
    cmd = [
        blender, "-b", "--factory-startup", "--python-expr", BLENDER_EXTRACT_SINGLE,
        "--", str(args.exr.resolve()), args.objects, str(args.out.resolve()),
    ]
    subprocess.run(cmd, check=True)


if __name__ == "__main__":
    main()
