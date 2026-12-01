"""Rebuildable Demo Asset Generator for examples/fan/ (runs headless via Blender 4.5).

Generates:
1. `assets/companion_phone_demo.glb` — Neutral unbranded smartphone (0.0715 x 0.1467 x 0.0082 m)
   resting upright on a low matte studio display dock (bottom dead-flat at Z = 0.0 m) for dual-device shots.
2. `assets/demo_fan_fallback.glb` — Optional rebuildable demo fan enclosure if real user GLB is absent.

Run:
  "C:/Program Files/Blender Foundation/Blender 4.5/blender.exe" -b --factory-startup -P examples/fan/build_demo_asset.py
"""
from pathlib import Path
import math
import bpy

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
ASSETS.mkdir(parents=True, exist_ok=True)


def clear_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    for m in list(bpy.data.materials):
        bpy.data.materials.remove(m)


def make_slot(name, rgba):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = rgba
    return m


def build_companion_phone_glb():
    clear_scene()
    m_frame = make_slot("PhoneFrame", (0.18, 0.19, 0.21, 1.0))
    m_back = make_slot("PhoneBack", (0.06, 0.065, 0.075, 1.0))
    m_dock = make_slot("PhoneDock", (0.04, 0.042, 0.048, 1.0))
    m_disp = make_slot("PhoneDisplay", (0.01, 0.01, 0.01, 1.0))

    # Smartphone body (real iPhone Pro scale: 71.5 mm x 8.2 mm x 146.7 mm), resting at Z = 0.003 m inside dock
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0, 0.0764))
    body = bpy.context.active_object
    body.name = "PhoneChassis"
    body.dimensions = (0.0715, 0.0082, 0.1467)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    bev = body.modifiers.new("RoundEdges", "BEVEL")
    bev.width = 0.0024
    bev.segments = 4
    bpy.ops.object.modifier_apply(modifier="RoundEdges")
    body.data.materials.append(m_frame)

    # Subtle recessed rear matte glass panel
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0036, 0.0764))
    back = bpy.context.active_object
    back.name = "PhoneBackGlass"
    back.dimensions = (0.0665, 0.0014, 0.1415)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    back.data.materials.append(m_back)

    # Subtle weighted desktop stand resting flat at Z = 0.0000 m so contact shadow is 100% physical
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.007, 0.0035))
    dock_base = bpy.context.active_object
    dock_base.name = "PhoneStandBase"
    dock_base.dimensions = (0.076, 0.044, 0.007)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    b2 = dock_base.modifiers.new("DockBevel", "BEVEL")
    b2.width = 0.0012
    b2.segments = 3
    bpy.ops.object.modifier_apply(modifier="DockBevel")
    dock_base.data.materials.append(m_dock)

    # Rear spine supporting phone upright
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.011, 0.036))
    spine = bpy.context.active_object
    spine.name = "PhoneStandSpine"
    spine.dimensions = (0.034, 0.008, 0.064)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    spine.data.materials.append(m_dock)

    # Display placeholder quad on front (-Y) face (replaced by studio.py emissive UV plane + cover glass)
    bpy.ops.mesh.primitive_plane_add(size=1.0, location=(0.0, -0.0042, 0.0764))
    disp = bpy.context.active_object
    disp.name = "PhoneDisplayPlaceholder"
    disp.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    disp.dimensions = (0.0662, 0.1412, 0.0)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    disp.data.materials.append(m_disp)

    bpy.ops.object.select_all(action="SELECT")
    out = ASSETS / "companion_phone_demo.glb"
    bpy.ops.export_scene.gltf(filepath=str(out), export_format="GLB", use_selection=True)
    print("[demo_asset] Exported ->", out)


if __name__ == "__main__":
    build_companion_phone_glb()
