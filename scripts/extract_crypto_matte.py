#!/usr/bin/env python3
"""v3.0 Module 1: Extract Anti-Aliased Subject Matte Directly from 32-Bit Full-Float Cryptomatte EXR.

Invokes Blender's native `CompositorNodeCryptomatteV2` in headless mode on the rendered `crypto_XXXX.exr`
so motion-blurred and DOF edges are decoded with full 32-bit precision (zero approximate ID hacks!).

Usage:
  python scripts/extract_crypto_matte.py --exr path/to/crypto_0060.exr --objects fan_main__ObsidianViolet,fan_main__PearlSakura --out matte.png
"""
from __future__ import annotations
from pathlib import Path
import argparse
import subprocess
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import detect_toolchain  # noqa: E402


BLENDER_EXTRACT_CODE = r"""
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
print('[crypto] Available layers:', avail_layers)
chosen = next((l for l in avail_layers if 'CryptoObject' in l), avail_layers[0] if avail_layers else '')
if chosen:
    crypto.layer_name = chosen
crypto.matte_id = matte_ids

comp = nt.nodes.new('CompositorNodeComposite')
# Feed first EXR pass into crypto Image input so Compositor has full image domain/resolution!
if len(in_node.outputs) > 0:
    nt.links.new(in_node.outputs[0], crypto.inputs['Image'])
nt.links.new(crypto.outputs['Matte'], comp.inputs['Image'])

scene.render.filepath = str(out_png)
bpy.ops.render.render(write_still=True)
print('[crypto] Extracted matte ->', out_png, 'layer=', chosen, 'size=', (w, h), 'ids=', matte_ids)
"""


def main() -> None:
    ap = argparse.ArgumentParser(description="Extract 32-bit Cryptomatte subject alpha PNG from EXR")
    ap.add_argument("--exr", type=Path, required=True)
    ap.add_argument("--objects", type=str, required=True, help="Comma-separated object names in Cryptomatte manifest")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    blender = detect_toolchain.find_blender()
    if not blender:
        raise RuntimeError("Blender not found")
    cmd = [
        blender, "-b", "--factory-startup", "--python-expr", BLENDER_EXTRACT_CODE,
        "--", str(args.exr.resolve()), args.objects, str(args.out.resolve()),
    ]
    subprocess.run(cmd, check=True)


if __name__ == "__main__":
    main()
