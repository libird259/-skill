"""Blender 4.x+ Cycles OptiX + AgX Studio Plate & 16-Bit RG Depth Renderer Template.

Run headless:
  "C:/Program Files/Blender Foundation/Blender 4.5/blender.exe" -b -P cycles_studio_template.py -- --glb path/to/model.glb --out ./plates
"""
from pathlib import Path
import argparse
import json
import math
import struct
import sys
import zlib
import bpy
import numpy as np
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view


def enable_optix_cycles(scene, width=2304, height=1296, samples=40):
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for backend in ("OPTIX", "CUDA", "HIP", "METAL"):
        try:
            prefs.compute_device_type = backend
            prefs.refresh_devices()
            gpu_devs = [d for d in prefs.devices if d.type == backend]
            if gpu_devs:
                for d in prefs.devices:
                    d.use = (d.type == backend)
                break
        except Exception:
            continue

    scene.render.engine = "CYCLES"
    scene.cycles.device = "GPU"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.025
    scene.cycles.max_bounces = 6
    scene.cycles.diffuse_bounces = 3
    scene.cycles.glossy_bounces = 3
    scene.render.use_persistent_data = True
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"


def make_beaded_material(name, rgb, metal=0.90, rough=0.33, grain=0.00035, coat=0.0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    link = mat.node_tree.links.new
    bsdf = nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
    bsdf.inputs["Metallic"].default_value = metal
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Coat Weight"].default_value = coat
    bsdf.inputs["Coat Roughness"].default_value = 0.28
    if grain > 0:
        tc = nodes.new("ShaderNodeTexCoord")
        ns = nodes.new("ShaderNodeTexNoise")
        ns.inputs["Scale"].default_value = 1450.0
        ns.inputs["Detail"].default_value = 2.0
        link(tc.outputs["Object"], ns.inputs["Vector"])
        bmp = nodes.new("ShaderNodeBump")
        bmp.inputs["Strength"].default_value = 0.18
        bmp.inputs["Distance"].default_value = grain
        link(ns.outputs["Fac"], bmp.inputs["Height"])
        link(bmp.outputs["Normal"], bsdf.inputs["Normal"])
        rng = nodes.new("ShaderNodeMapRange")
        rng.inputs["To Min"].default_value = max(0.05, rough - 0.055)
        rng.inputs["To Max"].default_value = min(0.95, rough + 0.06)
        link(ns.outputs["Fac"], rng.inputs["Value"])
        link(rng.outputs["Result"], bsdf.inputs["Roughness"])
    return mat


def prep_cad_mesh(obj, bevel_width=0.0018, sharp_deg=36.0):
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=1.3e-5)
    bpy.ops.object.mode_set(mode="OBJECT")
    if obj.data.has_custom_normals:
        bpy.ops.mesh.customdata_custom_splitnormals_clear()
    for poly in obj.data.polygons:
        poly.use_smooth = True
    obj.data.set_sharp_from_angle(angle=math.radians(sharp_deg))
    if bevel_width > 0:
        bev = obj.modifiers.new("MachinedBevel", "BEVEL")
        bev.width = bevel_width
        bev.segments = 3
        bev.limit_method = "ANGLE"
        bev.angle_limit = 0.34
        bev.harden_normals = True
        wn = obj.modifiers.new("WeightedNormals", "WEIGHTED_NORMAL")
        wn.keep_sharp = True


def add_area_light(scene, name, loc, target, w, h, watts, rgb=(1.0, 0.97, 0.94)):
    ld = bpy.data.lights.new(name, "AREA")
    ld.shape = "RECTANGLE"
    ld.size = w
    ld.size_y = h
    ld.energy = watts
    ld.color = rgb
    lo = bpy.data.objects.new(name, ld)
    scene.collection.objects.link(lo)
    lo.location = loc
    lo.rotation_euler = (Vector(target) - lo.location).to_track_quat("-Z", "Y").to_euler()
    return lo


def save_rg16_depth_png(exr_path: Path, png_path: Path) -> None:
    """Convert Cycles Z-pass EXR into 16-bit RG-packed inverse depth PNG (65,536 levels, zero banding)."""
    im = bpy.data.images.load(str(exr_path))
    w, h = im.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    im.pixels.foreach_get(buf)
    z = buf.reshape(h, w, 4)[::-1, :, 0]
    inv = np.clip(1.0 / np.maximum(z, 0.1), 0.0, 1.0)
    q16 = np.uint16(np.round(inv * 65535.0))
    rgb = np.zeros((h, w, 3), dtype=np.uint8)
    rgb[:, :, 0] = (q16 >> 8).astype(np.uint8)
    rgb[:, :, 1] = (q16 & 0xFF).astype(np.uint8)

    raw = b"".join(b"\x00" + row.tobytes() for row in rgb)

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload))

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)  # color_type=2 (RGB8)
    png_path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
    bpy.data.images.remove(im)
    exr_path.unlink(missing_ok=True)


def project_px(scene, cam, world_xyz, width=2304, height=1296):
    c = world_to_camera_view(scene, cam, Vector(world_xyz))
    return [round(float(c.x * width), 2), round(float((1.0 - c.y) * height), 2), round(float(c.z), 5)]


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--glb", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=Path("./plates"))
    args = ap.parse_args(argv)

    args.out.mkdir(parents=True, exist_ok=True)
    scene = bpy.context.scene
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    enable_optix_cycles(scene)

    bpy.ops.import_scene.gltf(filepath=str(args.glb.resolve()))
    for o in [m for m in bpy.context.scene.objects if m.type == "MESH"]:
        prep_cad_mesh(o)

    add_area_light(scene, "KeySilk", (-2.75, -1.2, 3.7), (0, 0, 0.1), 3.5, 2.1, 340, (1.0, 0.965, 0.935))
    add_area_light(scene, "RimStrip", (2.15, 1.35, 1.5), (0, 0, 0.0), 0.44, 3.9, 280, (0.84, 0.91, 1.0))
    add_area_light(scene, "TopRibbon", (0.25, 2.65, 2.42), (0, 0, 0.32), 3.8, 0.48, 220, (1.0, 0.90, 0.86))
    add_area_light(scene, "BookFill", (-1.15, -3.0, 0.62), (0, 0, -0.28), 2.5, 0.78, 95, (0.88, 0.94, 1.0))

    cam_data = bpy.data.cameras.new("ProductLens")
    cam = bpy.data.objects.new("Camera", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.location = (2.22, -4.65, 1.70)
    target = Vector((-0.15, 0.0, 0.0))
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam_data.lens = 42
    cam_data.dof.use_dof = True
    cam_data.dof.focus_distance = (cam.location - target).length
    cam_data.dof.aperture_fstop = 5.6

    scene.view_layers[0].use_pass_z = True
    scene.use_nodes = True
    nt = scene.node_tree
    rl = next(n for n in nt.nodes if n.type == "R_LAYERS")
    dout = nt.nodes.new("CompositorNodeOutputFile")
    dout.base_path = str(args.out.resolve())
    dout.format.file_format = "OPEN_EXR"
    dout.format.color_depth = "32"
    dout.format.color_mode = "RGB"
    dout.file_slots[0].path = "hero_depth"
    nt.links.new(rl.outputs["Depth"], dout.inputs[0])

    scene.view_settings.exposure = -1.10
    scene.render.filepath = str((args.out / "hero.png").resolve())
    bpy.ops.render.render(write_still=True)
    save_rg16_depth_png(args.out / "hero_depth0001.exr", args.out / "hero_depth16.png")
    (args.out / "projection.json").write_text(json.dumps({"hero": {"size": [2304, 1296]}}, indent=2), encoding="utf-8")
    print("Rendered Cycles plate + 16-bit RG depth map ->", args.out)
